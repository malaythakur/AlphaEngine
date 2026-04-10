"""LIVE mode: real Binance spot orders via python-binance (Chapter 8)."""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from decimal import Decimal, ROUND_DOWN
from typing import Any, Callable, Dict, Optional, TypeVar

from binance.client import Client
from binance.exceptions import BinanceAPIException, BinanceRequestException
from loguru import logger

from config import Config, settings
from executors.base_executor import BaseExecutor, ExecutionResult
from models.position import Position
from strategies.base_strategy import ExitSignal, Signal

T = TypeVar("T")

_REQUEST_RETRIES = 3
_REQUEST_RETRY_DELAY_S = 0.5
_ORDER_GAP_S = 0.1


def _fill_time_from_order(order: Dict[str, Any]) -> datetime:
    raw = order.get("transactTime")
    if raw is not None:
        try:
            return datetime.fromtimestamp(int(raw) / 1000.0, tz=timezone.utc)
        except (TypeError, ValueError, OSError):
            pass
    return datetime.now(timezone.utc)


def _insufficient_funds(exc: BinanceAPIException) -> bool:
    msg = (getattr(exc, "message", None) or str(exc)).lower()
    code = getattr(exc, "code", None)
    if code == -2010:
        return True
    return "insufficient balance" in msg or "insufficient funds" in msg


