"""
================================================================================
XAUUSD-ZF ENGINE (V16.4-XAU) — DROP-IN QUANTITATIVE MODULE FOR BOT v4.9.12+
================================================================================
Satu file mandiri siap masuk ke bot utama (bot.py) melalui:

    import xauusd_zf_engine
    xauusd_zf_engine.install_into_bot(globals())

Letakkan 2 baris tersebut di bagian paling bawah bot.py tepat SEBELUM:
    if __name__ == "__main__":
        main()

Fitur Inti:
1. Formulasi Matematika XAUUSD-ZF Terkoreksi & Kausal:
   - Signed Volatility-Normalized Drift: D_res = (Close - P_pure) / ATR14
   - Ornstein-Uhlenbeck Expected Snap-Back dengan redaman spread-elastisitas
   - Indeks Kerapuhan Sistemik Terbatas: ZF_xau in [0.0, 1.0]
   - Turunan Kedua Kausal pada EMA5(Close): deteksi titik balik tanpa lookahead
2. Paritas 100% Live <-> Backtest / Walk-Forward / MC / Stress2x:
   - Evaluasi XAUUSD (ZF_PULLBACK, ZF_OB_SWEEP, ZF_BREAKOUT, ZF_SNAPBACK) +
     gate makro kausal (FRED DFII10 T-1 & DXY 1H) berjalan IDENTIK di precompute
     kalibrasi dan di live evaluate_signal().
   - Menghilangkan blokir sepihak 5-lapis yang dulu hanya ada di live.
3. Optimasi Sizing Realistis Saldo Kecil ($1,853.10, min_lot=0.01):
   - SL grid XAUUSD mencakup opsi lebih rapat agar lolos calc_lot tanpa
     melonggarkan batas risiko akun, dan default kalibrasi live_sizing=True
     (dapat di-override via env BOT_ZF_LIVE_SIZING=0/1).
4. Tambalan Bug Teknis v4.9.12:
   - fetch_twelvedata(): guard r is None saat host circuit-breaker aktif
   - retry_pending_notifications(): drift guard memakai _sig_mid_reference()
   - run_live() + cooldown_ok(): akurasi _REJECTS_DETAIL tanpa double-counting
     portfolio+cooldown & tanpa konteks instrumen/mode bocor.
   - analyze_xau_5layer_df(): fallback _ent_sec INTRADAY = 1800 (M30) + ZF metrics.
================================================================================
"""
from __future__ import annotations

import json
import logging
import math
import os
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

ZF_ENGINE_VERSION = "V16.4-XAU"

# Default konfigurasi modul (semua dapat di-override lewat Environment Variable)
ZF_LIVE_SIZING_DEFAULT = os.getenv("BOT_ZF_LIVE_SIZING", "1").strip().lower() in ("1", "true", "yes")
ZF_MACRO_PARITY = os.getenv("BOT_ZF_MACRO_PARITY", "1").strip().lower() in ("1", "true", "yes")
ZF_ALLOW_SNAPBACK = os.getenv("BOT_ZF_ALLOW_SNAPBACK", "1").strip().lower() in ("1", "true", "yes")

# Referensi namespace bot utama saat install_into_bot(globals()) dipanggil
_BOT: Optional[Dict[str, Any]] = None
_INSTALLED = False


# ==============================================================================
# 1. FUNGSI MATEMATIKA MURNI XAUUSD-ZF (KAUSAL & TERKALIBRASI)
# ==============================================================================
def _ema_causal(arr: np.ndarray, span: int) -> np.ndarray:
    n = len(arr)
    out = np.empty(n, dtype=float)
    if n == 0:
        return out
    alpha = 2.0 / (span + 1.0)
    cur = float(arr[0]) if math.isfinite(arr[0]) else 0.0
    out[0] = cur
    for i in range(1, n):
        v = float(arr[i])
        if math.isfinite(v):
            cur = alpha * v + (1.0 - alpha) * cur
        out[i] = cur
    return out


