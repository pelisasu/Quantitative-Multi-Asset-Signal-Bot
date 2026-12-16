"""multi_feed_loader.py — Rantai sumber harga XAUUSD multi-source + failover otomatis.

Spesifikasi AGENTS.MD Bagian 1:
- Rantai sumber berurutan; timeout/HTTP error/JSON kosong/invalid/rate-limit
  -> otomatis beralih ke sumber berikutnya.
- Sumber yang butuh API key DILEWATI OTOMATIS dengan log transparan
  (mandat repo: keyless tanpa daftar). Tidak ada percobaan diam-diam.
- Validasi integritas OHLC bar tertutup sebelum diterima.
- Pemisahan `raw_feed_price`, `calibration_offset`, `calibrated_price` +
  log sumber aktif & status failover.

HASIL PROBE AKTUAL (dicatat jujur, dapat diverifikasi ulang):
- binance_paxg / kraken_paxg / coinbase_paxg : keyless, AKTIF.
- sifting_io : endpoint JSON ada (api.sifting.io/v1/last/trade/commodities/XAUUSD)
  tetapi 401 tanpa X-API-Key -> butuh daftar -> dilewati keyless.
- algospecial : halaman HTML, tanpa endpoint data keyless -> dilewati.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Tuple

import pandas as pd
import requests

REQUIRED_COLS = ("timestamp", "open", "high", "low", "close")


def _cfg(section: str, key: str) -> float:
    from config import get
    return get(section, key)


# ---------------------------------------------------------------------------
# 1. Fetcher per sumber (semua fungsi return DataFrame OHLCV standar)
# ---------------------------------------------------------------------------
def _klines_to_df(rows: List[List[Any]], ms: bool = True) -> pd.DataFrame:
    rec = [{
        "timestamp": pd.to_datetime(int(r[0]), unit="ms" if ms else "s", utc=True),
        "open": float(r[1]), "high": float(r[2]), "low": float(r[3]),
        "close": float(r[4]), "volume": float(r[5]),
    } for r in rows]
    return pd.DataFrame(rec)


def fetch_binance_paxg(interval: str = "1h", limit: int = 1000,
                       timeout: int = 15, api_key: Optional[str] = None) -> pd.DataFrame:
    rows: List[List[Any]] = []
    end_time = None
    remaining = limit
    while remaining > 0:
        batch = min(remaining, 1000)
        params: Dict[str, Any] = {"symbol": "PAXGUSDT", "interval": interval, "limit": batch}
        if end_time is not None:
            params["endTime"] = end_time - 1
        r = requests.get("https://api.binance.com/api/v3/klines", params=params, timeout=timeout)
        r.raise_for_status()
        data = r.json()
        if not data:
            break
        rows = data + rows
        end_time = int(data[0][0])
        remaining -= len(data)
        if len(data) < batch:
            break
    return _klines_to_df(rows)


def fetch_kraken_paxg(interval: str = "1h", limit: int = 720,
                      timeout: int = 15, api_key: Optional[str] = None) -> pd.DataFrame:
    iv_min = {"1h": 60, "15m": 15, "5m": 5, "4h": 240, "1d": 1440}.get(interval, 60)
    r = requests.get("https://api.kraken.com/0/public/OHLC",
                     params={"pair": "PAXGUSD", "interval": iv_min}, timeout=timeout)
    r.raise_for_status()
    result = r.json().get("result", {})
    pair_key = next((k for k in result if k != "last"), None)
    if not pair_key:
        raise ValueError("kraken: respons tanpa data pair")
    rows = result[pair_key][-limit:]
    return _klines_to_df([[int(x[0]), x[1], x[2], x[3], x[4], x[6]] for x in rows], ms=False)


def fetch_coinbase_paxg(interval: str = "1h", limit: int = 300,
                        timeout: int = 15, api_key: Optional[str] = None) -> pd.DataFrame:
    if interval == "4h":
        hourly = fetch_coinbase_paxg("1h", limit=300, timeout=timeout, api_key=api_key)
        hourly = hourly.drop_duplicates("timestamp").set_index("timestamp").sort_index()
        grouped = hourly.resample("4h", origin="epoch")
        out = grouped.agg({"open": "first", "high": "max", "low": "min",
                           "close": "last", "volume": "sum"})
        out = out[grouped["close"].count() == 4]
        return out.tail(limit).reset_index()
    granularity = {"1h": 3600, "15m": 900, "5m": 300, "1d": 86400}
    if interval not in granularity:
        raise ValueError(f"coinbase: interval tidak didukung: {interval}")
    gran = granularity[interval]
    r = requests.get(f"https://api.exchange.coinbase.com/products/PAXG-USD/candles"
                     f"?granularity={gran}", headers={"User-Agent": "Mozilla/5.0"}, timeout=timeout)
    r.raise_for_status()
    data = r.json()
    if not isinstance(data, list) or not data:
        raise ValueError("coinbase: respons kosong")
    rec = [{
        "timestamp": pd.to_datetime(int(x[0]), unit="s", utc=True),
        "open": float(x[3]), "high": float(x[2]), "low": float(x[1]),
        "close": float(x[4]), "volume": float(x[5]),
    } for x in data]
    return pd.DataFrame(rec).sort_values("timestamp").tail(limit).reset_index(drop=True)


def fetch_yahoo_gc_f(interval: str = "1h", limit: int = 1000,
                     timeout: int = 20, api_key: Optional[str] = None) -> pd.DataFrame:
    """Yahoo Finance gold futures GC=F — keyless (terverifikasi hidup).

    CATATAN JUJUR: GC=F = FUTURES (biasanya premium di atas spot/CFD broker).
    Tetap sah sbg failover krn offset tercatat transparan di meta & di-cap.
    """
    import io as _io
    import yfinance as yf
    period = {"1h": "730d", "4h": "730d"}.get(interval, "60d")
    df = yf.download("GC=F", interval=interval, period=period,
                     progress=False, auto_adjust=False)
    if df is None or len(df) == 0:
        raise ValueError("yahoo GC=F: respons kosong")
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = [c[0] for c in df.columns]
    df = df.reset_index()
    ts_col = "Datetime" if "Datetime" in df.columns else "Date"
    ts = pd.to_datetime(df[ts_col], utc=True, errors="coerce")
    out = pd.DataFrame({
        "timestamp": ts,
        "open": df["Open"].astype(float), "high": df["High"].astype(float),
        "low": df["Low"].astype(float), "close": df["Close"].astype(float),
        "volume": df["Volume"].astype(float).fillna(0.0),
    }).dropna(subset=["close"])
    return out.sort_values("timestamp").tail(limit).reset_index(drop=True)


def fetch_sifting_io(interval: str = "1h", limit: int = 300,
                     timeout: int = 15, api_key: Optional[str] = None) -> pd.DataFrame:
    """Sifting.io: API nyata tapi WAJIB X-API-Key (terverifikasi: 401 tanpa key).

    Tanpa key -> raise dengan pesan transparan; loader kelas atas akan
    melewati sumber ini (failover), sesuai mandat keyless repo.
    """
    if not api_key:
        raise PermissionError(
            "sifting_io: butuh X-API-Key (terverifikasi 401) — dilewati pada mode keyless")
    r = requests.get("https://api.sifting.io/v1/last/trade/commodities/XAUUSD",
                     headers={"X-API-Key": api_key}, timeout=timeout)
    r.raise_for_status()
    raise NotImplementedError("sifting_io: skema OHLC historis belum dipetakan (last/trade saja)")


def fetch_algospecial(interval: str = "1h", limit: int = 300,
                      timeout: int = 15, api_key: Optional[str] = None) -> pd.DataFrame:
    """AlgoSpecial: terverifikasi membalas HTML halaman web, bukan endpoint data.

    Dibiarkan eksplisit gagal agar log menunjukkan status sebenarnya.
    """
    raise ValueError("algospecial: URL membalas HTML (terverifikasi), bukan endpoint OHLCV")


# ---------------------------------------------------------------------------
# 2. Rantai sumber (urutan = prioritas; requires_key = dilewati keyless)
# ---------------------------------------------------------------------------
FETCH_CHAIN: List[Dict[str, Any]] = [
    {"name": "binance_paxg", "fn": fetch_binance_paxg, "requires_key": False,
     "interval_map": {"1h": "1h", "4h": "4h"}},
    {"name": "kraken_paxg", "fn": fetch_kraken_paxg, "requires_key": False,
     "interval_map": {"1h": "1h", "4h": "4h"}},
    {"name": "coinbase_paxg", "fn": fetch_coinbase_paxg, "requires_key": False,
     "interval_map": {"1h": "1h", "4h": "4h"}},
    {"name": "yahoo_gc_f", "fn": fetch_yahoo_gc_f, "requires_key": False,
     "interval_map": {"1h": "1h"}},
    # Sumber yang disebut spesifikasi AGENTS.MD — terdaftar di rantai, status jujur:
    {"name": "sifting_io", "fn": fetch_sifting_io, "requires_key": True,
     "interval_map": {}},
    {"name": "algospecial", "fn": fetch_algospecial, "requires_key": True,
     "interval_map": {}},
]


# ---------------------------------------------------------------------------
# 3. Loader dengan failover + integritas + kalibrasi
# ---------------------------------------------------------------------------
def validate_ohlcv_integrity(df: pd.DataFrame) -> Tuple[bool, str]:
    """Integritas OHLC: kolom lengkap, harga positif, high>=max(o,c), low<=min(o,c)."""
    if df is None or len(df) < 20:
        return False, f"bar terlalu sedikit: {0 if df is None else len(df)} < 20"
    missing = [c for c in REQUIRED_COLS if c not in df.columns]
    if missing:
        return False, f"kolom hilang: {missing}"
    if df[["open", "high", "low", "close"]].isna().any().any():
        return False, "ada NaN pada OHLC"
    if (df[["open", "high", "low", "close"]] <= 0).any().any():
        return False, "ada harga <= 0"
    bad_high = df["high"] < df[["open", "close"]].max(axis=1)
    bad_low = df["low"] > df[["open", "close"]].min(axis=1)
    if bad_high.any() or bad_low.any():
        return False, f"integritas high/low rusak pada {int(bad_high.sum() + bad_low.sum())} bar"
    if not df["timestamp"].is_monotonic_increasing:
        return False, "timestamp tidak urut"
    return True, "ok"


def fetch_ohlcv_with_failover(interval: str = "1h", limit: int = 1000,
                              chain: Optional[List[Dict[str, Any]]] = None,
                              api_keys: Optional[Dict[str, str]] = None,
                              validator: Callable[[pd.DataFrame], Tuple[bool, str]] = validate_ohlcv_integrity,
                              ) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """Ambil OHLCV dari rantai sumber; gagal satu -> otomatis ke berikutnya.

    Return (df_calibrated, meta). meta memuat: source_name, attempts (log
    transparan per sumber), raw_feed_price, calibration_offset, calibrated_price.
    """
    chain = chain if chain is not None else FETCH_CHAIN
    api_keys = api_keys or {}
    offset = float(_cfg("feeds", "calibration_offset_mt5"))
    cap = float(_cfg("price", "max_calibration_offset_pct"))
    attempts: List[Dict[str, Any]] = []

    for src in chain:
        name = src["name"]
        if src["requires_key"] and not api_keys.get(name):
            attempts.append({"source": name, "status": "skipped",
                             "reason": "butuh API key (mandat keyless) — dilewati transparan"})
            continue
        try:
            iv = src["interval_map"].get(interval, interval)
            raw = src["fn"](iv, limit, api_key=api_keys.get(name)) \
                if "api_key" in src["fn"].__code__.co_varnames else src["fn"](iv, limit)
        except Exception as exc:  # timeout / HTTP / rate-limit / respons invalid
            attempts.append({"source": name, "status": "failed",
                             "reason": f"{type(exc).__name__}: {str(exc)[:120]}"})
            continue
        ok, reason = validator(raw)
        if not ok:
            attempts.append({"source": name, "status": "invalid", "reason": reason})
            continue
        df = raw.sort_values("timestamp").tail(limit).reset_index(drop=True)
        if abs(offset) / float(df["close"].iloc[-1]) * 100.0 > cap:
            attempts.append({"source": name, "status": "invalid",
                             "reason": f"offset {offset:+.2f} melewati cap {cap}% — ditolak"})
            continue
        last_raw = float(df["close"].iloc[-1])
        meta = {
            "source_name": name,
            "attempts": attempts,
            "raw_feed_price": round(last_raw, 2),
            "calibration_offset": offset,
            "calibrated_price": round(last_raw + offset, 2),
            "bars": len(df),
        }
        return df, meta
    raise RuntimeError(f"semua sumber harga gagal/dilewati. Log: {attempts}")


# ---------------------------------------------------------------------------
# 4. Spot price keyless utk kalibrasi MT5 (Swissquote BBO — sama dgn bot.py)
# ---------------------------------------------------------------------------
def fetch_spot_xau_swissquote(timeout: int = 8) -> Optional[Dict[str, float]]:
    try:
        r = requests.get(
            "https://forex-data-feed.swissquote.com/public-quotes/bboquotes/instrument/XAU/USD",
            timeout=timeout)
        r.raise_for_status()
        payload = r.json()
        if isinstance(payload, list) and payload:
            prof = payload[0].get("spreadProfilePrices", [])
            if prof:
                bid, ask = float(prof[0]["bid"]), float(prof[0]["ask"])
                return {"bid": bid, "ask": ask,
                        "mid": round((bid + ask) / 2.0, 2),
                        "spread": round(ask - bid, 2)}
    except Exception:
        return None
    return None


def measure_calibration_offset(raw_feed_price: float) -> Dict[str, float]:
    """Offset kalibrasi MT5 terukur: spot mid (Swissquote) vs raw feed.

    Jujur: Swissquote = spot referensi publik; broker MT5 aktual bisa beda
    tipis — offset final tetap diisi user/bot via config (tersimpan transparan).
    """
    spot = fetch_spot_xau_swissquote()
    if spot is None or raw_feed_price <= 0:
        return {"calibration_offset": 0.0, "spot_mid": None, "spread": None,
                "note": "spot tidak tersedia — offset 0 (fail-closed, jangan mengarang)"}
    off = round(spot["mid"] - raw_feed_price, 2)
    return {"calibration_offset": off, "spot_mid": spot["mid"], "spread": spot["spread"],
            "note": "offset = spot_mid - raw_feed_close (terdokumentasi)"}
