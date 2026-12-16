"""v4.9.20 (RN-039) — bot siap tempur: alarm anti-kemarau gerbang data + sumber mati dibuang.

Latar: insiden RN-038 (272 kegagalan data XAUUSD:INTRADAY berlangsung senyap
berhari-hari tanpa alarm). Guard ini memastikan:
1. Streak kegagalan data terhitung, ter-persist, dan menggiring alarm Telegram
   pada ambang pertama (12 ≈ 1 jam dgn run 5-menit) lalu tiap 96 (≈ 8 jam).
2. Streak reset ke 0 begitu ada evaluasi yang lolos gerbang data.
3. Sumber XAUUSD=X (404/delisted di setiap run) tidak lagi ada di rantai fallback;
   GC=F tetap ada sebagai fallback yfinance.
"""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bot  # noqa: E402


class TestDataFailStreakAlarm(unittest.TestCase):
    def test_alert_first_at_threshold(self):
        for s in range(0, bot.DATA_FAIL_ALERT_AT):
            self.assertFalse(bot.data_fail_alert(s), f"streak {s} belum wajib alarm")
        self.assertTrue(bot.data_fail_alert(bot.DATA_FAIL_ALERT_AT))

    def test_alert_reminds_every_interval(self):
        at = bot.DATA_FAIL_ALERT_AT
        every = bot.DATA_FAIL_REMIND_EVERY
        self.assertFalse(bot.data_fail_alert(at + 1))
        self.assertFalse(bot.data_fail_alert(at + every - 1))
        self.assertTrue(bot.data_fail_alert(at + every))
        self.assertTrue(bot.data_fail_alert(at + 2 * every))

    def test_no_alert_on_zero_or_negative(self):
        self.assertFalse(bot.data_fail_alert(0))
        self.assertFalse(bot.data_fail_alert(-3))

    def test_streak_persists_and_resets(self):
        """Simulasi finally-block: run gagal semua menaikkan streak, satu run sukses
        mengembalikannya ke 0; alarm hanya pada ambang yang ditentukan."""
        import sqlite3, tempfile
        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        conn = sqlite3.connect(tmp.name)
        conn.execute("CREATE TABLE state (key TEXT PRIMARY KEY, value TEXT)")

        streak = 0
        for fails, ok in [(1, 0), (4, 0), (7, 0)]:
            prev = streak
            streak = 0 if ok > 0 else prev + fails
            conn.execute(
                "INSERT OR REPLACE INTO state (key, value) VALUES ('data_fail_streak', ?)",
                (str(streak),),
            )
            conn.commit()
        self.assertEqual(streak, 12)
        self.assertTrue(bot.data_fail_alert(streak))
        streak = 0 if 1 > 0 else streak  # run dengan _RUN_DATA_OK > 0
        conn.execute("UPDATE state SET value='0' WHERE key='data_fail_streak'")
        conn.commit()
        self.assertEqual(conn.execute("SELECT value FROM state WHERE key='data_fail_streak'").fetchone()[0], "0")
        self.assertFalse(bot.data_fail_alert(streak))
        conn.close()
        os.unlink(tmp.name)

    def test_evaluate_signal_counts_data_gate(self):
        """Gerbang data evaluate_signal wajib menggerakkan akumulator run."""
        bot._RUN_DATA_FAILS = 0
        bot._RUN_DATA_OK = 0
        calibrated = {"XAUUSD:INTRADAY": {"enabled": True, "updated_at": bot.now_utc_iso()}}
        with mock.patch.object(bot, "fetch_pair_locked", return_value=(None, None, None)), \
             mock.patch.object(bot, "fetch_live_microstructure", return_value={"div_bps": 0.0, "cross_venue": ""}), \
             mock.patch.object(bot, "news_blackout", return_value=False), \
             mock.patch.object(bot, "rollover_blackout", return_value=False), \
             mock.patch.object(bot, "weekend_gap_blackout", return_value=False):
            bot.evaluate_signal("XAUUSD", "INTRADAY", calibrated=calibrated)
        self.assertEqual(bot._RUN_DATA_FAILS, 1)
        self.assertEqual(bot._RUN_DATA_OK, 0)

        df = __import__("pandas").DataFrame(
            {"Open": [1.0], "High": [1.0], "Low": [1.0], "Close": [1.0], "Volume": [1]},
            index=__import__("pandas").date_range("2026-12-16", periods=1, freq="30min", tz="UTC"),
        )
        with mock.patch.object(bot, "fetch_pair_locked", return_value=(df, df, "t:s")), \
             mock.patch.object(bot, "fetch_live_microstructure", return_value={"div_bps": 0.0, "cross_venue": ""}), \
             mock.patch.object(bot, "news_blackout", return_value=False), \
             mock.patch.object(bot, "rollover_blackout", return_value=False), \
             mock.patch.object(bot, "weekend_gap_blackout", return_value=False), \
             mock.patch.object(bot, "compute_indicators", side_effect=lambda d: d), \
             mock.patch.object(bot, "extract_arrays", return_value=None), \
             mock.patch.object(bot, "extract_causal_swings", return_value=(None, None)), \
             mock.patch.object(bot, "precompute_signals_for_threshold", side_effect=RuntimeError("stop-here")):
            try:
                bot.evaluate_signal("XAUUSD", "INTRADAY", calibrated=calibrated)
            except RuntimeError:
                pass
        self.assertEqual(bot._RUN_DATA_OK, 1)
        bot._RUN_DATA_FAILS = 0
        bot._RUN_DATA_OK = 0


class TestBattleReadySources(unittest.TestCase):
    def test_dead_yahoo_xauusd_removed(self):
        names = [g["name"] for g in bot.INSTRUMENTS["XAUUSD"]["source_groups"]]
        self.assertNotIn("yahoo_xauusd", names)
        symbols = [g["symbol"] for g in bot.INSTRUMENTS["XAUUSD"]["source_groups"]]
        self.assertNotIn("XAUUSD=X", symbols)

    def test_yahoo_gcf_fallback_still_present(self):
        symbols = [g["symbol"] for g in bot.INSTRUMENTS["XAUUSD"]["source_groups"]]
        self.assertIn("GC=F", symbols)

    def test_version_bumped(self):
        self.assertTrue(bot.BOT_VERSION.startswith("v4.9.21"))


if __name__ == "__main__":
    unittest.main()
