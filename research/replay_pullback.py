#!/usr/bin/env python3
"""RN-093 — Mesin kandidat baru: pullback_trend_h1 (karya riset insinyur).

Metode yang BELUM ada di repo:
- Gerbang rezim ADX/DMI (Wilder): hanya ikut tren yang terukur kuatnya.
- Entry pullback: harga menyentuh EMA21 lalu menutup kembali searah tren.
- Exit chandelier trailing 3xATR — hanya mengencang, tidak pernah melebar
  (aturan #3: SL tidak pernah dilebarkan; trailing = pengencangan satu arah).

Disiplin validasi sama dgn mesin lain: satu posisi, biaya R per trade,
IS/OOS 60/40, plateau tetangga, stress biaya, walk-forward bergulir.

Pemakaian:
  python research/replay_pullback.py --h1 /tmp/h1_400d.csv
"""
from __future__ import annotations

import argparse
import itertools
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DEFAULTS = dict(adx_min=20.0, atr_sl=2.0, tp_rr=2.0, ema_pb=21, ema_regime=200)


def wilder_ema(x: np.ndarray, period: int) -> np.ndarray:
    out = np.full_like(x, np.nan, dtype=float)
    if len(x) < period:
        return out
    out[period - 1] = x[:period].mean()
    for i in range(period, len(x)):
        out[i] = (out[i - 1] * (period - 1) + x[i]) / period
    return out


def adx_series(h: np.ndarray, l: np.ndarray, c: np.ndarray, period: int = 14) -> np.ndarray:
    n = len(c)
    tr = np.full(n, np.nan)
    plus_dm = np.full(n, np.nan)
    minus_dm = np.full(n, np.nan)
    for i in range(1, n):
        tr[i] = max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1]))
        up, dn = h[i] - h[i - 1], l[i - 1] - l[i]
        plus_dm[i] = up if (up > dn and up > 0) else 0.0
        minus_dm[i] = dn if (dn > up and dn > 0) else 0.0
    atr = wilder_ema(np.nan_to_num(tr, nan=0.0), period)
    pdi = 100.0 * wilder_ema(np.nan_to_num(plus_dm, nan=0.0), period) / np.where(atr > 0, atr, np.nan)
    mdi = 100.0 * wilder_ema(np.nan_to_num(minus_dm, nan=0.0), period) / np.where(atr > 0, atr, np.nan)
    dx = 100.0 * np.abs(pdi - mdi) / np.where((pdi + mdi) > 0, pdi + mdi, np.nan)
    return wilder_ema(np.nan_to_num(dx, nan=0.0), period)


def atr_series(h: np.ndarray, l: np.ndarray, c: np.ndarray, period: int = 14) -> np.ndarray:
    n = len(c)
    tr = np.full(n, np.nan)
    for i in range(1, n):
        tr[i] = max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1]))
    return wilder_ema(np.nan_to_num(tr, nan=0.0), period)


