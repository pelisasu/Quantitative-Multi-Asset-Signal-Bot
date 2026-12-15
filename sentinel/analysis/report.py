"""Structured Market Analysis Report for SENTINEL.

Blueprint guardrail #3: every report MUST contain BOTH a Bull Case and a Bear
Case, each with explicit invalidation levels, plus trend/regime and confidence.
This is v0 (deterministic technicals only); macro and sentiment modules are
queued and will extend, never replace, the two-case structure.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from .data import Dataset
from .indicators import add_indicators, swing_levels


@dataclass
class MarketReport:
    symbol: str
    as_of: str
    source: str
    regime: str                 # TREND_UP | TREND_DOWN | RANGE | TRANSITION
    trend: str
    close: float
    atr: float
    adx: float
    rsi: float
    support: Optional[float]
    resistance: Optional[float]
    confidence: float           # 0..1 deterministic score
    bull_case: str
    bear_case: str
    invalidation_long: Optional[float]
    invalidation_short: Optional[float]
    notes: list = field(default_factory=list)

    @staticmethod
    def _fmt(x: Optional[float]) -> str:
        return f"{x:.2f}" if x is not None else "n/a"

    def to_message(self) -> str:
        lines = [
            f"SENTINEL Market Report - {self.symbol} @ {self.as_of} (source: {self.source})",
            f"Regime: {self.regime} | ADX {self.adx:.1f} | RSI {self.rsi:.1f} | ATR {self.atr:.2f}",
            f"Close: {self.close:.2f} | S: {self._fmt(self.support)} | R: {self._fmt(self.resistance)}",
            f"Confidence: {self.confidence:.0%}",
            "",
            f"BULL CASE: {self.bull_case}",
            f"  invalidation: {self._fmt(self.invalidation_long)}",
            "",
            f"BEAR CASE: {self.bear_case}",
            f"  invalidation: {self._fmt(self.invalidation_short)}",
        ]
        if self.notes:
            lines.append("Notes: " + "; ".join(self.notes))
        return "\n".join(lines)


def build_report(ds: Dataset, symbol: str = "XAUUSD") -> MarketReport:
    """Build a v0 deterministic report from a closed-bar dataset."""
    df = add_indicators(ds.df)
    if len(df) < 210:
        raise ValueError(f"[sentinel:report] need >=210 closed bars, got {len(df)}")
    last = df.iloc[-1]
    close = float(last["Close"])
    atr_v = float(last["atr14"])
    adx_v = float(last["adx14"])
    rsi_v = float(last["rsi14"])
    ema50, ema200 = float(last["ema50"]), float(last["ema200"])
    support, resistance = swing_levels(df, lookback=20)

    if adx_v >= 20 and close > ema50 > ema200:
        regime = "TREND_UP"
        trend = "uptrend: close > EMA50 > EMA200 with ADX confirming"
    elif adx_v >= 20 and close < ema50 < ema200:
        regime = "TREND_DOWN"
        trend = "downtrend: close < EMA50 < EMA200 with ADX confirming"
    elif adx_v < 15:
        regime = "RANGE"
        trend = "range/chop: ADX weak, no directional edge claimed"
    else:
        regime = "TRANSITION"
        trend = "transition: structure and momentum disagree - low conviction"

    # Deterministic confidence: trend structure alignment + momentum room.
    conf = 0.5
    if regime == "TREND_UP":
        conf += 0.2 if rsi_v < 70 else 0.05
        conf -= 0.0 if (resistance is None or resistance > close) else 0.15
    elif regime == "TREND_DOWN":
        conf += 0.2 if rsi_v > 30 else 0.05
        conf -= 0.0 if (support is None or support < close) else 0.15
    elif regime == "RANGE":
        conf -= 0.2
    conf = max(0.0, min(1.0, conf))

    if regime == "TREND_UP":
        if resistance:
            bull = f"{trend}; continuation toward resistance {MarketReport._fmt(resistance)} (room {(resistance - close) / atr_v:.1f} ATR)"
        else:
            bull = f"{trend}; room above is unbounded by recent structure"
        if support:
            bear = f"loss of EMA50 and close below support {MarketReport._fmt(support)} flips structure; RSI {rsi_v:.0f} warns of exhaustion on longs"
        else:
            bear = "loss of EMA50 flips structure; no recent support reference"
        inv_long, inv_short = support, ema200
    elif regime == "TREND_DOWN":
        if support:
            bear = f"{trend}; continuation toward support {MarketReport._fmt(support)} (room {(close - support) / atr_v:.1f} ATR)"
        else:
            bear = f"{trend}; room below is unbounded by recent structure"
        if resistance:
            bull = f"reclaim of EMA50 and close above resistance {MarketReport._fmt(resistance)} flips structure; RSI {rsi_v:.0f} warns of squeeze on shorts"
        else:
            bull = "reclaim of EMA50 flips structure; no recent resistance reference"
        inv_long, inv_short = ema200, resistance
    else:
        bull = f"{trend}; long only on confirmed break above resistance {MarketReport._fmt(resistance)}"
        bear = f"{trend}; short only on confirmed break below support {MarketReport._fmt(support)}"
        inv_long, inv_short = resistance, support

    notes = []
    if not np_isfinite(atr_v) or atr_v <= 0:
        notes.append("ATR invalid - data quality warning")
    return MarketReport(
        symbol=symbol,
        as_of=str(df.index[-1]),
        source=ds.source,
        regime=regime,
        trend=trend,
        close=close,
        atr=atr_v,
        adx=adx_v,
        rsi=rsi_v,
        support=support,
        resistance=resistance,
        confidence=conf,
        bull_case=bull,
        bear_case=bear,
        invalidation_long=inv_long,
        invalidation_short=inv_short,
        notes=notes,
    )


def np_isfinite(x: float) -> bool:
    return x == x and abs(x) != float("inf")
