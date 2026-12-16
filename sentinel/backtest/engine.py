"""SENTINEL Phase 4 (first cut): causal bar-loop backtester.

Rules enforced here (Blueprint):
- fills pay friction (spread + slippage, stress_mult for the 2x stress stage);
- every order passes sentinel.risk.engine.RiskEngine FIRST (sizing, overshoot,
  kill-switch, exposure cap) - rejected signals are skipped and counted;
- pessimistic intrabar ambiguity: if SL and TP are both touched inside the
  same bar, SL is assumed to hit FIRST;
- timeout exits at close pay full adverse friction;
- no look-ahead: entry is the NEXT bar's open after a closed signal bar.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

import pandas as pd

from ..config import SentinelConfig
from ..risk.engine import RiskEngine
from ..strategy.engine import StrategyParams, StrategySignal, generate_signals
from .friction import Friction


@dataclass
class BTResult:
    n_trades: int = 0
    wins: int = 0
    profit_factor: float = 0.0
    avg_r: float = 0.0
    total_r: float = 0.0
    max_dd: float = 0.0
    equity_final: float = 0.0
    rejected_risk: int = 0
    rejected_other: int = 0
    trades_r: List[float] = field(default_factory=list)
    reject_reasons: Dict[str, int] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "n_trades": self.n_trades,
            "winrate": round(self.wins / self.n_trades, 3) if self.n_trades else 0.0,
            "profit_factor": round(self.profit_factor, 3),
            "avg_r": round(self.avg_r, 3),
            "total_r": round(self.total_r, 2),
            "max_dd": round(self.max_dd, 3),
            "equity_final": round(self.equity_final, 2),
            "rejected_risk": self.rejected_risk,
            "rejected_other": self.rejected_other,
            "reject_reasons": dict(self.reject_reasons),
        }


def run_backtest(
    df: pd.DataFrame,
    cfg: SentinelConfig,
    friction: Friction,
    signals: Optional[List[StrategySignal]] = None,
    params: Optional[StrategyParams] = None,
    equity_start: Optional[float] = None,
) -> BTResult:
    """Run a causal backtest of `signals` over closed-bar `df`."""
    p = params or StrategyParams()
    sig_by_ts = {s.bar_ts: s for s in (signals if signals is not None else generate_signals(df, p))}
    eng = RiskEngine(cfg)
    equity = float(equity_start if equity_start is not None else cfg.balance_usd)
    peak = equity
    curve = [equity]
    res = BTResult(equity_final=equity)

    n = len(df)
    i = 1
    open_pos: Optional[dict] = None
    last_exit_j = -10**9
    last_date = None

    while i < n:
        ts = df.index[i]
        today = ts.date()
        if last_date != today:
            eng.on_day_start(equity, today)
            last_date = today

        o, h, l, cl = (
            float(df["Open"].iloc[i]), float(df["High"].iloc[i]),
            float(df["Low"].iloc[i]), float(df["Close"].iloc[i]),
        )

        # ---- manage open position (SL first = pessimistic on ambiguity) ----
        if open_pos is not None:
            d = open_pos["direction"]
            bars_held = i - open_pos["entry_j"]
            exit_px = None
            if d == "long":
                if l <= open_pos["sl"]:
                    exit_px = min(o, open_pos["sl"])
                elif h >= open_pos["tp"]:
                    exit_px = open_pos["tp"]
            else:
                if h >= open_pos["sl"]:
                    exit_px = max(o, open_pos["sl"])
                elif l <= open_pos["tp"]:
                    exit_px = open_pos["tp"]
            if exit_px is None and bars_held >= p.max_hold_bars:
                exit_px = cl
            if exit_px is not None:
                ex = friction.exit_price(d, exit_px)
                sign = 1.0 if d == "long" else -1.0
                pnl = (ex - open_pos["entry"]) * open_pos["units"] * sign
                fee_usd = (open_pos["entry"] + ex) * open_pos["units"] * (friction.taker_fee_bps / 10000.0)
                pnl -= fee_usd
                equity += pnl
                peak = max(peak, equity)
                curve.append(equity)
                res.max_dd = max(res.max_dd, (peak - equity) / max(peak, 1e-9))
                res.trades_r.append(pnl / max(open_pos["risk_usd"], 1e-9))
                res.n_trades += 1
                res.wins += 1 if pnl > 0 else 0
                eng.register_close(0)
                open_pos = None
                last_exit_j = i
            i += 1
            continue

        # ---- new entry? the signal bar was the PREVIOUS closed bar ----
        if eng.kill_switch_active(equity, today):
            res.rejected_other += 1
            i += 1
            continue
        sig = sig_by_ts.get(df.index[i - 1])
        if sig is None or (i - last_exit_j) < p.cooldown_bars:
            i += 1
            continue
        fill = friction.entry_price(sig.direction, o)
        sl_dist = abs(fill - sig.sl)
        if sl_dist <= 0:
            i += 1
            continue
        dec = eng.validate_order(sig.direction, fill, sig.sl, equity=equity, today=today)
        if not dec.allowed:
            reason = dec.reason.lower()
            key = "killswitch" if "kill" in reason else ("overshoot" if ("overshoot" in reason or "budget" in reason) else dec.reason.split(":")[0].strip())
            res.reject_reasons[key] = res.reject_reasons.get(key, 0) + 1
            if "kill" in reason:
                res.rejected_other += 1
            else:
                res.rejected_risk += 1
            i += 1
            continue
        tp = (fill + p.tp_r * sl_dist) if sig.direction == "long" else (fill - p.tp_r * sl_dist)
        units = dec.lot * cfg.pip_value_per_lot
        eng.register_open(sig.direction, fill, sig.sl, dec.lot, dec.risk_usd)
        open_pos = {
            "direction": sig.direction, "entry": fill, "sl": sig.sl, "tp": tp,
            "units": units, "risk_usd": dec.risk_usd, "entry_j": i,
        }
        # Revisit this candle to evaluate the new position's SL/TP immediately.
        # The open fill occurs before its high/low; stop wins if both are hit.
        continue

    if open_pos is not None:
        # Close the remaining position at the last observable close, with costs.
        ex = friction.exit_price(open_pos["direction"], float(df["Close"].iloc[-1]))
        sign = 1.0 if open_pos["direction"] == "long" else -1.0
        pnl = (ex - open_pos["entry"]) * open_pos["units"] * sign
        pnl -= (open_pos["entry"] + ex) * open_pos["units"] * (friction.taker_fee_bps / 10000.0)
        equity += pnl
        res.max_dd = max(res.max_dd, (peak - equity) / max(peak, 1e-9))
        res.trades_r.append(pnl / max(open_pos["risk_usd"], 1e-9))
        res.n_trades += 1
        res.wins += 1 if pnl > 0 else 0
        eng.register_close(0)

    res.equity_final = equity
    res.avg_r = sum(res.trades_r) / len(res.trades_r) if res.trades_r else 0.0
    res.total_r = sum(res.trades_r)
    gw = sum(r for r in res.trades_r if r > 0)
    gl = abs(sum(r for r in res.trades_r if r < 0))
    res.profit_factor = gw / (gl + 1e-9) if res.trades_r else 0.0
    return res
