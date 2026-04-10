"""Abstract strategy interface (Chapter 4).

Concrete strategies implement candle-close entries and tick-based exits.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Optional, Sequence

from models.candle import Candle


Direction = Literal["LONG", "SHORT"]
EntryReason = Literal["C1", "C2", "C3", "C4", "OBI_LONG", "OBI_SHORT"]
ExitReason = Literal[
    "SL",
    "TRAIL",
    "FLIP",
    "SESSION_END",
    "DELTA_FLIP",
    "IMBALANCE_REVERSAL",
    "TP",
    "TIME_EXIT",
]


@dataclass(frozen=True, slots=True)
class Signal:
    direction: Direction
    reason: EntryReason
    price: float
    timestamp: datetime


@dataclass(frozen=True, slots=True)
class ExitSignal:
    position_id: str
    reason: ExitReason
    price: float


@dataclass(frozen=True, slots=True)
class IndicatorSnapshot:
    """Previous and current indicator values at a bar close (no look-ahead)."""

    rsi_prev: Optional[float]
    rsi_curr: float
    trix_prev: Optional[float]
    trix_curr: Optional[float]


@dataclass(frozen=True, slots=True)
class StrategyPosition:
    """Minimal open position view for tick-based exit logic."""

    id: str
    direction: Direction
    entry_price: float


@dataclass(frozen=True, slots=True)
class CandleCloseResult:
    """Outcome of a single bar close: optional exit (e.g. flip) and optional entry."""

    exit_signal: Optional[ExitSignal] = None
    entry_signal: Optional[Signal] = None


class BaseStrategy(ABC):
    """Strategy contract: signals on bar close, exits on ticks."""

    @abstractmethod
    def on_candle_close(
        self,
        candle: Candle,
        indicators: IndicatorSnapshot,
    ) -> CandleCloseResult:
        """Evaluate entry/flip logic on a closed candle; at most one *entry* signal.

        Returns a :class:`CandleCloseResult` so a hard flip can emit both
        ``exit_signal`` (FLIP) and ``entry_signal`` on the same bar.
        """

    @abstractmethod
    def on_tick(
        self,
        price: float,
        positions: Sequence[StrategyPosition],
    ) -> Optional[ExitSignal]:
        """Evaluate stop, trail, and session flattening on each tick."""
