"""MOCK-mode paper fills: live tick prices, local slippage, no Binance calls."""

from __future__ import annotations

import random
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from loguru import logger

from config import Config, settings
from executors.base_executor import BaseExecutor, ExecutionResult
from models.position import Position
from strategies.base_strategy import ExitSignal, Signal

# 0.0001% as fractional price multiplier bound (symmetric).
_SLIPPAGE_FRAC = 0.000001


@dataclass
class _OpenLeg:
    position_id: str
    symbol: str
    direction: str
    entry_price: float
    entry_time: datetime
    qty: float


class PaperExecutor(BaseExecutor):
    """Instant fills at last tick (entry with tiny slippage); tracks PnL and drawdown."""

    def __init__(self, config: Optional[Config] = None) -> None:
        self._cfg = config or settings
        self._starting = float(self._cfg.PAPER_STARTING_CAPITAL)
        self._cash = self._starting
        self._last_tick_price: Optional[float] = None
        self._open_legs: Dict[str, _OpenLeg] = {}

        self._peak_equity: float = self._starting
        self._max_drawdown: float = 0.0

    # --- market ---

    def update_tick(self, price: float) -> None:
        """Call from the feed on each tick so entry fills and marks track live prices."""
        self._last_tick_price = float(price)
        _, _, eq = self._equity_breakdown()
        self._update_drawdown(eq)

    def _base_price_for_entry(self, signal: Signal) -> float:
        if self._last_tick_price is not None:
            return float(self._last_tick_price)
        return float(signal.price)

    @staticmethod
    def _apply_entry_slippage(price: float, slippage_bps: float, fee_bps: float) -> float:
        """Apply slippage + fee on entry (LONG: price goes up)."""
        total_cost_bps = slippage_bps + fee_bps
        return float(price) * (1.0 + total_cost_bps / 10000.0)

    @staticmethod
    def _apply_exit_slippage(price: float, slippage_bps: float, fee_bps: float) -> float:
        """Apply slippage + fee on exit (LONG: price goes down)."""
        total_cost_bps = slippage_bps + fee_bps
        return float(price) * (1.0 - total_cost_bps / 10000.0)

    # --- accounting ---

    def _mark_for_leg(self, leg: _OpenLeg) -> float:
        if self._last_tick_price is not None:
            return float(self._last_tick_price)
        if leg.entry_price:
            return float(leg.entry_price)
        return 0.0

    def _unrealized_for_leg(self, leg: _OpenLeg) -> float:
        m = self._mark_for_leg(leg)
        e = float(leg.entry_price)
        q = float(leg.qty)
        if leg.direction == "LONG":
            return (m - e) * q
        return (e - m) * q

    def _equity_breakdown(self) -> tuple[float, float, float]:
        """Return (realized_pnl, unrealized_pnl, equity).

        Realized is closed PnL *implied* by cash + marks: equity - starting - unrealized.
        """
        unrealized = 0.0
        exposure_value = 0.0
        for leg in self._open_legs.values():
            m = self._mark_for_leg(leg)
            q = float(leg.qty)
            unrealized += self._unrealized_for_leg(leg)
            if leg.direction == "LONG":
                exposure_value += q * m
            else:
                exposure_value -= q * m
        equity = float(self._cash) + exposure_value
        realized = equity - self._starting - unrealized
        return realized, unrealized, equity

    def _update_drawdown(self, equity: float) -> None:
        if equity > self._peak_equity:
            self._peak_equity = equity
        dd = self._peak_equity - equity
        if dd > self._max_drawdown:
            self._max_drawdown = dd

    def _log_running_total_pnl(self, equity: float) -> float:
        return equity - self._starting

    # --- BaseExecutor ---

    def execute_entry(self, signal: Signal, position: Position) -> ExecutionResult:
        base = self._base_price_for_entry(signal)
        # Use maker fee if limit orders enabled, otherwise taker fee
        fee = self._cfg.MAKER_FEE_BPS if self._cfg.USE_LIMIT_ORDERS else self._cfg.TAKER_FEE_BPS
        fill_price = self._apply_entry_slippage(base, self._cfg.SLIPPAGE_BPS, fee)
        fill_time = datetime.now(timezone.utc)
        order_id = str(uuid.uuid4())
        qty = float(position.qty)

        if signal.direction == "LONG":
            self._cash -= fill_price * qty
        else:
            self._cash += fill_price * qty

        leg = _OpenLeg(
            position_id=position.id,
            symbol=position.symbol,
            direction=signal.direction,
            entry_price=fill_price,
            entry_time=fill_time,
            qty=qty,
        )
        self._open_legs[position.id] = leg

        realized, unreal, equity = self._equity_breakdown()
        self._update_drawdown(equity)
        running = self._log_running_total_pnl(equity)

        logger.info(
            "PAPER ENTRY | order_id={} | {} | fill_price={:.8f} | qty={} | "
            "running_pnl={:.6f} (realized={:.6f} unrealized={:.6f})",
            order_id,
            signal.direction,
            fill_price,
            qty,
            running,
            realized,
            unreal,
        )
        return ExecutionResult(
            filled=True,
            fill_price=fill_price,
            fill_time=fill_time,
            order_id=order_id,
            message="paper entry filled",
        )

    def execute_exit(
        self,
        position: Position,
        exit_signal: ExitSignal,
    ) -> ExecutionResult:
        # Use maker fee if limit orders enabled, otherwise taker fee
        fee = self._cfg.MAKER_FEE_BPS if self._cfg.USE_LIMIT_ORDERS else self._cfg.TAKER_FEE_BPS
        fill_price = self._apply_exit_slippage(float(exit_signal.price), self._cfg.SLIPPAGE_BPS, fee)
        fill_time = datetime.now(timezone.utc)
        order_id = str(uuid.uuid4())
        qty = float(position.qty)

        leg = self._open_legs.pop(position.id, None)
        if leg is None:
            logger.warning(
                "PAPER EXIT without matching paper entry; syncing cash from position snapshot | id={}",
                position.id,
            )
            ep = float(position.entry_price)
            if position.direction == "LONG":
                self._cash -= ep * qty
            else:
                self._cash += ep * qty
            entry_price = ep
            entry_time = position.entry_time
        else:
            entry_price = float(leg.entry_price)
            entry_time = leg.entry_time
        if entry_time.tzinfo is None:
            entry_time = entry_time.replace(tzinfo=timezone.utc)
        else:
            entry_time = entry_time.astimezone(timezone.utc)

        if position.direction == "LONG":
            self._cash += fill_price * qty
        else:
            self._cash -= fill_price * qty

        if position.direction == "LONG":
            pnl_usdt = (fill_price - entry_price) * qty
            pnl_pct = (fill_price - entry_price) / entry_price * 100.0 if entry_price else 0.0
        else:
            pnl_usdt = (entry_price - fill_price) * qty
            pnl_pct = (entry_price - fill_price) / entry_price * 100.0 if entry_price else 0.0

        duration_s = max(0.0, (fill_time - entry_time).total_seconds())

        _, unreal, equity = self._equity_breakdown()
        self._update_drawdown(equity)
        running = self._log_running_total_pnl(equity)

        logger.info(
            "PAPER EXIT | order_id={} | {} | reason={} | fill_price={:.8f} | qty={} | "
            "running_pnl={:.6f}",
            order_id,
            position.direction,
            exit_signal.reason,
            fill_price,
            qty,
            running,
        )
        logger.info(
            "PAPER TRADE SUMMARY | id={} | {} {} | entry {:.8f} @ {} -> exit {:.8f} @ {}\n"
            "  duration {:.1f}s | pnl_usdt {:.6f} ({:.4f}%)",
            position.id,
            position.direction,
            position.symbol,
            entry_price,
            entry_time.isoformat(),
            fill_price,
            fill_time.isoformat(),
            duration_s,
            pnl_usdt,
            pnl_pct,
        )

        return ExecutionResult(
            filled=True,
            fill_price=fill_price,
            fill_time=fill_time,
            order_id=order_id,
            message="paper exit filled",
        )

    def get_simulated_balance(self) -> Dict[str, Any]:
        realized, unreal, equity = self._equity_breakdown()
        self._update_drawdown(equity)
        open_equity = equity - self._cash
        return {
            "starting_capital": self._starting,
            "cash": self._cash,
            "realized_pnl": realized,
            "unrealized_pnl": unreal,
            "equity": equity,
            "running_capital": equity,
            "open_equity": open_equity,
            "total_pnl": equity - self._starting,
            "max_drawdown": self._max_drawdown,
        }

    def get_open_positions_summary(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for leg in self._open_legs.values():
            m = self._mark_for_leg(leg)
            u_pnl = self._unrealized_for_leg(leg)
            e = float(leg.entry_price)
            if leg.direction == "LONG":
                u_pct = (m - e) / e * 100.0 if e else 0.0
            else:
                u_pct = (e - m) / e * 100.0 if e else 0.0
            out.append(
                {
                    "position_id": leg.position_id,
                    "symbol": leg.symbol,
                    "direction": leg.direction,
                    "qty": leg.qty,
                    "entry_price": leg.entry_price,
                    "mark_price": m,
                    "unrealized_pnl": u_pnl,
                    "unrealized_pct": u_pct,
                }
            )
        return out
