#!/usr/bin/env python3
"""RN-057 — Arsip data pasar 15m zero-click untuk dataset panjang.

Latar (RN-056): audit SCALPING adil butuh riwayat 15m >= 1-2 tahun, tapi tidak
ada sumber gratis yang bisa dijangkau dari CI (yfinance 15m max 60 hari,
Dukascopy/Stooq diblokir). Solusi: setiap run audit (4x/hari) bot menyimpan
bar 15m TERBARU ke `data/xauusd_15m_history.csv` di branch state-data —
dataset panjang terkumpul sendiri seiring waktu, tanpa sentuhan pemilik.

Kontrak:
- Keyless (yfinance GC=F — futures CME, proxy spot; kolom `source` jujur).
- Idempoten: bar duplikat (bar tutup yang sama) tidak diduplikasi; nilai lama
  dipertahankan (bar sudah close = final).
- Retensi dibatasi RETENTION_DAYS agar file tidak tumbuh tanpa batas.
- Non-fatal: kegagalan fetch TIDAK boleh menjatuhkan run audit.
"""
from __future__ import annotations

import logging
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import pandas as pd

HISTORY_PATH = Path("data/xauusd_15m_history.csv")
RETENTION_DAYS = 800
SOURCE_TAG = "yf_gc15m"
COLUMNS = ["ts", "o", "h", "l", "c", "source"]


def fetch_recent_15m(period: str = "5d") -> pd.DataFrame:
    """Ambil bar 15m terbaru (GC=F). Bar berjalan (belum close) dibuang."""
    import yfinance as yf  # noqa: PLC0415  (import berat, hanya saat fetch)

    d = yf.download("GC=F", period=period, interval="15m",
                    progress=False, auto_adjust=True)
    if d is None or len(d) == 0:
        raise RuntimeError("yfinance kosong")
    if hasattr(d.columns, "droplevel"):
        d = d.droplevel(1, axis=1)
    d = d[["Open", "High", "Low", "Close"]].astype(float).dropna()
    idx = pd.to_datetime(d.index, utc=True)
    close_ts = idx + pd.Timedelta(minutes=15)  # bar close untuk membuang bar berjalan
    now = pd.Timestamp.now(tz="UTC")
    mask = close_ts <= now
    d = d[mask]
    out = pd.DataFrame({
        "ts": idx[mask].strftime("%Y-%m-%dT%H:%M:%SZ"),
        "o": d["Open"].to_numpy(), "h": d["High"].to_numpy(),
        "l": d["Low"].to_numpy(), "c": d["Close"].to_numpy(),
        "source": SOURCE_TAG,
    })
    return out


def merge_history(old: Optional[pd.DataFrame], new: pd.DataFrame) -> pd.DataFrame:
    """Gabungkan: duplikat ts di-drop (nilai lama menang — bar close final),
    hasil terurut naik, kolom baku."""
    if old is None or old.empty:
        merged = new.copy()
    else:
        merged = pd.concat([old[COLUMNS], new[COLUMNS]], ignore_index=True)
        merged = merged.drop_duplicates(subset="ts", keep="first")
    merged = merged.sort_values("ts").reset_index(drop=True)
    return merged[COLUMNS]


def prune_history(df: pd.DataFrame, days: int = RETENTION_DAYS) -> pd.DataFrame:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return df[df["ts"] >= cutoff].reset_index(drop=True)


def update_history_file(path: Path = HISTORY_PATH, period: str = "5d") -> dict:
    old = None
    if path.exists():
        try:
            old = pd.read_csv(path, dtype={"ts": str, "source": str})
        except (pd.errors.EmptyDataError, pd.errors.ParserError):
            # RN-070: file kosong/korup (sisa redirect restore saat arsip
            # belum ada di state-data) diperlakukan sebagai "belum ada
            # riwayat" — arsip mulai segar, bukan gagal selamanya.
            old = None
        if old is not None and not set(COLUMNS).issubset(old.columns):
            old = None
    new = fetch_recent_15m(period)
    before = 0 if old is None else len(old)
    merged = prune_history(merge_history(old, new))
    path.parent.mkdir(parents=True, exist_ok=True)
    merged.to_csv(path, index=False)
    return {"rows_before": before, "rows_after": len(merged),
            "rows_added": int(len(merged) - before)}


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    try:
        stats = update_history_file()
        logging.info(f"[archive] {stats}")
        return 0
    except Exception as exc:
        logging.warning(f"[archive] gagal (non-fatal): {type(exc).__name__}: {exc}")
        return 3


if __name__ == "__main__":
    sys.exit(main())
