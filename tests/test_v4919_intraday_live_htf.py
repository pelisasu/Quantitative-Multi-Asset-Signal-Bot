"""v4.9.19 (RN-038) — bugfix struktural XAUUSD:INTRADAY live 'no fresh/sufficient data'.

Akar: jalur live INTRADAY (sejak R-12/v4.9.9) menarik hanya min_bars_entry (240) bar
30m (batch pertama PAXG = 1000 raw -> ~681 pasca-CME) sehingga resample HTF 4h
menghasilkan ~93 bar < min_bars_htf 160 -> sanitize_and_drop_unclosed selalu None ->
SEMUA sumber gagal -> '[eval] XAUUSD INTRADAY | skip: no fresh/sufficient data' pada
SETIAP run live (272x tercatat di state produksi; INTRADAY tak pernah dievaluasi).

Fix: live INTRADAY menarik floor tgt = min_bars_htf * (htf_sec/entry_sec) * 1.5
(=1920 raw 30m -> ~1300 pasca-CME -> HTF ~163+); twelvedata live _td_out 400 -> 2000;
yfinance period_entry INTRADAY 15d -> 45d. SWING & SCALPING live tidak berubah.

Rujukan: docs/RESEARCH_NOTES.md RN-038.
"""

import os
import sys
import unittest
from contextlib import ExitStack
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bot  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

