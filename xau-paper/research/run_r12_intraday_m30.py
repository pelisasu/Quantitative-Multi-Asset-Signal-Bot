"""R-12: Riset mode INTRADAY (HTF H4 -> entry M30) untuk XAUUSD.

Menggunakan MESIN KALIBRASI bot sendiri (evaluate_bar_pair_arrays, precompute_signals_
for_threshold, backtest_mtf_fast, monte_carlo_prob_profit) tanpa mengubah kode produksi:
mode "INTRADAY" hanya didaftarkan di TIMEFRAMES di dalam skrip riset ini.

Data: xau-paper/data/xauusd_m1.parquet (Dukascopy BID, asli, keyless) -> resample 30m
(label left, closed left, konvensi sama dengan research/fetch_data.py), HTF = xauusd_h4.

Gates 100% identik run_calibration(): WF folds + OOS stitched + Stress 2x pada OOS
stitched + Monte Carlo pada OOS stitched (MC in-sample dilarang). Tambahan aturan R-12
milik sendiri: OOS n >= 40 (dilaporkan dua versi: ambang bot n>=20 & ambang R-12 n>=40).
"""

from __future__ import annotations

import json
import logging
import math
import os
import sys
from datetime import datetime

import numpy as np
import pandas as pd

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO = os.path.dirname(os.path.dirname(_HERE))
sys.path.insert(0, _REPO)

import bot  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

DATA_DIR = os.path.join(os.path.dirname(_HERE), "data")
REPORTS = os.path.join(os.path.dirname(_HERE), "reports")
os.makedirs(REPORTS, exist_ok=True)

# ---------------------------------------------------------------- data (asli, keyless)
def load_parquet(path: str) -> pd.DataFrame:
    df = pd.read_parquet(path)
    df = df.set_index("ts")
    df.index = pd.DatetimeIndex(df.index).tz_convert("UTC")
    df = df.rename(columns={c: c.capitalize() for c in df.columns})
    return df[["Open", "High", "Low", "Close", "Volume"]].sort_index()


def resample(df: pd.DataFrame, rule: str) -> pd.DataFrame:
    g = df.resample(rule, label="left", closed="left")
    out = pd.DataFrame(
        {
            "Open": g["Open"].first(),
            "High": g["High"].max(),
            "Low": g["Low"].min(),
            "Close": g["Close"].last(),
            "Volume": g["Volume"].sum(),
        }
    )
    return out.dropna(subset=["Open", "High", "Low", "Close"])


logging.info("memuat data Dukascopy ...")
m1 = load_parquet(os.path.join(DATA_DIR, "xauusd_m1.parquet"))
h4 = load_parquet(os.path.join(DATA_DIR, "xauusd_h4.parquet"))
df_ent = resample(m1, "30min")
# HTF dipotong agar tidak jauh melampaui rentang entry (hemat memori; warmup cukup)
df_htf = h4[h4.index >= (df_ent.index[0] - pd.Timedelta(days=60))]
logging.info(f"entry 30m: {len(df_ent)} bar ({df_ent.index[0]} .. {df_ent.index[-1]})")
logging.info(f"htf 4h: {len(df_htf)} bar")

# ------------------------------------------------- mode riset INTRADAY (H4 -> M30)
bot.TIMEFRAMES["INTRADAY"] = {
    "htf": "4h", "entry": "30m", "htf_sec": 14400, "entry_sec": 1800,
    "min_bars_htf": 160, "min_bars_entry": 240,
    "sl_atr": 2.0, "trail_atr": 1.30, "be_trigger_r": 1.05, "tp1_r": 1.0,
    "tp_atr": [2.0, 3.5, 5.0], "max_hold_bars": 64,  # 32 jam
    "cooldown_same_min": 90, "cooldown_flip_min": 180,
}
MODE = "INTRADAY"
INST = "XAUUSD"

df_htf = bot.compute_indicators(df_htf)
df_ent = bot.compute_indicators(df_ent)
htf_a, ent_a = bot.extract_arrays(df_htf), bot.extract_arrays(df_ent)
sw_lb = int(bot.GLOBAL["swing_lookback"])
htf_sh, htf_sl = bot.extract_causal_swings(df_htf, lookback=sw_lb)

tf = bot.TIMEFRAMES[MODE]
htf_close_ts = bot._to_epoch_sec(df_htf.index) + tf["htf_sec"]
ent_open_ts = bot._to_epoch_sec(df_ent.index)
ent_close_ts = ent_open_ts + tf["entry_sec"]
ent_dts = [ts.to_pydatetime() for ts in df_ent.index]
n_ent = len(df_ent)
usable = n_ent - 80

