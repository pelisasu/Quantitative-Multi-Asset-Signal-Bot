#!/usr/bin/env python3
"""FASE 5 — Bot runner paper/dry-run XAUUSD (satu-pass per pemanggilan).

Cara kerja jujur:
- Membaca data historis lokal (data/xauusd_{tf}.parquet, hasil research/fetch_data.py).
- HANYA memproses candle yang sudah CLOSED (bar terakhir = selesai).
- Idempoten: bar terakhir yang diproses disimpan di reports/runner_state.json;
  pemanggilan ulang tidak memproses ulang bar yang sama / tidak double-entry.
- Order via DryRunSimulator (default). MT5/OANDA adapter ditolak bila tidak
  dikonfigurasi demo dengan benar.
- Log terstruktur → reports/bot_runtime.log.

Pemakaian:
  python execution/bot_runner.py --style scalping|intraday|swing
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from execution.broker_adapter import DryRunSimulator  # noqa: E402
from execution.risk_guard import RiskGuard  # noqa: E402
from strategy import intraday_h1, scalping_m5, swing_h4  # noqa: E402
from strategy.common import (SLIPPAGE, CONTRACT_OZ, COMMISSION_PER_LOT_SIDE,
                             spread_at, swap_cost)  # noqa: E402
from research.backtest_engine import _exit_price  # noqa: E402

TF_FOR_STYLE = {"scalping": "m5", "intraday": "m15", "swing": "h4"}
STRATEGY_FOR_STYLE = {"scalping": scalping_m5, "intraday": intraday_h1, "swing": swing_h4}
REPORTS = ROOT / "reports"
STATE = REPORTS / "runner_state.json"
LOGF = REPORTS / "bot_runtime.log"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.FileHandler(LOGF), logging.StreamHandler(sys.stdout)],
)
log = logging.getLogger("xau-paper-runner")


def load_data(tf: str) -> pd.DataFrame:
    f = ROOT / "data" / f"xauusd_{tf}.parquet"
    if not f.exists():
        raise FileNotFoundError(
            f"{f} tidak ada. Jalankan dulu: python research/fetch_data.py (NO SILENT ERRORS)."
        )
    return pd.read_parquet(f)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--style", required=True, choices=list(TF_FOR_STYLE))
    ap.add_argument("--capital", type=float, default=1000.0)
    args = ap.parse_args()

    # All styles share the same state file. Serialize read/modify/write.
    STATE.parent.mkdir(parents=True, exist_ok=True)
    with open(str(STATE) + ".lock", "a+") as lock:
        if fcntl is not None:
            fcntl.flock(lock, fcntl.LOCK_EX)
        else:
            import msvcrt
            lock.seek(0, os.SEEK_END)
            if lock.tell() == 0:
                lock.write("0")
                lock.flush()
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        run(args.style, args.capital)


def run(style: str, capital: float) -> None:
    tf = TF_FOR_STYLE[style]
    df = load_data(tf).copy()
    required = {"ts", "open", "high", "low", "close"}
    if not required.issubset(df.columns) or df.empty:
        raise ValueError("Data OHLCV kosong atau kolom wajib tidak lengkap")
    df["ts"] = pd.to_datetime(df["ts"], utc=True, errors="raise")
    if df["ts"].isna().any() or not df["ts"].is_monotonic_increasing or df["ts"].duplicated().any():
        raise ValueError("Timestamp data tidak valid, tidak urut, atau duplikat")
    for name in ("open", "high", "low", "close"):
        df[name] = pd.to_numeric(df[name], errors="raise")
    prices = df[["open", "high", "low", "close"]]
    if not np.isfinite(prices.to_numpy()).all() or (prices <= 0).any().any() or \
            (df["high"] < df[["open", "close", "low"]].max(axis=1)).any() or \
            (df["low"] > df[["open", "close", "high"]].min(axis=1)).any():
        raise ValueError("Harga OHLC tidak valid atau tidak konsisten")
    freq = pd.Timedelta({"m5": "5min", "m15": "15min", "h4": "4h"}[tf])
    if df["ts"].iloc[-1] + freq > pd.Timestamp.now(tz="UTC"):
        df = df.iloc[:-1]
        log.info("Bar terakhir belum closed — dibuang.")
    if len(df) < 2:
        raise ValueError("Data closed tidak cukup untuk paper run")
    df = df.reset_index(drop=True)
    sig = STRATEGY_FOR_STYLE[style].generate_signals(df)
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    saved = state.get(style, {})
    if isinstance(saved, str):
        log.warning("State lama hanya memiliki timestamp; posisi/equity lama tidak dapat dipulihkan.")
        saved = {"last_processed": saved}
    if not isinstance(saved, dict):
        raise ValueError("State paper tidak valid")
    rg = RiskGuard(capital0=capital, style=style)
    broker = DryRunSimulator()
    balance = float(saved.get("balance", capital))
    rg.peak = float(saved.get("peak", capital))
    rg.day_start = float(saved.get("day_start", capital))
    rg.last_day = pd.Timestamp(saved["last_day"]).date() if saved.get("last_day") else None
    rg.halted = bool(saved.get("halted", False))
    rg.halt_reason = saved.get("halt_reason", "")
    broker.position = saved.get("position")
    last_processed = saved.get("last_processed", "")
    if last_processed:
        previous = pd.Timestamp(last_processed)
        indices = df.index[df["ts"] > previous]
        start_i = int(indices[0]) if len(indices) else len(df)
    else:
        start_i = max(len(df) - 500, 1)
    n_orders = 0

    def save(t):
        state[style] = {"last_processed": str(t), "balance": balance,
                        "peak": rg.peak, "day_start": rg.day_start,
                        "last_day": rg.last_day.isoformat() if rg.last_day else None,
                        "halted": rg.halted, "halt_reason": rg.halt_reason,
                        "position": broker.position}
        tmp = str(STATE) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)
        os.replace(tmp, STATE)

    def close(t, px, reason):
        nonlocal balance
        trade = broker.close_position(t, px, reason)
        pnl = ((px - trade["entry_px"]) * trade["side"] * trade["lots"] * CONTRACT_OZ
               - 2 * COMMISSION_PER_LOT_SIDE * trade["lots"])
        balance += pnl
        log.info("[%s] CLOSE %s @ %s pnl=%.2f balance=%.2f", style, reason, t, pnl, balance)

    def check_bar(t, row, spread):
        p = broker.position
        if p is None:
            return
        side = p["side"]
        # Input parquet contains BID candles; closing a short pays the ask.
        shift = spread if side < 0 else 0.0
        op, hi, lo = (float(row[k]) + shift for k in ("open", "high", "low"))
        if rg.force_close_due(t):
            close(t, op - side * SLIPPAGE, "EOD_FORCE_CLOSE")
            return
        px, reason = _exit_price(side, op, p["sl"], p["tp"], hi, lo, t, 1.0)
        if px is not None:
            close(t, px, reason)

    for i in range(max(start_i, 1), len(df)):
        row = df.iloc[i]
        t = row["ts"]
        spread = spread_at(t)
        p = broker.position
        had_position = p is not None
        if p is not None and style == "swing" and last_processed:
            prev = pd.Timestamp(last_processed)
            for day in pd.date_range(prev.normalize(), t.normalize(), freq="D"):
                rollover = day + pd.Timedelta(hours=22)
                if prev < rollover <= t and rollover.weekday() < 5:
                    balance += swap_cost(p["lots"], p["side"], 1, int(rollover.weekday() == 2))
        open_equity = balance
        if p is not None:
            open_mark = float(row["open"]) + (spread if p["side"] < 0 else 0.0) - p["side"] * SLIPPAGE
            open_equity += ((open_mark - p["entry_px"]) * p["side"] * p["lots"] * CONTRACT_OZ
                            - 2 * COMMISSION_PER_LOT_SIDE * p["lots"])
        ok, _ = rg.allow_entry(t, spread, equity=open_equity)
        if rg.halted and p is not None:
            close(t, open_mark, "KILL_" + rg.halt_reason)
        check_bar(t, row, spread)
        if not had_position and broker.position is None and ok and (sig["long_entry"].iloc[i - 1] or sig["short_entry"].iloc[i - 1]):
            side = 1 if sig["long_entry"].iloc[i - 1] else -1
            dist = float(sig["sl_dist"].iloc[i - 1])
            # Budget worst-case ordinary stop including exit costs and commission.
            risk_dist = dist + SLIPPAGE + 2 * COMMISSION_PER_LOT_SIDE / CONTRACT_OZ
            lots, reason = rg.position_size(balance, risk_dist)
            if lots > 0:
                entry = float(row["open"]) + (spread if side > 0 else 0.0) + side * SLIPPAGE
                tp_dist = float(sig["tp_dist"].iloc[i - 1])
                oid = broker.submit_order(str(t), side, lots, entry, entry - side * dist,
                                          entry + side * tp_dist if tp_dist > 0 else 0.0)
                n_orders += 1
                log.info("[%s] OPEN id=%s @ %s", style, oid, t)
                check_bar(t, row, spread)
            else:
                log.info("[%s] entry DITOLAK (%s) @ %s", style, reason, t)
        p = broker.position
        equity = balance
        if p is not None:
            mark = float(row["close"]) + (spread if p["side"] < 0 else 0.0) - p["side"] * SLIPPAGE
            equity += ((mark - p["entry_px"]) * p["side"] * p["lots"] * CONTRACT_OZ
                       - 2 * COMMISSION_PER_LOT_SIDE * p["lots"])
        if rg.register_equity(t, equity) and p is not None:
            close(t, mark, "KILL_" + rg.halt_reason)
        last_processed = str(t)
        save(t)
    log.info("[%s] selesai: %d order paper; balance=%.2f state=%s", style, n_orders, balance, last_processed)


if __name__ == "__main__":
    main()
