"""SENTINEL paper broker (Phase 5, v0).

Paper trading ONLY. There is no live-order code path in SENTINEL by design
(Blueprint guardrail #7: staged validation). Every simulated fill passes the
RiskEngine first and is journaled to a local SQLite file for honest auditing.

Notifications go to Telegram when credentials are present; they never contain
secrets and never imply a real fill.
"""

from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Optional

from ..config import SentinelConfig
from ..risk.engine import RiskEngine


@dataclass
class PaperFill:
    ts: str
    direction: str
    entry: float
    sl: float
    lot: float
    risk_usd: float
    status: str = "OPEN"


class PaperBroker:
    def __init__(self, cfg: SentinelConfig, risk: RiskEngine, journal_path: Optional[Path] = None):
        self.cfg = cfg
        self.risk = risk
        self.journal_path = journal_path or Path(__file__).resolve().parents[1] / "paper_journal.db"
        self._init_db()

    def _init_db(self) -> None:
        conn = sqlite3.connect(self.journal_path)
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS paper_fills (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    direction TEXT NOT NULL,
                    entry REAL NOT NULL,
                    sl REAL NOT NULL,
                    lot REAL NOT NULL,
                    risk_usd REAL NOT NULL,
                    status TEXT NOT NULL DEFAULT 'OPEN'
                )
                """
            )
            conn.commit()
        finally:
            conn.close()

    def submit(self, direction: str, entry: float, sl: float, equity: float, price_now: Optional[float] = None) -> Optional[PaperFill]:
        """Submit through the hard risk engine; journal only if allowed."""
        decision = self.risk.validate_order(
            direction=direction, entry=entry, sl=sl,
            equity=equity, today=datetime.now(timezone.utc).date(),
            price_now=price_now,
        )
        if not decision.allowed:
            return None
        fill = PaperFill(
            ts=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            direction=direction, entry=entry, sl=sl,
            lot=decision.lot, risk_usd=decision.risk_usd,
        )
        conn = sqlite3.connect(self.journal_path)
        try:
            conn.execute(
                "INSERT INTO paper_fills (ts, direction, entry, sl, lot, risk_usd) VALUES (?,?,?,?,?,?)",
                (fill.ts, fill.direction, fill.entry, fill.sl, fill.lot, fill.risk_usd),
            )
            conn.commit()
        finally:
            conn.close()
        self.risk.register_open(fill.direction, fill.entry, fill.sl, fill.lot, fill.risk_usd)
        self._notify(fill)
        return fill

    def _notify(self, fill: PaperFill) -> None:
        token, chat = self.cfg.telegram_bot_token, self.cfg.telegram_chat_id
        if not token or not chat:
            return
        try:
            import urllib.parse
            import urllib.request

            text = (
                f"SENTINEL PAPER {fill.direction.upper()} | entry {fill.entry:.2f} "
                f"SL {fill.sl:.2f} lot {fill.lot:.2f} risk ${fill.risk_usd:.2f}"
            )
            data = urllib.parse.urlencode(
                {"chat_id": chat, "text": text}
            ).encode()
            req = urllib.request.Request(
                f"https://api.telegram.org/bot{token}/sendMessage", data=data
            )
            urllib.request.urlopen(req, timeout=10)
        except Exception:
            # Never let notification failures break the paper loop.
            pass
