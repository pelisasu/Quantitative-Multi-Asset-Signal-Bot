"""FASE 4 — Unit test integritas 3 strategi XAUUSD.

CATATAN JUJUR: data sintetis deterministik di file ini HANYA untuk menguji
LOGIKA (look-ahead, lot, sesi, intrabar) — TIDAK dipakai untuk klaim metrik
apa pun. Semua klaim performa berasal dari data asli Dukascopy via run_backtest.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from research.backtest_engine import CostModel, compute_metrics, monte_carlo_dd, run_backtest
from strategy import intraday_h1, scalping_m5, swing_h4
from strategy.common import lot_floor, min_capital_for, in_rollover, spread_at, swap_cost


def make_df(n=1200, seed=7, rule="5min", start="2024-01-03"):
    """Random walk deterministik (uji logika saja)."""
    rng = np.random.default_rng(seed)
    ts = pd.date_range(start, periods=n, freq=rule, tz="UTC")
    steps = rng.normal(0, 0.5, n)
    mid = 2300 + np.cumsum(steps)
    op = mid + rng.normal(0, 0.05, n)
    cl = mid + rng.normal(0, 0.05, n)
    hi = np.maximum(op, cl) + rng.uniform(0.1, 0.6, n)
    lo = np.minimum(op, cl) - rng.uniform(0.1, 0.6, n)
    return pd.DataFrame({"ts": ts, "open": op, "high": hi, "low": lo, "close": cl,
                         "volume": rng.uniform(1, 100, n)})


# ---------------- 1. ANTI LOOK-AHEAD (wajib) ----------------

@pytest.mark.parametrize("mod,rule", [(scalping_m5, "5min"), (intraday_h1, "15min"), (swing_h4, "4h")])
def test_no_look_ahead_truncation(mod, rule):
    df = make_df(n=900, rule=rule)
    N = 500
    sig_full = mod.generate_signals(df)
    sig_cut = mod.generate_signals(df.iloc[:N].reset_index(drop=True))
    a = sig_full.iloc[:N].reset_index(drop=True)
    b = sig_cut
    pd.testing.assert_frame_equal(a, b, check_exact=True)


# ---------------- 2. LOT & RISK CONSTRAINT ----------------

def test_lot_floor_not_rounded_up():
    assert lot_floor(10.0, 5.0) == 0.02      # $10 / (5 x 100) = 0.02
    assert lot_floor(10.0, 8.0) == 0.01      # 0.0125 → floor 0.01
    assert lot_floor(5.0, 10.0) == 0.00      # butuh 0.01 lot = risiko $10 > $5 → TOLAK
    assert lot_floor(10.0, 0.0) == 0.0       # SL tak valid → 0
    assert lot_floor(0.0, 5.0) == 0.0        # tanpa modal → 0


def test_min_capital_formula():
    # SL $25/oz dgn 0.01 lot = risiko $25 → butuh modal >= $2.500 utk 1%
    assert min_capital_for(25.0) == pytest.approx(2500.0)
    assert min_capital_for(8.0) == pytest.approx(800.0)


def test_commission_and_swap_math():
    from strategy.common import COMMISSION_PER_LOT_SIDE, CONTRACT_OZ
    # komisi $7/lot RT → $0.07 per 0.01 lot RT
    assert COMMISSION_PER_LOT_SIDE * 0.01 * 2 == pytest.approx(0.07)
    # swap long 2 malam (1 Rabu) dgn 0.01 lot: (-13 + 2x(-13x3)) x 0.01
    assert swap_cost(0.01, 1, 2, 1) == pytest.approx((-13 - 39) * 0.01)
    assert swap_cost(0.01, -1, 2, 1) == pytest.approx((1 + 3) * 0.01)


# ---------------- 3. ATURAN SESI ----------------

def test_scalping_blocked_outside_sessions():
    ts_in = pd.Timestamp("2024-01-10 08:00", tz="UTC")   # London open
    ts_out = pd.Timestamp("2024-01-10 11:00", tz="UTC")  # di luar sesi
    assert scalping_m5.in_liquid_session(ts_in)
    assert not scalping_m5.in_liquid_session(ts_out)


def test_rollover_window_and_spike():
    assert in_rollover(pd.Timestamp("2024-01-10 22:00", tz="UTC"))
    assert not in_rollover(pd.Timestamp("2024-01-10 20:00", tz="UTC"))
    assert spread_at(pd.Timestamp("2024-01-10 22:00", tz="UTC")) == pytest.approx(1.50)
    assert spread_at(pd.Timestamp("2024-01-10 10:00", tz="UTC")) == pytest.approx(0.30)


def test_intraday_force_close_time():
    assert not intraday_h1.before_force_close(pd.Timestamp("2024-01-10 21:30", tz="UTC"))
    assert intraday_h1.before_force_close(pd.Timestamp("2024-01-10 21:29", tz="UTC"))


# ---------------- 4. INTRABAR KONSERVATIF & ENGINE ----------------

def _tiny_df(start, periods, rule):
    rng = np.random.default_rng(3)
    ts = pd.date_range(start, periods=periods, freq=rule, tz="UTC")
    base = np.full(periods, 2300.0)
    return pd.DataFrame({"ts": ts, "open": base, "high": base + 0.1, "low": base - 0.1,
                         "close": base, "volume": 1.0})


def test_intrabar_sl_wins_over_tp():
    """1 candle menyentuh SL & TP → hasil WAJIB LOSS (SL kena dulu)."""
    df = _tiny_df("2024-01-10 09:00", 10, "5min")
    sig = pd.DataFrame({"long_entry": [False] * 10, "short_entry": [False] * 10,
                        "sl_dist": [0.0] * 10, "tp_dist": [0.0] * 10})
    sig.loc[0, "long_entry"] = True
    sig.loc[0, "sl_dist"] = 1.0   # entry 09:05 @ ~2300+; SL 1.0 di bawah
    sig.loc[0, "tp_dist"] = 3.0   # TP 3.0 di atas
    # candle 09:05 (index 1): open naik dikit, high >= TP & low <= SL → konservatif = SL
    df.loc[1, "open"] = 2300.5
    df.loc[1, "high"] = 2300.5 + 3.5
    df.loc[1, "low"] = 2300.5 - 1.5
    df.loc[1, "close"] = 2300.5
    res = run_backtest(df, sig, style="scalping", capital0=10_000.0,
                       risk_pct=0.01, max_dd_kill=0.99, daily_loss_limit=0.99)
    assert len(res.trades) == 1
    t = res.trades[0]
    assert t["reason"] == "SL"
    assert t["pnl"] < 0  # LOSS, bukan profit


def test_entry_blocked_in_rollover():
    """Sinyal di 21:50 → entry open 22:00 (rollover) → HARUS diblokir."""
    df = _tiny_df("2024-01-10 21:45", 6, "5min")
    sig = pd.DataFrame({"long_entry": [False] * 6, "short_entry": [False] * 6,
                        "sl_dist": [0.0] * 6, "tp_dist": [0.0] * 6})
    sig.loc[0, "long_entry"] = True   # sinyal close 21:45 → entry open 21:50 (belum rollover) — jadikan false
    sig.loc[0, "long_entry"] = False
    sig.loc[1, "long_entry"] = True   # sinyal close 21:50 → entry open 22:00 = rollover → blokir
    sig.loc[1, "sl_dist"] = 1.0
    res = run_backtest(df, sig, style="scalping", capital0=10_000.0,
                       max_dd_kill=0.99, daily_loss_limit=0.99)
    assert len(res.trades) == 0  # tidak ada entry sama sekali


def test_intraday_force_flat_before_2130():
    """Posisi terbuka paksa ditutup sebelum/saat 21:30 UTC."""
    df = _tiny_df("2024-01-10 18:00", 16, "15min")
    sig = pd.DataFrame({"long_entry": [False] * 16, "short_entry": [False] * 16,
                        "sl_dist": [0.0] * 16, "tp_dist": [0.0] * 16})
    sig.loc[0, "long_entry"] = True  # entry open 18:15
    sig.loc[0, "sl_dist"] = 5.0      # SL lebar agar tidak kena
    # harga naik perlahan; tidak menyentuh SL/TP
    for i in range(1, 16):
        df.loc[i, "open"] = 2300.0 + 0.2 * i
        df.loc[i, "high"] = 2300.0 + 0.2 * i + 0.1
        df.loc[i, "low"] = 2300.0 + 0.2 * i - 0.1
        df.loc[i, "close"] = 2300.0 + 0.2 * i
    res = run_backtest(df, sig, style="intraday", capital0=10_000.0,
                       max_dd_kill=0.99, daily_loss_limit=0.99)
    assert len(res.trades) == 1
    t = res.trades[0]
    assert t["reason"] == "EOD"
    assert (t["exit_ts"].hour * 60 + t["exit_ts"].minute) <= 21 * 60 + 30


def test_min_lot_rejection_counted():
    """Modal $1.000, SL $25 → 0.01 lot = risiko $25 > $10 → TOLAK & dicatat."""
    df = _tiny_df("2024-01-10 08:00", 8, "5min")
    sig = pd.DataFrame({"long_entry": [False] * 8, "short_entry": [False] * 8,
                        "sl_dist": [0.0] * 8, "tp_dist": [0.0] * 8})
    sig.loc[0, "long_entry"] = True
    sig.loc[0, "sl_dist"] = 25.0
    res = run_backtest(df, sig, style="scalping", capital0=1000.0,
                       max_dd_kill=0.99, daily_loss_limit=0.99)
    assert len(res.trades) == 0
    assert res.rejected == 1


def test_daily_kill_switch_halts():
    """Rugi melewati batas harian → bot berhenti entry."""
    df = _tiny_df("2024-01-10 08:00", 30, "5min")
    sig = pd.DataFrame({"long_entry": [False] * 30, "short_entry": [False] * 30,
                        "sl_dist": [0.0] * 30, "tp_dist": [0.0] * 30})
    for k in range(0, 25, 2):
        sig.loc[k, "long_entry"] = True
        sig.loc[k, "sl_dist"] = 0.5
    # bar entry selalu gap turun jauh → SL kena langsung (loss beruntun)
    for i in range(1, 30):
        df.loc[i, "open"] = 2300.0 - 1.0
        df.loc[i, "high"] = 2300.0 - 0.8
        df.loc[i, "low"] = 2300.0 - 2.0
        df.loc[i, "close"] = 2300.0 - 0.9
    res = run_backtest(df, sig, style="scalping", capital0=1000.0,
                       daily_loss_limit=0.03, max_dd_kill=0.99)
    assert res.kill_reason in ("DAILY_LOSS", "MAX_DD")
    # setelah kill: tidak ada trade lagi
    assert len(res.trades) < 13


def test_monte_carlo_deterministic():
    pnl = [50, -30, 70, -10, 20, -40, 60, 10, -5, 25]
    mc = monte_carlo_dd(pnl, iters=200, seed=1)
    assert 0 <= mc["p95"] <= 100 and 0 <= mc["p99"] <= 100
    assert mc["p99"] >= mc["p95"] - 1e-9


def test_metrics_shape():
    df = _tiny_df("2024-01-10 08:00", 20, "5min")
    sig = pd.DataFrame({"long_entry": [False] * 20, "short_entry": [False] * 20,
                        "sl_dist": [0.0] * 20, "tp_dist": [0.0] * 20})
    sig.loc[0, "long_entry"] = True
    sig.loc[0, "sl_dist"] = 1.0
    sig.loc[0, "tp_dist"] = 2.0
    for i in range(1, 20):
        df.loc[i, "open"] = 2300 + 0.05 * i
        df.loc[i, "high"] = 2300 + 0.05 * i + 0.05
        df.loc[i, "low"] = 2300 + 0.05 * i - 0.05
        df.loc[i, "close"] = 2300 + 0.05 * i
    res = run_backtest(df, sig, style="scalping", capital0=1000.0)
    m = compute_metrics(res, bars=20, rule_hours=5 / 60)
    assert m["trades"] >= 1
    assert "profit_factor" in m and "max_dd_pct" in m


# ---------------- 6. PELACAKAN BIAYA & LABEL SAMPEL (audit v4) ----------------

def test_cost_usd_tracked_and_positive():
    """Setiap trade wajib membawa cost_usd >= komisi RT (spread/slippage di atasnya)."""
    from strategy.common import COMMISSION_PER_LOT_SIDE, CONTRACT_OZ
    df = _tiny_df("2024-01-10 08:00", 20, "5min")
    sig = pd.DataFrame({"long_entry": [False] * 20, "short_entry": [False] * 20,
                        "sl_dist": [0.0] * 20, "tp_dist": [0.0] * 20})
    sig.loc[0, "long_entry"] = True
    sig.loc[0, "sl_dist"] = 1.0
    sig.loc[0, "tp_dist"] = 3.0
    for i in range(1, 20):
        df.loc[i, "open"] = 2300 + 0.05 * i
        df.loc[i, "high"] = 2300 + 0.05 * i + 0.05
        df.loc[i, "low"] = 2300 + 0.05 * i - 0.05
        df.loc[i, "close"] = 2300 + 0.05 * i
    res = run_backtest(df, sig, style="scalping", capital0=1000.0)
    assert res.trades, "minimal 1 trade"
    for t in res.trades:
        assert t["cost_usd"] >= COMMISSION_PER_LOT_SIDE * t["lots"] * 2 - 1e-9
        # komisi RT dihitung konsisten dgn lots
        assert abs(t["cost_usd"]) < t["lots"] * CONTRACT_OZ * 2  # sanity skala
    m = compute_metrics(res, bars=20, rule_hours=5 / 60)
    assert abs(m["total_cost_usd"] - sum(t["cost_usd"] for t in res.trades)) < 0.01


def test_sample_status_honest_label():
    """Mandat kejujuran: n<40 = PRELIMINER, tidak ada klaim terverifikasi."""
    df = _tiny_df("2024-01-10 08:00", 20, "5min")
    sig = pd.DataFrame({"long_entry": [False] * 20, "short_entry": [False] * 20,
                        "sl_dist": [0.0] * 20, "tp_dist": [0.0] * 20})
    sig.loc[0, "long_entry"] = True
    sig.loc[0, "sl_dist"] = 1.0
    sig.loc[0, "tp_dist"] = 3.0
    res = run_backtest(df, sig, style="scalping", capital0=1000.0)
    m = compute_metrics(res, bars=20, rule_hours=5 / 60)
    assert m["sample_status"].startswith("PRELIMINER")
