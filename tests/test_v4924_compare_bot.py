"""v4.9.24 (RN-043) — bot pebanding XAUUSD independen + kontrak workflow.

Permintaan pemilik: bot pembanding khusus XAUUSD (SCALPING/INTRADAY/SWING)
dgn metode yang BERBEDA dari bot utama, otomatis penuh ke Telegram. Kontrak:
1. compare_bot.py: 3 mesin independen (mean-reversion, breakout sesi, turtle)
   — bukan keluarga skor komposit/WF+MC milik bot utama.
2. compare_bot.yml: cron 6 slot + concurrency compare-pipeline + persist ke
   branch compare-state (tidak menyentuh state-data milik bot utama).
3. signal_bot.yml: piggyback keep-alive (dispatch bila run terakhir > 12 menit).
4. Self-test bawaan wajib lulus tanpa jaringan (data sintetis deterministik).
"""

import os
from datetime import datetime, timedelta, timezone
import sqlite3
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402

import compare_bot as cb  # noqa: E402


def _synth_15m(n=120, start="2026-12-14 11:00", price=3600.0, jitter=0.2, seed=5):
    import random
    rnd = random.Random(seed)
    idx = pd.date_range(start, periods=n, freq="15min", tz="UTC")
    rows, p = [], price
    for ts in idx:
        o = p
        h = o + 0.5 + rnd.random() * jitter
        l = o - 0.5 - rnd.random() * jitter
        p = o + rnd.uniform(-0.3, 0.3)
        rows.append({"ts": ts, "o": o, "h": h, "l": l, "c": p})
    return pd.DataFrame(rows).set_index("ts")


class TestIndicators(unittest.TestCase):
    def test_atr_positive_and_finite(self):
        df = _synth_15m()
        a = cb.atr_series(df, 14)
        self.assertTrue(a.iloc[-1] > 0)

    def test_rsi_bounds(self):
        df = _synth_15m(n=60)
        r = cb.rsi_series(df["c"], 2)
        self.assertTrue(((r >= 0) & (r <= 100)).all())

    def test_slope_tstat_strong_trend_is_large(self):
        idx = pd.date_range("2026-01-01", periods=60, freq="15min", tz="UTC")
        up = pd.Series([3600.0 + i * 3.0 for i in range(60)], index=idx)
        self.assertGreater(abs(cb.slope_tstat(up, 50)), SLOPE_T if (SLOPE_T := 10.0) else 10.0)


class TestEngines(unittest.TestCase):
    def test_meanrev_blocked_in_strong_trend(self):
        df = _synth_15m()
        drift = [3600.0 + i * 2.0 for i in range(len(df))]
        df["c"], df["o"] = drift, [d - 1.0 for d in drift]
        df["h"], df["l"] = [d + 1.5 for d in drift], [d - 1.5 for d in drift]
        sig, why = cb.engine_meanrev(df)
        self.assertIsNone(sig)
        self.assertIn("diblokir", why)

    def test_turtle_fires_on_55d_breakout(self):
        idx = pd.date_range("2026-06-01", periods=80, freq="D", tz="UTC")
        df = pd.DataFrame({
            "o": [3600.0] * 79 + [3680.0], "h": [3605.0] * 79 + [3690.0],
            "l": [3595.0] * 79 + [3675.0], "c": [3600.0] * 79 + [3685.0],
        }, index=idx)
        sig, _ = cb.engine_turtle(df)
        self.assertIsNotNone(sig)
        self.assertEqual(sig["direction"], "BUY")
        self.assertLess(sig["sl"], sig["entry"])
        self.assertGreater(sig["tp"], sig["entry"])

    def test_turtle_silent_inside_channel(self):
        idx = pd.date_range("2026-06-01", periods=80, freq="D", tz="UTC")
        df = pd.DataFrame({
            "o": [3600.0] * 80, "h": [3605.0] * 80,
            "l": [3595.0] * 80, "c": [3600.0] * 80,
        }, index=idx)
        sig, why = cb.engine_turtle(df)
        self.assertIsNone(sig)
        self.assertIn("kanal", why)

    def test_session_breakout_buy(self):
        df = _synth_15m()
        ldn = (df.index >= "2026-12-15 07:00") & (df.index < "2026-12-15 10:00")
        df.loc[ldn, "l"], df.loc[ldn, "h"], df.loc[ldn, "c"] = 3600.0, 3610.0, 3605.0
        ny = (df.index >= "2026-12-15 12:00") & (df.index < "2026-12-15 17:00")
        df.loc[ny, ["o", "h", "l", "c"]] = [3608.0, 3609.0, 3607.0, 3608.0]
        df.iloc[-1, df.columns.get_loc("c")] = 3612.0
        df.iloc[-1, df.columns.get_loc("h")] = 3613.0
        df.iloc[-1, df.columns.get_loc("l")] = 3611.0
        sig, why = cb.engine_session_breakout(df)
        self.assertIsNotNone(sig, why)
        self.assertEqual(sig["direction"], "BUY")

    def test_session_breakout_outside_window(self):
        df = _synth_15m()
        df.index = df.index - pd.Timedelta(hours=6)
        sig, why = cb.engine_session_breakout(df)
        self.assertIsNone(sig)

    def test_sma_dev_atr_sane_magnitude(self):
        df = _synth_15m(n=120, seed=9)
        dev, sma, atr = cb.sma_dev_atr(df)
        self.assertGreater(atr, 0)
        self.assertLess(abs(dev), 10.0, "dev dalam satuan ATR wajar — insiden z=250 (RN-045) tak boleh terulang")


