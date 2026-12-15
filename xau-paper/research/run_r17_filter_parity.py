"""R-17: Filter Parity Audit -- apakah 5 filter live-only benar-benar menaikkan PF?

Pertanyaan riset (audit eksternal v4.9.11 Bagian 2 #3.3): gerbang 5-layer, DXY 1h,
dan DFII10 dijalankan HANYA di live (evaluate_signal), tidak pernah diuji di
backtest. Tanpa bukti empiris, kita tidak tahu apakah filter menaikkan PF atau
hanya membuang sinyal bagus.

METODOLOGI (identik run_r15_cot_filter / run_calibration produksi):
- Data HARGA ASLI Dukascopy (H1 entry, H4 HTF), keyless, 5 tahun.
- WF 4-fold: parameter (threshold, sl_mult, tp_mult) dipilih per-fold HANYA dari
  in-sample, diuji di OOS fold berikutnya; hasil OOS di-stitch.
- Sinyal mentah direproduksi dgn evaluate_bar_pair_arrays produksi (kausal).
- Gerbang live-only direplay point-in-time via filter_parity_lib (mirror aturan
  evaluate_signal v4.9.12), lalu sinyal yang diveto dihapus SEBELUM backtest.
- Varian: baseline (tanpa gerbang), G_5layer, G_dfii10, G_dxy, G_all.
  Hasil SEMUA varian dilaporkan (anti multiple-testing cherry-picking).

Vonis layak-klaim: OOS n >= 40, PF stitched >= baseline, TIDAK ditopang 1 fold.
Output: xau-paper/reports/R17_FILTER_PARITY.json
"""

from __future__ import annotations

import json
import logging
import os
import sys
import urllib.request
from datetime import datetime

import numpy as np
import pandas as pd

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO = os.path.dirname(os.path.dirname(_HERE))
sys.path.insert(0, _REPO)
sys.path.insert(0, _HERE)

import bot  # noqa: E402
import filter_parity_lib as fpl  # noqa: E402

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


# ---------------------------------------------------------------- data
def load_parquet(path: str) -> pd.DataFrame:
    df = pd.read_parquet(path)
    df = df.set_index("ts")
    df.index = pd.DatetimeIndex(df.index).tz_convert("UTC")
    df = df.rename(columns={c: c.capitalize() for c in df.columns})
    return df[["Open", "High", "Low", "Close", "Volume"]].sort_index()


