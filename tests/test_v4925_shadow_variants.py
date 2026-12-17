"""RN-048 — Varian shadow struktur-SL (slstr) & late-entry guard (extg).
Forensik trade #2 (RN-047): SL buta struktur + entry mengejar ekstensi.
Diuji sebagai varian shadow — adopsi hanya bila PF forward menang baseline."""
from __future__ import annotations

import sqlite3
import sys
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bot  # noqa: E402


class StructureSLTests(unittest.TestCase):
    def test_sell_widened_beyond_swing_high(self):
        # fill 100, ATR-SL 105 (5 ATR); swing high 107 -> SL = 107 + 0.25*5 = 108.25
        out = bot._structure_sl(105.0, "SELL", 5.0, 107.0, 97.0, {"buffer_atr": 0.25})
        self.assertAlmostEqual(out, 108.25, places=6)

    def test_sell_never_tightened(self):
        # ATR-SL 105 sudah di atas swing high 103 -> tetap 105 (tidak mengencang)
        out = bot._structure_sl(105.0, "SELL", 5.0, 103.0, 97.0, {"buffer_atr": 0.25})
        self.assertAlmostEqual(out, 105.0, places=6)

    def test_buy_widened_beyond_swing_low(self):
        # fill 100, ATR-SL 95; swing low 92 -> SL = 92 - 1.25 = 90.75
        out = bot._structure_sl(95.0, "BUY", 5.0, 103.0, 92.0, {"buffer_atr": 0.25})
        self.assertAlmostEqual(out, 90.75, places=6)

    def test_buy_never_tightened(self):
        out = bot._structure_sl(95.0, "BUY", 5.0, 103.0, 97.0, {"buffer_atr": 0.25})
        self.assertAlmostEqual(out, 95.0, places=6)

    def test_degenerate_inputs_unchanged(self):
        self.assertEqual(bot._structure_sl(105.0, "SELL", 0.0, 107.0, 97.0, {}), 105.0)
        self.assertEqual(bot._structure_sl(105.0, "SELL", float("nan"), 107.0, 97.0, {}), 105.0)


class ExtGuardTests(unittest.TestCase):
    def test_sell_chasing_low_is_skipped(self):
        # fill 100.2, low N-bar 100, room = 0.5*5 = 2.5 -> 100.2 <= 102.5: skip
        self.assertTrue(bot._ext_guard_skip(100.2, "SELL", 5.0, 104.0, 100.0, {"atr_mult": 0.5}))

    def test_sell_with_room_passes(self):
        self.assertFalse(bot._ext_guard_skip(105.0, "SELL", 5.0, 104.0, 100.0, {"atr_mult": 0.5}))

    def test_buy_chasing_high_is_skipped(self):
        self.assertTrue(bot._ext_guard_skip(99.8, "BUY", 5.0, 100.0, 96.0, {"atr_mult": 0.5}))

    def test_buy_with_room_passes(self):
        self.assertFalse(bot._ext_guard_skip(95.0, "BUY", 5.0, 100.0, 96.0, {"atr_mult": 0.5}))

    def test_degenerate_inputs_not_skipped(self):
        self.assertFalse(bot._ext_guard_skip(100.0, "SELL", 0.0, 104.0, 100.0, {}))
        self.assertFalse(bot._ext_guard_skip(float("nan"), "SELL", 5.0, 104.0, 100.0, {}))


class CandidateRegistryTests(unittest.TestCase):
    def test_new_variants_registered(self):
        self.assertIn("slstr", bot.SHADOW_CANDIDATES)
        self.assertIn("extg", bot.SHADOW_CANDIDATES)
        self.assertEqual(bot.SHADOW_CANDIDATES["slstr"]["sl_structure"],
                         {"buffer_atr": 0.25, "lookback": 12})
        self.assertEqual(bot.SHADOW_CANDIDATES["extg"]["ext_guard"],
                         {"atr_mult": 0.5, "lookback": 32})

    def test_existing_variants_untouched(self):
        self.assertEqual(bot.SHADOW_CANDIDATES["th70"]["threshold_delta"], 4)
        self.assertEqual(bot.SHADOW_CANDIDATES["sl26"]["sl_override"], 2.6)

    def test_wiring_in_run_shadow_evaluation(self):
        src = (Path(__file__).resolve().parent.parent / "bot.py").read_text()
        self.assertIn('sl_structure=cfg.get("sl_structure")', src)
        self.assertIn('ext_guard=cfg.get("ext_guard")', src)


