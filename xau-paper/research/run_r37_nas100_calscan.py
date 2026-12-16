"""R-37 — Cal-scan kalibrasi NAS100 pada data owner-upload (Kaggle, 2016-2025).

Latar RN-028/RN-036: mode NAS100 disabled karena plafon Yahoo (30m ~2.248 bar).
Data owner kini cukup (R-36: M30 103.693 bar, H1 51.889, M15 206.703, sanity OK).
Runner ini MENGGUNAKAN ulang mesin kalibrasi produksi bot.py PERSIS — grid SL/TP
NAS100 (RN-022), threshold 66/70/74, WF 4-fold (n>=7000), OOS stitched, stress 2x,
Monte Carlo, gerbang strict_pass — tapi sumber datanya parquet bersih R-36.

Perbedaan jujur vs produksi:
  - Jendela entry dibatasi (M15 40k / M30 30k / H1 30k bar terakhir, ~2-3 thn) agar
    cal-scan selesai dalam waktu wajar; produksi memakai window Yahoo pendek.
  - HTF 4h di-resample KAUSAL dari H1 (bar terakhir yang belum lengkap dibuang).
  - Data berakhir 2025-10-01 (vintage dataset) — OOS mencakup s.d. tanggal itu.
  - Hasil = KANDIDAT di file terpisah (NAS100_calibrated_candidate.json). Produksi
    (calibrated_params_v4_2.json) TIDAK disentuh — pengaktifan = keputusan pemilik.

Output: xau-paper/reports/R37_NAS100_CALSCAN.json
"""
import json
import os
import sys
import time as _time

import numpy as np
import pandas as pd

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO = os.path.dirname(os.path.dirname(_HERE))
sys.path.insert(0, _REPO)

import bot  # noqa: E402

OUT_PATH = os.path.join(_REPO, "xau-paper", "reports", "R37_NAS100_CALSCAN.json")
CAND_PATH = os.path.join(_REPO, "xau-paper", "reports", "NAS100_calibrated_candidate.json")
DATA_DIR = os.path.join(_REPO, "xau-paper", "data")
ENTRY_CAP = {"m15": 40000, "m30": 30000, "h1": 30000}
SL_GRID = {"SCALPING": (1.60, 1.85, 2.10), "INTRADAY": (1.60, 1.90, 2.20),
           "SWING": (1.80, 2.05, 2.30, 2.60)}
THRESHOLDS = (66, 70, 74)


def load_entry(tf: str) -> pd.DataFrame:
    df = pd.read_parquet(os.path.join(DATA_DIR, f"nas100_{tf}_clean.parquet"))
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df = df.set_index("timestamp").sort_index()
    df = df.rename(columns={"open": "Open", "high": "High", "low": "Low",
                            "close": "Close", "volume": "Volume"})
    return df.tail(ENTRY_CAP[tf]).copy()


def load_htf_4h() -> pd.DataFrame:
    """Resample KAUSAL H1 -> 4h: hanya bar 4h yang SUDAH lengkap (buang bar terakhir)."""
    df = pd.read_parquet(os.path.join(DATA_DIR, "nas100_h1_clean.parquet"))
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df = df.set_index("timestamp").sort_index()
    df = df.rename(columns={"open": "Open", "high": "High", "low": "Low",
                            "close": "Close", "volume": "Volume"})
    agg = df.resample("4h", label="left", closed="left").agg(
        {"Open": "first", "High": "max", "Low": "min", "Close": "last",
         "Volume": "sum"}).dropna()
    return agg.iloc[:-1].copy()


def load_htf_1h() -> pd.DataFrame:
    df = pd.read_parquet(os.path.join(DATA_DIR, "nas100_h1_clean.parquet"))
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    return df.set_index("timestamp").sort_index().rename(
        columns={"open": "Open", "high": "High", "low": "Low", "close": "Close",
                 "volume": "Volume"}).copy()


