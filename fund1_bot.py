"""FUND-1 — bot REZIM FUNDAMENTAL XAUUSD. 100% KEYLESS saat jalan (v1).

Lahir dari R-30 (validasi faktor makro 12 thn, 3.014 hari) + deliberasi Gemini.
- Faktor lolos gerbang empiris: impuls DXY (IC +0.090, monotonik, 4/5 fold)
  dan rasio Au/Ag (IC +0.092, 4/5 fold, non-monotonik -> bobot setengah).
- Faktor GUGUR: kurva yield (IC 0.015), Cu/Au (0.016), momentum GC (tak stabil).
- Real yield: R-31 (DFII10/FRED) terhalang sandbox; R-32 menguji proxy keyless TIP/IEF
  -> GUGUR gerbang (IC negatif, non-monotonik) -> tidak masuk skor. cutoff +-0.35
  terkonfirmasi empiris (R-32c): okupansi 15/70/14%, separasi fwd10d +73.8 vs -19.8 bps.
- Modifier informasional (v1.1): fear-spike VIX (R-35) — Δ20(^VIX) > kuantil-80
  expanding kausal -> fwd20d +108.3 bps, hit 0.597, 5/5 fold. CATATAN KONTEKS di pesan,
  BUKAN komponen skor, BUKAN sinyal. Gagal fetch VIX = non-fatal (pesan tanpa catatan).

KONTRAK JUJUR (dijaga tes):
- Keluaran = label REZIM, BUKAN sinyal trading. Sinyal resmi tetap bot utama.
- 100% keyless: Yahoo Finance saja. Tidak ada TwelveData/Gemini/MetaApi di file ini.
- Anti-whipsaw: flip rezim butuh PERSISTENCE_DAYS hari berturut-turut.
- Fail-safe: data gagal -> exit rapi 0 tanpa mengirim pesan.
"""
import json
import logging
import math
import os
import sys
import urllib.request

import pandas as pd

BOT_NAME = "FUND-1"
VERSION = "FUND-1 v1.1 (modifier VIX informasional)"
LABEL = "🧭 FUND-1 · REZIM FUNDAMENTAL (bukan sinyal trading)"
CLOSING = "Keputusan entry tetap menunggu sinyal resmi bot utama."
STATE_BRANCH_URL = ("https://raw.githubusercontent.com/pelisasu/"
                    "Quantitative-Multi-Asset-Signal-Bot/state-data/fund1_state.json")
STATE_FILE = "fund1_state.json"

# bobot: DXY tervalidasi monotonik (bobot penuh), Au/Ag non-monotonik (setengah)
W_USD, W_AUAG = 0.6, 0.4
BUCKET_HI, BUCKET_LO = 0.35, -0.35
PERSISTENCE_DAYS = 2
Z_WINDOW = 252


def fetch_close(symbol: str, period: str = "2y"):
    """Close harian via yfinance (keyless). None bila gagal."""
    try:
        import yfinance as yf
        df = yf.Ticker(symbol).history(period=period, interval="1d")
        if df is None or df.empty:
            return None
        s = df["Close"].dropna()
        # buang bar terakhir yang mungkin belum tutup (harga live berubah)
        if len(s):
            s = s.iloc[:-1]
        return s if len(s) >= 60 else None
    except Exception as e:  # noqa: BLE001
        logging.warning("[%s] fetch %s gagal: %s", BOT_NAME, symbol, e)
        return None


def rolling_z_score(s: pd.Series, window: int = Z_WINDOW):
    """Z-score point-in-time: mean/std HANYA dari data sebelum t (shift(1)) —
    anti look-ahead. Hasil dipotong ke [-1, +1] via z/2."""
    mean_prev = s.rolling(window).mean().shift(1)
    std_prev = s.rolling(window).std().shift(1)
    z = (s - mean_prev) / std_prev.replace(0.0, math.nan)
    return (z / 2.0).clip(-1.0, 1.0)


VIX_SPIKE_Q = 0.80          # kuantil-80 ambang fear-spike (R-35, ex-ante)
VIX_SPIKE_MIN_PERIODS = 252


def vix_fear_spike(vix_close):
    """Modifier informasional R-35: True bila Δ20(^VIX) > kuantil-80 expanding
    KAUASAL (ambang hanya dari data sebelum t, shift(1)). Return (bool, detail).
    fwd20d kondisional +108.3 bps, hit 0.597, 5/5 fold — konteks, BUKAN sinyal."""
    mom = vix_close.diff(20)
    thr = mom.expanding(min_periods=VIX_SPIKE_MIN_PERIODS).quantile(VIX_SPIKE_Q).shift(1)
    val, t = mom.iloc[-1], thr.iloc[-1]
    if pd.isna(val) or pd.isna(t):
        return False, None
    return bool(val > t), f"Δ20 {val:+.1f} > ambang-q80 {t:+.1f}"


def composite_score(usd_factor, auag_factor):
    """usd_factor = -Δ20 DXY (sudah dinegasikan, teori: dollar turun -> emas naik).
    Keduanya sudah berupa skor z terpotong [-1,1]."""
    if usd_factor is None and auag_factor is None:
        return None
    if usd_factor is None:
        return auag_factor  # degrade jujur: satu faktor saja
    if auag_factor is None:
        return usd_factor
    return W_USD * usd_factor + W_AUAG * auag_factor


