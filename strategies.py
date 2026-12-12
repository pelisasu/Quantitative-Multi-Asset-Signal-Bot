"""strategies.py — Strategi gaya klasik & swing pada bar tertutup.

Dua sinyal primer (model primer utk Meta-Labeling):
- trend_pullback : TREND_EXPANSION — bias EMA HTF + pullback terkonfirmasi.
- mean_reversion : RANGE_CONSOLIDATION — z-score ekstrem dgn invalidasi jelas.

Semua keputusan di bar idx memakai data <= idx. SL/TP = kelipatan ATR eksplisit
dari config (sl_atr_mult/tp1_atr_mult/tp2_atr_mult) — tidak ada angka ajaib.
"""
from __future__ import annotations

from typing import Any, Dict, Optional


def _cfg(section: str, key: str) -> float:
    from config import get
    return get(section, key)


def _base_signal(style: str, direction: str, idx: int, row: Any, regime: dict) -> Dict[str, Any]:
    atr = float(row["atr"])
    entry = float(row["close"])
    sl_m = float(_cfg("strategy", "sl_atr_mult"))
    tp1_m = float(_cfg("strategy", "tp1_atr_mult"))
    tp2_m = float(_cfg("strategy", "tp2_atr_mult"))
    if direction == "BUY":
        sl, tp1, tp2 = entry - sl_m * atr, entry + tp1_m * atr, entry + tp2_m * atr
    else:
        sl, tp1, tp2 = entry + sl_m * atr, entry - tp1_m * atr, entry - tp2_m * atr
    return {
        "style": style,
        "regime": regime["regime"],
        "direction": direction,
        "entry_ref": round(entry, 2),
        "stop_loss": round(sl, 2),
        "take_profit_1": round(tp1, 2),
        "take_profit_2": round(tp2, 2),
        "atr": round(atr, 2),
        "bar_index": int(idx),
        "reason": regime["reason"],
    }


# ---------------------------------------------------------------------------
# Gaya 1: Trend Pullback (TREND_EXPANSION)
# ---------------------------------------------------------------------------
def trend_pullback(df: pd.DataFrame, idx: int, regime: dict) -> Optional[Dict[str, Any]]:
    """Pullback ke zona EMA cepat lalu close searah tren, momentum tidak ekstrem.

    - Bias arah: ema_fast vs ema_slow (<= idx).
    - Pullback: dalam `pullback_lookback` bar terakhir (termasuk t), low/high
      menyentuh radius `pullback_touch_atr*ATR` dari EMA cepat.
    - Konfirmasi: bar t close searah tren; RSI tidak di zona ekstrem berlawanan.
    """
    row = df.iloc[idx]
    if regime["regime"] != "TREND_EXPANSION" or pd.isna(row["atr"]) or float(row["atr"]) <= 0:
        return None
    ef, es = float(row["ema_fast"]), float(row["ema_slow"])
    atr = float(row["atr"])
    if ef > es:
        direction = "BUY"
    elif ef < es:
        direction = "SELL"
    else:
        return None

    lb = int(_cfg("strategy", "pullback_lookback"))
    radius = float(_cfg("strategy", "pullback_touch_atr")) * atr
    touched = False
    for j in range(max(0, idx - lb + 1), idx + 1):
        if direction == "BUY" and abs(float(df["low"].iloc[j]) - ef) <= radius:
            touched = True
        elif direction == "SELL" and abs(float(df["high"].iloc[j]) - ef) <= radius:
            touched = True
    if not touched:
        return None

    close = float(row["close"])
    rsi = float(row["rsi"]) if pd.notna(row["rsi"]) else 50.0
    if direction == "BUY":
        if close <= ef:  # belum close di atas EMA = pullback belum selesai
            return None
        if rsi >= float(_cfg("strategy", "rsi_long_max")):
            return None  # momentum ekstrem atas — jangan kejar
    else:
        if close >= ef:
            return None
        if rsi <= float(_cfg("strategy", "rsi_short_min")):
            return None

    sig = _base_signal("trend_pullback", direction, idx, row, regime)
    sig["setup"] = f"pullback ke EMA{int(_cfg('strategy', 'ema_fast'))} arah {direction}"
    return sig


# ---------------------------------------------------------------------------
# Gaya 2: Mean Reversion terukur (RANGE_CONSOLIDATION)
# ---------------------------------------------------------------------------
def mean_reversion(df: pd.DataFrame, idx: int, regime: dict) -> Optional[Dict[str, Any]]:
    """Z-score ekstrem di rezim range; SL di luar band, TP menuju mean.

    Invalidasi jelas: |z| < zscore_entry saat close kembali = tidak ada sinyal.
    """
    row = df.iloc[idx]
    if regime["regime"] != "RANGE_CONSOLIDATION" or pd.isna(row["atr"]) or float(row["atr"]) <= 0:
        return None
    z = row["zscore"]
    if pd.isna(z):
        return None
    z = float(z)
    if abs(z) < float(_cfg("strategy", "zscore_entry")):
        return None
    direction = "SELL" if z > 0 else "BUY"
    sig = _base_signal("mean_reversion", direction, idx, row, regime)
    sig["setup"] = f"zscore={z:+.2f} di luar band, balik ke mean"
    return sig


# ---------------------------------------------------------------------------
# Filter makro (bobot bias, BUKAN pemicu entry mentah)
# ---------------------------------------------------------------------------
def macro_bias(real_yield_delta: Optional[float]) -> int:
    """Arah bias makro dari perubahan real yield (DFII10, FRED).

    Logika ekonomi standar: real yield NAIK -> tekanan turun emas (bias SELL),
    real yield TURUN -> bias BUY. Delta dalam poin persentase.
    Return +1 (BUY), -1 (SELL), 0 (netral/tidak ada data — fail-closed).
    Ambang +/-0.10 poin = minimal perubahan yang dianggap bermakna (eksplisit).
    """
    if real_yield_delta is None:
        return 0
    if real_yield_delta <= -0.10:
        return 1
    if real_yield_delta >= 0.10:
        return -1
    return 0


def apply_macro_filter(sig: Optional[Dict[str, Any]], real_yield_delta: Optional[float]) -> Optional[Dict[str, Any]]:
    """Sinyal makro-netral atau bertentangan dengan bias makro -> ditahan."""
    if sig is None:
        return None
    bias = macro_bias(real_yield_delta)
    if bias == 0:
        return sig
    if (sig["direction"] == "BUY" and bias > 0) or (sig["direction"] == "SELL" and bias < 0):
        sig = dict(sig)
        sig["macro_aligned"] = True
        return sig
    return None  # bertentangan arah makro -> tahan (disiplin, bukan kejar angka)


def generate_primary_signal(df: pd.DataFrame, idx: int, regime: dict,
                            real_yield_delta: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """Dispatcher model primer sesuai rezim (satukan kedua gaya + filter makro)."""
    sig = None
    if regime["regime"] == "TREND_EXPANSION":
        sig = trend_pullback(df, idx, regime)
    elif regime["regime"] == "RANGE_CONSOLIDATION":
        sig = mean_reversion(df, idx, regime)
    return apply_macro_filter(sig, real_yield_delta)


# numpy/pandas hanya butuh type ops di atas — import eksplisit untuk kejelasan
import pandas as pd  # noqa: E402
