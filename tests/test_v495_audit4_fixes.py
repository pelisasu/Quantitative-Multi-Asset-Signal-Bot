"""v4.9.5 — tindak lanjut audit keempat (verifikasi penuh: semua klaim terkonfirmasi).

Bagian 1 (edge-case operasional):
  #1 run_audit: monitor_open_trades HARUS sebelum rem risiko (circuit breaker/
     weekly lock membaca open_trades basi).
  #2 retry: posisi sudah CLOSED -> expired; drift harga live > 0.30x SL -> expired.
  #3 spot_calibrate: fallback live ticker PAXG saat forming bar belum ada +
     cache TTL 15 detik pada _fetch_spot_xau.
Bagian 2 (paritas & statistik, yang aman diperbaiki langsung):
  - sesi dari waktu BAR (bukan jam sistem); eatr dead code dihapus;
    mitigasi OB = paritas dgn evaluate_bar_pair_arrays.
  - stress 2x pada OOS STITCHED per fold (bukan full-range in-sample).
  - strong_stitched_oos wajib >=2 fold lulus saat folds >=3.
  - shadow forward-only saat reset versi (eff_since = since_ts).
"""
import sqlite3
import sys
import time
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bot  # noqa: E402


def _ver(v: str):
    # v4.9.12: versi dibandingkan numerik (leksikal rusak sejak v4.9.10)
    # v4.9.16: versi ber-suffix ("v4.9.16-XAU-NAS") — ambil bagian numerik saja
    return tuple(int(x) for x in v.lstrip("v").split("-")[0].split("."))


BOT_SRC = Path(bot.__file__).read_text()


# ---------------- #1: monitor sebelum rem risiko di run_audit ----------------
def test_audit_monitor_runs_before_risk_brakes():
    body = BOT_SRC[BOT_SRC.index("def run_audit"):]
    body = body[: body.index("\ndef ", 1)]
    i_monitor = body.index("monitor_open_trades(conn)")
    i_breaker = body.index("check_circuit_breaker(conn)")
    i_lock = body.index("update_weekly_lock(conn)")
    assert i_monitor < i_breaker and i_monitor < i_lock


# ---------------- #2: retry cek status posisi + drift ----------------
def _retry_conn():
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE signals (id INTEGER PRIMARY KEY, ts TEXT, bar_ts TEXT, instrument TEXT, "
        "mode TEXT, message TEXT, signal_id TEXT, entry REAL, sl REAL, direction TEXT, "
        "notified INTEGER DEFAULT 0)"
    )
    conn.execute("CREATE TABLE open_trades (id INTEGER PRIMARY KEY, signal_id TEXT, status TEXT)")
    return conn


def _insert_pending(conn, sig_id="sig-1", entry=100.0, sl=95.0, age_min=5.0, mode="SWING"):
    ts = (bot.now_utc() - timedelta(minutes=age_min)).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn.execute(
        "INSERT INTO signals(ts,instrument,mode,message,signal_id,entry,sl,notified) "
        "VALUES(?,?,?,?,?,?,?,0)", (ts, "XAUUSD", mode, "msg", sig_id, entry, sl)
    )


def test_retry_expired_when_position_already_closed():
    conn = _retry_conn()
    _insert_pending(conn)
    conn.execute("INSERT INTO open_trades(signal_id,status) VALUES('sig-1','CLOSED_SL')")
    # RN-068: blackout rollover/news tergantung jam NY (16:55-18:05) — tanpa
    # stub, tes ini gagal bila dijalankan di dalam jendela blackout. Tes ini
    # menguji logika posisi-tutup, bukan blackout -> dipatok False.
    with patch.object(bot, "TELEGRAM_BOT_TOKEN", "t"), patch.object(bot, "TELEGRAM_CHAT_ID", "c"), \
         patch.object(bot, "_notify_all", return_value=(True, False)) as nf, \
         patch.object(bot, "rollover_blackout", return_value=False), \
         patch.object(bot, "news_blackout", return_value=False):
        bot.retry_pending_notifications(conn)
    nf.assert_not_called()  # posisi sudah selesai -> jangan kirim
    assert conn.execute("SELECT notified FROM signals WHERE id=1").fetchone()[0] == -1


def test_retry_expired_when_drift_exceeded():
    conn = _retry_conn()
    _insert_pending(conn)  # entry 100, SL 95 -> sl_dist 5; drift limit 30% = 1.5
    conn.execute("INSERT INTO open_trades(signal_id,status) VALUES('sig-1','OPEN')")
    # harga live 102.0 -> drift 2.0/5 = 40% > 30% -> expired
    with patch.object(bot, "TELEGRAM_BOT_TOKEN", "t"), patch.object(bot, "TELEGRAM_CHAT_ID", "c"), \
         patch.object(bot, "_notify_all", return_value=(True, False)) as nf, \
         patch.object(bot, "fetch_live_microstructure", return_value={"price": 102.0}), \
         patch.object(bot, "news_blackout", return_value=False), \
         patch.object(bot, "rollover_blackout", return_value=False):
        bot.retry_pending_notifications(conn)
    nf.assert_not_called()
    assert conn.execute("SELECT notified FROM signals WHERE id=1").fetchone()[0] == -1


