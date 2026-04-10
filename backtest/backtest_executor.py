"""Deterministic fills for replay (no slippage); mirrors executor contract used by the live engine."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional

from config import Config
from executors.base_executor import BaseExecutor, ExecutionResult
from models.position import Position
from strategies.base_strategy import ExitSignal, Signal


def _utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class BacktestExecutor(BaseExecutor):
    """Fills entries at primed open prices; exits use signal price and current sim time."""

    def __init__(self, config: Config) -> None:
        self._cfg = config
        self._entry_fill_price: Optional[float] = None
        self._entry_fill_time: Optional[datetime] = None
        self._sim_time: datetime = datetime.now(timezone.utc)

    def set_sim_time(self, t: datetime) -> None:
        self._sim_time = _utc(t)

    def set_next_entry_fill(self, price: float, fill_time: datetime) -> None:
        self._entry_fill_price = float(price)
        self._entry_fill_time = _utc(fill_time)

    def clear_next_entry_fill(self) -> None:
        self._entry_fill_price = None
        self._entry_fill_time = None

    def execute_entry(self, signal: Signal, position: Position) -> ExecutionResult:
        if self._entry_fill_price is None or self._entry_fill_time is None:
            return ExecutionResult(
                filled=False,
                fill_price=0.0,
                fill_time=signal.timestamp,
                order_id="",
                message="backtest: entry fill not primed",
            )
        fp = self._entry_fill_price
        ft = self._entry_fill_time
        self.clear_next_entry_fill()
        return ExecutionResult(
            filled=True,
            fill_price=fp,
            fill_time=ft,
            order_id=str(uuid.uuid4()),
            message="backtest entry",
        )

    def execute_exit(self, position: Position, exit_signal: ExitSignal) -> ExecutionResult:
        return ExecutionResult(
            filled=True,
            fill_price=float(exit_signal.price),
            fill_time=self._sim_time,
            order_id=str(uuid.uuid4()),
            message="backtest exit",
        )
