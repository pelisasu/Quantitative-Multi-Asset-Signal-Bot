"""R-34 — Riset faktor makro keyless baru utk kandidat FUND-1 v2 (rencana baru).

Keyless 100% (Yahoo-saja). Kandidat (semua momentum Δ dengan z-252, lag 1 hari):
  - credit_stress  : Δ20(HYG/LQD)  — stres kredit high-yield vs investment-grade
                     (hipotesis risk-off: stres naik -> emas naik, TAPI dolar ikut
                     naik -> arah empiris dibiarkan data yang memutuskan)
  - infl_impulse   : Δ20(USO)      — impuls inflasi via minyak (exp POS)
  - fear_vix_10/20 : Δ10/Δ20(^VIX) — ketakutan pasar (exp POS, tapi VIX mean-revert)
  - reflation      : Δ20(XLE/XLU)  — energi vs utilitas (reflasi -> emas naik, exp POS)

Protokol gerbang = RN-030/RN-032: Spearman IC, 5 fold interleaved, monotonik kuintil,
|IC|>=0.04 & >=4/5 fold & mono. Target fwd 10d (kanonik R-33) dan fwd 20d.

Output: xau-paper/reports/R34_NEW_MACRO_FACTORS.json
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

OUT_PATH = "xau-paper/reports/R34_NEW_MACRO_FACTORS.json"
TARGETS = (10, 20)
Z_WINDOW = 252
N_FOLDS = 5
GATE_IC = 0.04


def yahoo_close(symbol: str, years: int = 13) -> pd.Series:
    p1 = int(time.time()) - years * 365 * 86400
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
           f"?period1={p1}&period2={int(time.time())}&interval=1d")
    d = json.load(urllib.request.urlopen(urllib.request.Request(
        url, headers={"User-Agent": "Mozilla/5.0 (R34)"}), timeout=90))
    res = d["chart"]["result"][0]
    ts = res["timestamp"]
    cl = res["indicators"]["quote"][0]["close"]
    s = pd.Series({datetime.datetime.fromtimestamp(t, datetime.timezone.utc).date().isoformat(): c
                   for t, c in zip(ts, cl) if c}, dtype=float)
    s.index = pd.to_datetime(s.index)
    return s.sort_index()


def spearman(a: pd.Series, b: pd.Series) -> float:
    common = a.dropna().index.intersection(b.dropna().index)
    if len(common) < 30:
        return math.nan
    return a.loc[common].rank().corr(b.loc[common].rank())


def rolling_z(s: pd.Series, window: int = Z_WINDOW) -> pd.Series:
    mean_prev = s.rolling(window).mean().shift(1)
    std_prev = s.rolling(window).std().shift(1)
    z = (s - mean_prev) / std_prev.replace(0.0, math.nan)
    return (z / 2.0).clip(-1.0, 1.0)


def _sign(x: float) -> int:
    return 1 if x > 0 else (-1 if x < 0 else 0)


def evaluate(name: str, factor: pd.Series, fwd: pd.Series) -> dict:
    f = factor.shift(1)
    ic = spearman(f, fwd)
    idx = f.dropna().index
    folds = [spearman(f.loc[idx[i::N_FOLDS]], fwd.loc[idx[i::N_FOLDS]]) for i in range(N_FOLDS)]
    cons = sum(1 for x in folds if not math.isnan(x) and not math.isnan(ic)
               and _sign(x) == _sign(ic))
    d2 = pd.DataFrame({"f": f, "r": fwd}).dropna()
    mono = False
    qret = []
    if len(d2) >= 100:
        q = pd.qcut(d2["f"], 5, labels=False, duplicates="drop")
        qret = d2.groupby(q)["r"].mean().values
        mono = bool((len(qret) > 1 and (np.diff(qret) > 0).all())
                    or (len(qret) > 1 and (np.diff(qret) < 0).all()))
    gate = (not math.isnan(ic)) and abs(ic) >= GATE_IC and cons >= 4 and mono
    return {"name": name, "ic": round(float(ic), 4),
            "fold_ics": [round(float(x), 3) for x in folds],
            "fold_consistent": f"{cons}/{N_FOLDS}", "monotonic": mono,
            "quintile_mean_fwd": [round(float(x), 4) for x in qret],
            "gate_pass": bool(gate)}


def main() -> int:
    print("Mengunduh data Yahoo (keyless, 13 thn)...")
    gc = yahoo_close("GC=F")
    hyg = yahoo_close("HYG")
    lqd = yahoo_close("LQD")
    uso = yahoo_close("USO")
    vix = yahoo_close("^VIX")
    xle = yahoo_close("XLE")
    xlu = yahoo_close("XLU")
    df = pd.DataFrame({"gc": gc, "hyg": hyg, "lqd": lqd, "uso": uso,
                       "vix": vix, "xle": xle, "xlu": xlu}).dropna()
    print(f"Sampel terselaraskan: {len(df)} hari "
          f"({df.index.min().date()} -> {df.index.max().date()})")

    factors = {
        "credit_stress_d20 (dHYG/LQD20)": rolling_z((df["hyg"] / df["lqd"]).diff(20)),
        "infl_impulse_d20 (dUSO20)": rolling_z(df["uso"].diff(20)),
        "fear_vix_d10 (dVIX10)": rolling_z(df["vix"].diff(10)),
        "fear_vix_d20 (dVIX20)": rolling_z(df["vix"].diff(20)),
        "reflation_d20 (dXLE/XLU20)": rolling_z((df["xle"] / df["xlu"]).diff(20)),
    }

    results = {"sample": {"n": int(len(df)), "start": str(df.index.min().date()),
                          "end": str(df.index.max().date()),
                          "protocol": "RN-030 gate: |IC|>=0.04, >=4/5 fold, monotonic",
                          "targets_days": list(TARGETS)},
               "factors": {}}

    print("\n=== IC per target horizon ===")
    for name, fac in factors.items():
        row = {}
        for h in TARGETS:
            fwd = pd.Series(np.log(df["gc"].shift(-h) / df["gc"]), index=df.index)
            row[f"fwd{h}d"] = evaluate(name, fac, fwd)
        results["factors"][name] = row
        for h in TARGETS:
            e = row[f"fwd{h}d"]
            print(f"{name} | fwd{h}d: IC {e['ic']:+.4f} fold {e['fold_ics']} "
                  f"({e['fold_consistent']}) mono {e['monotonic']} "
                  f"-> {'LOLOS' if e['gate_pass'] else 'gugur'}")

    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8") as fh:
        json.dump(results, fh, indent=1)
    print(f"\nLaporan: {OUT_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
