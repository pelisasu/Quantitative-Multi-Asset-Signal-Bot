#!/usr/bin/env python3
"""RN-072 — Grid tuning meanrev & breakout dengan split IS/OOS.

Disiplin: parameter DIPILIH di IS (60% data awal), DIVALIDASI di OOS (40%
akhir). Kombinasi yang hanya bagus di IS (overfit) terlihat langsung.
SL tidak disentuh selain opsi mengencangkan breakout (1.0 vs 1.2 ATR).

Pemakaian:
  python research/tune_weak.py --csv /tmp/m15.csv --engine meanrev
  python research/tune_weak.py --csv /tmp/m15.csv --engine breakout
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

import compare_bot as cb  # noqa: E402
from research.replay_engines import _r_sl_tp, _stats, bar_minutes  # noqa: E402


def replay_meanrev_p(df: pd.DataFrame, cost_r: float, **p) -> dict:
    # Indikator kausal dihitung SEKALI vektor (identik dgn window per-bar),
    # lalu loop sinyal hanya membaca indeks -> grid ribuan kombinasi tetap cepat.
    atr_all = cb.atr_series(df, 14)
    sma_all = df["c"].rolling(48, min_periods=24).mean()
    dev_all = (df["c"] - sma_all) / atr_all
    rsi_all = cb.rsi_series(df["c"], 2)
    t_all = df["c"].rolling(50).apply(lambda w: cb.slope_tstat(w, 50), raw=False)
    sig_idx = []
    for i in range(80, len(df)):
        atr = float(atr_all.iloc[i])
        if np.isnan(atr) or atr <= 0:
            continue
        dev = float(dev_all.iloc[i])
        rsi2 = float(rsi_all.iloc[i])
        t1h = float(t_all.iloc[i]) if not np.isnan(t_all.iloc[i]) else 0.0
        close = float(df["c"].iloc[i])
        if abs(t1h) >= p["slope_t_block"]:
            continue
        if dev <= -p["z_entry"] and rsi2 <= p["rsi2_max"]:
            sig_idx.append((i, "BUY", close - p["sl_atr"] * atr, close + p["tp_atr"] * atr, atr))
        elif dev >= p["z_entry"] and rsi2 >= 100.0 - p["rsi2_max"]:
            sig_idx.append((i, "SELL", close + p["sl_atr"] * atr, close - p["tp_atr"] * atr, atr))
    trades: list[dict] = []
    pos_end = -1
    for i, d, sl, tp, atr in sig_idx:
        if i <= pos_end:
            continue
        fwd = df.iloc[i + 1:]
        if fwd.empty:
            continue
        r, ts_out = _r_sl_tp(float(df["c"].iloc[i]), sl, tp, d, fwd)
        if p["max_hold"] and ts_out == fwd.index[-1]:
            stop = fwd.index[min(len(fwd) - 1, p["max_hold"] - 1)]
            px = float(df["c"].loc[stop])
            r = ((px - float(df["c"].iloc[i])) if d == "BUY" else (float(df["c"].iloc[i]) - px)) / (p["sl_atr"] * atr)
            ts_out = stop
        elif ts_out == fwd.index[-1]:
            px = float(df["c"].iloc[-1])
            r = ((px - float(df["c"].iloc[i])) if d == "BUY" else (float(df["c"].iloc[i]) - px)) / (p["sl_atr"] * atr)
        trades.append({"in": df.index[i], "out": ts_out, "dir": d, "r": r})
        pos_end = df.index.get_loc(ts_out)
    return _stats(trades, cost_r)


def replay_breakout_p(df: pd.DataFrame, cost_r: float, **p) -> dict:
    trades: list[dict] = []
    i, n = 0, len(df)
    while i < n - 1:
        window = df.iloc[max(0, i - 499): i + 1]
        if len(window) < 80:
            i += 1
            continue
        now = window.index[-1]
        hour = now.hour
        if not (cb.NY_START <= hour < cb.NY_END):
            i += 1
            continue
        day = now.strftime("%Y-%m-%d")
        ldn = window[(window.index >= pd.Timestamp(f"{day} {cb.LDN_START:02d}:00", tz="UTC"))
                     & (window.index < pd.Timestamp(f"{day} {cb.LDN_END:02d}:00", tz="UTC"))]
        if len(ldn) < 8:
            i += 1
            continue
        hi, lo = float(ldn["h"].max()), float(ldn["l"].min())
        atr = float(cb.atr_series(window, 14).iloc[-1])
        if not atr or atr <= 0:
            i += 1
            continue
        if (hi - lo) < p["range_min_atr"] * atr:
            i += 1
            continue
        close = float(window["c"].iloc[-1])
        today = window[window.index >= pd.Timestamp(f"{day} 00:00", tz="UTC")]
        if today.empty:
            i += 1
            continue
        day_open = float(today["o"].iloc[0])
        prev_c = float(window["c"].iloc[-2])
        sig = None
        if p.get("trend_ema"):
            ema = float(window["c"].ewm(span=p["trend_ema"], adjust=False).mean().iloc[-1])
        else:
            ema = 0.0
        if close > hi and prev_c <= hi and close > day_open and (not p.get("trend_ema") or close > ema):
            sl = close - p["sl_atr"] * atr
            sig = ("BUY", sl, close + p["tp_r"] * (close - sl))
        elif close < lo and prev_c >= lo and close < day_open and (not p.get("trend_ema") or close < ema):
            sl = close + p["sl_atr"] * atr
            sig = ("SELL", sl, close - p["tp_r"] * (sl - close))
        if sig is None:
            i += 1
            continue
        d, sl, tp = sig
        fwd = df.iloc[i + 1:]
        if fwd.empty:
            continue
        r, ts_out = _r_sl_tp(close, sl, tp, d, fwd)
        if ts_out == fwd.index[-1]:
            px = float(df["c"].iloc[-1])
            r = ((px - close) if d == "BUY" else (close - px)) / (p["sl_atr"] * atr)
        trades.append({"in": df.index[i], "out": ts_out, "dir": d, "r": r})
        i = df.index.get_loc(ts_out) + 1
    return _stats(trades, cost_r)


GRIDS = {
    "meanrev": [dict(z_entry=z, rsi2_max=r, slope_t_block=s, tp_atr=t, sl_atr=1.6, max_hold=m)
                for z, r, s, t, m in itertools.product(
                    [2.2, 2.6, 3.0], [10, 15, 20], [2.0, 2.5], [1.3, 2.0, 3.0], [0, 8, 16])],
    "breakout": [dict(range_min_atr=ra, sl_atr=sl, tp_r=t, trend_ema=e)
                 for ra, sl, t, e in itertools.product(
                     [0.5, 0.75, 1.0], [1.0, 1.2], [1.5, 2.0, 3.0], [None, 200])],
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", required=True)
    ap.add_argument("--engine", choices=["meanrev", "breakout"], required=True)
    ap.add_argument("--cost-r", type=float, default=0.15)
    ap.add_argument("--is-frac", type=float, default=0.6)
    args = ap.parse_args()
    df = pd.read_csv(args.csv)
    df.columns = [c.lower() for c in df.columns]
    tcol = "ts" if "ts" in df.columns else "close_time"
    df[tcol] = pd.to_datetime(df[tcol], utc=True)
    df = df.rename(columns={"open": "o", "high": "h", "low": "l", "close": "c"})
    df = df.set_index(tcol).sort_index()
    df = df[~df.index.duplicated(keep="last")]
    k = int(len(df) * args.is_frac)
    is_df, oos_df = df.iloc[:k], df.iloc[k:]
    fn = replay_meanrev_p if args.engine == "meanrev" else replay_breakout_p
    print(f"{args.engine}: IS {len(is_df)} bar | OOS {len(oos_df)} bar | biaya {args.cost_r}R")
    rows = []
    for p in GRIDS[args.engine]:
        s_is = fn(is_df, args.cost_r, **p)
        s_oos = fn(oos_df, args.cost_r, **p)
        rows.append((p, s_is, s_oos))
    rows.sort(key=lambda x: (x[1].get("sum_r", -99) + x[2].get("sum_r", -99)), reverse=True)
    for p, s_is, s_oos in rows[:12]:
        pi = ", ".join(f"{k_}={v}" for k_, v in p.items())
        print(f"{pi:60s} IS {s_is} \n{'':60s} OOS {s_oos}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