def calibrate_mode(mode: str, df_ent: pd.DataFrame, df_htf: pd.DataFrame) -> dict:
    t0 = _time.time()
    tf = bot.TIMEFRAMES[mode]
    inst = "NAS100"
    df_htf = bot.compute_indicators(df_htf)
    df_ent = bot.compute_indicators(df_ent)
    htf_a, ent_a = bot.extract_arrays(df_htf), bot.extract_arrays(df_ent)
    sw_lb = int(bot.GLOBAL["swing_lookback"])
    htf_sh, htf_sl = bot.extract_causal_swings(df_htf, lookback=sw_lb)
    htf_close_ts = bot._to_epoch_sec(df_htf.index) + tf["htf_sec"]
    ent_open_ts = bot._to_epoch_sec(df_ent.index)
    ent_close_ts = ent_open_ts + tf["entry_sec"]
    ent_dts = [ts.to_pydatetime() for ts in df_ent.index]
    n_ent = len(df_ent)
    usable = n_ent - 80
    folds = [
        (80 + int(usable * 0.500), 80 + int(usable * 0.625)),
        (80 + int(usable * 0.625), 80 + int(usable * 0.750)),
        (80 + int(usable * 0.750), 80 + int(usable * 0.875)),
        (80 + int(usable * 0.875), n_ent),
    ]
    sig_caches = {th: bot.precompute_signals_for_threshold(
        htf_a, htf_sh, htf_sl, htf_close_ts, ent_a, ent_close_ts, ent_dts,
        inst, mode, th) for th in THRESHOLDS}

    tp_grid = (3.0, 3.8) if mode == "SCALPING" else (3.8, 4.8)
    if str(bot.EXIT_STYLE) == "manual":
        tp_grid = (2.6, 3.2, 3.8, 4.8) if mode == "SCALPING" else (3.0, 3.8, 4.8, 6.0)

    oos_passes, stitched, latest_pick = 0, [], (70, tf["sl_atr"], tf["tp_atr"][1])
    for is_end, oos_end in folds:
        best_is = None
        for th, sc in sig_caches.items():
            for slm in SL_GRID[mode]:
                for tpm in tp_grid:
                    if tpm <= slm * 1.35:
                        continue
                    is_r = bot.backtest_mtf_fast(ent_a, ent_open_ts, sc, inst, mode,
                                                 slm, tpm, min_trades=4, start_idx=80,
                                                 end_idx=is_end,
                                                 live_sizing=bot.CALIB_LIVE_SIZING)
                    if best_is is None or is_r["score"] > best_is[0]:
                        best_is = (is_r["score"], th, slm, tpm)
        if best_is is None:
            continue
        _, th, slm, tpm = best_is
        latest_pick = (th, slm, tpm)
        oos_r = bot.backtest_mtf_fast(ent_a, ent_open_ts, sig_caches[th], inst, mode,
                                      slm, tpm, min_trades=1, start_idx=is_end,
                                      end_idx=oos_end, live_sizing=bot.CALIB_LIVE_SIZING)
        stitched.extend(oos_r["trades_r"])
        single_win = (oos_r["trades"] == 1 and len(oos_r["trades_r"]) == 1
                      and oos_r["trades_r"][0] > 0)
        if ((oos_r["trades"] >= 2 and oos_r["profit_factor"] >= 0.98) or single_win) \
                and oos_r["max_dd"] <= 0.25:
            oos_passes += 1

    gw = sum(r for r in stitched if r > 0)
    gl = abs(sum(r for r in stitched if r < 0))
    oos_pf = (gw / (gl + 1e-8)) if stitched else 0.0
    th, slm, tpm = latest_pick
    full_r = bot.backtest_mtf_fast(ent_a, ent_open_ts, sig_caches[th], inst, mode, slm,
                                   tpm, min_trades=8, start_idx=80, end_idx=n_ent,
                                   live_sizing=bot.CALIB_LIVE_SIZING)
    base_sp, base_sl = float(bot.GLOBAL["spread_pts"][inst]), float(bot.GLOBAL["slippage_pts"][inst])
    try:
        bot.GLOBAL["spread_pts"][inst] = base_sp * 2.0
        bot.GLOBAL["slippage_pts"][inst] = base_sl * 2.0
        stress = []
        for is_end, oos_end in folds:
            sr = bot.backtest_mtf_fast(ent_a, ent_open_ts, sig_caches[th], inst, mode,
                                       slm, tpm, min_trades=1, start_idx=is_end,
                                       end_idx=oos_end, live_sizing=bot.CALIB_LIVE_SIZING)
            stress.extend(sr["trades_r"])
    finally:
        bot.GLOBAL["spread_pts"][inst] = base_sp
        bot.GLOBAL["slippage_pts"][inst] = base_sl
    sgw = sum(r for r in stress if r > 0)
    sgl = abs(sum(r for r in stress if r < 0))
    stress_pf = (sgw / (sgl + 1e-8)) if stress else 0.0
    if len(stitched) >= 5:
        mc = bot.monte_carlo_prob_profit(stitched, runs=int(bot.GLOBAL["mc_runs"]),
                                         risk_frac=float(bot.GLOBAL["bt_risk_pct"]))
    else:
        mc = 0.0
    eff_min_oos = (12 if (oos_pf >= 1.35 and mc >= 0.70 and stress_pf >= 1.10)
                   else int(bot.GLOBAL["bt_min_oos_trades"]))
    strong = (oos_passes >= 2 and len(stitched) >= 12 and oos_pf >= 1.65
              and full_r["profit_factor"] >= 1.35 and mc >= 0.85 and stress_pf >= 1.35)
    strict = (((oos_passes >= 2) or strong) and len(stitched) >= eff_min_oos
              and oos_pf >= 1.02 and full_r["trades"] >= 8
              and full_r["profit_factor"] >= float(bot.GLOBAL["bt_min_profit_factor"])
              and mc >= float(bot.GLOBAL["mc_min_prob_profit"])
              and stress_pf >= 1.0)
    if strict:
        reason = f"passed_4f_wf_stitched_oos_and_mc_stress2x"
    else:
        reason = (f"failed_wf(folds={oos_passes}/4,oos_pf={oos_pf:.2f},"
                  f"pf={full_r['profit_factor']:.2f},mc={mc:.0%},stress2x={stress_pf:.2f})")
    return {"mode": mode, "ent_bars": n_ent, "htf_bars": len(df_htf),
            "window": {"start": str(df_ent.index[80]), "end": str(df_ent.index[-1])},
            "enabled": bool(strict), "reason": reason,
            "threshold": th, "sl_mult": slm, "tp_mult": tpm,
            "trail_mult": tf["trail_atr"],
            "oos_trades": len(stitched), "oos_pf": round(oos_pf, 2),
            "folds_passed": oos_passes,
            "full_pf": round(float(full_r["profit_factor"]), 2),
            "full_trades": int(full_r["trades"]),
            "sqn": round(float(full_r["sqn"]), 2),
            "max_dd": round(float(full_r["max_dd"]), 4),
            "stress_pf_2x": round(stress_pf, 2), "mc_prob": round(mc, 3),
            "runtime_sec": round(_time.time() - t0, 1)}


