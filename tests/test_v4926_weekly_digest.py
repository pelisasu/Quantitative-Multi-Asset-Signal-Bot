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

    # ---------------- RN-093: rekap per mesin + jurnal Revo ----------------
    def _cmp_db(self, tmp_path):
        p = tmp_path / "compare_state.db"
        c = sqlite3.connect(p)
        c.execute(
            "CREATE TABLE signals(id INTEGER PRIMARY KEY, created_utc TEXT NOT NULL,"
            " mode TEXT NOT NULL, direction TEXT NOT NULL, status TEXT, result_r REAL,"
            " entry REAL, sl REAL, tp REAL, reason TEXT)"
        )
        rows = [
            ("2026-12-18T10:00:00Z", "SCALPING2F", "BUY", "CLOSED", 2.0),
            ("2026-12-18T11:00:00Z", "SCALPING2F", "SELL", "CLOSED", -1.0),
            ("2026-12-17T09:00:00Z", "INTRADAY2", "BUY", "CLOSED", 1.5),
            # mode lama: hanya ada di akumulasi (tidak trading minggu ini)
            ("2026-11-01T09:00:00Z", "SWING", "BUY", "CLOSED", 0.8),
        ]
        c.executemany(
            "INSERT INTO signals(created_utc, mode, direction, status, result_r)"
            " VALUES(?,?,?,?,?)", rows)
        c.commit()
        c.close()
        return p

    def test_per_engine_recap_week_and_lifetime(self, tmp_path=None):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            p = self._cmp_db(Path(td))
            conn = _conn()
            with mock.patch.dict("os.environ", {"COMPARE_STATE_DB": str(p)}):
                text, _ = wd.build_digest(conn, NOW)
        self.assertIn("Rekap per mesin pebanding", text)
        self.assertIn("Dual MACD M5 FIB (champion): 7 hari n=2 WR 50% ΣR +1.00 | total +1.00R", text)
        self.assertIn("Turtle Donchian 55/20: 7 hari n=0 (diam) | total +0.80R", text)
        self.assertIn("kaca pembanding", text)

    def test_revo_journal_recap(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            jp = Path(td) / "analyst_journal.jsonl"
            jp.write_text(
                '{"status":"CLOSED_TP","outcome_r":2.0,"direction":"BUY"}\n'
                '{"status":"CLOSED_SL","outcome_r":-1.0,"direction":"SELL"}\n'
                '{"status":"OPEN"}\n', encoding="utf-8")
            conn = _conn()
            with mock.patch.dict("os.environ", {"REVO_JOURNAL_PATH": str(jp),
                                                "COMPARE_STATE_DB": "/nonexistent/x.db"}):
                text, _ = wd.build_digest(conn, NOW)
        self.assertIn("Revo Analyst (OP pribadi, akumulasi)", text)
        self.assertIn("n=2 (TP 1 / SL 1 / timeout 0) | ΣR +1.00 | terbuka 1", text)

    def test_revo_journal_absent_is_silent(self):
        conn = _conn()
        with mock.patch.dict("os.environ", {"REVO_JOURNAL_PATH": "/nonexistent/j.jsonl",
                                            "COMPARE_STATE_DB": "/nonexistent/x.db"}):
            text, _ = wd.build_digest(conn, NOW)
        self.assertNotIn("Revo Analyst (OP pribadi", text)


if __name__ == "__main__":
    unittest.main()
