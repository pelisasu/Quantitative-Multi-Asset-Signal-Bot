"""R-17: Filter Parity Audit — unit tests.

Kontrak: gerbang di filter_parity_lib adalah MIRROR 1:1 aturan veto live di
evaluate_signal (bot.py v4.9.12) dan WAJIB point-in-time (tanpa look-ahead).
"""

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "xau-paper" / "research"))

import bot  # noqa: E402
import filter_parity_lib as fpl  # noqa: E402


# ---------------- DFII10: parsing + point-in-time delta ----------------
DFII_CSV = "DATE,DFII10\n2026-11-01,1.00\n2026-11-02,1.05\n2026-11-03,1.10\n2026-11-04,1.20\n2026-11-05,1.30\n2026-11-06,1.40\n2026-11-07,1.50\n2026-11-08,1.60\n2026-11-09,1.70\n2026-11-10,1.80\n"


def test_dfii10_series_parse_mirrors_live_parser():
    s = fpl.dfii10_build_series(DFII_CSV)
    assert len(s) == 10
    assert s[0] == ("2026-11-01", 1.00)
    # baris rusak dilewati seperti parser produksi
    s2 = fpl.dfii10_build_series(DFII_CSV + "2026-11-11,x\n")
    assert len(s2) == 10


def test_dfii10_delta_point_in_time_lag_one_day():
    s = fpl.dfii10_build_series(DFII_CSV)
    ts = datetime(2026, 11, 9, 12, 0, tzinfo=timezone.utc)
    # cutoff = ts - 1 hari = 2026-11-08 -> vals=[1.00..1.60] (8 obs);
    # last=1.60, base=vals[8-1-6]=vals[1]=1.05 -> delta 0.55 (mirror _fred_last)
    d = fpl.dfii10_delta_at(s, ts, lag_days=1, lookback=6)
    assert d == 0.55
    # observasi 2026-11-09 & 11-10 TIDAK BOLEH ikut (look-ahead)
    assert d != 1.8 - 1.1
    # tanpa cukup observasi -> None (fail-open seperti gerbang live)
    ts_lama = datetime(2026, 11, 3, 12, 0, tzinfo=timezone.utc)
    assert fpl.dfii10_delta_at(s, ts_lama) is None


def test_dfii10_veto_mirrors_live_thresholds():
    # produksi: macro_req = max(th+8, 74); BUY veto jika delta >= +0.15 & score < req
    assert fpl.dfii10_veto("BUY", 70, 66, 0.20) is True   # req=74, 70<74 -> veto
    assert fpl.dfii10_veto("BUY", 75, 66, 0.20) is False  # score >= req -> lolos
    assert fpl.dfii10_veto("SELL", 70, 66, -0.20) is True
    assert fpl.dfii10_veto("BUY", 70, 66, 0.10) is False  # delta di bawah ambang
    assert fpl.dfii10_veto("BUY", 70, 66, None) is False  # data tak tersedia -> fail-open
    assert fpl.dfii10_veto("SELL", 70, 66, 0.20) is False  # SELL tidak diveto delta positif


# ---------------- DXY: impulse + veto mirror produksi ----------------
def _dxy_df(closes):
    idx = pd.date_range("2026-12-01 00:00", periods=len(closes), freq="1h", tz="UTC")
    df = pd.DataFrame({
        "Open": closes, "High": [c + 0.5 for c in closes],
        "Low": [c - 0.5 for c in closes], "Close": closes, "Volume": [0.0] * len(closes),
    }, index=idx)
    return bot.compute_indicators(df)


def test_dxy_impulse_row_matches_live_formula():
    closes = np.linspace(100.0, 110.0, 60).tolist()  # tren naik mulus -> BULL
    row = _dxy_df(closes).iloc[-1]
    imp = fpl.dxy_impulse_row(row)
    assert imp is not None and imp["trend"] == "BULL"
    assert imp["z"] == pytest.approx((closes[-1] - float(row["ema20"])) / float(row["atr14"]), abs=0.01)