def main() -> int:
    print("Memuat data bersih R-36 ...")
    m15, m30, h1 = load_entry("m15"), load_entry("m30"), load_entry("h1")
    htf4 = load_htf_4h()
    print(f"entry: M15 {len(m15)} | M30 {len(m30)} | H1 {len(h1)} | HTF 4h {len(htf4)}")

    results = {"sample": {"data_source": "owner-upload Kaggle via xau-paper/data (R-36)",
                          "data_end": str(h1.index[-1]),
                          "entry_caps": ENTRY_CAP,
                          "engine": "bot.py run_calibration machinery (produksi, RN-022)"},
               "modes": {}}
    jobs = (("INTRADAY", m30, htf4), ("SWING", h1, htf4), ("SCALPING", m15, h1))
    candidate = {}
    for mode, ent, htf in jobs:
        print(f"\n=== cal-scan {mode} (ent {len(ent)} bar) ===", flush=True)
        r = calibrate_mode(mode, ent, htf)
        results["modes"][mode] = r
        candidate[f"NAS100:{mode}"] = {
            "enabled": r["enabled"], "reason": r["reason"],
            "sl_mult": r["sl_mult"], "tp_mult": r["tp_mult"],
            "trail_mult": r["trail_mult"], "threshold": r["threshold"],
            "oos_trades": r["oos_trades"], "oos_pf": r["oos_pf"],
            "full_pf": r["full_pf"], "sqn": r["sqn"],
            "stress_pf_2x": r["stress_pf_2x"], "mc_prob": r["mc_prob"],
            "folds_passed": r["folds_passed"],
            "updated_at": bot.now_utc_iso(),
            "calibration_source": "R-37 owner-data cal-scan (kandidat, bukan produksi)"}
        mark = "ENABLED ✅" if r["enabled"] else "DISABLED ⛔"
        print(f"{mode}: {mark} | {r['reason']} | th={r['threshold']} sl={r['sl_mult']} "
              f"tp={r['tp_mult']} | OOS n={r['oos_trades']} PF={r['oos_pf']} | "
              f"full PF={r['full_pf']} (n={r['full_trades']}) | MC={r['mc_prob']:.0%} "
              f"| stress2x={r['stress_pf_2x']} | {r['runtime_sec']}s")

    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8") as fh:
        json.dump(results, fh, indent=1)
    with open(CAND_PATH, "w", encoding="utf-8") as fh:
        json.dump(candidate, fh, indent=1)
    print(f"\nLaporan: {OUT_PATH}\nKandidat: {CAND_PATH} (produksi TIDAK disentuh)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
