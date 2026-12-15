"""
================================================================================
ZF_XAU_NAS_ENGINE.PY — V16.5-FINAL (Drop-in 1 File untuk bot.py v4.9.15)
Fokus eksklusif : XAUUSD & NAS100 (menghapus BTCUSD & ETHUSD secara aman)

Cara pakai di bot.py v4.9.15 (cukup 2 baris di main() tepat setelah setup_logging()):
    import zf_xau_nas_engine
    zf_xau_nas_engine.install_into_bot(globals())
================================================================================
"""
from __future__ import annotations

import os
import json
import math
import logging
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

ENGINE_VERSION = "ZF-XAU-NAS-V16.5"

# Env knobs (aman dengan default produksi yang terkalibrasi)
ZF_ENGINE_ENABLED  = os.getenv("BOT_ZF_ENGINE", "1") == "1"
ZF_ALLOW_SNAPBACK  = os.getenv("BOT_ZF_ALLOW_SNAPBACK", "1") == "1"
ZF_LIVE_SIZING     = os.getenv("BOT_ZF_LIVE_SIZING", "1") == "1"

# Bobot Gaussian kausal 5-bar ternormalisasi (sigma=1.2) — nol alokasi ulang per bar
_ZF_GAUSS_RAW = tuple(math.exp(-0.5 * (d / 1.2) ** 2) for d in (4, 3, 2, 1, 0))
_ZF_GAUSS_W   = tuple(w / sum(_ZF_GAUSS_RAW) for w in _ZF_GAUSS_RAW)


def _zf_gaussian_smooth_causal(arr: Any, idx: int) -> float:
    """Smoothing kausal 5-bar terakhir [idx-4..idx] untuk meredam noise d2P/dt2."""
    if idx < 4:
        return float(arr[idx])
    acc = 0.0
    for j in range(5):
        v = float(arr[idx - 4 + j])
        if not math.isfinite(v):
            return float(arr[idx])
        acc += _ZF_GAUSS_W[j] * v
    return acc


