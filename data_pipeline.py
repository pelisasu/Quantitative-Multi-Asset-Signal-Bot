"""data_pipeline.py — Pengolahan data kausal & sinkronisasi harga XAUUSD.

ATURAN KERAS:
- Hanya bar tertutup (`close`) yang diproses.
- SEMUA fitur kausal: hanya memakai data pada waktu <= t. Dilarang t+1.
  (Diujikan otomatis di backtest_and_tests.py: TestAntiLookAhead.)
- `raw_feed_price`, `calibration_offset`, `execution_price` dipisah tegas.
"""
from __future__ import annotations

from typing import Dict, Optional

import numpy as np
import pandas as pd

REQUIRED_COLS = ("timestamp", "open", "high", "low", "close")


# ---------------------------------------------------------------------------
# 1. Pembersihan & validasi OHLCV (bar tertutup saja)
# ---------------------------------------------------------------------------
def sanitize_ohlcv(df: pd.DataFrame) -> pd.DataFrame:
    """Validasi & bersihkan OHLCV: kolom wajib, urut waktu, bar unik, OHLC logis.

    Bar dengan NaN pada close atau high<low dibuang (data rusak, bukan diisi ulang).
    """
    if df is None or len(df) == 0:
        return pd.DataFrame(columns=list(REQUIRED_COLS) + ["volume"])
    out = df.copy()
    missing = [c for c in REQUIRED_COLS if c not in out.columns]
    if missing:
        raise ValueError(f"kolom wajib hilang: {missing}")
    if "volume" not in out.columns:
        out["volume"] = 0.0
    out["timestamp"] = pd.to_datetime(out["timestamp"], utc=True)
    out = out.dropna(subset=["close", "open", "high", "low"])
    out = out[(out["high"] >= out["low"]) & (out["close"] > 0) & (out["open"] > 0)]
    out = out.sort_values("timestamp").drop_duplicates("timestamp", keep="last")
    return out.reset_index(drop=True)


# ---------------------------------------------------------------------------
# 2. Pemisahan harga feed vs eksekusi (Bagian 1.3 AGENTS.MD)
# ---------------------------------------------------------------------------
def split_price_identity(raw_feed_price: float, calibration_offset: float = 0.0) -> Dict[str, float]:
    """Pisahkan eksplisit tiga identitas harga. Offset di-validasi cap ±max_pct."""
    cap_pct = float(_cfg("price", "max_calibration_offset_pct"))
    if raw_feed_price <= 0:
        raise ValueError(f"raw_feed_price tidak wajar: {raw_feed_price}")
    offset_pct = abs(calibration_offset) / raw_feed_price * 100.0
    if offset_pct > cap_pct:
        raise ValueError(
            f"offset kalibrasi {calibration_offset:+.2f} = {offset_pct:.2f}% "
            f"> cap {cap_pct}% — ditolak (anti salah titik harga)"
        )
    return {
        "raw_feed_price": float(raw_feed_price),
        "calibration_offset": float(calibration_offset),
        "execution_price": round(float(raw_feed_price) + float(calibration_offset), 2),
    }


def _cfg(section: str, key: str) -> float:
    from config import get
    return get(section, key)


