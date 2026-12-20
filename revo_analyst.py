#!/usr/bin/env python3
"""revo_analyst.py — OP PRIBADI: analisa independen Revo (bukan jalur kalibrasi bot).

METODOLOGI (dirancang mandiri, lensa BERBEDA dari bot utama):
  1. Bias HTF      : D1/4h EMA50 vs EMA200 + slope  -> arah besar
  2. Momentum 1h   : RSI14 + MACD histogram (kausal, bar tertutup saja)
  3. Likuiditas    : swing high/low (fractal k=2), equal highs/lows (klaster),
                     deteksi SWEEP (wick menembus level lalu close kembali)
  4. Zona          : retracement Fibonacci 38.2-61.8% dari leg terakhir
  5. Sesi + biaya  : Asia/London/NY/overlap; TP wajib >= 3x spread; R:R >= 1.5

DISIPLIN JUJUR:
  - HANYA bar tertutup (candle terakhir yang masih jalan DIBUANG — no lookahead).
  - Skor >= 65  -> notif "OP PRIBADI: BUY/SELL sekarang" lengkap dgn SL/TP/invalidasi.
    45-64  -> notif "TUNGGU" (rasional singkat), hanya 1x per 4 jam per arah.
    < 45   -> TIDAK KIRIM apa pun (anti-spam); briefing singkat di buka sesi London/NY.
  - Setiap pesan WAJIB membawa label "analisa independen, BUKAN sinyal kalibrasi bot".
  - Semua sumber data keyless + failover (multi_feed_loader). Gagal fetch -> KELUAR
    dgn error asli, TIDAK ADA pesan palsu.
"""
from __future__ import annotations

import html
import json
import logging
import math
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from multi_feed_loader import fetch_ohlcv_with_failover, fetch_spot_xau_swissquote  # noqa: E402

from notify import send_telegram  # RN-074: modul notifikasi bersama

ANALYST_VERSION = "ra1.2.3"
STATE_FILE = Path(__file__).resolve().parent / "analyst_state.json"
JOURNAL_FILE = Path(__file__).resolve().parent / "analyst_journal.jsonl"
JOURNAL_TIMEOUT_H = 48.0   # panggilan OP tanpa hasil 48 jam -> CLOSED_TIMEOUT (jujur)
SCORE_OP = 65.0
SCORE_WAIT = 45.0
MIN_RR = 1.5
MIN_TP_SPREAD_X = 3.0
SPREAD_DEFAULT = 0.35          # XAUUSD spot, konservatif
DEDUP_HOURS = 4.0
GATE_DRIFT_ATR = 0.35         # ra1.2.0: setup basi bila harga live geser >0.35xATR dari bar tertutup
LATEST_SIGNALS_PATH = Path(__file__).resolve().parent / "latest_signals.json"

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("revo-analyst")


# ---------------------------------------------------------------------------
# Indikator kausal (numpy murni — tanpa look-ahead)
# ---------------------------------------------------------------------------
def ema(x: np.ndarray, span: int) -> np.ndarray:
    a = 2.0 / (span + 1.0)
    out = np.empty_like(x, dtype=float)
    out[0] = x[0]
    for i in range(1, len(x)):
        out[i] = a * x[i] + (1 - a) * out[i - 1]
    return out


def rsi(close: np.ndarray, period: int = 14) -> np.ndarray:
    d = np.diff(close, prepend=close[0])
    up = np.clip(d, 0, None)
    dn = np.clip(-d, 0, None)
    ru = pd.Series(up).ewm(alpha=1 / period, adjust=False).mean().to_numpy()
    rd = pd.Series(dn).ewm(alpha=1 / period, adjust=False).mean().to_numpy()
    out = np.full_like(close, 50.0, dtype=float)
    up_only = (rd <= 1e-12) & (ru > 1e-12)      # tren naik murni -> RSI 100
    dn_only = (ru <= 1e-12) & (rd > 1e-12)      # tren turun murni -> RSI 0
    mixed = (rd > 1e-12) & (ru > 1e-12)
    out[up_only] = 100.0
    out[dn_only] = 0.0
    out[mixed] = 100.0 - 100.0 / (1.0 + ru[mixed] / rd[mixed])
    return out


def macd_hist(close: np.ndarray) -> np.ndarray:
    e12, e26, e9 = ema(close, 12), ema(close, 26), ema(close, 9)
    line = e12 - e26
    return line - ema(line, 9)


