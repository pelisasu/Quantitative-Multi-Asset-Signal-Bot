"""R-36 — Ingest & audit data NAS100 owner-upload + gerbang siap-kalibrasi.

Latar RN-028: NAS100:INTRADAY gagal kalibrasi karena plafon struktural Yahoo
(30m maks ~2.248 bar). Jalur pemulihan: pemilik mengunduh dataset Kaggle
(novandraanugrah/nasdaq-100-nas100-historical-price-data) via browser, lalu
meng-upload CSV ke `xau-paper/data/`. Runner ini:

  1. Memindai xau-paper/data/*.csv yang namanya mengandung NAS/NDX/NQ/USTEC.
  2. Parsing fleksibel (pemisah ,/;/tab, kolom tanggal fleksibel, OHLC case-insensitive).
  3. Audit integritas per file: kedalaman, rentang tanggal, sanity OHLC
     (high>=low, positif, close dalam [low,high]), gap terbesar, duplikat timestamp.
  4. Gerbang siap-kalibrasi per timeframe (kebutuhan kalibrasi adil, RN-028):
       M30 >= 10.000 bar, H1 >= 20.000 bar  ->  SIAP
  5. Bila lolos: menulis data bersih ke xau-paper/data/nas100_<tf>_clean.parquet
     sebagai input kalibrasi lanjutan (R-37 = cal-scan produksi).

Tanpa data: keluar rapi dgn instruksi upload (exit 0, non-fatal).

Output: xau-paper/reports/R36_NAS100_DATA_AUDIT.json
"""
import json
import math
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
DATA_DIR = os.path.join(REPO, "xau-paper", "data")
OUT_PATH = os.path.join(REPO, "xau-paper", "reports", "R36_NAS100_DATA_AUDIT.json")

NAME_HINTS = ("nas", "ndx", "nq", "ustec", "us100")
MIN_BARS = {"M15": 40000, "M30": 10000, "H1": 20000, "D1": 2500}
TF_MINUTES = {"M1": 1, "M5": 5, "M15": 15, "M30": 30, "H1": 60, "H4": 240, "D1": 1440}
OHLC_ALIASES = {c: c.lower() for c in ("open", "high", "low", "close", "volume")}
DATE_ALIASES = ("date", "time", "datetime", "timestamp", "gmt time", "local time")


def sniff_sep(line: str) -> str:
    for sep in (",", ";", "\t"):
        if sep in line:
            return sep
    return ","


def find_date_col(cols):
    low = [str(c).strip().lower() for c in cols]
    for alias in DATE_ALIASES:
        for i, c in enumerate(low):
            if alias in c:
                return cols[i]
    return None


def parse_file(path: str):
    with open(path, encoding="utf-8", errors="replace") as fh:
        head = [fh.readline() for _ in range(3)]
    sep = sniff_sep(head[0])
    df = pd.read_csv(path, sep=sep, engine="python")
    df.columns = [str(c).strip() for c in df.columns]
    date_col = find_date_col(df.columns)
    if date_col is None and len(df.columns) >= 5:
        df = df.reset_index()
        date_col = df.columns[0]
    if date_col is None:
        return None, "kolom tanggal tidak ditemukan"
    ts = pd.to_datetime(df[date_col], errors="coerce",
                        format="mixed" if hasattr(pd, "to_datetime") else None)
    if ts.isna().mean() > 0.5:
        ts = pd.to_datetime(df[date_col], dayfirst=True, errors="coerce")
    df = df.assign(_ts=ts).dropna(subset=["_ts"])

    ren = {}
    for c in df.columns:
        lc = str(c).strip().lower()
        if lc in OHLC_ALIASES or lc == "volume":
            ren[c] = lc
    df = df.rename(columns=ren)
    need = {"open", "high", "low", "close"}
    if not need.issubset(df.columns):
        return None, f"kolom OHLC tidak lengkap: {sorted(df.columns)}"
    for c in need:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df.dropna(subset=list(need)).sort_values("_ts").drop_duplicates("_ts")
    return df, None


def _gap_minutes(idx) -> pd.Series:
    ts = pd.Series(pd.to_datetime(pd.Index(idx)))
    return ts.diff().dt.total_seconds() / 60.0


def infer_tf(idx) -> str:
    gaps = _gap_minutes(idx).dropna()
    mins = float(gaps.median()) if len(gaps) else 0.0
    best, best_err = None, 1e18
    for tf, m in TF_MINUTES.items():
        err = abs(math.log(max(mins, 1e-9) / m))
        if err < best_err:
            best, best_err = tf, err
    return best


