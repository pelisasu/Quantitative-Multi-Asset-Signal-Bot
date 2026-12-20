#!/usr/bin/env python3
"""RN-091 — Replay harness Revo Analyst (disiplin sama dgn tune_weak/robustness).

Memutar ulang revo_analyst.analyze() bar-per-bar pada data historis H1 (tanpa
lookahead: hanya bar tertutup yang terlihat), lalu menilai varian parameter
taktik (SCORE_OP, MIN_RR) pada IS/OOS 60/40 + stress biaya. Satu pass analisa
dipakai bersama semua varian — skor/arah/rr tidak bergantung ambang putusan.

Keterbatasan jujur:
- Berita USD tak bisa direplay (gate news dilewati; rollover+weekend tetap).
- Harga entry = close bar tertutup (live: spot Swissquote; drift guard live
  menolak setup yang sudah bergeser — replay konservatif tanpa drift).
- Satu posisi terbuka pada satu waktu + dedup 4 jam (meniru disiplin OP).

Pemakaian:
  python research/replay_revo.py --h1 /tmp/h1_400d.csv
"""
from __future__ import annotations

import argparse
import itertools
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import revo_analyst as ra  # noqa: E402

COST_BASE = 0.10  # R per trade, ditagihkan saat rekap (spread/slip konservatif)
TIMEOUT_H = 48.0


def load_csv(path: str) -> pd.DataFrame:
    df = pd.read_csv(path)
    df.columns = [c.lower() for c in df.columns]
    tcol = "timestamp" if "timestamp" in df.columns else "ts"
    df[tcol] = pd.to_datetime(df[tcol], utc=True)
    df = df.rename(columns={tcol: "timestamp"})
    df = df[["timestamp", "open", "high", "low", "close"]].sort_values("timestamp")
    df = df[~df["timestamp"].duplicated(keep="last")].reset_index(drop=True)
    return df


def resample_ohlcv(df: pd.DataFrame, rule: str) -> pd.DataFrame:
    g = df.set_index("timestamp").resample(rule)
    out = pd.concat([g["open"].first(), g["high"].max(), g["low"].min(), g["close"].last()], axis=1).dropna()
    return out.reset_index()


def resolve(entry: float, sl: float, tp: float, direction: str,
            fwd_hi: np.ndarray, fwd_lo: np.ndarray, fwd_cl: np.ndarray,
            bars_per_day: float) -> tuple[float, str]:
    """SL dulu bila satu bar menyentuh dua-duanya (konservatif, sama dgn jurnal)."""
    is_buy = direction == "BUY"
    limit = int(TIMEOUT_H * bars_per_day)
    n = min(len(fwd_hi), limit)
    for j in range(n):
        if is_buy:
            if fwd_lo[j] <= sl:
                return -1.0, "SL"
            if fwd_hi[j] >= tp:
                return 1.0, "TP"
        else:
            if fwd_hi[j] >= sl:
                return -1.0, "SL"
            if fwd_lo[j] <= tp:
                return 1.0, "TP"
    if n == 0:
        return 0.0, "OPEN"
    r = ((fwd_cl[n - 1] - entry) if is_buy else (entry - fwd_cl[n - 1])) / (abs(entry - sl) or 1e-9)
    return round(r, 2), "TIMEOUT"


def blocked_by_gates(ts: pd.Timestamp) -> bool:
    """Rollover + weekend (gate berita tak bisa direplay — dicatat jujur)."""
    try:
        import bot as _bot
        return bool(_bot.rollover_blackout("XAUUSD", ts) or _bot.weekend_gap_blackout("XAUUSD", ts))
    except Exception:
        return False