def _shadow_conn():
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE shadow_signals (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL,"
        " instrument TEXT NOT NULL, mode TEXT NOT NULL, strategy TEXT NOT NULL,"
        " direction TEXT NOT NULL, bar_ts TEXT NOT NULL, entry REAL, sl REAL, tp REAL,"
        " outcome TEXT DEFAULT 'OPEN', r_result REAL,"
        " UNIQUE(instrument, mode, strategy, bar_ts))"
    )
    return conn


def _synth_env(base=100.0, n=100, hi_val=None, low_val=None):
    """Window sinyal di bar 80: slice struktur/guard = bar 69..80 (lookback 12)."""
    idx = pd.date_range("2026-12-17 00:00", periods=n, freq="15min", tz="UTC")
    o = np.full(n, base)
    c = np.full(n, base)
    h = np.full(n, base + 0.5)
    l = np.full(n, base - 0.5)
    if hi_val is not None:
        h[69:81] = base + hi_val
    if low_val is not None:
        l[69:81] = base + low_val
    df = pd.DataFrame({"Open": o, "High": h, "Low": l, "Close": c}, index=idx)
    ent_a = {k: df[k].to_numpy() for k in ("Open", "High", "Low", "Close")}
    ent_dts = [ts.to_pydatetime() for ts in idx]
    ent_open_ts = bot._to_epoch_sec(df.index)
    sc = [None] * n
    sc[80] = ("SELL", 1.0)
    return df, ent_a, ent_dts, ent_open_ts, sc


class ShadowEvalCacheIntegrationTests(unittest.TestCase):
    def _run(self, **kw):
        df, ent_a, ent_dts, ent_open_ts, sc = _synth_env(hi_val=3.0)
        conn = _shadow_conn()
        bot._shadow_eval_cache(
            conn, "XAUUSD", "SCALPING", "t", sc, df, ent_a, ent_dts, ent_open_ts,
            2.0, 3.0, 0.0, 0.0, 0.0, "2026-12-17T00:00:00Z", 0.0, **kw)
        return conn

    def test_sl_structure_widens_stored_sl(self):
        # window (69..80) High = 103.0 -> SL = 103 + 0.25*1 = 103.25
        # (tanpa struktur: fill 100 + 2.0*1 = 102)
        conn = self._run(sl_structure={"buffer_atr": 0.25, "lookback": 12})
        row = conn.execute("SELECT sl, entry FROM shadow_signals").fetchone()
        self.assertIsNotNone(row)
        self.assertAlmostEqual(row[0], 103.25, places=6)
        self.assertAlmostEqual(row[1], 100.0, places=6)

    def test_baseline_sl_unchanged_without_structure(self):
        conn = self._run()
        row = conn.execute("SELECT sl FROM shadow_signals").fetchone()
        self.assertAlmostEqual(row[0], 102.0, places=6)

    def test_ext_guard_skips_chase_entry(self):
        # window low 99.8 -> room 0.5 -> fill 100 <= 100.3: sinyal di-skip
        df, ent_a, ent_dts, ent_open_ts, sc = _synth_env(low_val=-0.2)
        conn = _shadow_conn()
        bot._shadow_eval_cache(
            conn, "XAUUSD", "SCALPING", "t", sc, df, ent_a, ent_dts, ent_open_ts,
            2.0, 3.0, 0.0, 0.0, 0.0, "2026-12-17T00:00:00Z", 0.0,
            ext_guard={"atr_mult": 0.5, "lookback": 12})
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM shadow_signals").fetchone()[0], 0)

    def test_ext_guard_passes_with_room(self):
        # window low 99.1 -> room 0.5 -> fill 100 > 99.6: lolos
        df, ent_a, ent_dts, ent_open_ts, sc = _synth_env(low_val=-0.9)
        conn = _shadow_conn()
        bot._shadow_eval_cache(
            conn, "XAUUSD", "SCALPING", "t", sc, df, ent_a, ent_dts, ent_open_ts,
            2.0, 3.0, 0.0, 0.0, 0.0, "2026-12-17T00:00:00Z", 0.0,
            ext_guard={"atr_mult": 0.5, "lookback": 12})
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM shadow_signals").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
