"""Replay historical candles through Strategy02, OBI microstructure, and OMS."""

from __future__ import annotations

import csv
import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import List, Literal, Optional, Tuple

from loguru import logger

from backtest.backtest_executor import BacktestExecutor
from config import Config
from indicators import RSIIndicator, TRIXIndicator
from models.candle import Candle
from models.trade import Trade
from oms import OMS
from strategies.base_strategy import (
    CandleCloseResult,
    ExitSignal,
    IndicatorSnapshot,
    Signal,
    StrategyPosition,
)
from strategies.strategy_02 import Strategy02

TIMEFRAME_TO_DELTA: dict[str, timedelta] = {
    "1m": timedelta(minutes=1),
    "2m": timedelta(minutes=2),
    "3m": timedelta(minutes=3),
}
from trade_db import TradeDB

_ROOT = Path(__file__).resolve().parent.parent
_CACHE_DIR = _ROOT / "data" / "cache"
_BINANCE_KLINES = "https://api.binance.com/api/v3/klines"

IntervalStr = Literal["1m", "2m", "3m"]


def _utc_dt(d: date) -> datetime:
    return datetime(d.year, d.month, d.day, 0, 0, 0, tzinfo=timezone.utc)


def _utc_day_end(d: date) -> datetime:
    return datetime(d.year, d.month, d.day, 23, 59, 59, 999999, tzinfo=timezone.utc)


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _kline_row_to_candle(row: list) -> Candle:
    o_t = datetime.fromtimestamp(int(row[0]) / 1000.0, tz=timezone.utc)
    return Candle(
        open_time=o_t,
        open=float(row[1]),
        high=float(row[2]),
        low=float(row[3]),
        close=float(row[4]),
        volume=float(row[5]),
        is_closed=True,
    )


def _resample_1m_to_2m(candles: List[Candle]) -> List[Candle]:
    if not candles:
        return []
    buckets: dict[int, List[Candle]] = {}
    for c in candles:
        ts = int(c.open_time.timestamp()) // 120 * 120
        buckets.setdefault(ts, []).append(c)
    out: List[Candle] = []
    for ts in sorted(buckets.keys()):
        grp = sorted(buckets[ts], key=lambda x: x.open_time)
        o = grp[0].open
        h = max(x.high for x in grp)
        l = min(x.low for x in grp)
        cl = grp[-1].close
        vol = sum(x.volume for x in grp)
        ot = datetime.fromtimestamp(ts, tz=timezone.utc)
        if len(grp) < 2:
            continue
        out.append(
            Candle(
                open_time=ot,
                open=o,
                high=h,
                low=l,
                close=cl,
                volume=vol,
                is_closed=True,
            )
        )
    return out


def _cache_path(symbol: str, interval: str, start: date, end: date) -> Path:
    _CACHE_DIR.mkdir(parents=True, exist_ok=True)
    return _CACHE_DIR / f"{symbol}_{interval}_{start.isoformat()}_{end.isoformat()}.csv"


def _candles_to_csv(path: Path, candles: List[Candle]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["open_time", "open", "high", "low", "close", "volume", "is_closed"])
        for c in candles:
            w.writerow(
                [
                    c.open_time.isoformat(),
                    c.open,
                    c.high,
                    c.low,
                    c.close,
                    c.volume,
                    c.is_closed,
                ]
            )


def _candles_from_csv(path: Path) -> List[Candle]:
    out: List[Candle] = []
    with path.open("r", encoding="utf-8") as f:
        r = csv.DictReader(f)
        for row in r:
            out.append(
                Candle(
                    open_time=datetime.fromisoformat(row["open_time"]),
                    open=float(row["open"]),
                    high=float(row["high"]),
                    low=float(row["low"]),
                    close=float(row["close"]),
                    volume=float(row["volume"]),
                    is_closed=row["is_closed"].lower() in ("true", "1", "yes"),
                )
            )
    return out


@dataclass
class BacktestResult:
    trades: List[Trade]
    equity_curve: List[Tuple[datetime, float]]
    starting_capital: float


@dataclass
class _PendingEntry:
    signal: Signal
    rsi: Optional[float]
    trix: Optional[float]


