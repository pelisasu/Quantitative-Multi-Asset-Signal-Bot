"""
==============================================================================
AUTO TRADING SIGNAL BOT — FORENSIC-HARDENED QUANTITATIVE ENGINE
Versi berjalan selalu = konstanta BOT_VERSION di bagian CENTRAL CONFIG.
Instrumen : XAUUSD, NAS100
Mode      : SCALPING (1h HTF / 15m Entry), INTRADAY (4h HTF / 30m Entry), SWING (4h HTF / 1h Entry)
CLI       : --mode live | --mode backtest | --mode both | --mode check |
            --mode audit | --mode committee | --mode xau-brief | --mode self-test
==============================================================================
"""
from __future__ import annotations

import os
import re
import sys
import html
import json
from pathlib import Path
import time
import hashlib
import math
import random
import argparse
import sqlite3
import logging
import traceback
from decimal import Decimal, ROUND_FLOOR
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from typing import Dict, List, Tuple, Optional, Any, Callable

import requests

try:
    import numpy as np
    import pandas as pd
    HAS_DATA_LIBS = True
except Exception:
    HAS_DATA_LIBS = False
    np = None  # type: ignore
    pd = None  # type: ignore

try:
    import yfinance as yf
    HAS_YF = True
except Exception:
    HAS_YF = False
    yf = None  # type: ignore

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    HAS_MPL = True
except Exception:
    HAS_MPL = False
    plt = None  # type: ignore


# ==============================================================================
# CENTRAL CONFIG
# ==============================================================================
BOT_VERSION = "v4.9.24-XAU-NAS"
# v4.9.1: jurnal OP Pribadi (Revo Analyst) — dibaca audit utk laporan untung/rugi gabungan
ANALYST_JOURNAL_PATH = Path(__file__).resolve().parent / "analyst_journal.jsonl"

DB_PATH     = os.getenv("BOT_DB_PATH", "trading_signals_v4_2.db")
PARAMS_PATH = os.getenv("BOT_PARAMS_PATH", "calibrated_params_v4_2.json")
CHART_PATH  = os.getenv("BOT_CHART_PATH", "backtest_performance_v4_2.png")
COMMITTEE_PARAMS_PATH = os.getenv("BOT_COMMITTEE_PATH", "committee_params_v1.json")
LATEST_SIGNALS_PATH   = os.getenv("BOT_LATEST_SIGNALS_PATH", "latest_signals.json")

def _clean_secret(val: str) -> str:
    return val.strip().strip('"').strip("'").strip()


_raw_tg_token = _clean_secret(os.getenv("TELEGRAM_BOT_TOKEN", ""))
TELEGRAM_BOT_TOKEN  = re.sub(r"^bot(?=\d+:)", "", _raw_tg_token, flags=re.IGNORECASE)
TELEGRAM_CHAT_ID    = _clean_secret(os.getenv("TELEGRAM_CHAT_ID", ""))
DISCORD_WEBHOOK_URL = _clean_secret(os.getenv("DISCORD_WEBHOOK_URL", ""))
TWELVEDATA_API_KEY  = _clean_secret(os.getenv("TWELVEDATA_API_KEY", ""))

NY_TZ  = ZoneInfo("America/New_York")
LDN_TZ = ZoneInfo("Europe/London")

ACCOUNT = {
    # v4.9.2: saldo riil akun Headway $1.853.10 — TERVERIFIKASI dari screenshot MT5
    # pemilik akun 2026-12-14 (saldo $1.853.10, equity $1.875.03, margin level 1335%).
    # Di-override via env BOT_BALANCE / repo variable tanpa perlu ubah kode.
    "balance":              float(os.getenv("BOT_BALANCE", "1853.10")),
    "risk_pct_scalp":       float(os.getenv("BOT_RISK_SCALP", "0.50")),
    "risk_pct_swing":       float(os.getenv("BOT_RISK_SWING", "0.75")),
    # v4.9.9 (R-12): default SAMA dgn swing (0.75%) - tidak melonggarkan rem apa pun.
    # Usulan 0.65% dari mesin v5.0.0-XAU sudah DITOLAK (RN-008, hak pemilik).
    "risk_pct_intraday":    float(os.getenv("BOT_RISK_INTRADAY", "0.75")),
    "max_corr_bucket_risk": float(os.getenv("BOT_MAX_BUCKET_RISK", "1.15")),
    "max_total_heat_pct":   float(os.getenv("BOT_MAX_HEAT_PCT", "2.50")),
    "max_risk_overshoot":   float(os.getenv("BOT_MAX_RISK_OVERSHOOT", "1.50")),
}

CALIBRATE_INTERVAL_H = float(os.getenv("BOT_CALIBRATE_INTERVAL_H", "24.0"))
EXIT_STYLE           = os.getenv("BOT_EXIT_STYLE", "manual").strip().lower()
# v4.9.7 (audit #6 #8): flag = kill-switch, BUKAN gerbang kelayakan. Kelayakan
# instrumen/mode diputuskan kalibrasi (WF+MC+stress) di calibrated_params.
# Status: kelayakan instrumen/mode diputuskan kalibrasi (PRELIMINER bila n kecil
# diumumkan jujur). Matikan kapan pun via env BOT_ENABLE_SCALPING=0.
ENABLE_SCALPING      = os.getenv("BOT_ENABLE_SCALPING", "1") == "1"
# v4.9.9 (R-12): kill-switch mode INTRADAY (4h HTF -> 30m entry). Default ON sesuai
# kebijakan RN-007 (flag = kill-switch; kelayakan instrumen tetap diputuskan
# kalibrasi WF+MC+stress). Matikan kapan pun via env BOT_ENABLE_INTRADAY=0.
ENABLE_INTRADAY      = os.getenv("BOT_ENABLE_INTRADAY", "1") == "1"
# R-5 (v4.9.10): kalibrasi memakai lot-floor simulator (saldo riil ACCOUNT +
# floor 0.01 + penolakan overshoot 1.5x) -> angka gerbang 100% executable.
# DEFAULT OFF: mengubah angka gerbang (lebih ketat); keputusan menyala = pemilik
# (RN-013: dgn live_sizing, INTRADAY di data riset OOS PF 0.99 / MC 51% vs 1.55/95%).
CALIB_LIVE_SIZING    = os.getenv("BOT_CALIB_LIVE_SIZING", "0") == "1"
# R-18 (v4.9.14, keputusan pemilik RN-019): gerbang makro DXY & DFII10 turun jadi
# INFORMASIONAL (tidak memblokir sinyal live). Bukti R-17 (RN-017): 0 veto di
# replay WF 5 tahun => gerbang nyaris tidak pernah aktif secara historis;
# membiarkannya hard-veto hanya memotong paritas live-vs-backtest tanpa bukti
# manfaat. Gerbang 5-lapis TETAP hard-veto (satu-satunya dgn bukti arah positif).
# Kill-switch utk memulihkan perilaku hard-veto: BOT_DXY_VETO=1 / BOT_DFII10_VETO=1.
DXY_VETO             = os.getenv("BOT_DXY_VETO", "0") == "1"
DFII10_VETO          = os.getenv("BOT_DFII10_VETO", "0") == "1"
# v4.9.16 (RN-022): Zuhri Formalism dual-engine (XAUUSD-ZF V16.4 + NAS100-ZF V16.5).
# Poin resonansi dihitung KAUSAL (drift ternormalisasi ATR, kecepatan & akselerasi
# pada kurva Gaussian 5-bar, peluruhan dari ER) dan ditambahkan ke skor sb/ss di
# evaluate_bar_pair_arrays — sehingga Walk-Forward (precompute) dan Live
# (evaluate_signal) otomatis 100% sinkron (paritas backtest-vs-live by construction).
# ZF_5LAYER_VETO default 0: analisa 5-lapis tetap dihitung utk Telegram & tier A+
# tetapi TIDAK memblokir sinyal yang sudah tervalidasi backtest (paritas live-vs-WF).
ZF_ENGINE_ENABLED    = os.getenv("BOT_ZF_ENGINE", "1") == "1"
ZF_ALLOW_SNAPBACK    = os.getenv("BOT_ZF_ALLOW_SNAPBACK", "1") == "1"
ZF_5LAYER_VETO       = os.getenv("BOT_ZF_5LAYER_VETO", "0") == "1"
TRACK_EQUITY         = os.getenv("BOT_TRACK_EQUITY", "0").strip().lower() in ("1", "true", "yes")
NEWS_FEED_URL        = os.getenv("BOT_NEWS_FEED_URL", "https://nfs.faireconomy.media/ff_calendar_thisweek.xml")
NEWS_BLOCK_MIN       = float(os.getenv("BOT_NEWS_BLOCK_MIN", "45"))
NEWS_STALE_MAX_AGE_H = float(os.getenv("BOT_NEWS_STALE_MAX_AGE_H", "24.0"))
NEWS_STALE_BLOCK     = os.getenv("BOT_NEWS_STALE_BLOCK", "").strip().lower() in ("1", "true", "yes")
WEEKLY_DD_LOCK_PCT   = float(os.getenv("BOT_WEEKLY_DD_LOCK_PCT", "3.0"))
HIBERNATE_SL_STREAK  = int(os.getenv("BOT_HIBERNATE_SL_STREAK", "3"))
HIBERNATE_HOURS      = float(os.getenv("BOT_HIBERNATE_HOURS", "24"))
MAX_SIGNAL_AGE_MIN   = {"SCALPING": 18.0, "INTRADAY": 45.0, "SWING": 90.0}
MAX_ENTRY_DRIFT_FRAC = float(os.getenv("BOT_MAX_ENTRY_DRIFT_FRAC", "0.30"))
BOT_INSTRUMENTS_RAW  = os.getenv("BOT_INSTRUMENTS", "").strip()

_REJECTS: Dict[str, int] = {}
# v4.9.12 (audit #7 #8): breakdown penolakan per instrument:mode:category —
# dulu hanya total global, laporan audit tidak menunjukkan sumber penolakan.
_REJECTS_DETAIL: Dict[str, int] = {}
_REJECT_CTX: Tuple[str, str] = ("", "")
# v4.9.20 (RN-039): akumulator gerbang data per run — bahan streak alarm
# anti-kemarau (272 kegagalan data senyap INTRADAY tak terdeteksi berhari-hari).
_RUN_DATA_FAILS: int = 0
_RUN_DATA_OK: int = 0
# v4.9.23 (RN-042): termometer sinyal harian — skor kandidat terbaik per
# instrument:mode hari ini (run lokal; digabung harian ke state saat flush,
# dibaca audit untuk laporan Telegram "seberapa dekat sinyal pertama").
_THERMO: Dict[str, Any] = {}


def _set_reject_ctx(instrument: str, mode: str) -> None:
    global _REJECT_CTX
    _REJECT_CTX = (str(instrument), str(mode))
_NEWS_CACHE: Dict[str, Any] = {"ts": 0.0, "events": None}
_NEWS_FALLBACK: Dict[str, Any] = {"mode": "unknown", "age_h": 0.0}
_MICRO_CACHE: Dict[str, Dict[str, Any]] = {}
_FRED_CACHE: Dict[str, Tuple[float, List[Tuple[str, float]]]] = {}
_DXY_CACHE: Dict[str, Any] = {}
_TD_BAD_SYMBOLS: set = set()
_state_conn_ref: Dict[str, Any] = {}

GLOBAL: Dict[str, Any] = {
    "min_score_signal":       70,
    "donchian_bars":          20,
    "bos_fresh_max_bars":     12,
    "swing_lookback":         3,
    "rsi_max_buy":            70.0,
    "rsi_min_sell":           30.0,
    "mad_z_max_abs":          3.0,
    "vwap_z_max_abs":         2.2,
    "max_candle_atr":         2.6,
    "max_dist_ema20_atr":     1.85,
    "max_wick_ratio":         0.38,
    "min_room_swing_atr":     1.15,
    "min_atr_cost_mult":      2.0,
    "max_spread_mult":        2.8,
    "max_cross_div_bps":      35.0,
    # v4.9.12 (audit #7 #5): entri "30m" ditambahkan — dulu mode INTRADAY (30m)
    # jatuh ke default 150 menit (~5x durasi bar) sehingga bar basi lolos cek stale.
    "stale_max_min":          {"1m": 10, "5m": 20, "15m": 45, "30m": 90, "1h": 180, "4h": 480},
    "closed_stale_extra_min": 5 * 24 * 60,
    "spike_mad_threshold":    9.0,
    "spread_pts":   {"XAUUSD": 0.35, "NAS100": 1.5},
    "slippage_pts": {"XAUUSD": 0.15, "NAS100": 0.5},
    "taker_fee_bps": {"XAUUSD": 0.0, "NAS100": 0.0},
    "bt_risk_pct":            0.005,
    "bt_min_equity":          2000.0,
    "bt_max_dd_stop":         0.30,
    "bt_min_fold_trades":     5,
    "bt_min_oos_trades":      int(os.getenv("BOT_MIN_OOS_TRADES", "20")),
    "bt_min_profit_factor":   1.05,
    "mc_runs":                500,
    "mc_min_prob_profit":     0.55,
    "live_risk_scale":        1.0,
}

INSTRUMENTS: Dict[str, Dict[str, Any]] = {
    "XAUUSD": {
        "source_groups": [
            {"name": "twelvedata_xau", "type": "twelvedata", "symbol": "XAU/USD",  "multiplier": 1.0, "offset": 0.0},
            {"name": "binance_paxg",   "type": "paxg",       "symbol": "PAXGUSDT", "multiplier": 1.0, "offset": 0.0, "spot_calibrate": True},
            {"name": "kraken_paxg",    "type": "kraken",     "symbol": "PAXGUSD",  "multiplier": 1.0, "offset": 0.0, "spot_calibrate": True},
            {"name": "coinbase_paxg",  "type": "coinbase",   "symbol": "PAXG-USD", "multiplier": 1.0, "offset": 0.0, "spot_calibrate": True},
            {"name": "yahoo_gcf",      "type": "yfinance",   "symbol": "GC=F",     "multiplier": 1.0, "offset": 0.0},
            # v4.9.20 (RN-039): yahoo_xauusd (XAUUSD=X) DIHAPUS — simbol 404/delisted,
            # gagal di SETIAP run live (bukti log 48h) hanya membuang waktu fallback.
        ],
        "contract": {
            "pip_value_per_lot": float(os.getenv("XAU_PIP_VALUE", "100.0")),
            "min_lot": 0.01, "max_lot": 5.0, "lot_step": 0.01, "decimals": 2,
        },
        "session_filter": True,
        "kind": "commodity",
        "corr_bucket": "METALS",
    },
    "NAS100": {
        "source_groups": [
            {"name": "twelvedata_ndx", "type": "twelvedata", "symbol": "NDX",  "multiplier": 1.0, "offset": 0.0},
            {"name": "yahoo_nq",       "type": "yfinance",   "symbol": "NQ=F", "multiplier": 1.0, "offset": 0.0},
            {"name": "yahoo_ndx",      "type": "yfinance",   "symbol": "^NDX", "multiplier": 1.0, "offset": 0.0},
        ],
        "contract": {
            "pip_value_per_lot": float(os.getenv("NAS100_PIP_VALUE", "1.0")),
            "min_lot": 0.01, "max_lot": 10.0, "lot_step": 0.01, "decimals": 2,
        },
        "session_filter": True,
        "kind": "index",
        "corr_bucket": "US_EQUITY",
    },
}

def _active_instruments() -> List[str]:
    if not BOT_INSTRUMENTS_RAW:
        return list(INSTRUMENTS.keys())
    wanted = {s.strip().upper() for s in BOT_INSTRUMENTS_RAW.split(",") if s.strip()}
    sel = [k for k in INSTRUMENTS if k in wanted]
    return sel or list(INSTRUMENTS.keys())


TIMEFRAMES = {
    "SCALPING": {
        "htf": "1h", "entry": "15m", "htf_sec": 3600, "entry_sec": 900,
        "period_htf": "60d", "period_entry": "15d",
        "min_bars_htf": 160, "min_bars_entry": 160,
        "sl_atr": 1.8, "trail_atr": 1.25, "be_trigger_r": 1.05, "tp1_r": 1.0,
        "tp_atr": [1.8, 3.0, 4.2], "max_hold_bars": 40,
        "cooldown_same_min": 60, "cooldown_flip_min": 120,
    },
    "SWING": {
        "htf": "4h", "entry": "1h", "htf_sec": 14400, "entry_sec": 3600,
        "period_htf": "90d", "period_entry": "90d",
        "min_bars_htf": 160, "min_bars_entry": 240,
        "sl_atr": 2.2, "trail_atr": 1.45, "be_trigger_r": 1.05, "tp1_r": 1.0,
        "tp_atr": [2.2, 4.0, 5.5], "max_hold_bars": 96,
        "cooldown_same_min": 120, "cooldown_flip_min": 240,
    },
    # v4.9.9 (R-12, RN-010): gaya INTRADAY HTF 4h -> entry 30m. Lantai riset penuh
    # dilalui pada data asli Dukascopy (2024-12..2026-12): WF 4-fold 3/4 lulus,
    # OOS stitched n=64 PF=1.55, full PF=1.38 (n=149), MC 95%, stress2x PF=1.60.
    # Status PRELIMINER - kalibrasi tetap penentu enabled/disabled per instrumen.
    "INTRADAY": {
        "htf": "4h", "entry": "30m", "htf_sec": 14400, "entry_sec": 1800,
        # v4.9.19 (RN-038): period_entry 15d -> 45d utk jalur live yfinance — 15d
        # hanya ~560 bar 30m pasca-CME (HTF ~70 < 160); 45d ~1470 (HTF ~180).
        "period_htf": "90d", "period_entry": "45d",
        "min_bars_htf": 160, "min_bars_entry": 240,
        "sl_atr": 2.0, "trail_atr": 1.30, "be_trigger_r": 1.05, "tp1_r": 1.0,
        "tp_atr": [2.0, 3.5, 5.0], "max_hold_bars": 64,
        "cooldown_same_min": 90, "cooldown_flip_min": 180,
    },
}

COINBASE_GRAN = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600, "6h": 21600, "1d": 86400}

SHADOW_CANDIDATES = {
    "th70": {"threshold_delta": 4},
    "tp60": {"tp_override": 6.0},
    "sl26": {"sl_override": 2.6},
    "hu55": {"hurst_min": 0.55},
    # RN-048: varian riset dari forensik trade #2 (RN-047) — satu variabel
    # per varian (threshold/TP mengikuti baseline), diuji forward murni.
    "slstr": {"sl_structure": {"buffer_atr": 0.25, "lookback": 12}},
    "extg": {"ext_guard": {"atr_mult": 0.5, "lookback": 32}},
}
SHADOW_FORCE = {"XAUUSD:SWING"}

COMMITTEE_VARIANTS = {
    "pantulan": [
        {"name": "rev1", "rsi_hi": 68.0, "rsi_lo": 32.0, "z_min": 2.2},
        {"name": "rev2", "rsi_hi": 65.0, "rsi_lo": 35.0, "z_min": 2.0},
    ],
    "level": [
        {"name": "lvl20", "donchian": 20},
        {"name": "lvl34", "donchian": 34},
    ],
}


# ==============================================================================
# STARTUP & LOGGING
# ==============================================================================
def _missing_core_modules() -> List[str]:
    missing: List[str] = []
    for _name in ("numpy", "pandas"):
        try:
            __import__(_name)
        except Exception:
            missing.append(_name)
    return missing


def require_core_dependencies() -> None:
    missing = _missing_core_modules()
    if missing:
        raise SystemExit(
            f"[startup] dependensi inti hilang: {', '.join(missing)} — "
            f"install: pip install {' '.join(missing)}"
        )


def setup_logging() -> None:
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except Exception as e:
        logging.debug("[bot] fallback non-fatal: %s", e)
        pass
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        stream=sys.stdout,
        force=True,
    )
    for noisy in ("yfinance", "urllib3", "peewee"):
        logging.getLogger(noisy).setLevel(logging.CRITICAL)


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def now_utc_iso() -> str:
    return now_utc().strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_ts(ts: Optional[str]) -> datetime:
    if not ts:
        return now_utc()
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return now_utc()


def _signal_age_min(bar_ts: str, mode: str, now_dt: Optional[datetime] = None) -> float:
    """v4.9.7 (audit #6 #3): umur sinyal diukur dari BAR CLOSE, bukan bar open.
    bar_ts = waktu OPEN bar; candle SCALPING (15m) baru TUTUP 15 menit kemudian,
    SWING (1h) 60 menit kemudian. Mengukur dari open membuat sinyal segar
    terbunuh [stale-skip] hanya karena cron telat (delay GitHub Actions rutin
    1-10 menit) — padahal bar-nya baru saja tutup."""
    try:
        close_dt = _parse_ts(bar_ts) + timedelta(seconds=int(TIMEFRAMES.get(mode, TIMEFRAMES["SWING"])["entry_sec"]))
        return ((now_dt or now_utc()) - close_dt).total_seconds() / 60.0
    except Exception:
        return (now_utc() - _parse_ts(bar_ts)).total_seconds() / 60.0


def _sig_mid_reference(sig: Dict[str, Any], instrument: str) -> float:
    """v4.9.12 (audit #7 #7): harga MID referensi untuk drift guard.
    sig['entry'] sudah termasuk spread/2 + slippage; membandingkan mid live
    terhadap entry ber-spread memotong toleransi drift dgn biaya transaksi
    itu sendiri. Pakai mid_entry dari payload baru; payload lama (baris DB /
    sinyal versi sebelumnya) direkonstruksi dari spread_used + slippage."""
    entry = float(sig["entry"])
    me = sig.get("mid_entry")
    if me is not None:
        try:
            return float(me)
        except Exception as e:
            logging.debug("[bot] fallback non-fatal: %s", e)
            pass
    sp = float(sig.get("spread_used") or GLOBAL["spread_pts"].get(instrument, 0.0))
    slip = float(GLOBAL["slippage_pts"].get(instrument, 0.0))
    adj = sp / 2.0 + slip
    return entry - adj if str(sig.get("direction")) == "BUY" else entry + adj


def news_cache_age_h(stale_json: str) -> Optional[float]:
    """v4.9.3 (audit A1): usia cache berita dari state DB — TANPA bug usia-selalu-0.0j.
    `ts` disimpan sebagai epoch float (time.time()) oleh fetch_news_events(); fallback
    ISO utk kompatibilitas. None = tidak terbaca (dilaporkan jujur, bukan 0.0 palsu:
    _parse_ts mengembalikan now_utc() saat gagal parse -> usia palsu 0.0j)."""
    try:
        ts = json.loads(stale_json).get("ts")
        if ts is None:
            return None
        try:
            return (time.time() - float(ts)) / 3600.0
        except (TypeError, ValueError):
            try:
                dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
                if not dt.tzinfo:
                    dt = dt.replace(tzinfo=timezone.utc)
                return (now_utc() - dt).total_seconds() / 3600.0
            except Exception:
                return None
    except Exception:
        return None


def note_reject(category: str) -> None:
    _REJECTS[category] = _REJECTS.get(category, 0) + 1
    # v4.9.12 (audit #7 #8): simpan juga breakdown per instrument:mode (ctx di-set
    # oleh evaluate_signal / run_live sebelum evaluasi kandidat).
    if _REJECT_CTX[0] and _REJECT_CTX[1]:
        _k = f"{_REJECT_CTX[0]}:{_REJECT_CTX[1]}:{category}"
        _REJECTS_DETAIL[_k] = _REJECTS_DETAIL.get(_k, 0) + 1


# v4.9.23 (RN-042): termometer sinyal harian ================================
def thermo_parse_diag(diag: str) -> Optional[Tuple[int, int]]:
    """Ekstrak (skor_terbaik, ambang) dari diag penolakan '(score<NN)', None bila bukan."""
    m = re.search(r"score<(\d+)", str(diag))
    if not m:
        return None
    threshold = int(m.group(1))
    sb = re.search(r"\bsb=(\d+)", str(diag))
    ss = re.search(r"\bss=(\d+)", str(diag))
    best = max(int(sb.group(1)) if sb else 0, int(ss.group(1)) if ss else 0)
    return best, threshold


def thermo_record(instrument: str, mode: str, score: int, threshold: int) -> None:
    today = now_utc().strftime("%Y-%m-%d")
    if _THERMO.get("date") != today:
        _THERMO.clear()
        _THERMO["date"] = today
        _THERMO["scores"] = {}
    key = f"{instrument}:{mode}"
    prev = _THERMO["scores"].get(key)
    if not isinstance(prev, dict) or int(score) > int(prev.get("score", -1)):
        _THERMO["scores"][key] = {"score": int(score), "threshold": int(threshold)}
    else:
        prev["threshold"] = int(threshold)


def thermo_merge_daily(prev: Any, cur: Dict[str, Any]) -> Dict[str, Any]:
    """Gabung rekor termometer: tanggal sama → max per kunci; beda tanggal → timpa."""
    if not isinstance(prev, dict) or prev.get("date") != cur.get("date"):
        return {"date": cur.get("date"), "scores": dict(cur.get("scores") or {})}
    merged: Dict[str, Any] = {"date": cur["date"], "scores": dict(prev.get("scores") or {})}
    for k, v in (cur.get("scores") or {}).items():
        p = merged["scores"].get(k)
        if not isinstance(p, dict) or int(v.get("score", -1)) > int(p.get("score", -1)):
            merged["scores"][k] = dict(v)
        else:
            p["threshold"] = int(v.get("threshold", p.get("threshold", 0)))
    return merged


# v4.9.20 (RN-039): alarm anti-kemarau gerbang data. Dgn run tiap ±5 menit,
# 12 kegagalan beruntun ≈ 1 jam kemarau data pada mode ENABLED — wajib teriak
# ke Telegram, bukan diam seperti insiden RN-038 (272 gagal tanpa sinyal alarm).
DATA_FAIL_ALERT_AT = 12
DATA_FAIL_REMIND_EVERY = 96


def data_fail_alert(streak: int) -> bool:
    """True saat streak menyentuh ambang pertama, lalu tiap DATA_FAIL_REMIND_EVERY."""
    if streak <= 0:
        return False
    if streak == DATA_FAIL_ALERT_AT:
        return True
    return streak > DATA_FAIL_ALERT_AT and (streak - DATA_FAIL_ALERT_AT) % DATA_FAIL_REMIND_EVERY == 0


# ==============================================================================
# SESSION & TIME GUARDS
# ==============================================================================
def _cme_futures_open(ny: datetime) -> bool:
    wd = ny.weekday()
    if wd == 5:
        return False
    if wd == 4 and ny.hour >= 17:
        return False
    if wd == 6 and ny.hour < 18:
        return False
    if ny.hour == 17:
        return False
    return True


def rollover_blackout(inst: str, now: Optional[datetime] = None) -> bool:
    if INSTRUMENTS[inst]["kind"] == "crypto":
        return False
    ny = (now or now_utc()).astimezone(NY_TZ)
    mins = ny.hour * 60 + ny.minute
    return (16 * 60 + 55) <= mins <= (18 * 60 + 5)


def market_open(
    inst: str,
    now: Optional[datetime] = None,
    for_monitoring: bool = False,
    mode: Optional[str] = None,
) -> bool:
    kind = INSTRUMENTS[inst]["kind"]
    if kind == "crypto":
        return True
    ref = now or now_utc()
    ny = ref.astimezone(NY_TZ)
    wd = ny.weekday()
    mins = ny.hour * 60 + ny.minute

    if kind == "index":
        if for_monitoring:
            return _cme_futures_open(ny)
        if mode in ("SWING", "INTRADAY"):
            return (wd < 5) and (9 * 60 + 30 <= mins <= 15 * 60 + 45)
        return (wd < 5) and (9 * 60 + 30 <= mins < 16 * 60)

    if kind == "commodity":
        return _cme_futures_open(ny)
    return True


def scalping_session_ok(inst: str, now: Optional[datetime] = None) -> bool:
    if not INSTRUMENTS[inst]["session_filter"]:
        return True
    ref = now or now_utc()
    if INSTRUMENTS[inst]["kind"] == "index":
        return market_open(inst, ref, for_monitoring=False, mode="SCALPING")
    ldn = ref.astimezone(LDN_TZ)
    ny = ref.astimezone(NY_TZ)
    return market_open(inst, ref, for_monitoring=False, mode="SCALPING") and (ldn.hour >= 8) and (ny.hour < 14)


def weekend_gap_blackout(inst: str, now: Optional[datetime] = None) -> bool:
    if INSTRUMENTS[inst]["kind"] == "crypto":
        return False
    ny = (now or now_utc()).astimezone(NY_TZ)
    mins = ny.hour * 60 + ny.minute
    if ny.weekday() == 6 and 18 * 60 <= mins < 20 * 60:
        return True
    if ny.weekday() == 0 and mins < 2 * 60:
        return True
    return False


# ==============================================================================
# ZUHRI FORMALISM (v4.9.16) — KAUSAL DUAL-ENGINE FEATURE HELPER
# ==============================================================================
# Bobot Gaussian ternormalisasi (sigma=1.2), window 5-bar KAUSAL: bobot terpusat
# di elemen ke-3 dari 5 bar terakhir (idx-4..idx), NOL lookahead.
_w_gauss = [math.exp(-(x * x) / (2.0 * 1.2 * 1.2)) for x in range(-2, 3)]
_w_gauss_sum = sum(_w_gauss)
ZF_GAUSS5_CAUSAL: Tuple[float, float, float, float, float] = tuple(w / _w_gauss_sum for w in _w_gauss)


def _zf_gaussian_smooth_causal(arr, idx: int) -> float:
    """Rata-rata Gaussian 5-bar terakhir (window [idx-4, idx], terpusat idx-2).
    Bar di luar batas array memakai bar pertama — kausal penuh, tanpa lookahead."""
    w = ZF_GAUSS5_CAUSAL
    out = 0.0
    for k, wk in enumerate(w):
        j = idx - 4 + k
        out += wk * (float(arr[j]) if j >= 0 else float(arr[0]))
    return out


def _compute_zf_features(
    ent_a: Dict[str, Any], htf_a: Dict[str, Any],
    ent_idx: int, htf_idx: int, instrument: Optional[str],
) -> Dict[str, Any]:
    """Zuhri Formalism dual-engine (XAUUSD-ZF V16.4 / NAS100-ZF V16.5).

    Kausal 100%: drift bertanda ternormalisasi ATR (entry & HTF), kecepatan
    (turunan pertama) dan akselerasi (turunan kedua) pada kurva Gaussian 5-bar,
    peluruhan stabil dari Efficiency Ratio. Poin resonansi dikali decay lalu
    dibulatkan. snap_dir = jalur reversion ekstrem ZF_SNAPBACK (0/BUY/SELL).
    """
    atr = max(float(ent_a["atr14"][ent_idx]), 1e-9)
    hatr = max(float(htf_a["atr14"][htf_idx]), 1e-9)
    ec = float(ent_a["Close"][ent_idx])
    eo = float(ent_a["Open"][ent_idx])
    eh = float(ent_a["High"][ent_idx])
    el = float(ent_a["Low"][ent_idx])
    ee20 = float(ent_a["ema20"][ent_idx])
    ee50 = float(ent_a["ema50"][ent_idx])
    rsi = float(ent_a["rsi14"][ent_idx])
    _mz_raw = float(ent_a["mad_zscore20"][ent_idx])
    mad_z = _mz_raw if math.isfinite(_mz_raw) else 0.0
    hc = float(htf_a["Close"][htf_idx])
    he20 = float(htf_a["ema20"][htf_idx])
    he50 = float(htf_a["ema50"][htf_idx])
    he200 = float(htf_a["ema200"][htf_idx])
    adx = float(htf_a["adx14"][htf_idx])
    er = float(htf_a["er20"][htf_idx])
    c_rng = max(eh - el, 1e-9)
    close_pos = (ec - el) / c_rng

    d_res_ent = (ec - ee20) / atr
    d_res_htf = (hc - he50) / hatr
    p0 = _zf_gaussian_smooth_causal(ent_a["Close"], ent_idx)
    p1 = _zf_gaussian_smooth_causal(ent_a["Close"], ent_idx - 1)
    p2 = _zf_gaussian_smooth_causal(ent_a["Close"], ent_idx - 2)
    vel = (p0 - p1) / atr
    accel = (p0 - 2.0 * p1 + p2) / atr
    decay = max(0.15, min(1.0, 0.35 + 0.65 * er))

    bull_pts = 0
    bear_pts = 0
    if he20 > he50 and hc > he200:
        if instrument == "NAS100":
            # NAS100-ZF V16.5: toleransi drift entry lebih luas (indeks trendier)
            if -0.80 <= d_res_ent <= 1.15 and vel > 0.05:
                bull_pts += 10
            if accel > 0 and ee20 > ee50:
                bull_pts += 4
            if d_res_ent > 2.05:
                bull_pts -= 6
        else:  # XAUUSD-ZF V16.4 (default utk instrumen lain)
            if -1.10 <= d_res_ent <= 0.75 and vel > 0 and accel >= -0.25:
                bull_pts += 10
            if -0.40 <= d_res_htf <= 1.80:
                bull_pts += 4
            if d_res_ent > 1.85:
                bull_pts -= 8
    elif he20 < he50 and hc < he200:
        if instrument == "NAS100":
            if -1.15 <= d_res_ent <= 0.80 and vel < -0.05:
                bear_pts += 10
            if accel < 0 and ee20 < ee50:
                bear_pts += 4
            if d_res_ent < -2.05:
                bear_pts -= 6
        else:
            if -0.75 <= d_res_ent <= 1.10 and vel < 0 and accel <= 0.25:
                bear_pts += 10
            if -1.80 <= d_res_htf <= 0.40:
                bear_pts += 4
            if d_res_ent < -1.85:
                bear_pts -= 8

    snap_dir = 0
    if ZF_ALLOW_SNAPBACK and adx < 34.0:
        # BUY: pembalikan ekstrem pertama di area oversold dekat/di atas EMA200 HTF.
        # vel > -0.45 (bukan > 0): phase-lag filter Gaussian 5-bar pada bar pembalikan
        # tajam pertama masih menyeret vel negatif ringan.
        if (
            hc >= he200 * 0.996 and d_res_ent <= -1.45 and mad_z <= -1.85 and rsi <= 34.0
            and vel > -0.45 and accel > 0.08 and ec > eo and close_pos >= 0.62
        ):
            snap_dir = 1
        elif (
            hc <= he200 * 1.004 and d_res_ent >= 1.45 and mad_z >= 1.85 and rsi >= 66.0
            and vel < 0.45 and accel < -0.08 and ec < eo and close_pos <= 0.38
        ):
            snap_dir = -1

    return {
        "zf_bull_pts": int(round(bull_pts * decay)),
        "zf_bear_pts": int(round(bear_pts * decay)),
        "snap_dir": snap_dir,
        "decay": decay,
        "d_res_ent": d_res_ent,
    }


# ==============================================================================
# LIVE MICROSTRUCTURE & MACRO HELPERS (WITH PER-RUN CACHING)
# ==============================================================================
def _fetch_kraken_quote(pair: str) -> Optional[Tuple[float, float, float]]:
    try:
        r = _http_get(f"https://api.kraken.com/0/public/Ticker?pair={pair}", timeout=5)
        if not r.ok:
            return None
        res = r.json().get("result", {})
        if not res:
            return None
        ticker = next(iter(res.values()))
        ask = float(ticker["a"][0])
        bid = float(ticker["b"][0])
        if ask >= bid > 0:
            return 0.5 * (ask + bid), bid, ask
        return None
    except Exception:
        return None


def _fetch_okx_quote(inst_id: str) -> Optional[Tuple[float, float, float]]:
    try:
        r = _http_get(f"https://www.okx.com/api/v5/market/ticker?instId={inst_id}-USDT", timeout=5)
        if not r.ok:
            return None
        data = r.json().get("data", [])
        if not data:
            return None
        ask = float(data[0].get("askPx", 0) or 0)
        bid = float(data[0].get("bidPx", 0) or 0)
        if ask >= bid > 0:
            return 0.5 * (ask + bid), bid, ask
        return None
    except Exception:
        return None


# v4.9.7 (audit #6 #4a): runner GitHub Actions berlokasi US — api.binance.com
# membalas HTTP 451 (geo-block). data-api.binance.vision = endpoint public market
# data Binance yang sama API-nya dan TIDAK kena blokir geo.
# v4.9.8 (adopsi v5.0.0-XAU): vision DIURUTKAN PERTAMA — runner US pasti gagal
# di api.binance.com, jadi jangan buang 1 request gagal tiap panggilan.
_BINANCE_HOSTS = ("https://data-api.binance.vision", "https://api.binance.com")


# v4.9.8 (adopsi v5.0.0-XAU "host circuit breaker"): host yang membalas 403/451
# diistirahatkan 30 menit sepanjang run — bot tidak menghantam server yang
# memblokirnya (hemat waktu & menghindari ban IP). 429 TIDAK diblokir di sini
# (pemanggil punya backoff + Retry-After masing-masing).
_HOST_BLOCKED_UNTIL: Dict[str, float] = {}


def _host_of(url: str) -> str:
    try:
        return url.split("://", 1)[-1].split("/", 1)[0].lower()
    except Exception:
        return "unknown"


