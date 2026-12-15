# SENTINEL — Standalone XAUUSD Analysis & Paper-Trading System (Blueprint-native)

SENTINEL is a **separate, from-scratch system** built to the "Complete AI Trading
Analyst & Bot Master Blueprint" guardrails. It lives in its own folder and shares
NOTHING with the legacy production bot (`bot.py`, `revo_analyst.py`) — different
process, different state, different risk envelope.

- Focus market: **XAUUSD (spot gold)**
- Execution: **paper trading + Telegram notification only** (no order routing until
  the full staged gate passes: Analysis -> Backtest -> OOS/Stress -> Paper -> Micro-live)
- Code, docstrings, identifiers and logs: **English**. User-facing reports: per Blueprint.

## Guardrails (NON-NEGOTIABLE, enforced in code)

| # | Guardrail | Where enforced |
|---|-----------|----------------|
| 1 | Zero look-ahead / point-in-time | `analysis/data.py` (closed bars only, UTC, no future leak), `analysis/indicators.py` (causal indicators only) |
| 2 | No blind AI signals | No LLM anywhere in the signal path. Deterministic math only. |
| 3 | Bear-case / anti-confirmation bias | `analysis/report.py` — every report MUST carry a Bull Case AND a Bear Case with invalidation levels |
| 4 | Realistic friction modeling | `backtest/friction.py` (spread + slippage + fees; 2x stress mandatory) |
| 5 | Hard risk engine first | `risk/engine.py` — unit-tested sizing, hard SL required, max exposure, daily DD kill-switch. No execution path exists without passing it. |
| 6 | Zero hardcoded secrets | `.env.example` only; secrets via environment (gitignored) |
| 7 | Staged validation | This README + journal gates; paper mode cannot be bypassed |

## Layout

```
sentinel/
├── README.md            <- this file
├── .env.example         <- template, no secrets
├── config.py            <- env-driven settings
├── analysis/
│   ├── __init__.py
│   ├── data.py          <- point-in-time market data loader (closed bars only)
│   ├── indicators.py    <- causal indicators (EMA/ATR/RSI/ADX/swings)
│   └── report.py        <- structured Market Analysis Report (Bull + Bear case)
├── strategy/
│   └── engine.py        <- deterministic trend-pullback v0 (Phase 3, DONE)
├── risk/
│   ├── __init__.py
│   └── engine.py        <- hard risk engine (Phase 3, unit-tested)
├── backtest/
│   ├── __init__.py
│   ├── engine.py        <- causal bar-loop backtester (Phase 4, first cut)
│   └── friction.py      <- spread/slippage/fee model (Phase 4, stress 2x first-class)
└── execution/
    ├── __init__.py
    └── paper.py         <- paper broker + journal + Telegram notify (Phase 5)
```

## Research queue (shared house ledger: `docs/RESEARCH_NOTES.md`)

- **R-18**: Bull/Bear case format adoption back into legacy reports (owner decision).
- **R-19**: VectorBT-powered fast indicator ablation (owner-picked from catalog).
- Blueprint catalog items NOT adopted (rejected with reason, house principle
  "adopt ideas, reject bodies"): wholesale framework replacement (Freqtrade,
  NautilusTrader, LEAN, etc.) — SENTINEL is the sanctioned from-scratch system, so
  external frameworks remain optional research references only.

## Status

- Phase 1 (workspace + guardrail scaffolding): **DONE**
- Phase 3 core (hard risk engine): **DONE, unit-tested** (see `tests/test_sentinel_risk_engine.py`)
- Phase 2 (analysis engine v0: regime + levels + Bull/Bear report): **DONE (v0)**
- Phase 3 (strategy v0, deterministic + causal): **DONE, unit-tested**
- Phase 4 (backtest engine + 2x stress): **first cut DONE** (full WF + calibration queued)
- Phase 5 (paper broker + Telegram): queued