class BacktestEngine:
    """Fetch Binance history (cached) and replay through live strategy + OMS."""

    @staticmethod
    def fetch_historical_klines(
        symbol: str,
        interval: IntervalStr,
        start_date: date,
        end_date: date,
        *,
        use_cache: bool = True,
    ) -> List[Candle]:
        cache = _cache_path(symbol, interval, start_date, end_date)
        if use_cache and cache.is_file():
            logger.info("Using cached klines | path={}", cache)
            return _candles_from_csv(cache)

        api_interval = "1m" if interval == "2m" else interval
        start_ms = int(_utc_dt(start_date).timestamp() * 1000)
        end_ms = int(_utc_day_end(end_date).timestamp() * 1000)

        all_rows: List[list] = []
        cur = start_ms
        while cur <= end_ms:
            qs = (
                f"symbol={symbol}&interval={api_interval}"
                f"&startTime={cur}&endTime={end_ms}&limit=1000"
            )
            url = f"{_BINANCE_KLINES}?{qs}"
            req = urllib.request.Request(url, headers={"User-Agent": "crypto-backtest/1.0"})
            try:
                with urllib.request.urlopen(req, timeout=60) as resp:
                    chunk = json.loads(resp.read().decode())
            except urllib.error.HTTPError as e:
                logger.error("Binance klines HTTP error | {} | {}", e.code, e.reason)
                raise
            if not chunk:
                break
            all_rows.extend(chunk)
            last_open = int(chunk[-1][0])
            nxt = last_open + 1
            if nxt <= cur:
                break
            cur = nxt
            if len(chunk) < 1000:
                break
            time.sleep(0.15)

        candles = [_kline_row_to_candle(r) for r in all_rows]
        candles.sort(key=lambda c: c.open_time)

        if interval == "2m":
            candles = _resample_1m_to_2m(candles)

        _candles_to_csv(cache, candles)
        logger.info("Fetched {} candles | cached to {}", len(candles), cache)
        return candles

    def replay(self, candles: List[Candle], config: Config) -> BacktestResult:
        if not candles:
            return BacktestResult(trades=[], equity_curve=[], starting_capital=config.PAPER_STARTING_CAPITAL)

        tf = config.TIMEFRAME
        if tf not in TIMEFRAME_TO_DELTA:
            raise ValueError(f"Unsupported TIMEFRAME for backtest: {tf!r}")

        bar_delta: timedelta = TIMEFRAME_TO_DELTA[tf]
        now_holder: List[datetime] = [_ensure_utc(candles[0].open_time)]

        def now_fn() -> datetime:
            return now_holder[0]

        db_path = str(_ROOT / "data" / "cache" / "backtest_oms.sqlite")
        oms = OMS(config=config, db=TradeDB(db_path, strategy_name=config.STRATEGY_NAME), now_fn=now_fn)
        strategy = Strategy02(config=config, now_fn=now_fn)
        executor = BacktestExecutor(config)

        rsi = RSIIndicator(length=config.RSI_LEN)
        trix = TRIXIndicator(length=config.TRIX_LEN)
        bar_rsi_prev: Optional[float] = None
        bar_trix_prev: Optional[float] = None

        closed_trades: List[Trade] = []
        equity_curve: List[Tuple[datetime, float]] = []
        pending: Optional[_PendingEntry] = None
        starting = float(config.PAPER_STARTING_CAPITAL)

        def positions_for_strategy() -> List[StrategyPosition]:
            return [
                StrategyPosition(id=p.id, direction=p.direction, entry_price=float(p.entry_price))
                for p in oms.get_open_positions()
            ]

        def close_leg(ex: ExitSignal, exit_time: datetime) -> None:
            now_holder[0] = _ensure_utc(exit_time)
            executor.set_sim_time(now_holder[0])
            ids = {p.id for p in oms.get_open_positions()}
            if ex.position_id not in ids:
                return
            pos = next(p for p in oms.get_open_positions() if p.id == ex.position_id)
            res = executor.execute_exit(pos, ex)
            if not res.filled:
                return
            filled = ExitSignal(
                position_id=ex.position_id,
                reason=ex.reason,
                price=float(res.fill_price),
            )
            trade = oms.close_position(ex.position_id, filled)
            strategy.sync_position_after_exit(ex.position_id)
            closed_trades.append(trade)

        def process_entry_at_open(sig: Signal, _rsi_v: Optional[float], _trix_v: Optional[float], c: Candle) -> None:
            open_t = _ensure_utc(c.open_time)
            now_holder[0] = open_t
            executor.set_sim_time(open_t)
            fill_sig = Signal(
                direction=sig.direction,
                reason=sig.reason,
                price=float(c.open),
                timestamp=open_t,
            )
            pos = oms.open_position(fill_sig)
            executor.set_next_entry_fill(float(c.open), open_t)
            res = executor.execute_entry(fill_sig, pos)
            if res.filled:
                fp = float(res.fill_price)
                pos.entry_price = fp
                pos.mark_price = fp
                strategy.sync_position_after_entry(pos.id, sig.direction, fp)
            else:
                oms.abandon_open_position(pos.id)

        def handle_candle_close_result(
            result: CandleCloseResult,
            rsi_v: Optional[float],
            trix_v: Optional[float],
            close_time: datetime,
            close_px: float,
        ) -> None:
            nonlocal pending
            now_holder[0] = _ensure_utc(close_time)
            executor.set_sim_time(now_holder[0])
            if result.exit_signal is not None:
                ex = ExitSignal(
                    position_id=result.exit_signal.position_id,
                    reason=result.exit_signal.reason,
                    price=float(close_px),
                )
                close_leg(ex, close_time)
            if result.entry_signal is not None:
                allowed, reason = oms.validate_entry(result.entry_signal)
                if allowed:
                    pending = _PendingEntry(signal=result.entry_signal, rsi=rsi_v, trix=trix_v)
                else:
                    logger.debug("backtest entry signal blocked at close | {}", reason)

        def intrabar_simulation(c: Candle) -> None:
            open_t = _ensure_utc(c.open_time)
            close_t = _ensure_utc(c.open_time + bar_delta)
            times = [
                open_t,
                open_t + (close_t - open_t) * 0.25,
                open_t + (close_t - open_t) * 0.5,
                close_t,
            ]
            poss = oms.get_open_positions()
            if not poss:
                return
            direction = poss[0].direction

            if direction == "LONG":
                raw_seq: List[Tuple[float, int]] = [
                    (c.open, 0),
                    (c.high, 1),
                    (c.low, 2),
                    (c.close, 3),
                ]
            else:
                raw_seq = [
                    (c.open, 0),
                    (c.low, 1),
                    (c.high, 2),
                    (c.close, 3),
                ]

            for raw_px, j in raw_seq:
                if not oms.get_open_positions():
                    break
                pos = oms.get_open_positions()[0]
                tick_price = float(raw_px)
                if pos.direction == "LONG" and j == 2:
                    sl_level = float(pos.entry_price) * (1.0 - float(config.LONG_SL))
                    if c.low <= sl_level:
                        tick_price = sl_level
                elif pos.direction == "SHORT" and j == 2:
                    sl_level = float(pos.entry_price) * (1.0 + float(config.SHORT_SL))
                    if c.high >= sl_level:
                        tick_price = sl_level

                t = times[j]
                now_holder[0] = _ensure_utc(t)
                executor.set_sim_time(now_holder[0])
                oms.apply_tick_to_positions(tick_price)
                ex = strategy.on_tick(tick_price, positions_for_strategy())
                if ex is not None:
                    close_leg(ex, t)
                    break

        for i, c in enumerate(candles):
            now_holder[0] = _ensure_utc(c.open_time)

            if pending is not None:
                pe = pending
                pending = None
                process_entry_at_open(pe.signal, pe.rsi, pe.trix, c)

            intrabar_simulation(c)

            rsi_new = rsi.update(float(c.close))
            trix_new = trix.update(float(c.close))
            close_t = _ensure_utc(c.open_time + bar_delta)

            if rsi_new is None or trix_new is None:
                realized = sum(t.final_pnl_usdt for t in closed_trades)
                unreal = _unrealized_at_close(oms, float(c.close))
                equity_curve.append((close_t, starting + realized + unreal))
                continue

            snap = IndicatorSnapshot(bar_rsi_prev, rsi_new, bar_trix_prev, trix_new)
            bar_rsi_prev = rsi_new
            bar_trix_prev = trix_new

            result = strategy.on_candle_close(c, snap)
            handle_candle_close_result(result, rsi_new, trix_new, close_t, float(c.close))

            realized = sum(t.final_pnl_usdt for t in closed_trades)
            unreal = _unrealized_at_close(oms, float(c.close))
            equity_curve.append((close_t, starting + realized + unreal))

        if pending is not None:
            logger.warning("Backtest ended with a pending entry (no next bar) — dropped")

        return BacktestResult(
            trades=closed_trades,
            equity_curve=equity_curve,
            starting_capital=starting,
        )


def _unrealized_at_close(oms: OMS, mark: float) -> float:
    total = 0.0
    m = float(mark)
    for p in oms.get_open_positions():
        e = float(p.entry_price)
        q = float(p.qty)
        if p.direction == "LONG":
            total += (m - e) * q
        else:
            total += (e - m) * q
    return total
