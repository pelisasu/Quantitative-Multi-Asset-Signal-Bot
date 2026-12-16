"""v4.9.17 — XAUUSD:INTRADAY history fetch tidak lagi 'insufficient history'.

Akar masalah: syarat lama min_ent=12000 bar 30m mustahil dipenuhi — TwelveData
mentok ~9999 (paginasi plan) dan PAXG pasca-filter CME ~8100 dari 12000 raw.
Fix: min_ent 5500 (±114 hari 30m), TwelveData outputsize=10000, PAXG tgt=11000
raw dgn max_batches=12. Rujukan: instruksi pemilik (RN-022 lanjutan).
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


_TD_SRC = {"name": "td_xau", "type": "twelvedata", "symbol": "XAU/USD", "multiplier": 1.0, "offset": 0.0}
_PAXG_SRC = {
    "name": "binance_paxg", "type": "paxg", "symbol": "PAXGUSDT",
    "multiplier": 1.0, "offset": 0.0, "spot_calibrate": True,
}


def _fetch_with_mocks(src, instrument, mode, history, fetcher_name):
    df = _mk_df(900, 30)
    captured = {}

    def _capture(*args, **kwargs):
        captured["args"] = args
        captured["kwargs"] = kwargs
        return df

    with mock.patch.object(bot, fetcher_name, side_effect=_capture), \
         mock.patch.object(bot, "_finalize_xau_entry_df", side_effect=lambda d, *a, **k: d), \
         mock.patch.object(bot, "sanitize_and_drop_unclosed", side_effect=lambda d, *a, **k: d):
        htf, ent = bot._fetch_from_src(src, instrument, mode, history=history)
    return captured, htf, ent


class TestXauIntradayHistoryFetch(unittest.TestCase):
    def test_twelvedata_xau_intraday_history_uses_10000_and_min_ent_5500(self):
        captured, htf, ent = _fetch_with_mocks(_TD_SRC, "XAUUSD", "INTRADAY", True, "fetch_twelvedata")
        self.assertIsNotNone(ent)
        self.assertIsNotNone(htf)
        self.assertEqual(captured["args"][2], 10000, "outputsize TwelveData utk XAUUSD:INTRADAY history = 10000")
        self.assertEqual(captured["args"][3], 5500, "min_ent = 5500 (bukan 12000)")
        self.assertEqual(captured["args"][1], "30m")

    def test_paxg_xau_intraday_history_uses_tgt_11000_and_12_batches(self):
        captured, htf, ent = _fetch_with_mocks(_PAXG_SRC, "XAUUSD", "INTRADAY", True, "fetch_paxg")
        self.assertIsNotNone(ent)
        self.assertIsNotNone(htf)
        self.assertEqual(captured["args"][1], 11000, "tgt PAXG = 11000 raw sebelum filter CME")
        self.assertEqual(captured["kwargs"].get("max_batches"), 12)
        self.assertEqual(captured["kwargs"].get("interval"), "30m")

    def test_min_bars_override_dihormati(self):
        df = _mk_df(900, 30)
        captured = {}

        def _capture(*args, **kwargs):
            captured["args"] = args
            return df

        with mock.patch.object(bot, "fetch_twelvedata", side_effect=_capture), \
             mock.patch.object(bot, "_finalize_xau_entry_df", side_effect=lambda d, *a, **k: d), \
             mock.patch.object(bot, "sanitize_and_drop_unclosed", side_effect=lambda d, *a, **k: d):
            bot._fetch_from_src(_TD_SRC, "XAUUSD", "INTRADAY", history=True, min_bars_override=800)
        self.assertEqual(captured["args"][3], 800)

    def test_nas100_intraday_tidak_berubah(self):
        nas_src = {"name": "yf_nq", "type": "yfinance", "symbol": "NQ=F", "multiplier": 1.0, "offset": 0.0}
        df = _mk_df(900, 30)
        calls = []

        def _capture(*args, **kwargs):
            calls.append(args)
            return df

        with mock.patch.object(bot, "fetch_yf", side_effect=_capture), \
             mock.patch.object(bot, "_finalize_xau_entry_df", side_effect=lambda d, *a, **k: d), \
             mock.patch.object(bot, "sanitize_and_drop_unclosed", side_effect=lambda d, *a, **k: d):
            bot._fetch_from_src(nas_src, "NAS100", "INTRADAY", history=True)
        # panggilan 1: 30m entry (59d); panggilan 2: 1h HTF (720d) — jalur v4.9.16
        self.assertEqual(calls[0][1], "30m")
        self.assertEqual(calls[0][3], 650, "NAS100:INTRADAY tetap min_ent 650 (v4.9.16)")
        self.assertEqual(calls[1][1], "1h")

    def test_non_history_tidak_berubah(self):
        # Live path (history=False) wajib memakai tf["min_bars_entry"], bukan 5500
        # v4.9.19 (RN-038): _td_out live INTRADAY 400 -> 2000 (HTF 4h butuh >=160 bar)
        tf_min = bot.TIMEFRAMES["INTRADAY"]["min_bars_entry"]
        captured, htf, ent = _fetch_with_mocks(_TD_SRC, "XAUUSD", "INTRADAY", False, "fetch_twelvedata")
        self.assertIsNotNone(ent)
        self.assertEqual(captured["args"][2], 2000)
        self.assertEqual(captured["args"][3], tf_min)

    def test_swing_tidak_berubah(self):
        # SWING history tetap _hist_min_ent=500 (v4.9.9 R-12 tidak tersentuh)
        captured, htf, ent = _fetch_with_mocks(_TD_SRC, "XAUUSD", "SWING", True, "fetch_twelvedata")
        self.assertIsNotNone(ent)
        self.assertEqual(captured["args"][2], 10000)
        self.assertEqual(captured["args"][3], 500)


if __name__ == "__main__":
    unittest.main()
