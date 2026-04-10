"""Structured logging setup (Chapter 12): console + rotating files + TRADE level."""

from __future__ import annotations

import sys
from pathlib import Path

from loguru import logger

_TRADE_LEVEL_NAME = "TRADE"
_TRADE_LEVEL_NO = 25  # Between INFO (20) and WARNING (30)

def _ensure_trade_level() -> None:
    try:
        logger.level(_TRADE_LEVEL_NAME, no=_TRADE_LEVEL_NO, color="<yellow>")
    except (ValueError, TypeError):
        # Already registered (loguru may raise either depending on version).
        pass


def setup_logging(*, project_root: Path | None = None) -> None:
    """Configure loguru: console, trading log, trade-only log, errors log."""
    if project_root is None:
        project_root = Path(__file__).resolve().parent

    logs_dir = project_root / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)

    _ensure_trade_level()

    logger.remove()

    console_fmt = (
        "<green>{time:HH:mm:ss}</green> | <level>{level: <8}</level> | "
        "<cyan>{module}</cyan> | <level>{message}</level>"
    )
    logger.add(
        sys.stderr,
        format=console_fmt,
        level="INFO",
        colorize=True,
    )

    detailed_fmt = (
        "{time:YYYY-MM-DD HH:mm:ss.SSS} | {level: <8} | {module} | "
        "{function}:{line} | {message}\n"
    )

    logger.add(
        str(logs_dir / "trading_{time:YYYY-MM-DD}.log"),
        format=detailed_fmt,
        level="DEBUG",
        rotation="00:00",
        retention="30 days",
        encoding="utf-8",
    )

    def _only_trade(record: dict) -> bool:
        return record["level"].name == _TRADE_LEVEL_NAME

    logger.add(
        str(logs_dir / "trades_{time:YYYY-MM-DD}.log"),
        format=detailed_fmt,
        filter=_only_trade,
        level="DEBUG",
        rotation="00:00",
        retention="30 days",
        encoding="utf-8",
    )

    logger.add(
        str(logs_dir / "errors_{time:YYYY-MM-DD}.log"),
        format=detailed_fmt,
        level="WARNING",
        rotation="00:00",
        retention="30 days",
        encoding="utf-8",
    )


def log_trade(message: str, *args: object, **kwargs: object) -> None:
    """Emit a TRADE-level event (executions / fills)."""
    _ensure_trade_level()
    logger.log(_TRADE_LEVEL_NAME, message, *args, **kwargs)
