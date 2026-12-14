#!/usr/bin/env python3
"""
FASE 3 — Akuisisi data historis XAUUSD SPOT ASLI (Dukascopy public datafeed, keyless).

Prioritas sumber (per konfigurasi proyek):
  1. MetaTrader 5 lokal  -> TIDAK tersedia (sandbox Linux, MT5 hanya Windows) — dicatat jujur.
  2. Dukascopy historical -> DIGUNAKAN: candle BID resmi (1h per bulan, 1m per hari), UTC, keyless.
  3. OANDA v20 Practice   -> tidak ada token (mandat keyless) — dicatat jujur.
  (GC=F Yahoo hanya fallback terakhir — TIDAK digunakan di sini karena Dukascopy berhasil.)

Format file .bi5 (terverifikasi empiris, Fase 2):
  LZMA; record 24 byte big-endian: uint32 offset_detik, int32 open, close, low, high
  (skala 1/1000 utk XAUUSD), float32 volume.

Output (di data/, di-gitignore):
  xauusd_m1.parquet (2 thn terakhir), xauusd_m5.parquet, xauusd_m15.parquet,
  xauusd_h1.parquet (5 thn), xauusd_h4.parquet, xauusd_d1.parquet
"""
import lzma
import struct
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests

BASE = "https://datafeed.dukascopy.com/datafeed/XAUUSD"
POINT = 1000.0  # XAUUSD 3 desimal
REC = struct.Struct(">Iiiiif")
DATA = Path(__file__).resolve().parent.parent / "data"
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) quant-research/1.0"}

_session = requests.Session()
_session.headers.update(UA)


def _get(url: str, retries: int = 4) -> requests.Response:
    """GET dengan retry exponential backoff. 503/429/5xx = retryable (server
    Dukascopy men-throttle). Error asli TIDAK ditekan — dilesakkan setelah
    retries habis."""
    delay = 3.0
    last: Exception = RuntimeError("unreachable")
    for attempt in range(1, retries + 1):
        try:
            r = _session.get(url, timeout=90)
            if r.status_code in (429, 500, 502, 503, 504) and attempt < retries:
                time.sleep(delay)
                delay = min(delay * 2, 30.0)
                continue
            return r
        except Exception as e:
            last = e
            if attempt == retries:
                raise
            time.sleep(delay)
            delay = min(delay * 2, 30.0)
    raise last


def _parse_bi5(raw: bytes, start: datetime) -> pd.DataFrame:
    n = len(raw) // REC.size
    if n == 0 or len(raw) % REC.size != 0:
        raise ValueError(f"bi5 tidak valid: {len(raw)} byte (bukan kelipatan {REC.size})")
    rows = []
    for i in range(n):
        t, o, c, l, h, v = REC.unpack_from(raw, i * REC.size)
        rows.append((start + timedelta(seconds=int(t)), o / POINT, c / POINT, l / POINT, h / POINT, float(v)))
    df = pd.DataFrame(rows, columns=["ts", "open", "close", "low", "high", "volume"])
    return df


def fetch_month_hours(year: int, month0: int) -> pd.DataFrame:
    """Candle 1-jam BID satu bulan (file bulanan, offset detik dari awal bulan)."""
    start = datetime(year, month0 + 1, 1, tzinfo=timezone.utc)
    url = f"{BASE}/{year}/{month0:02d}/BID_candles_hour_1.bi5"
    r = _get(url)
    if r.status_code == 404 or not r.content:
        return pd.DataFrame(columns=["ts", "open", "close", "low", "high", "volume"])
    r.raise_for_status()
    return _parse_bi5(lzma.decompress(r.content), start)


def fetch_day_minutes(y: int, m: int, d: int) -> pd.DataFrame:
    """Candle 1-menit BID satu hari (file harian, offset detik dari awal hari)."""
    start = datetime(y, m, d, tzinfo=timezone.utc)
    url = f"{BASE}/{y}/{m - 1:02d}/{d:02d}/BID_candles_min_1.bi5"
    r = _get(url)
    if r.status_code == 404 or not r.content:
        return pd.DataFrame(columns=["ts", "open", "close", "low", "high", "volume"])
    r.raise_for_status()
    return _parse_bi5(lzma.decompress(r.content), start)


def _clean(df: pd.DataFrame) -> pd.DataFrame:
    """Urutkan, buang duplikat timestamp. JANGAN menghapus bar aneh di sini
    (itu tugas audit_data.py — NO SILENT FIX)."""
    df = df.sort_values("ts").drop_duplicates(subset="ts", keep="last").reset_index(drop=True)
    return df


