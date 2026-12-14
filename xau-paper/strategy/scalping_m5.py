"""FASE 4 — Strategi SCALPING M5: Volatility Compression Micro-Breakout.

Hipotesis mikrostruktur: setelah kompresi volatilitas (ATR% rendah),
breakout mikro di sesi likuiditas puncak cenderung berlanjut beberapa bar
(sapuan likuiditas → ekspansi). SL & TP selalu > 4x spread normal (0.30x4=1.20):
SL = 1.5xATR; di sesi aktif ATR M5 umumnya >= 0.8 → SL >= 1.2 $/oz ✓ (divalidasi tes).

4 parameter bebas (maks): breakout_lb, comp_q, sl_atr, tp_rr.
Sesi: HANYA London Open 07:00-10:30 UTC & NY/Overlap 12:30-16:30 UTC.
Output: kolom sinyal per bar (dihitung dgn data <= close bar tsb; eksekusi open t+1).
"""
from __future__ import annotations

import pandas as pd

from strategy.common import atr

PARAMS = {"breakout_lb": 12, "comp_q": 0.30, "sl_atr": 1.5, "tp_rr": 1.6}
COMP_LOOKBACK = 288  # konstanta: 1 hari penuh bar M5 (bukan param bebas)

SESSIONS_UTC = [((7, 0), (10, 30)), ((12, 30), (16, 30))]


def in_liquid_session(ts: pd.Timestamp) -> bool:
    m = ts.hour * 60 + ts.minute
    for (h1, m1), (h2, m2) in SESSIONS_UTC:
        if (h1 * 60 + m1) <= m < (h2 * 60 + m2):
            return True
    return False


def generate_signals(df: pd.DataFrame, params: dict | None = None) -> pd.DataFrame:
    """Kolom output: long_entry, short_entry, sl_dist, tp_dist (semua $/oz).
    Kausal: hanya memakai bar <= t (rolling shift(1) utk breakout level)."""
    p = {**PARAMS, **(params or {})}
    out = pd.DataFrame(index=df.index)
    out["long_entry"] = False
    out["short_entry"] = False
    out["sl_dist"] = 0.0
    out["tp_dist"] = 0.0
    if len(df) < max(p["breakout_lb"], 30) + 5:
        return out

    a = atr(df, 14)
    atr_pct = a / df["close"]
    comp_rank = atr_pct.rolling(COMP_LOOKBACK, min_periods=COMP_LOOKBACK).rank(pct=True)
    hh = df["high"].rolling(p["breakout_lb"]).max().shift(1)
    ll = df["low"].rolling(p["breakout_lb"]).min().shift(1)

    ts = df["ts"]
    sess = ts.map(in_liquid_session)
    compressed = (comp_rank.shift(1) < p["comp_q"]).fillna(False)

    long_sig = (df["close"] > hh) & compressed & sess & (a > 0)
    short_sig = (df["close"] < ll) & compressed & sess & (a > 0)

    sl_d = (p["sl_atr"] * a).astype(float)
    out.loc[long_sig, "long_entry"] = True
    out.loc[short_sig, "short_entry"] = True
    out["sl_dist"] = sl_d.fillna(0.0)
    out["tp_dist"] = (p["tp_rr"] * sl_d).fillna(0.0)
    return out
