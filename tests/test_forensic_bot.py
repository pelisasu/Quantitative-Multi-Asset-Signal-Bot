import json
import math
import os
import sys
import time
from contextlib import contextmanager
import types
import sqlite3
import tempfile
import unittest

try:
    import pandas as pd  # noqa: F401
except ImportError:
    pd = None
from datetime import datetime, timedelta, timezone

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


@contextmanager
def _pinned_balance(value: float):
    """v4.9.0d: kunci saldo eksplisit utk tes — tes tidak boleh bergantung pada
    default BOT_BALANCE (kini saldo riil terverifikasi = 1853.10)."""
    old = bot.ACCOUNT["balance"]
    bot.ACCOUNT["balance"] = float(value)
    try:
        yield
    finally:
        bot.ACCOUNT["balance"] = old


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
        self.assertFalse(bot.market_open("XAUUSD", ny_rollover))
        # v4.9.16: BTCUSD/ETHUSD dihapus — instrumen aktif hanya XAUUSD & NAS100.
        self.assertEqual(set(bot.INSTRUMENTS.keys()), {"XAUUSD", "NAS100"})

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
                "VALUES('2026-12-01T00:00:00Z','XAUUSD','SWING','BUY',3700,3690,3690,3720,3730,3740,0.08,75.0,'OPEN')"
            )
            conn.commit()
            with _pinned_balance(10000.0):
                # v4.9.16: bucket METALS = XAUUSD saja (BTCUSD/ETHUSD dihapus);
                # NAS100 beda bucket (US_EQUITY) sehingga tidak terkena cap METALS.
                self.assertFalse(bot.correlation_cap_ok(conn, "XAUUSD", 50.0))
                self.assertTrue(bot.correlation_cap_ok(conn, "XAUUSD", 25.0))
                self.assertTrue(bot.correlation_cap_ok(conn, "NAS100", 75.0))
                self.assertTrue(bot.portfolio_heat_ok(conn, 75.0))
            conn.close()


