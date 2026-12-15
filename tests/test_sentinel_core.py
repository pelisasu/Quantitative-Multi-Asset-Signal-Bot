"""SENTINEL v0.1.0 tests — hard risk engine, point-in-time data, Bull/Bear report."""

import os
import sys
import unittest
from datetime import date
from pathlib import Path

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sentinel.config import SentinelConfig  # noqa: E402
from sentinel.risk.engine import RiskEngine  # noqa: E402
from sentinel.analysis import data as sdata  # noqa: E402


def _cfg(**kw) -> SentinelConfig:
    base = dict(
        balance_usd=1000.0, risk_pct_per_trade=0.75,
        max_open_exposure_pct=2.5, max_daily_drawdown_pct=3.0,
        pip_value_per_lot=100.0, min_lot=0.01, max_lot=5.0, lot_step=0.01,
        spread_pts=0.35, slippage_pts=0.15, taker_fee_bps=0.0,
        mode="paper", telegram_bot_token="", telegram_chat_id="",
    )
    base.update(kw)
    return SentinelConfig(**base)


def _synth_df(n: int = 600, freq_min: int = 60, base: float = 2600.0) -> pd.DataFrame:
    idx = pd.date_range("2026-01-05", periods=n, freq=f"{freq_min}min", tz="UTC")
    px = base
    rows = []
    for i, ts in enumerate(idx):
        step = 0.6 if (i // 20) % 2 == 0 else -0.4  # alternating regimes
        o = px
        c = px + step
        rows.append((ts, o, max(o, c) + 0.3, min(o, c) - 0.3, c, 100.0))
        px = c
    return pd.DataFrame(rows, columns=["ts", "Open", "High", "Low", "Close", "Volume"]).set_index("ts")


class TestSentinelRiskEngine(unittest.TestCase):
    def test_sizing_exact_budget(self):
        cfg = _cfg()
        eng = RiskEngine(cfg)
        # SL distance 7.5 -> budget 7.50 -> raw lot 0.01 exactly
        d = eng.position_size(entry=100.0, sl=92.5)
        self.assertTrue(d.allowed)
        self.assertAlmostEqual(d.lot, 0.01)
        self.assertAlmostEqual(d.risk_usd, 7.50, places=6)

    def test_min_lot_overshoot_rejected(self):
        cfg = _cfg(balance_usd=1000.0)  # budget 7.50; SL 30 -> min-lot risk 30.0 > 11.25
        eng = RiskEngine(cfg)
        d = eng.position_size(entry=2600.0, sl=2570.0)
        self.assertFalse(d.allowed)
        self.assertIn("overshoot", d.reason)

    def test_sl_mandatory(self):
        eng = RiskEngine(_cfg())
        d = eng.validate_order("long", 2600.0, None, equity=1000.0, today=date(2026, 12, 15))
        self.assertFalse(d.allowed)
        self.assertIn("MANDATORY", d.reason)

    def test_sl_side_rules(self):
        eng = RiskEngine(_cfg())
        d1 = eng.validate_order("long", 2600.0, 2610.0, equity=1000.0, today=date(2026, 12, 15))
        d2 = eng.validate_order("short", 2600.0, 2590.0, equity=1000.0, today=date(2026, 12, 15))
        self.assertFalse(d1.allowed)
        self.assertFalse(d2.allowed)

    def test_kill_switch_latches_for_day(self):
        cfg = _cfg(max_daily_drawdown_pct=3.0)
        eng = RiskEngine(cfg)
        today = date(2026, 12, 15)
        eng.on_day_start(1000.0, today)
        self.assertFalse(eng.kill_switch_active(980.0, today))   # -2%
        self.assertTrue(eng.kill_switch_active(965.0, today))    # -3.5% -> latch
        # latch holds even if equity recovers
        self.assertTrue(eng.kill_switch_active(999.0, today))
        # new day resets
        eng.on_day_start(999.0, date(2026, 12, 16))
        self.assertFalse(eng.kill_switch_active(999.0, date(2026, 12, 16)))

    def test_exposure_cap_blocks_second_order(self):
        cfg = _cfg(max_open_exposure_pct=2.5)
        eng = RiskEngine(cfg)
        today = date(2026, 12, 15)
        eng.on_day_start(1000.0, today)
        # each order risks 1.0% of balance (10.0 USD)
        d1 = eng.validate_order("long", 100.0, 90.0, equity=1000.0, today=today)
        self.assertTrue(d1.allowed, d1.reason)
        eng.register_open("long", 100.0, 90.0, d1.lot, d1.risk_usd)
        d2 = eng.validate_order("short", 90.0, 100.0, equity=1000.0, today=today)
        self.assertTrue(d2.allowed, d2.reason)  # total 2.0%
        eng.register_open("short", 90.0, 100.0, d2.lot, d2.risk_usd)
        d3 = eng.validate_order("long", 100.0, 90.0, equity=1000.0, today=today)
        self.assertFalse(d3.allowed)
        self.assertIn("exposure", d3.reason)

    def test_entry_drift_guard(self):
        eng = RiskEngine(_cfg())
        d = eng.validate_order("long", 100.0, 95.0, equity=1000.0,
                               today=date(2026, 12, 15), price_now=103.0)  # drift 0.6x SL
        self.assertFalse(d.allowed)
        self.assertIn("drift", d.reason)


class TestSentinelDataPointInTime(unittest.TestCase):
    def test_as_of_drops_unclosed_bars(self):
        df = _synth_df(300, 60)
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            # loader convention (sentinel/analysis/data.py _FILE_ALIAS): "1h" -> xauusd_h1.parquet
            p = Path(td) / "xauusd_h1.parquet"
            df.rename(columns={c: c.lower() for c in df.columns}).reset_index().to_parquet(p)
            full = sdata.load_parquet("1h", data_dir=td)
            cut = full.df.index[250]  # this bar is OPEN at its own open timestamp
            sliced = sdata.load_parquet("1h", data_dir=td, as_of=cut)
            # as_of == open of bar 250 -> bar 250 closes later -> must be excluded
            self.assertEqual(len(sliced.df), 250)
            self.assertLessEqual(sliced.df.index[-1] + pd.Timedelta(hours=1), cut)

    def test_missing_file_raises_friendly_error(self):
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(FileNotFoundError):
                sdata.load_parquet("1h", data_dir=td)


class TestSentinelReportBullBear(unittest.TestCase):
    def test_report_always_has_both_cases_and_invalidation(self):
        from sentinel.analysis.report import build_report
        from sentinel.analysis.data import Dataset

        df = sdata and _synth_df(1200, 60)
        ds = Dataset(df=df, source="synthetic", interval="1h")
        rep = build_report(ds)
        self.assertTrue(rep.bull_case, "Bull case must never be empty (guardrail #3)")
        self.assertTrue(rep.bear_case, "Bear case must never be empty (guardrail #3)")
        self.assertIn(rep.regime, ("TREND_UP", "TREND_DOWN", "RANGE", "TRANSITION"))
        msg = rep.to_message()
        self.assertIn("BULL CASE", msg)
        self.assertIn("BEAR CASE", msg)
        self.assertIn("invalidation", msg)
        self.assertGreaterEqual(rep.adx, 0.0)
        self.assertGreater(rep.atr, 0.0)


class TestSentinelFriction(unittest.TestCase):
    def test_entry_exit_pay_half_spread_and_slip(self):
        from sentinel.backtest.friction import Friction

        f = Friction(spread_pts=0.4, slippage_pts=0.2, taker_fee_bps=0.0)
        self.assertAlmostEqual(f.entry_price("long", 100.0), 100.4)   # +0.2+0.2
        self.assertAlmostEqual(f.exit_price("long", 100.0), 99.6)
        self.assertAlmostEqual(f.entry_price("short", 100.0), 99.6)
        s = Friction(spread_pts=0.4, slippage_pts=0.2, taker_fee_bps=0.0, stress_mult=2.0)
        self.assertAlmostEqual(s.entry_price("long", 100.0), 100.8)

    def test_stress_is_double(self):
        from sentinel.backtest.friction import Friction

        f = Friction(spread_pts=0.4, slippage_pts=0.2, taker_fee_bps=0.0)
        s = Friction(spread_pts=0.4, slippage_pts=0.2, taker_fee_bps=0.0, stress_mult=2.0)
        self.assertAlmostEqual(s.half_spread, 2 * f.half_spread)
        self.assertAlmostEqual(s.slip, 2 * f.slip)


if __name__ == "__main__":
    unittest.main()
