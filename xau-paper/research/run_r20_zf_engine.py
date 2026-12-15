"""R-20: ZF Engine Audit -- mesin XAUUSD-ZF (V16.4-XAU) vs mesin produksi.

Pertanyaan riset: apakah mesin ZF (drift ternormalisasi ATR, indeks kerapuhan
ZF_xau, OU snap-back, turunan kedua kausal EMA5, setup ZF_SNAPBACK) benar-benar
lebih baik dari mesin produksi evaluate_bar_pair_arrays pada data OOS?

METODOLOGI (identik R-15/R-17/R-19):
- Data HARGA ASLI Dukascopy (H1 entry, H4 HTF), keyless, 5 tahun.
- WF 4-fold: parameter (threshold, sl_mult, tp_mult) dipilih per-fold HANYA dari
  in-sample; OOS di-stitch. Kedua mesin diuji di fold & grid yang SAMA PERSIS.
- Mesin ZF diuji APA ADANYA (termasuk gerbang makro kausal bawaannya dgn data
  DFII10 FRED + DXY yfinance yang tersedia; fail-open jujur bila data kurang).
- SEMUA varian dilaporkan (anti multiple-testing cherry-picking).

Vonis layak-klaim ZF menggantikan produksi: OOS n >= 40, PF stitched > baseline,
TIDAK ditopang 1 fold, stress2x >= 1.0. Output: xau-paper/reports/R20_ZF_ENGINE.json
"""

from __future__ import annotations

import json
import logging
import os
import sys
from datetime import datetime
from typing import List, Optional, Tuple

import numpy as np
import pandas as pd

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO = os.path.dirname(os.path.dirname(_HERE))
sys.path.insert(0, _REPO)
sys.path.insert(0, _HERE)

import bot  # noqa: E402
import filter_parity_lib as fpl  # noqa: E402
import zf_engine_lib as zfl  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

DATA_DIR = os.path.join(os.path.dirname(_HERE), "data")
REPORTS = os.path.join(os.path.dirname(_HERE), "reports")
os.makedirs(REPORTS, exist_ok=True)
DFII10_CSV = os.path.join(DATA_DIR, "dfii10_daily.csv")

MODE, INST = "SWING", "XAUUSD"
TF = bot.TIMEFRAMES[MODE]
THRESHOLDS = (66, 70, 74)
SL_GRID = (2.0, 2.3, 2.6)
TP_GRID = (3.0, 3.8, 4.8, 6.0)

# Namespace bot utk mesin ZF (riset saja; bot TIDAK diubah)
zfl.set_bot_namespace({
    "GLOBAL": bot.GLOBAL,
    "spike_ok_arr": bot.spike_ok_arr,
    "detect_regime_vals": bot.detect_regime_vals,
    "_fresh_bos_bars_ago_v4": bot._fresh_bos_bars_ago_v4,
    "compute_indicators": bot.compute_indicators,
    "_to_epoch_sec": bot._to_epoch_sec,
})


# ---------------------------------------------------------------- data
def load_parquet(path: str) -> pd.DataFrame:
    df = pd.read_parquet(path)
    df = df.set_index("ts")
    df.index = pd.DatetimeIndex(df.index).tz_convert("UTC")
    df = df.rename(columns={c: c.capitalize() for c in df.columns})
    return df[["Open", "High", "Low", "Close", "Volume"]].sort_index()


def fetch_dfii10() -> list:
    if os.path.exists(DFII10_CSV):
        with open(DFII10_CSV) as f:
            return fpl.dfii10_build_series(f.read())
    return []


# ---------------------------------------------------------------- persiapan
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
ent_dts: List[datetime] = [ts.to_pydatetime() for ts in df_ent_i.index]
n_ent = len(df_ent_i)
usable = n_ent - 80

FOLDS = [
    (80 + int(usable * 0.500), 80 + int(usable * 0.625)),
    (80 + int(usable * 0.625), 80 + int(usable * 0.750)),
    (80 + int(usable * 0.750), 80 + int(usable * 0.875)),
    (80 + int(usable * 0.875), n_ent),
]

# Data makro utk mesin ZF (kausal; jujur bila tidak tersedia)
dfii_rows = fetch_dfii10()
dxy_df = None
dxy_src = "tidak-tersedia"
try:
    _dxy_raw = bot.fetch_yf("DX-Y.NYB", "1h", "730d", 40)
    if _dxy_raw is not None and len(_dxy_raw) >= 40:
        dxy_df = _dxy_raw
        dxy_src = f"yfinance DX-Y.NYB 1h ({len(_dxy_raw)} bar, cakupan parsial 2 th)"
        logging.info(f"DXY 1h: {len(_dxy_raw)} bar")
except Exception as e:  # pragma: no cover - network
    logging.warning(f"DXY fetch gagal ({e}) -> gerbang makro DXY ZF skip (jujur)")
if dfii_rows:
    logging.info(f"DFII10: {len(dfii_rows)} obs (cache CSV)")
