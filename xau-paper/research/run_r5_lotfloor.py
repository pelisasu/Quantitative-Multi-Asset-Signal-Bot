"""R-5: Lot-floor simulator di backtest - angka OOS yang SEBENARNYA di akun riil.

Pertanyaan yang dijawab (RN-013): seberapa besar distorsi antara backtest
continuous-size ($10.000 ideal) vs realitas akun Headway $1.853,10 dengan
floor lot 0.01 + penolakan overshoot 1.5x, pada mode INTRADAY yang sudah
diadopsi (R-12)?

Metode: replikasi persis prosedur WF 4-fold R-12 (mesin kalibrasi bot, data
Dukascopy asli, grid & gates identik) dalam DUA varian sizing:
- baseline   : continuous sizing (persis produksi saat ini)
- live_sizing: bot.backtest_mtf_fast(..., live_sizing=True) -> calc_lot()
  dgn balance statis $1.853,10, slot risiko INTRADAY 0.75%, floor 0.01,
  step 0.01, penolakan overshoot 1.5x (sinyal ditolak = skip, parity live).

MC pada OOS stitched (in-sample dilarang). Semua angka dilaporkan apa adanya.
"""

from __future__ import annotations

import json
import logging
import os
import sys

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
            "Open": g["Open"].first(), "High": g["High"].max(),
            "Low": g["Low"].min(), "Close": g["Close"].last(),
            "Volume": g["Volume"].sum(),
        }
    )
    return out.dropna(subset=["Open", "High", "Low", "Close"])


logging.info("memuat data Dukascopy ...")
m1 = load_parquet(os.path.join(DATA_DIR, "xauusd_m1.parquet"))
h4 = load_parquet(os.path.join(DATA_DIR, "xauusd_h4.parquet"))
df_ent = resample(m1, "30min")
df_htf = h4[h4.index >= (df_ent.index[0] - pd.Timedelta(days=60))]
logging.info(f"entry 30m: {len(df_ent)} bar ({df_ent.index[0]} .. {df_ent.index[-1]})")

bot.TIMEFRAMES["INTRADAY"] = {
    "htf": "4h", "entry": "30m", "htf_sec": 14400, "entry_sec": 1800,
    "min_bars_htf": 160, "min_bars_entry": 240,
    "sl_atr": 2.0, "trail_atr": 1.30, "be_trigger_r": 1.05, "tp1_r": 1.0,
    "tp_atr": [2.0, 3.5, 5.0], "max_hold_bars": 64,
    "cooldown_same_min": 90, "cooldown_flip_min": 180,
}
MODE, INST = "INTRADAY", "XAUUSD"
tf = bot.TIMEFRAMES[MODE]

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
min_passes_req = 2
sl_grid = (1.8, 2.0, 2.3)
tp_grid = (3.0, 3.8, 4.8, 6.0)

logging.info("precompute sinyal INTRADAY (3 threshold) ...")
sig_caches = {
    th: bot.precompute_signals_for_threshold(
        htf_a, htf_sh, htf_sl, htf_close_ts, ent_a, ent_close_ts, ent_dts, INST, MODE, th
    )
    for th in (66, 70, 74)
}
for th, sc in sig_caches.items():
    logging.info(f"threshold {th}: {sum(1 for s in sc if s)} sinyal mentah")


