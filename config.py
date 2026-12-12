"""config.py — Konfigurasi terpusat pipeline kuantitatif XAUUSD.

Semua ambang EKSPLISIT dan BISA DIUJI — tidak ada konstanta ajaib.
Nilai default adalah parameter AWAL yang tunduk pada validasi walk-forward
(backtest_and_tests.py); mereka tidak pernah diubah diam-diam.
"""
from __future__ import annotations

from typing import Dict

CONFIG: Dict[str, Dict[str, float]] = {
    # ---- Rezim pasar (regime_engine.py) -------------------------------------
    "regime": {
        "hurst_trending_min": 0.55,   # H >= ini -> karakter trending
        "hurst_meanrev_max": 0.45,    # H <= ini -> karakter mean-reverting
        "atr_window": 14,             # window ATR (bar)
        "atr_expansion_z": 1.5,       # z-score ATR >= ini -> volatilitas ekspansi
        "atr_spike_z": 3.0,           # z-score ATR >= ini -> EXTREME_VOLATILITY
        "spread_cap_ratio": 2.8,      # spread > base*ini -> blokir (selaras bot.py)
        "base_spread_xau": 0.35,      # spread dasar XAU (USD) dari kontrak GLOBAL bot
        "range_band_lookback": 48,    # bar utk deteksi range (H1: 2 hari)
        "range_band_atr_mult": 6.0,   # range total < atr*ini -> konsolidasi
    },
    # ---- Strategi (strategies.py) -------------------------------------------
    "strategy": {
        "ema_fast": 20,
        "ema_slow": 50,
        "rsi_window": 14,
        "rsi_long_max": 70.0,     # RSI > ini = momentum ekstrem atas (no BUY chase)
        "rsi_short_min": 30.0,    # RSI < ini = momentum ekstrem bawah (no SELL chase)
        "pullback_touch_atr": 0.35,  # low/high menyentuh zona EMA dalam radius ini
        "pullback_lookback": 5,      # bar utk mencari sentuhan pullback
        "zscore_window": 48,         # window z-score mean reversion
        "zscore_entry": 2.0,         # |z| >= ini -> sinyal mean reversion
        "sl_atr_mult": 1.5,          # SL = entry -/+ sl_atr_mult * ATR
        "tp1_atr_mult": 1.0,         # TP1 = entry -/+ tp1_atr_mult * ATR
        "tp2_atr_mult": 2.5,         # TP2 = entry -/+ tp2_atr_mult * ATR
        "swing_lookback": 3,         # swing kausal (fractal 2*kiri + bar t)
    },
    # ---- Kuant ML (quant_ml.py) ----------------------------------------------
    "quant_ml": {
        "cusum_threshold_vol": 2.0,  # event saat |S| >= threshold * vol rolling
        "vol_window": 48,            # window volatilitas return bergulir
        "tb_pt_mult": 1.5,           # upper barrier = +pt_mult * vol_event
        "tb_sl_mult": 1.5,           # lower barrier = -sl_mult * vol_event
        "tb_vertical_bars": 12,      # vertical barrier = 12 bar H1 (bot: hold sama)
        "meta_min_samples": 100,     # KUNCI BUKTI: meta-model butuh >= 100 event OOS
        "meta_prob_threshold": 0.60, # sinyal lewat bila prob >= ini
        "ts_splits": 5,              # TimeSeriesSplit folds
        "random_state": 42,
    },
    # ---- Higiene sinyal (signal_higiene.py) ----------------------------------
    "hygiene": {
        "cooldown_bars": 6,          # min jarak bar antar sinyal per instrument+mode
        "max_signal_age_bars": 3,    # sinyal lebih tua dari ini tidak boleh dipakai
        "atr_spike_z": 3.0,          # ambang blokir volatilitas ekstrem (selaras regime)
        "spread_cap_ratio": 2.8,
    },
    # ---- Sumber harga multi-feed (multi_feed_loader.py) ---------------------
    "feeds": {
        # Offset kalibrasi terhadap MT5 broker (Headway). 0.0 = pakai raw feed.
        # Diukur via Swissquote spot (measure_calibration_offset) — di-log transparan.
        "calibration_offset_mt5": 0.0,
    },
    # ---- Harga feed vs eksekusi ----------------------------------------------
    "price": {
        "max_calibration_offset_pct": 0.5,  # cap offset kalibrasi ±0.5% (bot.py)
        "execution_tz": "UTC",
    },
    # ---- Path penyimpanan status ----------------------------------------------
    "paths": {
        "signal_store": "state/xau_quant_signals.json",
        "meta_model": "state/meta_model.json",
    },
}


def get(section: str, key: str) -> float:
    """Ambil satu nilai konfigurasi; KeyError eksplisit = konfigurasi wajib terdefinisi."""
    return CONFIG[section][key]
