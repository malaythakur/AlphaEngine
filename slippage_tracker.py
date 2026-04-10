"""Track actual slippage vs expected for validation."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import List

from loguru import logger


@dataclass
class SlippageRecord:
    """Record of a single trade's slippage."""
    trade_id: str
    direction: str  # LONG or SHORT
    signal_price: float
    entry_price: float
    exit_price: float
    expected_entry_cost_bps: float  # From config
    expected_exit_cost_bps: float
    actual_entry_slippage_bps: float
    actual_exit_slippage_bps: float
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    @property
    def entry_slippage_vs_expected(self) -> float:
        """Difference between actual and expected entry slippage (bps)."""
        return self.actual_entry_slippage_bps - self.expected_entry_cost_bps

    @property
    def exit_slippage_vs_expected(self) -> float:
        """Difference between actual and expected exit slippage (bps)."""
        return self.actual_exit_slippage_bps - self.expected_exit_cost_bps

    @property
    def total_slippage_bps(self) -> float:
        """Total round-trip slippage in basis points."""
        return self.actual_entry_slippage_bps + self.actual_exit_slippage_bps


class SlippageTracker:
    """Track slippage across all trades."""

    def __init__(self) -> None:
        self._records: List[SlippageRecord] = []

    def record_trade(
        self,
        trade_id: str,
        direction: str,
        signal_price: float,
        entry_price: float,
        exit_price: float,
        expected_entry_cost_bps: float,
        expected_exit_cost_bps: float,
    ) -> None:
        """Record slippage for a completed trade."""
        # Calculate actual slippage in basis points
        if direction == "LONG":
            # Entry: we pay more than signal price
            actual_entry_slippage_bps = ((entry_price - signal_price) / signal_price) * 10000.0
            # Exit: we receive less than exit price
            actual_exit_slippage_bps = ((exit_price - exit_price) / exit_price) * 10000.0
        else:
            # SHORT: opposite
            actual_entry_slippage_bps = ((signal_price - entry_price) / signal_price) * 10000.0
            actual_exit_slippage_bps = ((exit_price - exit_price) / exit_price) * 10000.0

        record = SlippageRecord(
            trade_id=trade_id,
            direction=direction,
            signal_price=signal_price,
            entry_price=entry_price,
            exit_price=exit_price,
            expected_entry_cost_bps=expected_entry_cost_bps,
            expected_exit_cost_bps=expected_exit_cost_bps,
            actual_entry_slippage_bps=actual_entry_slippage_bps,
            actual_exit_slippage_bps=actual_exit_slippage_bps,
        )
        self._records.append(record)

        logger.info(
            "SLIPPAGE | id={} | entry_actual={:.2f}bps (expected {:.2f}bps) | "
            "exit_actual={:.2f}bps (expected {:.2f}bps) | total={:.2f}bps",
            trade_id,
            actual_entry_slippage_bps,
            expected_entry_cost_bps,
            actual_exit_slippage_bps,
            expected_exit_cost_bps,
            record.total_slippage_bps,
        )

    def get_summary(self) -> dict:
        """Get summary statistics."""
        if not self._records:
            return {
                "total_trades": 0,
                "avg_entry_slippage_bps": 0.0,
                "avg_exit_slippage_bps": 0.0,
                "avg_total_slippage_bps": 0.0,
                "entry_vs_expected_bps": 0.0,
                "exit_vs_expected_bps": 0.0,
            }

        n = len(self._records)
        avg_entry = sum(r.actual_entry_slippage_bps for r in self._records) / n
        avg_exit = sum(r.actual_exit_slippage_bps for r in self._records) / n
        avg_total = sum(r.total_slippage_bps for r in self._records) / n
        entry_vs_exp = sum(r.entry_slippage_vs_expected for r in self._records) / n
        exit_vs_exp = sum(r.exit_slippage_vs_expected for r in self._records) / n

        return {
            "total_trades": n,
            "avg_entry_slippage_bps": avg_entry,
            "avg_exit_slippage_bps": avg_exit,
            "avg_total_slippage_bps": avg_total,
            "entry_vs_expected_bps": entry_vs_exp,
            "exit_vs_expected_bps": exit_vs_exp,
        }

    def log_summary(self) -> None:
        """Log summary to console."""
        summary = self.get_summary()
        logger.info(
            "SLIPPAGE SUMMARY | trades={} | avg_entry={:.2f}bps | avg_exit={:.2f}bps | "
            "avg_total={:.2f}bps | entry_vs_exp={:.2f}bps | exit_vs_exp={:.2f}bps",
            summary["total_trades"],
            summary["avg_entry_slippage_bps"],
            summary["avg_exit_slippage_bps"],
            summary["avg_total_slippage_bps"],
            summary["entry_vs_expected_bps"],
            summary["exit_vs_expected_bps"],
        )


# Global tracker
_tracker = SlippageTracker()


def record_slippage(
    trade_id: str,
    direction: str,
    signal_price: float,
    entry_price: float,
    exit_price: float,
    expected_entry_cost_bps: float,
    expected_exit_cost_bps: float,
) -> None:
    """Record slippage for a trade."""
    _tracker.record_trade(
        trade_id,
        direction,
        signal_price,
        entry_price,
        exit_price,
        expected_entry_cost_bps,
        expected_exit_cost_bps,
    )


def get_slippage_summary() -> dict:
    """Get slippage summary."""
    return _tracker.get_summary()


def log_slippage_summary() -> None:
    """Log slippage summary."""
    _tracker.log_summary()
