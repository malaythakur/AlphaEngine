"""Open position as tracked by the OMS (Chapter 5)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Optional
from uuid import uuid4

Direction = Literal["LONG", "SHORT"]
PositionStatus = Literal["OPEN", "CLOSED"]
EntryReason = Literal["C1", "C2", "C3", "C4", "OBI_LONG", "OBI_SHORT"]


@dataclass
class Position:
    id: str
    symbol: str
    direction: Direction
    entry_price: float
    qty: float
    entry_time: datetime
    status: PositionStatus
    entry_reason: EntryReason
    stop_loss_price: float
    trailing_active: bool = False
    trailing_high_water: float = 0.0
    """Best price seen for trailing (HIGH for LONG, LOW for SHORT)."""

    mark_price: Optional[float] = None
    """Last mark from the feed; used by :meth:`pnl_usdt` and :meth:`pnl_pct`."""

    @staticmethod
    def new_id() -> str:
        return str(uuid4())

    @property
    def pnl_usdt(self) -> float:
        if self.mark_price is None or self.qty <= 0:
            return 0.0
        m = float(self.mark_price)
        e = float(self.entry_price)
        q = float(self.qty)
        if self.direction == "LONG":
            return (m - e) * q
        return (e - m) * q

    @property
    def pnl_pct(self) -> float:
        if self.mark_price is None or self.entry_price <= 0:
            return 0.0
        m = float(self.mark_price)
        e = float(self.entry_price)
        if self.direction == "LONG":
            return (m - e) / e * 100.0
        return (e - m) / e * 100.0


def default_trailing_water(entry_price: float, direction: Direction) -> float:
    return float(entry_price)
