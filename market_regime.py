"""Market regime detection (trending vs ranging)."""

from __future__ import annotations

from enum import Enum
from typing import Optional

from loguru import logger


class MarketRegime(Enum):
    """Market regime classification."""
    TRENDING_UP = "TRENDING_UP"
    TRENDING_DOWN = "TRENDING_DOWN"
    RANGING = "RANGING"
    UNKNOWN = "UNKNOWN"


class MarketRegimeDetector:
    """Detect market regime using simple indicators."""

    def __init__(self, lookback: int = 20) -> None:
        """Initialize detector.
        
        Args:
            lookback: Number of candles to analyze
        """
        self._lookback = lookback
        self._prices: list[float] = []

    def update(self, price: float) -> None:
        """Update with new price."""
        self._prices.append(price)
        if len(self._prices) > self._lookback * 2:
            self._prices.pop(0)

    def detect(self) -> MarketRegime:
        """Detect current market regime.
        
        Returns:
            MarketRegime enum
        """
        if len(self._prices) < self._lookback:
            return MarketRegime.UNKNOWN

        recent = self._prices[-self._lookback:]
        
        # Calculate trend using simple linear regression
        trend = self._calculate_trend(recent)
        
        # Calculate volatility (range / average)
        high = max(recent)
        low = min(recent)
        avg = sum(recent) / len(recent)
        volatility = (high - low) / avg if avg > 0 else 0
        
        # Classify
        if abs(trend) > 0.001:  # Strong trend
            if trend > 0:
                regime = MarketRegime.TRENDING_UP
            else:
                regime = MarketRegime.TRENDING_DOWN
        elif volatility < 0.01:  # Low volatility
            regime = MarketRegime.RANGING
        else:
            regime = MarketRegime.RANGING

        logger.debug(
            "MarketRegime | regime={} | trend={:.6f} | volatility={:.4f}",
            regime.value,
            trend,
            volatility,
        )

        return regime

    @staticmethod
    def _calculate_trend(prices: list[float]) -> float:
        """Calculate trend using simple linear regression.
        
        Returns:
            Slope of the trend line (positive = up, negative = down)
        """
        if len(prices) < 2:
            return 0.0

        n = len(prices)
        x_mean = (n - 1) / 2.0
        y_mean = sum(prices) / n

        numerator = sum((i - x_mean) * (prices[i] - y_mean) for i in range(n))
        denominator = sum((i - x_mean) ** 2 for i in range(n))

        if denominator == 0:
            return 0.0

        slope = numerator / denominator
        return slope / prices[-1] if prices[-1] > 0 else 0.0  # Normalize by price

    def get_strategy_adjustment(self, regime: MarketRegime) -> dict:
        """Get strategy parameter adjustments for regime.
        
        Returns:
            Dict of parameter adjustments
        """
        if regime == MarketRegime.TRENDING_UP:
            return {
                "tp_multiplier": 1.2,  # Increase TP in trends
                "sl_multiplier": 0.8,  # Tighten SL in trends
                "entry_threshold": 0.6,  # Higher OBI threshold
            }
        elif regime == MarketRegime.TRENDING_DOWN:
            return {
                "tp_multiplier": 0.8,  # Decrease TP (harder to profit)
                "sl_multiplier": 1.2,  # Widen SL
                "entry_threshold": 0.7,  # Much higher threshold
            }
        else:  # RANGING
            return {
                "tp_multiplier": 1.0,  # Normal TP
                "sl_multiplier": 1.0,  # Normal SL
                "entry_threshold": 0.55,  # Normal threshold
            }