def _http_get(url: str, params: Optional[Dict[str, Any]] = None, timeout: int = 10,
              headers: Optional[Dict[str, str]] = None) -> Optional[Any]:
    host = _host_of(url)
    now_s = time.time()
    if now_s < float(_HOST_BLOCKED_UNTIL.get(host, 0.0)):
        return None
    try:
        r = requests.get(url, params=params, timeout=timeout, headers=headers)
    except Exception:
        return None
    # getattr: respons non-standar (mock uji / edge lib) lolos tanpa crash
    if getattr(r, "status_code", 0) in (403, 451):
        _HOST_BLOCKED_UNTIL[host] = now_s + 1800.0
        logging.info(f"[http] {host} HTTP {r.status_code} -> host cooldown 30 menit")
        return None
    return r


# v4.9.8 (adopsi v5.0.0-XAU anti-spam): pesan error identik tidak dikirim ulang
# ke Telegram dalam 60 menit (cukup dicatat di log).
_ERROR_NOTIF_TS: Dict[str, float] = {"msg": "", "ts": 0.0}


def _should_notify_error(msg: str) -> bool:
    now_s = time.time()
    if msg == _ERROR_NOTIF_TS["msg"] and (now_s - float(_ERROR_NOTIF_TS["ts"])) < 3600.0:
        return False
    _ERROR_NOTIF_TS["msg"], _ERROR_NOTIF_TS["ts"] = msg, now_s
    return True


def _fetch_binance_quote(symbol: str) -> Optional[Tuple[float, float, float]]:
    for _host in _BINANCE_HOSTS:
        try:
            r = _http_get(f"{_host}/api/v3/bookTicker?symbol={symbol}", timeout=5)
            if not r.ok:
                continue
            bd = r.json()
            ask = float(bd.get("askPrice", 0) or 0)
            bid = float(bd.get("bidPrice", 0) or 0)
            if ask >= bid > 0:
                return 0.5 * (ask + bid), bid, ask
        except Exception:
            continue
    return None


def _swissquote_parse(payload: Any) -> Optional[Dict[str, float]]:
    try:
        if isinstance(payload, list) and payload:
            p = payload[0].get("spreadProfilePrices", [])
            if p:
                bid, ask = float(p[0]["bid"]), float(p[0]["ask"])
                if 0 < bid <= ask:
                    return {
                        "bid": bid, "ask": ask,
                        "mid": round((bid + ask) / 2.0, 2),
                        "spread": round(ask - bid, 3),
                        "source": "swissquote_bbo",
                    }
    except Exception as e:
        logging.debug("[bot] fallback non-fatal: %s", e)
        pass
    return None


def _goldapi_parse(data: Any) -> Optional[Dict[str, float]]:
    try:
        px = float((data or {}).get("price", 0) or 0)
        if px > 0:
            return {"bid": px, "ask": px, "mid": round(px, 2), "spread": 0.0, "source": "gold_api"}
    except Exception as e:
        logging.debug("[bot] fallback non-fatal: %s", e)
        pass
    return None


_SPOT_XAU_CACHE: Dict[str, Any] = {"data": None, "ts": 0.0}


def _fetch_spot_xau(timeout: int = 8) -> Optional[Dict[str, float]]:
    # v4.9.5 (audit #4 #3): cache TTL 15 detik — satu siklus evaluate_signal bisa
    # memanggil ini dari _fetch_from_src (spot_calibrate) DAN fetch_live_microstructure;
    # tanpa cache, feed Swissquote dipukul dua kali percuma.
    now_s = time.time()
    if _SPOT_XAU_CACHE["data"] is not None and (now_s - float(_SPOT_XAU_CACHE["ts"])) < 15.0:
        return dict(_SPOT_XAU_CACHE["data"])
    try:
        r = _http_get(
            "https://forex-data-feed.swissquote.com/public-quotes/bboquotes/instrument/XAU/USD",
            timeout=timeout, headers={"User-Agent": f"signal-bot/{BOT_VERSION}"},
        )
        if r.ok:
            q = _swissquote_parse(r.json())
            if q:
                _SPOT_XAU_CACHE["data"], _SPOT_XAU_CACHE["ts"] = q, now_s
                return dict(q)
    except Exception as e:
        logging.debug("[bot] fallback non-fatal: %s", e)
        pass
    try:
        r = _http_get(
            "https://api.gold-api.com/price/XAU",
            timeout=timeout, headers={"User-Agent": f"signal-bot/{BOT_VERSION}"},
        )
        if r.ok:
            q = _goldapi_parse(r.json())
            if q:
                _SPOT_XAU_CACHE["data"], _SPOT_XAU_CACHE["ts"] = q, now_s
                return dict(q)
    except Exception as e:
        logging.debug("[bot] fallback non-fatal: %s", e)
        pass
    return None


def fetch_live_microstructure(inst: str, use_cache: bool = True) -> Dict[str, Any]:
    now_s = time.time()
    if use_cache and inst in _MICRO_CACHE and (now_s - float(_MICRO_CACHE[inst].get("_ts", 0.0))) < 30.0:
        return dict(_MICRO_CACHE[inst]["data"])

    default_sp = float(GLOBAL["spread_pts"].get(inst, 1.0))
    out: Dict[str, Any] = {
        "price": None, "bid": None, "ask": None,
        "spread_pts": default_sp, "div_bps": 0.0,
        "source": "default", "cross_venue": "none", "cross_ok": False,
    }
    try:
        if inst == "XAUUSD":
            spot = _fetch_spot_xau()
            if spot:
                out["price"], out["bid"], out["ask"] = spot["mid"], spot["bid"], spot["ask"]
                # v4.9.3 (audit A4): sumber tanpa BBO (gold_api: spread=0.0) TIDAK boleh
                # jatuh ke 0.05 palsu (7x lebih murah dari nyata) — pakai default per instrumen.
                out["spread_pts"] = max(spot["spread"], default_sp)
                out["source"] = spot["source"]
                try:
                    if spot["source"] == "swissquote_bbo":
                        rr = _http_get(
                            "https://api.gold-api.com/price/XAU",
                            timeout=6, headers={"User-Agent": f"signal-bot/{BOT_VERSION}"},
                        )
                        other = _goldapi_parse(rr.json()) if rr.ok else None
                    else:
                        rr = _http_get(
                            "https://forex-data-feed.swissquote.com/public-quotes/bboquotes/instrument/XAU/USD",
                            timeout=6, headers={"User-Agent": f"signal-bot/{BOT_VERSION}"},
                        )
                        other = _swissquote_parse(rr.json()) if rr.ok else None
                    if other:
                        out["cross_venue"] = other["source"]
                        out["div_bps"] = round(abs(spot["mid"] - other["mid"]) / other["mid"] * 10000.0, 2)
                        out["cross_ok"] = True
                except Exception as e:
                    logging.debug("[bot] fallback non-fatal: %s", e)
                    pass
            else:
                if HAS_YF:
                    try:
                        fi = yf.Ticker("GC=F").fast_info
                        px = float(getattr(fi, "last_price", 0) or 0)
                        if px > 0:
                            out["price"] = px
                            out["source"] = "yfinance:GC=F"
                    except Exception as e:
                        logging.debug("[bot] fallback non-fatal: %s", e)
                        pass
                if out["price"] is None:
                    r = _http_get(
                        "https://query1.finance.yahoo.com/v8/finance/chart/GC=F?range=1d&interval=1m",
                        timeout=6, headers={"User-Agent": "Mozilla/5.0"},
                    )
                    if r.ok:
                        meta = (r.json().get("chart", {}).get("result") or [{}])[0].get("meta", {})
                        px = float(meta.get("regularMarketPrice", 0) or 0)
                        if px > 0:
                            out["price"] = px
                            out["source"] = "yahoo:GC=F"
        else:
            yf_sym = "NQ=F"
            if HAS_YF:
                try:
                    fi = yf.Ticker(yf_sym).fast_info
                    px = float(getattr(fi, "last_price", 0) or 0)
                    if px > 0:
                        out["price"] = px
                        out["source"] = f"yfinance:{yf_sym}"
                except Exception as e:
                    logging.debug("[bot] fallback non-fatal: %s", e)
                    pass
            if out["price"] is None:
                r = _http_get(
                    f"https://query1.finance.yahoo.com/v8/finance/chart/{yf_sym}?range=1d&interval=1m",
                    timeout=6, headers={"User-Agent": "Mozilla/5.0"},
                )
                if r.ok:
                    meta = (r.json().get("chart", {}).get("result") or [{}])[0].get("meta", {})
                    px = float(meta.get("regularMarketPrice", 0) or 0)
                    if px > 0:
                        out["price"] = px
                        out["source"] = f"yahoo:{yf_sym}"
    except Exception as e:
        logging.debug(f"[microstructure] {inst}: {e}")

    _MICRO_CACHE[inst] = {"_ts": now_s, "data": dict(out)}
    return out


def _fred_series(series_id: str, ttl_sec: float = 1800.0) -> List[Tuple[str, float]]:
    now_s = time.time()
    cached = _FRED_CACHE.get(series_id)
    if cached and (now_s - cached[0]) < ttl_sec:
        return cached[1]
    r = _http_get(
        f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}",
        timeout=10,
    )
    if r is None or not r.ok:
        return cached[1] if cached else []
    out: List[Tuple[str, float]] = []
    for ln in r.text.strip().splitlines()[1:]:
        if not ln.strip():
            continue
        parts = ln.split(",")
        if len(parts) < 2:
            continue
        try:
            out.append((parts[0].strip(), float(parts[1])))
        except (TypeError, ValueError):
            continue
    _FRED_CACHE[series_id] = (now_s, out)
    return out


def _fred_last(series_id: str, obs_lookback: int = 6) -> Optional[Tuple[float, float]]:
    try:
        vals = _fred_series(series_id)
        if len(vals) < 2:
            return None
        last = vals[-1][1]
        idx = max(0, len(vals) - 1 - obs_lookback)
        base = vals[idx][1]
        return (last, round(last - base, 3))
    except Exception:
        return None


# ==============================================================================
# DATA FETCHERS
# ==============================================================================
def flatten_yf(df: Any) -> Any:
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    return df


def fetch_yf(symbol: str, interval: str, period: str, min_bars: int) -> Optional[Any]:
    if not HAS_YF or not HAS_DATA_LIBS:
        return None
    for attempt in range(2):
        try:
            df = yf.Ticker(symbol).history(period=period, interval=interval, auto_adjust=False)
            if df is None or df.empty:
                time.sleep(0.5)
                continue
            df = flatten_yf(df)
            cols = [c for c in ["Open", "High", "Low", "Close", "Volume"] if c in df.columns]
            df = df[cols].copy()
            if "Volume" not in df.columns:
                df["Volume"] = 0.0
            df = df.dropna(subset=["Open", "High", "Low", "Close"])
            if df.index.tzinfo is None:
                df.index = df.index.tz_localize("UTC")
            else:
                df.index = df.index.tz_convert("UTC")
            df = df[~df.index.duplicated(keep="last")].sort_index()
            return df if len(df) >= min_bars else None
        except Exception:
            if attempt == 0:
                time.sleep(0.6)
    return None


def fetch_twelvedata(symbol: str, interval: str, outputsize: int, min_bars: int) -> Optional[Any]:
    if not TWELVEDATA_API_KEY or not HAS_DATA_LIBS or symbol in _TD_BAD_SYMBOLS:
        return None
    iv_map = {"1m": "1min", "5m": "5min", "15m": "15min", "30m": "30min", "1h": "1h", "4h": "4h", "1d": "1day"}
    td_iv = iv_map.get(interval)
    if not td_iv:
        return None
    max_pages = max(1, min(3, math.ceil(float(outputsize) / 5000.0)))
    per_page = min(int(outputsize), 5000)
    end_date_str: Optional[str] = None
    all_rows: List[Dict[str, Any]] = []
    try:
        for page in range(max_pages):
            params: Dict[str, Any] = {
                "symbol": symbol, "interval": td_iv, "outputsize": per_page,
                "timezone": "UTC", "apikey": TWELVEDATA_API_KEY,
            }
            if end_date_str:
                params["end_date"] = end_date_str
            payload = None
            for attempt in range(2):
                # v4.9.13 (audit #8 #1): _http_get bisa mengembalikan None (host
                # cooldown 403/451, timeout, koneksi gagal) — dulu r.status_code
                # langsung diakses -> AttributeError tertelan except besar ->
                # seluruh fetch TwelveData gugur SENYAP tanpa log.
                r = _http_get("https://api.twelvedata.com/time_series", params=params, timeout=18)
                if r is None:
                    logging.info("[twelvedata] _http_get None (timeout/cooldown/koneksi) -> fallback sumber berikutnya")
                    break
                if r.status_code == 429:
                    time.sleep(2.5 if attempt == 0 else 0.2)
                    continue
                if r.ok:
                    payload = r.json()
                break
            if not isinstance(payload, dict):
                break
            if payload.get("status") == "error":
                msg_err = str(payload.get("message", "")).lower()
                if any(k in msg_err for k in ("plan", "grow", "pro", "not available", "invalid", "not found")):
                    _TD_BAD_SYMBOLS.add(symbol)
                break
            values = payload.get("values")
            if not isinstance(values, list) or not values:
                break
            page_rows = [
                {
                    "ts": pd.Timestamp(v["datetime"], tz="UTC"),
                    "Open": float(v["open"]), "High": float(v["high"]),
                    "Low": float(v["low"]), "Close": float(v["close"]),
                    "Volume": float(v.get("volume") or 0.0),
                }
                for v in values
            ]
            all_rows.extend(page_rows)
            if len(all_rows) >= outputsize or len(values) < 4500 or page + 1 >= max_pages:
                break
            oldest_ts = min(r_["ts"] for r_ in page_rows) - pd.Timedelta(seconds=1)
            end_date_str = oldest_ts.strftime("%Y-%m-%d %H:%M:%S")
            time.sleep(0.35)
        if len(all_rows) < min_bars:
            return None
        df = pd.DataFrame(all_rows).set_index("ts").sort_index()
        df = df[~df.index.duplicated(keep="last")]
        return df if len(df) >= min_bars else None
    except Exception:
        return None


def _paxg_klines_to_df(rows: List[List[Any]]) -> Optional[Any]:
    if not rows:
        return None
    recs = [
        {
            "ts": pd.Timestamp(int(k[0]), unit="ms", tz="UTC"),
            "Open": float(k[1]), "High": float(k[2]), "Low": float(k[3]),
            "Close": float(k[4]), "Volume": float(k[5]),
        }
        for k in rows
    ]
    df = pd.DataFrame(recs).set_index("ts").sort_index()
    df = df[~df.index.duplicated(keep="first")]
    return df if len(df) else None


def fetch_paxg(symbol: str, min_bars: int, max_batches: int = 6, interval: str = "1h") -> Optional[Any]:
    if not HAS_DATA_LIBS:
        return None
    all_rows: List[List[Any]] = []
    end_ms: Optional[int] = None
    try:
        for _ in range(max_batches):
            params: Dict[str, Any] = {"symbol": symbol, "interval": interval, "limit": 1000}
            if end_ms is not None:
                params["endTime"] = end_ms
            data = None
            delay = 0.6
            for _host in _BINANCE_HOSTS:
                for _ in range(2):
                    try:
                        r = _http_get(
                            f"{_host}/api/v3/klines", params=params, timeout=20,
                            headers={"User-Agent": f"signal-bot/{BOT_VERSION}"},
                        )
                        if r.status_code == 429:
                            time.sleep(delay)
                            delay = min(delay * 2, 5.0)
                            continue
                        r.raise_for_status()
                        data = r.json()
                        break
                    except Exception:
                        time.sleep(delay)
                        delay = min(delay * 2, 4.0)
                if data:
                    break
            if not isinstance(data, list) or not data:
                break
            all_rows = list(data) + all_rows
            earliest_open = int(data[0][0])
            if end_ms is not None and earliest_open >= end_ms:
                break
            end_ms = earliest_open - 1
            if len(all_rows) >= min_bars:
                break
            time.sleep(0.15)
        df = _paxg_klines_to_df(all_rows)
        if df is None or len(df) < min_bars:
            return None
        return df
    except Exception as e:
        logging.warning(f"[paxg] fetch failed: {e}")
        return None


def fetch_kraken_paxg(min_bars: int, interval_min: int = 60) -> Optional[Any]:
    if not HAS_DATA_LIBS:
        return None
    try:
        r = _http_get(
            "https://api.kraken.com/0/public/OHLC",
            params={"pair": "PAXGUSD", "interval": interval_min}, timeout=20,
            headers={"User-Agent": f"signal-bot/{BOT_VERSION}"},
        )
        res = (r.json() or {}).get("result", {})
        key = next((k for k in res if k != "last"), None)
        rows = res.get(key) if key else None
        if not rows:
            return None
        recs = [
            {
                "ts": pd.Timestamp(int(x[0]), unit="s", tz="UTC"),
                "Open": float(x[1]), "High": float(x[2]), "Low": float(x[3]),
                "Close": float(x[4]), "Volume": float(x[6]),
            }
            for x in rows
        ]
        df = pd.DataFrame(recs).set_index("ts").sort_index()
        df = df[~df.index.duplicated(keep="first")]
        return df if len(df) >= min_bars else None
    except Exception as e:
        logging.warning(f"[kraken-paxg] fetch failed: {e}")
        return None


def fetch_coinbase(product: str, granularity: int, min_bars: int, max_batches: int = 2) -> Optional[Any]:
    if not HAS_DATA_LIBS:
        return None
    try:
        all_rows = []
        end_dt = now_utc()
        for b in range(max_batches):
            if b > 0:
                time.sleep(0.15 if max_batches > 4 else 0.05)
            start_dt = pd.Timestamp(end_dt) - pd.Timedelta(seconds=granularity * 290)
            url = (
                f"https://api.exchange.coinbase.com/products/{product}/candles"
                f"?granularity={granularity}"
                f"&start={start_dt.strftime('%Y-%m-%dT%H:%M:%SZ')}"
                f"&end={end_dt.strftime('%Y-%m-%dT%H:%M:%SZ')}"
            )
            data = None
            delay = 0.6
            for _ in range(3):
                try:
                    r = _http_get(url, timeout=20, headers={"User-Agent": f"signal-bot/{BOT_VERSION}"})
                    if r.status_code == 429:
                        time.sleep(delay)
                        delay = min(delay * 2, 5.0)
                        continue
                    r.raise_for_status()
                    data = r.json()
                    break
                except Exception:
                    time.sleep(delay)
                    delay = min(delay * 2, 4.0)
            if isinstance(data, list) and data:
                all_rows.extend(data)
            else:
                break
            end_dt = start_dt.to_pydatetime()
            if max_batches <= 2 and len(all_rows) >= min_bars + 60:
                break
        if not all_rows:
            return None
        arr = sorted({row[0]: row for row in all_rows}.values(), key=lambda x: x[0])
        df = pd.DataFrame(arr, columns=["ts", "Low", "High", "Open", "Close", "Volume"])
        for c in ["Low", "High", "Open", "Close", "Volume"]:
            df[c] = df[c].astype(float)
        df.index = pd.to_datetime(df["ts"], unit="s", utc=True)
        df = df[["Open", "High", "Low", "Close", "Volume"]].dropna()
        return df if len(df) >= min_bars else None
    except Exception:
        return None


def sanitize_and_drop_unclosed(
    df: Any,
    interval: str,
    bar_sec: int,
    min_bars: int,
    instrument: str,
    check_stale: bool = True,
) -> Optional[Any]:
    if df is None or df.empty:
        return None
    now_ts = pd.Timestamp.now(tz="UTC")
    last_open = df.index[-1]
    if (now_ts - last_open).total_seconds() < bar_sec:
        df = df.iloc[:-1].copy()
    if len(df) < min_bars:
        return None
    if check_stale:
        last_close = df.index[-1] + pd.Timedelta(seconds=bar_sec)
        age_min = (now_ts - last_close).total_seconds() / 60.0
        limit = GLOBAL["stale_max_min"].get(interval, 150)
        if not market_open(instrument, for_monitoring=True):
            limit = max(limit, GLOBAL["closed_stale_extra_min"])
        if age_min > limit:
            logging.info(f"[sanitize] {instrument} {interval} stale closed age={age_min:.0f}m > {limit}m")
            return None
    return df


def resample_ohlcv(df: Any, rule_sec: int) -> Optional[Any]:
    if df is None or df.empty:
        return None
    freq = "4h" if rule_sec == 14400 else f"{rule_sec}s"
    agg = df.resample(freq, origin="epoch").agg({
        "Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum",
    }).dropna(subset=["Open", "High", "Low", "Close"])
    return agg if not agg.empty else None


def _finalize_xau_entry_df(
    df_ent: Optional[Any],
    src: Dict[str, Any],
    tf: Dict[str, Any],
    min_ent: int,
    instrument: str,
    history: bool,
    check_stale: bool,
) -> Optional[Any]:
    """v4.9.7 (audit #6 #4b): rantai pasca-fetch XAUUSD dari feed PAXG/Kraken/Coinbase
    kini SATU fungsi untuk mode SWING maupun SCALPING (paritas penuh — dulu filter
    CME + tangkap bar berjalan + kalibrasi spot HANYA ada di cabang SWING, sehingga
    SCALPING memakai PAXG tanpa kalibrasi & tanpa filter akhir pekan CME).
    Urutan: filter CME -> tangkap close bar BERJALAN -> sanitize -> kalibrasi spot."""
    if df_ent is not None and instrument == "XAUUSD" and src.get("type") in ("paxg", "kraken", "coinbase"):
        # FIX #3b: buang bar sepi akhir pekan (CME XAU tutup) agar indikator/backtest tidak terdistorsi
        _ny_idx = df_ent.index.tz_convert(NY_TZ)
        _wd = _ny_idx.day_of_week
        _hr = _ny_idx.hour
        _cme_ok = ~((_wd == 5) | ((_wd == 4) & (_hr >= 17)) | ((_wd == 6) & (_hr < 18)) | (_hr == 17))
        df_ent = df_ent.loc[_cme_ok]
        if df_ent.empty:
            df_ent = None
    # v4.9.3 (audit A2): tangkap harga bar BERJALAN (≈ live) SEBELUM bar jalan dibuang —
    # offset basis harus dihitung terhadap harga live feed, BUKAN close bar tertutup
    # yang bisa berumur 15-59 menit (menyeret pergerakan pasar masuk ke offset dan
    # membuat drift guard mengira pergeseran = 0).
    # v4.9.4 (audit #3 BUG#6): _raw_last_close hanya valid bila bar terakhir memang
    # BAR BERJALAN (umur < entry_sec).
    _raw_last_close = None
    if df_ent is not None and len(df_ent):
        try:
            _last_idx = df_ent.index[-1]
            _last_age_s = (pd.Timestamp.now(tz="UTC") - _last_idx.tz_convert("UTC")).total_seconds()
            if 0.0 <= _last_age_s < float(tf["entry_sec"]):
                _raw_last_close = float(df_ent["Close"].iloc[-1])
        except Exception:
            _raw_last_close = None
    df_ent = sanitize_and_drop_unclosed(df_ent, tf["entry"], tf["entry_sec"], min_ent, instrument, check_stale)
    # FIX #3a: kalibrasi basis PAXG->Spot hanya untuk eksekusi live (tidak menggeser bar backtest historis)
    if df_ent is not None and not history and src.get("spot_calibrate") and instrument == "XAUUSD":
        # v4.9.5 (audit #4 #3): tepat di awal jam bursa kadang belum menerbitkan
        # forming bar — pakai live ticker PAXG (mid) sebagai basis offset.
        if _raw_last_close is None:
            try:
                _q = None
                if src["type"] == "paxg":
                    _q = _fetch_binance_quote(src["symbol"])
                elif src["type"] == "kraken":
                    _q = _fetch_kraken_quote(src["symbol"])
                if _q is not None:
                    _raw_last_close = float(_q[0])
                    logging.info(f"[spot-cal] {instrument} {src['name']}: basis dari live ticker (forming bar belum tersedia)")
            except Exception as e:
                logging.debug("[bot] fallback non-fatal: %s", e)
                pass
        spot = _fetch_spot_xau()
        if spot and spot.get("mid") and _raw_last_close is None:
            logging.info(f"[spot-cal] {instrument} {src['name']}: bar berjalan & ticker tak tersedia -> kalibrasi DILEWATI (hindari offset dari bar basi)")
        if spot and spot.get("mid") and _raw_last_close is not None:
            off = round(float(spot["mid"]) - _raw_last_close, 2)
            cap = 0.005 * float(spot["mid"])
            if off != 0.0 and abs(off) <= cap:
                for _c in ("Open", "High", "Low", "Close"):
                    df_ent[_c] = (df_ent[_c] + off).round(2)
                logging.info(f"[spot-cal] {instrument} {src['name']} offset={off:+.2f} (src={spot['source']})")
            elif abs(off) > cap:
                logging.warning(f"[spot-cal] {instrument} {src['name']} offset {off:+.2f} > cap ±{cap:.2f} -> ditolak")
    return df_ent


