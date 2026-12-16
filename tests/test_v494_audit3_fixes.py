"""v4.9.4 — tindak lanjut audit baris-per-baris KETIGA (8 bug terverifikasi).

Verifikasi klaim audit #3 langsung ke baris kode v4.9.3:
  BUG#1 (KRITIS) run_audit melewatkan permanen sinyal SWING yang masih OPEN
                 (last_audit_ts maju padahal replay -> None -> skip).
  BUG#2 (KRITIS) update_weekly_lock tanpa pelindung -> spam Telegram seminggu.
  BUG#3 (KRITIS) doktor menghapus news_cache >48j + news_blackout bypass saat
                 mode "none" walau NEWS_STALE_BLOCK aktif.
  BUG#4 (KRITIS) timeout replay: cek di awal bar N+1 (SL/TP diabaikan), tanpa
                 slip, tanpa clamp ke SL; run_audit tanpa max_hold_bars.
  BUG#5 (TINGGI) monitor_open_trades fallback GC=F/NQ=F tanpa kalibrasi ->
                 false-close SL/TP palsu.
  BUG#6 (TINGGI) _raw_last_close bisa bar tertutup (API tanpa forming bar /
                 _cme_ok buang bar jam 17) -> offset distorsi.
  BUG#7 (TINGGI) retry_pending_notifications kirim sinyal kedaluwarsa/saat
                 blackout; batas 30m > umur valid SCALPING 18m.
  BUG#8 (SEDANG) paxg tgt 5000 -> ~3400 bar pasca-CME = 2 fold; dead code
                 tp_grid 2.2/2.0 di bawah gerbang R:R 1.35; mc_input pakai
                 in-sample bila OOS <5.
"""
import json
import sqlite3
import sys
import time
from datetime import datetime, timedelta, timezone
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


# ---------------- BUG#1: audit berbasis posisi TERTUTUP ----------------
def test_audit_query_based_on_closed_positions():
    assert "monitor_open_trades(conn)" in BOT_SRC
    assert "WHERE status != 'OPEN' AND r_result IS NOT NULL AND closed_ts > ?" in BOT_SRC
    # query lama berbasis ts sinyal (akar BUG#1) tidak lagi dipakai di run_audit
    assert "WHERE notified=1 AND ts > ? ORDER BY ts ASC" not in BOT_SRC


def test_audit_closes_open_position_next_run(tmp_path):
    """Posisi yang masih OPEN saat audit TIDAK hilang: begitu monitor menutupnya,
    masuk audit berikutnya lewat closed_ts > since (regresi BUG#1)."""
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE state (key TEXT PRIMARY KEY, value TEXT)")
    conn.execute("CREATE TABLE signals (id INTEGER PRIMARY KEY, ts TEXT, notified INTEGER)")
    conn.execute(
        "CREATE TABLE open_trades (id INTEGER PRIMARY KEY, instrument TEXT, mode TEXT, "
        "direction TEXT, r_result REAL, status TEXT, closed_ts TEXT)"
    )
    old_since = "2026-01-01T00:00:00Z"
    conn.execute("INSERT INTO state VALUES('last_audit_ts', ?)", (old_since,))
    # posisi dibuka sebelum audit lalu, masih OPEN saat audit itu berjalan
    # (di v4.9.3: replay None -> skip + last_audit_ts maju -> hilang selamanya)
    conn.execute(
        "INSERT INTO open_trades(instrument,mode,direction,r_result,status,closed_ts) "
        "VALUES('XAUUSD','SWING','SELL',-1.0,'OPEN',NULL)"
    )
    # monitor menutup posisi (simulasi) SEBELUM audit berikutnya
    conn.execute("UPDATE open_trades SET status='CLOSED_SL', closed_ts='2026-01-02T10:00:00Z' WHERE id=1")
    since_iso = conn.execute("SELECT value FROM state WHERE key='last_audit_ts'").fetchone()[0]
    rows = conn.execute(
        "SELECT instrument, mode, direction, r_result, closed_ts FROM open_trades "
        "WHERE status != 'OPEN' AND r_result IS NOT NULL AND closed_ts > ? "
        "ORDER BY closed_ts ASC", (since_iso,)
    ).fetchall()
    assert len(rows) == 1 and rows[0][3] == -1.0  # posisi tertangkap, tidak hilang


# ---------------- BUG#2: update_weekly_lock anti-spam ----------------
def test_weekly_lock_no_spam_when_already_locked():
    src_tail = BOT_SRC[BOT_SRC.index("def update_weekly_lock"):]
    body = src_tail[: src_tail.index("\ndef ", 1)]
    assert "if weekly_drawdown_locked(conn):" in body
    assert body.index("if weekly_drawdown_locked(conn):") < body.index("week_start =")


