"""regime_engine.py — Klasifikasi rezim pasar XAUUSD.

Tiga rezim sesuai AGENTS.MD Bagian 2 Tahap 2 (+ TRANSITION untuk zona abu-abu):
- EXTREME_VOLATILITY     : ATR z-score >= spike ATAU spread > cap -> blokir sinyal.
- TREND_EXPANSION        : arah EMA jelas + ATR ekspansi + Hurst >= 0.55.
- RANGE_CONSOLIDATION    : harga dalam rentang + volatilitas tenang + Hurst <= 0.45.
- TRANSITION             : sisanya (0.45 < H < 0.55 atau sinyal campuran) -> filter diperketat.
"""
from __future__ import annotations

from typing import Optional

import numpy as np
import pandas as pd

TREND = "TREND_EXPANSION"
RANGE = "RANGE_CONSOLIDATION"
EXTREME = "EXTREME_VOLATILITY"
TRANSITION = "TRANSITION"


def hurst_exponent(prices: np.ndarray, max_lag: int = 20) -> Optional[float]:
    """Eksponen Hurst via varians selisih-lag pada log harga (metode sama dgn bot.py).

    H ~= 0.5 random walk; > 0.5 trending; < 0.5 mean-reverting.
    Return None bila data tidak cukup (>= max_lag*4 titik) — pemanggil wajib
    memperlakukan None sebagai TRANSITION (fail-closed, bukan menebak).
    """
    prices = np.asarray(prices, dtype=float)
    prices = prices[np.isfinite(prices)]
    if len(prices) < max_lag * 4:
        return None
    logp = np.log(prices)
    lags = range(2, max_lag + 1)
    variances = [np.var(logp[lag:] - logp[:-lag]) for lag in lags]
    lags_arr = np.array(list(lags), dtype=float)
    valid = np.isfinite(variances) & (np.array(variances) > 0)
    if valid.sum() < 5:
        return None
    slope = np.polyfit(np.log(lags_arr[valid]), np.log(np.array(variances)[valid]), 1)[0]
    return float(0.5 * slope)


def _cfg(section: str, key: str) -> float:
    from config import get
    return get(section, key)


def classify_regime(df: pd.DataFrame, idx: int, spread: Optional[float] = None,
                    hurst_window: int = 300) -> dict:
    """Klasifikasi rezim pada bar idx. SEMUA input kausal (data <= idx).

    Return dict: {regime, hurst, atr, atr_z, reason} — reason untuk forensik
    "kenapa bot diam / kenapa sinyal keluar".
    """
    if idx < int(_cfg("regime", "atr_window")) or idx >= len(df):
        return {"regime": TRANSITION, "hurst": None, "atr": None, "atr_z": None,
                "reason": "data tidak cukup"}
    row = df.iloc[idx]

    atr = float(row["atr"]) if pd.notna(row["atr"]) else None
    atr_z = float(row["atr_z"]) if pd.notna(row["atr_z"]) else None

    # 1) EXTREME_VOLATILITY — prioritas tertinggi (fail-closed)
    if atr_z is not None and atr_z >= float(_cfg("regime", "atr_spike_z")):
        return {"regime": EXTREME, "hurst": None, "atr": atr, "atr_z": atr_z,
                "reason": f"atr_z={atr_z:.2f} >= spike"}
    if spread is not None and atr is not None and atr > 0:
        if float(spread) > float(_cfg("regime", "base_spread_xau")) * \
                float(_cfg("regime", "spread_cap_ratio")):
            return {"regime": EXTREME, "hurst": None, "atr": atr, "atr_z": atr_z,
                    "reason": f"spread={spread:.2f} melewati cap"}

    # 2) Hurst pada window ke belakang saja (<= idx)
    h0 = max(0, idx - hurst_window + 1)
    hurst = hurst_exponent(df["close"].iloc[h0:idx + 1].to_numpy())

    # 3) Arah EMA + ekspansi ATR
    ef, es = row["ema_fast"], row["ema_slow"]
    trend_dir = 0
    if pd.notna(ef) and pd.notna(es):
        if ef > es:
            trend_dir = 1
        elif ef < es:
            trend_dir = -1
    expanding = atr_z is not None and atr_z >= float(_cfg("regime", "atr_expansion_z"))

    # 4) Range terukur
    lb = int(_cfg("regime", "range_band_lookback"))
    h0r = max(0, idx - lb + 1)
    band = float(df["high"].iloc[h0r:idx + 1].max() - df["low"].iloc[h0r:idx + 1].min())
    quiet = atr_z is None or atr_z < float(_cfg("regime", "atr_expansion_z"))
    bounded = atr is not None and band < float(_cfg("regime", "range_band_atr_mult")) * atr

    if hurst is not None and trend_dir != 0 and expanding and \
            hurst >= float(_cfg("regime", "hurst_trending_min")):
        return {"regime": TREND, "hurst": hurst, "atr": atr, "atr_z": atr_z,
                "reason": f"H={hurst:.2f}>=trending & ATR ekspansi & arah EMA"}
    if hurst is not None and quiet and bounded and \
            hurst <= float(_cfg("regime", "hurst_meanrev_max")):
        return {"regime": RANGE, "hurst": hurst, "atr": atr, "atr_z": atr_z,
                "reason": f"H={hurst:.2f}<=meanrev & range terbatas & vol tenang"}
    return {"regime": TRANSITION, "hurst": hurst, "atr": atr, "atr_z": atr_z,
            "reason": "zona transisi / sinyal campuran (filter diperketat)"}
