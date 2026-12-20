#!/usr/bin/env python3
"""RN-094 — Kandidat baru #1: TSMOM (time-series momentum) pada H4.

Metode Moskowitz-Ooi-Pedersen (2012), terdokumentasi pada futures emas:
posisi = tanda momentum (close/close[L]-1), exit saat tanda berbalik.
Berbeda dari semua mesin repo: keluarga ROC-murni, tanpa EMA-cross, tanpa SL/TP
tetap (exit hanya pembalikan tanda). Validasi: IS/OOS + biaya + plateau + WF.

  python research/replay_tsmom.py --h1 /tmp/h1_400d.csv
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def resample_h4(df: pd.DataFrame) -> pd.DataFrame:
    g = df.set_index("timestamp").resample("4h")
    out = pd.concat([g["open"].first(), g["h"].max(), g["l"].min(), g["c"].last()], axis=1).dropna()
    return out.reset_index()


def replay_tsmom(df: pd.DataFrame, cost_r: float, lookback: int, hold_max: int = 0) -> dict:
    """df kolom c (close), kronologis. Posisi dibuka di close bar sinyal,
    ditutup saat momentum berbalik tanda (bar tertutup), konservatif bar penutupan."""
    c = df["c"].to_numpy(float)
    mom = np.full(len(c), np.nan)
    mom[lookback:] = c[lookback:] / c[:-lookback] - 1.0
    trades: list[dict] = []
    pos_dir = 0
    entry_i = -1
    for i in range(lookback, len(c) - 1):
        d = 1 if mom[i] > 0 else (-1 if mom[i] < 0 else 0)
        if pos_dir == 0 and d != 0:
            pos_dir, entry_i = d, i
        elif pos_dir != 0 and d != pos_dir:
            r = (c[i] - c[entry_i]) / c[entry_i] * pos_dir
            # R dinormalisasi dgn volatilitas: risk = ATR% saat entry (proxy konsisten)
            trades.append({"i": entry_i, "i_out": i, "dir": pos_dir, "raw_ret": r})
            pos_dir = d if d != 0 else 0
            entry_i = i if d != 0 else -1
    # normalisasi ke R: bagi dgn pergerakan tipikal (ATR% 14-bar H4) saat entry
    tr = np.maximum(df["h"].to_numpy(float)[1:] - df["l"].to_numpy(float)[1:],
                    np.maximum(abs(df["h"].to_numpy(float)[1:] - c[:-1]),
                               abs(df["l"].to_numpy(float)[1:] - c[:-1])))
    atrp = np.full(len(c), np.nan)
    if len(tr) >= 14:
        atr14 = pd.Series(tr).rolling(14).mean().to_numpy() / c[1:]
        atrp[1:] = atr14
    rs = []
    for t in trades:
        a = atrp[t["i"]]
        if not np.isfinite(a) or a <= 0:
            continue
        rs.append(t["raw_ret"] / a - cost_r)
    wins = [r for r in rs if r > 0]
    losses = [r for r in rs if r <= 0]
    pf = (sum(wins) / abs(sum(losses))) if losses and sum(losses) else (99.0 if wins else 0.0)
    eq = peak = dd = 0.0
    for r in rs:
        eq += r
        peak = max(peak, eq)
        dd = min(dd, eq - peak)
    return {"n": len(rs), "wr_pct": round(100.0 * len(wins) / len(rs), 1) if rs else 0.0,
            "sum_r": round(sum(rs), 2), "pf": round(pf, 2), "max_dd_r": round(dd, 2)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--h1", required=True)
    ap.add_argument("--cost-r", type=float, default=0.10)
    args = ap.parse_args()
    raw = pd.read_csv(args.h1)
    raw.columns = [cl.lower() for cl in raw.columns]
    tcol = "timestamp" if "timestamp" in raw.columns else "ts"
    raw[tcol] = pd.to_datetime(raw[tcol], utc=True)
    h4 = resample_h4(raw.rename(columns={"open": "open", "high": "h", "low": "l", "close": "c"})[
        [tcol, "open", "h", "l", "c"]])
    print(f"H4 {len(h4)} bar ({h4[tcol].iloc[0]} -> {h4[tcol].iloc[-1]}) | biaya {args.cost_r}R")

    k = int(len(h4) * 0.6)
    segs = {"FULL": h4, "IS": h4.iloc[:k], "OOS": h4.iloc[k:]}
    for lb in (30, 42, 54, 84):  # ~5 / 7 / 9 / 14 hari
        row = []
        for name, seg in segs.items():
            s = replay_tsmom(seg.rename(columns={"open": "o"}), args.cost_r, lb)
            row.append(f"{name} {s['sum_r']:+.2f}R (n={s['n']}, WR {s['wr_pct']}%, PF {s['pf']})")
        print(f"lookback {lb:3d} bar-H4: " + " | ".join(row))
    return 0


if __name__ == "__main__":
    sys.exit(main())
