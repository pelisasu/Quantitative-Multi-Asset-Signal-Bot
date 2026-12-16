"""FASE 5 — Risk Guard XAUUSD: sizing, filter sesi/spread, kill-switch.

Semua keputusan risiko PAPER/DEMO. Modal default $1.000, risiko 1%/trade.
"""
from __future__ import annotations

import math

from strategy.common import MIN_LOT, lot_floor

STYLES = ("scalping", "intraday", "swing")

SCALPING_SESSIONS = [((7, 0), (10, 30)), ((12, 30), (16, 30))]
INTRADAY_SESSION = ((7, 0), (19, 0))
INTRADAY_FORCE_CLOSE = 21 * 60 + 30
ROLLOVER_WINDOW = (21 * 60 + 55, 23 * 60 + 5)


def _minutes(ts) -> int:
    return ts.hour * 60 + ts.minute


class RiskGuard:
    def __init__(
        self,
        capital0: float = 1000.0,
        risk_pct: float = 0.01,
        style: str = "intraday",
        max_spread_usd: float = 0.50,
        daily_loss_limit: float = 0.03,
        max_dd: float = 0.15,
    ):
        assert style in STYLES, f"style tidak dikenal: {style}"
        self.capital0 = float(capital0)
        self.risk_pct = float(risk_pct)
        self.style = style
        self.max_spread_usd = float(max_spread_usd)
        self.daily_loss_limit = float(daily_loss_limit)
        self.max_dd = float(max_dd)
        self.peak = self.capital0
        self.day_start = self.capital0
        self.last_day = None
        self.halted = False
        self.halt_reason = ""

    # ---------- sizing ----------
    def position_size(self, equity: float, sl_dist: float):
        """→ (lots, alasan). FLOOR ke 0.01; risiko > anggaran → (0.0, 'MIN_LOT_RISK')."""
        if sl_dist is None or not (sl_dist > 0) or not math.isfinite(sl_dist):
            return 0.0, "INVALID_SL"
        lots = lot_floor(equity * self.risk_pct, sl_dist)
        if lots < MIN_LOT:
            return 0.0, "MIN_LOT_RISK"
        return lots, "OK"

    # ---------- gate entry ----------
    def allow_entry(self, ts, spread_now: float, equity: float | None = None):
        """→ (bool, alasan). Memeriksa kill-switch, sesi per gaya, rollover, spread."""
        if self.halted:
            return False, f"HALTED_{self.halt_reason}"
        if equity is not None:
            if not math.isfinite(equity) or equity <= 0:
                self.halted, self.halt_reason = True, "INVALID_EQUITY"
                return False, "KILL_INVALID_EQUITY"
            if equity <= self.peak * (1 - self.max_dd):
                self.halted, self.halt_reason = True, "MAX_DD"
                return False, "KILL_MAX_DD"
            if ts.date() != self.last_day:
                self.last_day = ts.date()
                self.day_start = equity
            if equity <= self.day_start * (1 - self.daily_loss_limit):
                self.halted, self.halt_reason = True, "DAILY_LOSS"
                return False, "KILL_DAILY"
        m = _minutes(ts)
        if (ROLLOVER_WINDOW[0] <= m <= ROLLOVER_WINDOW[1]) and self.style != "swing":
            return False, "ROLLOVER_SPIKE"
        if spread_now > self.max_spread_usd and self.style != "swing":
            return False, "SPREAD_WIDE"
        if ts.weekday() >= 5:
            return False, "WEEKEND"
        if self.style == "scalping":
            ok = any((a * 60 + b) <= m < (c * 60 + d) for (a, b), (c, d) in SCALPING_SESSIONS)
            return (ok, "" if ok else "OUT_OF_SESSION")
        if self.style == "intraday":
            (a_h, a_m), (b_h, b_m) = INTRADAY_SESSION
            ok = (a_h * 60 + a_m) <= m < (b_h * 60 + b_m)
            return (ok, "" if ok else "OUT_OF_SESSION")
        return True, ""  # swing: 24/5

    # ---------- posisi terbuka ----------
    def force_close_due(self, ts) -> bool:
        """Intraday WAJIB flat sebelum 21:30 UTC."""
        return self.style == "intraday" and _minutes(ts) >= INTRADAY_FORCE_CLOSE

    def register_equity(self, ts, equity: float):
        """Update peak & kill-switch (dipanggil tiap candle closed)."""
        self.peak = max(self.peak, equity)
        hit_total = equity <= self.peak * (1 - self.max_dd)
        if ts.date() != self.last_day:
            self.last_day = ts.date()
            self.day_start = equity
        hit_daily = equity <= self.day_start * (1 - self.daily_loss_limit)
        # prioritas alasan: MAX_DD (lebih berat) menang atas DAILY_LOSS
        if hit_total:
            self.halted, self.halt_reason = True, "MAX_DD"
        elif hit_daily:
            self.halted, self.halt_reason = True, "DAILY_LOSS"
        return self.halted
