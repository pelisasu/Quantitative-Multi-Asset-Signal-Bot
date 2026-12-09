import os
import sys
import types
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

if "requests" not in sys.modules:
    try:
        import requests  # noqa: F401
    except ImportError:
        stub = types.ModuleType("requests")
        stub.get = lambda *a, **k: None
        stub.post = lambda *a, **k: None
        sys.modules["requests"] = stub

import bot


class ForensicBotTests(unittest.TestCase):
    def test_decimal_safe_calc_lot_and_risk_ceiling(self):
        contract = bot.INSTRUMENTS["XAUUSD"]["contract"]
        lot, risk_usd, warn, reject = bot.calc_lot(10000.0, 0.75, 25.0, contract)
        self.assertEqual(lot, 0.03)
        self.assertEqual(risk_usd, 75.0)
        self.assertFalse(warn)
        self.assertFalse(reject)

        lot2, risk2, warn2, reject2 = bot.calc_lot(1000.0, 0.50, 20.0, contract)
        self.assertEqual(lot2, 0.01)
        self.assertEqual(risk2, 20.0)
        self.assertTrue(warn2)
        self.assertTrue(reject2)

    def test_weighted_exit_r_parity_with_taker_fees(self):
        r_sl = bot.compute_weighted_exit_r(
            "BUY", 100000.0, 99000.0, 101000.0, 102000.0, 99000.0,
            tp1_hit=False, tp2_hit=False, tp1_r=1.0, taker_fee_bps=5.0,
        )
        self.assertAlmostEqual(r_sl, -1.0995, places=4)

        r_tp3 = bot.compute_weighted_exit_r(
            "BUY", 100000.0, 99000.0, 101000.0, 102000.0, 103000.0,
            tp1_hit=True, tp2_hit=True, tp1_r=1.0, taker_fee_bps=5.0,
        )
        self.assertAlmostEqual(r_tp3, 1.6491, places=4)

    def test_dst_market_open_and_rollover_blackout(self):
        ny_rollover = datetime(2026, 6, 15, 17, 0, tzinfo=bot.NY_TZ).astimezone(timezone.utc)
        self.assertTrue(bot.rollover_blackout("XAUUSD", ny_rollover))
        self.assertTrue(bot.rollover_blackout("NAS100", ny_rollover))
        self.assertFalse(bot.rollover_blackout("BTCUSD", ny_rollover))
        self.assertFalse(bot.market_open("XAUUSD", ny_rollover))

        ny_rth = datetime(2026, 6, 15, 10, 30, tzinfo=bot.NY_TZ).astimezone(timezone.utc)
        self.assertTrue(bot.market_open("NAS100", ny_rth, mode="SCALPING"))
        self.assertTrue(bot.scalping_session_ok("NAS100", ny_rth))

    def test_state_table_and_daily_calibration_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = sqlite3.connect(os.path.join(tmp, "test.db"))
            bot.db_init(conn)
            self.assertIsNone(bot.state_get(conn, "last_cal_ts"))
            self.assertTrue(bot.calibration_due(conn))

            bot.state_set(conn, "last_cal_ts", bot.now_utc_iso())
            self.assertEqual(bot.state_get(conn, "last_cal_ts"), bot.now_utc_iso())
            self.assertFalse(bot.calibration_due(conn))

            bot.state_set(conn, "last_cal_ts", "2026-01-01T00:00:00Z")
            self.assertTrue(bot.calibration_due(conn))
            conn.close()

    def test_sqlite_schema_and_portfolio_caps(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_file = os.path.join(tmp, "test.db")
            conn = sqlite3.connect(db_file)
            bot.db_init(conn)
            cols = {r[1] for r in conn.execute("PRAGMA table_info(open_trades)").fetchall()}
            self.assertIn("tp1_hit", cols)
            self.assertIn("tp2_hit", cols)
            self.assertIn("max_fav", cols)

            conn.execute(
                "INSERT INTO open_trades(opened_ts,instrument,mode,direction,entry,initial_sl,sl,tp1,tp2,tp3,lot,risk_usd,status) "
                "VALUES('2026-12-01T00:00:00Z','BTCUSD','SWING','BUY',95000,94000,94000,96000,97000,98000,0.08,75.0,'OPEN')"
            )
            conn.commit()
            self.assertFalse(bot.correlation_cap_ok(conn, "ETHUSD", 50.0))
            self.assertTrue(bot.correlation_cap_ok(conn, "ETHUSD", 25.0))
            self.assertTrue(bot.correlation_cap_ok(conn, "XAUUSD", 75.0))
            self.assertTrue(bot.portfolio_heat_ok(conn, 75.0))
            conn.close()


if __name__ == "__main__":
    unittest.main()
