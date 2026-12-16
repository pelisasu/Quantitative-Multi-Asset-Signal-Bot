"""v4.9.12 (RN-016): verifikasi 8 klaim bug audit eksternal v4.9.11.

Setiap tes merekam klaim audit -> vonis -> perbaikan:
  #1 KRITIS  VALID   : SCALPING resample HTF dari PAXG MENTAH sebelum kalibrasi spot
  #2 KRITIS  VALID   : cabang SCALPING tanpa handler coinbase (BTC/ETH -> yfinance 59d)
  #3         VALID   : pesan manual menyarankan BE+ padahal ledger = 1 SL + 1 TP2
  #4         VALID   : umur retry dari sig['ts'], bukan bar_ts + entry_sec
  #5         VALID   : stale_max_min tanpa entri 30m (INTRADAY -> default 150 mnt)
  #6 SEBAGIAN        : label briefing SUDAH jujur sejak v4.9.3 (dibantah), tapi
                       entry briefing INTRADAY = M15 != live M30 (valid, disinkronkan)
  #7         VALID   : drift_vs_sl memakai entry ber-spread, bukan mid
  #8         VALID   : _REJECTS global tanpa breakdown instrument:mode
"""

import sqlite3
from datetime import timedelta
from unittest.mock import patch

import pandas as pd
import pytest

import bot


def _fake_sanitize(df, interval, bar_sec, min_bars, instrument="X", check_stale=True):
    """Passthrough deterministik: uji fokus pada URUTAN kalibrasi vs resample,
    bukan pada cek staleness (data uji memakai tanggal statis)."""
    if df is None or len(df) < min_bars:
        return None
    return df


# ---------------- Klaim #1: kalibrasi spot SEBELUM resample HTF (SCALPING) ----------------
def _paxg_df(n=24, base=3000.0):
    idx = pd.date_range("2026-12-09 08:00", periods=n, freq="15min", tz="UTC")  # Rabu
    rows = []
    for i, ts in enumerate(idx):
        c = base + i
        rows.append({"Open": c - 0.5, "High": c + 1.0, "Low": c - 1.0, "Close": c, "Volume": 10.0})
    df = pd.DataFrame(rows, index=idx)
    df.index.name = "ts"
    return df


def test_claim1_htf_resample_uses_calibrated_paxg():
    raw = _paxg_df()
    raw_last = float(raw["Close"].iloc[-1])
    src = {
        "name": "paxg_test", "type": "paxg", "symbol": "PAXGUSDT",
        "multiplier": 1.0, "offset": 0.0, "spot_calibrate": True,
    }
    spot_mid = raw_last + 7.0  # offset basis PAXG->Spot yang disengaja
    with patch.object(bot, "fetch_paxg", return_value=raw), \
         patch.object(bot, "_fetch_spot_xau", return_value={"mid": spot_mid, "spread": 0.4, "source": "test"}), \
         patch.object(bot, "_fetch_binance_quote", return_value=(raw_last, raw_last - 0.2, raw_last + 0.2)), \
         patch.object(bot, "sanitize_and_drop_unclosed", side_effect=_fake_sanitize):
        df_htf, df_ent = bot._fetch_from_src(src, "XAUUSD", "SCALPING", history=False, min_bars_override=10)
    assert df_htf is not None and df_ent is not None
    # df_ent terkalibrasi ke Spot: berbeda dari PAXG mentah sebesar offset
    assert abs(float(df_ent["Close"].iloc[-1]) - (raw_last + 7.0)) <= 0.011
    # v4.9.12: df_htf dibangun dari df_ent TERKALIBRASI (dulu: PAXG mentah)
    assert abs(float(df_htf["Close"].iloc[-1]) - (raw_last + 7.0)) <= 0.011
    assert abs(float(df_htf["Close"].iloc[-1]) - raw_last) > 5.0  # bukan harga mentah


