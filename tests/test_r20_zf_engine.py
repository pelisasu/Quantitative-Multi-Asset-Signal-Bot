"""R-20: tes untuk lib riset zf_engine_lib.py (mesin XAUUSD-ZF V16.4-XAU).

Penting: lib ini RESEARCH-ONLY. bot.py TIDAK diubah dan TIDAK mengimpornya.
Tes di sini mengunci:
  1. Matematika ZF kausal & bounded (zf_xau in [0,1], label regime).
  2. Tidak ada lookahead di vol_stress (rolling mean 24 bar shift-1).
  3. Rumus Ornstein-Uhlenbeck snap-back persis sesuai spesifikasi modul.
  4. Circuit breaker fracture (zf > 0.92) benar-benar menolak sinyal.
  5. Determinisme evaluator.
  6. Isolasi riset: bot.py bebas dari simbol ZF, versi tetap v4.9.15.
"""

from __future__ import annotations

import importlib
import math
import os
import sys

import numpy as np
import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO = os.path.dirname(_HERE)
sys.path.insert(0, _REPO)
sys.path.insert(0, os.path.join(_REPO, "xau-paper", "research"))

import bot  # noqa: E402
import zf_engine_lib as zfl  # noqa: E402

zfl.set_bot_namespace({
    "GLOBAL": bot.GLOBAL,
    "spike_ok_arr": bot.spike_ok_arr,
    "detect_regime_vals": bot.detect_regime_vals,
    "_fresh_bos_bars_ago_v4": bot._fresh_bos_bars_ago_v4,
    "compute_indicators": bot.compute_indicators,
    "_to_epoch_sec": bot._to_epoch_sec,
})

N_ENT = 200
N_HTF = 120


def _ent_arrays(volume: np.ndarray | None = None, close: np.ndarray | None = None) -> dict:
    """Array entry sintetis flat: close=120, vwap=100, atr=3.0 (d_res = +6.67)."""
    c = close if close is not None else np.full(N_ENT, 120.0)
    return {
        "Close": c,
        "Open": c - 0.5,
        "High": c + 1.0,
        "Low": c - 1.5,
        "Volume": volume if volume is not None else np.full(N_ENT, 500.0),
        "ema20": np.full(N_ENT, 118.0),
        "ema50": np.full(N_ENT, 116.0),
        "ema200": np.full(N_ENT, 114.0),
        "atr14": np.full(N_ENT, 3.0),
        "rsi14": np.full(N_ENT, 55.0),
        "mad_zscore20": np.full(N_ENT, 0.5),
        "vwap": np.full(N_ENT, 100.0),
        "vwap_z": np.full(N_ENT, 1.0),
        "slope20": np.full(N_ENT, 0.1),
        "squeeze_ratio": np.full(N_ENT, 1.0),
        "vol_ratio": np.full(N_ENT, 1.2),
        "atr_pct_rank": np.full(N_ENT, 0.5),
        "adx14": np.full(N_ENT, 25.0),
        "er20": np.full(N_ENT, 0.5),
    }


def _htf_arrays() -> dict:
    """Array HTF sintetis flat (trend bull lembut, cukup utk gerbang awal)."""
    return {
        "Close": np.full(N_HTF, 121.0),
        "Open": np.full(N_HTF, 120.5),
        "High": np.full(N_HTF, 122.0),
        "Low": np.full(N_HTF, 120.0),
        "ema20": np.full(N_HTF, 120.5),
        "ema50": np.full(N_HTF, 120.0),
        "ema200": np.full(N_HTF, 119.0),
        "atr14": np.full(N_HTF, 2.0),
        "atr_pct_rank": np.full(N_HTF, 0.5),
        "adx14": np.full(N_HTF, 25.0),
        "er20": np.full(N_HTF, 0.5),
        "rsi14": np.full(N_HTF, 55.0),
        "plus_di": np.full(N_HTF, 25.0),
        "minus_di": np.full(N_HTF, 15.0),
        "vwap": np.full(N_HTF, 120.0),
        "vwap_z": np.full(N_HTF, 0.5),
        "mad_zscore20": np.full(N_HTF, 0.3),
        "slope20": np.full(N_HTF, 0.05),
        "squeeze_ratio": np.full(N_HTF, 1.0),
        "vol_ratio": np.full(N_HTF, 1.0),
    }


def _zf_arrays(ent_a: dict, mode: str = "SWING") -> dict:
    base_sp = float(bot.GLOBAL["spread_pts"].get("XAUUSD", 0.35))
    return zfl.compute_zf_xau_arrays(ent_a, mode=mode, live_spread_pts=None, base_spread_pts=base_sp)


# ------------------------------------------------------------------
# 1. Boundedness & label regime
# ------------------------------------------------------------------

def test_zf_xau_bounded_and_regime_labels():
    rng = np.random.default_rng(42)
    ent_a = _ent_arrays(
        close=np.cumsum(rng.normal(0, 1.5, N_ENT)) + 120.0,
        volume=rng.uniform(10, 2000, N_ENT),
    )
    zf = _zf_arrays(ent_a)
    assert np.all(np.isfinite(zf["zf_xau"]))
    assert float(np.min(zf["zf_xau"])) >= 0.0
    assert float(np.max(zf["zf_xau"])) <= 1.0
    assert zfl.zf_regime_label(0.95) == "FRACTURE_STOP"
    assert zfl.zf_regime_label(0.85) == "CRITICAL"
    assert zfl.zf_regime_label(0.50) == "ACTIVE_TENSION"
    assert zfl.zf_regime_label(0.10) == "LAMINAR"


