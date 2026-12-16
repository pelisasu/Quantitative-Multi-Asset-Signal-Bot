"""R-31 — validasi REAL YIELD (DFII10) & BROAD DOLLAR (DTWEXBGS) utk FUND-1.

Hanya jalan di GitHub Actions runner (FRED diblokir di sandbox). 100% keyless.
Protokol = RN-030: faktor di-lag 1 hari, target forward log-return 20 hari,
Spearman IC, 5 fold, uji monotonik kuintil. Gerbang: |IC|>=0.04, 4/5 fold, mono.

Output: xau-paper/reports/R31_REAL_YIELD.json + 1 pesan Telegram (riset).
"""
import csv
import io
import json
import logging
import math
import os
import sys
import urllib.request

import numpy as np
import pandas as pd

OUT_PATH = "xau-paper/reports/R31_REAL_YIELD.json"
FRED_IDS = ("DFII10", "DTWEXBGS")
Z_WINDOW = 252
TARGET_H = 20
N_FOLDS = 5


def fred_series(fid: str, tries: int = 4) -> pd.Series:
    """FRED kadang lambat -> retry keras + 2 varian URL (dgn/tanpa cosd)."""
    import time
    urls = [f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={fid}&cosd=2006-01-01",
            f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={fid}"]
    last = None
    for i in range(tries):
        url = urls[i % len(urls)]
        try:
            raw = urllib.request.urlopen(urllib.request.Request(
                url, headers={"User-Agent": "R31"}), timeout=150).read().decode()
            rows = list(csv.DictReader(io.StringIO(raw)))
            d = {r["DATE"]: float(r[fid]) for r in rows if r.get(fid) not in (".", "", None)}
            s = pd.Series(d, dtype=float)
            s.index = pd.to_datetime(s.index)
            return s.sort_index()
        except Exception as e:  # noqa: BLE001
            last = e
            logging.warning("FRED %s percobaan %d (%s) gagal: %s", fid, i + 1,
                            "cosd" if "cosd" in url else "plain", e)
            time.sleep(10)
    raise last if last else RuntimeError("FRED gagal")


def yahoo_close(symbol: str, years: int = 13) -> pd.Series:
    import time as _t
    p1 = int(_t.time()) - years * 365 * 86400
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
           f"?period1={p1}&period2={int(_t.time())}&interval=1d")
    import datetime
    d = json.load(urllib.request.urlopen(urllib.request.Request(
        url, headers={"User-Agent": "Mozilla/5.0 (R31)"}), timeout=90))
    res = d["chart"]["result"][0]
    ts = res["timestamp"]
    cl = res["indicators"]["quote"][0]["close"]
    s = pd.Series({datetime.datetime.fromtimestamp(t, datetime.timezone.utc).date().isoformat(): c
                   for t, c in zip(ts, cl) if c}, dtype=float)
    s.index = pd.to_datetime(s.index)
    return s.sort_index()


def spearman(a: pd.Series, b: pd.Series) -> float:
    common = a.dropna().index.intersection(b.dropna().index)
    if len(common) < 30:
        return math.nan
    return a.loc[common].rank().corr(b.loc[common].rank())


def rolling_z(s: pd.Series, window: int = Z_WINDOW) -> pd.Series:
    mean_prev = s.rolling(window).mean().shift(1)
    std_prev = s.rolling(window).std().shift(1)
    z = (s - mean_prev) / std_prev.replace(0.0, math.nan)
    return (z / 2.0).clip(-1.0, 1.0)


def evaluate(name: str, factor: pd.Series, fwd: pd.Series) -> dict:
    f = factor.shift(1)  # publication lag 1 hari
    ic_full = spearman(f, fwd)
    fold_ics = []
    idx = f.dropna().index
    chunks = [idx[i::N_FOLDS] for i in range(N_FOLDS)]  # interleaved = time-spread folds
    for ch in chunks:
        fold_ics.append(spearman(f.loc[ch], fwd.loc[ch]))
    consistent = sum(1 for x in fold_ics if not math.isnan(x) and math.sign(x) == math.sign(ic_full))
    d2 = pd.DataFrame({"f": f, "r": fwd}).dropna()
    q = pd.qcut(d2["f"], 5, labels=False, duplicates="drop")
    qret = d2.groupby(q)["r"].mean()
    mono = bool(np_all_inc(qret.values) or np_all_dec(qret.values))
    gate = (not math.isnan(ic_full)) and abs(ic_full) >= 0.04 and consistent >= 4 and mono
    return {"name": name, "ic_full": round(float(ic_full), 4),
            "fold_ics": [round(float(x), 3) for x in fold_ics],
            "fold_consistent": f"{consistent}/{N_FOLDS}", "monotonic": mono,
            "quintile_fwd20": [round(float(x), 4) for x in qret.values],
            "gate_pass": bool(gate)}


def np_all_inc(v):
    return len(v) > 1 and bool((np.diff(v) > 0).all())


def np_all_dec(v):
    return len(v) > 1 and bool((np.diff(v) < 0).all())


def send_telegram(text: str) -> None:
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        print(text)
        return
    body = json.dumps({"chat_id": chat, "text": text}).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage",
                                 data=body, method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=30)
    except OSError as e:
        logging.warning("telegram gagal: %s", e)


def main() -> int:
    xau = yahoo_close("GC=F")
    real = fred_series("DFII10")
    usd = fred_series("DTWEXBGS")
    df = pd.DataFrame({"xau": xau, "real": real, "usd": usd}).dropna()
    fwd = pd.Series(np.log(df["xau"].shift(-TARGET_H) / df["xau"]))
    results = {
        "sample": {"n": int(len(df)), "start": str(df.index.min().date()),
                   "end": str(df.index.max().date()), "target": f"fwd{TARGET_H}d logret"},
        "factors": [
            evaluate("real_yield_d20 (exp NEG: -DFII10 diff20)", -df["real"].diff(TARGET_H), fwd),
            evaluate("broad_dollar_d20 (exp NEG: -DTWEXBGS diff20)", -df["usd"].diff(TARGET_H), fwd),
            evaluate("combo_real+usd_z (0.6/0.4)",
                     0.6 * rolling_z(-df["real"].diff(TARGET_H))
                     + 0.4 * rolling_z(-df["usd"].diff(TARGET_H)), fwd),
        ],
    }
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8") as fh:
        json.dump(results, fh, indent=1)
    lines = ["🔬 R-31 — Validasi Real Yield & Broad Dollar (runner, keyless)",
             f"Sampel: {results['sample']['n']} hari | {results['sample']['start']} → {results['sample']['end']} | target fwd-20h", ""]
    for r in results["factors"]:
        verdict = "LOLOS gerbang ✅" if r["gate_pass"] else "GUGUR ❌"
        lines.append(f"• {r['name']}\n  IC {r['ic_full']:+.4f} | fold {r['fold_ics']} "
                     f"({r['fold_consistent']}) | mono {r['monotonic']} → {verdict}")
    lines.append("\nFaktor yang LOLOS jadi kandidat FUND-1 v2 (butuh keputusan pemilik).")
    lines.append("Riset — bukan sinyal trading.")
    msg = "\n".join(lines)
    logging.info("%s", msg)
    print(msg)
    send_telegram(msg)
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    sys.exit(main())