def run_variant(live: bool) -> dict:
    oos_passes = 0
    stitched: list = []
    rej_total = 0
    fold_rows = []
    latest_pick = (70, 2.0, 3.8)
    for is_end, oos_end in folds:
        best_is = None
        for th, sc in sig_caches.items():
            for slm in sl_grid:
                for tpm in tp_grid:
                    if tpm <= slm * 1.35:
                        continue
                    is_r = bot.backtest_mtf_fast(ent_a, ent_open_ts, sc, INST, MODE, slm, tpm, min_trades=5, start_idx=80, end_idx=is_end, live_sizing=live)
                    if best_is is None or is_r["score"] > best_is[0]:
                        best_is = (is_r["score"], th, slm, tpm)
        if best_is is None:
            fold_rows.append({"fold": len(fold_rows) + 1, "pick": None})
            continue
        _, th, slm, tpm = best_is
        latest_pick = (th, slm, tpm)
        oos_r = bot.backtest_mtf_fast(ent_a, ent_open_ts, sig_caches[th], INST, MODE, slm, tpm, min_trades=1, start_idx=is_end, end_idx=oos_end, live_sizing=live)
        stitched.extend(oos_r["trades_r"])
        rej_total += int(oos_r.get("live_rejects", 0))
        single_win = (oos_r["trades"] == 1 and len(oos_r["trades_r"]) == 1 and oos_r["trades_r"][0] > 0)
        passed = ((oos_r["trades"] >= 2 and oos_r["profit_factor"] >= 0.98) or single_win) and oos_r["max_dd"] <= 0.25
        if passed:
            oos_passes += 1
        fold_rows.append({
            "fold": len(fold_rows) + 1, "th": th, "sl_mult": slm, "tp_mult": tpm,
            "oos_trades": oos_r["trades"], "oos_rejects": int(oos_r.get("live_rejects", 0)),
            "oos_pf": round(oos_r["profit_factor"], 2),
            "oos_max_dd": round(oos_r["max_dd"], 3), "lulus": bool(passed),
        })
        logging.info(f"  fold {len(fold_rows)}: th={th} sl={slm} tp={tpm} | OOS n={oos_r['trades']} rej={oos_r.get('live_rejects',0)} pf={oos_r['profit_factor']:.2f} -> {'LULUS' if passed else 'GAGAL'}")
    gw = sum(r for r in stitched if r > 0)
    gl = abs(sum(r for r in stitched if r < 0))
    pf = (gw / (gl + 1e-8)) if stitched else 0.0
    th, slm, tpm = latest_pick
    full_r = bot.backtest_mtf_fast(ent_a, ent_open_ts, sig_caches[th], INST, MODE, slm, tpm, min_trades=8, start_idx=80, end_idx=n_ent, live_sizing=live)
    base_sp = float(bot.GLOBAL["spread_pts"][INST])
    base_sl = float(bot.GLOBAL["slippage_pts"][INST])
    stress: list = []
    try:
        bot.GLOBAL["spread_pts"][INST] = base_sp * 2.0
        bot.GLOBAL["slippage_pts"][INST] = base_sl * 2.0
        for is_end, oos_end in folds:
            sr = bot.backtest_mtf_fast(ent_a, ent_open_ts, sig_caches[th], INST, MODE, slm, tpm, min_trades=1, start_idx=is_end, end_idx=oos_end, live_sizing=live)
            stress.extend(sr["trades_r"])
    finally:
        bot.GLOBAL["spread_pts"][INST] = base_sp
        bot.GLOBAL["slippage_pts"][INST] = base_sl
    sgw = sum(r for r in stress if r > 0)
    sgl = abs(sum(r for r in stress if r < 0))
    stress_pf = (sgw / (sgl + 1e-8)) if stress else 0.0
    mc = (
        bot.monte_carlo_prob_profit(stitched, runs=int(bot.GLOBAL["mc_runs"]), risk_frac=float(bot.GLOBAL["bt_risk_pct"]))
        if len(stitched) >= 5 else 0.0
    )
    return {
        "fold_terpilih": fold_rows,
        "pick_terakhir": {"threshold": th, "sl_mult": slm, "tp_mult": tpm},
        "oos": {"n": len(stitched), "pf": round(pf, 2), "fold_lulus": f"{oos_passes}/{len(folds)}",
                 "rejected_overshoot": rej_total},
        "full": {"trades": full_r["trades"], "pf": round(full_r["profit_factor"], 2),
                 "wr": round(full_r["winrate"], 3), "max_dd": round(full_r["max_dd"], 3),
                 "rejected_overshoot": int(full_r.get("live_rejects", 0))},
        "stress2x_oos_pf": round(stress_pf, 2),
        "mc_prob": round(mc, 3),
    }


