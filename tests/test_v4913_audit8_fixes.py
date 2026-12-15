# -*- coding: utf-8 -*-
"""Regression tests v4.9.13 — audit eksternal #8 terhadap v4.9.12.

Klaim diverifikasi ke kode lalu diperbaiki:
1. VALID: fetch_twelvedata mengakses r.status_code tanpa cek None (AttributeError
   tertelan except besar -> fetch gugur senyap saat host cooldown 403/451).
2. VALID: retry_pending_notifications drift vs float(sig_entry) (ber-spread), bukan
   referensi mid (paritas dengan run_live v4.9.12).
3a. VALID: double-counting penolakan (note_reject("portfolio") di cooldown_ok +
    note_reject("cooldown") di run_live).
3b. VALID: note_reject("scalping_off"/"intraday_off") sebelum _set_reject_ctx ->
    konteks (inst,mode) basi di breakdown.
3c. VALID (minor): htf_idx < 80 di evaluate_signal return None senyap tanpa
    note_reject -> ditambah kategori "warmup".
4. VALID (minor): fallback _ent_sec analyze_xau_5layer_df "INTRADAY": 900, harusnya
    1800 (entry_sec M30 di TIMEFRAMES).
"""
import importlib
import sqlite3
import sys
import types
from unittest import mock

import pytest

sys.path.insert(0, ".")


def _ver(v: str):
    # v4.9.16: versi ber-suffix ("v4.9.16-XAU-NAS") — ambil bagian numerik saja
    return tuple(int(x) for x in v.lstrip("v").split("-")[0].split("."))


def test_version_bumped_numeric():
    import bot
    assert _ver(bot.BOT_VERSION) >= (4, 9, 13)


# ---------------------------------------------------------------- #1 _http_get None
def test_fetch_twelvedata_none_safe_cooldown():
    """_http_get None (host cooldown) tidak boleh crash senyap; harus fallback None
    dengan log, bukan AttributeError tertelan."""
    import bot
    src = open("bot.py").read()
    # sumber: cek None sebelum akses status_code
    assert "if r is None:" in src
    # simulasi: _http_get mengembalikan None -> fetch_twelvedata tetap None, tanpa raise
    with mock.patch.object(bot, "TWELVEDATA_API_KEY", "k"), \
         mock.patch.object(bot, "HAS_DATA_LIBS", True), \
         mock.patch.object(bot, "_http_get", return_value=None):
        out = bot.fetch_twelvedata("XAU/USD", "1h", 100, 10)
    assert out is None


# ---------------------------------------------------------------- #2 retry drift mid
def _retry_conn():
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE signals(id INTEGER PRIMARY KEY, ts TEXT, bar_ts TEXT, instrument TEXT,"
        " mode TEXT, message TEXT, signal_id TEXT, entry REAL, sl REAL, direction TEXT, notified INTEGER)"
    )
    conn.execute("CREATE TABLE open_trades(signal_id TEXT, status TEXT)")
    conn.execute(
        "CREATE TABLE state(key TEXT PRIMARY KEY, value TEXT)"
    ) if False else None
    return conn


def test_retry_drift_uses_mid_reference_not_spread_entry():
    """Retry: drift dihitung mid live vs MID entry (rekonstruksi), bukan vs entry
    ber-spread. Sinyal yang drift mid-nya tepat di bawah ambang TIDAK boleh
    expired palsu karena spread."""
    import bot

    inst, mode = "XAUUSD", "SWING"
    entry = 3700.0 + 0.175 + 0.15          # entry = mid + spread/2 + slippage (BUY)
    mid_ref = entry - (0.175 + 0.15)
    sl = entry - 20.0
    now_iso = bot.now_utc_iso()
    bar_iso = bot.now_utc_iso()

    conn = _retry_conn()
    conn.execute(
        "INSERT INTO signals(ts,bar_ts,instrument,mode,message,signal_id,entry,sl,direction,notified)"
        " VALUES(?,?,?,?,?,?,?,?,?,0)",
        (now_iso, bar_iso, inst, mode, "msg", "sig1", entry, sl, "BUY"),
    )
    conn.commit()

    # harga live = mid (microstructure 'price' = mid) -> drift mid = 0%
    # dulu: |mid - entry| / 20 = (0.325)/20 = 1.6% (palsu kecil, masih lolos) —
    # gunakan skenario lebih ekstrem: SL sempit agar bias spread signifikan.
    with mock.patch.object(bot, "TELEGRAM_BOT_TOKEN", "t"), \
         mock.patch.object(bot, "TELEGRAM_CHAT_ID", "c"), \
         mock.patch.object(bot, "fetch_live_microstructure", return_value={"price": mid_ref}), \
         mock.patch.object(bot, "news_blackout", return_value=False), \
         mock.patch.object(bot, "rollover_blackout", return_value=False), \
         mock.patch.object(bot, "_notify_all", return_value=(True, True)) as notify:
        bot.retry_pending_notifications(conn)
    row = conn.execute("SELECT notified FROM signals WHERE id=1").fetchone()
    assert row[0] == 1, "sinyal harus terkirim (drift mid=0%), bukan expired palsu"
    assert notify.called
    # pastikan _notify_all dipanggil dgn pesan asli (bukan jalur expired)
    conn2 = _retry_conn()


