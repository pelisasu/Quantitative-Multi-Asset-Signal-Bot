#!/usr/bin/env python3
"""RN-095 — Korelasi drawdown antar-mesin (risiko portofolio).

Pertanyaan: bila dua mesin rugi di hari yang sama, rekap bagus per-mesin
bisa menipu. Alat ini mereplay mesin-mesin compare-bot di JENDELA YANG SAMA
(data M5 60d -> di-resample ke TF masing-masing), lalu mengukur:
  1. korelasi Pearson R-harian antar mesin,
  2. hari drawdown bersamaan (>=2 mesin sedang di bawah equity puncak),
  3. maxDD portofolio rata-sama vs rata-rata maxDD individual.

Jendela sama = syarat korelasi yang jujur. Turtle 1d DISKLUKAN (butuh EMA200
harian = 200+ hari; jendela M5 yfinance hanya 60d) — didokumentasikan jujur.

  python research/drawdown_correlation.py --m5 /tmp/m5.csv
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "research"))

import research.replay_engines as re_eng  # noqa: E402


def resample(df: pd.DataFrame, rule: str) -> pd.DataFrame:
    g = df.resample(rule)
    out = pd.concat([g["o"].first(), g["h"].max(), g["l"].min(), g["c"].last()], axis=1)
    return out.dropna()


def tsmom_trades(df: pd.DataFrame, lookback: int, cost_r: float) -> list[dict]:
    """Replika aturan SWING3 (RN-094): entry flip momentum, exit flip balik."""
    c = df["c"].to_numpy(float)
    mom = np.full(len(c), np.nan)
    mom[lookback:] = c[lookback:] / c[:-lookback] - 1.0
    trades: list[dict] = []
    pos_dir, entry_i = 0, -1
    for i in range(lookback, len(c) - 1):
        d = 1 if mom[i] > 0 else (-1 if mom[i] < 0 else 0)
        if pos_dir == 0 and d != 0:
            pos_dir, entry_i = d, i
        elif pos_dir != 0 and d != pos_dir:
            trades.append({"in": df.index[entry_i], "out": df.index[i],
                           "dir": "BUY" if pos_dir > 0 else "SELL",
                           "r": (c[i] - c[entry_i]) / c[entry_i] * pos_dir})
            pos_dir, entry_i = (d, i) if d != 0 else (0, -1)
    for t in trades:
        t["r"] -= cost_r
    return trades


def capture_engine(name: str, fn, df: pd.DataFrame, cost_r: float) -> list[dict]:
    captured: list[dict] = []
    orig = re_eng._stats

    def spy(trades, cr):
        captured.extend(dict(t) for t in trades)
        return orig(trades, cr)

    re_eng._stats = spy
    try:
        fn(df, cost_r)
    finally:
        re_eng._stats = orig
    for t in captured:
        t["r"] = t["r"] - cost_r
    return captured


def daily_series(trades: list[dict], index: pd.DatetimeIndex) -> pd.Series:
    s = pd.Series(0.0, index=index)
    for t in trades:
        out = pd.Timestamp(t["out"])
        if pd.isna(out):
            continue
        out = out.normalize()
        if out in s.index:
            s.loc[out] += float(t["r"])
    return s


def drawdown_days(daily: pd.Series) -> pd.Series:
    eq = daily.cumsum()
    return eq < eq.cummax()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--m5", default="/tmp/m5.csv")
    ap.add_argument("--cost-r", type=float, default=0.10)
    ap.add_argument("--lookback-tsmom", type=int, default=30)
    args = ap.parse_args()
    cost = args.cost_r

    m5 = re_eng.load_csv(args.m5)
    m15 = resample(m5, "15min")
    h4 = resample(m5, "4h")

    engines: dict[str, list[dict]] = {
        "dual_macd_m5": capture_engine(
            "dual_macd_m5", lambda d, c: re_eng.replay_pure(d, c, "dual_macd_m5"), m5, cost),
        "dual_macd_m5_fib": capture_engine(
            "dual_macd_m5_fib", lambda d, c: re_eng.replay_pure(d, c, "dual_macd_m5_fib"), m5, cost),
        "dual_macd_m15": capture_engine(
            "dual_macd_m15", lambda d, c: re_eng.replay_pure(d, c, "dual_macd_m15"), m15, cost),
        "meanrev": capture_engine("meanrev", re_eng.replay_meanrev, m15, cost),
        "breakout": capture_engine("breakout", re_eng.replay_breakout, m15, cost),
        "SWING3_tsmom": tsmom_trades(h4, args.lookback_tsmom, cost),
    }

    days = pd.date_range(m5.index[0].normalize(), m5.index[-1].normalize(), freq="D")
    daily = pd.DataFrame({k: daily_series(v, days) for k, v in engines.items()})
    names = list(daily.columns)

    print(f"Jendela sama: {days[0].date()} .. {days[-1].date()} ({len(days)} hari), biaya {cost}R")
    print("\nPer mesin (jendela sama):")
    for k in names:
        tr = engines[k]
        rs = np.array([t["r"] for t in tr]) if tr else np.array([])
        print(f"  {k:18s} n={len(tr):4d}  ΣR={rs.sum():+8.2f}  "
              f"WR={100 * (rs > 0).mean() if len(rs) else 0:5.1f}%  "
              f"maxDD={drawdown_days(daily[k]).sum():3d} hari DD")

    corr = daily[names].corr()
    print("\nKorelasi R-harian antar mesin:")
    print(corr.round(2).to_string())

    offdiag = corr.values[np.triu_indices(len(names), 1)]
    offdiag = offdiag[~np.isnan(offdiag)]
    if len(offdiag) == 0:
        print("\nKorelasi pasangan: tidak cukup hari aktif utk dinilai")
    else:
        imax = np.nanargmax(corr.values - np.eye(len(names)) * 9)
        pa, pb = np.unravel_index(imax, corr.shape)
        print(f"\nKorelasi pasangan: rata-rata {offdiag.mean():+.2f}, "
              f"max {offdiag.max():+.2f} ({names[pa]} × {names[pb]}), "
              f"min {offdiag.min():+.2f}")

    dd = pd.DataFrame({k: drawdown_days(daily[k]) for k in names})
    overlap = dd.sum(axis=1)
    dd_days = (overlap >= 2).sum()
    print(f"\nHari DD bersamaan (>=2 mesin di bawah puncak): {dd_days} dari {len(days)} "
          f"({100 * dd_days / len(days):.0f}%) — catatan: seri flat setelah puncak "
          f"juga terhitung DD, jadi angka ini cenderung tinggi.")

    neg = daily < 0
    print("Pasangan: hari rugi bersamaan / hari keduanya aktif-rugi:")
    pair_rows = []
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            both_active = (daily[a] != 0) & (daily[b] != 0)
            both_neg = (neg[a] & neg[b] & both_active).sum()
            act = int(both_active.sum())
            if act:
                pair_rows.append((a, b, int(both_neg), act, both_neg / act))
    pair_rows.sort(key=lambda x: -x[4])
    for a, b, bn, act, p in pair_rows[:5]:
        print(f"  {a} × {b}: {bn}/{act} hari ({100 * p:.0f}%)")

    port = daily.sum(axis=1)
    port_dd = (port.cumsum() - port.cumsum().cummax()).min()
    port_eq = (port / len(names)).cumsum()
    port_dd_scaled = (port_eq - port_eq.cummax()).min()
    indiv_dd = [(daily[k].cumsum() - daily[k].cumsum().cummax()).min() for k in names]
    print(f"\nmaxDD portofolio (bobot 1/{len(names)} per mesin, total risiko = 1R): "
          f"{port_dd_scaled:+.2f}R  vs rata-rata maxDD individual: {np.mean(indiv_dd):+.2f}R")
    print(f"(jika tiap mesin full 1R: {port_dd:+.2f}R — 6x lipat eksposur)")
    print("Catatan jujur: jendela 60 hari = PRELIMINER; turtle 1d tidak ikut "
          "(butuh EMA200 harian); ulangi saat data memanjang.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
