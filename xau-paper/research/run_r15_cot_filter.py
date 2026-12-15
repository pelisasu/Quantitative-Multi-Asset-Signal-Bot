"""R-15: Filter bias mingguan COT CFTC (posisi komersial & spekulan) untuk XAUUSD.

Sumber data KEYLESS: Socrata API resmi CFTC (publicreporting.cftc.gov, dataset
futures-only 6dca-aqww), kontrak emas CMX 088691. Tanpa API key, tanpa kredensial.

DISIPLIN POINT-IN-TIME (guardrail #1):
- report_date = Selasa (posisi per Selasa). Rilis resmi Jumat 15:30 ET; jika
  libur, rilis mundur maksimal Senin. Agar TIDAK PERNAH lebih awal dari rilis,
  nilai laporan baru dianggap tersedia efektif = report_date + 7 hari
  (Selasa 00:00 UTC berikutnya). Asumsi fail-safe: paling telat, tidak pernah
  lebih cepat.
- z-score 52 minggu dihitung hanya dari laporan SEBELUM laporan berjalan
  (shift(1).rolling(52)) — tanpa look-ahead.
- Gerbang diterapkan pada bar entry H1: nilai COT yang dipakai adalah laporan
  efektif terakhir yang tersedia SEBELUM timestamp bar.

METODOLOGI identik run_calibration()/R-12: mesin kalibrasi bot sendiri
(precompute_signals_for_threshold -> backtest_mtf_fast), WF 4-fold, OOS
stitched, Stress 2x pada OOS, Monte Carlo pada OOS (in-sample dilarang).
Dua varian gerbang pre-registered (jujur dites keduanya, dilaporkan apa adanya):
- G_spec : veto anti-kemasaan spekulan  (BUY diblok jika spec_z >= +1.5,
           SELL diblok jika spec_z <= -1.5)
- G_comm : veto ekstrem komersial       (BUY diblok jika comm_z <= -1.5,
           SELL diblok jika comm_z >= +1.5)
Baseline (tanpa gerbang) ikut selalu dijalankan sebagai pembanding.

Catatan multiple-testing: 3 konfigurasi diuji (baseline + 2 gerbang). Hasil
dilaporkan SEMUA; klaim hanya layak jika OOS n >= 40, PF stitched >= baseline,
dan tidak hanya ditopang 1 fold.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import urllib.request
from datetime import datetime, timedelta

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

COT_CSV = os.path.join(DATA_DIR, "cot_gold_088691_futonly.csv")
SOCRATA = "https://publicreporting.cftc.gov/resource/6dca-aqww.json"
COLUMNS = [
    "report_date_as_yyyy_mm_dd",
    "open_interest_all",
    "comm_positions_long_all", "comm_positions_short_all",
    "noncomm_positions_long_all", "noncomm_positions_short_all",
]


# ---------------------------------------------------------------- COT data (keyless)
def fetch_cot_gold(force: bool = False) -> pd.DataFrame:
    if os.path.exists(COT_CSV) and not force:
        df = pd.read_csv(COT_CSV, parse_dates=["report_date"])
        logging.info(f"COT cache: {len(df)} laporan ({df.report_date.min().date()} .. {df.report_date.max().date()})")
        return df
    rows, offset, limit = [], 0, 5000
    while True:
        url = (
            f"{SOCRATA}?$limit={limit}&$offset={offset}"
            "&cftc_contract_market_code=088691&futonly_or_combined=FutOnly"
            "&$select=" + ",".join(COLUMNS) +
            "&$order=report_date_as_yyyy_mm_dd%20ASC"
        )
        req = urllib.request.Request(url, headers={"User-Agent": "sentinel-research/1.0"})
        with urllib.request.urlopen(req, timeout=60) as r:
            batch = json.load(r)
        if not batch:
            break
        rows.extend(batch)
        offset += limit
        if len(batch) < limit:
            break
    df = pd.DataFrame(rows)
    df = df.rename(columns={"report_date_as_yyyy_mm_dd": "report_date"})
    for c in COLUMNS[1:]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df["report_date"] = pd.to_datetime(df["report_date"]).dt.tz_localize(None)
    df = df.dropna(subset=COLUMNS[1:]).drop_duplicates("report_date").sort_values("report_date").reset_index(drop=True)
    df.to_csv(COT_CSV, index=False)
    logging.info(f"COT diunduh: {len(df)} laporan ({df.report_date.min().date()} .. {df.report_date.max().date()})")
    return df


def cot_regime_series(cot: pd.DataFrame) -> pd.DataFrame:
    """Bangun seri regime mingguan point-in-time, indexed by effective_ts."""
    df = cot.copy()
    oi = df["open_interest_all"].replace(0, np.nan)
    df["comm_net_norm"] = (df["comm_positions_long_all"] - df["comm_positions_short_all"]) / oi
    df["spec_net_norm"] = (df["noncomm_positions_long_all"] - df["noncomm_positions_short_all"]) / oi
    # z52 kausal: statistik dari 52 laporan SEBELUM laporan berjalan
    for col in ("comm_net_norm", "spec_net_norm"):
        prev_mean = df[col].shift(1).rolling(52, min_periods=52).mean()
        prev_std = df[col].shift(1).rolling(52, min_periods=52).std(ddof=0)
        df[col + "_z52"] = (df[col] - prev_mean) / prev_std.replace(0.0, np.nan)
    # efektif tersedia Selasa 00:00 UTC berikutnya (fail-safe vs rilis Jumat/Senin)
    df["effective_ts"] = (df["report_date"] + timedelta(days=7)).dt.tz_localize("UTC")
    return df[["effective_ts", "comm_net_norm_z52", "spec_net_norm_z52"]].dropna().reset_index(drop=True)


def z_at(reg: pd.DataFrame, ts: pd.Timestamp) -> tuple[float, float]:
    """z (comm, spec) efektif terakhir SEBELUM ts. NaN bila belum ada (warmup)."""
    i = reg["effective_ts"].searchsorted(ts, side="right") - 1
    if i < 0:
        return (float("nan"), float("nan"))
    row = reg.iloc[i]
    return (float(row["comm_net_norm_z52"]), float(row["spec_net_norm_z52"]))


# ---------------------------------------------------------------- data harga (asli, keyless)
def load_parquet(path: str) -> pd.DataFrame:
    df = pd.read_parquet(path)
    df = df.set_index("ts")
    df.index = pd.DatetimeIndex(df.index).tz_convert("UTC")
    df = df.rename(columns={c: c.capitalize() for c in df.columns})
    return df[["Open", "High", "Low", "Close", "Volume"]].sort_index()


logging.info("memuat data Dukascopy ...")
h4 = load_parquet(os.path.join(DATA_DIR, "xauusd_h4.parquet"))
h1 = load_parquet(os.path.join(DATA_DIR, "xauusd_h1.parquet"))
df_ent = h1
df_htf = h4[h4.index >= (df_ent.index[0] - pd.Timedelta(days=60))]
logging.info(f"entry 1h: {len(df_ent)} bar ({df_ent.index[0]} .. {df_ent.index[-1]})")
logging.info(f"htf 4h: {len(df_htf)} bar")

MODE, INST = "SWING", "XAUUSD"
tf = bot.TIMEFRAMES[MODE]

# ---------------------------------------------------------------- persiapan indikator (mesin bot)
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
sl_grid = (2.0, 2.3, 2.6)
tp_grid = (3.0, 3.8, 4.8, 6.0)

# ---------------------------------------------------------------- Layer 1: event study COT
logging.info("Layer 1: event study forward return kondisional COT ...")
closes = df_ent["Close"]
reg = cot_regime_series(fetch_cot_gold())
reg = reg[reg["effective_ts"] >= df_ent.index[0]]
rows = []
for _, r in reg.iterrows():
    t0 = r["effective_ts"]
    if t0 >= df_ent.index[-1]:
        break
    base_i = closes.index.searchsorted(t0)
    if base_i >= len(closes):
        break
    px0 = float(closes.iloc[base_i])
    a0 = float(df_ent["atr14"].iloc[base_i])
    rec = {"effective_ts": t0, "comm_z": float(r["comm_net_norm_z52"]), "spec_z": float(r["spec_net_norm_z52"])}
    ok = True
    for lbl, days in (("fwd5d", 5), ("fwd10d", 10), ("fwd20d", 20)):
        j = closes.index.searchsorted(t0 + pd.Timedelta(days=days))
        if j >= len(closes):
            ok = False
            break
        rec[lbl + "_atr"] = (float(closes.iloc[j]) - px0) / a0
    if ok:
        rows.append(rec)
ev = pd.DataFrame(rows)
ev = ev.dropna(subset=["comm_z", "spec_z"])
ev["spec_q"] = pd.qcut(ev["spec_z"], 5, labels=False, duplicates="drop")
ev["comm_q"] = pd.qcut(ev["comm_z"], 5, labels=False, duplicates="drop")


def quintile_table(df: pd.DataFrame, qcol: str, val: str) -> dict:
    zcol = "spec_z" if qcol == "spec_q" else "comm_z"
    out = {}
    for q, g in df.groupby(qcol):
        out[f"Q{int(q) + 1}"] = {
            "n": int(len(g)), "median_atr": round(float(g[val].median()), 3),
            "mean_atr": round(float(g[val].mean()), 3), "wr": round(float((g[val] > 0).mean()), 3),
            "z_range": [round(float(g[zcol].min()), 2), round(float(g[zcol].max()), 2)],
        }
    return out


event_study = {
    "n_laporan": int(len(ev)),
    "rentang": f"{ev.effective_ts.min().date()} .. {ev.effective_ts.max().date()}",
    "spec_z_kuintil_fwd20d_atr": quintile_table(ev, "spec_q", "fwd20d_atr"),
    "comm_z_kuintil_fwd20d_atr": quintile_table(ev, "comm_q", "fwd20d_atr"),
    "spec_z_kuintil_fwd5d_atr": quintile_table(ev, "spec_q", "fwd5d_atr"),
    "corr_specz_fwd20d": round(float(ev["spec_z"].corr(ev["fwd20d_atr"])), 3),
    "corr_commz_fwd20d": round(float(ev["comm_z"].corr(ev["fwd20d_atr"])), 3),
}
logging.info(f"event study: n={len(ev)}, corr(spec_z, fwd20d)={event_study['corr_specz_fwd20d']}, corr(comm_z, fwd20d)={event_study['corr_commz_fwd20d']}")

# ---------------------------------------------------------------- Layer 2: WF gerbang di mesin bot
logging.info("precompute sinyal SWING (3 threshold) ...")
sig_caches = {
    th: bot.precompute_signals_for_threshold(
        htf_a, htf_sh, htf_sl, htf_close_ts, ent_a, ent_close_ts, ent_dts, INST, MODE, th
    )
    for th in (66, 70, 74)
}
for th, sc in sig_caches.items():
    logging.info(f"threshold {th}: {sum(1 for s in sc if s)} sinyal mentah")

# pre-lookup z per bar entry (sekali, point-in-time)
comm_z_arr = np.full(n_ent, np.nan)
spec_z_arr = np.full(n_ent, np.nan)
reg_eff = reg["effective_ts"].values
for i in range(n_ent):
    cz, sz = z_at(reg, df_ent.index[i])
    comm_z_arr[i], spec_z_arr[i] = cz, sz
n_cov = int(np.sum(~np.isnan(spec_z_arr)))
logging.info(f"cakupan COT di bar entry: {n_cov}/{n_ent} ({100.0 * n_cov / n_ent:.1f}%)")


def apply_gate(sc, gate: str):
    """Terapkan veto COT point-in-time pada sinyal cache (None = sinyal dihapus)."""
    out = []
    for i, s in enumerate(sc):
        if s is None:
            out.append(None)
            continue
        d = s[0]
        cz, sz = comm_z_arr[i], spec_z_arr[i]
        veto = False
        if gate == "G_spec" and not np.isnan(sz):
            veto = (d == "BUY" and sz >= 1.5) or (d == "SELL" and sz <= -1.5)
        elif gate == "G_comm" and not np.isnan(cz):
            veto = (d == "BUY" and cz <= -1.5) or (d == "SELL" and cz >= 1.5)
        out.append(None if veto else s)
    return out


gated_caches = {
    "baseline": sig_caches,
    "G_spec": {th: apply_gate(sig_caches[th], "G_spec") for th in sig_caches},
    "G_comm": {th: apply_gate(sig_caches[th], "G_comm") for th in sig_caches},
}
for name, gc in gated_caches.items():
    tot = sum(sum(1 for s in gc[th] if s) for th in gc)
    logging.info(f"{name}: total sinyal {tot}")


def run_variant(caches: dict) -> dict:
    oos_passes = 0
    stitched: list = []
    fold_rows = []
    latest_pick = (70, 2.3, 4.8)
    for is_end, oos_end in folds:
        best_is = None
        for th, sc in caches.items():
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
        oos_r = bot.backtest_mtf_fast(ent_a, ent_open_ts, caches[th], INST, MODE, slm, tpm, min_trades=1, start_idx=is_end, end_idx=oos_end)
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
    full_r = bot.backtest_mtf_fast(ent_a, ent_open_ts, caches[th], INST, MODE, slm, tpm, min_trades=8, start_idx=80, end_idx=n_ent)
    base_sp = float(bot.GLOBAL["spread_pts"][INST])
    base_sl = float(bot.GLOBAL["slippage_pts"][INST])
    stress: list = []
    try:
        bot.GLOBAL["spread_pts"][INST] = base_sp * 2.0
        bot.GLOBAL["slippage_pts"][INST] = base_sl * 2.0
        for is_end, oos_end in folds:
            sr = bot.backtest_mtf_fast(ent_a, ent_open_ts, caches[th], INST, MODE, slm, tpm, min_trades=1, start_idx=is_end, end_idx=oos_end)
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
        "oos": {"n": len(stitched), "pf": round(pf, 2), "fold_lulus": f"{oos_passes}/{len(folds)}"},
        "full": {"trades": full_r["trades"], "pf": round(full_r["profit_factor"], 2),
                 "wr": round(full_r["winrate"], 3), "max_dd": round(full_r["max_dd"], 3)},
        "stress2x_oos_pf": round(stress_pf, 2),
        "mc_prob": round(mc, 3),
    }


results = {}
for name, caches in gated_caches.items():
    logging.info(f"=== varian {name} ===")
    results[name] = run_variant(caches)
    logging.info(f"{name}: OOS n={results[name]['oos']['n']} pf={results[name]['oos']['pf']} fold={results[name]['oos']['fold_lulus']} full_pf={results[name]['full']['pf']} stress={results[name]['stress2x_oos_pf']} mc={results[name]['mc_prob']}")

base_oos = results["baseline"]["oos"]
verdict = {
    "G_spec": bool(
        results["G_spec"]["oos"]["n"] >= 40
        and results["G_spec"]["oos"]["pf"] > base_oos["pf"]
        and int(results["G_spec"]["oos"]["fold_lulus"].split("/")[0]) >= 2
    ),
    "G_comm": bool(
        results["G_comm"]["oos"]["n"] >= 40
        and results["G_comm"]["oos"]["pf"] > base_oos["pf"]
        and int(results["G_comm"]["oos"]["fold_lulus"].split("/")[0]) >= 2
    ),
}

result = {
    "riset": "R-15 filter mingguan COT CFTC (komersial & spekulan) XAUUSD",
    "sumber_cot": {"api": SOCRATA, "kontrak": "GOLD - COMMODITY EXCHANGE INC. (088691, CMX, futures-only)",
                    "keyless": True, "point_in_time": "efektif = report_date(Selasa) + 7 hari (fail-safe vs rilis Jumat/Senin)"},
    "data": {"sumber": "Dukascopy BID (asli, keyless)", "entry": "1h", "htf": "4h",
             "n_ent": int(n_ent), "rentang": f"{df_ent.index[0].date()} .. {df_ent.index[-1].date()}",
             "cakupan_cot_pct": round(100.0 * n_cov / n_ent, 1)},
    "layer1_event_study": event_study,
    "layer2_wf_gerbang": results,
    "vonis": {"G_spec": verdict["G_spec"], "G_comm": verdict["G_comm"],
               "baseline_oos": base_oos,
               "catatan_multiple_testing": "3 konfigurasi dites sekaligus (baseline + 2 gerbang pre-registered); "
               "klaim adopsi butuh OOS n>=40, PF > baseline, >=2 fold lulus — bukan pilih yang terbaik saja."},
    "catatan": "Gates identik run_calibration(); MC pada OOS stitched (in-sample dilarang); "
               "z52 kausal (shift 1); veto diterapkan point-in-time per bar entry.",
}

out_json = os.path.join(REPORTS, "R15_COT_FILTER.json")
with open(out_json, "w", encoding="utf-8") as f:
    json.dump(result, f, ensure_ascii=False, indent=2)

print("\n===== R-15 COT FILTER (SWING H4->H1 XAUUSD) =====")
print(f"Event study : n={event_study['n_laporan']} corr(spec_z,fwd20d)={event_study['corr_specz_fwd20d']} corr(comm_z,fwd20d)={event_study['corr_commz_fwd20d']}")
for name in ("baseline", "G_spec", "G_comm"):
    r = results[name]
    print(f"{name:9s}: OOS n={r['oos']['n']:3d} PF={r['oos']['pf']:.2f} fold={r['oos']['fold_lulus']} | full PF={r['full']['pf']:.2f} | stress2x={r['stress2x_oos_pf']:.2f} MC={r['mc_prob']:.0%}")
print(f"Vonis      : G_spec={verdict['G_spec']} G_comm={verdict['G_comm']}")
print(f"Hasil JSON : {out_json}")