else:
    logging.info("DFII10: tidak tersedia -> gerbang makro DFII10 ZF skip (jujur)")
macro_arrays = zfl.build_causal_macro_arrays(
    ent_close_ts, ent_dts, dfii_rows=dfii_rows or None, dxy_df=dxy_df
)
m_dfii, m_dt, m_dz, m_dr = macro_arrays["dfii_delta"], macro_arrays["dxy_trend"], macro_arrays["dxy_z"], macro_arrays["dxy_rsi"]

zf_a = zfl.compute_zf_xau_arrays(ent_a, mode=MODE, live_spread_pts=None,
                                 base_spread_pts=float(bot.GLOBAL["spread_pts"].get(INST, 0.35)))


def macro_ctx_at(i: int) -> dict:
    return {
        "dfii_delta": float(m_dfii[i]) if m_dfii is not None else None,
        "dxy_trend": int(m_dt[i]) if m_dt is not None else None,
        "dxy_z": float(m_dz[i]) if m_dz is not None else None,
        "dxy_rsi": float(m_dr[i]) if m_dr is not None else None,
    }


def precompute_engine(engine: str, th: int) -> List[Optional[Tuple[str, float]]]:
    cache: List[Optional[Tuple[str, float]]] = [None] * n_ent
    n_raw = 0
    for i in range(80, n_ent - 2):
        htf_idx = bot.align_htf_idx(htf_close_ts, float(ent_close_ts[i]))
        if htf_idx < 80:
            continue
        if engine == "zf":
            res, _ = zfl.evaluate_xau_zf_pair(
                htf_a, htf_sh, htf_sl, htf_idx, ent_a, zf_a, i, th,
                live_spread_pts=None, macro_ctx=macro_ctx_at(i), compute_diag=False,
            )
        else:
            res, _ = bot.evaluate_bar_pair_arrays(
                htf_a, htf_sh, htf_sl, htf_idx, ent_a, i, th, instrument=INST, compute_diag=False
            )
        if res is not None:
            cache[i] = (res[0], float(res[4]["atr"]))
            n_raw += 1
    logging.info(f"  [{engine}] threshold {th}: {n_raw} sinyal")
    return cache


def precompute_all(engine: str) -> dict:
    return {th: precompute_engine(engine, th) for th in THRESHOLDS}


# ---------------------------------------------------------------- WF harness (identik R-19)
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


# ---------------------------------------------------------------- eksekusi
variants = {}
raw_totals: dict = {}
for engine in ("baseline", "zf"):
    logging.info(f"=== mesin {engine} ===")
    caches = precompute_all(engine)
    raw_totals[engine] = sum(sum(1 for s in c if s is not None) for c in caches.values())
    variants[engine] = run_variant(caches)
    logging.info(f"{engine}: OOS n={variants[engine]['oos_trades']} PF={variants[engine]['oos_pf']} "
                 f"passes={variants[engine]['oos_passes']}/4 raw_sinyal={raw_totals[engine]}")

report = {
    "riset": "R-20 ZF Engine Audit (mesin XAUUSD-ZF V16.4 vs mesin produksi)",
    "data": f"Dukascopy XAUUSD H1 ({n_ent} bar) + H4, 5 tahun; makro ZF: DFII10 ({len(dfii_rows)} obs), DXY: {dxy_src}",
    "metode": "WF 4-fold stitched OOS, parameter dipilih per-fold dari in-sample; kedua mesin di fold & grid identik",
    "raw_sinyal_per_mesin": raw_totals,
    "variants": variants,
    "catatan": ("Vonis layak-klaim ZF menggantikan produksi: OOS n>=40, PF stitched > baseline, "
                "tidak ditopang 1 fold, stress2x >= 1.0. DXY cakupan parsial 2 th (dilaporkan jujur). "
                "Modul ZF TIDAK dipasang ke bot.py (monkeypatch ditolak, RN-021); integrasi produksi "
                "hanya jika bukti OOS memenuhi syarat + keputusan pemilik."),
}
out_path = os.path.join(REPORTS, "R20_ZF_ENGINE.json")
with open(out_path, "w") as f:
    json.dump(report, f, indent=2, default=str)
logging.info(f"laporan tersimpan: {out_path}")

base = variants["baseline"]
zf = variants["zf"]
logging.info("=== RINGKASAN R-20 ===")
for g, v in variants.items():
    logging.info(f"{g}: OOS n={v['oos_trades']} PF={v['oos_pf']:.2f} passes={v['oos_passes']}/4 "
                 f"stress2x={v['stress_pf_2x']:.2f} mc={v['mc_prob']:.0%} full_pf={v['full_pf']:.2f}")
logging.info(f"delta ZF vs baseline: n {zf['oos_trades'] - base['oos_trades']:+d}, "
             f"PF {zf['oos_pf'] - base['oos_pf']:+.2f}, passes {zf['oos_passes']}/4 vs {base['oos_passes']}/4")