# ---------------- Klaim #2: handler coinbase di cabang SCALPING ----------------
def test_claim2_coinbase_handled_in_scalping():
    df = _paxg_df(n=30, base=90000.0)
    calls = []
    def fake_cb(symbol, gran, need, max_batches=2):
        calls.append((symbol, gran, need))
        return df
    src = {"name": "coinbase_btc", "type": "coinbase", "symbol": "BTC-USD", "multiplier": 1.0, "offset": 0.0}
    with patch.object(bot, "fetch_coinbase", side_effect=fake_cb), \
         patch.object(bot, "sanitize_and_drop_unclosed", side_effect=_fake_sanitize):
        df_htf, df_ent = bot._fetch_from_src(src, "BTCUSD", "SCALPING", history=False, min_bars_override=10)
    assert len(calls) == 1  # dulu: tidak pernah dipanggil -> jatuh ke yfinance
    assert df_ent is not None and df_htf is not None  # dulu: (None, None)


# ---------------- Klaim #3: pesan manual jujur soal ledger 1 SL + 1 TP2 ----------------
def _sig():
    return {
        "instrument": "XAUUSD", "mode": "SWING", "direction": "BUY",
        "bar_ts": "2026-12-11T09:00:00Z", "score": 84, "setup": "trend",
        "regime": "TREND", "entry": 3700.0, "sl": 3690.0,
        "tp1": 3710.0, "tp2": 3720.0, "tp3": 3730.0,
        "lot": 0.01, "risk_warn": False, "risk_usd": 10.0,
        "adx": 25.0, "rsi": 56.0, "source": "paxg_test",
    }


def test_claim3_manual_message_is_honest_about_ledger():
    msg = bot.format_signal_message(_sig())
    assert "1 SL + 1 TP2" in msg
    assert "TIDAK tercermin di statistik bot" in msg  # peringatan divergence PnL
    assert "Opsi BE+ manual: jika sentuh TP1" not in msg  # saran kontradiktif dihapus
    with patch.object(bot, "EXIT_STYLE", "staged"):
        msg_staged = bot.format_signal_message(_sig())
    assert "Opsi BE+ manual: jika sentuh TP1" in msg_staged  # staged: paritas dgn monitor


# ---------------- Klaim #4: umur retry dari bar close ----------------
def _retry_conn():
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE signals (id INTEGER PRIMARY KEY, ts TEXT, bar_ts TEXT, instrument TEXT, "
        "mode TEXT, message TEXT, signal_id TEXT, entry REAL, sl REAL, direction TEXT, notified INTEGER DEFAULT 0)"
    )
    return conn


