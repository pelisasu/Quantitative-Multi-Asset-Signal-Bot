"""v4.9.24 — Notif instan hasil sinyal (TERCAPAI/GAGAL) untuk bot utama &
pebanding (permintaan pemilik). Idempoten: satu hasil = satu notifikasi."""
from __future__ import annotations

import sqlite3
import sys
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bot  # noqa: E402
import compare_bot as cb  # noqa: E402


def _main_conn():
    conn = sqlite3.connect(":memory:")
    bot.db_init(conn)
    return conn


def _main_trade(conn, tid=1, status="CLOSED_TP2", r=2.5, risk=13.0,
                notified=0, exit_px=3600.0):
    conn.execute(
        "INSERT INTO open_trades(id, opened_ts, instrument, mode, direction, entry, "
        "initial_sl, sl, tp1, tp2, tp3, lot, risk_usd, status, closed_ts, exit_price, "
        "r_result, result_notified) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (tid, "2026-12-16T12:00:00Z", "XAUUSD", "SCALPING", "SELL", 3650.0,
         3665.0, 3665.0, 3630.0, 3620.0, 3610.0, 0.01, risk, status,
         "2026-12-16T13:30:00Z", exit_px, r, notified),
    )
    conn.commit()


class MainBotOutcomeNotifyTests(unittest.TestCase):
    def test_closed_trade_sends_once_and_marks_notified(self):
        conn = _main_conn()
        _main_trade(conn)
        with mock.patch.object(bot, "send_telegram", return_value=True) as tg:
            self.assertEqual(bot.notify_closed_trade_results(conn), 1)
            self.assertEqual(tg.call_count, 1)
            text = tg.call_args[0][0]
        self.assertIn("🎯 TERCAPAI", text)
        self.assertIn("+2.50R", text)
        self.assertIn("XAUUSD SCALPING SELL", text)
        self.assertIn("📊 Total bot sejauh ini: 1 OP | WR 100%", text)
        self.assertEqual(
            conn.execute("SELECT result_notified FROM open_trades WHERE id=1").fetchone()[0], 1)
        with mock.patch.object(bot, "send_telegram", return_value=True) as tg2:
            self.assertEqual(bot.notify_closed_trade_results(conn), 0)
            self.assertEqual(tg2.call_count, 0)

    def test_sl_and_timeout_labels(self):
        conn = _main_conn()
        _main_trade(conn, tid=1, status="CLOSED_SL", r=-1.0, exit_px=3665.0)
        _main_trade(conn, tid=2, status="CLOSED_TIMEOUT", r=0.4)
        with mock.patch.object(bot, "send_telegram", return_value=True) as tg:
            self.assertEqual(bot.notify_closed_trade_results(conn), 2)
            joined = "\n".join(c.args[0] for c in tg.call_args_list)
        self.assertIn("❌ GAGAL (SL tersentuh)", joined)
        self.assertIn("⏱ TIMEOUT", joined)
        self.assertIn("WR 50%", joined)

    def test_open_and_null_r_ignored(self):
        conn = _main_conn()
        _main_trade(conn, tid=1, status="OPEN", r=None, exit_px=None)
        with mock.patch.object(bot, "send_telegram", return_value=True) as tg:
            self.assertEqual(bot.notify_closed_trade_results(conn), 0)
            self.assertEqual(tg.call_count, 0)

    def test_failed_send_retries_next_run(self):
        conn = _main_conn()
        _main_trade(conn)
        with mock.patch.object(bot, "send_telegram", return_value=False):
            self.assertEqual(bot.notify_closed_trade_results(conn), 0)
        self.assertEqual(
            conn.execute("SELECT result_notified FROM open_trades WHERE id=1").fetchone()[0], 0)
        with mock.patch.object(bot, "send_telegram", return_value=True) as tg:
            self.assertEqual(bot.notify_closed_trade_results(conn), 1)
            self.assertEqual(tg.call_count, 1)


def _cmp_conn():
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE signals(id INTEGER PRIMARY KEY AUTOINCREMENT, created_utc TEXT,"
        " mode TEXT, direction TEXT, entry REAL, sl REAL, tp REAL, atr REAL, rr REAL,"
        " reason TEXT, status TEXT DEFAULT 'OPEN', result_r REAL, closed_utc TEXT,"
        " note TEXT, notified INTEGER DEFAULT 0)"
    )
    conn.execute("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    return conn


class CompareOutcomeNotifyTests(unittest.TestCase):
    def test_tp_close_notifies_once(self):
        conn = _cmp_conn()
        s = cb._sig("SCALPING", "SELL", 100.0, 102.0, 97.0, 1.25, "uji")
        sid = cb.insert_signal(conn, s, cb.now_utc())
        bar = pd.DataFrame(
            {"o": [99.0], "h": [99.5], "l": [96.5], "c": [97.0]},
            index=[pd.Timestamp(cb.now_utc() + pd.Timedelta(hours=1))],
        )
        cb.resolve_outcomes(conn, bar, None)
        with mock.patch.object(cb, "send_telegram", return_value=True) as tg:
            self.assertEqual(cb.notify_closed_signals(conn), 1)
            text = tg.call_args[0][0]
        self.assertIn("🎯 TP TERCAPAI", text)
        self.assertIn("+1.50R", text)
        self.assertIn("[PEBANDING] HASIL SINYAL", text)
        self.assertEqual(
            conn.execute("SELECT notified FROM signals WHERE id=?", (sid,)).fetchone()[0], 1)
        with mock.patch.object(cb, "send_telegram", return_value=True) as tg2:
            self.assertEqual(cb.notify_closed_signals(conn), 0)
            self.assertEqual(tg2.call_count, 0)

    def test_sl_close_notifies_loss(self):
        conn = _cmp_conn()
        s = cb._sig("SCALPING", "BUY", 100.0, 98.0, 103.0, 1.25, "uji")
        cb.insert_signal(conn, s, cb.now_utc())
        bar = pd.DataFrame(
            {"o": [99.0], "h": [99.5], "l": [97.5], "c": [98.0]},
            index=[pd.Timestamp(cb.now_utc() + pd.Timedelta(hours=1))],
        )
        cb.resolve_outcomes(conn, bar, None)
        with mock.patch.object(cb, "send_telegram", return_value=True) as tg:
            cb.notify_closed_signals(conn)
            text = tg.call_args[0][0]
        self.assertIn("❌ SL TERSENTUH", text)
        self.assertIn("-1.00R", text)

    def test_failed_send_retries_next_run(self):
        conn = _cmp_conn()
        s = cb._sig("SCALPING", "BUY", 100.0, 98.0, 103.0, 1.25, "uji")
        cb.insert_signal(conn, s, cb.now_utc())
        conn.execute(
            "UPDATE signals SET status='CLOSED', result_r=1.5, closed_utc='2026-12-16T10:00:00Z'")
        conn.commit()
        with mock.patch.object(cb, "send_telegram", return_value=False):
            self.assertEqual(cb.notify_closed_signals(conn), 0)
        self.assertEqual(conn.execute("SELECT notified FROM signals").fetchone()[0], 0)
        with mock.patch.object(cb, "send_telegram", return_value=True):
            self.assertEqual(cb.notify_closed_signals(conn), 1)


class VersionTests(unittest.TestCase):
    def test_versions_bumped(self):
        self.assertTrue(bot.BOT_VERSION.startswith("v4.9.24"))
        self.assertEqual(cb.BOT_VERSION, "COMPARE v1.2-XAU")


if __name__ == "__main__":
    unittest.main()
