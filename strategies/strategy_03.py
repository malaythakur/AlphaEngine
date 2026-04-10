"""Strategy 03: spot long-only regime + microstructure confirmation."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable, Optional, Sequence

from loguru import logger

from config import Config, settings
from microstructure import MicrostructureEngine, MicrostructureSnapshot
from models.candle import Candle
from models.order_book import OrderBookSnapshot
from strategies.base_strategy import (
    BaseStrategy,
    CandleCloseResult,
    ExitSignal,
    IndicatorSnapshot,
    Signal,
    StrategyPosition,
)


class Strategy03(BaseStrategy):
    """Long-only strategy with regime filtering and robust exits."""

    def __init__(
        self,
        config: Optional[Config] = None,
        *,
        now_fn: Optional[Callable[[], datetime]] = None,
    ) -> None:
        self._cfg = config or settings
        self._now: Callable[[], datetime] = now_fn or (lambda: datetime.now(timezone.utc))
        self._ms = MicrostructureEngine(
            obi_levels=self._cfg.OBI_LEVELS,
            delta_window_s=self._cfg.OBI_DELTA_WINDOW_S,
            absorption_window_s=self._cfg.OBI_ABSORPTION_WINDOW_S,
            absorption_min_sell_vol=self._cfg.OBI_ABSORPTION_MIN_VOL,
            absorption_max_price_move_pct=self._cfg.OBI_ABSORPTION_MAX_MOVE_PCT,
            max_spread_pct=self._cfg.OBI_MAX_SPREAD_PCT,
        )
        self._session_end = self._parse_session_end(self._cfg.SESSION_END_UTC)

        self._last_rsi: Optional[float] = None
        self._last_trix: Optional[float] = None
        self._ema_fast: Optional[float] = None
        self._ema_slow: Optional[float] = None
        self._last_candle_time: Optional[datetime] = None

        self._pending_ticks: int = 0
        self._last_entry_time: Optional[datetime] = None

        self._active_position_id: Optional[str] = None
        self._active_entry_price: Optional[float] = None
        self._active_entry_time: Optional[datetime] = None
        self._active_atr: Optional[float] = None
        self._highest_price_since_entry: Optional[float] = None
        self._obi_bear_ticks: int = 0
        self._delta_bear_ticks: int = 0
        self._session_exit_sent: set[str] = set()

    def _resolved_profile(self) -> str:
        profile = str(self._cfg.S3_PROFILE).upper()
        if profile == "AUTO":
            return "MOCK" if str(self._cfg.MODE).upper() == "MOCK" else "LIVE"
        return profile

    def _s3(self, key: str) -> float | int | bool:
        """
        Resolve Strategy03 setting using profile presets.

        - CUSTOM: use config S3_* exactly as provided.
        - MOCK/LIVE: use hard-coded presets tuned for each environment.
        """
        profile = self._resolved_profile()
        if profile == "CUSTOM":
            return getattr(self._cfg, key)

        mock = {
            "S3_OBI_LONG_THRESHOLD": 0.54,
            "S3_DELTA_MIN": 0.005,
            "S3_MAX_SPREAD_PCT": 0.05,
            "S3_REQUIRE_ABSORPTION": False,
            "S3_MIN_ATR": 0.5,
            "S3_CONFIRM_TICKS": 2,
            "S3_COOLDOWN_SECONDS": 10,
            "S3_SL_ATR_MULT": 1.2,
            "S3_TP_ATR_MULT": 1.8,
            "S3_TRAIL_ATR_MULT": 0.9,
            "S3_OBI_EXIT_THRESHOLD": 0.47,
            "S3_DELTA_EXIT_THRESHOLD": -0.005,
            "S3_REVERSAL_TICKS": 2,
            "S3_MAX_HOLD_SECONDS": 180,
            "S3_RSI_MIN": 50.0,
            "S3_RSI_MAX": 82.0,
            "S3_TRIX_MIN": -0.02,
            "S3_EMA_FAST_LEN": 8,
            "S3_EMA_SLOW_LEN": 26,
        }
        live = {
            "S3_OBI_LONG_THRESHOLD": 0.60,
            "S3_DELTA_MIN": 0.02,
            "S3_MAX_SPREAD_PCT": 0.025,
            "S3_REQUIRE_ABSORPTION": True,
            "S3_MIN_ATR": 4.0,
            "S3_CONFIRM_TICKS": 3,
            "S3_COOLDOWN_SECONDS": 20,
            "S3_SL_ATR_MULT": 1.4,
            "S3_TP_ATR_MULT": 2.4,
            "S3_TRAIL_ATR_MULT": 1.0,
            "S3_OBI_EXIT_THRESHOLD": 0.45,
            "S3_DELTA_EXIT_THRESHOLD": -0.02,
            "S3_REVERSAL_TICKS": 3,
            "S3_MAX_HOLD_SECONDS": 240,
            "S3_RSI_MIN": 54.0,
            "S3_RSI_MAX": 76.0,
            "S3_TRIX_MIN": 0.0,
            "S3_EMA_FAST_LEN": 9,
            "S3_EMA_SLOW_LEN": 30,
        }
        table = mock if profile == "MOCK" else live
        return table.get(key, getattr(self._cfg, key))

    @staticmethod
    def _parse_session_end(spec: str) -> tuple[int, int]:
        h, m = spec.strip().split(":")
        return int(h), int(m)

    def _past_session_end(self, now: datetime) -> bool:
        h, m = self._session_end
        cur = now.hour * 60 + now.minute + now.second / 60.0
        return cur >= h * 60 + m

    @staticmethod
    def _ema_step(prev: Optional[float], x: float, length: int) -> float:
        if prev is None:
            return x
        alpha = 2.0 / (float(length) + 1.0)
        return prev + alpha * (x - prev)

    def on_book_update(self, snapshot: OrderBookSnapshot) -> None:
        self._ms.update_book(snapshot)

    def on_trade_event(self, event) -> None:
        self._ms.update_trade(event)

    def get_microstructure_snapshot(self) -> Optional[MicrostructureSnapshot]:
        return self._ms.snapshot()

    def evaluate_entry(self, price: float) -> Optional[Signal]:
        if self._active_position_id is not None:
            return None

        now = self._now()
        if self._past_session_end(now):
            return None
        if self._last_entry_time is not None:
            cool_s = (now - self._last_entry_time).total_seconds()
            if cool_s < float(self._s3("S3_COOLDOWN_SECONDS")):
                return None

        # Need EMA regime context from closed candles; RSI/TRIX are optional
        # during warm-up and become active filters once available.
        if self._ema_fast is None or self._ema_slow is None:
            return None

        snap = self._ms.snapshot()
        if snap is None:
            return None
        if not self._entry_conditions_met(price, snap):
            self._pending_ticks = 0
            return None

        self._pending_ticks += 1
        if self._pending_ticks < int(self._s3("S3_CONFIRM_TICKS")):
            return None
        self._pending_ticks = 0

        logger.debug(
            "Strategy03 ENTRY | px={:.2f} obi={:.3f} delta={:.4f} rsi={:.2f} trix={:.5f}",
            price,
            snap.obi,
            snap.delta,
            self._last_rsi,
            self._last_trix,
        )
        return Signal(
            direction="LONG",
            reason="C3",
            price=price,
            timestamp=now,
        )

    def _entry_conditions_met(self, price: float, snap: MicrostructureSnapshot) -> bool:
        if snap.spread_pct > float(self._s3("S3_MAX_SPREAD_PCT")):
            return False
        if snap.obi <= float(self._s3("S3_OBI_LONG_THRESHOLD")):
            return False
        if snap.delta <= float(self._s3("S3_DELTA_MIN")):
            return False
        if bool(self._s3("S3_REQUIRE_ABSORPTION")) and not snap.absorption_long:
            return False
        if snap.atr is not None and snap.atr < float(self._s3("S3_MIN_ATR")):
            return False
        if self._ema_fast <= self._ema_slow:
            return False
        if self._last_rsi is not None:
            if self._last_rsi < float(self._s3("S3_RSI_MIN")) or self._last_rsi > float(self._s3("S3_RSI_MAX")):
                return False
        if self._last_trix is not None:
            if self._last_trix < float(self._s3("S3_TRIX_MIN")):
                return False
        if price < self._ema_slow:
            return False
        return True

    def on_candle_close(
        self,
        candle: Candle,
        indicators: IndicatorSnapshot,
    ) -> CandleCloseResult:
        self._last_candle_time = candle.open_time
        self._last_rsi = indicators.rsi_curr
        self._last_trix = indicators.trix_curr
        self._ema_fast = self._ema_step(self._ema_fast, float(candle.close), int(self._s3("S3_EMA_FAST_LEN")))
        self._ema_slow = self._ema_step(self._ema_slow, float(candle.close), int(self._s3("S3_EMA_SLOW_LEN")))
        return CandleCloseResult()

    def on_tick(
        self,
        price: float,
        positions: Sequence[StrategyPosition],
    ) -> Optional[ExitSignal]:
        if self._active_position_id is None:
            return None
        snap = self._ms.snapshot()
        if snap is None:
            return None
        return self._check_exits(price, snap, self._now())

    def _check_exits(
        self,
        price: float,
        snap: MicrostructureSnapshot,
        now: datetime,
    ) -> Optional[ExitSignal]:
        pid = self._active_position_id
        entry = self._active_entry_price
        atr = self._active_atr
        if pid is None or entry is None:
            return None

        if atr is not None and atr > 0:
            sl = entry - atr * float(self._s3("S3_SL_ATR_MULT"))
            if price <= sl:
                return ExitSignal(position_id=pid, reason="SL", price=price)
            tp = entry + atr * float(self._s3("S3_TP_ATR_MULT"))
            if price >= tp:
                return ExitSignal(position_id=pid, reason="TP", price=price)

            if self._highest_price_since_entry is None:
                self._highest_price_since_entry = price
            else:
                self._highest_price_since_entry = max(self._highest_price_since_entry, price)
            trail_dist = atr * float(self._s3("S3_TRAIL_ATR_MULT"))
            trail_anchor = self._highest_price_since_entry
            trail_sl = trail_anchor - trail_dist
            if trail_anchor > entry and price <= trail_sl:
                return ExitSignal(position_id=pid, reason="TRAIL", price=price)

        if snap.obi < float(self._s3("S3_OBI_EXIT_THRESHOLD")):
            self._obi_bear_ticks += 1
        else:
            self._obi_bear_ticks = 0
        if snap.delta < float(self._s3("S3_DELTA_EXIT_THRESHOLD")):
            self._delta_bear_ticks += 1
        else:
            self._delta_bear_ticks = 0
        if self._obi_bear_ticks >= int(self._s3("S3_REVERSAL_TICKS")):
            return ExitSignal(position_id=pid, reason="IMBALANCE_REVERSAL", price=price)
        if self._delta_bear_ticks >= int(self._s3("S3_REVERSAL_TICKS")):
            return ExitSignal(position_id=pid, reason="DELTA_FLIP", price=price)

        if self._active_entry_time is not None:
            hold_s = (now - self._active_entry_time).total_seconds()
            if hold_s >= float(self._s3("S3_MAX_HOLD_SECONDS")):
                return ExitSignal(position_id=pid, reason="TIME_EXIT", price=price)

        if self._past_session_end(now) and pid not in self._session_exit_sent:
            self._session_exit_sent.add(pid)
            return ExitSignal(position_id=pid, reason="SESSION_END", price=price)
        return None

    def sync_position_after_entry(
        self,
        position_id: str,
        direction: str,
        entry_price: float,
    ) -> None:
        snap = self._ms.snapshot()
        self._active_position_id = position_id
        self._active_entry_price = entry_price
        self._active_entry_time = self._now()
        self._active_atr = snap.atr if snap else None
        self._highest_price_since_entry = entry_price
        self._obi_bear_ticks = 0
        self._delta_bear_ticks = 0
        self._last_entry_time = self._active_entry_time

    def sync_position_after_exit(self, position_id: str) -> None:
        if self._active_position_id == position_id:
            self._active_position_id = None
            self._active_entry_price = None
            self._active_entry_time = None
            self._active_atr = None
            self._highest_price_since_entry = None
            self._obi_bear_ticks = 0
            self._delta_bear_ticks = 0