def test_claim4_retry_age_from_bar_close_not_exec_ts():
    conn = _retry_conn()
    now = bot.now_utc()
    # Skenario audit: cron telat -> ts baru (5 mnt lalu), tapi bar tutup 100 mnt lalu.
    # Umur valid SCALPING 18 mnt -> HARUS expired (dulu: lolos karena age diukur dari ts).
    conn.execute(
        "INSERT INTO signals(ts,bar_ts,instrument,mode,message,notified) VALUES(?,?,?,?,?,0)",
        ((now - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ"),
         (now - timedelta(minutes=100)).strftime("%Y-%m-%dT%H:%M:%SZ"),
         "XAUUSD", "SCALPING", "msg"),
    )
    with patch.object(bot, "TELEGRAM_BOT_TOKEN", "t"), patch.object(bot, "TELEGRAM_CHAT_ID", "c"), \
         patch.object(bot, "_notify_all", return_value=(True, False)) as nf:
        bot.retry_pending_notifications(conn)
    nf.assert_not_called()
    assert conn.execute("SELECT notified FROM signals WHERE id=1").fetchone()[0] == -1


def test_claim4_retry_fresh_bar_close_survives_old_exec_ts():
    conn = _retry_conn()
    now = bot.now_utc()
    # Bar tutup 5 mnt lalu (segar), eksekusi script telat 40 mnt lalu (ts tua).
    # Dulu: age dari ts = 40 mnt > 30 -> expired padahal sinyal segar.
    conn.execute(
        "INSERT INTO signals(ts,bar_ts,instrument,mode,message,notified) VALUES(?,?,?,?,?,0)",
        ((now - timedelta(minutes=40)).strftime("%Y-%m-%dT%H:%M:%SZ"),
         (now - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ"),
         "XAUUSD", "SWING", "msg"),
    )
    conn.execute("UPDATE signals SET entry=100, sl=95, direction='BUY'")
    with patch.object(bot, "TELEGRAM_BOT_TOKEN", "t"), patch.object(bot, "TELEGRAM_CHAT_ID", "c"), \
         patch.object(bot, "_notify_all", return_value=(True, False)) as nf, \
         patch.object(bot, "fetch_live_microstructure", return_value={"price": 100.0}), \
         patch.object(bot, "news_blackout", return_value=False), \
         patch.object(bot, "rollover_blackout", return_value=False):
        bot.retry_pending_notifications(conn)
    nf.assert_called_once()
    assert conn.execute("SELECT notified FROM signals WHERE id=1").fetchone()[0] == 1


# ---------------- Klaim #5: entri stale 30m ----------------
def test_claim5_stale_max_min_has_30m():
    assert bot.GLOBAL["stale_max_min"].get("30m") == 90


# ---------------- Klaim #6: briefing INTRADAY sinkron (4h -> 30m) ----------------
def test_claim6_briefing_intraday_label_matches_live_tf():
    assert bot.XAU_5LAYER_STYLES["INTRADAY"] == {"htf": "H4", "ltf": "M30"}
    assert bot.TIMEFRAMES["INTRADAY"]["entry"] == "30m"


# ---------------- Klaim #7: drift guard berbasis mid ----------------
def test_claim7_mid_reference_prefers_payload_then_reconstructs():
    sig = _sig()
    sig["mid_entry"] = 3700.0
    assert bot._sig_mid_reference(sig, "XAUUSD") == 3700.0
    sig2 = _sig()
    sig2["spread_used"] = 0.35
    # BUY: entry = mid + spread/2 + slip -> mid = entry - (0.175 + 0.15)
    assert abs(bot._sig_mid_reference(sig2, "XAUUSD") - (3700.0 - 0.175 - 0.15)) < 1e-9
    sig3 = _sig()
    sig3.update({"direction": "SELL", "entry": 3700.0, "sl": 3710.0, "spread_used": 0.35})
    assert abs(bot._sig_mid_reference(sig3, "XAUUSD") - (3700.0 + 0.175 + 0.15)) < 1e-9


# ---------------- Klaim #8: breakdown penolakan per instrument:mode ----------------
def test_claim8_reject_detail_per_instrument_mode():
    old_rej, old_det, old_ctx = dict(bot._REJECTS), dict(bot._REJECTS_DETAIL), bot._REJECT_CTX
    try:
        bot._REJECTS.clear()
        bot._REJECTS_DETAIL.clear()
        bot._REJECT_CTX = ("", "")
        bot.note_reject("risk")  # tanpa ctx -> tidak masuk detail
        assert bot._REJECTS_DETAIL == {}
        bot._set_reject_ctx("XAUUSD", "SWING")
        bot.note_reject("risk")
        bot.note_reject("risk")
        assert bot._REJECTS_DETAIL["XAUUSD:SWING:risk"] == 2
        bot._set_reject_ctx("XAUUSD", "INTRADAY")
        bot.note_reject("choppy")
        assert bot._REJECTS_DETAIL["XAUUSD:INTRADAY:choppy"] == 1
        assert bot._REJECTS["risk"] == 3 and bot._REJECTS["choppy"] == 1  # total global tetap
    finally:
        bot._REJECTS.clear()
        bot._REJECTS.update(old_rej)
        bot._REJECTS_DETAIL.clear()
        bot._REJECTS_DETAIL.update(old_det)
        bot._REJECT_CTX = old_ctx


# ---------------- payload sinyal membawa mid_entry ----------------
def test_sig_payload_contract_mentions_mid_entry():
    import inspect
    src = inspect.getsource(bot.evaluate_signal)
    assert '"mid_entry"' in src
    run_live_src = inspect.getsource(bot.run_live)
    assert "_sig_mid_reference" in run_live_src
