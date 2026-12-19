#!/usr/bin/env python3
"""RN-082 — Uji ketahanan (robustness) semua mesin, bukan replay ulang.

Tiga uji pada config TERPILIH (bukan optimisasi baru):
  A. Sensitivitas biaya: cost 0.10/0.15/0.20/0.30 R — berapa edge yang selamat.
  B. Geser OOS: segmen terakhir 30%/40%/50% data — apakah tanda (±) stabil.
  C. Tetangga parameter dual-MACD: span ±2 di sekitar default — plateau
     (sehat) vs puncak tunggal (indikasi overfit).

Semua angka = data riil GC=F, aturan replay sama dgn live (pure: exit saat
cross balik, tanpa SL/TP; 1R = ATR14 di bar sinyal).

Pemakaian:
  python research/robustness.py --m5 /tmp/m5.csv --m15 /tmp/m15.csv --d1 /tmp/gc1d.csv
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import compare_bot as cb  # noqa: E402
from research.replay_engines import _stats, bar_minutes, load_csv  # noqa: E402
from research.replay_engines import replay_breakout, replay_meanrev, replay_turtle  # noqa: E402

COSTS = (0.10, 0.15, 0.20, 0.30)
OOS_PCTS = (30, 40, 50)


def replay_pure_params(df: pd.DataFrame, cost_r: float, fast: tuple[int, int],
                       slow: tuple[int, int], cool: int, min_spread: float,
                       trades_out: list | None = None) -> dict:
    """Salinan replay_pure dgn span/cool/min_spread parametrik."""
    c = df["c"]
    mf = c.ewm(span=fast[0], adjust=False).mean() - c.ewm(span=fast[1], adjust=False).mean()
    ms = c.ewm(span=slow[0], adjust=False).mean() - c.ewm(span=slow[1], adjust=False).mean()
    d = (mf - ms).to_numpy()
    xs = np.where(((d[:-1] <= 0) & (d[1:] > 0)) | ((d[:-1] >= 0) & (d[1:] < 0)))[0] + 1
    trades: list[dict] = []
    last_sig, last_dir = -10**9, None
    a = cb.atr_series(df, 14)
    for i_last in range(220, len(df)):
        cands = xs[(xs <= i_last) & (xs > i_last - cb.DM_CROSS_LOOKBACK)]
        if len(cands) == 0:
            continue
        ix = int(cands[-1])
        bull = d[ix] > 0
        direction = "BUY" if bull else "SELL"
        if last_sig == ix or (ix - last_sig) < cool or last_dir == direction:
            continue
        avx = float(a.iloc[ix]) if not np.isnan(a.iloc[ix]) else 0.0
        if avx <= 0 or abs(mf.iloc[ix] - ms.iloc[ix]) / avx < min_spread:
            continue
        entry = float(c.iloc[ix])
        diff = mf - ms
        exit_px = None
        for j in range(ix + 1, len(df)):
            dj = float(diff.iloc[j])
            pj = float(diff.iloc[j - 1])
            if (bull and dj < 0 and pj >= 0) or ((not bull) and dj > 0 and pj <= 0):
                exit_px = float(c.iloc[j])
                break
        if exit_px is None:
            r = float((c.iloc[-1] - entry) * (1 if bull else -1) / avx)
        else:
            r = ((exit_px - entry) if bull else (entry - exit_px)) / avx
        trades.append({"in": df.index[ix], "dir": direction, "r": r})
        last_sig, last_dir = ix, direction
    if trades_out is not None:
        trades_out.extend(trades)
    return _stats(trades, cost_r)


PURE_ENGINES = {
    "dual_macd_m5": dict(fast=(6, 17), slow=(12, 26), cool=6, min_spread=0.10),
    "dual_macd_m5_fib": dict(fast=(5, 13), slow=(13, 34), cool=6, min_spread=0.10),
    "dual_macd_m15": dict(fast=(8, 21), slow=(19, 39), cool=3, min_spread=0.08),
}


def oos_summary(trades: list, cut_ts: pd.Timestamp, cost_r: float) -> dict:
    sub = [t for t in trades if t["in"] >= cut_ts]
    return _stats(sub, cost_r)


def run_pure(name: str, df: pd.DataFrame, cost_r: float) -> list[str]:
    p = PURE_ENGINES[name]
    rows: list[str] = [f"\n### {name}  fast={p['fast']} slow={p['slow']} cool={p['cool']} minSpread={p['min_spread']}"]

    costs_rows = []
    for cr in COSTS:
        s = replay_pure_params(df, cr, **p)
        costs_rows.append(f"| biaya {cr:.2f}R | {s.get('n', 0)} | {s.get('wr_pct', '-')} | {s.get('sum_r', '-')} | {s.get('pf', '-')} | {s.get('max_dd_r', '-')} |")
    rows += ["**A. Sensitivitas biaya**", "| Biaya | n | WR% | SumR | PF | maxDD R |", "|---|---|---|---|---|---|"] + costs_rows

    trades_all: list = []
    replay_pure_params(df, cost_r, trades_out=trades_all, **p)
    n = len(df)
    oos_rows = []
    for pct in OOS_PCTS:
        cut = df.index[int(n * (1 - pct / 100))]
        s = oos_summary(trades_all, cut, cost_r)
        oos_rows.append(f"| OOS {pct}% | {s.get('n', 0)} | {s.get('sum_r', '-')} | {s.get('pf', '-')} |")
    rows += ["**B. Geser titik OOS**", "| Segmen | n | SumR | PF |", "|---|---|---|---|"] + oos_rows

    grid_rows = []
    for df_ in (-2, -1, 0, 1, 2):
        for sf_ in (-2, -1, 0, 1, 2):
            fast = (p["fast"][0] + df_, p["fast"][1] + sf_)
            s = replay_pure_params(df, cost_r, fast=fast, slow=p["slow"], cool=p["cool"], min_spread=p["min_spread"])
            grid_rows.append((fast, s))
    good = sum(1 for _, s in grid_rows if s.get("n", 0) >= 10 and s.get("sum_r", 0) > 0)
    rows.append(f"**C. Tetangga span fast (±2, slow tetap)**: {good}/25 kombinasi positif (n>=10)")
    best = max(grid_rows, key=lambda t: t[1].get("sum_r", -99))
    rows.append(f"- default {p['fast']} -> SumR {replay_pure_params(df, cost_r, **p).get('sum_r')} | tetangga terbaik {best[0]} -> SumR {best[1].get('sum_r')} (n={best[1].get('n')})")
    return rows


def run_meanrev_breakout(name: str, df: pd.DataFrame, cost_r: float) -> list[str]:
    fn = replay_meanrev if name == "meanrev" else replay_breakout
    rows = [f"\n### {name}"]
    cost_rows = []
    for cr in COSTS:
        s = fn(df, cr)
        cost_rows.append(f"| biaya {cr:.2f}R | {s.get('n', 0)} | {s.get('wr_pct', '-')} | {s.get('sum_r', '-')} | {s.get('pf', '-')} | {s.get('max_dd_r', '-')} |")
    rows += ["**A. Sensitivitas biaya**", "| Biaya | n | WR% | SumR | PF | maxDD R |", "|---|---|---|---|---|---|"] + cost_rows
    seg_rows = []
    n = len(df)
    for pct in OOS_PCTS:
        cut = int(n * (1 - pct / 100))
        pre = max(cut - 300, 0)
        s = fn(df.iloc[pre:], cost_r)
        seg_rows.append(f"| OOS {pct}% | {s.get('n', 0)} | {s.get('sum_r', '-')} | {s.get('pf', '-')} |")
    rows += ["**B. Geser titik OOS** (300 bar pre-roll)", "| Segmen | n | SumR | PF |", "|---|---|---|---|"] + seg_rows
    return rows


def run_turtle(df1d: pd.DataFrame, cost_r: float) -> list[str]:
    rows = ["\n### turtle (1d)"]
    cost_rows = []
    for cr in COSTS:
        s = replay_turtle(df1d, cr)
        cost_rows.append(f"| biaya {cr:.2f}R | {s.get('n', 0)} | {s.get('wr_pct', '-')} | {s.get('sum_r', '-')} | {s.get('pf', '-')} | {s.get('max_dd_r', '-')} |")
    rows += ["**A. Sensitivitas biaya**", "| Biaya | n | WR% | SumR | PF | maxDD R |", "|---|---|---|---|---|---|"] + cost_rows
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--m5", default="/tmp/m5.csv")
    ap.add_argument("--m15", default="/tmp/m15.csv")
    ap.add_argument("--d1", default="/tmp/gc1d.csv")
    ap.add_argument("--cost-r", type=float, default=0.15)
    args = ap.parse_args()

    m5, m15, d1 = load_csv(args.m5), load_csv(args.m15), load_csv(args.d1)
    out: list[str] = [f"# Laporan Ketahanan Mesin (RN-082) — biaya dasar {args.cost_r}R/trade\n"]
    for name in PURE_ENGINES:
        df = m5 if "m5" in name else m15
        out += run_pure(name, df, args.cost_r)
    out += run_meanrev_breakout("meanrev", m15, args.cost_r)
    out += run_meanrev_breakout("breakout", m15, args.cost_r)
    out += run_turtle(d1, args.cost_r)

    report = "\n".join(out) + "\n"
    Path("research/robustness_report.md").write_text(report, encoding="utf-8")
    print(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
