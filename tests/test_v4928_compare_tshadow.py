"""RN-052 — varian bayangan tslope di compare bot (filter tren tanpa ubah live).

Kontrak:
1. Sinyal live TIDAK berubah: engine_meanrev/session/turtle, dedup, dan notif
   tetap persis seperti v1.2 — varian tslope hanya mencatat statistik bayangan.
2. trend_slope_dir murni & tanpa lookahead: hanya bar selesai (iloc[-1] vs
   iloc[-1-lookback]), slope dinormalisasi ATR14, data kurang -> 'flat'.
3. Setiap sinyal live menghasilkan TEPAT 1 baris bayangan (live_id UNIQUE).
4. Penutupan mengikuti hasil live yang sama (aturan SL-first konservatif);
   varian counter-trend bernilai 0.0R (skip), varian aligned = hasil live,
   dan live_r selalu menyimpan hasil live untuk pembandingan adil.
5. Adopsi hanya bila n>=20 DAN ΣR varian > ΣR live — tidak ada perubahan
   parameter live di PR ini.
"""

import sqlite3
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402

import compare_bot as cb  # noqa: E402


def _trending_df(direction: str, n: int = 120, start="2026-12-14 00:00"):
    """15m bars dengan drift stabil; 'up' naik 2.0/bar, 'down' turun 2.0/bar."""
    idx = pd.date_range(start, periods=n, freq="15min", tz="UTC")
    drift = [3600.0 + i * (2.0 if direction == "up" else -2.0) for i in range(n)]
    return pd.DataFrame(
        {"o": [d - 1.0 for d in drift], "h": [d + 1.5 for d in drift],
         "l": [d - 1.5 for d in drift], "c": drift},
        index=idx,
    )


def _memory_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE shadow_signals(id INTEGER PRIMARY KEY AUTOINCREMENT,"
        "live_id INTEGER NOT NULL UNIQUE, created_utc TEXT, strategy TEXT,"
        "mode TEXT, direction TEXT, entry REAL, sl REAL, tp REAL,"
        "aligned INTEGER, status TEXT DEFAULT 'OPEN', result_r REAL,"
        "live_r REAL, closed_utc TEXT)"
    )
    return conn


class TestTrendSlope(unittest.TestCase):
    def test_uptrend_detected(self):
        self.assertEqual(cb.trend_slope_dir(_trending_df("up")), "up")

    def test_downtrend_detected(self):
        self.assertEqual(cb.trend_slope_dir(_trending_df("down")), "down")

    def test_flat_market_returns_flat(self):
        import random
        rnd = random.Random(11)
        idx = pd.date_range("2026-12-14 00:00", periods=120, freq="15min", tz="UTC")
        p = 3600.0
        rows = []
        for ts in idx:
            o = p
            rows.append({"ts": ts, "o": o, "h": o + 0.5 + rnd.random(), "l": o - 0.5 - rnd.random(),
                         "c": o + rnd.uniform(-0.3, 0.3)})
            p = o + rnd.uniform(-0.3, 0.3)
        df = pd.DataFrame(rows).set_index("ts")
        self.assertEqual(cb.trend_slope_dir(df), "flat")

    def test_short_data_is_flat_no_exception(self):
        self.assertEqual(cb.trend_slope_dir(_trending_df("up", n=10)), "flat")

    def test_no_lookahead_primitives(self):
        src = (ROOT / "compare_bot.py").read_text()
        for banned in (".shift(-", "bfill(", "center=True"):
            self.assertNotIn(banned, src)


class TestTrendAligns(unittest.TestCase):
    def test_buy_aligns_uptrend(self):
        self.assertEqual(cb.trend_aligns("BUY", "up"), 1)

    def test_sell_aligns_downtrend(self):
        self.assertEqual(cb.trend_aligns("SELL", "down"), 1)

    def test_counter_trend_not_aligned(self):
        self.assertEqual(cb.trend_aligns("SELL", "up"), 0)
        self.assertEqual(cb.trend_aligns("BUY", "down"), 0)

    def test_flat_trend_keeps_trade(self):
        self.assertEqual(cb.trend_aligns("SELL", "flat"), 1)
        self.assertEqual(cb.trend_aligns("BUY", "flat"), 1)


