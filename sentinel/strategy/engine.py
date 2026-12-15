"""SENTINEL Phase 3: deterministic trend-pullback strategy (XAUUSD v0).

Blueprint guardrail #2: no blind AI signals - this strategy is pure
deterministic math on CLOSED bars only (causal). Every emitted signal carries
a mandatory stop-loss; execution (backtest or paper) must route it through
sentinel.risk.engine.RiskEngine - nothing here places orders.

Rules v0 (long; short is the exact mirror):
- Trend: close > EMA(trend=200) and EMA(50) rising over the last 5 bars
- Regime: ADX(14) >= adx_min (default 20)
- Pullback: bar LOW touched EMA(20) (+ small ATR tolerance) and CLOSE
  reclaimed above EMA(20)
- Momentum: RSI(14) >= rsi_bull (default 45)
- Stop: min low of last `sl_swing_lookback` bars minus `sl_atr_buffer`*ATR(14),
  capped at `max_sl_atr`*ATR distance from the reference close
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

import pandas as pd

from ..analysis.indicators import adx, atr, ema, rsi


@dataclass(frozen=True)
class StrategyParams:
    ema_fast: int = 20
    ema_slow: int = 50
    ema_trend: int = 200
    adx_min: float = 20.0
    rsi_bull: float = 45.0
    rsi_bear: float = 55.0
    sl_swing_lookback: int = 5
    sl_atr_buffer: float = 0.5
    max_sl_atr: float = 2.5
    tp_r: float = 2.0
    max_hold_bars: int = 48
    cooldown_bars: int = 8
    warmup: int = 210


@dataclass(frozen=True)
class StrategySignal:
    bar_ts: pd.Timestamp   # timestamp of the CLOSED signal bar (entry is next bar open)
    direction: str         # "long" | "short"
    entry_ref: float       # close of the signal bar (reference; fills add friction)
    sl: float              # mandatory hard stop (guardrail #5)
    reason: str


def _sl_for_long(low_win: float, ref: float, a: float, p: StrategyParams) -> float:
    sl = low_win - p.sl_atr_buffer * a
    if ref - sl > p.max_sl_atr * a:
        sl = ref - p.max_sl_atr * a
    return sl


def _sl_for_short(high_win: float, ref: float, a: float, p: StrategyParams) -> float:
    sl = high_win + p.sl_atr_buffer * a
    if sl - ref > p.max_sl_atr * a:
        sl = ref + p.max_sl_atr * a
    return sl


def generate_signals(df: pd.DataFrame, params: Optional[StrategyParams] = None) -> List[StrategySignal]:
    """Deterministic signals from CLOSED bars. Entry assumption lives in the
    backtest/paper layer (next bar open); this function never looks ahead."""
    p = params or StrategyParams()
    if len(df) < max(p.warmup + 2, p.ema_trend + 2):
        return []
    c = df["Close"]
    ef = ema(c, p.ema_fast)
    es = ema(c, p.ema_slow)
    et = ema(c, p.ema_trend)
    a = atr(df, 14)
    ad = adx(df, 14)
    r = rsi(df, 14)

    out: List[StrategySignal] = []
    last_sig_i = -10**9
    n = len(df)
    for i in range(p.warmup, n - 1):
        if i - last_sig_i < p.cooldown_bars:
            continue
        px, f, s, t = float(c.iloc[i]), float(ef.iloc[i]), float(es.iloc[i]), float(et.iloc[i])
        ai, ri = float(ad.iloc[i]), float(r.iloc[i])
        if not all(map(lambda v: v == v and abs(v) != float("inf"), (px, f, s, t, ai, ri))):
            continue
        if ai < p.adx_min:
            continue
        low_win = float(df["Low"].iloc[i - p.sl_swing_lookback + 1: i + 1].min())
        high_win = float(df["High"].iloc[i - p.sl_swing_lookback + 1: i + 1].max())
        s_low = s > float(es.iloc[i - 5])
        s_high = s < float(es.iloc[i - 5])

        long_ok = (
            px > t and s_low
            and float(df["Low"].iloc[i]) <= f + 0.10 * float(a.iloc[i])
            and px > f and ri >= p.rsi_bull
        )
        short_ok = (
            px < t and s_high
            and float(df["High"].iloc[i]) >= f - 0.10 * float(a.iloc[i])
            and px < f and ri <= p.rsi_bear
        )
        if long_ok:
            sl = _sl_for_long(low_win, px, float(a.iloc[i]), p)
            if sl < px:
                out.append(StrategySignal(df.index[i], "long", px, round(sl, 2),
                                          f"trend-pullback long (ADX {ai:.1f}, RSI {ri:.1f})"))
                last_sig_i = i
        elif short_ok:
            sl = _sl_for_short(high_win, px, float(a.iloc[i]), p)
            if sl > px:
                out.append(StrategySignal(df.index[i], "short", px, round(sl, 2),
                                          f"trend-pullback short (ADX {ai:.1f}, RSI {ri:.1f})"))
                last_sig_i = i
    return out
