"""FASE 5b — Uji keamanan modul eksekusi (risk_guard, adapter, runner)."""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from execution.broker_adapter import DryRunSimulator, _demo_only_guard  # noqa: E402
from execution.risk_guard import RiskGuard  # noqa: E402


def test_position_size_respects_1pct_and_floor():
    rg = RiskGuard(capital0=1000.0, risk_pct=0.01, style="intraday")
    lots, why = rg.position_size(1000.0, 5.0)   # anggaran $10, SL $5 → 0.02
    assert lots == 0.02 and why == "OK"
    lots, why = rg.position_size(1000.0, 12.0)  # 0.01 lot = $12 > $10 → tolak
    assert lots == 0.0 and why == "MIN_LOT_RISK"
    lots, why = rg.position_size(1000.0, 0.0)   # SL tak valid
    assert lots == 0.0 and why == "INVALID_SL"  # tidak ada division-by-zero crash


def test_session_filters_per_style():
    t_london = pd.Timestamp("2024-01-10 08:00", tz="UTC")
    t_dead = pd.Timestamp("2024-01-10 20:00", tz="UTC")
    rg_s = RiskGuard(style="scalping")
    ok, _ = rg_s.allow_entry(t_london, 0.30)
    assert ok
    ok, why = rg_s.allow_entry(t_dead, 0.30)
    assert not ok and why == "OUT_OF_SESSION"
    rg_i = RiskGuard(style="intraday")
    ok, why = rg_i.allow_entry(t_dead, 0.30)
    assert not ok  # window entry intraday = 07:00-19:00 UTC → 20:00 ditolak


def test_rollover_and_spread_rejection():
    t_roll = pd.Timestamp("2024-01-10 22:00", tz="UTC")
    rg = RiskGuard(style="scalping")
    ok, why = rg.allow_entry(t_roll, 0.30)
    assert not ok and why == "ROLLOVER_SPIKE"
    ok, why = rg.allow_entry(pd.Timestamp("2024-01-10 08:00", tz="UTC"), 0.90)
    assert not ok and why == "SPREAD_WIDE"


def test_daily_and_total_dd_kill_switch():
    rg = RiskGuard(capital0=1000.0, style="swing")
    assert not rg.register_equity(pd.Timestamp("2024-01-10 08:00", tz="UTC"), 980.0)
    assert rg.register_equity(pd.Timestamp("2024-01-10 09:00", tz="UTC"), 845.0)  # DD 15.5% dari peak 1000
    assert rg.halted and rg.halt_reason == "MAX_DD"
    ok, why = rg.allow_entry(pd.Timestamp("2024-01-10 09:01", tz="UTC"), 0.30)
    assert not ok and why.startswith("HALTED_")
    # daily: -3% dari awal hari
    rg2 = RiskGuard(capital0=1000.0, style="swing")
    rg2.register_equity(pd.Timestamp("2024-01-10 00:30", tz="UTC"), 1000.0)
    assert rg2.register_equity(pd.Timestamp("2024-01-10 05:00", tz="UTC"), 969.0)
    assert rg2.halt_reason == "DAILY_LOSS"


def test_intraday_force_close_flag():
    rg = RiskGuard(style="intraday")
    assert rg.force_close_due(pd.Timestamp("2024-01-10 21:30", tz="UTC"))
    assert rg.force_close_due(pd.Timestamp("2024-01-10 23:59", tz="UTC"))
    assert not rg.force_close_due(pd.Timestamp("2024-01-10 20:00", tz="UTC"))
    rg_s = RiskGuard(style="swing")
    assert not rg_s.force_close_due(pd.Timestamp("2024-01-10 23:00", tz="UTC"))


def test_dry_run_idempotency():
    b = DryRunSimulator()
    o1 = b.submit_order(pd.Timestamp("2024-01-10 08:00", tz="UTC"), 1, 0.02, 2300.0, 2295.0, 2310.0)
    o2 = b.submit_order(pd.Timestamp("2024-01-10 08:05", tz="UTC"), 1, 0.02, 2301.0, 2296.0, 2311.0)
    assert o1 and o2 is None  # tidak double-entry
    r = b.close_position(pd.Timestamp("2024-01-10 09:00", tz="UTC"), 2310.0, "TP")
    assert r["reason"] == "TP"
    assert b.position is None
    r2 = b.close_position(pd.Timestamp("2024-01-10 09:05", tz="UTC"), 2311.0, "X")
    assert r2 is None


def test_demo_only_guard_refuses_live(monkeypatch):
    monkeypatch.setenv("USE_DEMO_ONLY", "false")
    with pytest.raises(RuntimeError, match="WAJIB paper/demo"):
        _demo_only_guard()
    monkeypatch.setenv("USE_DEMO_ONLY", "true")
    _demo_only_guard()


def test_mt5_adapter_refused_without_creds(monkeypatch):
    for k in ("MT5_LOGIN", "MT5_PASSWORD", "MT5_SERVER"):
        monkeypatch.delenv(k, raising=False)
    from execution.broker_adapter import MT5DemoAdapter
    with pytest.raises(RuntimeError, match="belum diisi"):
        MT5DemoAdapter()


def test_oanda_adapter_refuses_live_env(monkeypatch):
    from execution.broker_adapter import OandaPracticeAdapter
    monkeypatch.setenv("OANDA_ENV", "live")
    with pytest.raises(RuntimeError, match="practice"):
        OandaPracticeAdapter()
