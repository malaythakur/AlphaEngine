#!/usr/bin/env python
"""System state cleaner: reset dashboard state on startup."""

from __future__ import annotations

from loguru import logger
from sqlalchemy import delete, create_engine
from sqlalchemy.orm import Session

from config import settings
from models.db_models import Base, SignalRecord, TradeRecord, SystemEvent
from system_state import (
    set_engine_running,
    publish_from_engine,
)
from trade_db import DEFAULT_SQLITE_PATH


def clean_system_state() -> None:
    """Reset all system state and clear all database tables."""
    logger.info("Cleaning system state...")
    
    # Mark engine as not running
    set_engine_running(False)
    
    # Publish empty/default state
    publish_from_engine(
        price=None,
        tick_utc=None,
        rsi=None,
        trix=None,
        candle=None,
        positions=[],
        daily_trade_count=0,
        unrealized_total=0.0,
        paper_equity=None,
    )
    
    # Clear all database tables
    try:
        engine = create_engine(
            f"sqlite:///{DEFAULT_SQLITE_PATH}",
            connect_args={"check_same_thread": False},
            pool_pre_ping=True,
        )
        
        with Session(engine) as session:
            # Delete all records from each table
            session.execute(delete(TradeRecord))
            session.execute(delete(SignalRecord))
            session.execute(delete(SystemEvent))
            session.commit()
            logger.info("All database tables cleared")
        
        engine.dispose()
    except Exception as exc:
        logger.error("Failed to clear database tables | err={}", exc)
    
    logger.info("System state cleaned: ready for fresh start")


if __name__ == "__main__":
    clean_system_state()
