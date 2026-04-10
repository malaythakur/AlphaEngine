"""Performance statistics from closed trades and an equity time series."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Tuple

from models.trade import Trade


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def compute_metrics(
    trades: List[Trade],
    equity_curve: List[Tuple[datetime, float]],
    *,
    starting_capital: float,
) -> Dict[str, Any]:
    """Aggregate backtest / live-closed metrics (UTC calendar day for day stats)."""
    n = len(trades)
    wins = [t for t in trades if t.final_pnl_usdt > 0.0]
    losses = [t for t in trades if t.final_pnl_usdt < 0.0]
    breakeven = n - len(wins) - len(losses)

    sum_win = sum(t.final_pnl_usdt for t in wins)
    sum_loss = sum(t.final_pnl_usdt for t in losses)
    profit_factor = (sum_win / abs(sum_loss)) if sum_loss < 0.0 else float("inf") if sum_win > 0.0 else 0.0

    largest_win = max((t.final_pnl_usdt for t in wins), default=0.0)
    largest_loss = min((t.final_pnl_usdt for t in losses), default=0.0)
    avg_win = sum_win / len(wins) if wins else 0.0
    avg_loss = sum_loss / len(losses) if losses else 0.0

    total_pnl_usdt = sum(t.final_pnl_usdt for t in trades)
    total_pnl_pct = (total_pnl_usdt / starting_capital * 100.0) if starting_capital else 0.0

    avg_duration_s = (
        sum(t.duration_seconds for t in trades) / n if n else 0.0
    )

    pnl_by_day: defaultdict[str, float] = defaultdict(float)
    for t in trades:
        d = _ensure_utc(t.exit_time).strftime("%Y-%m-%d")
        pnl_by_day[d] += t.final_pnl_usdt

    day_pnls = list(pnl_by_day.values())
    best_day = max(day_pnls) if day_pnls else 0.0
    worst_day = min(day_pnls) if day_pnls else 0.0

    unique_days = len(pnl_by_day)
    trades_per_day = (n / unique_days) if unique_days else 0.0

    max_dd_abs = 0.0
    max_dd_pct = 0.0
    peak = starting_capital
    for _, eq in equity_curve:
        if eq > peak:
            peak = eq
        dd = peak - eq
        if dd > max_dd_abs:
            max_dd_abs = dd
        if peak > 0:
            max_dd_pct = max(max_dd_pct, dd / peak * 100.0)

    sharpe = _annualized_sharpe(equity_curve)

    return {
        "total_trades": n,
        "wins": len(wins),
        "losses": len(losses),
        "breakeven": breakeven,
        "win_rate": (len(wins) / n) if n else 0.0,
        "profit_factor": profit_factor,
        "max_drawdown_abs": max_dd_abs,
        "max_drawdown_pct": max_dd_pct,
        "sharpe_annualized": sharpe,
        "avg_win": avg_win,
        "avg_loss": avg_loss,
        "largest_win": largest_win,
        "largest_loss": largest_loss,
        "avg_trade_duration_s": avg_duration_s,
        "trades_per_day": trades_per_day,
        "best_day_pnl": best_day,
        "worst_day_pnl": worst_day,
        "total_pnl_usdt": total_pnl_usdt,
        "total_pnl_pct": total_pnl_pct,
        "starting_capital": starting_capital,
        "final_equity": equity_curve[-1][1] if equity_curve else starting_capital,
    }


def _annualized_sharpe(equity_curve: List[Tuple[datetime, float]], *, periods_per_year: float = 0.0) -> float:
    if len(equity_curve) < 3:
        return 0.0
    rets: List[float] = []
    for i in range(1, len(equity_curve)):
        prev_e = equity_curve[i - 1][1]
        cur_e = equity_curve[i][1]
        if prev_e <= 0:
            continue
        rets.append((cur_e - prev_e) / prev_e)
    if len(rets) < 2:
        return 0.0
    mean_r = sum(rets) / len(rets)
    var = sum((r - mean_r) ** 2 for r in rets) / (len(rets) - 1)
    std = var**0.5
    if std < 1e-12:
        return 0.0

    if periods_per_year <= 0:
        dt0 = equity_curve[0][0]
        dt1 = equity_curve[-1][0]
        span_s = max(1.0, (_ensure_utc(dt1) - _ensure_utc(dt0)).total_seconds())
        n = len(equity_curve) - 1
        bars_per_year = n / span_s * (365.25 * 24 * 3600)
    else:
        bars_per_year = periods_per_year

    return (mean_r / std) * (bars_per_year**0.5)