class SafetyInvariantTests(unittest.TestCase):
    def test_price_order_invariant_buy_and_sell(self):
        buy = {"direction": "BUY", "entry": 100.0, "sl": 99.0, "tp1": 101.0, "tp2": 102.0, "tp3": 103.0}
        sell = {"direction": "SELL", "entry": 100.0, "sl": 101.0, "tp1": 99.0, "tp2": 98.0, "tp3": 97.0}
        self.assertTrue(bot.validate_price_order(buy))
        self.assertTrue(bot.validate_price_order(sell))
        bad_buy = dict(buy, tp2=100.5)
        bad_sell = dict(sell, tp1=100.5)
        self.assertFalse(bot.validate_price_order(bad_buy))
        self.assertFalse(bot.validate_price_order(bad_sell))

    def test_scalping_flag_is_kill_switch_default_on(self):
        # v4.9.7 (audit #6 #8): flag = kill-switch, kelayakan diputuskan kalibrasi
        # (WF+MC+stress). Default ON; tetap bisa dimatikan via env BOT_ENABLE_SCALPING=0.
        self.assertTrue(bot.ENABLE_SCALPING)

    def test_weekend_gap_blackout_monday_and_sunday(self):
        sun_1900_ny = datetime(2026, 12, 13, 19, 0, tzinfo=bot.NY_TZ).astimezone(timezone.utc)
        mon_0100_ny = datetime(2026, 12, 14, 1, 0, tzinfo=bot.NY_TZ).astimezone(timezone.utc)
        tue_noon_ny = datetime(2026, 12, 15, 12, 0, tzinfo=bot.NY_TZ).astimezone(timezone.utc)
        self.assertTrue(bot.weekend_gap_blackout("XAUUSD", sun_1900_ny))
        self.assertTrue(bot.weekend_gap_blackout("XAUUSD", mon_0100_ny))
        self.assertFalse(bot.weekend_gap_blackout("XAUUSD", tue_noon_ny))
        # v4.9.16: NAS100 (index, bukan kripto) ikut window weekend-gap yang sama.
        self.assertTrue(bot.weekend_gap_blackout("NAS100", sun_1900_ny))

    def test_news_blackout_blocks_within_window_only(self):
        orig = bot.fetch_news_events
        try:
            bot.fetch_news_events = lambda: [("2026-12-14T15:30:00Z", "CPI")]
            near = datetime(2026, 12, 14, 15, 45, tzinfo=timezone.utc)
            far = datetime(2026, 12, 14, 20, 0, tzinfo=timezone.utc)
            self.assertTrue(bot.news_blackout("XAUUSD", near))
            self.assertFalse(bot.news_blackout("XAUUSD", far))
            # v4.9.16: NAS100 ikut news gate (bukan kripto yang di-exempt).
            self.assertTrue(bot.news_blackout("NAS100", near))
        finally:
            bot.fetch_news_events = orig

    def test_signal_id_deterministic_and_discriminating(self):
        a1 = bot.make_signal_id("XAUUSD", "SWING", "2026-12-14T10:00:00Z", "BUY")
        a2 = bot.make_signal_id("XAUUSD", "SWING", "2026-12-14T10:00:00Z", "BUY")
        b = bot.make_signal_id("XAUUSD", "SWING", "2026-12-14T10:00:00Z", "SELL")
        c = bot.make_signal_id("BTCUSD", "SWING", "2026-12-14T10:00:00Z", "BUY")
        self.assertEqual(a1, a2)
        self.assertNotEqual(a1, b)
        self.assertNotEqual(a1, c)
        self.assertEqual(len(a1), 16)

    def test_weekly_drawdown_lock_engages_and_releases(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = sqlite3.connect(os.path.join(tmp, "t.db"))
            bot.db_init(conn)
            now_iso = bot.now_utc_iso()
            row = (now_iso, "XAUUSD", "SWING", "BUY", 2000.0, 1990.0, 1990.0, 2020.0, 2030.0, 2040.0, 0.01, 100.0, "CLOSED_SL", now_iso, -1.1)
            for _ in range(3):
                conn.execute(
                    "INSERT INTO open_trades(opened_ts,instrument,mode,direction,entry,initial_sl,sl,tp1,tp2,tp3,lot,risk_usd,status,closed_ts,r_result) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", row,
                )
            conn.commit()
            with _pinned_balance(10000.0):
                self.assertFalse(bot.weekly_drawdown_locked(conn))
                self.assertTrue(bot.update_weekly_lock(conn))
                self.assertTrue(bot.weekly_drawdown_locked(conn))
            conn.close()

        with tempfile.TemporaryDirectory() as tmp:
            conn = sqlite3.connect(os.path.join(tmp, "t2.db"))
            bot.db_init(conn)
            now_iso = bot.now_utc_iso()
            conn.execute(
                "INSERT INTO open_trades(opened_ts,instrument,mode,direction,entry,initial_sl,sl,tp1,tp2,tp3,lot,risk_usd,status,closed_ts,r_result) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (now_iso, "XAUUSD", "SWING", "BUY", 2000.0, 1990.0, 1990.0, 2020.0, 2030.0, 2040.0, 0.01, 50.0, "CLOSED_SL", now_iso, -1.0),
            )
            conn.commit()
            with _pinned_balance(10000.0):
                self.assertFalse(bot.update_weekly_lock(conn))
                self.assertFalse(bot.weekly_drawdown_locked(conn))
            conn.close()

    def test_circuit_breaker_hibernates_on_loss_streak_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = sqlite3.connect(os.path.join(tmp, "t.db"))
            bot.db_init(conn)
            now_iso = bot.now_utc_iso()
            for rr in (-1.0, -1.0, -1.0):
                conn.execute(
                    "INSERT INTO open_trades(opened_ts,instrument,mode,direction,entry,initial_sl,sl,tp1,tp2,tp3,lot,risk_usd,status,closed_ts,r_result) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (now_iso, "XAUUSD", "SWING", "BUY", 2000.0, 1990.0, 1990.0, 2020.0, 2030.0, 2040.0, 0.01, 50.0, "CLOSED_SL", now_iso, rr),
                )
            conn.commit()
            self.assertFalse(bot.hibernation_active(conn))
            bot.check_circuit_breaker(conn)
            self.assertTrue(bot.hibernation_active(conn))
            conn.close()

        with tempfile.TemporaryDirectory() as tmp:
            conn = sqlite3.connect(os.path.join(tmp, "t2.db"))
            bot.db_init(conn)
            now_iso = bot.now_utc_iso()
            for rr in (1.5, -1.0, -1.0, -1.0):
                conn.execute(
                    "INSERT INTO open_trades(opened_ts,instrument,mode,direction,entry,initial_sl,sl,tp1,tp2,tp3,lot,risk_usd,status,closed_ts,r_result) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (now_iso, "XAUUSD", "SWING", "BUY", 2000.0, 1990.0, 1990.0, 2020.0, 2030.0, 2040.0, 0.01, 50.0, "CLOSED_SL", now_iso, rr),
                )
            conn.commit()
            bot.check_circuit_breaker(conn)
            self.assertFalse(bot.hibernation_active(conn))
            conn.close()

    def test_signal_dedup_lookup_in_db(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = sqlite3.connect(os.path.join(tmp, "t.db"))
            bot.db_init(conn)
            sid = bot.make_signal_id("XAUUSD", "SWING", "2026-12-14T10:00:00Z", "BUY")
            conn.execute(
                "INSERT INTO signals(ts,bar_ts,instrument,mode,direction,signal_id,notified) VALUES(?,?,?,?,?,?,1)",
                ("2026-12-14T10:00:05Z", "2026-12-14T10:00:00Z", "XAUUSD", "SWING", "BUY", sid),
            )
            conn.commit()
            self.assertIsNotNone(conn.execute("SELECT 1 FROM signals WHERE signal_id=? LIMIT 1", (sid,)).fetchone())
            self.assertIsNone(conn.execute("SELECT 1 FROM signals WHERE signal_id=? LIMIT 1", (sid[:-1] + ('0' if sid[-1] != '0' else '1'),)).fetchone())
            conn.close()

    def test_manual_replay_sl_priority_on_ambiguous_bar(self):
        try:
            import pandas as pd
        except ImportError:
            self.skipTest("pandas unavailable")
        idx = pd.to_datetime(["2026-12-14T10:00:00Z", "2026-12-14T11:00:00Z", "2026-12-14T12:00:00Z"])
        df = pd.DataFrame(
            {"Open": [100.0, 100.0, 100.0], "High": [101.0, 101.0, 103.0],
             "Low": [99.0, 99.0, 100.5], "Close": [100.0, 100.0, 102.0]},
            index=idx,
        )
        # v4.9.0 (adopsi mentor FIX #5): replay memodelkan spread+slippage+gap
        # -> SL tetap prioritas pada bar ambigu, dan hasil SL <= -1R (biaya jujur)
        r_sl = bot._replay_signal_manual(df, "2026-12-14T10:00:00Z", "BUY", 100.0, 99.0, 102.0)
        self.assertIsNotNone(r_sl)
        self.assertLessEqual(r_sl, -1.0)
        r_tp = bot._replay_signal_manual(df, "2026-12-14T11:00:00Z", "BUY", 100.0, 99.0, 102.0)
        self.assertAlmostEqual(r_tp, 2.0)
        r_none = bot._replay_signal_manual(df, "2026-12-14T12:00:00Z", "BUY", 100.0, 99.0, 102.0)
        self.assertIsNone(r_none)
        r_sell = bot._replay_signal_manual(df, "2026-12-14T11:00:00Z", "SELL", 100.0, 101.0, 98.0)
        self.assertIsNotNone(r_sell)
        self.assertLessEqual(r_sell, -1.0)

    def test_reject_counters_accumulate(self):
        bot._REJECTS.clear()
        bot.note_reject("news")
        bot.note_reject("news")
        bot.note_reject("cooldown")
        self.assertEqual(bot._REJECTS["news"], 2)
        self.assertEqual(bot._REJECTS["cooldown"], 1)
        bot._REJECTS.clear()


class V451FeatureTests(unittest.TestCase):
    def test_early_warning_sets_and_resets_risk_scale(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = sqlite3.connect(os.path.join(tmp, "t.db"))
            bot.db_init(conn)
            now_iso = bot.now_utc_iso()
            row = (now_iso, "XAUUSD", "SWING", "BUY", 2000.0, 1990.0, 1990.0, 2020.0, 2030.0, 2040.0, 0.01, 50.0, "CLOSED_SL", now_iso, -1.0)
            for _ in range(5):
                conn.execute(
                    "INSERT INTO open_trades(opened_ts,instrument,mode,direction,entry,initial_sl,sl,tp1,tp2,tp3,lot,risk_usd,status,closed_ts,r_result) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", row,
                )
            conn.commit()
            self.assertAlmostEqual(bot.early_warning_update(conn), 0.5)
            self.assertEqual(bot.state_get(conn, "risk_scale"), "0.5")
            for i in range(6):
                conn.execute(
                    "INSERT INTO open_trades(opened_ts,instrument,mode,direction,entry,initial_sl,sl,tp1,tp2,tp3,lot,risk_usd,status,closed_ts,r_result) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (now_iso, "XAUUSD", "SWING", "BUY", 2000.0, 1990.0, 1990.0, 2020.0, 2030.0, 2040.0, 0.01, 50.0, "CLOSED_TP", now_iso, 2.0),
                )
            conn.commit()
            self.assertAlmostEqual(bot.early_warning_update(conn), 1.0)
            self.assertEqual(bot.state_get(conn, "risk_scale"), "1.0")
            conn.close()

    def test_shadow_signals_table_unique_constraint(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = sqlite3.connect(os.path.join(tmp, "t.db"))
            bot.db_init(conn)
            cols = {r[1] for r in conn.execute("PRAGMA table_info(shadow_signals)").fetchall()}
            self.assertIn("strategy", cols)
            self.assertIn("outcome", cols)
            args = ("2026-12-10T00:00:00Z", "BTCUSD", "SWING", "th70", "BUY", "2026-12-10T09:00:00Z", 1.0, 0.9, 1.2, "OPEN", None)
            conn.execute(
                "INSERT INTO shadow_signals(ts,instrument,mode,strategy,direction,bar_ts,entry,sl,tp,outcome,r_result) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                args,
            )
            conn.execute(
                "INSERT OR IGNORE INTO shadow_signals(ts,instrument,mode,strategy,direction,bar_ts,entry,sl,tp,outcome,r_result) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                args,
            )
            conn.commit()
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM shadow_signals").fetchone()[0], 1)
            conn.close()

    def test_shadow_force_includes_disabled_xau_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = sqlite3.connect(os.path.join(tmp, "t.db"))
            bot.db_init(conn)
            cal = {
                "XAUUSD:SWING": {"enabled": False, "threshold": 66, "sl_mult": 2.0, "tp_mult": 4.8, "oos_pf": 1.07},
                "NAS100:SWING": {"enabled": False, "threshold": 66, "sl_mult": 2.0, "tp_mult": 3.0, "oos_pf": 0.65},
            }
            requested = []
            orig_fetch = bot.fetch_pair_locked
            orig_load = bot.load_calibrated_params

            def fake_fetch(inst, mode, **kw):
                requested.append(f"{inst}:{mode}")
                return None, None, "stub"

            bot.load_calibrated_params = lambda: cal
            bot.fetch_pair_locked = fake_fetch
            try:
                bot.run_shadow_evaluation(conn)
            finally:
                bot.fetch_pair_locked = orig_fetch
                bot.load_calibrated_params = orig_load
            self.assertIn("XAUUSD:SWING", requested)
            self.assertNotIn("NAS100:SWING", requested)
            self.assertIn("sl26", bot.SHADOW_CANDIDATES)
            self.assertEqual(bot.SHADOW_CANDIDATES["sl26"]["sl_override"], 2.6)
            conn.close()

    def test_signal_message_contains_execution_contract(self):
        sig = {
            "instrument": "BTCUSD", "mode": "SWING", "direction": "BUY",
            "bar_ts": "2026-12-10T09:00:00Z", "score": 80, "setup": "trend",
            "regime": "TREND", "entry": 48000.0, "sl": 47400.0,
            "tp1": 48600.0, "tp2": 49200.0, "tp3": 49800.0,
            "lot": 0.02, "risk_warn": False, "risk_usd": 50.0, "adx": 27.0, "rsi": 55.0, "source": "yahoo",
        }
        msg = bot.format_signal_message(sig)
        self.assertIn("15 mnt", msg)
        self.assertIn("30%", msg)
        self.assertIn("tidak trade", msg)


class V484WibDisplayTests(unittest.TestCase):
    """v4.8.4: notif menampilkan jam WIB (UTC+7) di samping UTC — tampilan saja,
    internal tetap UTC. Gagal parse = tanpa WIB, bukan waktu karangan."""

    def test_utc_to_wib_conversion(self):
        self.assertEqual(bot._wib_hhmm("2026-12-11T09:00:00Z"), "16:00 WIB")
        self.assertEqual(bot._wib_hhmm("2026-12-11T17:30:00Z"), "00:30 WIB")  # lintas tengah malam
        self.assertEqual(bot._wib_hhmm("2026-12-11T23:59:00+00:00"), "06:59 WIB")

    def test_invalid_ts_returns_empty(self):
        self.assertEqual(bot._wib_hhmm("bukan-waktu"), "")
        self.assertEqual(bot._wib_hhmm(""), "")

    def test_signal_message_contains_wib(self):
        sig = {
            "instrument": "XAUUSD", "mode": "SWING", "direction": "SELL",
            "bar_ts": "2026-12-11T09:00:00Z", "score": 72, "setup": "trend",
            "regime": "TREND", "entry": 3700.0, "sl": 3710.0,
            "tp1": 3690.0, "tp2": 3680.0, "tp3": 3670.0,
            "lot": 0.03, "risk_warn": False, "risk_usd": 30.0,
            "adx": 25.0, "rsi": 56.0, "source": "binance_paxg",
        }
        msg = bot.format_signal_message(sig)
        self.assertIn("16:00 WIB", msg)
        self.assertIn("09:00:00Z", msg)  # UTC tetap ada (akuntansi penuh)


class V470ShadowFilterTests(unittest.TestCase):
    """v4.6.10: filter kandidat shadow (Hurst & real-yield) wajib strictly-past.
    Kontrak: _make_shadow_allow tanpa filter = None; filter memblok arah yang
    melawan kondisi; hurst None / ry None = blok (fail-closed, bukan fail-open)."""

    def test_no_filter_config_returns_none(self):
        self.assertIsNone(bot._make_shadow_allow({}, lambda i: 0.6, lambda i: 0.0))
        self.assertIsNone(bot._make_shadow_allow({"threshold_delta": 4}, lambda i: 0.6, lambda i: 0.0))

    def test_hurst_min_filter_blocks_low_hurst(self):
        allow = bot._make_shadow_allow({"hurst_min": 0.55},
                                       lambda i: 0.52 if i % 2 == 0 else 0.60,
                                       lambda i: 0.0)
        self.assertIsNotNone(allow)
        self.assertFalse(allow(0, "BUY"))    # hurst 0.52 < 0.55 -> blok
        self.assertTrue(allow(1, "SELL"))    # hurst 0.60 -> lolos

    def test_hurst_none_fails_closed(self):
        allow = bot._make_shadow_allow({"hurst_min": 0.55}, lambda i: None, lambda i: 0.0)
        self.assertFalse(allow(0, "BUY"))    # data tidak cukup = blok, bukan lolos

    def test_macro_yield_direction_filter(self):
        allow = bot._make_shadow_allow({"macro_yield": True}, lambda i: 0.7,
                                       lambda i: 0.15 if i % 2 == 0 else -0.15)
        self.assertIsNotNone(allow)
        self.assertFalse(allow(0, "BUY"))    # yield naik -> BUY emas diblok
        self.assertTrue(allow(0, "SELL"))    # yield naik -> SELL emas lolos
        self.assertTrue(allow(1, "BUY"))     # yield turun -> BUY emas lolos
        self.assertFalse(allow(1, "SELL"))   # yield turun -> SELL emas diblok

    def test_macro_none_fails_closed(self):
        allow = bot._make_shadow_allow({"macro_yield": True}, lambda i: 0.7, lambda i: None)
        self.assertFalse(allow(0, "BUY"))

    def test_fred_series_parser_skips_missing(self):
        class FakeResp:
            ok = True
            text = "DATE,DFII10\n2026-12-04,2.75\n2026-12-05,.\n2026-12-08,2.80\n"
        import unittest.mock as mock
        with mock.patch.object(bot.requests, "get", return_value=FakeResp()):
            rows = bot._fred_series("DFII10")
        self.assertEqual(rows, [("2026-12-04", 2.75), ("2026-12-08", 2.80)])


class V467CurriculumTests(unittest.TestCase):
    """v4.6.7: penerapan kurikulum kuantitatif open-access.
    - Hurst (QuantStart/geom random walk): white noise ~0.5, tren >0.6, OU <0.45.
    - FRED keyless parser (macro emas): CSV -> (last, delta) tanpa API key."""

    def test_hurst_white_noise_near_half(self):
        import numpy as np
        rng = np.random.default_rng(11)
        px = 100.0 + np.cumsum(rng.normal(0, 1.0, 800))
        h = bot._hurst_exponent(px)
        self.assertIsNotNone(h)
        self.assertGreater(h, 0.30)
        self.assertLess(h, 0.70)

    def test_hurst_trending_above_mean_reverting(self):
        import numpy as np
        rng = np.random.default_rng(5)
        trend = 100.0 + np.linspace(0, 60, 600) + np.cumsum(rng.normal(0, 0.4, 600))
        # OU mean-revert
        ou = [100.0]
        for _ in range(600):
            ou.append(ou[-1] + 0.5 * (100.0 - ou[-1]) + rng.normal(0, 1.0))
        ht = bot._hurst_exponent(trend)
        ho = bot._hurst_exponent(np.array(ou))
        self.assertIsNotNone(ht)
        self.assertIsNotNone(ho)
        self.assertGreater(ht, ho)

    def test_fred_parser_sample_csv(self):
        class FakeResp:
            ok = True
            text = "DATE,DFII10\n2026-12-04,2.75\n2026-12-05,.\n2026-12-08,2.80\n2026-12-09,2.83\n"
        import unittest.mock as mock
        bot._FRED_CACHE.pop("DFII10", None)  # v4.8.7: _fred_series kini punya TTL cache
        try:
            with mock.patch.object(bot.requests, "get", return_value=FakeResp()):
                res = bot._fred_last("DFII10", obs_lookback=3)
        finally:
            bot._FRED_CACHE.pop("DFII10", None)
        self.assertIsNotNone(res)
        last, delta = res
        self.assertEqual(last, 2.83)   # titik '.' (missing) dilewati
        self.assertEqual(delta, 0.08)  # posisi 3 baris efektif di atas: 2.83-2.75


class V466MachineFeedTests(unittest.TestCase):
    """v4.6.6: latest_signals.json = umpan mesin-terbaca dari DB.
    Kontrak: hanya sinyal <24 jam, field lengkap, sinyal terbaru duluan."""

    def _insert(self, conn, ts=None, inst="XAUUSD", direction="BUY"):
        # v4.8.8: ts dinamis (relatif now) — tanggal hardcoded membuat tes retak
        # begitu jam sandbox melampaui jendela 24 jam.
        if ts is None:
            ts = bot.now_utc_iso()
        conn.execute(
            "INSERT INTO signals(ts,bar_ts,instrument,mode,direction,entry,sl,tp1,tp2,tp3,"
            "lot,risk_usd,score,setup,regime,source,message,notified,signal_id) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,?)",
            (ts, ts, inst, "SWING", direction, 3700.0, 3690.0, 3710.0, 3720.0, 3730.0,
             0.03, 30.0, 72, "trend", "TREND", "binance_paxg", "m",
             f"sid-{inst}-{direction}-{ts}"),
        )

    def test_export_contents_and_order(self):
        import json as _json
        import os as _os
        import tempfile as _tempfile
        import io as _io
        with _tempfile.TemporaryDirectory() as tmp:
            cwd = _os.getcwd()
            _os.chdir(tmp)
            try:
                conn = sqlite3.connect(_os.path.join(tmp, "t.db"))
                bot.db_init(conn)
                self._insert(conn, inst="BTCUSD")
                self._insert(conn, ts=bot.now_utc_iso(), inst="XAUUSD")
                bot.export_machine_signals(conn)
                data = _json.load(_io.open("latest_signals.json", encoding="utf-8"))
                self.assertEqual(data["schema"], "bot-signals-v1")
                self.assertEqual(len(data["signals"]), 2)
                self.assertEqual(data["signals"][0]["instrument"], "XAUUSD")  # terbaru dulu
                sig = data["signals"][0]
                for k in ("signal_id", "entry", "sl", "tp2", "lot", "bar_ts", "direction"):
                    self.assertIn(k, sig)
                conn.close()
            finally:
                _os.chdir(cwd)

    def test_old_signals_excluded(self):
        import json as _json
        import os as _os
        import tempfile as _tempfile
        import io as _io
        with _tempfile.TemporaryDirectory() as tmp:
            cwd = _os.getcwd()
            _os.chdir(tmp)
            try:
                conn = sqlite3.connect(_os.path.join(tmp, "t.db"))
                bot.db_init(conn)
                self._insert(conn, ts="2020-01-01T00:00:00Z")  # >24 jam
                bot.export_machine_signals(conn)
                data = _json.load(_io.open("latest_signals.json", encoding="utf-8"))
                self.assertEqual(data["signals"], [])
                conn.close()
            finally:
                _os.chdir(cwd)


class V465SchedulerMarginTests(unittest.TestCase):
    """v4.6.5: margin umur sinyal SWING harus menutup lag penjadwal GitHub.
    Bukti forensik: slot cron :53 pernah menyala 12:07 (lag 74 mnt).
    Gap nominal 3 slot = 30 mnt; 30 + lag ~40 = 70 mnt. Batas 90 mnt
    memberi margin; pelindung keras tetap gerbang drift >30% jarak SL."""

    def test_swing_age_covers_scheduler_lag(self):
        self.assertGreaterEqual(bot.MAX_SIGNAL_AGE_MIN["SWING"], 90.0)
        self.assertLessEqual(bot.MAX_SIGNAL_AGE_MIN["SWING"], 120.0)  # tetap anti-basi

    def test_three_hourly_cron_slots_off_round_minutes(self):
        import io as _io
        y = _io.open(".github/workflows/signal_bot.yml", encoding="utf-8").read()
        crons = [ln.split('"')[1] for ln in y.splitlines() if ln.strip().startswith('- cron:')]
        self.assertGreaterEqual(len(crons), 3)  # >=3 slot/jam
        for c in crons:
            m = int(c.split()[0])
            self.assertNotIn(m % 5, (0,), f"menit bulat {m} rawan dibuang scheduler")
        self.assertIn("workflow_run:", y)  # eval instan pasca-audit

    def test_external_scheduler_workflow_dispatch_contract(self):
        # v4.9.17 (RN-024): external scheduler (cron-job.org) memanggil workflow_dispatch
        # (bukan repository_dispatch) supaya PAT fine-grained cukup Actions: Read and write.
        import io as _io
        import yaml as _yaml
        y_raw = _io.open(".github/workflows/signal_bot.yml", encoding="utf-8").read()
        y = _yaml.safe_load(y_raw)
        on = y.get(True) or y.get("on") or {}
        self.assertNotIn("repository_dispatch", on, "repository_dispatch dihapus (keputusan pemilik)")
        wd = on["workflow_dispatch"]
        self.assertEqual(wd["inputs"]["mode"]["default"], "live")
        self.assertIn("live", wd["inputs"]["mode"]["options"])
        conc = y["concurrency"]
        self.assertEqual(conc["cancel-in-progress"], False)  # state-data/db tak terputus di tengah
        self.assertTrue(conc["group"].startswith("bot-pipeline-"))
        self.assertIn("schedule", on)  # cron GitHub tetap cadangan pasif


class V464SignalFormatTests(unittest.TestCase):
    """v4.6.4: pesan sinyal wajib menampilkan TP1/TP2/TP3 lengkap, urut benar,
    label jujur (yang dites = SL+TP2), dan sumber data."""

    def _sig(self, direction="BUY"):
        return {
            "instrument": "XAUUSD", "mode": "SWING", "direction": direction,
            "bar_ts": "2026-12-11T09:00:00Z", "score": 72, "setup": "trend",
            "regime": "TREND", "entry": 3700.0, "sl": 3690.0,
            "tp1": 3710.0, "tp2": 3720.0, "tp3": 3730.0,
            "lot": 0.03, "risk_warn": False, "risk_usd": 30.0,
            "adx": 25.0, "rsi": 56.0, "source": "binance_paxg",
        }

    def test_full_tp_levels_present_and_ordered(self):
        # v4.8.7: gaya manual — TP2 = target utama; TP1/TP3 tampil sbg referensi
        msg = bot.format_signal_message(self._sig("BUY"))
        self.assertIn("TP2 (target utama):", msg)
        self.assertIn("ref TP1", msg)
        self.assertIn("3710.00", msg)
        self.assertIn("3730.00", msg)
        self.assertIn("Mode", msg)
        self.assertIn("1 SL + 1 TP2", msg)

    def test_sell_levels_reversed(self):
        sig = self._sig("SELL")
        sig.update({"sl": 3710.0, "tp1": 3690.0, "tp2": 3680.0, "tp3": 3670.0})
        msg = bot.format_signal_message(sig)
        # SELL: TP2 utama 3680, lalu referensi TP1 3690 dan TP3 3670 tampil
        self.assertIn("3680.00", msg)
        self.assertIn("3690.00", msg)
        self.assertIn("3670.00", msg)

    def test_honest_label_and_source(self):
        msg = bot.format_signal_message(self._sig())
        self.assertIn("tanpa partial/trail", msg)
        self.assertIn("1 SL + 1 TP2", msg)
        self.assertIn("binance_paxg", msg)
        self.assertIn("Sumber data", msg)


class CommitteeEngineTests(unittest.TestCase):
    """v4.6.0: engine pantulan (mean-reversion) & level (Donchian bounce).
    Kontrak: format sig_cache identik dengan engine tren, anti-lookahead
    (tidak ada sinyal pada i >= n-2), gate pasar dihormati."""

    def _synth_arrays(self, n=140):
        import numpy as np
        rng = np.random.default_rng(7)
        close = 2000.0 + np.cumsum(rng.normal(0, 1.0, n))
        open_ = close + rng.normal(0, 0.3, n)
        high = np.maximum(open_, close) + np.abs(rng.normal(0, 0.5, n))
        low = np.minimum(open_, close) - np.abs(rng.normal(0, 0.5, n))
        a = {
            "Open": open_, "High": high, "Low": low, "Close": close,
            "Volume": np.ones(n),
            "rsi14": np.full(n, 50.0),
            "mad_zscore20": np.zeros(n),
            "atr14": np.full(n, 5.0),
        }
        return a

    def test_reversion_generator_buy_at_extreme_and_no_lookahead(self):
        import numpy as np
        a = self._synth_arrays()
        n = len(a["Close"])
        # Bar i=90: ekstrem bearish (RSI 25, z -2.5) + candle konfirmasi bullish
        a["rsi14"][90] = 25.0
        a["mad_zscore20"][90] = -2.5
        a["Open"][90], a["Close"][90] = 1990.0, 1995.0
        a["High"][90] = 1996.0
        a["Low"][90] = 1989.0
        dts = [datetime(2026, 12, 1, tzinfo=timezone.utc)] * n
        cache = bot.precompute_signals_reversion(
            a, dts, "XAUUSD", "SWING", rsi_hi=68.0, rsi_lo=32.0, z_min=2.2
        )
        self.assertEqual(cache[90], ("BUY", 5.0))
        # Anti-lookahead: tidak boleh ada sinyal di dua bar terakhir
        for i in range(n - 2, n):
            self.assertIsNone(cache[i])
        # Kebalikan: ekstrem bullish + candle bearish = SELL
        a2 = self._synth_arrays()
        a2["rsi14"][90] = 72.0
        a2["mad_zscore20"][90] = 2.4
        a2["Open"][90], a2["Close"][90] = 2000.0, 1994.0
        a2["High"][90] = 2001.0
        a2["Low"][90] = 1993.0
        cache2 = bot.precompute_signals_reversion(
            a2, dts, "XAUUSD", "SWING", rsi_hi=68.0, rsi_lo=32.0, z_min=2.2
        )
        self.assertEqual(cache2[90], ("SELL", 5.0))

    def test_level_generator_buys_donchian_low_bounce(self):
        import numpy as np
        a = self._synth_arrays(n=140)
        n = len(a["Close"])
        # Bangun kanal flat lalu bar i=105 menyentuh batas bawah dan balik (body>0)
        # (loop generator mulai di donchian+80 = 100, jadi sinyal harus >= 100)
        base = 2000.0
        a["Open"][:] = base
        a["Close"][:] = base
        a["High"][:] = base + 1.0
        a["Low"][:] = base - 1.0
        a["Open"][105], a["Close"][105] = base - 4.5, base - 1.5
        a["Low"][105] = base - 5.0   # di bawah min(Low) jendela = base-1.0
        a["High"][105] = base - 1.0
        dts = [datetime(2026, 12, 1, tzinfo=timezone.utc)] * n
        cache = bot.precompute_signals_level(a, dts, "XAUUSD", "SWING", donchian=20)
        self.assertEqual(cache[105], ("BUY", 5.0))
        for i in range(n - 2, n):
            self.assertIsNone(cache[i])
        # Sebelum batas awal loop (donchian+80) wajib kosong
        self.assertIsNone(cache[85])

    def test_committee_variants_registry_shape(self):
        self.assertEqual(set(bot.COMMITTEE_VARIANTS.keys()), {"pantulan", "level"})
        for fam, vars_ in bot.COMMITTEE_VARIANTS.items():
            self.assertEqual(len(vars_), 2)
            for v in vars_:
                self.assertIn("name", v)
        self.assertTrue(hasattr(bot, "run_committee_calibration"))


class KeylessSourceTests(unittest.TestCase):
    """v4.6.3: sumber spot XAU tanpa API key (Swissquote BBO / gold-api) + parser."""

    def test_swissquote_parse_valid_and_garbage(self):
        good = [{"spreadProfilePrices": [{"bid": 3728.641, "ask": 3729.299}]}]
        q = bot._swissquote_parse(good)
        self.assertIsNotNone(q)
        self.assertEqual(q["source"], "swissquote_bbo")
        self.assertEqual(q["mid"], 3728.97)
        self.assertGreaterEqual(q["ask"], q["bid"])
        # payload kotor tidak boleh melempar exception / hasil invalid
        self.assertIsNone(bot._swissquote_parse(None))
        self.assertIsNone(bot._swissquote_parse([]))
        self.assertIsNone(bot._swissquote_parse([{"spreadProfilePrices": [{"bid": 0, "ask": -1}]}]))

    def test_goldapi_parse_valid_and_garbage(self):
        q = bot._goldapi_parse({"price": 3727.969971})
        self.assertIsNotNone(q)
        self.assertEqual(q["mid"], 3727.97)
        self.assertIsNone(bot._goldapi_parse({"price": None}))
        self.assertIsNone(bot._goldapi_parse({}))
        self.assertIsNone(bot._goldapi_parse(None))

    def test_xauusd_source_chain_has_keyless_ohlc(self):
        types = [g["type"] for g in bot.INSTRUMENTS["XAUUSD"]["source_groups"]]
        self.assertIn("paxg", types)
        self.assertIn("kraken", types)
        self.assertIn("coinbase", types)
        calibrated = [g["name"] for g in bot.INSTRUMENTS["XAUUSD"]["source_groups"] if g.get("spot_calibrate")]
        self.assertTrue(set(calibrated) >= {"binance_paxg", "kraken_paxg", "coinbase_paxg"})


class V485ForensicAuditTests(unittest.TestCase):
    """v4.8.5: tindak lanjut audit forensik eksternal bot.py.
    RSK-01 -> transparansi news gate + opsi fail-closed;
    EXE-01 -> batas waktu keras sinyal tampil di pesan;
    ARC-04 -> fail-fast dependensi inti saat startup."""

    def setUp(self):
        self._old_fallback = dict(bot._NEWS_FALLBACK)
        self._old_block = bot.NEWS_STALE_BLOCK
        self.addCleanup(self._restore)

    def _restore(self):
        bot._NEWS_FALLBACK.clear()
        bot._NEWS_FALLBACK.update(self._old_fallback)
        bot.NEWS_STALE_BLOCK = self._old_block

    def test_news_gate_status_reports_stale_cache_and_fail_closed_option(self):
        # mode cache usang 48j -> stale=True; default fail-open (fail_closed=False)
        bot._NEWS_FALLBACK.update({"mode": "cache", "age_h": 48.0})
        bot.NEWS_STALE_BLOCK = False
        orig_fetch = bot.fetch_news_events
        bot.fetch_news_events = lambda: []  # tanpa jaringan
        try:
            st = bot.news_gate_status("XAUUSD")
        finally:
            bot.fetch_news_events = orig_fetch
        self.assertEqual(st["mode"], "cache")
        self.assertEqual(st["age_h"], 48.0)
        self.assertTrue(st["stale"])
        self.assertFalse(st["fail_closed"])
        self.assertFalse(st["blackout"])  # default tetap fail-open

    def test_news_stale_block_makes_blackout_true_when_enabled(self):
        # dengan BOT_NEWS_STALE_BLOCK aktif + cache usang -> blackout (fail-closed)
        bot._NEWS_FALLBACK.update({"mode": "cache", "age_h": bot.NEWS_STALE_MAX_AGE_H + 5.0})
        bot.NEWS_STALE_BLOCK = True
        orig_fetch = bot.fetch_news_events
        bot.fetch_news_events = lambda: []  # tidak ada event dekat now
        try:
            self.assertTrue(bot.news_blackout("XAUUSD"))
            st = bot.news_gate_status("XAUUSD")
        finally:
            bot.fetch_news_events = orig_fetch
        self.assertTrue(st["fail_closed"])
        self.assertTrue(st["blackout"])

    def test_news_gate_status_mode_none_is_stale_v494(self):
        # v4.9.4 (BUG#3b): mode "none" (tanpa kalender sama sekali) kini dianggap
        # stale — bot tanpa pelindung berita tidak boleh dianggap sehat.
        bot._NEWS_FALLBACK.update({"mode": "none", "age_h": 999.0})
        bot.NEWS_STALE_BLOCK = False
        orig_fetch = bot.fetch_news_events
        bot.fetch_news_events = lambda: []
        try:
            st = bot.news_gate_status("XAUUSD")
        finally:
            bot.fetch_news_events = orig_fetch
        self.assertEqual(st["mode"], "none")
        self.assertIsNone(st["age_h"])
        self.assertTrue(st["stale"])

    def test_signal_message_contains_hard_expiry_line(self):
        sig = {
            "instrument": "XAUUSD", "mode": "SWING", "direction": "BUY",
            "bar_ts": "2026-12-11T09:00:00Z", "score": 72, "setup": "trend",
            "regime": "TREND", "entry": 3700.0, "sl": 3690.0,
            "tp1": 3710.0, "tp2": 3720.0, "tp3": 3730.0,
            "lot": 0.03, "risk_warn": False, "risk_usd": 30.0,
            "adx": 25.0, "rsi": 56.0, "source": "binance_paxg",
        }
        msg = bot.format_signal_message(sig)
        # SWING: bar 09:00Z + 90 mnt = 10:30Z = 17:30 WIB
        self.assertIn("Berlaku s/d:", msg)
        self.assertIn("2026-12-11T11:30:00Z", msg)  # v4.9.7: expiry dari BAR CLOSE (09:00 + 1h + 90m)
        self.assertIn("18:30 WIB", msg)  # v4.9.7: 11:30Z = 18:30 WIB
        self.assertIn("batas keras 90 mnt", msg)

    def test_signal_message_expiry_survives_bad_bar_ts(self):
        sig = {
            "instrument": "XAUUSD", "mode": "SWING", "direction": "SELL",
            "bar_ts": "BUKAN-TANGGAL", "score": 70, "setup": "trend",
            "regime": "RANGE", "entry": 3700.0, "sl": 3710.0,
            "tp1": 3690.0, "tp2": 3680.0, "tp3": 3670.0,
            "lot": 0.03, "risk_warn": False, "risk_usd": 30.0,
            "adx": 25.0, "rsi": 56.0, "source": "binance_paxg",
        }
        msg = bot.format_signal_message(sig)
        self.assertIn("Eksekusi", msg)  # pesan inti tetap utuh
        self.assertNotIn("Berlaku s/d:", msg)  # baris kedaluwarsa dilewati, bukan mengarang

    def test_missing_core_modules_returns_empty_in_ci_env(self):
        self.assertEqual(bot._missing_core_modules(), [])

    def test_require_core_dependencies_fails_fast_on_missing(self):
        orig = bot._missing_core_modules
        bot._missing_core_modules = lambda: ["numpy"]
        try:
            with self.assertRaises(SystemExit) as ctx:
                bot.require_core_dependencies()
            self.assertIn("numpy", str(ctx.exception))
            self.assertIn("pip install", str(ctx.exception))
        finally:
            bot._missing_core_modules = orig

    def test_bot_version_is_single_source_v485(self):
        # v4.8.6: rilis berikutnya menggantikan guard ini — konstanta tunggal tetap divalidasi di V486
        self.assertRegex(bot.BOT_VERSION, r"^v4\.[89]\.")


class V486ForensicAuditTests(unittest.TestCase):
    """v4.8.6: tindak lanjut audit forensik kedua (16 temuan).
    HIGH-01/MED-05 -> rollover window sudah ada (regresi guard);
    HIGH-03 -> vwap jujur utk feed tanpa volume riil;
    CRIT-03 -> minimum total trade OOS utk enable otomatis;
    HIGH-05 -> drift guard env-configurable;
    LOW-01 -> artefak warisan tidak lagi dilacak git."""

    def _ny(self, wd: int, hh: int, mm: int):
        from zoneinfo import ZoneInfo
        return datetime(2026, 12, 7 + wd, hh, mm, tzinfo=ZoneInfo("America/New_York"))

    def test_rollover_blackout_window_1655_1805_ny(self):
        # Senin-Jumat non-krypto: blokir 16:55-18:05 NY (audit HIGH-01/MED-05)
        self.assertTrue(bot.rollover_blackout("XAUUSD", now=self._ny(0, 17, 30)))
        self.assertTrue(bot.rollover_blackout("XAUUSD", now=self._ny(0, 16, 55)))
        self.assertTrue(bot.rollover_blackout("XAUUSD", now=self._ny(0, 18, 5)))
        self.assertFalse(bot.rollover_blackout("XAUUSD", now=self._ny(0, 16, 54)))
        self.assertFalse(bot.rollover_blackout("XAUUSD", now=self._ny(0, 18, 6)))
        self.assertFalse(bot.rollover_blackout("XAUUSD", now=self._ny(0, 12, 0)))
        # v4.9.16: NAS100 (index, bukan kripto) ikut window rollover yang sama.
        self.assertTrue(bot.rollover_blackout("NAS100", now=self._ny(0, 17, 30)))

    def test_vwap_is_nan_for_zero_volume_feed(self):
        import numpy as _np
        if pd is None:
            self.skipTest("pandas tidak tersedia")
        n = 260
        base = 3700.0 + _np.cumsum(_np.sin(_np.arange(n) / 7.0))
        df = pd.DataFrame({
            "Open": base, "High": base + 1.0, "Low": base - 1.0,
            "Close": base + 0.5, "Volume": _np.zeros(n),
        }, index=pd.date_range("2026-01-01", periods=n, freq="1h", tz="UTC"))
        out = bot.compute_indicators(df)
        self.assertTrue(_np.isnan(out["vwap"].iloc[-1]))
        self.assertEqual(float(out["vwap_z"].iloc[-1]), 0.0)

    def test_vwap_computed_when_real_volume_present(self):
        import numpy as _np
        if pd is None:
            self.skipTest("pandas tidak tersedia")
        n = 260
        base = 3700.0 + _np.cumsum(_np.sin(_np.arange(n) / 7.0))
        df = pd.DataFrame({
            "Open": base, "High": base + 1.0, "Low": base - 1.0,
            "Close": base + 0.5, "Volume": _np.abs(_np.sin(_np.arange(n)) ) * 1000 + 10,
        }, index=pd.date_range("2026-01-01", periods=n, freq="1h", tz="UTC"))
        out = bot.compute_indicators(df)
        self.assertTrue(math.isfinite(float(out["vwap"].iloc[-1])))

    def test_min_oos_trades_gate_default_20(self):
        self.assertEqual(int(bot.GLOBAL["bt_min_oos_trades"]), 20)

    def test_drift_frac_env_default_030(self):
        self.assertIsInstance(bot.MAX_ENTRY_DRIFT_FRAC, float)
        self.assertEqual(bot.MAX_ENTRY_DRIFT_FRAC, 0.30)

    def test_legacy_artifacts_not_tracked(self):
        # verifikasi via git index (bukan keberadaan file lokal di sandbox)
        import subprocess
        for legacy in ("trading_signals_v4.db", "trading_signals.db",
                       "calibrated_params_v4.json", "backtest_performance_v3.png"):
            r = subprocess.run(["git", "ls-files", "--", legacy],
                               capture_output=True, text=True, cwd=bot_root())
            self.assertEqual(r.stdout.strip(), "", f"artefak warisan masih dilacak: {legacy}")

    def test_bot_version_v487(self):
        # v4.9.12: bandingkan numerik (leksikal rusak sejak v4.9.10)
        # v4.9.16: versi ber-suffix ("v4.9.16-XAU-NAS") — bandingkan bagian numerik.
        _base = bot.BOT_VERSION.lstrip("v").split("-")[0]
        self.assertEqual(tuple(int(x) for x in _base.split(".")), (4, 9, 20))

    def test_news_cache_write_back_to_state_db(self):
        # v4.8.7 (adopsi hardening): fetch sukses -> kaliber ditulis ke state DB,
        # sehingga circuit breaker 7-hari benar-benar punya data utk dibaca.
        import unittest.mock as mock
        conn = sqlite3.connect(":memory:")
        bot.db_init(conn)
        old_conn = bot._state_conn_ref.get("conn")
        old_cache = dict(bot._NEWS_CACHE)
        bot._state_conn_ref["conn"] = conn
        bot._NEWS_CACHE["ts"], bot._NEWS_CACHE["events"] = 0.0, None
        xml = ("<rss><event><country>USD</country><impact>high</impact>"
               "<title>CPI</title><date>2099-01-01</date><time>8:30am</time></event></rss>")
        class FakeResp:
            ok = True
            content = xml.encode()
        try:
            with mock.patch.object(bot.requests, "get", return_value=FakeResp()):
                ev = bot.fetch_news_events()
            self.assertTrue(ev)  # event ter-parse
            raw = bot.state_get(conn, "news_cache")
            self.assertIsNotNone(raw)
            self.assertIn("events", raw)
        finally:
            bot._state_conn_ref["conn"] = old_conn
            bot._NEWS_CACHE.clear(); bot._NEWS_CACHE.update(old_cache)
            conn.close()

    def test_effective_balance_default_unchanged(self):
        # TRACK_EQUITY default 0 -> perilaku lama: balance tetap
        old = bot.TRACK_EQUITY
        bot.TRACK_EQUITY = False
        try:
            self.assertEqual(bot.effective_balance(None), float(bot.ACCOUNT["balance"]))
        finally:
            bot.TRACK_EQUITY = old

    def test_effective_balance_uses_realized_pnl_when_enabled(self):
        old = bot.TRACK_EQUITY
        bot.TRACK_EQUITY = True
        conn = sqlite3.connect(":memory:")
        bot.db_init(conn)
        try:
            conn.execute(
                "INSERT INTO open_trades (opened_ts, instrument, mode, direction, entry, initial_sl, sl, tp1, tp2, tp3, lot, risk_usd, r_result, status) "
                "VALUES ('2026-12-11T00:00:00Z','XAUUSD','SWING','BUY',3700.0,3690.0,3690.0,3710.0,3720.0,3730.0,0.01,30.0,-2.0,'SL')"
            )
            conn.commit()
            eff = bot.effective_balance(conn)
            self.assertEqual(eff, float(bot.ACCOUNT["balance"]) - 60.0)
        finally:
            bot.TRACK_EQUITY = old
            conn.close()

    def test_run_self_test_passes(self):
        bot.run_self_test()  # tidak boleh raise AssertionError


def bot_root() -> str:
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))



class V488ForensicAuditTests(unittest.TestCase):
    """v4.8.8: tindak lanjut audit harian 22:38 (user-pasted).
    1) fix urutan news_gate_status: news_blackout() (yang memicu fetch &
       update _NEWS_FALLBACK) WAJIB dipanggil SEBELUM membaca fallback,
       agar mode tidak tertangkap 'unknown' palsu.
    2) transparansi shadow: kunci nonaktif oleh kalibrasi yang punya
       histori shadow dilaporkan, tidak menghilang diam-diam."""

    def setUp(self):
        self._old_fallback = dict(bot._NEWS_FALLBACK)
        self._old_block = bot.NEWS_STALE_BLOCK
        self.addCleanup(self._restore)

    def _restore(self):
        bot._NEWS_FALLBACK.clear()
        bot._NEWS_FALLBACK.update(self._old_fallback)
        bot.NEWS_STALE_BLOCK = self._old_block

    def test_news_gate_status_reads_fallback_after_fetch(self):
        # fallback kosong (unknown) + fetch yang mengubah fallback jadi cache ->
        # status harus melaporkan mode hasil fetch, BUKAN 'unknown' palsu.
        bot._NEWS_FALLBACK.clear()
        orig_fetch = bot.fetch_news_events
        orig_blackout = bot.news_blackout

        def fake_fetch():
            bot._NEWS_FALLBACK["mode"] = "cache"
            bot._NEWS_FALLBACK["age_h"] = 0.0
            return []

        def fake_blackout(inst):
            fake_fetch()  # jalur nyata: news_blackout memicu fetch
            return False

        bot.fetch_news_events = fake_fetch
        bot.news_blackout = fake_blackout
        try:
            st = bot.news_gate_status("XAUUSD")
        finally:
            bot.fetch_news_events = orig_fetch
            bot.news_blackout = orig_blackout
        self.assertEqual(st["mode"], "cache")
        self.assertEqual(st["age_h"], 0.0)
        self.assertFalse(st["stale"])

    def test_news_gate_status_mode_unknown_when_fetch_never_sets_it(self):
        # fetch tidak mengubah fallback -> mode tetap 'unknown' (jujur, bukan palsu)
        bot._NEWS_FALLBACK.clear()
        orig_blackout = bot.news_blackout
        bot.news_blackout = lambda inst: False
        try:
            st = bot.news_gate_status("XAUUSD")
        finally:
            bot.news_blackout = orig_blackout
        self.assertEqual(st["mode"], "unknown")

    def test_disabled_shadow_note_reports_key_with_history(self):
        conn = sqlite3.connect(":memory:")
        bot.db_init(conn)
        conn.execute(
            "INSERT INTO shadow_signals(ts,instrument,mode,strategy,direction,bar_ts,"
            "entry,sl,tp,outcome,r_result) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            ("2026-12-12T00:00:00Z", "ETHUSD", "SWING", "th70", "BUY",
             "2026-12-01T00:00:00Z", 2000.0, 1990.0, 2030.0, "WIN", 1.0),
        )
        conn.commit()
        note = bot._disabled_shadow_note(conn, "ETHUSD:SWING", {"oos_pf": 1.13})
        self.assertIsNotNone(note)
        self.assertIn("ETHUSD SWING", note)
        self.assertIn("NONAKTIF", note)
        self.assertIn("1.13", note)

    def test_disabled_shadow_note_none_for_key_without_history(self):
        conn = sqlite3.connect(":memory:")
        bot.db_init(conn)
        self.assertIsNone(bot._disabled_shadow_note(conn, "NAS100:SWING", {"oos_pf": 0.98}))


class V489LayeredAnalysisTests(unittest.TestCase):
    """v4.9.0 (adopsi mentor v5.1.0): analisis 5-lapis XAUUSD kini terintegrasi
    (gerbang live evaluate_signal + pesan Telegram + --mode xau-brief).
    Aturan tetap konservatif: CHOPPY/NETRAL/pasar tutup -> LEWATI; tanpa BOS -> TUNGGU."""

    def _synth(self, trend_up: bool, n: int = 260):
        import pandas as pd
        import numpy as np
        idx = pd.date_range("2026-11-01", periods=n, freq="15min", tz="UTC")
        drift = 0.6 if trend_up else -0.6
        rng = np.random.RandomState(7)
        closes = 3700 + np.cumsum(drift + rng.normal(0, 0.4, n))
        opens = np.concatenate([[closes[0]], closes[:-1]])
        hi = np.maximum(opens, closes) + np.abs(rng.normal(0, 0.3, n))
        lo = np.minimum(opens, closes) - np.abs(rng.normal(0, 0.3, n))
        df = pd.DataFrame({"Open": opens, "High": hi, "Low": lo, "Close": closes,
                           "Volume": np.full(n, 100.0)}, index=idx)
        return df

    def test_insufficient_data_is_lewati(self):
        import pandas as pd
        df = pd.DataFrame({"Open": [1], "High": [1], "Low": [1], "Close": [1], "Volume": [1]},
                          index=pd.date_range("2026-12-01", periods=1, freq="15min", tz="UTC"))
        r = bot.analyze_xau_5layer_df(df, df, "SWING")
        self.assertEqual(r["verdict"], "LEWATI (NO TRADE)")

    def test_trending_up_is_bullish_and_clean(self):
        df = self._synth(trend_up=True)
        r = bot.analyze_xau_5layer_df(df, df, "SWING")
        self.assertEqual(r["bias"], "BULLISH")
        self.assertIn(r["struktur"], ("BERSIH", "CHOPPY"))
        self.assertIn("tp_ref", r)
        self.assertIn("sl_ref", r)

    def test_flat_choppy_is_lewati(self):
        import pandas as pd
        import numpy as np
        n = 260
        idx = pd.date_range("2026-11-01", periods=n, freq="15min", tz="UTC")
        rng = np.random.RandomState(3)
        closes = 3700 + rng.normal(0, 0.25, n).cumsum() * 0.2
        opens = np.concatenate([[closes[0]], closes[:-1]])
        df = pd.DataFrame({"Open": opens, "High": np.maximum(opens, closes) + 0.1,
                           "Low": np.minimum(opens, closes) - 0.1, "Close": closes,
                           "Volume": np.full(n, 100.0)}, index=idx)
        r = bot.analyze_xau_5layer_df(df, df, "SWING")
        self.assertIn(r["verdict"], ("LEWATI (NO TRADE)", "TUNGGU KONFIRMASI"))
        if r["verdict"] == "LEWATI (NO TRADE)":
            self.assertTrue(r["struktur"] == "CHOPPY" or r["bias"] == "NETRAL")

    def test_format_5layer_block(self):
        sig = {"instrument": "XAUUSD", "direction": "BUY", "mode": "SWING",
               "entry": 3743.0, "sl": 3700.0, "tp1": 3760.0, "tp2": 3780.0, "tp3": 3800.0,
               "xau_5layer": {"bias": "BULLISH", "wave_phase": "IMPULS", "struktur": "BERSIH",
                              "adx": 24.0, "er": 0.3, "fib_zone": "3700.00-3710.00", "ob": "BULL_OB [1-2]",
                              "sesi": "Sesi London", "liq_bsl": 3763.1, "liq_ssl": 3704.3,
                              "liq_tag": "EQL", "pemicu": "BOS/CHoCH BULL", "rsi_ltf": 55.0,
                              "ruang_atr": 1.2, "verdict": "EKSEKUSI"}}
        blk = bot._format_xau_5layer_telegram(sig)
        self.assertIn("Analisa 5 Lapis", blk)
        self.assertIn("BULLISH", blk)
        self.assertIn("Invalidasi", blk)
        # bukan XAUUSD -> blok kosong
        sig2 = dict(sig, instrument="BTCUSD")
        self.assertEqual(bot._format_xau_5layer_telegram(sig2), "")

    def test_macro_gate_caches_exist(self):
        # gerbang makro DXY pakai cache TTL — kunci cache & struktur aman
        # v4.9.16: cache BTC dihapus bersama instrumen BTCUSD/ETHUSD.
        self.assertIsInstance(bot._DXY_CACHE, dict)
        self.assertFalse(hasattr(bot, "_BTC_CACHE"))
        self.assertFalse(hasattr(bot, "_btc_intraday_impulse"))
        self.assertEqual(bot._active_instruments(), list(bot.INSTRUMENTS.keys()))


class V490bWorkflowRobustnessTests(unittest.TestCase):
    """v4.9.0b: ketahanan workflow audit — dead-man WAJIB selalu jalan;
    briefing 5-lapis bersifat informasi (kegagalan sementara tidak
    menjatuhkan run yang sudah sukses)."""

    def _steps(self):
        import yaml
        y = yaml.safe_load(open(".github/workflows/bot_audit.yml", encoding="utf-8"))
        for job in y["jobs"].values():
            return job["steps"]
        return []

    def test_deadman_always_runs(self):
        for s in self._steps():
            if "Dead-man" in s.get("name", ""):
                self.assertEqual(s.get("if"), "always()")
                break
        else:
            self.fail("step dead-man tidak ditemukan")

    def test_xau_brief_failure_is_non_fatal(self):
        found = False
        for s in self._steps():
            if "xau-brief" in (s.get("name", "") + str(s.get("run", ""))):
                run = s.get("run", "")
                self.assertIn("--mode xau-brief", run)
                self.assertRegex(run, r"\|\|\s*echo")
                found = True
        self.assertTrue(found, "step xau-brief tidak ditemukan")

    def test_audit_step_always_runs(self):
        for s in self._steps():
            if "forensic audit" in s.get("name", "").lower():
                self.assertEqual(s.get("if"), "always()")
                return
        self.fail("step forensic audit tidak ditemukan")


class V490cShadowContinuityTests(unittest.TestCase):
    """v4.9.0c: statistik shadow WAJIB dibuat satu versi mesin. Saat BOT_VERSION
    berganti, tabel shadow direset + dicatat di audit — bukan dicampur diam-diam."""

    def _conn_with_rows(self):
        conn = sqlite3.connect(":memory:")
        bot.db_init(conn)
        for i in range(3):
            conn.execute(
                "INSERT INTO shadow_signals(ts,instrument,mode,strategy,direction,bar_ts,"
                "entry,sl,tp,outcome,r_result) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (f"2026-12-1{i}T00:00:00Z", "XAUUSD", "SWING", "th70", "BUY",
                 f"2026-12-0{i+1}T00:00:00Z", 3700.0, 3690.0, 3720.0, "WIN", 1.0),
            )
        conn.commit()
        return conn

    def test_reset_on_engine_change(self):
        conn = self._conn_with_rows()
        bot.state_set(conn, "shadow_engine_version", "v4.8.9")
        note = bot._ensure_shadow_engine_continuity(conn)
        self.assertIsNotNone(note)
        self.assertIn("direset", note)
        self.assertIn(bot.BOT_VERSION, note)  # tahan bump versi
        n = conn.execute("SELECT COUNT(*) FROM shadow_signals").fetchone()[0]
        self.assertEqual(n, 0)
        self.assertEqual(bot.state_get(conn, "shadow_engine_version"), bot.BOT_VERSION)

    def test_no_reset_when_same_engine(self):
        conn = self._conn_with_rows()
        bot.state_set(conn, "shadow_engine_version", bot.BOT_VERSION)
        note = bot._ensure_shadow_engine_continuity(conn)
        self.assertIsNone(note)
        n = conn.execute("SELECT COUNT(*) FROM shadow_signals").fetchone()[0]
        self.assertEqual(n, 3)

