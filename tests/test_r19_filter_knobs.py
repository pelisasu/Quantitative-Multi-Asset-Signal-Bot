"""v4.9.15 (R-19 / RN-020): env-knob riset varian filter evaluate_bar_pair_arrays.

Knob (dibaca RUNTIME, default = perilaku produksi ketat):
- BOT_FX_ADX_COLLAPSE_OFF=1  : lumpuhkan veto adx-collapse (floor adx<18 tetap)
- BOT_FX_PB_SLOPE_OFF=1      : tanpa syarat slope EMA20 wajib searah di pullback
- BOT_FX_HURST_MIN=0.44      : ambang fakeout hurst (default 0.44 produksi)

Knob ini hanya untuk riset (run_r19_filter_relax.py); produksi TIDAK boleh
menyetelnya tanpa bukti RN-020 + keputusan pemilik.
"""

import os
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bot  # noqa: E402

_BOT_DIR = str(Path(__file__).resolve().parents[1])


def _bot_source() -> str:
    with open(os.path.join(_BOT_DIR, "bot.py"), "r", encoding="utf-8") as f:
        return f.read()


def _synth_pair_arrays():
    """Pasangan array HTF/ENT sintetis yang konstruksi bar-nya deterministik.

    Dirancang agar alur mencapai veto adx_collapsing: ADX HTF = 20.0 dengan
    prev (idx-2) = 25.0 -> adx < prev-3 (20 < 22) DAN adx < 24 -> veto produksi.
    """
    n_h, n_e = 120, 200

    def _flat(val, n):
        return np.full(n, val, dtype=float)

    htf_a = {
        "Open": _flat(100.0, n_h), "High": _flat(101.0, n_h),
        "Low": _flat(99.0, n_h), "Close": _flat(100.5, n_h),
        "ema20": _flat(100.0, n_h), "ema50": _flat(99.5, n_h),
        "ema200": _flat(99.0, n_h), "adx14": np.concatenate([_flat(25.0, 100), _flat(20.0, n_h - 100)]),
        "er20": _flat(0.5, n_h), "atr14": _flat(2.0, n_h),
        "atr_pct_rank": _flat(0.6, n_h), "plus_di": _flat(25.0, n_h), "minus_di": _flat(15.0, n_h),
    }
    ent_a = {
        "Open": _flat(100.0, n_e), "High": _flat(100.8, n_e),
        "Low": _flat(99.2, n_e), "Close": _flat(100.3, n_e),
        "ema20": _flat(100.0, n_e), "ema50": _flat(99.5, n_e),
        "adx14": _flat(25.0, n_e), "er20": _flat(0.5, n_e),
        "atr14": _flat(1.0, n_e), "atr_pct_rank": _flat(0.6, n_e),
        "rsi14": _flat(55.0, n_e), "slope20": _flat(0.05, n_e),
        "mad_zscore20": _flat(0.5, n_e), "vwap": _flat(100.0, n_e),
        "vwap_z": _flat(0.5, n_e), "squeeze_ratio": _flat(1.0, n_e),
        "vol_ratio": _flat(2.0, n_e), "Volume": _flat(10.0, n_e),
    }
    htf_sh, htf_sl = _flat(105.0, n_h), _flat(95.0, n_h)
    return htf_a, ent_a, htf_sh, htf_sl


def _eval_pair(htf_a, ent_a, htf_sh, htf_sl, htf_idx, ent_idx, th):
    return bot.evaluate_bar_pair_arrays(
        htf_a, htf_sh, htf_sl, htf_idx, ent_a, ent_idx, th,
        instrument=None, compute_diag=True,
    )


