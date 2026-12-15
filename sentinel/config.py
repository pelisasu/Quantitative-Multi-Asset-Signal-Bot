"""SENTINEL configuration.

All tunables come from the environment (Blueprint guardrail #6: zero hardcoded
secrets / owner-owned risk envelope). Defaults are deliberately conservative.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _f(key: str, default: str) -> float:
    try:
        return float(os.getenv(key, default))
    except ValueError:
        return float(default)


@dataclass
class SentinelConfig:
    version: str = "0.1.0"

    # --- account / risk envelope (Blueprint guardrail #5) -------------------
    balance_usd: float = field(default_factory=lambda: _f("SENTINEL_BALANCE", "1000.0"))
    risk_pct_per_trade: float = field(default_factory=lambda: _f("SENTINEL_RISK_PCT", "0.75"))
    max_open_exposure_pct: float = field(default_factory=lambda: _f("SENTINEL_MAX_OPEN_EXPOSURE_PCT", "2.5"))
    max_daily_drawdown_pct: float = field(default_factory=lambda: _f("SENTINEL_MAX_DAILY_DD_PCT", "3.0"))

    # --- friction (Blueprint guardrail #4) ----------------------------------
    spread_pts: float = field(default_factory=lambda: _f("SENTINEL_SPREAD_PTS", "0.35"))
    slippage_pts: float = field(default_factory=lambda: _f("SENTINEL_SLIPPAGE_PTS", "0.15"))
    taker_fee_bps: float = field(default_factory=lambda: _f("SENTINEL_TAKER_FEE_BPS", "0.0"))

    # --- contract spec (Headway standard XAUUSD, verified from screenshots) --
    pip_value_per_lot: float = field(default_factory=lambda: _f("SENTINEL_PIP_VALUE", "100.0"))
    min_lot: float = field(default_factory=lambda: _f("SENTINEL_MIN_LOT", "0.01"))
    max_lot: float = field(default_factory=lambda: _f("SENTINEL_MAX_LOT", "5.0"))
    lot_step: float = field(default_factory=lambda: _f("SENTINEL_LOT_STEP", "0.01"))

    # --- execution mode (Blueprint guardrail #7: staged validation) ---------
    # One of: "backtest" | "paper". "live" is intentionally absent — it does not
    # exist until every prior stage passes and the owner explicitly adds it.
    mode: str = field(default_factory=lambda: os.getenv("SENTINEL_MODE", "paper"))

    # --- notifications -------------------------------------------------------
    telegram_bot_token: str = field(default_factory=lambda: os.getenv("TELEGRAM_BOT_TOKEN", ""))
    telegram_chat_id: str = field(default_factory=lambda: os.getenv("TELEGRAM_CHAT_ID", ""))


CONFIG = SentinelConfig()