class TestShadowLifecycle(unittest.TestCase):
    def _sig(self, direction="SELL"):
        return cb._sig("SCALPING", direction, 100.0, 102.5, 96.75, 1.25, "uji")

    def test_insert_shadow_records_alignment(self):
        conn = _memory_conn()
        aligned = cb.insert_shadow(conn, 7, self._sig("SELL"), _trending_df("up"),
                                   cb.now_utc())
        self.assertEqual(aligned, 0)
        row = conn.execute(
            "SELECT live_id, strategy, aligned, status FROM shadow_signals"
        ).fetchone()
        self.assertEqual(row, (7, "tslope", 0, "OPEN"))

    def test_insert_shadow_idempotent_per_live_id(self):
        conn = _memory_conn()
        cb.insert_shadow(conn, 7, self._sig(), _trending_df("up"), cb.now_utc())
        cb.insert_shadow(conn, 7, self._sig(), _trending_df("up"), cb.now_utc())
        self.assertEqual(
            conn.execute("SELECT COUNT(*) FROM shadow_signals").fetchone()[0], 1
        )

    def test_close_counter_trend_variant_scores_zero(self):
        conn = _memory_conn()
        cb.insert_shadow(conn, 7, self._sig("SELL"), _trending_df("up"), cb.now_utc())
        cb._close_shadow(conn, 7, -1.0, pd.Timestamp("2026-12-18T10:00:00Z"))
        row = conn.execute(
            "SELECT status, result_r, live_r FROM shadow_signals WHERE live_id=7"
        ).fetchone()
        self.assertEqual(row, ("CLOSED", 0.0, -1.0))

    def test_close_aligned_variant_scores_live_result(self):
        conn = _memory_conn()
        cb.insert_shadow(conn, 8, self._sig("SELL"), _trending_df("down"), cb.now_utc())
        cb._close_shadow(conn, 8, 1.3, pd.Timestamp("2026-12-18T10:00:00Z"))
        row = conn.execute(
            "SELECT status, result_r, live_r FROM shadow_signals WHERE live_id=8"
        ).fetchone()
        self.assertEqual(row, ("CLOSED", 1.3, 1.3))

    def test_close_unknown_or_already_closed_is_noop(self):
        conn = _memory_conn()
        cb._close_shadow(conn, 999, -1.0, pd.Timestamp("2026-12-18T10:00:00Z"))
        cb.insert_shadow(conn, 9, self._sig(), _trending_df("up"), cb.now_utc())
        cb._close_shadow(conn, 9, -1.0, pd.Timestamp("2026-12-18T10:00:00Z"))
        cb._close_shadow(conn, 9, 2.0, pd.Timestamp("2026-12-18T11:00:00Z"))
        row = conn.execute(
            "SELECT result_r, live_r FROM shadow_signals WHERE live_id=9"
        ).fetchone()
        self.assertEqual(row, (0.0, -1.0))

    def test_shadow_stats_math(self):
        conn = _memory_conn()
        cb.insert_shadow(conn, 1, self._sig("SELL"), _trending_df("up"), cb.now_utc())
        cb.insert_shadow(conn, 2, self._sig("SELL"), _trending_df("down"), cb.now_utc())
        cb._close_shadow(conn, 1, -1.0, pd.Timestamp("2026-12-18T10:00:00Z"))
        cb._close_shadow(conn, 2, 1.3, pd.Timestamp("2026-12-18T10:30:00Z"))
        stats = cb.shadow_stats(conn)
        self.assertEqual(len(stats), 1)
        st = stats[0]
        self.assertEqual(st["strategy"], "tslope")
        self.assertEqual(st["n"], 2)
        self.assertEqual(st["n_skip"], 1)
        self.assertAlmostEqual(st["sum_variant"], 1.3)
        self.assertAlmostEqual(st["sum_live"], 0.3)

    def test_stats_empty_when_no_closed(self):
        conn = _memory_conn()
        self.assertEqual(cb.shadow_stats(conn), [])


class TestLiveBehaviourUnchanged(unittest.TestCase):
    def test_engine_meanrev_source_untouched_by_shadow(self):
        import inspect
        src = inspect.getsource(cb.engine_meanrev)
        for banned in ("shadow", "tslope", "trend_slope_dir"):
            self.assertNotIn(banned, src)

    def test_selftest_still_passes(self):
        import subprocess
        r = subprocess.run(
            [sys.executable, str(ROOT / "compare_bot.py"), "--mode", "self-test"],
            capture_output=True, text=True, timeout=120,
        )
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
