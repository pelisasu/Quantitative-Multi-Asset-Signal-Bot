# AGENTS.MD — XAUUSD COMPLETE MULTI-STYLE BOT & QUANT PIPELINE SPECIFICATION

> Status implementasi: **v4.8.0** — seluruh modul spesifikasi ini TERBANGUN
> termasuk v2: `multi_feed_loader.py` (failover otomatis multi-sumber,
> validasi integritas OHLC, kalibrasi MT5 terukur),
> TERUJI, dan TERJALANKAN pada data emas asli (Binance PAXG H1, keyless).
> Produksi Telegram tetap dijaga `bot.py` (gerbang kalibrasi + lab bayangan);
> modul-modul di bawah adalah pipeline kuantitatif yang menjadi mesin bukti
> untuk kandidat baru. Detail jujur ada di `XAUUSD_BLUEPRINT.md` Bagian 5–6.

---

## 0. KONTRAK EKSEKUSI PENUH, MANDIRI & JUJUR

1. **Kerahkan Kapasitas Maksimal & Selesaikan Tuntas:** Kode Python nyata,
   modular, lengkap, langsung bisa dijalankan — bukan kerangka kosong, bukan
   komentar `TODO` pengganti logika inti, bukan ringkasan malas.
2. **Selesaikan Kendala Mandiri Tanpa Mengeluh:** Diagnosa akar penyebab error
   dan terapkan solusi teknis valid (fallback setara matematis, penanganan
   missing value yang aman, perbaikan logika), lalu uji ulang sampai tuntas.
3. **Dilarang Berbohong atau Mengarang Hasil:** Tidak ada klaim "akurat" atau
   "profitabel" tanpa bukti eksekusi kode/data aktual. Laporkan apa adanya:
   mana yang lulus, mana yang masih proksi/keterbatasan, perbaikan nyata apa
   yang dilakukan. Tidak ada konstanta ajaib yang tidak bisa diuji.

## 1. ATURAN MUTLAK BOT XAUUSD (ANTI-NGACO, ANTI-LEAKAGE, ANTI-SPAM)

1. **Hanya Bar Tertutup:** evaluasi sinyal utama hanya pada bar `close`.
2. **Anti-Look-Ahead & Anti-Leakage:** semua fitur/indikator/rolling/scaling
   kausal (data `<= t` saja); evaluasi statistik/ML wajib `TimeSeriesSplit` /
   walk-forward / OOS, bukan random shuffle.
3. **Pemisahan Harga:** `raw_feed_price`, `calibration_offset`,
   `execution_price` terpisah tegas.
4. **Higiene Sinyal:** skema lengkap (`timestamp, symbol, timeframe, regime,
   style, direction, entry_ref, stop_loss, take_profit_1, take_profit_2, atr,
   meta_probability?, signal_id`), cooldown + dedup, tahan sinyal saat
   volatilitas ekstrem / spread tidak wajar.

## 2. ALUR KERJA TERPADU (6 TAHAP)

1. **`data_pipeline.py`** — bar tertutup sampai t; pemisahan tiga harga; fitur
   kausal (ATR, EMA, swing high/low, volatilitas rolling, momentum).
2. **`regime_engine.py`** — `EXTREME_VOLATILITY` (blokir), `TREND_EXPANSION`
   (Hurst > 0.55: pullback & breakout), `RANGE_CONSOLIDATION` (Hurst < 0.45:
   mean reversion terukur), transisi 0.45–0.55 diperketat.
3. **`strategies.py`** — Scalping/Intraday (bias HTF + pullback/breakout),
   Swing/Struktur Klasik (swing, Wyckoff spring/upthrust, Ichimoku) + filter
   makro (real yield, suku bunga, inflasi, risk-on/off); arah, `entry_ref`,
   `stop_loss`, `take_profit_1`, `take_profit_2`.
4. **`quant_ml.py`** — CUSUM Filter (event sampling kausal), Triple Barrier
   Labeling (upper/lower/vertical berbasis volatilitas).
5. **`quant_ml.py`** — Meta-Labeling: model primer tentukan arah; model meta
   (RandomForest/HistGradientBoosting, TimeSeriesSplit) menilai probabilitas
   sukses dari fitur konteks `<= t`; sinyal lewat hanya jika prob >= ambang.
6. **`signal_higiene.py`** — dedup + cooldown + cek volatilitas/spread +
   paket sinyal siap alert / penyimpanan status.

## 3. SUMBER RUJUKAN VALID

- Teknikal & struktur: Babypips, StockCharts ChartSchool, Investopedia,
  TradingView Pine Script Docs.
- Makro, likuiditas & futures emas: FRED, World Gold Council, BIS, CME Group.
- Kuantitatif, ML & pustaka: QuantConnect, QuantStart, Hudson & Thames,
  arXiv q-fin, Scikit-Learn, Statsmodels, VectorBT, Backtrader, ARCH, Pandas-TA.

## 4. STRUKTUR MODUL & INSTRUKSI

1. `config.py` — konfigurasi terpusat (rezim, multiplier ATR, ambang Hurst,
   cooldown, offset harga, ambang prob meta-label, path status).
2. `data_pipeline.py` — pembersihan & validasi OHLCV bar tertutup, pemisahan
   tiga harga, fitur kausal tanpa `t+1`.
3. `regime_engine.py` — klasifikasi rezim (ATR + Hurst + volatilitas).
4. `strategies.py` — Scalping/Intraday, Swing/Struktur Klasik, integrasi makro.
5. `quant_ml.py` — CUSUM, Triple Barrier, Meta-Labeling TimeSeriesSplit.
6. `signal_higiene.py` — dedup, cooldown, cek volatilitas/spread, format alert.
7. `backtest_and_tests.py` — walk-forward/OOS + unit test otomatis
   (anti-look-ahead, cooldown/dedup, Triple Barrier tanpa intip masa depan).
8. **Laporan Hasil Jujur** — ringkasan modul, kendala + solusinya, hasil
   eksekusi aktual, langkah lanjut realistis.
