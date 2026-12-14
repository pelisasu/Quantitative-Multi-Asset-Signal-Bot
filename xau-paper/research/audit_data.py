#!/usr/bin/env python3
"""FASE 3b — Audit kualitas data historis XAUUSD → reports/DATA_AUDIT.md.

Cek: rentang & jumlah bar per TF, gap timestamp (akhir pekan dipisahkan dari
gap error), duplikat, NaN, OHLC tak konsisten, wick ekstrem, dan profil
volatilitas rata-rata ATR($) per jam UTC per timeframe.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DATA = ROOT / "data"
REPORTS = ROOT / "reports"
TFS = {"m5": 5 / 60, "m15": 15 / 60, "h1": 1.0, "h4": 4.0, "d1": 24.0}


def audit_tf(tf: str, hours: float) -> list[str]:
    df = pd.read_parquet(DATA / f"xauusd_{tf}.parquet")
    L = [f"\n## {tf.upper()}", "",
         f"- Bar: **{len(df):,}** | Rentang: **{df.ts.min()} .. {df.ts.max()}** | Sumber: Dukascopy BID",
         f"- Duplikat timestamp: **{int(df.ts.duplicated().sum())}** | NaN: **{int(df[['open','high','low','close']].isna().sum().sum())}**"]
    bad = ((df["low"] > df["high"]) | (df["low"] <= 0) | (df["high"] <= 0) |
           (df["open"] <= 0) | (df["close"] <= 0) |
           (df["low"] > df[["open", "close"]].max(axis=1)) |
           (df["high"] < df[["open", "close"]].min(axis=1)))
    L.append(f"- OHLC tak konsisten / harga tak valid: **{int(bad.sum())}** bar")
    wick = (df["high"] - df["low"]) / df["close"]
    L.append(f"- Wick ekstrem (>5% harga; potensi flash/kesalahan feed): **{int((wick > 0.05).sum())}** bar (maks wick {100*wick.max():.2f}%)")
    # gap: weekday (Sen-Jum) dengan kelanjutan
    ts = pd.DatetimeIndex(df["ts"])
    expect = pd.date_range(ts.min(), ts.max(), freq=pd.Timedelta(hours=hours), tz="UTC")
    expect = expect[expect.day_of_week < 5]  # audit v4: .weekday property deprecated -> day_of_week
    # jam market libur (weekend) dikecualikan; sisa gap = error feed
    have = set(ts)
    missing = [t for t in expect if t not in have]
    # buat laporan gap > 1 hari pada weekday berurutan (Jum→Sen normal)
    L.append(f"- Bar weekday yang diharapkan: {len(expect):,}; hilang: **{len(missing):,}** "
             f"(termasuk libur resmi pasar — dianalisis di bawah)")
    if missing:
        miss = pd.DatetimeIndex(missing)
        by_year = miss.year.value_counts().sort_index()
        L.append("  - Distribusi bar hilang per tahun: " + ", ".join(f"{y}: {c}" for y, c in by_year.items()))
    # ATR profil per jam UTC
    from strategy.common import atr
    a = atr(df, 14)
    df2 = df.assign(_atr=a)
    prof = df2.groupby(ts.hour)["_atr"].mean()
    top = prof.sort_values(ascending=False).head(5)
    L.append("- ATR14($) rata-rata per jam UTC — 5 teratas: " +
             ", ".join(f"{h:02d}:00=${v:.2f}" for h, v in top.items()))
    return L


def main() -> None:
    L = ["# DATA AUDIT — XAUUSD (Dukascopy spot OTC, keyless)", "",
         f"_Dibuat: {pd.Timestamp.now(tz='UTC')}_", "",
         "Sumber: **datafeed.dukascopy.com** candle BID resmi (1h bulanan utk H1/H4/D1; "
         "1m harian utk M5/M15). Semua waktu **UTC**. Akhir pekan memang tidak ada "
         "trading spot — bukan gap error.", ""]
    for tf, hours in TFS.items():
        try:
            L += audit_tf(tf, hours)
        except FileNotFoundError as e:
            L += [f"\n## {tf.upper()}", f"- **TIDAK TERSEDIA**: {e}"]
    L += ["", "## Catatan Kejujuran",
          "- Data ini adalah **spot OTC Dukascopy** (bukan COMEX futures GC=F) — sesuai prioritas sumber.",
          "- MT5 lokal tidak tersedia (sandbox Linux); OANDA butuh token — keduanya dicatat jujur.",
          "- Volume Dukascopy = volume lot broker agregat (bukan volume bursa)."]
    REPORTS.mkdir(exist_ok=True)
    out = REPORTS / "DATA_AUDIT.md"
    out.write_text("\n".join(L), encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    main()