class V490dOwnerBalanceTests(unittest.TestCase):
    """v4.9.2: saldo riil akun Headway = USD 1.853.10 — TERVERIFIKASI dari screenshot
    MT5 pemilik 2026-12-14 (sebelumnya $1.500 dari konfirmasi lisan 2026-12-13).
    Konsekuensi jujur: dgn lot minimum 0.01, sinyal ber-SL lebar bisa ditolak proteksi
    overshoot — itu pelindung akun, bukan bug."""

    def test_default_balance_is_owner_verified(self):
        src = open(bot.__file__, encoding="utf-8").read()
        self.assertIn('os.getenv("BOT_BALANCE", "1853.10")', src)

    def test_workflows_fallback_owner_verified(self):
        for wf in ("signal_bot.yml", "bot_audit.yml"):
            p = os.path.join(os.path.dirname(bot.__file__), ".github", "workflows", wf)
            src = open(p, encoding="utf-8").read()
            self.assertNotIn("'10000.0'", src)
            self.assertIn("vars.BOT_BALANCE || '1853.10'", src)

    def test_calc_lot_small_account_tight_sl_ok(self):
        # SL ketat (scalping) masih layak dgn saldo $1.500: risiko 0.5% = $7.50
        contract = bot.INSTRUMENTS["XAUUSD"]["contract"]
        lot, risk_usd, warn, reject = bot.calc_lot(1500.0, 0.50, 5.0, contract)
        self.assertEqual(lot, 0.01)
        self.assertLessEqual(risk_usd, 1500.0 * 0.005 * bot.ACCOUNT["max_risk_overshoot"])
        self.assertFalse(reject)

    def test_calc_lot_small_account_wide_sl_rejected(self):
        # SL lebar (swing) pada saldo $1.500 wajib ditolak proteksi overshoot
        contract = bot.INSTRUMENTS["XAUUSD"]["contract"]
        lot, risk_usd, warn, reject = bot.calc_lot(1500.0, 0.75, 25.0, contract)
        self.assertEqual(lot, 0.01)
        self.assertTrue(reject)
        self.assertGreater(risk_usd, 1500.0 * 0.0075 * bot.ACCOUNT["max_risk_overshoot"])


