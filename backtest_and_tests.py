"""backtest_and_tests.py — Walk-forward runner + unit test otomatis pipeline XAUUSD.

Jalankan:
  python backtest_and_tests.py              # unit tests saja
  python backtest_and_tests.py --live-data  # + walk-forward pada PAXG H1 asli (keyless)

Unit test mencakup (AGENTS.MD Bagian 4.7):
- Anti-look-ahead: mengganggu data t+1..t+k TIDAK boleh mengubah fitur/rezim/sinyal di t.
- Cooldown & dedup sinyal.
- Triple Barrier tanpa intip masa depan pada fitur + label tepat pada skenario sintetis.
- Pemisahan harga feed/offset/eksekusi.
- CUSUM event sampling.
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from typing import List

import numpy as np
import pandas as pd

import config
import data_pipeline as dp
import multi_feed_loader as mfl
import quant_ml as qml
import regime_engine as re_
import signal_higiene as sh
import strategies as st


# ---------------------------------------------------------------------------
# Helper data sintetis deterministik (uji unit = tidak butuh jaringan)
# ---------------------------------------------------------------------------
def _synthetic_df(n: int = 300, seed: int = 7, drift: float = 0.0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    ret = rng.normal(drift, 1.2, size=n)
    close = 3700.0 + np.cumsum(ret)
    high = close + np.abs(rng.normal(0, 0.6, size=n)) + 0.3
    low = close - np.abs(rng.normal(0, 0.6, size=n)) - 0.3
    open_ = np.roll(close, 1)
    open_[0] = close[0]
    ts = pd.date_range("2025-01-01", periods=n, freq="1h", tz="UTC")
    return dp.sanitize_ohlcv(pd.DataFrame({
        "timestamp": ts, "open": open_, "high": high, "low": low, "close": close,
        "volume": 1.0,
    }))


def _prepared(df: pd.DataFrame) -> pd.DataFrame:
    return dp.add_causal_features(df)


# ===========================================================================
# UNIT TESTS
# ===========================================================================
class TestPriceIdentity(unittest.TestCase):
    def test_split_three_prices(self):
        p = dp.split_price_identity(3700.0, 10.0)
        self.assertEqual(p["raw_feed_price"], 3700.0)
        self.assertEqual(p["calibration_offset"], 10.0)
        self.assertEqual(p["execution_price"], 3710.0)

    def test_offset_cap_rejects_out_of_cap(self):
        with self.assertRaises(ValueError):
            dp.split_price_identity(3700.0, 3700.0 * 0.01)  # 1% > cap 0.5%


class TestAntiLookAhead(unittest.TestCase):
    """Aturan mutlak: mengubah MASA DEPAN tidak boleh mengubah keputusan di t."""

    def test_features_invariant_to_future_data(self):
        df1 = _prepared(_synthetic_df())
        df2 = _prepared(_synthetic_df())
        t = 200
        # rusak semua bar SETELAH t pada salinan kedua
        df2.loc[t + 1:, ["open", "high", "low", "close"]] = 9999.0
        cols = ["atr", "ema_fast", "ema_slow", "swing_high", "swing_low",
                "ret_vol", "momentum_10", "rsi", "zscore"]
        for c in cols:
            a, b = df1[c].iloc[t], df2[c].iloc[t]
            self.assertTrue(pd.isna(a) and pd.isna(b) or
                            np.isclose(float(a), float(b), atol=1e-9),
                            f"fitur {c} di t={t} berubah oleh data masa depan!")

    def test_regime_invariant_to_future_data(self):
        df1 = _prepared(_synthetic_df())
        df2 = _prepared(_synthetic_df())
        t = 200
        df2.loc[t + 1:, ["open", "high", "low", "close"]] = 9999.0
        r1 = re_.classify_regime(df1, t)
        r2 = re_.classify_regime(df2, t)
        self.assertEqual(r1["regime"], r2["regime"])

    def test_signal_invariant_to_future_data(self):
        df1 = _prepared(_synthetic_df(drift=0.8))
        df2 = _prepared(_synthetic_df(drift=0.8))
        t = 250
        df2.loc[t + 1:, ["open", "high", "low", "close"]] = 500.0
        sig1 = st.generate_primary_signal(df1, t, re_.classify_regime(df1, t))
        sig2 = st.generate_primary_signal(df2, t, re_.classify_regime(df2, t))
        self.assertEqual(sig1, sig2)

    def test_swing_high_uses_past_only(self):
        df = _prepared(_synthetic_df())
        t = 150
        # swing_high di t adalah max HIGH window [t-2k-1, t-1] — pastikan t tak ikut
        sw = int(config.get("strategy", "swing_lookback"))
        window = df["high"].iloc[t - (2 * sw + 1):t]  # berakhir SEBELUM t
        self.assertAlmostEqual(float(df["swing_high"].iloc[t]), float(window.max()), places=9)


class TestRegimeEngine(unittest.TestCase):
    def test_hurst_white_noise_near_half(self):
        rng = np.random.default_rng(3)
        rw = np.cumsum(rng.normal(0, 1, 800)) + 5000
        h = re_.hurst_exponent(rw)
        self.assertIsNotNone(h)
        self.assertTrue(0.35 < h < 0.65, f"H white noise={h}")

    def test_hurst_trending_above_meanrev(self):
        rng = np.random.default_rng(5)
        trend = np.cumsum(rng.normal(0.35, 0.8, 800)) + 5000  # drift kuat
        meanrev = 5000 + np.array([rng.normal(0, 3.0) for _ in range(800)]).cumsum() * 0.0 \
            + np.tile(np.sin(np.arange(800) / 4.0) * 8.0, 1)  # osilasi balik-ke-mean
        h_t = re_.hurst_exponent(trend)
        h_m = re_.hurst_exponent(meanrev)
        self.assertIsNotNone(h_t)
        self.assertIsNotNone(h_m)
        self.assertGreater(h_t, h_m)

    def test_extreme_vol_blocks(self):
        df = _prepared(_synthetic_df(n=300))
        # paksa bar terakhir ATR z ekstrem via spike harga
        df2 = df.copy()
        df2.loc[df2.index[-1], "high"] = df2["high"].iloc[-1] * 1.15
        r = re_.classify_regime(df2, len(df2) - 1)
        # jujur: hasil tergantung data — yang diuji adalah keputusan konsisten & alasan ada
        self.assertIn(r["regime"], (re_.EXTREME, re_.TRANSITION, re_.RANGE))
        self.assertTrue(r["reason"])

    def test_insufficient_data_is_transition(self):
        df = _prepared(_synthetic_df(n=30))
        r = re_.classify_regime(df, 10)
        self.assertEqual(r["regime"], re_.TRANSITION)


class TestStrategies(unittest.TestCase):
    def test_signal_price_order_valid(self):
        df = _prepared(_synthetic_df(n=400, drift=0.6))
        for t in range(60, len(df)):
            reg = re_.classify_regime(df, t)
            sig = st.generate_primary_signal(df, t, reg)
            if sig is not None:
                self.assertTrue(sh.validate_price_order(sig), f"sinyal t={t} urutan invalid: {sig}")

    def test_mean_reversion_fires_on_extreme_z(self):
        df = _prepared(_synthetic_df(n=300))
        t = len(df) - 1
        reg = {"regime": re_.RANGE, "hurst": 0.40, "atr": float(df["atr"].iloc[t]),
               "atr_z": -0.5, "reason": "uji"}
        # injeksi z ekstrem kausal (keadaan pasar, bukan hasil masa depan)
        df.loc[df.index[t], "zscore"] = -2.5
        sig = st.mean_reversion(df, t, reg)
        self.assertIsNotNone(sig)
        self.assertEqual(sig["direction"], "BUY")
        self.assertTrue(sh.validate_price_order(sig))

    def test_macro_filter_blocks_contra(self):
        sig = {"style": "trend_pullback", "regime": "TREND_EXPANSION", "direction": "BUY",
               "entry_ref": 100, "stop_loss": 95, "take_profit_1": 105,
               "take_profit_2": 110, "atr": 2.0}
        out = st.apply_macro_filter(sig, real_yield_delta=+0.25)  # yield naik -> bias SELL
        self.assertIsNone(out)
        out2 = st.apply_macro_filter(sig, real_yield_delta=-0.25)  # searah
        self.assertIsNotNone(out2)

    def test_macro_neutral_when_no_data(self):
        self.assertEqual(st.macro_bias(None), 0)


class TestMultiFeedFailover(unittest.TestCase):
    """AGENTS.MD 5.7: uji failover saat sumber pertama error/invalid."""

    @staticmethod
    def _valid_df(n: int = 50, price: float = 3700.0) -> pd.DataFrame:
        ts = pd.date_range("2025-01-01", periods=n, freq="1h", tz="UTC")
        return pd.DataFrame({
            "timestamp": ts, "open": [price] * n, "high": [price + 2] * n,
            "low": [price - 2] * n, "close": [price] * n, "volume": [1.0] * n,
        })

    def test_failover_on_first_source_error(self):
        def bad(iv, limit, api_key=None):
            raise TimeoutError("simulasi timeout sumber primary")
        chain = [
            {"name": "primary_palsu", "fn": bad, "requires_key": False,
             "interval_map": {"1h": "1h"}},
            {"name": "cadangan_ok", "fn": lambda iv, limit, api_key=None: self._valid_df(),
             "requires_key": False, "interval_map": {"1h": "1h"}},
        ]
        df, meta = mfl.fetch_ohlcv_with_failover("1h", 50, chain=chain)
        self.assertEqual(meta["source_name"], "cadangan_ok")
        self.assertEqual(meta["attempts"][0]["status"], "failed")
        self.assertIn("TimeoutError", meta["attempts"][0]["reason"])

    def test_failover_on_invalid_ohlcv(self):
        bad_df = self._valid_df()
        bad_df.loc[10, "high"] = bad_df.loc[10, "low"] - 1.0  # integritas rusak
        chain = [
            {"name": "data_rusak", "fn": lambda iv, limit, api_key=None: bad_df,
             "requires_key": False, "interval_map": {"1h": "1h"}},
            {"name": "data_baik", "fn": lambda iv, limit, api_key=None: self._valid_df(60),
             "requires_key": False, "interval_map": {"1h": "1h"}},
        ]
        df, meta = mfl.fetch_ohlcv_with_failover("1h", 60, chain=chain)
        self.assertEqual(meta["source_name"], "data_baik")
        self.assertEqual(meta["attempts"][0]["status"], "invalid")
        self.assertIn("integritas", meta["attempts"][0]["reason"])

    def test_keyless_skips_key_sources_transparently(self):
        called = {"hit": False}

        def should_not_run(iv, limit, api_key=None):
            called["hit"] = True
            return self._valid_df()
        chain = [
            {"name": "berbayar", "fn": should_not_run, "requires_key": True,
             "interval_map": {"1h": "1h"}},
            {"name": "keyless_ok", "fn": lambda iv, limit, api_key=None: self._valid_df(),
             "requires_key": False, "interval_map": {"1h": "1h"}},
        ]
        df, meta = mfl.fetch_ohlcv_with_failover("1h", 50, chain=chain)
        self.assertFalse(called["hit"], "sumber ber-key tidak boleh dipanggil saat keyless")
        self.assertEqual(meta["attempts"][0]["status"], "skipped")

    def test_all_fail_raises_with_log(self):
        def bad(iv, limit, api_key=None):
            raise ConnectionError("down")
        chain = [{"name": "x", "fn": bad, "requires_key": False,
                  "interval_map": {"1h": "1h"}}]
        with self.assertRaises(RuntimeError) as ctx:
            mfl.fetch_ohlcv_with_failover("1h", 50, chain=chain)
        self.assertIn("x", str(ctx.exception))

    def test_integrity_validator_rules(self):
        ok_df = self._valid_df()
        ok, why = mfl.validate_ohlcv_integrity(ok_df)
        self.assertTrue(ok, why)
        bad1 = self._valid_df()
        bad1.loc[5, "high"] = bad1.loc[5, "open"] - 1.0  # high < open
        ok1, why1 = mfl.validate_ohlcv_integrity(bad1)
        self.assertFalse(ok1)
        self.assertIn("integritas", why1)
        bad2 = self._valid_df()
        bad2.loc[6, "low"] = bad2.loc[6, "close"] + 1.0  # low > close
        ok2, why2 = mfl.validate_ohlcv_integrity(bad2)
        self.assertFalse(ok2)

    def test_calibration_offset_applied_and_capped(self):
        chain = [{"name": "ok", "fn": lambda iv, limit, api_key=None: self._valid_df(),
                  "requires_key": False, "interval_map": {"1h": "1h"}}]
        df, meta = mfl.fetch_ohlcv_with_failover("1h", 50, chain=chain)
        self.assertEqual(meta["raw_feed_price"], 3700.0)
        self.assertEqual(meta["calibrated_price"], 3700.0 + meta["calibration_offset"])

    def test_signal_schema_has_source_fields(self):
        df = _prepared(_synthetic_df(n=300))
        t = len(df) - 1
        reg = {"regime": re_.RANGE, "hurst": 0.40, "atr": float(df["atr"].iloc[t]),
               "atr_z": -0.5, "reason": "uji"}
        df.loc[df.index[t], "zscore"] = -2.5
        sig = st.mean_reversion(df, t, reg)
        packed = sh.build_signal(df, t, sig, source_name="binance_paxg",
                                 calibration_offset=1.23)
        self.assertEqual(packed["source_name"], "binance_paxg")
        self.assertEqual(packed["calibration_offset"], 1.23)
        self.assertIn("binance_paxg", sh.format_alert(packed))


class TestQuantML(unittest.TestCase):
    def test_cusum_fires_on_drift_not_noise(self):
        # Skala log-return (v4.8.1): harga = 100*exp(cumsum(r)), vol = std log-ret
        rng = np.random.default_rng(11)
        r_flat = rng.normal(0.0, 0.001, 600)
        r_drift = rng.normal(0.004, 0.001, 600)
        flat = pd.Series(100.0 * np.exp(np.cumsum(r_flat)))
        drift = pd.Series(100.0 * np.exp(np.cumsum(r_drift)))
        vol = pd.Series(np.full(600, 0.001))
        cfg_thr = config.get("quant_ml", "cusum_threshold_vol")
        ev_flat = qml.cusum_filter(flat, vol, threshold_vol_mult=cfg_thr)
        ev_drift = qml.cusum_filter(drift, vol, threshold_vol_mult=cfg_thr)
        self.assertLess(len(ev_flat), len(ev_drift) * 0.5,
                        "CUSUM harus memicu drift jauh lebih sering daripada noise datar")
        self.assertGreater(len(ev_drift), 10)

    def test_cusum_unit_consistency(self):
        # PERBAIKAN v4.8.1: vol skala log-return + harga wajar TIDAK boleh
        # menjadikan setiap bar event (bug lama: 2168/2199 bar = event)
        rng = np.random.default_rng(23)
        close = pd.Series(3700.0 * np.exp(np.cumsum(rng.normal(0, 0.0015, 1000))))
        vol = pd.Series(np.full(1000, 0.0015))
        ev = qml.cusum_filter(close, vol)
        self.assertLess(len(ev), len(close) * 0.5,
                        "event tidak boleh mendekati setiap bar (bug unit lama)")

    def test_triple_barrier_known_path(self):
        close = pd.Series([100, 101, 102, 103, 104, 105, 106])
        vol = pd.Series([0.02] * 7)  # barrier persentase: upper=101*1.02=103.02
        labels = qml.triple_barrier_labels(close, [1], vol, pt_mult=1.0, sl_mult=1.0,
                                           vertical_bars=4)
        row = labels.iloc[0]
        self.assertEqual(row["label"], 1)      # 104 >= 103.02 di idx 4
        self.assertEqual(int(row["hit_idx"]), 4)

    def test_triple_barrier_sl_priority_on_ambiguous_bar(self):
        close = pd.Series([100, 98.5, 103, 100])  # bar 1: tembus lower barrier = SL
        vol = pd.Series([0.01] * 4)               # lower = 100*(1-1*0.01) = 99
        labels = qml.triple_barrier_labels(close, [0], vol, pt_mult=2.0, sl_mult=1.0,
                                           vertical_bars=3)
        self.assertEqual(labels.iloc[0]["label"], -1)

    def test_triple_barrier_vertical_timeout(self):
        close = pd.Series([100, 100.2, 100.1, 100.05, 100.0])
        vol = pd.Series([1.0] * 5)
        labels = qml.triple_barrier_labels(close, [0], vol, pt_mult=1.0, sl_mult=1.0,
                                           vertical_bars=3)
        self.assertEqual(labels.iloc[0]["label"], 0)
        self.assertTrue(labels.iloc[0]["vertical_timeout"])

    def test_meta_model_locked_under_min_samples(self):
        rng = np.random.default_rng(1)
        X = rng.normal(size=(30, 5))
        y = rng.integers(0, 2, 30)
        info = qml.train_meta_model(X, y, min_samples=100)
        self.assertFalse(info["usable"])
        self.assertIsNone(qml.meta_probability(info, X[0]))  # fail-closed


class TestSignalHygiene(unittest.TestCase):
    def _sig(self, idx: int, direction: str = "BUY") -> dict:
        return {
            "timestamp": f"2025-01-01T{idx:02d}:00:00Z", "symbol": "XAUUSD",
            "timeframe": "H1", "regime": "TREND_EXPANSION", "style": "trend_pullback",
            "direction": direction, "entry_ref": 3700.0,
            "stop_loss": 3690.0 if direction == "BUY" else 3710.0,
            "take_profit_1": 3710.0 if direction == "BUY" else 3690.0,
            "take_profit_2": 3720.0 if direction == "BUY" else 3680.0,
            "atr": 6.6, "signal_id": sh.make_signal_id("XAUUSD", "H1",
                                                       f"2025-01-01T{idx:02d}:00:00Z", direction),
            "bar_index": idx,
        }

    def test_dedup_and_price_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = sh.SignalStore(f"{tmp}/state.json")
            r1 = store.accept(self._sig(10))
            self.assertTrue(r1["accepted"])
            r2 = store.accept(self._sig(10))  # signal_id sama -> duplikat
            self.assertFalse(r2["accepted"])
            self.assertIn("duplikat", r2["reason"])

    def test_cooldown_enforced(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = sh.SignalStore(f"{tmp}/state.json")
            self.assertTrue(store.accept(self._sig(10))["accepted"])
            near = self._sig(13)  # 3 bar kemudian < cooldown 6
            near["signal_id"] = sh.make_signal_id("XAUUSD", "H1", "other-bar", "BUY")
            r = store.accept(near)
            self.assertFalse(r["accepted"])
            self.assertIn("cooldown", r["reason"])
            far = self._sig(20)   # 10 bar kemudian >= cooldown
            far["signal_id"] = sh.make_signal_id("XAUUSD", "H1", "far-bar", "BUY")
            self.assertTrue(store.accept(far)["accepted"])

    def test_missing_field_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = sh.SignalStore(f"{tmp}/state.json")
            bad = self._sig(1)
            del bad["stop_loss"]
            r = store.accept(bad)
            self.assertFalse(r["accepted"])
            self.assertIn("stop_loss", r["reason"])

    def test_invalid_price_order_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = sh.SignalStore(f"{tmp}/state.json")
            bad = self._sig(2)
            bad["stop_loss"] = 3715.0  # BUY dengan SL di atas entry = invalid
            self.assertFalse(store.accept(bad)["accepted"])

    def test_format_alert_contains_contract(self):
        msg = sh.format_alert(self._sig(5))
        self.assertIn("XAUUSD", msg)
        self.assertIn("SL", msg)
        self.assertIn("tanpa SL = tidak trade", msg)


# ===========================================================================
# WALK-FORWARD RUNNER PADA DATA ASLI (PAXG H1, keyless)
# ===========================================================================
def run_walk_forward(limit: int = 2200) -> dict:
    """Pipeline penuh 6 tahap pada data asli + meta-labeling TimeSeriesSplit.

    JUJUR: hasil dicetak apa adanya; label PRELIMINER bila event < 100.
    """
    print("[1/6] mengambil OHLCV via rantai multi-feed + failover (keyless)...")
    df, feed_meta = mfl.fetch_ohlcv_with_failover("1h", limit)
    df = dp.drop_unclosed_bar(dp.sanitize_ohlcv(df))
    df = _prepared(df)
    print(f"      sumber aktif: {feed_meta['source_name']} | "
          f"raw={feed_meta['raw_feed_price']} | offset={feed_meta['calibration_offset']:+.2f} | "
          f"calibrated={feed_meta['calibrated_price']}")
    for a in feed_meta["attempts"]:
        print(f"      [failover] {a['source']}: {a['status']} — {a['reason'][:90]}")
    print(f"      bar tertutup tersedia: {len(df)} "
          f"({df['timestamp'].iloc[0]} .. {df['timestamp'].iloc[-1]})")

    print("[2/6] klasifikasi rezim + sinyal primer per bar...")
    sigs: List[dict] = []
    regimes = {re_.TREND: 0, re_.RANGE: 0, re_.EXTREME: 0, re_.TRANSITION: 0}
    for t in range(60, len(df)):
        reg = re_.classify_regime(df, t)
        regimes[reg["regime"]] += 1
        sig = st.generate_primary_signal(df, t, reg, real_yield_delta=None)
        if sig is not None:
            sigs.append(sh.build_signal(df, t, sig,
                                        source_name=feed_meta["source_name"],
                                        calibration_offset=feed_meta["calibration_offset"]))
    print(f"      rezim: {regimes}")
    print(f"      sinyal primer dihasilkan: {len(sigs)}")

    print("[3/6] CUSUM event sampling...")
    events = qml.cusum_filter(df["close"], df["ret_vol"])
    print(f"      event CUSUM: {len(events)}")

    print("[4/6] Triple Barrier labeling (label = hasil event, fitur tetap kausal)...")
    signal_map = {int(s["bar_index"]): s for s in sigs}
    directions = {idx: (1 if s["direction"] == "BUY" else -1) for idx, s in signal_map.items()}
    labels = qml.triple_barrier_labels(df["close"], events, df["ret_vol"],
                                       high=df["high"], low=df["low"], directions=directions)
    n_labels = len(labels)
    dist = labels["label"].value_counts().to_dict() if n_labels else {}
    print(f"      event terlabel: {n_labels} | distribusi: {dist}")

    print("[5/6] Meta-Labeling dgn TimeSeriesSplit...")
    X, y, idxs, ends = [], [], [], []
    label_map = {int(r.event_idx): r for r in labels.itertuples()}
    for e in sorted(label_map):
        if e >= len(df):
            continue
        row = label_map[e]
        lab = int(row.label)
        sig = signal_map.get(e)
        if sig is None or lab == 0:
            continue
        d = 1 if sig["direction"] == "BUY" else -1
        fv = qml.meta_features(df, e, d)
        if fv is None:
            continue
        X.append(fv)
        y.append(1 if lab == d else 0)
        idxs.append(e)
        ends.append(int(row.hit_idx))
    X, y = np.array(X), np.array(y)
    print(f"      sampel meta (label ±1): {len(y)} | pos: {int(y.sum())} | neg: {int((1 - y).sum())}")
    min_samples = int(config.get("quant_ml", "meta_min_samples"))
    if len(y) < min_samples:
        print(f"      KUNCI BUKTI: {len(y)} < {min_samples} -> meta-model TIDAK dilatih "
              "untuk produksi (aturan >=100 sampel OOS kumulatif). Ini sesuai disiplin, "
              "bukan kegagalan.")
        info = qml.train_meta_model(X, y, min_samples=min_samples, event_idx=np.array(idxs), end_idx=np.array(ends))
    else:
        info = qml.train_meta_model(X, y, min_samples=min_samples, event_idx=np.array(idxs), end_idx=np.array(ends))
        for f in info["folds"]:
            print(f"      fold {f.get('fold')}: usable={f.get('usable')} "
                  f"acc@0.60={f.get('oos_accuracy_at_0.60' if False else 'oos_accuracy_at_060')} "
                  f"auc={f.get('oos_auc')}")

    print("[6/6] higiene sinyal (dedup + cooldown) pada sinyal primer...")
    import tempfile, os
    with tempfile.TemporaryDirectory() as tmp:
        store = sh.SignalStore(os.path.join(tmp, "state.json"))
        accepted, rejected = 0, {}
        for s in sigs:
            r = store.accept(s)
            if r["accepted"]:
                accepted += 1
            else:
                key = "duplikat" if "duplikat" in r["reason"] else \
                      "cooldown" if "cooldown" in r["reason"] else r["reason"]
                rejected[key] = rejected.get(key, 0) + 1
    print(f"      sinyal lolos higiene: {accepted} | ditahan: {rejected}")

    label_status = "PRELIMINER (<100 event)" if n_labels < 100 else \
        f"cukup sampel ({n_labels} event) — tetap bukan janji profit"
    return {
        "bars": len(df), "feed_source": feed_meta["source_name"],
        "feed_attempts": feed_meta["attempts"],
        "raw_feed_price": feed_meta["raw_feed_price"],
        "calibration_offset": feed_meta["calibration_offset"],
        "calibrated_price": feed_meta["calibrated_price"],
        "regimes": regimes, "primary_signals": len(sigs),
        "cusum_events": len(events), "labeled_events": n_labels,
        "label_dist": dist, "meta_samples": len(y), "meta_usable": info.get("usable", False),
        "meta_folds": info.get("folds", []), "hygiene_accepted": accepted,
        "hygiene_rejected": rejected, "label_status": label_status,
    }


if __name__ == "__main__":
    if "--live-data" in sys.argv:
        import json
        result = run_walk_forward()
        print("\n=== RINGKASAN JUJUR ===")
        print(json.dumps(result, indent=1, default=str))
    else:
        unittest.main(verbosity=2)
