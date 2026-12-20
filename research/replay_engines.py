#!/usr/bin/env python3
"""RN-072 — Harness riset permanen: replay engine compare-bot di data nyata.

Latar: replay forensik RN-059..071 selama ini memakai skrip ad-hoc di /tmp
yang hilang tiap sandbox berganti. Alat ini menginstitusikan cara mengukur:
setiap perubahan engine di masa depan diuji dengan alat yang SAMA, sehingga
angkanya bisa dibandingkan dan tidak ada keputusan tanpa bukti.

Cara pakai:
  python research/replay_engines.py --csv data.csv --engine meanrev
  python research/replay_engines.py --csv daily.csv --engine turtle
  python research/replay_engines.py --csv m5.csv --engine dual_macd_m5 dual_macd_m5_fib
  python research/replay_engines.py --csv m5.csv --engine all

Format CSV: kolom lower-case `ts|close_time, o|open, h|high, l|low, c|close`
(index = waktu bar; bar TERTUTUP saja — bar berjalan wajib dibuang sebelumnya).

Aturan replay = aturan live (resolve_outcomes):
- meanrev (SCALPING, 15m): SL/TP dari sinyal; satu bar menyentuh dua-duanya
  -> SL dihitung dulu (konservatif); satu posisi pada satu waktu.
- turtle (SWING, 1d): SL/TP sama.
- dual-MACD murni: exit HANYA saat cross balik (tanpa SL/TP), 1R = ATR entry.
Biaya: --cost-r per trade (spread+slippage, satuan R), default 0.15.
Output: n, WR, ΣR (neto biaya), PF, worst, maxDD, streak rugi terpanjang.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import compare_bot as cb  # noqa: E402


def load_csv(path: str) -> pd.DataFrame:
    df = pd.read_csv(path)
    df.columns = [c.lower() for c in df.columns]
    tcol = "ts" if "ts" in df.columns else "close_time" if "close_time" in df.columns else None
    if tcol is None:
        raise SystemExit("CSV wajib punya kolom waktu `ts` atau `close_time`")
    df[tcol] = pd.to_datetime(df[tcol], utc=True)
    df = df.rename(columns={"open": "o", "high": "h", "low": "l", "close": "c"})
    df = df.set_index(tcol).sort_index()
    return df[~df.index.duplicated(keep="last")]


def _r_sl_tp(entry: float, sl: float, tp: float, direction: str,
             bars: pd.DataFrame) -> tuple[float, pd.Timestamp]:
    """Resolusi SL/TP konservatif (SL dulu bila satu bar menyentuh dua-duanya)."""
    is_buy = direction == "BUY"
    if len(bars) == 0:
        return 0.0, None  # sinyal di bar terakhir data -> tak ada forward window
    for ts, bar in bars.iterrows():
        hit_sl = (bar["l"] <= sl) if is_buy else (bar["h"] >= sl)
        hit_tp = (bar["h"] >= tp) if is_buy else (bar["l"] <= tp)
        if hit_sl:
            return -1.0, ts
        if hit_tp:
            risk = abs(entry - sl)
            r = abs(tp - entry) / risk if risk > 0 else 0.0
            return r, ts
    return 0.0, bars.index[-1]  # tak tersentuh -> tutup di bar terakhir (0R)


def _r_pure(entry: float, direction: str, bars: pd.DataFrame, mf: pd.Series,
            ms: pd.Series, start_i: int) -> tuple[float | None, pd.Timestamp]:
    """Harga exit saat cross balik; None bila posisi masih terbuka di akhir data."""
    is_buy = direction == "BUY"
    d = mf - ms
    for j in range(start_i + 1, len(bars)):
        below = d.iloc[j] < 0
        above = d.iloc[j] > 0
        prev = d.iloc[j - 1]
        if is_buy and below and prev >= 0:
            return float(bars["c"].iloc[j]), bars.index[j]
        if (not is_buy) and above and prev <= 0:
            return float(bars["c"].iloc[j]), bars.index[j]
    return None, bars.index[-1]


def _stats(trades: list[dict], cost_r: float) -> dict:
    if not trades:
        return {"n": 0}
    rs = np.array([t["r"] - cost_r for t in trades])
    gp = rs[rs > 0].sum()
    gl = -rs[rs <= 0].sum()
    pf = gp / gl if gl > 0 else float("inf")
    eq = np.cumsum(rs)
    streak = cur = 0
    for x in rs:
        cur = cur + 1 if x <= 0 else 0
        streak = max(streak, cur)
    return {
        "n": int(len(rs)),
        "wr_pct": round(100 * float((rs > 0).mean()), 1),
        "sum_r": round(float(rs.sum()), 2),
        "expectancy_r": round(float(rs.mean()), 3),
        "pf": round(float(pf), 2),
        "worst_r": round(float(rs.min()), 2),
        "max_dd_r": round(float((eq - np.maximum.accumulate(eq)).min()), 2),
        "longest_loss_streak": streak,
        "cost_r_per_trade": cost_r,
    }


def replay_meanrev(df: pd.DataFrame, cost_r: float) -> dict:
    """engine_meanrev bar-per-bar pada data 15m; aturan exit = resolve_outcomes.

    Jendela 500 bar terakhir per evaluasi (engine hanya butuh SMA48/RSI2/slope50/
    ATR14; EWM RSI2 sudah konvergen) — setara live, replay tetap cepat."""
    trades: list[dict] = []
    i = 0
    n = len(df)
    while i < n - 1:
        window = df.iloc[max(0, i - 499): i + 1]
        if len(window) < 80:
            i += 1
            continue
        sig, _ = cb.engine_meanrev(window)
        if sig is None:
            i += 1
            continue
        fwd = df.iloc[i + 1:]
        r, ts_out = _r_sl_tp(sig["entry"], sig["sl"], sig["tp"], sig["direction"], fwd)
        if ts_out == fwd.index[-1]:
            r = float((df["c"].iloc[-1] - sig["entry"])
                      * (1 if sig["direction"] == "BUY" else -1)
                      / abs(sig["entry"] - sig["sl"]))
        trades.append({"in": df.index[i], "out": ts_out, "dir": sig["direction"], "r": r})
        # lompat ke bar setelah exit (satu posisi pada satu waktu)
        i = df.index.get_loc(ts_out) + 1
    return _stats(trades, cost_r)


def replay_turtle(df1d: pd.DataFrame, cost_r: float) -> dict:
    trades: list[dict] = []
    i = 0
    n = len(df1d)
    while i < n - 1:
        window = df1d.iloc[: i + 1]
        if len(window) < cb.DC_ENTRY + 5:
            i += 1
            continue
        sig, _ = cb.engine_turtle(window)
        if sig is None:
            i += 1
            continue
        fwd = df1d.iloc[i + 1:]
        r, ts_out = _r_sl_tp(sig["entry"], sig["sl"], sig["tp"], sig["direction"], fwd)
        unrealized = float((df1d["c"].iloc[-1] - sig["entry"])
                           * (1 if sig["direction"] == "BUY" else -1)
                           / abs(sig["entry"] - sig["sl"]))
        trades.append({"in": df1d.index[i], "out": ts_out, "dir": sig["direction"],
                       "r": r if ts_out != fwd.index[-1] else unrealized})
        i = df1d.index.get_loc(ts_out) + 1
    return _stats(trades, cost_r)


def replay_breakout(df: pd.DataFrame, cost_r: float) -> dict:
    """engine_session_breakout bar-per-bar pada data 15m (jendela NY 12-17 UTC)."""
    trades: list[dict] = []
    i = 0
    n = len(df)
    while i < n - 1:
        window = df.iloc[max(0, i - 499): i + 1]
        if len(window) < 80:
            i += 1
            continue
        sig, _ = cb.engine_session_breakout(window)
        if sig is None:
            i += 1
            continue
        fwd = df.iloc[i + 1:]
        r, ts_out = _r_sl_tp(sig["entry"], sig["sl"], sig["tp"], sig["direction"], fwd)
        if ts_out == fwd.index[-1]:
            r = float((df["c"].iloc[-1] - sig["entry"])
                      * (1 if sig["direction"] == "BUY" else -1)
                      / abs(sig["entry"] - sig["sl"]))
        trades.append({"in": df.index[i], "out": ts_out, "dir": sig["direction"], "r": r})
        i = df.index.get_loc(ts_out) + 1
    return _stats(trades, cost_r)


def replay_pure(df: pd.DataFrame, cost_r: float, engine_name: str) -> dict:
    engine = {
        "dual_macd_m5": cb.engine_dual_macd_m5,
        "dual_macd_m5_fib": cb.engine_dual_macd_m5_fib,
        "dual_macd_m15": cb.engine_dual_macd_m15,
    }[engine_name]
    lines = {"dual_macd_m5": cb._macd_lines_dm3,
             "dual_macd_m5_fib": cb._macd_lines_fib,
             "dual_macd_m15": cb._macd_lines_dm2}[engine_name]
    cool = {"dual_macd_m5": cb.DM3_COOL_BARS,
            "dual_macd_m5_fib": cb.DMF_COOL_BARS,
            "dual_macd_m15": cb.DM2_COOL_BARS}[engine_name]
    min_spread = {"dual_macd_m5": cb.DM3_MIN_SPREAD,
                  "dual_macd_m5_fib": cb.DMF_MIN_SPREAD,
                  "dual_macd_m15": cb.DM2_MIN_SPREAD}[engine_name]
    mf, ms = lines(df["c"])
    d = (mf - ms).to_numpy()
    xs = np.where(((d[:-1] <= 0) & (d[1:] > 0)) | ((d[:-1] >= 0) & (d[1:] < 0)))[0] + 1
    trades: list[dict] = []
    last_sig, last_dir = -10**9, None
    a = cb.atr_series(df, 14)
    for i_last in range(220, len(df)):
        cands = xs[(xs <= i_last) & (xs > i_last - cb.DM_CROSS_LOOKBACK)]
        if len(cands) == 0:
            continue
        ix = int(cands[-1])
        bull = d[ix] > 0
        direction = "BUY" if bull else "SELL"
        if last_sig == ix or (ix - last_sig) < cool or last_dir == direction:
            continue
        avx = float(a.iloc[ix]) if not np.isnan(a.iloc[ix]) else 0.0
        if avx <= 0 or abs(mf.iloc[ix] - ms.iloc[ix]) / avx < min_spread:
            continue
        entry = float(df["c"].iloc[ix])
        r_px, ts_out = _r_pure(entry, direction, df, mf, ms, ix)
        if r_px is None:
            r = float((df["c"].iloc[-1] - entry) * (1 if bull else -1) / avx)
        else:
            r = ((r_px - entry) if bull else (entry - r_px)) / avx
        trades.append({"in": df.index[ix], "out": ts_out, "dir": direction, "r": r})
        last_sig, last_dir = ix, direction
    return _stats(trades, cost_r)


def bar_minutes(df: pd.DataFrame) -> float:
    deltas = np.diff(df.index.values).astype("timedelta64[s]").astype(float) / 60.0
    return float(np.median(deltas)) if len(deltas) else 0.0


ENGINES_TF = {"meanrev": 15, "breakout": 15, "turtle": 1440,
              "dual_macd_m5": 5, "dual_macd_m5_fib": 5, "dual_macd_m15": 15}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", required=True)
    ap.add_argument("--engine", nargs="+",
                    choices=["meanrev", "breakout", "turtle", "dual_macd_m5",
                             "dual_macd_m5_fib", "dual_macd_m15", "all"],
                    default=["all"])
    ap.add_argument("--cost-r", type=float, default=0.15)
    args = ap.parse_args()
    df = load_csv(args.csv)
    engs = list(ENGINES_TF) if "all" in args.engine else args.engine
    print(f"data: {args.csv} ({len(df)} bar, {df.index[0]} -> {df.index[-1]}), "
          f"biaya {args.cost_r}R/trade")
    for eng in engs:
        step_min = bar_minutes(df)
        want_min = ENGINES_TF[eng]
        if step_min != want_min:
            print(f"skip {eng}: butuh bar {want_min}m (data median {step_min:g}m)")
            continue
        if eng == "meanrev":
            st = replay_meanrev(df, args.cost_r)
        elif eng == "breakout":
            st = replay_breakout(df, args.cost_r)
        elif eng == "turtle":
            st = replay_turtle(df, args.cost_r)
        else:
            st = replay_pure(df, args.cost_r, eng)
        print(f"{eng:20s}: {st}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
