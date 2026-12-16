"""R-33 — Kalibrasi operasional FUND-1 pada horizon kanonik 10d (rencana RN-032).

Keyless 100% (Yahoo-saja). Pertanyaan R-33:
  (a) Berapa "edge" kondisional bucket pada fwd10d SEBELUM aturan operasional
      (persistence 2 hari) — baseline teoretis?
  (b) PERSISTENCE_DAYS 1/2/3/5/10: simulasi rezim harian kausal (flip butuh
      kandidat bertahan N hari). Metrik: flip/tahun, align%, spread fwd10d
      terwujud (F vs H), rasio tangkap-edge vs baseline. Anti-look-ahead:
      r_t hanya fungsi b_{t-k..t}; fwd10d dipakai HANYA utk evaluasi.
  (c) Z-window 126/252/504: gerbang RN-030 pada fwd10d (IC, 5 fold, mono)
      + spread kondisional — apakah 252 tetap terbaik?

Output: xau-paper/reports/R33_HORIZON_CANONICAL.json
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

OUT_PATH = "xau-paper/reports/R33_HORIZON_CANONICAL.json"
TARGET_H = 10
N_FOLDS = 5
GATE_IC = 0.04
CUTOFF = 0.35
PERSISTENCE_CANDIDATES = (1, 2, 3, 5, 10)
Z_WINDOWS = (126, 252, 504)
CURRENT_PERSISTENCE = 2
CURRENT_Z_WINDOW = 252


def yahoo_close(symbol: str, years: int = 13) -> pd.Series:
    p1 = int(time.time()) - years * 365 * 86400
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
           f"?period1={p1}&period2={int(time.time())}&interval=1d")
    d = json.load(urllib.request.urlopen(urllib.request.Request(
        url, headers={"User-Agent": "Mozilla/5.0 (R33)"}), timeout=90))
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


def rolling_z(s: pd.Series, window: int) -> pd.Series:
    mean_prev = s.rolling(window).mean().shift(1)
    std_prev = s.rolling(window).std().shift(1)
    z = (s - mean_prev) / std_prev.replace(0.0, math.nan)
    return (z / 2.0).clip(-1.0, 1.0)


def bucket_series(z: pd.Series, cutoff: float) -> pd.Series:
    return pd.Series(np.where(z > cutoff, "GOLD-FRIENDLY",
                              np.where(z < -cutoff, "GOLD-HOSTILE", "NETRAL")),
                     index=z.index)


def simulate_persistence(buckets: pd.Series, persistence: int) -> pd.Series:
    """Rezim terkonfirmasi kausal: kandidat baru wajib bertahan `persistence`
    hari berturut-turut. r_t HANYA fungsi b_{t-persistence..t}."""
    confirmed = []
    cur, cand, count = "NETRAL", None, 0
    for b in buckets.values:
        if b == cur:
            cand, count = None, 0
        elif b == cand:
            count += 1
        else:
            cand, count = b, 1
        if count >= persistence and b != cur:
            cur = b
            cand, count = None, 0
        confirmed.append(cur)
    return pd.Series(confirmed, index=buckets.index)


def conditional_metrics(regime: pd.Series, fwd: pd.Series) -> dict:
    d = pd.DataFrame({"r": regime, "f": fwd}).dropna()
    out = {}
    for k in ("GOLD-FRIENDLY", "GOLD-HOSTILE", "NETRAL"):
        sub = d[d["r"] == k]["f"]
        out[f"mean_fwd{TARGET_H}d_bps_{k}"] = (round(float(sub.mean()) * 1e4, 1)
                                               if len(sub) else None)
        out[f"n_{k}"] = int(len(sub))
    out["hitrate_FRIENDLY"] = (round(float((d[d["r"] == "GOLD-FRIENDLY"]["f"] > 0).mean()), 3)
                               if (d["r"] == "GOLD-FRIENDLY").any() else None)
    out["hitrate_HOSTILE"] = (round(float((d[d["r"] == "GOLD-HOSTILE"]["f"] > 0).mean()), 3)
                              if (d["r"] == "GOLD-HOSTILE").any() else None)
    mf, mh = out[f"mean_fwd{TARGET_H}d_bps_GOLD-FRIENDLY"], out[f"mean_fwd{TARGET_H}d_bps_GOLD-HOSTILE"]
    out["spread_bps"] = (round(mf - mh, 1) if mf is not None and mh is not None else None)
    return out


def gate(name: str, factor: pd.Series, fwd: pd.Series) -> dict:
    f = factor.shift(1)
    ic = spearman(f, fwd)
    idx = f.dropna().index
    folds = [spearman(f.loc[idx[i::N_FOLDS]], fwd.loc[idx[i::N_FOLDS]]) for i in range(N_FOLDS)]
    cons = sum(1 for x in folds if not math.isnan(x) and not math.isnan(ic)
               and (1 if x > 0 else (-1 if x < 0 else 0)) == (1 if ic > 0 else (-1 if ic < 0 else 0)))
    d2 = pd.DataFrame({"f": f, "r": fwd}).dropna()
    mono = False
    if len(d2) >= 100:
        q = pd.qcut(d2["f"], 5, labels=False, duplicates="drop")
        qr = d2.groupby(q)["r"].mean().values
        mono = bool((len(qr) > 1 and (np.diff(qr) > 0).all())
                    or (len(qr) > 1 and (np.diff(qr) < 0).all()))
    return {"name": name, "ic": round(float(ic), 4),
            "fold_consistent": f"{cons}/{N_FOLDS}", "monotonic": mono,
            "gate_pass": bool(not math.isnan(ic) and abs(ic) >= GATE_IC and cons >= 4 and mono)}


def main() -> int:
    print("Mengunduh data Yahoo (keyless, 13 thn)...")
    gc = yahoo_close("GC=F")
    slv = yahoo_close("SLV")
    dxy = yahoo_close("DX-Y.NYB")
    df = pd.DataFrame({"gc": gc, "slv": slv, "dxy": dxy}).dropna()
    fwd = pd.Series(np.log(df["gc"].shift(-TARGET_H) / df["gc"]), index=df.index)
    print(f"Sampel: {len(df)} hari ({df.index.min().date()} -> {df.index.max().date()})")

    def fund1_composite(window: int) -> pd.Series:
        """Definisi persis FUND-1 v1: 0.6*z(DXY) + 0.4*z(Au/Ag), z terpisah."""
        return 0.6 * rolling_z(-df["dxy"].diff(20), window) \
            + 0.4 * rolling_z((df["gc"] / df["slv"]).diff(20), window)

    z = fund1_composite(CURRENT_Z_WINDOW)
    raw_bucket = bucket_series(z, CUTOFF)

    results = {"sample": {"n": int(len(df)), "start": str(df.index.min().date()),
                          "end": str(df.index.max().date()),
                          "target": f"fwd{TARGET_H}d", "cutoff": CUTOFF},
               "a_baseline_raw_bucket": None, "b_persistence": {}, "c_z_window": {}}

    print("\n=== (a) baseline bucket mentah (tanpa persistence) ===")
    results["a_baseline_raw_bucket"] = conditional_metrics(raw_bucket, fwd)
    print(results["a_baseline_raw_bucket"])

    print("\n=== (b) simulasi persistence (kausal) ===")
    base_spread = results["a_baseline_raw_bucket"]["spread_bps"]
    for p in PERSISTENCE_CANDIDATES:
        regime = simulate_persistence(raw_bucket, p)
        m = conditional_metrics(regime, fwd)
        flips = int((regime != regime.shift(1)).sum())
        years = len(regime.dropna()) / 252.0
        m["flips_per_year"] = round(flips / years, 1)
        m["align_pct"] = round(float((regime == raw_bucket).mean()) * 100, 1)
        m["edge_capture"] = (round(m["spread_bps"] / base_spread, 3)
                             if base_spread and m["spread_bps"] is not None else None)
        results["b_persistence"][str(p)] = m
        print(f"persist={p}: spread {m['spread_bps']} bps | capture {m['edge_capture']} | "
              f"flip/thn {m['flips_per_year']} | align {m['align_pct']}%")

    print("\n=== (c) z-window (gerbang fwd10d + spread kondisional, persist=2) ===")
    for w in Z_WINDOWS:
        zw = fund1_composite(w)
        g = gate(f"z{w}", zw, fwd)
        m = conditional_metrics(bucket_series(zw, CUTOFF), fwd)
        results["c_z_window"][str(w)] = {"gate": g, "conditional": m}
        mark = " (saat ini)" if w == CURRENT_Z_WINDOW else ""
        print(f"z{w}{mark}: IC {g['ic']:+.4f} fold {g['fold_consistent']} mono {g['monotonic']} "
              f"-> {'LOLOS' if g['gate_pass'] else 'gugur'} | spread {m['spread_bps']} bps")

    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8") as fh:
        json.dump(results, fh, indent=1)
    print(f"\nLaporan: {OUT_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
