"""Tes Revo Analyst — indikator kausal, struktur likuiditas, skor, dedup, format."""
from __future__ import annotations

import json
import os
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


def test_journal_maybe_append_records_even_if_send_failed():
    # ra1.2.3 (RN-090): jurnal OP tidak boleh bergantung infra notifikasi.
    ents = []
    res = _res_op()
    res["action"] = "OP"
    res["entry"], res["sl"], res["tp"], res["rr"] = 3700.0, 3720.0, 3670.0, 2.0
    state: dict = {}
    assert ra.journal_maybe_append(ents, res, "SELL-OP-2026122008", state) is True
    assert len(ents) == 1 and ents[0]["status"] == "OPEN"
    # key sama -> tidak dobel
    assert ra.journal_maybe_append(ents, res, "SELL-OP-2026122008", state) is False
    assert len(ents) == 1
    # key baru (bucket 4h berikut) -> dicatat
    assert ra.journal_maybe_append(ents, res, "SELL-OP-2026122012", state) is True
    assert len(ents) == 2


def test_journal_maybe_append_ignores_non_op_and_brief():
    ents: list = []
    state: dict = {}
    res = _res_op()
    res["action"] = "WAIT"
    assert ra.journal_maybe_append(ents, res, "SELL-WAIT-2026122008", state) is False
    assert ra.journal_maybe_append(ents, res, "", state) is False
    assert len(ents) == 0

# ---------------- 7. ra1.2.0: gerbang perlindungan, H4, drift, double-exposure ----------------
def _res_op():
    return {"action": "OP", "direction": "SELL", "entry": 3700.0, "sl": 3720.0,
            "tp": 3670.0, "rr": 2.0, "score": 70.0, "session": "London",
            "reasons": ["Bias D1 BEARISH"], "trigger": "SWEEP", "price": 3700.0,
            "bias": "BEARISH", "mom": "BEAR", "atr": 5.0}


def test_protection_gate_blocks_op_on_rollover():
    res = ra.apply_protection_gates(_res_op(), datetime(2026, 3, 4, 13, 0, tzinfo=timezone.utc),
                                    gates={"rollover": lambda n: True, "news": lambda n: False})
    assert res["action"] == "WAIT"
    assert any("GERBANG" in r for r in res["reasons"])


def test_protection_gate_pass_keeps_op_and_failopen():
    now = datetime(2026, 3, 4, 13, 0, tzinfo=timezone.utc)
    ok = ra.apply_protection_gates(_res_op(), now, gates={"rollover": lambda n: False,
                                                          "weekend": lambda n: False,
                                                          "news": lambda n: False})
    assert ok["action"] == "OP"
    def _boom(n):
        raise RuntimeError("jaringan mati")
    fo = ra.apply_protection_gates(_res_op(), now, gates={"news": _boom})
    assert fo["action"] == "OP"  # fail-open jujur, tidak palsu


def test_protection_gate_ignores_non_op():
    res = dict(_res_op(), action="NONE")
    assert ra.apply_protection_gates(res, None, gates={"rollover": lambda n: True})["action"] == "NONE"


def test_h4_gate_aligned_vs_opposing():
    d1, h4, h1 = _inputs()
    now = datetime(2026, 3, 4, 13, 0, tzinfo=timezone.utc)
    s_aligned = ra.analyze(d1, h4, h1, now)["score"]
    # h4 dibalik 180 derajat: struktur berlawanan dgn bias D1 -> harus terkena penalti
    h4_bad = h4.iloc[::-1].reset_index(drop=True)
    s_bad = ra.analyze(d1, h4_bad, h1, now)["score"]
    reasons = ra.analyze(d1, h4_bad, h1, now)["reasons"]
    assert s_bad < s_aligned or any("H4" in r for r in reasons)


def test_drift_stale_threshold():
    # 0.35 x ATR 5.0 = 1.75 -> ambang stale
    assert ra.drift_stale(3701.0, 3700.0, 5.0) is False   # 1.0 <= 1.75 -> masih segar
    assert ra.drift_stale(3704.0, 3700.0, 5.0) is True    # 4.0 > 1.75 -> basi
    assert ra.drift_stale(3700.0, 3700.0, 0.0) is False   # ATR tidak valid -> tidak stale