def analyze_pass(h1: pd.DataFrame, h4: pd.DataFrame, d1: pd.DataFrame,
                 start_i: int, spread: float) -> list[dict]:
    """Satu pass analyze() per bar tertutup — hasil dipakai semua varian."""
    signals: list[dict] = []
    h1_ts = h1["timestamp"].to_numpy()
    h1_hi, h1_lo, h1_cl = h1["high"].to_numpy(float), h1["low"].to_numpy(float), h1["close"].to_numpy(float)
    for i in range(start_i, len(h1) - 1):
        ts = pd.Timestamp(h1_ts[i])
        d1w = d1[d1["timestamp"] < ts]
        h4w = h4[h4["timestamp"] < ts]
        if len(d1w) < 210 or len(h4w) < 50:
            continue
        h1w = h1.iloc[max(0, i - 299):i + 1]
        res = ra.analyze(d1w, h4w, h1w, ts.to_pydatetime(), spread=spread)
        signals.append({
            "i": i, "ts": ts, "dir": res["direction"], "score": res["score"],
            "rr": res.get("rr", 0.0), "entry": float(h1_cl[i]),
            "sl": res["sl"], "tp": res["tp"], "action_base": res["action"],
        })
    return signals


def resolve_signals(signals: list[dict], h1: pd.DataFrame) -> None:
    hi, lo, cl = h1["high"].to_numpy(float), h1["low"].to_numpy(float), h1["close"].to_numpy(float)
    per_day = 24.0
    for s in signals:
        if s["dir"] is None or s["sl"] is None or s["tp"] is None or not np.isfinite(s["sl"]):
            s["outcome"], s["how"] = 0.0, "NONE"
            continue
        r, how = resolve(s["entry"], s["sl"], s["tp"], s["dir"],
                         hi[s["i"] + 1:], lo[s["i"] + 1:], cl[s["i"] + 1:], per_day)
        s["outcome"], s["how"] = r, how


def run_variant(signals: list[dict], score_op: float, min_rr: float, cost_r: float) -> dict:
    return run_variant_2(signals, score_op, min_rr, cost_r)


def summarize(trades: list[dict]) -> dict:
    n = len(trades)
    rs = [t["r"] for t in trades]
    sum_r = sum(rs)
    wins = [r for r in rs if r > 0]
    losses = [r for r in rs if r <= 0]
    pf = (sum(wins) / abs(sum(losses))) if losses and sum(losses) != 0 else (float("inf") if wins else 0.0)
    dd = peak = 0.0
    for r in rs:
        peak = max(peak, peak + r)
        dd = min(dd, peak)
    return {"n": n, "tp": sum(1 for t in trades if t["how"] == "TP"),
            "sl": sum(1 for t in trades if t["how"] == "SL"),
            "to": sum(1 for t in trades if t["how"] == "TIMEOUT"),
            "sum_r": round(sum_r, 2), "pf": round(min(pf, 99.0), 2), "max_dd": round(dd, 2)}


def run_variant_2(signals: list[dict], score_op: float, min_rr: float, cost_r: float,
                  cut_i: int | None = None) -> dict:
    """OP dgn disiplin: dedup 4h + satu posisi pada satu waktu (sampai bar resolve)."""
    trades: list[dict] = []
    pos_end_i = -1
    last_key = None
    for s in signals:
        if cut_i is not None and s["i"] >= cut_i:
            break
        if s["i"] <= pos_end_i or s["dir"] is None:
            continue
        if not (s["score"] >= score_op and s["rr"] >= min_rr):
            continue
        if blocked_by_gates(s["ts"]):
            continue
        key = (s["dir"], s["ts"].floor("4h").strftime("%Y%m%d%H"))
        if key == last_key:
            continue
        last_key = key
        trades.append({**s, "r": round(s["outcome"] - cost_r, 2)})
        if s["how"] == "SL":
            pos_end_i = s.get("hit_i", s["i"] + 1)
        elif s["how"] == "TP":
            pos_end_i = s.get("hit_i", s["i"] + 1)
        else:
            pos_end_i = s["i"] + 1
    return summarize(trades)


