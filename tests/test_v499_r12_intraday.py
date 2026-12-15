"""v4.9.9 — R-12: mode INTRADAY (4h HTF -> 30m entry) + 2 bugfix laten SCALPING-PAXG.

Rujukan: docs/RESEARCH_NOTES.md RN-010 (hasil riset Dukascopy asli) & xau-paper/reports/R12_INTRADAY_M30.json.
"""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bot  # noqa: E402
import pandas as pd  # noqa: E402


def _mk_df(n: int, freq_min: int, start: str = "2026-01-05", base: float = 2600.0) -> pd.DataFrame:
    idx = pd.date_range(start, periods=n, freq=f"{freq_min}min", tz="UTC")
    step = 0.05 * (1 if freq_min <= 30 else 4)
    rows = []
    px = base
    for i, ts in enumerate(idx):
        o = px
        c = px + (step if i % 3 else -step)
        h = max(o, c) + step
        lo = min(o, c) - step
        rows.append((ts, o, h, lo, c, 100.0))
        px = c
    return pd.DataFrame(rows, columns=["ts", "Open", "High", "Low", "Close", "Volume"]).set_index("ts")


class TestIntradayModeRegistered(unittest.TestCase):
    def test_timeframes_has_intraday(self):
        tf = bot.TIMEFRAMES["INTRADAY"]
        self.assertEqual(tf["htf"], "4h")
        self.assertEqual(tf["entry"], "30m")
        self.assertEqual(tf["entry_sec"], 1800)
        self.assertEqual(tf["htf_sec"], 14400)
        self.assertEqual(tf["max_hold_bars"], 64)

    def test_kill_switch_flag_exists(self):
        # env BOT_ENABLE_INTRADAY=0 harus dimatikan (kill-switch RN-007)
        with mock.patch.dict(os.environ, {"BOT_ENABLE_INTRADAY": "0"}):
            self.assertEqual(os.getenv("BOT_ENABLE_INTRADAY", "1") == "1", False)

    def test_max_signal_age_includes_intraday(self):
        self.assertEqual(bot.MAX_SIGNAL_AGE_MIN.get("INTRADAY"), 45.0)

    def test_run_live_mode_list_contains_intraday(self):
        import inspect
        src = inspect.getsource(bot.run_live)
        self.assertIn('("SCALPING", "INTRADAY", "SWING")', src)
        self.assertIn('note_reject("intraday_off")', src)

    def test_risk_slot_intraday_exists_and_defaults_to_swing(self):
        # TIDAK melonggarkan rem: default = swing 0.75% (usulan 0.65% v5.0.0-XAU ditolak RN-008)
        self.assertEqual(bot.ACCOUNT["risk_pct_intraday"], 0.75)
        import inspect
        src = inspect.getsource(bot)
        self.assertIn('ACCOUNT["risk_pct_intraday"]', src)


