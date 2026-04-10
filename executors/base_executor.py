"""Abstract executor: bridges OMS-approved signals to venue or simulation."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from models.position import Position
from strategies.base_strategy import ExitSignal, Signal


@dataclass
class ExecutionResult:
    filled: bool
    fill_price: float
    fill_time: datetime
    order_id: str
    message: str = ""


class BaseExecutor(ABC):
    """Submit entries/exits; LIVE sends to exchange, MOCK simulates locally."""

    @abstractmethod
    def execute_entry(self, signal: Signal, position: Position) -> ExecutionResult:
        """Simulate or send entry; return fill details."""

    @abstractmethod
    def execute_exit(
        self,
        position: Position,
        exit_signal: ExitSignal,
    ) -> ExecutionResult:
        """Simulate or send exit; return fill details."""
