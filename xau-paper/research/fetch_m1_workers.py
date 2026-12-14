#!/usr/bin/env python3
"""Fetcher M1 sharded (worker i dari n) — resumable per hari, cek cache saat loop."""
import sys, time
from pathlib import Path
from datetime import timedelta
import pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from research.fetch_data import DATA, fetch_day_minutes

shard, nshards = int(sys.argv[1]), int(sys.argv[2])
today = pd.Timestamp.now(tz="UTC").to_pydatetime()
d0 = today.replace(year=today.year - 2)
days = []
cur = d0
while cur <= today:
    if cur.weekday() < 5:
        days.append((cur.year, cur.month, cur.day))
    cur += timedelta(days=1)
cache = DATA / "_m1_cache"; cache.mkdir(exist_ok=True)
todo = [(a,b,c) for k,(a,b,c) in enumerate(days) if k % nshards == shard]
ok = fail = 0
for a,b,c in todo:
    f = cache / f"{a}-{b:02d}-{c:02d}.parquet"
    if f.exists():
        ok += 1; continue
    try:
        part = fetch_day_minutes(a,b,c)
        if len(part):
            part.to_parquet(f, index=False)
        ok += 1
    except Exception as e:
        fail += 1
        print(f"W{shard} FAIL {a}-{b:02d}-{c:02d}: {type(e).__name__}: {str(e)[:120]}", flush=True)
    time.sleep(1.2)
print(f"W{shard} SELESAI ok={ok} fail={fail}", flush=True)
