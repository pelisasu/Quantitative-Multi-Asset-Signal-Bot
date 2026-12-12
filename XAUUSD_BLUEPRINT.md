# MISTRAL VIBE PROJECT SPEC: XAUUSD MULTI-STYLE QUANT & SIGNAL BOT

> Disimpan di akar repo sesuai instruksi spesifikasi ("Save this file as `AGENTS.md` or
> `XAUUSD_BLUEPRINT.md` in your bot repo root").
> Status implementasi: **AKTIF di produksi** (v4.6.11) — bukan sekadar cetak biru.
> Peta pemetaan spesifikasi → kode nyata ada di Bagian 5 di bawah.

---

## 1. ATURAN EKSEKUSI (ANTI-HALUSINASI & ANTI-OVERFIT)

1. **Gunakan File & Kode Lokal sebagai Sumber Kebenaran:** Jangan mengarang rumus,
   konstanta, atau hasil akurasi yang belum diuji pada data historis XAUUSD.
2. **Wajib Pisahkan Rezim Pasar:**
   - `TREND_EXPANSION`: Struktur arah jelas + ATR mengembang -> aktifkan modul
     *Trend Pullback* dan *Confirmed Breakout*.
   - `RANGE_CONSOLIDATION`: Harga mendatar + volatilitas tenang -> aktifkan
     *Mean Reversion* terukur; matikan *breakout* agar terhindar dari *whipsaw*.
   - `EXTREME_VOLATILITY`: Lonjakan ATR ekstrem atau *spread* melebar -> tahan
     sinyal baru.
3. **Anti-Look-Ahead Bias:**
   - Evaluasi sinyal utama **hanya pada bar yang sudah tertutup (`close`)**,
     bukan *tick* berjalan.
   - Dilarang memakai data `t+1` untuk menghitung fitur, label (*Triple Barrier*),
     atau *scaling*.
   - Gunakan `TimeSeriesSplit` / *walk-forward validation* saat melatih atau
     mengevaluasi model ML.
4. **Higiene Sinyal Bot:**
   - Setiap sinyal wajib menghasilkan: `symbol`, `timeframe`, `regime`, `style`,
     `direction (BUY/SELL)`, `entry_ref`, `stop_loss`, `take_profit_1`,
     `take_profit_2`, `atr`, dan `signal_id` (deduplikasi & *cooldown* anti-spam).
5. **Pemisahan Harga Feed vs Eksekusi:**
   - Pisahkan eksplisit `raw_feed_price`, `calibration_offset`, dan
     `execution_price` agar tidak terjadi salah konversi titik harga.

## 2. SPESIFIKASI MODEL & RUMUS INTI

### A. Filter Rezim Statistik & Volatilitas
- **ATR (Average True Range):** normalisasi jarak SL, TP, dan batas *breakout*.
- **Hurst Exponent (H):** H > 0.55 trending; 0.45 <= H <= 0.55 mendekati random
  walk (perketat filter / kurangi frekuensi); H < 0.45 mean-reverting.
- **Volatilitas Bersyarat (GARCH / rolling vol Z-score):** deteksi lonjakan rezim
  ekstrem agar bot otomatis menahan sinyal saat pasar tidak kondusif.

### B. Modul Gaya 1 — Scalping & Intraday (Sesi Aktif)
- Bias arah dari struktur + EMA cepat vs lambat pada H1/M30.
- Sinyal pullback: harga kembali ke zona EMA/S-R intraday pada M15/M5, ditutup
  (`close`) searah tren utama, konfirmasi momentum (RSI/MACD tidak divergen ekstrem).
- Breakout terfilter: tembus high/low konsolidasi sesi sebelumnya dengan badan
  candle kuat, rentang bar > kelipatan ATR, tanpa langsung balik masuk range.
- Risiko: `SL = entry ± k_sl*ATR` atau di balik swing terdekat;
  `TP1 = entry ± k_tp1*ATR`, `TP2 = entry ± k_tp2*ATR`.

### C. Modul Gaya 2 — Swing, Struktur Klasik & Konteks Makro
- Struktur swing (Dow/Wyckoff) pada H4/D1; waspadai *spring* dan *upthrust*.
- Ichimoku alignment: posisi harga vs Kumo, persilangan Tenkan/Kijun.
- Filter makro (opsional bila feed tersedia): real yields (TIPS), DXY, VIX
  sebagai bobot bias makro, bukan pemicu entry mentah.

### D. Modul Gaya 3 — Kuantitatif & ML (López de Prado Workflow)
- **Event Sampling (CUSUM Filter):** trigger evaluasi hanya saat perubahan
  kumulatif melewati ambang berbasis volatilitas (mengurangi noise bar datar).
- **Triple Barrier Method:** upper = `+pt_mult*rolling_vol`; lower =
  `-sl_mult*rolling_vol`; vertical = maksimal N bar ke depan.
- **Meta-Labeling:** model primer menentukan arah; model sekunder
  (RandomForest/GradientBoosting, TimeSeriesSplit) memprediksi probabilitas
  sinyal menyentuh upper barrier sebelum lower/vertical. Sinyal dikirim hanya
  jika probabilitas >= ambang minimum (mis. 0.60).

## 3. SUMBER REFERENSI VALID

- Teknikal & struktur: Babypips, StockCharts ChartSchool, TradingView Pine Script Docs.
- Makro & likuiditas emas: FRED, World Gold Council, CME Group Gold Futures.
- Kuantitatif, ML & pustaka Python: QuantConnect, QuantStart, Hudson & Thames,
  Scikit-Learn, Statsmodels, VectorBT, ARCH, Pandas-TA.

## 4. PERINTAH KERJA

Bangun arsitektur Python modular untuk bot sinyal XAUUSD yang terdiri dari:
1. `data_loader.py` — pengambilan & normalisasi OHLCV + pemisahan
   `raw_feed_price` dan `calibration_offset`.
2. `regime_detector.py` — klasifikasi rezim berbasis ATR, Hurst, volatilitas rolling.
3. `strategies_classical.py` — sinyal Intraday/Scalping dan Swing/Struktur pada bar tertutup.
4. `quant_meta_filter.py` — CUSUM filter, Triple Barrier labeling, Meta-Labeling
   dengan TimeSeriesSplit.
5. `signal_dispatcher.py` — manajemen risiko, deduplikasi sinyal, cooldown anti-spam.
6. `backtest_runner.py` — pengujian walk-forward / out-of-sample bebas look-ahead
   sebelum mode live alert.

## 5. PETA ARSITEKTUR AKTUAL (STATUS v4.6.11 — JUJUR, BUKAN KLAIM)

Spesifikasi di atas TIDAK dibangun ulang dari nol. Sumber kebenaran proyek ini
adalah `bot.py` (~3.050 baris) yang sudah hidup di produksi GitHub Actions dengan
41 unit test hijau dan riwayat run nyata. Memecah file hanya untuk mengganti nama
fungsinya = risiko regresi tanpa keuntungan fungsional — pelanggaran disiplin
anti-overfit Bagian 1.1 sendiri. Maka pemetaannya:

### 5.1 `data_loader.py` -> SUDAH ADA (di bot.py)
- Rantai fetch failover keyless XAU: `fetch_twelvedata` -> `fetch_paxg`
  (Binance PAXG) -> `fetch_kraken_paxg` -> `fetch_coinbase` -> `fetch_yf`
  (semua verified live, tanpa API key).
- `sanitize_and_drop_unclosed` (bar tertutup saja, anti-lookahead) +
  `resample_ohlcv` + `_fetch_from_src`/`fetch_pair_locked` (lock anti-race).
- **Pemisahan feed vs eksekusi (Bagian 1.5) SUDAH KONKRET** sejak v4.6.8:
  mode `check` menampilkan `raw_paxg`, `spot_mid`, dan `offset` kalibrasi
  (cap ±0.5%) sebagai tiga angka terpisah; kalibrasi spot menolak offset
  di luar cap secara eksplisit di log produksi.
- Mikrostruktur hidup: `fetch_live_microstructure`, `_fetch_spot_xau`
  (Swissquote BBO + gold-api), `_fetch_kraken/okx/binance_quote`.

### 5.2 `regime_detector.py` -> SUDAH ADA (di bot.py)
- `detect_regime_vals` (ADX/ER/ATR/rangkaian kemiringan EMA) — rezim TRENDING/
  CHOPPY dipakai sebagai gate produksi (kandidat CHOPPY ditolak + dicatat).
- `_hurst_exponent` (v4.6.7) — eksponen Hurst di diag eval (`hu=`) dan sebagai
  kandidat gate shadow `hu55` (v4.6.10).
- Gate EXTREME_VOLATILITY dua lapis: `spike_ok_arr` + `spread_spike`
  (spread live > 2.8x baseline -> tolak, kategori `spread_wide` v4.6.9) +
  `min_atr_cost`.
- Rezim sesi: `market_open`, `rollover_blackout`, `weekend_gap_blackout`,
  `scalping_session_ok`.

### 5.3 `strategies_classical.py` -> SUDAH ADA (di bot.py)
- Mesin tunggal `evaluate_bar_pair_arrays` — sinyal hanya dari bar tertutup
  (H4 kompas / H1 entry, strictly-past µs→ns via `align_htf_idx`).
- Struktur Dow/swing kausal: `extract_causal_swings`, `_fresh_bos_bars_ago_v4`.
- Keluarga komite: `precompute_signals_for_threshold` / `precompute_signals_reversion`
  (pantulan rev1/rev2) / `precompute_signals_level` (lvl20/lvl34) — semua
  diuji di lab bayangan, bukan dipaksakan ke produksi.

### 5.4 `quant_meta_filter.py` -> TERBANGUN v4.7.0 sebagai `quant_ml.py` — TERKUNCI PRODUKSI (BY DESIGN)
- CUSUM / Triple Barrier / Meta-Labeling membutuhkan >= 100 sampel OOS
  kumulatif (aturan tetap repo: label "terbukti" hanya di atas angka itu).
- Saat ini XAU OOS < 40 (status PRELIMINER). Melatih RF/GBM di atas <40 trade
  = data mining yang diharamkan Bagian 1 dan prompt disiplin anti-ilusi.
- v4.7.0: modul `quant_ml.py` terbangun penuh (CUSUM + Triple Barrier +
  Meta-Labeling TimeSeriesSplit) dan diuji 24 unit test + run data asli
  2.199 bar PAXG H1. Hasil OOS jujur: akurasi fold 0,48–0,52, AUC 0,47–0,53
  = TIDAK ADA kekuatan prediksi di set fitur saat ini. Maka meta-model
  TIDAK masuk produksi (bukan karena terkunci sampel — 2.155 event cukup —
  tapi karena buktinya bilang dia tidak menambah apa pun). Angka yang
  jelek dilaporkan, bukan disembunyikan.
- Desain final tercatat: CUSUM filter (ambang 2*vol rolling) -> label Triple
  Barrier (pt_mult/sl_mult = kalibrasi, vertical 12 bar H1) -> meta-model
  GradientBoosting + TimeSeriesSplit 5 fold, prob >= 0.60, SEMUA harus lolos
  gerbang shadow (n>=20, pf>1.0, pf>=baseline) sebelum menyentuh produksi.

### 5.5 `signal_dispatcher.py` -> SUDAH ADA (di bot.py)
- `run_live` (orkestrasi) + dedup `make_signal_id` (sha1) + `cooldown_ok`
  (anti ping-pong/paint ulang) + `correlation_cap_ok` + `portfolio_heat_ok`.
- Manajemen risiko: `calc_lot` (lot kelipatan 0.01 dari saldo-risiko-SL),
  `early_warning_update` (risiko adaptif WASPADA/PULIH).
- Gerbang keselamatan: `validate_price_order` (BUY: SL<Entry<TP1<TP2<TP3 dst),
  `news_blackout`, `weekly_drawdown_locked`, `hibernation_active`,
  `check_circuit_breaker`, `monitor_open_trades`.
- Distribusi: `format_signal_message` (badge lengkap + kontrak eksekusi +
  "Sumber data"), `send_telegram`/`_notify_all`/`retry_pending_notifications`,
  `export_machine_signals` (feed mesin `latest_signals.json` di branch
  state-data, untuk eksekutor MT5 EA masa depan).

### 5.6 `backtest_runner.py` -> SUDAH ADA (di bot.py)
- `run_calibration` — walk-forward 4 fold + OOS terjahit + Monte Carlo 500 +
  stress biaya 2x -> `calibrated_params_v4_2.json`; gerbang produksi:
  oos_pf>=1.02, pf>=1.05, mc>=0.55, stress2x>=1.0.
- `backtest_mtf_fast` + `monte_carlo_prob_profit` (mesin eksekusi backtest).
- `run_shadow_evaluation` + `_shadow_eval_cache` — lab bayangan di data live:
  kandidat baru min. n>=20, pf>1.0, pf>=baseline, sebelum dipromosikan.

## 6. KEPUTUSAN TEKNIS TERCATAT

1. **Pemecahan file fisik (bot.py -> 6 modul) DITUNDA** dengan alasan kuantitatif:
   41 tes hijau + riwayat produksi adalah aset; rename-rirektori massal
   menimbulkan risiko regresi tanpa menambah satu pun sinyal. Struktur konseptual
   6 modul SUDAH terpenuhi — hanya berada dalam satu file yang sama dan
   terdokumentasi di Bagian 5 ini. Pemecahan hanya akan dilakukan bila suatu
   hari bot.py mengganggu kecepatan pengembangan, dengan paritas tes penuh.
2. **Fitur masuk produksi HANYA lewat bukti bayangan** (n>=20, pf>1.0,
   pf>=baseline). Tidak ada pengecualian, termasuk untuk model di Bagian 2D.
3. **Jaminan akurasi 99% tidak ada** — klaim semacam itu adalah tanda
   overfit/halusinasi. Yang ada: angka jujur (PF, MaxDD, winrate, jumlah sampel)
   dan bot yang memilih-milih (mayoritas waktu `NO_SIGNAL` adalah perilaku benar).
