"""R-20 lib: mesin XAUUSD-ZF (V16.4-XAU) — kandidat mesin sinyal alternatif.

SUMBER: modul eksternal "XAUUSD-ZF ENGINE V16.4-XAU" (diajukan pemilik 2026-12-15)
bagian inti (matematika + evaluator + makro kausal), dipindahkan VERBATIM ke sini
TANPA bagian monkeypatch install_into_bot (ditolak — lihat RN-021). Mesin
dipasangkan dgn namespace bot via set_bot_namespace() HANYA di proses riset.

Status: RISET. Tidak diimpor oleh bot.py produksi. Produksi butuh bukti
R-20 (WF OOS > baseline) + keputusan pemilik.
"""

from __future__ import annotations

import bisect
import math
import os
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

ZF_ENGINE_VERSION = "V16.4-XAU"

ZF_LIVE_SIZING_DEFAULT = os.getenv("BOT_ZF_LIVE_SIZING", "1").strip().lower() in ("1", "true", "yes")
ZF_MACRO_PARITY = os.getenv("BOT_ZF_MACRO_PARITY", "1").strip().lower() in ("1", "true", "yes")
ZF_ALLOW_SNAPBACK = os.getenv("BOT_ZF_ALLOW_SNAPBACK", "1").strip().lower() in ("1", "true", "yes")

# Referensi namespace bot utama (riset saja — TIDAK mengubah bot).
_BOT: Optional[Dict[str, Any]] = None


def set_bot_namespace(ns: Dict[str, Any]) -> None:
    """Pasangkan fungsi-fungsi bot yang dibutuhkan evaluator (riset saja)."""
    global _BOT
    _BOT = ns


# ==============================================================================
# 1. FUNGSI MATEMATIKA MURNI XAUUSD-ZF (KAUSAL)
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
    """Hitung seluruh array metrik XAUUSD-ZF secara kausal.

    Output keys: p_pure, d_res, zf_xau, ou_snap, s_ratio, vel_atr, acc_atr, vol_stress.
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

    # 3. VolStress kausal (shift-1 rolling mean agar nol lookahead)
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
# 2. PENYELARAS DATA MAKRO KAUSAL (DFII10 T-1 & DXY 1H)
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
        # Tanggal terakhir yang STRICTLY < tanggal bar (T-1 kausal)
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
# 3. EVALUATOR BAR TUNGGAL XAUUSD-ZF (identik di backtest & live)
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

    base_sp = float(GLOBAL["spread_pts"].get("XAUUSD", 0.35))
    sp = float(live_spread_pts) if (live_spread_pts is not None and live_spread_pts > 0) else base_sp
    if base_sp > 0 and sp > float(GLOBAL["max_spread_mult"]) * base_sp:
        return None, f"spread_spike ({sp:.2f}>{GLOBAL['max_spread_mult']*base_sp:.2f})"
    rt_cost = sp + 2.0 * float(GLOBAL["slippage_pts"].get("XAUUSD", 0.15))
    if rt_cost > 0 and atr < float(GLOBAL["min_atr_cost_mult"]) * rt_cost:
        return None, f"low_atr_vs_cost ({atr:.2f}<{GLOBAL['min_atr_cost_mult']*rt_cost:.2f})"

    d_res = float(zf_a["d_res"][ent_idx])
    zf_val = float(zf_a["zf_xau"][ent_idx])
    ou_snap = float(zf_a["ou_snap"][ent_idx])
    vel_atr = float(zf_a["vel_atr"][ent_idx])
    acc_atr = float(zf_a["acc_atr"][ent_idx])
    p_pure = float(zf_a["p_pure"][ent_idx])
    zf_reg = zf_regime_label(zf_val)

    # Circuit Breaker ZF: Liquidity Void / Topological Fracture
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
    rsi = float(ent_a["rsi14"][ent_idx])
    mad_z = float(ent_a["mad_zscore20"][ent_idx]) if math.isfinite(ent_a["mad_zscore20"][ent_idx]) else 0.0
    vwap_ok = math.isfinite(ent_a["vwap"][ent_idx])
    vwap_z = float(ent_a["vwap_z"][ent_idx]) if vwap_ok else 0.0
    sq_ratio = float(ent_a["squeeze_ratio"][ent_idx])
    pdi = float(htf_a["plus_di"][htf_idx])
    mdi = float(htf_a["minus_di"][htf_idx])
    ent_atr_rk = float(ent_a["atr_pct_rank"][ent_idx])
    dist_e20_atr = abs(ec - ee20) / max(atr, 1e-9)
    vol_ratio = float(ent_a["vol_ratio"][ent_idx])
    has_vol = float(ent_a["Volume"][ent_idx]) > 1.5

    # Donchian breakout (tanpa fakeout_hurst; kualitas candle + ZF laminar/tension)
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

    # Pullback: tanpa syarat slope wajib; cukup reclaim EMA20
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

    # Jalur 2 ZF-Core: Extreme Snap-Back Reversion (d2P/dt2 + OU kausal)
    prev_vel_atr = float(zf_a["vel_atr"][ent_idx - 1])
    inflect_buy = (acc_atr > 0.02) and (vel_atr > prev_vel_atr) and (ou_snap > 0.25)
    inflect_sell = (acc_atr < -0.02) and (vel_atr < prev_vel_atr) and (ou_snap < -0.25)

    bull_snap = (
        ZF_ALLOW_SNAPBACK
        and (0.45 <= zf_val <= 0.88)
        and (d_res <= -1.75)
        and inflect_buy
        and (adx < 30.0 or hc >= he200)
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
        sb += 38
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

    # Counter-HTF check hanya utk setup trend/breakout (ZF_SNAPBACK memang kontra-ekstrem)
    if setup_name != "ZF_SNAPBACK":
        if (direction == "BUY" and (hc <= he200 or hc <= he50)) or (direction == "SELL" and (hc >= he200 or hc >= he50)):
            return None, f"{diag} (counter-HTF EMA50/200)"
        if direction == "BUY" and (rsi > GLOBAL["rsi_max_buy"] or mad_z > GLOBAL["mad_z_max_abs"] or vwap_z > GLOBAL["vwap_z_max_abs"]):
            return None, f"{diag} (overextended BUY)"
        if direction == "SELL" and (rsi < GLOBAL["rsi_min_sell"] or mad_z < -GLOBAL["mad_z_max_abs"] or vwap_z < -GLOBAL["vwap_z_max_abs"]):
            return None, f"{diag} (overextended SELL)"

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

    # Gerbang Makro Paritas (identik di backtest & live)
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
