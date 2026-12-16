"""R-35 — Eksplorasi NONLINEAR VIX momentum (near-miss R-34) utk kandidat
modifier FUND-1 / SIRINE. Keyless 100% (Yahoo).

Latar R-34: Δ20(^VIX) -> fwd20d IC +0.066, 5/5 fold konsisten, TAPI kuintil
non-monotonik = pola nonlinear, bukan linear. R-35 menguji bentuk-bentuk
nonlinear eksplisit dengan validasi stabilitas antar-fold (bukan gerbang linear):

  (a) Profil kuintil: stabilkah pola non-monotoniknya antar 5 fold
      (korelasi Spearman antar-profil fold + tanda Q5-Q1 konsisten)?
  2 (b) Ekor biner: fear-spike (Δ20 VIX > kuantil-80 dari distribusinya sendiri,
      dihitung point-in-time expanding) -> mean fwd & hit-rate per fold.
  (c) Interaksi level: momentum naik/turun x level VIX di atas/bawah median
      expanding-nya — matriks kondisional 2x2 per fold.

Gerbang nonlinear (jujur, lebih ketat dari linear utk klaim modifier):
  LOLOS-modifier hanya jika kondisi terpilih konsisten (tanda & magnitudo >= 20 bps)
  di >= 4/5 fold DAN hit-rate >= 0.55. Klaim maksimal: modifier informasional
  (bukan komponen linear FUND-1, bukan sinyal).

Output: xau-paper/reports/R35_VIX_NONLINEAR.json
"""
import datetime
import json
import math
import os
import sys
import time
import urllib.request

import numpy as np
import pandas as pd

OUT_PATH = "xau-paper/reports/R35_VIX_NONLINEAR.json"
TARGETS = (10, 20)
Z_WINDOW = 252
N_FOLDS = 5
TAIL_Q = 0.80
MIN_MEAN_BPS = 20.0
MIN_HIT = 0.55


def yahoo_close(symbol: str, years: int = 13) -> pd.Series:
    p1 = int(time.time()) - years * 365 * 86400
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
           f"?period1={p1}&period2={int(time.time())}&interval=1d")
    d = json.load(urllib.request.urlopen(urllib.request.Request(
        url, headers={"User-Agent": "Mozilla/5.0 (R35)"}), timeout=90))
    res = d["chart"]["result"][0]
    ts = res["timestamp"]
    cl = res["indicators"]["quote"][0]["close"]
    s = pd.Series({datetime.datetime.fromtimestamp(t, datetime.timezone.utc).date().isoformat(): c
                   for t, c in zip(ts, cl) if c}, dtype=float)
    s.index = pd.to_datetime(s.index)
    return s.sort_index()


def rolling_z(s: pd.Series, window: int = Z_WINDOW) -> pd.Series:
    mean_prev = s.rolling(window).mean().shift(1)
    std_prev = s.rolling(window).std().shift(1)
    z = (s - mean_prev) / std_prev.replace(0.0, math.nan)
    return (z / 2.0).clip(-1.0, 1.0)


def expanding_q(s: pd.Series, q: float, min_periods: int = 252) -> pd.Series:
    """Kuantil expanding KAUASAL: hanya data <= t (shift(1))."""
    return s.expanding(min_periods=min_periods).quantile(q).shift(1)


def expanding_median(s: pd.Series, min_periods: int = 252) -> pd.Series:
    return s.expanding(min_periods=min_periods).median().shift(1)


def fold_stability(d: pd.DataFrame, col: str) -> dict:
    """Korelasi profil kuintil antar 5 fold time-spread + konsistensi tanda Q5-Q1."""
    profs = []
    idx = d.dropna().index
    for i in range(N_FOLDS):
        ch = idx[i::N_FOLDS]
        sub = d.loc[ch]
        q = pd.qcut(sub[col], 5, labels=False, duplicates="drop")
        profs.append(sub.groupby(q)["r"].mean().values)
    qs = min(len(p) for p in profs)
    profs = [p[:qs] for p in profs]
    corr = []
    for i in range(N_FOLDS):
        for j in range(i + 1, N_FOLDS):
            a, b = pd.Series(profs[i]).rank(), pd.Series(profs[j]).rank()
            c = a.corr(b)
            if not math.isnan(c):
                corr.append(c)
    q5q1_signs = [1 if (p[-1] - p[0]) > 0 else (-1 if (p[-1] - p[0]) < 0 else 0)
                  for p in profs]
    dom = max(set(q5q1_signs), key=q5q1_signs.count)
    return {"fold_profile_corr_mean": round(float(np.mean(corr)), 3) if corr else None,
            "q5_minus_q1_signs": q5q1_signs,
            "q5q1_dominant_consistency": f"{q5q1_signs.count(dom)}/{N_FOLDS}"}


