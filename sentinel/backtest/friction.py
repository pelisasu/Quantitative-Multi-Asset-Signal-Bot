"""Friction model for SENTINEL backtests (Blueprint guardrail #4).

Every simulated fill must pay: half-spread on entry AND exit, slippage on
aggressive fills, and taker fees when applicable. A stress multiplier (2x) is
MANDATORY for the stress stage and is exposed as a first-class parameter so it
cannot be forgotten.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Friction:
    spread_pts: float
    slippage_pts: float
    taker_fee_bps: float
    stress_mult: float = 1.0

    @property
    def half_spread(self) -> float:
        return 0.5 * self.spread_pts * self.stress_mult

    @property
    def slip(self) -> float:
        return self.slippage_pts * self.stress_mult

    def entry_price(self, direction: str, raw: float) -> float:
        """Adverse fill: pay spread + slippage entering."""
        if direction == "long":
            return raw + self.half_spread + self.slip
        return raw - self.half_spread - self.slip

    def exit_price(self, direction: str, raw: float) -> float:
        """Adverse fill exiting: long exits at bid side (minus spread), etc."""
        if direction == "long":
            return raw - self.half_spread - self.slip
        return raw + self.half_spread + self.slip

    def fee_r(self, entry: float, exit_px: float, sl_dist: float) -> float:
        """Taker fee expressed in R units (risk-normalized)."""
        if self.taker_fee_bps <= 0 or sl_dist <= 0:
            return 0.0
        fee_usd = (entry + exit_px) * (self.taker_fee_bps / 10000.0) / 2.0  # per side approx
        return fee_usd / sl_dist


def base_friction(cfg) -> Friction:
    from ..config import CONFIG  # local import to avoid cycles in tests
    return Friction(
        spread_pts=cfg.spread_pts,
        slippage_pts=cfg.slippage_pts,
        taker_fee_bps=cfg.taker_fee_bps,
    )


def stress_friction(cfg) -> Friction:
    """2x-cost stress variant (Blueprint: mandatory stress stage)."""
    return Friction(
        spread_pts=cfg.spread_pts,
        slippage_pts=cfg.slippage_pts,
        taker_fee_bps=cfg.taker_fee_bps,
        stress_mult=2.0,
    )