def test_bot_active_warning_fresh_and_stale(tmp_path):
    now = datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc)
    f = tmp_path / "latest_signals.json"
    f.write_text(json.dumps({"schema": "bot-signals-v1", "signals": [
        {"instrument": "XAUUSD", "direction": "SELL", "entry": 3695.0,
         "ts": "2026-12-14T08:00:00Z"}]}))
    w = ra.bot_active_warning(path=f, now=now)
    assert w and "XAUUSD" in w and "SELL" in w and "JANGAN" in w
    f2 = tmp_path / "old.json"
    f2.write_text(json.dumps({"signals": [{"instrument": "XAUUSD", "direction": "BUY",
                                           "entry": 1.0, "ts": "2026-12-10T08:00:00Z"}]}))
    assert ra.bot_active_warning(path=f2, now=now) is None
    assert ra.bot_active_warning(path=tmp_path / "none.json", now=now) is None
    f3 = tmp_path / "other.json"
    f3.write_text(json.dumps({"signals": [{"instrument": "BTCUSD", "direction": "SELL",
                                           "entry": 1.0, "ts": "2026-12-14T09:00:00Z"}]}))
    assert ra.bot_active_warning(path=f3, now=now) is None


def test_format_message_accepts_extra_warn():
    res = _res_op()
    msg = ra.format_message(res, "binance_paxg", datetime(2026, 3, 4, 13, 0, tzinfo=timezone.utc),
                            extra_warn="⚠️ Bot utama punya sinyal XAUUSD aktif")
    assert "BUKAN sinyal kalibrasi bot" in msg and "JANGAN buka" not in msg
    assert "Bot utama punya sinyal" in msg


def test_format_message_escapes_dynamic_lt_gt():
    # ra1.2.3 (RN-090): alasan dgn '<'/'>' mentah membuat parser HTML Telegram
    # menolak (HTTP 400) — semua pesan WAIT gagal terkirim & jurnal tak terisi.
    res = _res_op()
    res["reasons"] = ["R:R 0.04 < 1.5 — setup dilemahkan", "H4 melawan bias (close < EMA50 H4)"]
    res["bull_case"] = "BUY valid bila close > EMA50 H4"
    msg = ra.format_message(res, "binance_paxg", datetime(2026, 3, 4, 13, 0, tzinfo=timezone.utc))
    assert "< 1.5" not in msg and "&lt; 1.5" in msg
    assert "close < EMA50" not in msg and "&lt;" in msg
    assert "close &gt; EMA50" in msg


def test_analyst_cron_moved_to_closed_bar_minutes():
    p = os.path.join(os.path.dirname(ra.__file__), ".github", "workflows", "revo_analyst.yml")
    src = open(p, encoding="utf-8").read()
    # RN-044: cron 2,17,32,47 — tiap 15 menit, selalu tepat setelah bar H1/M15 tutup
    assert '"2,17,32,47 * * * *"' in src and '"13,43 * * * *"' not in src
    assert "latest_signals.json" in src  # fetch utk peringatan double-exposure

# ---------------- 8. ra1.2.1: gerbang TUNGGU tidak memblokir OP sah berikutnya ----------------
def test_gated_wait_does_not_block_later_op_same_bucket():
    """Audit eksternal sanity check: OP yang diturunkan ke TUNGGU oleh gerbang
    (news/rollover) mencatat key dgn action=WAIT; OP sah di cron berikutnya
    (bucket 4 jam sama) punya key dgn action=OP -> BEDA key -> tetap terkirim."""
    now1 = datetime(2026, 3, 4, 14, 2, tzinfo=timezone.utc)   # cron :02, gerbang aktif
    now2 = datetime(2026, 3, 4, 14, 32, tzinfo=timezone.utc)  # cron :32, gerbang buka
    assert pd.Timestamp(now1).floor("4h") == pd.Timestamp(now2).floor("4h")  # satu bucket 4 jam

    gated = ra.apply_protection_gates(_res_op(), now1, gates={"news": lambda n: True})
    assert gated["action"] == "WAIT"
    ok1, key_wait = ra.should_send(gated, now1, {})
    assert ok1 and key_wait
    state = {"last_key": key_wait}

    op_valid = _res_op()  # setup sama, gerbang sudah buka -> action tetap OP
    ok2, key_op = ra.should_send(op_valid, now2, state)
    assert ok2, "OP sah harus tetap terkirim setelah TUNGGU akibat gerbang"
    assert key_op != key_wait

    # anti-spam tetap bekerja: TUNGGU akibat gerbang berulang di bucket sama -> blokir
    ok3, _ = ra.should_send(gated, now2, state)
    assert not ok3


def test_gate_downgrade_never_journaled_as_op():
    """Hasil turunan gerbang (WAIT) tidak boleh dicatat ke jurnal sebagai OP —
    jurnal hanya mengukur action=OP murni (disiplin jujur pembanding)."""
    gated = ra.apply_protection_gates(_res_op(), datetime(2026, 3, 4, 14, 2, tzinfo=timezone.utc),
                                      gates={"weekend": lambda n: True})
    assert gated["action"] != "OP"  # main() hanya journal_append bila action == "OP"