def compute_zf_features(
    ent_a: Dict[str, Any],
    htf_a: Dict[str, Any],
    ent_idx: int,
    htf_idx: int,
    instrument: str,
) -> Dict[str, Any]:
    """
    Zuhri Formalism V16.4 (XAUUSD) & V16.5 Momentum-Drift (NAS100) — 100% kausal:
      - d_res_ent : Topological Drift bertanda (P - EMA20_ent) / ATR_ent
      - d_res_htf : Topological Drift HTF bertanda (P_htf - EMA50_htf) / ATR_htf
      - vel       : Kecepatan harga terhalus (dP_tilde / dt) / ATR
      - accel     : Akselerasi harga terhalus (d2P_tilde / dt2) / ATR
      - decay     : Peluruhan eksponensial stabil berbasis Efficiency Ratio [0.15..1.0]
      - snap_dir  : +1 (OU SnapBack BUY), -1 (OU SnapBack SELL), 0 (none)
    """
    ec = float(ent_a["Close"][ent_idx])
    ee20 = float(ent_a["ema20"][ent_idx])
    ee50 = float(ent_a["ema50"][ent_idx])
    atr = max(float(ent_a["atr14"][ent_idx]), 1e-9)
    rsi = float(ent_a["rsi14"][ent_idx])
    mad_z = float(ent_a["mad_zscore20"][ent_idx]) if math.isfinite(ent_a["mad_zscore20"][ent_idx]) else 0.0

    hc = float(htf_a["Close"][htf_idx])
    he20 = float(htf_a["ema20"][htf_idx])
    he50 = float(htf_a["ema50"][htf_idx])
    he200 = float(htf_a["ema200"][htf_idx])
    hatr = max(float(htf_a["atr14"][htf_idx]), 1e-9)
    adx = float(htf_a["adx14"][htf_idx]) if math.isfinite(htf_a["adx14"][htf_idx]) else 20.0
    er = float(htf_a["er20"][htf_idx]) if math.isfinite(htf_a["er20"][htf_idx]) else 0.2

    d_res_ent = (ec - ee20) / atr
    d_res_htf = (hc - he50) / hatr

    closes = ent_a["Close"]
    if ent_idx >= 7:
        p0 = _zf_gaussian_smooth_causal(closes, ent_idx)
        p1 = _zf_gaussian_smooth_causal(closes, ent_idx - 1)
        p2 = _zf_gaussian_smooth_causal(closes, ent_idx - 2)
        vel = (p0 - p1) / atr
        accel = (p0 - 2.0 * p1 + p2) / atr
    else:
        vel = 0.0
        accel = 0.0

    decay = max(0.15, min(1.0, 0.35 + 0.65 * er))
    bull_pts = 0
    bear_pts = 0

    if instrument == "XAUUSD":
        if he20 > he50 and hc > he200:
            if -1.10 <= d_res_ent <= 0.75 and vel > 0 and accel >= -0.25:
                bull_pts += 10
            elif d_res_ent > 1.85:
                bull_pts -= 8
            if -0.40 <= d_res_htf <= 1.80:
                bull_pts += 4
        if he20 < he50 and hc < he200:
            if -0.75 <= d_res_ent <= 1.10 and vel < 0 and accel <= 0.25:
                bear_pts += 10
            elif d_res_ent < -1.85:
                bear_pts -= 8
            if -1.80 <= d_res_htf <= 0.40:
                bear_pts += 4
    else:
        # NAS100: responsif terhadap kontinuitas momentum & akselerasi EMA
        if he20 > he50 and hc > he200:
            if -0.80 <= d_res_ent <= 1.15 and vel > 0.05:
                bull_pts += 10
            if accel > 0 and ee20 > ee50:
                bull_pts += 4
            elif d_res_ent > 2.05:
                bull_pts -= 6
        if he20 < he50 and hc < he200:
            if -1.15 <= d_res_ent <= 0.80 and vel < -0.05:
                bear_pts += 10
            if accel < 0 and ee20 < ee50:
                bear_pts += 4
            elif d_res_ent < -2.05:
                bear_pts -= 6

    snap_dir = 0
    if ZF_ALLOW_SNAPBACK and ent_idx >= 3 and adx < 34.0:
        eo = float(ent_a["Open"][ent_idx])
        eh = float(ent_a["High"][ent_idx])
        el = float(ent_a["Low"][ent_idx])
        c_rng = max(eh - el, 1e-9)
        cpos = (ec - el) / c_rng
        # Toleransi vel -0.45/+0.45 memperhitungkan phase-lag filter Gaussian 5-bar pada reversal tajam pertama
        if (
            hc >= he200 * 0.996 and d_res_ent <= -1.45 and mad_z <= -1.85
            and rsi <= 34.0 and vel > -0.45 and accel > 0.08 and ec > eo and cpos >= 0.62
        ):
            snap_dir = 1
        elif (
            hc <= he200 * 1.004 and d_res_ent >= 1.45 and mad_z >= 1.85
            and rsi >= 66.0 and vel < 0.45 and accel < -0.08 and ec < eo and cpos <= 0.38
        ):
            snap_dir = -1

    return {
        "d_res_ent": round(d_res_ent, 3),
        "d_res_htf": round(d_res_htf, 3),
        "vel": round(vel, 3),
        "accel": round(accel, 3),
        "decay": round(decay, 3),
        "zf_bull_pts": int(round(bull_pts * decay)),
        "zf_bear_pts": int(round(bear_pts * decay)),
        "snap_dir": snap_dir,
    }