logging.info("=== varian baseline (continuous $10k) ===")
res_base = run_variant(False)
logging.info(f"baseline: OOS n={res_base['oos']['n']} pf={res_base['oos']['pf']} fold={res_base['oos']['fold_lulus']}")

logging.info("=== varian live_sizing ($1.853,10, 0.75%, floor 0.01, overshoot 1.5x) ===")
res_live = run_variant(True)
logging.info(f"live   : OOS n={res_live['oos']['n']} pf={res_live['oos']['pf']} fold={res_live['oos']['fold_lulus']} rej={res_live['oos']['rejected_overshoot']}")

# statistik floor-lot pada seluruh sinyal mentah pick terakhir
_pick = res_live["pick_terakhir"]
th, slm = int(_pick["threshold"]), float(_pick["sl_mult"])
sigs_atr = [s[1] for s in sig_caches[th] if s is not None]
budget = float(bot.ACCOUNT["balance"]) * float(bot.ACCOUNT["risk_pct_intraday"]) / 100.0
cap = budget * float(bot.ACCOUNT["max_risk_overshoot"])
sl_dists = [slm * a for a in sigs_atr]
over = [d for d in sl_dists if d > cap]

result = {
    "riset": "R-5 lot-floor simulator: backtest continuous vs realitas akun $1.853,10 (INTRADAY R-12)",
    "data": {"sumber": "Dukascopy BID (asli, keyless)", "entry": "30m (resample M1)", "htf": "4h",
             "n_ent": int(n_ent), "rentang": f"{df_ent.index[0].date()} .. {df_ent.index[-1].date()}"},
    "baseline_continuous": res_base,
    "live_sizing_1853": res_live,
    "floor_lot_statistik": {
        "saldo": 1853.10, "risk_pct_intraday": 0.75, "budget_risk_usd": round(budget, 2),
        "batas_overshoot_1_5x_usd": round(cap, 2),
        "n_sinyal_mentah_pick_terakhir": len(sl_dists),
        "median_sl_usd": round(float(np.median(sl_dists)), 2) if sl_dists else None,
        "pct_sl_lewat_batas_overshoot": round(100.0 * len(over) / len(sl_dists), 1) if sl_dists else None,
    },
    "catatan": "Prosedur WF/gates identik R-12 (RN-010). live_sizing memakai calc_lot() produksi: "
               "balance statis $1.853,10, slot INTRADAY 0.75%, floor 0.01, penolakan overshoot 1.5x. "
               "MC pada OOS stitched (in-sample dilarang).",
}

out_json = os.path.join(REPORTS, "R5_LOTFLOOR.json")
with open(out_json, "w", encoding="utf-8") as f:
    json.dump(result, f, ensure_ascii=False, indent=2)

print("\n===== R-5 LOT-FLOOR (INTRADAY H4->M30 XAUUSD, saldo $1.853,10) =====")
b, l = res_base, res_live
print(f"baseline  : OOS n={b['oos']['n']:3d} PF={b['oos']['pf']:.2f} fold={b['oos']['fold_lulus']} | full PF={b['full']['pf']:.2f} | stress={b['stress2x_oos_pf']:.2f} MC={b['mc_prob']:.0%}")
print(f"live_size : OOS n={l['oos']['n']:3d} PF={l['oos']['pf']:.2f} fold={l['oos']['fold_lulus']} | full PF={l['full']['pf']:.2f} | stress={l['stress2x_oos_pf']:.2f} MC={l['mc_prob']:.0%} | rejected={l['oos']['rejected_overshoot']}")
print(f"Floor lot : {result['floor_lot_statistik']}")
print(f"Hasil JSON : {out_json}")
