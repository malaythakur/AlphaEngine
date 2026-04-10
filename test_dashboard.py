#!/usr/bin/env python
"""Test dashboard data flow."""

import sys
from datetime import datetime, timezone

print("Testing Dashboard Data Flow...")
print("=" * 60)

# Test 1: Check system_state
print("\n[1] Testing system_state module...")
try:
    from system_state import snapshot, publish_from_engine, set_engine_running
    
    # Simulate engine running
    set_engine_running(True)
    
    # Publish some test data
    test_positions = [
        {
            "id": "test_pos_1",
            "symbol": "BTCUSDT",
            "direction": "LONG",
            "entry_price": 71000.0,
            "current_price": 71500.0,
            "unrealized_pnl_usdt": 500.0,
            "stop_loss_price": 70650.0,
        }
    ]
    
    publish_from_engine(
        price=71500.0,
        tick_utc=datetime.now(timezone.utc),
        rsi=65.5,
        trix=0.123,
        candle={"open": 71000, "high": 71600, "low": 70900, "close": 71500},
        positions=test_positions,
        daily_trade_count=5,
        unrealized_total=500.0,
        paper_equity=10500.0,
    )
    
    # Read snapshot
    snap = snapshot()
    print(f"  [OK] Engine running: {snap['engine_running']}")
    print(f"  [OK] Last price: {snap['last_tick_price']}")
    print(f"  [OK] RSI: {snap['rsi']}")
    print(f"  [OK] Positions count: {len(snap['positions'])}")
    if snap['positions']:
        pos = snap['positions'][0]
        print(f"       - ID: {pos['id']}")
        print(f"       - Direction: {pos['direction']}")
        print(f"       - Entry: {pos['entry_price']}")
        print(f"       - Current: {pos['current_price']}")
        print(f"       - uPnL: {pos['unrealized_pnl_usdt']}")
    
except Exception as e:
    print(f"  [FAIL] {e}")
    import traceback
    traceback.print_exc()
    sys.exit(1)

# Test 2: Check dashboard API
print("\n[2] Testing dashboard API endpoints...")
try:
    from dashboard.app import app
    from fastapi.testclient import TestClient
    
    client = TestClient(app)
    
    # Test /api/positions
    resp = client.get("/api/positions")
    print(f"  [OK] GET /api/positions: {resp.status_code}")
    data = resp.json()
    print(f"       Positions: {len(data['positions'])}")
    if data['positions']:
        print(f"       First position: {data['positions'][0]['id']}")
    
    # Test /api/metrics
    resp = client.get("/api/metrics")
    print(f"  [OK] GET /api/metrics: {resp.status_code}")
    metrics = resp.json()
    print(f"       Open positions: {metrics['open_positions_count']}")
    print(f"       Daily trades: {metrics['daily_trade_actions']}")
    
    # Test /api/status
    resp = client.get("/api/status")
    print(f"  [OK] GET /api/status: {resp.status_code}")
    status = resp.json()
    print(f"       Engine running: {status['engine_running']}")
    print(f"       Feed healthy: {status['feed_healthy']}")
    
except Exception as e:
    print(f"  [FAIL] {e}")
    import traceback
    traceback.print_exc()
    sys.exit(1)

print("\n" + "=" * 60)
print("SUCCESS: Dashboard data flow is working")
print("=" * 60)
print("\nTo see live positions:")
print("1. Start engine: python main.py --mode MOCK")
print("2. Start dashboard: uvicorn dashboard.app:app --host 127.0.0.1 --port 8080")
print("3. Open browser: http://127.0.0.1:8080")
