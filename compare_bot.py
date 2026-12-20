#!/usr/bin/env python3
"""COMPARE BOT — pebanding independen khusus XAUUSD (SCALPING / INTRADAY / SWING).

Filosofi (RN-043): sengaja memakai keluarga metode yang TIDAK dipakai bot utama
(skor komposit + walk-forward/Monte Carlo), agar hasil A/B antar keduanya
bermakna. Tiga mesin independen:

  SCALPING  — mean-reversion statistik: deviasi SMA48 dinormalisasi ATR + RSI(2) ekstrem,
              diblokir saat tren linreg signifikan (mean-rev dibunuh tren).
  INTRADAY  — breakout sesi: range London 07:00-10:00 UTC, entry ekspansi NY
              12:00-17:00 UTC, konfirmasi arah harga vs VWAP, 1x/hari/arahan.
  SWING     — trend-following Turtle: Donchian 55 hari, SL 2xATR20, target
              4xATR20, sekali/hari.

Sifat: keyless-friendly (TwelveData -> fallback yfinance GC=F), state sqlite
dipersist ke branch compare-state, sinyal + rekap harian ke Telegram dengan
prefiks [PEBANDING]. Bukan pengganti bot utama — instrumen A/B.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sqlite3
import sys
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
import numpy as np
import requests

BOT_ID = "compare-bot"
BOT_VERSION = "COMPARE v1.2-XAU"
DB_PATH = "compare_state.db"
TD_BASE = "https://api.twelvedata.com/time_series"
SYMBOL_TD = "XAU/USD"
SYMBOL_YF = "GC=F"

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")

SCALP_COOLDOWN_MIN = 45
Z_ENTRY = 2.2
# RN-089: grid IS/OOS (research/tune_weak.py, GC=F 15m 4.452 bar, biaya 0.15R)
# + validasi komite: plateau tetangga sehat (17.5/22.5/25 positif, bukan puncak
# sempit), stress biaya selamat s/d 0.20R (+2.05R, default mati di 0.20R),
# walk-forward bergulir 30d/10d 3/3 positif (+11.51R vs default 2/3 +5.75R).
# rsi2 20: OOS +4.03R (n=29) vs default +1.73R; SL/entry/gate tslope tak disentuh.
RSI2_BUY_MAX = 20.0
SLOPE_T_BLOCK = 2.5
SL_ATR_MULT_MR = 1.6
# RN-072: grid IS/OOS 162 kombinasi (research/tune_weak.py, GC=F 15m 4.557 bar,
# biaya 0.15R) — akar kelemahan meanrev adalah TP 1.3xATR memotong winner
# (RR 0.81 lawan SL 1.6xATR). TP 3.0xATR: IS +0.58R & OOS +5.75R (positif
# dua-duanya); full sample n=47 ΣR +6.33R PF 1.21 (dari −1.31R PF 0.94).
# Entry/SL/gate tslope TIDAK disentuh.
TP_ATR_MULT_MR = 3.0

# RN-059: breakout diparkir (replay 60d PF 0.50). RN-072: hidupkan kembali
# dgn filter tren EMA200 (entry hanya searah EMA200). Grid IS/OOS 54 kombinasi:
# EMA200 + TP 2.0R + SL 1.2xATR → IS +2.15R & OOS +6.05R (PF 1.88 OOS);
# full sample n=32 ΣR +8.20R PF 1.42 (dari +3.4R PF 1.11 tanpa filter).
# Tanpa filter EMA200 IS tetap −2.6R — filter inilah perbaikannya, bukan SL
# (SL 1.0 justru lebih buruk: IS −0.5R).
BREAKOUT_ENABLED = True
MEANREV_TSLOPE_GATE = True

LDN_START, LDN_END = 7, 10
NY_START, NY_END = 12, 17
RANGE_MIN_ATR = 0.5
SL_ATR_MULT_BO = 1.2
TP_R_MULT_BO = 2.0

DC_ENTRY = 55
DC_EXIT = 20
ATR_SWING = 20
SL_ATR_MULT_TU = 2.0
TP_ATR_MULT_TU = 4.0

DIGEST_UTC_HOUR = 21

# RN-052: varian bayangan "tslope" — ukur nilai filter tren tanpa mengubah
# sinyal live. Setiap sinyal live juga dicatat di shadow_signals bersama flag
# "aligned" (searah slope SMA48 atau tidak). Saat sinyal live ditutup:
#   aligned=1 -> hasil varian = hasil live (varian juga akan entry)
#   aligned=0 -> hasil varian = 0.0R  (varian akan skip fade melawan tren)
# Adopsi hanya bila n>=20 DAN ΣR varian > ΣR live pada set sinyal yang sama.
SHADOW_STRATEGY = "tslope"
SHADOW_V22 = "v22gates"   # RN-065: 2 gerbang terbaik Pine v2.2 pemilik
SHADOW_WIB = "wibsess"    # RN-066: gerbang sesi WIB 13:30-23:30 (Pine v2.3)
SHADOW_SMA_WIN = 48
SHADOW_SLOPE_LOOKBACK = 8
SHADOW_SLOPE_MIN_ATR = 0.10


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def send_telegram(text: str, retries: int = 3) -> bool:
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        logging.info("[tg] token/chat kosong — pesan tidak dikirim (mode uji)")
        return False
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    for attempt in range(retries):
        try:
            r = requests.post(
                url,
                data={"chat_id": TELEGRAM_CHAT_ID, "parse_mode": "HTML", "text": text},
                timeout=15,
            )
            if r.ok:
                return True
            time.sleep(1.5 * (attempt + 1))
        except Exception as exc:
            logging.warning(f"[tg] gagal kirim ({attempt + 1}/{retries}): {exc}")
            time.sleep(1.5 * (attempt + 1))
    return False


# ============================ INDIKATOR MURNI ============================

def atr_series(df: pd.DataFrame, n: int) -> pd.Series:
    prev_c = df["c"].shift(1)
    tr = pd.concat(
        [df["h"] - df["l"], (df["h"] - prev_c).abs(), (df["l"] - prev_c).abs()],
        axis=1,
    ).max(axis=1)
    return tr.rolling(n, min_periods=max(2, n // 2)).mean()


def rsi_series(closes: pd.Series, n: int) -> pd.Series:
    import numpy as np
    delta = closes.diff()
    gain = delta.clip(lower=0.0).ewm(alpha=1.0 / n, adjust=False).mean().to_numpy(float)
    loss = (-delta.clip(upper=0.0)).ewm(alpha=1.0 / n, adjust=False).mean().to_numpy(float)
    rsi = np.where(
        loss > 0,
        100.0 - 100.0 / (1.0 + gain / np.where(loss > 0, loss, 1.0)),
        np.where(gain > 0, 100.0, 50.0),
    )
    return pd.Series(rsi, index=closes.index)


def slope_tstat(closes: pd.Series, n: int) -> float:
    win = closes.iloc[-n:]
    if len(win) < n:
        return 0.0
    y = win.to_numpy(dtype=float)
    x = range(len(y))
    mx = sum(x) / len(x)
    my = y.mean()
    sxx = sum((xi - mx) ** 2 for xi in x)
    sxy = sum((xi - mx) * (yi - my) for xi, yi in zip(x, y))
    if sxx <= 0:
        return 0.0
    slope = sxy / sxx
    resid = [yi - (my + slope * (xi - mx)) for xi, yi in zip(x, y)]
    dof = len(y) - 2
    if dof <= 1:
        return 0.0
    s2 = sum(r * r for r in resid) / dof
    if s2 <= 0:
        return 99.0
    se = (s2 / sxx) ** 0.5
    return slope / se if se > 0 else 0.0


def sma_dev_atr(df: pd.DataFrame, win: int = 48) -> Tuple[float, float, float]:
    """Deviasi close dari SMA win-bar dalam satuan ATR14 — jangkar mean-reversion.

    v1.0 memakai proxy VWAP (RMS typical price): mengikuti harga terlalu rapat,
    std deviasinya bisa degenerate -> z meledak (insiden z=250, sinyal #1/#2).
    ATR tidak pernah degenerate (selalu >= noise bar), jadi skala z jujur.
    Return (dev_atr, sma, atr)."""
    close = float(df["c"].iloc[-1])
    sma = float(df["c"].rolling(win, min_periods=win // 2).mean().iloc[-1])
    atr = float(atr_series(df, 14).iloc[-1])
    if not atr or atr <= 0:
        return 0.0, sma, 0.0
    return (close - sma) / atr, sma, atr


# ============================ VARIAN BAYANGAN: TSLOPE ============================

def trend_slope_dir(df: pd.DataFrame, win: int = SHADOW_SMA_WIN,
                    lookback: int = SHADOW_SLOPE_LOOKBACK,
                    min_atr_frac: float = SHADOW_SLOPE_MIN_ATR) -> str:
    """Arah slope SMA win-bar: 'up' | 'down' | 'flat'.

    Hanya memakai bar yang sudah selesai (iloc[-1] dan iloc[-1-lookback]) —
    tanpa lookahead. Slope dinormalisasi ATR14 supaya ambang tidak bergantung
    skala harga; di bawah ambang dianggap 'flat' (filter tidak menilai apa-apa).
    """
    if len(df) < win + lookback + 2:
        return "flat"
    sma = df["c"].rolling(win, min_periods=win // 2).mean()
    delta = float(sma.iloc[-1] - sma.iloc[-1 - lookback])
    atr = float(atr_series(df, 14).iloc[-1])
    if not atr or atr <= 0:
        return "flat"
    if delta > min_atr_frac * atr:
        return "up"
    if delta < -min_atr_frac * atr:
        return "down"
    return "flat"


def trend_aligns(direction: str, trend: str) -> int:
    """1 bila arah trade searah (atau tren flat — varian tetap entry), 0 bila
    trade fade melawan slope (pola loss sinyal #3/#4 pada 2026-12-17)."""
    if trend == "flat":
        return 1
    if (direction == "BUY" and trend == "up") or (direction == "SELL" and trend == "down"):
        return 1
    return 0


# ============================ MESIN 1: MEAN-REVERSION ============================

def engine_meanrev(df: pd.DataFrame) -> Tuple[Optional[Dict[str, Any]], str]:
    if len(df) < 80:
        return None, "bar kurang"
    atr = float(atr_series(df, 14).iloc[-1])
    if not atr or atr <= 0:
        return None, "atr tidak valid"
    dev, sma, _ = sma_dev_atr(df)
    rsi2 = float(rsi_series(df["c"], 2).iloc[-1])
    t1h = slope_tstat(df["c"], 50)
    close = float(df["c"].iloc[-1])
    if abs(t1h) >= SLOPE_T_BLOCK:
        return None, f"tren signifikan t={t1h:+.1f} (mean-rev diblokir)"
    if dev <= -Z_ENTRY and rsi2 <= RSI2_BUY_MAX:
        sl = close - SL_ATR_MULT_MR * atr
        tp = close + TP_ATR_MULT_MR * atr
        return _sig("SCALPING", "BUY", close, sl, tp, atr,
                    f"dev={dev:+.1f} ATR, rsi2={rsi2:.0f}, t={t1h:+.1f} — overshoot bawah dari SMA48"), "ok"
    if dev >= Z_ENTRY and rsi2 >= 100.0 - RSI2_BUY_MAX:
        sl = close + SL_ATR_MULT_MR * atr
        tp = close - TP_ATR_MULT_MR * atr
        return _sig("SCALPING", "SELL", close, sl, tp, atr,
                    f"dev={dev:+.1f} ATR, rsi2={rsi2:.0f}, t={t1h:+.1f} — overshoot atas dari SMA48"), "ok"
    return None, f"dev={dev:+.1f} ATR, rsi2={rsi2:.0f}, t={t1h:+.1f}"


# ============================ MESIN 2: BREAKOUT SESI ============================

def london_range(df: pd.DataFrame, day) -> Optional[Tuple[float, float]]:
    win = df[(df.index >= pd.Timestamp(f"{day} {LDN_START:02d}:00", tz="UTC"))
             & (df.index < pd.Timestamp(f"{day} {LDN_END:02d}:00", tz="UTC"))]
    if len(win) < 8:
        return None
    return float(win["h"].max()), float(win["l"].min())


def engine_session_breakout(df: pd.DataFrame) -> Tuple[Optional[Dict[str, Any]], str]:
    if len(df) < 80:
        return None, "bar kurang"
    now = df.index[-1]
    day = now.strftime("%Y-%m-%d")
    hour = now.hour
    if not (NY_START <= hour < NY_END):
        return None, f"di luar jendela NY ({hour}:00 UTC)"
    rng = london_range(df, day)
    if not rng:
        return None, "range London belum lengkap"
    hi, lo = rng
    atr = float(atr_series(df, 14).iloc[-1])
    if not atr or atr <= 0:
        return None, "atr tidak valid"
    if (hi - lo) < RANGE_MIN_ATR * atr:
        return None, f"range London sempit ({hi - lo:.2f} < {RANGE_MIN_ATR}xATR)"
    close = float(df["c"].iloc[-1])
    # RN-072: filter tren EMA200 — breakout hanya searah tren besar (IS/OOS
    # positif dua-duanya; tanpa ini IS tetap negatif, lihat konstanta di atas).
    ema200 = float(df["c"].ewm(span=200, adjust=False).mean().iloc[-1])
    today_rows = df[df.index >= pd.Timestamp(f"{day} 00:00", tz="UTC")]
    if today_rows.empty:
        return None, "bar hari ini belum ada"
    day_open = float(today_rows["o"].iloc[0])
    prev = df.iloc[:-1]
    if close > hi and float(prev["c"].iloc[-1]) <= hi and close > day_open and close > ema200:
        sl = close - SL_ATR_MULT_BO * atr
        tp = close + TP_R_MULT_BO * (close - sl)
        return _sig("INTRADAY", "BUY", close, sl, tp, atr,
                    f"breakup London hi={hi:.2f}, open hari={day_open:.2f}, range={hi - lo:.2f}"), "ok"
    if close < lo and float(prev["c"].iloc[-1]) >= lo and close < day_open and close < ema200:
        sl = close + SL_ATR_MULT_BO * atr
        tp = close - TP_R_MULT_BO * (sl - close)
        return _sig("INTRADAY", "SELL", close, sl, tp, atr,
                    f"breakdown London lo={lo:.2f}, open hari={day_open:.2f}, range={hi - lo:.2f}"), "ok"
    return None, f"close={close:.2f} dalam range [{lo:.2f},{hi:.2f}]"


# ============================ MESIN 3: TURTLE ============================

def engine_turtle(df1d: pd.DataFrame) -> Tuple[Optional[Dict[str, Any]], str]:
    if len(df1d) < DC_ENTRY + 5:
        return None, f"bar harian kurang ({len(df1d)})"
    close = float(df1d["c"].iloc[-1])
    hi55 = float(df1d["h"].iloc[-(DC_ENTRY + 1):-1].max())
    lo55 = float(df1d["l"].iloc[-(DC_ENTRY + 1):-1].min())
    atr = float(atr_series(df1d, ATR_SWING).iloc[-1])
    if not atr or atr <= 0:
        return None, "atr tidak valid"
    prev = df1d["c"].iloc[:-1]
    if close > hi55 and float(prev.iloc[-1]) <= hi55:
        sl = close - SL_ATR_MULT_TU * atr
        tp = close + TP_ATR_MULT_TU * atr
        return _sig("SWING", "BUY", close, sl, tp, atr,
                    f"Donchian{DC_ENTRY} breakout hi={hi55:.2f} (exit sistematis: lo{DC_EXIT})"), "ok"
    if close < lo55 and float(prev.iloc[-1]) >= lo55:
        sl = close + SL_ATR_MULT_TU * atr
        tp = close - TP_ATR_MULT_TU * atr
        return _sig("SWING", "SELL", close, sl, tp, atr,
                    f"Donchian{DC_ENTRY} breakdown lo={lo55:.2f} (exit sistematis: hi{DC_EXIT})"), "ok"
    return None, f"close={close:.2f} di dalam kanal [{lo55:.2f},{hi55:.2f}]"


def _sig(mode: str, direction: str, entry: float, sl: float, tp: float,
         atr: float, reason: str) -> Dict[str, Any]:
    risk = abs(entry - sl)
    rr = abs(tp - entry) / risk if risk > 0 else 0.0
    return {
        "mode": mode, "direction": direction, "entry": round(entry, 2),
        "sl": round(sl, 2), "tp": round(tp, 2), "atr": round(atr, 2),
        "rr": round(rr, 2), "reason": reason,
    }


# ============================ STATE (SQLITE) ============================

def _ensure_column(conn: sqlite3.Connection, table: str, col: str, decl: str) -> None:
    """RN-069: kolom opsional ditambah di titik pakai — DB lama, self-test
    in-memory, dan tabel uji tanpa kolom tetap jalan tanpa migrasi manual."""
    cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if col not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
        conn.commit()


def db_connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=30.0)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS signals("
        "id INTEGER PRIMARY KEY AUTOINCREMENT,"
        "created_utc TEXT NOT NULL, mode TEXT NOT NULL, direction TEXT NOT NULL,"
        "entry REAL NOT NULL, sl REAL NOT NULL, tp REAL NOT NULL, atr REAL,"
        "rr REAL, reason TEXT, status TEXT NOT NULL DEFAULT 'OPEN',"
        "result_r REAL, closed_utc TEXT, note TEXT, entry_bar_utc TEXT)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)"
    )
    # RN-052: varian bayangan tslope — statistik A/B internal, tidak dikirim
    # sebagai sinyal. live_id UNIQUE menjamin tepat 1 baris per sinyal live.
    conn.execute(
        "CREATE TABLE IF NOT EXISTS shadow_signals("
        "id INTEGER PRIMARY KEY AUTOINCREMENT,"
        "live_id INTEGER NOT NULL UNIQUE,"
        "created_utc TEXT NOT NULL, strategy TEXT NOT NULL,"
        "mode TEXT NOT NULL, direction TEXT NOT NULL,"
        "entry REAL, sl REAL, tp REAL,"
        "aligned INTEGER NOT NULL,"
        "status TEXT NOT NULL DEFAULT 'OPEN',"
        "result_r REAL, live_r REAL, closed_utc TEXT)"
    )
    # v1.2: watermark notif hasil sinyal instan (0 = belum dikirim ke Telegram).
    scol = {r[1] for r in conn.execute("PRAGMA table_info(signals)").fetchall()}
    if "notified" not in scol:
        conn.execute("ALTER TABLE signals ADD COLUMN notified INTEGER DEFAULT 0")
    # RN-069: anchor bar entry (timestamp bar silang dari engine) supaya
    # resolve_outcomes memindai exit mulai bar PERTAMA setelah entry —
    # bukan bar pertama setelah created_utc (run bisa terjadi 1-3 bar
    # setelah silang).
    if "entry_bar_utc" not in scol:
        conn.execute("ALTER TABLE signals ADD COLUMN entry_bar_utc TEXT")
    conn.commit()
    return conn


def dedup_ok(conn: sqlite3.Connection, mode: str, direction: str, now: datetime) -> Tuple[bool, str]:
    open_row = conn.execute(
        "SELECT COUNT(*) FROM signals WHERE mode=? AND status='OPEN'", (mode,)
    ).fetchone()[0]
    if open_row:
        return False, f"masih ada sinyal OPEN {mode}"
    if mode == "SCALPING":
        today = now.strftime("%Y-%m-%d")
        n_dir = conn.execute(
            "SELECT COUNT(*) FROM signals WHERE mode=? AND created_utc LIKE ? AND direction=?",
            (mode, f"{today}%", direction),
        ).fetchone()[0]
        if n_dir >= 3:
            return False, f"cap harian {mode} {direction} (3/hari, insiden spam z=250)"
        last = conn.execute(
            "SELECT created_utc FROM signals WHERE mode=? ORDER BY id DESC LIMIT 1", (mode,)
        ).fetchone()
        if last:
            lt = datetime.fromisoformat(last[0].replace("Z", "+00:00"))
            if (now - lt) < timedelta(minutes=SCALP_COOLDOWN_MIN):
                return False, f"cooldown {mode} ({SCALP_COOLDOWN_MIN}m)"
    else:
        today = now.strftime("%Y-%m-%d")
        n = conn.execute(
            "SELECT COUNT(*) FROM signals WHERE mode=? AND created_utc LIKE ? AND direction=?",
            (mode, f"{today}%", direction),
        ).fetchone()[0]
        if n:
            return False, f"{mode} {direction} sudah disinyal hari ini"
    return True, "ok"


def insert_signal(conn: sqlite3.Connection, s: Dict[str, Any], now: datetime) -> int:
    _ensure_column(conn, "signals", "entry_bar_utc", "TEXT")
    cur = conn.execute(
        "INSERT INTO signals(created_utc, mode, direction, entry, sl, tp, atr, rr, reason, entry_bar_utc)"
        " VALUES(?,?,?,?,?,?,?,?,?,?)",
        (
            now.strftime("%Y-%m-%dT%H:%M:%SZ"), s["mode"], s["direction"],
            s["entry"], s["sl"], s["tp"], s["atr"], s["rr"], s["reason"],
            s.get("entry_bar_utc"),
        ),
    )
    conn.commit()
    return int(cur.lastrowid)


def insert_shadow(conn: sqlite3.Connection, live_id: int, s: Dict[str, Any],
                  df: pd.DataFrame, now: datetime) -> int:
    """Catat varian bayangan tslope untuk sinyal live yang baru masuk.
    Tidak mengubah sinyal live sama sekali; INSERT OR IGNORE = idempoten."""
    trend = trend_slope_dir(df)
    aligned = trend_aligns(s["direction"], trend)
    conn.execute(
        "INSERT OR IGNORE INTO shadow_signals(live_id, created_utc, strategy,"
        " mode, direction, entry, sl, tp, aligned) VALUES(?,?,?,?,?,?,?,?,?)",
        (
            live_id, now.strftime("%Y-%m-%dT%H:%M:%SZ"), SHADOW_STRATEGY,
            s["mode"], s["direction"], s["entry"], s["sl"], s["tp"], aligned,
        ),
    )
    conn.commit()
    logging.info(f"[shadow] {SHADOW_STRATEGY} live=#{live_id} {s['mode']} "
                 f"{s['direction']} trend={trend} aligned={aligned}")
    return aligned


def _v22_chop_count(c: pd.Series, fast: Tuple[int, int], sig_span: int = 5,
                    window: int = 12) -> int:
    """Jumlah silang garis-MACD-cepat vs signal-EMA-nya dalam `window` bar
    tertutup terakhir (port jujur gerbang chopHardVeto Pine v2.2)."""
    line = c.ewm(span=fast[0], adjust=False).mean() - c.ewm(span=fast[1], adjust=False).mean()
    sig = line.ewm(span=sig_span, adjust=False).mean()
    up = (line <= sig) & (line.shift() > sig.shift()) | (line > sig) & (line.shift() <= sig.shift())
    return int(up.tail(window).sum())


def _v22_htf_health(df_htf: pd.DataFrame, slow: Tuple[int, int], sig_span: int = 9) -> int:
    """Kesehatan slow-MACD HTF pada bar TERTUTUP sebelumnya (bar -2, mirror
    idiom non-repaint [1] Pine v2.2). Return +1 bull, -1 bear, 0 netral."""
    c = df_htf["c"]
    line = c.ewm(span=slow[0], adjust=False).mean() - c.ewm(span=slow[1], adjust=False).mean()
    sig = line.ewm(span=sig_span, adjust=False).mean()
    hist = line - sig
    i = len(c) - 2
    if i < 3:
        return 0
    bull = (line.iloc[i] > sig.iloc[i] and line.iloc[i] >= line.iloc[i - 1]
            and not (hist.iloc[i] < hist.iloc[i - 1] and hist.iloc[i - 1] < hist.iloc[i - 2]))
    bear = (line.iloc[i] < sig.iloc[i] and line.iloc[i] <= line.iloc[i - 1]
            and not (hist.iloc[i] > hist.iloc[i - 1] and hist.iloc[i - 1] > hist.iloc[i - 2]))
    return 1 if bull else (-1 if bear else 0)


def insert_shadow_v22(conn: sqlite3.Connection, live_id: int, s: Dict[str, Any],
                      df_own: Optional[pd.DataFrame], df_htf: Optional[pd.DataFrame],
                      now: datetime) -> Tuple[int, str]:
    """RN-065: varian bayangan 'v22gates' — menilai 2 gerbang terbaik Pine
    v2.2 pemilik TANPA menyentuh sinyal live:
    1. Chop veto: >=3 silang fast-vs-signal dalam 12 bar -> veto.
    2. HTF bias: SCALPING2 -> M15 slow (12,26,9); INTRADAY2 -> H1 slow
       (19,39,9); BUY wajib bull, SELL wajib bear (netral = lolos).
    aligned=1 berarti varian akan MENGIKUTI sinyal ini. SWING2 tidak dinilai
    (Pine v2.2: H4 standalone). Non-fatal dari sisi pemanggil."""
    mode = s["mode"]
    reasons: List[str] = []
    fast = {("SCALPING2"): DM3_FAST, ("SCALPING2F"): DMF_FAST}.get(mode, DM2_FAST)
    if df_own is not None and len(df_own) >= 30:
        n_chop = _v22_chop_count(df_own["c"], fast)
        if n_chop >= 3:
            reasons.append(f"chop({n_chop}x/12bar)")
    else:
        reasons.append("data-own-kurang")
    if df_htf is not None and len(df_htf) >= 40:
        slow = {"SCALPING2": (12, 26), "SCALPING2F": (13, 34)}.get(mode, (19, 39))
        health = _v22_htf_health(df_htf, slow)
        want = 1 if s["direction"] == "BUY" else -1
        if health != 0 and health != want:
            reasons.append(f"htf-{'bear' if health < 0 else 'bull'}-vs-{s['direction']}")
    aligned = 0 if reasons else 1
    conn.execute(
        "INSERT OR IGNORE INTO shadow_signals(live_id, created_utc, strategy,"
        " mode, direction, entry, sl, tp, aligned) VALUES(?,?,?,?,?,?,?,?,?)",
        (
            live_id, now.strftime("%Y-%m-%dT%H:%M:%SZ"), SHADOW_V22,
            mode, s["direction"], s["entry"], s["sl"], s["tp"], aligned,
        ),
    )
    conn.commit()
    logging.info(f"[shadow] {SHADOW_V22} live=#{live_id} {mode} {s['direction']} "
                 f"aligned={aligned} ({'; '.join(reasons) if reasons else 'lolos'})")
    return aligned, ("; ".join(reasons) if reasons else "lolos")


def insert_shadow_wib(conn: sqlite3.Connection, live_id: int, s: Dict[str, Any],
                      now: datetime) -> Tuple[int, str]:
    """RN-066: varian bayangan 'wibsess' — gerbang sesi WIB 13:30-23:30
    (Pine v2.3 pemilik, input.session "1330-2330" Asia/Jakarta). aligned=1
    hanya bila sinyal lahir di dalam sesi aktif; di luar sesi = skip.
    Posisi tetap dikelola 24 jam (sesuai v2.3). Waktu acuan = waktu sinyal
    live tercatat (bar close)."""
    wib = now.astimezone(timezone(timedelta(hours=7)))
    minutes = wib.hour * 60 + wib.minute
    in_sess = (13 * 60 + 30) <= minutes < (23 * 60 + 30)
    aligned = 1 if in_sess else 0
    conn.execute(
        "INSERT OR IGNORE INTO shadow_signals(live_id, created_utc, strategy,"
        " mode, direction, entry, sl, tp, aligned) VALUES(?,?,?,?,?,?,?,?,?)",
        (
            live_id, now.strftime("%Y-%m-%dT%H:%M:%SZ"), SHADOW_WIB,
            s["mode"], s["direction"], s["entry"], s["sl"], s["tp"], aligned,
        ),
    )
    conn.commit()
    logging.info(f"[shadow] {SHADOW_WIB} live=#{live_id} {s['mode']} "
                 f"{s['direction']} aligned={aligned} (wib={wib.strftime('%H:%M')})")
    return aligned, ("dalam sesi" if in_sess else "luar sesi")


# ==================== SHADOW 4: V40GATES (RN-068) ====================
# Port 2 ide terbaik dari dual_macd_mtf_v4_0_clean.py pemilik (setelah bedah
# forensik: v4.0 gagal 2/7 unit test sendiri — bias arah mf-vs-ms terbalik di
# tren stabil karena MACD pasangan span panjang bernilai LEBIH BESAR di tren
# linear, dan replay WFO data nyata M5 rugi IS -152.75 / OOS -59.15). Yang
# diambil hanya ide yang tidak tercemar bug: (1) veto EXTENDED_CROSSOVER —
# silang dgn |mf-ms| terlalu ekstrem ditiadakan (ratio v4.0: penyebut = range
# macd_slow 20 bar); (2) veto SLOW_SLOPE_MISALIGNED — slope macd_slow wajib
# searah sinyal. EMA seed-SMA v4.0 TIDAK dipindah (mengubah angka engine
# terdokumentasi RN-060..064). Tidak mengubah sinyal live.
SHADOW_V40 = "v40gates"


# ==================== SHADOW 5: H1TREND (RN-071) ====================
# Riset RN-071 (replay GC=F 5m 60d + literatur MOP 2012 / HOP 2017): filter
# arah tren H1 (EMA8 vs EMA21, definisi dipatok a-priori) memperbaiki profil
# risiko Appel (PF 1.40→2.06, maxDD −22.6R→−10.5R, streak rugi 9→4, makin
# tahan biaya) tapi justru memangkas ΣR Fib (menang 1-2/6 fold paired) —
# bukti CAMPURAN → TIDAK boleh menyentuh sinyal live; dinilai sebagai A/B
# bayangan, keputusan adopsi di n>=20 per kontrak RN-052.
SHADOW_H1 = "h1trend"


def insert_shadow_h1(conn: sqlite3.Connection, live_id: int, s: Dict[str, Any],
                     df5: Optional[pd.DataFrame], now: datetime) -> Tuple[int, str]:
    """RN-071: varian bayangan 'h1trend' — aligned=1 hanya bila arah sinyal
    searah tren H1 (EMA8 > EMA21 = uptrend). Hanya menilai mesin M5
    (SCALPING2/SCALPING2F) tempat buktinya ada. Tren dihitung dari bar H1
    TERTUTUP (bar H1 berjalan dibuang) — sama seperti kontrak bar-close.
    Data kurang = ikut live (netral, tidak membiaskan A/B)."""
    mode = s["mode"]
    if mode not in ("SCALPING2", "SCALPING2F"):
        conn.execute(
            "INSERT OR IGNORE INTO shadow_signals(live_id, created_utc, strategy,"
            " mode, direction, entry, sl, tp, aligned) VALUES(?,?,?,?,?,?,?,?,1)",
            (
                live_id, now.strftime("%Y-%m-%dT%H:%M:%SZ"), SHADOW_H1,
                mode, s["direction"], s["entry"], s["sl"], s["tp"],
            ),
        )
        conn.commit()
        return 1, "bukan-M5 (ikut live)"
    if df5 is None or len(df5) < 300:
        h1 = None
    else:
        h1 = df5["c"].resample("1h", label="right", closed="right").last().dropna()
        if len(h1) and h1.index[-1] > pd.Timestamp(now):
            h1 = h1.iloc[:-1]
    if h1 is None or len(h1) < 25:
        aligned, why = 1, "data-h1-kurang (ikut live)"
    else:
        up = (h1.ewm(span=8, adjust=False).mean().iloc[-1]
              > h1.ewm(span=21, adjust=False).mean().iloc[-1])
        want_up = s["direction"] == "BUY"
        if up == want_up:
            aligned, why = 1, "searah tren H1"
        else:
            aligned, why = 0, ("tren H1 turun" if want_up else "tren H1 naik")
    conn.execute(
        "INSERT OR IGNORE INTO shadow_signals(live_id, created_utc, strategy,"
        " mode, direction, entry, sl, tp, aligned) VALUES(?,?,?,?,?,?,?,?,?)",
        (
            live_id, now.strftime("%Y-%m-%dT%H:%M:%SZ"), SHADOW_H1,
            mode, s["direction"], s["entry"], s["sl"], s["tp"], aligned,
        ),
    )
    conn.commit()
    logging.info(f"[shadow] {SHADOW_H1} live=#{live_id} {mode} {s['direction']} "
                 f"aligned={aligned} ({why})")
    return aligned, why
V40_MAX_SPREAD = {"M5": 2.80, "M15": 3.00}


def _v40_ratio(mf: pd.Series, ms: pd.Series, i: int, close: float) -> float:
    win = ms.iloc[max(0, i - 19):i + 1]
    ms_range = float(win.max() - win.min())
    denom = max(ms_range, abs(float(close)) * 2e-4, 1e-9)
    return abs(float(mf.iloc[i]) - float(ms.iloc[i])) / denom


def _v40_gate(mf: pd.Series, ms: pd.Series, i: int, close: float,
              direction: str, max_spread: float) -> List[str]:
    """2 veto v4.0 pada bar silang: EXTENDED (ratio terlalu ekstrem) +
    SLOW_SLOPE_MISALIGNED (slope ms wajib searah sinyal). Murni, tanpa efek."""
    reasons: List[str] = []
    ratio = _v40_ratio(mf, ms, i, close)
    if ratio > max_spread:
        reasons.append(f"extended({ratio:.2f}>{max_spread})")
    if direction == "BUY" and not (float(ms.iloc[i]) > float(ms.iloc[i - 1])):
        reasons.append("slope-slow-turun")
    if direction == "SELL" and not (float(ms.iloc[i]) < float(ms.iloc[i - 1])):
        reasons.append("slope-slow-naik")
    return reasons


def insert_shadow_v40(conn: sqlite3.Connection, live_id: int, s: Dict[str, Any],
                      df_own: Optional[pd.DataFrame], now: datetime) -> Tuple[int, str]:
    """Varian bayangan 'v40gates' (RN-068): menilai 2 veto v4.0 pada bar
    silang sinyal live TANPA mengubah sinyal. aligned=1 = varian mengikuti."""
    mode = s["mode"]
    lines = {"SCALPING2": _macd_lines_dm3, "SCALPING2F": _macd_lines_fib,
             "INTRADAY2": _macd_lines_dm2}.get(mode)
    if df_own is None or len(df_own) < 120 or lines is None:
        aligned = 1
        why = "data kurang (lolos)"
    else:
        c = df_own["c"]
        mf, ms = lines(c)
        i_last = len(c) - 1
        found = _scan_recent_cross(mf, ms, i_last - DM_CROSS_LOOKBACK + 1, i_last)
        if found is None:
            aligned, why = 1, "bar silang tak ditemukan (lolos)"
        else:
            i, bull = found
            direction = "BUY" if bull else "SELL"
            max_spread = V40_MAX_SPREAD.get("M5" if mode != "INTRADAY2" else "M15", 3.0)
            reasons = _v40_gate(mf, ms, i, float(c.iloc[i]), direction, max_spread)
            aligned = 0 if reasons else 1
            why = "; ".join(reasons) if reasons else "lolos"
    conn.execute(
        "INSERT OR IGNORE INTO shadow_signals(live_id, created_utc, strategy,"
        " mode, direction, entry, sl, tp, aligned) VALUES(?,?,?,?,?,?,?,?,?)",
        (
            live_id, now.strftime("%Y-%m-%dT%H:%M:%SZ"), SHADOW_V40,
            mode, s["direction"], s["entry"], s["sl"], s["tp"], aligned,
        ),
    )
    conn.commit()
    logging.info(f"[shadow] {SHADOW_V40} live=#{live_id} {mode} "
                 f"{s['direction']} aligned={aligned} ({why})")
    return aligned, why


def _close_shadow(conn: sqlite3.Connection, live_id: int, r: float, ts) -> None:
    """Tutup baris bayangan bersama sinyal live-nya. Varian aligned menerima
    hasil yang sama dengan live; varian counter-trend dianggap skip -> 0.0R.
    live_r selalu menyimpan hasil live agar ΣR pembanding adil.
    Non-fatal: kegagalan apa pun (termasuk DB tanpa tabel bayangan) tidak boleh
    mengganggu resolusi sinyal live."""
    try:
        rows = conn.execute(
            "SELECT aligned, status FROM shadow_signals WHERE live_id=?", (live_id,)
        ).fetchall()
        closed_ts = pd.Timestamp(ts).strftime("%Y-%m-%dT%H:%M:%SZ")
        for row in rows:
            if not row or row[1] != "OPEN":
                continue
            variant_r = float(r) if row[0] else 0.0
            conn.execute(
                "UPDATE shadow_signals SET status='CLOSED', result_r=?, live_r=?,"
                " closed_utc=? WHERE live_id=? AND aligned=?",
                (variant_r, float(r), closed_ts, live_id, row[0]),
            )
        conn.commit()
    except sqlite3.OperationalError as exc:
        logging.warning(f"[shadow] tutup bayangan dilewati (non-fatal): {exc}")


def shadow_stats(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    """Ringkasan A/B per strategi bayangan (hanya baris CLOSED):
    n = sampel, n_skip = fade yang akan di-skip varian,
    sum_variant = ΣR varian, sum_live = ΣR live pada set yang sama."""
    rows = conn.execute(
        "SELECT strategy, COUNT(*),"
        " SUM(CASE WHEN aligned=0 THEN 1 ELSE 0 END),"
        " COALESCE(SUM(result_r), 0.0), COALESCE(SUM(live_r), 0.0)"
        " FROM shadow_signals WHERE status='CLOSED' GROUP BY strategy"
    ).fetchall()
    return [
        {"strategy": s, "n": n, "n_skip": ns, "sum_variant": round(sv, 3),
         "sum_live": round(sl, 3)}
        for s, n, ns, sv, sl in rows
    ]


def resolve_outcomes(conn: sqlite3.Connection, df15: Optional[pd.DataFrame],
                     df1d: Optional[pd.DataFrame],
                     df1h: Optional[pd.DataFrame] = None,
                     df5: Optional[pd.DataFrame] = None) -> List[Dict[str, Any]]:
    """Tutup sinyal OPEN yang SL/TP tersentuh. Aturan jujur-konservatif: bila
    satu bar menyentuh SL dan TP sekaligus, SL dihitung lebih dulu.
    RN-060/061: SWING2 (dual MACD murni) di-resolve pada bar H4 — TANPA SL,
    TANPA TP: keluar HANYA saat cross-balik MACD (klarifikasi pemilik); 1R =
    1×ATR H4 saat entry (kolom atr). RN-064: SCALPING2 sama, pada bar M5."""
    _ensure_column(conn, "signals", "entry_bar_utc", "TEXT")
    closed: List[Dict[str, Any]] = []
    rows = conn.execute(
        "SELECT id, mode, entry, sl, tp, created_utc, direction, atr, entry_bar_utc "
        "FROM signals WHERE status='OPEN'").fetchall()
    for sid, mode, entry, sl, tp, created, direction, atr_entry, entry_bar in rows:
        if mode in ("SWING2", "INTRADAY2", "SCALPING2", "SCALPING2F", "SWING3"):
            if mode == "SWING2":
                if df1h is None:
                    continue
                bars2 = _h4_frame(df1h)
                mf2, ms2 = _macd_lines(bars2["c"])
            elif mode == "SWING3":
                if df1h is None:
                    continue
                bars2 = _h4_frame(df1h)
                mom2 = _tsmom_series(bars2["c"])
            elif mode in ("SCALPING2", "SCALPING2F"):
                if df5 is None:
                    continue
                bars2 = df5
                mf2, ms2 = (_macd_lines_dm3 if mode == "SCALPING2"
                            else _macd_lines_fib)(bars2["c"])
            else:
                if df15 is None:
                    continue
                bars2 = df15
                mf2, ms2 = _macd_lines_dm2(bars2["c"])
            # RN-069: pemindai exit wajib mulai dari bar PERTAMA setelah bar
            # silang entry (entry_bar_utc = timestamp bar silang dari engine;
            # +1 TF di sini mengarah ke bar berikutnya, aman untuk anchor
            # open maupun close). Versi lama memindai mulai bar setelah
            # created_utc DAN melewati bar pertamanya (sisa logika SL/TP
            # era RN-060) — pembalikan cepat 1-3 bar setelah entry tidak
            # pernah tertutup: posisi menggantung OPEN sampai cross
            # naik-turun berikutnya, melawan aturan murni "keluar saat
            # cross balik".
            tf_sec = {"SWING2": 14400, "INTRADAY2": 900,
                      "SCALPING2": 300, "SCALPING2F": 300, "SWING3": 14400}[mode]
            start = None
            if entry_bar:
                try:
                    start = (pd.Timestamp(entry_bar)
                             + pd.Timedelta(seconds=tf_sec))
                except Exception:
                    start = None
            if start is not None:
                after2 = bars2[bars2.index >= start]
            else:
                start = pd.Timestamp(created.replace("Z", "+00:00"))
                after2 = bars2[bars2.index > start]
            is_buy = direction == "BUY"
            risk = float(atr_entry) if atr_entry and atr_entry > 0 else 0.0
            for k, (ts, bar) in enumerate(after2.iterrows()):
                j = bars2.index.get_loc(ts)
                if mode == "SWING3":
                    dsign = 1.0 if is_buy else -1.0
                    rev = (float(mom2.iloc[j]) * dsign < 0
                           and float(mom2.iloc[j - 1]) * dsign > 0
                           and np.isfinite(float(mom2.iloc[j])))
                else:
                    rev = (float(mf2.iloc[j]) < float(ms2.iloc[j])
                           and float(mf2.iloc[j - 1]) >= float(ms2.iloc[j - 1])) if is_buy else \
                          (float(mf2.iloc[j]) > float(ms2.iloc[j])
                           and float(mf2.iloc[j - 1]) <= float(ms2.iloc[j - 1]))
                if rev:
                    px = float(bar["c"])
                    r = round(((px - entry) if is_buy else (entry - px)) / risk, 2) if risk > 0 else 0.0
                    _close(conn, sid, r, ts)
                    _close_shadow(conn, sid, r, ts)
                    closed.append({"id": sid, "mode": mode, "r": r})
                    break
            continue
        df = df1d if mode == "SWING" else df15
        if df is None:
            continue
        start = pd.Timestamp(created.replace("Z", "+00:00"))
        after = df[df.index > start]
        for ts, bar in after.iterrows():
            hit_sl = (bar["l"] <= sl) if sl < entry else (bar["h"] >= sl)
            hit_tp = (bar["h"] >= tp) if tp > entry else (bar["l"] <= tp)
            if hit_sl:
                _close(conn, sid, -1.0, ts)
                _close_shadow(conn, sid, -1.0, ts)
                closed.append({"id": sid, "mode": mode, "r": -1.0})
                break
            if hit_tp:
                r = abs(tp - entry) / abs(entry - sl) if abs(entry - sl) > 0 else 0.0
                r = round(r, 2)
                _close(conn, sid, r, ts)
                _close_shadow(conn, sid, r, ts)
                closed.append({"id": sid, "mode": mode, "r": r})
                break
    return closed


def _close(conn: sqlite3.Connection, sid: int, r: float, ts) -> None:
    conn.execute(
        "UPDATE signals SET status='CLOSED', result_r=?, closed_utc=? WHERE id=?",
        (r, pd.Timestamp(ts).strftime("%Y-%m-%dT%H:%M:%SZ"), sid),
    )
    conn.commit()


def notify_closed_signals(conn: sqlite3.Connection) -> int:
    """v1.2 (permintaan pemilik): notif instan hasil sinyal pebanding —
    🎯 TP TERCAPAI / ❌ SL TERSENTUH begitu resolve_outcomes menutup posisi,
    bukan menunggu rekap harian. Idempoten via kolom notified: kirim gagal
    tidak menandai baris, otomatis dicoba di run berikutnya."""
    rows = conn.execute(
        "SELECT id, mode, direction, entry, sl, tp, result_r, closed_utc "
        "FROM signals WHERE status='CLOSED' AND (notified=0 OR notified IS NULL) "
        "ORDER BY id LIMIT 10"
    ).fetchall()
    sent = 0
    for sid, mode, direction, entry, sl, tp, r, closed_utc in rows:
        arrow = "🟢" if direction == "BUY" else "🔴"
        pure = mode in ("SWING2", "INTRADAY2", "SCALPING2", "SCALPING2F")
        if pure:
            head = ("🎯 PROFIT — EXIT CROSS BALIK" if (r or 0) > 0
                    else "❌ RUGI — EXIT CROSS BALIK")
            price_line = (f"Entry: {entry:.2f} | Tanpa SL/TP — keluar saat "
                          f"cross balik MACD (1R = ATR entry)")
        elif (r or 0) > 0:
            head = "🎯 TP TERCAPAI"
            price_line = f"Entry: {entry:.2f} | SL: {sl:.2f} | TP: {tp:.2f}"
        else:
            head = "❌ SL TERSENTUH"
            price_line = f"Entry: {entry:.2f} | SL: {sl:.2f} | TP: {tp:.2f}"
        msg = (
            f"{head} <b>[PEBANDING] HASIL SINYAL</b> — XAUUSD {mode} {direction} #{sid}\n"
            f"{arrow} Hasil: <b>{r:+.2f}R</b> | Tutup: {closed_utc}\n"
            f"{price_line}\n"
            f"⚡ Hasil mesin pembanding (A/B) — bukan statistik bot utama."
        )
        if send_telegram(msg):
            conn.execute("UPDATE signals SET notified=1 WHERE id=?", (sid,))
            conn.commit()
            sent += 1
            logging.info(f"[notify] #{sid} {mode} {direction} {r:+.2f}R terkirim")
    return sent


# ============================ DATA ============================

def fetch_td(interval: str, size: int) -> Optional[pd.DataFrame]:
    key = os.getenv("TWELVEDATA_API_KEY", "")
    if not key:
        return None
    try:
        r = requests.get(TD_BASE, params={
            "symbol": SYMBOL_TD, "interval": interval, "outputsize": size,
            "timezone": "UTC", "apikey": key,
        }, timeout=18)
        if not r.ok:
            return None
        values = r.json().get("values")
        if not isinstance(values, list) or len(values) < 30:
            return None
        rows = [{
            "ts": pd.Timestamp(v["datetime"], tz="UTC"),
            "o": float(v["open"]), "h": float(v["high"]),
            "l": float(v["low"]), "c": float(v["close"]),
        } for v in values]
        df = pd.DataFrame(rows).set_index("ts").sort_index()
        return df[~df.index.duplicated(keep="last")]
    except Exception as exc:
        logging.warning(f"[td] gagal: {exc}")
        return None


def fetch_yf(interval: str, period: str) -> Optional[pd.DataFrame]:
    try:
        import yfinance as yf
        raw = yf.download(SYMBOL_YF, interval=interval, period=period,
                          progress=False, auto_adjust=False, threads=False)
        if raw is None or len(raw) < 30:
            return None
        if isinstance(raw.columns, pd.MultiIndex):
            raw.columns = raw.columns.get_level_values(0)
        df = pd.DataFrame({
            "o": raw["Open"].astype(float), "h": raw["High"].astype(float),
            "l": raw["Low"].astype(float), "c": raw["Close"].astype(float),
        })
        idx = pd.to_datetime(raw.index)
        df.index = idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")
        return df.dropna()
    except Exception as exc:
        logging.warning(f"[yf] gagal: {exc}")
        return None


def get_bars(interval: str, size: int, yf_iv: str, yf_period: str) -> Tuple[Optional[pd.DataFrame], str]:
    df = fetch_td(interval, size)
    if df is not None:
        return df, "twelvedata"
    df = fetch_yf(yf_iv, yf_period)
    if df is not None:
        return df, "yfinance(GC=F)"
    return None, "semua sumber gagal"


# ============================ TELEGRAM FORMAT ============================

# ============================ MESIN 4: DUAL MACD (RN-060/061) ============================
# Preset pemilik (dual_macd_pure). Replay 2y (RN-060, dgn SL): scalping M5
# PF 0.72 & intraday M15 PF 0.61 GAGAL. RN-061 — klarifikasi pemilik: versi
# MURNI tanpa SL & tanpa TP, keluar HANYA saat cross-balik MACD. Replay
# murni 2y H4: n=15, WR 73%, ΣR +29.81R, PF 3.81 (worst −4.86R) — jauh
# lebih kuat dari varian SL (PF 1.86): SL memotong momen momentum.
# Asumsi jujur: spread_ratio di file tak didefinisikan → |fast−slow|/ATR14.
# Satuan R: 1R = 1×ATR H4 saat entry (buku, bukan SL). Konsekuensi jujur:
# tanpa SL, kerugian 1 OP TIDAK TERBATAS hingga cross balik — karena itu
# mesin ini HANYA di bot pembanding A/B, tidak pernah menyentuh uang nyata.
DM_FAST = (8, 21)
DM_SLOW = (12, 26)
DM_COOL_BARS = 6          # bar H4
DM_MIN_SPREAD = 0.06      # |fast-slow|/ATR14


def _h4_frame(df1h: pd.DataFrame) -> pd.DataFrame:
    return df1h.resample("4h", label="right", closed="right").agg(
        {"o": "first", "h": "max", "l": "min", "c": "last"}).dropna()


def _macd_lines(c: pd.Series) -> Tuple[pd.Series, pd.Series]:
    mf = c.ewm(span=DM_FAST[0], adjust=False).mean() - c.ewm(span=DM_FAST[1], adjust=False).mean()
    ms = c.ewm(span=DM_SLOW[0], adjust=False).mean() - c.ewm(span=DM_SLOW[1], adjust=False).mean()
    return mf, ms


# ============================ MESIN 5: DUAL MACD M15 (RN-062) ============================
# Hasil racik grid 32 kombinasi IS/OOS (RN-062): resep intraday terkuat yang
# positif di DUA-duanya: fast (8,21), slow (19,39) — IS +7.0R PF 1.57,
# OOS +9.2R PF 2.18 (n 13/11). Slow lebih lambat memangkas whipsaw.
# Versi murni sama dgn SWING2: tanpa SL/TP, keluar saat cross balik;
# 1R = 1×ATR M15 di entry. Eksperimen A/B, tanpa uang nyata.
DM2_FAST = (8, 21)
DM2_SLOW = (19, 39)
DM2_COOL_BARS = 3         # bar M15
DM2_MIN_SPREAD = 0.08     # |fast-slow|/ATR14


def _macd_lines_dm2(c: pd.Series) -> Tuple[pd.Series, pd.Series]:
    mf = c.ewm(span=DM2_FAST[0], adjust=False).mean() - c.ewm(span=DM2_FAST[1], adjust=False).mean()
    ms = c.ewm(span=DM2_SLOW[0], adjust=False).mean() - c.ewm(span=DM2_SLOW[1], adjust=False).mean()
    return mf, ms


def engine_dual_macd_m15(df15: pd.DataFrame, conn: Optional[sqlite3.Connection] = None,
                         now: Optional[datetime] = None) -> Tuple[Optional[Dict[str, Any]], str]:
    """Dual MACD M15 versi murni (RN-062): cross garis (8,21) vs (19,39) di
    close M15, tanpa SL/TP — keluar saat cross balik (resolve_outcomes).
    Filter: cooldown 3 bar-M15, chop |f-s|/ATR<0.08, re-entry searah diblok."""
    if df15 is None or len(df15) < 120:
        return None, f"bar M15 kurang ({0 if df15 is None else len(df15)})"
    mf, ms = _macd_lines_dm2(df15["c"])
    a = atr_series(df15, 14)
    i_last = len(df15) - 1
    found = _scan_recent_cross(mf, ms, i_last - DM_CROSS_LOOKBACK + 1, i_last)
    cf, cs = float(mf.iloc[i_last]), float(ms.iloc[i_last])
    if not found:
        return None, f"no crossover (f-s={cf - cs:+.3f})"
    i, bull = found
    direction = "BUY" if bull else "SELL"
    av = float(a.iloc[i]) if not np.isnan(a.iloc[i]) else 0.0
    if av <= 0:
        return None, "atr tidak valid"
    bar_ts = df15.index[i].isoformat()
    if _bar_already_signaled(conn, "INTRADAY2", bar_ts):
        return None, f"sudah disinyal (dedup bar {bar_ts})"
    if conn is not None and now is not None:
        last = conn.execute(
            "SELECT created_utc, direction FROM signals WHERE mode='INTRADAY2' "
            "ORDER BY id DESC LIMIT 1").fetchone()
        if last:
            lt = datetime.fromisoformat(last[0].replace("Z", "+00:00"))
            bars_since = (now - lt).total_seconds() / (15 * 60.0)
            if bars_since < DM2_COOL_BARS:
                return None, f"cooldown ({bars_since:.1f} M15 bar)"
            if last[1] == direction:
                return None, "re-entry searah diblok (max_reentries=1)"
    spread_now = abs(float(mf.iloc[i]) - float(ms.iloc[i]))
    if spread_now / av < DM2_MIN_SPREAD:
        return None, f"overlapping chop (ratio={spread_now / av:.3f})"
    _mark_bar_signaled(conn, "INTRADAY2", bar_ts)
    close = float(df15["c"].iloc[i])
    sig = _sig("INTRADAY2", direction, close, 0.0, 0.0, av,
               f"dual-macd M15 cross {'bull' if bull else 'bear'}, "
               f"spread={abs(cf - cs) / av:.2f} ATR, tanpa SL/TP "
               f"(keluar saat cross balik; 1R={av:.2f})")
    sig["entry_bar_utc"] = df15.index[i].isoformat()
    return sig, "ok"


# ==================== MESIN 6: DUAL MACD M5 SCALPING2 (RN-064) ====================
# Preset pemilik (JSON "M5_balanced", mode scalping): MACD cepat (6,17,5),
# MACD lambat (12,26,9), min_spread_ratio 0.10, cooldown 6 bar, re-entry
# searah diblok (max_reentries=1). Versi MURNI: tanpa SL/TP, keluar HANYA
# saat cross balik; 1R = 1×ATR M5 di entry. Catatan jujur replay 60d GC=F
# 5m (13.407 bar, sebelum dipasang): n=72, WR 49%, ΣR +32.95R, PF 1.48,
# worst −4.75R — positif tapi jauh di bawah SWING2 (PF 3.81); karena itu
# status tetap EKSPERIMEN A/B, bukan rekomendasi uang nyata. Parameter
# `signal` (5 vs 9) hanya tampilan histogram di MT5 — aturan silang
# dual_macd_pure memakai garis utama kedua MACD, jadi tidak mengubah sinyal.
DM3_FAST = (6, 17)
DM3_SLOW = (12, 26)
DM3_COOL_BARS = 6         # bar M5 (= 30 menit)
DM3_MIN_SPREAD = 0.10     # |fast-slow|/ATR14


def _macd_lines_dm3(c: pd.Series) -> Tuple[pd.Series, pd.Series]:
    mf = c.ewm(span=DM3_FAST[0], adjust=False).mean() - c.ewm(span=DM3_FAST[1], adjust=False).mean()
    ms = c.ewm(span=DM3_SLOW[0], adjust=False).mean() - c.ewm(span=DM3_SLOW[1], adjust=False).mean()
    return mf, ms


def engine_dual_macd_m5(df5: pd.DataFrame, conn: Optional[sqlite3.Connection] = None,
                        now: Optional[datetime] = None) -> Tuple[Optional[Dict[str, Any]], str]:
    """Dual MACD M5 versi murni (RN-064): cross garis (6,17) vs (12,26) di
    close M5, tanpa SL/TP — keluar saat cross balik (resolve_outcomes).
    Filter: cooldown 6 bar-M5, chop |f-s|/ATR<0.10, re-entry searah diblok."""
    if df5 is None or len(df5) < 120:
        return None, f"bar M5 kurang ({0 if df5 is None else len(df5)})"
    mf, ms = _macd_lines_dm3(df5["c"])
    a = atr_series(df5, 14)
    i_last = len(df5) - 1
    found = _scan_recent_cross(mf, ms, i_last - DM_CROSS_LOOKBACK + 1, i_last)
    cf, cs = float(mf.iloc[i_last]), float(ms.iloc[i_last])
    if not found:
        return None, f"no crossover (f-s={cf - cs:+.3f})"
    i, bull = found
    direction = "BUY" if bull else "SELL"
    av = float(a.iloc[i]) if not np.isnan(a.iloc[i]) else 0.0
    if av <= 0:
        return None, "atr tidak valid"
    bar_ts = df5.index[i].isoformat()
    if _bar_already_signaled(conn, "SCALPING2", bar_ts):
        return None, f"sudah disinyal (dedup bar {bar_ts})"
    if conn is not None and now is not None:
        last = conn.execute(
            "SELECT created_utc, direction FROM signals WHERE mode='SCALPING2' "
            "ORDER BY id DESC LIMIT 1").fetchone()
        if last:
            lt = datetime.fromisoformat(last[0].replace("Z", "+00:00"))
            bars_since = (now - lt).total_seconds() / (5 * 60.0)
            if bars_since < DM3_COOL_BARS:
                return None, f"cooldown ({bars_since:.1f} M5 bar)"
            if last[1] == direction:
                return None, "re-entry searah diblok (max_reentries=1)"
    spread_now = abs(float(mf.iloc[i]) - float(ms.iloc[i]))
    if spread_now / av < DM3_MIN_SPREAD:
        return None, f"overlapping chop (ratio={spread_now / av:.3f})"
    _mark_bar_signaled(conn, "SCALPING2", bar_ts)
    close = float(df5["c"].iloc[i])
    sig = _sig("SCALPING2", direction, close, 0.0, 0.0, av,
               f"dual-macd M5 cross {'bull' if bull else 'bear'}, "
               f"spread={abs(cf - cs) / av:.2f} ATR, tanpa SL/TP "
               f"(keluar saat cross balik; 1R={av:.2f})")
    sig["entry_bar_utc"] = df5.index[i].isoformat()
    return sig, "ok"


# ==================== MESIN 7: DUAL MACD M5 FIB (RN-066) ====================
# Preset "Fibonacci Gold" Pine v2.3 pemilik: fast (5,13,5), slow (13,34,8).
# Aturan MURNI sama persis dgn SCALPING2 (tanpa SL/TP, exit cross balik,
# 1R = ATR M5) — tujuannya ADU LANGSUNG Appel vs Fib pada data & aturan
# identik; sampel live yang memutuskan. Catatan jujur replay 60d GC=F 5m
# (13.417 bar, sebelum dipasang): Fib n=91 WR 66% ΣR +88.92R PF 2.11 —
# tapi worst −18.58R (satu posisi tanpa-SL lawan tren panjang); Appel
# n=72 WR 49% ΣR +32.92R PF 1.48 worst −4.75R. EKSPERIMEN A/B.
DMF_FAST = (5, 13)
DMF_SLOW = (13, 34)
DMF_COOL_BARS = 6         # bar M5 (= 30 menit)
DMF_MIN_SPREAD = 0.10     # |fast-slow|/ATR14


def _macd_lines_fib(c: pd.Series) -> Tuple[pd.Series, pd.Series]:
    mf = c.ewm(span=DMF_FAST[0], adjust=False).mean() - c.ewm(span=DMF_FAST[1], adjust=False).mean()
    ms = c.ewm(span=DMF_SLOW[0], adjust=False).mean() - c.ewm(span=DMF_SLOW[1], adjust=False).mean()
    return mf, ms


def engine_dual_macd_m5_fib(df5: pd.DataFrame, conn: Optional[sqlite3.Connection] = None,
                            now: Optional[datetime] = None) -> Tuple[Optional[Dict[str, Any]], str]:
    """Dual MACD M5 preset Fibonacci Gold (RN-066): cross garis (5,13) vs
    (13,34) di close M5, tanpa SL/TP — keluar saat cross balik. Filter:
    cooldown 6 bar-M5, chop |f-s|/ATR<0.10, re-entry searah diblok."""
    if df5 is None or len(df5) < 120:
        return None, f"bar M5 kurang ({0 if df5 is None else len(df5)})"
    mf, ms = _macd_lines_fib(df5["c"])
    a = atr_series(df5, 14)
    i_last = len(df5) - 1
    found = _scan_recent_cross(mf, ms, i_last - DM_CROSS_LOOKBACK + 1, i_last)
    cf, cs = float(mf.iloc[i_last]), float(ms.iloc[i_last])
    if not found:
        return None, f"no crossover (f-s={cf - cs:+.3f})"
    i, bull = found
    direction = "BUY" if bull else "SELL"
    av = float(a.iloc[i]) if not np.isnan(a.iloc[i]) else 0.0
    if av <= 0:
        return None, "atr tidak valid"
    bar_ts = df5.index[i].isoformat()
    if _bar_already_signaled(conn, "SCALPING2F", bar_ts):
        return None, f"sudah disinyal (dedup bar {bar_ts})"
    if conn is not None and now is not None:
        last = conn.execute(
            "SELECT created_utc, direction FROM signals WHERE mode='SCALPING2F' "
            "ORDER BY id DESC LIMIT 1").fetchone()
        if last:
            lt = datetime.fromisoformat(last[0].replace("Z", "+00:00"))
            bars_since = (now - lt).total_seconds() / (5 * 60.0)
            if bars_since < DMF_COOL_BARS:
                return None, f"cooldown ({bars_since:.1f} M5 bar)"
            if last[1] == direction:
                return None, "re-entry searah diblok (max_reentries=1)"
    spread_now = abs(float(mf.iloc[i]) - float(ms.iloc[i]))
    if spread_now / av < DMF_MIN_SPREAD:
        return None, f"overlapping chop (ratio={spread_now / av:.3f})"
    _mark_bar_signaled(conn, "SCALPING2F", bar_ts)
    close = float(df5["c"].iloc[i])
    sig = _sig("SCALPING2F", direction, close, 0.0, 0.0, av,
               f"dual-macd M5 FIB cross {'bull' if bull else 'bear'}, "
               f"spread={abs(cf - cs) / av:.2f} ATR, tanpa SL/TP "
               f"(keluar saat cross balik; 1R={av:.2f})")
    sig["entry_bar_utc"] = df5.index[i].isoformat()
    return sig, "ok"


DM_CROSS_LOOKBACK = 4     # bar tertutup terakhir yang discan (RN-063)


def _scan_recent_cross(mf: pd.Series, ms: pd.Series, i_from: int, i_to: int):
    """Silang paling baru dalam [i_from, i_to]; return (i, bull) atau None."""
    for i in range(i_to, i_from - 1, -1):
        pf, ps = float(mf.iloc[i - 1]), float(ms.iloc[i - 1])
        cf, cs = float(mf.iloc[i]), float(ms.iloc[i])
        if pf <= ps and cf > cs:
            return i, True
        if pf >= ps and cf < cs:
            return i, False
    return None


def _bar_already_signaled(conn: Optional[sqlite3.Connection], mode: str, bar_ts: str) -> bool:
    if conn is None:
        return False
    row = conn.execute("SELECT value FROM meta WHERE key=?",
                       (f"last_{mode}_bar",)).fetchone()
    return bool(row and row[0] == bar_ts)


def _mark_bar_signaled(conn: Optional[sqlite3.Connection], mode: str, bar_ts: str) -> None:
    if conn is None:
        return
    conn.execute(
        "INSERT INTO meta(key,value) VALUES(?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (f"last_{mode}_bar", bar_ts))
    conn.commit()


def engine_dual_macd(df1h: pd.DataFrame, conn: Optional[sqlite3.Connection] = None,
                     now: Optional[datetime] = None) -> Tuple[Optional[Dict[str, Any]], str]:
    """Crossover garis MACD cepat (8,21) vs lambat (12,26) pada H4 close.
    Versi murni pemilik (RN-061): TANPA SL, TANPA TP — posisi keluar HANYA
    saat cross balik (di-resolve di resolve_outcomes). Kolom sl/tp diisi 0
    (kompatibilitas skema DB); satuan R = 1×ATR H4 saat entry.
    Filter: cooldown 6 bar-H4, chop |f-s|/ATR<0.06, re-entry searah diblok."""
    if df1h is None or len(df1h) < 200:
        return None, f"bar H4 kurang ({0 if df1h is None else len(_h4_frame(df1h))})"
    h4 = _h4_frame(df1h)
    if len(h4) < 120:
        return None, f"bar H4 kurang ({len(h4)})"
    mf, ms = _macd_lines(h4["c"])
    a = atr_series(h4, 14)
    i_last = len(h4) - 1
    found = _scan_recent_cross(mf, ms, i_last - DM_CROSS_LOOKBACK + 1, i_last)
    cf, cs = float(mf.iloc[i_last]), float(ms.iloc[i_last])
    if not found:
        return None, f"no crossover (f-s={cf - cs:+.3f})"
    i, bull = found
    direction = "BUY" if bull else "SELL"
    av = float(a.iloc[i]) if not np.isnan(a.iloc[i]) else 0.0
    if av <= 0:
        return None, "atr tidak valid"
    bar_ts = h4.index[i].isoformat()
    if _bar_already_signaled(conn, "SWING2", bar_ts):
        return None, f"sudah disinyal (dedup bar {bar_ts})"
    if conn is not None and now is not None:
        last = conn.execute(
            "SELECT created_utc, direction FROM signals WHERE mode='SWING2' "
            "ORDER BY id DESC LIMIT 1").fetchone()
        if last:
            lt = datetime.fromisoformat(last[0].replace("Z", "+00:00"))
            bars_since = (now - lt).total_seconds() / (4 * 3600.0)
            if bars_since < DM_COOL_BARS:
                return None, f"cooldown ({bars_since:.1f} H4 bar)"
            if last[1] == direction:
                return None, "re-entry searah diblok (max_reentries=1)"
    spread_now = abs(float(mf.iloc[i]) - float(ms.iloc[i]))
    if spread_now / av < DM_MIN_SPREAD:
        return None, f"overlapping chop (ratio={spread_now / av:.3f})"
    _mark_bar_signaled(conn, "SWING2", bar_ts)
    close = float(h4["c"].iloc[i])
    sig = _sig("SWING2", direction, close, 0.0, 0.0, av,
               f"dual-macd H4 cross {'bull' if bull else 'bear'}, "
               f"spread={abs(cf - cs) / av:.2f} ATR, tanpa SL/TP "
               f"(keluar saat cross balik; 1R={av:.2f})")
    sig["entry_bar_utc"] = h4.index[i].isoformat()
    return sig, "ok"



# ============================ MESIN 8: TSMOM H4 (RN-094) ============================
# Kandidat insinyur yang LULUS semua gerbang riset (research/replay_tsmom.py):
# time-series momentum Moskowitz-Ooi-Pedersen (2012) — posisi = tanda momentum
# close/close[30]-1 pada H4; TANPA SL/TP, keluar HANYA saat tanda berbalik
# (keluarga ROC, bukan cross-EMA — tidak meniru mesin mana pun).
# Bukti: IS +39.5R / OOS +14.8R | plateau 27-36 sehat | tahan biaya s/d 0.40R
# (+17.1R) | walk-forward 16/19 fold positif (+87.7R) | n=125. 1R = 1xATR H4.
TSMOM_LOOKBACK = 30  # bar H4 (~5 hari)


def _tsmom_series(c: pd.Series, lookback: int = TSMOM_LOOKBACK) -> pd.Series:
    return c / c.shift(lookback) - 1.0


def engine_tsmom_h4(df1h: pd.DataFrame, conn: Optional[sqlite3.Connection] = None,
                    now: Optional[datetime] = None) -> Tuple[Optional[Dict[str, Any]], str]:
    """Sinyal saat tanda momentum H4 berbalik pada bar TERTUTUP terakhir.
    Versi murni pemilik-aris: tanpa SL/TP — keluar saat tanda berbalik
    (di-resolve di resolve_outcomes). 1R = 1xATR H4 saat entry."""
    if df1h is None or len(df1h) < 120:
        return None, f"bar H1 kurang ({0 if df1h is None else len(df1h)})"
    h4 = _h4_frame(df1h)
    if len(h4) < TSMOM_LOOKBACK + 2:
        return None, f"bar H4 kurang ({len(h4)})"
    mom = _tsmom_series(h4["c"])
    a = atr_series(h4, 14)
    i = len(h4) - 1
    m_now, m_prev = float(mom.iloc[i]), float(mom.iloc[i - 1])
    if not np.isfinite(m_now) or not np.isfinite(m_prev) or m_now == 0.0:
        return None, "momentum tidak valid"
    if np.sign(m_now) == np.sign(m_prev):
        return None, f"tanda momentum stabil ({m_now:+.4f})"
    direction = "BUY" if m_now > 0 else "SELL"
    av = float(a.iloc[i]) if not np.isnan(a.iloc[i]) else 0.0
    if av <= 0:
        return None, "atr tidak valid"
    bar_ts = h4.index[i].isoformat()
    if _bar_already_signaled(conn, "SWING3", bar_ts):
        return None, f"sudah disinyal (dedup bar {bar_ts})"
    _mark_bar_signaled(conn, "SWING3", bar_ts)
    close = float(h4["c"].iloc[i])
    sig = _sig("SWING3", direction, close, 0.0, 0.0, av,
               f"tsmom H4 {TSMOM_LOOKBACK}-bar berbalik {m_prev:+.4f} -> {m_now:+.4f}, "
               f"tanpa SL/TP (keluar saat tanda berbalik; 1R={av:.2f})")
    sig["entry_bar_utc"] = bar_ts
    return sig, "ok"


def fmt_signal(s: Dict[str, Any], sid: int) -> str:
    arrow = "🟢" if s["direction"] == "BUY" else "🔴"
    if s["mode"] in ("SWING2", "INTRADAY2", "SCALPING2", "SCALPING2F", "SWING3"):
        tf = {"SWING2": "H4", "INTRADAY2": "M15", "SCALPING2": "M5",
              "SCALPING2F": "M5", "SWING3": "H4"}[s["mode"]]
        return (
            f"🔵 <b>[PEBANDING] XAUUSD {s['mode']} — {ENGINE_NAMES[s['mode']]}</b>\n"
            f"{arrow} Arah: <b>{s['direction']}</b> (sinyal #{sid})\n"
            f"Entry: {s['entry']:.2f} | <b>Tanpa SL/TP</b> — keluar saat tanda/cross berbalik ({tf})\n"
            f"Satuan risiko: 1R = 1×ATR {tf} ({s['atr']:.2f}) | Kerugian tak terbatas sampai exit\n"
            f"Alasan: {s['reason']}\n"
            f"⚡ A/B vs bot utama — eksperimen, tanpa uang nyata."
        )
    return (
        f"🔵 <b>[PEBANDING] XAUUSD {s['mode']} — {ENGINE_NAMES[s['mode']]}</b>\n"
        f"{arrow} Arah: <b>{s['direction']}</b> (sinyal #{sid})\n"
        f"Entry: {s['entry']:.2f} | SL: {s['sl']:.2f} | TP: {s['tp']:.2f}\n"
        f"RR: {s['rr']:.2f} | ATR: {s['atr']:.2f}\n"
        f"Alasan: {s['reason']}\n"
        f"⚡ A/B vs bot utama — bukan pengganti. Eksekusi manual tetap di Anda."
    )


ENGINE_NAMES = {
    "SCALPING": "Mean-Reversion SMA/ATR",
    "INTRADAY": "Breakout Sesi London→NY",
    "SWING": "Turtle Donchian 55/20",
    "SWING2": "Dual MACD H4 (eksperimen RN-060)",
    "INTRADAY2": "Dual MACD M15 8,21/19,39 (eksperimen RN-062)",
    "SCALPING2": "Dual MACD M5 6,17/12,26 (eksperimen RN-064)",
    "SCALPING2F": "Dual MACD M5 FIB 5,13/13,34 (eksperimen RN-066)",
    "SWING3": "TSMOM H4 30-bar (eksperimen RN-094)",
}


def send_digest(conn: sqlite3.Connection) -> None:
    now = now_utc()
    day = now.strftime("%Y-%m-%d")
    rows = conn.execute(
        "SELECT mode, direction, status, result_r, entry, sl, tp, reason FROM signals"
        " WHERE created_utc LIKE ? ORDER BY id", (f"{day}%",)
    ).fetchall()
    if not rows:
        send_telegram(f"🔵 <b>[PEBANDING] Rekap {day}</b>\nBelum ada sinyal hari ini (semua mesin diam — bukan kerusakan).")
        return
    n = len(rows)
    wins = sum(1 for r in rows if r[2] == "CLOSED" and (r[3] or 0) > 0)
    losses = sum(1 for r in rows if r[2] == "CLOSED" and (r[3] or 0) <= 0)
    open_n = sum(1 for r in rows if r[2] == "OPEN")
    sum_r = sum((r[3] or 0.0) for r in rows if r[2] == "CLOSED")
    lines = [f"🔵 <b>[PEBANDING] Rekap {day}</b>",
             f"Sinyal: {n} (OPEN {open_n}, WIN {wins}, LOSS {losses})",
             f"Total R tertutup: {sum_r:+.2f}", ""]
    for mode, direction, status, r, entry, sl, tp, reason in rows:
        mark = {"OPEN": "⏳", "CLOSED": ("✅" if (r or 0) > 0 else "❌")}.get(status, "•")
        rtxt = f" R={r:+.2f}" if status == "CLOSED" else ""
        lines.append(f"{mark} {mode} {direction} entry={entry:.2f} sl={sl:.2f} tp={tp:.2f}{rtxt}")
    try:
        for st in shadow_stats(conn):
            lines.append(
                f"🧪 Bayangan {st['strategy']}: n={st['n']} (skip {st['n_skip']}) "
                f"ΣR varian {st['sum_variant']:+.2f} vs live {st['sum_live']:+.2f}"
                f"{' — kandidat adopsi' if st['n'] >= 20 and st['sum_variant'] > st['sum_live'] else ''}"
            )
    except Exception as exc:
        logging.warning(f"[digest] stat bayangan gagal (non-fatal): {exc}")
    send_telegram("\n".join(lines))


# ============================ MODE ============================

def _drop_forming(df: Optional[pd.DataFrame], tf_sec: int,
                  now: datetime) -> Optional[pd.DataFrame]:
    """RN-069: buang bar TERAKHIR bila belum tertutup (close > now). Sumber
    live (TwelveData/yfinance) bisa mengembalikan bar berjalan; cron berjalan
    di menit tengah-bar M5, jadi tanpa ini engine bisa menembak sinyal dari
    silang bar setengah jadi yang bisa batal saat tutup (repaint) — replay
    audit memakai bar tertutup saja."""
    if df is None or len(df) == 0:
        return df
    last_close = df.index[-1] + pd.Timedelta(seconds=tf_sec)
    if last_close > pd.Timestamp(now):
        return df.iloc[:-1]
    return df


def run_live() -> None:
    conn = db_connect()
    now = now_utc()
    df15, src15 = get_bars("15min", 400, "15m", "10d")
    df1d, src1d = get_bars("1day", 200, "1d", "1y")
    df1h, src1h = get_bars("60min", 700, "1h", "60d")
    df5, src5 = get_bars("5min", 800, "5m", "60d")
    df15 = _drop_forming(df15, 900, now)
    df1d = _drop_forming(df1d, 86400, now)
    df1h = _drop_forming(df1h, 3600, now)
    df5 = _drop_forming(df5, 300, now)
    if df15 is None or df1d is None:
        send_telegram(f"⚠️ <b>[PEBANDING] data gagal</b>\n15m={src15}; 1d={src1d} — cek run berikutnya.")
        logging.error(f"[data] 15m={src15} 1d={src1d}")
        return
    logging.info(f"[data] 1h={src1h} ({'ok' if df1h is not None else 'kosong — SWING2 skip'}); "
                 f"5m={src5} ({'ok' if df5 is not None else 'kosong — SCALPING2 skip'})")
    resolve_outcomes(conn, df15, df1d, df1h, df5)
    # v1.2: notif instan hasil sinyal yang baru saja tertutup; non-fatal.
    try:
        notify_closed_signals(conn)
    except Exception as exc:
        logging.warning(f"[notify] hasil gagal: {exc}")
    for engine, df in ((engine_meanrev, df15), (engine_session_breakout, df15), (engine_turtle, df1d),
                       (engine_dual_macd, df1h), (engine_dual_macd_m15, df15),
                       (engine_dual_macd_m5, df5), (engine_dual_macd_m5_fib, df5),
                       (engine_tsmom_h4, df1h)):
        if engine is engine_session_breakout and not BREAKOUT_ENABLED:
            logging.info("[engine] breakout diparkir (RN-059: PF 0.50 replay 60d)")
            continue
        if engine in (engine_dual_macd, engine_tsmom_h4) and df is None:
            logging.info("[engine] dual-macd/tsmom skip: data 1h kosong")
            continue
        if engine in (engine_dual_macd_m5, engine_dual_macd_m5_fib) and df is None:
            logging.info("[engine] dual-macd-m5 skip: data 5m kosong")
            continue
        try:
            if engine in (engine_dual_macd, engine_dual_macd_m15, engine_dual_macd_m5,
                          engine_dual_macd_m5_fib, engine_tsmom_h4):
                sig, why = engine(df, conn, now)
            else:
                sig, why = engine(df)
        except Exception as exc:
            logging.exception(f"[engine] {engine.__name__}: {exc}")
            continue
        if sig is None:
            logging.info(f"[engine] {engine.__name__}: tidak ada sinyal ({why})")
            continue
        if engine is engine_meanrev and MEANREV_TSLOPE_GATE:
            trend = trend_slope_dir(df)
            if trend_aligns(sig["direction"], trend) == 0:
                logging.info(f"[tslope] {sig['direction']} melawan tren {trend} diblok (RN-059)")
                continue
        ok, why2 = dedup_ok(conn, sig["mode"], sig["direction"], now)
        if not ok:
            logging.info(f"[dedup] {sig['mode']}: {why2}")
            continue
        sid = insert_signal(conn, sig, now)
        try:
            insert_shadow(conn, sid, sig, df, now)
        except Exception as exc:
            logging.warning(f"[shadow] gagal catat varian (non-fatal): {exc}")
        if sig["mode"] in ("SCALPING2", "INTRADAY2", "SCALPING2F"):
            try:
                own = df5 if sig["mode"] in ("SCALPING2", "SCALPING2F") else df15
                htf = df15 if sig["mode"] in ("SCALPING2", "SCALPING2F") else df1h
                insert_shadow_v22(conn, sid, sig, own, htf, now)
            except Exception as exc:
                logging.warning(f"[shadow-v22] gagal catat varian (non-fatal): {exc}")
            try:
                insert_shadow_wib(conn, sid, sig, now)
            except Exception as exc:
                logging.warning(f"[shadow-wib] gagal catat varian (non-fatal): {exc}")
            if sig["mode"] in ("SCALPING2", "INTRADAY2", "SCALPING2F"):
                try:
                    own = df5 if sig["mode"] in ("SCALPING2", "SCALPING2F") else df15
                    insert_shadow_v40(conn, sid, sig, own, now)
                except Exception as exc:
                    logging.warning(f"[shadow-v40] gagal catat varian (non-fatal): {exc}")
            if sig["mode"] in ("SCALPING2", "SCALPING2F"):
                try:
                    insert_shadow_h1(conn, sid, sig, df5, now)
                except Exception as exc:
                    logging.warning(f"[shadow-h1] gagal catat varian (non-fatal): {exc}")
        send_telegram(fmt_signal(sig, sid))
        logging.info(f"[signal] #{sid} {sig['mode']} {sig['direction']} ({why2})")
    if now.hour == DIGEST_UTC_HOUR and now.minute < 15:
        day = now.strftime("%Y-%m-%d")
        last = conn.execute("SELECT value FROM meta WHERE key='last_digest'").fetchone()
        if not last or last[0] != day:
            conn.execute("INSERT INTO meta(key,value) VALUES('last_digest',?) "
                         "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (day,))
            conn.commit()
            send_digest(conn)
    conn.close()


def run_selftest() -> int:
    results = []
    base = 3600.0
    idx15 = pd.date_range("2026-12-15 00:00", periods=120, freq="15min", tz="UTC")

    def flat_df(price, jitter=0.0, seed=7):
        import random
        rnd = random.Random(seed)
        rows = []
        p = price
        for ts in idx15:
            o = p
            h = o + 0.5 + rnd.random() * jitter
            l = o - 0.5 - rnd.random() * jitter
            p = o + rnd.uniform(-0.3, 0.3)
            rows.append({"ts": ts, "o": o, "h": h, "l": l, "c": p})
        return pd.DataFrame(rows).set_index("ts")

    df_trend_up = flat_df(base, seed=3)
    drift = [base + i * 2.0 for i in range(len(idx15))]
    df_trend_up["c"] = drift
    df_trend_up["o"] = [d - 1.0 for d in drift]
    df_trend_up["h"] = [d + 1.5 for d in drift]
    df_trend_up["l"] = [d - 1.5 for d in drift]

    sig, why = engine_meanrev(df_trend_up)
    results.append(("meanrev diblokir saat tren kuat", sig is None and "diblokir" in why))

    df_flat = flat_df(base, jitter=0.8, seed=11)
    sig2, why2 = engine_meanrev(df_flat)
    if sig2 is not None:
        consistent = (sig2["rr"] > 0) and (
            (sig2["direction"] == "BUY" and sig2["sl"] < sig2["entry"] < sig2["tp"])
            or (sig2["direction"] == "SELL" and sig2["tp"] < sig2["entry"] < sig2["sl"])
        )
        results.append(("meanrev di pasar datar: sinyal (bila ada) konsisten", consistent))
    else:
        results.append(("meanrev di pasar datar: tanpa sinyal, reason sehat", len(why2) > 0))

    df_bo = flat_df(base, jitter=0.2, seed=5).copy()
    df_bo.index = pd.date_range("2026-12-14 11:00", periods=120, freq="15min", tz="UTC")
    ldn = (df_bo.index >= "2026-12-15 07:00") & (df_bo.index < "2026-12-15 10:00")
    base_lo, base_hi = 3600.0, 3610.0
    df_bo.loc[ldn, "l"] = base_lo
    df_bo.loc[ldn, "h"] = base_hi
    df_bo.loc[ldn, "c"] = (base_lo + base_hi) / 2
    ny_mask = (df_bo.index >= "2026-12-15 12:00") & (df_bo.index < "2026-12-15 17:00")
    df_bo.loc[ny_mask, "c"] = 3608.0
    df_bo.loc[ny_mask, "o"] = 3608.0
    df_bo.loc[ny_mask, "h"] = 3609.0
    df_bo.loc[ny_mask, "l"] = 3607.0
    df_bo.iloc[-1, df_bo.columns.get_loc("c")] = base_hi + 2.0
    df_bo.iloc[-1, df_bo.columns.get_loc("h")] = base_hi + 3.0
    df_bo.iloc[-1, df_bo.columns.get_loc("l")] = base_hi + 1.0
    sig3, why3 = engine_session_breakout(df_bo)
    results.append(("breakout sesi BUY terpicu", sig3 is not None and sig3["direction"] == "BUY"))

    idx1d = pd.date_range("2026-06-01", periods=80, freq="D", tz="UTC")
    df1d = pd.DataFrame({
        "o": [3600.0] * 79 + [3680.0],
        "h": [3605.0] * 79 + [3690.0],
        "l": [3595.0] * 79 + [3675.0],
        "c": [3600.0] * 79 + [3685.0],
    }, index=idx1d)
    sig4, why4 = engine_turtle(df1d)
    results.append(("turtle breakout 55d terpicu", sig4 is not None and sig4["direction"] == "BUY"))

    results.append(("RN-072: breakout aktif dgn EMA200 + meanrev TP 3.0 ter-gate tslope",
                    BREAKOUT_ENABLED and MEANREV_TSLOPE_GATE))

    idx_h = pd.date_range("2026-10-01", periods=600, freq="1h", tz="UTC")
    base_h = [3600.0] * 597 + [3598.0, 3599.0, 3603.0]
    df_h = pd.DataFrame({
        "o": [b - 0.5 for b in base_h], "h": [b + 1.0 for b in base_h],
        "l": [b - 1.0 for b in base_h], "c": base_h,
    }, index=idx_h)
    sig5, why5 = engine_dual_macd(df_h)
    results.append(("dual-macd H4 terpicu BUY, murni tanpa SL/TP (RN-061)",
                    sig5 is not None and sig5["direction"] == "BUY"
                    and sig5["sl"] == 0.0 and sig5["tp"] == 0.0 and sig5["atr"] > 0))

    idx_m = pd.date_range("2026-12-14", periods=600, freq="15min", tz="UTC")
    base_m = [3600.0] * 597 + [3597.0, 3599.0, 3605.0]
    df_m = pd.DataFrame({
        "o": [b - 0.5 for b in base_m], "h": [b + 1.0 for b in base_m],
        "l": [b - 1.0 for b in base_m], "c": base_m,
    }, index=idx_m)
    sig6, why6 = engine_dual_macd_m15(df_m)
    results.append(("dual-macd M15 (8,21/19,39) terpicu BUY, tanpa SL/TP (RN-062)",
                    sig6 is not None and sig6["direction"] == "BUY"
                    and sig6["sl"] == 0.0 and sig6["tp"] == 0.0 and sig6["atr"] > 0))

    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE signals(id INTEGER PRIMARY KEY AUTOINCREMENT, created_utc TEXT,"
                 " mode TEXT, direction TEXT, entry REAL, sl REAL, tp REAL, atr REAL, rr REAL,"
                 " reason TEXT, status TEXT DEFAULT 'OPEN', result_r REAL, closed_utc TEXT, note TEXT)")
    conn.execute(
        "CREATE TABLE shadow_signals(id INTEGER PRIMARY KEY AUTOINCREMENT,"
        "live_id INTEGER NOT NULL UNIQUE, created_utc TEXT, strategy TEXT,"
        "mode TEXT, direction TEXT, entry REAL, sl REAL, tp REAL,"
        "aligned INTEGER, status TEXT DEFAULT 'OPEN', result_r REAL,"
        "live_r REAL, closed_utc TEXT)"
    )
    s = _sig("SCALPING", "BUY", 100.0, 98.0, 103.0, 1.25, "uji")
    sid = insert_signal(conn, s, now_utc())
    hits = resolve_outcomes(conn, pd.DataFrame({
        "o": [101.0], "h": [103.5], "l": [97.5], "c": [100.0]
    }, index=[pd.Timestamp(now_utc() + timedelta(hours=1))]), None)
    both = hits and hits[0]["r"] == -1.0
    results.append(("SL-first konservatif saat bar sentuh dua-duanya", bool(both)))
    results.append(("sinyal tertutup di DB", conn.execute(
        "SELECT status,result_r FROM signals WHERE id=?", (sid,)).fetchone()[0] == "CLOSED"))

    ok = True
    print(f"=== {BOT_VERSION} SELF-TEST ===")
    for name, passed in results:
        print(f"  {'PASS' if passed else 'FAIL'}: {name}")
        ok = ok and passed
    print(f"Hasil: {'SEMUA LULUS' if ok else 'ADA KEGAGALAN'}")
    return 0 if ok else 1


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="live", choices=["live", "self-test"])
    args = ap.parse_args()
    if args.mode == "self-test":
        sys.exit(run_selftest())
    run_live()


if __name__ == "__main__":
    main()