def binary_tail(d: pd.DataFrame, thr: pd.Series) -> dict:
    """Fear-spike biner: f > thr (thr kausal expanding). Per fold + gabungan."""
    thr = thr.reindex(d.index)
    m = pd.DataFrame({"f": d["f"], "r": d["r"], "spike": (d["f"] > thr)}).dropna()
    per_fold, signs, means, hits = [], [], [], []
    idx = m.index
    for i in range(N_FOLDS):
        sub = m.loc[idx[i::N_FOLDS]]
        s = sub[sub["spike"]]["r"]
        if len(s) < 10:
            continue
        mean_bps = float(s.mean()) * 1e4
        hit = float((s > 0).mean())
        per_fold.append({"n": int(len(s)), "mean_bps": round(mean_bps, 1),
                         "hitrate": round(hit, 3)})
        signs.append(1 if mean_bps > 0 else -1)
        means.append(mean_bps)
        hits.append(hit)
    allspike = m[m["spike"]]["r"]
    dom = max(set(signs), key=signs.count) if signs else 0
    ok = (signs.count(dom) >= 4 and all(x >= MIN_MEAN_BPS for x in means)
          and all(h >= MIN_HIT for h in hits)) if signs else False
    return {"n_spike_total": int(len(allspike)),
            "mean_fwd_bps_all": round(float(allspike.mean()) * 1e4, 1) if len(allspike) else None,
            "hitrate_all": round(float((allspike > 0).mean()), 3) if len(allspike) else None,
            "per_fold": per_fold, "fold_signs": signs,
            "modifier_pass": bool(ok)}


def level_interaction(d: pd.DataFrame, med: pd.Series) -> dict:
    """Matriks 2x2: momentum sign x level VIX (median expanding kausal)."""
    med = med.reindex(d.index)
    m = pd.DataFrame({"f": d["f"], "r": d["r"], "hi": (d["lvl"] > med)}).dropna()
    m["up"] = m["f"] > 0
    cells = {}
    for hi in (True, False):
        for up in (True, False):
            sub = m[(m["hi"] == hi) & (m["up"] == up)]["r"]
            cells[f"lvl{'HI' if hi else 'LO'}_mom{'UP' if up else 'DOWN'}"] = {
                "n": int(len(sub)),
                "mean_fwd_bps": round(float(sub.mean()) * 1e4, 1) if len(sub) else None,
                "hitrate": round(float((sub > 0).mean()), 3) if len(sub) else None}
    return cells


def main() -> int:
    print("Mengunduh data Yahoo (keyless, 13 thn)...")
    gc = yahoo_close("GC=F")
    vix = yahoo_close("^VIX")
    df = pd.DataFrame({"gc": gc, "vix": vix}).dropna()
    print(f"Sampel: {len(df)} hari ({df.index.min().date()} -> {df.index.max().date()})")

    mom = df["vix"].diff(20)
    lvl_z = rolling_z(df["vix"])
    results = {"sample": {"n": int(len(df)), "start": str(df.index.min().date()),
                          "end": str(df.index.max().date()),
                          "factor": "dVIX20 (+level z-252)",
                          "gate": f"nonlinear-modifier: konsisten >=4/5 fold, mean>= {MIN_MEAN_BPS} bps, hit>= {MIN_HIT}"},
               "targets": {}}

    for h in TARGETS:
        fwd = pd.Series(np.log(df["gc"].shift(-h) / df["gc"]), index=df.index)
        d = pd.DataFrame({"f": mom, "lvl": lvl_z, "r": fwd})
        d = d[d.index >= d.index[0] + pd.Timedelta(days=400)]  # area expanding valid
        print(f"\n=== fwd{h}d ===")
        res = {
            "a_quintile_stability": fold_stability(d, "f"),
            "b_fear_spike_tail": binary_tail(d, expanding_q(mom, TAIL_Q)),
            "c_level_interaction": level_interaction(d, expanding_median(lvl_z)),
        }
        results["targets"][f"fwd{h}d"] = res
        st = res["a_quintile_stability"]
        bt = res["b_fear_spike_tail"]
        print(f"(a) profil kuintil antar-fold: corr {st['fold_profile_corr_mean']} | "
              f"Q5-Q1 {st['q5_minus_q1_signs']} ({st['q5q1_dominant_consistency']})")
        print(f"(b) fear-spike (>{int(TAIL_Q*100)}% expanding): n {bt['n_spike_total']} | "
              f"mean {bt['mean_fwd_bps_all']} bps | hit {bt['hitrate_all']} | "
              f"per-fold {bt['per_fold']} -> "
              f"{'LOLOS-modifier' if bt['modifier_pass'] else 'gugur'}")
        for k, v in res["c_level_interaction"].items():
            print(f"(c) {k}: n {v['n']} mean {v['mean_fwd_bps']} hit {v['hitrate']}")

    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8") as fh:
        json.dump(results, fh, indent=1)
    print(f"\nLaporan: {OUT_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