def test_dxy_veto_mirrors_live_thresholds():
    imp_bull = {"trend": "BULL", "z": 0.90, "rsi": 60.0}
    imp_bear = {"trend": "BEAR", "z": -0.90, "rsi": 40.0}
    imp_mild = {"trend": "BULL", "z": 0.50, "rsi": 55.0}
    # produksi: (BUY & surge) atau (SELL & crash); veto jika BREAKOUT atau score < max(th+10, 78)
    assert fpl.dxy_veto("BUY", 70, 66, "trend", imp_bull) is True
    assert fpl.dxy_veto("BUY", 80, 66, "trend", imp_bull) is False  # score >= 78
    assert fpl.dxy_veto("BUY", 95, 66, "BREAKOUT", imp_bull) is True  # BREAKOUT selalu diveto
    assert fpl.dxy_veto("SELL", 70, 66, "trend", imp_bull) is False
    assert fpl.dxy_veto("SELL", 70, 66, "trend", imp_bear) is True
    assert fpl.dxy_veto("BUY", 70, 66, "trend", imp_mild) is False  # z/RSI di bawah ambang
    assert fpl.dxy_veto("BUY", 70, 66, "trend", None) is False      # data tak tersedia


# ---------------- 5-layer: kausalitas (invariansi truncation) ----------------
def _synth_ohlcv(n, base=3000.0, drift=0.5, seed=7):
    rng = np.random.default_rng(seed)
    steps = rng.normal(drift, 2.0, n)
    closes = base + np.cumsum(steps)
    idx = pd.date_range("2026-10-01 00:00", periods=n, freq="1h", tz="UTC")
    return pd.DataFrame({
        "Open": closes - 0.5, "High": closes + 1.0, "Low": closes - 1.0,
        "Close": closes, "Volume": np.abs(rng.normal(100, 10, n)),
    }, index=idx)


def test_five_layer_veto_causal_future_bars_do_not_change_past():
    h1_full = _synth_ohlcv(600)
    h4_full = h1_full.resample("4h").agg(
        {"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}
    ).dropna()
    i = 400
    ent_close_ts = h1_full.index[i].timestamp() + 3600.0
    v1, r1 = fpl.five_layer_veto(
        fpl.htf_slice_closed(h4_full, ent_close_ts, 14400),
        fpl.ent_slice_closed(h1_full, i), "SWING", "BUY", "trend",
    )
    # corupsi SEMUA bar masa depan (setelah bar i) — keputusan TIDAK boleh berubah
    h1_corrupt = h1_full.copy()
    h1_corrupt.iloc[i + 1 :] = h1_corrupt.iloc[i + 1 :] * 3.0 + 500.0
    h4_corrupt = h1_corrupt.resample("4h").agg(
        {"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}
    ).dropna()
    v2, r2 = fpl.five_layer_veto(
        fpl.htf_slice_closed(h4_corrupt, ent_close_ts, 14400),
        fpl.ent_slice_closed(h1_corrupt, i), "SWING", "BUY", "trend",
    )
    assert (v1, r1) == (v2, r2)


def test_htf_slice_only_includes_closed_bars():
    h1 = _synth_ohlcv(200)
    h4 = h1.resample("4h").agg(
        {"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}
    ).dropna()
    # ent_close_ts tepat di tengah HTF bar berjalan -> bar itu TIDAK boleh ikut
    ent_close_ts = h4.index[10].timestamp() + 14400.0 + 3600.0  # 1 jam setelah tutup bar ke-10
    sl = fpl.htf_slice_closed(h4, ent_close_ts, 14400)
    assert len(sl) == 11  # bar 0..10 (semua tutup sebelum ent_close_ts)
    assert sl.index[-1] <= pd.Timestamp(ent_close_ts - 14400, unit="s", tz="UTC")