def atr(df: pd.DataFrame, period: int = 14) -> float:
    h, l, c = df["high"].to_numpy(), df["low"].to_numpy(), df["close"].to_numpy()
    tr = np.maximum(h[1:] - l[1:], np.maximum(abs(h[1:] - c[:-1]), abs(l[1:] - c[:-1])))
    if len(tr) < period:
        return float("nan")
    return float(np.mean(tr[-period:]))


# ---------------------------------------------------------------------------
# Struktur pasar: swing points, equal levels, sweep
# ---------------------------------------------------------------------------
def swing_points(df: pd.DataFrame, k: int = 2) -> List[Tuple[int, float, str]]:
    """Fractal swing: high dikelilingi k bar di kiri-kanan (konfirmasi tertunda k bar)."""
    h, l = df["high"].to_numpy(), df["low"].to_numpy()
    out: List[Tuple[int, float, str]] = []
    for i in range(k, len(df) - k):
        if h[i] == max(h[i - k:i + k + 1]):
            out.append((i, float(h[i]), "H"))
        if l[i] == min(l[i - k:i + k + 1]):
            out.append((i, float(l[i]), "L"))
    return out


def equal_levels(levels: List[float], tol_frac: float = 0.0015, min_count: int = 2) -> List[Tuple[float, int]]:
    """Klaster equal highs/lows (likuiditas mengendap) dalam toleransi relatif."""
    out: List[Tuple[float, int]] = []
    used = [False] * len(levels)
    for i, p in enumerate(levels):
        if used[i]:
            continue
        grp = [p]
        used[i] = True
        for j in range(i + 1, len(levels)):
            if not used[j] and abs(levels[j] - p) <= p * tol_frac:
                grp.append(levels[j])
                used[j] = True
        if len(grp) >= min_count:
            out.append((float(np.mean(grp)), len(grp)))
    return out


def detect_sweep(df: pd.DataFrame, levels: List[Tuple[float, int]], kind: str) -> Optional[float]:
    """Sweep = bar terakhir (tertutup) menembus level lalu CLOSE kembali ke dalam.
    kind='H' -> sapuan equal highs (bearish signal), kind='L' -> equal lows (bullish)."""
    if not levels:
        return None
    last = df.iloc[-1]
    hi, lo, cl = float(last["high"]), float(last["low"]), float(last["close"])
    best: Optional[float] = None
    for px, _cnt in levels:
        if kind == "H" and hi > px and cl < px:
            best = px if best is None else max(best, px)
        if kind == "L" and lo < px and cl > px:
            best = px if best is None else min(best, px)
    return best


def fib_zone(leg_hi: float, leg_lo: float, direction: str) -> Tuple[float, float]:
    """Zona retracement 38.2%-61.8% dari leg terakhir (arah pullback)."""
    rng = leg_hi - leg_lo
    if direction == "SELL":       # leg naik -> pullback turun ke 38.2-61.8% dari bawah
        return leg_hi - 0.618 * rng, leg_hi - 0.382 * rng
    return leg_lo + 0.382 * rng, leg_lo + 0.618 * rng   # leg turun -> pullback naik


def in_zone(px: float, zone: Tuple[float, float]) -> bool:
    return min(zone) <= px <= max(zone)


# ---------------------------------------------------------------------------
# Sesi & util
# ---------------------------------------------------------------------------
def session_name(ts: datetime) -> str:
    h = ts.hour
    if 7 <= h < 12:
        return "London"
    if 12 <= h < 16:
        return "London/NY overlap"
    if 16 <= h < 21:
        return "New York"
    return "Asia/Off-Peak"


def liquid_session(ts: datetime) -> bool:
    return 7 <= ts.hour < 21


def rr_of(entry: float, sl: float, tp: float) -> float:
    risk = abs(entry - sl)
    return abs(tp - entry) / risk if risk > 1e-9 else 0.0


