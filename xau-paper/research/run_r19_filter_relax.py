"""R-19: Filter Relax Audit -- apakah filter ketat di evaluate_bar_pair_arrays
membuang sinyal bagus, atau justru menyelamatkan kita dari sinyal jelek?

Pertanyaan riset (audit eksternal v4.9.11 & v4.9.12, berulang): kondisi berlapis
seperti veto adx_collapsing, syarat slope EMA20 wajib searah saat pullback, dan
fakeout_hurst < 0.44 diduga "saling menjegal" sehingga sinyal seret. Klaim ini
TIDAK boleh dijawab dengan opini -- hanya dengan bukti OOS.

METODOLOGI (identik run_r17_filter_parity / run_calibration produksi):
- Data HARGA ASLI Dukascopy (H1 entry, H4 HTF), keyless, 5 tahun.
- WF 4-fold: parameter (threshold, sl_mult, tp_mult) dipilih per-fold HANYA dari
  in-sample, diuji di OOS fold berikutnya; hasil OOS di-stitch.
- Varian mengubah SINYAL MENTAH itu sendiri via env-knob R-19 di bot.py
  (dibaca runtime; default = perilaku produksi ketat):
    baseline  : tidak ada knob (produksi)
    V_adx     : BOT_FX_ADX_COLLAPSE_OFF=1   (lumpuhkan veto adx-collapse; floor adx<18 tetap)
    V_slope   : BOT_FX_PB_SLOPE_OFF=1       (tanpa syarat slope wajib di pullback)
    V_hurst   : BOT_FX_HURST_MIN=0.40       (ambang fakeout hurst dilonggarkan)
    V_all     : ketiganya
- Tanpa gerbang live-only (itu sudah dijawab R-17) -- perbandingan murni mesin sinyal.
- SEMUA varian dilaporkan (anti multiple-testing cherry-picking).

Vonis layak-klaim: OOS n >= 40, PF stitched > baseline, TIDAK ditopang 1 fold,
stress2x >= 1.0. Output: xau-paper/reports/R19_FILTER_RELAX.json
"""

from __future__ import annotations

import json
import logging
import os
import sys

import pandas as pd

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO = os.path.dirname(os.path.dirname(_HERE))
sys.path.insert(0, _REPO)
sys.path.insert(0, _HERE)

import bot  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

DATA_DIR = os.path.join(os.path.dirname(_HERE), "data")
REPORTS = os.path.join(os.path.dirname(_HERE), "reports")
os.makedirs(REPORTS, exist_ok=True)

MODE, INST = "SWING", "XAUUSD"
TF = bot.TIMEFRAMES[MODE]
THRESHOLDS = (66, 70, 74)
SL_GRID = (2.0, 2.3, 2.6)
TP_GRID = (3.0, 3.8, 4.8, 6.0)

VARIANTS: "dict[str, dict[str, str]]" = {
    "baseline": {},
    "V_adx": {"BOT_FX_ADX_COLLAPSE_OFF": "1"},
    "V_slope": {"BOT_FX_PB_SLOPE_OFF": "1"},
    "V_hurst": {"BOT_FX_HURST_MIN": "0.40"},
    "V_all": {"BOT_FX_ADX_COLLAPSE_OFF": "1", "BOT_FX_PB_SLOPE_OFF": "1", "BOT_FX_HURST_MIN": "0.40"},
}


# ---------------------------------------------------------------- data
def load_parquet(path: str) -> pd.DataFrame:
    df = pd.read_parquet(path)
    df = df.set_index("ts")
    df.index = pd.DatetimeIndex(df.index).tz_convert("UTC")
    df = df.rename(columns={c: c.capitalize() for c in df.columns})
    return df[["Open", "High", "Low", "Close", "Volume"]].sort_index()


# ---------------------------------------------------------------- persiapan (mesin bot)
logging.info("memuat data Dukascopy ...")
h4 = load_parquet(os.path.join(DATA_DIR, "xauusd_h4.parquet"))
h1 = load_parquet(os.path.join(DATA_DIR, "xauusd_h1.parquet"))
df_ent = h1
df_htf = h4[h4.index >= (df_ent.index[0] - pd.Timedelta(days=60))]
logging.info(f"entry 1h: {len(df_ent)} bar ({df_ent.index[0]} .. {df_ent.index[-1]})")
logging.info(f"htf 4h: {len(df_htf)} bar")