def test_retry_sends_when_open_and_drift_ok():
    conn = _retry_conn()
    _insert_pending(conn)
    conn.execute("INSERT INTO open_trades(signal_id,status) VALUES('sig-1','OPEN')")
    # harga live 100.5 -> drift 0.5/5 = 10% < 30% -> dikirim
    with patch.object(bot, "TELEGRAM_BOT_TOKEN", "t"), patch.object(bot, "TELEGRAM_CHAT_ID", "c"), \
         patch.object(bot, "_notify_all", return_value=(True, False)) as nf, \
         patch.object(bot, "fetch_live_microstructure", return_value={"price": 100.5}), \
         patch.object(bot, "news_blackout", return_value=False), \
         patch.object(bot, "rollover_blackout", return_value=False):
        bot.retry_pending_notifications(conn)
    nf.assert_called_once()
    assert conn.execute("SELECT notified FROM signals WHERE id=1").fetchone()[0] == 1


# ---------------- #3: ticker fallback + cache TTL spot ----------------
def test_spot_calibrate_ticker_fallback_present():
    assert '_q = _fetch_binance_quote(src["symbol"])' in BOT_SRC
    assert '_q = _fetch_kraken_quote(src["symbol"])' in BOT_SRC
    assert "basis dari live ticker" in BOT_SRC


def test_fetch_spot_xau_cached_15s(monkeypatch):
    calls = {"n": 0}

    class _R:
        ok = True
        def json(self):
            calls["n"] += 1
            return [{"spreadProfilePrices": [{"bid": 100.0, "ask": 100.7, "spreadProfile": "standard"}]}]

    monkeypatch.setattr(bot.requests, "get", lambda *a, **k: _R())
    bot._SPOT_XAU_CACHE["data"], bot._SPOT_XAU_CACHE["ts"] = None, 0.0
    q1 = bot._fetch_spot_xau()
    q2 = bot._fetch_spot_xau()
    assert q1 is not None and q2 is not None
    assert calls["n"] == 1  # panggilan kedua dilayani cache TTL 15 detik


# ---------------- sesi dari waktu bar + eatr + mitigasi OB ----------------
def _mk_df(n=40, base=100.0, freq="1h"):
    idx = pd.date_range("2026-01-05 00:00", periods=n, freq=freq, tz="UTC")
    return pd.DataFrame({"Open": base, "High": base + 0.5, "Low": base - 0.5,
                         "Close": base, "Volume": 10.0}, index=idx)


def test_sesi_uses_bar_time_not_system_clock():
    """Label sesi ditentukan waktu close bar terakhir, bukan jam sistem."""
    # bar terakhir 12:00 UTC -> close 13:00 UTC = 13:00 London / 08:00 NY
    # -> London/NY Overlap (ldn 8-16 & ny 8-12) — apapun jam sistem saat tes
    idx = pd.date_range(end="2026-01-07 12:00", periods=40, freq="1h", tz="UTC")
    df2 = _mk_df(40)
    df2.index = idx
    out = bot.analyze_xau_5layer_df(df2.copy(), df2.copy(), "SWING")
    assert out["sesi"] == "London/NY Overlap"
    # bar terakhir 19:00 UTC -> close 20:00 UTC = 15:00 NY / 20:00 London
    # -> Sesi New York (ny 8-16, ldn di luar 7-16)
    idx3 = pd.date_range(end="2026-01-07 19:00", periods=40, freq="1h", tz="UTC")
    df3 = _mk_df(40)
    df3.index = idx3
    out3 = bot.analyze_xau_5layer_df(df3.copy(), df3.copy(), "SWING")
    assert out3["sesi"] == "Sesi New York"


def test_eatr_dead_code_removed():
    assert "eatr" not in BOT_SRC


def test_ob_mitigation_parity_with_backtest_engine():
    # live 5-layer kini menolak OB yang sudah ditembus balik, sama dgn backtest
    assert 'float(np.min(htf_a["Close"][idx + 1:])) >= l_i' in BOT_SRC
    assert 'float(np.max(htf_a["Close"][idx + 1:])) <= h_i' in BOT_SRC
    # dan pola yang sama memang ada di mesin backtest
    assert 'float(np.min(htf_a["Close"][_k + 1 : htf_idx + 1])) >= _l' in BOT_SRC


# ---------------- stress 2x pada OOS stitched + strong >=2 fold ----------------
def test_stress_uses_stitched_oos_folds():
    assert BOT_SRC.count("_stress_oos_r") >= 8  # committee + run_calibration
    assert 'start_idx=_is_end, end_idx=_oos_end' in BOT_SRC
    # jalur lama full-range stress tidak ada lagi di dua call-site kalibrasi
    assert 'min_trades=1, start_idx=80, end_idx=n_ent)' not in BOT_SRC


def test_strong_stitched_oos_requires_two_folds():
    assert "_oos_pass_req = max(2, min_passes_req) if n_folds >= 3 else min_passes_req" in BOT_SRC
    assert "(oos_passes >= _oos_pass_req)" in BOT_SRC


# ---------------- shadow forward-only saat reset versi ----------------
def test_shadow_forward_only_on_reset():
    assert "eff_since = since_ts" in BOT_SRC
    assert "eff_since = since_ts if has_rows else 0.0" not in BOT_SRC
    assert "SELECT 1 FROM shadow_signals WHERE instrument=? AND mode=? AND strategy=? LIMIT 1" not in BOT_SRC


# ---------------- versi ----------------
def test_version_v495():
    assert _ver(bot.BOT_VERSION) >= (4, 9, 5)
