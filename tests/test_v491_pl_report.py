"""v4.9.1 — Laporan Untung/Rugi realisasi (permintaan pemilik, slot 05:05 WIB)."""
from __future__ import annotations

import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bot  # noqa: E402


def _conn_with_trades(rows):
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE open_trades (id INTEGER PRIMARY KEY, status TEXT DEFAULT 'OPEN', "
        "r_result REAL, risk_usd REAL, closed_ts TEXT)"
    )
    for status, r, risk in rows:
        conn.execute(
            "INSERT INTO open_trades (status, r_result, risk_usd, closed_ts) VALUES (?,?,?,?)",
            (status, r, risk, "2026-12-14T00:00:00Z" if status != "OPEN" else None),
        )
    conn.commit()
    return conn


class PLReportTests(unittest.TestCase):
    def test_mixed_results_math(self):
        conn = _conn_with_trades([
            ("CLOSED_TP2", 2.0, 10.0),   # +$20
            ("CLOSED_SL", -1.0, 10.0),   # -$10
            ("CLOSED_TRAIL", 0.5, 10.0), # +$5
            ("OPEN", None, 10.0),
        ])
        lines = "\n".join(bot.run_pl_report(conn))
        self.assertIn("3 OP selesai", lines)
        self.assertIn("WR 67%", lines)
        self.assertIn("ΣR +1.50", lines)
        self.assertIn("PnL $+15.00", lines)
        self.assertIn("Posisi terbuka saat ini: 1", lines)

    def test_zero_state_honest(self):
        conn = _conn_with_trades([])
        lines = "\n".join(bot.run_pl_report(conn))
        self.assertIn("0 OP selesai", lines)
        self.assertIn("$0", lines)

    def test_analyst_journal_aggregated(self):
        conn = _conn_with_trades([])
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as f:
            f.write('{"status":"CLOSED_TP","outcome_r":1.8}\n')
            f.write('{"status":"CLOSED_SL","outcome_r":-1.0}\n')
            f.write('{"status":"OPEN"}\n')
            tmp = Path(f.name)
        old = bot.ANALYST_JOURNAL_PATH
        try:
            bot.ANALYST_JOURNAL_PATH = tmp
            lines = "\n".join(bot.run_pl_report(conn))
        finally:
            bot.ANALYST_JOURNAL_PATH = old
            tmp.unlink(missing_ok=True)
        self.assertIn("OP Pribadi (analyst): 2 selesai | TP 1/SL 1/TO 0 | ΣR +0.80", lines)

    def test_journal_missing_is_honest(self):
        conn = _conn_with_trades([])
        old = bot.ANALYST_JOURNAL_PATH
        try:
            bot.ANALYST_JOURNAL_PATH = Path(tempfile.gettempdir()) / "does_not_exist_xyz.jsonl"
            lines = "\n".join(bot.run_pl_report(conn))
        finally:
            bot.ANALYST_JOURNAL_PATH = old
        self.assertIn("jurnal belum tersedia", lines)

    def test_audit_yml_has_0505_wib_slot(self):
        yml = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "bot_audit.yml").read_text()
        self.assertIn('cron: "5 22 * * *"', yml)   # 05:05 WIB


if __name__ == "__main__":
    unittest.main()