df_htf_i = bot.compute_indicators(df_htf)
df_ent_i = bot.compute_indicators(df_ent)
htf_a, ent_a = bot.extract_arrays(df_htf_i), bot.extract_arrays(df_ent_i)
sw_lb = int(bot.GLOBAL["swing_lookback"])
htf_sh, htf_sl = bot.extract_causal_swings(df_htf_i, lookback=sw_lb)

htf_close_ts = bot._to_epoch_sec(df_htf_i.index) + TF["htf_sec"]
ent_open_ts = bot._to_epoch_sec(df_ent_i.index)
ent_close_ts = ent_open_ts + TF["entry_sec"]
n_ent = len(df_ent_i)
usable = n_ent - 80

FOLDS = [
    (80 + int(usable * 0.500), 80 + int(usable * 0.625)),
    (80 + int(usable * 0.625), 80 + int(usable * 0.750)),
    (80 + int(usable * 0.750), 80 + int(usable * 0.875)),
    (80 + int(usable * 0.875), n_ent),
]


def precompute_caches() -> dict:
    """Sinyal mentah (direction, atr) per threshold -- knob env R-19 dibaca runtime."""
    out: dict = {}
    n_raw_tot = 0
    for th in THRESHOLDS:
        cache: list = [None] * n_ent
        n_raw = 0
        for i in range(80, n_ent - 2):
            htf_idx = bot.align_htf_idx(htf_close_ts, float(ent_close_ts[i]))
            if htf_idx < 80:
                continue
            res, _ = bot.evaluate_bar_pair_arrays(
                htf_a, htf_sh, htf_sl, htf_idx, ent_a, i, th, instrument=INST, compute_diag=False
            )
            if res is not None:
                cache[i] = (res[0], float(res[4]["atr"]))
                n_raw += 1
        out[th] = cache
        n_raw_tot += n_raw
        logging.info(f"  threshold {th}: {n_raw} sinyal")
    return out, n_raw_tot


# ---------------------------------------------------------------- WF harness (identik R-17/R-15)
def run_variant(caches: dict) -> dict:
    oos_passes = 0
    stitched: list = []
    fold_rows = []
    latest_pick = (70, 2.3, 4.8)
    for is_end, oos_end in FOLDS:
        best_is = None
        for th, sc in caches.items():
            for slm in SL_GRID:
                for tpm in TP_GRID:
                    if tpm <= slm * 1.35:
                        continue
                    is_r = bot.backtest_mtf_fast(ent_a, ent_open_ts, sc, INST, MODE, slm, tpm,
                                                 min_trades=5, start_idx=80, end_idx=is_end)
                    if best_is is None or is_r["score"] > best_is[0]:
                        best_is = (is_r["score"], th, slm, tpm)
        if best_is is None:
            fold_rows.append({"fold": len(fold_rows) + 1, "pick": None})
            continue
        _, th, slm, tpm = best_is
        latest_pick = (th, slm, tpm)
        oos_r = bot.backtest_mtf_fast(ent_a, ent_open_ts, caches[th], INST, MODE, slm, tpm,
                                      min_trades=1, start_idx=is_end, end_idx=oos_end)
        stitched.extend(oos_r["trades_r"])
        single_win = (oos_r["trades"] == 1 and len(oos_r["trades_r"]) == 1 and oos_r["trades_r"][0] > 0)
        passed = ((oos_r["trades"] >= 2 and oos_r["profit_factor"] >= 0.98) or single_win) and oos_r["max_dd"] <= 0.25
        if passed:
            oos_passes += 1
        fold_rows.append({
            "fold": len(fold_rows) + 1, "th": th, "sl_mult": slm, "tp_mult": tpm,
            "oos_trades": oos_r["trades"], "oos_pf": round(oos_r["profit_factor"], 2),
            "oos_max_dd": round(oos_r["max_dd"], 3), "lulus": bool(passed),
        })
        logging.info(f"  fold {len(fold_rows)}: th={th} sl={slm} tp={tpm} | OOS n={oos_r['trades']} pf={oos_r['profit_factor']:.2f} -> {'LULUS' if passed else 'GAGAL'}")
    gw = sum(r for r in stitched if r > 0)
    gl = abs(sum(r for r in stitched if r < 0))
    pf = (gw / (gl + 1e-8)) if stitched else 0.0
    th, slm, tpm = latest_pick
    full_r = bot.backtest_mtf_fast(ent_a, ent_open_ts, caches[th], INST, MODE, slm, tpm,
                                   min_trades=8, start_idx=80, end_idx=n_ent)
    base_sp = float(bot.GLOBAL["spread_pts"][INST])
    base_sl = float(bot.GLOBAL["slippage_pts"][INST])
    stress: list = []
    try:
        bot.GLOBAL["spread_pts"][INST] = base_sp * 2.0
        bot.GLOBAL["slippage_pts"][INST] = base_sl * 2.0
        for is_end, oos_end in FOLDS:
            sr = bot.backtest_mtf_fast(ent_a, ent_open_ts, caches[th], INST, MODE, slm, tpm,
                                       min_trades=1, start_idx=is_end, end_idx=oos_end)
            stress.extend(sr["trades_r"])
    finally:
        bot.GLOBAL["spread_pts"][INST] = base_sp
        bot.GLOBAL["slippage_pts"][INST] = base_sl
    sgw = sum(r for r in stress if r > 0)
    sgl = abs(sum(r for r in stress if r < 0))
    stress_pf = (sgw / (sgl + 1e-8)) if stress else 0.0
    mc = (bot.monte_carlo_prob_profit(stitched, runs=int(bot.GLOBAL["mc_runs"]),
                                      risk_frac=float(bot.GLOBAL["bt_risk_pct"]))
          if len(stitched) >= 5 else 0.0)
    return {
        "oos_trades": len(stitched), "oos_pf": round(pf, 3), "oos_passes": oos_passes,
        "folds": fold_rows, "full_pf": round(full_r["profit_factor"], 3),
        "full_trades": full_r["trades"], "stress_pf_2x": round(stress_pf, 3),
        "mc_prob": round(mc, 3), "pick": {"th": th, "sl": slm, "tp": tpm},
    }