# struktur fold identik run_calibration (n>=7000 -> 4 folds, min_passes_req=2)
folds = [
    (80 + int(usable * 0.500), 80 + int(usable * 0.625)),
    (80 + int(usable * 0.625), 80 + int(usable * 0.750)),
    (80 + int(usable * 0.750), 80 + int(usable * 0.875)),
    (80 + int(usable * 0.875), n_ent),
]
min_passes_req = 2

sig_caches = {
    th: bot.precompute_signals_for_threshold(
        htf_a, htf_sh, htf_sl, htf_close_ts, ent_a, ent_close_ts, ent_dts, INST, MODE, th
    )
    for th in (66, 70, 74)
}
for th, sc in sig_caches.items():
    logging.info(f"threshold {th}: {sum(1 for s in sc if s)} sinyal mentah")

sl_grid = (1.8, 2.0, 2.3)
tp_grid = (3.0, 3.8, 4.8, 6.0)

oos_passes = 0
stitched_oos_r: list = []
latest_pick = (70, tf["sl_atr"], tf["tp_atr"][1])
fold_rows = []
for is_end, oos_end in folds:
    best_is = None
    for th, sc in sig_caches.items():
        for slm in sl_grid:
            for tpm in tp_grid:
                if tpm <= slm * 1.35:
                    continue
                is_r = bot.backtest_mtf_fast(ent_a, ent_open_ts, sc, INST, MODE, slm, tpm, min_trades=5, start_idx=80, end_idx=is_end)
                if best_is is None or is_r["score"] > best_is[0]:
                    best_is = (is_r["score"], th, slm, tpm)
    if best_is is None:
        fold_rows.append({"fold": len(fold_rows) + 1, "pick": None})
        continue
    _, th, slm, tpm = best_is
    latest_pick = (th, slm, tpm)
    oos_r = bot.backtest_mtf_fast(ent_a, ent_open_ts, sig_caches[th], INST, MODE, slm, tpm, min_trades=1, start_idx=is_end, end_idx=oos_end)
    stitched_oos_r.extend(oos_r["trades_r"])
    single_win = (oos_r["trades"] == 1 and len(oos_r["trades_r"]) == 1 and oos_r["trades_r"][0] > 0)
    passed = ((oos_r["trades"] >= 2 and oos_r["profit_factor"] >= 0.98) or single_win) and oos_r["max_dd"] <= 0.25
    if passed:
        oos_passes += 1
    fold_rows.append({
        "fold": len(fold_rows) + 1, "th": th, "sl_mult": slm, "tp_mult": tpm,
        "oos_trades": oos_r["trades"], "oos_pf": round(oos_r["profit_factor"], 2),
        "oos_max_dd": round(oos_r["max_dd"], 3), "lulus": bool(passed),
    })
    logging.info(f"fold {len(fold_rows)}: pick th={th} sl={slm} tp={tpm} | OOS n={oos_r['trades']} pf={oos_r['profit_factor']:.2f} dd={oos_r['max_dd']:.1%} -> {'LULUS' if passed else 'GAGAL'}")

oos_gw = sum(r for r in stitched_oos_r if r > 0)
oos_gl = abs(sum(r for r in stitched_oos_r if r < 0))
stitched_oos_pf = (oos_gw / (oos_gl + 1e-8)) if stitched_oos_r else 0.0

th, slm, tpm = latest_pick
full_r = bot.backtest_mtf_fast(ent_a, ent_open_ts, sig_caches[th], INST, MODE, slm, tpm, min_trades=8, start_idx=80, end_idx=n_ent)

# Stress 2x pada OOS stitched per fold (identik v4.9.5+)
base_spread_cal = float(bot.GLOBAL["spread_pts"][INST])
base_slip_cal = float(bot.GLOBAL["slippage_pts"][INST])
stress_oos_r: list = []
try:
    bot.GLOBAL["spread_pts"][INST] = base_spread_cal * 2.0
    bot.GLOBAL["slippage_pts"][INST] = base_slip_cal * 2.0
    for _is_end, _oos_end in folds:
        _sr = bot.backtest_mtf_fast(ent_a, ent_open_ts, sig_caches[th], INST, MODE, slm, tpm, min_trades=1, start_idx=_is_end, end_idx=_oos_end)
        stress_oos_r.extend(_sr["trades_r"])
finally:
    bot.GLOBAL["spread_pts"][INST] = base_spread_cal
    bot.GLOBAL["slippage_pts"][INST] = base_slip_cal
_sgw = sum(r for r in stress_oos_r if r > 0)
_sgl = abs(sum(r for r in stress_oos_r if r < 0))
stress_pf = (_sgw / (_sgl + 1e-8)) if stress_oos_r else 0.0

mc_prob = (
    bot.monte_carlo_prob_profit(stitched_oos_r, runs=int(bot.GLOBAL["mc_runs"]), risk_frac=float(bot.GLOBAL["bt_risk_pct"]))
    if len(stitched_oos_r) >= 5 else 0.0
)