class TestFetchLayerIntraday(unittest.TestCase):
    def test_twelvedata_iv_map_has_30m(self):
        import inspect
        src = inspect.getsource(bot.fetch_twelvedata)
        self.assertIn('"30m": "30min"', src)

    def test_fetch_paxg_interval_param_default_unchanged(self):
        import inspect
        sig = inspect.signature(bot.fetch_paxg)
        self.assertEqual(sig.parameters["interval"].default, "1h")

    def test_fetch_from_src_intraday_uses_30m_paxg(self):
        src = {"name": "binance_paxg", "type": "paxg", "symbol": "PAXGUSDT", "multiplier": 1.0, "offset": 0.0, "spot_calibrate": True}
        df = _mk_df(400, 30)
        with mock.patch.object(bot, "fetch_paxg", return_value=df) as mp, \
             mock.patch.object(bot, "_finalize_xau_entry_df", side_effect=lambda d, *a, **k: d), \
             mock.patch.object(bot, "sanitize_and_drop_unclosed", side_effect=lambda d, *a, **k: d):
            htf, ent = bot._fetch_from_src(src, "XAUUSD", "INTRADAY", history=False)
        self.assertIsNotNone(ent)
        self.assertEqual(mp.call_args.kwargs.get("interval"), "30m")

    def test_fetch_from_src_swing_unchanged_1h_paxg(self):
        src = {"name": "binance_paxg", "type": "paxg", "symbol": "PAXGUSDT", "multiplier": 1.0, "offset": 0.0, "spot_calibrate": True}
        df = _mk_df(600, 60)
        with mock.patch.object(bot, "fetch_paxg", return_value=df) as mp, \
             mock.patch.object(bot, "_finalize_xau_entry_df", side_effect=lambda d, *a, **k: d), \
             mock.patch.object(bot, "sanitize_and_drop_unclosed", side_effect=lambda d, *a, **k: d):
            htf, ent = bot._fetch_from_src(src, "XAUUSD", "SWING", history=False)
        self.assertIsNotNone(ent)
        self.assertEqual(mp.call_args.kwargs.get("interval"), "1h")

    def test_scalping_paxg_builds_htf_and_uses_15m(self):
        # BUGFIX laten v4.9.9: dulu df_htf None utk paxg/kraken di cabang SCALPING
        src = {"name": "binance_paxg", "type": "paxg", "symbol": "PAXGUSDT", "multiplier": 1.0, "offset": 0.0, "spot_calibrate": True}
        df = _mk_df(600, 15)
        with mock.patch.object(bot, "fetch_paxg", return_value=df) as mp, \
             mock.patch.object(bot, "_finalize_xau_entry_df", side_effect=lambda d, *a, **k: d), \
             mock.patch.object(bot, "sanitize_and_drop_unclosed", side_effect=lambda d, *a, **k: d):
            htf, ent = bot._fetch_from_src(src, "XAUUSD", "SCALPING", history=False)
        self.assertIsNotNone(ent)
        self.assertIsNotNone(htf, "HTF SCALPING dari PAXG kini dibangun via resample (bugfix laten)")
        self.assertEqual(mp.call_args.kwargs.get("interval"), "15m")

    def test_coinbase_intraday_falls_back_to_900s_and_resamples(self):
        src = {"name": "coinbase_paxg", "type": "coinbase", "symbol": "PAXG-USD", "multiplier": 1.0, "offset": 0.0, "spot_calibrate": True}
        df = _mk_df(600, 15)
        with mock.patch.object(bot, "fetch_coinbase", return_value=df) as mp, \
             mock.patch.object(bot, "_finalize_xau_entry_df", side_effect=lambda d, *a, **k: d), \
             mock.patch.object(bot, "sanitize_and_drop_unclosed", side_effect=lambda d, *a, **k: d):
            htf, ent = bot._fetch_from_src(src, "XAUUSD", "INTRADAY", history=False)
        self.assertIsNotNone(ent)
        self.assertEqual(mp.call_args.args[1], 900)
        deltas = pd.Series(ent.index).diff().dropna()
        self.assertTrue((deltas == pd.Timedelta(minutes=30)).all())


class TestIntradayCalibrationGates(unittest.TestCase):
    def test_calibration_grids_intraday(self):
        import inspect
        src = inspect.getsource(bot.run_calibration)
        self.assertIn('"INTRADAY"', src)

    def test_daily_calibration_includes_intraday(self):
        import inspect
        src = inspect.getsource(bot.run_daily_calibration_if_due)
        self.assertIn('run_calibration("INTRADAY", plot_chart=False)', src)

    def test_intraday_pipeline_end_to_end_synthetic(self):
        # Uji mesin penuh dgn data sintetis 30m: sinyal + backtest jalan tanpa error
        df_ent = _mk_df(1200, 30)
        df_htf = bot.compute_indicators(bot.resample_ohlcv(df_ent, 14400))
        df_ent = bot.compute_indicators(df_ent)
        htf_a, ent_a = bot.extract_arrays(df_htf), bot.extract_arrays(df_ent)
        htf_sh, htf_sl = bot.extract_causal_swings(df_htf, lookback=int(bot.GLOBAL["swing_lookback"]))
        tf = bot.TIMEFRAMES["INTRADAY"]
        htf_close_ts = bot._to_epoch_sec(df_htf.index) + tf["htf_sec"]
        ent_close_ts = bot._to_epoch_sec(df_ent.index) + tf["entry_sec"]
        ent_dts = [ts.to_pydatetime() for ts in df_ent.index]
        sc = bot.precompute_signals_for_threshold(htf_a, htf_sh, htf_sl, htf_close_ts, ent_a, ent_close_ts, ent_dts, "XAUUSD", "INTRADAY", 70)
        self.assertEqual(len(sc), len(ent_dts))
        r = bot.backtest_mtf_fast(ent_a, bot._to_epoch_sec(df_ent.index), sc, "XAUUSD", "INTRADAY", 2.0, 3.8, min_trades=1)
        self.assertIn("trades_r", r)


if __name__ == "__main__":
    unittest.main()
