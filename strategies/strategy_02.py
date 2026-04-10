"""Strategy 02: Order Book Imbalance + Microstructure Scalping (Spot LONG only).

Entry conditions (ALL required):
    1. OBI > OBI_LONG_THRESHOLD (bullish book pressure)
    2. Rolling delta > 0 (aggressive buyers)
    3. Absorption detected (sellers hitting bid, price not dropping) — optional via config
    4. Spread < OBI_MAX_SPREAD_PCT

Exit conditions (any):
    - Price <= entry - ATR * OBI_ATR_MULTIPLIER  (stop loss)
    - Price >= entry + ATR * OBI_TP_ATR_MULTIPLIER (take profit)
    - OBI flips bearish (< OBI_SHORT_THRESHOLD) → IMBALANCE_REVERSAL
    - Delta flips negative → DELTA_FLIP
    - SESSION_END
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable, Optional, Sequence

from loguru import logger

from config import Config, settings
from microstructure import MicrostructureEngine, MicrostructureSnapshot
from models.order_book import OrderBookSnapshot
from strategies.base_strategy import (
    BaseStrategy,
    CandleCloseResult,
    ExitSignal,
    IndicatorSnapshot,
    Signal,
    StrategyPosition,
)
from models.candle import Candle


class Strategy02(BaseStrategy):
    """OBI microstructure scalper — spot LONG only, tick-driven entries and exits."""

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
        self._active_position_id: Optional[str] = None
        self._active_entry_price: Optional[float] = None
        self._active_atr: Optional[float] = None
        self._active_entry_time: Optional[datetime] = None
        self._highest_price_since_entry: Optional[float] = None
        self._obi_bear_ticks: int = 0
        self._delta_bear_ticks: int = 0
        self._session_end = self._parse_session_end(self._cfg.SESSION_END_UTC)
        self._session_exit_sent: set[str] = set()
        # Entry confirmation: track pending signals
        self._pending_signal: Optional[tuple[float, datetime]] = None  # (price, timestamp)
        self._pending_candles: int = 0

    @staticmethod
    def _parse_session_end(spec: str) -> tuple[int, int]:
        h, m = spec.strip().split(":")
        return int(h), int(m)

    def _past_session_end(self, now: datetime) -> bool:
        h, m = self._session_end
        cur = now.hour * 60 + now.minute + now.second / 60.0
        return cur >= h * 60 + m

    def on_book_update(self, snapshot: OrderBookSnapshot) -> None:
        self._ms.update_book(snapshot)

    def on_trade_event(self, event) -> None:
        self._ms.update_trade(event)

    def on_candle_close(
        self,
        candle: Candle,
        indicators: IndicatorSnapshot,
    ) -> CandleCloseResult:
        # Strategy02 is tick-driven; candle close does nothing
        return CandleCloseResult()

    def on_tick(
        self,
        price: float,
        positions: Sequence[StrategyPosition],
    ) -> Optional[ExitSignal]:
        snap = self._ms.snapshot()
        if snap is None:
            return None

        now = self._now()

        # --- exit logic ---
        if self._active_position_id is not None:
            ex = self._check_exits(price, snap, now)
            if ex is not None:
                return ex

        return None

    def evaluate_entry(self, price: float) -> Optional[Signal]:
        """Call from engine on each tick when no position is open."""
        if self._active_position_id is not None:
            return None

        snap = self._ms.snapshot()
        if snap is None:
            return None

        now = self._now()
        if self._past_session_end(now):
            return None

        # Entry confirmation: wait for 2 candles of confirmation
        if not self._entry_conditions_met(snap):
            self._pending_signal = None
            self._pending_candles = 0
            return None

        # First signal
        if self._pending_signal is None:
            self._pending_signal = (price, now)
            self._pending_candles = 0
            logger.debug(
                "Strategy02 PENDING ENTRY | OBI={:.3f} delta={:.4f} | waiting for confirmation",
                snap.obi,
                snap.delta,
            )
            return None

        # Subsequent ticks: count candles
        self._pending_candles += 1
        if self._pending_candles < 2:
            return None

        # Confirmed after 2 candles
        logger.debug(
            "Strategy02 ENTRY CONFIRMED | OBI={:.3f} delta={:.4f} absorption={} spread={:.4f}% atr={}",
            snap.obi,
            snap.delta,
            snap.absorption_long,
            snap.spread_pct,
            snap.atr,
        )

        self._pending_signal = None
        self._pending_candles = 0

        return Signal(
            direction="LONG",
            reason="OBI_LONG",
            price=price,
            timestamp=now,
        )

    def _entry_conditions_met(self, snap: MicrostructureSnapshot) -> bool:
        if snap.spread_pct > self._cfg.OBI_MAX_SPREAD_PCT:
            logger.debug("Strategy02 skip: spread {:.4f}% > max {:.4f}%", snap.spread_pct, self._cfg.OBI_MAX_SPREAD_PCT)
            return False

        if snap.obi <= self._cfg.OBI_LONG_THRESHOLD:
            return False

        if snap.delta <= 0:
            return False

        if self._cfg.OBI_REQUIRE_ABSORPTION and not snap.absorption_long:
            return False

        if snap.atr is not None and snap.atr < self._cfg.OBI_MIN_ATR:
            logger.debug("Strategy02 skip: ATR {:.4f} < min {:.4f}", snap.atr, self._cfg.OBI_MIN_ATR)
            return False

        return True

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

        # Stop loss (hard exit)
        if atr is not None and atr > 0:
            sl = entry - atr * self._cfg.OBI_ATR_MULTIPLIER
            if price <= sl:
                logger.debug("Strategy02 SL | id={} price={} sl={:.4f}", pid, price, sl)
                return ExitSignal(position_id=pid, reason="SL", price=price)

            # Take profit (hard exit at TP level)
            tp = entry + atr * self._cfg.OBI_TP_ATR_MULTIPLIER
            if price >= tp:
                logger.debug("Strategy02 TP | id={} price={} tp={:.4f}", pid, price, tp)
                return ExitSignal(position_id=pid, reason="TP", price=price)

            # Trailing stop (soft exit, follows highest price since entry).
            if self._highest_price_since_entry is None:
                self._highest_price_since_entry = price
            else:
                self._highest_price_since_entry = max(self._highest_price_since_entry, price)
            trail_dist = atr * self._cfg.OBI_TRAIL_ATR_MULTIPLIER
            trail_anchor = self._highest_price_since_entry
            trail_sl = trail_anchor - trail_dist
            if trail_anchor > entry and price <= trail_sl:
                logger.debug(
                    "Strategy02 TRAIL | id={} price={} trail_anchor={:.4f} trail_sl={:.4f}",
                    pid,
                    price,
                    trail_anchor,
                    trail_sl,
                )
                return ExitSignal(position_id=pid, reason="TRAIL", price=price)

        # Exit on persistent bearish microstructure reversal.
        if snap.obi < self._cfg.OBI_SHORT_THRESHOLD:
            self._obi_bear_ticks += 1
        else:
            self._obi_bear_ticks = 0
        if snap.delta < 0:
            self._delta_bear_ticks += 1
        else:
            self._delta_bear_ticks = 0
        if self._obi_bear_ticks >= self._cfg.OBI_REVERSAL_TICKS:
            logger.debug(
                "Strategy02 IMBALANCE_REVERSAL | id={} obi={:.4f} ticks={}",
                pid,
                snap.obi,
                self._obi_bear_ticks,
            )
            return ExitSignal(position_id=pid, reason="IMBALANCE_REVERSAL", price=price)
        if self._delta_bear_ticks >= self._cfg.OBI_REVERSAL_TICKS:
            logger.debug(
                "Strategy02 DELTA_FLIP | id={} delta={:.6f} ticks={}",
                pid,
                snap.delta,
                self._delta_bear_ticks,
            )
            return ExitSignal(position_id=pid, reason="DELTA_FLIP", price=price)

        # Time-based safety exit for stale scalps.
        if self._active_entry_time is not None:
            hold_s = (now - self._active_entry_time).total_seconds()
            if hold_s >= self._cfg.OBI_MAX_HOLD_SECONDS:
                logger.debug(
                    "Strategy02 TIME_EXIT | id={} hold_s={:.1f} limit_s={}",
                    pid,
                    hold_s,
                    self._cfg.OBI_MAX_HOLD_SECONDS,
                )
                return ExitSignal(position_id=pid, reason="TIME_EXIT", price=price)

        # Session end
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
        self._active_atr = snap.atr if snap else None
        self._active_entry_time = self._now()
        self._highest_price_since_entry = entry_price
        self._obi_bear_ticks = 0
        self._delta_bear_ticks = 0
        
        # Calculate ATR-based stop loss (professional scalping approach)
        if snap and snap.atr is not None and snap.atr > 0:
            if direction == "LONG":
                sl = entry_price - snap.atr * self._cfg.OBI_ATR_MULTIPLIER
            else:
                sl = entry_price + snap.atr * self._cfg.OBI_ATR_MULTIPLIER
            logger.debug(
                "Strategy02 sync entry | id={} entry={} atr={} sl={}",
                position_id,
                entry_price,
                snap.atr,
                sl,
            )
        else:
            logger.debug(
                "Strategy02 sync entry | id={} entry={} atr={}",
                position_id,
                entry_price,
                self._active_atr,
            )

    def sync_position_after_exit(self, position_id: str) -> None:
        if self._active_position_id == position_id:
            self._active_position_id = None
            self._active_entry_price = None
            self._active_atr = None
            self._active_entry_time = None
            self._highest_price_since_entry = None
            self._obi_bear_ticks = 0
            self._delta_bear_ticks = 0
        logger.debug("Strategy02 sync exit | id={}", position_id)

    def get_microstructure_snapshot(self) -> Optional[MicrostructureSnapshot]:
        return self._ms.snapshot()
