"""OMS unit tests (Chapter 12): risk gates and session behavior."""

from __future__ import annotations

import os
import tempfile
from datetime import datetime, timezone

import pytest

from config import Config
from oms import OMS
from strategies.base_strategy import ExitSignal, Signal


def _cfg(**kwargs: object) -> Config:
    base = {
        "BINANCE_API_KEY": "",
        "BINANCE_API_SECRET": "",
        "MODE": "MOCK",
        "MAX_TRADES_IN_ROW": 5,
        "MAX_TRADES_PER_DAY": 8,
        "SESSION_END_UTC": "23:55",
    }
    base.update(kwargs)
    return Config(**base)  # type: ignore[arg-type]


@pytest.fixture()
def tmp_db_path() -> str:
    with tempfile.TemporaryDirectory() as d:
        yield os.path.join(d, "oms_test.sqlite")


def test_fifth_same_direction_allowed_sixth_blocked(tmp_db_path: str) -> None:
    t0 = datetime(2024, 1, 1, 12, 0, tzinfo=timezone.utc)
    oms = OMS(config=_cfg(), db_path=tmp_db_path, now_fn=lambda: t0)
    try:
        for i in range(5):
            sig = Signal("LONG", "C1", 100.0 + i, t0)
            ok, _ = oms.validate_entry(sig)
            assert ok, f"iteration {i}"
            oms.open_position(sig)
        sig6 = Signal("LONG", "C1", 105.0, t0)
        ok6, reason = oms.validate_entry(sig6)
        assert not ok6
        assert "MAX_TRADES_IN_ROW" in reason or "stack" in reason.lower()
    finally:
        oms._db.dispose()


def test_eight_actions_ninth_entry_blocked(tmp_db_path: str) -> None:
    t0 = datetime(2024, 1, 1, 12, 0, tzinfo=timezone.utc)
    oms = OMS(config=_cfg(), db_path=tmp_db_path, now_fn=lambda: t0)
    try:
        for _ in range(4):
            sig = Signal("LONG", "C1", 100.0, t0)
            assert oms.validate_entry(sig)[0]
            p = oms.open_position(sig)
            ex = ExitSignal(position_id=p.id, reason="SL", price=99.0)
            oms.close_position(p.id, ex)
        assert oms.get_daily_trade_count() == 8
        sig9 = Signal("LONG", "C1", 100.0, t0)
        ok, reason = oms.validate_entry(sig9)
        assert not ok
        assert "limit" in reason.lower() or "blocked" in reason.lower()
    finally:
        oms._db.dispose()


def test_hard_flip_counts_as_two_actions(tmp_db_path: str) -> None:
    t0 = datetime(2024, 1, 1, 12, 0, tzinfo=timezone.utc)
    oms = OMS(config=_cfg(), db_path=tmp_db_path, now_fn=lambda: t0)
    try:
        long_sig = Signal("LONG", "C1", 100.0, t0)
        assert oms.validate_entry(long_sig)[0]
        oms.open_position(long_sig)
        before = oms.get_daily_trade_count()
        assert before == 1

        flip_sig = Signal("SHORT", "C1", 101.0, t0)
        closed = oms.close_all_opposite_to_signal(flip_sig)
        assert len(closed) == 1
        after_closes = oms.get_daily_trade_count()
        assert after_closes == before + 1

        assert oms.validate_entry(flip_sig)[0]
        oms.open_position(flip_sig)
        after_open = oms.get_daily_trade_count()
        assert after_open == after_closes + 1
        assert after_open - before == 2
    finally:
        oms._db.dispose()


def test_session_end_blocks_entries_not_exits(tmp_db_path: str) -> None:
    noon = datetime(2024, 1, 1, 12, 0, tzinfo=timezone.utc)
    past_end = datetime(2024, 1, 1, 23, 56, tzinfo=timezone.utc)
    now_holder = [noon]

    def now_fn() -> datetime:
        return now_holder[0]

    oms = OMS(config=_cfg(), db_path=tmp_db_path, now_fn=now_fn)
    try:
        sig = Signal("LONG", "C1", 100.0, noon)
        assert oms.validate_entry(sig)[0]
        p = oms.open_position(sig)
        assert oms.get_daily_trade_count() == 1

        now_holder[0] = past_end
        late_entry = Signal("LONG", "C1", 101.0, past_end)
        assert not oms.validate_entry(late_entry)[0]

        ex = ExitSignal(position_id=p.id, reason="SL", price=99.5)
        oms.close_position(p.id, ex)
        assert oms.get_daily_trade_count() == 2
    finally:
        oms._db.dispose()