# ---------------------------------------------------------------------------
# Analisa utama (pure — bisa diunit-test tanpa jaringan)
# ---------------------------------------------------------------------------
def analyze(d1: pd.DataFrame, h4: pd.DataFrame, h1: pd.DataFrame,
            now: datetime, spread: float = SPREAD_DEFAULT) -> Dict[str, Any]:
    """Kembalikan dict keputusan: action OP/WAIT/NONE + detail + skor + alasan."""
    reasons: List[str] = []
    score = 0.0

    # -- 1. bias HTF (D1 lalu 4h sebagai konfirmasi) --
    c1 = d1["close"].to_numpy(float)
    e50, e200 = ema(c1, 50), ema(c1, 200)
    slope = e50[-1] - e50[-6]
    if e50[-1] > e200[-1] and slope > 0:
        bias = "BULLISH"
    elif e50[-1] < e200[-1] and slope < 0:
        bias = "BEARISH"
    else:
        bias = "NETRAL"
    reasons.append(f"Bias D1 {bias} (EMA50 {'>' if e50[-1] > e200[-1] else '<'}EMA200, slope {'+' if slope > 0 else '-'})")
    if bias != "NETRAL":
        score += 30

    # -- 1b. konfirmasi struktur H4 (ra1.2.0: H4 kini punya peran nyata, bukan data menganggur) --
    c4 = h4["close"].to_numpy(float)
    h4e50 = ema(c4, 50)[-1]
    h4_px = float(c4[-1])
    if bias == "BULLISH" and h4_px >= h4e50:
        score += 5
        reasons.append("H4 konfirmasi (close ≥ EMA50 H4) +5")
    elif bias == "BEARISH" and h4_px <= h4e50:
        score += 5
        reasons.append("H4 konfirmasi (close ≤ EMA50 H4) +5")
    elif bias == "BULLISH" and h4_px < h4e50:
        score -= 10
        reasons.append("H4 melawan bias D1 (close < EMA50 H4) −10")
    elif bias == "BEARISH" and h4_px > h4e50:
        score -= 10
        reasons.append("H4 melawan bias D1 (close > EMA50 H4) −10")

    # -- 2. momentum 1h --
    c = h1["close"].to_numpy(float)
    r = rsi(c)[-1]
    mh = macd_hist(c)[-1]
    mom_dir = "BULL" if (r > 52 and mh > 0) else ("BEAR" if (r < 48 and mh < 0) else "FLAT")
    reasons.append(f"Momentum 1h {mom_dir} (RSI {r:.1f}, MACD-hist {'+' if mh > 0 else '-'})")
    if mom_dir != "FLAT" and ((bias == "BULLISH" and mom_dir == "BULL") or (bias == "BEARISH" and mom_dir == "BEAR")):
        score += 25
        reasons.append("Momentum searah bias HTF (+25)")

    # -- 3. likuiditas & sweep (1h) --
    sp = swing_points(h1, k=2)
    eqh = equal_levels([p for _, p, t in sp if t == "H"][-6:])
    eql = equal_levels([p for _, p, t in sp if t == "L"][-6:])
    sw_h = detect_sweep(h1, eqh, "H")
    sw_l = detect_sweep(h1, eql, "L")
    liq_txt = []
    if eqh:
        liq_txt.append(f"BSL {max(eqh)[0]:.2f}")
    if eql:
        liq_txt.append(f"SSL {min(eql)[0]:.2f}")
    reasons.append("Likuiditas: " + (", ".join(liq_txt) if liq_txt else "tidak ada equal-level jelas"))

    # -- 4. zona fib dari leg terakhir 1h --
    leg_hi, leg_lo = float(h1["high"].tail(48).max()), float(h1["low"].tail(48).min())
    last_px = float(h1["close"].iloc[-1])

    direction = None
    trigger = ""
    if bias == "BEARISH" and mom_dir in ("BEAR", "FLAT"):
        if sw_h is not None:
            direction, trigger, score = "SELL", f"SWEEP equal-highs @ {sw_h:.2f} lalu close kembali", score + 25
            reasons.append("Trigger: likuiditas buy-side disapu (+25)")
        elif in_zone(last_px, fib_zone(leg_hi, leg_lo, "SELL")):
            direction, trigger, score = "SELL", f"Harga di zona retracement 38.2-61.8% ({fib_zone(leg_hi, leg_lo, 'SELL')[0]:.2f}-{fib_zone(leg_hi, leg_lo, 'SELL')[1]:.2f})", score + 15
            reasons.append("Trigger: harga di zona pullback (+15)")
    elif bias == "BULLISH" and mom_dir in ("BULL", "FLAT"):
        if sw_l is not None:
            direction, trigger, score = "BUY", f"SWEEP equal-lows @ {sw_l:.2f} lalu close kembali", score + 25
            reasons.append("Trigger: likuiditas sell-side disapu (+25)")
        elif in_zone(last_px, fib_zone(leg_hi, leg_lo, "BUY")):
            direction, trigger, score = "BUY", f"Harga di zona retracement 38.2-61.8%", score + 15
            reasons.append("Trigger: harga di zona pullback (+15)")

    # -- 5. target = likuiditas berlawanan; R:R & biaya --
    entry = last_px
    a = atr(h1, 14)
    sl = tp = None
    rr = 0.0
    if direction and math.isfinite(a) and a > 0:
        if direction == "SELL":
            sl = leg_hi + 0.5 * a          # di luar struktur leg
            tp = min(eql)[0] if eql else last_px - 3 * a
            tp = min(tp, last_px - MIN_TP_SPREAD_X * spread)  # ruang >= 3x spread
        else:
            sl = leg_lo - 0.5 * a
            tp = max(eqh)[0] if eqh else last_px + 3 * a
            tp = max(tp, last_px + MIN_TP_SPREAD_X * spread)
        rr = rr_of(entry, sl, tp)
        if rr >= MIN_RR:
            score += 20
            reasons.append(f"R:R {rr:.2f} >= 1.5 (+20)")
        else:
            reasons.append(f"R:R {rr:.2f} < 1.5 — setup dilemahkan")
            score -= 15

    ses = session_name(now)
    if not liquid_session(now):
        score -= 10
        reasons.append("Sesi Asia/Off-Peak (−10): likuiditas tipis")

    action = "OP" if (direction and score >= SCORE_OP and rr >= MIN_RR) else (
        "WAIT" if (direction and score >= SCORE_WAIT) else "NONE")

    # R-18 (RN-014, guardrail Blueprint #3): Bull & Bear case WAJIB keduanya
    # + invalidasi eksplisit — deterministik dari data yang sudah dihitung di atas.
    _a_safe = a if (direction and math.isfinite(a) and a > 0) else last_px * 0.005
    _bsl_ref = (max(eqh)[0] if eqh else leg_hi)
    _ssl_ref = (min(eql)[0] if eql else leg_lo)
    bull_case = (
        f"Bias D1 {bias}; BUY valid bila break BSL {_bsl_ref:.2f} atau pullback sehat ke "
        f"zona fib {leg_lo:.2f}-{leg_hi:.2f}; momentum 1h kembali BULL"
    )
    bear_case = (
        f"Bias D1 {bias}; SELL valid bila break SSL {_ssl_ref:.2f} atau rally ke "
        f"zona fib {leg_lo:.2f}-{leg_hi:.2f}; momentum 1h kembali BEAR"
    )
    inv_long = round(sl, 2) if (direction == "BUY" and sl is not None) else round(_ssl_ref - 0.5 * _a_safe, 2)
    inv_short = round(sl, 2) if (direction == "SELL" and sl is not None) else round(_bsl_ref + 0.5 * _a_safe, 2)

    return {
        "action": action, "direction": direction, "entry": entry, "sl": sl, "tp": tp,
        "rr": rr, "score": round(score, 1), "session": ses, "reasons": reasons,
        "trigger": trigger, "price": last_px, "bias": bias, "mom": mom_dir,
        "atr": a if math.isfinite(a) else None,
        "bull_case": bull_case, "bear_case": bear_case,
        "invalidation_long": inv_long, "invalidation_short": inv_short,
    }


