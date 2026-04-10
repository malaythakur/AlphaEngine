"""Central configuration for the crypto trading system.

Every module should import settings from this file only.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

try:
    # Pydantic v2 settings package (preferred).
    from pydantic_settings import BaseSettings, SettingsConfigDict

    _HAS_PYDANTIC_SETTINGS = True
except Exception:  # pragma: no cover - fallback for minimal environments
    _HAS_PYDANTIC_SETTINGS = False
    SettingsConfigDict = None  # type: ignore[assignment]

if not _HAS_PYDANTIC_SETTINGS:
    try:
        # Pydantic v1 fallback.
        from pydantic import BaseSettings  # type: ignore[no-redef]
    except Exception as exc:  # pragma: no cover
        raise RuntimeError(
            "Pydantic settings are required. Install pydantic-settings or pydantic."
        ) from exc


class Config(BaseSettings):
    """Single source of truth for runtime settings."""

    # Binance credentials
    BINANCE_API_KEY: str = ""
    BINANCE_API_SECRET: str = ""

    # Runtime mode
    MODE: Literal["MOCK", "LIVE"] = "MOCK"

    # Strategy label persisted on trades and signals
    STRATEGY_NAME: str = "strategy_02"

    # Market selection
    SYMBOL: str = "BTCUSDT"
    TIMEFRAME: Literal["1m", "2m", "3m"] = "1m"

    # Paper trading (MOCK executor)
    PAPER_STARTING_CAPITAL: float = 10_000.0

    # Risk and execution constraints
    MAX_TRADES_IN_ROW: int = 5
    MAX_OPEN_POSITIONS: int = 5
    MAX_TRADES_PER_DAY: int = 100
    MAX_DAILY_LOSS_PCT: float = 2.0  # Stop trading if daily loss > 2% of capital
    MAX_CONSECUTIVE_LOSSES: int = 3  # Stop trading after 3 consecutive losses
    TRADE_QTY: float = 0.01
    # Position sizing
    USE_VOLATILITY_SIZING: bool = True  # Scale position size by ATR
    BASE_ATR_FOR_SIZING: float = 10.0  # Reference ATR (USD) for base position size
    MIN_POSITION_SIZE: float = 0.001  # Minimum position size (BTC)
    MAX_POSITION_SIZE: float = 0.05  # Maximum position size (BTC)
    SESSION_END_UTC: str = "23:55"
    # Minimum price increment for tick-based profit (LONG_TH / SHORT_TH); set to symbol tick
    TICK_SIZE: float = 0.01

    # Slippage and fees (in basis points; 1 bps = 0.01%)
    SLIPPAGE_BPS: float = 2.0  # market impact slippage (reduced for spot)
    TAKER_FEE_BPS: float = 10.0  # Binance spot taker fee (market order)
    MAKER_FEE_BPS: float = -2.0  # Binance spot maker fee (limit order, negative = rebate)
    USE_LIMIT_ORDERS: bool = True  # Use limit orders to get maker fees instead of taker

    # Signal parameters
    RSI_LEN: int = 15
    RSI_OVERBOUGHT: int = 75
    RSI_OVERSOLD: int = 25
    TRIX_LEN: int = 9

    # Long-side exits
    LONG_SL: float = 0.015  # ATR-based, set by strategy
    LONG_TRAIL: float = 0.025  # Trailing stop distance (ATR multiplier)
    LONG_TH: int = 45  # Ticks to activate trailing
    LONG_TP_ATR_MULT: float = 15.0  # Take profit = entry + ATR * this (increased from 8)
    LONG_BREAKEVEN_TICKS: int = 10  # Move SL to entry after this many ticks profit

    # Short-side exits
    SHORT_SL: float = 0.005
    SHORT_TRAIL: float = 0.0085
    SHORT_TH: int = 60

    # Strategy 02 — Order Book Imbalance scalping (spot LONG only)
    OBI_LEVELS: int = 10              # order book depth levels to sum
    OBI_LONG_THRESHOLD: float = 0.55   # OBI > this → bullish
    OBI_SHORT_THRESHOLD: float = 0.45  # OBI < this → bearish (exit signal)
    OBI_DELTA_WINDOW_S: float = 120.0  # rolling delta window seconds
    OBI_ABSORPTION_WINDOW_S: float = 5.0
    OBI_ABSORPTION_MIN_VOL: float = 0.5  # min BTC sell vol to qualify absorption
    OBI_ABSORPTION_MAX_MOVE_PCT: float = 0.02  # max price move % during absorption
    OBI_MAX_SPREAD_PCT: float = 0.05  # skip trade if spread > this %
    OBI_ATR_MULTIPLIER: float = 1.5   # stop = entry - ATR * multiplier
    OBI_TP_ATR_MULTIPLIER: float = 2.0  # take profit = entry + ATR * multiplier
    OBI_TRAIL_ATR_MULTIPLIER: float = 1.0  # trail distance from highest price since entry
    OBI_MIN_ATR: float = 5.0          # minimum ATR (USD) to trade
    OBI_REQUIRE_ABSORPTION: bool = True  # require absorption confirmation
    OBI_REVERSAL_TICKS: int = 3  # consecutive bearish microstructure ticks before exit
    OBI_MAX_HOLD_SECONDS: int = 180  # force exit stale position after this hold time

    # Strategy 03 — regime + microstructure (spot LONG only)
    S3_EMA_FAST_LEN: int = 9
    S3_EMA_SLOW_LEN: int = 30
    S3_PROFILE: Literal["AUTO", "MOCK", "LIVE", "CUSTOM"] = "AUTO"
    S3_RSI_MIN: float = 52.0
    S3_RSI_MAX: float = 78.0
    S3_TRIX_MIN: float = 0.0
    S3_OBI_LONG_THRESHOLD: float = 0.57
    S3_DELTA_MIN: float = 0.01
    S3_MAX_SPREAD_PCT: float = 0.03
    S3_REQUIRE_ABSORPTION: bool = False
    S3_MIN_ATR: float = 2.0
    S3_CONFIRM_TICKS: int = 2
    S3_COOLDOWN_SECONDS: int = 15
    S3_SL_ATR_MULT: float = 1.4
    S3_TP_ATR_MULT: float = 2.2
    S3_TRAIL_ATR_MULT: float = 1.0
    S3_OBI_EXIT_THRESHOLD: float = 0.46
    S3_DELTA_EXIT_THRESHOLD: float = -0.01
    S3_REVERSAL_TICKS: int = 3
    S3_MAX_HOLD_SECONDS: int = 240

    if _HAS_PYDANTIC_SETTINGS:
        model_config = SettingsConfigDict(
            env_file=".env",
            env_file_encoding="utf-8",
            case_sensitive=True,
            extra="ignore",
        )
    else:
        class Config:
            env_file = ".env"
            env_file_encoding = "utf-8"
            case_sensitive = True


@lru_cache(maxsize=1)
def get_config() -> Config:
    """Return a cached settings instance."""
    return Config()


# Shared singleton for direct imports.
settings = get_config()
