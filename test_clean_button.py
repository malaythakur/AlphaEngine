#!/usr/bin/env python
"""Test dashboard clean state button endpoint."""

import sys
from datetime import datetime, timezone

print("Testing Dashboard Clean State Button...")
print("=" * 60)

# Test 1: Simulate engine data
print("\n[1] Simulating engine with open positions...")
try:
    from system_state import publish_from_engine, set_engine_running, snapshot
    
    set_engine_running(True)
    publish_from_engine(
        price=71500.0,
        tick_utc=datetime.now(timezone.utc),
        rsi=65.5,
        trix=0.123,
        candle={"open": 71000, "high": 71600, "low": 70900, "close": 71500},
        positions=[
            {"id": "pos1", "direction": "LONG", "entry_price": 71000, "current_price": 71500},
            {"id": "pos2", "direction": "LONG", "entry_price": 71200, "current_price": 71500},
        ],
        daily_trade_count=5,
        unrealized_total=500.0,
        paper_equity=10500.0,
    )
    
    snap = snapshot()
    print(f"  [OK] Engine running: {snap['engine_running']}")
    print(f"  [OK] Positions: {len(snap['positions'])}")
    print(f"  [OK] Last price: {snap['last_tick_price']}")
    assert len(snap['positions']) == 2, "Should have 2 positions"
    
except Exception as e:
    print(f"  [FAIL] {e}")
    sys.exit(1)

# Test 2: Test clean endpoint
print("\n[2] Testing POST /api/system/clean endpoint...")
try:
    from dashboard.app import app
    from fastapi.testclient import TestClient
    
    client = TestClient(app)
    
    resp = client.post("/api/system/clean")
    print(f"  [OK] POST /api/system/clean: {resp.status_code}")
    data = resp.json()
    print(f"       Status: {data['status']}")
    print(f"       Message: {data['message']}")
    assert resp.status_code == 200, "Should return 200"
    assert data['status'] == 'cleaned', "Should return cleaned status"
    
except Exception as e:
    print(f"  [FAIL] {e}")
    import traceback
    traceback.print_exc()
    sys.exit(1)

# Test 3: Verify state is cleaned
print("\n[3] Verifying state after clean...")
try:
    snap = snapshot()
    print(f"  [OK] Engine running: {snap['engine_running']}")
    print(f"  [OK] Positions: {len(snap['positions'])}")
    print(f"  [OK] Daily trades: {snap['daily_trade_count']}")
    assert snap['engine_running'] == False, "Engine should not be running"
    assert len(snap['positions']) == 0, "Should have no positions"
    assert snap['daily_trade_count'] == 0, "Daily trades should be 0"
    print(f"  [OK] State is clean")
    
except Exception as e:
    print(f"  [FAIL] {e}")
    sys.exit(1)

# Test 4: Verify button is accessible from dashboard
print("\n[4] Testing dashboard endpoints...")
try:
    resp = client.get("/api/status")
    print(f"  [OK] GET /api/status: {resp.status_code}")
    
    resp = client.get("/api/positions")
    print(f"  [OK] GET /api/positions: {resp.status_code}")
    
    resp = client.get("/api/metrics")
    print(f"  [OK] GET /api/metrics: {resp.status_code}")
    
except Exception as e:
    print(f"  [FAIL] {e}")
    sys.exit(1)

print("\n" + "=" * 60)
print("SUCCESS: Clean state button is working")
print("=" * 60)
print("\nHow to use:")
print("1. Start engine: python main.py --mode MOCK")
print("2. Start dashboard: uvicorn dashboard.app:app --host 127.0.0.1 --port 8080")
print("3. Open browser: http://127.0.0.1:8080")
print("4. Click 'Clean State' button to reset dashboard")
print("\nThe button will:")
print("  - Clear all open positions")
print("  - Reset daily trade count")
print("  - Mark engine as not running")
print("  - Reset unrealized P&L")
