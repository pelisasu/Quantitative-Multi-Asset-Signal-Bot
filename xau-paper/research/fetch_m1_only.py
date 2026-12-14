#!/usr/bin/env python3
"""Fetcher M1-only (resumable per hari) — H1/H4/D1 sudah tersimpan sebagai parquet."""
import sys, time
from pathlib import Path
import pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from research.fetch_data import DATA, fetch_day_minutes, _clean

today = pd.Timestamp.now(tz="UTC").to_pydatetime()
days = []
d0 = today.replace(year=today.year - 2)
from datetime import timedelta
cur = d0
while cur <= today:
    if cur.weekday() < 5:
        days.append((cur.year, cur.month, cur.day))
    cur += timedelta(days=1)

cache = DATA / "_m1_cache"; cache.mkdir(exist_ok=True)
todo = [(a,b,c) for (a,b,c) in days if not (cache / f"{a}-{b:02d}-{c:02d}.parquet").exists()]
print(f"total hari target={len(days)}, cache ada={len(days)-len(todo)}, sisa={len(todo)}", flush=True)
ok = fail = 0
for k,(a,b,c) in enumerate(todo, 1):
    try:
        part = fetch_day_minutes(a,b,c)
        if len(part):
            part.to_parquet(cache / f"{a}-{b:02d}-{c:02d}.parquet", index=False)
        ok += 1
    except Exception as e:
        fail += 1
        print(f"FAIL {a}-{b:02d}-{c:02d}: {type(e).__name__}: {str(e)[:120]}", flush=True)
    if k % 25 == 0:
        print(f"progress {k}/{len(todo)} (ok={ok}, fail={fail})", flush=True)
    time.sleep(1.2)  # sopan thd server; throttle 503 ditangani retry di _get
print(f"SELESAI run ini: ok={ok}, fail={fail}", flush=True)