# ---------------------------------------------------------------- eksekusi varian
variants = {}
raw_totals: "dict[str, int]" = {}
_saved_env = {k: os.environ.get(k) for k in
              ("BOT_FX_ADX_COLLAPSE_OFF", "BOT_FX_PB_SLOPE_OFF", "BOT_FX_HURST_MIN")}
try:
    for name, envs in VARIANTS.items():
        for k, v in envs.items():
            os.environ[k] = v
        for k in ("BOT_FX_ADX_COLLAPSE_OFF", "BOT_FX_PB_SLOPE_OFF", "BOT_FX_HURST_MIN"):
            if k not in envs:
                os.environ.pop(k, None)
        logging.info(f"=== varian {name} {envs or '(produksi)'} ===")
        caches, n_raw = precompute_caches()
        raw_totals[name] = n_raw
        variants[name] = run_variant(caches)
        logging.info(f"{name}: OOS n={variants[name]['oos_trades']} PF={variants[name]['oos_pf']} "
                     f"passes={variants[name]['oos_passes']}/4 raw_sinyal={n_raw}")
finally:
    for k, v in _saved_env.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v

report = {
    "riset": "R-19 Filter Relax Audit (varian filter evaluate_bar_pair_arrays)",
    "data": f"Dukascopy XAUUSD H1 ({n_ent} bar) + H4, 5 tahun",
    "metode": "WF 4-fold stitched OOS, parameter dipilih per-fold dari in-sample (identik run_calibration); knob env R-19 dibaca runtime",
    "raw_sinyal_per_varian": raw_totals,
    "variants": variants,
    "catatan": ("Vonis layak-klaim: OOS n>=40, PF stitched > baseline, tidak ditopang 1 fold, "
                "stress2x >= 1.0. Semua varian dilaporkan (anti multiple-testing). "
                "Knob R-19 default produksi = perilaku ketat; perubahan produksi butuh "
                "bukti + keputusan pemilik (RN-020)."),
}
out_path = os.path.join(REPORTS, "R19_FILTER_RELAX.json")
with open(out_path, "w") as f:
    json.dump(report, f, indent=2, default=str)
logging.info(f"laporan tersimpan: {out_path}")

base = variants.get("baseline", {})
logging.info("=== RINGKASAN R-19 ===")
for g, v in variants.items():
    if "skipped" in v:
        logging.info(f"{g}: SKIP ({v['skipped']})")
        continue
    d_pf = v["oos_pf"] - base.get("oos_pf", 0.0)
    d_n = v["oos_trades"] - base.get("oos_trades", 0)
    logging.info(f"{g}: OOS n={v['oos_trades']} ({d_n:+d}) PF={v['oos_pf']:.2f} ({d_pf:+.2f}) "
                 f"passes={v['oos_passes']}/4 stress2x={v['stress_pf_2x']:.2f} mc={v['mc_prob']:.0%}")