def _fetch_from_src(
    src: Dict[str, Any],
    instrument: str,
    mode: str,
    history: bool,
    min_bars_override: Optional[int] = None,
) -> Tuple[Optional[Any], Optional[Any]]:
    tf = TIMEFRAMES[mode]
    df_htf = df_ent = None
    check_stale = not history

    if mode in ("SWING", "INTRADAY"):
        # v4.9.9 (R-12): INTRADAY (30m) ikut rantai SWING dengan parameter dari tf;
        # SWING 100% tidak berubah (interval & tgt sama seperti sebelumnya).
        _hist_min_ent = 12000 if mode == "INTRADAY" else 500
        if instrument == "NAS100" and mode == "INTRADAY" and history:
            # v4.9.16: NAS100:INTRADAY selalu 'insufficient history' — 30m yfinance
            # dibatasi ~59 hari (~650 bar kerja) sementara syarat lama minta 12000 bar.
            # 650 bar = ±50 hari perdagangan (cukup utk WF 2-3 fold); HTF diambil
            # TERPISAH dari 1h 720d lalu di-resample H4 agar EMA200 & struktur H4
            # matang penuh (bukan hasil resample dari 59 hari 30m yang bojong).
            min_ent = min_bars_override if min_bars_override else 650
        elif instrument == "XAUUSD" and mode == "INTRADAY" and history:
            # v4.9.17: XAUUSD:INTRADAY juga selalu 'insufficient history' — 12000 bar
            # 30m mustahil: TwelveData mentok ~9999 (paginasi plan) dan PAXG pasca-
            # filter CME hanya ~8100 dari 12000 raw; keduanya < 12000 -> ditolak.
            # 5500 bar pasca-CME (±114 hari 30m) = cukup utk 4 fold WF; HTF tetap
            # di-resample dari df_ent TERKALIBRASI (jalur baku di ekor fungsi).
            min_ent = min_bars_override if min_bars_override else 5500
        else:
            min_ent = min_bars_override if min_bars_override else (_hist_min_ent if history else tf["min_bars_entry"])
        min_htf = max(4, min_bars_override // 4) if min_bars_override else tf["min_bars_htf"]
        if src["type"] == "twelvedata":
            if instrument == "NAS100" and mode == "INTRADAY" and history:
                # v4.9.16: ikut jendela NAS100:INTRADAY (min_ent 650, bukan 12000)
                _td_out = 5000
            elif instrument == "XAUUSD" and mode == "INTRADAY" and history:
                # v4.9.17: tarik maksimal plan (10000, paginasi 3x5000) — 12000 tak tercapai
                _td_out = 10000
            else:
                # v4.9.19 (RN-038): live INTRADAY perlu 2000 bar 30m — 400 bar hanya
                # menghasilkan ~50 bar 4h setelah resample, di bawah min_bars_htf 160,
                # sehingga seluruh rantai selalu 'no fresh/sufficient data'.
                _td_out = (12000 if mode == "INTRADAY" else 10000) if history else (2000 if mode == "INTRADAY" else 400)
            df_ent = fetch_twelvedata(src["symbol"], tf["entry"], _td_out, min_ent)
        elif src["type"] == "yfinance":
            # yfinance 30m dibatasi ~59 hari oleh Yahoo; 1h+ boleh 720d
            p_ent = ("720d" if tf["entry_sec"] >= 3600 else "59d") if history else ("15d" if min_bars_override else tf["period_entry"])
            df_ent = fetch_yf(src["symbol"], tf["entry"], p_ent, min_ent)
        elif src["type"] == "coinbase":
            # granularity 1800s tidak didukung Coinbase -> pakai 900s lalu resample 2:1
            _gran = tf["entry_sec"] if tf["entry_sec"] in COINBASE_GRAN.values() else 900
            _need = min_ent if _gran == tf["entry_sec"] else min_ent * (tf["entry_sec"] // _gran)
            b_ent = 30 if history else (1 if min_bars_override else 4)
            df_ent = fetch_coinbase(src["symbol"], _gran, _need, max_batches=b_ent)
            if df_ent is not None and _gran != tf["entry_sec"]:
                df_ent = resample_ohlcv(df_ent, tf["entry_sec"])
        elif src["type"] == "paxg":
            # v4.9.4 (audit #3 BUG#8a): 5000 bar mentah -> ~3400 setelah filter CME
            # (weekend + jam 17 NY) = hanya 2 fold. 8500 -> ~5800 bar = 3 fold.
            # v4.9.9 (R-12): interval 30m utk INTRADAY (12000 raw -> ~8100 pasca-CME = 4 fold).
            # v4.9.17: XAUUSD:INTRADAY history -> tgt 11000 raw (±7400 pasca-CME >=
            # min_ent 5500) dgn max_batches=12; 12000 raw tak pernah tercapai PAXG.
            if instrument == "XAUUSD" and mode == "INTRADAY" and history:
                tgt = max(min_ent, 11000)
                df_ent = fetch_paxg(src["symbol"], tgt, max_batches=12, interval=tf["entry"])
            else:
                _tgt_hist = 12000 if mode == "INTRADAY" else 8500
                # v4.9.19 (RN-038): live INTRADAY wajib menarik cukup bar 30m agar
                # resample HTF 4h memenuhi min_bars_htf (160 x 8 / rasio-CME ~0.68
                # = ~1920 raw). Dulu tgt = min_ent (240) -> batch pertama 1000 bar
                # pasca-CME ~681 -> HTF ~93 bar < 160 -> SEMUA sumber selalu gagal.
                _tgt_live = (
                    max(min_ent, (tf["min_bars_htf"] * (tf["htf_sec"] // tf["entry_sec"]) * 3) // 2)
                    if mode == "INTRADAY" else min_ent
                )
                tgt = max(min_ent, _tgt_hist) if history else _tgt_live
                df_ent = fetch_paxg(src["symbol"], tgt, max_batches=(13 if mode == "INTRADAY" else 9) if history else 2, interval=tf["entry"])
        elif src["type"] == "kraken":
            df_ent = fetch_kraken_paxg(min_ent, interval_min=int(tf["entry_sec"] // 60))

        # v4.9.7 (audit #6 #4b): seluruh rantai pasca-fetch dipindah ke helper bersama
        # _finalize_xau_entry_df (paritas penuh dgn cabang SCALPING).
        df_ent = _finalize_xau_entry_df(df_ent, src, tf, min_ent, instrument, history, check_stale)
        # v4.9.16: NAS100:INTRADAY (history, sumber yfinance/twelvedata) — HTF diambil
        # terpisah dari 1h 720d (bukan resample dari 30m 59 hari) supaya EMA200 dan
        # struktur H4 matang penuh. Sanitize dilakukan utk keduanya; multiplier/offset
        # tetap diterapkan di ekor fungsi seperti jalur standar.
        if (
            instrument == "NAS100" and mode == "INTRADAY" and history
            and src["type"] in ("yfinance", "twelvedata")
        ):
            if src["type"] == "twelvedata":
                _nas_1h = fetch_twelvedata(src["symbol"], "1h", 5000, min_htf * 2)
            else:
                _nas_1h = fetch_yf(src["symbol"], "1h", "720d", min_htf * 2)
            _nas_1h = sanitize_and_drop_unclosed(
                _nas_1h, "1h", 3600, max(4, (min_htf * 2) // 6), instrument, check_stale
            )
            df_htf = resample_ohlcv(_nas_1h, tf["htf_sec"]) if _nas_1h is not None else None
        if df_ent is not None:
            if df_htf is None:
                df_htf = resample_ohlcv(df_ent, tf["htf_sec"])
            df_htf = sanitize_and_drop_unclosed(df_htf, tf["htf"], tf["htf_sec"], min_htf, instrument, check_stale)
    else:
        min_ent = min_bars_override if min_bars_override else (450 if history else tf["min_bars_entry"])
        min_htf = max(4, min_bars_override // 4) if min_bars_override else (220 if history else tf["min_bars_htf"])
        if src["type"] == "twelvedata":
            df_ent = fetch_twelvedata(src["symbol"], tf["entry"], 10000 if history else 350, min_ent)
            if df_ent is not None and history:
                df_htf = resample_ohlcv(df_ent, tf["htf_sec"])
            else:
                df_htf = fetch_twelvedata(src["symbol"], tf["htf"], 300, min_htf)
                if df_htf is None and df_ent is not None:
                    df_htf = resample_ohlcv(df_ent, tf["htf_sec"])
        elif src["type"] == "yfinance":
            p_htf = "720d" if history else tf["period_htf"]
            p_ent = "59d" if history else tf["period_entry"]
            df_htf = fetch_yf(src["symbol"], tf["htf"], p_htf, min_htf)
            df_ent = fetch_yf(src["symbol"], tf["entry"], p_ent, min_ent)
        elif src["type"] == "paxg":
            # v4.9.7 (audit #6 #4b): paritas SWING — PAXG kini didukung di SCALPING
            # v4.9.9 (BUGFIX laten): fetch_paxg sebelumnya HARDCODE "1h" — SCALPING (15m)
            # menerima bar 1h tanpa resample (bar salah label TF). Kini ikut tf["entry"].
            tgt = max(min_ent, 8500) if history else min_ent
            df_ent = fetch_paxg(src["symbol"], tgt, max_batches=9 if history else 2, interval=tf["entry"])
        elif src["type"] == "coinbase":
            # v4.9.12 (audit #7 #2): handler coinbase di cabang SCALPING — dulu
            # BTCUSD/ETHUSD sumber coinbase selalu (None, None) dan diam-diam
            # jatuh ke yfinance (maks 59 hari).
            _gran = tf["entry_sec"] if tf["entry_sec"] in COINBASE_GRAN.values() else 900
            _need = min_ent if _gran == tf["entry_sec"] else min_ent * (tf["entry_sec"] // _gran)
            b_ent = 30 if history else (1 if min_bars_override else 4)
            df_ent = fetch_coinbase(src["symbol"], _gran, _need, max_batches=b_ent)
            if df_ent is not None and _gran != tf["entry_sec"]:
                df_ent = resample_ohlcv(df_ent, tf["entry_sec"])
        elif src["type"] == "kraken":
            df_ent = fetch_kraken_paxg(min_ent, interval_min=int(tf["entry_sec"] // 60))
        # v4.9.12 (audit #7 #1 KRITIS): kalibrasi spot df_ent HARUS terjadi SEBELUM
        # resample HTF — dulu df_htf dibangun dari PAXG/Kraken MENTAH sementara
        # df_ent sudah digeser ke Spot, sehingga level HTF (bear_ob/bull_ob/htf_sh/
        # htf_sl + zona 5-lapis) meleset sebesar basis PAXG-Spot vs LTF terkalibrasi.
        # v4.9.7 (audit #6 #4b): paritas penuh — CME filter + kalibrasi spot di SCALPING
        # (dulu SCALPING memakai PAXG mentah tanpa kalibrasi & tanpa filter CME)
        df_ent = _finalize_xau_entry_df(df_ent, src, tf, min_ent, instrument, history, check_stale)
        # v4.9.9 (BUGFIX laten): paxg/kraken di cabang SCALPING tidak pernah mengisi
        # df_htf -> source selalu None dan dilompati diam-diam. Bangun HTF dari resample.
        # v4.9.12: kini dibangun dari df_ent TERKALIBRASI, dan coinbase ikut didukung.
        if df_htf is None and df_ent is not None and src["type"] in ("paxg", "kraken", "coinbase"):
            df_htf = resample_ohlcv(df_ent, tf["htf_sec"])
        df_htf = sanitize_and_drop_unclosed(df_htf, tf["htf"], tf["htf_sec"], min_htf, instrument, check_stale)

    if df_htf is not None and df_ent is not None:
        mul, off = src.get("multiplier", 1.0), src.get("offset", 0.0)
        if mul != 1.0 or off != 0.0:
            for df_x in (df_htf, df_ent):
                for col in ["Open", "High", "Low", "Close"]:
                    df_x[col] = df_x[col] * mul + off
        return df_htf, df_ent
    return None, None


def fetch_pair_locked(
    instrument: str,
    mode: str,
    history: bool = False,
    preferred_source: Optional[str] = None,
    min_bars_override: Optional[int] = None,
    allow_fallback_if_locked_fails: bool = False,
) -> Tuple[Optional[Any], Optional[Any], Optional[str]]:
    groups = list(INSTRUMENTS[instrument]["source_groups"])
    if preferred_source:
        pref_name = preferred_source.split(":")[0]
        matched = [g for g in groups if g["name"] == pref_name]
        if matched:
            others = [g for g in groups if g["name"] != pref_name]
            groups = matched + (others if allow_fallback_if_locked_fails else [])
    elif history:
        groups = sorted(groups, key=lambda g: 0 if g["type"] in ("twelvedata", "paxg", "kraken", "coinbase") else 1)
    for src in groups:
        df_htf, df_ent = _fetch_from_src(src, instrument, mode, history, min_bars_override=min_bars_override)
        if df_htf is not None and df_ent is not None:
            return df_htf, df_ent, f"{src['name']}:{src['symbol']}"
    return None, None, None


# ==============================================================================
# INDICATORS & SIGNAL ENGINE
# ==============================================================================
def _hurst_exponent(prices: Any, max_lag: int = 20) -> Optional[float]:
    try:
        p = np.asarray(prices, dtype=float)
        p = p[np.isfinite(p)]
        if p.size < max_lag * 4:
            return None
        lp = np.log(p)
        lags = np.arange(2, max_lag + 1)
        var = np.array([np.var(lp[l:] - lp[:-l]) for l in lags])
        ok = var > 0
        if ok.sum() < 5:
            return None
        slope = np.polyfit(np.log(lags[ok]), np.log(var[ok]), 1)[0]
        return round(float(0.5 * slope), 3)
    except Exception:
        return None


def compute_indicators(df: Any, vwap_win: int = 24) -> Any:
    df = df.copy()
    close, high, low = df["Close"], df["High"], df["Low"]
    raw_vol = df["Volume"].astype(float)

    causal_pos_vol = raw_vol.where(raw_vol > 0, np.nan).shift(1).rolling(20, min_periods=1).median()
    vol = raw_vol.where(raw_vol > 0, causal_pos_vol).fillna(1.0).clip(lower=1e-9)

    df["ema20"]  = close.ewm(span=20,  adjust=False).mean()
    df["ema50"]  = close.ewm(span=50,  adjust=False).mean()
    df["ema200"] = close.ewm(span=200, min_periods=80, adjust=False).mean()

    prev_close = close.shift(1)
    tr = pd.concat([(high - low), (high - prev_close).abs(), (low - prev_close).abs()], axis=1).max(axis=1)
    df["atr14"] = tr.ewm(alpha=1.0 / 14.0, min_periods=14, adjust=False).mean()

    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1.0 / 14.0, min_periods=14, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1.0 / 14.0, min_periods=14, adjust=False).mean()
    df["rsi14"] = 100.0 - (100.0 / (1.0 + gain / (loss + 1e-10)))

    up_move, down_move = high.diff(), -low.diff()
    plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)
    rma_tr = tr.ewm(alpha=1.0 / 14.0, min_periods=14, adjust=False).mean()
    plus_di = 100.0 * pd.Series(plus_dm, index=df.index).ewm(alpha=1.0 / 14.0, min_periods=14, adjust=False).mean() / (rma_tr + 1e-10)
    minus_di = 100.0 * pd.Series(minus_dm, index=df.index).ewm(alpha=1.0 / 14.0, min_periods=14, adjust=False).mean() / (rma_tr + 1e-10)
    dx = 100.0 * (plus_di - minus_di).abs() / (plus_di + minus_di + 1e-10)
    df["plus_di"], df["minus_di"] = plus_di, minus_di
    df["adx14"] = dx.ewm(alpha=1.0 / 14.0, min_periods=14, adjust=False).mean()

    net_move = (close - close.shift(20)).abs()
    path_sum = close.diff().abs().rolling(20).sum()
    df["er20"] = (net_move / (path_sum + 1e-10)).fillna(0.0)
    df["atr_pct_rank"] = df["atr14"].rolling(100, min_periods=30).apply(
        lambda s: float(np.mean(s <= s[-1])), raw=True
    ).fillna(0.5)

    med20 = close.shift(1).rolling(20).median()
    mad20 = close.shift(1).rolling(20).apply(lambda s: float(np.median(np.abs(s - np.median(s)))), raw=True)
    df["mad_zscore20"] = (close - med20) / (mad20 * 1.4826 + 1e-9)
    df["slope20"] = df["ema20"].diff(5) / 5.0

    # v4.9.3 (audit C2): median volume mengecualikan bar volume-0 (bar nol menurunkan
    # median & membuat vol_ratio melonjak semu).
    vol_med = raw_vol.where(raw_vol > 0, np.nan).shift(1).rolling(20, min_periods=10).median()
    df["vol_ratio"] = np.where((raw_vol > 0) & (vol_med > 0), raw_vol / (vol_med + 1e-9), 1.0)

    tp = (high + low + close) / 3.0
    pv_sum = (tp * vol).rolling(vwap_win, min_periods=1).sum()
    v_sum = vol.rolling(vwap_win, min_periods=1).sum()
    vwap = pv_sum / (v_sum + 1e-9)
    vwap_var = ((tp - vwap) ** 2 * vol).rolling(vwap_win, min_periods=1).sum() / (v_sum + 1e-9)
    vwap_std = np.sqrt(vwap_var.clip(lower=0.0))

    real_v_sum = raw_vol.where(raw_vol > 0, 0.0).rolling(vwap_win, min_periods=1).sum()
    no_real_vol = ~(real_v_sum > 0)
    df["vwap"] = np.where(no_real_vol, np.nan, vwap)
    df["vwap_z"] = np.where(no_real_vol, 0.0, np.where(vwap_std > 1e-9, (close - vwap) / vwap_std, 0.0))

    bb_std = close.rolling(20, min_periods=20).std(ddof=0)
    bb_w = 4.0 * bb_std
    kc_w = 3.0 * df["atr14"]
    df["squeeze_ratio"] = np.where(kc_w > 1e-9, bb_w / kc_w, 1.0)
    df["squeeze_ratio"] = df["squeeze_ratio"].fillna(1.0)
    return df


def extract_arrays(df: Any) -> Dict[str, Any]:
    cols = (
        "Open", "High", "Low", "Close", "Volume",
        "ema20", "ema50", "ema200", "atr14", "rsi14",
        "plus_di", "minus_di", "adx14", "er20",
        "atr_pct_rank", "mad_zscore20", "slope20", "vol_ratio",
        "vwap", "vwap_z", "squeeze_ratio",
    )
    return {c: df[c].to_numpy(dtype=float) for c in cols}


def extract_causal_swings(df: Any, lookback: int = 3) -> Tuple[Any, Any]:
    n = len(df)
    highs, lows = df["High"].to_numpy(dtype=float), df["Low"].to_numpy(dtype=float)
    last_sh, last_sl = np.full(n, np.nan), np.full(n, np.nan)
    cur_h = cur_l = np.nan
    for i in range(n):
        k = i - lookback
        if k >= lookback:
            if highs[k] == np.max(highs[k - lookback : k + lookback + 1]):
                cur_h = highs[k]
            if lows[k] == np.min(lows[k - lookback : k + lookback + 1]):
                cur_l = lows[k]
        last_sh[i], last_sl[i] = cur_h, cur_l
    return last_sh, last_sl


def align_htf_idx(htf_close_ts: Any, ent_close_ts: float) -> int:
    return int(np.searchsorted(htf_close_ts, ent_close_ts, side="right")) - 1


def detect_regime_vals(adx: float, er: float, atr: float, rk: float, e20: float, e50: float) -> str:
    if not (math.isfinite(atr) and atr > 0):
        return "UNKNOWN"
    if rk < 0.12 and er < 0.24 and adx < 19.0:
        return "CHOPPY"
    ema_sep_atr = abs(e20 - e50) / max(atr, 1e-9)
    if (
        (adx >= 21.0 and er >= 0.22)
        or (adx >= 26.0 and er >= 0.15 and ema_sep_atr >= 0.35)
        or (er >= 0.35 and ema_sep_atr >= 0.45)
    ):
        return "TREND"
    if adx < 18.0 and er < 0.22:
        return "CHOPPY"
    return "RANGE"


def spike_ok_arr(closes: Any, idx: int) -> bool:
    if idx < 25:
        return True
    win = closes[idx - 24 : idx + 1]
    rets = np.diff(win) / np.maximum(win[:-1], 1e-9)
    base, cur = rets[:-1], float(rets[-1])
    med = float(np.median(base))
    mad = float(np.median(np.abs(base - med)))
    return abs(cur - med) / max(mad * 1.4826, 1e-6) < GLOBAL["spike_mad_threshold"]


def _fresh_bos_bars_ago_v4(
    htf_a: Dict[str, Any],
    htf_sh: Any,
    htf_sl: Any,
    htf_idx: int,
    direction: str,
) -> Optional[int]:
    def is_broken_at(idx: int, d: str) -> bool:
        sw = htf_sh[idx] if d == "BUY" else htf_sl[idx]
        if not math.isfinite(sw):
            return False
        c, o = float(htf_a["Close"][idx]), float(htf_a["Open"][idx])
        rng = max(float(htf_a["High"][idx]) - float(htf_a["Low"][idx]), 1e-9)
        if abs(c - o) / rng < 0.25:
            return False
        return (c > sw * (1.0 + 1e-5) and c > o) if d == "BUY" else (c < sw * (1.0 - 1e-5) and c < o)

    opp_dir = "SELL" if direction == "BUY" else "BUY"
    max_look = min(int(GLOBAL["bos_fresh_max_bars"]), htf_idx - 1)
    for b in range(0, max_look + 1):
        k = htf_idx - b
        if is_broken_at(k, opp_dir):
            return None
        if is_broken_at(k, direction):
            prev_sw = htf_sh[k - 1] if direction == "BUY" else htf_sl[k - 1]
            if not math.isfinite(prev_sw) or not is_broken_at(k - 1, direction):
                return b
    return None


def _dxy_intraday_impulse(ttl_sec: float = 900.0) -> Optional[Dict[str, Any]]:
    """Evaluasi momentum DXY 1h intraday (keyless via yfinance DX-Y.NYB / fallback UUP) sebagai filter lintas-aset XAUUSD."""
    if not HAS_DATA_LIBS:
        return None
    now_s = time.time()
    cached = _DXY_CACHE.get("1h")
    if cached and (now_s - float(cached.get("ts", 0.0))) < ttl_sec:
        return cached.get("data")
    df = None
    src = "n/a"
    for sym in ("DX-Y.NYB", "UUP"):
        df = fetch_yf(sym, "1h", "10d", 40)
        if df is not None and len(df) >= 40:
            src = sym
            break
    if df is None:
        _DXY_CACHE["1h"] = {"ts": now_s, "data": None}
        return None
    try:
        df = compute_indicators(df)
        c = float(df["Close"].iloc[-1])
        e20 = float(df["ema20"].iloc[-1])
        e50 = float(df["ema50"].iloc[-1])
        atr = float(df["atr14"].iloc[-1])
        rsi = float(df["rsi14"].iloc[-1])
        if not (math.isfinite(c) and math.isfinite(e20) and math.isfinite(e50) and math.isfinite(atr) and atr > 0):
            return None
        z = (c - e20) / atr
        if c > e20 > e50:
            trend = "BULL"
        elif c < e20 < e50:
            trend = "BEAR"
        else:
            trend = "NEUTRAL"
        res = {"trend": trend, "z": round(z, 2), "rsi": round(rsi, 1), "close": round(c, 3), "src": src}
        _DXY_CACHE["1h"] = {"ts": now_s, "data": res}
        return res
    except Exception:
        return None


def evaluate_bar_pair_arrays(
    htf_a: Dict[str, Any], htf_sh: Any, htf_sl: Any, htf_idx: int,
    ent_a: Dict[str, Any], ent_idx: int, threshold: int,
    instrument: Optional[str] = None,
    live_spread_pts: Optional[float] = None,
    compute_diag: bool = True,
) -> Tuple[Optional[Tuple[str, int, str, str, Dict[str, float]]], str]:
    don_n = int(GLOBAL["donchian_bars"])
    if htf_idx < 80 or ent_idx < max(60, don_n + 1):
        return None, "warmup<80"
    if not (spike_ok_arr(htf_a["Close"], htf_idx) and spike_ok_arr(ent_a["Close"], ent_idx)):
        return None, "spike_guard"
    if not (math.isfinite(htf_sh[htf_idx]) and math.isfinite(htf_sl[htf_idx])):
        return None, "awaiting_swing"

    atr = float(ent_a["atr14"][ent_idx])
    he200 = float(htf_a["ema200"][htf_idx])
    ec = float(ent_a["Close"][ent_idx])
    if not math.isfinite(atr) or atr <= 0 or not math.isfinite(he200):
        return None, "invalid_atr_or_ema200"

    if instrument is not None:
        base_sp = float(GLOBAL["spread_pts"].get(instrument, 0.0))
        sp = float(live_spread_pts) if live_spread_pts is not None else base_sp
        if base_sp > 0 and sp > float(GLOBAL["max_spread_mult"]) * base_sp:
            return None, f"spread_spike ({sp:.2f}>{GLOBAL['max_spread_mult']*base_sp:.2f})"
        fee_bps = float(GLOBAL["taker_fee_bps"].get(instrument, 0.0))
        fee_pts = ec * fee_bps / 10000.0
        rt_cost = sp + 2.0 * float(GLOBAL["slippage_pts"].get(instrument, 0.0)) + 2.0 * fee_pts
        if rt_cost > 0 and atr < float(GLOBAL["min_atr_cost_mult"]) * rt_cost:
            return None, f"low_atr_vs_cost ({atr:.2f}<{GLOBAL['min_atr_cost_mult']*rt_cost:.2f})"

    # R-19 (RN-020): knob riset varian filter — dibaca RUNTIME agar runner riset
    # bisa berganti varian tanpa re-import. DEFAULT = perilaku produksi saat ini
    # (ketat). Jangan di-set di produksi tanpa bukti RN-020.
    _fx_adx_off = os.getenv("BOT_FX_ADX_COLLAPSE_OFF", "0") == "1"
    _fx_pb_slope_off = os.getenv("BOT_FX_PB_SLOPE_OFF", "0") == "1"

    adx = float(htf_a["adx14"][htf_idx])
    prev_adx = float(htf_a["adx14"][htf_idx - 2])
    er = float(htf_a["er20"][htf_idx])
    htf_atr = float(htf_a["atr14"][htf_idx])
    htf_rk = float(htf_a["atr_pct_rank"][htf_idx])
    he20 = float(htf_a["ema20"][htf_idx])
    he50 = float(htf_a["ema50"][htf_idx])
    hc = float(htf_a["Close"][htf_idx])

    regime = detect_regime_vals(adx, er, htf_atr, htf_rk, he20, he50)
    if regime in ("CHOPPY", "UNKNOWN"):
        return None, f"regime={regime} (skip chop)"
    if adx < 18.0 or (
        not _fx_adx_off and math.isfinite(prev_adx) and adx < prev_adx - 3.0 and adx < 24.0
    ):
        return None, f"adx_collapsing ({adx:.1f}<{prev_adx:.1f})"
    if htf_idx >= 12:
        _htf_rng12 = float(np.max(htf_a["High"][htf_idx - 11 : htf_idx + 1]) - np.min(htf_a["Low"][htf_idx - 11 : htf_idx + 1]))
        if _htf_rng12 / max(htf_atr, 1e-9) < 2.0 and abs(he20 - he50) / max(htf_atr, 1e-9) < 0.25:
            return None, "htf_tight_chop"

    htf_trend = 1 if he20 > he50 else -1
    eo = float(ent_a["Open"][ent_idx])
    eh = float(ent_a["High"][ent_idx])
    el = float(ent_a["Low"][ent_idx])
    prev_c = float(ent_a["Close"][ent_idx - 1])

    c_rng = max(eh - el, 1e-9)
    if c_rng > float(GLOBAL["max_candle_atr"]) * atr:
        return None, f"climax_candle ({c_rng/atr:.1f}xATR)"
    close_pos = (ec - el) / c_rng
    body_ratio = abs(ec - eo) / c_rng
    up_wick_r = (eh - max(ec, eo)) / c_rng
    lo_wick_r = (min(ec, eo) - el) / c_rng

    ee20 = float(ent_a["ema20"][ent_idx])
    ee50 = float(ent_a["ema50"][ent_idx])
    slope = float(ent_a["slope20"][ent_idx])
    rsi = float(ent_a["rsi14"][ent_idx])
    mad_z = float(ent_a["mad_zscore20"][ent_idx]) if math.isfinite(ent_a["mad_zscore20"][ent_idx]) else 0.0
    vwap_ok = math.isfinite(ent_a["vwap"][ent_idx])
    vwap = float(ent_a["vwap"][ent_idx]) if vwap_ok else float("nan")
    vwap_z = float(ent_a["vwap_z"][ent_idx]) if vwap_ok else 0.0
    sq_ratio = float(ent_a["squeeze_ratio"][ent_idx])
    pdi = float(htf_a["plus_di"][htf_idx])
    mdi = float(htf_a["minus_di"][htf_idx])
    ent_atr_rk = float(ent_a["atr_pct_rank"][ent_idx])
    dist_e20_atr = abs(ec - ee20) / max(atr, 1e-9)
    vol_ratio = float(ent_a["vol_ratio"][ent_idx])
    has_vol = float(ent_a["Volume"][ent_idx]) > 1.5

    hi20 = float(np.max(ent_a["High"][ent_idx - don_n : ent_idx]))
    lo20 = float(np.min(ent_a["Low"][ent_idx - don_n : ent_idx]))
    vol_ok = (not has_vol) or (vol_ratio >= 1.10)
    brk_qual_ok = (regime == "TREND") or (adx >= 20.5 and ent_atr_rk >= 0.35 and sq_ratio >= 0.90 and vol_ok)

    max_wick = float(GLOBAL["max_wick_ratio"])
    bull_brk = (
        brk_qual_ok and (ec > hi20) and (prev_c <= hi20)
        and (ee20 >= ee50 or ec > ee50)
        and (close_pos >= 0.60) and (body_ratio >= 0.38)
        and (up_wick_r <= max_wick)
        and (dist_e20_atr <= float(GLOBAL["max_dist_ema20_atr"]))
    )
    bear_brk = (
        brk_qual_ok and (ec < lo20) and (prev_c >= lo20)
        and (ee20 <= ee50 or ec < ee50)
        and (close_pos <= 0.40) and (body_ratio >= 0.38)
        and (lo_wick_r <= max_wick)
        and (dist_e20_atr <= float(GLOBAL["max_dist_ema20_atr"]))
    )

    bull_pb = (
        regime == "TREND" and htf_trend == 1 and hc > he50 and he50 > he200 and pdi > mdi
        and ee20 > ee50 and (_fx_pb_slope_off or slope > 0)
        and (ee50 - 0.35 * atr <= el <= ee20 + 0.25 * atr)
        and ec > ee20 and ec > eo and close_pos >= 0.62 and body_ratio >= 0.40
        and (up_wick_r <= max_wick) and 40.0 <= rsi <= 65.0
    )
    bear_pb = (
        regime == "TREND" and htf_trend == -1 and hc < he50 and he50 < he200 and mdi > pdi
        and ee20 < ee50 and (_fx_pb_slope_off or slope < 0)
        and (ee20 - 0.25 * atr <= eh <= ee50 + 0.35 * atr)
        and ec < ee20 and ec < eo and close_pos <= 0.38 and body_ratio >= 0.40
        and (lo_wick_r <= max_wick) and 35.0 <= rsi <= 60.0
    )

    bos_buy = _fresh_bos_bars_ago_v4(htf_a, htf_sh, htf_sl, htf_idx, "BUY")
    bos_sell = _fresh_bos_bars_ago_v4(htf_a, htf_sh, htf_sl, htf_idx, "SELL")

    # Paritas 5-Lapis (Sweep+Reclaim LTF & Order Block HTF kausal tanpa lookahead)
    bull_sweep = (
        ent_idx >= 12
        and el < float(np.min(ent_a["Low"][ent_idx - 10 : ent_idx]))
        and ec > ee20 and ec > eo and close_pos >= 0.65
    )
    bear_sweep = (
        ent_idx >= 12
        and eh > float(np.max(ent_a["High"][ent_idx - 10 : ent_idx]))
        and ec < ee20 and ec < eo and close_pos <= 0.35
    )
    bull_ob: Optional[Tuple[float, float]] = None
    bear_ob: Optional[Tuple[float, float]] = None
    if htf_idx >= 24:
        for _k in range(htf_idx - 20, htf_idx - 1):
            _o = float(htf_a["Open"][_k])
            _h = float(htf_a["High"][_k])
            _l = float(htf_a["Low"][_k])
            _c = float(htf_a["Close"][_k])
            _cn = float(htf_a["Close"][_k + 1])
            if _c < _o and (_cn - _h) >= 0.8 * htf_atr:
                if float(np.min(htf_a["Close"][_k + 1 : htf_idx + 1])) >= _l:
                    bull_ob = (_l, _h)
            elif _c > _o and (_l - _cn) >= 0.8 * htf_atr:
                if float(np.max(htf_a["Close"][_k + 1 : htf_idx + 1])) <= _h:
                    bear_ob = (_l, _h)

    in_bull_ob = bull_ob is not None and (bull_ob[0] - 0.35 * htf_atr <= el <= bull_ob[1] + 0.35 * htf_atr)
    in_bear_ob = bear_ob is not None and (bear_ob[0] - 0.35 * htf_atr <= eh <= bear_ob[1] + 0.35 * htf_atr)

    bull_ob_sweep = (
        regime == "TREND" and htf_trend == 1 and hc > he50 and he50 > he200 and pdi > mdi
        and bull_sweep and (in_bull_ob or el <= ee50 + 0.20 * atr)
        and ec > ee50 and body_ratio >= 0.42 and (up_wick_r <= max_wick) and 38.0 <= rsi <= 66.0
    )
    bear_ob_sweep = (
        regime == "TREND" and htf_trend == -1 and hc < he50 and he50 < he200 and mdi > pdi
        and bear_sweep and (in_bear_ob or eh >= ee50 - 0.20 * atr)
        and ec < ee50 and body_ratio >= 0.42 and (lo_wick_r <= max_wick) and 34.0 <= rsi <= 62.0
    )

    sb = ss = 0
    if htf_trend == 1 and hc > he50:
        sb += 18
    elif htf_trend == 1:
        sb += 8
    if htf_trend == -1 and hc < he50:
        ss += 18
    elif htf_trend == -1:
        ss += 8

    if hc > he200 and he50 > he200:
        sb += 18
    elif hc > he200:
        sb += 10
    if hc < he200 and he50 < he200:
        ss += 18
    elif hc < he200:
        ss += 10

    if bull_brk or bull_pb or bull_ob_sweep:
        sb += 24
    if bear_brk or bear_pb or bear_ob_sweep:
        ss += 24

    if bos_buy is not None:
        sb += 10 if bos_buy <= 6 else 6
    if bos_sell is not None:
        ss += 10 if bos_sell <= 6 else 6

    if pdi > mdi:
        sb += 12 if regime == "TREND" else 6
    if mdi > pdi:
        ss += 12 if regime == "TREND" else 6

    if ec > ee20 and slope > 0:
        sb += 8
    if ec < ee20 and slope < 0:
        ss += 8

    if vwap_ok:
        if ec >= vwap and vwap_z <= 1.8:
            sb += 5
        if ec <= vwap and vwap_z >= -1.8:
            ss += 5

    if (bull_brk or bull_pb or bull_ob_sweep) and has_vol and vol_ratio >= 1.25:
        sb += 5
    if (bear_brk or bear_pb or bear_ob_sweep) and has_vol and vol_ratio >= 1.25:
        ss += 5

    # Alignment slope makro HTF EMA50 (proksi tren D1/12h kausal tanpa extra fetch)
    if htf_idx >= 86:
        he50_prev = float(htf_a["ema50"][htf_idx - 6])
        if math.isfinite(he50_prev):
            he50_chg_atr = (he50 - he50_prev) / max(htf_atr, 1e-9)
            if he50_chg_atr >= 0.15 and hc > he50 > he200:
                sb += 5
            elif he50_chg_atr <= -0.35:
                sb -= 6
            if he50_chg_atr <= -0.15 and hc < he50 < he200:
                ss += 5
            elif he50_chg_atr >= 0.35:
                ss -= 6

    if (bull_brk or bull_pb or bull_ob_sweep) and (bull_sweep or in_bull_ob):
        sb += 6
    if (bear_brk or bear_pb or bear_ob_sweep) and (bear_sweep or in_bear_ob):
        ss += 6

    # v4.9.16 (RN-022): Zuhri Formalism dual-engine — poin resonansi kausal
    # ditambahkan ke skor sb/ss SEBELUM seleksi threshold (setelah semua kontribusi skor lain), sehingga Walk-Forward
    # (precompute_signals_for_threshold) dan Live (evaluate_signal) memakai
    # mesin yang identik (paritas 100% by construction).
    _zf: Optional[Dict[str, Any]] = None
    if ZF_ENGINE_ENABLED:
        _zf = _compute_zf_features(ent_a, htf_a, ent_idx, htf_idx, instrument)
        sb += max(0, _zf["zf_bull_pts"])
        ss += max(0, _zf["zf_bear_pts"])

    hu = _hurst_exponent(ent_a["Close"][max(0, ent_idx - 299) : ent_idx + 1]) if compute_diag else None
    hu_s = f"{hu:.2f}" if hu is not None else "n/a"
    _zf_s = f" zf={_zf['zf_bull_pts']:+d}/{_zf['zf_bear_pts']:+d}" if _zf is not None else ""
    diag = f"regime={regime} adx={adx:.1f} er={er:.2f} hu={hu_s} rsi={rsi:.1f} vwap_z={vwap_z:+.1f} sb={sb} ss={ss}{_zf_s}"

    _zf_snap_path = False
    if htf_trend == 1 and sb >= threshold and sb >= ss + 10:
        direction, score = "BUY", sb
    elif htf_trend == -1 and ss >= threshold and ss >= sb + 10:
        direction, score = "SELL", ss
    elif _zf is not None and _zf["snap_dir"] != 0:
        # v4.9.16 (RN-022): jalur reversion ekstrem ZF_SNAPBACK — dipakai HANYA bila
        # sinyal tren normal tidak terpenuhi. Skor konservatif: dasar max(threshold,72)
        # + bonus decay (maks 92), sehingga tidak pernah menang tier A+ otomatis.
        direction = "BUY" if _zf["snap_dir"] == 1 else "SELL"
        score = min(92, max(threshold, 72) + int(round(4.0 * _zf["decay"])))
        _zf_snap_path = True
    else:
        return None, f"{diag} (score<{threshold})"

    setup_name: Optional[str] = None
    if direction == "BUY":
        setup_name = (
            "BREAKOUT" if bull_brk
            else ("OB_SWEEP_RECLAIM" if bull_ob_sweep
                  else ("PULLBACK_SWEEP" if (bull_pb and bull_sweep) else ("PULLBACK" if bull_pb else None)))
        )
    else:
        setup_name = (
            "BREAKOUT" if bear_brk
            else ("OB_SWEEP_RECLAIM" if bear_ob_sweep
                  else ("PULLBACK_SWEEP" if (bear_pb and bear_sweep) else ("PULLBACK" if bear_pb else None)))
        )

    if setup_name is None:
        if _zf_snap_path:
            setup_name = "ZF_SNAPBACK"
        else:
            return None, f"{diag} (no breakout/pullback)"
    if setup_name == "BREAKOUT":
        _hu_chk = hu if hu is not None else _hurst_exponent(ent_a["Close"][max(0, ent_idx - 299) : ent_idx + 1])
        _fx_hurst_min = float(os.getenv("BOT_FX_HURST_MIN", "0.44"))  # R-19 (RN-020): knob riset
        if _hu_chk is not None and _hu_chk < _fx_hurst_min:
            return None, f"{diag} (fakeout_hurst {_hu_chk:.2f}<{_fx_hurst_min:.2f})"
    if setup_name != "ZF_SNAPBACK":
        # v4.9.16 (RN-022): filter kontra-tren & overextended hanya utk setup
        # tren/breakout normal. ZF_SNAPBACK memang reversion-ekstrem (by design
        # melawan momentum jangka pendek) — tetapi TETAP dijegal bila menabrak
        # tembok HTF (OB block & room block di bawah tetap berlaku utk semua setup).
        if (direction == "BUY" and (hc <= he200 or hc <= he50)) or (direction == "SELL" and (hc >= he200 or hc >= he50)):
            return None, f"{diag} (counter-HTF EMA50/200)"
        if direction == "BUY" and (rsi > GLOBAL["rsi_max_buy"] or mad_z > GLOBAL["mad_z_max_abs"] or vwap_z > GLOBAL["vwap_z_max_abs"]):
            return None, f"{diag} (overextended BUY)"
        if direction == "SELL" and (rsi < GLOBAL["rsi_min_sell"] or mad_z < -GLOBAL["mad_z_max_abs"] or vwap_z < -GLOBAL["vwap_z_max_abs"]):
            return None, f"{diag} (overextended SELL)"

    if direction == "BUY" and bear_ob is not None and 0.0 < (bear_ob[0] - ec) < 0.65 * htf_atr:
        return None, f"{diag} (blocked_by_bear_ob)"
    if direction == "SELL" and bull_ob is not None and 0.0 < (ec - bull_ob[1]) < 0.65 * htf_atr:
        return None, f"{diag} (blocked_by_bull_ob)"

    if direction == "BUY" and htf_sh[htf_idx] > ec:
        room = (float(htf_sh[htf_idx]) - ec) / max(atr, 1e-9)
        if room < float(GLOBAL["min_room_swing_atr"]):
            return None, f"{diag} (blocked_by_htf_sh {room:.2f}xATR)"
    if direction == "SELL" and htf_sl[htf_idx] < ec:
        room = (ec - float(htf_sl[htf_idx])) / max(atr, 1e-9)
        if room < float(GLOBAL["min_room_swing_atr"]):
            return None, f"{diag} (blocked_by_htf_sl {room:.2f}xATR)"

    return (direction, int(min(100, score)), regime, setup_name, {
        "atr": atr, "rsi": rsi, "mad_z": mad_z, "vwap_z": vwap_z, "adx": adx, "er": er, "entry": ec,
        "zf_bull": int(_zf["zf_bull_pts"]) if _zf is not None else 0,
        "zf_bear": int(_zf["zf_bear_pts"]) if _zf is not None else 0,
        "zf_snap": 1 if setup_name == "ZF_SNAPBACK" else 0,
        "zf_decay": round(float(_zf["decay"]), 3) if _zf is not None else 0.0,
    }), diag


def calc_lot(
    balance: float,
    risk_pct: float,
    sl_dist: float,
    contract: Dict[str, Any],
) -> Tuple[float, float, bool, bool]:
    risk_amt = balance * (risk_pct / 100.0)
    if not math.isfinite(sl_dist) or sl_dist <= 0 or not math.isfinite(balance) or balance <= 0:
        return float(contract["min_lot"]), round(risk_amt, 2), True, True
    raw = risk_amt / (sl_dist * float(contract["pip_value_per_lot"]))
    step_dec = Decimal(str(contract["lot_step"]))
    min_dec = Decimal(str(contract["min_lot"]))
    max_dec = Decimal(str(contract["max_lot"]))
    raw_dec = Decimal(str(raw))
    steps = (raw_dec / step_dec).to_integral_value(rounding=ROUND_FLOOR)
    lot_dec = max(min_dec, min(max_dec, steps * step_dec))
    lot = float(lot_dec)
    actual_risk = lot * sl_dist * float(contract["pip_value_per_lot"])
    warn = raw < float(contract["min_lot"]) and actual_risk > risk_amt * 1.25
    reject = raw < float(contract["min_lot"]) and actual_risk > risk_amt * float(ACCOUNT["max_risk_overshoot"])
    return lot, round(actual_risk, 2), warn, reject


def compute_weighted_exit_r(
    direction: str,
    entry: float,
    initial_sl: float,
    tp1: float,
    tp2: float,
    exit_px: float,
    tp1_hit: bool,
    tp2_hit: bool,
    tp1_r: float,
    taker_fee_bps: float,
    manual_exit: bool = False,
) -> float:
    orig_risk = max(abs(entry - initial_sl), 1e-9)
    if manual_exit:
        gross_r = ((exit_px - entry) if direction == "BUY" else (entry - exit_px)) / orig_risk
        fee_r = (entry + exit_px) * (taker_fee_bps / 10000.0) / orig_risk
        return round(gross_r - fee_r, 4)

    tp2_r = abs(tp2 - entry) / orig_risk
    tail_r = ((exit_px - entry) if direction == "BUY" else (entry - exit_px)) / orig_risk

    if tp2_hit:
        gross_r = 0.50 * tp1_r + 0.25 * tp2_r + 0.25 * tail_r
        weighted_exit_px = 0.50 * tp1 + 0.25 * tp2 + 0.25 * exit_px
    elif tp1_hit:
        gross_r = 0.50 * tp1_r + 0.50 * tail_r
        weighted_exit_px = 0.50 * tp1 + 0.50 * exit_px
    else:
        gross_r = tail_r
        weighted_exit_px = exit_px

    fee_r = (entry + weighted_exit_notional_safe(entry, weighted_exit_px)) * (taker_fee_bps / 10000.0) / orig_risk
    return round(gross_r - fee_r, 4)


def weighted_exit_notional_safe(entry: float, weighted_exit_px: float) -> float:
    return max(0.0, float(weighted_exit_px))


def validate_price_order(sig: Dict[str, Any]) -> bool:
    e, s1 = float(sig["entry"]), float(sig["sl"])
    t1, t2, t3 = float(sig["tp1"]), float(sig["tp2"]), float(sig["tp3"])
    if sig["direction"] == "BUY":
        return s1 < e < t1 < t2 < t3
    return s1 > e > t1 > t2 > t3


def load_calibrated_params() -> Dict[str, Any]:
    if os.path.exists(PARAMS_PATH):
        try:
            with open(PARAMS_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    # v4.9.16: buang key instrumen yang sudah dihapus dari INSTRUMENTS
                    # (mis. BTCUSD:*/ETHUSD:* warisan file lama) agar tidak memicu
                    # KeyError di run_shadow_evaluation & konsisten terhapus otomatis
                    # saat run_calibration menulis ulang PARAMS_PATH.
                    return {
                        k: v for k, v in data.items()
                        if (":" not in k) or (k.split(":", 1)[0] in INSTRUMENTS)
                    }
                return {}
        except Exception as e:
            logging.debug("[bot] fallback non-fatal: %s", e)
            pass
    return {}


def _to_epoch_sec(idx: Any) -> Any:
    base = pd.Timestamp("1970-01-01", tz="UTC")
    utc_idx = idx.tz_localize("UTC") if idx.tzinfo is None else idx.tz_convert("UTC")
    return ((utc_idx - base) / pd.Timedelta(seconds=1)).to_numpy(dtype=float)


# ==============================================================================
# NEWS GATE & RISK BRAKES
# ==============================================================================
def _parse_ff_datetime(date_s: str, time_s: str) -> Optional[datetime]:
    # FIX #1: ForexFactory XML memakai MM-DD-YYYY dalam zona America/New_York (ET) -> konversi ke UTC
    d_clean = (date_s or "").strip()
    t_clean = (time_s or "").strip().lower()
    if not d_clean or not t_clean or t_clean in ("all day", "tentative"):
        return None
    for dfmt in ("%m-%d-%Y", "%Y-%m-%d"):
        for tfmt in ("%I:%M%p", "%H:%M:%S", "%H:%M"):
            try:
                naive = datetime.strptime(f"{d_clean} {t_clean}", f"{dfmt} {tfmt}")
                return naive.replace(tzinfo=NY_TZ).astimezone(timezone.utc)
            except Exception:
                continue
    return None


def state_get(conn: sqlite3.Connection, key: str, default: Optional[str] = None) -> Optional[str]:
    row = conn.execute("SELECT value FROM state WHERE key=?", (key,)).fetchone()
    return row[0] if row else default


def state_set(conn: sqlite3.Connection, key: str, value: str) -> None:
    with conn:
        conn.execute(
            "INSERT INTO state(key,value) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(value)),
        )


def state_get_cache(key: str) -> Optional[str]:
    conn = _state_conn_ref.get("conn")
    if conn is None:
        return None
    return state_get(conn, key)


def fetch_news_events() -> List[Tuple[str, str]]:
    now_s = time.time()
    if _NEWS_CACHE["events"] is not None and (now_s - float(_NEWS_CACHE["ts"])) < 900:
        return _NEWS_CACHE["events"]
    events: Optional[List[Tuple[str, str]]] = None
    try:
        r = _http_get(NEWS_FEED_URL, timeout=8, headers={"User-Agent": f"signal-bot/{BOT_VERSION}"})
    except Exception as _e:
        logging.warning(f"[news-gate] fetch error: {type(_e).__name__}: {_e}")
        r = None
    if r is not None:
        try:
            if r.ok:
                import xml.etree.ElementTree as ET
                root = ET.fromstring(r.content)
                parsed: List[Tuple[str, str]] = []
                for ev in root.iter("event"):
                    try:
                        if (ev.findtext("country") or "").strip() != "USD":
                            continue
                        if (ev.findtext("impact") or "").strip().lower() != "high":
                            continue
                        title = (ev.findtext("title") or "").strip()
                        dt = _parse_ff_datetime(ev.findtext("date") or "", ev.findtext("time") or "")
                        if title and dt:
                            parsed.append((dt.strftime("%Y-%m-%dT%H:%M:%SZ"), title))
                    except Exception:
                        continue
                if parsed:
                    events = parsed
        except Exception as _e:
            logging.warning(f"[news-gate] parse error: {type(_e).__name__}: {_e}")
            events = None

    if events is not None:
        _NEWS_CACHE["events"], _NEWS_CACHE["ts"] = events, now_s
        _NEWS_FALLBACK["mode"], _NEWS_FALLBACK["age_h"] = "live", 0.0
        conn = _state_conn_ref.get("conn")
        if conn is not None:
            try:
                state_set(conn, "news_cache", json.dumps({
                    "ts": now_s,
                    "events": [{"ts": ts_s, "title": t} for ts_s, t in events],
                }))
            except Exception as e:
                logging.debug("[bot] fallback non-fatal: %s", e)
                pass
        return events

    try:
        cached = json.loads(state_get_cache("news_cache") or "null")
        if cached and (now_s - float(cached.get("ts", 0))) < 7 * 24 * 3600:
            age_h = (now_s - float(cached.get("ts", 0))) / 3600.0
            if age_h > NEWS_STALE_MAX_AGE_H:
                logging.warning(
                    f"[news-gate] cache berita USANG {age_h:.1f}j (> {NEWS_STALE_MAX_AGE_H:.0f}j) — "
                    f"fail-open default; set BOT_NEWS_STALE_BLOCK=1 utk fail-closed"
                )
            else:
                logging.warning("[news-gate] feed unreachable: using cached calendar")
            _NEWS_FALLBACK["mode"], _NEWS_FALLBACK["age_h"] = "cache", age_h
            events = [(e["ts"], e["title"]) for e in cached.get("events", [])]
    except Exception:
        events = []
        _NEWS_FALLBACK["mode"], _NEWS_FALLBACK["age_h"] = "none", 999.0
    if events is None:
        events = []
        _NEWS_FALLBACK["mode"], _NEWS_FALLBACK["age_h"] = "none", 999.0
    _NEWS_CACHE["events"], _NEWS_CACHE["ts"] = events, now_s
    return events


def news_blackout(inst: str, now: Optional[datetime] = None) -> bool:
    if INSTRUMENTS[inst]["kind"] == "crypto":
        return False
    ref = now or now_utc()
    for iso, _title in fetch_news_events():
        dt = _parse_ts(iso)
        if abs((ref - dt).total_seconds()) <= NEWS_BLOCK_MIN * 60.0:
            return True
    # v4.9.4 (audit #3 BUG#3b): fail-closed NEWS_STALE_BLOCK juga saat mode "none"
    # (cache kosong/hilang). Sebelumnya hanya mode "cache" yang ditahan — bot bisa
    # trading TANPA kalender berita sama sekali walau fail-closed diminta pemilik.
    _nf_mode = str(_NEWS_FALLBACK.get("mode"))
    if NEWS_STALE_BLOCK and (
        _nf_mode == "none"
        or (_nf_mode == "cache" and float(_NEWS_FALLBACK.get("age_h", 0.0)) > NEWS_STALE_MAX_AGE_H)
    ):
        return True
    return False


def news_gate_status(inst: str = "XAUUSD") -> Dict[str, Any]:
    # FIX #2: panggil news_blackout terlebih dahulu agar _NEWS_FALLBACK terisi mode/age_h terbaru
    try:
        black = news_blackout(inst)
    except Exception:
        black = False
    mode = str(_NEWS_FALLBACK.get("mode", "unknown"))
    age_h = float(_NEWS_FALLBACK.get("age_h", 0.0))
    # v4.9.4: mode "none" (tanpa kalender sama sekali) juga dianggap stale
    stale = bool(mode == "none" or (mode == "cache" and age_h > NEWS_STALE_MAX_AGE_H))
    return {
        "mode": mode,
        "age_h": round(age_h, 1) if age_h < 900.0 else None,
        "stale": stale,
        "blackout": black,
        "fail_closed": bool(NEWS_STALE_BLOCK and stale),
    }


def effective_balance(conn: Optional[sqlite3.Connection] = None) -> float:
    base_bal = float(ACCOUNT["balance"])
    if not TRACK_EQUITY or conn is None:
        return base_bal
    try:
        row = conn.execute(
            "SELECT COALESCE(SUM(risk_usd * r_result), 0.0) FROM open_trades "
            "WHERE status!='OPEN' AND r_result IS NOT NULL"
        ).fetchone()
        realized = float(row[0] or 0.0)
        return max(100.0, base_bal + realized)
    except Exception:
        return base_bal


def weekly_drawdown_locked(conn: sqlite3.Connection) -> bool:
    lock_until = state_get(conn, "weekly_lock_until")
    return bool(lock_until) and _parse_ts(lock_until) > now_utc()


def update_weekly_lock(conn: sqlite3.Connection) -> bool:
    # v4.9.4 (audit #3 BUG#2): pelindung anti-spam. Tanpa ini, notifikasi
    # "Weekly Drawdown Lock" dikirim ULANG di setiap run_live (5x/jam) dan
    # run_audit selama seminggu penuh setelah lock pertama aktif.
    if weekly_drawdown_locked(conn):
        return True
    now = now_utc()
    week_start = (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    rows = conn.execute(
        "SELECT risk_usd, r_result FROM open_trades WHERE status!='OPEN' AND closed_ts IS NOT NULL AND closed_ts>=?",
        (week_start.strftime("%Y-%m-%dT%H:%M:%SZ"),),
    ).fetchall()
    pnl_usd = sum(float(ru or 0.0) * float(rr or 0.0) for ru, rr in rows)
    bal = effective_balance(conn)
    if bal > 0 and rows and pnl_usd <= -bal * (WEEKLY_DD_LOCK_PCT / 100.0):
        state_set(conn, "weekly_lock_until", (week_start + timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ"))
        logging.warning(f"[weekly-lock] week PnL {pnl_usd:.2f} USD <= -{WEEKLY_DD_LOCK_PCT}%: signals locked until next Monday")
        _notify_all(
            f"🔒 <b>Weekly Drawdown Lock</b>: rugi minggu ini {pnl_usd:.2f} USD "
            f"(≤ -{WEEKLY_DD_LOCK_PCT}% saldo). Sinyal baru dikunci sampai Senin depan."
        )
        return True
    return False


def hibernation_active(conn: sqlite3.Connection) -> bool:
    until = state_get(conn, "hibernate_until")
    return bool(until) and _parse_ts(until) > now_utc()


def check_circuit_breaker(conn: sqlite3.Connection) -> None:
    if hibernation_active(conn):
        return
    rows = conn.execute(
        "SELECT r_result FROM open_trades WHERE status!='OPEN' AND r_result IS NOT NULL "
        "ORDER BY closed_ts DESC LIMIT ?", (HIBERNATE_SL_STREAK,),
    ).fetchall()
    streak = 0
    for (rr,) in rows:
        if rr is not None and float(rr) < 0:
            streak += 1
        else:
            break
    if streak >= HIBERNATE_SL_STREAK:
        until = (now_utc() + timedelta(hours=HIBERNATE_HOURS)).strftime("%Y-%m-%dT%H:%M:%SZ")
        state_set(conn, "hibernate_until", until)
        logging.warning(f"[safe-mode] {streak} SL beruntun -> hibernasi sampai {until}")
        _notify_all(
            f"🛑 <b>SAFE MODE</b>: {streak} SL beruntun terdeteksi. "
            f"Bot hibernasi {HIBERNATE_HOURS:.0f} jam untuk melindungi modal."
        )


def early_warning_update(conn: sqlite3.Connection) -> float:
    rows = conn.execute(
        "SELECT r_result FROM open_trades WHERE status!='OPEN' AND r_result IS NOT NULL "
        "ORDER BY closed_ts DESC LIMIT 10"
    ).fetchall()
    rs = [float(r[0]) for r in rows if r[0] is not None]
    try:
        scale = float(state_get(conn, "risk_scale", "1.0") or 1.0)
    except Exception:
        scale = 1.0
    if len(rs) >= 5:
        wr = sum(1 for r in rs if r > 0) / len(rs)
        avg_r = sum(rs) / len(rs)
        if scale >= 1.0 and (avg_r <= -0.30 or wr <= 0.30):
            state_set(conn, "risk_scale", "0.5")
            state_set(conn, "waspada_ts", now_utc_iso())
            logging.warning(f"[waspada] early warning: wr={wr:.0%} avgR={avg_r:+.2f} (last {len(rs)}) -> risk x0.5")
            _notify_all(
                f"⚠️ <b>WASPADA</b>: performa 10 sinyal terakhir melemah (WR {wr:.0%}, "
                f"avgR {avg_r:+.2f}R). Risiko per trade otomatis diturunkan 50%."
            )
            return 0.5
        if scale < 1.0 and avg_r > 0.05:
            state_set(conn, "risk_scale", "1.0")
            logging.info("[waspada] recovery: avgR positif -> risk scale kembali 1.0")
            _notify_all("✅ <b>PULIH</b>: performa membaik. Risiko per trade kembali normal.")
            return 1.0
    return scale



# ==============================================================================
# XAUUSD 5-LAYER OP MANUAL ANALYZER (TERINTEGRASI KE TELEGRAM)
# ==============================================================================
XAU_5LAYER_STYLES: Dict[str, Dict[str, str]] = {
    # v4.9.3 (audit A6): label JUJUR = data yang benar-benar dipakai briefing:
    # SCALPING = H1→M15, INTRADAY = H4→M15, SWING = D1→H1 (dari fetch_pair_locked).
    "SCALPING": {"htf": "H1", "ltf": "M15"},
    # v4.9.12 (audit #7 #6): briefing INTRADAY kini sinkron dgn mesin live (4h -> 30m).
    "INTRADAY": {"htf": "H4", "ltf": "M30"},
    # SWING tetap D1->H1 (desain sengaja sejak v4.9.0: briefing memberi konteks
    # harian; mesin live SWING tetap 4h->1h — terdokumentasi & label jujur).
    "SWING": {"htf": "D1", "ltf": "H1"},
}


def analyze_xau_5layer_df(
    df_htf: Any,
    df_ent: Any,
    mode: str,
    spread_pts: float = 0.35,
    news_active: bool = False,
) -> Dict[str, Any]:
    """Ringkasan 5 lapis objektif untuk memperkaya pesan Telegram OP manual XAUUSD."""
    if df_htf is None or df_ent is None or len(df_htf) < 30 or len(df_ent) < 30:
        return {"verdict": "LEWATI (NO TRADE)", "reason": "Data candle kurang (<30 bar)"}

    htf_a = extract_arrays(compute_indicators(df_htf) if "ema20" not in df_htf.columns else df_htf)
    ent_a = extract_arrays(compute_indicators(df_ent) if "rsi14" not in df_ent.columns else df_ent)
    sw_lb = int(GLOBAL.get("swing_lookback", 3))
    htf_sh, htf_sl = extract_causal_swings(df_htf, lookback=sw_lb)
    ent_sh, ent_sl = extract_causal_swings(df_ent, lookback=max(2, sw_lb - 1))

    hc = float(htf_a["Close"][-1])
    he20 = float(htf_a["ema20"][-1])
    he50 = float(htf_a["ema50"][-1])
    adx = float(htf_a["adx14"][-1]) if math.isfinite(htf_a["adx14"][-1]) else 15.0
    er = float(htf_a["er20"][-1]) if math.isfinite(htf_a["er20"][-1]) else 0.2
    hatr = float(htf_a["atr14"][-1]) if math.isfinite(htf_a["atr14"][-1]) else 5.0
    ersi = float(ent_a["rsi14"][-1]) if math.isfinite(ent_a["rsi14"][-1]) else 50.0
    cur_px = float(ent_a["Close"][-1])

    recent_hi = float(np.max(htf_a["High"][-12:]))
    recent_lo = float(np.min(htf_a["Low"][-12:]))
    eff_hatr = max(hatr, 1.5 if mode in ("INTRADAY", "SWING") else 0.8)
    band_atr = (recent_hi - recent_lo) / eff_hatr
    ema_sep_atr = abs(he20 - he50) / eff_hatr

    clean = (adx >= 16.0) and not ((adx < 17.5 and er < 0.22) or (band_atr < 2.2 and ema_sep_atr < 0.25))
    struktur = "BERSIH" if (clean and (adx >= 20.0 or er >= 0.26 or (adx >= 18.0 and ema_sep_atr >= 0.45))) else "CHOPPY"

    if he20 > he50 and hc > he50:
        bias = "BULLISH"
    elif he20 < he50 and hc < he50:
        bias = "BEARISH"
    else:
        bias = "NETRAL"

    win_imp = min(48, len(htf_a["Low"]))
    imp_lo = float(np.min(htf_a["Low"][-25:]))
    imp_hi = float(np.max(htf_a["High"][-25:]))
    if (imp_hi - imp_lo) < 2.5 * eff_hatr and win_imp > 25:
        imp_lo = float(np.min(htf_a["Low"][-win_imp:]))
        imp_hi = float(np.max(htf_a["High"][-win_imp:]))
    leg = max(imp_hi - imp_lo, 2.0 * eff_hatr)
    if bias == "BEARISH":
        fib50 = round(imp_lo + 0.500 * leg, 2)
        fib618 = round(imp_lo + 0.618 * leg, 2)
        tp_ref = round(imp_lo, 2)
        sl_ref = round(imp_hi + 0.35 * eff_hatr, 2)
    else:
        fib50 = round(imp_hi - 0.500 * leg, 2)
        fib618 = round(imp_hi - 0.618 * leg, 2)
        tp_ref = round(imp_hi, 2)
        sl_ref = round(imp_lo - 0.35 * eff_hatr, 2)

    ob_txt = "Fib 50%-61.8% murni"
    for idx in range(max(2, len(df_htf) - 24), len(df_htf) - 2):
        o_i, h_i, l_i, c_i = float(htf_a["Open"][idx]), float(htf_a["High"][idx]), float(htf_a["Low"][idx]), float(htf_a["Close"][idx])
        c_nxt = float(htf_a["Close"][idx + 1])
        # v4.9.5 (audit #4): cek MITIGASI OB — paritas dgn evaluate_bar_pair_arrays
        # (mesin backtest sudah menolak OB yang ditembus balik; live belum).
        # OB yang sudah jebol tidak sah sebagai zona aktif & tidak boleh menarik sl_ref.
        if bias == "BULLISH" and c_i < o_i and (c_nxt - h_i) >= 0.8 * eff_hatr:
            if float(np.min(htf_a["Close"][idx + 1:])) >= l_i:
                ob_txt = f"BULL_OB [{l_i:.2f}-{h_i:.2f}]"
                sl_ref = round(min(sl_ref, l_i - 0.25 * eff_hatr), 2)
        elif bias == "BEARISH" and c_i > o_i and (l_i - c_nxt) >= 0.8 * eff_hatr:
            if float(np.max(htf_a["Close"][idx + 1:])) <= h_i:
                ob_txt = f"BEAR_OB [{l_i:.2f}-{h_i:.2f}]"
                sl_ref = round(max(sl_ref, h_i + 0.25 * eff_hatr), 2)

    # v4.9.5 (audit #4): sesi menggambarkan WAKTU BAR yang dianalisa (close bar
    # terakhir), bukan jam sistem — label jujur utk bar yang baru ditutup dan
    # tetap benar saat audit/replay.
    # v4.9.6b (hotfix): JANGAN pakai TIMEFRAMES[mode] — fungsi 5-lapis dipanggil
    # dgn label SCALPING/INTRADAY/SWING (XAU_5LAYER_STYLES) sedangkan TIMEFRAMES
    # hanya punya SCALPING/SWING -> KeyError 'INTRADAY' (regresi v4.9.5 #4).
    # Infer interval bar dari data terakhir (median aman utk gap akhir pekan);
    # bar close = ts bar terakhir + interval entry.
    try:
        _idx = df_ent.index
        _diffs = [(_idx[i] - _idx[i - 1]).total_seconds() for i in range(max(1, len(_idx) - 10), len(_idx))]
        _diffs = [d for d in _diffs if d > 0]
        _ent_sec = int(max(60, min(_diffs))) if _diffs else 3600
    except Exception:
        # v4.9.13 (audit #8 #4): fallback INTRADAY harus 1800 (entry_sec M30 di
        # TIMEFRAMES) — dulu 900 (M15) sehingga sesi/label 5-lapis meleset 1 bar
        # saat bar entri tidak bisa dihitung dari diff timestamp.
        _ent_sec = {"SCALPING": 900, "INTRADAY": 1800, "SWING": 3600}.get(mode, 3600)
    _bar_close_dt = pd.Timestamp(df_ent.index[-1]) + pd.Timedelta(seconds=_ent_sec)
    ny = _bar_close_dt.tz_convert(NY_TZ)
    ldn = _bar_close_dt.tz_convert(LDN_TZ)
    # v4.9.3 (audit A3): Python weekday() -> Sabtu=5, Minggu=6. Kondisi lama `>= 5`
    # menutup SELURUH hari Minggu (klausa Minggu<18:00 jadi dead code) sehingga pasar
    # yang sudah buka Minggu 18:00+ NY salah dilabeli tutup dan memblokir sinyal.
    if ny.weekday() == 5 or (ny.weekday() == 4 and ny.hour >= 17) or (ny.weekday() == 6 and ny.hour < 18):
        sesi = "Market Tutup (Akhir Pekan)"
    elif 8 <= ldn.hour < 17 and 8 <= ny.hour < 12:
        sesi = "London/NY Overlap"
    elif 7 <= ldn.hour < 16:
        sesi = "Sesi London"
    elif 8 <= ny.hour < 16:
        sesi = "Sesi New York"
    else:
        sesi = "Sesi Asia / Off-Peak"

    last_sh = float(ent_sh[-1]) if len(ent_sh) and math.isfinite(ent_sh[-1]) else float(np.max(ent_a["High"][-10:-1]))
    last_sl = float(ent_sl[-1]) if len(ent_sl) and math.isfinite(ent_sl[-1]) else float(np.min(ent_a["Low"][-10:-1]))

    # Deteksi Liquidity Sweep & Equal Highs/Lows (EQH/EQL) terbaru
    win_l = min(6, len(ent_a["Low"]) - 1)
    swept_ssl = any(
        float(ent_a["Low"][-1 - j]) < last_sl and float(ent_a["Close"][-1 - j]) > last_sl
        for j in range(win_l)
    )
    swept_bsl = any(
        float(ent_a["High"][-1 - j]) > last_sh and float(ent_a["Close"][-1 - j]) < last_sh
        for j in range(win_l)
    )
    eq_tol = max(0.35 * eff_hatr, 0.45)
    hi_slice = ent_a["High"][-min(30, len(ent_a["High"])) : -1]
    lo_slice = ent_a["Low"][-min(30, len(ent_a["Low"])) : -1]
    eqh = int(np.sum(np.abs(hi_slice - last_sh) <= eq_tol)) >= 2 if len(hi_slice) else False
    eql = int(np.sum(np.abs(lo_slice - last_sl) <= eq_tol)) >= 2 if len(lo_slice) else False
    liq_tag = "/".join([x for x in ("EQH" if eqh else "", "EQL" if eql else "") if x]) or "Normal"

    if bias == "BULLISH":
        if cur_px > last_sh:
            pemicu = "BOS/CHoCH BULL (+Sweep SSL)" if swept_ssl else "BOS/CHoCH BULL"
        else:
            pemicu = "Sweep SSL (Tunggu Break High)" if swept_ssl else "Menunggu Break LTF High"
        # v4.9.7 (audit #6 #2): pada BREAKOUT harga SUDAH menembus ekstrem 25-bar,
        # sehingga jarak ke tp_ref (= ekstrem itu) = 0 -> gate "ruang HTF sempit"
        # membunuh ~seluruh sinyal BREAKOUT (artefak definisi, bukan info pasar).
        # Bila harga sudah melampaui ekstrem, ruang diukur ke PROYEKSI target
        # 1x leg di luar ekstrem (ekstensi impuls standar).
        _tp_eff = tp_ref if cur_px < tp_ref else tp_ref + leg
        ruang_atr = round(max(0.0, (_tp_eff - cur_px) / eff_hatr), 2)
        wave_phase = "KOREKSI" if cur_px < imp_hi else "IMPULS"
    elif bias == "BEARISH":
        if cur_px < last_sl:
            pemicu = "BOS/CHoCH BEAR (+Sweep BSL)" if swept_bsl else "BOS/CHoCH BEAR"
        else:
            pemicu = "Sweep BSL (Tunggu Break Low)" if swept_bsl else "Menunggu Break LTF Low"
        # v4.9.7 (audit #6 #2): proyeksi BREAKOUT BEARISH — mirror BULLISH.
        _tp_eff = tp_ref if cur_px > tp_ref else tp_ref - leg
        ruang_atr = round(max(0.0, (cur_px - _tp_eff) / eff_hatr), 2)
        wave_phase = "KOREKSI" if cur_px > imp_lo else "IMPULS"
    else:
        pemicu = "NONE"
        ruang_atr = 0.0
        wave_phase = "UNCLEAR"

    if struktur != "BERSIH" or bias == "NETRAL" or news_active or "Tutup" in sesi:
        verdict = "LEWATI (NO TRADE)"
    elif pemicu.startswith("BOS/CHoCH"):
        verdict = "EKSEKUSI"
    else:
        verdict = "TUNGGU KONFIRMASI"

    return {
        "style_tf": XAU_5LAYER_STYLES.get(mode, {"htf": "H4/H1", "ltf": "M15/M5"}),
        "bias": bias,
        "wave_phase": wave_phase,
        "struktur": struktur,
        "adx": round(adx, 1),
        "er": round(er, 2),
        "fib_zone": f"{min(fib50, fib618):.2f}-{max(fib50, fib618):.2f}",
        "ob": ob_txt,
        "sl_ref": sl_ref,
        "tp_ref": tp_ref,
        "liq_bsl": round(last_sh, 2),
        "liq_ssl": round(last_sl, 2),
        "liq_tag": liq_tag,
        "sesi": sesi,
        "spread": round(spread_pts, 2),
        "pemicu": pemicu,
        "rsi_ltf": round(ersi, 1),
        "ruang_atr": ruang_atr,
        "verdict": verdict,
        # R-18 (RN-014, guardrail Blueprint #3): Bull & Bear case WAJIB keduanya
        # + level invalidasi eksplisit. Deterministik, dari data yang sudah dihitung.
        "bull_case": (
            f"BUY valid bila break BSL {last_sh:.2f} atau pullback sehat ke fib "
            f"{min(fib50, fib618):.2f}-{max(fib50, fib618):.2f} dengan momentum LTF kembali bullish"
        ),
        "bear_case": (
            f"SELL valid bila break SSL {last_sl:.2f} atau rally ke fib "
            f"{min(fib50, fib618):.2f}-{max(fib50, fib618):.2f} dengan momentum LTF kembali bearish"
        ),
        "invalidation_long": round(last_sl, 2),
        "invalidation_short": round(last_sh, 2),
    }


# ==============================================================================
# LIVE SIGNAL EVALUATION & EXECUTION ENGINE
# ==============================================================================
def evaluate_signal(
    instrument: str,
    mode: str,
    calibrated: Optional[Dict[str, Any]] = None,
    bal_override: Optional[float] = None,
) -> Optional[Dict[str, Any]]:
    # v4.9.12 (audit #7 #8): semua note_reject di dalam evaluasi kandidat ini
    # ikut tercatat per instrument:mode di _REJECTS_DETAIL.
    global _RUN_DATA_FAILS, _RUN_DATA_OK
    _set_reject_ctx(instrument, mode)
    cal = (calibrated or {}).get(f"{instrument}:{mode}")
    if not isinstance(cal, dict) or cal.get("enabled") is not True:
        reason = cal.get("reason", "disabled") if isinstance(cal, dict) else "kalibrasi tidak tersedia"
        logging.info(f"[eval] {instrument} {mode} | skip: disabled ({reason})")
        note_reject("disabled")
        return None
    try:
        updated = datetime.fromisoformat(str(cal["updated_at"]).replace("Z", "+00:00"))
        if updated.tzinfo is None:
            raise ValueError("timestamp kalibrasi tidak memiliki zona waktu")
        age_hours = (now_utc() - updated).total_seconds() / 3600.0
        if age_hours < 0 or age_hours > CALIBRATE_INTERVAL_H:
            raise ValueError("kalibrasi kedaluwarsa atau bertanggal masa depan")
    except (KeyError, ValueError, TypeError, OverflowError) as exc:
        logging.warning(f"[eval] {instrument} {mode} | skip: kalibrasi tidak valid: {exc}")
        note_reject("disabled")
        return None
    if rollover_blackout(instrument):
        logging.info(f"[eval] {instrument} {mode} | skip: daily rollover blackout")
        note_reject("rollover")
        return None
    if weekend_gap_blackout(instrument):
        logging.info(f"[eval] {instrument} {mode} | skip: weekend/Monday gap protection")
        note_reject("gap_monday")
        return None
    if news_blackout(instrument):
        logging.info(f"[eval] {instrument} {mode} | skip: high-impact USD news window (+/-{NEWS_BLOCK_MIN:.0f}m)")
        note_reject("news")
        return None
    if mode == "SCALPING" and not scalping_session_ok(instrument):
        logging.info(f"[eval] {instrument} {mode} | skip: outside scalp session")
        note_reject("session")
        return None

    micro = fetch_live_microstructure(instrument)
    if micro["div_bps"] > float(GLOBAL["max_cross_div_bps"]):
        logging.warning(f"[eval] {instrument} {mode} | skip: cross-exchange divergence {micro['div_bps']:.1f}bps ({micro['cross_venue']})")
        note_reject("spread")
        return None

    df_htf, df_ent, src = fetch_pair_locked(instrument, mode)
    if df_htf is None or df_ent is None:
        logging.info(f"[eval] {instrument} {mode} | skip: no fresh/sufficient data")
        note_reject("data")
        _RUN_DATA_FAILS += 1
        return None
    _RUN_DATA_OK += 1

    df_htf = compute_indicators(df_htf)
    df_ent = compute_indicators(df_ent)
    htf_a, ent_a = extract_arrays(df_htf), extract_arrays(df_ent)
    sw_lb = int(GLOBAL["swing_lookback"])
    htf_sh, htf_sl = extract_causal_swings(df_htf, lookback=sw_lb)

    tf = TIMEFRAMES[mode]
    cal_d = cal or {}
    threshold = int(cal_d.get("threshold", GLOBAL["min_score_signal"]))
    sl_mult = float(cal_d.get("sl_mult", tf["sl_atr"]))
    tp2_mult = float(cal_d.get("tp_mult", tf["tp_atr"][1]))
    trail_mult = float(cal_d.get("trail_mult", tf["trail_atr"]))
    tp3_mult = max(float(tf["tp_atr"][2]), round(tp2_mult * 1.25, 2))

    htf_close_ts = _to_epoch_sec(df_htf.index) + tf["htf_sec"]
    ent_close_ts = _to_epoch_sec(df_ent.index) + tf["entry_sec"]

    eval_idx = len(df_ent) - 1
    htf_idx = align_htf_idx(htf_close_ts, float(ent_close_ts[eval_idx]))
    if htf_idx < 80:
        # v4.9.13 (audit #8 #3c): dulu return None senyap — penolakan warmup HTF
        # tidak pernah masuk breakdown penolakan di laporan audit.
        note_reject("warmup")
        return None

    res, diag = evaluate_bar_pair_arrays(
        htf_a, htf_sh, htf_sl, htf_idx, ent_a, eval_idx, threshold,
        instrument=instrument, live_spread_pts=micro["spread_pts"],
    )

    if res is None and mode == "SCALPING" and len(df_ent) >= 3:
        prev_bar_close = df_ent.index[-2] + pd.Timedelta(seconds=tf["entry_sec"])
        age_sec = (pd.Timestamp.now(tz="UTC") - prev_bar_close).total_seconds()
        if age_sec <= 1200:
            prev_htf_idx = align_htf_idx(htf_close_ts, float(ent_close_ts[-2]))
            if prev_htf_idx >= 80:
                res2, diag2 = evaluate_bar_pair_arrays(
                    htf_a, htf_sh, htf_sl, prev_htf_idx, ent_a, len(df_ent) - 2, threshold,
                    instrument=instrument, live_spread_pts=micro["spread_pts"],
                )
                if res2 is not None:
                    c_now = float(ent_a["Close"][-1])
                    if abs(c_now - res2[4]["entry"]) <= 0.35 * res2[4]["atr"]:
                        # FIX #4: selaraskan eval_idx ke bar -1 karena entry memakai Close bar -1
                        eval_idx = len(df_ent) - 1
                        res = (res2[0], res2[1], res2[2], res2[3], {**res2[4], "entry": c_now})
                        diag = f"{diag2} [jitter-catch -1 synced]"

    close_px = float(ent_a["Close"][-1])
    if res is None:
        logging.info(f"[eval] {instrument} {mode} | src={src} close={close_px:.2f} | {diag}")
        _d = str(diag)
        if "CHOPPY" in _d:
            _cat = "choppy"
        elif "spread_spike" in _d:
            _cat = "spread_wide"
        elif "score<" in _d:
            _cat = "score"
            # v4.9.23 (RN-042): catat skor kandidat terbaik utk termometer harian
            try:
                _pt = thermo_parse_diag(_d)
                if _pt:
                    thermo_record(instrument, mode, _pt[0], _pt[1])
            except Exception as e:
                logging.debug("[bot] fallback non-fatal: %s", e)
                pass
        else:
            _cat = "gate"
        note_reject(_cat)
        return None

    direction, score, regime, setup_name, ctx = res
    mid_entry, atr = ctx["entry"], ctx["atr"]
    sp_eff = float(micro["spread_pts"] or GLOBAL["spread_pts"].get(instrument, 0.0))
    slip_eff = float(GLOBAL["slippage_pts"].get(instrument, 0.0))
    entry = (mid_entry + sp_eff / 2.0 + slip_eff) if direction == "BUY" else (mid_entry - sp_eff / 2.0 - slip_eff)

    if direction == "BUY":
        sl = entry - sl_mult * atr
        tp1 = entry + tf["tp1_r"] * sl_mult * atr
        tp2 = entry + tp2_mult * atr
        tp3 = entry + tp3_mult * atr
    else:
        sl = entry + sl_mult * atr
        tp1 = entry - tf["tp1_r"] * sl_mult * atr
        tp2 = entry - tp2_mult * atr
        tp3 = entry - tp3_mult * atr

    xau_5layer: Optional[Dict[str, Any]] = None
    dxy_macro: Optional[Dict[str, Any]] = None
    if instrument == "XAUUSD":
        try:
            dxy_macro = _dxy_intraday_impulse()
            if dxy_macro is not None:
                _dxy_surge = dxy_macro["trend"] == "BULL" and dxy_macro["z"] >= 0.85 and dxy_macro["rsi"] >= 58.0
                _dxy_crash = dxy_macro["trend"] == "BEAR" and dxy_macro["z"] <= -0.85 and dxy_macro["rsi"] <= 42.0
                if (direction == "BUY" and _dxy_surge) or (direction == "SELL" and _dxy_crash):
                    if DXY_VETO:
                        if setup_name == "BREAKOUT" or score < max(threshold + 10, 78):
                            logging.info(
                                f"[eval] {instrument} {mode} | skip: berlawanan DXY 1h ({dxy_macro['trend']} z={dxy_macro['z']:+.2f} rsi={dxy_macro['rsi']})"
                            )
                            note_reject("macro")
                            return None
                    else:
                        # R-18 (RN-019): informasional — tercatat di log, tidak memblokir.
                        logging.info(
                            f"[eval] {instrument} {mode} | info: berlawanan DXY 1h ({dxy_macro['trend']} z={dxy_macro['z']:+.2f} rsi={dxy_macro['rsi']}) — informasional (R-17/RN-019), tidak memblokir"
                        )
        except Exception as e:
            logging.debug("[bot] fallback non-fatal: %s", e)
            pass
        try:
            ry = _fred_last("DFII10", obs_lookback=6)
            if ry is not None:
                ry_delta = float(ry[1])
                macro_req = max(threshold + 8, 74)
                if (direction == "BUY" and ry_delta >= 0.15 and score < macro_req) or (
                    direction == "SELL" and ry_delta <= -0.15 and score < macro_req
                ):
                    if DFII10_VETO:
                        logging.info(
                            f"[eval] {instrument} {mode} | skip: macro DFII10 delta={ry_delta:+.2f} melawan {direction} (score {score}<{macro_req})"
                        )
                        note_reject("macro")
                        return None
                    else:
                        # R-18 (RN-019): informasional — tercatat di log, tidak memblokir.
                        logging.info(
                            f"[eval] {instrument} {mode} | info: macro DFII10 delta={ry_delta:+.2f} melawan {direction} (score {score}<{macro_req}) — informasional (R-17/RN-019), tidak memblokir"
                        )
        except Exception as e:
            logging.debug("[bot] fallback non-fatal: %s", e)
            pass
        try:
            xau_5layer = analyze_xau_5layer_df(df_htf, df_ent, mode, spread_pts=sp_eff, news_active=False)
            # v4.9.16 (RN-022): hasil 5-lapis TETAP dihitung utk Telegram & tier A+,
            # tetapi veto hanya bila ZF_5LAYER_VETO=1. Default 0 = paritas dgn
            # backtest (filter 5-lapis tidak pernah ikut diuji WF; R-17/RN-017
            # menunjukkan veto makro nyaris tidak pernah aktif secara historis).
            _v5_choppy = xau_5layer.get("struktur") == "CHOPPY" or xau_5layer.get("verdict") == "LEWATI (NO TRADE)"
            _v5_bias = (direction == "BUY" and xau_5layer.get("bias") == "BEARISH") or (
                direction == "SELL" and xau_5layer.get("bias") == "BULLISH"
            )
            _v5_room = setup_name == "BREAKOUT" and float(xau_5layer.get("ruang_atr", 1.0)) < 0.75
            if ZF_5LAYER_VETO:
                if _v5_choppy:
                    logging.info(f"[eval] {instrument} {mode} | skip: 5-layer {xau_5layer.get('struktur')} ({xau_5layer.get('verdict')})")
                    note_reject("choppy")
                    return None
                if _v5_bias:
                    logging.info(f"[eval] {instrument} {mode} | skip: {direction} berlawanan bias 5-layer ({xau_5layer.get('bias')})")
                    note_reject("gate")
                    return None
                if _v5_room:
                    logging.info(f"[eval] {instrument} {mode} | skip: ruang HTF sempit ({xau_5layer.get('ruang_atr')}xATR)")
                    note_reject("gate")
                    return None
            elif _v5_choppy or _v5_bias or _v5_room:
                logging.info(
                    f"[eval] {instrument} {mode} | info: 5-layer {xau_5layer.get('struktur')} bias={xau_5layer.get('bias')} "
                    f"ruang={xau_5layer.get('ruang_atr')} — informasional (ZF_5LAYER_VETO=0), tidak memblokir"
                )
            # v4.9.6 (audit #5 A / R-9a): pelebaran SL via sl_ref DIHAPUS.
            # Kalibrasi/WF/MC/stress memvalidasi SL ATR MURNI (sl_mult) — live diam-diam
            # melebarkan SL hingga 1.30x TANPA menggeser TP (R:R live menyusut vs hasil
            # validasi), dan di modal $1.853,10 pelebaran itu mendorong risiko min-lot
            # melampaui batas overshoot sehingga sinyal dibunuh calc_lot. sl_ref tetap
            # dihitung & ditampilkan di Telegram sbg informasi struktur, tapi TIDAK
            # lagi mengubah geometri risiko sinyal — paritas 100% dgn backtest.
            pass
        except Exception as e:
            logging.debug("[bot] fallback non-fatal: %s", e)
            pass

    tier = "A+" if (score >= 82 and regime == "TREND" and (xau_5layer is None or xau_5layer.get("verdict") == "EKSEKUSI")) else "A"
    tier_mult = 1.0 if tier == "A+" else 0.85
    # v4.9.9 (R-12): INTRADAY punya slot risiko sendiri (default = swing 0.75%,
    # tidak melonggarkan rem; env BOT_RISK_INTRADAY untuk keputusan pemilik).
    if mode == "SCALPING":
        base_risk_pct = ACCOUNT["risk_pct_scalp"]
    elif mode == "INTRADAY":
        base_risk_pct = ACCOUNT["risk_pct_intraday"]
    else:
        base_risk_pct = ACCOUNT["risk_pct_swing"]
    risk_pct = base_risk_pct * tier_mult
    risk_pct *= float(GLOBAL.get("live_risk_scale", 1.0))
    bal_use = float(bal_override if bal_override is not None else ACCOUNT["balance"])
    lot, risk_usd, risk_warn, risk_reject = calc_lot(
        bal_use, risk_pct, abs(entry - sl),
        INSTRUMENTS[instrument]["contract"],
    )
    if risk_reject:
        # v4.9.6 (audit #5 B): pada FLOOR min-lot, tier_mult 0.85 TIDAK bisa
        # memperkecil lot (0.01 sudah minimum) — ia hanya mengetatkan batas tolak
        # tanpa efek sizing sama sekali (lot tetap 0.01). Uji ulang dgn budget
        # DASAR (tanpa tier): rem keras TETAP 1.5x budget dasar — identik dgn
        # envelope yang sudah dinikmati Tier A+. Risiko per trade tetap <= 1.13%.
        lot, risk_usd, risk_warn, risk_reject = calc_lot(
            bal_use, base_risk_pct * float(GLOBAL.get("live_risk_scale", 1.0)),
            abs(entry - sl), INSTRUMENTS[instrument]["contract"],
        )
    if risk_reject:
        logging.warning(f"[eval] {instrument} {mode} | skip: min_lot risk overshoot (${risk_usd:.2f} > {ACCOUNT['max_risk_overshoot']}x budget dasar)")
        note_reject("risk")
        return None

    signal_bar_ts = df_ent.index[eval_idx].strftime("%Y-%m-%dT%H:%M:%SZ")
    monitor_bar_ts = df_ent.index[-1].strftime("%Y-%m-%dT%H:%M:%SZ")

    sig_payload = {
        "instrument": instrument, "mode": mode, "direction": direction, "setup": setup_name,
        "tier": tier,
        "entry": round(entry, 4), "sl": round(sl, 4),
        "mid_entry": round(mid_entry, 4),  # v4.9.12 (audit #7 #7): basis drift guard tanpa spread/slippage
        "tp1": round(tp1, 4), "tp2": round(tp2, 4), "tp3": round(tp3, 4),
        "trail_dist": round(trail_mult * atr, 4),
        "lot": lot, "risk_usd": risk_usd, "risk_warn": risk_warn,
        "score": score, "regime": regime, "source": src,
        "atr": round(atr, 4), "rsi": round(ctx["rsi"], 1),
        "adx": round(ctx["adx"], 1), "zscore": round(ctx["mad_z"], 2),
        "spread_used": round(sp_eff, 4),
        "ts": now_utc_iso(),
        "bar_ts": signal_bar_ts,
        "monitor_bar_ts": monitor_bar_ts,
    }
    if xau_5layer is not None:
        sig_payload["xau_5layer"] = xau_5layer
    if dxy_macro is not None:
        sig_payload["dxy_macro"] = dxy_macro
    if not validate_price_order(sig_payload):
        logging.error(f"[eval] {instrument} {mode} | price-order invariant violated - signal dropped")
        note_reject("invariant")
        return None

    logging.info(f"[eval] {instrument} {mode} | src={src} close={close_px:.2f} exec={entry:.2f} | SIGNAL {direction} {setup_name} {score}/100 ({diag})")
    return sig_payload


# ==============================================================================
# BACKTESTER + WALK-FORWARD + OOS MONTE CARLO
# ==============================================================================
def precompute_signals_for_threshold(
    htf_a: Dict[str, Any], htf_sh: Any, htf_sl: Any, htf_close_ts: Any,
    ent_a: Dict[str, Any], ent_close_ts: Any, ent_dts: List[datetime],
    instrument: str, mode: str, threshold: int,
) -> List[Optional[Tuple[str, float]]]:
    n_ent = len(ent_dts)
    sig_cache: List[Optional[Tuple[str, float]]] = [None] * n_ent
    for i in range(80, n_ent - 2):
        htf_idx = align_htf_idx(htf_close_ts, float(ent_close_ts[i]))
        if htf_idx < 80:
            continue
        bar_dt = ent_dts[i + 1]
        if not market_open(instrument, bar_dt, for_monitoring=False, mode=mode):
            continue
        if rollover_blackout(instrument, bar_dt):
            continue
        if mode == "SCALPING" and not scalping_session_ok(instrument, bar_dt):
            continue
        res, _ = evaluate_bar_pair_arrays(
            htf_a, htf_sh, htf_sl, htf_idx, ent_a, i, threshold, instrument=instrument, compute_diag=False
        )
        if res is not None:
            sig_cache[i] = (res[0], float(res[4]["atr"]))
    return sig_cache


def precompute_signals_reversion(
    ent_a: Dict[str, Any], ent_dts: List[datetime], instrument: str, mode: str,
    rsi_hi: float, rsi_lo: float, z_min: float,
) -> List[Optional[Tuple[str, float]]]:
    n = len(ent_dts)
    op, cl = ent_a["Open"], ent_a["Close"]
    rsi, z, atr = ent_a["rsi14"], ent_a["mad_zscore20"], ent_a["atr14"]
    sig_cache: List[Optional[Tuple[str, float]]] = [None] * n
    for i in range(80, n - 2):
        bar_dt = ent_dts[i + 1]
        if not market_open(instrument, bar_dt, for_monitoring=False, mode=mode):
            continue
        if rollover_blackout(instrument, bar_dt):
            continue
        if mode == "SCALPING" and not scalping_session_ok(instrument, bar_dt):
            continue
        a = float(atr[i])
        if not (math.isfinite(a) and a > 0):
            continue
        body = float(cl[i] - op[i])
        r, zz = float(rsi[i]), float(z[i])
        if not (math.isfinite(r) and math.isfinite(zz)):
            continue
        if r >= rsi_hi and zz >= z_min and body < 0:
            sig_cache[i] = ("SELL", a)
        elif r <= rsi_lo and zz <= -z_min and body > 0:
            sig_cache[i] = ("BUY", a)
    return sig_cache


def precompute_signals_level(
    ent_a: Dict[str, Any], ent_dts: List[datetime], instrument: str, mode: str,
    donchian: int,
) -> List[Optional[Tuple[str, float]]]:
    n = len(ent_dts)
    hi, lo = ent_a["High"], ent_a["Low"]
    op, cl = ent_a["Open"], ent_a["Close"]
    atr = ent_a["atr14"]
    sig_cache: List[Optional[Tuple[str, float]]] = [None] * n
    for i in range(donchian + 80, n - 2):
        bar_dt = ent_dts[i + 1]
        if not market_open(instrument, bar_dt, for_monitoring=False, mode=mode):
            continue
        if rollover_blackout(instrument, bar_dt):
            continue
        if mode == "SCALPING" and not scalping_session_ok(instrument, bar_dt):
            continue
        a = float(atr[i])
        if not (math.isfinite(a) and a > 0):
            continue
        w0 = i - donchian + 1
        d_hi = float(np.max(hi[w0 : i + 1]))
        d_lo = float(np.min(lo[w0 : i + 1]))
        body = float(cl[i] - op[i])
        if not (math.isfinite(d_hi) and math.isfinite(d_lo)):
            continue
        if lo[i] <= d_lo * 1.0002 and body > 0 and cl[i] > d_lo * 0.999:
            sig_cache[i] = ("BUY", a)
        elif hi[i] >= d_hi * 0.9998 and body < 0 and cl[i] < d_hi * 1.001:
            sig_cache[i] = ("SELL", a)
    return sig_cache


def backtest_mtf_fast(
    ent_a: Dict[str, Any],
    ent_open_ts: Any,
    sig_cache: List[Optional[Tuple[str, float]]],
    instrument: str,
    mode: str,
    sl_mult: float,
    tp_target_mult: float,
    min_trades: int,
    start_idx: int = 80,
    end_idx: Optional[int] = None,
    exit_style: Optional[str] = None,
    live_sizing: bool = False,
) -> Dict[str, Any]:
    """Fast MTF backtest on precomputed signal cache.

    ``live_sizing=True`` (R-5): replicate the REAL account instead of the idealized
    $10,000 continuous-size simulation -- sizing via :func:`calc_lot` with
    ``ACCOUNT["balance"]``, the mode's risk slot, min-lot 0.01, lot step, and the
    1.5x overshoot rejection (rejected signals are skipped exactly like live
    ``evaluate_signal`` does). Sizing balance is STATIC (live bot never compounds
    its env balance); the equity curve still starts at ``ACCOUNT["balance"]``.
    The simulated equity floor is scaled proportionally (2000/10000 = 20% of
    start) so the $1,853 account is not insta-stopped by a $10k-era constant.
    """
    tf = TIMEFRAMES[mode]
    manual_exit = (exit_style or EXIT_STYLE).lower() == "manual"
    spread = float(GLOBAL["spread_pts"].get(instrument, 1.0))
    slip = float(GLOBAL["slippage_pts"].get(instrument, 0.1))
    fee_r = float(GLOBAL["taker_fee_bps"].get(instrument, 0.0)) / 10000.0
    risk_frac = float(GLOBAL["bt_risk_pct"])
    trail_mult = float(tf["trail_atr"])
    be_trigger_r = float(tf["be_trigger_r"])
    tp1_r = float(tf["tp1_r"])
    tp3_mult = max(float(tf["tp_atr"][2]), round(tp_target_mult * 1.25, 2))
    max_hold = int(tf["max_hold_bars"])
    cd_same = float(tf["cooldown_same_min"])
    cd_flip = float(tf["cooldown_flip_min"])

    opens, highs, lows, closes = ent_a["Open"], ent_a["High"], ent_a["Low"], ent_a["Close"]
    contract = INSTRUMENTS[instrument]["contract"]
    if live_sizing:
        if mode == "SCALPING":
            live_risk_pct = float(ACCOUNT["risk_pct_scalp"])
        elif mode == "INTRADAY":
            live_risk_pct = float(ACCOUNT["risk_pct_intraday"])
        else:
            live_risk_pct = float(ACCOUNT["risk_pct_swing"])
        live_balance = float(ACCOUNT["balance"])
        equity = peak = live_balance
        eq_floor = 0.20 * live_balance  # scale of bt_min_equity vs the old $10k sim
        live_rejects = 0
    else:
        equity = peak = 10000.0
        eq_floor = float(GLOBAL["bt_min_equity"])
        live_rejects = 0
    curve, trades_pnl, trades_r = [equity], [], []
    last_exit_ts, last_dir = 0.0, None
    i = max(80, int(start_idx))
    n_ent = min(len(opens), int(end_idx)) if end_idx is not None else len(opens)

    while i < n_ent - 2:
        if equity < eq_floor or (peak - equity) / max(peak, 1e-9) > GLOBAL["bt_max_dd_stop"]:
            break
        sig = sig_cache[i]
        if sig is None:
            i += 1
            continue
        direction, atr = sig
        if last_dir is not None:
            cd_min = cd_same if last_dir == direction else cd_flip
            if (ent_open_ts[i] - last_exit_ts) / 60.0 < cd_min:
                i += 1
                continue

        enter_idx = i + 1
        next_open = float(opens[enter_idx])
        sl_dist, trail_dist = sl_mult * atr, trail_mult * atr
        fill = (next_open + spread / 2.0 + slip) if direction == "BUY" else (next_open - spread / 2.0 - slip)
        sl_orig = (fill - sl_dist) if direction == "BUY" else (fill + sl_dist)
        tp1_px = (fill + tp1_r * sl_dist) if direction == "BUY" else (fill - tp1_r * sl_dist)
        tp2_tgt = (fill + tp_target_mult * atr) if direction == "BUY" else (fill - tp_target_mult * atr)
        tp3_tgt = (fill + tp3_mult * atr) if direction == "BUY" else (fill - tp3_mult * atr)

        active_sl, tp1_hit, tp2_hit, rem_frac, realized_gross, max_fav = sl_orig, False, False, 1.0, 0.0, fill
        if live_sizing:
            # R-5: sizing persis seperti calc_lot() live (floor 0.01, step, overshoot 1.5x).
            # Balance statis (bot live tidak meng-compound env balance).
            _lot, _risk_usd, _warn, _rej = calc_lot(live_balance, live_risk_pct, sl_dist, contract)
            if _rej:
                live_rejects += 1
                i += 1
                continue
            risk_amt = max(_risk_usd, 1e-9)
            units = _lot * float(contract["pip_value_per_lot"])
        else:
            risk_amt = max(equity * risk_frac, 1e-9)
            units = risk_amt / max(sl_dist, 1e-9)
        max_j = min(enter_idx + max_hold - 1, n_ent - 1)
        exit_px, exit_j = float(closes[max_j]), max_j

        for j in range(enter_idx, max_j + 1):
            o, h, l = float(opens[j]), float(highs[j]), float(lows[j])
            if direction == "BUY":
                bo, bl, bh = o - spread / 2.0, l - spread / 2.0, h - spread / 2.0
                if bo <= active_sl:
                    exit_px, exit_j = bo - slip, j
                    break
                if bl <= active_sl:
                    exit_px, exit_j = active_sl - slip, j
                    break
                if bh > max_fav:
                    max_fav = bh
                if manual_exit:
                    if bh >= tp2_tgt:
                        exit_px, exit_j = tp2_tgt, j
                        break
                    if j == max_j:
                        exit_px = max(float(closes[j]) - spread / 2.0 - slip, active_sl - slip)
                    continue
                if not tp1_hit and bh >= tp1_px:
                    tp1_hit = True
                    realized_gross += (tp1_px - fill) * (units * 0.50)
                    rem_frac = 0.50
                    active_sl = max(active_sl, fill + 0.08 * sl_dist)
                if not tp2_hit and bh >= tp2_tgt:
                    tp2_hit = True
                    realized_gross += (tp2_tgt - fill) * (units * 0.25)
                    rem_frac = 0.25
                    active_sl = max(active_sl, tp1_px)
                if bh >= tp3_tgt:
                    exit_px, exit_j = tp3_tgt, j
                    break
                if (max_fav - fill) >= be_trigger_r * sl_dist:
                    active_sl = max(active_sl, fill + 0.08 * sl_dist, max_fav - trail_dist)
                if j == max_j:
                    exit_px = max(float(closes[j]) - spread / 2.0 - slip, active_sl - slip)
            else:
                ao, ah, al = o + spread / 2.0, h + spread / 2.0, l + spread / 2.0
                if ao >= active_sl:
                    exit_px, exit_j = ao + slip, j
                    break
                if ah >= active_sl:
                    exit_px, exit_j = active_sl + slip, j
                    break
                if al < max_fav:
                    max_fav = al
                if manual_exit:
                    if al <= tp2_tgt:
                        exit_px, exit_j = tp2_tgt, j
                        break
                    if j == max_j:
                        exit_px = min(float(closes[j]) + spread / 2.0 + slip, active_sl + slip)
                    continue
                if not tp1_hit and al <= tp1_px:
                    tp1_hit = True
                    realized_gross += (fill - tp1_px) * (units * 0.50)
                    rem_frac = 0.50
                    active_sl = min(active_sl, fill - 0.08 * sl_dist)
                if not tp2_hit and al <= tp2_tgt:
                    tp2_hit = True
                    realized_gross += (fill - tp2_tgt) * (units * 0.25)
                    rem_frac = 0.25
                    active_sl = min(active_sl, tp1_px)
                if al <= tp3_tgt:
                    exit_px, exit_j = tp3_tgt, j
                    break
                if (fill - max_fav) >= be_trigger_r * sl_dist:
                    active_sl = min(active_sl, fill - 0.08 * sl_dist, max_fav + trail_dist)
                if j == max_j:
                    exit_px = min(float(closes[j]) + spread / 2.0 + slip, active_sl + slip)

        tail_gross = ((exit_px - fill) if direction == "BUY" else (fill - exit_px)) * (units * rem_frac)
        weighted_exit_notional = (
            (tp1_px * 0.50 if tp1_hit else 0.0)
            + (tp2_tgt * 0.25 if tp2_hit else 0.0)
            + exit_px * rem_frac
        )
        fee_cost = (fill + weighted_exit_notional) * units * fee_r
        pnl = realized_gross + tail_gross - fee_cost
        equity += pnl
        peak = max(peak, equity)
        curve.append(equity)
        trades_pnl.append(pnl)
        trades_r.append(pnl / risk_amt)
        last_exit_ts = float(ent_open_ts[exit_j])
        last_dir = direction
        i = exit_j + 1

    n_tr = len(trades_pnl)
    wins = sum(1 for p in trades_pnl if p > 0)
    wr = (wins / n_tr) if n_tr else 0.0
    gw = sum(p for p in trades_pnl if p > 0)
    gl = abs(sum(p for p in trades_pnl if p < 0))
    pf = (gw / (gl + 1e-8)) if n_tr else 0.0

    pk, mdd = curve[0], 0.0
    for v in curve:
        pk = max(pk, v)
        mdd = max(mdd, (pk - v) / max(pk, 1e-9))
    exp_r = float(sum(trades_r) / n_tr) if n_tr > 0 else 0.0
    std_r = float(np.std(trades_r, ddof=1)) if n_tr > 1 else 1.0
    sqn = (math.sqrt(n_tr) * exp_r / std_r) if (n_tr >= 2 and std_r > 1e-9) else 0.0
    if n_tr < min_trades:
        return {
            "score": -1e9, "trades": n_tr, "winrate": wr, "profit_factor": pf,
            "max_dd": mdd, "sqn": sqn, "equity_curve": curve, "trades_r": trades_r,
            "live_rejects": live_rejects,
        }
    score = exp_r * wr * math.log1p(pf) * (1.0 - mdd) * min(1.0, math.sqrt(n_tr / 40.0))
    return {
        "score": score, "trades": n_tr, "winrate": wr, "profit_factor": pf,
        "max_dd": mdd, "sqn": sqn, "equity_curve": curve, "trades_r": trades_r,
        "live_rejects": live_rejects,
    }


def monte_carlo_prob_profit(trades_r: List[float], runs: int = 500, risk_frac: float = 0.005) -> float:
    n = len(trades_r)
    if n < 5:
        return 0.0
    rng = random.Random(20261125)
    profitable = 0
    for _ in range(runs):
        eq = 10000.0
        for _ in range(n):
            eq += eq * risk_frac * rng.choice(trades_r)
        if eq > 10000.0:
            profitable += 1
    return profitable / float(runs)


def _committee_sig_cache(
    family: str,
    ent_a: Dict[str, Any],
    ent_dts: List[datetime],
    inst: str,
    mode: str,
    var: Dict[str, Any],
) -> List[Optional[Tuple[str, float]]]:
    if family == "pantulan":
        return precompute_signals_reversion(ent_a, ent_dts, inst, mode, var["rsi_hi"], var["rsi_lo"], var["z_min"])
    return precompute_signals_level(ent_a, ent_dts, inst, mode, int(var["donchian"]))


def run_committee_calibration(mode: str = "SWING") -> None:
    sl_grid = (1.7, 2.0) if mode == "SCALPING" else (2.0, 2.3)
    tp_grid = (3.0, 3.8) if mode == "SCALPING" else (3.8, 4.8)
    if str(EXIT_STYLE) == "manual":
        # v4.9.4 (audit #3 BUG#8b): nilai tp <= sl_min*1.35 di bawah gerbang
        # `tpm <= slm*1.35: continue` adalah DEAD CODE (tak pernah diuji) — dihapus.
        # sl_grid SWING min 2.0 -> ambang 2.7; SCALPING min 1.7 -> ambang 2.295.
        tp_grid = (3.0, 3.8, 4.8, 6.0) if mode in ("SWING", "INTRADAY") else (3.0, 3.8, 4.8)
    out: Dict[str, Any] = {}
    lines: List[str] = []
    for inst in _active_instruments():
        _, df_ent, src = fetch_pair_locked(inst, mode, history=True)
        if df_ent is None or len(df_ent) < 400:
            logging.info(f"[committee-skip] {inst} insufficient history")
            continue
        logging.info(f"[committee-scan] {inst} {mode} src={src} ent={len(df_ent)}")
        df_ent = compute_indicators(df_ent)
        ent_a = extract_arrays(df_ent)
        ent_open_ts = _to_epoch_sec(df_ent.index)
        ent_dts = [ts.to_pydatetime() for ts in df_ent.index]
        n_ent = len(df_ent)
        usable = n_ent - 80
        if n_ent >= 5500:
            folds = [
                (80 + int(usable * 0.500), 80 + int(usable * 0.625)),
                (80 + int(usable * 0.625), 80 + int(usable * 0.750)),
                (80 + int(usable * 0.750), 80 + int(usable * 0.875)),
                (80 + int(usable * 0.875), n_ent),
            ]
            min_passes_req = 2
        else:
            folds = [
                (80 + int(usable * 0.500), 80 + int(usable * 0.750)),
                (80 + int(usable * 0.750), n_ent),
            ]
            min_passes_req = 1
        caches = {
            fam: {var["name"]: _committee_sig_cache(fam, ent_a, ent_dts, inst, mode, var) for var in vars_}
            for fam, vars_ in COMMITTEE_VARIANTS.items()
        }
        for fam, fam_caches in caches.items():
            oos_passes = 0
            stitched_oos_r: List[float] = []
            latest_pick: Optional[Tuple[str, float, float]] = None
            for is_end, oos_end in folds:
                best_is = None
                for vname, sc in fam_caches.items():
                    for slm in sl_grid:
                        for tpm in tp_grid:
                            if tpm <= slm * 1.35:
                                continue
                            is_r = backtest_mtf_fast(ent_a, ent_open_ts, sc, inst, mode, slm, tpm, min_trades=5, start_idx=80, end_idx=is_end)
                            if best_is is None or is_r["score"] > best_is[0]:
                                best_is = (is_r["score"], vname, slm, tpm)
                if best_is is None:
                    continue
                _, vname, slm, tpm = best_is
                latest_pick = (vname, slm, tpm)
                oos_r = backtest_mtf_fast(ent_a, ent_open_ts, fam_caches[vname], inst, mode, slm, tpm, min_trades=1, start_idx=is_end, end_idx=oos_end)
                stitched_oos_r.extend(oos_r["trades_r"])
                if oos_r["trades"] >= 2 and oos_r["profit_factor"] >= 0.98 and oos_r["max_dd"] <= 0.25:
                    oos_passes += 1
            if latest_pick is None:
                out[f"{inst}:{mode}:{fam}"] = {
                    "champion": None, "enabled": False,
                    "reason": "no_signals_generated", "updated_at": now_utc_iso(),
                }
                logging.info(f"[committee] {inst} {fam} TIDAK LAYAK: tidak menghasilkan sinyal apa pun")
                continue
            vname, slm, tpm = latest_pick
            oos_gw = sum(r for r in stitched_oos_r if r > 0)
            oos_gl = abs(sum(r for r in stitched_oos_r if r < 0))
            stitched_oos_pf = (oos_gw / (oos_gl + 1e-8)) if stitched_oos_r else 0.0
            full_r = backtest_mtf_fast(ent_a, ent_open_ts, fam_caches[vname], inst, mode, slm, tpm, min_trades=8, start_idx=80, end_idx=n_ent)
            base_spread_cal = float(GLOBAL["spread_pts"].get(inst, 1.0))
            base_slip_cal = float(GLOBAL["slippage_pts"].get(inst, 0.1))
            try:
                GLOBAL["spread_pts"][inst] = base_spread_cal * 2.0
                GLOBAL["slippage_pts"][inst] = base_slip_cal * 2.0
                # v4.9.5 (audit #4 #3.1): stress 2x kini diukur pada OOS STITCHED per
                # fold — dulu full range (mayoritas in-sample) menyembunyikan strategi
                # yang sudah negatif di OOS murni saat biaya digandakan.
                _stress_oos_r: List[float] = []
                for _is_end, _oos_end in folds:
                    _sr = backtest_mtf_fast(ent_a, ent_open_ts, fam_caches[vname], inst, mode, slm, tpm, min_trades=1, start_idx=_is_end, end_idx=_oos_end)
                    _stress_oos_r.extend(_sr["trades_r"])
            finally:
                GLOBAL["spread_pts"][inst] = base_spread_cal
                GLOBAL["slippage_pts"][inst] = base_slip_cal
            _sgw = sum(r for r in _stress_oos_r if r > 0)
            _sgl = abs(sum(r for r in _stress_oos_r if r < 0))
            stress_pf = (_sgw / (_sgl + 1e-8)) if _stress_oos_r else 0.0
            # v4.9.4 (audit #3 BUG#8c): MC in-sample DILARANG. OOS <5 trade ->
            # mc_prob=0.0 jujur (tak layak dinilai), bukan angka dari data in-sample.
            if len(stitched_oos_r) >= 5:
                mc_prob = monte_carlo_prob_profit(stitched_oos_r, runs=int(GLOBAL["mc_runs"]), risk_frac=float(GLOBAL["bt_risk_pct"]))
            else:
                mc_prob = 0.0
                logging.info(f"[committee] {inst} {mode} {fam}: OOS <5 trade -> mc_prob=0.0 (MC in-sample dilarang)")
            n_folds = len(folds)
            enabled = (
                (oos_passes >= min_passes_req)
                and (len(stitched_oos_r) >= int(GLOBAL["bt_min_oos_trades"]))
                and (stitched_oos_pf >= 1.02)
                and (full_r["trades"] >= 8)
                and (full_r["profit_factor"] >= float(GLOBAL["bt_min_profit_factor"]))
                and (mc_prob >= float(GLOBAL["mc_min_prob_profit"]))
                and (stress_pf >= 1.0)
            )
            n_lab = "PRELIMINER" if len(stitched_oos_r) < 40 else "TERKONFIRMASI(n>=40)"
            out[f"{inst}:{mode}:{fam}"] = {
                "champion": vname, "enabled": enabled, "label": n_lab,
                "reason": f"passed_wf(folds={oos_passes}/{n_folds})" if enabled else
                    f"failed_wf(folds={oos_passes}/{n_folds},oos_pf={stitched_oos_pf:.2f},pf={full_r['profit_factor']:.2f},mc={mc_prob:.0%},stress2x={stress_pf:.2f})",
                "variant": vname, "sl_mult": slm, "tp_mult": tpm,
                "oos_trades": len(stitched_oos_r), "oos_pf": round(stitched_oos_pf, 2),
                "full_pf": round(full_r["profit_factor"], 2), "sqn": round(full_r["sqn"], 2),
                "winrate": round(full_r["winrate"], 3), "max_dd": round(full_r["max_dd"], 3),
                "stress_pf_2x": round(stress_pf, 2), "mc_prob": round(mc_prob, 3),
                "folds_passed": oos_passes, "updated_at": now_utc_iso(),
            }
            verdict = "JUARA LULUS" if enabled else "TIDAK LAYAK"
            logging.info(
                f"[committee] {inst} {fam} -> {verdict} ({n_lab}) champion={vname} sl={slm} tp={tpm} "
                f"folds={oos_passes}/{n_folds} oos_tr={len(stitched_oos_r)} oos_PF={stitched_oos_pf:.2f} "
                f"trades={full_r['trades']} PF={full_r['profit_factor']:.2f} WR={full_r['winrate']:.1%} "
                f"SQN={full_r['sqn']:.2f} MDD={full_r['max_dd']:.1%} OOS_MC={mc_prob:.0%} STRESS2X_PF={stress_pf:.2f}"
            )
            mark = "✅ lulus" if enabled else "⛔ gagal"
            lines.append(
                f"• <b>{inst}</b> {fam}: {mark} | champion <code>{vname}</code> | "
                f"OOS PF <code>{stitched_oos_pf:.2f}</code> (n={len(stitched_oos_r)}) | Full PF <code>{full_r['profit_factor']:.2f}</code> | "
                f"WR <code>{full_r['winrate']:.0%}</code> | MDD <code>{full_r['max_dd']:.0%}</code> | MC <code>{mc_prob:.0%}</code> | stress2x <code>{stress_pf:.2f}</code> | {n_lab}"
            )
    with open(COMMITTEE_PARAMS_PATH, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2)
    logging.info(f"[committee] champions written -> {COMMITTEE_PARAMS_PATH}")
    if lines:
        send_telegram(f"🏛 <b>Komite Keluarga ({mode})</b> — juara per keluarga (lapis 1)\n" + "\n".join(lines))


def run_calibration(mode: str = "SWING", plot_chart: bool = True) -> None:
    calibrated = load_calibrated_params()
    curves: Dict[str, List[float]] = {}
    summary_lines: List[str] = []
    tf = TIMEFRAMES[mode]
    # v4.9.16 (RN-022): SL grid per instrumen. Di saldo $1,853.10 (min_lot 0.01,
    # pip $100, batas overshoot 1.5x = $20.85), grid lama (min 2.0-2.3) membuat
    # mayoritas sinyal XAUUSD mati di calc_lot (lot-floor killer, R-5/RN-019).
    # Grid rapat memungkinkan SL muat budget TANPA melonggarkan batas risiko.
    sl_grid_by_inst: Dict[str, Dict[str, Tuple[float, ...]]] = {
        "XAUUSD": {
            "SCALPING": (1.25, 1.50, 1.75, 2.0),
            "INTRADAY": (1.30, 1.55, 1.80, 2.0),
            "SWING":    (1.35, 1.55, 1.80, 2.0, 2.3),
        },
        "NAS100": {
            "SCALPING": (1.60, 1.85, 2.10),
            "INTRADAY": (1.60, 1.90, 2.20),
            "SWING":    (1.80, 2.05, 2.30, 2.60),
        },
    }
    sl_grid_default = (1.7, 2.0, 2.3) if mode == "SCALPING" else ((1.8, 2.0, 2.3) if mode == "INTRADAY" else (2.0, 2.3, 2.6))
    tp_grid = (3.0, 3.8) if mode == "SCALPING" else (3.8, 4.8)
    if str(EXIT_STYLE) == "manual":
        # v4.9.4 (audit #3 BUG#8b): dead code di bawah gerbang R:R 1.35 dihapus.
        # v4.9.16: SCALPING manual pakai TP lebih rapat agar R:R >= 1.35 tercapai
        # dgn SL grid baru yang lebih rapat (1.25-2.0).
        tp_grid = (2.6, 3.2, 3.8, 4.8) if mode == "SCALPING" else (3.0, 3.8, 4.8, 6.0)
    sw_lb = int(GLOBAL["swing_lookback"])

    for inst in _active_instruments():
        sl_grid = sl_grid_by_inst.get(inst, {}).get(mode, sl_grid_default)
        df_htf, df_ent, src = fetch_pair_locked(inst, mode, history=True)
        if df_htf is None or df_ent is None or len(df_ent) < 400:
            logging.info(f"[cal-skip] {inst} {mode} insufficient history")
            continue
        logging.info(f"[cal-scan] {inst} {mode} src={src} htf={len(df_htf)} ent={len(df_ent)}")
        df_htf, df_ent = compute_indicators(df_htf), compute_indicators(df_ent)
        htf_a, ent_a = extract_arrays(df_htf), extract_arrays(df_ent)
        htf_sh, htf_sl = extract_causal_swings(df_htf, lookback=sw_lb)

        htf_close_ts = _to_epoch_sec(df_htf.index) + tf["htf_sec"]
        ent_open_ts = _to_epoch_sec(df_ent.index)
        ent_close_ts = ent_open_ts + tf["entry_sec"]
        ent_dts = [ts.to_pydatetime() for ts in df_ent.index]
        n_ent = len(df_ent)
        usable = n_ent - 80

        if n_ent >= 7000:
            folds = [
                (80 + int(usable * 0.500), 80 + int(usable * 0.625)),
                (80 + int(usable * 0.625), 80 + int(usable * 0.750)),
                (80 + int(usable * 0.750), 80 + int(usable * 0.875)),
                (80 + int(usable * 0.875), n_ent),
            ]
            min_passes_req = 2
        elif n_ent >= 3000:
            # v4.9.16: turun dari 4000 — NAS100:INTRADAY via yfinance hanya punya
            # ~650 bar (59 hari 30m); 3000 bar tetap memberi 3 fold WF proporsional.
            folds = [
                (80 + int(usable * 0.450), 80 + int(usable * 0.633)),
                (80 + int(usable * 0.633), 80 + int(usable * 0.816)),
                (80 + int(usable * 0.816), n_ent),
            ]
            min_passes_req = 2
        else:
            folds = [
                (80 + int(usable * 0.500), 80 + int(usable * 0.750)),
                (80 + int(usable * 0.750), n_ent),
            ]
            min_passes_req = 1

        sig_caches = {
            th: precompute_signals_for_threshold(htf_a, htf_sh, htf_sl, htf_close_ts, ent_a, ent_close_ts, ent_dts, inst, mode, th)
            for th in (66, 70, 74)
        }

        oos_passes = 0
        stitched_oos_r: List[float] = []
        latest_pick = (70, tf["sl_atr"], tf["tp_atr"][1])
        for is_end, oos_end in folds:
            best_is = None
            for th, sc in sig_caches.items():
                for slm in sl_grid:
                    for tpm in tp_grid:
                        if tpm <= slm * 1.35:
                            continue
                        # v4.9.16: min_trades 5->4 di pencarian in-sample — fold
                        # NAS100:INTRADAY pendek sering punya <5 sinyal IS sehingga
                        # grid search selalu kosong (best_is None -> fold skip).
                        is_r = backtest_mtf_fast(ent_a, ent_open_ts, sc, inst, mode, slm, tpm, min_trades=4, start_idx=80, end_idx=is_end, live_sizing=CALIB_LIVE_SIZING)
                        if best_is is None or is_r["score"] > best_is[0]:
                            best_is = (is_r["score"], th, slm, tpm)
            if best_is is None:
                continue
            _, th, slm, tpm = best_is
            latest_pick = (th, slm, tpm)
            oos_r = backtest_mtf_fast(ent_a, ent_open_ts, sig_caches[th], inst, mode, slm, tpm, min_trades=1, start_idx=is_end, end_idx=oos_end, live_sizing=CALIB_LIVE_SIZING)
            stitched_oos_r.extend(oos_r["trades_r"])
            _fold_single_win = (oos_r["trades"] == 1 and len(oos_r["trades_r"]) == 1 and oos_r["trades_r"][0] > 0)
            if ((oos_r["trades"] >= 2 and oos_r["profit_factor"] >= 0.98) or _fold_single_win) and oos_r["max_dd"] <= 0.25:
                oos_passes += 1

        oos_gw = sum(r for r in stitched_oos_r if r > 0)
        oos_gl = abs(sum(r for r in stitched_oos_r if r < 0))
        stitched_oos_pf = (oos_gw / (oos_gl + 1e-8)) if stitched_oos_r else 0.0

        th, slm, tpm = latest_pick
        full_r = backtest_mtf_fast(ent_a, ent_open_ts, sig_caches[th], inst, mode, slm, tpm, min_trades=8, start_idx=80, end_idx=n_ent, live_sizing=CALIB_LIVE_SIZING)
        base_spread_cal = float(GLOBAL["spread_pts"].get(inst, 1.0))
        base_slip_cal = float(GLOBAL["slippage_pts"].get(inst, 0.1))
        try:
            GLOBAL["spread_pts"][inst] = base_spread_cal * 2.0
            GLOBAL["slippage_pts"][inst] = base_slip_cal * 2.0
            # v4.9.5 (audit #4 #3.1): stress 2x pada OOS STITCHED per fold,
            # bukan full range yang didominasi in-sample (lihat committee di atas).
            _stress_oos_r: List[float] = []
            for _is_end, _oos_end in folds:
                _sr = backtest_mtf_fast(ent_a, ent_open_ts, sig_caches[th], inst, mode, slm, tpm, min_trades=1, start_idx=_is_end, end_idx=_oos_end, live_sizing=CALIB_LIVE_SIZING)
                _stress_oos_r.extend(_sr["trades_r"])
        finally:
            GLOBAL["spread_pts"][inst] = base_spread_cal
            GLOBAL["slippage_pts"][inst] = base_slip_cal
        _sgw = sum(r for r in _stress_oos_r if r > 0)
        _sgl = abs(sum(r for r in _stress_oos_r if r < 0))
        stress_pf = (_sgw / (_sgl + 1e-8)) if _stress_oos_r else 0.0
        # v4.9.4 (audit #3 BUG#8c): MC in-sample DILARANG. OOS <5 trade ->
        # mc_prob=0.0 jujur (tak layak dinilai), bukan angka dari data in-sample.
        if len(stitched_oos_r) >= 5:
            mc_prob = monte_carlo_prob_profit(stitched_oos_r, runs=int(GLOBAL["mc_runs"]), risk_frac=float(GLOBAL["bt_risk_pct"]))
        else:
            mc_prob = 0.0
            logging.info(f"[cal] {inst} {mode}: OOS <5 trade -> mc_prob=0.0 (MC in-sample dilarang)")
        n_folds = len(folds)
        effective_min_oos = (
            12
            if (stitched_oos_pf >= 1.35 and mc_prob >= 0.70 and stress_pf >= 1.10)
            else int(GLOBAL["bt_min_oos_trades"])
        )
        # v4.9.5 (audit #4 #3.2): jalur "strong" tidak lagi cukup 1 fold lulus —
        # wajib >=2 fold (atau min_passes_req bila lebih ketat) saat folds >=3,
        # agar satu periode tren ekstrem tidak meloloskan strategi.
        _oos_pass_req = max(2, min_passes_req) if n_folds >= 3 else min_passes_req
        strong_stitched_oos = (
            (oos_passes >= _oos_pass_req)
            and (len(stitched_oos_r) >= 12)
            and (stitched_oos_pf >= 1.65)
            and (full_r["profit_factor"] >= 1.35)
            and (mc_prob >= 0.85)
            and (stress_pf >= 1.35)
        )
        strict_pass = (
            ((oos_passes >= min_passes_req) or strong_stitched_oos)
            and (len(stitched_oos_r) >= effective_min_oos)
            and (stitched_oos_pf >= 1.02)
            and (full_r["trades"] >= 8)
            and (full_r["profit_factor"] >= float(GLOBAL["bt_min_profit_factor"]))
            and (mc_prob >= float(GLOBAL["mc_min_prob_profit"]))
            and (stress_pf >= 1.0)
        )
        sparse_positive = (
            (not strict_pass)
            and (inst == "XAUUSD")
            and (len(stitched_oos_r) < 12)
            and (full_r["trades"] >= 2)
            and (full_r["profit_factor"] >= 1.15)
            and (stress_pf >= 1.0)
            # v4.9.3 (audit B2): jalur lolos `n<4` DIHAPUS — OOS 0-3 trade SEMUA RUGI
            # (oos_pf=0.00) tidak boleh meloloskan ENABLED(PRELIMINER); wajib OOS PF>=1.10
            # DAN Monte Carlo >= ambang, apa pun n-nya.
            and (stitched_oos_pf >= 1.10)
            and (mc_prob >= float(GLOBAL["mc_min_prob_profit"]))
        )
        enabled = strict_pass or sparse_positive
        if strict_pass:
            cal_reason = f"passed_{n_folds}f_wf_stitched_oos_and_mc_stress2x"
        elif sparse_positive:
            cal_reason = f"preliminary_low_n_positive_pf(oos_tr={len(stitched_oos_r)},pf={full_r['profit_factor']:.2f})"
        else:
            cal_reason = f"failed_wf(folds={oos_passes}/{n_folds},oos_pf={stitched_oos_pf:.2f},pf={full_r['profit_factor']:.2f},mc={mc_prob:.0%},stress2x={stress_pf:.2f})"

        calibrated[f"{inst}:{mode}"] = {
            "enabled": enabled,
            "reason": cal_reason,
            "sl_mult": slm, "tp_mult": tpm, "trail_mult": tf["trail_atr"], "threshold": th,
            "oos_trades": len(stitched_oos_r), "oos_pf": round(stitched_oos_pf, 2),
            "full_pf": round(full_r["profit_factor"], 2), "sqn": round(full_r["sqn"], 2),
            "stress_pf_2x": round(stress_pf, 2),
            "mc_prob": round(mc_prob, 3), "folds_passed": oos_passes,
            "updated_at": now_utc_iso(),
        }
        if strict_pass:
            curves[inst] = full_r["equity_curve"]
            logging.info(
                f"[cal] {inst} {mode} ENABLED folds={oos_passes}/{n_folds} oos_tr={len(stitched_oos_r)} oos_PF={stitched_oos_pf:.2f} th={th} sl={slm} tp={tpm} "
                f"trades={full_r['trades']} PF={full_r['profit_factor']:.2f} WR={full_r['winrate']:.1%} "
                f"SQN={full_r['sqn']:.2f} MDD={full_r['max_dd']:.1%} OOS_MC={mc_prob:.0%} STRESS2X_PF={stress_pf:.2f}"
            )
            summary_lines.append(
                f"• <b>{inst}</b> ✅ {oos_passes}/{n_folds} F | OOS PF <code>{stitched_oos_pf:.2f}</code> | Full PF <code>{full_r['profit_factor']:.2f}</code> | SQN <code>{full_r['sqn']:.2f}</code> | MC <code>{mc_prob:.0%}</code>"
            )
        elif sparse_positive:
            curves[inst] = full_r["equity_curve"]
            logging.info(
                f"[cal] {inst} {mode} ENABLED(PRELIMINER) folds={oos_passes}/{n_folds} oos_tr={len(stitched_oos_r)} oos_PF={stitched_oos_pf:.2f} th={th} sl={slm} tp={tpm} "
                f"trades={full_r['trades']} PF={full_r['profit_factor']:.2f} SQN={full_r['sqn']:.2f} STRESS2X_PF={stress_pf:.2f}"
            )
            summary_lines.append(
                f"• <b>{inst}</b> ⚠️ aktif (sampel awal n={full_r['trades']}, OOS PF <code>{stitched_oos_pf:.2f}</code>, Full PF <code>{full_r['profit_factor']:.2f}</code>)"
            )
        else:
            logging.info(
                f"[cal-skip] {inst} {mode} DISABLED folds={oos_passes}/{n_folds} oos_tr={len(stitched_oos_r)} oos_PF={stitched_oos_pf:.2f} th={th} sl={slm} tp={tpm} "
                f"trades={full_r['trades']} PF={full_r['profit_factor']:.2f} SQN={full_r['sqn']:.2f} OOS_MC={mc_prob:.0%} STRESS2X_PF={stress_pf:.2f}"
            )
            summary_lines.append(
                f"• <b>{inst}</b> ⛔ off ({oos_passes}/{n_folds} F, OOS PF {stitched_oos_pf:.2f}, Full PF {full_r['profit_factor']:.2f}, MC {mc_prob:.0%})"
            )

    with open(PARAMS_PATH, "w", encoding="utf-8") as f:
        json.dump(calibrated, f, indent=2)
    if summary_lines:
        send_telegram(f"📊 <b>Walk-Forward ({mode})</b>\n" + "\n".join(summary_lines))
    if plot_chart and curves and HAS_MPL:
        plt.figure(figsize=(10, 5))
        for name, c in curves.items():
            plt.plot(c, label=name)
        plt.title(f"Hardened MTF + Exit Parity + Weighted Fees ({mode})")
        plt.xlabel("Trade #")
        plt.ylabel("Equity ($)")
        plt.legend(loc="best")
        plt.grid(True, alpha=0.3)
        plt.tight_layout()
        plt.savefig(CHART_PATH, dpi=110)
        plt.close()


def calibration_due(conn: sqlite3.Connection) -> bool:
    last = state_get(conn, "last_cal_ts")
    if not last:
        return True
    try:
        age_h = (now_utc() - _parse_ts(last)).total_seconds() / 3600.0
    except Exception:
        return True
    return age_h >= float(CALIBRATE_INTERVAL_H)


def run_daily_calibration_if_due(conn: sqlite3.Connection) -> None:
    if not calibration_due(conn):
        return
    logging.info("[cal-daily] due: running state-gated daily calibration")
    try:
        run_calibration("SWING", plot_chart=True)
        if ENABLE_SCALPING:
            run_calibration("SCALPING", plot_chart=False)
        if ENABLE_INTRADAY:
            run_calibration("INTRADAY", plot_chart=False)
        state_set(conn, "last_cal_ts", now_utc_iso())
        cal = load_calibrated_params()
        lines = [f"🧪 <b>Bot {BOT_VERSION} Daily Calibration</b> | {now_utc_iso()}"]
        for key in sorted(cal):
            d = cal[key] or {}
            flag = "✅ ENABLED" if d.get("enabled", True) else "⛔ DISABLED"
            mc = int(round(100.0 * float(d.get("mc_prob", 0.0) or 0.0)))
            lines.append(f"• {key}: {flag} | oos_PF={d.get('oos_pf')} PF={d.get('full_pf')} MC={mc}%")
        _notify_all("\n".join(lines))
    except Exception as e:
        logging.error(f"[cal-daily] failed (will retry on next run): {e}")


# ==============================================================================
# DATABASE, NOTIFICATIONS, EXPORT & LIVE TRADE MONITOR
# ==============================================================================
CANONICAL_DDL = {
    "signals": """
        CREATE TABLE {tbl} (
            id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, bar_ts TEXT,
            instrument TEXT NOT NULL, mode TEXT NOT NULL, direction TEXT NOT NULL,
            entry REAL, sl REAL, tp1 REAL, tp2 REAL, tp3 REAL, lot REAL,
            risk_usd REAL, score INTEGER, setup TEXT, regime TEXT, source TEXT,
            message TEXT, notified INTEGER DEFAULT 0, signal_id TEXT
        )
    """,
    "open_trades": """
        CREATE TABLE {tbl} (
            id INTEGER PRIMARY KEY AUTOINCREMENT, opened_ts TEXT NOT NULL,
            instrument TEXT NOT NULL, mode TEXT NOT NULL, direction TEXT NOT NULL,
            entry REAL NOT NULL, initial_sl REAL NOT NULL, sl REAL NOT NULL,
            tp1 REAL NOT NULL, tp2 REAL NOT NULL, tp3 REAL NOT NULL,
            lot REAL NOT NULL, risk_usd REAL DEFAULT 0, be_active INTEGER DEFAULT 0,
            tp1_hit INTEGER DEFAULT 0, tp2_hit INTEGER DEFAULT 0,
            max_fav REAL, status TEXT DEFAULT 'OPEN', closed_ts TEXT,
            exit_price REAL, r_result REAL, trail_dist REAL DEFAULT 0,
            last_bar_ts TEXT, bars_held INTEGER DEFAULT 0, source TEXT,
            signal_id TEXT
        )
    """,
    "cooldown": """
        CREATE TABLE {tbl} (
            instrument TEXT NOT NULL, mode TEXT NOT NULL, direction TEXT NOT NULL,
            last_ts TEXT NOT NULL, last_bar_ts TEXT, PRIMARY KEY (instrument, mode)
        )
    """,
    "state": "CREATE TABLE {tbl} (key TEXT PRIMARY KEY, value TEXT)",
    "shadow_signals": """
        CREATE TABLE {tbl} (
            id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL,
            instrument TEXT NOT NULL, mode TEXT NOT NULL, strategy TEXT NOT NULL,
            direction TEXT NOT NULL, bar_ts TEXT NOT NULL,
            entry REAL, sl REAL, tp REAL, outcome TEXT DEFAULT 'OPEN', r_result REAL,
            UNIQUE(instrument, mode, strategy, bar_ts)
        )
    """,
}


def db_init(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    for tbl, ddl in CANONICAL_DDL.items():
        conn.execute(ddl.format(tbl=f"IF NOT EXISTS {tbl}"))
    scol = {r[1] for r in conn.execute("PRAGMA table_info(signals)").fetchall()}
    # v4.9.3 (audit A7): open_trades perlu signal_id agar latest_signals.json bisa
    # membawa status posisi (CLOSED_xxx) utk konsumen eksternal (analyst).
    ocol = {r[1] for r in conn.execute("PRAGMA table_info(open_trades)").fetchall()}
    if "signal_id" not in ocol:
        conn.execute("ALTER TABLE open_trades ADD COLUMN signal_id TEXT")
    if "signal_id" not in scol:
        conn.execute("ALTER TABLE signals ADD COLUMN signal_id TEXT")
    cols = {r[1] for r in conn.execute("PRAGMA table_info(open_trades)").fetchall()}
    if "tp1_hit" not in cols:
        conn.execute("ALTER TABLE open_trades ADD COLUMN tp1_hit INTEGER DEFAULT 0")
    if "tp2_hit" not in cols:
        conn.execute("ALTER TABLE open_trades ADD COLUMN tp2_hit INTEGER DEFAULT 0")
    if "max_fav" not in cols:
        conn.execute("ALTER TABLE open_trades ADD COLUMN max_fav REAL")
    # v4.9.24: watermark notif hasil sinyal instan (TERCAPAI/GAGAL) —
    # 0 = belum dinotifikasikan; idempoten lintas run cron 5-menit.
    cols = {r[1] for r in conn.execute("PRAGMA table_info(open_trades)").fetchall()}
    if "result_notified" not in cols:
        conn.execute("ALTER TABLE open_trades ADD COLUMN result_notified INTEGER DEFAULT 0")
    conn.executescript("""
        CREATE INDEX IF NOT EXISTS idx_signals_inst_id ON signals(instrument, id DESC);
        CREATE INDEX IF NOT EXISTS idx_signals_bar ON signals(instrument, mode, bar_ts);
        CREATE INDEX IF NOT EXISTS idx_signals_sid ON signals(signal_id);
        CREATE INDEX IF NOT EXISTS idx_open_trades_status ON open_trades(status, instrument, mode);
    """)
    conn.commit()


def make_signal_id(instrument: str, mode: str, bar_ts: str, direction: str) -> str:
    raw = f"{instrument}|{mode}|{bar_ts}|{direction}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def _esc(val: Any) -> str:
    return html.escape(str(val), quote=False)


def _send_telegram_core(text: str, chat_id: Optional[str] = None, retries: int = 4) -> bool:
    cid = (chat_id or TELEGRAM_CHAT_ID or "").strip()
    if not TELEGRAM_BOT_TOKEN or not cid:
        logging.warning("[telegram] skip kirim: TELEGRAM_BOT_TOKEN atau TELEGRAM_CHAT_ID kosong")
        return False
    if not re.fullmatch(r"\d{5,15}:[A-Za-z0-9_-]{20,}", TELEGRAM_BOT_TOKEN):
        logging.error(
            "[telegram] format TELEGRAM_BOT_TOKEN tidak valid "
            "(harus <angka_id>:<token_acak> tanpa spasi/tanda kutip/awalan 'bot', contoh dari @BotFather)"
        )
    url, delay = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage", 1.0
    for attempt in range(1, retries + 1):
        try:
            r = requests.post(
                url,
                json={"chat_id": cid, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True},
                timeout=20,
            )
            if r.ok:
                logging.info("[telegram] pesan berhasil terkirim")
                return True
            if r.status_code == 429:
                wait_s = float(r.json().get("parameters", {}).get("retry_after", delay))
                logging.warning(f"[telegram] rate-limit 429, tunggu {wait_s:.1f}s")
                time.sleep(wait_s)
                continue
            logging.error(f"[telegram] HTTP {r.status_code} (percobaan {attempt}/{retries}): {r.text[:250]}")
            if r.status_code == 401:
                logging.error(
                    "[telegram] 401 Unauthorized: TELEGRAM_BOT_TOKEN di GitHub Secrets salah, dicabut/revoke, "
                    "atau ada karakter salah — ambil ulang token aktif dari @BotFather lalu update secret TELEGRAM_BOT_TOKEN"
                )
            if r.status_code in (400, 401, 403, 404):
                return False
        except Exception as exc:
            logging.error(f"[telegram] error jaringan (percobaan {attempt}/{retries}): {type(exc).__name__}: {exc}")
        time.sleep(delay)
        delay = min(delay * 2, 20.0)
    return False


def send_telegram(text: str, chat_id: Optional[str] = None, retries: int = 4) -> bool:
    """v4.9.0e: pembungkus dgn pencatatan hasil utk Dokter Internal
    (kegagalan beruntun terdeteksi mandiri di audit berikutnya)."""
    ok = _send_telegram_core(text, chat_id=chat_id, retries=retries)
    _tg_note_result(ok)
    return ok


def send_discord(text: str) -> bool:
    if not DISCORD_WEBHOOK_URL:
        return False
    plain = text.replace("<b>", "**").replace("</b>", "**").replace("<code>", "`").replace("</code>", "`")
    try:
        return requests.post(DISCORD_WEBHOOK_URL, json={"content": plain}, timeout=20).ok
    except Exception:
        return False


def _notify_all(msg: str) -> Tuple[bool, bool]:
    return send_telegram(msg), send_discord(msg)


def retry_pending_notifications(conn: sqlite3.Connection, monitored_ids: Optional[set] = None) -> None:
    if not (TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID) and not DISCORD_WEBHOOK_URL:
        return
    rows = conn.execute(
        "SELECT id, ts, bar_ts, instrument, mode, message, signal_id, entry, sl, direction FROM signals "
        "WHERE notified=0 ORDER BY id DESC LIMIT 10"
    ).fetchall()
    now_dt = now_utc()
    for sid, ts_str, bar_ts, inst, mode, msg, sig_id, sig_entry, sig_sl, sig_dir in rows:
        # v4.9.4 (audit #3 BUG#7): batas umur retry = umur valid sinyal per mode
        # (sebelumnya 30 menit flat — LEBIH TUA dari umur valid SCALPING 18 menit),
        # plus tahan pengiriman saat news/rollover blackout. Sinyal lewat umur
        # ditandai notified=-1 (expired) agar tidak dikirim belakangan.
        # v4.9.12 (audit #7 #4): umur diukur dari BAR CLOSE (bar_ts + entry_sec),
        # paritas dgn _signal_age_min di run_live — dulu dari sig['ts'] (waktu
        # eksekusi script), sehingga cron telat memperpanjang masa valid sinyal.
        if bar_ts:
            age_min = _signal_age_min(str(bar_ts), str(mode), now_dt)
        else:
            age_min = (now_dt - _parse_ts(ts_str)).total_seconds() / 60.0
        max_age = float(MAX_SIGNAL_AGE_MIN.get(str(mode), 30.0))
        if age_min > max_age:
            conn.execute("UPDATE signals SET notified=-1 WHERE id=?", (sid,))
            conn.commit()
            logging.info(f"[retry] sinyal #{sid} kedaluwarsa ({age_min:.0f}m > {max_age:.0f}m {mode}) -> notified=-1")
            continue
        if not msg:
            continue
        if monitored_ids is not None and (not sig_id or sig_id not in monitored_ids):
            logging.warning(f"[retry] sinyal #{sid}: monitoring belum diverifikasi; pengiriman ditunda")
            continue
        try:
            if news_blackout(str(inst)) or rollover_blackout(str(inst)):
                continue  # tahan selama blackout; cek umur di atas yang menandai expired
        except Exception:
            logging.exception("[retry] gagal memeriksa blackout; pengiriman ditunda")
            continue
        # v4.9.5 (audit #4 #2): jangan kirim ulang sinyal yang posisinya SUDAH
        # tertutup (basi), dan cek drift harga live vs entry sebelum mengirim.
        try:
            _ot = conn.execute(
                "SELECT status FROM open_trades WHERE signal_id=? LIMIT 1", (sig_id,)
            ).fetchone() if sig_id else None
            if _ot and str(_ot[0]) != "OPEN":
                conn.execute("UPDATE signals SET notified=-1 WHERE id=?", (sid,))
                conn.commit()
                logging.info(f"[retry] sinyal #{sid} posisi sudah {_ot[0]} -> notified=-1")
                continue
        except Exception:
            logging.exception("[retry] gagal memeriksa posisi; pengiriman ditunda")
            continue
        try:
            _micro = fetch_live_microstructure(str(inst), use_cache=True)
            _px = float(_micro.get("price") or 0.0)
            _sl_dist = abs(float(sig_entry) - float(sig_sl)) if (sig_entry is not None and sig_sl is not None) else 0.0
            if not math.isfinite(_px) or _px <= 0 or not math.isfinite(_sl_dist) or _sl_dist <= 0:
                logging.warning("[retry] harga atau jarak SL tidak tersedia; pengiriman ditunda")
                continue
            if _px > 0 and _sl_dist > 0:
                # v4.9.13 (audit #8 #2): drift retry pakai referensi MID (paritas
                # dgn run_live v4.9.12) — dulu vs float(sig_entry) yang sudah
                # termasuk spread/2 + slippage, sehingga toleransi drift
                # terpotong biaya transaksi itu sendiri. Tabel signals tidak
                # menyimpan mid_entry -> rekonstruksi jalur legacy sama seperti
                # _sig_mid_reference utk payload lama (pakai GLOBAL spread/slip).
                _mid_ref = _sig_mid_reference(
                    {"entry": sig_entry, "sl": sig_sl, "direction": sig_dir or ""}, str(inst)
                )
                _drift = abs(_px - _mid_ref) / _sl_dist
                if _drift > float(MAX_ENTRY_DRIFT_FRAC):
                    conn.execute("UPDATE signals SET notified=-1 WHERE id=?", (sid,))
                    conn.commit()
                    logging.info(f"[retry] sinyal #{sid} drift {_drift*100:.1f}% > {float(MAX_ENTRY_DRIFT_FRAC)*100:.0f}% SL -> expired")
                    continue
        except Exception:
            logging.exception("[retry] gagal memeriksa harga; pengiriman ditunda")
            continue
        tg_ok, dc_ok = _notify_all(msg)
        if tg_ok or dc_ok:
            conn.execute("UPDATE signals SET notified=1 WHERE id=?", (sid,))
            conn.commit()


def _wib_hhmm(bar_ts: str) -> str:
    try:
        dt = datetime.fromisoformat(bar_ts.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        wib = dt.astimezone(timezone(timedelta(hours=7)))
        return wib.strftime("%H:%M WIB")
    except Exception:
        return ""


def _format_xau_5layer_telegram(sig: Dict[str, Any]) -> str:
    x = sig.get("xau_5layer")
    if not x or sig.get("instrument") != "XAUUSD":
        return ""
    return (
        "\n\n📋 <b>Analisa 5 Lapis XAUUSD (OP Manual):</b>\n"
        f"• <b>1. Fase:</b> <code>{_esc(x['bias'])}</code> | <code>{_esc(x['wave_phase'])}</code> | Struktur: <code>{_esc(x['struktur'])}</code> (ADX {x['adx']} / ER {x['er']})\n"
        f"• <b>2. Zona Pantau:</b> Fib 50–61.8% <code>{x['fib_zone']}</code> | OB: <code>{_esc(x['ob'])}</code>\n"
        f"• <b>3. Likuiditas & Sesi:</b> <code>{_esc(x['sesi'])}</code> | BSL <code>{x['liq_bsl']:.2f}</code> / SSL <code>{x['liq_ssl']:.2f}</code> ({_esc(x.get('liq_tag','Normal'))})\n"
        f"• <b>4. Pemicu & Ruang:</b> <code>{_esc(x['pemicu'])}</code> | RSI LTF <code>{x['rsi_ltf']}</code> | Ruang <code>{x['ruang_atr']}xATR</code>\n"
        f"• <b>5. Invalidasi:</b> Batal jika candle tutup melewati SL <code>{sig['sl']:.2f}</code>\n"
        # R-18 (RN-014): kedua kasus selalu tampil + level invalidasi eksplisit.
        f"• <b>⚖️ Kasus:</b> 🐂 <code>{_esc(x.get('bull_case', 'n/a'))}</code>\n"
        f"    🐻 <code>{_esc(x.get('bear_case', 'n/a'))}</code>\n"
        f"    ❌ Invalidasi: BUY tutup &lt; <code>{x.get('invalidation_long', '-')}</code> | SELL tutup &gt; <code>{x.get('invalidation_short', '-')}</code>"
    )


def format_signal_message(sig: Dict[str, Any]) -> str:
    badge = "🟢" if sig["direction"] == "BUY" else "🔴"
    warn_txt = " ⚠️" if sig["risk_warn"] else ""
    _t = sorted([float(sig["tp1"]), float(sig["tp2"]), float(sig["tp3"])], reverse=(sig["direction"] == "SELL"))
    _exp_txt = ""
    try:
        _age = float(MAX_SIGNAL_AGE_MIN.get(str(sig.get("mode", "SWING")), 30.0))
        _exp_dt = datetime.fromisoformat(str(sig["bar_ts"]).replace("Z", "+00:00"))
        if _exp_dt.tzinfo is None:
            _exp_dt = _exp_dt.replace(tzinfo=timezone.utc)
        # v4.9.7 (audit #6 #3): bar_ts = OPEN bar; kedaluwarsa dihitung dari CLOSE bar
        _exp_dt = _exp_dt + timedelta(seconds=int(TIMEFRAMES.get(str(sig.get("mode", "SWING")), TIMEFRAMES["SWING"])["entry_sec"]))
        _exp_dt = _exp_dt + timedelta(minutes=_age)
        _exp_iso = _exp_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        _exp_wib = _wib_hhmm(_exp_iso)
        _exp_txt = (
            f"⏳ Berlaku s/d: <code>{_exp_iso}</code>"
            + (f" (= <code>{_exp_wib}</code>)" if _exp_wib else "")
            + f" | batas keras {int(_age)} mnt"
        )
    except Exception:
        _exp_txt = ""

    wib_str = _wib_hhmm(sig["bar_ts"])
    wib_part = f" = <code>{wib_str}</code>" if wib_str else ""
    manual_mode = str(EXIT_STYLE).lower() == "manual"
    tp_line = (
        f"🎯 TP2 (target utama): <code>{_t[1]:.2f}</code> (ref TP1 <code>{_t[0]:.2f}</code> / TP3 <code>{_t[2]:.2f}</code>)"
        if manual_mode
        else f"🎯 TP1: <code>{_t[0]:.2f}</code> | TP2: <code>{_t[1]:.2f}</code> | TP3: <code>{_t[2]:.2f}</code>"
    )
    style_note = (
        "🧪 Mode <code>manual</code>: 1 posisi penuh, 1 SL + 1 TP2 (tanpa partial/trail)."
        if manual_mode
        else "🧪 Mode <code>staged</code>: partial TP1 (50%) / TP2 (25%) / runner TP3 + trail."
    )

    tier_lbl = "🏆 TIER A+" if sig.get("tier") == "A+" else "✅ TIER A"
    dxy = sig.get("dxy_macro")
    macro_part = ""
    if isinstance(dxy, dict):
        macro_part = f" | DXY_1h: <code>{dxy['trend']}</code> (z={dxy['z']:+.1f})"

    _sl_dist = max(abs(float(sig["entry"]) - float(sig["sl"])), 1e-9)
    _rr2 = abs(_t[1] - float(sig["entry"])) / _sl_dist
    _be_px = (float(sig["entry"]) + 0.10 * _sl_dist) if sig["direction"] == "BUY" else (float(sig["entry"]) - 0.10 * _sl_dist)
    # v4.9.12 (audit #7 #3): dulu pesan manual menyarankan BE+ padahal ledger bot
    # (EXIT_STYLE=manual) murni hold 1 SL + 1 TP2 — jika pemilik mengikuti saran,
    # PnL MT5 riil melenceng dari statistik/PnL yang dicatat bot tanpa peringatan.
    if manual_mode:
        be_hint = (
            f"🛡 Catatan ledger: bot mencatat 1 SL + 1 TP2 (tanpa BE+). Geser SL manual ke "
            f"<code>{_be_px:.2f}</code> setelah TP1 = keputusan Anda & TIDAK tercermin di statistik bot."
        )
    else:
        be_hint = f"🛡 Opsi BE+ manual: jika sentuh TP1 <code>{_t[0]:.2f}</code> (+1R), geser SL ke <code>{_be_px:.2f}</code>."

    return (
        f"{badge} <b>{_esc(sig['instrument'])} | {_esc(sig['mode'])} | {_esc(sig['direction'])}</b> | <b>{tier_lbl}</b>\n"
        f"Bar close: <code>{_esc(sig['bar_ts'])}</code> (UTC){wib_part} | Skor: <code>{sig['score']}/100</code>{macro_part}\n"
        f"Setup: <code>{_esc(sig['setup'])}</code> ({_esc(sig['regime'])}) | R:R <code>1:{_rr2:.1f}</code>\n"
        f"Entry (market): <code>{sig['entry']:.2f}</code> | Sumber data: <code>{_esc(sig['source'])}</code>\n"
        f"SL: <code>{sig['sl']:.2f}</code>\n"
        f"{tp_line}\n"
        f"Lot: <code>{sig['lot']:.2f}</code>{warn_txt} (${sig['risk_usd']:.0f}) | "
        f"ADX {sig['adx']:.1f} | RSI {sig['rsi']:.0f} | <code>{_esc(sig['bar_ts'][11:16])} UTC</code>\n"
        f"{style_note}\n"
        f"{be_hint}\n"
        f"⚡ Eksekusi ≤15 mnt; skip jika geser >{int(MAX_ENTRY_DRIFT_FRAC*100)}% jarak SL; tanpa SL = tidak trade."
        + (f"\n{_exp_txt}" if _exp_txt else "")
        + _format_xau_5layer_telegram(sig)
    )


def export_machine_signals(conn: sqlite3.Connection) -> None:
    try:
        cutoff = (now_utc() - timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%SZ")
        # v4.9.3 (audit A7): sertakan status open_trades agar konsumen latest_signals.json
        # (peringatan double-exposure analyst) tahu sinyal yang SUDAH CLOSED.
        rows = conn.execute(
            "SELECT s.signal_id, s.ts, s.bar_ts, s.instrument, s.mode, s.direction, s.entry, s.sl, "
            "s.tp1, s.tp2, s.tp3, s.lot, s.risk_usd, s.score, s.setup, s.regime, s.source, o.status "
            "FROM signals s LEFT JOIN open_trades o ON o.signal_id = s.signal_id "
            "WHERE s.ts >= ? AND s.entry IS NOT NULL AND s.sl IS NOT NULL AND s.tp2 IS NOT NULL "
            "ORDER BY s.id DESC LIMIT 50",
            (cutoff,),
        ).fetchall()
        payload = {
            "schema": "bot-signals-v1",
            "generated_at": now_utc_iso(),
            "exit_style": EXIT_STYLE,
            "max_age_min": MAX_SIGNAL_AGE_MIN,
            "max_entry_drift_frac": MAX_ENTRY_DRIFT_FRAC,
            "signals": [
                {
                    "signal_id": r[0], "ts": r[1], "bar_ts": r[2], "instrument": r[3],
                    "mode": r[4], "direction": r[5], "entry": r[6], "sl": r[7],
                    "tp1": r[8], "tp2": r[9], "tp3": r[10], "lot": r[11],
                    "risk_usd": r[12], "score": r[13], "setup": r[14], "regime": r[15],
                    "source": r[16], "status": r[17],
                }
                for r in rows
            ],
        }
        with open(LATEST_SIGNALS_PATH, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
        logging.info(f"[export] {LATEST_SIGNALS_PATH}: {len(rows)} sinyal (<24 jam)")
    except Exception as exc:
        logging.warning(f"[export] gagal tulis {LATEST_SIGNALS_PATH}: {exc}")


def monitor_open_trades(conn: sqlite3.Connection) -> set:
    manual_exit = str(EXIT_STYLE).lower() == "manual"
    monitored_ids: set = set()
    rows = conn.execute(
        "SELECT id, opened_ts, instrument, mode, direction, entry, initial_sl, sl, tp1, tp2, tp3, "
        "be_active, COALESCE(tp1_hit, 0), COALESCE(tp2_hit, 0), max_fav, trail_dist, last_bar_ts, bars_held, source, signal_id "
        "FROM open_trades WHERE status='OPEN'"
    ).fetchall()

    for (
        tid, opened_ts, inst, mode, direction, entry, initial_sl, sl, tp1, tp2, tp3,
        be_active, tp1_hit_val, tp2_hit_val, max_fav_val, trail_dist, last_bar_ts, bars_held, src_locked, sig_id,
    ) in rows:
        # v4.9.16: posisi warisan instrumen yang sudah dihapus dari INSTRUMENTS
        # (mis. BTCUSD/ETHUSD lama) diarsipkan — dulu memicu KeyError di
        # market_open/INSTRUMENTS[inst] dan meruntuhkan seluruh loop monitoring.
        if inst not in INSTRUMENTS:
            logging.warning(f"[monitor-legacy] #{tid} {inst} {mode} diarsipkan (instrumen sudah dihapus)")
            conn.execute(
                "UPDATE open_trades SET status='ARCHIVED_REMOVED', closed_ts=? WHERE id=?",
                (now_utc_iso(), tid),
            )
            conn.commit()
            continue
        if not market_open(inst, for_monitoring=True):
            continue
        _, df_ent, src_used = fetch_pair_locked(
            inst, mode, preferred_source=src_locked,
            min_bars_override=10, allow_fallback_if_locked_fails=True,
        )
        if df_ent is None or df_ent.empty:
            continue
        # v4.9.4 (audit #3 BUG#5): JANGAN menutup posisi berbasis spot memakai
        # candle futures (GC=F/NQ=F) tanpa kalibrasi — basis harga bisa selisih
        # $10-40+/puluhan poin dan memicu CLOSED_SL/CLOSED_TP2 PALSU. Jika sumber
        # terkunci bukan futures tetapi fallback jatuh ke futures, tunda monitoring
        # run ini dan catat jujur (fail-open jujur > false-close).
        try:
            _used_sym = str(src_used or "").split(":")[-1]
            _locked_sym = str(src_locked or "").split(":")[-1]
            if (
                INSTRUMENTS[inst].get("session_filter")
                and _used_sym.endswith("=F")
                and not _locked_sym.endswith("=F")
            ):
                logging.warning(
                    f"[monitor-skip] {inst}: sumber terkunci '{src_locked}' bukan futures "
                    f"tetapi fallback '{src_used}' futures tanpa kalibrasi — monitoring "
                    f"posisi #{tid} DITUNDA run ini (hindari false-close)"
                )
                continue
        except Exception:
            logging.exception("[monitor-skip] gagal memeriksa kecocokan sumber posisi #%s", tid)
            continue

        tf = TIMEFRAMES[mode]
        ent_open_sec = _to_epoch_sec(df_ent.index)
        if last_bar_ts:
            fresh = df_ent[ent_open_sec > _parse_ts(last_bar_ts).timestamp() + 1.0]
        else:
            fresh = df_ent[(ent_open_sec + tf["entry_sec"]) > _parse_ts(opened_ts).timestamp()]
        latest_close = float(ent_open_sec[-1]) + float(tf["entry_sec"])
        expected_close = math.floor(now_utc().timestamp() / float(tf["entry_sec"])) * float(tf["entry_sec"])
        if sig_id and latest_close >= expected_close - 1.0:
            monitored_ids.add(sig_id)
        if fresh.empty:
            continue

        spread = float(GLOBAL["spread_pts"].get(inst, 1.0))
        slip = float(GLOBAL["slippage_pts"].get(inst, 0.1))
        fee_bps = float(GLOBAL["taker_fee_bps"].get(inst, 0.0))
        orig_risk = max(abs(float(entry) - float(initial_sl)), 1e-9)
        t_dist = float(trail_dist) if trail_dist and float(trail_dist) > 0 else orig_risk * (tf["trail_atr"] / tf["sl_atr"])
        be_trig = float(tf["be_trigger_r"]) * orig_risk
        active_sl = float(sl)
        be_on = int(be_active or 0)
        tp1_hit = int(tp1_hit_val or 0)
        tp2_hit = int(tp2_hit_val or 0)
        max_fav = float(max_fav_val) if max_fav_val is not None else float(entry)
        held = int(bars_held or 0)
        max_hold = int(tf["max_hold_bars"])

        def calc_r(px: float) -> float:
            return round(
                compute_weighted_exit_r(
                    direction, float(entry), float(initial_sl), float(tp1), float(tp2),
                    px, bool(tp1_hit), bool(tp2_hit), float(tf["tp1_r"]), fee_bps,
                    manual_exit=manual_exit,
                ),
                2,
            )

        for bar_idx, bar in fresh.iterrows():
            bar_iso = bar_idx.strftime("%Y-%m-%dT%H:%M:%SZ")
            op, hi, lo, cl = float(bar["Open"]), float(bar["High"]), float(bar["Low"]), float(bar["Close"])
            held += 1

            if direction == "BUY":
                bo, bl, bh, bc = op - spread / 2.0, lo - spread / 2.0, hi - spread / 2.0, cl - spread / 2.0
                if bo <= active_sl or bl <= active_sl:
                    ex = (bo - slip) if bo <= active_sl else (active_sl - slip)
                    r_res = calc_r(ex)
                    status = "CLOSED_TRAIL" if (not manual_exit and (be_on or tp1_hit)) else "CLOSED_SL"
                    conn.execute(
                        "UPDATE open_trades SET status=?, closed_ts=?, exit_price=?, r_result=?, max_fav=?, last_bar_ts=?, bars_held=? WHERE id=?",
                        (status, now_utc_iso(), ex, r_res, round(max_fav, 4), bar_iso, held, tid),
                    )
                    conn.commit()
                    _notify_all(f"🛑 <b>{_esc(inst)} {_esc(mode)} BUY</b> {status} @ <code>{ex:.2f}</code> ({r_res:+.2f}R)")
                    break
                if bh > max_fav:
                    max_fav = bh
                if manual_exit:
                    if bh >= tp2:
                        r_res = calc_r(tp2)
                        conn.execute(
                            "UPDATE open_trades SET status='CLOSED_TP2', closed_ts=?, exit_price=?, r_result=?, max_fav=?, last_bar_ts=?, bars_held=? WHERE id=?",
                            (now_utc_iso(), tp2, r_res, round(max_fav, 4), bar_iso, held, tid),
                        )
                        conn.commit()
                        _notify_all(f"🎯 <b>{_esc(inst)} {_esc(mode)} BUY</b> TP2 @ <code>{tp2:.2f}</code> ({r_res:+.2f}R)")
                        break
                    if held >= max_hold:
                        ex = max(bc - slip, active_sl - slip)
                        r_res = calc_r(ex)
                        conn.execute(
                            "UPDATE open_trades SET status='CLOSED_TIMEOUT', closed_ts=?, exit_price=?, r_result=?, max_fav=?, last_bar_ts=?, bars_held=? WHERE id=?",
                            (now_utc_iso(), ex, r_res, round(max_fav, 4), bar_iso, held, tid),
                        )
                        conn.commit()
                        _notify_all(f"⏱️ <b>{_esc(inst)} {_esc(mode)} BUY</b> TIMEOUT @ <code>{ex:.2f}</code> ({r_res:+.2f}R)")
                        break
                else:
                    if not tp1_hit and bh >= tp1:
                        tp1_hit, be_on = 1, 1
                        active_sl = max(active_sl, entry + 0.08 * orig_risk)
                        conn.execute(
                            "UPDATE open_trades SET tp1_hit=1, be_active=1, sl=?, max_fav=?, last_bar_ts=?, bars_held=? WHERE id=?",
                            (round(active_sl, 4), round(max_fav, 4), bar_iso, held, tid),
                        )
                        conn.commit()
                        _notify_all(f"✅ <b>{_esc(inst)} {_esc(mode)} BUY</b> TP1 50% @ <code>{tp1:.2f}</code> | BE+ locked (SL <code>{active_sl:.2f}</code>)")
                    if not tp2_hit and bh >= tp2:
                        tp2_hit, be_on = 1, 1
                        active_sl = max(active_sl, tp1)
                        conn.execute(
                            "UPDATE open_trades SET tp2_hit=1, be_active=1, sl=?, max_fav=?, last_bar_ts=?, bars_held=? WHERE id=?",
                            (round(active_sl, 4), round(max_fav, 4), bar_iso, held, tid),
                        )
                        conn.commit()
                        _notify_all(f"🎯 <b>{_esc(inst)} {_esc(mode)} BUY</b> TP2 25% @ <code>{tp2:.2f}</code> | Runner SL <code>{active_sl:.2f}</code>")
                    if bh >= tp3:
                        r_res = calc_r(tp3)
                        conn.execute(
                            "UPDATE open_trades SET status='CLOSED_TP3', closed_ts=?, exit_price=?, r_result=?, max_fav=?, last_bar_ts=?, bars_held=? WHERE id=?",
                            (now_utc_iso(), tp3, r_res, round(max_fav, 4), bar_iso, held, tid),
                        )
                        conn.commit()
                        _notify_all(f"🚀 <b>{_esc(inst)} {_esc(mode)} BUY</b> TP3 @ <code>{tp3:.2f}</code> ({r_res:+.2f}R)")
                        break
                    if (max_fav - entry) >= be_trig:
                        new_sl = max(active_sl, entry + 0.08 * orig_risk, max_fav - t_dist)
                        if new_sl > active_sl:
                            active_sl, be_on = new_sl, 1
                            conn.execute(
                                "UPDATE open_trades SET be_active=1, sl=?, max_fav=?, last_bar_ts=?, bars_held=? WHERE id=?",
                                (round(active_sl, 4), round(max_fav, 4), bar_iso, held, tid),
                            )
                            conn.commit()
                    if held >= max_hold:
                        ex = max(bc - slip, active_sl - slip)
                        r_res = calc_r(ex)
                        conn.execute(
                            "UPDATE open_trades SET status='CLOSED_TIMEOUT', closed_ts=?, exit_price=?, r_result=?, max_fav=?, last_bar_ts=?, bars_held=? WHERE id=?",
                            (now_utc_iso(), ex, r_res, round(max_fav, 4), bar_iso, held, tid),
                        )
                        conn.commit()
                        _notify_all(f"⏱️ <b>{_esc(inst)} {_esc(mode)} BUY</b> TIMEOUT @ <code>{ex:.2f}</code> ({r_res:+.2f}R)")
                        break
            else:
                ao, ah, al, ac = op + spread / 2.0, hi + spread / 2.0, lo + spread / 2.0, cl + spread / 2.0
                if ao >= active_sl or ah >= active_sl:
                    ex = (ao + slip) if ao >= active_sl else (active_sl + slip)
                    r_res = calc_r(ex)
                    status = "CLOSED_TRAIL" if (not manual_exit and (be_on or tp1_hit)) else "CLOSED_SL"
                    conn.execute(
                        "UPDATE open_trades SET status=?, closed_ts=?, exit_price=?, r_result=?, max_fav=?, last_bar_ts=?, bars_held=? WHERE id=?",
                        (status, now_utc_iso(), ex, r_res, round(max_fav, 4), bar_iso, held, tid),
                    )
                    conn.commit()
                    _notify_all(f"🛑 <b>{_esc(inst)} {_esc(mode)} SELL</b> {status} @ <code>{ex:.2f}</code> ({r_res:+.2f}R)")
                    break
                if al < max_fav:
                    max_fav = al
                if manual_exit:
                    if al <= tp2:
                        r_res = calc_r(tp2)
                        conn.execute(
                            "UPDATE open_trades SET status='CLOSED_TP2', closed_ts=?, exit_price=?, r_result=?, max_fav=?, last_bar_ts=?, bars_held=? WHERE id=?",
                            (now_utc_iso(), tp2, r_res, round(max_fav, 4), bar_iso, held, tid),
                        )
                        conn.commit()
                        _notify_all(f"🎯 <b>{_esc(inst)} {_esc(mode)} SELL</b> TP2 @ <code>{tp2:.2f}</code> ({r_res:+.2f}R)")
                        break
                    if held >= max_hold:
                        ex = min(ac + slip, active_sl + slip)
                        r_res = calc_r(ex)
                        conn.execute(
                            "UPDATE open_trades SET status='CLOSED_TIMEOUT', closed_ts=?, exit_price=?, r_result=?, max_fav=?, last_bar_ts=?, bars_held=? WHERE id=?",
                            (now_utc_iso(), ex, r_res, round(max_fav, 4), bar_iso, held, tid),
                        )
                        conn.commit()
                        _notify_all(f"⏱️ <b>{_esc(inst)} {_esc(mode)} SELL</b> TIMEOUT @ <code>{ex:.2f}</code> ({r_res:+.2f}R)")
                        break
                else:
                    if not tp1_hit and al <= tp1:
                        tp1_hit, be_on = 1, 1
                        active_sl = min(active_sl, entry - 0.08 * orig_risk)
                        conn.execute(
                            "UPDATE open_trades SET tp1_hit=1, be_active=1, sl=?, max_fav=?, last_bar_ts=?, bars_held=? WHERE id=?",
                            (round(active_sl, 4), round(max_fav, 4), bar_iso, held, tid),
                        )
                        conn.commit()
                        _notify_all(f"✅ <b>{_esc(inst)} {_esc(mode)} SELL</b> TP1 50% @ <code>{tp1:.2f}</code> | BE+ locked (SL <code>{active_sl:.2f}</code>)")
                    if not tp2_hit and al <= tp2:
                        tp2_hit, be_on = 1, 1
                        active_sl = min(active_sl, tp1)
                        conn.execute(
                            "UPDATE open_trades SET tp2_hit=1, be_active=1, sl=?, max_fav=?, last_bar_ts=?, bars_held=? WHERE id=?",
                            (round(active_sl, 4), round(max_fav, 4), bar_iso, held, tid),
                        )
                        conn.commit()
                        _notify_all(f"🎯 <b>{_esc(inst)} {_esc(mode)} SELL</b> TP2 25% @ <code>{tp2:.2f}</code> | Runner SL <code>{active_sl:.2f}</code>")
                    if al <= tp3:
                        r_res = calc_r(tp3)
                        conn.execute(
                            "UPDATE open_trades SET status='CLOSED_TP3', closed_ts=?, exit_price=?, r_result=?, max_fav=?, last_bar_ts=?, bars_held=? WHERE id=?",
                            (now_utc_iso(), tp3, r_res, round(max_fav, 4), bar_iso, held, tid),
                        )
                        conn.commit()
                        _notify_all(f"🚀 <b>{_esc(inst)} {_esc(mode)} SELL</b> TP3 @ <code>{tp3:.2f}</code> ({r_res:+.2f}R)")
                        break
                    if (entry - max_fav) >= be_trig:
                        new_sl = min(active_sl, entry - 0.08 * orig_risk, max_fav + t_dist)
                        if new_sl < active_sl:
                            active_sl, be_on = new_sl, 1
                            conn.execute(
                                "UPDATE open_trades SET be_active=1, sl=?, max_fav=?, last_bar_ts=?, bars_held=? WHERE id=?",
                                (round(active_sl, 4), round(max_fav, 4), bar_iso, held, tid),
                            )
                            conn.commit()
                    if held >= max_hold:
                        ex = min(ac + slip, active_sl + slip)
                        r_res = calc_r(ex)
                        conn.execute(
                            "UPDATE open_trades SET status='CLOSED_TIMEOUT', closed_ts=?, exit_price=?, r_result=?, max_fav=?, last_bar_ts=?, bars_held=? WHERE id=?",
                            (now_utc_iso(), ex, r_res, round(max_fav, 4), bar_iso, held, tid),
                        )
                        conn.commit()
                        _notify_all(f"⏱️ <b>{_esc(inst)} {_esc(mode)} SELL</b> TIMEOUT @ <code>{ex:.2f}</code> ({r_res:+.2f}R)")
                        break

            conn.execute(
                "UPDATE open_trades SET max_fav=?, last_bar_ts=?, bars_held=? WHERE id=?",
                (round(max_fav, 4), bar_iso, held, tid),
            )
            conn.commit()

    return monitored_ids


def correlation_cap_ok(conn: sqlite3.Connection, inst: str, new_risk_usd: float) -> bool:
    bucket = INSTRUMENTS[inst]["corr_bucket"]
    same_bucket = [k for k, v in INSTRUMENTS.items() if v["corr_bucket"] == bucket]
    placeholders = ",".join("?" for _ in same_bucket)
    open_rows = conn.execute(
        f"SELECT COALESCE(SUM(risk_usd), 0) FROM open_trades WHERE status='OPEN' AND instrument IN ({placeholders})",
        tuple(same_bucket),
    ).fetchone()
    open_risk_usd = float(open_rows[0] or 0.0)
    bal = effective_balance(conn)
    max_bucket_usd = bal * (float(ACCOUNT["max_corr_bucket_risk"]) / 100.0)
    return (open_risk_usd + new_risk_usd) <= (max_bucket_usd + 1e-6)


def portfolio_heat_ok(conn: sqlite3.Connection, new_risk_usd: float) -> bool:
    open_row = conn.execute("SELECT COALESCE(SUM(risk_usd), 0) FROM open_trades WHERE status='OPEN'").fetchone()
    total_open = float(open_row[0] or 0.0)
    bal = effective_balance(conn)
    max_heat_usd = bal * (float(ACCOUNT["max_total_heat_pct"]) / 100.0)
    return (total_open + new_risk_usd) <= (max_heat_usd + 1e-6)


def cooldown_ok(conn: sqlite3.Connection, inst: str, mode: str, direction: str, bar_ts: str, risk_usd: float) -> Tuple[bool, str]:
    """v4.9.13 (audit #8 #3a): kembalikan (ok, alasan) — dulu bool saja dan
    mencatat note_reject('portfolio') di dalam sementara pemanggil run_live
    selalu memanggil note_reject('cooldown') lagi -> 1 penolakan terhitung
    2x di breakdown. Pencatatan kini tanggung jawab PEMANGGIL (tepat 1x).
    alasan: 'open' | 'dup_bar' | 'portfolio' | 'cooldown_age' | 'ok'."""
    if conn.execute("SELECT COUNT(*) FROM open_trades WHERE instrument=? AND mode=? AND status='OPEN'", (inst, mode)).fetchone()[0] > 0:
        return False, "open"
    if conn.execute("SELECT COUNT(*) FROM signals WHERE instrument=? AND mode=? AND bar_ts=?", (inst, mode, bar_ts)).fetchone()[0] > 0:
        return False, "dup_bar"
    if not correlation_cap_ok(conn, inst, risk_usd):
        logging.info(f"[corr-cap] skip {inst} {mode}: correlation bucket exposure would exceed cap")
        return False, "portfolio"
    if not portfolio_heat_ok(conn, risk_usd):
        logging.info(f"[heat-cap] skip {inst} {mode}: total portfolio heat cap reached")
        return False, "portfolio"
    row = conn.execute("SELECT direction, last_ts, last_bar_ts FROM cooldown WHERE instrument=? AND mode=?", (inst, mode)).fetchone()
    if not row:
        return True, "ok"
    last_dir, last_ts, last_bar = row
    if last_bar and last_bar == bar_ts:
        return False, "dup_bar"
    tf = TIMEFRAMES[mode]
    age_min = (now_utc() - _parse_ts(last_ts)).total_seconds() / 60.0
    if age_min < (tf["cooldown_same_min"] if last_dir == direction else tf["cooldown_flip_min"]):
        return False, "cooldown_age"
    return True, "ok"


def notify_closed_trade_results(conn: sqlite3.Connection) -> int:
    """v4.9.24 (permintaan pemilik): notif instan hasil sinyal bot utama —
    🎯 TERCAPAI / ❌ GAGAL begitu posisi tertutup (TP/SL/timeout), bukan
    menunggu rekap audit. Idempoten via kolom result_notified: kirim gagal
    tidak menandai baris, otomatis dicoba lagi di run cron berikutnya."""
    rows = conn.execute(
        "SELECT id, instrument, mode, direction, entry, exit_price, r_result, "
        "status, closed_ts, risk_usd FROM open_trades "
        "WHERE status!='OPEN' AND r_result IS NOT NULL "
        "AND (result_notified=0 OR result_notified IS NULL) "
        "ORDER BY closed_ts LIMIT 10"
    ).fetchall()
    if not rows:
        return 0
    agg = conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(CASE WHEN r_result>0 THEN 1 ELSE 0 END), 0), "
        "COALESCE(SUM(r_result), 0.0) FROM open_trades "
        "WHERE status!='OPEN' AND r_result IS NOT NULL"
    ).fetchone()
    n_tot, n_win, sum_r = int(agg[0]), int(agg[1]), float(agg[2])
    sent = 0
    for tid, inst, mode, direction, entry, exit_px, r, status, closed_ts, risk_usd in rows:
        if status == "CLOSED_TIMEOUT":
            head = "⏱ TIMEOUT (target tidak tersentuh)"
        elif (r or 0) > 0:
            head = "🎯 TERCAPAI"
        else:
            head = "❌ GAGAL (SL tersentuh)"
        msg = (
            f"🏁 <b>HASIL SINYAL</b> — {_esc(inst)} {mode} {direction}\n"
            f"{head} {r:+.2f}R\n"
            f"Entry: {entry:g} → Exit: {exit_px if exit_px is not None else '-'} | Tutup: {closed_ts}\n"
            f"Status ledger: {status} | Risiko: ${risk_usd or 0:.0f}\n"
            f"📊 Total bot sejauh ini: {n_tot} OP | WR {100.0 * n_win / max(n_tot, 1):.0f}% | ΣR {sum_r:+.2f}"
        )
        if send_telegram(msg):
            conn.execute("UPDATE open_trades SET result_notified=1 WHERE id=?", (tid,))
            conn.commit()
            sent += 1
            logging.info(f"[outcome-notif] #{tid} {inst} {mode} {direction} {status} {r:+.2f}R terkirim")
    return sent


def run_live(conn: sqlite3.Connection) -> None:
    # v4.9.1: catat waktu run produksi — dipakai Status Sistem utk hitung gap cron
    state_set(conn, "last_live_run_ts", now_utc_iso())
    monitored_ids = monitor_open_trades(conn)
    # v4.9.24: notif hasil sinyal instan — posisi yang baru saja ditutup monitor
    # (baris di atas) langsung dilaporkan; non-fatal agar live tetap jalan.
    try:
        notify_closed_trade_results(conn)
    except Exception as e:
        logging.warning(f"[outcome-notif] gagal: {e}")
    retry_pending_notifications(conn, monitored_ids)
    check_circuit_breaker(conn)
    update_weekly_lock(conn)
    GLOBAL["live_risk_scale"] = early_warning_update(conn)
    if hibernation_active(conn):
        logging.warning("[safe-mode] hibernation active: live signal generation skipped")
        return
    if weekly_drawdown_locked(conn):
        logging.warning("[weekly-lock] active: live signal generation skipped")
        return

    calibrated = load_calibrated_params()
    bal_now = effective_balance(conn)
    candidates: List[Dict[str, Any]] = []

    for inst in _active_instruments():
        for mode in ("SCALPING", "INTRADAY", "SWING"):
            # v4.9.13 (audit #8 #3b): set ctx SEBELUM note_reject off-flags —
            # dulu penolakan scalping_off/intraday_off menempel ke (inst, mode)
            # iterasi sebelumnya (konteks basi) di breakdown penolakan.
            _set_reject_ctx(inst, mode)
            if mode == "SCALPING" and not ENABLE_SCALPING:
                note_reject("scalping_off")
                continue
            if mode == "INTRADAY" and not ENABLE_INTRADAY:
                note_reject("intraday_off")
                continue
            if not market_open(inst, for_monitoring=False, mode=mode):
                continue
            try:
                sig = evaluate_signal(inst, mode, calibrated, bal_override=bal_now)
                if sig is not None:
                    candidates.append(sig)
            except Exception as e:
                logging.exception(f"[eval] {inst} {mode}: {e}")

    candidates.sort(key=lambda s: (int(s["score"]), float(s["adx"])), reverse=True)

    for sig in candidates:
        inst, mode = sig["instrument"], sig["mode"]
        _set_reject_ctx(inst, mode)  # v4.9.12 (audit #7 #8): breakdown per inst:mode
        # v4.9.13 (audit #8 #3a): cooldown_ok kini return (ok, alasan);
        # catat TEPAT 1x — 'portfolio' utk corr-cap/heat-cap, 'cooldown' utk sisanya
        # (posisi terbuka, bar duplikat, jeda cooldown belum lewat).
        _cd_ok, _cd_reason = cooldown_ok(conn, inst, mode, sig["direction"], sig["bar_ts"], sig["risk_usd"])
        if not _cd_ok:
            note_reject("portfolio" if _cd_reason == "portfolio" else "cooldown")
            continue

        # v4.9.7 (audit #6 #3): umur dari BAR CLOSE (bukan open) — cron telat
        # tidak lagi membunuh sinyal segar.
        sig_age_min = _signal_age_min(sig["bar_ts"], mode)
        max_age_min = float(MAX_SIGNAL_AGE_MIN.get(mode, 30.0))
        micro_now = fetch_live_microstructure(inst, use_cache=True)
        sl_dist_abs = max(abs(float(sig["entry"]) - float(sig["sl"])), 1e-9)
        try:
            live_price = float(micro_now.get("price") or 0.0)
        except (TypeError, ValueError):
            live_price = 0.0
        if not math.isfinite(live_price) or live_price <= 0:
            logging.warning(f"[stale-skip] {inst} {mode}: harga pembanding tidak tersedia")
            note_reject("data")
            continue
        if live_price:
            # v4.9.12 (audit #7 #7): bandingkan mid live vs MID entry — dulu vs
            # sig['entry'] yang sudah termasuk spread/2 + slippage, sehingga
            # toleransi drift terpotong biaya transaksi itu sendiri.
            _mid_ref = _sig_mid_reference(sig, inst)
            drift_vs_sl = abs(live_price - _mid_ref) / sl_dist_abs
        if sig_age_min > max_age_min or drift_vs_sl > float(MAX_ENTRY_DRIFT_FRAC):
            logging.warning(
                f"[stale-skip] {inst} {mode} {sig['direction']} bar={sig['bar_ts']} "
                f"age={sig_age_min:.1f}m (max {max_age_min:.0f}m) drift_vs_sl={drift_vs_sl*100:.1f}% — not actionable, skipped"
            )
            note_reject("stale")
            continue

        signal_id = make_signal_id(inst, mode, sig["bar_ts"], sig["direction"])
        if conn.execute("SELECT 1 FROM signals WHERE signal_id=? LIMIT 1", (signal_id,)).fetchone():
            logging.info(f"[dedup] {inst} {mode} {sig['direction']} bar={sig['bar_ts']} already signaled ({signal_id})")
            continue
        msg = format_signal_message(sig)
        monitor_bar_ts = sig.get("monitor_bar_ts") or sig["bar_ts"]
        with conn:
            cur = conn.execute(
                "INSERT INTO signals(ts,bar_ts,instrument,mode,direction,entry,sl,tp1,tp2,tp3,lot,risk_usd,score,setup,regime,source,message,notified,signal_id) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,?)",
                (
                    sig["ts"], sig["bar_ts"], inst, mode, sig["direction"], sig["entry"], sig["sl"],
                    sig["tp1"], sig["tp2"], sig["tp3"], sig["lot"], sig["risk_usd"], sig["score"],
                    sig["setup"], sig["regime"], sig["source"], msg, signal_id,
                ),
            )
            sig_id = cur.lastrowid
            conn.execute(
                "INSERT INTO open_trades(opened_ts,instrument,mode,direction,entry,initial_sl,sl,tp1,tp2,tp3,lot,risk_usd,max_fav,trail_dist,last_bar_ts,bars_held,source,signal_id) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    sig["ts"], inst, mode, sig["direction"], sig["entry"], sig["sl"], sig["sl"],
                    sig["tp1"], sig["tp2"], sig["tp3"], sig["lot"], sig["risk_usd"], sig["entry"],
                    sig["trail_dist"], monitor_bar_ts, 0, sig["source"], signal_id,
                ),
            )
            conn.execute(
                "INSERT INTO cooldown(instrument,mode,direction,last_ts,last_bar_ts) VALUES(?,?,?,?,?) "
                "ON CONFLICT(instrument,mode) DO UPDATE SET direction=excluded.direction, last_ts=excluded.last_ts, last_bar_ts=excluded.last_bar_ts",
                (inst, mode, sig["direction"], sig["ts"], sig["bar_ts"]),
            )
        tg_ok, dc_ok = _notify_all(msg)
        if tg_ok or dc_ok:
            conn.execute("UPDATE signals SET notified=1 WHERE id=?", (sig_id,))
            conn.commit()


# ==============================================================================
# SHADOW LAB & FORENSIC AUDIT
# ==============================================================================
def _replay_signal_manual(
    df_ent: Any,
    bar_ts: str,
    direction: str,
    entry: float,
    sl: float,
    tp: float,
    instrument: str = "XAUUSD",
    max_hold_bars: Optional[int] = None,
) -> Optional[float]:
    # FIX #5: paritas penuh replay dengan monitor_open_trades (spread/2 + slippage + gap open + fee_bps)
    # v4.9.3 (audit A5): max_hold_bars — posisi replay yang tak pernah kena SL/TP
    # ditutup di close bar ke-N (paritas dgn backtest_mtf_fast & monitor_open_trades),
    # tidak menggantung OPEN selamanya.
    try:
        sec = _to_epoch_sec(df_ent.index)
        start = _parse_ts(bar_ts).timestamp() + 1.0
        risk = abs(float(entry) - float(sl))
        if risk <= 0:
            return None
        spread = float(GLOBAL["spread_pts"].get(instrument, 0.35))
        slip = float(GLOBAL["slippage_pts"].get(instrument, 0.15))
        fee_bps = float(GLOBAL["taker_fee_bps"].get(instrument, 0.0))
        half_sp = spread / 2.0
        _bars_seen = 0
        for i in range(len(df_ent)):
            if sec[i] <= start:
                continue
            _bars_seen += 1
            bar = df_ent.iloc[i]
            op, hi, lo = float(bar["Open"]), float(bar["High"]), float(bar["Low"])
            # v4.9.4 (audit #3 BUG#4): paritas timeout dgn monitor_open_trades —
            # (1) cek timeout di bar ke-N SETELAH cek SL/TP bar yang sama (dulu:
            # di bar N+1 SEBELUM SL/TP -> SL/TP di bar timeout diabaikan);
            # (2) exit timeout pakai slip dan di-clamp ke SL (dulu: close telanjang
            # tanpa slip, bisa mencatat rugi lebih dalam dari -1R).
            if direction == "BUY":
                bo, bl, bh = op - half_sp, lo - half_sp, hi - half_sp
                if bo <= sl:
                    ex = bo - slip
                elif bl <= sl:
                    ex = sl - slip
                elif bh >= tp:
                    ex = tp
                elif max_hold_bars is not None and _bars_seen >= int(max_hold_bars):
                    ex = max(float(bar["Close"]) - half_sp - slip, sl - slip)
                else:
                    continue
                gross_r = (ex - entry) / risk
            else:
                ao, ah, al = op + half_sp, hi + half_sp, lo + half_sp
                if ao >= sl:
                    ex = ao + slip
                elif ah >= sl:
                    ex = sl + slip
                elif al <= tp:
                    ex = tp
                elif max_hold_bars is not None and _bars_seen >= int(max_hold_bars):
                    ex = min(float(bar["Close"]) + half_sp + slip, sl + slip)
                else:
                    continue
                gross_r = (entry - ex) / risk
            fee_r = (entry + max(0.0, ex)) * (fee_bps / 10000.0) / risk
            return round(gross_r - fee_r, 4)
        return None
    except Exception:
        return None


def _make_shadow_allow(
    cfg: Dict[str, Any],
    hurst_at: Callable[[int], Optional[float]],
    ry_delta_at: Callable[[int], Optional[float]],
) -> Optional[Callable[[int, str], bool]]:
    hmin = cfg.get("hurst_min")
    macro = bool(cfg.get("macro_yield"))
    if hmin is None and not macro:
        return None

    def allow(i: int, direction: str) -> bool:
        if hmin is not None:
            h = hurst_at(i)
            if h is None or h < float(hmin):
                return False
        if macro:
            dy = ry_delta_at(i)
            if dy is None:
                return False
            if direction == "BUY" and dy > 0:
                return False
            if direction == "SELL" and dy < 0:
                return False
        return True

    return allow


def _ext_guard_skip(fill: float, direction: str, atr: float, win_hi: float,
                    win_lo: float, cfg: Dict[str, Any]) -> bool:
    """RN-048 (shadow varian): guard late-entry. SELL yang fill-nya sudah
    dekat ekstren rendah N-bar (profil trade #2, RN-047) = mengejar ekstensi
    → di-skip. BUY simetris terhadap ekstren tinggi. Aman utk input buruk."""
    try:
        if not (math.isfinite(fill) and math.isfinite(win_hi) and math.isfinite(win_lo)):
            return False
        if atr is None or not math.isfinite(atr) or atr <= 0:
            return False
        room = float(cfg.get("atr_mult", 0.5)) * atr
        if direction == "SELL":
            return fill <= win_lo + room
        if direction == "BUY":
            return fill >= win_hi - room
        return False
    except Exception:
        return False


def _structure_sl(sl_p: float, direction: str, atr: float, win_hi: float,
                  win_lo: float, cfg: Dict[str, Any]) -> float:
    """RN-048 (shadow varian): SL struktural — selalu DI LUAR level swing
    N-bar (BSL/SSL) + buffer, bukan magnet sweep likuiditas. Hanya MELEBARkan
    SL (tidak pernah mengencangkan): SELL → max(sl_atr, swing_hi + buffer);
    BUY → min(sl_atr, swing_lo − buffer). Aman utk input buruk."""
    try:
        if not (math.isfinite(sl_p) and math.isfinite(win_hi) and math.isfinite(win_lo)):
            return sl_p
        if atr is None or not math.isfinite(atr) or atr <= 0:
            return sl_p
        buf = float(cfg.get("buffer_atr", 0.25)) * atr
        if direction == "SELL":
            return max(sl_p, win_hi + buf)
        if direction == "BUY":
            return min(sl_p, win_lo - buf)
        return sl_p
    except Exception:
        return sl_p


def _shadow_eval_cache(
    conn: sqlite3.Connection,
    inst: str,
    mode: str,
    strat: str,
    sc: Optional[List[Optional[Tuple[str, float]]]],
    df_ent: Any,
    ent_a: Dict[str, Any],
    ent_dts: List[datetime],
    ent_open_ts: Any,
    sl_mult: float,
    tp_mult: float,
    since_ts: float,
    spr: float,
    slp: float,
    now_iso: str,
    base_pf: float,
    allow: Optional[Callable[[int, str], bool]] = None,
    sl_structure: Optional[Dict[str, Any]] = None,
    ext_guard: Optional[Dict[str, Any]] = None,
) -> Optional[str]:
    if sc is None:
        return None
    n = len(df_ent)
    for i in range(80, n - 2):
        if ent_open_ts[i] <= since_ts or sc[i] is None:
            continue
        direction0, _ = sc[i]
        if allow is not None and not allow(i, str(direction0)):
            continue
        bar_ts = ent_dts[i].strftime("%Y-%m-%dT%H:%M:%SZ")
        dup = conn.execute(
            "SELECT 1 FROM shadow_signals WHERE instrument=? AND mode=? AND strategy=? AND bar_ts=?",
            (inst, mode, strat, bar_ts),
        ).fetchone()
        if dup:
            continue
        direction, atr = sc[i]
        atr = float(atr)
        sl_dist = sl_mult * atr
        if direction == "BUY":
            fill = float(ent_a["Open"][i + 1]) + spr / 2.0 + slp
            sl_p, tp_p = fill - sl_dist, fill + tp_mult * atr
        else:
            fill = float(ent_a["Open"][i + 1]) - spr / 2.0 - slp
            sl_p, tp_p = fill + sl_dist, fill - tp_mult * atr
        # RN-048: guard late-entry — sinyal yang mengejar ekstren N-bar di-skip.
        if ext_guard is not None:
            lb = max(1, int(ext_guard.get("lookback", 32)))
            w_hi = float(np.max(ent_a["High"][max(0, i - lb + 1): i + 1]))
            w_lo = float(np.min(ent_a["Low"][max(0, i - lb + 1): i + 1]))
            if _ext_guard_skip(fill, direction, atr, w_hi, w_lo, ext_guard):
                continue
        # RN-048: SL struktural — SL di luar swing N-bar (hanya melebar).
        if sl_structure is not None:
            lb = max(1, int(sl_structure.get("lookback", 12)))
            w_hi = float(np.max(ent_a["High"][max(0, i - lb + 1): i + 1]))
            w_lo = float(np.min(ent_a["Low"][max(0, i - lb + 1): i + 1]))
            sl_p = _structure_sl(sl_p, direction, atr, w_hi, w_lo, sl_structure)
        # v4.9.3 (audit A5): biaya replay PER INSTRUMEN (bukan XAUUSD utk semua) +
        # timeout maksimal-hold paritas dgn backtest/monitor.
        r = _replay_signal_manual(df_ent, bar_ts, direction, fill, sl_p, tp_p,
                                  instrument=inst, max_hold_bars=int(TIMEFRAMES[mode]["max_hold_bars"]))
        outcome = "OPEN" if r is None else ("WIN" if r > 0 else "LOSS")
        conn.execute(
            "INSERT OR IGNORE INTO shadow_signals(ts,instrument,mode,strategy,direction,bar_ts,entry,sl,tp,outcome,r_result) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (now_iso, inst, mode, strat, direction, bar_ts, round(fill, 4), round(sl_p, 4), round(tp_p, 4), outcome, r),
        )
    open_rows = conn.execute(
        "SELECT id, direction, bar_ts, entry, sl, tp FROM shadow_signals "
        "WHERE instrument=? AND mode=? AND strategy=? AND outcome='OPEN'",
        (inst, mode, strat),
    ).fetchall()
    for rid, d, bts, e, s, t in open_rows:
        r = _replay_signal_manual(df_ent, bts, d, float(e), float(s), float(t),
                                  instrument=inst, max_hold_bars=int(TIMEFRAMES[mode]["max_hold_bars"]))
        if r is not None:
            conn.execute("UPDATE shadow_signals SET outcome=?, r_result=? WHERE id=?", ("WIN" if r > 0 else "LOSS", r, rid))
    conn.commit()
    res = conn.execute(
        "SELECT r_result FROM shadow_signals WHERE instrument=? AND mode=? AND strategy=? AND r_result IS NOT NULL",
        (inst, mode, strat),
    ).fetchall()
    n_res = len(res)
    if n_res == 0:
        return None
    rs_ = [float(x[0]) for x in res]
    gw = sum(r for r in rs_ if r > 0)
    gl = abs(sum(r for r in rs_ if r < 0))
    pf = (gw / gl) if gl > 1e-9 else (999.0 if gw > 0 else 0.0)
    verdict = ""
    if n_res >= 20 and pf > 1.0 and (base_pf <= 0 or pf >= base_pf):
        verdict = " → KANDIDAT PROMOSI"
    elif n_res >= 20:
        verdict = " → TIDAK DIPROMOSIKAN"
    pf_disp = "tanpa-loss(n-min)" if (gl <= 1e-9 and gw > 0) else f"{pf:.2f}"
    line = f"🧬 {inst} {mode} shadow[{strat}]: n={n_res} PF={pf_disp} (baseline {base_pf:.2f}){verdict}"
    logging.info(f"[shadow] {inst} {mode} {strat} n={n_res} pf={pf:.2f}")
    return line


def _ensure_shadow_engine_continuity(conn: sqlite3.Connection) -> Optional[str]:
    """v4.9.0c: paritas mesin statistik shadow. Shadow memakai mesin scoring yang
    sama dgn produksi; saat mesin berubah (mis. v4.9.0 menambah poin OB-sweep &
    penolakan htf_tight_chop), statistik lama tidak lagi sebanding dgn baris baru.
    Mencampurnya = statistik menyesatkan. Solusi jujur: reset tabel shadow saat
    versi mesin berganti, evaluasi ulang penuh dgn mesin baru (data historis tetap
    aman di riwayat git branch state-data)."""
    prev = state_get(conn, "shadow_engine_version")
    if prev == BOT_VERSION:
        return None
    try:
        n = int(conn.execute("SELECT COUNT(*) FROM shadow_signals").fetchone()[0] or 0)
        conn.execute("DELETE FROM shadow_signals")
        conn.commit()
        state_set(conn, "last_shadow_ts", "")
        state_set(conn, "shadow_engine_version", BOT_VERSION)
        return (
            f"♻️ Statistik SHADOW direset ({n} baris; mesin {prev or 'lama'} → {BOT_VERSION}) "
            "— evaluasi dimulai ulang dgn mesin terbaru agar n/PF jujur & sebanding."
        )
    except Exception as e:
        logging.warning(f"[shadow] continuity reset gagal: {e}")
        return None


def _disabled_shadow_note(conn: sqlite3.Connection, key: str, base: Dict[str, Any]) -> Optional[str]:
    """v4.8.8 (audit 22:38, DIPULIHKAN di v4.9.0 — dihapus mentor): baris shadow
    utk instrumen yang dinonaktifkan kalibrasi tidak boleh menghilang diam-diam
    dari output audit. Kembalikan satu baris penjelasan jujur bila ada histori."""
    inst, mode = key.split(":", 1)
    try:
        has_hist = conn.execute(
            "SELECT 1 FROM shadow_signals WHERE instrument=? AND mode=? LIMIT 1",
            (inst, mode),
        ).fetchone()
    except Exception:
        return None
    if not has_hist:
        return None
    pf = float(base.get("oos_pf") or 0.0)
    return (
        f"🧬 {inst} {mode} shadow: instrumen NONAKTIF oleh kalibrasi "
        f"(OOS PF={pf:.2f}, gagal walk-forward) — histori shadow aman di DB, "
        "evaluasi dijeda s/d instrumen aktif kembali."
    )


def run_shadow_evaluation(conn: sqlite3.Connection, preloaded_data: Optional[Dict[Tuple[str, str], Tuple[Any, Any]]] = None) -> List[str]:
    logging.info("[shadow] evaluation start")
    cal = load_calibrated_params()
    last = state_get(conn, "last_shadow_ts")
    since_dt = _parse_ts(last) if last else (now_utc() - timedelta(days=2))
    since_ts = since_dt.timestamp()
    report: List[str] = []
    now_iso = now_utc_iso()

    for key, base in sorted(cal.items()):
        if not isinstance(base, dict) or (not base.get("enabled", False) and key not in SHADOW_FORCE):
            # v4.8.8 (dipulihkan v4.9.0): kunci nonaktif dgn histori shadow
            # tetap dilaporkan — tidak menghilang diam-diam dari output audit.
            if isinstance(base, dict):
                _note = _disabled_shadow_note(conn, key, base)
                if _note:
                    report.append(_note)
            continue
        inst, mode = key.split(":", 1)
        try:
            if preloaded_data and (inst, mode) in preloaded_data:
                df_htf, df_ent = preloaded_data[(inst, mode)]
                # v4.9.3 (audit C3): data preloaded dari audit (min_bars_override=10) bisa
                # < 400 bar -> jangan SKIP diam-diam; tarik histori penuh utk shadow.
                if df_htf is None or df_ent is None or len(df_ent) < 400:
                    df_htf, df_ent, _ = fetch_pair_locked(inst, mode, history=True)
            else:
                df_htf, df_ent, _ = fetch_pair_locked(inst, mode, history=True)
            if df_htf is None or df_ent is None or len(df_ent) < 400:
                continue
            df_htf, df_ent = compute_indicators(df_htf), compute_indicators(df_ent)
            htf_a, ent_a = extract_arrays(df_htf), extract_arrays(df_ent)
            htf_sh, htf_sl = extract_causal_swings(df_htf, lookback=int(GLOBAL["swing_lookback"]))
            tf = TIMEFRAMES[mode]
            htf_close_ts = _to_epoch_sec(df_htf.index) + tf["htf_sec"]
            ent_open_ts = _to_epoch_sec(df_ent.index)
            ent_close_ts = ent_open_ts + tf["entry_sec"]
            ent_dts = [ts.to_pydatetime() for ts in df_ent.index]
            base_th = int(base.get("threshold", 66) or 66)
            base_sl = float(base.get("sl_mult", 2.3) or 2.3)
            base_tp = float(base.get("tp_mult", 4.8) or 4.8)
            base_pf = float(base.get("oos_pf") or 0.0)
            spr = float(GLOBAL["spread_pts"].get(inst, 1.0))
            slp = float(GLOBAL["slippage_pts"].get(inst, 0.1))

            hurst_memo: Dict[int, Optional[float]] = {}

            def _hurst_at(i: int) -> Optional[float]:
                if i not in hurst_memo:
                    hurst_memo[i] = _hurst_exponent(ent_a["Close"][max(0, i - 299) : i + 1])
                return hurst_memo[i]

            ry_rows: List[Tuple[str, float]] = []
            if inst == "XAUUSD":
                try:
                    ry_rows = _fred_series("DFII10")
                except Exception:
                    ry_rows = []

            def _ry_delta_at(i: int) -> Optional[float]:
                if not ry_rows:
                    return None
                bar_date = ent_dts[i].strftime("%Y-%m-%d")
                past = [v for d, v in ry_rows if d < bar_date]
                if len(past) < 6:
                    return None
                return round(past[-1] - past[-6], 3)

            cands = dict(SHADOW_CANDIDATES)
            if inst == "XAUUSD" and ry_rows:
                cands["rydn"] = {"macro_yield": True}

            for strat, cfg in cands.items():
                th = base_th + int(cfg.get("threshold_delta", 0))
                tp_mult = float(cfg.get("tp_override", base_tp))
                sl_mult = float(cfg.get("sl_override", base_sl))
                sc = precompute_signals_for_threshold(htf_a, htf_sh, htf_sl, htf_close_ts, ent_a, ent_close_ts, ent_dts, inst, mode, th)
                # v4.9.5 (audit #4 / C1): reset versi TIDAK lagi menanam histori masa
                # lalu sbg hasil shadow — sebelumnya eff_since=0.0 saat tabel kosong
                # membuat ratusan bar historis masuk sbg "hasil shadow" (backfill,
                # bukan forward). Kini MURNI forward: window since_ts (sejak
                # last_shadow_ts / 48 jam terakhir) berlaku juga saat tabel kosong.
                eff_since = since_ts
                line = _shadow_eval_cache(
                    conn, inst, mode, strat, sc, df_ent, ent_a, ent_dts, ent_open_ts,
                    sl_mult, tp_mult, eff_since, spr, slp, now_iso, base_pf,
                    allow=_make_shadow_allow(cfg, _hurst_at, _ry_delta_at),
                    sl_structure=cfg.get("sl_structure"),
                    ext_guard=cfg.get("ext_guard"),
                )
                if line:
                    report.append(line)

            if key in SHADOW_FORCE and not base.get("enabled", False):
                for fam, variants in COMMITTEE_VARIANTS.items():
                    for var in variants:
                        strat = f"{fam}/{var['name']}"
                        sc2 = _committee_sig_cache(fam, ent_a, ent_dts, inst, mode, var)
                        line = _shadow_eval_cache(
                            conn, inst, mode, strat, sc2, df_ent, ent_a, ent_dts, ent_open_ts,
                            float(tf["sl_atr"]), float(tf["tp_atr"][1]), since_ts, spr, slp, now_iso, base_pf,
                        )
                        if line:
                            report.append(line)
        except Exception as e:
            logging.error(f"[shadow] {inst} {mode}: {e}")
    state_set(conn, "last_shadow_ts", now_utc_iso())
    logging.info("[shadow] done")
    return report


def _tg_note_result(ok: bool) -> None:
    """v4.9.0e (Dokter Internal): catat hasil kirim Telegram ke state DB (bila
    koneksi state tersedia) agar kegagalan beruntun terdeteksi mandiri."""
    try:
        conn = _state_conn_ref.get("conn")
        if conn is None:
            return
        if ok:
            state_set(conn, "tg_fail_streak", "0")
        else:
            streak = int(state_get(conn, "tg_fail_streak") or 0) + 1
            state_set(conn, "tg_fail_streak", str(streak))
    except Exception as e:
        logging.debug("[bot] fallback non-fatal: %s", e)
        pass


def _state_age_h(conn: sqlite3.Connection, key: str) -> Optional[float]:
    """Usia (jam) sebuah penanda waktu ISO di state; None bila kosong/tak valid."""
    v = state_get(conn, key)
    if not v:
        return None
    try:
        return (now_utc() - _parse_ts(v)).total_seconds() / 3600.0
    except Exception:
        return None


def run_internal_doctor(conn: sqlite3.Connection) -> List[str]:
    """v4.9.0e (Dokter Internal): pemeriksaan gejala mandiri + obat otomatis yang aman.
    Filosofi: bot memeriksa dirinya tiap audit; gejala yang obatnya AMAN dan
    IDEMPOTEN diberikan langsung (self-heal pada run berikutnya), sisanya
    dilaporkan jujur untuk eskalasi. TIDAK menyentuh mesin scoring/risiko."""
    findings: List[str] = []
    n_checks = 0

    def _find(sev: str, symptom: str, remedy: str, applied: bool) -> None:
        tag = {"CRIT": "🔴 KRITIS", "WARN": "🟡 OBAT DIBERIKAN", "INFO": "⚪ INFO"}.get(sev, sev)
        act = "sudah diterapkan, pantau run berikutnya" if applied else "BUTUH TINDAKAN MANUAL"
        findings.append(f"🩺 {tag}: {symptom} → obat: {remedy} ({act})")

    # 1. Integritas database state
    n_checks += 1
    try:
        qc = conn.execute("PRAGMA quick_check").fetchone()[0]
        if str(qc).lower() != "ok":
            _find("CRIT", f"integritas DB state bermasalah: {qc}", "hentikan penulisan state & laporkan — JANGAN menimpa", False)
    except Exception as e:
        _find("CRIT", f"quick_check gagal dijalankan: {e}", "periksa disk runner", False)

    # 2. Kalender berita usang (cache > 48 jam = fetch FF gagal beruntun)
    # v4.9.4 (audit #3 BUG#3a): TIDAK lagi menghapus news_cache. Feed FF adalah
    # kalender MINGGUAN — cache berumur 50j masih memuat jadwal FOMC/NFP/CPI
    # Kamis–Jumat. Menghapusnya saat feed gagal membuat mode jatuh ke "none"
    # (tanpa pelindung berita sama sekali). fetch_news_events() selalu mencoba
    # HTTP live tiap 15 menit tanpa terhalang isi cache, jadi tidak ada gunanya
    # membersihkan cache secara paksa. Batas 7 hari bawaan tetap berlaku.
    n_checks += 1
    try:
        raw = state_get(conn, "news_cache")
        if raw:
            age_h = (now_utc().timestamp() - float(json.loads(raw).get("ts", 0))) / 3600.0
            if age_h > 48.0:
                _find("WARN", f"cache kalender berita usang ({age_h:.0f}j — fetch kemungkinan gagal beruntun)",
                      "cache DIPERTAHANKAN (masih memuat jadwal sisa minggu); fetch live dicoba ulang tiap 15 menit", True)
    except Exception as e:
        logging.debug("[bot] fallback non-fatal: %s", e)
        pass

    # 3. Evaluasi shadow macet
    n_checks += 1
    sh_age = _state_age_h(conn, "last_shadow_ts")
    if sh_age is not None and sh_age > 26.0:
        state_set(conn, "last_shadow_ts", "")
        _find("WARN", f"evaluasi shadow macet {sh_age:.0f}j",
              "penanda waktu direset supaya evaluasi berikutnya berjalan penuh", True)

    # 4. Kalibrasi lewat jadwal berlebih (audit seharusnya sudah menjalankannya;
    #    terlambat = kemungkinan kalibrasi gagal berulang)
    n_checks += 1
    cal_age = _state_age_h(conn, "last_cal_ts")
    if cal_age is not None and cal_age > float(CALIBRATE_INTERVAL_H) + 12.0:
        state_set(conn, "last_cal_ts", "")
        _find("WARN", f"kalibrasi terakhir {cal_age:.0f}j lalu (jadwal {CALIBRATE_INTERVAL_H:g}j) — kemungkinan gagal berulang",
              "penanda direset agar kalibrasi dicoba ulang di run berikutnya", True)

    # 5. Telegram buta (gagal kirim beruntun) — pemilik bisa kehilangan sinyal!
    n_checks += 1
    try:
        streak = int(state_get(conn, "tg_fail_streak") or 0)
        if streak >= 3:
            _find("CRIT", f"Telegram gagal kirim {streak}× beruntun — risiko prof TIDAK menerima sinyal",
                  "cek secret TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID di GitHub & kuota bot", False)
    except Exception as e:
        logging.debug("[bot] fallback non-fatal: %s", e)
        pass

    # 6. Posisi manual zombie (jurnal eksekusi manual tak pernah ditutup)
    n_checks += 1
    try:
        week_ago = (now_utc() - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
        zomb = conn.execute(
            "SELECT COUNT(*) FROM open_trades WHERE status='OPEN' AND opened_ts < ?", (week_ago,)
        ).fetchone()[0]
        if int(zomb or 0) > 0:
            _find("INFO", f"{zomb} posisi manual berstatus OPEN >7 hari (kemungkinan lupa dicatat tutup)",
                  "perbarui jurnal eksekusi manual agar statistik akun akurat", False)
    except Exception as e:
        logging.debug("[bot] fallback non-fatal: %s", e)
        pass

    if not findings:
        return [f"🩺 Dokter Internal: ✅ SEHAT ({n_checks} pemeriksaan, 0 temuan)"]
    return [f"🩺 <b>Dokter Internal</b>: {len(findings)} temuan dari {n_checks} pemeriksaan:"] + findings


def run_system_status(conn: sqlite3.Connection) -> List[str]:
    """v4.9.1: blok diagnosis lengkap — agar laporan bisa diteruskan ke pemilik/agent
    dan langsung ditindaklanjuti tanpa perlu masuk log CI."""
    lines = ["🩺 <b>Status Sistem</b>"]
    try:
        scale = float(state_get(conn, "risk_scale", "1.0") or 1.0)
        hib = "YA" if hibernation_active(conn) else "tidak"
        wk_lock = "YA" if weekly_drawdown_locked(conn) else "tidak"
        n_sig = conn.execute("SELECT COUNT(*) FROM signals WHERE notified=1").fetchone()[0]
        try:
            n_shadow = conn.execute("SELECT COUNT(*) FROM shadow_signals").fetchone()[0]
        except Exception:
            n_shadow = -1
        last_prod = state_get(conn, "last_live_run_ts") or "-"
        if last_prod != "-":
            gap_h = (now_utc() - _parse_ts(last_prod)).total_seconds() / 3600.0
            last_prod = f"{last_prod} (gap {gap_h:.1f}j)"
        lines.append(f"• Versi {BOT_VERSION} | saldo {float(ACCOUNT.get('balance', 0.0)):,.0f} | "
                     f"skala risiko {scale:.2f} | hibernasi {hib} | kunci mingguan {wk_lock}")
        lines.append(f"• Sinyal resmi terkirim (total): {n_sig} | baris shadow: {n_shadow} | "
                     f"produksi terakhir: {last_prod}")
        stale = state_get(conn, "news_cache")
        if stale:
            age_h = news_cache_age_h(stale)
            if age_h is not None:
                lines.append(f"• Cache kalender berita: ada (usia {age_h:.1f}j)")
            else:
                lines.append("• Cache kalender berita: ada (usia TIDAK TERBACA — format tak dikenal)")
        else:
            lines.append("• Cache kalender berita: BELUM terisi (fetch berita belum sukses)")
    except Exception as e:
        lines.append(f"• (gagal membaca status: {type(e).__name__})")
    return lines


def run_pl_report(conn: sqlite3.Connection) -> List[str]:
    """v4.9.1 (permintaan pemilik, slot 05:05 WIB): hitung UNTUNG/RUGI realisasi
    dari seluruh OP yang sudah jalan — dua jalur:
      1) Bot utama: tabel open_trades (closed -> r_result; USD = risk_usd x r_result)
      2) Analyst (OP Pribadi): analyst_journal.jsonl (status/outcome_r) bila file ada
    Jujur: 0 OP -> dilaporkan $0, bukan dikosongkan. Bukan klaim profit masa depan."""
    lines: List[str] = ["💰 <b>Untung/Rugi Realisasi (semua waktu)</b>"]
    try:
        n_open = conn.execute("SELECT COUNT(*) FROM open_trades WHERE status='OPEN'").fetchone()[0]
        row = conn.execute(
            "SELECT COUNT(*), "
            "SUM(CASE WHEN r_result > 0 THEN 1 ELSE 0 END), "
            "COALESCE(SUM(risk_usd * r_result), 0.0), COALESCE(SUM(r_result), 0.0) "
            "FROM open_trades WHERE status!='OPEN' AND r_result IS NOT NULL"
        ).fetchone()
        n_closed, n_win, usd, tot_r = int(row[0]), int(row[1] or 0), float(row[2]), float(row[3])
        if n_closed:
            wr = 100.0 * n_win / n_closed
            lines.append(f"• Bot utama: {n_closed} OP selesai | menang {n_win} (WR {wr:.0f}%) | "
                         f"ΣR {tot_r:+.2f} | PnL ${usd:+.2f}")
        else:
            lines.append("• Bot utama: 0 OP selesai — untung/rugi $0 (bot selektif = normal)")
        lines.append(f"• Posisi terbuka saat ini: {n_open}")
    except Exception as e:
        lines.append(f"• Bot utama: data tidak tersedia ({type(e).__name__})")
    # --- jurnal Analyst (OP Pribadi) ---
    try:
        jf = ANALYST_JOURNAL_PATH
        if jf.exists():
            n = tp = sl = to = 0
            sum_r = 0.0
            for ln in jf.read_text().splitlines():
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    e = json.loads(ln)
                except Exception:
                    continue
                st = str(e.get("status", ""))
                if st == "OPEN":
                    continue
                n += 1
                if st == "CLOSED_TP":
                    tp += 1
                elif st == "CLOSED_SL":
                    sl += 1
                elif st == "CLOSED_TIMEOUT":
                    to += 1
                sum_r += float(e.get("outcome_r", 0.0))
            if n:
                lines.append(f"• OP Pribadi (analyst): {n} selesai | TP {tp}/SL {sl}/TO {to} | ΣR {sum_r:+.2f}")
            else:
                lines.append("• OP Pribadi (analyst): belum ada panggilan selesai")
        else:
            lines.append("• OP Pribadi (analyst): jurnal belum tersedia di state")
    except Exception as e:
        lines.append(f"• OP Pribadi (analyst): data tidak tersedia ({type(e).__name__})")
    return lines


def run_audit(conn: sqlite3.Connection) -> None:
    logging.info("[audit] forensic audit start")
    # v4.9.5 (audit #4 #1): monitor HARUS di baris paling atas. Rem risiko
    # (check_circuit_breaker / update_weekly_lock / early_warning_update) membaca
    # tabel open_trades — jika posisi baru saja kena SL/TP2, tanpa monitor dulu
    # mereka membaca status BASI hingga run berikutnya.
    # v4.9.4 (audit #3 BUG#1 KRITIS): audit berbasis POSISI TERTUTUP sejak audit
    # terakhir, bukan ts sinyal — sinyal SWING yang masih OPEN saat audit tidak
    # pernah teraudit selamanya. Kini audit posisi closed_ts > since (r_result
    # dari monitor = paritas live spread/slip/fee, lebih otoritatif dari replay).
    try:
        monitor_open_trades(conn)
        # v4.9.24: posisi yang tertutup saat audit ini juga ternotifikasi instan.
        try:
            notify_closed_trade_results(conn)
        except Exception as e:
            logging.warning(f"[outcome-notif] gagal (audit): {e}")
    except Exception as e:
        logging.warning(f"[audit] monitor_open_trades gagal: {e}")
    check_circuit_breaker(conn)
    update_weekly_lock(conn)
    hibernating = hibernation_active(conn)

    run_daily_calibration_if_due(conn)
    early_warning_update(conn)
    last = state_get(conn, "last_audit_ts")
    since_iso = last or (now_utc() - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = conn.execute(
        "SELECT instrument, mode, direction, r_result, closed_ts FROM open_trades "
        "WHERE status != 'OPEN' AND r_result IS NOT NULL AND closed_ts > ? "
        "ORDER BY closed_ts ASC", (since_iso,)
    ).fetchall()
    by_key: Dict[Tuple[str, str], List[Tuple[str, str, float]]] = {}
    open_now = conn.execute("SELECT COUNT(*) FROM open_trades WHERE status='OPEN'").fetchone()[0]
    for inst, mode, direction, r_res, _cts in rows:
        by_key.setdefault((str(inst), str(mode)), []).append(
            (str(direction), float(r_res), str(_cts))
        )

    total_n, total_r = 0, 0.0
    wins = 0
    streak, max_streak = 0, 0
    decay_flags: List[str] = []
    lines = [f"🔎 <b>Bot {BOT_VERSION} Audit Forensik</b> | {now_utc_iso()}"]
    try:
        ng = news_gate_status("XAUUSD")
        _mode_txt = {
            "live": "feed langsung",
            "cache": (f"cache {ng['age_h']:.1f}j" if ng["age_h"] is not None else "cache"),
            "none": "TANPA kalender (gate nonaktif)",
        }.get(ng["mode"], ng["mode"])
        _flag = ""
        if ng["fail_closed"]:
            _flag = " ⛔ USANG → fail-closed (sinyal ditahan)"
        elif ng["stale"]:
            _flag = " ⚠️ USANG → fail-open (sinyal tetap jalan)"
        elif ng["mode"] == "none":
            _flag = " ⚠️ gate nonaktif"
        lines.append(f"📰 News gate USD: {_mode_txt}{_flag} | blackout={'AKTIF' if ng['blackout'] else 'tidak'}")
    except Exception as e:
        logging.debug("[bot] fallback non-fatal: %s", e)
        pass
    # v4.9.23 (RN-042): termometer sinyal — seberapa dekat kandidat terbaik
    # hari ini ke ambang kalibrasi. Laporan jujur jarak, BUKAN alarm.
    try:
        raw_t = state_get(conn, "signal_thermo")
        _th = json.loads(raw_t) if raw_t else None
        _today = now_utc().strftime("%Y-%m-%d")
        if isinstance(_th, dict) and _th.get("date") == _today and _th.get("scores"):
            _parts = []
            for _k, _v in sorted(_th["scores"].items()):
                _gap = int(_v.get("threshold", 0)) - int(_v.get("score", 0))
                _parts.append(f"{_k} {_v.get('score')}/{_v.get('threshold')} (−{_gap})")
            lines.append("🌡️ Termometer sinyal: " + " | ".join(_parts))
        else:
            lines.append("🌡️ Termometer sinyal: belum ada kandidat terevaluasi hari ini")
    except Exception as e:
        logging.debug("[bot] fallback non-fatal: %s", e)
        pass
    if hibernating:
        lines.append("⚠️ Status: SAFE MODE (hibernasi aktif)")

    cal = load_calibrated_params()
    for (inst, mode), sigs in sorted(by_key.items()):
        base = cal.get(f"{inst}:{mode}") or {}
        baseline_pf = float(base.get("oos_pf") or 0.0)
        n = w = 0
        s_r = 0.0
        gross_win = gross_loss = 0.0
        for direction, r, _cts in sigs:
            n += 1
            s_r += r
            total_n += 1
            total_r += r
            if r > 0:
                w += 1
                wins += 1
                gross_win += r
                streak = 0
            else:
                gross_loss += -r
                streak += 1
                max_streak = max(max_streak, streak)
        if n == 0:
            lines.append(f"• {inst} {mode}: 0 posisi terevaluasi (masih berjalan/kosong)")
            continue
        pf = (gross_win / gross_loss) if gross_loss > 1e-9 else (999.0 if gross_win > 0 else 0.0)
        verdict = "OK"
        if baseline_pf > 0 and pf < 0.8 * baseline_pf:
            verdict = "PERLU KALIBRASI ULANG"
        if max_streak >= HIBERNATE_SL_STREAK:
            verdict = "PERLU KALIBRASI ULANG"
        if verdict != "OK":
            decay_flags.append(f"{inst} {mode}")
        pf_disp = "tanpa-loss(n-min)" if (gross_loss <= 1e-9 and gross_win > 0) else f"{pf:.2f}"
        lines.append(f"• {inst} {mode}: n={n} WR={100.0*w/n:.0f}% PF={pf_disp} (baseline OOS PF={baseline_pf:.2f}) sumR={s_r:+.2f} → {verdict}")
        logging.info(f"[audit] {inst} {mode} n={n} wr={100.0*w/max(n,1):.1f} pf={pf:.2f} verdict={verdict}")

    if total_n > 0:
        lines.append(f"Total: {total_n} posisi tertutup | winrate={100.0*wins/total_n:.0f}% | total R={total_r:+.2f}R | SL beruntun maks={max_streak}")
    else:
        lines.append(f"Total: 0 posisi tertutup sejak audit terakhir (bot selektif = normal){' | posisi masih terbuka: ' + str(open_now) if open_now else ''}")
    if decay_flags:
        lines.append("⚠️ <b>PERLU KALIBRASI ULANG</b>: " + ", ".join(decay_flags))

    try:
        rej = json.loads(state_get(conn, "reject_counts") or "{}")
    except Exception:
        rej = {}
    if rej:
        top = ", ".join(f"{k}={v}" for k, v in sorted(rej.items(), key=lambda kv: -kv[1])[:8])
        lines.append(f"Alasan penolakan (akumulasi): {top}")
        # v4.9.12 (audit #7 #8): breakdown per instrument:mode:category —
        # menunjukkan sumber penolakan terbesar, bukan hanya total global.
        try:
            rejd = json.loads(state_get(conn, "reject_counts_detail") or "{}")
        except Exception:
            rejd = {}
        if rejd:
            _topd = sorted(rejd.items(), key=lambda kv: -kv[1])[:6]
            lines.append("Breakdown penolakan: " + ", ".join(f"{k}={v}" for k, v in _topd))

    wk = now_utc().isocalendar()
    week_key = f"{wk[0]}-W{wk[1]:02d}"
    if now_utc().weekday() == 0 and state_get(conn, "last_weekly_report") != week_key:
        open_cnt = conn.execute("SELECT COUNT(*) FROM open_trades WHERE status='OPEN'").fetchone()[0]
        lines.insert(1, f"📅 <b>Laporan Mingguan {week_key}</b> | posisi terbuka: {open_cnt}")
        state_set(conn, "last_weekly_report", week_key)

    if hibernating:
        lines.append("🛑 Bot dalam SAFE MODE — tidak mengirim sinyal baru sampai hibernasi berakhir.")
    try:
        _shadow_reset_note = _ensure_shadow_engine_continuity(conn)
        if _shadow_reset_note:
            lines.append(_shadow_reset_note)
    except Exception as e:
        logging.warning(f"[shadow] continuity check gagal: {e}")
    try:
        # v4.9.4: fetched_cache replay dihapus (BUG#1) -> shadow tarik histori penuh sendiri
        lines.extend(run_shadow_evaluation(conn))
    except Exception as e:
        logging.error(f"[shadow] failed: {e}")

    scale = float(state_get(conn, "risk_scale", "1.0") or 1.0)
    if scale < 1.0:
        lines.append("⚠️ Risiko per trade diturunkan 50% (mode WASPADA aktif).")
    try:
        lines.extend(run_internal_doctor(conn))
    except Exception as e:
        logging.warning(f"[doctor] gagal: {e}")
    try:
        lines.extend(run_system_status(conn))   # v4.9.1: status sistem utk diagnosis penuh
    except Exception as e:
        logging.warning(f"[sys-status] gagal: {e}")
    try:
        lines.extend(run_pl_report(conn))   # v4.9.1: untung/rugi realisasi (permintaan pemilik)
    except Exception as e:
        logging.warning(f"[pl-report] gagal: {e}")
    send_telegram("\n".join(lines))
    state_set(conn, "last_audit_ts", now_utc_iso())
    logging.info("[audit] done")




def run_xau_brief() -> None:
    """Mengirim ringkasan 5 lapis XAUUSD (SCALPING, INTRADAY, SWING) ke Telegram."""
    micro = fetch_live_microstructure("XAUUSD", use_cache=False)
    sp = float(micro.get("spread_pts") or GLOBAL["spread_pts"]["XAUUSD"])
    news_act = news_blackout("XAUUSD")
    dxy = _dxy_intraday_impulse()
    dxy_txt = f" | DXY_1h: <code>{dxy['trend']}</code> (z={dxy['z']:+.1f})" if isinstance(dxy, dict) else ""
    lines = [f"📊 <b>Briefing 5 Lapis XAUUSD ({BOT_VERSION})</b> | Spread: <code>{sp:.2f}</code> | NewsBlock: <code>{'YA' if news_act else 'TIDAK'}</code>{dxy_txt}"]
    df_htf_sw, df_ent_sw, _ = fetch_pair_locked("XAUUSD", "SWING", min_bars_override=60)
    df_htf_sc, df_ent_sc, _ = fetch_pair_locked("XAUUSD", "SCALPING", min_bars_override=60)
    # v4.9.12 (audit #7 #6): briefing INTRADAY sinkron dgn mesin live (4h -> 30m);
    # dulu memakai entry M15 dari pasangan SCALPING (tidak mewakili mode live).
    df_htf_id, df_ent_id, _ = fetch_pair_locked("XAUUSD", "INTRADAY", min_bars_override=60)
    # v4.9.0 (adaptasi keyless): D1 asli via yfinance keyless dulu; TwelveData
    # hanya bila API key tersedia; fallback terakhir H4 (ditandai jujur oleh
    # struktur angkanya sendiri) — jangan diam-diam menyamarkan H4 sbg D1.
    df_d1_xau = fetch_yf("GC=F", "1d", "6mo", 100)
    if df_d1_xau is None or df_d1_xau.empty:
        df_d1_xau = fetch_twelvedata("XAU/USD", "1d", 140, 40)
    if df_d1_xau is None or df_d1_xau.empty:
        df_d1_xau = df_htf_sw
    # v4.9.3 (audit A6): GC=F = futures dgn basis $10-40+ vs Spot — TIDAK boleh
    # dibandingkan mentah dgn zona fib/SL/TP berbasis data spot. Kalibrasi offset
    # thd harga spot live (cap longgar 2% khusus D1; di luar cap dibiarkan + dilog jujur).
    try:
        _spot_d1 = _fetch_spot_xau()
        if _spot_d1 and _spot_d1.get("mid") and df_d1_xau is not None and len(df_d1_xau):
            _off = round(float(_spot_d1["mid"]) - float(df_d1_xau["Close"].iloc[-1]), 2)
            _cap = 0.02 * float(_spot_d1["mid"])
            if _off != 0.0 and abs(_off) <= _cap:
                for _c in ("Open", "High", "Low", "Close"):
                    df_d1_xau[_c] = (df_d1_xau[_c] + _off).round(2)
                logging.info(f"[brief-d1cal] GC=F basis offset={_off:+.2f} vs spot ({_spot_d1['source']})")
            elif abs(_off) > _cap:
                logging.warning(f"[brief-d1cal] offset GC=F {_off:+.2f} > cap ±{_cap:.2f} — D1 TIDAK terkalibrasi (label jujur)")
    except Exception as _e:
        logging.warning(f"[brief-d1cal] kalibrasi D1 gagal: {_e}")
    pairs = [
        ("SCALPING", df_htf_sc, df_ent_sc),
        ("INTRADAY", df_htf_id, df_ent_id),
        ("SWING", df_d1_xau, df_ent_sw),
    ]
    for st_name, h_df, e_df in pairs:
        r = analyze_xau_5layer_df(h_df, e_df, st_name, spread_pts=sp, news_active=news_act)
        if "bias" not in r:
            lines.append(f"• <b>{st_name}</b>: <code>{r['verdict']}</code> ({r.get('reason','')})")
            continue
        lines.append(
            f"\n<b>{st_name}</b> ({r['style_tf']['htf']} → {r['style_tf']['ltf']}) → <b>{r['verdict']}</b>\n"
            f"1. Fase: <code>{r['bias']}</code> | <code>{r['wave_phase']}</code> | Struktur <code>{r['struktur']}</code> (ADX {r['adx']})\n"
            f"2. Zona Fib 50–61.8%: <code>{r['fib_zone']}</code> | OB: <code>{r['ob']}</code>\n"
            f"3. Likuiditas: BSL <code>{r['liq_bsl']:.2f}</code> / SSL <code>{r['liq_ssl']:.2f}</code> ({r.get('liq_tag','Normal')}) | Sesi: <code>{r['sesi']}</code>\n"
            f"4. Pemicu: <code>{r['pemicu']}</code> | RSI <code>{r['rsi_ltf']}</code> | Ruang <code>{r['ruang_atr']}xATR</code>\n"
            f"5. Invalidasi/SL: <code>{r['sl_ref']:.2f}</code> | Target/TP: <code>{r['tp_ref']:.2f}</code>"
        )
    msg = "\n".join(lines)
    logging.info(msg)
    # v4.9.18: briefing juga ditulis ke file agar langkah penjelasan AI
    # (gemini_brief.py, dipanggil workflow audit setelah step ini) bisa
    # menerjemahkannya ke bahasa sederhana utk pemilik. Tidak fatal.
    try:
        _plain = re.sub(r"<[^>]+>", "", msg)
        with open("xau_brief_last.txt", "w", encoding="utf-8") as _f:
            _f.write(_plain)
    except OSError as _e:
        logging.warning(f"[brief] gagal menulis xau_brief_last.txt: {_e}")
    if not send_telegram(msg):
        raise RuntimeError("Gagal mengirim briefing 5 lapis XAUUSD ke Telegram.")


def run_check(conn: sqlite3.Connection) -> None:
    open_cnt = conn.execute("SELECT COUNT(*) FROM open_trades WHERE status='OPEN'").fetchone()[0]
    bal_now = effective_balance(conn)
    lines = [
        f"🩺 <b>Bot {BOT_VERSION} Check</b> | Open Trades: <code>{open_cnt}</code> | "
        f"Style: <code>{EXIT_STYLE}</code> | Bal: <code>${bal_now:,.2f}</code>"
    ]
    for inst in _active_instruments():
        micro = fetch_live_microstructure(inst, use_cache=False)
        px = f"{micro['price']:.2f}" if micro["price"] else "feed-fallback"
        venue_info = f" vs {micro['cross_venue']}" if micro["cross_ok"] else ""
        line = f"• {inst}: px={px} spread={micro['spread_pts']:.2f} div={micro['div_bps']:.1f}bps ({micro['source']}{venue_info})"
        logging.info(f"[check] {line}")
        lines.append(line)

    if "XAUUSD" in INSTRUMENTS:
        try:
            raw = fetch_paxg("PAXGUSDT", 3, max_batches=1)
            raw_close = float(raw["Close"].iloc[-1]) if raw is not None and len(raw) else None
        except Exception:
            raw_close = None
        spot = _fetch_spot_xau()
        if raw_close and spot and spot.get("mid"):
            off = float(spot["mid"]) - raw_close
            cal_line = (
                f"Kalibrasi XAU: raw_paxg={raw_close:.2f} | spot_mid={float(spot['mid']):.2f} "
                f"| offset={off:+.2f} (cap ±0.5%)"
            )
        else:
            cal_line = "Kalibrasi XAU: n/a (feed spot/raw gagal)"
        logging.info(f"[check] {cal_line}")
        lines.append(cal_line)

    ry = _fred_last("DFII10", obs_lookback=6)
    dx = _fred_last("DTWEXBGS", obs_lookback=6)
    ry_s = f"real10y={ry[0]:.2f}% (6-obs {ry[1]:+.2f})" if ry else "real10y=n/a"
    dx_s = f"DXY_broad={dx[0]:.1f} (6-obs {dx[1]:+.2f})" if dx else "DXY_broad=n/a"
    macro_line = f"Makro (info, FRED keyless): {ry_s} | {dx_s}"
    logging.info(f"[check] {macro_line}")
    lines.append(macro_line)
    ok = send_telegram("\n".join(lines))
    if not ok:
        raise RuntimeError("Gagal mengirim pesan check ke Telegram (lihat log [telegram] di atas).")


# ==============================================================================
# OFFLINE DETERMINISTIC SELF-TEST
# ==============================================================================
def run_self_test() -> None:
    """Pengujian deterministik lokal tanpa jaringan."""
    assert validate_price_order({
        "direction": "BUY", "entry": 2650.0, "sl": 2635.0,
        "tp1": 2665.0, "tp2": 2680.0, "tp3": 2700.0,
    })
    assert not validate_price_order({
        "direction": "BUY", "entry": 2650.0, "sl": 2655.0,
        "tp1": 2665.0, "tp2": 2680.0, "tp3": 2700.0,
    })
    lot, risk_u, _, rej = calc_lot(10000.0, 0.75, 15.0, INSTRUMENTS["XAUUSD"]["contract"])
    assert lot == 0.05 and risk_u == 75.0 and not rej, f"unexpected lot={lot}, risk={risk_u}"

    r_man = compute_weighted_exit_r("BUY", 2650.0, 2635.0, 2665.0, 2680.0, 2680.0, True, True, 1.0, 0.0, manual_exit=True)
    assert math.isclose(r_man, 2.0, rel_tol=1e-6)

    r_stg = compute_weighted_exit_r("BUY", 2650.0, 2635.0, 2665.0, 2680.0, 2680.0, True, True, 1.0, 0.0, manual_exit=False)
    assert math.isclose(r_stg, 0.5 * 1.0 + 0.25 * 2.0 + 0.25 * 2.0, rel_tol=1e-6)

    assert make_signal_id("XAUUSD", "SWING", "2026-12-12T00:00:00Z", "BUY") == make_signal_id(
        "XAUUSD", "SWING", "2026-12-12T00:00:00Z", "BUY"
    )
    logging.info("[self-test] ALL ASSERTIONS PASSED")


# ==============================================================================
# ENTRYPOINT
# ==============================================================================
def main() -> None:
    parser = argparse.ArgumentParser(description=f"Auto Trading Signal Bot ({BOT_VERSION})")
    parser.add_argument(
        "--mode",
        choices=["live", "backtest", "both", "check", "audit", "committee", "xau-brief", "doctor", "self-test"],
        default="live",
    )
    args = parser.parse_args()
    require_core_dependencies()
    setup_logging()

    if args.mode == "self-test":
        run_self_test()
        return

    try:
        _specs = ", ".join(
            f"{k}:pip={v['contract']['pip_value_per_lot']:g},minlot={v['contract']['min_lot']:g}"
            for k, v in INSTRUMENTS.items()
        )
        _risk_note = (
            f"risiko/trade: scalp {ACCOUNT['risk_pct_scalp']:g}% (~${ACCOUNT['balance'] * ACCOUNT['risk_pct_scalp'] / 100:.2f}), "
            f"swing {ACCOUNT['risk_pct_swing']:g}% (~${ACCOUNT['balance'] * ACCOUNT['risk_pct_swing'] / 100:.2f}), "
            f"intraday {ACCOUNT['risk_pct_intraday']:g}% (~${ACCOUNT['balance'] * ACCOUNT['risk_pct_intraday'] / 100:.2f})"
        )
        logging.info(f"[startup] saldo dasar: {ACCOUNT['balance']:.2f} USD | {_risk_note} | SL lebih lebar dari anggaran min-lot akan ditolak jujur (overshoot)")
        logging.info(f"[startup] spesifikasi kontrak (cocokkan dgn broker MT5 Anda!): {_specs}")
    except Exception as e:
        logging.debug("[bot] fallback non-fatal: %s", e)
        pass

    logging.info(f"[run] {BOT_VERSION} mode={args.mode} exit_style={EXIT_STYLE} start={now_utc_iso()}")
    conn = sqlite3.connect(DB_PATH, timeout=30.0)
    db_init(conn)
    _state_conn_ref["conn"] = conn
    try:
        if args.mode == "check":
            run_check(conn)
        if args.mode == "xau-brief":
            run_xau_brief()
        if args.mode in ("live", "both"):
            run_live(conn)
            export_machine_signals(conn)
        if args.mode == "doctor":
            doc_lines = run_internal_doctor(conn)
            for _ln in doc_lines:
                logging.info(_ln)
            send_telegram("\n".join(doc_lines))
        if args.mode == "audit":
            run_audit(conn)
        if args.mode == "committee":
            run_committee_calibration("SWING")
        if args.mode in ("backtest", "both"):
            run_calibration("SWING", plot_chart=True)
            if ENABLE_SCALPING:
                run_calibration("SCALPING", plot_chart=False)
            if ENABLE_INTRADAY:
                run_calibration("INTRADAY", plot_chart=False)
    except Exception as e:
        logging.error(f"[fatal] {e}\n{traceback.format_exc()}")
        # v4.9.8: anti-spam — error identik dalam 60 menit tak dikirim ulang
        if _should_notify_error(str(e)[:300]):
            send_telegram(f"⚠️ <b>Bot {BOT_VERSION} Error</b>\n<code>{_esc(str(e)[:300])}</code>")
        sys.exit(1)
    finally:
        try:
            if _REJECTS:
                try:
                    raw = conn.execute("SELECT value FROM state WHERE key='reject_counts'").fetchone()
                    cur = json.loads(raw[0]) if raw else {}
                except Exception:
                    cur = {}
                for k, v in _REJECTS.items():
                    cur[k] = int(cur.get(k, 0)) + int(v)
                state_set(conn, "reject_counts", json.dumps(cur))
                # v4.9.12 (audit #7 #8): breakdown per instrument:mode:category
                try:
                    raw_d = conn.execute("SELECT value FROM state WHERE key='reject_counts_detail'").fetchone()
                    cur_d = json.loads(raw_d[0]) if raw_d else {}
                except Exception:
                    cur_d = {}
                for k, v in _REJECTS_DETAIL.items():
                    cur_d[k] = int(cur_d.get(k, 0)) + int(v)
                state_set(conn, "reject_counts_detail", json.dumps(cur_d))
        except Exception as e:
            logging.debug("[bot] fallback non-fatal: %s", e)
            pass
        # v4.9.23 (RN-042): flush termometer sinyal harian ke state (digabung
        # harian agar max lintas run tetap tersimpan di DB durable).
        try:
            if _THERMO.get("scores"):
                raw_t = state_get(conn, "signal_thermo")
                prev_t = json.loads(raw_t) if raw_t else None
                state_set(conn, "signal_thermo", json.dumps(thermo_merge_daily(prev_t, _THERMO)))
        except Exception as _te:
            logging.warning(f"[thermo] gagal simpan termometer: {_te}")
        # v4.9.20 (RN-039): streak kegagalan gerbang data (mode enabled) + alarm
        # Telegram anti-kemarau — kegagalan senyap 272x (RN-038) tak boleh terulang.
        try:
            _ds_prev = int(state_get(conn, "data_fail_streak") or 0)
            _ds_new = 0 if _RUN_DATA_OK > 0 else _ds_prev + _RUN_DATA_FAILS
            if _ds_new != _ds_prev:
                state_set(conn, "data_fail_streak", str(_ds_new))
            if data_fail_alert(_ds_new):
                _top = ", ".join(
                    f"{k}={v}" for k, v in sorted(_REJECTS_DETAIL.items(), key=lambda kv: -kv[1])
                    if k.endswith(":data")
                ) or "tidak ada detail per-mode run ini"
                send_telegram(
                    f"🚨 <b>Bot {BOT_VERSION} — GERBANG DATA MACET</b>\n"
                    f"<code>{_ds_new} evaluasi beruntun (mode enabled) gagal data.\n"
                    f"Run ini: {_top}\n"
                    f"Aksi: cek log Actions → [eval] ... no fresh/sufficient data</code>"
                )
                logging.warning(f"[data-watch] streak={_ds_new} -> alarm Telegram terkirim")
        except Exception as _e:
            logging.warning(f"[data-watch] gagal: {_e}")
        conn.close()
        logging.info(f"[run] {BOT_VERSION} end={now_utc_iso()}")


if __name__ == "__main__":
    main()