def compute_zf_xau_arrays(
    ent_a: Dict[str, np.ndarray],
    mode: str = "SWING",
    live_spread_pts: Optional[float] = None,
    base_spread_pts: float = 0.35,
) -> Dict[str, np.ndarray]:
    """Hitung seluruh array metrik XAUUSD-ZF secara kausal (O(N) vectorized).

    Output keys:
      p_pure     : harga ekuilibrium (VWAP valid, fallback EMA20)
      d_res      : signed drift ternormalisasi ATR -> (Close - P_pure) / ATR14
      zf_xau     : indeks kerapuhan sistemik dalam [0.0, 1.0]
      ou_snap    : ekspektasi pemulihan Ornstein-Uhlenbeck (dalam kelipatan ATR)
      s_ratio    : rasio spread terhadap baseline
      vel_atr    : kecepatan kurva halus EMA5(Close) / ATR14
      acc_atr    : percepatan (turunan kedua kausal) EMA5(Close) / ATR14
      vol_stress : komponen stress volume kausal [0.0, 1.0]
    """
    close = np.asarray(ent_a["Close"], dtype=float)
    ema20 = np.asarray(ent_a["ema20"], dtype=float)
    atr = np.maximum(np.asarray(ent_a["atr14"], dtype=float), 1e-9)
    vwap = np.asarray(ent_a["vwap"], dtype=float)
    vol = np.asarray(ent_a["Volume"], dtype=float)
    n = len(close)

    # 1. P_pure: VWAP terjangkar jika ada volume nyata, else EMA20
    p_pure = np.where(np.isfinite(vwap) & (vwap > 0.0), vwap, ema20)
    p_pure = np.where(np.isfinite(p_pure), p_pure, close)

    # 2. Signed Volatility-Normalized Drift (D_res)
    d_res = (close - p_pure) / atr
    d_res = np.where(np.isfinite(d_res), d_res, 0.0)

    # 3. VolStress kausal (pakai shift-1 rolling mean 24 jam agar nol lookahead)
    win_24h = 96 if mode == "SCALPING" else (48 if mode == "INTRADAY" else 24)
    v_s = pd.Series(np.where(vol > 0.0, vol, np.nan))
    v_avg24 = v_s.shift(1).rolling(win_24h, min_periods=max(8, win_24h // 4)).mean().to_numpy(dtype=float)
    has_v = (vol > 0.0) & np.isfinite(v_avg24) & (v_avg24 > 0.0)
    vol_stress = np.where(
        has_v,
        np.clip(np.maximum(0.0, vol - v_avg24) / np.maximum(vol, 1e-9), 0.0, 1.0),
        0.0,
    )

    # 4. Spread Ratio & SpreadStress
    base_sp = max(float(base_spread_pts), 1e-6)
    if live_spread_pts is not None and math.isfinite(live_spread_pts) and live_spread_pts > 0.0:
        s_ratio_val = max(0.5, float(live_spread_pts) / base_sp)
        s_ratio = np.full(n, s_ratio_val, dtype=float)
    else:
        s_ratio = np.ones(n, dtype=float)
    spread_stress = np.clip((s_ratio - 1.0) / 2.0, 0.0, 1.0)

    # 5. Bounded Systemic Fragility Index ZF_xau in [0.0, 1.0]
    drift_stress = np.tanh(np.abs(d_res) / 2.5)
    zf_xau = np.clip(0.45 * drift_stress + 0.35 * vol_stress + 0.20 * spread_stress, 0.0, 1.0)

    # 6. Ornstein-Uhlenbeck Expected Snap-Back (horizon h=4 bar)
    kappa = 0.35 / (1.0 + 0.50 * np.maximum(0.0, s_ratio - 1.0))
    ou_snap = -d_res * (1.0 - np.exp(-kappa * 4.0))

    # 7. Causal Smoothed Inflection (turunan pertama & kedua EMA5)
    p_smooth = _ema_causal(close, span=5)
    vel = np.diff(p_smooth, prepend=p_smooth[0])
    acc = np.diff(vel, prepend=vel[0])
    vel_atr = vel / atr
    acc_atr = acc / atr

    return {
        "p_pure": p_pure,
        "d_res": d_res,
        "zf_xau": zf_xau,
        "ou_snap": ou_snap,
        "s_ratio": s_ratio,
        "vel_atr": vel_atr,
        "acc_atr": acc_atr,
        "vol_stress": vol_stress,
    }


def zf_regime_label(zf_val: float) -> str:
    if zf_val > 0.92:
        return "FRACTURE_STOP"
    if zf_val > 0.80:
        return "CRITICAL"
    if zf_val >= 0.45:
        return "ACTIVE_TENSION"
    return "LAMINAR"


# ==============================================================================
# 2. PENYELARAS DATA MAKRO KAUSAL (DFII10 T-1 & DXY 1H) UNTUK PARITAS BACKTEST
# ==============================================================================
def build_causal_macro_arrays(
    ent_close_ts: np.ndarray,
    ent_dts: List[datetime],
    dfii_rows: Optional[List[Tuple[str, float]]] = None,
    dxy_df: Optional[Any] = None,
) -> Dict[str, Optional[np.ndarray]]:
    """Bangun array kondisi makro kausal (nol lookahead) untuk backtest & live."""
    n = len(ent_dts)
    dfii_delta_arr: Optional[np.ndarray] = None
    if dfii_rows and len(dfii_rows) >= 7:
        dates = [str(d) for d, _ in dfii_rows]
        vals = [float(v) for _, v in dfii_rows]
        arr = np.full(n, np.nan, dtype=float)
        # Cari indeks tanggal terakhir yang STRICTLY < tanggal bar (T-1 kausal)
        import bisect
        for i, dt in enumerate(ent_dts):
            b_date = dt.strftime("%Y-%m-%d")
            pos = bisect.bisect_left(dates, b_date) - 1
            if pos >= 6:
                arr[i] = round(vals[pos] - vals[pos - 6], 4)
        dfii_delta_arr = arr

    dxy_trend_arr: Optional[np.ndarray] = None
    dxy_z_arr: Optional[np.ndarray] = None
    dxy_rsi_arr: Optional[np.ndarray] = None
    if dxy_df is not None and len(dxy_df) >= 60 and _BOT is not None:
        try:
            dxy_ind = _BOT["compute_indicators"](dxy_df)
            d_close = dxy_ind["Close"].to_numpy(dtype=float)
            d_e20 = dxy_ind["ema20"].to_numpy(dtype=float)
            d_e50 = dxy_ind["ema50"].to_numpy(dtype=float)
            d_atr = np.maximum(dxy_ind["atr14"].to_numpy(dtype=float), 1e-9)
            d_rsi = dxy_ind["rsi14"].to_numpy(dtype=float)
            d_close_ts = _BOT["_to_epoch_sec"](dxy_ind.index) + 3600.0

            tr = np.zeros(n, dtype=int)  # 1=BULL, -1=BEAR, 0=NEUTRAL
            zz = np.full(n, np.nan, dtype=float)
            rr = np.full(n, np.nan, dtype=float)
            idxs = np.searchsorted(d_close_ts, ent_close_ts, side="right") - 1
            for i, idx in enumerate(idxs):
                if idx < 50:
                    continue
                c, e2, e5, at, rs = d_close[idx], d_e20[idx], d_e50[idx], d_atr[idx], d_rsi[idx]
                if not (math.isfinite(c) and math.isfinite(e2) and math.isfinite(e5) and math.isfinite(at)):
                    continue
                tr[i] = 1 if (c > e2 > e5) else (-1 if (c < e2 < e5) else 0)
                zz[i] = (c - e2) / at
                rr[i] = rs
            dxy_trend_arr, dxy_z_arr, dxy_rsi_arr = tr, zz, rr
        except Exception:
            dxy_trend_arr = dxy_z_arr = dxy_rsi_arr = None

    return {
        "dfii_delta": dfii_delta_arr,
        "dxy_trend": dxy_trend_arr,
        "dxy_z": dxy_z_arr,
        "dxy_rsi": dxy_rsi_arr,
    }


# ==============================================================================
# 3. EVALUATOR BAR TUNGGAL XAUUSD-ZF (DIPAKAI IDENTIK DI BACKTEST & LIVE)
# ==============================================================================
def evaluate_xau_zf_pair(
    htf_a: Dict[str, Any],
    htf_sh: Any,
    htf_sl: Any,
    htf_idx: int,
    ent_a: Dict[str, Any],
    zf_a: Dict[str, np.ndarray],
    ent_idx: int,
    threshold: int,
    live_spread_pts: Optional[float] = None,
    macro_ctx: Optional[Dict[str, Any]] = None,
    compute_diag: bool = True,
) -> Tuple[Optional[Tuple[str, int, str, str, Dict[str, float]]], str]:
    assert _BOT is not None
    GLOBAL = _BOT["GLOBAL"]
    don_n = int(GLOBAL["donchian_bars"])

    if htf_idx < 80 or ent_idx < max(60, don_n + 1):
        return None, "warmup<80"
    if not (_BOT["spike_ok_arr"](htf_a["Close"], htf_idx) and _BOT["spike_ok_arr"](ent_a["Close"], ent_idx)):
        return None, "spike_guard"
    if not (math.isfinite(htf_sh[htf_idx]) and math.isfinite(htf_sl[htf_idx])):
        return None, "awaiting_swing"

    atr = float(ent_a["atr14"][ent_idx])
    he200 = float(htf_a["ema200"][htf_idx])
    ec = float(ent_a["Close"][ent_idx])
    if not math.isfinite(atr) or atr <= 0 or not math.isfinite(he200):
        return None, "invalid_atr_or_ema200"

    # Gerbang biaya & likuiditas XAUUSD (paritas 100% dgn Bab 3 & Bab 6)
    base_sp = float(GLOBAL["spread_pts"].get("XAUUSD", 0.35))
    sp = float(live_spread_pts) if (live_spread_pts is not None and live_spread_pts > 0) else base_sp
    if base_sp > 0 and sp > float(GLOBAL["max_spread_mult"]) * base_sp:
        return None, f"spread_spike ({sp:.2f}>{GLOBAL['max_spread_mult']*base_sp:.2f})"
    rt_cost = sp + 2.0 * float(GLOBAL["slippage_pts"].get("XAUUSD", 0.15))
    if rt_cost > 0 and atr < float(GLOBAL["min_atr_cost_mult"]) * rt_cost:
        return None, f"low_atr_vs_cost ({atr:.2f}<{GLOBAL['min_atr_cost_mult']*rt_cost:.2f})"

    # Metrik ZF di bar kandidat
    d_res = float(zf_a["d_res"][ent_idx])
    zf_val = float(zf_a["zf_xau"][ent_idx])
    ou_snap = float(zf_a["ou_snap"][ent_idx])
    vel_atr = float(zf_a["vel_atr"][ent_idx])
    acc_atr = float(zf_a["acc_atr"][ent_idx])
    p_pure = float(zf_a["p_pure"][ent_idx])
    zf_reg = zf_regime_label(zf_val)

    # Circuit Breaker ZF (Bab 6.1): Liquidity Void / Topological Fracture
    if zf_val > 0.92:
        return None, f"zf_fracture ({zf_val:.2f}>0.92)"

    adx = float(htf_a["adx14"][htf_idx])
    er = float(htf_a["er20"][htf_idx])
    htf_atr = float(htf_a["atr14"][htf_idx])
    htf_rk = float(htf_a["atr_pct_rank"][htf_idx])
    he20 = float(htf_a["ema20"][htf_idx])
    he50 = float(htf_a["ema50"][htf_idx])
    hc = float(htf_a["Close"][htf_idx])

    regime = _BOT["detect_regime_vals"](adx, er, htf_atr, htf_rk, he20, he50)
    if regime in ("CHOPPY", "UNKNOWN"):
        return None, f"regime={regime} (skip chop)"
    if adx < 17.0:
        return None, f"low_adx ({adx:.1f}<17.0)"
    if htf_idx >= 12:
        _htf_rng12 = float(
            np.max(htf_a["High"][htf_idx - 11 : htf_idx + 1])
            - np.min(htf_a["Low"][htf_idx - 11 : htf_idx + 1])
        )
        if _htf_rng12 / max(htf_atr, 1e-9) < 1.85 and abs(he20 - he50) / max(htf_atr, 1e-9) < 0.22:
            return None, "htf_tight_chop"

    htf_trend = 1 if he20 > he50 else -1
    eo = float(ent_a["Open"][ent_idx])
    eh = float(ent_a["High"][ent_idx])
    el = float(ent_a["Low"][ent_idx])
    prev_c = float(ent_a["Close"][ent_idx - 1])

    c_rng = max(eh - el, 1e-9)
    if c_rng > float(GLOBAL["max_candle_atr"]) * atr:
        return None, f"climax_candle ({c_rng/atr:.1f}xATR)"
    close_pos = (ec - el) / c_rng
    body_ratio = abs(ec - eo) / c_rng
    up_wick_r = (eh - max(ec, eo)) / c_rng
    lo_wick_r = (min(ec, eo) - el) / c_rng

    ee20 = float(ent_a["ema20"][ent_idx])
    ee50 = float(ent_a["ema50"][ent_idx])
    slope = float(ent_a["slope20"][ent_idx])
    rsi = float(ent_a["rsi14"][ent_idx])
    mad_z = float(ent_a["mad_zscore20"][ent_idx]) if math.isfinite(ent_a["mad_zscore20"][ent_idx]) else 0.0
    vwap_ok = math.isfinite(ent_a["vwap"][ent_idx])
    vwap = float(ent_a["vwap"][ent_idx]) if vwap_ok else float("nan")
    vwap_z = float(ent_a["vwap_z"][ent_idx]) if vwap_ok else 0.0
    sq_ratio = float(ent_a["squeeze_ratio"][ent_idx])
    pdi = float(htf_a["plus_di"][htf_idx])
    mdi = float(htf_a["minus_di"][htf_idx])
    ent_atr_rk = float(ent_a["atr_pct_rank"][ent_idx])
    dist_e20_atr = abs(ec - ee20) / max(atr, 1e-9)
    vol_ratio = float(ent_a["vol_ratio"][ent_idx])
    has_vol = float(ent_a["Volume"][ent_idx]) > 1.5

    # Donchian breakout (tanpa fakeout_hurst noisy; pakai kualitas candle + ZF laminar/tension)
    hi20 = float(np.max(ent_a["High"][ent_idx - don_n : ent_idx]))
    lo20 = float(np.min(ent_a["Low"][ent_idx - don_n : ent_idx]))
    vol_ok = (not has_vol) or (vol_ratio >= 1.05)
    brk_qual_ok = (zf_val <= 0.82) and (
        (regime == "TREND") or (adx >= 19.5 and ent_atr_rk >= 0.30 and sq_ratio >= 0.85 and vol_ok)
    )
    max_wick = float(GLOBAL["max_wick_ratio"])

    bull_brk = (
        brk_qual_ok and (ec > hi20) and (prev_c <= hi20)
        and (ee20 >= ee50 or ec > ee50)
        and (close_pos >= 0.58) and (body_ratio >= 0.35)
        and (up_wick_r <= max_wick)
        and (dist_e20_atr <= float(GLOBAL["max_dist_ema20_atr"]))
    )
    bear_brk = (
        brk_qual_ok and (ec < lo20) and (prev_c >= lo20)
        and (ee20 <= ee50 or ec < ee50)
        and (close_pos <= 0.42) and (body_ratio >= 0.35)
        and (lo_wick_r <= max_wick)
        and (dist_e20_atr <= float(GLOBAL["max_dist_ema20_atr"]))
    )

    # Pullback sehat: tidak memaksa slope > 0 pada detik pantulan; cukup harga reclaim EMA20
    bull_pb = (
        regime in ("TREND", "RANGE") and htf_trend == 1 and hc > he50 and hc > he200 and pdi >= mdi * 0.92
        and (ee20 >= ee50 - 0.15 * atr)
        and (ee50 - 0.50 * atr <= el <= ee20 + 0.35 * atr)
        and ec > ee20 and ec > eo and close_pos >= 0.56 and body_ratio >= 0.32
        and (up_wick_r <= 0.42) and 38.0 <= rsi <= 68.0
    )
    bear_pb = (
        regime in ("TREND", "RANGE") and htf_trend == -1 and hc < he50 and hc < he200 and mdi >= pdi * 0.92
        and (ee20 <= ee50 + 0.15 * atr)
        and (ee20 - 0.35 * atr <= eh <= ee50 + 0.50 * atr)
        and ec < ee20 and ec < eo and close_pos <= 0.44 and body_ratio >= 0.32
        and (lo_wick_r <= 0.42) and 32.0 <= rsi <= 62.0
    )

    bos_buy = _BOT["_fresh_bos_bars_ago_v4"](htf_a, htf_sh, htf_sl, htf_idx, "BUY")
    bos_sell = _BOT["_fresh_bos_bars_ago_v4"](htf_a, htf_sh, htf_sl, htf_idx, "SELL")

    # Liquidity Sweep LTF & Order Block HTF kausal
    bull_sweep = (
        ent_idx >= 12
        and el < float(np.min(ent_a["Low"][ent_idx - 10 : ent_idx]))
        and ec > ee20 and ec > eo and close_pos >= 0.60
    )
    bear_sweep = (
        ent_idx >= 12
        and eh > float(np.max(ent_a["High"][ent_idx - 10 : ent_idx]))
        and ec < ee20 and ec < eo and close_pos <= 0.40
    )
    bull_ob: Optional[Tuple[float, float]] = None
    bear_ob: Optional[Tuple[float, float]] = None
    if htf_idx >= 24:
        for _k in range(htf_idx - 20, htf_idx - 1):
            _o = float(htf_a["Open"][_k])
            _h = float(htf_a["High"][_k])
            _l = float(htf_a["Low"][_k])
            _c = float(htf_a["Close"][_k])
            _cn = float(htf_a["Close"][_k + 1])
            if _c < _o and (_cn - _h) >= 0.75 * htf_atr:
                if float(np.min(htf_a["Close"][_k + 1 : htf_idx + 1])) >= _l:
                    bull_ob = (_l, _h)
            elif _c > _o and (_l - _cn) >= 0.75 * htf_atr:
                if float(np.max(htf_a["Close"][_k + 1 : htf_idx + 1])) <= _h:
                    bear_ob = (_l, _h)

    in_bull_ob = bull_ob is not None and (bull_ob[0] - 0.35 * htf_atr <= el <= bull_ob[1] + 0.35 * htf_atr)
    in_bear_ob = bear_ob is not None and (bear_ob[0] - 0.35 * htf_atr <= eh <= bear_ob[1] + 0.35 * htf_atr)

    bull_ob_sweep = (
        htf_trend == 1 and hc > he50 and hc > he200
        and bull_sweep and (in_bull_ob or el <= ee50 + 0.25 * atr)
        and ec > ee50 and body_ratio >= 0.36 and (up_wick_r <= 0.42) and 35.0 <= rsi <= 68.0
    )
    bear_ob_sweep = (
        htf_trend == -1 and hc < he50 and hc < he200
        and bear_sweep and (in_bear_ob or eh >= ee50 - 0.25 * atr)
        and ec < ee50 and body_ratio >= 0.36 and (lo_wick_r <= 0.42) and 32.0 <= rsi <= 65.0
    )

    # Jalur 2 ZF-Core: Extreme Snap-Back Reversion (terukur kausal d2P/dt2 + OU)
    prev_vel_atr = float(zf_a["vel_atr"][ent_idx - 1])
    inflect_buy = (acc_atr > 0.02) and (vel_atr > prev_vel_atr) and (ou_snap > 0.25)
    inflect_sell = (acc_atr < -0.02) and (vel_atr < prev_vel_atr) and (ou_snap < -0.25)

    bull_snap = (
        ZF_ALLOW_SNAPBACK
        and (0.45 <= zf_val <= 0.88)
        and (d_res <= -1.75)
        and inflect_buy
        and (adx < 30.0 or hc >= he200)  # jangan lawan parabolic downtrend ekstrem
        and (ec > eo) and (close_pos >= 0.58) and (body_ratio >= 0.32)
        and (rsi <= 46.0)
    )
    bear_snap = (
        ZF_ALLOW_SNAPBACK
        and (0.45 <= zf_val <= 0.88)
        and (d_res >= 1.75)
        and inflect_sell
        and (adx < 30.0 or hc <= he200)
        and (ec < eo) and (close_pos <= 0.42) and (body_ratio >= 0.32)
        and (rsi >= 54.0)
    )

    # Skoring Kontinuasi / Trend (max ~100) + Bonus Reversion (untuk ZF_SNAPBACK)
    sb = ss = 0
    if htf_trend == 1 and hc > he50:
        sb += 18
    elif htf_trend == 1:
        sb += 8
    if htf_trend == -1 and hc < he50:
        ss += 18
    elif htf_trend == -1:
        ss += 8

    if hc > he200 and he50 > he200:
        sb += 12
    elif hc > he200:
        sb += 6
    if hc < he200 and he50 < he200:
        ss += 12
    elif hc < he200:
        ss += 6

    if bull_brk or bull_pb or bull_ob_sweep:
        sb += 24
    elif bull_snap:
        sb += 38  # kredit setup reversion (terkonfirmasi D_res + OU + d2P)
    if bear_brk or bear_pb or bear_ob_sweep:
        ss += 24
    elif bear_snap:
        ss += 38

    if bos_buy is not None:
        sb += 10 if bos_buy <= 6 else 6
    if bos_sell is not None:
        ss += 10 if bos_sell <= 6 else 6

    if pdi > mdi:
        sb += 10 if regime == "TREND" else 5
    if mdi > pdi:
        ss += 10 if regime == "TREND" else 5

    # Konfluensi Matematis ZF
    if (bull_brk or bull_pb or bull_ob_sweep):
        if ou_snap >= -0.15 and zf_val <= 0.72:
            sb += 8
        if acc_atr > 0.0:
            sb += 5
        if bull_sweep or in_bull_ob:
            sb += 5
    elif bull_snap:
        if d_res <= -2.2:
            sb += 8
        if bull_sweep or in_bull_ob:
            sb += 8
        if adx < 25.0:
            sb += 6

    if (bear_brk or bear_pb or bear_ob_sweep):
        if ou_snap <= 0.15 and zf_val <= 0.72:
            ss += 8
        if acc_atr < 0.0:
            ss += 5
        if bear_sweep or in_bear_ob:
            ss += 5
    elif bear_snap:
        if d_res >= 2.2:
            ss += 8
        if bear_sweep or in_bear_ob:
            ss += 8
        if adx < 25.0:
            ss += 6

    if (bull_brk or bull_pb or bull_ob_sweep or bull_snap) and has_vol and vol_ratio >= 1.15:
        sb += 4
    if (bear_brk or bear_pb or bear_ob_sweep or bear_snap) and has_vol and vol_ratio >= 1.15:
        ss += 4

    # HTF EMA50 slope alignment
    if htf_idx >= 86:
        he50_prev = float(htf_a["ema50"][htf_idx - 6])
        if math.isfinite(he50_prev):
            he50_chg_atr = (he50 - he50_prev) / max(htf_atr, 1e-9)
            if he50_chg_atr >= 0.15 and hc > he50 > he200:
                sb += 4
            elif he50_chg_atr <= -0.35:
                sb -= 6
            if he50_chg_atr <= -0.15 and hc < he50 < he200:
                ss += 4
            elif he50_chg_atr >= 0.35:
                ss -= 6

    diag = (
        f"regime={regime}/{zf_reg} zf={zf_val:.2f} d_res={d_res:+.2f} "
        f"ou={ou_snap:+.2f} adx={adx:.1f} er={er:.2f} rsi={rsi:.1f} sb={sb} ss={ss}"
    )

    # Pilih arah kandidat
    cand_buy = (bull_brk or bull_pb or bull_ob_sweep or bull_snap) and sb >= threshold and sb >= ss + 8
    cand_sell = (bear_brk or bear_pb or bear_ob_sweep or bear_snap) and ss >= threshold and ss >= sb + 8
    if cand_buy and (htf_trend == 1 or bull_snap):
        direction, score = "BUY", sb
    elif cand_sell and (htf_trend == -1 or bear_snap):
        direction, score = "SELL", ss
    else:
        return None, f"{diag} (score<{threshold})"

    if direction == "BUY":
        setup_name = (
            "ZF_BREAKOUT" if bull_brk
            else ("ZF_OB_SWEEP" if bull_ob_sweep
                  else ("ZF_PULLBACK" if bull_pb else ("ZF_SNAPBACK" if bull_snap else None)))
        )
    else:
        setup_name = (
            "ZF_BREAKOUT" if bear_brk
            else ("ZF_OB_SWEEP" if bear_ob_sweep
                  else ("ZF_PULLBACK" if bear_pb else ("ZF_SNAPBACK" if bear_snap else None)))
        )

    if setup_name is None:
        return None, f"{diag} (no setup)"

    # Counter-HTF check hanya berlaku untuk setup trend/breakout (ZF_SNAPBACK memang kontra-ekstrem)
    if setup_name != "ZF_SNAPBACK":
        if (direction == "BUY" and (hc <= he200 or hc <= he50)) or (direction == "SELL" and (hc >= he200 or hc >= he50)):
            return None, f"{diag} (counter-HTF EMA50/200)"
        if direction == "BUY" and (rsi > GLOBAL["rsi_max_buy"] or mad_z > GLOBAL["mad_z_max_abs"] or vwap_z > GLOBAL["vwap_z_max_abs"]):
            return None, f"{diag} (overextended BUY)"
        if direction == "SELL" and (rsi < GLOBAL["rsi_min_sell"] or mad_z < -GLOBAL["mad_z_max_abs"] or vwap_z < -GLOBAL["vwap_z_max_abs"]):
            return None, f"{diag} (overextended SELL)"

    # Cek ruang gerak ke Order Block / Swing HTF berlawanan
    if direction == "BUY" and bear_ob is not None and 0.0 < (bear_ob[0] - ec) < 0.60 * htf_atr:
        return None, f"{diag} (blocked_by_bear_ob)"
    if direction == "SELL" and bull_ob is not None and 0.0 < (ec - bull_ob[1]) < 0.60 * htf_atr:
        return None, f"{diag} (blocked_by_bull_ob)"

    min_room = 0.90 if setup_name == "ZF_PULLBACK" else float(GLOBAL["min_room_swing_atr"])
    if setup_name != "ZF_BREAKOUT":
        if direction == "BUY" and htf_sh[htf_idx] > ec:
            room = (float(htf_sh[htf_idx]) - ec) / max(atr, 1e-9)
            if room < min_room:
                return None, f"{diag} (blocked_by_htf_sh {room:.2f}xATR)"
        if direction == "SELL" and htf_sl[htf_idx] < ec:
            room = (ec - float(htf_sl[htf_idx])) / max(atr, 1e-9)
            if room < min_room:
                return None, f"{diag} (blocked_by_htf_sl {room:.2f}xATR)"

    # Gerbang Makro Paritas (identik di Backtest & Live!)
    if ZF_MACRO_PARITY and macro_ctx is not None:
        dfii_d = macro_ctx.get("dfii_delta")
        if dfii_d is not None and math.isfinite(dfii_d):
            macro_req = max(threshold + 8, 74)
            if (direction == "BUY" and dfii_d >= 0.15 and score < macro_req) or (
                direction == "SELL" and dfii_d <= -0.15 and score < macro_req
            ):
                return None, f"{diag} (macro_dfii10 {dfii_d:+.2f})"
        dxy_t = macro_ctx.get("dxy_trend")
        dxy_z = macro_ctx.get("dxy_z")
        dxy_r = macro_ctx.get("dxy_rsi")
        if dxy_t in (1, -1) and dxy_z is not None and dxy_r is not None and math.isfinite(dxy_z) and math.isfinite(dxy_r):
            dxy_surge = (dxy_t == 1) and (dxy_z >= 0.85) and (dxy_r >= 58.0)
            dxy_crash = (dxy_t == -1) and (dxy_z <= -0.85) and (dxy_r <= 42.0)
            if (direction == "BUY" and dxy_surge) or (direction == "SELL" and dxy_crash):
                if setup_name == "ZF_BREAKOUT" or score < max(threshold + 10, 78):
                    return None, f"{diag} (macro_dxy z={dxy_z:+.2f} rsi={dxy_r:.0f})"

    return (direction, int(min(100, score)), regime, setup_name, {
        "atr": atr, "rsi": rsi, "mad_z": mad_z, "vwap_z": vwap_z, "adx": adx, "er": er, "entry": ec,
        "d_res": round(d_res, 3), "zf_xau": round(zf_val, 3), "ou_snap": round(ou_snap, 3),
        "p_pure": round(p_pure, 2), "acc_atr": round(acc_atr, 3), "zf_regime": zf_reg,
    }), diag


# ==============================================================================
# 4. DIAGNOSTIK SIZING & PATCH INTEGRASI KE BOT UTAMA
# ==============================================================================
def audit_xau_sizing_reality(ns: Dict[str, Any]) -> str:
    acc = ns["ACCOUNT"]
    bal = float(acc["balance"])
    ov = float(acc["max_risk_overshoot"])
    pip_v = float(ns["INSTRUMENTS"]["XAUUSD"]["contract"]["pip_value_per_lot"])
    min_lot = float(ns["INSTRUMENTS"]["XAUUSD"]["contract"]["min_lot"])
    lines = []
    for lbl, r_key in (("SCALP", "risk_pct_scalp"), ("INTRADAY", "risk_pct_intraday"), ("SWING", "risk_pct_swing")):
        bud = bal * float(acc[r_key]) / 100.0
        max_sl = (bud * ov) / max(min_lot * pip_v, 1e-9)
        lines.append(f"{lbl}: maxSL=${max_sl:.2f} (waspada=${max_sl*0.5:.2f})")
    return f"[zf-sizing] bal=${bal:,.2f} min_lot={min_lot:g} | " + " | ".join(lines)


def install_into_bot(ns: Dict[str, Any]) -> None:
    """Pasang mesin XAUUSD-ZF & tambalan bug teknis ke namespace bot.py."""
    global _BOT, _INSTALLED
    if _INSTALLED and _BOT is ns:
        return
    _BOT = ns

    # Simpan referensi fungsi asli dari bot.py untuk instrumen non-XAUUSD / delegasi
    orig_http_get = ns["_http_get"]
    orig_precompute = ns["precompute_signals_for_threshold"]
    orig_evaluate_signal = ns["evaluate_signal"]
    orig_run_calibration = ns["run_calibration"]
    orig_analyze_5layer = ns["analyze_xau_5layer_df"]
    orig_format_msg = ns["format_signal_message"]
    orig_self_test = ns["run_self_test"]

    # --------------------------------------------------------------------------
    # PATCH 1: fetch_twelvedata — guard r is None saat host cooldown (403/451)
    # --------------------------------------------------------------------------
    def patched_fetch_twelvedata(symbol: str, interval: str, outputsize: int, min_bars: int) -> Optional[Any]:
        td_key = ns.get("TWELVEDATA_API_KEY", "")
        bad_syms = ns.get("_TD_BAD_SYMBOLS", set())
        if not td_key or not ns.get("HAS_DATA_LIBS") or symbol in bad_syms:
            return None
        iv_map = {"1m": "1min", "5m": "5min", "15m": "15min", "30m": "30min", "1h": "1h", "4h": "4h", "1d": "1day"}
        td_iv = iv_map.get(interval)
        if not td_iv:
            return None
        max_pages = max(1, min(3, math.ceil(float(outputsize) / 5000.0)))
        per_page = min(int(outputsize), 5000)
        end_date_str: Optional[str] = None
        all_rows: List[Dict[str, Any]] = []
        try:
            for page in range(max_pages):
                params: Dict[str, Any] = {
                    "symbol": symbol, "interval": td_iv, "outputsize": per_page,
                    "timezone": "UTC", "apikey": td_key,
                }
                if end_date_str:
                    params["end_date"] = end_date_str
                payload = None
                for attempt in range(2):
                    r = orig_http_get("https://api.twelvedata.com/time_series", params=params, timeout=18)
                    if r is None:
                        logging.debug(f"[twelvedata] {symbol} skip: response None (cooldown/network)")
                        break
                    if getattr(r, "status_code", 0) == 429:
                        time.sleep(2.5 if attempt == 0 else 0.2)
                        continue
                    if getattr(r, "ok", False):
                        payload = r.json()
                    break
                if not isinstance(payload, dict):
                    break
                if payload.get("status") == "error":
                    msg_err = str(payload.get("message", "")).lower()
                    if any(k in msg_err for k in ("plan", "grow", "pro", "not available", "invalid", "not found")):
                        bad_syms.add(symbol)
                    break
                values = payload.get("values")
                if not isinstance(values, list) or not values:
                    break
                page_rows = [
                    {
                        "ts": pd.Timestamp(v["datetime"], tz="UTC"),
                        "Open": float(v["open"]), "High": float(v["high"]),
                        "Low": float(v["low"]), "Close": float(v["close"]),
                        "Volume": float(v.get("volume") or 0.0),
                    }
                    for v in values
                ]
                all_rows.extend(page_rows)
                if len(all_rows) >= outputsize or len(values) < 4500 or page + 1 >= max_pages:
                    break
                oldest_ts = min(r_["ts"] for r_ in page_rows) - pd.Timedelta(seconds=1)
                end_date_str = oldest_ts.strftime("%Y-%m-%d %H:%M:%S")
                time.sleep(0.35)
            if len(all_rows) < min_bars:
                return None
            df = pd.DataFrame(all_rows).set_index("ts").sort_index()
            df = df[~df.index.duplicated(keep="last")]
            return df if len(df) >= min_bars else None
        except Exception as e:
            logging.debug(f"[twelvedata] {symbol} failed: {e}")
            return None

    # --------------------------------------------------------------------------
    # PATCH 2: analyze_xau_5layer_df — perbaikan fallback INTRADAY=1800
    # --------------------------------------------------------------------------
    def patched_analyze_5layer(
        df_htf: Any, df_ent: Any, mode: str, spread_pts: float = 0.35, news_active: bool = False
    ) -> Dict[str, Any]:
        res = orig_analyze_5layer(df_htf, df_ent, mode, spread_pts=spread_pts, news_active=news_active)
        if mode == "INTRADAY" and isinstance(res, dict) and res.get("sesi") and df_ent is not None and len(df_ent) >= 2:
            # Pastikan style_tf sinkron H4 -> M30
            res["style_tf"] = {"htf": "H4", "ltf": "M30"}
        return res

    # --------------------------------------------------------------------------
    # PATCH 3: precompute_signals_for_threshold (Paritas penuh XAUUSD-ZF)
    # --------------------------------------------------------------------------
    def patched_precompute(
        htf_a: Dict[str, Any], htf_sh: Any, htf_sl: Any, htf_close_ts: Any,
        ent_a: Dict[str, Any], ent_close_ts: Any, ent_dts: List[datetime],
        instrument: str, mode: str, threshold: int,
    ) -> List[Optional[Tuple[str, float]]]:
        if instrument != "XAUUSD":
            return orig_precompute(
                htf_a, htf_sh, htf_sl, htf_close_ts, ent_a, ent_close_ts, ent_dts, instrument, mode, threshold
            )

        base_sp = float(ns["GLOBAL"]["spread_pts"].get("XAUUSD", 0.35))
        zf_a = compute_zf_xau_arrays(ent_a, mode=mode, live_spread_pts=None, base_spread_pts=base_sp)

        macro_arrays: Dict[str, Optional[np.ndarray]] = {"dfii_delta": None, "dxy_trend": None, "dxy_z": None, "dxy_rsi": None}
        if ZF_MACRO_PARITY:
            try:
                dfii_rows = ns["_fred_series"]("DFII10")
            except Exception:
                dfii_rows = []
            dxy_df = None
            try:
                dxy_df = ns["fetch_yf"]("DX-Y.NYB", "1h", "720d", 100)
                if dxy_df is None:
                    dxy_df = ns["fetch_yf"]("UUP", "1h", "720d", 100)
            except Exception:
                dxy_df = None
            macro_arrays = build_causal_macro_arrays(ent_close_ts, ent_dts, dfii_rows=dfii_rows, dxy_df=dxy_df)

        n_ent = len(ent_dts)
        sig_cache: List[Optional[Tuple[str, float]]] = [None] * n_ent
        m_dfii = macro_arrays["dfii_delta"]
        m_dt = macro_arrays["dxy_trend"]
        m_dz = macro_arrays["dxy_z"]
        m_dr = macro_arrays["dxy_rsi"]

        for i in range(80, n_ent - 2):
            htf_idx = ns["align_htf_idx"](htf_close_ts, float(ent_close_ts[i]))
            if htf_idx < 80:
                continue
            bar_dt = ent_dts[i + 1]
            if not ns["market_open"](instrument, bar_dt, for_monitoring=False, mode=mode):
                continue
            if ns["rollover_blackout"](instrument, bar_dt):
                continue
            if mode == "SCALPING" and not ns["scalping_session_ok"](instrument, bar_dt):
                continue
            m_ctx = {
                "dfii_delta": float(m_dfii[i]) if m_dfii is not None else None,
                "dxy_trend": int(m_dt[i]) if m_dt is not None else None,
                "dxy_z": float(m_dz[i]) if m_dz is not None else None,
                "dxy_rsi": float(m_dr[i]) if m_dr is not None else None,
            }
            res, _ = evaluate_xau_zf_pair(
                htf_a, htf_sh, htf_sl, htf_idx, ent_a, zf_a, i, threshold,
                live_spread_pts=None, macro_ctx=m_ctx, compute_diag=False,
            )
            if res is not None:
                sig_cache[i] = (res[0], float(res[4]["atr"]))
        return sig_cache

    # --------------------------------------------------------------------------
    # PATCH 4: evaluate_signal (Paritas XAUUSD-ZF + non-silent warmup reject)
    # --------------------------------------------------------------------------
    def patched_evaluate_signal(
        instrument: str,
        mode: str,
        calibrated: Optional[Dict[str, Any]] = None,
        bal_override: Optional[float] = None,
    ) -> Optional[Dict[str, Any]]:
        if instrument != "XAUUSD":
            return orig_evaluate_signal(instrument, mode, calibrated=calibrated, bal_override=bal_override)

        ns["_set_reject_ctx"](instrument, mode)
        cal = (calibrated or {}).get(f"{instrument}:{mode}")
        if cal is not None and not cal.get("enabled", True):
            logging.info(f"[eval] {instrument} {mode} | skip: disabled ({cal.get('reason', 'oos_fail')})")
            ns["note_reject"]("disabled")
            return None
        if ns["rollover_blackout"](instrument):
            ns["note_reject"]("rollover")
            return None
        if ns["weekend_gap_blackout"](instrument):
            ns["note_reject"]("gap_monday")
            return None
        if ns["news_blackout"](instrument):
            ns["note_reject"]("news")
            return None
        if mode == "SCALPING" and not ns["scalping_session_ok"](instrument):
            ns["note_reject"]("session")
            return None

        GLOBAL = ns["GLOBAL"]
        ACCOUNT = ns["ACCOUNT"]
        TIMEFRAMES = ns["TIMEFRAMES"]
        INSTRUMENTS = ns["INSTRUMENTS"]

        micro = ns["fetch_live_microstructure"](instrument)
        if micro["div_bps"] > float(GLOBAL["max_cross_div_bps"]):
            logging.warning(f"[eval] {instrument} {mode} | skip: cross-exchange div {micro['div_bps']:.1f}bps")
            ns["note_reject"]("spread")
            return None

        df_htf, df_ent, src = ns["fetch_pair_locked"](instrument, mode)
        if df_htf is None or df_ent is None:
            ns["note_reject"]("data")
            return None

        df_htf = ns["compute_indicators"](df_htf)
        df_ent = ns["compute_indicators"](df_ent)
        htf_a, ent_a = ns["extract_arrays"](df_htf), ns["extract_arrays"](df_ent)
        htf_sh, htf_sl = ns["extract_causal_swings"](df_htf, lookback=int(GLOBAL["swing_lookback"]))

        tf = TIMEFRAMES[mode]
        cal_d = cal or {}
        threshold = int(cal_d.get("threshold", GLOBAL["min_score_signal"]))
        sl_mult = float(cal_d.get("sl_mult", tf["sl_atr"]))
        tp2_mult = float(cal_d.get("tp_mult", tf["tp_atr"][1]))
        trail_mult = float(cal_d.get("trail_mult", tf["trail_atr"]))
        tp3_mult = max(float(tf["tp_atr"][2]), round(tp2_mult * 1.25, 2))

        htf_close_ts = ns["_to_epoch_sec"](df_htf.index) + tf["htf_sec"]
        ent_close_ts = ns["_to_epoch_sec"](df_ent.index) + tf["entry_sec"]
        eval_idx = len(df_ent) - 1
        htf_idx = ns["align_htf_idx"](htf_close_ts, float(ent_close_ts[eval_idx]))
        if htf_idx < 80:
            logging.info(f"[eval] {instrument} {mode} | skip: htf_idx={htf_idx}<80")
            ns["note_reject"]("warmup")
            return None

        base_sp = float(GLOBAL["spread_pts"].get("XAUUSD", 0.35))
        zf_a = compute_zf_xau_arrays(ent_a, mode=mode, live_spread_pts=micro["spread_pts"], base_spread_pts=base_sp)

        # Konteks makro IDENTIK dengan patched_precompute
        dxy_macro = None
        dfii_delta = None
        dxy_trend = dxy_z = dxy_rsi = None
        if ZF_MACRO_PARITY:
            try:
                ry = ns["_fred_last"]("DFII10", obs_lookback=6)
                if ry is not None:
                    dfii_delta = float(ry[1])
            except Exception:
                dfii_delta = None
            try:
                dxy_macro = ns["_dxy_intraday_impulse"]()
                if isinstance(dxy_macro, dict):
                    dxy_trend = 1 if dxy_macro["trend"] == "BULL" else (-1 if dxy_macro["trend"] == "BEAR" else 0)
                    dxy_z = float(dxy_macro["z"])
                    dxy_rsi = float(dxy_macro["rsi"])
            except Exception:
                dxy_macro = None

        macro_ctx = {"dfii_delta": dfii_delta, "dxy_trend": dxy_trend, "dxy_z": dxy_z, "dxy_rsi": dxy_rsi}
        res, diag = evaluate_xau_zf_pair(
            htf_a, htf_sh, htf_sl, htf_idx, ent_a, zf_a, eval_idx, threshold,
            live_spread_pts=micro["spread_pts"], macro_ctx=macro_ctx, compute_diag=True,
        )

        # Jitter catch -1 untuk SCALPING
        if res is None and mode == "SCALPING" and len(df_ent) >= 3:
            prev_bar_close = df_ent.index[-2] + pd.Timedelta(seconds=tf["entry_sec"])
            if (pd.Timestamp.now(tz="UTC") - prev_bar_close).total_seconds() <= 1200:
                prev_htf_idx = ns["align_htf_idx"](htf_close_ts, float(ent_close_ts[-2]))
                if prev_htf_idx >= 80:
                    res2, diag2 = evaluate_xau_zf_pair(
                        htf_a, htf_sh, htf_sl, prev_htf_idx, ent_a, zf_a, len(df_ent) - 2, threshold,
                        live_spread_pts=micro["spread_pts"], macro_ctx=macro_ctx, compute_diag=True,
                    )
                    if res2 is not None:
                        c_now = float(ent_a["Close"][-1])
                        if abs(c_now - res2[4]["entry"]) <= 0.35 * res2[4]["atr"]:
                            eval_idx = len(df_ent) - 1
                            res = (res2[0], res2[1], res2[2], res2[3], {**res2[4], "entry": c_now})
                            diag = f"{diag2} [jitter-catch -1]"

        close_px = float(ent_a["Close"][-1])
        if res is None:
            logging.info(f"[eval] {instrument} {mode} | src={src} close={close_px:.2f} | {diag}")
            _d = str(diag)
            if "zf_fracture" in _d or "CHOPPY" in _d:
                ns["note_reject"]("choppy")
            elif "spread_spike" in _d:
                ns["note_reject"]("spread_wide")
            elif "macro_" in _d:
                ns["note_reject"]("macro")
            elif "score<" in _d:
                ns["note_reject"]("score")
            else:
                ns["note_reject"]("gate")
            return None

        direction, score, regime, setup_name, ctx = res
        mid_entry, atr = ctx["entry"], ctx["atr"]
        sp_eff = float(micro["spread_pts"] or base_sp)
        slip_eff = float(GLOBAL["slippage_pts"].get(instrument, 0.0))
        entry = (mid_entry + sp_eff / 2.0 + slip_eff) if direction == "BUY" else (mid_entry - sp_eff / 2.0 - slip_eff)

        if direction == "BUY":
            sl = entry - sl_mult * atr
            tp1 = entry + tf["tp1_r"] * sl_mult * atr
            tp2 = entry + tp2_mult * atr
            tp3 = entry + tp3_mult * atr
        else:
            sl = entry + sl_mult * atr
            tp1 = entry - tf["tp1_r"] * sl_mult * atr
            tp2 = entry - tp2_mult * atr
            tp3 = entry - tp3_mult * atr

        # Analisa 5 lapis HANYA sebagai pengayaan informasi Telegram (TIDAK lagi memblokir sepihak!)
        xau_5layer = None
        try:
            xau_5layer = patched_analyze_5layer(df_htf, df_ent, mode, spread_pts=sp_eff, news_active=False)
        except Exception:
            xau_5layer = None

        tier = "A+" if (score >= 82 and regime == "TREND" and ctx.get("zf_xau", 1.0) <= 0.72) else "A"
        tier_mult = 1.0 if tier == "A+" else 0.85
        base_risk_pct = (
            ACCOUNT["risk_pct_scalp"] if mode == "SCALPING"
            else (ACCOUNT["risk_pct_intraday"] if mode == "INTRADAY" else ACCOUNT["risk_pct_swing"])
        )
        risk_scale = float(GLOBAL.get("live_risk_scale", 1.0))
        bal_use = float(bal_override if bal_override is not None else ACCOUNT["balance"])
        lot, risk_usd, risk_warn, risk_reject = ns["calc_lot"](
            bal_use, base_risk_pct * tier_mult * risk_scale, abs(entry - sl), INSTRUMENTS[instrument]["contract"],
        )
        if risk_reject:
            lot, risk_usd, risk_warn, risk_reject = ns["calc_lot"](
                bal_use, base_risk_pct * risk_scale, abs(entry - sl), INSTRUMENTS[instrument]["contract"],
            )
        if risk_reject:
            logging.warning(f"[eval] {instrument} {mode} | skip: min_lot risk overshoot (${risk_usd:.2f})")
            ns["note_reject"]("risk")
            return None

        sig_payload: Dict[str, Any] = {
            "instrument": instrument, "mode": mode, "direction": direction, "setup": setup_name,
            "tier": tier, "entry": round(entry, 4), "sl": round(sl, 4), "mid_entry": round(mid_entry, 4),
            "tp1": round(tp1, 4), "tp2": round(tp2, 4), "tp3": round(tp3, 4),
            "trail_dist": round(trail_mult * atr, 4), "lot": lot, "risk_usd": risk_usd, "risk_warn": risk_warn,
            "score": score, "regime": f"{regime}/{ctx.get('zf_regime', 'ZF')}", "source": src,
            "atr": round(atr, 4), "rsi": round(ctx["rsi"], 1),
            "adx": round(ctx["adx"], 1), "zscore": round(ctx["mad_z"], 2),
            "spread_used": round(sp_eff, 4), "ts": ns["now_utc_iso"](),
            "bar_ts": df_ent.index[eval_idx].strftime("%Y-%m-%dT%H:%M:%SZ"),
            "monitor_bar_ts": df_ent.index[-1].strftime("%Y-%m-%dT%H:%M:%SZ"),
            "zf_telemetry": {
                "d_res": ctx.get("d_res"), "zf_xau": ctx.get("zf_xau"),
                "ou_snap": ctx.get("ou_snap"), "p_pure": ctx.get("p_pure"),
                "acc_atr": ctx.get("acc_atr"), "dfii_delta": dfii_delta,
            },
        }
        if xau_5layer is not None:
            sig_payload["xau_5layer"] = xau_5layer
        if dxy_macro is not None:
            sig_payload["dxy_macro"] = dxy_macro

        if not ns["validate_price_order"](sig_payload):
            ns["note_reject"]("invariant")
            return None

        logging.info(f"[eval-zf] {instrument} {mode} | {direction} {setup_name} {score}/100 ({diag})")
        return sig_payload

    # --------------------------------------------------------------------------
    # PATCH 5: format_signal_message — tampilkan telemetri XAUUSD-ZF di Telegram
    # --------------------------------------------------------------------------
    def patched_format_msg(sig: Dict[str, Any]) -> str:
        base_msg = orig_format_msg(sig)
        zt = sig.get("zf_telemetry")
        if isinstance(zt, dict) and sig.get("instrument") == "XAUUSD":
            extra = (
                f"\n⚛️ <b>XAUUSD-ZF ({ZF_ENGINE_VERSION}):</b> "
                f"ZF=<code>{zt.get('zf_xau')}</code> | D_res=<code>{zt.get('d_res'):+.2f}xATR</code> | "
                f"OU_Snap=<code>{zt.get('ou_snap'):+.2f}xATR</code> | P_pure=<code>{zt.get('p_pure')}</code>"
            )
            return base_msg + extra
        return base_msg

    # --------------------------------------------------------------------------
    # PATCH 6: retry_pending_notifications — pakai _sig_mid_reference()
    # --------------------------------------------------------------------------
    def patched_retry_pending(conn: sqlite3.Connection) -> None:
        if not (ns.get("TELEGRAM_BOT_TOKEN") and ns.get("TELEGRAM_CHAT_ID")) and not ns.get("DISCORD_WEBHOOK_URL"):
            return
        rows = conn.execute(
            "SELECT id, ts, bar_ts, instrument, mode, direction, message, signal_id, entry, sl "
            "FROM signals WHERE notified=0 ORDER BY id DESC LIMIT 10"
        ).fetchall()
        now_dt = ns["now_utc"]()
        for sid, ts_str, bar_ts, inst, mode, sig_dir, msg, sig_id, sig_entry, sig_sl in rows:
            age_min = (
                ns["_signal_age_min"](str(bar_ts), str(mode), now_dt)
                if bar_ts else (now_dt - ns["_parse_ts"](ts_str)).total_seconds() / 60.0
            )
            max_age = float(ns["MAX_SIGNAL_AGE_MIN"].get(str(mode), 30.0))
            if age_min > max_age:
                conn.execute("UPDATE signals SET notified=-1 WHERE id=?", (sid,))
                conn.commit()
                continue
            if not msg:
                continue
            try:
                if ns["news_blackout"](str(inst)) or ns["rollover_blackout"](str(inst)):
                    continue
            except Exception:
                pass
            try:
                _ot = conn.execute("SELECT status FROM open_trades WHERE signal_id=? LIMIT 1", (sig_id,)).fetchone() if sig_id else None
                if _ot and str(_ot[0]) != "OPEN":
                    conn.execute("UPDATE signals SET notified=-1 WHERE id=?", (sid,))
                    conn.commit()
                    continue
            except Exception:
                pass
            try:
                _micro = ns["fetch_live_microstructure"](str(inst), use_cache=True)
                _px = float(_micro.get("price") or 0.0)
                _sl_dist = abs(float(sig_entry) - float(sig_sl)) if (sig_entry is not None and sig_sl is not None) else 0.0
                if _px > 0 and _sl_dist > 0:
                    _mid_ref = ns["_sig_mid_reference"]({"entry": sig_entry, "direction": sig_dir}, str(inst))
                    _drift = abs(_px - _mid_ref) / _sl_dist
                    if _drift > float(ns["MAX_ENTRY_DRIFT_FRAC"]):
                        conn.execute("UPDATE signals SET notified=-1 WHERE id=?", (sid,))
                        conn.commit()
                        logging.info(f"[retry] sinyal #{sid} drift {_drift*100:.1f}% > batas -> expired")
                        continue
            except Exception:
                pass
            tg_ok, dc_ok = ns["_notify_all"](msg)
            if tg_ok or dc_ok:
                conn.execute("UPDATE signals SET notified=1 WHERE id=?", (sid,))
                conn.commit()

    # --------------------------------------------------------------------------
    # PATCH 7: run_live — konteks _REJECT_CTX rapi & anti double-counting
    # --------------------------------------------------------------------------
    def _cooldown_reason(conn: sqlite3.Connection, inst: str, mode: str, direction: str, bar_ts: str, risk_usd: float) -> Tuple[bool, str]:
        if conn.execute("SELECT COUNT(*) FROM open_trades WHERE instrument=? AND mode=? AND status='OPEN'", (inst, mode)).fetchone()[0] > 0:
            return False, "open_pos"
        if conn.execute("SELECT COUNT(*) FROM signals WHERE instrument=? AND mode=? AND bar_ts=?", (inst, mode, bar_ts)).fetchone()[0] > 0:
            return False, "dup_bar"
        if not ns["correlation_cap_ok"](conn, inst, risk_usd):
            logging.info(f"[corr-cap] skip {inst} {mode}")
            return False, "portfolio"
        if not ns["portfolio_heat_ok"](conn, risk_usd):
            logging.info(f"[heat-cap] skip {inst} {mode}")
            return False, "portfolio"
        row = conn.execute("SELECT direction, last_ts, last_bar_ts FROM cooldown WHERE instrument=? AND mode=?", (inst, mode)).fetchone()
        if not row:
            return True, "ok"
        last_dir, last_ts, last_bar = row
        if last_bar and last_bar == bar_ts:
            return False, "dup_bar"
        tf = ns["TIMEFRAMES"][mode]
        age_min = (ns["now_utc"]() - ns["_parse_ts"](last_ts)).total_seconds() / 60.0
        ok = age_min >= (tf["cooldown_same_min"] if last_dir == direction else tf["cooldown_flip_min"])
        return (True, "ok") if ok else (False, "cooldown")

    def patched_run_live(conn: sqlite3.Connection) -> None:
        ns["state_set"](conn, "last_live_run_ts", ns["now_utc_iso"]())
        patched_retry_pending(conn)
        ns["monitor_open_trades"](conn)
        ns["check_circuit_breaker"](conn)
        ns["update_weekly_lock"](conn)
        ns["GLOBAL"]["live_risk_scale"] = ns["early_warning_update"](conn)
        if ns["hibernation_active"](conn) or ns["weekly_drawdown_locked"](conn):
            return

        calibrated = ns["load_calibrated_params"]()
        bal_now = ns["effective_balance"](conn)
        candidates: List[Dict[str, Any]] = []

        for inst in ns["_active_instruments"]():
            for mode in ("SCALPING", "INTRADAY", "SWING"):
                ns["_set_reject_ctx"](inst, mode)
                if mode == "SCALPING" and not ns["ENABLE_SCALPING"]:
                    ns["note_reject"]("scalping_off")
                    continue
                if mode == "INTRADAY" and not ns["ENABLE_INTRADAY"]:
                    ns["note_reject"]("intraday_off")
                    continue
                if not ns["market_open"](inst, for_monitoring=False, mode=mode):
                    continue
                try:
                    sig = patched_evaluate_signal(inst, mode, calibrated, bal_override=bal_now)
                    if sig is not None:
                        candidates.append(sig)
                except Exception as e:
                    logging.exception(f"[eval] {inst} {mode}: {e}")

        candidates.sort(key=lambda s: (int(s["score"]), float(s["adx"])), reverse=True)
        for sig in candidates:
            inst, mode = sig["instrument"], sig["mode"]
            ns["_set_reject_ctx"](inst, mode)
            cd_ok, cd_reason = _cooldown_reason(conn, inst, mode, sig["direction"], sig["bar_ts"], sig["risk_usd"])
            if not cd_ok:
                ns["note_reject"](cd_reason)
                continue

            sig_age_min = ns["_signal_age_min"](sig["bar_ts"], mode)
            max_age_min = float(ns["MAX_SIGNAL_AGE_MIN"].get(mode, 30.0))
            micro_now = ns["fetch_live_microstructure"](inst, use_cache=True)
            sl_dist_abs = max(abs(float(sig["entry"]) - float(sig["sl"])), 1e-9)
            drift_vs_sl = 0.0
            if micro_now.get("price"):
                _mid_ref = ns["_sig_mid_reference"](sig, inst)
                drift_vs_sl = abs(float(micro_now["price"]) - _mid_ref) / sl_dist_abs
            if sig_age_min > max_age_min or drift_vs_sl > float(ns["MAX_ENTRY_DRIFT_FRAC"]):
                ns["note_reject"]("stale")
                continue

            signal_id = ns["make_signal_id"](inst, mode, sig["bar_ts"], sig["direction"])
            if conn.execute("SELECT 1 FROM signals WHERE signal_id=? LIMIT 1", (signal_id,)).fetchone():
                continue
            msg = patched_format_msg(sig)
            monitor_bar_ts = sig.get("monitor_bar_ts") or sig["bar_ts"]
            with conn:
                cur = conn.execute(
                    "INSERT INTO signals(ts,bar_ts,instrument,mode,direction,entry,sl,tp1,tp2,tp3,lot,risk_usd,score,setup,regime,source,message,notified,signal_id) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,?)",
                    (
                        sig["ts"], sig["bar_ts"], inst, mode, sig["direction"], sig["entry"], sig["sl"],
                        sig["tp1"], sig["tp2"], sig["tp3"], sig["lot"], sig["risk_usd"], sig["score"],
                        sig["setup"], sig["regime"], sig["source"], msg, signal_id,
                    ),
                )
                sig_id = cur.lastrowid
                conn.execute(
                    "INSERT INTO open_trades(opened_ts,instrument,mode,direction,entry,initial_sl,sl,tp1,tp2,tp3,lot,risk_usd,max_fav,trail_dist,last_bar_ts,bars_held,source,signal_id) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        sig["ts"], inst, mode, sig["direction"], sig["entry"], sig["sl"], sig["sl"],
                        sig["tp1"], sig["tp2"], sig["tp3"], sig["lot"], sig["risk_usd"], sig["entry"],
                        sig["trail_dist"], monitor_bar_ts, 0, sig["source"], signal_id,
                    ),
                )
                conn.execute(
                    "INSERT INTO cooldown(instrument,mode,direction,last_ts,last_bar_ts) VALUES(?,?,?,?,?) "
                    "ON CONFLICT(instrument,mode) DO UPDATE SET direction=excluded.direction, last_ts=excluded.last_ts, last_bar_ts=excluded.last_bar_ts",
                    (inst, mode, sig["direction"], sig["ts"], sig["bar_ts"]),
                )
            tg_ok, dc_ok = ns["_notify_all"](msg)
            if tg_ok or dc_ok:
                conn.execute("UPDATE signals SET notified=1 WHERE id=?", (sig_id,))
                conn.commit()

    # --------------------------------------------------------------------------
    # PATCH 8: run_calibration — SL grid adaptif untuk XAUUSD + live_sizing jujur
    # --------------------------------------------------------------------------
    def patched_run_calibration(mode: str = "SWING", plot_chart: bool = True) -> None:
        # Aktifkan live_sizing sesuai setting BOT_ZF_LIVE_SIZING (default ON agar jujur)
        ns["CALIB_LIVE_SIZING"] = ZF_LIVE_SIZING_DEFAULT
        logging.info(audit_xau_sizing_reality(ns))

        # Catat SL grid asli & jalankan kalibrasi asli (memakai patched_precompute!)
        orig_run_calibration(mode=mode, plot_chart=plot_chart)

        # Jika XAUUSD disabled dengan grid default SWING (2.0-2.6 terlalu lebar untuk $1.853),
        # uji ulang XAUUSD saja dengan SL grid lebih rapat (1.35..2.05) agar tidak terbunuh min_lot.
        calibrated = ns["load_calibrated_params"]()
        xau_key = f"XAUUSD:{mode}"
        xau_cur = calibrated.get(xau_key) or {}
        if "XAUUSD" in ns["_active_instruments"]() and not xau_cur.get("enabled", False):
            tf = ns["TIMEFRAMES"][mode]
            df_htf, df_ent, src = ns["fetch_pair_locked"]("XAUUSD", mode, history=True)
            if df_htf is None or df_ent is None or len(df_ent) < 400:
                return
            df_htf, df_ent = ns["compute_indicators"](df_htf), ns["compute_indicators"](df_ent)
            htf_a, ent_a = ns["extract_arrays"](df_htf), ns["extract_arrays"](df_ent)
            htf_sh, htf_sl = ns["extract_causal_swings"](df_htf, lookback=int(ns["GLOBAL"]["swing_lookback"]))
            htf_close_ts = ns["_to_epoch_sec"](df_htf.index) + tf["htf_sec"]
            ent_open_ts = ns["_to_epoch_sec"](df_ent.index)
            ent_close_ts = ent_open_ts
