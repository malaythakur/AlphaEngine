"""Unit tests for Strategy02 OBI microstructure scalping."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from config import Config
from microstructure import MicrostructureEngine, TradeEvent
from models.order_book import OrderBookSnapshot
from strategies.strategy_02 import Strategy02


def _cfg(**kwargs) -> Config:
    base = {
        "BINANCE_API_KEY": "",
        "BINANCE_API_SECRET": "",
        "MODE": "MOCK",
        "OBI_LEVELS": 5,
        "OBI_LONG_THRESHOLD": 0.6,
        "OBI_SHORT_THRESHOLD": 0.4,
        "OBI_DELTA_WINDOW_S": 30.0,
        "OBI_ABSORPTION_WINDOW_S": 5.0,
        "OBI_ABSORPTION_MIN_VOL": 0.1,
        "OBI_ABSORPTION_MAX_MOVE_PCT": 0.05,
        "OBI_MAX_SPREAD_PCT": 0.1,
        "OBI_ATR_MULTIPLIER": 1.0,
        "OBI_TP_ATR_MULTIPLIER": 2.0,
        "OBI_MIN_ATR": 0.0,
        "OBI_REQUIRE_ABSORPTION": False,
    }
    base.update(kwargs)
    return Config(**base)  # type: ignore[arg-type]


def _book(bid_vol: float, ask_vol: float, price: float = 100.0) -> OrderBookSnapshot:
    ts = datetime.now(timezone.utc)
    bids = [(price - 0.01 * i, bid_vol / 5) for i in range(5)]
    asks = [(price + 0.01 * (i + 1), ask_vol / 5) for i in range(5)]
    return OrderBookSnapshot(timestamp=ts, bids=bids, asks=asks)


def _trade(price: float, qty: float, is_buyer_maker: bool) -> TradeEvent:
    return TradeEvent(
        timestamp=datetime.now(timezone.utc),
        price=price,
        qty=qty,
        is_buyer_maker=is_buyer_maker,
    )


def test_entry_fires_when_all_conditions_met() -> None:
    s = Strategy02(config=_cfg())
    s.on_book_update(_book(bid_vol=8.0, ask_vol=2.0))  # OBI = 0.8
    s.on_trade_event(_trade(100.0, 1.0, is_buyer_maker=False))  # buy aggressor
    sig = s.evaluate_entry(100.0)
    assert sig is not None
    assert sig.direction == "LONG"
    assert sig.reason == "OBI_LONG"


def test_entry_blocked_when_obi_too_low() -> None:
    s = Strategy02(config=_cfg())
    s.on_book_update(_book(bid_vol=3.0, ask_vol=7.0))  # OBI = 0.3
    s.on_trade_event(_trade(100.0, 1.0, is_buyer_maker=False))
    assert s.evaluate_entry(100.0) is None


def test_entry_blocked_when_delta_negative() -> None:
    s = Strategy02(config=_cfg())
    s.on_book_update(_book(bid_vol=8.0, ask_vol=2.0))
    s.on_trade_event(_trade(100.0, 2.0, is_buyer_maker=True))  # sell aggressor
    assert s.evaluate_entry(100.0) is None


def test_entry_blocked_when_spread_too_wide() -> None:
    s = Strategy02(config=_cfg(OBI_MAX_SPREAD_PCT=0.001))
    # spread will be ~0.01% which is > 0.001%
    s.on_book_update(_book(bid_vol=8.0, ask_vol=2.0, price=100.0))
    s.on_trade_event(_trade(100.0, 1.0, is_buyer_maker=False))
    assert s.evaluate_entry(100.0) is None


def test_sl_exit_fires() -> None:
    t0 = datetime(2024, 1, 1, 12, 0, tzinfo=timezone.utc)
    s = Strategy02(config=_cfg(), now_fn=lambda: t0)
    s.on_book_update(_book(bid_vol=8.0, ask_vol=2.0))
    s.on_trade_event(_trade(100.0, 1.0, is_buyer_maker=False))

    s.sync_position_after_entry("pos-1", "LONG", 100.0)
    s._active_atr = 1.0  # ATR=1, SL = 100 - 1 = 99

    s.on_book_update(_book(bid_vol=8.0, ask_vol=2.0, price=98.9))
    ex = s.on_tick(98.9, [])
    assert ex is not None
    assert ex.reason == "SL"


def test_tp_exit_fires() -> None:
    t0 = datetime(2024, 1, 1, 12, 0, tzinfo=timezone.utc)
    s = Strategy02(config=_cfg(), now_fn=lambda: t0)
    s.on_book_update(_book(bid_vol=8.0, ask_vol=2.0))
    s.on_trade_event(_trade(100.0, 1.0, is_buyer_maker=False))

    s.sync_position_after_entry("pos-1", "LONG", 100.0)
    s._active_atr = 1.0  # TP = 100 + 2*1 = 102

    s.on_book_update(_book(bid_vol=8.0, ask_vol=2.0, price=102.1))
    ex = s.on_tick(102.1, [])
    assert ex is not None
    assert ex.reason == "TRAIL"


def test_delta_flip_exit() -> None:
    t0 = datetime(2024, 1, 1, 12, 0, tzinfo=timezone.utc)
    s = Strategy02(config=_cfg(), now_fn=lambda: t0)
    s.on_book_update(_book(bid_vol=8.0, ask_vol=2.0))

    s.sync_position_after_entry("pos-1", "LONG", 100.0)
    s._active_atr = None  # disable ATR exits

    # flood with sell aggressors to flip delta negative
    for _ in range(10):
        s.on_trade_event(_trade(100.0, 1.0, is_buyer_maker=True))

    s.on_book_update(_book(bid_vol=8.0, ask_vol=2.0, price=100.5))
    ex = s.on_tick(100.5, [])
    assert ex is not None
    assert ex.reason == "DELTA_FLIP"


def test_imbalance_reversal_exit() -> None:
    t0 = datetime(2024, 1, 1, 12, 0, tzinfo=timezone.utc)
    s = Strategy02(config=_cfg(), now_fn=lambda: t0)

    s.sync_position_after_entry("pos-1", "LONG", 100.0)
    s._active_atr = None

    # book flips bearish
    s.on_book_update(_book(bid_vol=2.0, ask_vol=8.0, price=100.5))  # OBI = 0.2
    # add buy trade so delta stays positive (only imbalance triggers)
    s.on_trade_event(_trade(100.5, 1.0, is_buyer_maker=False))

    ex = s.on_tick(100.5, [])
    assert ex is not None
    assert ex.reason == "IMBALANCE_REVERSAL"