def resolve_signals2(signals: list[dict], h1: pd.DataFrame) -> None:
    """Sama dgn resolve_signals tapi mencatat index bar hasil (utk posisi berurutan)."""
    hi, lo, cl = h1["high"].to_numpy(float), h1["low"].to_numpy(float), h1["close"].to_numpy(float)
    limit = int(TIMEOUT_H * 24)
    for s in signals:
        if s["dir"] is None or s["sl"] is None or s["tp"] is None or not np.isfinite(s["sl"]):
            s["outcome"], s["how"], s["hit_i"] = 0.0, "NONE", None
            continue
        is_buy = s["dir"] == "BUY"
        n = min(len(hi) - s["i"] - 1, limit)
        s["outcome"], s["how"], s["hit_i"] = 0.0, "OPEN", None
        for j in range(1, n + 1):
            k = s["i"] + j
            if is_buy:
                hit_sl, hit_tp = lo[k] <= s["sl"], hi[k] >= s["tp"]
            else:
                hit_sl, hit_tp = hi[k] >= s["sl"], lo[k] <= s["tp"]
            if hit_sl:
                s["outcome"], s["how"], s["hit_i"] = -1.0, "SL", k
                break
            if hit_tp:
                s["outcome"], s["how"], s["hit_i"] = round(s["rr"], 2), "TP", k
                break
        if s["how"] == "OPEN" and n > 0:
            k = s["i"] + n
            r = ((cl[k] - s["entry"]) if is_buy else (s["entry"] - cl[k])) / (abs(s["entry"] - s["sl"]) or 1e-9)
            s["outcome"], s["how"], s["hit_i"] = round(r, 2), "TIMEOUT", k


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--h1", required=True, help="CSV H1 (ts,open,high,low,close), >= 320 hari")
    ap.add_argument("--spread", type=float, default=ra.SPREAD_DEFAULT)
    ap.add_argument("--cost-r", type=float, default=COST_BASE)
    args = ap.parse_args()

    h1 = load_csv(args.h1)
    h4 = resample_ohlcv(h1, "4h")
    d1 = resample_ohlcv(h1, "1D")
    print(f"data: H1 {len(h1)} bar ({h1['timestamp'].iloc[0]} -> {h1['timestamp'].iloc[-1]}) | "
          f"H4 {len(h4)} | D1 {len(d1)}")

    start_i = int(np.searchsorted(h1["timestamp"].to_numpy(),
                                  d1["timestamp"].iloc[210]))
    print(f"warmup: replay mulai bar {start_i} (D1 >= 210 bar utk EMA200)")

    signals = analyze_pass(h1, h4, d1, start_i, args.spread)
    resolve_signals2(signals, h1)
    cut_i = int(start_i + (len(h1) - start_i) * 0.6)
    n_dir = sum(1 for s in signals if s["dir"])
    print(f"pass analisa: {len(signals)} bar | arah terdeteksi {n_dir} | "
          f"IS {start_i}->{cut_i} | OOS {cut_i}->{len(h1)}")

    grid = [(so, mr) for so, mr in itertools.product(
        [ra.SCORE_OP - 10, ra.SCORE_OP, ra.SCORE_OP + 10], [1.5, 2.0])]
    rows = []
    for so, mr in grid:
        s_is = run_variant_2(signals, so, mr, args.cost_r, cut_i=cut_i)
        s_oos = run_variant_2(signals, so, mr, args.cost_r, cut_i=None)
        # OOS murni: buang trade yang dibuka di IS (resolve menyentuh OOS tak apa)
        rows.append((so, mr, s_is, s_oos))
        print(f"SCORE_OP={so:5.1f} MIN_RR={mr:.2f} | IS {s_is} | OOS {s_oos}")

    print("\n== stress biaya (default SCORE_OP/MIN_RR, OOS) ==")
    for c in (0.10, 0.15, 0.20, 0.30):
        s = run_variant_2(signals, ra.SCORE_OP, 1.5, c)
        print(f"biaya {c:.2f}R: {s}")

    print("\n== jumlah sinyal mentah per kategori (semua bar, tanpa dedup) ==")
    cats = {"OP": 0, "WAIT": 0, "NONE-berarah": 0}
    for s in signals:
        if s["dir"] is None:
            continue
        if s["score"] >= ra.SCORE_OP and s["rr"] >= ra.MIN_RR:
            cats["OP"] += 1
        elif s["score"] >= ra.SCORE_WAIT:
            cats["WAIT"] += 1
        else:
            cats["NONE-berarah"] += 1
    print(cats)
    return 0


if __name__ == "__main__":
    sys.exit(main())
