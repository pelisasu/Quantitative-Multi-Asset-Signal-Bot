"""RN-049 — Weekly Digest: build_digest murni (tanpa I/O jaringan)."""
from __future__ import annotations

import sqlite3
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import weekly_digest as wd  # noqa: E402

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)


def _conn(with_state=True):
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE open_trades (id INTEGER PRIMARY KEY, status TEXT DEFAULT 'OPEN',"
        " closed_ts TEXT, r_result REAL, risk_usd REAL)"
    )
    if with_state:
        conn.execute("CREATE TABLE state (key TEXT PRIMARY KEY, value TEXT)")
        conn.executemany(
            "INSERT INTO state(key,value) VALUES(?,?)",
            [
                ("last_live_run_ts", "2026-12-20T11:30:00Z"),
                ("last_audit_ts", "2026-12-20T05:00:00Z"),
                ("last_cal_ts", "2026-12-20T02:00:00Z"),
                ("last_shadow_ts", "2026-12-20T05:00:00Z"),
            ],
        )
    return conn


def _trade(conn, status="CLOSED_TP2", r=2.0, closed="2026-12-18T10:00:00Z"):
    conn.execute(
        "INSERT INTO open_trades(status, closed_ts, r_result, risk_usd) VALUES(?,?,?,?)",
        (status, closed, r, 10.0),
    )


class DigestTests(unittest.TestCase):
    def test_zero_trades_reported_honestly(self):
        conn = _conn()
        text, stats = wd.build_digest(conn, NOW)
        self.assertIn("Trade tertutup 7 hari: <b>0</b>", text)
        self.assertIn("bot selektif", text)
        self.assertEqual(stats["week_trades"], 0)
        self.assertEqual(stats["week_sum_r"], 0.0)

    def test_week_stats_math(self):
        conn = _conn()
        _trade(conn, r=2.5)
        _trade(conn, status="CLOSED_SL", r=-1.0)
        # trade lama (>7 hari) tidak masuk window
        _trade(conn, r=10.0, closed="2026-12-01T10:00:00Z")
        text, stats = wd.build_digest(conn, NOW)
        self.assertIn("WR 50%", text)
        self.assertIn("ΣR +1.50", text)
        self.assertEqual(stats["week_trades"], 2)
        self.assertEqual(stats["week_sum_r"], 1.5)

    def test_health_marks(self):
        conn = _conn()
        text, _ = wd.build_digest(conn, NOW)
        self.assertIn("🟢 Live tick: 0.5 jam lalu", text)
        # state basi > 26 jam -> oranye
        conn2 = _conn()
        conn2.execute("UPDATE state SET value='2026-12-15T05:00:00Z' WHERE key='last_audit_ts'")
        text2, _ = wd.build_digest(conn2, NOW)
        self.assertIn("🟠 Audit", text2)
        # tanpa state -> abu-abu
        conn3 = _conn(with_state=False)
        text3, _ = wd.build_digest(conn3, NOW)
        self.assertIn("⚪ Live tick", text3)

    def test_shadow_lines(self):
        conn = _conn()
        conn.execute(
            "CREATE TABLE shadow_signals (strategy TEXT, outcome TEXT, r_result REAL)"
        )
        conn.executemany(
            "INSERT INTO shadow_signals VALUES(?,?,?)",
            [("slstr", "WIN", 2.1), ("slstr", "LOSS", -1.0), ("extg", "OPEN", None)],
        )
        text, _ = wd.build_digest(conn, NOW)
        self.assertIn("• slstr: n=2 | ΣR +1.10", text)
        self.assertIn("• extg: n=1 | ΣR +0.00", text)
        self.assertIn("n≥20", text)

    def test_compare_section_when_db_present(self):
        conn = _conn()
        _trade(conn, r=1.0)
        with mock.patch.dict("os.environ", {"COMPARE_STATE_DB": "/nonexistent/x.db"}):
            text, _ = wd.build_digest(conn, NOW)
        self.assertNotIn("Pebanding</b> 7 hari", text)


if __name__ == "__main__":
    unittest.main()