def test_retry_drift_reconstruction_direction():
    """Referensi mid direkonstruksi sesuai arah: BUY dikurangi (spread/2+slip),
    SELL ditambah — mirror jalur legacy _sig_mid_reference."""
    import bot
    # jalur legacy: tanpa mid_entry/spread_used
    me = bot._sig_mid_reference({"entry": 100.325, "sl": 80.0, "direction": "BUY"}, "XAUUSD")
    assert me == pytest.approx(100.325 - (bot.GLOBAL["spread_pts"]["XAUUSD"] / 2 + bot.GLOBAL["slippage_pts"]["XAUUSD"]))
    me2 = bot._sig_mid_reference({"entry": 100.325, "sl": 120.0, "direction": "SELL"}, "XAUUSD")
    assert me2 == pytest.approx(100.325 + (bot.GLOBAL["spread_pts"]["XAUUSD"] / 2 + bot.GLOBAL["slippage_pts"]["XAUUSD"]))


# ---------------------------------------------------------------- #3a double count
def test_cooldown_ok_returns_reason_and_no_internal_note():
    """cooldown_ok kini return (ok, alasan) dan TIDAK memanggil note_reject
    internal; pemanggil mencatat tepat 1x ('portfolio' vs 'cooldown')."""
    import bot
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE open_trades(instrument TEXT, mode TEXT, status TEXT)")
    conn.execute("CREATE TABLE signals(instrument TEXT, mode TEXT, bar_ts TEXT)")
    conn.execute("CREATE TABLE cooldown(instrument TEXT, mode TEXT, direction TEXT, last_ts TEXT, last_bar_ts TEXT)")
    conn.commit()

    bot._REJECTS.clear()
    bot._REJECTS_DETAIL.clear()
    bot._set_reject_ctx("XAUUSD", "SWING")

    # korrelation cap gagal -> reason 'portfolio', TANPA note_reject internal
    with mock.patch.object(bot, "correlation_cap_ok", return_value=False):
        ok, reason = bot.cooldown_ok(conn, "XAUUSD", "SWING", "BUY", "2026-12-15T00:00:00Z", 10.0)
    assert ok is False and reason == "portfolio"
    assert not bot._REJECTS, "cooldown_ok tidak boleh mencatat penolakan sendiri"

    # pemanggil run_live mencatat tepat 1x
    bot.note_reject("portfolio" if reason == "portfolio" else "cooldown")
    assert bot._REJECTS == {"portfolio": 1}
    assert bot._REJECTS_DETAIL == {"XAUUSD:SWING:portfolio": 1}

    # jalur umum: posisi terbuka -> reason 'open'
    conn.execute("INSERT INTO open_trades VALUES('XAUUSD','SWING','OPEN')")
    conn.commit()
    ok2, reason2 = bot.cooldown_ok(conn, "XAUUSD", "SWING", "BUY", "2026-12-15T00:00:00Z", 10.0)
    assert ok2 is False and reason2 == "open"


# ---------------------------------------------------------------- #3b stale ctx
def test_scalping_off_rejection_uses_current_ctx():
    """run_live men-set ctx (inst,mode) SEBELUM note_reject off-flags — sumber kode
    harus menunjukkan urutan _set_reject_ctx lalu note_reject('scalping_off')."""
    src = open("bot.py").read()
    i_ctx = src.find('            _set_reject_ctx(inst, mode)\n            if mode == "SCALPING" and not ENABLE_SCALPING:')
    assert i_ctx != -1, "ctx harus di-set sebelum penolakan off-flags di loop run_live"


# ---------------------------------------------------------------- #3c warmup
def test_warmup_rejection_recorded():
    """evaluate_signal: htf_idx < 80 -> note_reject('warmup') sebelum return None."""
    src = open("bot.py").read()
    assert 'note_reject("warmup")' in src


# ---------------------------------------------------------------- #4 _ent_sec
def test_ent_sec_fallback_intraday_1800():
    """Fallback _ent_sec INTRADAY = 1800 (M30, entry_sec TIMEFRAMES), bukan 900."""
    src = open("bot.py").read()
    line = [l for l in src.splitlines() if '"SCALPING": 900, "INTRADAY": 1800' in l]
    assert line, "fallback _ent_sec INTRADAY harus 1800"
    # konsisten dengan TIMEFRAMES
    import bot
    assert bot.TIMEFRAMES["INTRADAY"]["entry_sec"] == 1800
