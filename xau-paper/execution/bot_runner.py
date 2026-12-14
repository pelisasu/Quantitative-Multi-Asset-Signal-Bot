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
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from execution.broker_adapter import DryRunSimulator  # noqa: E402
from execution.risk_guard import RiskGuard  # noqa: E402
from strategy import intraday_h1, scalping_m5, swing_h4  # noqa: E402
from strategy.common import SLIPPAGE, spread_at, atr  # noqa: E402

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

    tf = TF_FOR_STYLE[args.style]
    mod = STRATEGY_FOR_STYLE[args.style]
    df = load_data(tf)
    # HANYA candle closed: bar terakhir bisa jadi belum selesai → buang jika
    # intervalnya belum lewat dari waktu sekarang (data historis biasanya ok).
    last_ts = df["ts"].iloc[-1]
    freq = pd.Timedelta({"m5": "5min", "m15": "15min", "h4": "4h"}[tf])
    if last_ts + freq > pd.Timestamp.now(tz="UTC"):
        df = df.iloc[:-1]
        log.info("Bar terakhir belum closed — dibuang (idempoten & tanpa look-ahead).")

    sig = mod.generate_signals(df)
    rg = RiskGuard(capital0=args.capital, style=args.style)
    broker = DryRunSimulator()
    a = atr(df, 14)

    state = {}
    if STATE.exists():
        state = json.loads(STATE.read_text())
    last_processed = state.get(args.style, "")
    df["idx"] = range(len(df))
    # mulai dari bar setelah yang terakhir diproses
    if last_processed:
        mask = df["ts"].astype(str) > last_processed
        start_i = int(mask.idxmax()) if mask.any() else len(df)
    else:
        start_i = max(len(df) - 500, 0)  # paper run mulai dari 500 bar terakhir

    n_orders = 0
    for i in range(max(start_i, 1), len(df)):
        t = df["ts"].iloc[i]
        sprd = spread_at(t)
        ok, why = rg.allow_entry(t, sprd, equity=args.capital)
        if rg.force_close_due(t) and broker.position is not None:
            broker.close_position(t, float(df["close"].iloc[i]), "EOD_FORCE_CLOSE")
            log.info(f"[{args.style}] force-close 21:30 UTC @ {t}")
        if broker.position is None and (sig["long_entry"].iloc[i - 1] or sig["short_entry"].iloc[i - 1]) and ok:
            side = 1 if sig["long_entry"].iloc[i - 1] else -1
            dist = float(sig["sl_dist"].iloc[i - 1])
            lots, reason = rg.position_size(args.capital, dist)
            if lots <= 0:
                log.info(f"[{args.style}] entry DITOLAK ({reason}) @ {t} sl_dist={dist:.2f}")
                continue
            entry_px = float(df["open"].iloc[i]) + side * (sprd / 2 + SLIPPAGE)
            slp = entry_px - side * dist
            tpp = entry_px + side * float(sig["tp_dist"].iloc[i - 1]) if sig["tp_dist"].iloc[i - 1] > 0 else 0.0
            oid = broker.submit_order(t, side, lots, entry_px, slp, tpp)
            n_orders += 1
            log.info(f"[{args.style}] OPEN id={oid} {'LONG' if side > 0 else 'SHORT'} lots={lots:.2f} "
                     f"entry~{entry_px:.2f} SL={slp:.2f} TP={tpp:.2f} @ {t}")
        rg.register_equity(t, args.capital)  # paper: equity flat (posisi disimulasikan ringan)
        last_processed = str(t)

    state[args.style] = last_processed
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, indent=2))
    log.info(f"[{args.style}] selesai: {n_orders} order paper dibuat; state={last_processed}")


if __name__ == "__main__":
    main()
