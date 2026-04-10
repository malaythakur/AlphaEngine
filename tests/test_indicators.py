"""Indicator tests: streaming vs series, cross detector, TradingView spot-check prints."""

from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import pytest

from config import Config
from indicators import CrossDetector, RSIIndicator, TRIXIndicator

# 100 fixed BTCUSDT-style closes (synthetic but stable) for manual TradingView comparison.
BTC_100: list[float] = [
    43250.12,
    43180.44,
    43290.01,
    43355.67,
    43210.33,
    43105.88,
    43020.15,
    42980.00,
    43120.50,
    43240.00,
    43310.25,
    43285.60,
    43395.00,
    43450.75,
    43390.10,
    43420.33,
    43500.00,
    43460.50,
    43380.20,
    43290.90,
    43200.00,
    43150.25,
    43210.00,
    43300.50,
    43380.00,
    43420.00,
    43350.75,
    43280.40,
    43210.10,
    43140.00,
    43080.50,
    43120.00,
    43200.25,
    43290.00,
    43360.00,
    43410.50,
    43370.00,
    43320.33,
    43270.00,
    43220.50,
    43180.00,
    43230.00,
    43290.50,
    43340.00,
    43390.25,
    43430.00,
    43390.50,
    43340.00,
    43290.75,
    43250.00,
    43210.25,
    43170.00,
    43220.50,
    43280.00,
    43330.00,
    43380.50,
    43420.00,
    43380.00,
    43330.25,
    43290.00,
    43250.50,
    43210.00,
    43170.25,
    43220.00,
    43270.50,
    43320.00,
    43370.00,
    43410.25,
    43370.00,
    43320.50,
    43280.00,
    43240.25,
    43200.00,
    43160.50,
    43210.00,
    43260.00,
    43310.00,
    43360.25,
    43400.00,
    43360.50,
    43320.00,
    43280.25,
    43240.00,
    43200.50,
    43170.00,
    43210.25,
    43250.00,
    43290.00,
    43330.00,
    43370.25,
    43400.00,
    43370.00,
    43330.50,
    43300.00,
    43270.25,
    43240.00,
    43210.00,
    43190.50,
    43220.00,
    43250.00,
]


def test_rsi_trix_stream_matches_series() -> None:
    rsi = RSIIndicator()
    trix = TRIXIndicator()
    rsi_stream: list[float | None] = []
    trix_stream: list[float | None] = []
    for p in BTC_100:
        rsi_stream.append(rsi.update(p))
        trix_stream.append(trix.update(p))
    rsi_batch = RSIIndicator.calculate_series(BTC_100)
    trix_batch = TRIXIndicator.calculate_series(BTC_100)
    assert rsi_stream == rsi_batch
    assert trix_stream == trix_batch


def test_crossed_above_below_known_sequence() -> None:
    seq = [10.0, 9.5, 10.2, 10.0, 9.8, 11.0]
    level = 10.0
    crosses_up = [
        CrossDetector.crossed_above(seq[i], seq[i + 1], level) for i in range(len(seq) - 1)
    ]
    crosses_down = [
        CrossDetector.crossed_below(seq[i], seq[i + 1], level) for i in range(len(seq) - 1)
    ]
    assert crosses_up == [False, True, False, False, True]
    assert crosses_down == [True, False, False, True, False]


def test_crossed_at_level_edge_cases() -> None:
    assert CrossDetector.crossed_above(9.9, 10.01, 10.0) is True
    assert CrossDetector.crossed_above(10.0, 10.01, 10.0) is True
    assert CrossDetector.crossed_above(10.01, 10.0, 10.0) is False
    assert CrossDetector.crossed_below(10.01, 9.99, 10.0) is True
    assert CrossDetector.crossed_below(10.0, 9.99, 10.0) is True
    assert CrossDetector.crossed_below(9.99, 10.0, 10.0) is False


def test_defaults_use_config_lengths() -> None:
    cfg = Config()
    r = RSIIndicator()
    t = TRIXIndicator()
    assert r._len == cfg.RSI_LEN
    assert t._len == cfg.TRIX_LEN


def test_print_rsi_trix_every_five_bars(capsys: pytest.CaptureFixture[str]) -> None:
    """Print every 5 bars for TradingView verification (run: pytest -s)."""
    rsi = RSIIndicator()
    trix = TRIXIndicator()
    for i, p in enumerate(BTC_100, start=1):
        rv = rsi.update(p)
        tv = trix.update(p)
        if i % 5 == 0:
            print(f"bar={i:3d} price={p:12.2f} RSI={rv!s:>8} TRIX={tv!s:>12}")
    captured = capsys.readouterr()
    lines = [ln for ln in captured.out.strip().splitlines() if ln.strip()]
    assert len(lines) == 20


if __name__ == "__main__":
    rsi = RSIIndicator()
    trix = TRIXIndicator()
    for i, p in enumerate(BTC_100, start=1):
        rv = rsi.update(p)
        tv = trix.update(p)
        if i % 5 == 0:
            print(f"bar={i:3d} price={p:12.2f} RSI={rv!s:>8} TRIX={tv!s:>12}")
