"""FastAPI dashboard: REST + WebSocket for live trading system monitoring."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, List

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from loguru import logger

from config import get_config
from models.trade import Trade
from system_state import snapshot as live_snapshot
from trade_db import DEFAULT_SQLITE_PATH, TradeDB

_ROOT = Path(__file__).resolve().parent.parent


def _session_end_minutes(spec: str) -> int:
    parts = spec.strip().split(":")
    if len(parts) != 2:
        return 23 * 60 + 55
    return int(parts[0]) * 60 + int(parts[1])


def session_active_now(session_end_utc: str) -> bool:
    end_mins = _session_end_minutes(session_end_utc)
    now = datetime.now(timezone.utc)
    cur = now.hour * 60 + now.minute + now.second / 60.0
    return cur < float(end_mins)


def feed_healthy(snap: dict[str, Any]) -> bool:
    if not snap.get("engine_running"):
        return False
    ts_s = snap.get("last_tick_utc")
    if not ts_s:
        return False
    try:
        t = datetime.fromisoformat(ts_s.replace("Z", "+00:00"))
        if t.tzinfo is None:
            t = t.replace(tzinfo=timezone.utc)
        age = (datetime.now(timezone.utc) - t.astimezone(timezone.utc)).total_seconds()
        return age < 45.0
    except Exception:
        return False


def _max_drawdown_today(trades: List[Trade]) -> float:
    if not trades:
        return 0.0
    ordered = sorted(trades, key=lambda t: t.exit_time)
    cum = 0.0
    peak = 0.0
    max_dd = 0.0
    for t in ordered:
        cum += float(t.final_pnl_usdt)
        peak = max(peak, cum)
        max_dd = max(max_dd, peak - cum)
    return float(max_dd)


def _db() -> TradeDB:
    cfg = get_config()
    logger.debug("Creating TradeDB instance for strategy: {}", cfg.STRATEGY_NAME)
    return TradeDB(DEFAULT_SQLITE_PATH, strategy_name=cfg.STRATEGY_NAME)


app = FastAPI(title="Crypto Live Dashboard", version="1.0.0")


@app.get("/")
async def index() -> FileResponse:
    logger.debug("Serving index.html")
    return FileResponse(_ROOT / "dashboard" / "templates" / "index.html")


@app.get("/favicon.ico")
async def favicon() -> dict:
    logger.debug("Favicon request")
    return {"status": "ok"}


@app.get("/api/status")
async def api_status() -> dict[str, Any]:
    logger.debug("API: /api/status called")
    try:
        cfg = get_config()
        snap = live_snapshot()
        result = {
            "engine_running": bool(snap["engine_running"]),
            "mode": cfg.MODE,
            "symbol": cfg.SYMBOL,
            "timeframe": cfg.TIMEFRAME,
            "strategy_name": cfg.STRATEGY_NAME,
            "session_active": session_active_now(cfg.SESSION_END_UTC),
            "feed_healthy": feed_healthy(snap),
        }
        logger.debug("API: /api/status result: {}", result)
        return result
    except Exception as e:
        logger.error("API: /api/status error: {}", e, exc_info=True)
        raise


@app.post("/api/system/clean")
async def api_system_clean() -> dict[str, Any]:
    """Clean system state (reset positions, prices, indicators)."""
    logger.info("API: /api/system/clean called - starting cleanup")
    try:
        from system_cleaner import clean_system_state
        logger.debug("Calling clean_system_state()")
        clean_system_state()
        logger.info("API: /api/system/clean completed successfully")
        return {"status": "cleaned", "message": "System state reset to clean slate"}
    except Exception as e:
        logger.error("API: /api/system/clean error: {}", e, exc_info=True)
        raise


@app.get("/api/positions")
async def api_positions() -> dict[str, Any]:
    logger.debug("API: /api/positions called")
    try:
        snap = live_snapshot()
        result = {"positions": snap["positions"], "last_price": snap["last_tick_price"]}
        logger.debug("API: /api/positions returned {} positions", len(snap["positions"]))
        return result
    except Exception as e:
        logger.error("API: /api/positions error: {}", e, exc_info=True)
        raise


@app.get("/api/trades/today")
async def api_trades_today() -> dict[str, Any]:
    logger.debug("API: /api/trades/today called")
    try:
        cfg = get_config()
        db = _db()
        trades = db.get_trades_today(cfg.MODE)
        logger.debug("API: /api/trades/today fetched {} trades", len(trades))
        out = []
        for t in trades:
            out.append(
                {
                    "id": t.id,
                    "symbol": t.symbol,
                    "direction": t.direction,
                    "entry_price": t.entry_price,
                    "exit_price": t.exit_price,
                    "entry_time": _ensure_iso(t.entry_time),
                    "exit_time": _ensure_iso(t.exit_time),
                    "qty": t.qty,
                    "pnl_usdt": t.final_pnl_usdt,
                    "pnl_pct": t.final_pnl_pct,
                    "duration_seconds": t.duration_seconds,
                    "entry_reason": t.entry_reason,
                    "exit_reason": t.exit_reason,
                }
            )
        logger.debug("API: /api/trades/today returning {} trades", len(out))
        return {"trades": out}
    except Exception as e:
        logger.error("API: /api/trades/today error: {}", e, exc_info=True)
        raise


@app.get("/api/metrics")
async def api_metrics() -> dict[str, Any]:
    logger.debug("API: /api/metrics called")
    try:
        result = _metrics_payload()
        logger.debug("API: /api/metrics completed")
        return result
    except Exception as e:
        logger.error("API: /api/metrics error: {}", e, exc_info=True)
        raise


@app.get("/api/signals/recent")
async def api_signals_recent() -> dict[str, Any]:
    logger.debug("API: /api/signals/recent called")
    try:
        db = _db()
        rows = db.get_recent_signals(20)
        logger.debug("API: /api/signals/recent fetched {} signals", len(rows))
        out = []
        for r in rows:
            executed = bool(r.was_executed)
            status = "executed" if executed else "blocked"
            reason = ""
            if executed:
                reason = "filled"
            else:
                reason = (r.blocked_reason or "").strip() or "blocked"
            out.append(
                {
                    "time": r.timestamp.astimezone(timezone.utc).isoformat(),
                    "direction": r.direction,
                    "reason": r.reason,
                    "price": float(r.price_at_signal),
                    "rsi": r.rsi_value,
                    "trix": r.trix_value,
                    "status": status,
                    "detail": reason,
                }
            )
        logger.debug("API: /api/signals/recent returning {} signals", len(out))
        return {"signals": out}
    except Exception as e:
        logger.error("API: /api/signals/recent error: {}", e, exc_info=True)
        raise


@app.get("/api/indicators/latest")
async def api_indicators_latest() -> dict[str, Any]:
    logger.debug("API: /api/indicators/latest called")
    try:
        snap = live_snapshot()
        c = snap.get("last_candle")
        result = {
            "rsi": snap.get("rsi"),
            "trix": snap.get("trix"),
            "candle": c,
            "last_price": snap.get("last_tick_price"),
        }
        logger.debug("API: /api/indicators/latest result: rsi={}, trix={}, price={}", 
                    result["rsi"], result["trix"], result["last_price"])
        return result
    except Exception as e:
        logger.error("API: /api/indicators/latest error: {}", e, exc_info=True)
        raise


@app.get("/api/equity")
async def api_equity() -> dict[str, Any]:
    logger.debug("API: /api/equity called")
    try:
        cfg = get_config()
        db = _db()
        pts = db.get_equity_curve_last_days(cfg.MODE, 7)
        logger.debug("API: /api/equity fetched {} points", len(pts))
        return {
            "points": [
                {
                    "t": p["timestamp"].astimezone(timezone.utc).isoformat(),
                    "cumulative_pnl": float(p["cumulative_pnl"]),
                }
                for p in pts
            ],
            "starting_capital": float(cfg.PAPER_STARTING_CAPITAL),
        }
    except Exception as e:
        logger.error("API: /api/equity error: {}", e, exc_info=True)
        raise


def _ensure_iso(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


def _metrics_payload() -> dict[str, Any]:
    logger.debug("Computing metrics payload")
    try:
        cfg = get_config()
        snap = live_snapshot()
        db = _db()
        trades = db.get_trades_today(cfg.MODE)
        logger.debug("Metrics: fetched {} trades for today", len(trades))
        
        n = len(trades)
        total = sum(t.final_pnl_usdt for t in trades)
        wins = [t for t in trades if t.final_pnl_usdt > 0.0]
        losses = [t for t in trades if t.final_pnl_usdt < 0.0]
        win_rate = (len(wins) / n) if n else 0.0
        max_dd = _max_drawdown_today(trades)
        sum_win = sum(t.final_pnl_usdt for t in wins)
        sum_loss = sum(t.final_pnl_usdt for t in losses)
        profit_factor = (sum_win / abs(sum_loss)) if sum_loss < 0.0 else (float("inf") if sum_win > 0.0 else 0.0)
        avg_win = sum_win / len(wins) if wins else 0.0
        avg_loss = sum_loss / len(losses) if losses else 0.0
        largest_win = max((t.final_pnl_usdt for t in wins), default=0.0)
        largest_loss = min((t.final_pnl_usdt for t in losses), default=0.0)
        avg_dur = sum(t.duration_seconds for t in trades) / n if n else 0.0
        daily_actions = int(snap["daily_trade_count"]) if snap["engine_running"] else 2 * n
        remaining = max(0, int(cfg.MAX_TRADES_PER_DAY) - daily_actions)
        open_n = len(snap["positions"]) if snap["engine_running"] else 0
        entry_counts: dict[str, int] = {}
        exit_counts: dict[str, int] = {}
        for t in trades:
            entry_counts[t.entry_reason] = entry_counts.get(t.entry_reason, 0) + 1
            exit_counts[t.exit_reason] = exit_counts.get(t.exit_reason, 0) + 1
        
        logger.debug("Metrics: total_pnl={}, win_rate={:.1%}, trades={}, open={}, daily_actions={}/{}",
                    total, win_rate, n, open_n, daily_actions, cfg.MAX_TRADES_PER_DAY)
        
        return {
            "total_pnl_today": total,
            "win_rate": win_rate,
            "trades_count_today": n,
            "max_drawdown_today": max_dd,
            "open_positions_count": open_n,
            "trades_remaining": remaining,
            "daily_trade_actions": daily_actions,
            "max_trades_per_day": int(cfg.MAX_TRADES_PER_DAY),
            "profit_factor": profit_factor if profit_factor != float("inf") else 999.0,
            "avg_win": avg_win,
            "avg_loss": avg_loss,
            "largest_win": largest_win,
            "largest_loss": largest_loss,
            "avg_trade_duration_s": avg_dur,
            "entry_reason_counts": entry_counts,
            "exit_reason_counts": exit_counts,
        }
    except Exception as e:
        logger.error("Metrics computation error: {}", e, exc_info=True)
        raise


@app.websocket("/ws/live")
async def ws_live(websocket: WebSocket) -> None:
    logger.info("WebSocket: client connecting")
    await websocket.accept()
    logger.info("WebSocket: client accepted")
    try:
        while True:
            await asyncio.sleep(2.0)
            try:
                snap = live_snapshot()
                cfg = get_config()
                payload = {
                    "price": snap["last_tick_price"],
                    "last_tick_utc": snap["last_tick_utc"],
                    "unrealized_pnl_total": snap["unrealized_total"],
                    "rsi": snap["rsi"],
                    "trix": snap["trix"],
                    "candle": snap["last_candle"],
                    "positions": snap["positions"],
                    "engine_running": snap["engine_running"],
                    "paper_equity": snap["paper_equity"],
                    "micro": snap.get("micro"),
                    "mode": cfg.MODE,
                    "symbol": cfg.SYMBOL,
                    "session_active": session_active_now(cfg.SESSION_END_UTC),
                    "feed_healthy": feed_healthy(snap),
                    "metrics": _metrics_payload(),
                }
                logger.debug("WebSocket: sending payload with {} positions", len(payload["positions"]))
                await websocket.send_json(payload)
            except Exception as e:
                logger.error("WebSocket: error sending payload: {}", e, exc_info=True)
                raise
    except WebSocketDisconnect:
        logger.info("WebSocket: client disconnected")
        return
    except Exception as e:
        logger.error("WebSocket: error: {}", e, exc_info=True)
        return


def create_app() -> FastAPI:
    return app


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("dashboard.app:app", host="127.0.0.1", port=8000, reload=False)
