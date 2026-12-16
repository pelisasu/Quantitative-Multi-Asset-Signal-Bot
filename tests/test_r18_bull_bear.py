"""v4.9.11 - R-18 (RN-014): guardrail Blueprint #3 di laporan sistem lama.

Setiap laporan analisa WAJIB memuat Bull Case DAN Bear Case + level invalidasi
eksplisit - di bot utama (blok Analisa 5 Lapis XAUUSD) dan di OP Pribadi
(revo_analyst). Perubahan murni format/lapor; logika sinyal TIDAK berubah.
"""

import os
import sys
import unittest
from datetime import datetime, timezone

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bot  # noqa: E402
import revo_analyst as ra  # noqa: E402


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


def _df_lower(n: int = 260, freq: str = "1h", base: float = 2300.0, drift: float = 0.5, seed: int = 7):
    rng = np.random.default_rng(seed)
    ts = pd.date_range("2026-01-01", periods=n, freq=freq, tz="UTC")
    close = base + drift * np.arange(n) + rng.normal(0, 0.2, n).cumsum()
    op = np.roll(close, 1)
    op[0] = close[0]
    hi = np.maximum(op, close) + np.abs(rng.normal(0, 0.4, n))
    lo = np.minimum(op, close) - np.abs(rng.normal(0, 0.4, n))
    return pd.DataFrame({"timestamp": ts, "open": op, "high": hi, "low": lo, "close": close, "volume": 1.0})


class TestR18BotBullBear(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        df_ent = bot.compute_indicators(_mk_df(1200, 30))
        df_htf = bot.compute_indicators(bot.resample_ohlcv(df_ent, 14400))
        cls.x = bot.analyze_xau_5layer_df(df_htf, df_ent, "INTRADAY", spread_pts=0.35)

    def test_both_cases_present_and_nonempty(self):
        for k in ("bull_case", "bear_case"):
            self.assertIn(k, self.x, f"field {k} wajib ada (guardrail #3)")
            self.assertTrue(str(self.x[k]).strip(), f"{k} tidak boleh kosong")

    def test_invalidation_levels_present_and_ordered(self):
        il, ish = self.x["invalidation_long"], self.x["invalidation_short"]
        self.assertIsInstance(il, float)
        self.assertIsInstance(ish, float)
        self.assertLess(il, ish, "invalidasi LONG (support) harus di bawah invalidasi SHORT (resistance)")

    def test_telegram_block_contains_both_cases_and_invalidation(self):
        sig = {
            "instrument": "XAUUSD", "direction": "BUY", "entry": 2600.0, "sl": 2590.0,
            "tp1": 2620.0, "tp2": 2640.0, "tp3": 2660.0, "xau_5layer": self.x,
        }
        msg = bot._format_xau_5layer_telegram(sig)
        self.assertIn("\U0001f402", msg)   # bull case label
        self.assertIn("\U0001f43b", msg)   # bear case label
        self.assertIn("Invalidasi", msg)
        self.assertIn(str(self.x["invalidation_long"]), msg)
        self.assertIn(str(self.x["invalidation_short"]), msg)


class TestR18RevoBullBear(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        now = datetime(2026, 12, 15, 14, 2, tzinfo=timezone.utc)
        d1, h4 = _df_lower(300, "1D"), _df_lower(300, "4h")
        h1 = _df_lower(300, "1h", seed=11)
        cls.res = ra.analyze(d1, h4, h1, now)

    def test_both_cases_present_and_nonempty(self):
        for k in ("bull_case", "bear_case"):
            self.assertIn(k, self.res, f"field {k} wajib ada (guardrail #3)")
            self.assertTrue(str(self.res[k]).strip(), f"{k} tidak boleh kosong")

    def test_invalidation_levels_present_and_ordered(self):
        il, ish = self.res["invalidation_long"], self.res["invalidation_short"]
        self.assertIsInstance(il, float)
        self.assertIsInstance(ish, float)
        self.assertLess(il, ish)

    def test_format_message_contains_both_cases_and_invalidation(self):
        st = {"n": 0, "wr": 0.0, "pf": 0.0}
        msg = ra.format_message(self.res, "unit-test", datetime(2026, 12, 15, 14, 2, tzinfo=timezone.utc), st)
        self.assertIn("BULL CASE", msg)
        self.assertIn("BEAR CASE", msg)
        self.assertIn("Invalidasi", msg)

    def test_none_briefing_still_has_both_cases(self):
        """Guardrail #3 berlaku juga saat verdict NONE (laporan satu-sisi dilarang)."""
        res_none = dict(self.res)
        res_none["action"] = "NONE"
        msg = ra.format_message(res_none, "unit-test", datetime(2026, 12, 15, 14, 2, tzinfo=timezone.utc))
        self.assertIn("BULL CASE", msg)
        self.assertIn("BEAR CASE", msg)


if __name__ == "__main__":
    unittest.main()