# ------------------------------------------------------------------
# 2. Causality: vol_stress memakai rolling mean shift-1 (nol lookahead)
# ------------------------------------------------------------------

def test_vol_stress_causal_no_lookahead():
    vol = np.full(N_ENT, 200.0)
    vol[150:] = 800.0
    ent_a = _ent_arrays(volume=vol.copy())
    zf_a = _zf_arrays(ent_a)

    ent_b = _ent_arrays(volume=vol.copy())
    ent_b["Volume"][161:] = 99999.0
    zf_b = _zf_arrays(ent_b)

    # Semua metrik sampai index 160 (inklusif) harus identik — perubahan
    # volume di masa depan tidak boleh mengubah masa lalu.
    for key in ("p_pure", "d_res", "zf_xau", "ou_snap", "s_ratio", "vel_atr", "acc_atr", "vol_stress"):
        assert np.array_equal(np.asarray(zf_a[key])[:161], np.asarray(zf_b[key])[:161]), key


# ------------------------------------------------------------------
# 3. Rumus OU snap-back
# ------------------------------------------------------------------

def test_ou_snap_formula_and_sign():
    close = np.full(N_ENT, 100.0)
    ent_a = _ent_arrays(close=close)
    ent_a["vwap"] = np.full(N_ENT, 91.0)  # d_res = (100-91)/3 = +3.0
    zf = _zf_arrays(ent_a)
    expected = -3.0 * (1.0 - math.exp(-0.35 * 4.0))
    assert float(zf["ou_snap"][-1]) == pytest.approx(expected, abs=1e-6)
    # drift positif -> snap-back negatif (reversi menuju ekuilibrium)
    assert float(zf["ou_snap"][-1]) < 0.0


# ------------------------------------------------------------------
# 4. Circuit breaker fracture: zf > 0.92 menolak sinyal
# ------------------------------------------------------------------

def test_fracture_gate_rejects_at_zf_above_092():
    # d_res = (120-100)/3 = 6.67 -> 0.45*tanh(2.67) ~= 0.4455
    # vol spike TEPAT di bar evaluasi -> vol_stress ~= 1.0 -> +0.35
    # spread di batas persis max_spread_mult*base -> s_ratio=2.8 -> +0.18
    # total zf ~= 0.9755 > 0.92
    n = N_ENT
    ent_idx = 180
    vol = np.full(n, 0.001)
    vol[ent_idx] = 1000.0
    ent_a = _ent_arrays(volume=vol)
    htf_a = _htf_arrays()
    htf_sh = np.full(N_HTF, 130.0)
    htf_sl = np.full(N_HTF, 90.0)
    base_sp = float(bot.GLOBAL["spread_pts"].get("XAUUSD", 0.35))
    live_sp = float(bot.GLOBAL["max_spread_mult"]) * base_sp  # tepat di batas -> lolos spread gate
    # zf dihitung dgn spread live yang sama (paritas evaluator: evaluator hanya
    # membaca array zf precompute, komponen spread_stress ikut di sini).
    zf_a = zfl.compute_zf_xau_arrays(ent_a, mode="SWING", live_spread_pts=live_sp, base_spread_pts=base_sp)
    assert float(zf_a["zf_xau"][ent_idx]) > 0.92

    res, diag = zfl.evaluate_xau_zf_pair(
        htf_a, htf_sh, htf_sl, 100, ent_a, zf_a, ent_idx, 66,
        live_spread_pts=live_sp, macro_ctx=None, compute_diag=True,
    )
    assert res is None
    assert "zf_fracture" in diag


# ------------------------------------------------------------------
# 5. Determinisme
# ------------------------------------------------------------------

def test_evaluator_deterministic():
    ent_a = _ent_arrays()
    htf_a = _htf_arrays()
    zf_a = _zf_arrays(ent_a)
    htf_sh = np.full(N_HTF, 130.0)
    htf_sl = np.full(N_HTF, 90.0)
    r1, d1 = zfl.evaluate_xau_zf_pair(
        htf_a, htf_sh, htf_sl, 100, ent_a, zf_a, 180, 66,
        live_spread_pts=None, macro_ctx=None, compute_diag=True,
    )
    r2, d2 = zfl.evaluate_xau_zf_pair(
        htf_a, htf_sh, htf_sl, 100, ent_a, zf_a, 180, 66,
        live_spread_pts=None, macro_ctx=None, compute_diag=True,
    )
    assert d1 == d2
    assert r1 == r2


# ------------------------------------------------------------------
# 6. Isolasi riset: bot.py bersih dari ZF, versi tetap v4.9.15
# ------------------------------------------------------------------

def test_bot_untouched_research_only_isolation():
    # v4.9.16: pemilik memerintahkan integrasi Zuhri Formalism ke bot.py (RN-022),
    # sehingga simbol ZF kini boleh ada di bot.py — yang TETAP dilarang adalah
    # arsitektur monkeypatch eksternal (import modul drop-in / install_into_bot).
    with open(os.path.join(_REPO, "bot.py"), "r", encoding="utf-8") as f:
        src = f.read()
    assert "zf_engine_lib" not in src
    assert "xauusd_zf_engine" not in src
    assert "install_into_bot" not in src
    assert "ZF_SNAPBACK" in src  # jalur reversion ekstrem kini bagian mesin produksi
    m = importlib.reload(bot)
    assert m.BOT_VERSION.startswith("v4.9.21")
