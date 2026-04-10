"""Order Management System: risk gate between strategy and executor (Chapter 5)."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Callable, Dict, List, Optional, Tuple

NowFn = Callable[[], datetime]

from loguru import logger

from config import Config, settings
from logging_config import log_trade
from models.position import Position, default_trailing_water
from models.trade import Trade
from position_sizer import PositionSizer
from strategies.base_strategy import ExitSignal, Signal
from trade_db import DEFAULT_SQLITE_PATH, TradeDB

VenueOpenCountProvider = Optional[Callable[[], int]]


class OMS:
    """Enforces risk rules; MOCK uses in-memory book, LIVE optionally checks venue size."""

    def __init__(
        self,
        config: Optional[Config] = None,
        *,
        venue_open_count: VenueOpenCountProvider = None,
        db: Optional[TradeDB] = None,
        db_path: Optional[str] = None,
        now_fn: Optional[NowFn] = None,
    ) -> None:
        self._cfg = config or settings
        self._venue_open_count = venue_open_count
        self._now: NowFn = now_fn or (lambda: datetime.now(timezone.utc))
        self._db = db or TradeDB(
            db_path or DEFAULT_SQLITE_PATH,
            strategy_name=self._cfg.STRATEGY_NAME,
        )
        self._sizer = PositionSizer(config=self._cfg)

        self._open: Dict[str, Position] = {}
        self._trading_day = self._now().date()
        self._today_closed: List[Trade] = []
        self._daily_actions: int = 0

        self._load_today_from_db()

    def _load_today_from_db(self) -> None:
        self._today_closed = self._db.get_trades_today(self._cfg.MODE)
        # Count only entries, not exits (each trade = 1 entry + 1 exit = 2 actions, but we only limit entries)
        self._daily_actions = len(self._today_closed)

    def _rollover_if_needed(self) -> None:
        today = self._now().date()
        if today == self._trading_day:
            return
        self._trading_day = today
        self._load_today_from_db()

    @staticmethod
    def _session_end_minutes(spec: str) -> int:
        parts = spec.strip().split(":")
        if len(parts) != 2:
            raise ValueError(f"SESSION_END_UTC must be HH:MM, got {spec!r}")
        return int(parts[0]) * 60 + int(parts[1])

    def _is_past_session_end_utc(self, moment: datetime) -> bool:
        end_mins = self._session_end_minutes(self._cfg.SESSION_END_UTC)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        m = moment.astimezone(timezone.utc)
        cur = m.hour * 60 + m.minute + m.second / 60.0
        return cur >= float(end_mins)

    def _effective_open_count(self) -> int:
        n = len(self._open)
        if self._cfg.MODE == "LIVE" and self._venue_open_count is not None:
            try:
                v = int(self._venue_open_count())
            except Exception as exc:  # pragma: no cover
                logger.warning("OMS venue_open_count failed | err={}", exc)
                v = 0
            return max(n, v)
        return n

    def _open_same_direction(self, direction: str) -> int:
        return sum(1 for p in self._open.values() if p.direction == direction)

    # --- risk gates ---

    def _trades_in_row_check(self, signal: Signal) -> Tuple[bool, str]:
        limit = int(self._cfg.MAX_TRADES_IN_ROW)
        proposed = self._open_same_direction(signal.direction) + 1
        if proposed <= limit:
            logger.info(
                "trades_in_row_check | PASS | direction={} | open_same_dir={} | limit={} | mode={}",
                signal.direction,
                proposed - 1,
                limit,
                self._cfg.MODE,
            )
            return True, ""
        msg = (
            f"blocked: same-direction stack {proposed} exceeds MAX_TRADES_IN_ROW ({limit})"
        )
        logger.info(
            "trades_in_row_check | BLOCK | direction={} | would_be={} | limit={} | {}",
            signal.direction,
            proposed,
            limit,
            msg,
        )
        return False, msg

    def _daily_count_check(self, signal: Signal) -> Tuple[bool, str]:
        limit = int(self._cfg.MAX_TRADES_PER_DAY)
        nxt = self._daily_actions + 1
        if nxt <= limit:
            logger.info(
                "daily_count_check | PASS | entries_today_after_entry={} | limit={}",
                nxt,
                limit,
            )
            return True, ""
        msg = f"blocked: entries today would be {nxt}, limit {limit}"
        logger.info(
            "daily_count_check | BLOCK | current_entries={} | {}",
            self._daily_actions,
            msg,
        )
        return False, msg

    def _daily_loss_check(self, signal: Signal) -> Tuple[bool, str]:
        """Check if daily loss exceeds limit."""
        if not self._today_closed:
            return True, ""
        
        daily_pnl = sum(t.final_pnl_usdt for t in self._today_closed)
        loss_pct = (daily_pnl / self._cfg.PAPER_STARTING_CAPITAL) * 100.0
        
        if loss_pct >= -self._cfg.MAX_DAILY_LOSS_PCT:
            logger.info(
                "daily_loss_check | PASS | daily_pnl={:.4f} | loss_pct={:.2f}% | limit={:.2f}%",
                daily_pnl,
                loss_pct,
                -self._cfg.MAX_DAILY_LOSS_PCT,
            )
            return True, ""
        
        msg = f"blocked: daily loss {loss_pct:.2f}% exceeds limit {self._cfg.MAX_DAILY_LOSS_PCT}%"
        logger.info("daily_loss_check | BLOCK | {}", msg)
        return False, msg

    def _consecutive_loss_check(self, signal: Signal) -> Tuple[bool, str]:
        """Check if consecutive losses exceed limit."""
        if not self._today_closed:
            return True, ""
        
        consecutive = 0
        for trade in reversed(self._today_closed):
            if trade.final_pnl_usdt < 0:
                consecutive += 1
            else:
                break
        
        if consecutive < self._cfg.MAX_CONSECUTIVE_LOSSES:
            logger.info(
                "consecutive_loss_check | PASS | consecutive_losses={} | limit={}",
                consecutive,
                self._cfg.MAX_CONSECUTIVE_LOSSES,
            )
            return True, ""
        
        msg = f"blocked: {consecutive} consecutive losses exceeds limit {self._cfg.MAX_CONSECUTIVE_LOSSES}"
        logger.info("consecutive_loss_check | BLOCK | {}", msg)
        return False, msg

    def _session_check(self, signal: Signal) -> Tuple[bool, str]:
        now = self._now()
        if not self._is_past_session_end_utc(now):
            logger.info(
                "session_check | PASS | now_utc={} | session_end_utc={}",
                now.isoformat(),
                self._cfg.SESSION_END_UTC,
            )
            return True, ""
        msg = (
            f"blocked: past session end {self._cfg.SESSION_END_UTC} UTC for new entry"
        )
        logger.info(
            "session_check | BLOCK | now_utc={} | {}",
            now.isoformat(),
            msg,
        )
        return False, msg

    def _position_limit_check(self, signal: Signal) -> Tuple[bool, str]:
        limit = int(self._cfg.MAX_OPEN_POSITIONS)
        eff = self._effective_open_count()
        nxt = eff + 1
        if nxt <= limit:
            logger.info(
                "position_limit_check | PASS | effective_open_after_entry={} | limit={} | mode={}",
                nxt,
                limit,
                self._cfg.MODE,
            )
            return True, ""
        msg = (
            f"blocked: effective open positions after entry {nxt} exceeds MAX_OPEN_POSITIONS ({limit})"
        )
        logger.info(
            "position_limit_check | BLOCK | effective_open={} | {}",
            eff,
            msg,
        )
        return False, msg

    def validate_entry(self, signal: Signal) -> Tuple[bool, str]:
        """Return (True, "") if all risk checks pass, else (False, reason).

        Order: (a) trades in row, (b) daily activity, (c) daily loss, (d) consecutive losses, (e) session end, (f) position cap.
        """
        self._rollover_if_needed()
        for fn in (
            self._trades_in_row_check,
            self._daily_count_check,
            self._daily_loss_check,
            self._consecutive_loss_check,
            self._session_check,
            self._position_limit_check,
        ):
            ok, reason = fn(signal)
            if not ok:
                return False, reason
        return True, ""

    def close_all_opposite_to_signal(self, signal: Signal) -> List[Trade]:
        """For a hard flip: close every open leg that is opposite *signal.direction* (FLIP, at signal price)."""
        self._rollover_if_needed()
        out: List[Trade] = []
        for pid in list(self._open.keys()):
            pos = self._open.get(pid)
            if pos is None:
                continue
            if pos.direction != signal.direction:
                ex = ExitSignal(position_id=pid, reason="FLIP", price=float(signal.price))
                out.append(self.close_position(pid, ex))
        return out

    def get_position_size(self, atr: Optional[float], entry_price: float) -> float:
        """Get position size based on volatility."""
        return self._sizer.calculate_size(atr, entry_price)

    def open_position(self, signal: Signal, atr: Optional[float] = None) -> Position:
        """Record a new open leg after :meth:`validate_entry` has passed."""
        self._rollover_if_needed()
        eprice = float(signal.price)
        # SL will be set by strategy via sync_position_after_entry
        # For now, use a placeholder that strategy will override
        sl = eprice * (1.0 - 0.05)  # 5% placeholder, strategy will set real SL

        ts = signal.timestamp
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        else:
            ts = ts.astimezone(timezone.utc)

        # Calculate position size based on volatility
        qty = self._sizer.calculate_size(atr, eprice)

        pos = Position(
            id=Position.new_id(),
            symbol=self._cfg.SYMBOL,
            direction=signal.direction,
            entry_price=eprice,
            qty=qty,
            entry_time=ts,
            status="OPEN",
            entry_reason=signal.reason,
            stop_loss_price=sl,
            trailing_active=False,
            trailing_high_water=default_trailing_water(eprice, signal.direction),
            mark_price=eprice,
        )
        self._open[pos.id] = pos
        self._daily_actions += 1  # Count only entry, not exit
        log_trade(
            "OMS open_position | id={} | {} {} @ {} | qty={:.6f} BTC | atr={}",
            pos.id,
            pos.direction,
            pos.entry_reason,
            pos.entry_price,
            qty,
            atr,
        )
        return pos

    def close_position(self, position_id: str, exit_signal: ExitSignal) -> Trade:
        """Close an open leg to a completed trade; persists to SQLite."""
        self._rollover_if_needed()
        try:
            pos = self._open.pop(position_id)
        except KeyError as exc:
            raise KeyError(f"no open position {position_id!r}") from exc

        exit_time = self._now()
        exit_price = float(exit_signal.price)
        entry_time = pos.entry_time
        if entry_time.tzinfo is None:
            entry_time = entry_time.replace(tzinfo=timezone.utc)
        else:
            entry_time = entry_time.astimezone(timezone.utc)

        duration = max(0.0, (exit_time - entry_time).total_seconds())
        e = float(pos.entry_price)
        q = float(pos.qty)
        if pos.direction == "LONG":
            final_pnl_usdt = (exit_price - e) * q
            final_pnl_pct = (exit_price - e) / e * 100.0 if e else 0.0
        else:
            final_pnl_usdt = (e - exit_price) * q
            final_pnl_pct = (e - exit_price) / e * 100.0 if e else 0.0

        trade = Trade(
            id=pos.id,
            symbol=pos.symbol,
            direction=pos.direction,
            entry_price=pos.entry_price,
            qty=pos.qty,
            entry_time=pos.entry_time,
            status="CLOSED",
            entry_reason=pos.entry_reason,
            stop_loss_price=pos.stop_loss_price,
            trailing_active=pos.trailing_active,
            trailing_high_water=pos.trailing_high_water,
            exit_price=exit_price,
            exit_time=exit_time,
            exit_reason=exit_signal.reason,  # type: ignore[arg-type]
            duration_seconds=duration,
            final_pnl_usdt=final_pnl_usdt,
            final_pnl_pct=final_pnl_pct,
        )
        self._today_closed.append(trade)
        # Don't increment daily_actions here - only count entries
        self._db.save_trade(trade)
        log_trade(
            "OMS close_position | id={} | {} exit={} @ {} | pnl_usdt={:.6f}",
            trade.id,
            exit_signal.reason,
            trade.direction,
            exit_price,
            trade.final_pnl_usdt,
        )
        return trade

    def get_open_positions(self) -> List[Position]:
        self._rollover_if_needed()
        return list(self._open.values())

    def get_daily_trade_count(self) -> int:
        """Entries plus exits counted so far today (includes restored closes)."""
        self._rollover_if_needed()
        return self._daily_actions

    def get_trades_in_row(self) -> int:
        """Max cluster size on one side among currently open legs."""
        self._rollover_if_needed()
        if not self._open:
            return 0
        c = Counter(p.direction for p in self._open.values())
        return max(c["LONG"], c["SHORT"])

    def get_pnl_summary(self) -> dict:
        """PnL stats for trades closed *today* (UTC) in this session + database."""
        self._rollover_if_needed()
        trades = list(self._today_closed)
        n = len(trades)
        total = sum(t.final_pnl_usdt for t in trades)
        wins = [t for t in trades if t.final_pnl_usdt > 0.0]
        losses = [t for t in trades if t.final_pnl_usdt < 0.0]
        win_rate = (len(wins) / n) if n else 0.0
        avg_win = sum(t.final_pnl_usdt for t in wins) / len(wins) if wins else 0.0
        avg_loss = sum(t.final_pnl_usdt for t in losses) / len(losses) if losses else 0.0
        return {
            "total_pnl": total,
            "win_rate": win_rate,
            "avg_win": avg_win,
            "avg_loss": avg_loss,
        }

    def set_mark_price(self, position_id: str, mark: float) -> None:
        pos = self._open.get(position_id)
        if pos is None:
            return
        pos.mark_price = float(mark)

    def set_stop_loss(self, position_id: str, sl_price: float) -> None:
        """Update stop loss price for a position (called by strategy after ATR calculation)."""
        pos = self._open.get(position_id)
        if pos is None:
            return
        pos.stop_loss_price = float(sl_price)
        logger.debug("OMS set_stop_loss | id={} | sl={}", position_id, sl_price)

    def apply_tick_to_positions(self, price: float) -> None:
        """Mark all open legs and mirror trail arming / extreme price on each tick."""
        self._rollover_if_needed()
        tick = float(self._cfg.TICK_SIZE)
        p = float(price)
        for pos in list(self._open.values()):
            pos.mark_price = p
            e = float(pos.entry_price)
            if pos.direction == "LONG":
                profit_ticks = (p - e) / tick
                if not pos.trailing_active and profit_ticks >= float(self._cfg.LONG_TH):
                    pos.trailing_active = True
                    pos.trailing_high_water = p
                elif pos.trailing_active:
                    pos.trailing_high_water = max(float(pos.trailing_high_water), p)
            else:
                profit_ticks = (e - p) / tick
                if not pos.trailing_active and profit_ticks >= float(self._cfg.SHORT_TH):
                    pos.trailing_active = True
                    pos.trailing_high_water = p
                elif pos.trailing_active:
                    pos.trailing_high_water = min(float(pos.trailing_high_water), p)

    def abandon_open_position(self, position_id: str) -> None:
        """Remove a leg that never filled (e.g. LIVE limit rejected); does not persist a trade."""
        self._rollover_if_needed()
        if position_id not in self._open:
            return
        del self._open[position_id]
        self._daily_actions = max(0, self._daily_actions - 1)
        logger.warning("OMS abandon_open_position | id={} (entry never completed)", position_id)
