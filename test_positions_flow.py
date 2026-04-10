#!/usr/bin/env python
"""Quick test: verify positions flow from engine → system_state → dashboard."""

from datetime import datetime, timezone
from config import settings
from models.position import Position
from system_state import publish_from_engine, snapshot

# Create a fake open position
pos = Position(
    id="test-pos-1",
    symbol="BTCUSDT",
    direction="LONG",
    entry_price=70000.0,
    qty=0.01,
    entry_time=datetime.now(timezone.utc),
    status="OPEN",
    entry_reason="OBI_LONG",
    stop_loss_price=69650.0,
    trailing_active=False,
    trailing_high_water=70000.0,
    mark_price=70100.0,
)

# Build position dict like engine does
pnl_pct = ((70100.0 - 70000.0) / 70000.0) * 100.0
pos_dict = {
    "id": pos.id,
    "symbol": pos.symbol,
    "direction": pos.direction,
    "entry_price": float(pos.entry_price),
    "current_price": 70100.0,
    "unrealized_pnl_usdt": float((70100.0 - 70000.0) * 0.01),
    "pnl_pct": pnl_pct,
    "stop_loss_price": float(pos.stop_loss_price),
    "entry_reason": pos.entry_reason or "",
}

print("=== Publishing position to system_state ===")
print(f"Position dict: {pos_dict}")

# Publish like engine does
publish_from_engine(
    price=70100.0,
    tick_utc=datetime.now(timezone.utc),
    rsi=None,
    trix=None,
    candle=None,
    positions=[pos_dict],
    daily_trade_count=1,
    unrealized_total=1.0,
    paper_equity=10001.0,
)

# Get snapshot like dashboard does
snap = snapshot()
print("\n=== Snapshot from system_state ===")
print(f"Positions in snapshot: {snap['positions']}")
print(f"Number of positions: {len(snap['positions'])}")

if snap['positions']:
    p = snap['positions'][0]
    print(f"\nFirst position details:")
    print(f"  Direction: {p.get('direction')}")
    print(f"  Entry reason: {p.get('entry_reason')}")
    print(f"  Entry price: {p.get('entry_price')}")
    print(f"  Current price: {p.get('current_price')}")
    print(f"  uPnL USDT: {p.get('unrealized_pnl_usdt')}")
    print(f"  uPnL %: {p.get('pnl_pct')}")
    print(f"  SL: {p.get('stop_loss_price')}")
else:
    print("ERROR: No positions in snapshot!")
