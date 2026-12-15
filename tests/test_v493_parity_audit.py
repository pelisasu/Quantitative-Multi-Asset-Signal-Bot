"""v4.9.3 — tindak lanjut audit baris-per-baris (A1-A7, B2, C2, C3).
Setiap tes mengunci bug yang TERBUKTI di kode asli, bukan klaim tekstual."""
import json
import os
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bot  # noqa: E402
import revo_analyst as ra  # noqa: E402

BOT_SRC = open(bot.__file__, encoding="utf-8").read()


# ---------------- A1: usia cache berita tidak lagi selalu 0.0j ----------------
def test_news_cache_age_epoch_float():
    ts = (datetime.now(timezone.utc) - timedelta(hours=5)).timestamp()
    age = bot.news_cache_age_h(json.dumps({"ts": ts, "events": []}))
    assert age is not None and 4.9 <= age <= 5.1


def test_news_cache_age_iso_fallback_and_garbage():
    iso = (datetime.now(timezone.utc) - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%S+00:00")
    assert bot.news_cache_age_h(json.dumps({"ts": iso})) is not None
    assert bot.news_cache_age_h("bukan json") is None
    assert bot.news_cache_age_h(json.dumps({})) is None


def test_run_system_status_uses_new_helper():
    assert "news_cache_age_h(stale)" in BOT_SRC
    assert '_parse_ts(json.loads(stale).get("ts"))' not in BOT_SRC


# ---------------- A2: offset spot-calibrate memakai harga bar berjalan ----------------
def test_spot_calibrate_uses_raw_running_bar():
    assert "_raw_last_close" in BOT_SRC
    assert 'off = round(float(spot["mid"]) - _raw_last_close, 2)' in BOT_SRC


# ---------------- A3: Minggu malam NY tidak lagi salah dilabel tutup ----------------
def test_weekend_label_only_saturday():
    assert "ny.weekday() == 5 or" in BOT_SRC
    assert "ny.weekday() >= 5" not in BOT_SRC


# ---------------- A4: fallback spread tanpa BBO = default instrumen ----------------
def test_spread_fallback_uses_default_sp():
    assert 'max(spot["spread"], default_sp)' in BOT_SRC
    assert 'max(spot["spread"], 0.05)' not in BOT_SRC


# ---------------- A5: replay shadow per-instrumen + max_hold_bars ----------------
def _replay_df(n=30, base=100.0):
    idx = pd.date_range("2026-01-01 00:00", periods=n, freq="1h", tz="UTC")
    return pd.DataFrame({"Open": base, "High": base + 0.5, "Low": base - 0.5,
                         "Close": base, "Volume": 10.0}, index=idx)


def test_replay_max_hold_closes_at_market():
    df = _replay_df(n=30, base=100.0)
    # SL 90 / TP 110 tidak pernah tersentuh (H/L = 100.5/99.5) -> tanpa timeout: None
    assert bot._replay_signal_manual(df, "2026-01-01T00:00:00+00:00", "BUY",
                                     100.0, 90.0, 110.0, instrument="XAUUSD") is None
    # v4.9.4 (BUG#4): timeout di bar ke-N (bukan N+1), SETELAH cek SL/TP bar itu,
    # dgn slip + clamp ke SL. Bar ke-5 close ~100.0, ex = max(100.0-0.175-0.15, 90-0.15)
    # = 99.675 -> R = (99.675-100)/10 = -0.0325
    r = bot._replay_signal_manual(df, "2026-01-01T00:00:00+00:00", "BUY",
                                  100.0, 90.0, 110.0, instrument="XAUUSD", max_hold_bars=5)
    assert r is not None and abs(r - (-0.0325)) < 0.005


def test_replay_uses_instrument_costs():
    df = _replay_df(n=30, base=100.0)
    # SELL dgn SL 100.6: open bar pertama setelah entry (100.0)+half_sp(0.175 XAU)=100.175 < 100.6
    # -> tidak kena SL di open; high+half_sp=100.675 >= 100.6 -> kena SL
    r_xau = bot._replay_signal_manual(df, "2026-01-01T00:00:00+00:00", "SELL",
                                      100.0, 100.6, 99.0, instrument="XAUUSD")
    # NAS100 spread 1.5: open+0.75 = 100.75 >= 100.6 -> langsung kena SL di open (lebih buruk)
    # v4.9.16: BTCUSD/ETHUSD dihapus — biaya per-instrumen kini diuji dgn NAS100.
    r_nas = bot._replay_signal_manual(df, "2026-01-01T00:00:00+00:00", "SELL",
                                      100.0, 100.6, 99.0, instrument="NAS100")
    assert r_xau is not None and r_nas is not None and r_xau != r_nas


def test_shadow_eval_cache_passes_instrument_and_hold():
    assert "instrument=inst, max_hold_bars=int(TIMEFRAMES[mode][\"max_hold_bars\"])" in BOT_SRC


# ---------------- A6: D1 briefing terkalibrasi + label TF jujur ----------------
def test_brief_d1_calibrated_to_spot():
    assert "brief-d1cal" in BOT_SRC
    styles = str(bot.XAU_5LAYER_STYLES)
    # label = data nyata briefing: SCALPING H1->M15, INTRADAY H4->M30 (v4.9.12:
    # sinkron dgn mesin live), SWING D1->H1
    assert bot.XAU_5LAYER_STYLES["SWING"] == {"htf": "D1", "ltf": "H1"}
    assert bot.XAU_5LAYER_STYLES["SCALPING"] == {"htf": "H1", "ltf": "M15"}
    assert bot.XAU_5LAYER_STYLES["INTRADAY"] == {"htf": "H4", "ltf": "M30"}


# ---------------- A7: latest_signals.json membawa status open_trades ----------------
def _conn_export():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE signals (id INTEGER PRIMARY KEY, ts TEXT, bar_ts TEXT, "
                 "instrument TEXT, mode TEXT, direction TEXT, entry REAL, sl REAL, "
                 "tp1 REAL, tp2 REAL, tp3 REAL, lot REAL, risk_usd REAL, score REAL, "
                 "setup TEXT, regime TEXT, source TEXT, signal_id TEXT, notified INTEGER DEFAULT 0)")
    conn.execute("CREATE TABLE open_trades (id INTEGER PRIMARY KEY, signal_id TEXT, status TEXT)")
    now = datetime.now(timezone.utc)
    conn.execute("INSERT INTO signals (ts, bar_ts, instrument, mode, direction, entry, sl, tp2, "
                 "signal_id) VALUES (?,?,?,?,?,?,?,?,?)",
                 (now.strftime("%Y-%m-%dT%H:%M:%SZ"), now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                  "XAUUSD", "SWING", "SELL", 3700.0, 3720.0, 3670.0, "sig-1"))
    conn.execute("INSERT INTO open_trades (signal_id, status) VALUES ('sig-1', 'CLOSED_SL')")
    conn.commit()
    return conn


def test_export_includes_status(tmp_path, monkeypatch):
    monkeypatch.setattr(bot, "LATEST_SIGNALS_PATH", str(tmp_path / "latest.json"))
    bot.export_machine_signals(_conn_export())
    data = json.loads((tmp_path / "latest.json").read_text())
    assert data["signals"][0]["status"] == "CLOSED_SL"


def test_analyst_warning_skips_closed(tmp_path):
    now = datetime.now(timezone.utc)
    f = tmp_path / "latest.json"
    f.write_text(json.dumps({"signals": [{"instrument": "XAUUSD", "direction": "SELL",
                                          "entry": 3695.0, "ts": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                                          "status": "CLOSED_SL"}]}))
    assert ra.bot_active_warning(path=f, now=now) is None
    f.write_text(json.dumps({"signals": [{"instrument": "XAUUSD", "direction": "SELL",
                                          "entry": 3695.0, "ts": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                                          "status": "OPEN"}]}))
    assert ra.bot_active_warning(path=f, now=now) is not None


# ---------------- B2: sparse_positive tidak lagi meloloskan OOS semua-rugi ----------------
def test_sparse_positive_no_n_lt_4_escape():
    assert "len(stitched_oos_r) < 4 or" not in BOT_SRC
    assert "stitched_oos_pf >= 1.10" in BOT_SRC


# ---------------- C2: median volume mengecualikan bar nol ----------------
def test_vol_med_excludes_zero_volume():
    n = 120
    idx = pd.date_range("2026-01-01", periods=n, freq="1h", tz="UTC")
    rng = np.random.default_rng(7)
    close = 3700 + np.cumsum(rng.normal(0, 1.0, n))
    df = pd.DataFrame({
        "Open": close, "High": close + 1.0, "Low": close - 1.0, "Close": close,
        "Volume": np.where(np.arange(n) % 3 == 0, 0.0, 100.0),  # sepertiga bar volume nol
    }, index=idx)
    out = bot.compute_indicators(df)
    vr = out["vol_ratio"].iloc[-30:]
    finite = vr[np.isfinite(vr)]
    assert (finite <= 3.0).all()  # tanpa bar nol, rasio tak melonjak semu


# ---------------- C3: shadow di audit tidak skip diam-diam saat preloaded pendek ----------------
def test_shadow_preloaded_short_refetches():
    assert "len(df_ent) < 400:" in BOT_SRC
    # fallback fetch penuh ada di dalam blok preloaded
    seg = BOT_SRC[BOT_SRC.index("if preloaded_data and (inst, mode) in preloaded_data:"):]
    assert "fetch_pair_locked(inst, mode, history=True)" in seg[:600]
