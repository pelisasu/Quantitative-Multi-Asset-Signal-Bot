"""SENTINEL Phase 3/4 tests: deterministic strategy + causal backtest engine.

Invariants enforced (Blueprint):
- strategy is deterministic and CAUSAL (signals computed on a truncated frame
  are identical to the prefix of signals on the full frame);
- every signal carries a valid hard SL (long: sl < ref; short: sl > ref);
- backtest routes every order through RiskEngine (kill-switch latches,
  overshoot rejects are skipped, not silently filled);
- stress friction (2x) is a first-class run variant.
"""

import os
import sys
import unittest

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sentinel.backtest.engine import run_backtest  # noqa: E402
from sentinel.backtest.friction import Friction, stress_friction  # noqa: E402
from sentinel.config import SentinelConfig  # noqa: E402
from sentinel.strategy.engine import StrategyParams, generate_signals  # noqa: E402


def _trend_df(n: int = 800, base: float = 2600.0, freq_min: int = 60) -> pd.DataFrame:
    """Rising trend with pullback phases -> generates both long setups."""
    idx = pd.date_range("2026-01-05", periods=n, freq=f"{freq_min}min", tz="UTC")
    rows, px = [], base
    for i, ts in enumerate(idx):
        drift = 0.8 if (i // 60) % 3 != 2 else -0.5   # 2 up phases, 1 pullback phase
        o = px
        c = px + drift
        rows.append((ts, o, max(o, c) + 0.5, min(o, c) - 0.5, c, 100.0))
        px = c
    return pd.DataFrame(rows, columns=["ts", "Open", "High", "Low", "Close", "Volume"]).set_index("ts")


def _cfg(**kw) -> SentinelConfig:
    base = dict(
        balance_usd=1000.0, risk_pct_per_trade=0.75,
        max_open_exposure_pct=2.5, max_daily_drawdown_pct=3.0,
        pip_value_per_lot=100.0, min_lot=0.01, max_lot=5.0, lot_step=0.01,
        spread_pts=0.35, slippage_pts=0.15, taker_fee_bps=0.0,
        mode="backtest", telegram_bot_token="", telegram_chat_id="",
    )
    base.update(kw)
    return SentinelConfig(**base)


class TestStrategyDeterministicCausal(unittest.TestCase):
    def test_signals_deterministic(self):
        df = _trend_df()
        s1 = generate_signals(df)
        s2 = generate_signals(df)
        self.assertEqual(s1, s2)

    def test_signals_causal_truncation_invariant(self):
        """Signals from the truncated frame == prefix of full-frame signals."""
        df = _trend_df()
        full = generate_signals(df)
        cut = 600
        trunc = generate_signals(df.iloc[:cut])
        self.assertEqual(trunc, [s for s in full if s.bar_ts < df.index[cut]])

    def test_every_signal_has_valid_sl_side(self):
        df = _trend_df()
        sigs = generate_signals(df)
        self.assertGreater(len(sigs), 0, "trend/pullback synthetic data harus menghasilkan sinyal")
        for s in sigs:
            self.assertIn(s.direction, ("long", "short"))
            if s.direction == "long":
                self.assertLess(s.sl, s.entry_ref)
            else:
                self.assertGreater(s.sl, s.entry_ref)


class TestBacktestEngine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.df = _trend_df()
        cls.params = StrategyParams()
        cls.sigs = generate_signals(cls.df, cls.params)
        cls.cfg = _cfg()
        cls.fr = Friction(spread_pts=0.35, slippage_pts=0.15, taker_fee_bps=0.0)

    def test_trades_exist_and_riskengine_sizing_used(self):
        r = run_backtest(self.df, self.cfg, self.fr, signals=self.sigs, params=self.params)
        self.assertGreater(r.n_trades, 0)
        # every trade R is bounded: TP=+2R or SL=-1R or timeout exit
        self.assertTrue(all(-1.5 <= t <= 2.5 for t in r.trades_r))

    def test_overshoot_rejected_not_silently_filled(self):
        # SL distance ~ several dollars; tiny balance -> overshoot rejects
        cfg = _cfg(balance_usd=50.0)  # budget 0.375, cap 0.5625 -> all rejected
        r = run_backtest(self.df, cfg, self.fr, signals=self.sigs, params=self.params)
        self.assertEqual(r.n_trades, 0)
        self.assertGreater(r.rejected_risk, 0)

    def test_stress_friction_worse_or_equal(self):
        base = run_backtest(self.df, self.cfg, self.fr, signals=self.sigs, params=self.params)
        st = run_backtest(self.df, self.cfg, stress_friction(self.cfg), signals=self.sigs, params=self.params)
        self.assertEqual(st.n_trades, base.n_trades)  # same entries, higher costs
        self.assertLessEqual(st.total_r, base.total_r + 1e-9)


if __name__ == "__main__":
    unittest.main()
