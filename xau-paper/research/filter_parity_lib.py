"""R-17: Filter Parity Audit — logika gerbang live-only untuk replay historis.

Audit eksternal v4.9.11 (Bagian 2 #3.3): 5 filter live (5-layer, DXY 1h, DFII10,
BTC 1h) tidak pernah diuji di backtest, sehingga tidak ada bukti empiris bahwa
filter itu menaikkan PF (bukan sekadar membuang sinyal bagus). Lib ini MIRROR
1:1 aturan veto di `evaluate_signal()` produksi (v4.9.12), point-in-time
(tanpa look-ahead), sehingga bisa direplay di data historis Dukascopy.

Aturan produksi yang dicerminkan (bot.py, evaluate_signal):
- DFII10 : delta 6-obs FRED; BUY ditolak jika delta >= +0.15 dan
           score < max(threshold+8, 74); SELL cermin (delta <= -0.15).
- DXY 1h : BULL (c>e20>e50) z>=0.85 rsi>=58 => veto BUY; BEAR z<=-0.85 rsi<=42
           => veto SELL; veto efektif jika setup==BREAKOUT atau score < max(th+10, 78).
- 5-layer: struktur CHOPPY / verdict LEWATI -> veto; arah berlawanan bias -> veto;
           BREAKOUT dengan ruang_atr < 0.75 -> veto.

DISIPLIN POINT-IN-TIME:
- DFII10 daily dipakai hanya observasi bertanggal <= ts - lag_days (fail-safe
  lag 1 hari; FRED rilis harian sore ET).
- Bar HTF hanya yang SUDAH TERTUTUP pada close bar entry (open + htf_sec <=
  ent_close_ts) — identik dgn align_htf_idx() produksi.
- Bar entry hanyalah bar tertutup <= i (bar i sendiri sudah tutup pada
  ent_close_ts[i], bar jalan tidak pernah disertakan).
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

import bot

DFII10_LIVE_THRESHOLD = 0.15
DFII10_SCORE_MARGIN = 8
DFII10_SCORE_FLOOR = 74

DXY_Z = 0.85
DXY_RSI_BULL = 58.0
DXY_RSI_BEAR = 42.0
DXY_SCORE_MARGIN = 10
DXY_SCORE_FLOOR = 78

FIVE_LAYER_MIN_RUANG = 0.75


# ---------------------------------------------------------------- DFII10 (FRED daily)
def dfii10_build_series(csv_text: str) -> List[Tuple[str, float]]:
    """Parse fredgraph.csv (format identik dgn parser _fred_series produksi)."""
    out: List[Tuple[str, float]] = []
    lines = csv_text.strip().splitlines()
    for ln in lines[1:]:
        if not ln.strip():
            continue
        parts = ln.split(",")
        if len(parts) < 2:
            continue
        try:
            out.append((parts[0].strip(), float(parts[1])))
        except (TypeError, ValueError):
            continue
    return out


def dfii10_delta_at(
    series: List[Tuple[str, float]],
    ts_utc: datetime,
    lag_days: int = 1,
    lookback: int = 6,
) -> Optional[float]:
    """Delta 6-observasi point-in-time: hanya obs bertanggal <= ts - lag_days.

    Mirror _fred_last(series, obs_lookback=6): delta = last - vals[-1-lookback].
    None bila observasi tersedia < lookback+1 (gerbang live juga fail-open None).
    """
    cutoff = (ts_utc - timedelta(days=lag_days)).strftime("%Y-%m-%d")
    vals = [v for d, v in series if d <= cutoff]
    if len(vals) < lookback + 1:
        return None
    return round(vals[-1] - vals[len(vals) - 1 - lookback], 3)


def dfii10_veto(direction: str, score: int, threshold: int, delta: Optional[float]) -> bool:
    """Mirror persis gerbang DFII10 di evaluate_signal (fail-open bila delta None)."""
    if delta is None:
        return False
    macro_req = max(threshold + DFII10_SCORE_MARGIN, DFII10_SCORE_FLOOR)
    if direction == "BUY" and delta >= DFII10_LIVE_THRESHOLD and score < macro_req:
        return True
    if direction == "SELL" and delta <= -DFII10_LIVE_THRESHOLD and score < macro_req:
        return True
    return False


# ---------------------------------------------------------------- DXY 1h (yfinance)
def dxy_impulse_row(ind_row: pd.Series) -> Optional[Dict[str, Any]]:
    """Metric impulse DXY dari SATU baris indikator (kolom hasil compute_indicators).

    Mirror _dxy_intraday_impulse: trend = c>e20>e50 (BULL) / c<e20<e50 (BEAR);
    z = (c - e20)/atr. Semua kolom rolling -> kausal per bar.
    """
    try:
        c = float(ind_row["Close"])
        e20 = float(ind_row["ema20"])
        e50 = float(ind_row["ema50"])
        atr = float(ind_row["atr14"])
        rsi = float(ind_row["rsi14"])
    except (KeyError, TypeError, ValueError):
        return None
    if not all(math.isfinite(x) for x in (c, e20, e50, atr, rsi)) or atr <= 0:
        return None
    z = (c - e20) / atr
    if c > e20 > e50:
        trend = "BULL"
    elif c < e20 < e50:
        trend = "BEAR"
    else:
        trend = "NEUTRAL"
    return {"trend": trend, "z": round(z, 2), "rsi": round(rsi, 1)}


def dxy_veto(
    direction: str, score: int, threshold: int, setup_name: str,
    imp: Optional[Dict[str, Any]],
) -> bool:
    """Mirror persis gerbang DXY 1h di evaluate_signal (fail-open bila imp None)."""
    if imp is None:
        return False
    surge = imp["trend"] == "BULL" and imp["z"] >= DXY_Z and imp["rsi"] >= DXY_RSI_BULL
    crash = imp["trend"] == "BEAR" and imp["z"] <= -DXY_Z and imp["rsi"] <= DXY_RSI_BEAR
    if (direction == "BUY" and surge) or (direction == "SELL" and crash):
        return setup_name == "BREAKOUT" or score < max(threshold + DXY_SCORE_MARGIN, DXY_SCORE_FLOOR)
    return False


# ---------------------------------------------------------------- 5-layer (analyzer bot)
def htf_slice_closed(df_htf: pd.DataFrame, ent_close_ts: float, htf_sec: int) -> pd.DataFrame:
    """HTF bars yang SUDAH TERTUTUP pada ent_close_ts (paritas align_htf_idx)."""
    cut = ent_close_ts - float(htf_sec)
    # detik sejak epoch — unit-independent (asi8 bisa us/ns tergantung build pandas)
    opens = np.asarray(
        (df_htf.index.tz_convert("UTC") - pd.Timestamp(0, tz="UTC")) // pd.Timedelta(seconds=1),
        dtype=np.int64,
    )
    pos = int(np.searchsorted(opens, int(cut), side="right"))
    return df_htf.iloc[:pos]


def ent_slice_closed(df_ent: pd.DataFrame, i: int) -> pd.DataFrame:
    """Entry bars tertutup sampai bar i inklusif (bar i tutup pada ent_close_ts[i])."""
    return df_ent.iloc[: i + 1]


def five_layer_veto(
    df_htf_slice: pd.DataFrame,
    df_ent_slice: pd.DataFrame,
    mode: str,
    direction: str,
    setup_name: str,
) -> Tuple[bool, str]:
    """Mirror persis 3 aturan veto 5-layer di evaluate_signal.

    Return (veto, alasan). Memanggil analyze_xau_5layer_df produksi apa adanya.
    """
    r = bot.analyze_xau_5layer_df(df_htf_slice, df_ent_slice, mode, spread_pts=0.35, news_active=False)
    if r.get("struktur") == "CHOPPY" or r.get("verdict") == "LEWATI (NO TRADE)":
        return True, f"5L_choppy({r.get('verdict')})"
    if (direction == "BUY" and r.get("bias") == "BEARISH") or (
        direction == "SELL" and r.get("bias") == "BULLISH"
    ):
        return True, f"5L_bias({r.get('bias')})"
    if setup_name == "BREAKOUT" and float(r.get("ruang_atr", 1.0)) < FIVE_LAYER_MIN_RUANG:
        return True, "5L_ruang"
    return False, ""