# ---------------------------------------------------------------------------
# 3. Fitur kausal (hanya data <= t)
# ---------------------------------------------------------------------------
def true_range(df: pd.DataFrame) -> pd.Series:
    """True Range klasik (Wilder). Bar pertama = high-low (tanpa close t-1)."""
    prev_close = df["close"].shift(1)
    tr = pd.concat(
        [
            df["high"] - df["low"],
            (df["high"] - prev_close).abs(),
            (df["low"] - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return tr


def add_causal_features(df: pd.DataFrame, spread: Optional[pd.Series] = None) -> pd.DataFrame:
    """Tambahkan fitur kausal. Setiap fitur di bar t hanya memakai data <= t.

    - atr: rolling mean dari True Range (shift tidak perlu: TR bar t memakai
      close t-1 dan bar t — bar t sudah tertutup).
    - ema_fast/ema_slow: ewm kausal (adjust=False).
    - swing_high/swing_low: rolling max/min WINDOW KE BELAKANG saja (shift(1)
      di rolling → window [t-k, t-1], tidak pernah memasukkan t+1).
    - ret_vol: std log-return bergulir (window ke belakang).
    - momentum: close/close.shift(n) - 1 (n ke belakang).
    - rsi: Wilder-style (ewm alpha=1/window, kausal).
    - zscore: (close - rolling mean) / rolling std, keduanya window ke belakang.
    """
    cfg = _cfg  # local
    out = df.copy()
    atr_w = int(cfg("regime", "atr_window"))
    out["tr"] = true_range(out)
    out["atr"] = out["tr"].rolling(atr_w, min_periods=atr_w).mean()

    f, s = int(cfg("strategy", "ema_fast")), int(cfg("strategy", "ema_slow"))
    out["ema_fast"] = out["close"].ewm(span=f, adjust=False).mean()
    out["ema_slow"] = out["close"].ewm(span=s, adjust=False).mean()

    sw = int(cfg("strategy", "swing_lookback"))
    # shift(1): window berakhir di t-1 → swing past-only, anti lookahead
    out["swing_high"] = out["high"].shift(1).rolling(2 * sw + 1, min_periods=sw + 1).max()
    out["swing_low"] = out["low"].shift(1).rolling(2 * sw + 1, min_periods=sw + 1).min()

    vw = int(cfg("quant_ml", "vol_window"))
    logret = np.log(out["close"] / out["close"].shift(1))
    out["ret_vol"] = logret.rolling(vw, min_periods=vw // 2).std()

    out["momentum_10"] = out["close"] / out["close"].shift(10) - 1.0
    out["rsi"] = _rsi_wilder(out["close"], int(cfg("strategy", "rsi_window")))

    zw = int(cfg("strategy", "zscore_window"))
    roll_mean = out["close"].rolling(zw, min_periods=zw // 2).mean()
    roll_std = out["close"].rolling(zw, min_periods=zw // 2).std()
    out["zscore"] = (out["close"] - roll_mean) / roll_std.replace(0.0, np.nan)

    out["atr_z"] = (out["atr"] - out["atr"].rolling(vw, min_periods=vw // 2).mean()) / \
        out["atr"].rolling(vw, min_periods=vw // 2).std().replace(0.0, np.nan)

    # v4.8.1 fitur konteks diperkaya (kausal — hanya data <= t):
    hh = out["timestamp"].dt.hour
    out["hour_sin"] = np.sin(2 * np.pi * hh / 24)   # sesi (siklik, tanpa loncat tengah malam)
    out["hour_cos"] = np.cos(2 * np.pi * hh / 24)
    out["dist_swing_hi"] = (out["swing_high"] - out["close"]) / out["atr"]  # jarak struktur (ATR)
    out["dist_swing_lo"] = (out["close"] - out["swing_low"]) / out["atr"]
    out["ema_gap"] = (out["ema_fast"] - out["ema_slow"]) / out["atr"]       # kekuatan tren
    out["ret_3"] = out["close"] / out["close"].shift(3) - 1.0
    vol_short = np.log(out["close"] / out["close"].shift(1)).rolling(6, min_periods=3).std()
    out["vol_ratio"] = vol_short / out["ret_vol"]  # ekspansi vol jangka pendek vs panjang
    if spread is not None:
        out["spread"] = spread
    return out


def _rsi_wilder(close: pd.Series, window: int) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    avg_gain = gain.ewm(alpha=1.0 / window, min_periods=window, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1.0 / window, min_periods=window, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    return 100.0 - 100.0 / (1.0 + rs)


# ---------------------------------------------------------------------------
# 4. Loader keyless (Binance PAXG — terverifikasi hidup, tanpa API key)
# ---------------------------------------------------------------------------
def fetch_binance_paxg_h1(limit: int = 1000, timeout: int = 15) -> pd.DataFrame:
    """Ambil candle H1 PAXG/USDT dari Binance (endpoint publik, keyless).

    Fallback ke jarang: raise dengan pesan jelas bila jaringan gagal — jangan
    diam-diam mengembalikan data kosong.
    """
    import requests
    url = "https://api.binance.com/api/v3/klines"
    rows, end_time = [], None
    remaining = limit
    while remaining > 0:
        batch = min(remaining, 1000)
        params = {"symbol": "PAXGUSDT", "interval": "1h", "limit": batch}
        if end_time is not None:
            params["endTime"] = end_time - 1
        resp = requests.get(url, params=params, timeout=timeout)
        resp.raise_for_status()
        data = resp.json()
        if not data:
            break
        for r in data:
            rows.append(
                {
                    "timestamp": pd.to_datetime(int(r[0]), unit="ms", utc=True),
                    "open": float(r[1]),
                    "high": float(r[2]),
                    "low": float(r[3]),
                    "close": float(r[4]),
                    "volume": float(r[5]),
                }
            )
        end_time = int(data[0][0])
        remaining -= len(data)
        if len(data) < batch:
            break
    df = pd.DataFrame(rows).sort_values("timestamp").reset_index(drop=True)
    return sanitize_ohlcv(df)


def drop_unclosed_bar(df: pd.DataFrame, now_utc: Optional[pd.Timestamp] = None) -> pd.DataFrame:
    """Buang bar terakhir bila belum tertutup (anti-lookahead pada data live)."""
    if len(df) == 0:
        return df
    out = df.copy()
    if now_utc is None:
        now_utc = pd.Timestamp.now(tz="UTC")
    last_ts = pd.Timestamp(out["timestamp"].iloc[-1])
    # Asumsi H1 bila tidak ada metadata: bar tertutup bila ts + 1h <= now
    if last_ts + pd.Timedelta(hours=1) > now_utc:
        out = out.iloc[:-1]
    return out.reset_index(drop=True)
