"""v4.9.23 (RN-042) — termometer sinyal harian.

Masalah: pemilik bertanya "kapan sinyal pertama muncul?" dan tidak punya jawaban
terukur — skor kandidat hanya ada di log Actions yang tidak bisa dibaca harian.
Kontrak baru:
1. Run live mencatat skor kandidat terbaik per instrument:mode ke state
   `signal_thermo` (gabungan max lintas run, reset otomatis per tanggal UTC).
2. Audit melaporkan "🌡️ Termometer sinyal" di digest Telegram: skor/ambang
   (−jarak) — laporan jujur jarak, BUKAN alarm, tidak mengubah gating.
3. Kegagalan termometer tidak boleh memengaruhi evaluasi maupun persist state.
"""

import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bot  # noqa: E402

REAL_DIAG = "regime=RANGE adx=24.4 er=0.14 hu=0.45 rsi=33.1 vwap_z=+0.0 sb=0 ss=65 zf=+0/+0 (score<74)"


class TestThermoParse(unittest.TestCase):
    def test_parse_real_diag(self):
        self.assertEqual(bot.thermo_parse_diag(REAL_DIAG), (65, 74))

    def test_parse_bull_side(self):
        d = "regime=TREND adx=31.0 ss=0 sb=71 (score<66)"
        self.assertEqual(bot.thermo_parse_diag(d), (71, 66))

    def test_non_score_diag_returns_none(self):
        self.assertIsNone(bot.thermo_parse_diag("regime=CHOPPY adx=12.0 (choppy)"))
        self.assertIsNone(bot.thermo_parse_diag(""))


class TestThermoRecord(unittest.TestCase):
    def setUp(self):
        bot._THERMO.clear()

    def tearDown(self):
        bot._THERMO.clear()

    def test_records_max_per_key(self):
        with mock.patch.object(bot, "now_utc", return_value=mock.Mock(
                strftime=lambda fmt: "2026-12-17")):
            bot.thermo_record("XAUUSD", "SCALPING", 60, 74)
            bot.thermo_record("XAUUSD", "SCALPING", 71, 74)
            bot.thermo_record("XAUUSD", "SCALPING", 65, 74)
        self.assertEqual(bot._THERMO["scores"]["XAUUSD:SCALPING"]["score"], 71)

    def test_threshold_refreshed_even_when_score_not_beaten(self):
        with mock.patch.object(bot, "now_utc", return_value=mock.Mock(
                strftime=lambda fmt: "2026-12-17")):
            bot.thermo_record("XAUUSD", "SCALPING", 71, 74)
            bot.thermo_record("XAUUSD", "SCALPING", 65, 70)
        rec = bot._THERMO["scores"]["XAUUSD:SCALPING"]
        self.assertEqual(rec["score"], 71)
        self.assertEqual(rec["threshold"], 70)

    def test_daily_reset_on_new_date(self):
        bot._THERMO.update({"date": "2026-12-16", "scores": {"X:Y": {"score": 90, "threshold": 66}}})
        with mock.patch.object(bot, "now_utc", return_value=mock.Mock(
                strftime=lambda fmt: "2026-12-17")):
            bot.thermo_record("XAUUSD", "SCALPING", 55, 74)
        self.assertEqual(bot._THERMO["date"], "2026-12-17")
        self.assertNotIn("X:Y", bot._THERMO["scores"])


class TestThermoMergeDaily(unittest.TestCase):
    def test_same_date_takes_max(self):
        prev = {"date": "2026-12-17", "scores": {"XAUUSD:SCALPING": {"score": 71, "threshold": 74}}}
        cur = {"date": "2026-12-17", "scores": {"XAUUSD:SCALPING": {"score": 68, "threshold": 74}}}
        merged = bot.thermo_merge_daily(prev, cur)
        self.assertEqual(merged["scores"]["XAUUSD:SCALPING"]["score"], 71)

    def test_new_date_replaces(self):
        prev = {"date": "2026-12-16", "scores": {"XAUUSD:SCALPING": {"score": 71, "threshold": 74}}}
        cur = {"date": "2026-12-17", "scores": {"XAUUSD:SCALPING": {"score": 40, "threshold": 74}}}
        merged = bot.thermo_merge_daily(prev, cur)
        self.assertEqual(merged["date"], "2026-12-17")
        self.assertEqual(merged["scores"]["XAUUSD:SCALPING"]["score"], 40)

    def test_corrupt_prev_is_ignored(self):
        cur = {"date": "2026-12-17", "scores": {"A:B": {"score": 50, "threshold": 66}}}
        for bad in (None, "bukan-json", {"date": 123}, {"scores": "x"}):
            merged = bot.thermo_merge_daily(bad, cur)
            self.assertEqual(merged["scores"]["A:B"]["score"], 50)


class TestWiringContract(unittest.TestCase):
    def test_live_flush_writes_state_and_audit_reads_it(self):
        import inspect
        src = inspect.getsource(bot)
        self.assertIn('state_get(conn, "signal_thermo")', src)
        self.assertIn('state_set(conn, "signal_thermo"', src)
        self.assertIn("Termometer sinyal", src)

    def test_eval_hooks_thermo_on_score_reject(self):
        import inspect
        src = inspect.getsource(bot)
        self.assertIn("thermo_parse_diag(_d)", src)
        self.assertIn("thermo_record(instrument, mode, _pt[0], _pt[1])", src)


if __name__ == "__main__":
    unittest.main()