def install_into_bot(ns: Dict[str, Any]) -> None:
    """
    Suntikkan modul XAUUSD+NAS100 & Zuhri Formalism ke namespace bot.py v4.9.15.
    Aman dipanggil berulang (idempotent) dan mempertahankan seluruh bugfix v4.9.15.
    """
    if ns.get("_ZF_XAU_NAS_INSTALLED"):
        return

    # 1. Hapus BTCUSD & ETHUSD dari INSTRUMENTS dan GLOBAL costs
    instruments = ns.get("INSTRUMENTS", {})
    for dead_inst in ("BTCUSD", "ETHUSD"):
        instruments.pop(dead_inst, None)

    glob = ns.get("GLOBAL", {})
    for cost_key in ("spread_pts", "slippage_pts", "taker_fee_bps"):
        d = glob.get(cost_key)
        if isinstance(d, dict):
            d.pop("BTCUSD", None)
            d.pop("ETHUSD", None)

    if ZF_LIVE_SIZING:
        ns["CALIB_LIVE_SIZING"] = True
    ns["BOT_VERSION"] = f"{ns.get('BOT_VERSION', 'v4.9.15')}+{ENGINE_VERSION}"

    # 2. Guard load_calibrated_params agar key BTCUSD/ETHUSD lama tidak memicu KeyError di shadow/eval
    _orig_load_cal = ns["load_calibrated_params"]

    def _safe_load_calibrated_params() -> Dict[str, Any]:
        raw = _orig_load_cal()
        if not isinstance(raw, dict):
            return {}
        active_set = set(ns["INSTRUMENTS"].keys())
        return {
            k: v for k, v in raw.items()
            if not (isinstance(k, str) and ":" in k and k.split(":", 1)[0] not in active_set)
        }

    ns["load_calibrated_params"] = _safe_load_calibrated_params

    # 3. Guard monitor_open_trades agar posisi OPEN BTCUSD/ETHUSD lama di DB diarsipkan aman
    _orig_monitor = ns["monitor_open_trades"]

    def _safe_monitor_open_trades(conn: Any) -> None:
        active_set = set(ns["INSTRUMENTS"].keys())
        try:
            legacy_rows = conn.execute(
                "SELECT id, instrument, mode FROM open_trades WHERE status='OPEN'"
            ).fetchall()
            for tid, inst, mode in legacy_rows:
                if inst not in active_set:
                    logging.warning(
                        f"[monitor-legacy] #{tid} {inst} {mode} diarsipkan (instrumen sudah dihapus)"
                    )
                    conn.execute(
                        "UPDATE open_trades SET status='ARCHIVED_REMOVED', closed_ts=? WHERE id=?",
                        (ns["now_utc_iso"](), tid),
                    )
                    conn.commit()
        except Exception as exc:
            logging.warning(f"[monitor-legacy] cek DB lama: {exc}")
        _orig_monitor(conn)

    ns["monitor_open_trades"] = _safe_monitor_open_trades

    # 4. Fix _fetch_from_src untuk NAS100:INTRADAY (30m 59d + HTF 4h dari 1h 720d)
    _orig_fetch_from_src = ns["_fetch_from_src"]

    def _zf_fetch_from_src(
        src: Dict[str, Any],
        instrument: str,
        mode: str,
        history: bool,
        min_bars_override: Optional[int] = None,
    ) -> Tuple[Optional[Any], Optional[Any]]:
        # v4.9.17: XAUUSD:INTRADAY history — jangan jatuh ke _hist_min_ent=12000
        # milik bot.py (TwelveData mentok ~9999; PAXG pasca-filter CME ~8100 dari
        # 12000 raw; keduanya < 12000 -> selalu 'insufficient history').
        if instrument == "XAUUSD" and mode == "INTRADAY" and history and src.get("type") in ("twelvedata", "paxg"):
            tf = ns["TIMEFRAMES"]["INTRADAY"]
            min_ent = min_bars_override if min_bars_override else 5500
            min_htf = max(4, min_bars_override // 4) if min_bars_override else tf["min_bars_htf"]
            if src["type"] == "twelvedata":
                df_ent = ns["fetch_twelvedata"](src["symbol"], "30m", 10000, min_ent)
            else:
                tgt = max(min_ent, 11000)
                df_ent = ns["fetch_paxg"](src["symbol"], tgt, max_batches=12, interval="30m")
            df_ent = ns["_finalize_xau_entry_df"](df_ent, src, tf, min_ent, instrument, history, False)
            if df_ent is None:
                return None, None
            df_htf = ns["resample_ohlcv"](df_ent, tf["htf_sec"])
            df_htf = ns["sanitize_and_drop_unclosed"](df_htf, tf["htf"], tf["htf_sec"], min_htf, instrument, False)
            if df_htf is not None and df_ent is not None:
                mul, off = src.get("multiplier", 1.0), src.get("offset", 0.0)
                if mul != 1.0 or off != 0.0:
                    for df_x in (df_htf, df_ent):
                        for col in ("Open", "High", "Low", "Close"):
                            df_x[col] = df_x[col] * mul + off
                return df_htf, df_ent
            return None, None

        if instrument == "NAS100" and mode == "INTRADAY" and history and src.get("type") in ("yfinance", "twelvedata"):
            tf = ns["TIMEFRAMES"]["INTRADAY"]
            min_ent = min_bars_override if min_bars_override else 650
            min_htf = max(4, min_bars_override // 4) if min_bars_override else tf["min_bars_htf"]
            if src["type"] == "yfinance":
                df_ent = ns["fetch_yf"](src["symbol"], "30m", "59d", min_ent)
                df_1h = ns["fetch_yf"](src["symbol"], "1h", "720d", min_htf * 2)
                df_htf = ns["resample_ohlcv"](df_1h, tf["htf_sec"]) if df_1h is not None else None
            else:
                df_ent = ns["fetch_twelvedata"](src["symbol"], "30m", 5000, min_ent)
                df_1h = ns["fetch_twelvedata"](src["symbol"], "1h", 5000, min_htf * 2)
                df_htf = ns["resample_ohlcv"](df_1h, tf["htf_sec"]) if df_1h is not None else None

            df_ent = ns["sanitize_and_drop_unclosed"](df_ent, tf["entry"], tf["entry_sec"], min_ent, instrument, False)
            df_htf = ns["sanitize_and_drop_unclosed"](df_htf, tf["htf"], tf["htf_sec"], min_htf, instrument, False)
            if df_htf is not None and df_ent is not None:
                mul, off = src.get("multiplier", 1.0), src.get("offset", 0.0)
                if mul != 1.0 or off != 0.0:
                    for df_x in (df_htf, df_ent):
                        for col in ("Open", "High", "Low", "Close"):
                            df_x[col] = df_x[col] * mul + off
                return df_htf, df_ent
            return None, None

        return _orig_fetch_from_src(src, instrument, mode, history, min_bars_override=min_bars_override)

    ns["_fetch_from_src"] = _zf_fetch_from_src

    # 5. Bungkus evaluate_bar_pair_arrays dgn ZF Dual-Engine (100% paritas WF & Live)
    _orig_eval_bar = ns["evaluate_bar_pair_arrays"]

    def _zf_evaluate_bar_pair_arrays(
        htf_a: Dict[str, Any], htf_sh: Any, htf_sl: Any, htf_idx: int,
        ent_a: Dict[str, Any], ent_idx: int, threshold: int,
        instrument: Optional[str] = None,
        live_spread_pts: Optional[float] = None,
        compute_diag: bool = True,
    ) -> Tuple[Optional[Tuple[str, int, str, str, Dict[str, float]]], str]:
        inst = instrument or "XAUUSD"
        res, diag = _orig_eval_bar(
            htf_a, htf_sh, htf_sl, htf_idx, ent_a, ent_idx,
            max(58, threshold - 6),
            instrument=instrument, live_spread_pts=live_spread_pts, compute_diag=compute_diag,
        )

        if not ZF_ENGINE_ENABLED or htf_idx < 80 or ent_idx < 60:
            if res is not None and res[1] >= threshold:
                return res, diag
            return None, diag

        atr = float(ent_a["atr14"][ent_idx])
        if not (math.isfinite(atr) and atr > 0):
            return None, diag

        zf = compute_zf_features(ent_a, htf_a, ent_idx, htf_idx, inst)
        if res is not None:
            direction, base_score, regime, setup_name, ctx = res
            adj = zf["zf_bull_pts"] if direction == "BUY" else zf["zf_bear_pts"]
            final_score = max(0, min(100, int(base_score) + adj))
            if final_score >= threshold:
                ctx_out = dict(ctx)
                ctx_out["zf_d_res"] = zf["d_res_ent"]
                ctx_out["zf_vel"] = zf["vel"]
                return (direction, final_score, regime, setup_name, ctx_out), f"{diag} [ZF {adj:+d} -> {final_score}]"
            return None, f"{diag} [ZF {adj:+d} -> {final_score}<{threshold}]"

        # Jalur OU SnapBack (hanya saat bukan chop / spread spike / climax / low atr)
        _hard_blocks = (
            "warmup", "spike_guard", "awaiting_swing", "invalid_atr",
            "spread_spike", "low_atr", "CHOPPY", "adx_collapsing",
            "htf_tight_chop", "climax_candle",
        )
        if ZF_ALLOW_SNAPBACK and zf["snap_dir"] != 0 and not any(b in diag for b in _hard_blocks):
            ec = float(ent_a["Close"][ent_idx])
            snap_dir = "BUY" if zf["snap_dir"] == 1 else "SELL"
            # Guard ruang terhadap swing HTF terdekat agar SnapBack tidak menabrak tembok
            if snap_dir == "BUY" and math.isfinite(htf_sh[htf_idx]) and htf_sh[htf_idx] > ec:
                if (float(htf_sh[htf_idx]) - ec) / atr < 0.90:
                    return None, f"{diag} [ZF_SNAPBACK blocked_by_htf_sh]"
            if snap_dir == "SELL" and math.isfinite(htf_sl[htf_idx]) and htf_sl[htf_idx] < ec:
                if (ec - float(htf_sl[htf_idx])) / atr < 0.90:
                    return None, f"{diag} [ZF_SNAPBACK blocked_by_htf_sl]"

            rsi = float(ent_a["rsi14"][ent_idx])
            adx = float(htf_a["adx14"][htf_idx]) if math.isfinite(htf_a["adx14"][htf_idx]) else 20.0
            er = float(htf_a["er20"][htf_idx]) if math.isfinite(htf_a["er20"][htf_idx]) else 0.2
            mad_z = float(ent_a["mad_zscore20"][ent_idx]) if math.isfinite(ent_a["mad_zscore20"][ent_idx]) else 0.0
            vwap_z = float(ent_a["vwap_z"][ent_idx]) if math.isfinite(ent_a["vwap_z"][ent_idx]) else 0.0
            snap_score = min(92, max(threshold, 72) + int(round(4.0 * zf["decay"])))
            ctx_snap = {
                "atr": atr, "rsi": rsi, "mad_z": mad_z, "vwap_z": vwap_z,
                "adx": adx, "er": er, "entry": ec,
                "zf_d_res": zf["d_res_ent"], "zf_vel": zf["vel"],
            }
            return (
                snap_dir, snap_score, "RANGE", "ZF_SNAPBACK", ctx_snap
            ), f"{diag} [ZF_SNAPBACK d_res={zf['d_res_ent']:+.2f} accel={zf['accel']:+.2f}]"

        return None, diag

    ns["evaluate_bar_pair_arrays"] = _zf_evaluate_bar_pair_arrays

    # 6. Ekspansi run_calibration per instrumen utk saldo $1,853.10 + pruning JSON lama
    def _zf_run_calibration(mode: str = "SWING", plot_chart: bool = True) -> None:
        calibrated = _safe_load_calibrated_params()
        curves: Dict[str, List[float]] = {}
        summary_lines: List[str] = []
        tf = ns["TIMEFRAMES"][mode]

        sl_grid_by_inst = {
            "XAUUSD": (1.25, 1.50, 1.75, 2.0) if mode == "SCALPING" else (
                (1.30, 1.55, 1.80, 2.0) if mode == "INTRADAY" else (1.35, 1.55, 1.80, 2.0, 2.3)
            ),
            "NAS100": (1.60, 1.85, 2.10) if mode == "SCALPING" else (
                (1.60, 1.90, 2.20) if mode == "INTRADAY" else (1.80, 2.05, 2.30, 2.60)
            ),
        }
        tp_grid = (2.6, 3.2, 3.8, 4.8) if mode == "SCALPING" else (3.0, 3.8, 4.8, 6.0)
        if str(ns["EXIT_STYLE"]) != "manual":
            tp_grid = (3.0, 3.8) if mode == "SCALPING" else (3.8, 4.8)
        sw_lb = int(glob["swing_lookback"])
        live_sz = bool(ns.get("CALIB_LIVE_SIZING", False))

        for inst in ns["_active_instruments"]():
            df_htf, df_ent, src = ns["fetch_pair_locked"](inst, mode, history=True)
            if df_htf is None or df_ent is None or len(df_ent) < 400:
                logging.info(f"[cal-skip] {inst} {mode} insufficient history")
                continue
            logging.info(f"[cal-scan] {inst} {mode} src={src} htf={len(df_htf)} ent={len(df_ent)} (engine={ENGINE_VERSION})")
            df_htf, df_ent = ns["compute_indicators"](df_htf), ns["compute_indicators"](df_ent)
            htf_a, ent_a = ns["extract_arrays"](df_htf), ns["extract_arrays"](df_ent)
            htf_sh, htf_sl = ns["extract_causal_swings"](df_htf, lookback=sw_lb)

            htf_close_ts = ns["_to_epoch_sec"](df_htf.index) + tf["htf_sec"]
            ent_open_ts = ns["_to_epoch_sec"](df_ent.index)
            ent_close_ts = ent_open_ts + tf["entry_sec"]
            ent_dts = [ts.to_pydatetime() for ts in df_ent.index]
            n_ent = len(df_ent)
            usable = n_ent - 80

            if n_ent >= 7000:
                folds = [
                    (80 + int(usable * 0.500), 80 + int(usable * 0.625)),
                    (80 + int(usable * 0.625), 80 + int(usable * 0.750)),
                    (80 + int(usable * 0.750), 80 + int(usable * 0.875)),
                    (80 + int(usable * 0.875), n_ent),
                ]
                min_passes_req = 2
            elif n_ent >= 3000:
                folds = [
                    (80 + int(usable * 0.450), 80 + int(usable * 0.633)),
                    (80 + int(usable * 0.633), 80 + int(usable * 0.816)),
                    (80 + int(usable * 0.816), n_ent),
                ]
                min_passes_req = 2
            else:
                folds = [
                    (80 + int(usable * 0.500), 80 + int(usable * 0.750)),
                    (80 + int(usable * 0.750), n_ent),
                ]
                min_passes_req = 1

            sig_caches = {
                th: ns["precompute_signals_for_threshold"](
                    htf_a, htf_sh, htf_sl, htf_close_ts, ent_a, ent_close_ts, ent_dts, inst, mode, th
                )
                for th in (66, 70, 74)
            }

            sl_grid = sl_grid_by_inst.get(inst, (1.8, 2.0, 2.3))
            oos_passes = 0
            stitched_oos_r: List[float] = []
            latest_pick = (70, tf["sl_atr"], tf["tp_atr"][1])

            for is_end, oos_end in folds:
                best_is = None
                for th, sc in sig_caches.items():
                    for slm in sl_grid:
                        for tpm in tp_grid:
                            if tpm <= slm * 1.35:
                                continue
                            is_r = ns["backtest_mtf_fast"](
                                ent_a, ent_open_ts, sc, inst, mode, slm, tpm,
                                min_trades=4, start_idx=80, end_idx=is_end, live_sizing=live_sz,
                            )
                            if best_is is None or is_r["score"] > best_is[0]:
                                best_is = (is_r["score"], th, slm, tpm)
                if best_is is None:
                    continue
                _, th, slm, tpm = best_is
                latest_pick = (th, slm, tpm)
                oos_r = ns["backtest_mtf_fast"](
                    ent_a, ent_open_ts, sig_caches[th], inst, mode, slm, tpm,
                    min_trades=1, start_idx=is_end, end_idx=oos_end, live_sizing=live_sz,
                )
                stitched_oos_r.extend(oos_r["trades_r"])
                _fold_single_win = (oos_r["trades"] == 1 and len(oos_r["trades_r"]) == 1 and oos_r["trades_r"][0] > 0)
                if ((oos_r["trades"] >= 2 and oos_r["profit_factor"] >= 0.98) or _fold_single_win) and oos_r["max_dd"] <= 0.25:
                    oos_passes += 1

            oos_gw = sum(r for r in stitched_oos_r if r > 0)
            oos_gl = abs(sum(r for r in stitched_oos_r if r < 0))
            stitched_oos_pf = (oos_gw / (oos_gl + 1e-8)) if stitched_oos_r else 0.0

            th, slm, tpm = latest_pick
            full_r = ns["backtest_mtf_fast"](
                ent_a, ent_open_ts, sig_caches[th], inst, mode, slm, tpm,
                min_trades=6, start_idx=80, end_idx=n_ent, live_sizing=live_sz,
            )

            base_sp = float(glob["spread_pts"].get(inst, 1.0))
            base_slp = float(glob["slippage_pts"].get(inst, 0.1))
            _stress_oos_r: List[float] = []
            try:
                glob["spread_pts"][inst] = base_sp * 2.0
                glob["slippage_pts"][inst] = base_slp * 2.0
                for _is_end, _oos_end in folds:
                    _sr = ns["backtest_mtf_fast"](
                        ent_a, ent_open_ts, sig_caches[th], inst, mode, slm, tpm,
                        min_trades=1, start_idx=_is_end, end_idx=_oos_end, live_sizing=live_sz,
                    )
                    _stress_oos_r.extend(_sr["trades_r"])
            finally:
                glob["spread_pts"][inst] = base_sp
                glob["slippage_pts"][inst] = base_slp

            _sgw = sum(r for r in _stress_oos_r if r > 0)
            _sgl = abs(sum(r for r in _stress_oos_r if r < 0))
            stress_pf = (_sgw / (_sgl + 1e-8)) if _stress_oos_r else 0.0

            if len(stitched_oos_r) >= 5:
                mc_prob = ns["monte_carlo_prob_profit"](
                    stitched_oos_r, runs=int(glob["mc_runs"]), risk_frac=float(glob["bt_risk_pct"])
                )
            else:
                mc_prob = 0.0

            n_folds = len(folds)
            eff_min_oos = 10 if (stitched_oos_pf >= 1.35 and mc_prob >= 0.70 and stress_pf >= 1.10) else int(glob["bt_min_oos_trades"])
            _oos_pass_req = max(2, min_passes_req) if n_folds >= 3 else min_passes_req
            strong_oos = (
                (oos_passes >= _oos_pass_req)
                and (len(stitched_oos_r) >= 10)
                and (stitched_oos_pf >= 1.55)
                and (full_r["profit_factor"] >= 1.25)
                and (mc_prob >= 0.80)
                and (stress_pf >= 1.25)
            )
            strict_pass = (
                ((oos_passes >= min_passes_req) or strong_oos)
                and (len(stitched_oos_r) >= eff_min_oos)
                and (stitched_oos_pf >= 1.02)
                and (full_r["trades"] >= 6)
                and (full_r["profit_factor"] >= float(glob["bt_min_profit_factor"]))
                and (mc_prob >= float(glob["mc_min_prob_profit"]))
                and (stress_pf >= 1.0)
            )
            sparse_positive = (
                (not strict_pass)
                and (len(stitched_oos_r) < eff_min_oos)
                and (oos_passes >= min_passes_req)
                and (full_r["trades"] >= 5)
                and (full_r["profit_factor"] >= 1.15)
                and (stitched_oos_pf >= 1.10)
                and (stress_pf >= 1.0)
                and (mc_prob >= float(glob["mc_min_prob_profit"]))
            )
            enabled = strict_pass or sparse_positive
            cal_reason = (
                f"passed_{n_folds}f_wf_stitched_oos_and_mc_stress2x" if strict_pass
                else (
                    f"preliminary_low_n_positive_pf(oos_tr={len(stitched_oos_r)},pf={full_r['profit_factor']:.2f})"
                    if sparse_positive
                    else f"failed_wf(folds={oos_passes}/{n_folds},oos_pf={stitched_oos_pf:.2f},pf={full_r['profit_factor']:.2f},mc={mc_prob:.0%},stress2x={stress_pf:.2f})"
                )
            )

            calibrated[f"{inst}:{mode}"] = {
                "enabled": enabled, "reason": cal_reason,
                "sl_mult": slm, "tp_mult": tpm, "trail_mult": tf["trail_atr"], "threshold": th,
                "oos_trades": len(stitched_oos_r), "oos_pf": round(stitched_oos_pf, 2),
                "full_pf": round(full_r["profit_factor"], 2), "sqn": round(full_r["sqn"], 2),
                "stress_pf_2x": round(stress_pf, 2),
                "mc_prob": round(mc_prob, 3), "folds_passed": oos_passes,
                "updated_at": ns["now_utc_iso"](),
            }
            if strict_pass:
                curves[inst] = full_r["equity_curve"]
                logging.info(
                    f"[cal] {inst} {mode} ENABLED folds={oos_passes}/{n_folds} oos_tr={len(stitched_oos_r)} oos_PF={stitched_oos_pf:.2f} "
                    f"th={th} sl={slm} tp={tpm} trades={full_r['trades']} PF={full_r['profit_factor']:.2f} "
                    f"SQN={full_r['sqn']:.2f} OOS_MC={mc_prob:.0%} STRESS2X_PF={stress_pf:.2f}"
                )
                summary_lines.append(
                    f"• <b>{inst}</b> ✅ {oos_passes}/{n_folds} F | OOS PF <code>{stitched_oos_pf:.2f}</code> | Full PF <code>{full_r['profit_factor']:.2f}</code> | MC <code>{mc_prob:.0%}</code>"
                )
            elif sparse_positive:
                curves[inst] = full_r["equity_curve"]
                logging.info(
                    f"[cal] {inst} {mode} ENABLED(PRELIMINER) folds={oos_passes}/{n_folds} oos_tr={len(stitched_oos_r)} oos_PF={stitched_oos_pf:.2f} "
                    f"th={th} sl={slm} tp={tpm} trades={full_r['trades']} PF={full_r['profit_factor']:.2f} OOS_MC={mc_prob:.0%} STRESS2X_PF={stress_pf:.2f}"
                )
                summary_lines.append(
                    f"• <b>{inst}</b> ⚠️ aktif (sampel awal n={full_r['trades']}, OOS PF <code>{stitched_oos_pf:.2f}</code>, MC <code>{mc_prob:.0%}</code>)"
                )
            else:
                logging.info(
                    f"[cal-skip] {inst} {mode} DISABLED folds={oos_passes}/{n_folds} oos_tr={len(stitched_oos_r)} oos_PF={stitched_oos_pf:.2f} "
                    f"th={th} sl={slm} tp={tpm} trades={full_r['trades']} PF={full_r['profit_factor']:.2f} OOS_MC={mc_prob:.0%} STRESS2X_PF={stress_pf:.2f}"
                )
                summary_lines.append(
                    f"• <b>{inst}</b> ⛔ off ({oos_passes}/{n_folds} F, OOS PF {stitched_oos_pf:.2f}, Full PF {full_r['profit_factor']:.2f}, MC {mc_prob:.0%})"
                )

        with open(ns["PARAMS_PATH"], "w", encoding="utf-8") as f:
            json.dump(calibrated, f, indent=2)
        if summary_lines:
            ns["send_telegram"](f"📊 <b>Walk-Forward {ENGINE_VERSION} ({mode})</b>\n" + "\n".join(summary_lines))
        if plot_chart and curves and ns.get("HAS_MPL"):
            plt = ns["plt"]
            plt.figure(figsize=(10, 5))
            for name, c in curves.items():
                plt.plot(c, label=name)
            plt.title(f"{ENGINE_VERSION} ({mode})")
            plt.xlabel("Trade #")
            plt.ylabel("Equity ($)")
            plt.legend(loc="best")
            plt.grid(True, alpha=0.3)
            plt.tight_layout()
            plt.savefig(ns["CHART_PATH"], dpi=110)
            plt.close()

    ns["run_calibration"] = _zf_run_calibration
    ns["_ZF_XAU_NAS_INSTALLED"] = True
    logging.info(f"[engine] {ENGINE_VERSION} active | instruments={list(ns['INSTRUMENTS'].keys())} | live_sizing={ns['CALIB_LIVE_SIZING']}")