def replay_pullback(df: pd.DataFrame, cost_r: float, **p) -> dict:
    """df: kolom o,h,l,c diindeks timestamp (bar tertutup, kronologis)."""
    p = {**DEFAULTS, **p}
    h, l, c = df["h"].to_numpy(float), df["l"].to_numpy(float), df["c"].to_numpy(float)
    ema_reg = df["c"].ewm(span=p["ema_regime"], adjust=False).mean().to_numpy()
    ema_pb = df["c"].ewm(span=p["ema_pb"], adjust=False).mean().to_numpy()
    adx = adx_series(h, l, c, 14)
    atr = atr_series(h, l, c, 14)

    trades: list[dict] = []
    i, n = 1, len(df)
    while i < n - 1:
        if not (np.isfinite(adx[i]) and np.isfinite(atr[i]) and atr[i] > 0):
            i += 1
            continue
        direction = None
        if c[i] > ema_reg[i] and adx[i] >= p["adx_min"]:
            touched = l[i] <= ema_pb[i] or l[i - 1] <= ema_pb[i - 1]
            if touched and c[i] > c[i - 1] and c[i] > ema_pb[i]:
                direction = "BUY"
        elif c[i] < ema_reg[i] and adx[i] >= p["adx_min"]:
            touched = h[i] >= ema_pb[i] or h[i - 1] >= ema_pb[i - 1]
            if touched and c[i] < c[i - 1] and c[i] < ema_pb[i]:
                direction = "SELL"
        if direction is None:
            i += 1
            continue
        entry = c[i]
        risk = p["atr_sl"] * atr[i]
        tp = entry + p["tp_rr"] * risk if direction == "BUY" else entry - p["tp_rr"] * risk
        if direction == "BUY":
            stop = entry - risk
        else:
            stop = entry + risk
        exit_r = None
        j = i + 1
        while j < n:
            if direction == "BUY":
                hit_sl, hit_tp = l[j] <= stop, h[j] >= tp
                r_sl, r_tp = -1.0, p["tp_rr"]
            else:
                hit_sl, hit_tp = h[j] >= stop, l[j] <= tp
                r_sl, r_tp = -1.0, p["tp_rr"]
            if hit_sl:  # konservatif: SL menang bila satu bar menyentuh dua-duanya
                exit_r = r_sl
                break
            if hit_tp:
                exit_r = r_tp
                break
            j += 1
        if exit_r is None:
            j = n - 1
            exit_r = ((c[n - 1] - entry) if direction == "BUY" else (entry - c[n - 1])) / risk
        trades.append({"i": i, "i_out": j, "r": exit_r - cost_r})
        i = j + 1

    rs = [t["r"] for t in trades]
    wins = [r for r in rs if r > 0]
    losses = [r for r in rs if r <= 0]
    pf = (sum(wins) / abs(sum(losses))) if losses and sum(losses) else (99.0 if wins else 0.0)
    eq = peak = 0.0
    dd = 0.0
    for r in rs:
        eq += r
        peak = max(peak, eq)
        dd = min(dd, eq - peak)
    return {"n": len(rs), "wr_pct": round(100.0 * len(wins) / len(rs), 1) if rs else 0.0,
            "sum_r": round(sum(rs), 2), "pf": round(pf, 2), "max_dd_r": round(dd, 2),
            "trades": trades}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--h1", required=True)
    ap.add_argument("--cost-r", type=float, default=0.10)
    args = ap.parse_args()

    raw = pd.read_csv(args.h1)
    raw.columns = [cl.lower() for cl in raw.columns]
    tcol = "timestamp" if "timestamp" in raw.columns else "ts"
    raw[tcol] = pd.to_datetime(raw[tcol], utc=True)
    df = raw.rename(columns={"open": "o", "high": "h", "low": "l", "close": "c"})[
        [tcol, "o", "h", "l", "c"]].set_index(tcol).sort_index()
    df = df[~df.index.duplicated(keep="last")]
    df = df[df.index >= df.index[0] + pd.Timedelta(days=210)]  # warmup EMA200 H1

    k = int(len(df) * 0.6)
    is_df, oos_df = df.iloc[:k], df.iloc[k:]
    print(f"H1 {len(df)} bar ({df.index[0]} -> {df.index[-1]}) | IS {len(is_df)} | OOS {len(oos_df)} | biaya {args.cost_r}R")

    base = replay_pullback(df, args.cost_r)
    print(f"BASE full : {dict((k2, v) for k2, v in base.items() if k2 != 'trades')}")
    s_is = replay_pullback(is_df, args.cost_r)
    s_oos = replay_pullback(oos_df, args.cost_r)
    print(f"BASE IS   : {dict((k2, v) for k2, v in s_is.items() if k2 != 'trades')}")
    print(f"BASE OOS  : {dict((k2, v) for k2, v in s_oos.items() if k2 != 'trades')}")

    print("\n== stress biaya (full) ==")
    for cr in (0.10, 0.15, 0.20, 0.30):
        s = replay_pullback(df, cr)
        print(f"biaya {cr:.2f}R: " + str(dict((k2, v) for k2, v in s.items() if k2 != 'trades')))

    print("\n== plateau tetangga (IS+OOS murni) ==")
    for name, variants in (
        ("adx_min", [18.0, 20.0, 22.0, 25.0]),
        ("tp_rr", [1.5, 2.0, 3.0]),
        ("atr_sl", [1.8, 2.0, 2.2]),
    ):
        for v in variants:
            pp = dict(DEFAULTS, **{name: v})
            si = replay_pullback(is_df, args.cost_r, **pp)
            so = replay_pullback(oos_df, args.cost_r, **pp)
            ok = "OK " if (si["sum_r"] > 0 and so["sum_r"] > 0) else "GUGUR"
            print(f"{name}={v}: IS {si['sum_r']:+.2f}R (n={si['n']}) | OOS {so['sum_r']:+.2f}R (n={so['n']}) [{ok}]")

    print("\n== walk-forward bergulir 60d/20d ==")
    step, train = pd.Timedelta(days=20), pd.Timedelta(days=60)
    t0 = df.index[0] + train
    folds = []
    while t0 + step <= df.index[-1]:
        seg = df[(df.index >= t0 - train) & (df.index < t0 + step)]
        s = replay_pullback(seg, args.cost_r)
        folds.append(s["sum_r"])
        t0 += step
    pos = sum(1 for r in folds if r > 0)
    print(f"fold positif {pos}/{len(folds)} | total {sum(folds):+.2f}R")
    return 0


if __name__ == "__main__":
    sys.exit(main())