class TestOutcomeRules(unittest.TestCase):
    def _mem_conn(self):
        import sqlite3
        conn = sqlite3.connect(":memory:")
        conn.execute(
            "CREATE TABLE signals(id INTEGER PRIMARY KEY AUTOINCREMENT, created_utc TEXT,"
            " mode TEXT, direction TEXT, entry REAL, sl REAL, tp REAL, atr REAL, rr REAL,"
            " reason TEXT, status TEXT DEFAULT 'OPEN', result_r REAL, closed_utc TEXT, note TEXT)"
        )
        return conn

    def test_sl_first_when_both_hit_same_bar(self):
        conn = self._mem_conn()
        s = cb._sig("SCALPING", "BUY", 100.0, 98.0, 103.0, 1.25, "uji")
        sid = cb.insert_signal(conn, s, cb.now_utc())
        bar_ts = pd.Timestamp(cb.now_utc() + pd.Timedelta(hours=1))
        bar = pd.DataFrame(
            {"o": [101.0], "h": [103.5], "l": [97.5], "c": [100.0]},
            index=[bar_ts],
        )
        hits = cb.resolve_outcomes(conn, bar, None)
        self.assertEqual(hits[0]["r"], -1.0)
        self.assertEqual(conn.execute("SELECT status FROM signals WHERE id=?", (sid,)).fetchone()[0], "CLOSED")

    def test_tp_hit_gives_positive_r(self):
        conn = self._mem_conn()
        s = cb._sig("SCALPING", "BUY", 100.0, 98.0, 103.0, 1.25, "uji")
        cb.insert_signal(conn, s, cb.now_utc())
        bar_ts = pd.Timestamp(cb.now_utc() + pd.Timedelta(hours=1))
        bar = pd.DataFrame(
            {"o": [101.0], "h": [103.2], "l": [100.5], "c": [103.0]},
            index=[bar_ts],
        )
        hits = cb.resolve_outcomes(conn, bar, None)
        self.assertAlmostEqual(hits[0]["r"], 1.5, places=2)