# ---------------------------------------------------------------------------
# Gerbang perlindungan (ra1.2.0 — tindak lanjut audit eksternal P0-2)
# ---------------------------------------------------------------------------
def apply_protection_gates(res: Dict[str, Any], now: datetime,
                           gates: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Hard gate: OP diblokir (turun ke TUNGGU) saat rollover 16:55-18:05 NY,
    weekend gap, atau berita USD dampak tinggi. Dipinjam dari bot.py agar
    aturan identik. Gagal import -> fail-open dgn log jujur (TIDAK palsu).
    Parameter `gates` utk injeksi di unit test."""
    if res.get("action") != "OP":
        return res
    if gates is None:
        try:
            import bot as _bot  # lazy: bot.py aman di-import (main() di-guard)
            gates = {
                "rollover": lambda n: _bot.rollover_blackout("XAUUSD", n),
                "weekend": lambda n: _bot.weekend_gap_blackout("XAUUSD", n),
                "news": lambda n: _bot.news_blackout("XAUUSD", n),
            }
        except Exception as e:
            log.warning("[gate] modul bot tak tersedia (%s) — gate fail-open", e)
            gates = {}
    blocked: List[str] = []
    for name, fn in (gates or {}).items():
        try:
            if fn(now):
                blocked.append(name)
        except Exception as e:
            log.warning("[gate] %s error (%s) — fail-open", name, e)
    if blocked:
        res = dict(res)
        res["action"] = "WAIT"
        res["reasons"] = list(res.get("reasons", [])) + [
            "🛡️ GERBANG PERLINDUNGAN aktif (" + ", ".join(blocked) +
            ") — OP diblokir jujur, turun ke TUNGGU (wick berita/spread rollover = jebakan sweep palsu)"]
    return res


def drift_stale(entry_px: float, ref_px: float, atr: float) -> bool:
    """ra1.2.0: True bila harga live sudah geser >0.35xATR dari close bar tertutup
    — setup (sweep/zona fib) dianggap basi."""
    if not (math.isfinite(atr) and atr > 0 and math.isfinite(entry_px) and math.isfinite(ref_px)):
        return False
    return abs(entry_px - ref_px) > GATE_DRIFT_ATR * atr


def bot_active_warning(path: Any = None, now: Optional[datetime] = None,
                       max_age_h: float = 24.0) -> Optional[str]:
    """ra1.2.0 (audit P0-2b): peringatan double-exposure — baca latest_signals.json
    (hasil pipeline bot utama). Ada sinyal XAUUSD <24 jam -> peringatan eksplisit
    supaya pemilik TIDAK membuka 2 posisi searah (total risiko = jumlah keduanya)."""
    try:
        p = Path(path) if path is not None else LATEST_SIGNALS_PATH
        if not p.exists():
            return None
        data = json.loads(p.read_text())
        # ra1.2.2 (audit A7): sinyal bot yang SUDAH CLOSED (status dari LEFT JOIN
        # open_trades sejak bot v4.9.3) tidak memicu peringatan double-exposure;
        # sinyal tanpa status (file lama) tetap dianggap aktif (konservatif).
        sigs = [s for s in data.get("signals", [])
                if str(s.get("instrument", "")).upper() == "XAUUSD"
                and not str(s.get("status") or "").startswith("CLOSED")]
        if not sigs:
            return None
        now = now or datetime.now(timezone.utc)

        def _age(s: Dict[str, Any]) -> float:
            try:
                return (pd.Timestamp(now) - pd.Timestamp(s.get("ts", ""))).total_seconds() / 3600.0
            except Exception:
                return float("inf")

        fresh = sorted((s for s in sigs if _age(s) <= max_age_h), key=_age)
        if not fresh:
            return None
        s = fresh[0]
        return (f"⚠️ Bot utama punya sinyal XAUUSD aktif ({s.get('direction', '?')} "
                f"@ {s.get('entry', '?')}, {_age(s):.1f} jam lalu) — JANGAN buka 2 posisi "
                f"searah; total risiko = jumlah keduanya.")
    except Exception as e:
        log.warning("[warn] latest_signals gagal dibaca: %s", e)
        return None


def dedup_key(res: Dict[str, Any], now: datetime) -> str:
    bucket = pd.Timestamp(now).floor("4h").strftime("%Y%m%d%H")
    return f"{res.get('direction')}-{res.get('action')}-{bucket}"


def should_send(res: Dict[str, Any], now: datetime, state: Dict[str, Any]) -> Tuple[bool, str]:
    if res["action"] == "NONE":
        # hanya izinkan briefing singkat di buka sesi London/NY
        if now.hour in (7, 12) and state.get("last_brief") != now.strftime("%Y%m%d%H"):
            return True, "brief"
        return False, ""
    key = dedup_key(res, now)
    if state.get("last_key") == key:
        return False, ""
    return True, key


# ---------------------------------------------------------------------------
# JURNAL OP PRIBADI — setiap panggilan diukur hasilnya (TP/SL/timeout).
# Tujuan: menjawab "mana yang jitu, bot atau analyst?" dengan angka, bukan klaim.
# ---------------------------------------------------------------------------
def journal_load() -> List[Dict[str, Any]]:
    if not JOURNAL_FILE.exists():
        return []
    out = []
    for line in JOURNAL_FILE.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except Exception:
            log.warning("jurnal: baris rusak dilewati: %s", line[:80])
    return out


def journal_append(entries: List[Dict[str, Any]], rec: Dict[str, Any]) -> None:
    entries.append(rec)
    with JOURNAL_FILE.open("a") as f:
        f.write(json.dumps(rec) + "\n")


def journal_maybe_append(entries: List[Dict[str, Any]], res: Dict[str, Any],
                         key: str, state: Dict[str, Any]) -> bool:
    """ra1.2.3 (RN-090): catat OP baru SEKALI per dedup-key WALAU kirim Telegram
    gagal — jurnal OP tidak boleh bergantung pada infra notifikasi. Dedup
    pengiriman (state last_key) & dedup jurnal (last_journalled_key) terpisah.
    Return True bila entri baru dicatat."""
    if res.get("action") != "OP" or not key:
        return False
    if state.get("last_journalled_key") == key:
        return False
    state["last_journalled_key"] = key
    journal_append(entries, {
        "opened_utc": datetime.now(timezone.utc).isoformat(), "action": "OP",
        "direction": res["direction"], "entry": round(float(res["entry"]), 2),
        "sl": round(float(res["sl"]), 2), "tp": round(float(res["tp"]), 2),
        "rr": round(float(res["rr"]), 2), "score": res["score"],
        "session": res["session"], "source": res.get("source", ""), "status": "OPEN",
    })
    return True


def journal_save(entries: List[Dict[str, Any]]) -> None:
    JOURNAL_FILE.write_text("\n".join(json.dumps(e) for e in entries) + ("\n" if entries else ""))


def evaluate_journal(entries: List[Dict[str, Any]], h1: pd.DataFrame,
                     now: datetime) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Tutup panggilan OPEN yang TP/SL-nya tersentuh bar tertutup setelah sinyal.
    KONSERVATIF: satu bar menyentuh SL & TP -> SL dinyatakan kena lebih dulu.
    Return (semua_entri, daftar_entri_yang_baru_selesai)."""
    resolved = []
    ts_arr = pd.DatetimeIndex(pd.to_datetime(h1["timestamp"]))
    hi, lo, cl = h1["high"].to_numpy(float), h1["low"].to_numpy(float), h1["close"].to_numpy(float)
    for e in entries:
        if e.get("status") != "OPEN":
            continue
        try:
            t0 = pd.Timestamp(e["opened_utc"])
        except Exception:
            e["status"] = "CLOSED_TIMEOUT"; e["outcome_r"] = 0.0
            resolved.append(e); continue
        mask = ts_arr > t0
        idxs = np.where(mask)[0]
        risk = abs(e["entry"] - e["sl"])
        if risk <= 1e-9:
            e["status"], e["outcome_r"] = "CLOSED_TIMEOUT", 0.0
            resolved.append(e); continue
        done = False
        for i in idxs:
            if e["direction"] == "BUY":
                hit_sl, hit_tp = lo[i] <= e["sl"], hi[i] >= e["tp"]
            else:
                hit_sl, hit_tp = hi[i] >= e["sl"], lo[i] <= e["tp"]
            if hit_sl:                                   # konservatif: SL menang
                e.update(status="CLOSED_SL", closed_utc=ts_arr[i].isoformat(),
                         exit_price=e["sl"], outcome_r=-1.0)
                resolved.append(e); done = True; break
            if hit_tp:
                e.update(status="CLOSED_TP", closed_utc=ts_arr[i].isoformat(),
                         exit_price=e["tp"], outcome_r=round(e.get("rr", 0.0), 2))
                resolved.append(e); done = True; break
        if done:
            continue
        age_h = (pd.Timestamp(now) - t0).total_seconds() / 3600.0
        if age_h >= JOURNAL_TIMEOUT_H and len(idxs):
            last_close = float(cl[idxs[-1]])
            r = (last_close - e["entry"]) / risk * (1 if e["direction"] == "BUY" else -1)
            e.update(status="CLOSED_TIMEOUT", closed_utc=ts_arr[idxs[-1]].isoformat(),
                     exit_price=last_close, outcome_r=round(r, 2))
            resolved.append(e)
    return entries, resolved


def journal_stats(entries: List[Dict[str, Any]]) -> Dict[str, Any]:
    closed = [e for e in entries if e.get("status") != "OPEN"]
    tp = sum(1 for e in closed if e["status"] == "CLOSED_TP")
    sl = sum(1 for e in closed if e["status"] == "CLOSED_SL")
    to = sum(1 for e in closed if e["status"] == "CLOSED_TIMEOUT")
    total_r = sum(float(e.get("outcome_r", 0.0)) for e in closed)
    return {"n_open": len(entries) - len(closed), "n": len(closed), "tp": tp, "sl": sl,
            "timeout": to, "sum_r": round(total_r, 2),
            "avg_r": round(total_r / len(closed), 2) if closed else 0.0}


def stats_line(st: Dict[str, Any]) -> str:
    if st["n"] == 0 and st["n_open"] == 0:
        return "🧾 Jurnal: masih kosong — panggilan pertama sedang diukur"
    return (f"🧾 Jurnal OP: n={st['n']} (TP {st['tp']} / SL {st['sl']} / TO {st['timeout']}) "
            f"| ΣR {st['sum_r']:+.2f} | rata² {st['avg_r']:+.2f}R | terbuka {st['n_open']}")


# ---------------------------------------------------------------------------
# Format & kirim
# ---------------------------------------------------------------------------
def format_message(res: Dict[str, Any], source: str, now: datetime,
                   st: Optional[Dict[str, Any]] = None,
                   extra_warn: Optional[str] = None) -> str:
    wib = pd.Timestamp(now).tz_convert("Asia/Jakarta").strftime("%H:%M WIB")
    if res["action"] == "NONE":
        return (f"🧠 <b>OP PRIBADI — Briefing {res['session']}</b> | {wib}\n"
                f"XAUUSD {res['bias']} | momentum {res['mom']} | skor {res['score']}\n"
                f"➡️ <b>TIDAK ADA SETUP layak</b> — saya memilih diam. Diam juga posisi.\n"
                # R-18 (RN-014): guardrail #3 — kedua kasus + invalidasi selalu ada.
                f"🐂 BULL CASE: {html.escape(res.get('bull_case', 'n/a'))}\n"
                f"🐻 BEAR CASE: {html.escape(res.get('bear_case', 'n/a'))}\n"
                f"❌ Invalidasi: BUY tutup &lt; {res.get('invalidation_long', '-')} / "
                f"SELL tutup &gt; {res.get('invalidation_short', '-')}")
    arrow = "🟢 BUY" if res["direction"] == "BUY" else "🔴 SELL"
    if res["action"] == "OP":
        head = f"{arrow} <b>SEKARANG</b> — XAUUSD @ <code>{res['entry']:.2f}</code>"
    else:
        head = f"{arrow} <b>TUNGGU KONFIRMASI</b> — XAUUSD @ <code>{res['entry']:.2f}</code> (skor {res['score']})"
    body = (f"\n🧠 <b>OP PRIBADI (Revo Analyst {ANALYST_VERSION})</b> | {res['session']} | {wib}\n{head}\n"
            f"🛡️ SL: <code>{res['sl']:.2f}</code>\n🎯 TP: <code>{res['tp']:.2f}</code> (R:R {res['rr']:.2f})\n"
            f"📌 {html.escape(res['trigger'])}\n")
    for rz in res["reasons"][:5]:
        body += f"• {html.escape(rz)}\n"
    # ra1.2.3 (RN-090): isi dinamis di-escape — alasan spt "R:R 0.04 < 1.5"
    # memuat '<' mentah yang membuat parser HTML Telegram menolak (HTTP 400),
    # sehingga SEMUA pesan WAIT gagal terkirim & jurnal OP tak pernah terisi.
    body += (f"🐂 BULL CASE: {html.escape(res.get('bull_case', 'n/a'))}\n"
             f"🐻 BEAR CASE: {html.escape(res.get('bear_case', 'n/a'))}\n"
             f"❌ Invalidasi: BUY tutup &lt; {res.get('invalidation_long', '-')} / "
             f"SELL tutup &gt; {res.get('invalidation_short', '-')}\n")
    if st is not None:
        body += stats_line(st) + "\n"
    if extra_warn:
        body += html.escape(extra_warn) + "\n"
    body += (f"⚠️ Batal bila SL tertembus. Analisa independen saya — <b>BUKAN sinyal kalibrasi bot</b>. "
             f"Eksekusi manual, risiko Prof sendiri. Sumber: {html.escape(source)}")
    return body




# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main() -> None:
    now = datetime.now(timezone.utc)
    state: Dict[str, Any] = {}
    if STATE_FILE.exists():
        try:
            state = json.loads(STATE_FILE.read_text())
        except Exception as e:
            log.warning("state rusak (%s) — mulai kosong", e)

    feeds: Dict[str, Tuple[pd.DataFrame, Dict[str, Any]]] = {}
    for tf, limit in (("1d", 260), ("4h", 300), ("1h", 300)):
        df, meta = fetch_ohlcv_with_failover(interval=tf, limit=limit)
        # HANYA bar tertutup: buang candle terakhir yang masih berjalan (no lookahead)
        df = df.iloc[:-1].reset_index(drop=True)
        feeds[tf] = (df, meta)
        log.info("[data] %s: %d bar tertutup via %s (harga akhir %.2f)",
                 tf, len(df), meta["source_name"], meta["calibrated_price"])

    spot = fetch_spot_xau_swissquote()
    source = feeds["1h"][1]["source_name"] + (" + Swissquote spot" if spot else "")
    entry_px = float(spot["mid"]) if spot else float(feeds["1h"][0]["close"].iloc[-1])

    # ---- jurnal: tutup panggilan lama yang TP/SL-nya sudah tersentuh ----
    entries = journal_load()
    entries, newly_resolved = evaluate_journal(entries, feeds["1h"][0], now)
    st = journal_stats(entries)

    res = analyze(feeds["1d"][0], feeds["4h"][0], feeds["1h"][0], now)
    res["entry"] = entry_px
    # ra1.2.0: drift guard — setup basi bila harga live sudah geser jauh dari bar tertutup
    if res["action"] == "OP" and drift_stale(res["entry"], res["price"], float(res.get("atr") or 0.0)):
        res["action"] = "WAIT"
        res["reasons"].append(
            f"Harga live geser {abs(res['entry'] - res['price']):.2f} (>0.35×ATR) dari bar tertutup — setup basi, turun ke TUNGGU")
    if res["sl"] is not None:
        # geser SL/TP konsisten dgn harga entry live (jarak tetap sama)
        d_sl = res["entry"] - res["price"]
        res["sl"] += d_sl
        res["tp"] += d_sl
        res["rr"] = rr_of(res["entry"], res["sl"], res["tp"])
    # ra1.2.0: hard gate perlindungan (rollover/weekend/berita USD) — OP diblokir
    res = apply_protection_gates(res, now)
    warn = bot_active_warning(now=now)
    log.info("[analisa] action=%s dir=%s score=%s rr=%.2f sesi=%s",
             res["action"], res["direction"], res["score"], res.get("rr", 0.0), res["session"])

    ok, key = should_send(res, now, state)
    if not ok:
        log.info("[kirim] dilewati (dedup / NONE di luar jam briefing)")
    else:
        res["source"] = source
        msg = format_message(res, source, now, st, extra_warn=warn)
        sent = send_telegram(msg)
        log.info("[kirim] %s -> %s", key or "brief", "OK" if sent else "GAGAL (fallback teks polos dicoba)")
        if sent:
            state["last_key"] = key or state.get("last_key", "")
            state["last_brief"] = now.strftime("%Y%m%d%H")
            state["last_sent_utc"] = now.isoformat()
    # ra1.2.3: jurnal OP tercatat sekali per key walau kirim gagal (RN-090)
    if ok and key:
        if journal_maybe_append(entries, res, key, state):
            log.info("[jurnal] OP dicatat: %s (kirim boleh gagal)", key)

    # ---- notif hasil panggilan yang baru selesai (dua arah) ----
    for e in newly_resolved:
        emoji = {"CLOSED_TP": "🎯", "CLOSED_SL": "🛑", "CLOSED_TIMEOUT": "⏳"}.get(e["status"], "▪️")
        msg_r = (f"{emoji} <b>OP PRIBADI selesai</b> — {e['direction']} XAUUSD @ <code>{e['entry']:.2f}</code>\n"
                 f"Hasil: {e['status']} ({e.get('outcome_r', 0.0):+.2f}R)\n" + stats_line(journal_stats(entries)))
        if send_telegram(msg_r):
            log.info("[jurnal] hasil terkirim: %s %+.2fR", e["status"], e.get("outcome_r", 0.0))

    journal_save(entries)
    STATE_FILE.write_text(json.dumps(state, indent=1))
    log.info("[selesai] state -> %s | jurnal: %s entri (%d terbuka)",
             STATE_FILE, len(entries), st["n_open"])


if __name__ == "__main__":
    main()