class LiveExecutor(BaseExecutor):
    """Spot REST execution on api.binance.com; requires MODE=LIVE and API keys."""

    def __init__(
        self,
        config: Optional[Config] = None,
        *,
        client: Optional[Client] = None,
    ) -> None:
        self._cfg = config or settings
        self._symbol = str(self._cfg.SYMBOL).upper()
        self._api_calls = 0
        self._had_order_call = False

        self._client = client or Client(
            self._cfg.BINANCE_API_KEY,
            self._cfg.BINANCE_API_SECRET,
        )

        # Connectivity (Chapter 8): ping before balance-dependent safety checks.
        ping_out = self._request_with_retry(lambda: self._client.ping())
        self._api_calls += 1
        self._log_debug_response(ping_out if ping_out is not None else {"ping": "ok"})

        usdt_free = self._fetch_usdt_free_unlocked()
        logger.info("LiveExecutor startup | USDT free balance={:.8f}", usdt_free)

        if self._cfg.MODE != "LIVE":
            if usdt_free > 0:
                raise RuntimeError(
                    "LiveExecutor refused: MODE is not LIVE while USDT wallet balance > 0. "
                    "Use PaperExecutor for MOCK; set MODE=LIVE only when intentionally trading, "
                    "or withdraw USDT before using these API keys with non-LIVE config."
                )
            raise RuntimeError(
                "LiveExecutor requires Config.MODE == 'LIVE' (refusing MOCK). "
                "Use PaperExecutor for MOCK mode."
            )

        if usdt_free > 100.0:
            logger.warning(
                "USDT free balance {:.2f} is above 100 — confirm LIVE execution risk is intentional",
                usdt_free,
            )

    def _log_debug_response(self, resp: Any) -> None:
        try:
            logger.debug("Binance API response | {}", json.dumps(resp, default=str))
        except (TypeError, ValueError):
            logger.debug("Binance API response | {}", resp)

    def _request_with_retry(self, fn: Callable[[], T]) -> T:
        last: Optional[BinanceRequestException] = None
        for attempt in range(1, _REQUEST_RETRIES + 1):
            try:
                return fn()
            except BinanceRequestException as exc:
                last = exc
                logger.warning(
                    "BinanceRequestException (attempt {}/{}) | {}",
                    attempt,
                    _REQUEST_RETRIES,
                    exc,
                )
                if attempt < _REQUEST_RETRIES:
                    time.sleep(_REQUEST_RETRY_DELAY_S)
        assert last is not None
        raise last

    def _throttle_order_call(self) -> None:
        if self._had_order_call:
            time.sleep(_ORDER_GAP_S)

    def _mark_order_call(self) -> None:
        self._had_order_call = True

    def _call_api(self, fn: Callable[[], Any], *, is_order: bool = False) -> Any:
        if is_order:
            self._throttle_order_call()
        self._api_calls += 1
        try:
            out = self._request_with_retry(fn)
        finally:
            if is_order:
                self._mark_order_call()
        self._log_debug_response(out)
        return out

    def _fetch_usdt_free_unlocked(self) -> float:
        account = self._request_with_retry(lambda: self._client.get_account())
        self._api_calls += 1
        self._log_debug_response(account)
        for b in account.get("balances", []):
            if b.get("asset") == "USDT":
                return float(b.get("free", 0) or 0.0)
        return 0.0

    def _quantize_price_str(self, price: float) -> str:
        tick = Decimal(str(self._cfg.TICK_SIZE))
        if tick <= 0:
            return str(price)
        p = Decimal(str(price))
        steps = (p / tick).to_integral_value(rounding=ROUND_DOWN)
        q = steps * tick
        s = format(q.normalize(), "f")
        if "." in s:
            s = s.rstrip("0").rstrip(".")
        return s or "0"

    def _quantity_str(self, qty: float) -> str:
        s = f"{float(qty):.8f}"
        if "." in s:
            s = s.rstrip("0").rstrip(".")
        return s or "0"

    @staticmethod
    def _avg_fill_price(order: Dict[str, Any]) -> float:
        eq = float(order.get("executedQty", 0) or 0)
        if eq <= 0:
            return float(order.get("price", 0) or 0)
        fills = order.get("fills") or []
        if fills:
            cost = sum(float(f["price"]) * float(f["qty"]) for f in fills)
            q = sum(float(f["qty"]) for f in fills)
            return cost / q if q else float(order.get("price", 0) or 0)
        cq = float(order.get("cummulativeQuoteQty", 0) or 0)
        return cq / eq if eq else 0.0

    def _order_fully_filled(self, order: Dict[str, Any], qty: float) -> bool:
        if order.get("status") == "FILLED":
            return True
        eq = float(order.get("executedQty", 0) or 0)
        return qty > 0 and abs(eq - qty) < max(1e-12, qty * 1e-9)

    def _empty_fill_result(self, order_id: str, message: str) -> ExecutionResult:
        return ExecutionResult(
            filled=False,
            fill_price=0.0,
            fill_time=datetime.now(timezone.utc),
            order_id=order_id,
            message=message,
        )

    def execute_entry(self, signal: Signal, position: Position) -> ExecutionResult:
        side = "BUY" if signal.direction == "LONG" else "SELL"
        price_str = self._quantize_price_str(float(signal.price))
        qty_str = self._quantity_str(float(position.qty))

        try:
            order = self._call_api(
                lambda: self._client.create_order(
                    symbol=self._symbol,
                    side=side,
                    type="LIMIT",
                    timeInForce="GTC",
                    quantity=qty_str,
                    price=price_str,
                ),
                is_order=True,
            )
        except BinanceAPIException as exc:
            if _insufficient_funds(exc):
                logger.info(
                    "Wallet empty — order rejected as expected (paper mode) | {}",
                    exc,
                )
                return self._empty_fill_result("", str(exc))
            logger.error("BinanceAPIException on entry | {}", exc)
            raise

        oid = str(order.get("orderId", ""))
        qty = float(position.qty)
        if self._order_fully_filled(order, qty):
            avg = self._avg_fill_price(order)
            position.entry_price = float(avg)
            return ExecutionResult(
                filled=True,
                fill_price=float(avg),
                fill_time=_fill_time_from_order(order),
                order_id=oid,
                message="live limit entry filled",
            )
        return self._empty_fill_result(oid, order.get("status", "not filled"))

    def execute_exit(
        self,
        position: Position,
        exit_signal: ExitSignal,
    ) -> ExecutionResult:
        side = "SELL" if position.direction == "LONG" else "BUY"
        qty_str = self._quantity_str(float(position.qty))

        try:
            order = self._call_api(
                lambda: self._client.create_order(
                    symbol=self._symbol,
                    side=side,
                    type="MARKET",
                    quantity=qty_str,
                ),
                is_order=True,
            )
        except BinanceAPIException as exc:
            if _insufficient_funds(exc):
                logger.info(
                    "Wallet empty — order rejected as expected (paper mode) | {}",
                    exc,
                )
                return self._empty_fill_result("", str(exc))
            logger.error("BinanceAPIException on exit | {}", exc)
            raise

        oid = str(order.get("orderId", ""))
        qty = float(position.qty)
        if self._order_fully_filled(order, qty):
            avg = self._avg_fill_price(order)
            return ExecutionResult(
                filled=True,
                fill_price=float(avg),
                fill_time=_fill_time_from_order(order),
                order_id=oid,
                message="live market exit filled",
            )
        return self._empty_fill_result(oid, order.get("status", "not filled"))

    def check_order_status(self, order_id: str) -> str:
        order = self._call_api(
            lambda: self._client.get_order(
                symbol=self._symbol,
                orderId=int(order_id),
            ),
            is_order=False,
        )
        return str(order.get("status", ""))

    def cancel_order(self, order_id: str) -> bool:
        try:
            self._call_api(
                lambda: self._client.cancel_order(
                    symbol=self._symbol,
                    orderId=int(order_id),
                ),
                is_order=True,
            )
            return True
        except BinanceAPIException as exc:
            logger.warning("cancel_order failed | order_id={} | {}", order_id, exc)
            return False

    def get_account_balance(self) -> Dict[str, Dict[str, float]]:
        """Non-zero spot balances: asset -> {\"free\": f, \"locked\": l}."""
        account = self._call_api(lambda: self._client.get_account(), is_order=False)
        out: Dict[str, Dict[str, float]] = {}
        for b in account.get("balances", []):
            asset = str(b.get("asset", ""))
            free = float(b.get("free", 0) or 0.0)
            locked = float(b.get("locked", 0) or 0.0)
            if free > 0 or locked > 0:
                out[asset] = {"free": free, "locked": locked}
        return out

    @property
    def api_call_count(self) -> int:
        return self._api_calls
