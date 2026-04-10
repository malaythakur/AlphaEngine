"""Full integration: Binance klines + BacktestEngine + pipeline invariants."""

from __future__ import annotations

import os
from datetime import date
from typing import ClassVar, Optional

import pytest

import backtest.backtest_engine as be_mod
from backtest.backtest_engine import BacktestEngine
from backtest.metrics import compute_metrics
from config import Config
from oms import OMS


class _RecordingOMS(OMS):
    """Track max same-direction stack and peak daily actions during replay."""

    last: ClassVar[Optional["_RecordingOMS"]] = None

    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)
        _RecordingOMS.last = self
        self.max_trades_in_row = 0
        self.max_daily_actions = 0

    def _bump(self) -> None:
        self.max_trades_in_row = max(self.max_trades_in_row, self.get_trades_in_row())
        self.max_daily_actions = max(self.max_daily_actions, self.get_daily_trade_count())

    def open_position(self, signal):  # type: ignore[no-untyped-def]
        p = super().open_position(signal)
        self._bump()
        return p

    def close_position(self, position_id, exit_signal):  # type: ignore[no-untyped-def]
        t = super().close_position(position_id, exit_signal)
        self._bump()
        return t


@pytest.mark.integration
def test_backtest_full_pipeline_binance_500(monkeypatch: pytest.MonkeyPatch) -> None:
    """Strategy02 is order-book driven; candle-only replay produces no trades.
    This test verifies the pipeline runs without error and equity curve is correct.
    """
    _RecordingOMS.last = None
    monkeypatch.setattr(be_mod, "OMS", _RecordingOMS)

    start_d = date(2024, 6, 1)
    end_d = date(2024, 6, 1)
    candles = BacktestEngine.fetch_historical_klines(
        "BTCUSDT",
        "1m",
        start_d,
        end_d,
        use_cache=True,
    )
    assert len(candles) >= 500, "need at least 500 1m bars for this test"
    candles = candles[:500]

    cfg = Config(
        BINANCE_API_KEY=os.environ.get("BINANCE_API_KEY", ""),
        BINANCE_API_SECRET=os.environ.get("BINANCE_API_SECRET", ""),
        MODE="MOCK",
        SYMBOL="BTCUSDT",
        TIMEFRAME="1m",
    )

    engine = BacktestEngine()
    result = engine.replay(candles, cfg)

    # Equity curve must have one point per candle regardless of trade count
    assert len(result.equity_curve) == len(candles)

    # All equity points must be positive (starting capital preserved when flat)
    for _, eq in result.equity_curve:
        assert eq > 0

    # OMS risk limits must never be breached if trades did occur
    assert _RecordingOMS.last is not None
    assert _RecordingOMS.last.max_daily_actions <= cfg.MAX_TRADES_PER_DAY
    assert _RecordingOMS.last.max_trades_in_row <= cfg.MAX_TRADES_IN_ROW

    # Metrics must compute without error even with zero trades
    metrics = compute_metrics(
        result.trades,
        result.equity_curve,
        starting_capital=result.starting_capital,
    )
    assert "total_trades" in metrics
    assert "sharpe_annualized" in metrics
