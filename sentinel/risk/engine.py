"""SENTINEL hard risk engine.

Blueprint guardrail #5: the risk engine is the FIRST executable component and
every (future) order path MUST pass through it. Nothing in SENTINEL may place,
simulate, or notify about a trade that this engine has not validated.

Enforced rules:
- position sizing from risk_pct and REQUIRED stop distance
- lot rounding to broker step with min/max lot, overshoot rejection (house rule:
  a min-lot fill that risks more than 1.5x the budget is REJECTED, honestly)
- max open exposure cap (sum of open risk as % of balance)
- daily drawdown kill-switch: once triggered, it LATCHES for the trading day
- hard stop-loss mandatory: orders without an SL are rejected outright
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
import math
from typing import List, Optional

from ..config import SentinelConfig


@dataclass
class OpenPosition:
    direction: str          # "long" | "short"
    entry: float
    sl: float
    lot: float
    risk_usd: float


@dataclass
class RiskDecision:
    allowed: bool
    reason: str
    lot: float = 0.0
    risk_usd: float = 0.0
    details: dict = field(default_factory=dict)


class RiskEngine:
    def __init__(self, cfg: SentinelConfig):
        self.cfg = cfg
        self._kill_day: Optional[date] = None
        self._day_start_equity: Optional[float] = None
        self.open_positions: List[OpenPosition] = []

    # -- lifecycle ----------------------------------------------------------
    def on_day_start(self, equity: float, today: date) -> None:
        self._day_start_equity = equity
        if self._kill_day != today:
            self._kill_day = None

    # -- core checks ---------------------------------------------------------
    def kill_switch_active(self, equity: float, today: date) -> bool:
        """Daily max-drawdown kill-switch (latching for the whole day)."""
        if self._kill_day == today:
            return True
        if self._day_start_equity is None:
            self._day_start_equity = equity
        dd_pct = 100.0 * (self._day_start_equity - equity) / max(self._day_start_equity, 1e-9)
        if dd_pct >= self.cfg.max_daily_drawdown_pct:
            self._kill_day = today
            return True
        return False

    def current_exposure_pct(self) -> float:
        if not self.open_positions:
            return 0.0
        total_risk = sum(p.risk_usd for p in self.open_positions)
        return 100.0 * total_risk / max(self.cfg.balance_usd, 1e-9)

    def position_size(self, entry: float, sl: float) -> RiskDecision:
        """Compute lot for a given entry/stop. Honest overshoot rejection."""
        sl_dist = abs(entry - sl)
        if sl_dist <= 0:
            return RiskDecision(False, "rejected: stop-loss distance must be > 0")
        budget_usd = self.cfg.balance_usd * (self.cfg.risk_pct_per_trade / 100.0)
        raw_lot = budget_usd / (sl_dist * self.cfg.pip_value_per_lot)
        step = self.cfg.lot_step
        lot = max(self.cfg.min_lot, round(raw_lot / step) * step)
        lot = min(lot, self.cfg.max_lot)
        risk_usd = lot * sl_dist * self.cfg.pip_value_per_lot
        # House rule (inherited discipline): a min-lot fill must not overshoot
        # the budget by more than 1.5x — reject honestly instead of lying.
        if lot == self.cfg.min_lot and raw_lot < self.cfg.min_lot:
            if risk_usd > 1.5 * budget_usd:
                return RiskDecision(
                    False,
                    "rejected: min-lot overshoot > 1.5x budget (SL too wide for balance)",
                    details={"budget_usd": budget_usd, "risk_at_min_lot": risk_usd},
                )
        return RiskDecision(
            True, "ok", lot=lot, risk_usd=risk_usd,
            details={"budget_usd": budget_usd, "raw_lot": raw_lot, "sl_dist": sl_dist},
        )

    def validate_order(
        self,
        direction: str,
        entry: float,
        sl: float,
        equity: float,
        today: date,
        price_now: Optional[float] = None,
    ) -> RiskDecision:
        """Full pre-order validation. This is the ONLY sanctioned entry point."""
        if direction not in ("long", "short"):
            return RiskDecision(False, "rejected: direction must be 'long' or 'short'")
        if sl is None:
            return RiskDecision(False, "rejected: hard stop-loss is MANDATORY (guardrail #5)")
        if not all(isinstance(v, (int, float)) and math.isfinite(v) and v > 0 for v in (entry, sl, equity)):
            return RiskDecision(False, "rejected: entry, stop and equity must be finite positive numbers")
        if price_now is not None and (not math.isfinite(price_now) or price_now <= 0):
            return RiskDecision(False, "rejected: current price must be finite and positive")
        if direction == "long" and sl >= entry:
            return RiskDecision(False, "rejected: long SL must be below entry")
        if direction == "short" and sl <= entry:
            return RiskDecision(False, "rejected: short SL must be above entry")
        if self.kill_switch_active(equity, today):
            return RiskDecision(False, "rejected: daily drawdown kill-switch ACTIVE (latched)")
        if price_now is not None:
            drift = abs(price_now - entry) / max(abs(entry - sl), 1e-9)
            if drift > 0.30:
                return RiskDecision(False, f"rejected: entry drift {drift:.2f}x SL distance > 0.30")
        sizing = self.position_size(entry, sl)
        if not sizing.allowed:
            return sizing
        new_exposure = self.current_exposure_pct() + 100.0 * sizing.risk_usd / max(self.cfg.balance_usd, 1e-9)
        if new_exposure > self.cfg.max_open_exposure_pct:
            return RiskDecision(
                False,
                f"rejected: exposure {new_exposure:.2f}% > cap {self.cfg.max_open_exposure_pct}%",
                details={"sizing": sizing.details},
            )
        return sizing

    def register_open(self, direction: str, entry: float, sl: float, lot: float, risk_usd: float) -> None:
        self.open_positions.append(OpenPosition(direction, entry, sl, lot, risk_usd))

    def register_close(self, index: int) -> None:
        self.open_positions.pop(index)
