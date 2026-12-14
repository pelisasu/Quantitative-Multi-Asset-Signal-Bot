"""FASE 4 — Strategi SWING H4/D1: Dual-EMA Trend Following + ATR Trailing (Chandelier).

Hipotesis (Carver): tren struktural multi-hari emas; masuk saat EMA cepat di atas
EMA lambat dan harga pullback→lanjut; keluar via trailing stop ATR (biarkan profit
berjalan). Swap & triple swap Rabu diperhitungkan engine. 3 parameter bebas:
ema_fast, ema_slow, atr_trail.
"""
from __future__ import annotations

import pandas as pd

from strategy.common import atr, ema

PARAMS = {"ema_fast": 50, "ema_slow": 200, "atr_trail": 3.0}


def generate_signals(df: pd.DataFrame, params: dict | None = None) -> pd.DataFrame:
    """long_entry saat EMA fast cross ABOVE slow & close>slow; short_entry saat
    cross BELOW & close<slow. sl_dist awal = atr_trail x ATR (chandelier awal)."""
    p = {**PARAMS, **(params or {})}
    out = pd.DataFrame(index=df.index)
    out["long_entry"] = False
    out["short_entry"] = False
    out["sl_dist"] = 0.0
    out["tp_dist"] = 0.0  # swing: exit via trailing stop, bukan TP tetap
    if len(df) < p["ema_slow"] + 5:
        return out

    ef = ema(df["close"], p["ema_fast"])
    es = ema(df["close"], p["ema_slow"])
    a = atr(df, 14)
    cross_up = (ef > es) & (ef.shift(1) <= es.shift(1)) & (df["close"] > es)
    cross_dn = (ef < es) & (ef.shift(1) >= es.shift(1)) & (df["close"] < es)

    sl_d = (p["atr_trail"] * a).astype(float)
    out.loc[cross_up, "long_entry"] = True
    out.loc[cross_dn, "short_entry"] = True
    out["sl_dist"] = sl_d.fillna(0.0)
    return out