def main() -> None:
    today = datetime.now(timezone.utc)
    DATA.mkdir(parents=True, exist_ok=True)

    # ---------- H1: bulanan, 5 tahun penuh ----------
    months = []
    cur = datetime(today.year - 5, today.month, 1)
    end = datetime(today.year, today.month, 1)
    while cur <= end:
        months.append((cur.year, cur.month - 1))  # Dukascopy: bulan 0-indexed
        cur = datetime(cur.year + (cur.month == 12), 1 if cur.month == 12 else cur.month + 1, 1)
    h1_parts, fail_months = [], []
    h1_cache = DATA / "_h1_cache"
    h1_cache.mkdir(exist_ok=True)
    todo_months = []
    for yy, mm in months:
        cf = h1_cache / f"{yy}-{mm + 1:02d}.parquet"
        if cf.exists():
            h1_parts.append(pd.read_parquet(cf))
        else:
            todo_months.append((yy, mm))
    print(f"[fetch] H1 bulanan: {len(todo_months)} file tersisa ...")
    with ThreadPoolExecutor(max_workers=6) as ex:
        futs = {ex.submit(fetch_month_hours, yy, mm): (yy, mm) for yy, mm in todo_months}
        for fut in as_completed(futs):
            yy, mm = futs[fut]
            try:
                part = fut.result()
                if len(part):
                    part.to_parquet(h1_cache / f"{yy}-{mm + 1:02d}.parquet", index=False)
                    h1_parts.append(part)
            except Exception as e:
                fail_months.append((yy, mm + 1, f"{type(e).__name__}: {e}"))
    if fail_months:
        print(f"[fetch][WARN] {len(fail_months)} bulan gagal (error asli):")
        for yy, mm, err in fail_months[:10]:
            print(f"    {yy}-{mm:02d}: {err}")
    if not h1_parts:
        print("[fetch][FATAL] Semua file bulanan H1 gagal. Error asli di atas. HENTIKAN.")
        sys.exit(1)
    h1 = _clean(pd.concat(h1_parts, ignore_index=True))
    h1.to_parquet(DATA / "xauusd_h1.parquet", index=False)
    print(f"[fetch] H1: {len(h1):,} bar | {h1.ts.min()} .. {h1.ts.max()}")

    # ---------- M1 harian: 2 tahun terakhir (untuk M5 & M15) ----------
    d0 = datetime(today.year - 2, today.month, today.day, tzinfo=timezone.utc)
    days, cur = [], d0
    while cur <= today:
        if cur.weekday() < 5:  # akhir pekan tidak ada file → skip (jujur, tercatat di audit)
            days.append((cur.year, cur.month, cur.day))
        cur += timedelta(days=1)
    # Cache per HARI: setiap hari sukses langsung disimpan — rerun hanya
    # mengambil hari yang belum ada (tahan throttle 503 server Dukascopy).
    cache_dir = DATA / "_m1_cache"
    cache_dir.mkdir(exist_ok=True)
    m1_parts, fail_days, todo = [], [], []
    for (a, b, c) in days:
        cache_f = cache_dir / f"{a}-{b:02d}-{c:02d}.parquet"
        if cache_f.exists():
            m1_parts.append(pd.read_parquet(cache_f))
        else:
            todo.append((a, b, c))
    print(f"[fetch] M1 harian: {len(todo)} file tersisa (1 worker sekuensial) ...")
    done = 0
    for (a, b, c) in todo:
        try:
            part = fetch_day_minutes(a, b, c)
            cache_f = cache_dir / f"{a}-{b:02d}-{c:02d}.parquet"
            if len(part):
                part.to_parquet(cache_f, index=False)
                m1_parts.append(part)
        except Exception as e:
            fail_days.append((a, b, c, f"{type(e).__name__}: {e}"))
        done += 1
        if done % 40 == 0:
            print(f"[fetch]   {done}/{len(todo)} hari ...")
    if fail_days:
        print(f"[fetch][WARN] {len(fail_days)} hari gagal (error asli):")
        for a, b, c, err in fail_days[:10]:
            print(f"    {a}-{b:02d}-{c:02d}: {err}")
    if not m1_parts:
        print("[fetch][FATAL] Semua file harian M1 gagal. HENTIKAN.")
        sys.exit(1)
    m1 = _clean(pd.concat(m1_parts, ignore_index=True))
    m1.to_parquet(DATA / "xauusd_m1.parquet", index=False)
    print(f"[fetch] M1: {len(m1):,} bar | {m1.ts.min()} .. {m1.ts.max()}")

    # ---------- Resample (label left, closed left — bebas leakage) ----------
    def resample(df: pd.DataFrame, rule: str) -> pd.DataFrame:
        g = df.set_index("ts").resample(rule, label="left", closed="left")
        out = g.agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"})
        return out.dropna(subset=["open", "close"]).reset_index()

    m5 = resample(m1, "5min")
    m15 = resample(m1, "15min")
    h4 = resample(h1, "4h")
    d1 = resample(h1, "1D")
    m5.to_parquet(DATA / "xauusd_m5.parquet", index=False)
    m15.to_parquet(DATA / "xauusd_m15.parquet", index=False)
    h4.to_parquet(DATA / "xauusd_h4.parquet", index=False)
    d1.to_parquet(DATA / "xauusd_d1.parquet", index=False)
    for name, df in (("M5", m5), ("M15", m15), ("H4", h4), ("D1", d1)):
        print(f"[fetch] {name}: {len(df):,} bar | {df.ts.min()} .. {df.ts.max()}")
    print("[fetch] SELESAI — sumber: Dukascopy BID candles (XAUUSD spot OTC, keyless).")


if __name__ == "__main__":
    main()
