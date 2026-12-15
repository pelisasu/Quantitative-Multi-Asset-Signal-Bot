"""v4.9.10 - R-5: lot-floor simulator (live_sizing) di backtest_mtf_fast.

Rujukan: docs/RESEARCH_NOTES.md RN-013. Sizing persis calc_lot() live:
balance ACCOUNT, slot risiko per mode, floor 0.01, lot step, overshoot 1.5x
(sinyal ditolak = skip, sama seperti evaluate_signal live). Tanpa live_sizing,
perilaku lama (sim $10,000 continuous sizing) TIDAK berubah sama sekali.
"""

import os
import sys
import unittest
from unittest import mock

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bot  # noqa: E402


def _flat_arrays(n: int = 400, px: float = 2600.0, freq_min: int = 30):
    idx = pd.date_range("2026-01-05", periods=n, freq=f"{freq_min}min", tz="UTC")
    o = np.full(n, px)
    ent_a = {"Open": o, "High": o.copy(), "Low": o.copy(), "Close": o.copy()}
    open_ts = bot._to_epoch_sec(idx)
    sc = [None] * n
    atr = 2.0  # sl_dist = sl_mult * atr = 4.0 -> 0.01 lot = $4 risiko
    sc[100] = ("BUY", atr)
    sc[250] = ("SELL", atr)
    return ent_a, open_ts, sc


class TestR5LiveSizing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ent_a, cls.open_ts, cls.sc = _flat_arrays()
        cls.args = (cls.ent_a, cls.open_ts, cls.sc, "XAUUSD", "INTRADAY", 2.0, 3.8)

    def test_default_behavior_unchanged(self):
        """Tanpa live_sizing: hasil identik dengan perilaku lama (regresi 0)."""
        r_default = bot.backtest_mtf_fast(*self.args, min_trades=1)
        r_explicit = bot.backtest_mtf_fast(*self.args, min_trades=1, live_sizing=False)
        self.assertEqual(r_default["trades"], r_explicit["trades"])
        self.assertEqual(r_default["trades_r"], r_explicit["trades_r"])
        self.assertEqual(r_default["equity_curve"], r_explicit["equity_curve"])
        self.assertEqual(r_default["live_rejects"], 0)
        self.assertAlmostEqual(r_default["equity_curve"][0], 10000.0)
        self.assertGreater(r_default["trades"], 0, "flat market harus tetap mengeksekusi sinyal")

    def test_live_sizing_starts_at_real_balance(self):
        with mock.patch.dict(bot.ACCOUNT, {"balance": 1853.10}):
            r = bot.backtest_mtf_fast(*self.args, min_trades=1, live_sizing=True)
        self.assertAlmostEqual(r["equity_curve"][0], 1853.10)
        self.assertEqual(r["live_rejects"], 0)  # SL $4 <= 1.5x budget $20.85
        self.assertEqual(r["trades"], 2)

    def test_overshoot_rejections_match_live_rule(self):
        """Saldo $100: budget 0.75% = $0.75, batas overshoot 1.5x = $1.125.
        SL $4 -> 0.01 lot melewati batas -> SEMUA sinyal ditolak (parity live)."""
        with mock.patch.dict(bot.ACCOUNT, {"balance": 100.0}):
            r_live = bot.backtest_mtf_fast(*self.args, min_trades=1, live_sizing=True)
        self.assertEqual(r_live["trades"], 0)
        self.assertEqual(r_live["live_rejects"], 2)

    def test_live_sizing_calls_calc_lot_with_mode_risk_slot(self):
        """Paritas kontrak: calc_lot dipanggil dgn balance statis & slot risiko mode."""
        calls = []
        real_calc_lot = bot.calc_lot

        def spy(balance, risk_pct, sl_dist, contract):
            calls.append((balance, risk_pct, round(sl_dist, 6)))
            return real_calc_lot(balance, risk_pct, sl_dist, contract)

        with mock.patch.dict(bot.ACCOUNT, {"balance": 1853.10, "risk_pct_intraday": 0.75, "risk_pct_scalp": 0.50}):
            with mock.patch.object(bot, "calc_lot", side_effect=spy):
                bot.backtest_mtf_fast(*self.args, min_trades=1, live_sizing=True)
                self.assertTrue(calls)
                for balance, risk_pct, _sl in calls:
                    self.assertAlmostEqual(balance, 1853.10)
                    self.assertAlmostEqual(risk_pct, 0.75)  # slot INTRADAY
                calls.clear()
                bot.backtest_mtf_fast(
                    self.ent_a, self.open_ts, self.sc, "XAUUSD", "SCALPING", 2.0, 3.8,
                    min_trades=1, live_sizing=True,
                )
                for _balance, risk_pct, _sl in calls:
                    self.assertAlmostEqual(risk_pct, 0.50)  # slot SCALPING

    def test_rich_balance_no_rejects_same_trade_count(self):
        """Saldo besar: tidak ada penolakan; keputusan entry/exit sama dengan baseline."""
        with mock.patch.dict(bot.ACCOUNT, {"balance": 1_000_000.0}):
            r_live = bot.backtest_mtf_fast(*self.args, min_trades=1, live_sizing=True)
        r_base = bot.backtest_mtf_fast(*self.args, min_trades=1)
        self.assertEqual(r_live["live_rejects"], 0)
        self.assertEqual(r_live["trades"], r_base["trades"])


if __name__ == "__main__":
    unittest.main()


class TestR5CalibFlag(unittest.TestCase):
    def test_calib_live_sizing_flag_default_off(self):
        """Kill-switch kalibrasi: default OFF (perilaku gerbang tak berubah),
        env BOT_CALIB_LIVE_SIZING=1 menyalakannya."""
        import importlib
        import os
        self.assertFalse(bot.CALIB_LIVE_SIZING)
        src = open(bot.__file__, encoding="utf-8").read()
        self.assertIn('os.getenv("BOT_CALIB_LIVE_SIZING", "0")', src)
        self.assertEqual(src.count("live_sizing=CALIB_LIVE_SIZING"), 4)
