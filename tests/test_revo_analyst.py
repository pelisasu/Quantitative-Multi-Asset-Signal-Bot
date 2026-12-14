"""Tes Revo Analyst — indikator kausal, struktur likuiditas, skor, dedup, format."""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import revo_analyst as ra


def _df_trend(n=260, base=2300.0, drift=0.5, noise=0.2, seed=7):
    rng = np.random.default_rng(seed)
    ts = pd.date_range("2026-01-01", periods=n, freq="1h", tz="UTC")
    close = base + drift * np.arange(n) + rng.normal(0, noise, n).cumsum()
    close = np.maximum(close, 1.0)
    op = np.roll(close, 1); op[0] = close[0]
    hi = np.maximum(op, close) + np.abs(rng.normal(0, noise * 2, n))
    lo = np.minimum(op, close) - np.abs(rng.normal(0, noise * 2, n))
    return pd.DataFrame({"timestamp": ts, "open": op, "high": hi, "low": lo, "close": close, "volume": 1.0})


# ---------------- 1. indikator kausal ----------------
def test_ema_causal_matches_pandas():
    x = np.linspace(1, 50, 100) + np.sin(np.arange(100))
    ours = ra.ema(x, 12)
    ref = pd.Series(x).ewm(span=12, adjust=False).mean().to_numpy()
    assert np.allclose(ours, ref)


def test_rsi_bounds_and_direction():
    up = ra.rsi(np.linspace(100, 200, 60))
    dn = ra.rsi(np.linspace(200, 100, 60))
    assert up[-1] > 70 and dn[-1] < 30


# ---------------- 2. struktur: swing, equal levels, sweep ----------------
def test_swing_points_finds_extremes():
    df = _df_trend(n=60, drift=0.0, noise=0.5, seed=1)
    sp = ra.swing_points(df, k=2)
    assert sp, "harus ada minimal satu swing"


def test_equal_levels_clusters():
    lvl = ra.equal_levels([100.0, 100.05, 100.10, 130.0], tol_frac=0.0015, min_count=2)
    assert len(lvl) == 1 and lvl[0][1] >= 2


def test_detect_sweep_high_then_close_back():
    df = _df_trend(n=30, drift=0.0, noise=0.0, seed=2)
    df.iloc[-1, df.columns.get_loc("high")] = 106.0
    df.iloc[-1, df.columns.get_loc("low")] = 100.0
    df.iloc[-1, df.columns.get_loc("close")] = 103.0
    sw = ra.detect_sweep(df, [(105.0, 2)], "H")
    assert sw == pytest.approx(105.0)
    # close DI ATAS level = breakout nyata, bukan sweep
    df.iloc[-1, df.columns.get_loc("close")] = 105.5
    assert ra.detect_sweep(df, [(105.0, 2)], "H") is None


# ---------------- 3. keputusan & R:R ----------------
def _inputs():
    d1 = _df_trend(n=260, base=2300, drift=0.4, seed=3)
    h4 = _df_trend(n=300, base=2300, drift=0.15, seed=4)
    h1 = _df_trend(n=300, base=2500, drift=0.10, seed=5)
    return d1, h4, h1


def test_analyze_direction_consistent_and_levels_sane():
    d1, h4, h1 = _inputs()
    now = datetime(2026, 3, 4, 13, 0, tzinfo=timezone.utc)  # overlap
    res = ra.analyze(d1, h4, h1, now)
    assert res["direction"] in ("BUY", "SELL", None)
    if res["action"] == "OP":
        assert res["rr"] >= ra.MIN_RR
        assert res["sl"] < res["entry"] < res["tp"]


def test_offpeak_session_penalized():
    d1, h4, h1 = _inputs()
    day = datetime(2026, 3, 4, 13, 0, tzinfo=timezone.utc)
    night = datetime(2026, 3, 4, 2, 0, tzinfo=timezone.utc)
    assert ra.analyze(d1, h4, h1, day)["score"] > ra.analyze(d1, h4, h1, night)["score"]


def test_rr_math():
    assert ra.rr_of(100, 98, 104) == pytest.approx(2.0)
    assert ra.rr_of(100, 100, 104) == 0.0  # SL = entry -> tidak valid


# ---------------- 4. anti-spam dedup ----------------
def test_should_send_none_only_briefs():
    now = datetime(2026, 3, 4, 7, 30, tzinfo=timezone.utc)
    res = {"action": "NONE", "direction": None}
    ok1, _ = ra.should_send(res, now, {})
    ok2, _ = ra.should_send(res, now, {"last_brief": now.strftime("%Y%m%d%H")})
    assert ok1 and not ok2
    ok3, _ = ra.should_send(res, datetime(2026, 3, 4, 9, 0, tzinfo=timezone.utc), {})
    assert not ok3  # di luar jam briefing -> diam total


def test_dedup_same_key_not_resent():
    now = datetime(2026, 3, 4, 13, 0, tzinfo=timezone.utc)
    res = {"action": "OP", "direction": "SELL"}
    ok1, key = ra.should_send(res, now, {})
    assert ok1 and key
    ok2, _ = ra.should_send(res, now, {"last_key": key})
    assert not ok2


