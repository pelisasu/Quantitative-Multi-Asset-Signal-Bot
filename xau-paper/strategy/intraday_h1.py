"""FASE 4 — Strategi INTRADAY M15/H1: London-NY Session Breakout + filter tren HTF.

Hipotesis: breakout rentang 24 jam terakhir selama ekspansi sesi London/NY
berlanjut searah tren harian (EMA200 M15) sampai akhir sesi.
WAJIB flat sebelum 21:30 UTC (bebas overnight swap & weekend gap).
4 parameter bebas: range_lb, trend_ema, sl_atr, tp_rr.
"""
from __future__ import annotations

import pandas as pd

from strategy.common import atr, ema

PARAMS = {"range_lb": 96, "trend_ema": 200, "sl_atr": 2.0, "tp_rr": 2.0}

SESSION_START = (7, 0)    # 07:00 UTC (London)
SESSION_END = (19, 0)     # 19:00 UTC (akhir NY aktif)
FORCE_CLOSE = (21, 30)    # 21:30 UTC — wajib flat


def before_force_close(ts: pd.Timestamp) -> bool:
    return (ts.hour * 60 + ts.minute) < (FORCE_CLOSE[0] * 60 + FORCE_CLOSE[1])


def in_entry_session(ts: pd.Timestamp) -> bool:
    m = ts.hour * 60 + ts.minute
    return (SESSION_START[0] * 60 + SESSION_START[1]) <= m < (SESSION_END[0] * 60 + SESSION_END[1])


def generate_signals(df: pd.DataFrame, params: dict | None = None) -> pd.DataFrame:
    p = {**PARAMS, **(params or {})}
    out = pd.DataFrame(index=df.index)
    out["long_entry"] = False
    out["short_entry"] = False
    out["sl_dist"] = 0.0
    out["tp_dist"] = 0.0
    if len(df) < max(p["range_lb"], p["trend_ema"]) + 5:
        return out

    a = atr(df, 14)
    e = ema(df["close"], p["trend_ema"])
    hh = df["high"].rolling(p["range_lb"]).max().shift(1)
    ll = df["low"].rolling(p["range_lb"]).min().shift(1)
    ts = df["ts"]
    sess = ts.map(in_entry_session)

    long_sig = (df["close"] > hh) & (df["close"] > e) & sess & (a > 0)
    short_sig = (df["close"] < ll) & (df["close"] < e) & sess & (a > 0)

    sl_d = (p["sl_atr"] * a).astype(float)
    out.loc[long_sig, "long_entry"] = True
    out.loc[short_sig, "short_entry"] = True
    out["sl_dist"] = sl_d.fillna(0.0)
    out["tp_dist"] = (p["tp_rr"] * sl_d).fillna(0.0)
    return out
