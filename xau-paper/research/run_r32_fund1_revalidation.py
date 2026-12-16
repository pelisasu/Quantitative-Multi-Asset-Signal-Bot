"""R-32 — Re-validasi FUND-1 v1 sesuai keputusan RN-031 (deliberasi Gemini).

Keyless 100% (Yahoo-saja, sandbox-runnable). Empat pertanyaan RN-031:
  (a) Apakah IC DXY-impuls & Au/Ag bertahan pada target fwd 5d & 10d
      (mismatch horizon 20h-fitur vs 20d-target diperbaiki)?
  (b) Apakah TIP/IEF (proxy real-yield keyless) lolos gerbang?
  (c) Berapa okupansi rezim historis FUND-1 utk cutoff 0.25/0.35/0.50 —
      mana yang empiris paling sehat (okupansi non-ekstrem, hit-rate bucket)?
  (d) Au/Ag sebagai modifier-biner vs komponen linear — mana yang lebih baik OOS?

Protokol gerbang = RN-030/RN-031: faktor di-lag 1 hari, Spearman IC, 5 fold
interleaved (time-spread), uji monotonik kuintil. Lolos: |IC|>=0.04, >=4/5 fold
sekonsisten, monotonik. Semua fitur kausal (rolling-z dgn mean/std shift(1)).

Output: xau-paper/reports/R32_FUND1_REVALIDATION.json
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

OUT_PATH = "xau-paper/reports/R32_FUND1_REVALIDATION.json"
Z_WINDOW = 252
TARGETS = (5, 10, 20)
PRIMARY_TARGET = 10
N_FOLDS = 5
GATE_IC = 0.04
CUTOFFS = (0.25, 0.35, 0.50)


def yahoo_close(symbol: str, years: int = 13) -> pd.Series:
    p1 = int(time.time()) - years * 365 * 86400
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
           f"?period1={p1}&period2={int(time.time())}&interval=1d")
    d = json.load(urllib.request.urlopen(urllib.request.Request(
        url, headers={"User-Agent": "Mozilla/5.0 (R32)"}), timeout=90))
    res = d["chart"]["result"][0]
    ts = res["timestamp"]
    cl = res["indicators"]["quote"][0]["close"]
    s = pd.Series({datetime.datetime.fromtimestamp(t, datetime.timezone.utc).date().isoformat(): c
                   for t, c in zip(ts, cl) if c}, dtype=float)
    s.index = pd.to_datetime(s.index)
    return s.sort_index()


def _sign(x: float) -> int:
    return 1 if x > 0 else (-1 if x < 0 else 0)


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


def _all_inc(v: np.ndarray) -> bool:
    return len(v) > 1 and bool((np.diff(v) > 0).all())


def _all_dec(v: np.ndarray) -> bool:
    return len(v) > 1 and bool((np.diff(v) < 0).all())


def evaluate(name: str, factor: pd.Series, fwd: pd.Series) -> dict:
    f = factor.shift(1)  # publication lag 1 hari
    ic_full = spearman(f, fwd)
    fold_ics = []
    idx = f.dropna().index
    chunks = [idx[i::N_FOLDS] for i in range(N_FOLDS)]
    for ch in chunks:
        fold_ics.append(spearman(f.loc[ch], fwd.loc[ch]))
    consistent = sum(1 for x in fold_ics
                     if not math.isnan(x) and not math.isnan(ic_full)
                     and _sign(x) == _sign(ic_full))
    d2 = pd.DataFrame({"f": f, "r": fwd}).dropna()
    mono = False
    qret = []
    if len(d2) >= 100:
        q = pd.qcut(d2["f"], 5, labels=False, duplicates="drop")
        qret = d2.groupby(q)["r"].mean().values
        mono = bool(_all_inc(qret) or _all_dec(qret))
    gate = (not math.isnan(ic_full)) and abs(ic_full) >= GATE_IC and consistent >= 4 and mono
    return {"name": name, "ic": round(float(ic_full), 4),
            "fold_ics": [round(float(x), 3) for x in fold_ics],
            "fold_consistent": f"{consistent}/{N_FOLDS}", "monotonic": mono,
            "quintile_mean_fwd": [round(float(x), 4) for x in qret],
            "gate_pass": bool(gate)}


def bucket(z: pd.Series, cutoff: float) -> pd.Series:
    return np.where(z > cutoff, "GOLD-FRIENDLY",
                    np.where(z < -cutoff, "GOLD-HOSTILE", "NETRAL"))


def cutoff_calibration(z: pd.Series, fwd_map: dict) -> dict:
    """Okupansi rezim + hit-rate kondisional per cutoff (semua kausal)."""
    out = {}
    for c in CUTOFFS:
        b = pd.Series(bucket(z, c), index=z.index)
        valid = z.notna()
        occ = b[valid].value_counts(normalize=True)
        entry = {"cutoff": c,
                 "occupancy_pct": {k: round(float(occ.get(k, 0.0)) * 100, 1)
                                   for k in ("GOLD-FRIENDLY", "NETRAL", "GOLD-HOSTILE")}}
        for horizon, fwd in fwd_map.items():
            d2 = pd.DataFrame({"b": b, "r": fwd})[valid].dropna()
            means = d2.groupby("b")["r"].mean()
            hit = d2.groupby("b")["r"].apply(lambda x: (np.sign(x) == 1).mean())
            entry[f"mean_fwd{horizon}d_bps"] = {
                k: round(float(means.get(k, math.nan)) * 1e4, 1)
                for k in ("GOLD-FRIENDLY", "NETRAL", "GOLD-HOSTILE")}
            entry[f"hitrate_fwd{horizon}d"] = {
                k: round(float(hit.get(k, math.nan)), 3)
                for k in ("GOLD-FRIENDLY", "GOLD-HOSTILE")}
        churn = (b[valid] != b[valid].shift(1)) & (b[valid] == b[valid].shift(-1))
        years = max((valid.sum()) / 252.0, 1e-9)
        entry["bucket_flip_persist2_per_year"] = round(float(churn.sum()) / years, 1)
        out[str(c)] = entry
    return out


def main() -> int:
    print("Mengunduh data Yahoo (keyless, 13 thn)...")
    gc = yahoo_close("GC=F")
    slv = yahoo_close("SLV")
    dxy = yahoo_close("DX-Y.NYB")
    tip = yahoo_close("TIP")
    ief = yahoo_close("IEF")
    df = pd.DataFrame({"gc": gc, "slv": slv, "dxy": dxy, "tip": tip, "ief": ief}).dropna()
    print(f"Sampel terselaraskan: {len(df)} hari "
          f"({df.index.min().date()} -> {df.index.max().date()})")

    ratio_auag = df["gc"] / df["slv"]
    ratio_tipief = df["tip"] / df["ief"]
    fwd_map = {h: pd.Series(np.log(df["gc"].shift(-h) / df["gc"]), index=df.index)
               for h in TARGETS}

    z_dxy = rolling_z(-df["dxy"].diff(20))
    z_auag = rolling_z(ratio_auag.diff(20))
    z_tipief = rolling_z(ratio_tipief.diff(20))
    fund1_v1 = 0.6 * z_dxy + 0.4 * z_auag

    factors = {
        "dxy_impulse (-dDXY20)": z_dxy,
        "au_ag_momentum (dGC/SLV20)": z_auag,
        "tip_ief_realproxy (dTIP/IEF20)": z_tipief,
        "FUND1_v1 (0.6 dxy + 0.4 auag)": fund1_v1,
        "FUND1_v2a_linear+tipief (0.5/0.25/0.25)":
            0.5 * z_dxy + 0.25 * z_auag + 0.25 * z_tipief,
    }
    ma60 = ratio_auag.rolling(60).mean().shift(1)
    auag_bin = (ratio_auag > ma60).astype(float).replace(0.0, 0.5)
    factors["FUND1_v2b_auag_dampened (mod 1.0/0.5 vs MA60)"] = (
        0.6 * z_dxy + 0.4 * auag_bin * z_auag)
    factors["FUND1_v2c_auag_filtered (off jika < MA60)"] = (
        0.6 * z_dxy + 0.4 * (ratio_auag > ma60).astype(float) * z_auag)
    rho = df["gc"].rolling(60).corr(df["dxy"]).shift(1)
    factors["FUND1_v2d_dxy_dampened (rho>0 -> w=0)"] = (
        0.6 * (rho <= 0).astype(float) * z_dxy + 0.4 * z_auag)

    results = {"sample": {"n": int(len(df)),
                          "start": str(df.index.min().date()),
                          "end": str(df.index.max().date()),
                          "protocol": "RN-030 gate: |IC|>=0.04, >=4/5 fold, monotonic",
                          "targets_days": list(TARGETS),
                          "primary_target_days": PRIMARY_TARGET},
               "a_b_ic_by_target": {}, "c_cutoff_calibration": None, "d_variants": []}

    print("\n=== (a)+(b) IC per target horizon ===")
    for name, fac in factors.items():
        row = {}
        for h in TARGETS:
            row[f"fwd{h}d"] = evaluate(name, fac, fwd_map[h])
        results["a_b_ic_by_target"][name] = row
        p = row[f"fwd{PRIMARY_TARGET}d"]
        print(f"{name}\n  IC5 {row['fwd5d']['ic']:+.4f} | IC10 {p['ic']:+.4f} | "
              f"IC20 {row['fwd20d']['ic']:+.4f} | fold10 {p['fold_ics']} "
              f"({p['fold_consistent']}) | mono10 {p['monotonic']}")

    print("\n=== (c) kalibrasi cutoff FUND-1 v1 ===")
    results["c_cutoff_calibration"] = cutoff_calibration(fund1_v1, fwd_map)
    for c, e in results["c_cutoff_calibration"].items():
        print(f"cutoff {c}: occ {e['occupancy_pct']} | "
              f"flip/thn {e['bucket_flip_persist2_per_year']} | "
              f"mean_fwd10d {e['mean_fwd10d_bps']}")

    print("\n=== (d) varian Au/Ag & dampener (target fwd10d) ===")
    for name in list(factors)[3:]:
        ev = evaluate(name, factors[name], fwd_map[PRIMARY_TARGET])
        results["d_variants"].append(ev)
        verdict = "LOLOS" if ev["gate_pass"] else "gugur"
        print(f"{name}: IC {ev['ic']:+.4f} fold {ev['fold_consistent']} "
              f"mono {ev['monotonic']} -> {verdict}")

    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8") as fh:
        json.dump(results, fh, indent=1)
    print(f"\nLaporan: {OUT_PATH}")
    return 0


if __name__ == "__main__":
    logging_ok = True
    sys.exit(main())
