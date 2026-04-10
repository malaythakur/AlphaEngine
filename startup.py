#!/usr/bin/env python
"""Startup script: run engine and dashboard together."""

import subprocess
import sys
import time
import argparse
from pathlib import Path

def main():
    parser = argparse.ArgumentParser(description="Start crypto trading system with dashboard")
    parser.add_argument("--mode", choices=["MOCK", "LIVE"], default="MOCK", help="Trading mode")
    parser.add_argument("--engine-only", action="store_true", help="Run engine only (no dashboard)")
    parser.add_argument("--dashboard-only", action="store_true", help="Run dashboard only (no engine)")
    parser.add_argument("--engine-port", type=int, default=None, help="Engine port (not used, for reference)")
    parser.add_argument("--dashboard-port", type=int, default=8080, help="Dashboard port")
    parser.add_argument("--dashboard-host", default="127.0.0.1", help="Dashboard host")
    args = parser.parse_args()
    
    root = Path(__file__).resolve().parent
    
    print("=" * 70)
    print("CRYPTO TRADING SYSTEM - STARTUP")
    print("=" * 70)
    print(f"\nMode: {args.mode}")
    print(f"Dashboard: {args.dashboard_host}:{args.dashboard_port}")
    print()
    
    processes = []
    
    try:
        # Start engine
        if not args.dashboard_only:
            print("[1/2] Starting Trading Engine...")
            engine_cmd = [
                sys.executable,
                str(root / "main.py"),
                "--mode", args.mode
            ]
            engine_proc = subprocess.Popen(
                engine_cmd,
                cwd=str(root),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            processes.append(("Engine", engine_proc))
            print(f"      Engine started (PID: {engine_proc.pid})")
            time.sleep(2)  # Give engine time to start
        
        # Start dashboard
        if not args.engine_only:
            print("[2/2] Starting Dashboard...")
            dashboard_cmd = [
                sys.executable,
                "-m", "uvicorn",
                "dashboard.app:app",
                "--host", args.dashboard_host,
                "--port", str(args.dashboard_port),
                "--log-level", "info",
            ]
            dashboard_proc = subprocess.Popen(
                dashboard_cmd,
                cwd=str(root),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            processes.append(("Dashboard", dashboard_proc))
            print(f"      Dashboard started (PID: {dashboard_proc.pid})")
            time.sleep(1)
        
        print("\n" + "=" * 70)
        print("SYSTEM RUNNING")
        print("=" * 70)
        if not args.engine_only:
            print(f"\nDashboard: http://{args.dashboard_host}:{args.dashboard_port}")
        print("\nPress Ctrl+C to stop all services...")
        print()
        
        # Wait for processes
        while True:
            for name, proc in processes:
                if proc.poll() is not None:
                    print(f"\n[ERROR] {name} process exited with code {proc.returncode}")
                    raise RuntimeError(f"{name} crashed")
            time.sleep(1)
    
    except KeyboardInterrupt:
        print("\n\nShutting down...")
        for name, proc in processes:
            print(f"  Stopping {name}...")
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                print(f"    Force killing {name}...")
                proc.kill()
        print("  Done")
    
    except Exception as e:
        print(f"\n[ERROR] {e}")
        for name, proc in processes:
            proc.kill()
        sys.exit(1)

if __name__ == "__main__":
    main()
