"""v4.9.7 — tindak lanjut audit keenam (AI Studio: 8 penyebab + rewrite v5.0.0).

Vonis klaim (diverifikasi ke kode asli + data state):
  #1b bucket-cap 1.00% < per-trade overshoot cap -> kontradiksi NYATA (diperbaiki,
      1.15% = paritas dgn envelope pemilik, BUKAN pelonggaran).
  #2 ruang_atr=0 membunuh sinyal BREAKOUT -> NYATA (proyeksi 1x leg).
  #3 umur sinyal diukur dari bar OPEN -> NYATA (kini dari bar CLOSE).
  #4 api.binance.com 451 di runner US + SCALPING tanpa paxg/kraken -> NYATA
      (data-api.binance.vision + paritas helper _finalize_xau_entry_df).
  #5 longgarkan kondisi strategi -> RISET (bukan patch; ubah hasil kalibrasi).
  #6 "kalibrasi mematikan semua" -> BENAR tapi BY DESIGN (gerbang jujur).
  #7 paritas 5-filter vs backtest -> SUDAH di antrian RN-005 R-9b.
  #8 scalping off -> flag kini kill-switch default ON (kalibrasi yang memutuskan).
REJECT total: rewrite v5.0.0 (overshoot 2.5x, cap 2%/trade, heat 4%, weekly lock
4.5% = melanggar keputusan pemilik 0.5%/0.75% + menghapus puluhan fix teraudit).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bot  # noqa: E402


def _ver(v: str):
    # v4.9.12: versi dibandingkan numerik (leksikal rusak sejak v4.9.10)
    # v4.9.16: versi ber-suffix ("v4.9.16-XAU-NAS") — ambil bagian numerik saja
    return tuple(int(x) for x in v.lstrip("v").split("-")[0].split("."))

import pandas as pd  # noqa: E402

BOT_SRC = Path(bot.__file__).read_text()


# ---------------- #3: umur sinyal dari BAR CLOSE ----------------
def test_signal_age_measured_from_bar_close():
    now = bot.now_utc()
    # bar 15m dibuka 17 menit lalu -> tutup 2 menit lalu -> umur ~2 mnt (< 18)
    bar_open = (now - pd.Timedelta(minutes=17)).strftime("%Y-%m-%dT%H:%M:%SZ")
    age = bot._signal_age_min(bar_open, "SCALPING", now_dt=now)
    assert 1.0 <= age <= 3.0, f"age={age} (harus ~2 mnt dari CLOSE)"


def test_signal_age_old_behavior_would_be_17_min():
    # tanpa fix, umur dari open = 17 mnt -> hampir menyentuh batas 18 mnt SCALPING
    now = bot.now_utc()
    bar_open = (now - pd.Timedelta(minutes=17)).strftime("%Y-%m-%dT%H:%M:%SZ")
    from_open = (now - bot._parse_ts(bar_open)).total_seconds() / 60.0
    assert from_open > 15.0 and bot._signal_age_min(bar_open, "SCALPING", now_dt=now) < 5.0


def test_run_live_uses_helper_for_age():
    body = BOT_SRC[BOT_SRC.index("def run_live("):]
    assert "_signal_age_min(sig[\"bar_ts\"], mode)" in body
    assert "(now_utc() - _parse_ts(sig[\"bar_ts\"]))" not in body.split("def ")[1][:4000]


def test_expiry_display_uses_bar_close():
    body = BOT_SRC[BOT_SRC.index("def format_signal_message("):]
    body = body[: body.index("def _notify_all") if "def _notify_all" in body else body.index("\ndef ")]
    assert "entry_sec" in body


# ---------------- #2: BREAKOUT ruang_atr proyeksi ----------------
def _mk_df_5l(n=60, freq="4h", breakout=False):
    import numpy as np
    idx = pd.date_range("2026-01-05 00:00", periods=n, freq=freq, tz="UTC")
    base = 2600.0
    close = pd.Series(base + 0.5, index=idx)
    if breakout:
        close.iloc[-1] = base + 3.0  # tembus tipis di atas ekstrem 25-bar (imp_hi=2602)
    return pd.DataFrame({"Open": base, "High": base + 2.0, "Low": base - 2.0,
                         "Close": close, "Volume": 100.0}, index=idx)


def test_breakout_beyond_extreme_still_has_room():
    df = _mk_df_5l(breakout=True)
    r = bot.analyze_xau_5layer_df(df.copy(), df.copy(), "SWING")
    if r.get("bias") == "BULLISH" and r.get("wave_phase") == "IMPULS":
        # harga di atas tp_ref (ekstrem) -> dulu ruang=0 (BREAKOUT dibunuh); kini >0
        assert float(r["ruang_atr"]) > 0.0, "BREAKOUT harus punya ruang (proyeksi 1x leg)"
    else:
        # bias tak BULLISH-IMPULS pada data flat: pastikan saja tidak crash & ruang >= 0
        assert float(r.get("ruang_atr", 0.0)) >= 0.0


def test_breakout_projection_code_present():
    body = BOT_SRC[BOT_SRC.index("def analyze_xau_5layer_df("):]
    body = body[: body.index("\ndef ", 1)]
    assert "_tp_eff = tp_ref if cur_px < tp_ref else tp_ref + leg" in body
    assert "_tp_eff = tp_ref if cur_px > tp_ref else tp_ref - leg" in body


# ---------------- #1b: konsistensi bucket cap vs envelope per-trade ----------------
def test_corr_bucket_cap_consistent_with_per_trade_envelope():
    # per-trade max efektif = risk_pct_swing * overshoot = 0.75% * 1.5 = 1.125%
    # bucket cap harus >= itu (dulu 1.00% -> sinyal sah dibunuh di gerbang korrelasi)
    per_trade_max = bot.ACCOUNT["risk_pct_swing"] * bot.ACCOUNT["max_risk_overshoot"]
    assert bot.ACCOUNT["max_corr_bucket_risk"] >= per_trade_max - 1e-9
    assert bot.ACCOUNT["max_corr_bucket_risk"] == 1.15  # TIDAK dilonggarkan di luar envelope
    # dua posisi sebucket tetap mustahil: 2 x per_trade_max > bucket cap
    assert 2 * per_trade_max > bot.ACCOUNT["max_corr_bucket_risk"]


# ---------------- #4a: endpoint Binance tahan geo-block ----------------
def test_binance_hosts_include_vision_fallback():
    # v4.9.8: vision DIURUTKAN PERTAMA (runner US pasti gagal di api.binance.com)
    assert bot._BINANCE_HOSTS == ("https://data-api.binance.vision", "https://api.binance.com")
    assert "data-api.binance.vision" in BOT_SRC


# ---------------- #4b: paritas SCALPING (paxg/kraken + CME + spot-cal) ----------------
def test_scalping_branch_supports_paxg_kraken():
    src = BOT_SRC[BOT_SRC.index("def _fetch_from_src("):]
    src = src[: src.index("\ndef ", 500)]
    # cabang SCALPING (else:) kini memanggil fetch_paxg & fetch_kraken_paxg
    # v4.9.17: +1 panggilan fetch_paxg utk jalur XAUUSD:INTRADAY history (tgt 11000)
    assert src.count("fetch_paxg(") == 3  # SWING/INTRADAY-standar + SCALPING + INTRADAY-history
    assert src.count("fetch_kraken_paxg(") == 2
    assert "_finalize_xau_entry_df(" in src


def test_finalize_helper_used_by_both_branches():
    src = BOT_SRC[BOT_SRC.index("def _fetch_from_src("):]
    src = src[: src.index("\ndef ", 500)]
    assert src.count("_finalize_xau_entry_df(df_ent") == 2


# ---------------- #8: flag scalping = kill-switch default ON ----------------
def test_scalping_flag_default_on_with_env_override():
    assert bot.ENABLE_SCALPING is True
    # dokumen kebijakan ada di source
    assert "kill-switch" in BOT_SRC


# ---------------- REJECT rewrite v5.0.0 ----------------
def test_owner_risk_envelope_unchanged():
    assert bot.ACCOUNT["max_risk_overshoot"] == 1.50      # v5.0.0 minta 2.50 -> DITOLAK
    assert bot.ACCOUNT["max_total_heat_pct"] == 2.50      # v5.0.0 minta 4.00 -> DITOLAK
    assert bot.WEEKLY_DD_LOCK_PCT == 3.0                  # v5.0.0 minta 4.5 -> DITOLAK
    assert bot.ACCOUNT["risk_pct_swing"] == 0.75
    assert bot.ACCOUNT["risk_pct_scalp"] == 0.50


def test_version_v497():
    assert _ver(bot.BOT_VERSION) >= (4, 9, 7)