def bucket_of(score) -> str:
    if score is None:
        return "NETRAL"
    if score >= BUCKET_HI:
        return "GOLD-FRIENDLY"
    if score <= BUCKET_LO:
        return "GOLD-HOSTILE"
    return "NETRAL"


def update_regime(confirmed: str, candidate: str, cand_count: int, new_bucket: str):
    """Anti-whipsaw: flip hanya setelah PERSISTENCE_DAYS hari berturut-turut.
    Return (confirmed_baru, candidate_baru, count_baru, flipped)."""
    if new_bucket == confirmed:
        return confirmed, new_bucket, 0, False
    if new_bucket == candidate:
        cand_count += 1
    else:
        candidate, cand_count = new_bucket, 1
    if cand_count >= PERSISTENCE_DAYS:
        return new_bucket, new_bucket, cand_count, True
    return confirmed, candidate, cand_count, False


def load_state():
    try:
        req = urllib.request.Request(STATE_BRANCH_URL, headers={"User-Agent": BOT_NAME})
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    except Exception:  # noqa: BLE001 — state baru/corrupt -> mulai bersih
        return {}


def save_state(state: dict):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f)


def build_message(score, bucket, usd_z, auag_z, flipped, confirmed, vix_note=None) -> str:
    lines = [LABEL, ""]
    if flipped:
        lines.append(f"🔄 FLIP REZIM: rezim baru {confirmed} (terkonfirmasi "
                     f"{PERSISTENCE_DAYS} hari berturut-turut).")
        lines.append("")
    lines.append(f"Rezim aktif: <b>{bucket}</b> | skor komposit {score:+.2f} (rentang -1..+1)")
    usd_txt = (f"{usd_z:+.2f}" if isinstance(usd_z, float) and not pd.isna(usd_z)
               else "N/A (data kurang)")
    auag_txt = (f"{auag_z:+.2f}" if isinstance(auag_z, float) and not pd.isna(auag_z)
                else "N/A (data kurang)")
    lines.append(f"• Impuls DXY (20h): skor {usd_txt}")
    lines.append(f"• Rasio Au/Ag (20h): skor {auag_txt}")
    if vix_note:
        lines.append(f"⚡ Konteks fear-spike VIX aktif ({vix_note}) — modifier "
                     f"informasional R-35, BUKAN sinyal.")
    lines.append("")
    lines.append("Konteks: rezim makro = latar angin bagi sinyal teknikal, bukan pemicu entry.")
    lines.append(f"<i>{CLOSING}</i>")
    return "\n".join(lines)


def send_telegram(text: str) -> bool:
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat = os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        logging.info("[%s] TELEGRAM_* tidak diset — mode kering (cetak saja).", BOT_NAME)
        print(text)
        return False
    body = json.dumps({"chat_id": chat, "text": text}).encode("utf-8")
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage", data=body, method="POST",
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return bool(json.load(r).get("ok", False))
    except OSError as e:
        logging.warning("[%s] kirim Telegram gagal: %s", BOT_NAME, e)
        return False


def main() -> int:
    dxy = fetch_close("DX-Y.NYB")
    gc = fetch_close("GC=F")
    slv = fetch_close("SLV")
    if dxy is None or gc is None or slv is None:
        logging.info("[%s] data tidak lengkap (dxy=%s gc=%s slv=%s) — keluar rapi, coba besok.",
                     BOT_NAME, dxy is not None, gc is not None, slv is not None)
        return 0

    usd_factor = rolling_z_score(-dxy.diff(20))
    auag_factor = rolling_z_score((gc / slv).diff(20))
    usd_z = usd_factor.iloc[-1]
    auag_z = auag_factor.iloc[-1]
    score = composite_score(
        None if pd.isna(usd_z) else float(usd_z),
        None if pd.isna(auag_z) else float(auag_z))
    if score is None:
        logging.info("[%s] skor tak terhitung (data kurang) — keluar rapi.", BOT_NAME)
        return 0
    new_bucket = bucket_of(score)

    state = load_state()
    confirmed = state.get("confirmed_bucket", "NETRAL")
    confirmed, _, _, flipped = update_regime(
        confirmed, state.get("candidate_bucket", ""), int(state.get("cand_count", 0)), new_bucket)

    vix_note = None
    vix = fetch_close("^VIX", period="5y")
    if vix is not None:
        try:
            spike, detail = vix_fear_spike(vix)
            if spike:
                vix_note = detail
        except Exception as e:  # noqa: BLE001 — modifier non-fatal
            logging.warning("[%s] vix modifier dilewati: %s", BOT_NAME, e)

    msg = build_message(score, confirmed, usd_z, auag_z, flipped, confirmed, vix_note)
    logging.info("[%s] skor %+.2f -> rezim %s (flip=%s)", BOT_NAME, score, confirmed, flipped)
    send_telegram(msg)
    save_state({"confirmed_bucket": confirmed, "candidate_bucket": confirmed,
                "cand_count": 0, "last_score": round(score, 4),
                "last_ts": pd.Timestamp.now("UTC").isoformat()})
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    sys.exit(main())