# ---------------- 5. format pesan jujur ----------------
def test_message_contains_disclaimer_and_levels():
    res = {"action": "OP", "direction": "SELL", "entry": 3730.0, "sl": 3752.0, "tp": 3700.0,
           "rr": 1.36, "score": 70.0, "session": "London/NY overlap", "trigger": "SWEEP",
           "reasons": ["Bias D1 BEARISH"], "price": 3730.0, "bias": "BEARISH", "mom": "BEAR", "atr": 6.0}
    msg = ra.format_message(res, "binance_paxg", datetime(2026, 3, 4, 13, 0, tzinfo=timezone.utc))
    assert "OP PRIBADI" in msg and "BUKAN sinyal kalibrasi bot" in msg
    assert "SELL" in msg and "3752.00" in msg and "3700.00" in msg


def test_none_message_is_honest_diam():
    res = {"action": "NONE", "direction": None, "bias": "NETRAL", "mom": "FLAT",
           "score": 20.0, "session": "Asia/Off-Peak"}
    msg = ra.format_message(res, "x", datetime(2026, 3, 4, 12, 0, tzinfo=timezone.utc))
    assert "TIDAK ADA SETUP" in msg


# ---------------- 6. JURNAL OP PRIBADI (ra1.1.0) ----------------
def _mk_h1(rows):
    ts = pd.date_range("2026-03-04 13:00", periods=len(rows), freq="1h", tz="UTC")
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"]).assign(timestamp=ts)


def test_journal_tp_then_stats():
    e = {"opened_utc": "2026-03-04T13:00:00+00:00", "direction": "BUY", "entry": 100.0,
         "sl": 98.0, "tp": 104.0, "rr": 2.0, "status": "OPEN"}
    # bar naik tanpa menyentuh SL, lalu sentuh TP
    h1 = _mk_h1([(100, 101.5, 99.5, 101.0), (101, 104.2, 100.8, 104.0)])
    _, res = ra.evaluate_journal([e], h1, datetime(2026, 3, 4, 15, 0, tzinfo=timezone.utc))
    assert res[0]["status"] == "CLOSED_TP" and res[0]["outcome_r"] == 2.0
    st = ra.journal_stats(res)
    assert st["n"] == 1 and st["tp"] == 1 and st["sum_r"] == 2.0


def test_journal_sl_and_conservative_both_touch():
    e = {"opened_utc": "2026-03-04T13:00:00+00:00", "direction": "SELL", "entry": 100.0,
         "sl": 102.0, "tp": 96.0, "rr": 2.0, "status": "OPEN"}
    # satu bar menyentuh SL dan TP bersamaan -> WAJIB SL (konservatif)
    e["opened_utc"] = "2026-03-04T12:00:00+00:00"  # sinyal jam 12; bar 13:00 adalah bar SETELAH entry
    h1 = _mk_h1([(100, 102.5, 95.5, 97.0)])
    _, res = ra.evaluate_journal([e], h1, datetime(2026, 3, 4, 14, 0, tzinfo=timezone.utc))
    assert res[0]["status"] == "CLOSED_SL" and res[0]["outcome_r"] == -1.0


def test_journal_timeout_48h():
    e = {"opened_utc": "2026-03-01T13:00:00+00:00", "direction": "BUY", "entry": 100.0,
         "sl": 98.0, "tp": 104.0, "rr": 2.0, "status": "OPEN"}
    h1 = _mk_h1([(100, 101.0, 99.0, 101.5)])
    ts = pd.date_range("2026-03-03 13:00", periods=1, freq="1h", tz="UTC")
    h1["timestamp"] = ts
    _, res = ra.evaluate_journal([e], h1, datetime(2026, 3, 3, 14, 0, tzinfo=timezone.utc))
    assert res[0]["status"] == "CLOSED_TIMEOUT"
    assert res[0]["outcome_r"] == pytest.approx((101.5 - 100.0) / 2.0, abs=0.01)


def test_journal_roundtrip_and_stats_line():
    ra.JOURNAL_FILE.write_text("")
    rec = {"opened_utc": "2026-03-04T13:00:00+00:00", "direction": "SELL", "entry": 100.0,
           "sl": 102.0, "tp": 96.0, "rr": 2.0, "status": "OPEN"}
    ents = []
    ra.journal_append(ents, rec)
    back = ra.journal_load()
    assert len(back) == 1 and back[0]["direction"] == "SELL"
    line = ra.stats_line(ra.journal_stats(back))
    assert "Jurnal OP" in line and "terbuka 1" in line
    ra.JOURNAL_FILE.unlink(missing_ok=True)


def test_stats_line_empty_honest():
    assert "masih kosong" in ra.stats_line({"n": 0, "n_open": 0, "tp": 0, "sl": 0, "timeout": 0, "sum_r": 0, "avg_r": 0})
