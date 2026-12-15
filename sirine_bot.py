#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SIRINE-1 — Sentinel Intra-day Regime & Extreme Notify Engine (bot terpisah dari bot utama).
Rancang bangun mandiri (mistralai), 2026-12-15. v1.0.

Tugas: memberi PERINGATAN kejadian pasar ekstrem XAUUSD (emas) ke Telegram — real-time,
bersih dari spam (cooldown 20 jam per jenis). BUKAN sinyal trading: tidak ada entry/SL/TP
resmi. Sinyal trading tetap monopoli bot utama (v4.9.17). Aturan alert berbasis hasil
riset R-25/R-27/R-29: hanya kejadian objektif (RSI ekstrem, breakout Donchian-55).

Data: Yahoo GC=F 1h (730 hari). State dedup: sirine_state.json di branch state-data.
Jalankan: python3 sirine_bot.py   (butuh env TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID)
"""
import os, json, io, sys, urllib.request
from datetime import datetime, timezone, timedelta

BOT_NAME = "SIRINE-1"
STATE_BRANCH_URL = ("https://raw.githubusercontent.com/pelisasu/"
                    "Quantitative-Multi-Asset-Signal-Bot/state-data/sirine_state.json")
COOLDOWN_HOURS = 20

# ---------------------------------------------------------------- data
def fetch_ohlcv():
    """Ambil OHLC 1h emas (GC=F). None bila gagal — pemanggil wajib tangani."""
    import warnings; warnings.filterwarnings("ignore")
    try:
        import yfinance as yf
        df = yf.download("GC=F", interval="1h", period="60d", progress=False).dropna()
        df.columns = [c[0] if isinstance(c, tuple) else c for c in df.columns]
        df.index = df.index.tz_convert("UTC")
        return df.iloc[:-1]  # buang bar terakhir yang mungkin belum tutup
    except Exception as e:
        print(f"[sirine][ERROR] data emas gagal: {str(e)[:120]} — coba lagi jam depan")
        return None

def fetch_dxy_context():
    """Konteks fundamental: perubahan DXY 24 jam (bps). None bila gagal — wajib tak fatal."""
    import warnings; warnings.filterwarnings("ignore")
    try:
        import yfinance as yf
        d = yf.download("DX-Y.NYB", interval="1h", period="5d", progress=False)["Close"].squeeze("columns").dropna()
        if len(d) < 30:
            return None
        chg = (float(d.iloc[-1]) / float(d.iloc[-25]) - 1.0) * 1e4
        arah = "menguat" if chg > 0 else "melemah"
        return f"DXY 24j: {chg:+.0f} bps (dolar {arah})"
    except Exception:
        return None

# ---------------------------------------------------------------- indikator
def rsi(close, n=14):
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1/n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1/n, adjust=False).mean()
    return 100 - 100/(1 + up/dn.replace(0, float("nan")))

def donchian(df, n=55):
    hi = df["High"].shift(1).rolling(n).max()
    lo = df["Low"].shift(1).rolling(n).min()
    return hi, lo

def detect(df):
    """Kembalikan dict {key: deskripsi} untuk kondisi aktif pada bar tutup terakhir."""
    r = rsi(df["Close"])
    hi55, lo55 = donchian(df)
    c, i = float(df["Close"].iloc[-1]), df.index[-1]
    rv = float(r.iloc[-1])
    bb_m = df["Close"].rolling(20).mean().iloc[-1]
    bb_s = df["Close"].rolling(20).std().iloc[-1]
    out = {}
    if rv < 25 and c < bb_m - 2*bb_s:
        out["oversold"] = (f"RSI14={rv:.1f} (<25) & harga {c:.2f} di bawah pita Bollinger bawah "
                           f"({bb_m-2*bb_s:.2f}) — emas tertekan ekstrem, pantulan teknikal bisa saja lahir")
    if rv > 75 and c > bb_m + 2*bb_s:
        out["overbought"] = (f"RSI14={rv:.1f} (>75) & harga {c:.2f} di atas pita Bollinger atas "
                             f"({bb_m+2*bb_s:.2f}) — emas memanas ekstrem, koreksi bisa saja lahir")
    h55 = hi55.iloc[-1]; l55 = lo55.iloc[-1]
    if h55 == h55 and c > h55:
        out["break_up"] = (f"Harga {c:.2f} MENEMBUS tertinggi 55 jam ({h55:.2f}) — "
                           f"momentum naik kuat")
    if l55 == l55 and c < l55:
        out["break_down"] = (f"Harga {c:.2f} MENEMBUS terendah 55 jam ({l55:.2f}) — "
                             f"momentum turun kuat")
    return out, i, rv, c

# ---------------------------------------------------------------- state + notif
def select_new(alerts, state, now, cooldown_hours=COOLDOWN_HOURS):
    """Saring alert vs cooldown. Return (fired, state_baru). Fungsi murni — mudah diuji."""
    fired, st = [], dict(state)
    for key, desc in alerts.items():
        last = st.get(key)
        if last:
            try:
                if datetime.fromisoformat(last) > now - timedelta(hours=cooldown_hours):
                    continue
            except Exception:
                pass
        fired.append((key, desc))
        st[key] = now.isoformat()
    return fired, st

def load_state():
    try:
        return json.loads(urllib.request.urlopen(STATE_BRANCH_URL, timeout=20).read())
    except Exception:
        return {}

def send_telegram(text):
    tok, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not tok or not chat:
        print("[sirine] telegram env kosong — notif dilewati (mode kering)")
        return False
    url = f"https://api.telegram.org/bot{tok}/sendMessage"
    data = json.dumps({"chat_id": chat, "text": text, "parse_mode": "HTML"}).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=20)
        return True
    except Exception as e:
        print(f"[sirine] telegram gagal: {str(e)[:120]}")
        return False

def main():
    now = datetime.now(timezone.utc)
    df = fetch_ohlcv()
    state = load_state()
    if df is None or len(df) < 60:
        # jangan crash: keluar rapi, detak berikutnya mencoba lagi (heartbeat tidak diperbarui)
        json.dump(state, open("sirine_state.json", "w"), indent=1)
        print("[sirine] keluar rapi tanpa evaluasi (data kurang)")
        return
    alerts, bar_ts, rsi_v, close_v = detect(df)
    fired, state = select_new(alerts, state, now)
    if fired:
        dxy = fetch_dxy_context()
        lines = [f"🚨 <b>{BOT_NAME} · ALERT PASAR</b> (bukan sinyal trading)",
                 f"⏰ {now.strftime('%Y-%m-%d %H:%M UTC')} | XAUUSD/GC=F 1h | RSI14 {rsi_v:.1f}",
                 ""]
        for k, d in fired:
            lines.append(f"• <b>{k.upper()}</b>: {d}")
        if dxy:
            lines.append(f"💵 {dxy}")
        lines += ["", "ℹ️ Alert kejadian objektif dari SIRINE-1 (bot terpisah).",
                  "Keputusan entry tetap melalui sinyal resmi bot utama v4.9.17."]
        ok = send_telegram("\n".join(lines))
        print(f"[sirine] {len(fired)} alert: {[k for k,_ in fired]} | telegram={ok}")
    else:
        print("[sirine] tidak ada kejadian baru (atau masih cooldown)")
    state["_heartbeat"] = now.isoformat()  # denyut jantung: run sukses terakhir
    json.dump(state, open("sirine_state.json", "w"), indent=1)
    print("[sirine] state tersimpan lokal: sirine_state.json")

if __name__ == "__main__":
    main()