class V490eInternalDoctorTests(unittest.TestCase):
    """v4.9.0e: Dokter Internal — diagnosis mandiri + obat otomatis yang aman."""

    def _fresh_db(self):
        conn = sqlite3.connect(
            os.path.join(tempfile.mkdtemp(), "doc.db")
        )
        bot.db_init(conn)
        return conn

    def test_healthy_db_reports_sehat(self):
        conn = self._fresh_db()
        bot.state_set(conn, "last_shadow_ts", bot.now_utc_iso())
        bot.state_set(conn, "last_cal_ts", bot.now_utc_iso())
        bot.state_set(conn, "news_cache", json.dumps({"ts": time.time(), "events": []}))
        bot.state_set(conn, "tg_fail_streak", "0")
        out = bot.run_internal_doctor(conn)
        self.assertEqual(len(out), 1)
        self.assertIn("SEHAT", out[0])
        conn.close()

    def test_stale_news_cache_retained_v494(self):
        # v4.9.4 (BUG#3a): doktor TIDAK lagi menghapus news_cache — feed FF adalah
        # kalender mingguan, cache 50j masih memuat jadwal sisa minggu; menghapusnya
        # saat feed gagal menjatuhkan gate ke mode "none" (tanpa pelindung berita).
        conn = self._fresh_db()
        old = time.time() - 50 * 3600.0
        raw = json.dumps({"ts": old, "events": [{"ts": "x", "title": "y"}]})
        bot.state_set(conn, "news_cache", raw)
        out = bot.run_internal_doctor(conn)
        self.assertTrue(any("berita" in l for l in out))  # peringatan tetap muncul
        self.assertEqual(bot.state_get(conn, "news_cache"), raw)  # cache DIPERTAHANKAN
        conn.close()

    def test_stalled_shadow_ts_reset(self):
        conn = self._fresh_db()
        old_iso = (bot.now_utc() - timedelta(hours=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
        bot.state_set(conn, "last_shadow_ts", old_iso)
        out = bot.run_internal_doctor(conn)
        self.assertTrue(any("shadow" in l for l in out))
        self.assertEqual(bot.state_get(conn, "last_shadow_ts"), "")  # obat diterapkan
        conn.close()

    def test_overdue_calibration_reset(self):
        conn = self._fresh_db()
        old_iso = (bot.now_utc() - timedelta(hours=40)).strftime("%Y-%m-%dT%H:%M:%SZ")
        bot.state_set(conn, "last_cal_ts", old_iso)
        out = bot.run_internal_doctor(conn)
        self.assertTrue(any("kalibrasi" in l for l in out))
        self.assertEqual(bot.state_get(conn, "last_cal_ts"), "")  # obat diterapkan
        conn.close()

    def test_telegram_blind_is_critical_no_autofix(self):
        conn = self._fresh_db()
        bot.state_set(conn, "tg_fail_streak", "3")
        out = bot.run_internal_doctor(conn)
        self.assertTrue(any("KRITIS" in l and "Telegram" in l for l in out))
        self.assertEqual(bot.state_get(conn, "tg_fail_streak"), "3")  # tidak ada obat otomatis
        conn.close()

    def test_zombie_open_trade_reported(self):
        conn = self._fresh_db()
        old_iso = (bot.now_utc() - timedelta(days=10)).strftime("%Y-%m-%dT%H:%M:%SZ")
        conn.execute(
            "INSERT INTO open_trades(opened_ts,instrument,mode,direction,entry,initial_sl,sl,tp1,tp2,tp3,lot,risk_usd,status) "
            "VALUES(?,'XAUUSD','SWING','BUY',2000,1990,1990,2020,2030,2040,0.01,7.5,'OPEN')",
            (old_iso,),
        )
        conn.commit()
        out = bot.run_internal_doctor(conn)
        self.assertTrue(any("OPEN >7 hari" in l for l in out))
        conn.close()

    def test_tg_note_result_streak(self):
        conn = self._fresh_db()
        old = dict(bot._state_conn_ref)
        bot._state_conn_ref["conn"] = conn
        try:
            bot._tg_note_result(False)
            bot._tg_note_result(False)
            self.assertEqual(bot.state_get(conn, "tg_fail_streak"), "2")
            bot._tg_note_result(True)
            self.assertEqual(bot.state_get(conn, "tg_fail_streak"), "0")
        finally:
            bot._state_conn_ref.clear()
            bot._state_conn_ref.update(old)
        conn.close()

    def test_doctor_mode_in_cli_choices(self):
        src = open(bot.__file__, encoding="utf-8").read()
        self.assertIn('"doctor"', src)


if __name__ == "__main__":
    unittest.main()


def test_bot_audit_workflow_session_only_schedule():
    """v4.9.17 (permintaan pemilik 2026-12-15): Bot Daily Audit hanya jalan di pergantian pasar
    (4 slot jadwal), tanpa pemicu push — tidak boleh spam Telegram saat fase riset/commit aktif."""
    import yaml
    src = open(".github/workflows/bot_audit.yml", encoding="utf-8").read()
    y = yaml.safe_load(src)
    trig = y[True] if True in y else y["on"]
    assert "push" not in trig, "pemicu push harus tetap dihapus"
    assert "workflow_dispatch" in trig
    crons = [s["cron"] for s in trig["schedule"]]
    assert len(crons) == 4, f"harus 4 slot pergantian pasar, dapat {len(crons)}"
    assert crons == ["5 0 * * *", "5 8 * * *", "35 13 * * *", "5 22 * * *"]
    assert y["concurrency"]["group"] == "bot-pipeline-${{ github.ref }}"
    assert y["concurrency"]["cancel-in-progress"] is False
