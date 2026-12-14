"""Komponen bersama: indikator kausal (bebas look-ahead) + konstanta biaya XAUUSD.

Aturan biaya (AGENTS.md §5):
  - Spread normal $0.30/oz (rentang broker nyata $0.25-0.35)
  - Spread rollover $1.50/oz pada 21:55-23:05 UTC (spike nyata likuiditas tipis)
  - Komisi ECN $7/lot round-turn = $3.5/lot/sisi = $0.035 per 0.01 lot per sisi
  - Slippage $0.12/oz per sisi (rentang $0.10-0.15)
  - Swap overnight (ASUMSI broker-typical, dilaporkan jujur & di-stress 2x):
    long -$13/lot/malam, short +$1/lot/malam, Rabu triple.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

# ---- Konstanta biaya (semua dalam USD) ----
SPREAD_NORMAL = 0.30          # $/oz
SPREAD_ROLLOVER = 1.50        # $/oz, jendela 21:55-23:05 UTC
SLIPPAGE = 0.12               # $/oz per sisi
COMMISSION_PER_LOT_SIDE = 3.5 # $/lot per sisi (ECN $7 RT)
SWAP_LONG_PER_LOT_NIGHT = -13.0   # $/lot/malam (asumsi konservatif)
SWAP_SHORT_PER_LOT_NIGHT = 1.0    # $/lot/malam (asumsi)
SWAP_WEDNESDAY_MULTIPLIER = 3.0
CONTRACT_OZ = 100.0           # 1.0 lot = 100 troy oz
LOT_STEP = 0.01
MIN_LOT = 0.01

# ---- Sesi (UTC) ----
# jendela rollover dicek via fungsi in_rollover()


def in_rollover(ts: pd.Timestamp) -> bool:
    """Jendela spread spike 21:55-23:05 UTC."""
    minutes = ts.hour * 60 + ts.minute
    return (21 * 60 + 55) <= minutes <= (23 * 60 + 5)


def spread_at(ts: pd.Timestamp, stress: float = 1.0) -> float:
    s = SPREAD_ROLLOVER if in_rollover(ts) else SPREAD_NORMAL
    return s * stress


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    """ATR Wilder (kausal)."""
    h, l, c = df["high"], df["low"], df["close"]
    pc = c.shift(1)
    tr = pd.concat([(h - l), (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1.0 / n, min_periods=n, adjust=False).mean()


def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, min_periods=n, adjust=False).mean()


def lot_floor(risk_usd: float, sl_dist: float) -> float:
    """Ukuran lot dengan FLOOR ke 0.01 (JANGAN dibulatkan ke atas).
    Risiko per 1.0 lot = sl_dist($/oz) x 100 oz."""
    if sl_dist <= 0 or risk_usd <= 0 or not np.isfinite(sl_dist) or not np.isfinite(risk_usd):
        return 0.0
    raw = risk_usd / (sl_dist * CONTRACT_OZ)
    return float(np.floor(raw / LOT_STEP)) * LOT_STEP


def min_capital_for(sl_dist: float, risk_pct: float = 0.01) -> float:
    """Modal minimum agar SL dpt dijalankan dgn lot 0.01 & risiko <= risk_pct.
    risiko(0.01 lot) = sl_dist; butuh sl_dist <= risk_pct*C -> C >= sl_dist/risk_pct."""
    if sl_dist <= 0:
        return 0.0
    return sl_dist / risk_pct


def swap_cost(lots: float, side: int, nights: int, wednesdays: int) -> float:
    """Biaya swap total ($). side: +1 long, -1 short."""
    per_night = SWAP_LONG_PER_LOT_NIGHT if side > 0 else SWAP_SHORT_PER_LOT_NIGHT
    normal = nights - wednesdays
    return (normal * per_night + wednesdays * per_night * SWAP_WEDNESDAY_MULTIPLIER) * lots