n_folds = len(folds)
effective_min_oos = (
    12 if (stitched_oos_pf >= 1.35 and mc_prob >= 0.70 and stress_pf >= 1.10)
    else int(bot.GLOBAL["bt_min_oos_trades"])
)
_oos_pass_req = max(2, min_passes_req) if n_folds >= 3 else min_passes_req
strong_stitched_oos = (
    (oos_passes >= _oos_pass_req) and (len(stitched_oos_r) >= 12)
    and (stitched_oos_pf >= 1.65) and (full_r["profit_factor"] >= 1.35)
    and (mc_prob >= 0.85) and (stress_pf >= 1.35)
)
strict_pass = (
    ((oos_passes >= min_passes_req) or strong_stitched_oos)
    and (len(stitched_oos_r) >= effective_min_oos)
    and (stitched_oos_pf >= 1.02)
    and (full_r["trades"] >= 8)
    and (full_r["profit_factor"] >= float(bot.GLOBAL["bt_min_profit_factor"]))
    and (mc_prob >= float(bot.GLOBAL["mc_min_prob_profit"]))
    and (stress_pf >= 1.0)
)
r12_pass = bool(strict_pass and len(stitched_oos_r) >= 40)  # syarat tambahan R-12: n>=40

# ------------------------------------------------- realitas floor lot di saldo riil
sigs_atr = [s[1] for s in sig_caches[th] if s is not None]
sl_dists = [slm * a for a in sigs_atr]
budget = 1853.10 * 0.0075  # jatah risiko SWING-tier dasar (0.75%) di $1.853,10
overshoot_15 = [d for d in sl_dists if d * 1.0 > budget * 1.5]  # risiko 0.01 lot = sl_dist USD
lot_floor_note = {
    "budget_risk_usd": round(budget, 2),
    "batas_overshoot_1_5x_usd": round(budget * 1.5, 2),
    "n_sinyal_mentah": len(sl_dists),
    "median_sl_usd": round(float(np.median(sl_dists)), 2) if sl_dists else None,
    "pct_sl_lewat_batas_overshoot": round(100.0 * len(overshoot_15) / len(sl_dists), 1) if sl_dists else None,
}

result = {
    "riset": "R-12 INTRADAY H4->M30 XAUUSD",
    "data": {"sumber": "Dukascopy BID (asli, keyless)", "entry": "30m (resample M1)", "htf": "4h",
             "n_ent": int(n_ent), "rentang": f"{df_ent.index[0].date()} .. {df_ent.index[-1].date()}"},
    "fold_terpilih": fold_rows,
    "pick_terakhir": {"threshold": th, "sl_mult": slm, "tp_mult": tpm},
    "oos": {"n": len(stitched_oos_r), "pf": round(stitched_oos_pf, 2),
            "fold_lulus": f"{oos_passes}/{n_folds}"},
    "full": {"trades": full_r["trades"], "pf": round(full_r["profit_factor"], 2),
             "wr": round(full_r["winrate"], 3), "sqn": round(full_r["sqn"], 2),
             "max_dd": round(full_r["max_dd"], 3)},
    "stress2x_oos_pf": round(stress_pf, 2),
    "mc_prob": round(mc_prob, 3),
    "gerbang_bot": {"strict_pass": bool(strict_pass), "effective_min_oos": effective_min_oos,
                    "min_fold_lulus": _oos_pass_req},
    "gerbang_R12_n40": {"lulus": r12_pass},
    "realitas_floor_lot": lot_floor_note,
    "catatan": "Ambang MC>=0.55, stress>=1.0, OOS PF>=1.02 identik run_calibration(). "
               "MC dijalankan pada OOS stitched (in-sample dilarang).",
}

out_json = os.path.join(REPORTS, "R12_INTRADAY_M30.json")
with open(out_json, "w", encoding="utf-8") as f:
    json.dump(result, f, ensure_ascii=False, indent=2)

print("\n===== R-12 INTRADAY H4->M30 XAUUSD =====")
print(f"OOS stitched : n={len(stitched_oos_r)}  PF={stitched_oos_pf:.2f}  fold lulus={oos_passes}/{n_folds}")
print(f"Full         : n={full_r['trades']}  PF={full_r['profit_factor']:.2f}  WR={full_r['winrate']:.0%}  MDD={full_r['max_dd']:.1%}  SQN={full_r['sqn']:.2f}")
print(f"Stress 2x    : PF={stress_pf:.2f}   MC prob={mc_prob:.0%}")
print(f"Gerbang bot  : strict_pass={strict_pass}")
print(f"Gerbang R-12 : n>=40 lulus={r12_pass}")
print(f"Floor lot    : {lot_floor_note}")
print(f"Hasil JSON   : {out_json}")
