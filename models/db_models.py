"""SQLAlchemy ORM models for trade journal, signals, and system events (Chapter 6)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import Boolean, DateTime, Float, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class TradeRecord(Base):
    """Closed trade row — sufficient to reconstruct domain :class:`models.trade.Trade` (minus intraday trailing state)."""

    __tablename__ = "trade_records"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32), index=True)
    direction: Mapped[str] = mapped_column(String(8))
    entry_price: Mapped[float] = mapped_column(Float)
    entry_time: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    entry_reason: Mapped[str] = mapped_column(String(8))
    exit_price: Mapped[float] = mapped_column(Float)
    exit_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    exit_reason: Mapped[str] = mapped_column(String(16))
    qty: Mapped[float] = mapped_column(Float)
    pnl_usdt: Mapped[float] = mapped_column(Float)
    pnl_pct: Mapped[float] = mapped_column(Float)
    duration_seconds: Mapped[float] = mapped_column(Float)
    mode: Mapped[str] = mapped_column(String(8), index=True)
    strategy_name: Mapped[str] = mapped_column(String(64), index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=_utc_now,
    )


class SignalRecord(Base):
    __tablename__ = "signal_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(32), index=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    direction: Mapped[str] = mapped_column(String(8))
    reason: Mapped[str] = mapped_column(String(8))
    rsi_value: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    trix_value: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    price_at_signal: Mapped[float] = mapped_column(Float)
    was_executed: Mapped[bool] = mapped_column(Boolean, default=False)
    blocked_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    mode: Mapped[str] = mapped_column(String(8), index=True)
    strategy_name: Mapped[str] = mapped_column(String(64), index=True)


class SystemEvent(Base):
    __tablename__ = "system_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    event_type: Mapped[str] = mapped_column(String(64), index=True)
    message: Mapped[str] = mapped_column(Text)
    data_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