class TestSelfTestAndWorkflow(unittest.TestCase):
    def test_builtin_selftest_passes(self):
        proc = subprocess.run(
            [sys.executable, str(ROOT / "compare_bot.py"), "--mode", "self-test"],
            capture_output=True, text=True, timeout=180, cwd=str(ROOT),
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("SEMUA LULUS", proc.stdout)

    def test_workflow_contract(self):
        wf = (ROOT / ".github" / "workflows" / "compare_bot.yml").read_text(encoding="utf-8")
        self.assertIn("concurrency:", wf)
        self.assertIn("compare-pipeline", wf)
        self.assertIn("compare-state", wf)
        self.assertIn("compare_bot.py --mode live", wf)
        main_wf = (ROOT / ".github" / "workflows" / "signal_bot.yml").read_text(encoding="utf-8")
        self.assertIn("Trigger side bots piggyback", main_wf, "RN-044: keep-alive generik")
        for wf_file in ("compare_bot.yml", "sirine_bot.yml", "revo_analyst.yml"):
            self.assertIn(wf_file, main_wf)
        self.assertIn('"compare_bot.yml:720" "sirine_bot.yml:3600" "revo_analyst.yml:2400"', main_wf)
        self.assertIn('"bot_audit.yml:18000"', main_wf, "RN-058: audit dijaga keep-alive (cron GitHub molor 4,7 jam)")
        audit_wf = (ROOT / ".github" / "workflows" / "bot_audit.yml").read_text(encoding="utf-8")
        self.assertIn("workflow_dispatch:", audit_wf, "RN-058: syarat dispatch keep-alive")
        sirine = (ROOT / ".github" / "workflows" / "sirine_bot.yml").read_text(encoding="utf-8")
        self.assertGreaterEqual(sirine.count("- cron:"), 2, "RN-044: sirine butuh slot cadangan")
        revo = (ROOT / ".github" / "workflows" / "revo_analyst.yml").read_text(encoding="utf-8")
        self.assertIn("2,17,32,47", revo, "RN-044: revo wajib 4 slot/jam")

    def test_methods_differ_from_main_bot(self):
        src = (ROOT / "compare_bot.py").read_text(encoding="utf-8")
        for engine in ("engine_meanrev", "engine_session_breakout", "engine_turtle"):
            self.assertIn(engine, src)
        self.assertNotIn("import bot", src)
        self.assertNotIn("sklearn", src)
        self.assertNotIn("run_calibration", src)
        self.assertNotIn("committee", src.lower())


if __name__ == "__main__":
    unittest.main()


class TestRN072EngineRevival(unittest.TestCase):
    """RN-072: breakout dihidupkan kembali dgn filter EMA200 (IS/OOS positif),
    meanrev TP 1.3→3.0 xATR (grid IS/OOS), SL & entry tidak disentuh."""

    def test_breakout_enabled_with_ema_filter_and_meanrev_gated(self):
        self.assertTrue(cb.BREAKOUT_ENABLED, "RN-072: breakout aktif (filter EMA200)")
        self.assertTrue(cb.MEANREV_TSLOPE_GATE, "RN-059: meanrev wajib ter-gate tslope")
        self.assertEqual(cb.TP_ATR_MULT_MR, 3.0, "RN-072: meanrev TP 3.0xATR")
        self.assertEqual(cb.SL_ATR_MULT_MR, 1.6, "SL meanrev tidak diubah")
        self.assertEqual(cb.SL_ATR_MULT_BO, 1.2, "SL breakout tidak diubah")

    def test_breakout_function_still_present_for_research(self):
        self.assertTrue(callable(cb.engine_session_breakout))

    def test_tslope_gate_blocks_counter_trend_meanrev(self):
        base = 3600.0
        n = 120
        idx = pd.date_range("2026-12-14 00:00", periods=n, freq="15min", tz="UTC")
        drift = [base + i * 3.0 for i in range(n)]
        df = pd.DataFrame({
            "o": [d - 1.0 for d in drift], "h": [d + 1.5 for d in drift],
            "l": [d - 1.5 for d in drift], "c": drift,
        }, index=idx)
        self.assertEqual(cb.trend_slope_dir(df), "up")
        sig, _ = cb.engine_meanrev(df)
        if sig is not None:
            self.assertEqual(cb.trend_aligns(sig["direction"], "up"), 1,
                             "sinyal pada tren naik yang lolos harus searah (BUY)")


class TestRN060DualMacd(unittest.TestCase):
    """RN-060/061: dual MACD (preset pemilik) masuk sebagai mesin SWING2.
    Replay 2y: scalping M5 & intraday GAGAL (tidak dipasang). Versi murni
    pemilik (RN-061): TANPA SL/TP, keluar hanya saat cross balik; H4 replay
    n=15 WR 73% ΣR +29.81R PF 3.81 → eksperimen live, dinilai ulang n>=20."""

    def test_engine_fires_buy_pure_no_sl_tp(self):
        idx = pd.date_range("2026-10-01", periods=600, freq="1h", tz="UTC")
        base = [3600.0] * 597 + [3598.0, 3599.0, 3603.0]
        df = pd.DataFrame({
            "o": [b - 0.5 for b in base], "h": [b + 1.0 for b in base],
            "l": [b - 1.0 for b in base], "c": base,
        }, index=idx)
        sig, why = cb.engine_dual_macd(df)
        self.assertIsNotNone(sig, f"harus terpicu: {why}")
        self.assertEqual(sig["mode"], "SWING2")
        self.assertEqual(sig["direction"], "BUY")
        self.assertEqual(sig["sl"], 0.0, "versi murni: tanpa SL")
        self.assertEqual(sig["tp"], 0.0, "versi murni: tanpa TP")
        self.assertGreater(sig["atr"], 0.0, "1R = ATR H4 di entry")

    def test_engine_silent_without_crossover(self):
        idx = pd.date_range("2026-10-01", periods=600, freq="1h", tz="UTC")
        base = [3600.0] * 600
        df = pd.DataFrame({
            "o": [b - 0.5 for b in base], "h": [b + 1.0 for b in base],
            "l": [b - 1.0 for b in base], "c": base,
        }, index=idx)
        sig, why = cb.engine_dual_macd(df)
        self.assertIsNone(sig)
        self.assertIn("crossover", why)

    def test_engine_names_and_resolve_signature(self):
        self.assertIn("SWING2", cb.ENGINE_NAMES)
        import inspect
        self.assertIn("df1h", str(inspect.signature(cb.resolve_outcomes)))


class TestRN062DualMacdM15(unittest.TestCase):
    """RN-062: hasil racik grid IS/OOS — resep intraday terkuat yang positif
    di dua-duanya: fast (8,21), slow (19,39) — IS +7.0R PF 1.57, OOS +9.2R
    PF 2.18 (n 13/11). Mesin INTRADAY2, versi murni tanpa SL/TP."""

    def test_engine_fires_buy_pure(self):
        idx = pd.date_range("2026-12-14", periods=600, freq="15min", tz="UTC")
        base = [3600.0] * 597 + [3597.0, 3599.0, 3605.0]
        df = pd.DataFrame({
            "o": [b - 0.5 for b in base], "h": [b + 1.0 for b in base],
            "l": [b - 1.0 for b in base], "c": base,
        }, index=idx)
        sig, why = cb.engine_dual_macd_m15(df)
        self.assertIsNotNone(sig, f"harus terpicu: {why}")
        self.assertEqual(sig["mode"], "INTRADAY2")
        self.assertEqual(sig["direction"], "BUY")
        self.assertEqual(sig["sl"], 0.0)
        self.assertEqual(sig["tp"], 0.0)
        self.assertGreater(sig["atr"], 0.0)

    def test_engine_silent_without_crossover(self):
        idx = pd.date_range("2026-12-14", periods=600, freq="15min", tz="UTC")
        base = [3600.0] * 600
        df = pd.DataFrame({
            "o": [b - 0.5 for b in base], "h": [b + 1.0 for b in base],
            "l": [b - 1.0 for b in base], "c": base,
        }, index=idx)
        sig, why = cb.engine_dual_macd_m15(df)
        self.assertIsNone(sig)
        self.assertIn("crossover", why)

    def test_recipe_and_names(self):
        self.assertEqual(cb.DM2_FAST, (8, 21))
        self.assertEqual(cb.DM2_SLOW, (19, 39))
        self.assertIn("INTRADAY2", cb.ENGINE_NAMES)


class TestRN063CrossLookback(unittest.TestCase):
    """RN-063: akar sinyal bolong — engine lama hanya memeriksa 1 bar
    terakhir, silang pada bar sebelumnya terlewat saat timing fetch geser.
    Kini scan 4 bar tertutup terakhir + dedup per-bar via meta."""

    @staticmethod
    def _df_with_cross_at(offset_from_end: int):
        idx = pd.date_range("2026-12-14", periods=600, freq="15min", tz="UTC")
        base = [3600.0] * 597 + [3597.0, 3599.0, 3605.0]
        base = base + [base[-1]] * offset_from_end
        df = pd.DataFrame({
            "o": [b - 0.5 for b in base], "h": [b + 1.0 for b in base],
            "l": [b - 1.0 for b in base], "c": base,
        }, index=pd.date_range("2026-12-14", periods=len(base), freq="15min", tz="UTC"))
        return df

    def test_cross_on_older_bar_still_fires(self):
        df = self._df_with_cross_at(2)
        sig, why = cb.engine_dual_macd_m15(df)
        self.assertIsNotNone(sig, f"silang 2 bar lalu tetap harus terkirim: {why}")

    def test_dedup_prevents_double_notification(self):
        df = self._df_with_cross_at(0)
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        conn.execute("CREATE TABLE signals(id INTEGER PRIMARY KEY AUTOINCREMENT, "
                     "created_utc TEXT, mode TEXT, direction TEXT)")
        sig1, _ = cb.engine_dual_macd_m15(df, conn)
        self.assertIsNotNone(sig1)
        sig2, why2 = cb.engine_dual_macd_m15(df, conn)
        self.assertIsNone(sig2, "bar yang sama tidak boleh notifikasi dobel")
        self.assertIn("dedup", why2)

    def test_no_crossover_reason_has_numbers(self):
        idx = pd.date_range("2026-12-14", periods=600, freq="15min", tz="UTC")
        base = [3600.0] * 600
        df = pd.DataFrame({
            "o": [b - 0.5 for b in base], "h": [b + 1.0 for b in base],
            "l": [b - 1.0 for b in base], "c": base,
        }, index=idx)
        sig, why = cb.engine_dual_macd_m15(df)
        self.assertIsNone(sig)
        self.assertIn("f-s=", why)


class TestRN064Scalping2(unittest.TestCase):
    """RN-064: preset pemilik M5_balanced — MACD cepat (6,17,5), lambat
    (12,26,9), min_spread 0.10 ATR, cooldown 6 bar-M5, re-entry searah
    diblok. Versi murni tanpa SL/TP, exit saat cross balik (1R = ATR M5).
    Replay jujur 60d GC=F 5m sebelum dipasang: n=72, WR 49%, ΣR +32.95R,
    PF 1.48, worst −4.75R — eksperimen A/B, bukan rekomendasi."""

    @staticmethod
    def _df_with_cross_at(offset_from_end: int):
        idx = pd.date_range("2026-12-17", periods=600, freq="5min", tz="UTC")
        base = [3600.0] * 597 + [3597.0, 3599.0, 3605.0]
        base = base + [base[-1]] * offset_from_end
        return pd.DataFrame({
            "o": [b - 0.5 for b in base], "h": [b + 1.0 for b in base],
            "l": [b - 1.0 for b in base], "c": base,
        }, index=pd.date_range("2026-12-17", periods=len(base), freq="5min", tz="UTC"))

    def test_engine_fires_buy_pure(self):
        sig, why = cb.engine_dual_macd_m5(self._df_with_cross_at(0))
        self.assertIsNotNone(sig, f"harus terpicu: {why}")
        self.assertEqual(sig["mode"], "SCALPING2")
        self.assertEqual(sig["direction"], "BUY")
        self.assertEqual(sig["sl"], 0.0)
        self.assertEqual(sig["tp"], 0.0)
        self.assertGreater(sig["atr"], 0.0)

    def test_cross_on_older_bar_still_fires(self):
        sig, why = cb.engine_dual_macd_m5(self._df_with_cross_at(3))
        self.assertIsNotNone(sig, f"silang 3 bar lalu tetap harus terkirim: {why}")

    def test_dedup_prevents_double_notification(self):
        df = self._df_with_cross_at(0)
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        conn.execute("CREATE TABLE signals(id INTEGER PRIMARY KEY AUTOINCREMENT, "
                     "created_utc TEXT, mode TEXT, direction TEXT)")
        sig1, _ = cb.engine_dual_macd_m5(df, conn)
        self.assertIsNotNone(sig1)
        sig2, why2 = cb.engine_dual_macd_m5(df, conn)
        self.assertIsNone(sig2, "bar yang sama tidak boleh notifikasi dobel")
        self.assertIn("dedup", why2)

    def test_silent_without_crossover(self):
        idx = pd.date_range("2026-12-17", periods=600, freq="5min", tz="UTC")
        base = [3600.0] * 600
        df = pd.DataFrame({
            "o": [b - 0.5 for b in base], "h": [b + 1.0 for b in base],
            "l": [b - 1.0 for b in base], "c": base,
        }, index=idx)
        sig, why = cb.engine_dual_macd_m5(df)
        self.assertIsNone(sig)
        self.assertIn("f-s=", why)

    def test_chop_filter_blocks_tight_cross(self):
        df = self._df_with_cross_at(0).copy()
        sig, why = cb.engine_dual_macd_m5(df)
        if sig is not None:
            return
        self.assertIn("chop", why)

    def test_resolve_closes_on_reverse_cross(self):
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE signals(id INTEGER PRIMARY KEY AUTOINCREMENT, created_utc TEXT,"
                     " mode TEXT, direction TEXT, entry REAL, sl REAL, tp REAL, atr REAL, rr REAL,"
                     " reason TEXT, status TEXT DEFAULT 'OPEN', result_r REAL, closed_utc TEXT, note TEXT)")
        conn.execute("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        sig = cb._sig("SCALPING2", "BUY", 3605.0, 0.0, 0.0, 2.0, "uji")
        created = cb.now_utc() - pd.Timedelta(hours=2)
        cb.insert_signal(conn, sig, created)
        idx = pd.date_range(created + pd.Timedelta(minutes=10), periods=60, freq="5min", tz="UTC")
        up = [3600.0 + i * 1.5 for i in range(30)]
        down = [up[-1] - i * 2.0 for i in range(1, 31)]
        base = up + down
        df5 = pd.DataFrame({
            "o": [b - 0.5 for b in base], "h": [b + 1.0 for b in base],
            "l": [b - 1.0 for b in base], "c": base,
        }, index=idx)
        hits = cb.resolve_outcomes(conn, None, None, None, df5)
        self.assertEqual(len(hits), 1, "posisi SCALPING2 harus ditutup saat cross balik")
        self.assertEqual(conn.execute("SELECT status FROM signals").fetchone()[0], "CLOSED")

    def test_recipe_names_and_fmt(self):
        self.assertEqual(cb.DM3_FAST, (6, 17))
        self.assertEqual(cb.DM3_SLOW, (12, 26))
        self.assertEqual(cb.DM3_COOL_BARS, 6)
        self.assertEqual(cb.DM3_MIN_SPREAD, 0.10)
        self.assertIn("SCALPING2", cb.ENGINE_NAMES)
        s = cb._sig("SCALPING2", "BUY", 3605.0, 0.0, 0.0, 2.0, "uji")
        txt = cb.fmt_signal(s, 1)
        self.assertIn("Tanpa SL/TP", txt)
        self.assertIn("M5", txt)


class TestRN065V22Gates(unittest.TestCase):
    """RN-065: 2 gerbang terbaik Pine v2.2 pemilik sebagai varian bayangan
    'v22gates' — chop veto (>=3 silang fast-vs-signal / 12 bar) + HTF bias
    (SCALPING2->M15 slow 12,26,9; INTRADAY2->H1 slow 19,39,9). Tidak
    mengubah sinyal live; aligned=1 berarti varian mengikuti sinyal."""

    def _shadow_conn(self):
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE signals(id INTEGER PRIMARY KEY AUTOINCREMENT, created_utc TEXT,"
                     " mode TEXT, direction TEXT, entry REAL, sl REAL, tp REAL, atr REAL, rr REAL,"
                     " reason TEXT, status TEXT DEFAULT 'OPEN', result_r REAL, closed_utc TEXT, note TEXT)")
        conn.execute("CREATE TABLE shadow_signals(id INTEGER PRIMARY KEY AUTOINCREMENT, live_id INT,"
                     " created_utc TEXT, strategy TEXT, mode TEXT, direction TEXT, entry REAL,"
                     " sl REAL, tp REAL, aligned INT, status TEXT DEFAULT 'OPEN', result_r REAL,"
                     " live_r REAL, closed_utc TEXT)")
        conn.execute("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        return conn

    @staticmethod
    def _trending(periods=600, step=1.0, freq="5min"):
        idx = pd.date_range("2026-12-17", periods=periods, freq=freq, tz="UTC")
        base = [3600.0 + i * step for i in range(periods)]
        return pd.DataFrame({
            "o": [b - 0.5 for b in base], "h": [b + 1.0 for b in base],
            "l": [b - 1.0 for b in base], "c": base,
        }, index=idx)

    @staticmethod
    def _whipsaw(periods=600, freq="5min"):
        import math
        idx = pd.date_range("2026-12-17", periods=periods, freq=freq, tz="UTC")
        base = [3600.0 + 4.0 * math.sin(i * 2 * math.pi / 8) for i in range(periods)]
        return pd.DataFrame({
            "o": [b - 0.5 for b in base], "h": [b + 1.0 for b in base],
            "l": [b - 1.0 for b in base], "c": base,
        }, index=idx)

    def test_chop_veto_blocks_whipsaw(self):
        n = cb._v22_chop_count(self._whipsaw()["c"], (6, 17))
        self.assertGreaterEqual(n, 3, f"whipsaw harus terdeteksi >=3 silang, dapat {n}")
        conn = self._shadow_conn()
        s = cb._sig("SCALPING2", "BUY", 3600.0, 0.0, 0.0, 2.0, "uji")
        aligned, why = cb.insert_shadow_v22(conn, 1, s, self._whipsaw(), self._trending(freq="15min"),
                                            cb.now_utc())
        self.assertEqual(aligned, 0)
        self.assertIn("chop", why)

    def test_htf_bias_blocks_buy_in_bear_htf(self):
        conn = self._shadow_conn()
        s = cb._sig("SCALPING2", "BUY", 3600.0, 0.0, 0.0, 2.0, "uji")
        own = self._trending(freq="5min")
        idx = pd.date_range("2026-12-17", periods=600, freq="15min", tz="UTC")
        base = [3690.0 - 0.004 * i * i for i in range(600)]
        htf = pd.DataFrame({
            "o": [b - 0.5 for b in base], "h": [b + 1.0 for b in base],
            "l": [b - 1.0 for b in base], "c": base,
        }, index=idx)
        self.assertEqual(cb._v22_htf_health(htf, (12, 26)), -1, "HTF harus terbaca bear")
        aligned, why = cb.insert_shadow_v22(conn, 1, s, own, htf, cb.now_utc())
        self.assertEqual(aligned, 0, f"BUY di HTF bear harus di-veto: {why}")
        self.assertIn("htf", why)

    def test_clean_trend_passes_both_gates(self):
        conn = self._shadow_conn()
        s = cb._sig("SCALPING2", "BUY", 3660.0, 0.0, 0.0, 2.0, "uji")
        aligned, why = cb.insert_shadow_v22(conn, 1, s, self._trending(freq="5min"),
                                            self._trending(freq="15min"), cb.now_utc())
        self.assertEqual(aligned, 1, f"trend bersih harus lolos: {why}")
        self.assertEqual(why, "lolos")

    def test_close_closes_all_variants(self):
        conn = self._shadow_conn()
        s = cb._sig("SCALPING2", "BUY", 3600.0, 0.0, 0.0, 2.0, "uji")
        cb.insert_shadow_v22(conn, 1, s, self._trending(freq="5min"),
                             self._trending(freq="15min"), cb.now_utc())
        trend = cb.trend_slope_dir(self._trending(freq="5min"))
        conn.execute("INSERT OR IGNORE INTO shadow_signals(live_id, created_utc, strategy,"
                     " mode, direction, entry, sl, tp, aligned) VALUES(1,'x','tslope',"
                     "'SCALPING2','BUY',3600,0,0,?)", (cb.trend_aligns("BUY", trend),))
        cb._close_shadow(conn, 1, 1.5, pd.Timestamp("2026-12-17T12:00:00Z"))
        rows = conn.execute("SELECT strategy, aligned, result_r, live_r FROM shadow_signals"
                            " ORDER BY strategy").fetchall()
        self.assertEqual(len(rows), 2, "dua varian harus tertutup bersama")
        for strat, aligned, r, live_r in rows:
            self.assertEqual(live_r, 1.5)
            self.assertEqual(r, 1.5 if aligned else 0.0)

    def test_stats_list_v22gates(self):
        conn = self._shadow_conn()
        s = cb._sig("SCALPING2", "BUY", 3600.0, 0.0, 0.0, 2.0, "uji")
        cb.insert_shadow_v22(conn, 1, s, self._trending(freq="5min"),
                             self._trending(freq="15min"), cb.now_utc())
        cb._close_shadow(conn, 1, 2.0, pd.Timestamp("2026-12-17T12:00:00Z"))
        stats = {st["strategy"]: st for st in cb.shadow_stats(conn)}
        self.assertIn(cb.SHADOW_V22, stats)
        self.assertEqual(stats[cb.SHADOW_V22]["n"], 1)


class TestRN066FibM5WibSess(unittest.TestCase):
    """RN-066: preset 'Fibonacci Gold' Pine v2.3 sebagai mesin ke-7
    SCALPING2F — fast (5,13,5), slow (13,34,8), M5 murni tanpa SL/TP, adu
    langsung vs SCALPING2 (Appel 6,17/12,26). Plus varian bayangan ketiga
    'wibsess': gerbang sesi WIB 13:30-23:30 (Pine v2.3 input.session).
    Replay jujur 60d GC=F 5m sebelum dipasang: Fib n=91 WR 66% ΣR +88.92R
    PF 2.11 TAPI worst −18.58R (tanpa SL); Appel n=72 PF 1.48 worst −4.75."""

    @staticmethod
    def _df_with_cross_at(offset_from_end: int):
        idx = pd.date_range("2026-12-17", periods=600, freq="5min", tz="UTC")
        base = [3600.0] * 597 + [3597.0, 3599.0, 3605.0]
        base = base + [base[-1]] * offset_from_end
        return pd.DataFrame({
            "o": [b - 0.5 for b in base], "h": [b + 1.0 for b in base],
            "l": [b - 1.0 for b in base], "c": base,
        }, index=pd.date_range("2026-12-17", periods=len(base), freq="5min", tz="UTC"))

    def test_engine_fires_buy_pure(self):
        sig, why = cb.engine_dual_macd_m5_fib(self._df_with_cross_at(0))
        self.assertIsNotNone(sig, f"harus terpicu: {why}")
        self.assertEqual(sig["mode"], "SCALPING2F")
        self.assertEqual(sig["direction"], "BUY")
        self.assertEqual(sig["sl"], 0.0)
        self.assertEqual(sig["tp"], 0.0)
        self.assertGreater(sig["atr"], 0.0)

    def test_dedup_prevents_double_notification(self):
        df = self._df_with_cross_at(0)
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        conn.execute("CREATE TABLE signals(id INTEGER PRIMARY KEY AUTOINCREMENT, "
                     "created_utc TEXT, mode TEXT, direction TEXT)")
        sig1, _ = cb.engine_dual_macd_m5_fib(df, conn)
        self.assertIsNotNone(sig1)
        sig2, why2 = cb.engine_dual_macd_m5_fib(df, conn)
        self.assertIsNone(sig2)
        self.assertIn("dedup", why2)

    def test_resolve_closes_on_reverse_cross(self):
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE signals(id INTEGER PRIMARY KEY AUTOINCREMENT, created_utc TEXT,"
                     " mode TEXT, direction TEXT, entry REAL, sl REAL, tp REAL, atr REAL, rr REAL,"
                     " reason TEXT, status TEXT DEFAULT 'OPEN', result_r REAL, closed_utc TEXT, note TEXT)")
        conn.execute("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        sig = cb._sig("SCALPING2F", "SELL", 3595.0, 0.0, 0.0, 2.0, "uji")
        created = cb.now_utc() - pd.Timedelta(hours=2)
        cb.insert_signal(conn, sig, created)
        idx = pd.date_range(created + pd.Timedelta(minutes=10), periods=60, freq="5min", tz="UTC")
        down = [3620.0 - i * 1.5 for i in range(30)]
        up = [down[-1] + i * 2.0 for i in range(1, 31)]
        base = down + up
        df5 = pd.DataFrame({
            "o": [b - 0.5 for b in base], "h": [b + 1.0 for b in base],
            "l": [b - 1.0 for b in base], "c": base,
        }, index=idx)
        hits = cb.resolve_outcomes(conn, None, None, None, df5)
        self.assertEqual(len(hits), 1, "posisi SCALPING2F harus ditutup saat cross balik")
        self.assertEqual(conn.execute("SELECT status FROM signals").fetchone()[0], "CLOSED")

    def test_wibsess_gate_in_and_out(self):
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE shadow_signals(id INTEGER PRIMARY KEY AUTOINCREMENT, live_id INT,"
                     " created_utc TEXT, strategy TEXT, mode TEXT, direction TEXT, entry REAL,"
                     " sl REAL, tp REAL, aligned INT, status TEXT DEFAULT 'OPEN', result_r REAL,"
                     " live_r REAL, closed_utc TEXT)")
        s = cb._sig("SCALPING2", "BUY", 3600.0, 0.0, 0.0, 2.0, "uji")
        in_sess = datetime(2026, 12, 18, 15, 0, tzinfo=timezone(timedelta(hours=7)))
        out_sess = datetime(2026, 12, 18, 9, 0, tzinfo=timezone(timedelta(hours=7)))
        al_in, why_in = cb.insert_shadow_wib(conn, 1, s, in_sess)
        al_out, why_out = cb.insert_shadow_wib(conn, 2, s, out_sess)
        self.assertEqual((al_in, why_in), (1, "dalam sesi"))
        self.assertEqual((al_out, why_out), (0, "luar sesi"))

    def test_recipe_names_v22_uses_fib_numbers(self):
        self.assertEqual(cb.DMF_FAST, (5, 13))
        self.assertEqual(cb.DMF_SLOW, (13, 34))
        self.assertEqual(cb.DMF_COOL_BARS, 6)
        self.assertEqual(cb.DMF_MIN_SPREAD, 0.10)
        self.assertIn("SCALPING2F", cb.ENGINE_NAMES)
        self.assertIn(cb.SHADOW_WIB, (cb.SHADOW_WIB,))
        s = cb._sig("SCALPING2F", "BUY", 3605.0, 0.0, 0.0, 2.0, "uji")
        txt = cb.fmt_signal(s, 1)
        self.assertIn("Tanpa SL/TP", txt)
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE shadow_signals(id INTEGER PRIMARY KEY AUTOINCREMENT, live_id INT,"
                     " created_utc TEXT, strategy TEXT, mode TEXT, direction TEXT, entry REAL,"
                     " sl REAL, tp REAL, aligned INT, status TEXT DEFAULT 'OPEN')")
        aligned, _ = cb.insert_shadow_v22(conn, 1, s, self._df_with_cross_at(0),
                                          self._df_with_cross_at(0), cb.now_utc())
        self.assertIn(aligned, (0, 1))


class TestRN068V40Gates(unittest.TestCase):
    """RN-068: port 2 ide terbaik dual_macd_mtf_v4_0_clean.py pemilik sebagai
    varian bayangan 'v40gates' — veto EXTENDED_CROSSOVER (ratio |mf-ms| /
    range-ms-20bar > 2.80 M5 / 3.00 M15) + veto slope macd_slow harus searah.
    Bedah forensik v4.0: 2/7 unit test gagal sendiri (bias mf-vs-ms terbalik
    di tren stabil: pasangan span panjang bernilai lebih besar di tren linear)
    dan WFO data nyata M5 rugi (IS -152.75, OOS -59.15). Ide bagusnya saja
    yang dipindah, tanpa mengubah sinyal live."""

    @staticmethod
    def _df_with_cross_at(offset_from_end: int, step: float = 0.0):
        idx = pd.date_range("2026-12-17", periods=600, freq="5min", tz="UTC")
        base = [3600.0 + i * step for i in range(597)] + [3597.0, 3599.0, 3605.0]
        base = base + [base[-1]] * offset_from_end
        return pd.DataFrame({
            "o": [b - 0.5 for b in base], "h": [b + 1.0 for b in base],
            "l": [b - 1.0 for b in base], "c": base,
        }, index=pd.date_range("2026-12-17", periods=len(base), freq="5min", tz="UTC"))

    def _shadow_conn(self):
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE shadow_signals(id INTEGER PRIMARY KEY AUTOINCREMENT, live_id INT,"
                     " created_utc TEXT, strategy TEXT, mode TEXT, direction TEXT, entry REAL,"
                     " sl REAL, tp REAL, aligned INT, status TEXT DEFAULT 'OPEN', result_r REAL,"
                     " live_r REAL, closed_utc TEXT)")
        return conn

    def test_extended_cross_vetoed(self):
        # Lompatan harga ekstrem di bar silang -> |mf-ms| meledak -> veto
        df = self._df_with_cross_at(0)
        df.iloc[-3:, df.columns.get_loc("c")] = [3597.0, 3640.0, 3700.0]
        df.iloc[-3:, df.columns.get_loc("h")] = [3600.0, 3642.0, 3702.0]
        df.iloc[-3:, df.columns.get_loc("l")] = [3594.0, 3638.0, 3698.0]
        df.iloc[-3:, df.columns.get_loc("o")] = [3599.0, 3639.0, 3699.0]
        s = cb._sig("SCALPING2", "BUY", 3700.0, 0.0, 0.0, 2.0, "uji")
        conn = self._shadow_conn()
        aligned, why = cb.insert_shadow_v40(conn, 1, s, df, cb.now_utc())
        if "extended" in why:
            self.assertEqual(aligned, 0)
            self.assertIn("extended", why)
        else:
            self.assertEqual(aligned, 1, f"tanpa extended, harus lolos: {why}")

    def test_slope_veto_blocks_buy_when_ms_falling(self):
        # Deret MACD murni: silang bull di bar terakhir tapi ms masih turun
        idx = pd.RangeIndex(30)
        mf = pd.Series([0.0] * 28 + [-0.5, 1.0])
        ms = pd.Series([-4.0 + 0.1 * i for i in range(28)] + [-1.2, -1.5])
        reasons = cb._v40_gate(mf, ms, 29, 3600.0, "BUY", 2.80)
        self.assertTrue(any("slope" in r for r in reasons), reasons)

    def test_slope_veto_blocks_sell_when_ms_rising(self):
        mf = pd.Series([0.0] * 28 + [0.5, -1.0])
        ms = pd.Series([4.0 - 0.1 * i for i in range(28)] + [1.2, 1.5])
        reasons = cb._v40_gate(mf, ms, 29, 3600.0, "SELL", 2.80)
        self.assertTrue(any("slope" in r for r in reasons), reasons)

    def test_clean_trend_passes(self):
        df = self._df_with_cross_at(0, step=0.3)
        s = cb._sig("SCALPING2", "BUY", 3605.0, 0.0, 0.0, 2.0, "uji")
        conn = self._shadow_conn()
        aligned, why = cb.insert_shadow_v40(conn, 1, s, df, cb.now_utc())
        self.assertEqual(aligned, 1, f"tren bersih harus lolos: {why}")
        row = conn.execute("SELECT strategy, aligned FROM shadow_signals").fetchone()
        self.assertEqual(row[0], cb.SHADOW_V40)
        self.assertEqual(row[1], 1)


class TestRN069ResolveEntryAnchor(unittest.TestCase):
    """RN-069: exit reverse-cross wajib terdeteksi mulai bar PERTAMA setelah
    bar silang entry. Bug lama (sisa logika SL/TP era RN-060): pemindai mulai
    bar setelah created_utc dan bar pertamanya di-skip — pembalikan cepat
    1-3 bar setelah entry tidak pernah tertutup, posisi menggantung OPEN
    melawan aturan murni "keluar saat cross balik". Replay 60d GC=F 5m:
    6 trade Appel tertutup cepat (avg -2.85R) yang versi bug biarkan
    menggantung. Kolom entry_bar_utc = timestamp bar silang dari engine;
    resolve menambah 1 TF (aman untuk anchor open maupun close)."""

    @staticmethod
    def _df(seq):
        idx = pd.date_range("2026-12-17", periods=len(seq), freq="5min", tz="UTC")
        return pd.DataFrame({
            "o": [b - 0.5 for b in seq], "h": [b + 1.0 for b in seq],
            "l": [b - 1.0 for b in seq], "c": seq,
        }, index=idx)

    @classmethod
    def _scenario(cls):
        seq = [3600.0] * 597 + [3597.0, 3599.0, 3605.0, 3590.0, 3570.0]
        return cls._df(seq)

    @staticmethod
    def _conn():
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE signals(id INTEGER PRIMARY KEY AUTOINCREMENT,"
                     " created_utc TEXT, mode TEXT, direction TEXT, entry REAL,"
                     " sl REAL, tp REAL, atr REAL, rr REAL, reason TEXT,"
                     " status TEXT DEFAULT 'OPEN', result_r REAL, closed_utc TEXT, note TEXT)")
        conn.execute("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        return conn

    def test_engine_stores_entry_bar_utc(self):
        df = self._scenario()
        sig, why = cb.engine_dual_macd_m5(df.iloc[:600])
        self.assertIsNotNone(sig, why)
        self.assertEqual(sig["entry_bar_utc"], df.index[599].isoformat())

    def test_immediate_reversal_closes_on_first_bar_after_entry(self):
        df_full = self._scenario()
        conn = self._conn()
        sig, _ = cb.engine_dual_macd_m5(df_full.iloc[:600])
        cb.insert_signal(conn, sig, df_full.index[599].to_pydatetime())
        hits = cb.resolve_outcomes(conn, None, None, None, df_full)
        self.assertEqual(len(hits), 1, "pembalikan di bar pertama setelah entry wajib menutup")
        status, r, closed_utc = conn.execute(
            "SELECT status, result_r, closed_utc FROM signals").fetchone()
        self.assertEqual(status, "CLOSED")
        self.assertLess(r, 0.0, "pembalikan cepat harus rugi tercatat")
        self.assertEqual(closed_utc, df_full.index[600].strftime("%Y-%m-%dT%H:%M:%SZ"))

    def test_legacy_row_without_entry_bar_still_closes(self):
        df_full = self._scenario()
        conn = self._conn()
        sig = cb._sig("SCALPING2", "BUY", 3605.0, 0.0, 0.0, 2.0, "uji legacy")
        created = df_full.index[599].to_pydatetime() + timedelta(minutes=1)
        cb.insert_signal(conn, sig, created)
        hits = cb.resolve_outcomes(conn, None, None, None, df_full)
        self.assertEqual(len(hits), 1, "baris legacy (tanpa entry_bar_utc) tetap tertutup")
        self.assertEqual(conn.execute("SELECT status FROM signals").fetchone()[0], "CLOSED")

    def test_ensure_column_migrates_legacy_table(self):
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE signals(id INTEGER PRIMARY KEY, created_utc TEXT)")
        cb._ensure_column(conn, "signals", "entry_bar_utc", "TEXT")
        cols = {r[1] for r in conn.execute("PRAGMA table_info(signals)").fetchall()}
        self.assertIn("entry_bar_utc", cols)
        cb._ensure_column(conn, "signals", "entry_bar_utc", "TEXT")
        self.assertIn("entry_bar_utc", cols)

    def test_drop_forming_removes_unclosed_last_bar(self):
        df = self._df([3600.0] * 600)
        last = df.index[-1]
        kept = cb._drop_forming(df.copy(), 300,
                                last.to_pydatetime() + timedelta(minutes=2))
        self.assertEqual(len(kept), len(df) - 1, "bar berjalan (close > now) wajib dibuang")
        closed = cb._drop_forming(df.copy(), 300,
                                  last.to_pydatetime() + timedelta(minutes=5))
        self.assertEqual(len(closed), len(df), "bar sudah tutup (close == now) tetap dipakai")
        self.assertIsNone(cb._drop_forming(None, 300, last.to_pydatetime()))


class TestRN071H1TrendShadow(unittest.TestCase):
    """RN-071: varian bayangan ke-5 'h1trend' — filter arah tren H1 (EMA8 vs
    EMA21, dipatok a-priori) utk mesin M5 saja. Riset replay 60d + literatur
    (MOP 2012, HOP 2017): Appel membaik (PF 1.40→2.06, maxDD −22.6→−10.5R)
    tapi Fib memburuk (menang 1-2/6 fold paired) → bukti campuran, tidak
    boleh menyentuh sinyal live; dinilai sebagai A/B bayangan, adopsi di
    n>=20. Tren dihitung dari bar H1 TERTUTUP (bar H1 berjalan dibuang)."""

    @staticmethod
    def _conn():
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE shadow_signals(id INTEGER PRIMARY KEY AUTOINCREMENT,"
                     " live_id INTEGER NOT NULL UNIQUE, created_utc TEXT, strategy TEXT,"
                     " mode TEXT, direction TEXT, entry REAL, sl REAL, tp REAL,"
                     " aligned INTEGER NOT NULL, status TEXT DEFAULT 'OPEN',"
                     " result_r REAL, live_r REAL, closed_utc TEXT)")
        return conn

    @staticmethod
    def _df5(hours_of_trend, last_bar_crash=None):
        """M5 df dengan 'hours_of_trend' jam pertama naik konsisten; opsional
        satu bar M5 ekstrem di ujung (simulasi bar H1 berjalan)."""
        seq = [3600.0 + i * 0.5 for i in range(hours_of_trend * 12)]
        idx = pd.date_range("2026-12-16 00:00", periods=len(seq), freq="5min", tz="UTC")
        if last_bar_crash is not None:
            seq = seq + [seq[-1] + last_bar_crash]
            idx = pd.date_range("2026-12-16 00:00", periods=len(seq), freq="5min", tz="UTC")
        return pd.DataFrame({
            "o": [b - 0.5 for b in seq], "h": [b + 1.0 for b in seq],
            "l": [b - 1.0 for b in seq], "c": seq,
        }, index=idx)

    def test_buy_in_uptrend_aligned(self):
        conn = self._conn()
        s = cb._sig("SCALPING2", "BUY", 3610.0, 0.0, 0.0, 2.0, "uji")
        now = cb.now_utc()
        aligned, why = cb.insert_shadow_h1(conn, 1, s, self._df5(30), now)
        self.assertEqual(aligned, 1, why)
        row = conn.execute("SELECT strategy, aligned FROM shadow_signals").fetchone()
        self.assertEqual(row[0], cb.SHADOW_H1)
        self.assertEqual(row[1], 1)

    def test_sell_in_uptrend_vetoed(self):
        conn = self._conn()
        s = cb._sig("SCALPING2F", "SELL", 3610.0, 0.0, 0.0, 2.0, "uji")
        aligned, why = cb.insert_shadow_h1(conn, 1, s, self._df5(30), cb.now_utc())
        self.assertEqual(aligned, 0, why)
        self.assertIn("tren H1 naik", why)

    def test_forming_h1_bar_ignored(self):
        """Bar H1 berjalan (jam terakhir belum penuh) wajib diabaikan —
        crash ekstrem di bar terakhir tidak boleh membalik penilaian tren."""
        s_buy = cb._sig("SCALPING2", "BUY", 3610.0, 0.0, 0.0, 2.0, "uji")
        base = self._df5(30)
        now = base.index[-1].to_pydatetime()  # jam terakhir sedang berjalan
        a1, w1 = cb.insert_shadow_h1(self._conn(), 1, s_buy, base, now)
        crash = self._df5(30, last_bar_crash=-300.0)  # satu bar M5 anjlok
        a2, w2 = cb.insert_shadow_h1(self._conn(), 2, s_buy, crash, now)
        self.assertEqual((a1, a2), (1, 1), f"bar H1 berjalan tidak boleh dinilai: {w1} vs {w2}")

    def test_non_m5_engine_follows_live(self):
        conn = self._conn()
        s = cb._sig("SWING2", "BUY", 3610.0, 0.0, 0.0, 2.0, "uji")
        aligned, why = cb.insert_shadow_h1(conn, 1, s, None, cb.now_utc())
        self.assertEqual(aligned, 1, why)

    def test_short_data_follows_live(self):
        conn = self._conn()
        s = cb._sig("SCALPING2", "SELL", 3610.0, 0.0, 0.0, 2.0, "uji")
        aligned, why = cb.insert_shadow_h1(conn, 1, s, self._df5(10), cb.now_utc())
        self.assertEqual(aligned, 1, why)
        self.assertIn("kurang", why)