NY_TZ = getattr(bot, "NY_TZ", "America/New_York")
TF = bot.TIMEFRAMES["INTRADAY"]
FLOOR_TGT = (TF["min_bars_htf"] * (TF["htf_sec"] // TF["entry_sec"]) * 3) // 2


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


_SRC_PAXG = {"name": "binance_paxg", "type": "paxg", "symbol": "PAXGUSDT", "multiplier": 1.0, "offset": 0.0, "spot_calibrate": True}
_SRC_TD = {"name": "twelvedata_xau", "type": "twelvedata", "symbol": "XAU/USD", "multiplier": 1.0, "offset": 0.0}
_SRC_YF = {"name": "yahoo_gcf", "type": "yfinance", "symbol": "GC=F", "multiplier": 1.0, "offset": 0.0}

_PASSTHRU = (
    ("_finalize_xau_entry_df", lambda d, *a, **k: d),
    ("sanitize_and_drop_unclosed", lambda d, *a, **k: d),
)


def _passthrough(stack) -> None:
    for name, fn in _PASSTHRU:
        stack.enter_context(mock.patch.object(bot, name, side_effect=fn))


class TestIntradayLiveFetchTargets(unittest.TestCase):
    def test_paxg_live_intraday_tgt_covers_htf(self):
        with mock.patch.object(bot, "fetch_paxg", return_value=_mk_df(2000, 30)) as mp, ExitStack() as st:
            _passthrough(st)
            htf, ent = bot._fetch_from_src(_SRC_PAXG, "XAUUSD", "INTRADAY", history=False)
        self.assertIsNotNone(ent)
        tgt = mp.call_args.args[1]
        self.assertEqual(tgt, FLOOR_TGT)
        self.assertEqual(mp.call_args.kwargs.get("interval"), "30m")
        self.assertEqual(mp.call_args.kwargs.get("max_batches"), 2)

    def test_paxg_live_swing_tgt_unchanged(self):
        with mock.patch.object(bot, "fetch_paxg", return_value=_mk_df(600, 60)) as mp, ExitStack() as st:
            _passthrough(st)
            htf, ent = bot._fetch_from_src(_SRC_PAXG, "XAUUSD", "SWING", history=False)
        self.assertIsNotNone(ent)
        self.assertEqual(mp.call_args.args[1], bot.TIMEFRAMES["SWING"]["min_bars_entry"])

    def test_paxg_history_intraday_tgt_unchanged_v4917(self):
        with mock.patch.object(bot, "fetch_paxg", return_value=_mk_df(2000, 30)) as mp, ExitStack() as st:
            _passthrough(st)
            bot._fetch_from_src(_SRC_PAXG, "XAUUSD", "INTRADAY", history=True)
        self.assertEqual(mp.call_args.args[1], 11000)
        self.assertEqual(mp.call_args.kwargs.get("max_batches"), 12)

    def test_twelvedata_live_intraday_outputsize_2000(self):
        with mock.patch.object(bot, "fetch_twelvedata", return_value=_mk_df(2000, 30)) as mp, ExitStack() as st:
            _passthrough(st)
            htf, ent = bot._fetch_from_src(_SRC_TD, "XAUUSD", "INTRADAY", history=False)
        self.assertIsNotNone(ent)
        self.assertEqual(mp.call_args.args[2], 2000)
        self.assertEqual(mp.call_args.args[1], "30m")

    def test_twelvedata_live_scalping_outputsize_unchanged(self):
        with mock.patch.object(bot, "fetch_twelvedata", return_value=_mk_df(400, 15)) as mp, ExitStack() as st:
            _passthrough(st)
            htf, ent = bot._fetch_from_src(_SRC_TD, "XAUUSD", "SCALPING", history=False)
        self.assertIsNotNone(ent)
        self.assertEqual(mp.call_args.args[2], 300)

    def test_intraday_period_entry_45d_others_unchanged(self):
        self.assertEqual(bot.TIMEFRAMES["INTRADAY"]["period_entry"], "45d")
        self.assertEqual(bot.TIMEFRAMES["SCALPING"]["period_entry"], "15d")
        self.assertEqual(bot.TIMEFRAMES["SWING"]["period_entry"], "90d")

    def test_yfinance_live_intraday_uses_tf_period(self):
        with mock.patch.object(bot, "fetch_yf", return_value=_mk_df(1400, 30)) as mp, ExitStack() as st:
            _passthrough(st)
            htf, ent = bot._fetch_from_src(_SRC_YF, "XAUUSD", "INTRADAY", history=False)
        self.assertIsNotNone(ent)
        self.assertEqual(mp.call_args_list[-1].args[2], "45d")


class TestIntradayLiveHtfMath(unittest.TestCase):
    def _cme_aware_30m_df(self, n_valid: int) -> pd.DataFrame:
        """n_valid bar 30m terakhir yang lolos filter CME (kausal, berakhir 'now')."""
        now = pd.Timestamp.now(tz="UTC")
        ts = now.floor("30min")
        keep = []
        while len(keep) < n_valid:
            ny = ts.tz_convert(NY_TZ)
            wd, hr = ny.day_of_week, ny.hour
            if not ((wd == 5) or ((wd == 4) and (hr >= 17)) or ((wd == 6) and (hr < 18)) or (hr == 17)):
                keep.append(ts)
            ts -= pd.Timedelta(minutes=30)
        idx = pd.DatetimeIndex(sorted(keep))
        px = 2600.0 + np.linspace(0.0, 5.0, len(idx))
        return pd.DataFrame(
            {"Open": px, "High": px + 0.5, "Low": px - 0.5, "Close": px + 0.1, "Volume": 100.0},
            index=idx,
        )

    def test_floor_tgt_30m_yields_htf_ge_min_bars(self):
        df = self._cme_aware_30m_df(FLOOR_TGT)
        self.assertEqual(len(df), FLOOR_TGT)
        htf = bot.resample_ohlcv(df, TF["htf_sec"])
        now = pd.Timestamp.now(tz="UTC")
        if (now - htf.index[-1]).total_seconds() < TF["htf_sec"]:
            htf = htf.iloc[:-1]
        self.assertGreaterEqual(len(htf), TF["min_bars_htf"])

    def test_old_tgt_240_fails_htf_min_bars(self):
        """Regresi: perilaku lama (batch pertama 1000 raw -> ~681 pasca-CME) memang di
        bawah min_bars_htf — bukti kuantitatif akar RN-038."""
        df = self._cme_aware_30m_df(681)
        htf = bot.resample_ohlcv(df, TF["htf_sec"])
        now = pd.Timestamp.now(tz="UTC")
        if (now - htf.index[-1]).total_seconds() < TF["htf_sec"]:
            htf = htf.iloc[:-1]
        self.assertLess(len(htf), TF["min_bars_htf"])

    def test_bot_version_bumped(self):
        self.assertTrue(bot.BOT_VERSION.startswith("v4.9.21"))


if __name__ == "__main__":
    unittest.main()
