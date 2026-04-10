"""Order book snapshot model for microstructure strategy."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Tuple

PriceLevel = Tuple[float, float]  # (price, quantity)


@dataclass
class OrderBookSnapshot:
    """Top-N bid/ask levels from a depth update."""

    timestamp: datetime
    bids: List[PriceLevel] = field(default_factory=list)  # sorted desc
    asks: List[PriceLevel] = field(default_factory=list)  # sorted asc

    @property
    def best_bid(self) -> float:
        return self.bids[0][0] if self.bids else 0.0

    @property
    def best_ask(self) -> float:
        return self.asks[0][0] if self.asks else 0.0

    @property
    def mid_price(self) -> float:
        if not self.bids or not self.asks:
            return 0.0
        return (self.best_bid + self.best_ask) / 2.0

    @property
    def spread(self) -> float:
        if not self.bids or not self.asks:
            return 0.0
        return self.best_ask - self.best_bid

    @property
    def spread_pct(self) -> float:
        mid = self.mid_price
        return (self.spread / mid * 100.0) if mid else 0.0

    def bid_volume(self, levels: int = 10) -> float:
        return sum(q for _, q in self.bids[:levels])

    def ask_volume(self, levels: int = 10) -> float:
        return sum(q for _, q in self.asks[:levels])