def audit(df: pd.DataFrame) -> dict:
    idx = df["_ts"]
    bad_hl = int((df["high"] < df["low"]).sum())
    bad_pos = int((df[["open", "high", "low", "close"]] <= 0).any(axis=1).sum())
    bad_range = int(((df["close"] > df["high"]) | (df["close"] < df["low"])).sum())
    gaps = _gap_minutes(idx)
    med_min = float(gaps.median()) if len(gaps) else float("nan")
    big_gap_min = float(gaps.quantile(0.999)) if len(gaps) else float("nan")
    return {"n_bars": int(len(df)),
            "start": str(idx.min()), "end": str(idx.max()),
            "ohlc_high_lt_low": bad_hl, "ohlc_nonpositive": bad_pos,
            "close_outside_range": bad_range,
            "duplicate_ts": int(len(df) - idx.nunique()),
            "median_gap_minutes": round(med_min, 2),
            "p999_gap_minutes": round(big_gap_min, 1),
            "price_sanity_pass": bool(bad_hl == 0 and bad_pos == 0 and bad_range == 0)}


def main() -> int:
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    # Dir data ini khusus dataset: SEMUA CSV di dalamnya dipertimbangkan.
    # (File Kaggle bernama generik, mis. "30m_data.csv" — tanpa kata NAS.)
    files = [f for f in os.listdir(DATA_DIR) if f.lower().endswith(".csv")] \
        if os.path.isdir(DATA_DIR) else []
    results = {"data_dir": os.path.relpath(DATA_DIR, REPO),
               "files_found": files,
               "gate_requirements": MIN_BARS,
               "instruction": (
                   "Tanpa data: unduh dataset Kaggle "
                   "novandraanugrah/nasdaq-100-nas100-historical-price-data via browser, "
                   "lalu upload CSV ke xau-paper/data/ (Add file -> Upload files). "
                   "Nama file wajib mengandung NAS/NDX/NQ/USTEC."),
               "audits": {}, "verdict": None}
    if not files:
        results["verdict"] = {"status": "MENUNGGU_DATA",
                              "detail": "belum ada CSV NAS100 di xau-paper/data/"}
        print("Belum ada CSV NAS100 di xau-paper/data/ — upload dulu (lihat instruksi).")
        with open(OUT_PATH, "w", encoding="utf-8") as fh:
            json.dump(results, fh, indent=1)
        return 0

    clean_out = {}
    for fname in files:
        path = os.path.join(DATA_DIR, fname)
        try:
            df, err = parse_file(path)
        except Exception as e:  # noqa: BLE001
            df, err = None, str(e)[:200]
        if df is None or df.empty:
            results["audits"][fname] = {"error": err or "kosong"}
            print(f"{fname}: GAGAL parse — {err}")
            continue
        tf = infer_tf(df["_ts"])
        a = audit(df)
        need = MIN_BARS.get(tf)
        a["inferred_tf"] = tf
        a["meets_calibration_need"] = bool(need and a["n_bars"] >= need
                                           and a["price_sanity_pass"])
        results["audits"][fname] = a
        print(f"{fname}: TF~{tf} | {a['n_bars']} bar | {a['start'][:10]} -> {a['end'][:10]} | "
              f"sanity {'OK' if a['price_sanity_pass'] else 'GAGAL'} | "
              f"{'SIAP' if a['meets_calibration_need'] else f'kurang (butuh {need})'}")
        if a["meets_calibration_need"]:
            clean_out[tf] = df

    for tf, df in clean_out.items():
        out = os.path.join(DATA_DIR, f"nas100_{tf.lower()}_clean.parquet")
        df.rename(columns={"_ts": "timestamp"}).to_parquet(out)
        print(f"bersih -> {os.path.relpath(out, REPO)}")

    ready = sorted(clean_out)
    results["verdict"] = {
        "status": "SIAP_KALIBRASI" if ready else "DATA_TIDAK_CUKUP",
        "ready_tf": ready,
        "detail": ("parquet bersih ditulis; langkah lanjut = R-37 cal-scan produksi"
                   if ready else
                   "kedalaman/sanity belum memenuhi gerbang — cek audits per file"),
    }
    print(f"\nVONIS: {results['verdict']['status']} ({', '.join(ready) or '-'})")
    with open(OUT_PATH, "w", encoding="utf-8") as fh:
        json.dump(results, fh, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
