"""CLI: fetch cached Binance history and print metrics + CSV exports."""

from __future__ import annotations

import argparse
import csv
import sys
from datetime import date
from pathlib import Path

from loguru import logger

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from backtest.backtest_engine import BacktestEngine  # noqa: E402
from backtest.metrics import compute_metrics  # noqa: E402
from config import get_config  # noqa: E402

_RESULTS = Path(__file__).resolve().parent / "results"


def _parse_date(s: str) -> date:
    parts = s.strip().split("-")
    if len(parts) != 3:
        raise argparse.ArgumentTypeError("expected YYYY-MM-DD")
    y, m, d = int(parts[0]), int(parts[1]), int(parts[2])
    return date(y, m, d)


def _print_metrics_table(m: dict) -> None:
    order = [
        ("total_trades", "Total trades"),
        ("win_rate", "Win rate"),
        ("wins", "Wins"),
        ("losses", "Losses"),
        ("breakeven", "Breakeven"),
        ("profit_factor", "Profit factor"),
        ("total_pnl_usdt", "Total PnL (USDT)"),
        ("total_pnl_pct", "Total PnL (%)"),
        ("starting_capital", "Starting capital"),
        ("final_equity", "Final equity"),
        ("max_drawdown_abs", "Max drawdown (abs)"),
        ("max_drawdown_pct", "Max drawdown (%)"),
        ("sharpe_annualized", "Sharpe (annualized, rf=0)"),
        ("avg_win", "Average win"),
        ("avg_loss", "Average loss"),
        ("largest_win", "Largest win"),
        ("largest_loss", "Largest loss"),
        ("avg_trade_duration_s", "Avg trade duration (s)"),
        ("trades_per_day", "Trades per day"),
        ("best_day_pnl", "Best day (USDT)"),
        ("worst_day_pnl", "Worst day (USDT)"),
    ]
    w = max(len(label) for _, label in order)
    for key, label in order:
        val = m.get(key, "")
        if key == "win_rate" and isinstance(val, float):
            s = f"{val * 100:.2f}%"
        elif key in ("profit_factor",) and val == float("inf"):
            s = "inf"
        elif isinstance(val, float):
            s = f"{val:.6f}".rstrip("0").rstrip(".")
        else:
            s = str(val)
        print(f"{label.ljust(w)}  {s}")


def _save_trades_csv(path: Path, trades: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not trades:
        path.write_text("", encoding="utf-8")
        return
    fields = [
        "id",
        "symbol",
        "direction",
        "entry_price",
        "exit_price",
        "qty",
        "entry_time",
        "exit_time",
        "entry_reason",
        "exit_reason",
        "duration_seconds",
        "final_pnl_usdt",
        "final_pnl_pct",
    ]
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for t in trades:
            w.writerow(
                {
                    "id": t.id,
                    "symbol": t.symbol,
                    "direction": t.direction,
                    "entry_price": t.entry_price,
                    "exit_price": t.exit_price,
                    "qty": t.qty,
                    "entry_time": t.entry_time.isoformat(),
                    "exit_time": t.exit_time.isoformat(),
                    "entry_reason": t.entry_reason,
                    "exit_reason": t.exit_reason,
                    "duration_seconds": t.duration_seconds,
                    "final_pnl_usdt": t.final_pnl_usdt,
                    "final_pnl_pct": t.final_pnl_pct,
                }
            )


def _save_equity_csv(path: Path, curve: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["time", "equity"])
        for ts, eq in curve:
            w.writerow([ts.isoformat(), eq])


def main() -> None:
    p = argparse.ArgumentParser(description="Backtest Strategy02 on Binance klines.")
    p.add_argument("--symbol", default="BTCUSDT", help="Binance symbol, e.g. BTCUSDT")
    p.add_argument("--interval", default="1m", choices=["1m", "2m", "3m"])
    p.add_argument("--start", type=_parse_date, required=True)
    p.add_argument("--end", type=_parse_date, required=True)
    p.add_argument("--no-cache", action="store_true", help="Refetch klines (ignore CSV cache)")
    p.add_argument("--verbose", "-v", action="store_true", help="Log DEBUG (strategy/OMS noise)")
    args = p.parse_args()

    logger.remove()
    logger.add(sys.stderr, level="DEBUG" if args.verbose else "INFO")

    if args.end < args.start:
        raise SystemExit("--end must be on or after --start")

    cfg = get_config().model_copy(
        update={"SYMBOL": args.symbol, "TIMEFRAME": args.interval, "MODE": "MOCK"}
    )

    candles = BacktestEngine.fetch_historical_klines(
        args.symbol,
        args.interval,
        args.start,
        args.end,
        use_cache=not args.no_cache,
    )
    logger.info("Replaying {} candles", len(candles))
    engine = BacktestEngine()
    result = engine.replay(candles, cfg)

    metrics = compute_metrics(
        result.trades,
        result.equity_curve,
        starting_capital=result.starting_capital,
    )
    print()
    _print_metrics_table(metrics)
    print()

    tag = f"{args.symbol}_{args.interval}_{args.start}_{args.end}"
    _RESULTS.mkdir(parents=True, exist_ok=True)
    trades_path = _RESULTS / f"{tag}_trades.csv"
    equity_path = _RESULTS / f"{tag}_equity.csv"
    _save_trades_csv(trades_path, result.trades)
    _save_equity_csv(equity_path, result.equity_curve)
    print(f"Wrote {trades_path}")
    print(f"Wrote {equity_path}")


if __name__ == "__main__":
    main()
