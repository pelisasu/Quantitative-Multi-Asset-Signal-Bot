"""RN-094 — Mesin TSMOM H4 (SWING3): engine + resolusi exit pure.

Kontrak: sinyal HANYA saat tanda momentum 30 bar-H4 berbalik pada bar tertutup;
tanpa SL/TP (kolom 0); keluar saat tanda berbalik; 1R = 1xATR H4 saat entry.
"""
from __future__ import annotations

import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import compare_bot as cb  # noqa: E402

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)


def _h1_df(prices, start="2026-09-01 01:00", freq="1h"):
    closes = np.repeat(np.asarray(prices, dtype=float), 4)  # 4 bar H1 per bucket H4
    idx = pd.date_range(start, periods=len(closes), freq=freq, tz="UTC")
    o = np.roll(closes, 1)
    o[0] = closes[0]
    jitter = np.abs(np.diff(closes, prepend=closes[0])) * 0.25 + 0.5
    return pd.DataFrame({"o": o, "h": np.maximum(o, closes) + jitter,
                         "l": np.minimum(o, closes) - jitter, "c": closes}, index=idx)


# Naik stabil 30 bucket lalu satu bucket penutup di bawah referensi 30-bar:
# tanda momentum berbalik TEPAT di bucket H4 terakhir.
_RISE = [3700.0 + 10.0 * j for j in range(31)] + [3690.0]


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE signals(id INTEGER PRIMARY KEY, created_utc TEXT, mode TEXT,"
        " direction TEXT, status TEXT DEFAULT 'OPEN', result_r REAL, entry REAL,"
        " sl REAL, tp REAL, reason TEXT, atr REAL, closed_utc TEXT, entry_bar_utc TEXT)")
    conn.execute("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT)")
    conn.execute("CREATE TABLE bar_signals(mode TEXT, bar_ts TEXT)")
    return conn


def test_no_signal_when_momentum_stable():
    up = [3700.0 + 2.0 * j for j in range(120)]
    sig, why = cb.engine_tsmom_h4(_h1_df(up), _conn(), NOW)
    assert sig is None
    assert "stabil" in why


def test_signal_on_momentum_flip():
    conn = _conn()
    sig, why = cb.engine_tsmom_h4(_h1_df(_RISE), conn, NOW)
    assert sig is not None, why
    assert sig["mode"] == "SWING3" and sig["direction"] == "SELL"
    assert sig["sl"] == 0.0 and sig["tp"] == 0.0  # versi murni
    assert sig["atr"] > 0 and sig["entry_bar_utc"]


def test_bar_dedup_blocks_repeat():
    conn = _conn()
    sig1, _ = cb.engine_tsmom_h4(_h1_df(_RISE), conn, NOW)
    assert sig1 is not None
    sig2, why2 = cb.engine_tsmom_h4(_h1_df(_RISE), conn, NOW)
    assert sig2 is None and "dedup" in why2


def test_resolve_closes_on_momentum_reversal():
    # Seri penuh: turun 31 bucket -> naik 31 (flip BUY di bucket 31) -> turun 1
    # bucket (flip negatif lagi) — posisi BUY HARUS tertutup di flip kedua.
    full = ([3800.0 - 10.0 * j for j in range(31)]
            + [3850.0 + 10.0 * j for j in range(31)] + [3830.0])
    df_full = _h1_df(full)
    df_trunc = _h1_df(full[:32])  # berakhir di bucket flip pertama (BUY)
    conn = _conn()
    sig, _ = cb.engine_tsmom_h4(df_trunc, conn, NOW)
    assert sig is not None and sig["direction"] == "BUY"
    conn.execute(
        "INSERT INTO signals(created_utc, mode, direction, status, result_r, entry,"
        " sl, tp, reason, atr, entry_bar_utc) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (NOW.isoformat(), "SWING3", "BUY", "OPEN", None, float(sig["entry"]), 0.0, 0.0,
         "tes", 10.0, sig["entry_bar_utc"]))
    conn.commit()
    closed = cb.resolve_outcomes(conn, None, None, df_full, None)
    assert any(c["mode"] == "SWING3" for c in closed), closed
    row = conn.execute("SELECT status, result_r FROM signals WHERE mode='SWING3'").fetchone()
    assert row[0] == "CLOSED" and row[1] < 0  # BUY yang berbalik turun = rugi


def test_engine_rejects_short_data():
    sig, why = cb.engine_tsmom_h4(_h1_df([3700.0] * 20), _conn(), NOW)
    assert sig is None and "kurang" in why
