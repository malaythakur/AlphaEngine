"""SQLite persistence for trades, signals, and system events (Chapter 6)."""

from __future__ import annotations

import csv
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, List, Optional

from loguru import logger
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from config import settings
from models.db_models import Base, SignalRecord, SystemEvent, TradeRecord
from models.trade import Trade
from strategies.base_strategy import Signal

_ROOT = Path(__file__).resolve().parent
DEFAULT_SQLITE_PATH = str(_ROOT / "data" / "trades.sqlite")


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class TradeDB:
    """SQLite-backed store with SQLAlchemy; swap URL later for Postgres."""

    def __init__(self, db_path: str, *, strategy_name: Optional[str] = None) -> None:
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._db_path = db_path
        self._strategy_name = strategy_name if strategy_name is not None else settings.STRATEGY_NAME
        self._engine = create_engine(
            f"sqlite:///{db_path}",
            connect_args={"check_same_thread": False},
            pool_pre_ping=True,
        )
        self._session_factory = sessionmaker(
            bind=self._engine,
            expire_on_commit=False,
            autoflush=True,
        )
        try:
            Base.metadata.create_all(self._engine)
        except Exception as exc:  # pragma: no cover
            logger.error("TradeDB create_all failed | path={} | err={}", db_path, exc)

    def dispose(self) -> None:
        """Release DB connections (needed on Windows before deleting temp files)."""
        self._engine.dispose()

    def save_trade(self, trade: Trade) -> None:
        try:
            rec = TradeRecord(
                id=trade.id,
                symbol=trade.symbol,
                direction=trade.direction,
                entry_price=trade.entry_price,
                entry_time=_ensure_utc(trade.entry_time),
                entry_reason=trade.entry_reason,
                exit_price=trade.exit_price,
                exit_time=_ensure_utc(trade.exit_time),
                exit_reason=trade.exit_reason,
                qty=trade.qty,
                pnl_usdt=trade.final_pnl_usdt,
                pnl_pct=trade.final_pnl_pct,
                duration_seconds=trade.duration_seconds,
                mode=settings.MODE,
                strategy_name=self._strategy_name,
            )
            with Session(self._engine) as session:
                session.add(rec)
                session.commit()
        except Exception as exc:  # pragma: no cover
            logger.error("save_trade failed | trade_id={} | err={}", trade.id, exc)

    def save_signal(
        self,
        signal: Signal,
        executed: bool,
        blocked_reason: str,
        *,
        rsi_value: Optional[float] = None,
        trix_value: Optional[float] = None,
    ) -> None:
        try:
            sym = str(settings.SYMBOL)
            rec = SignalRecord(
                symbol=sym,
                timestamp=_ensure_utc(signal.timestamp),
                direction=signal.direction,
                reason=signal.reason,
                rsi_value=rsi_value,
                trix_value=trix_value,
                price_at_signal=signal.price,
                was_executed=bool(executed),
                blocked_reason=(None if executed else (blocked_reason or None)),
                mode=settings.MODE,
                strategy_name=self._strategy_name,
            )
            with Session(self._engine) as session:
                session.add(rec)
                session.commit()
        except Exception as exc:  # pragma: no cover
            logger.error(
                "save_signal failed | dir={} reason={} | err={}",
                signal.direction,
                signal.reason,
                exc,
            )

    def log_event(self, event_type: str, message: str, data: dict) -> None:
        try:
            payload = json.dumps(data) if data is not None else None
            rec = SystemEvent(
                timestamp=datetime.now(timezone.utc),
                event_type=event_type,
                message=message,
                data_json=payload,
            )
            with Session(self._engine) as session:
                session.add(rec)
                session.commit()
        except Exception as exc:  # pragma: no cover
            logger.error(
                "log_event failed | type={} | err={}",
                event_type,
                exc,
            )

    @staticmethod
    def _row_to_trade(row: TradeRecord) -> Trade:
        return Trade(
            id=row.id,
            symbol=row.symbol,
            direction=row.direction,  # type: ignore[arg-type]
            entry_price=row.entry_price,
            qty=row.qty,
            entry_time=_ensure_utc(row.entry_time),
            status="CLOSED",
            entry_reason=row.entry_reason,  # type: ignore[arg-type]
            stop_loss_price=0.0,
            trailing_active=False,
            trailing_high_water=0.0,
            exit_price=row.exit_price,
            exit_time=_ensure_utc(row.exit_time),
            exit_reason=row.exit_reason,  # type: ignore[arg-type]
            duration_seconds=float(row.duration_seconds),
            final_pnl_usdt=row.pnl_usdt,
            final_pnl_pct=row.pnl_pct,
        )

    def get_trades_today(self, mode: str) -> List[Trade]:
        try:
            today = datetime.now(timezone.utc).date()
            start = datetime(today.year, today.month, today.day, tzinfo=timezone.utc)
            end = start + timedelta(days=1)
            with Session(self._engine) as session:
                stmt = (
                    select(TradeRecord)
                    .where(
                        TradeRecord.mode == mode,
                        TradeRecord.exit_time >= start,
                        TradeRecord.exit_time < end,
                    )
                    .order_by(TradeRecord.exit_time)
                )
                rows = list(session.scalars(stmt).all())
            return [self._row_to_trade(r) for r in rows]
        except Exception as exc:  # pragma: no cover
            logger.error("get_trades_today failed | mode={} | err={}", mode, exc)
            return []

    def get_all_trades(
        self,
        symbol: str,
        mode: str,
        start: datetime,
        end: datetime,
    ) -> List[Trade]:
        try:
            a = _ensure_utc(start)
            b = _ensure_utc(end)
            with Session(self._engine) as session:
                stmt = (
                    select(TradeRecord)
                    .where(
                        TradeRecord.symbol == symbol,
                        TradeRecord.mode == mode,
                        TradeRecord.exit_time >= a,
                        TradeRecord.exit_time <= b,
                    )
                    .order_by(TradeRecord.exit_time)
                )
                rows = list(session.scalars(stmt).all())
            return [self._row_to_trade(r) for r in rows]
        except Exception as exc:  # pragma: no cover
            logger.error(
                "get_all_trades failed | symbol={} mode={} | err={}",
                symbol,
                mode,
                exc,
            )
            return []

    def get_signals_today(self) -> List[SignalRecord]:
        try:
            today = datetime.now(timezone.utc).date()
            start = datetime(today.year, today.month, today.day, tzinfo=timezone.utc)
            end = start + timedelta(days=1)
            with Session(self._engine) as session:
                stmt = (
                    select(SignalRecord)
                    .where(
                        SignalRecord.timestamp >= start,
                        SignalRecord.timestamp < end,
                    )
                    .order_by(SignalRecord.timestamp)
                )
                return list(session.scalars(stmt).all())
        except Exception as exc:  # pragma: no cover
            logger.error("get_signals_today failed | err={}", exc)
            return []

    def get_equity_curve(self, mode: str) -> List[dict[str, Any]]:
        try:
            with Session(self._engine) as session:
                stmt = (
                    select(TradeRecord)
                    .where(TradeRecord.mode == mode)
                    .order_by(TradeRecord.exit_time)
                )
                rows = list(session.scalars(stmt).all())
            cumulative = 0.0
            out: List[dict[str, Any]] = []
            for r in rows:
                cumulative += float(r.pnl_usdt)
                out.append(
                    {
                        "timestamp": _ensure_utc(r.exit_time),
                        "cumulative_pnl": cumulative,
                    }
                )
            return out
        except Exception as exc:  # pragma: no cover
            logger.error("get_equity_curve failed | mode={} | err={}", mode, exc)
            return []

    def get_recent_signals(self, limit: int = 20) -> List[SignalRecord]:
        """Latest signal rows for this strategy (any day), newest first."""
        try:
            lim = max(1, min(int(limit), 500))
            with Session(self._engine) as session:
                stmt = (
                    select(SignalRecord)
                    .where(SignalRecord.strategy_name == self._strategy_name)
                    .order_by(SignalRecord.timestamp.desc())
                    .limit(lim)
                )
                return list(session.scalars(stmt).all())
        except Exception as exc:  # pragma: no cover
            logger.error("get_recent_signals failed | err={}", exc)
            return []

    def get_equity_curve_last_days(self, mode: str, days: int = 7) -> List[dict[str, Any]]:
        """Cumulative realized PnL from trades closed within the last ``days`` (UTC window)."""
        try:
            d = max(1, min(int(days), 366))
            cutoff = datetime.now(timezone.utc) - timedelta(days=d)
            with Session(self._engine) as session:
                stmt = (
                    select(TradeRecord)
                    .where(
                        TradeRecord.mode == mode,
                        TradeRecord.exit_time >= cutoff,
                    )
                    .order_by(TradeRecord.exit_time)
                )
                rows = list(session.scalars(stmt).all())
            cumulative = 0.0
            out: List[dict[str, Any]] = []
            for r in rows:
                cumulative += float(r.pnl_usdt)
                out.append(
                    {
                        "timestamp": _ensure_utc(r.exit_time),
                        "cumulative_pnl": cumulative,
                    }
                )
            return out
        except Exception as exc:  # pragma: no cover
            logger.error("get_equity_curve_last_days failed | mode={} | err={}", mode, exc)
            return []

    def export_to_csv(self, start: datetime, end: datetime, filepath: str) -> None:
        try:
            a = _ensure_utc(start)
            b = _ensure_utc(end)
            with Session(self._engine) as session:
                stmt = (
                    select(TradeRecord)
                    .where(
                        TradeRecord.exit_time >= a,
                        TradeRecord.exit_time <= b,
                    )
                    .order_by(TradeRecord.exit_time)
                )
                rows = list(session.scalars(stmt).all())
            path = Path(filepath)
            path.parent.mkdir(parents=True, exist_ok=True)
            headers = [
                "id",
                "symbol",
                "direction",
                "entry_price",
                "entry_time",
                "entry_reason",
                "exit_price",
                "exit_time",
                "exit_reason",
                "qty",
                "pnl_usdt",
                "pnl_pct",
                "duration_seconds",
                "mode",
                "strategy_name",
                "created_at",
            ]
            with path.open("w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(headers)
                for r in rows:
                    w.writerow(
                        [
                            r.id,
                            r.symbol,
                            r.direction,
                            r.entry_price,
                            r.entry_time.isoformat(),
                            r.entry_reason,
                            r.exit_price,
                            r.exit_time.isoformat(),
                            r.exit_reason,
                            r.qty,
                            r.pnl_usdt,
                            r.pnl_pct,
                            r.duration_seconds,
                            r.mode,
                            r.strategy_name,
                            r.created_at.isoformat(),
                        ]
                    )
        except Exception as exc:  # pragma: no cover
            logger.error(
                "export_to_csv failed | filepath={} | err={}",
                filepath,
                exc,
            )


def load_trades_for_utc_day(day: date, db_path: Optional[Path] = None) -> List[Trade]:
    """Load closed trades whose exit falls on ``day`` (UTC). Kept for OMS bootstrap."""
    p = str(db_path) if db_path else str(_DEFAULT_DB)
    if not Path(p).is_file():
        return []
    tdb = TradeDB(p, strategy_name=getattr(settings, "STRATEGY_NAME", "strategy_01"))
    start = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    end = start + timedelta(days=1) - timedelta(microseconds=1)
    trades: List[Trade] = []
    for m in ("MOCK", "LIVE"):
        trades.extend(tdb.get_all_trades(settings.SYMBOL, m, start, end))
    trades.sort(key=lambda tr: tr.exit_time)
    return trades


if __name__ == "__main__":
    import tempfile

    from models.trade import Trade

    tmp = tempfile.NamedTemporaryFile(suffix=".sqlite", delete=False)
    tmp.close()
    path = tmp.name

    db = TradeDB(path, strategy_name="dummy_strategy")
    now = datetime.now(timezone.utc)

    for i in range(3):
        t = now - timedelta(hours=3 - i)
        tr = Trade(
            id=f"dummy-{i}",
            symbol="BTCUSDT",
            direction="LONG",
            entry_price=100000.0 + i,
            qty=0.001,
            entry_time=t,
            status="CLOSED",
            entry_reason="C1",
            stop_loss_price=99000.0,
            trailing_active=False,
            trailing_high_water=100000.0,
            exit_price=100100.0 + i,
            exit_time=t + timedelta(minutes=30),
            exit_reason="TRAIL",
            duration_seconds=1800.0,
            final_pnl_usdt=0.1 * (i + 1),
            final_pnl_pct=0.01 * (i + 1),
        )
        db.save_trade(tr)

    sig = Signal(
        direction="LONG",
        reason="C2",
        price=100000.0,
        timestamp=now,
    )
    db.save_signal(sig, True, "", rsi_value=42.5, trix_value=0.01)
    db.save_signal(
        Signal(direction="SHORT", reason="C3", price=99900.0, timestamp=now),
        False,
        "blocked: same-direction stack",
        rsi_value=60.0,
        trix_value=-0.02,
    )

    db.log_event("BOOT", "smoke test", {"phase": 1})

    print(f"--- trades today ({settings.MODE}) ---")
    for x in db.get_trades_today(settings.MODE):
        print(x.id, x.final_pnl_usdt, x.exit_reason)

    print("--- signals today ---")
    for s in db.get_signals_today():
        print(s.id, s.direction, s.reason, s.was_executed, s.blocked_reason)

    print("--- equity ---")
    for row in db.get_equity_curve(settings.MODE):
        print(row)

    csv_out = path.replace(".sqlite", "_export.csv")
    db.export_to_csv(now - timedelta(days=1), now + timedelta(days=1), csv_out)
    print("--- csv ---", csv_out)