def fetch_dfii10() -> list:
    """FRED DFII10 daily (keyless). Cache CSV; jujur bila gagal -> gerbang skip."""
    if os.path.exists(DFII10_CSV):
        with open(DFII10_CSV) as f:
            return fpl.dfii10_build_series(f.read())
    url = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DFII10"
    req = urllib.request.Request(url, headers={"User-Agent": "sentinel-research/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            text = r.read().decode()
    except Exception as e:  # pragma: no cover - network
        logging.warning(f"DFII10 fetch gagal ({e}) -> gerbang G_dfii10 dilewati (jujur)")
        return []
    with open(DFII10_CSV, "w") as f:
        f.write(text)
    return fpl.dfii10_build_series(text)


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
ent_dts = [ts.to_pydatetime() for ts in df_ent_i.index]
n_ent = len(df_ent_i)
usable = n_ent - 80

FOLDS = [
    (80 + int(usable * 0.500), 80 + int(usable * 0.625)),
    (80 + int(usable * 0.625), 80 + int(usable * 0.750)),
    (80 + int(usable * 0.750), 80 + int(usable * 0.875)),
    (80 + int(usable * 0.875), n_ent),
]

# ---------------------------------------------------------------- sinyal mentah (dgn score & setup)
logging.info("precompute sinyal SWING (threshold 66/70/74, dgn score+setup) ...")
raw_caches: dict = {}
for th in THRESHOLDS:
    cache: list = [None] * n_ent
    n_raw = 0
    for i in range(80, n_ent - 2):
        htf_idx = bot.align_htf_idx(htf_close_ts, float(ent_close_ts[i]))
        if htf_idx < 80:
            continue
        bar_dt = ent_dts[i + 1]
        if not bot.market_open(INST, bar_dt, for_monitoring=False, mode=MODE):
            continue
        if bot.rollover_blackout(INST, bar_dt):
            continue
        res, _ = bot.evaluate_bar_pair_arrays(
            htf_a, htf_sh, htf_sl, htf_idx, ent_a, i, th, instrument=INST, compute_diag=False
        )
        if res is not None:
            cache[i] = (res[0], int(res[1]), res[3], float(res[4]["atr"]))  # (direction, score, setup, atr)
            n_raw += 1
    raw_caches[th] = cache
    logging.info(f"threshold {th}: {n_raw} sinyal mentah")

sig_idx = sorted({i for th in THRESHOLDS for i, s in enumerate(raw_caches[th]) if s is not None})
logging.info(f"bar sinyal unik: {len(sig_idx)}")


def th_of(i: int) -> int:
    for th in THRESHOLDS:
        if raw_caches[th][i] is not None:
            return th
    return 70


# ---------------------------------------------------------------- gerbang point-in-time
logging.info("replay gerbang live-only (point-in-time) ...")
dfii10 = fetch_dfii10()
if dfii10:
    logging.info(f"DFII10: {len(dfii10)} observasi ({dfii10[0][0]} .. {dfii10[-1][0]})")
else:
    logging.info("DFII10: TIDAK TERSEDIA -> gerbang G_dfii10 dilewati (jujur)")

dxy_i = None
dxy_src = "tidak-tersedia"
try:
    _dxy_raw = bot.fetch_yf("DX-Y.NYB", "1h", "730d", 40)
    if _dxy_raw is not None and len(_dxy_raw) >= 40:
        dxy_i = bot.compute_indicators(_dxy_raw)
        dxy_src = "yfinance DX-Y.NYB 1h (730d, cakupan parsial)"
        logging.info(f"DXY 1h: {len(dxy_i)} bar (cakupan parsial 2 th terakhir -- dilaporkan jujur)")
    else:
        logging.info("DXY 1h: data kurang -> gerbang G_dxy dilewati (jujur)")
except Exception as e:  # pragma: no cover - network
    logging.warning(f"DXY fetch gagal ({e}) -> gerbang G_dxy dilewati (jujur)")

_5l_cache: dict = {}


def five_layer_veto_at(i: int, direction: str, setup: str):
    """Verdict 5-layer point-in-time pada bar sinyal i (analyze di-cache per bar)."""
    if i not in _5l_cache:
        htf_sl_df = fpl.htf_slice_closed(df_htf_i, float(ent_close_ts[i]), TF["htf_sec"])
        ent_sl_df = fpl.ent_slice_closed(df_ent_i, i)
        if len(htf_sl_df) < 30 or len(ent_sl_df) < 30:
            _5l_cache[i] = {"verdict": "LEWATI (NO TRADE)", "struktur": "DATA_KURANG",
                            "bias": None, "ruang_atr": 1.0}
        else:
            _5l_cache[i] = bot.analyze_xau_5layer_df(htf_sl_df, ent_sl_df, MODE,
                                                     spread_pts=0.35, news_active=False)
    r = _5l_cache[i]
    if r.get("struktur") == "CHOPPY" or r.get("verdict") == "LEWATI (NO TRADE)":
        return True, "5L_choppy"
    if (direction == "BUY" and r.get("bias") == "BEARISH") or (
        direction == "SELL" and r.get("bias") == "BULLISH"
    ):
        return True, "5L_bias"
    if setup == "BREAKOUT" and float(r.get("ruang_atr", 1.0)) < fpl.FIVE_LAYER_MIN_RUANG:
        return True, "5L_ruang"
    return False, ""


def dxy_imp_at(i: int):
    if dxy_i is None:
        return None
    pos = int(dxy_i.index.searchsorted(pd.Timestamp(float(ent_open_ts[i]), unit="s", tz="UTC"), side="right"))
    if pos < 40:
        return None
    return fpl.dxy_impulse_row(dxy_i.iloc[pos - 1])


veto_counts = {"G_5layer": 0, "G_dfii10": 0, "G_dxy": 0}
dxy_cov = dfii_cov = 0


def gate_fn(gate: str):
    def _v(i: int, s) -> bool:
        global dxy_cov, dfii_cov
        direction, score, setup, _atr = s
        th = th_of(i)
        if gate in ("G_5layer", "G_all"):
            v, _r = five_layer_veto_at(i, direction, setup)
            if v:
                veto_counts["G_5layer"] += 1
                return True
        if gate in ("G_dfii10", "G_all") and dfii10:
            delta = fpl.dfii10_delta_at(dfii10, ent_dts[i])
            if delta is not None:
                dfii_cov += 1
            if fpl.dfii10_veto(direction, score, th, delta):
                veto_counts["G_dfii10"] += 1
                return True
        if gate in ("G_dxy", "G_all") and dxy_i is not None:
            imp = dxy_imp_at(i)
            if imp is not None:
                dxy_cov += 1
            if fpl.dxy_veto(direction, score, th, setup, imp):
                veto_counts["G_dxy"] += 1
                return True
        return False
    return _v


def build_variant_caches(gate: str) -> dict:
    vf = gate_fn(gate) if gate != "baseline" else (lambda i, s: False)
    out = {}
    for th in THRESHOLDS:
        c = []
        for i, s in enumerate(raw_caches[th]):
            if s is None:
                c.append(None)
            elif vf(i, s):
                c.append(None)  # sinyal diveto -> dihapus SEBELUM backtest
            else:
                c.append((s[0], s[3]))  # format cache produksi: (direction, atr)
        out[th] = c
    return out


# ---------------------------------------------------------------- WF harness (identik R-15)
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


variants = {}
for gate in ("baseline", "G_5layer", "G_dfii10", "G_dxy", "G_all"):
    if gate == "G_dfii10" and not dfii10:
        variants[gate] = {"skipped": "data DFII10 tidak tersedia"}
        continue
    if gate == "G_dxy" and dxy_i is None:
        variants[gate] = {"skipped": "data DXY tidak tersedia"}
        continue
    logging.info(f"=== varian {gate} ===")
    variants[gate] = run_variant(build_variant_caches(gate))
    logging.info(f"{gate}: OOS n={variants[gate]['oos_trades']} PF={variants[gate]['oos_pf']} passes={variants[gate]['oos_passes']}/4")

report = {
    "riset": "R-17 Filter Parity Audit (gerbang live-only vs backtest)",
    "data": f"Dukascopy XAUUSD H1 ({n_ent} bar) + H4; DFII10 FRED daily ({len(dfii10)} obs); DXY: {dxy_src}",
    "metode": "WF 4-fold stitched OOS, parameter dipilih per-fold dari in-sample (identik run_calibration)",
    "cakupan_gerbang": {"dfii10_bar_tercakup": dfii_cov, "dxy_bar_tercakup": dxy_cov, "sinyal_unik": len(sig_idx)},
    "veto_counts": veto_counts,
    "variants": variants,
    "catatan": ("Vonis layak-klaim: OOS n>=40, PF stitched >= baseline, tidak ditopang 1 fold. "
                "DXY hanya cakupan 2 th terakhir (parsial, dilaporkan jujur). "
                "Gerbang BTC 1h (ETHUSD) di luar lingkup riset ini (ETHUSD nonaktif kalibrasi)."),
}
out_path = os.path.join(REPORTS, "R17_FILTER_PARITY.json")
with open(out_path, "w") as f:
    json.dump(report, f, indent=2, default=str)
logging.info(f"laporan tersimpan: {out_path}")

base = variants.get("baseline", {})
logging.info("=== RINGKASAN R-17 ===")
for g, v in variants.items():
    if "skipped" in v:
        logging.info(f"{g}: SKIP ({v['skipped']})")
    else:
        d_pf = v["oos_pf"] - base.get("oos_pf", 0.0)
        d_n = v["oos_trades"] - base.get("oos_trades", 0)
        logging.info(f"{g}: OOS n={v['oos_trades']} ({d_n:+d}) PF={v['oos_pf']:.2f} ({d_pf:+.2f}) passes={v['oos_passes']}/4 stress2x={v['stress_pf_2x']:.2f} mc={v['mc_prob']:.0%}")