class TestR19FilterKnobs(unittest.TestCase):
    def setUp(self):
        for k in ("BOT_FX_ADX_COLLAPSE_OFF", "BOT_FX_PB_SLOPE_OFF", "BOT_FX_HURST_MIN"):
            os.environ.pop(k, None)

    def tearDown(self):
        for k in ("BOT_FX_ADX_COLLAPSE_OFF", "BOT_FX_PB_SLOPE_OFF", "BOT_FX_HURST_MIN"):
            os.environ.pop(k, None)

    def test_knobs_are_read_at_runtime(self):
        """Knob harus dibaca saat pemanggilan (bukan saat import) agar runner
        riset bisa berganti varian tanpa re-import modul."""
        src = _bot_source()
        self.assertIn('os.getenv("BOT_FX_ADX_COLLAPSE_OFF", "0")', src)
        self.assertIn('os.getenv("BOT_FX_PB_SLOPE_OFF", "0")', src)
        self.assertIn('os.getenv("BOT_FX_HURST_MIN", "0.44")', src)

    def test_default_adx_collapse_veto_active(self):
        """Produksi: ADX 20 < prev(25)-3 dan < 24 -> veto adx_collapsing."""
        htf_a, ent_a, htf_sh, htf_sl = _synth_pair_arrays()
        res, diag = _eval_pair(htf_a, ent_a, htf_sh, htf_sl, htf_idx=100, ent_idx=150, th=66)
        self.assertIsNone(res)
        self.assertIn("adx_collapsing", diag)

    def test_knob_adx_off_bypasses_collapse_veto(self):
        """V_adx: veto collapse dilumpuhkan (floor adx<18 tetap terpasang)."""
        htf_a, ent_a, htf_sh, htf_sl = _synth_pair_arrays()
        os.environ["BOT_FX_ADX_COLLAPSE_OFF"] = "1"
        res, diag = _eval_pair(htf_a, ent_a, htf_sh, htf_sl, htf_idx=100, ent_idx=150, th=66)
        self.assertNotIn("adx_collapsing", diag)
        # Floor adx<18 TIDAK boleh ikut terlumpuhkan: ADX 12 -> tetap veto.
        htf_a2, ent_a2, htf_sh2, htf_sl2 = _synth_pair_arrays()
        htf_a2["adx14"] = np.full(len(htf_a2["adx14"]), 12.0)
        res2, diag2 = _eval_pair(htf_a2, ent_a2, htf_sh2, htf_sl2, htf_idx=100, ent_idx=150, th=66)
        self.assertIsNone(res2)
        self.assertIn("adx_collapsing", diag2)

    def test_knob_slope_off_runs_clean(self):
        """V_slope: evaluasi dengan slope melawan arah tetap berjalan bersih
        (slope tidak lagi mematikan pullback sendirian; deterministik)."""
        htf_a, ent_a, htf_sh, htf_sl = _synth_pair_arrays()
        ent_a["slope20"] = np.full(len(ent_a["slope20"]), -0.05)  # berlawanan arah BUY
        os.environ["BOT_FX_PB_SLOPE_OFF"] = "1"
        res, diag = _eval_pair(htf_a, ent_a, htf_sh, htf_sl, htf_idx=100, ent_idx=150, th=66)
        self.assertIsInstance(diag, str)
        # Determinisme: panggilan ulang hasilnya identik.
        res2, diag2 = _eval_pair(htf_a, ent_a, htf_sh, htf_sl, htf_idx=100, ent_idx=150, th=66)
        self.assertEqual(diag, diag2)
        self.assertEqual(res, res2)

    def test_knob_hurst_min_loosens_fakeout_threshold(self):
        """V_hurst: ambang dipakai dari env; default tetap 0.44 (produksi)."""
        src = _bot_source()
        self.assertIn("_hu_chk < _fx_hurst_min", src)
        self.assertIn('os.getenv("BOT_FX_HURST_MIN", "0.44")', src)
        os.environ["BOT_FX_HURST_MIN"] = "0.40"
        self.assertEqual(float(os.getenv("BOT_FX_HURST_MIN", "0.44")), 0.40)
        os.environ.pop("BOT_FX_HURST_MIN")
        self.assertEqual(float(os.getenv("BOT_FX_HURST_MIN", "0.44")), 0.44)

    def test_default_env_yields_identical_output_to_explicit_production(self):
        """Tanpa env vs env eksplisit produksi (OFF/0/0.44) -> hasil identik."""
        htf_a, ent_a, htf_sh, htf_sl = _synth_pair_arrays()
        r1 = _eval_pair(htf_a, ent_a, htf_sh, htf_sl, htf_idx=100, ent_idx=150, th=66)
        os.environ["BOT_FX_ADX_COLLAPSE_OFF"] = "0"
        os.environ["BOT_FX_PB_SLOPE_OFF"] = "0"
        os.environ["BOT_FX_HURST_MIN"] = "0.44"
        r2 = _eval_pair(htf_a, ent_a, htf_sh, htf_sl, htf_idx=100, ent_idx=150, th=66)
        self.assertEqual(r1[1], r2[1])
        self.assertEqual(r1[0], r2[0])

    def test_version_bumped(self):
        _base = bot.BOT_VERSION.lstrip("v").split("-")[0]  # v4.9.16: versi ber-suffix
        self.assertEqual(tuple(int(x) for x in _base.split(".")), (4, 9, 16))


if __name__ == "__main__":
    unittest.main()
