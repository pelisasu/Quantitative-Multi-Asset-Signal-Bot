#!/usr/bin/env python3
"""RN-096 — Data multi-tahun XAUUSD spot dari Dukascopy (gratis, tanpa key).

Yahoo membatasi 15m/5m hanya 60 hari & 1h hanya 730 hari. Dukascopy memberi
candle 1-menit bertahun-tahun: file harian BID_candles_min_1.bi5 (LZMA, rekam
24 byte = offset-DETIK int32 + open/close/low/high int32 poin 0.001 + volume
float32), waktu UTC, termasuk bar flat pasar-tutup (1440 rekam/hari).

Unduh lalu resample ke 5m/15m/1h. Tahan gangguan: file jadi dilewati, retry
503/429. Pace server lambat (~3-8 file/menit) — 2 tahun ≈ 1-2 jam.

  python research/dukascopy_data.py --start 2025-01-01 --end 2026-12-18 \
      --out-dir /tmp/duka_min1 --rule 15min --csv /tmp/m15_2y_duka.csv
"""
from __future__ import annotations

import argparse
import lzma
import struct
import time
import urllib.request
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

BASE = "https://datafeed.dukascopy.com/datafeed/XAUUSD/{y}/{m:02d}/{d:02d}/BID_candles_min_1.bi5"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120",
      "Accept": "*/*"}


def fetch(url: str, tries: int = 5) -> bytes | None:
    for k in range(tries):
        try:
            r = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30)
            return r.read()
        except Exception as e:
            code = getattr(e, "code", None)
            if code == 404:
                return None
            if code in (429, 503) and k < tries - 1:
                time.sleep(2 * (k + 1))
                continue
            time.sleep(1)
    return None


def download(start: str, end: str, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    d, d1 = date.fromisoformat(start), date.fromisoformat(end)
    ok = miss = 0
    while d <= d1:
        f = out_dir / f"{d.isoformat()}.csv"
        if f.exists():
            d += timedelta(days=1)
            continue
        raw = fetch(BASE.format(y=d.year, m=d.month - 1, d=d.day))
        if raw:
            try:
                data = lzma.decompress(raw)
                rows = []
                for i in range(len(data) // 24):
                    t, o, c, l, h, v = struct.unpack(">i4if", data[i * 24:(i + 1) * 24])
                    if o <= 0:
                        continue
                    ts = f"{d.isoformat()} {t // 3600:02d}:{t // 60 % 60:02d}:{t % 60:02d}"
                    rows.append(f"{ts},{o / 1000:.3f},{h / 1000:.3f},{l / 1000:.3f},{c / 1000:.3f}")
                f.write_text("timestamp,open,high,low,close\n" + "\n".join(rows) + "\n")
                ok += 1
            except Exception:
                miss += 1
        else:
            miss += 1
        time.sleep(0.6)
        d += timedelta(days=1)
    print(f"unduh {start}..{end}: {ok} baru, {miss} gagal/kosong, "
          f"total {len(list(out_dir.glob('*.csv')))} file")


def resample(out_dir: Path, rule: str, csv_out: str) -> None:
    frames = [pd.read_csv(f) for f in sorted(out_dir.glob("*.csv"))]
    frames = [f for f in frames if len(f)]
    df = pd.concat(frames, ignore_index=True)
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    df = df.drop_duplicates("timestamp").sort_values("timestamp").set_index("timestamp")
    g = df.resample(rule)
    out = pd.concat([g["open"].first(), g["high"].max(), g["low"].min(),
                     g["close"].last()], axis=1).dropna().reset_index()
    out.to_csv(csv_out, index=False)
    print(f"{len(out)} bar {rule} -> {csv_out} ({out['timestamp'].iloc[0]} .. "
          f"{out['timestamp'].iloc[-1]})")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", required=True)
    ap.add_argument("--end", required=True)
    ap.add_argument("--out-dir", default="/tmp/duka_min1")
    ap.add_argument("--rule", default="15min")
    ap.add_argument("--csv", default="/tmp/m15_2y_duka.csv")
    a = ap.parse_args()
    download(a.start, a.end, Path(a.out_dir))
    resample(Path(a.out_dir), a.rule, a.csv)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
