"""Application entrypoint: load config and run the trading engine (Chapter 9)."""

from __future__ import annotations


def main() -> None:
    import argparse
    import os

    parser = argparse.ArgumentParser(description="Crypto trading engine.")
    parser.add_argument(
        "--mode",
        choices=["MOCK", "LIVE"],
        default=None,
        help="Override MODE (default: from .env / config).",
    )
    args = parser.parse_args()
    if args.mode:
        os.environ["MODE"] = args.mode

    from logging_config import setup_logging

    setup_logging()

    from loguru import logger

    from config import get_config
    from engine import TradingEngine

    cfg = get_config()
    logger.info(
        "main | symbol={} | timeframe={} | mode={} | strategy={} | session_end_utc={}",
        cfg.SYMBOL,
        cfg.TIMEFRAME,
        cfg.MODE,
        cfg.STRATEGY_NAME,
        cfg.SESSION_END_UTC,
    )
    engine = TradingEngine(cfg)
    engine.start()


if __name__ == "__main__":
    main()
