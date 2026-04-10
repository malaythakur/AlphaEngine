#!/usr/bin/env python
"""Quick system health check."""

import sys
from datetime import datetime

print("=" * 60)
print("CRYPTO TRADING SYSTEM - HEALTH CHECK")
print("=" * 60)

# Test 1: Config
print("\n[1/5] Testing Configuration...")
try:
    from config import get_config
    cfg = get_config()
    print(f"  [OK] Symbol: {cfg.SYMBOL}")
    print(f"  [OK] Mode: {cfg.MODE}")
    print(f"  [OK] Strategy: {cfg.STRATEGY_NAME}")
    print(f"  [OK] Max trades/day: {cfg.MAX_TRADES_PER_DAY}")
    print(f"  [OK] OBI_LONG_THRESHOLD: {cfg.OBI_LONG_THRESHOLD}")
except Exception as e:
    print(f"  [FAIL] {e}")
    sys.exit(1)

# Test 2: Binance WebSocket
print("\n[2/5] Testing Binance WebSocket...")
try:
    from binance.ws.streams import ThreadedWebsocketManager
    print(f"  [OK] Binance WebSocket library available")
    print(f"  [OK] Will connect on engine start")
except Exception as e:
    print(f"  [FAIL] {e}")
    sys.exit(1)

# Test 3: OMS
print("\n[3/5] Testing Order Management System...")
try:
    from oms import OMS
    oms = OMS(config=cfg)
    print(f"  [OK] OMS initialized")
    print(f"  [OK] Daily trades used: {oms.get_daily_trade_count()}")
    print(f"  [OK] Open positions: {len(oms.get_open_positions())}")
except Exception as e:
    print(f"  [FAIL] {e}")
    sys.exit(1)

# Test 4: Strategy
print("\n[4/5] Testing Strategy02...")
try:
    from strategies.strategy_02 import Strategy02
    strat = Strategy02(config=cfg)
    print(f"  [OK] Strategy02 initialized")
    snap = strat.get_microstructure_snapshot()
    if snap:
        print(f"  [OK] Microstructure snapshot available")
        print(f"       OBI: {snap.obi:.4f}")
        print(f"       Delta: {snap.delta:.4f}")
    else:
        print(f"  [WARN] No microstructure data yet (normal on startup)")
except Exception as e:
    print(f"  [FAIL] {e}")
    sys.exit(1)

# Test 5: Engine
print("\n[5/5] Testing Trading Engine...")
try:
    from engine import TradingEngine
    engine = TradingEngine(cfg)
    print(f"  [OK] TradingEngine initialized")
    print(f"  [OK] Executor: {'PaperExecutor' if cfg.MODE == 'MOCK' else 'LiveExecutor'}")
except Exception as e:
    print(f"  [FAIL] {e}")
    sys.exit(1)

print("\n" + "=" * 60)
print("SUCCESS: ALL SYSTEMS OPERATIONAL")
print("=" * 60)
print(f"\nTimestamp: {datetime.utcnow().isoformat()}Z")
print("Ready to start: python main.py --mode MOCK")
print("\nCurrent Settings:")
print(f"  - OBI_LONG_THRESHOLD: {cfg.OBI_LONG_THRESHOLD}")
print(f"  - OBI_SHORT_THRESHOLD: {cfg.OBI_SHORT_THRESHOLD}")
print(f"  - MAX_TRADES_PER_DAY: {cfg.MAX_TRADES_PER_DAY}")
print(f"  - OBI_ATR_MULTIPLIER: {cfg.OBI_ATR_MULTIPLIER}")
print(f"  - OBI_TP_ATR_MULTIPLIER: {cfg.OBI_TP_ATR_MULTIPLIER}")