def test_weekly_lock_guard_functional():
    """dgn lock aktif, fungsi langsung return True tanpa sentuh DB / kirim notif."""
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE state (key TEXT PRIMARY KEY, value TEXT)")
    until = (bot.now_utc() + timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn.execute("INSERT INTO state VALUES('weekly_lock_until', ?)", (until,))
    with patch.object(bot, "_notify_all", return_value=(False, False)) as nf:
        assert bot.update_weekly_lock(conn) is True
        nf.assert_not_called()  # TIDAK ada notifikasi spam


# ---------------- BUG#3: doktor + news_blackout fail-closed ----------------
def test_doctor_does_not_delete_news_cache():
    assert 'state_set(conn, "news_cache", "")' not in BOT_SRC
    assert "cache DIPERTAHANKAN" in BOT_SRC


def test_news_blackout_fail_closed_on_mode_none(monkeypatch):
    monkeypatch.setattr(bot, "NEWS_STALE_BLOCK", True)
    monkeypatch.setattr(bot, "_NEWS_FALLBACK", {"mode": "none", "age_h": 999.0})
    monkeypatch.setattr(bot, "fetch_news_events", lambda: [])
    # mode "none" (tanpa kalender sama sekali) + fail-closed -> WAJIB ditahan
    assert bot.news_blackout("XAUUSD") is True


def test_news_blackout_fail_closed_on_stale_cache(monkeypatch):
    monkeypatch.setattr(bot, "NEWS_STALE_BLOCK", True)
    monkeypatch.setattr(bot, "_NEWS_FALLBACK", {"mode": "cache", "age_h": bot.NEWS_STALE_MAX_AGE_H + 5.0})
    monkeypatch.setattr(bot, "fetch_news_events", lambda: [])
    assert bot.news_blackout("XAUUSD") is True


def test_news_blackout_fail_open_when_block_off(monkeypatch):
    monkeypatch.setattr(bot, "NEWS_STALE_BLOCK", False)
    monkeypatch.setattr(bot, "_NEWS_FALLBACK", {"mode": "none", "age_h": 999.0})
    monkeypatch.setattr(bot, "fetch_news_events", lambda: [])
    assert bot.news_blackout("XAUUSD") is False


def test_news_gate_status_stale_includes_none(monkeypatch):
    monkeypatch.setattr(bot, "_NEWS_FALLBACK", {"mode": "none", "age_h": 999.0})
    monkeypatch.setattr(bot, "fetch_news_events", lambda: [])
    st = bot.news_gate_status("XAUUSD")
    assert st["stale"] is True


# ---------------- BUG#4: timeout replay paritas monitor ----------------
def _replay_df(n=30, base=100.0, close=None):
    idx = pd.date_range("2026-01-01 00:00", periods=n, freq="1h", tz="UTC")
    cl = base if close is None else close
    return pd.DataFrame({"Open": base, "High": base + 0.5, "Low": base - 0.5,
                         "Close": cl, "Volume": 10.0}, index=idx)


def test_replay_timeout_uses_slip_and_clamped_to_sl():
    # BUY, SL 95: bar ke-3 close JAUH di bawah SL (crash intra-bar) -> ex di-clamp
    # ke sl - slip (95 - 0.15 = 94.85), BUKAN close telanjang 90 (R=-1.0 palsu)
    df = _replay_df(n=10, base=100.0, close=90.0)
    r = bot._replay_signal_manual(df, "2026-01-01T00:00:00+00:00", "BUY",
                                  100.0, 95.0, 110.0, instrument="XAUUSD", max_hold_bars=3)
    assert r is not None
    assert abs(r - ((94.85 - 100.0) / 5.0)) < 0.01  # clamp ke SL - slip


def test_replay_timeout_sl_tp_win_on_timeout_bar():
    # bar ke-2 menyentuh TP -> TP yang menang walau max_hold_bars=2 (SL/TP dicek dulu)
    idx = pd.date_range("2026-01-01 00:00", periods=10, freq="1h", tz="UTC")
    df = pd.DataFrame({"Open": 100.0, "High": [100.5, 111.0] + [100.5] * 8,
                       "Low": 99.5, "Close": 100.0, "Volume": 10.0}, index=idx)
    r = bot._replay_signal_manual(df, "2026-01-01T00:00:00+00:00", "BUY",
                                  100.0, 95.0, 110.0, instrument="XAUUSD", max_hold_bars=2)
    assert r is not None and abs(r - 2.0) < 0.01  # TP 110 dgn risk 5 = +2R penuh


def test_audit_replay_call_passes_max_hold_bars():
    # call-site audit lama TANPA max_hold_bars sudah dihapus bersama replay audit;
    # call-site shadow tetap mengirim max_hold_bars
    assert 'instrument=inst, max_hold_bars=int(TIMEFRAMES[mode]["max_hold_bars"])' in BOT_SRC


# ---------------- BUG#5: monitor tolak fallback futures ----------------
def test_monitor_skips_futures_fallback_for_spot_position():
    assert "[monitor-skip]" in BOT_SRC
    assert '_used_sym.endswith("=F")' in BOT_SRC
    assert 'not _locked_sym.endswith("=F")' in BOT_SRC


# ---------------- BUG#6: _raw_last_close wajib bar berjalan ----------------
def test_raw_last_close_requires_forming_bar():
    assert "_last_age_s < float(tf[\"entry_sec\"])" in BOT_SRC
    assert "kalibrasi DILEWATI" in BOT_SRC


def test_forming_bar_freshness_logic():
    """Bar berumur < entry_sec = forming (dipakai); bar basi >= entry_sec = None."""
    idx = pd.date_range(end="2026-01-01 01:00", periods=3, freq="1h", tz="UTC")
    df = pd.DataFrame({"Close": [1.0, 2.0, 3.0]}, index=idx)
    entry_sec = 3600
    now = pd.Timestamp("2026-01-01 01:30", tz="UTC")  # bar terakhir umur 30 menit
    age = (now - df.index[-1].tz_convert("UTC")).total_seconds()
    assert 0.0 <= age < entry_sec  # forming -> kalibrasi boleh
    age2 = (pd.Timestamp("2026-01-01 02:30", tz="UTC") - df.index[-1].tz_convert("UTC")).total_seconds()
    assert not (0.0 <= age2 < entry_sec)  # basi -> kalibrasi dilewati


# ---------------- BUG#7: retry expired + blackout ----------------
def _retry_conn():
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE signals (id INTEGER PRIMARY KEY, ts TEXT, bar_ts TEXT, instrument TEXT, "
        "mode TEXT, message TEXT, signal_id TEXT, entry REAL, sl REAL, direction TEXT, notified INTEGER DEFAULT 0)"
    )
    return conn


def test_retry_marks_expired_as_minus_one():
    conn = _retry_conn()
    old_ts = (bot.now_utc() - timedelta(minutes=120)).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn.execute("INSERT INTO signals(ts,instrument,mode,message,notified) VALUES(?,?,?,?,0)",
                 (old_ts, "XAUUSD", "SCALPING", "msg",))
    with patch.object(bot, "TELEGRAM_BOT_TOKEN", "t"), patch.object(bot, "TELEGRAM_CHAT_ID", "c"), \
         patch.object(bot, "_notify_all", return_value=(True, False)) as nf:
        bot.retry_pending_notifications(conn)
    nf.assert_not_called()  # jangan dikirim belakangan
    val = conn.execute("SELECT notified FROM signals WHERE id=1").fetchone()[0]
    assert val == -1


def test_retry_sends_fresh_signal_within_age():
    conn = _retry_conn()
    fresh_ts = (bot.now_utc() - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn.execute("INSERT INTO signals(ts,instrument,mode,message,notified) VALUES(?,?,?,?,0)",
                 (fresh_ts, "XAUUSD", "SCALPING", "msg",))
    conn.execute("UPDATE signals SET entry=100, sl=95, direction='BUY'")
    with patch.object(bot, "TELEGRAM_BOT_TOKEN", "t"), patch.object(bot, "TELEGRAM_CHAT_ID", "c"), \
         patch.object(bot, "_notify_all", return_value=(True, False)) as nf, \
         patch.object(bot, "fetch_live_microstructure", return_value={"price": 100.0}), \
         patch.object(bot, "news_blackout", return_value=False), \
         patch.object(bot, "rollover_blackout", return_value=False):
        bot.retry_pending_notifications(conn)
    nf.assert_called_once()
    val = conn.execute("SELECT notified FROM signals WHERE id=1").fetchone()[0]
    assert val == 1


def test_retry_holds_during_blackout():
    conn = _retry_conn()
    fresh_ts = (bot.now_utc() - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn.execute("INSERT INTO signals(ts,instrument,mode,message,notified) VALUES(?,?,?,?,0)",
                 (fresh_ts, "XAUUSD", "SWING", "msg",))
    with patch.object(bot, "TELEGRAM_BOT_TOKEN", "t"), patch.object(bot, "TELEGRAM_CHAT_ID", "c"), \
         patch.object(bot, "_notify_all", return_value=(True, False)) as nf, \
         patch.object(bot, "news_blackout", return_value=True):
        bot.retry_pending_notifications(conn)
    nf.assert_not_called()  # ditahan selama blackout (akan expired lewat cek umur)
    val = conn.execute("SELECT notified FROM signals WHERE id=1").fetchone()[0]
    assert val == 0


# ---------------- BUG#8: MC jujur + dead code + histori paxg ----------------
def test_mc_in_sample_fallback_removed():
    assert 'else full_r["trades_r"]' not in BOT_SRC
    assert "MC in-sample dilarang" in BOT_SRC


def test_tp_grid_dead_codes_removed():
    # (BUG#8b) nilai di bawah gerbang tpm <= slm*1.35 tak pernah teruji -> hapus
    assert "(2.2, 3.0, 3.8, 4.8, 6.0)" not in BOT_SRC
    assert "tp_grid = (2.0, 3.0, 3.8, 4.8, 6.0) if mode == \"SWING\"" not in BOT_SRC


def test_paxg_history_target_extended():
    assert "tgt = max(min_ent, 8500) if history else min_ent" in BOT_SRC
    assert "max_batches=9 if history else 2" in BOT_SRC


# ---------------- versi ----------------
def test_version_v494():
    assert _ver(bot.BOT_VERSION) >= (4, 9, 4)
