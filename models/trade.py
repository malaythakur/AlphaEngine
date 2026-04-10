"""Completed trade record (Chapter 5)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

Direction = Literal["LONG", "SHORT"]
PositionStatus = Literal["OPEN", "CLOSED"]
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


@dataclass
class Trade:
    """Snapshot of a closed position plus exit economics."""

    id: str
    symbol: str
    direction: Direction
    entry_price: float
    qty: float
    entry_time: datetime
    status: PositionStatus
    entry_reason: EntryReason
    stop_loss_price: float
    trailing_active: bool
    trailing_high_water: float
    exit_price: float
    exit_time: datetime
    exit_reason: ExitReason
    duration_seconds: float
    final_pnl_usdt: float
    final_pnl_pct: float
