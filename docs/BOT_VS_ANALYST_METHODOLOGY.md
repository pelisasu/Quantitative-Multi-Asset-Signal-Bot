# 📘 Peta Lengkap Metodologi: BOT UTAMA vs OP PRIBADI (Revo Analyst)

> Dokumen resmi (v4.9.2 / ra1.1.0) — disusun langsung dari kode asli `bot.py` dan
> `revo_analyst.py`, bukan dari ingatan. Semua angka di bawah adalah angka nyata
> yang berjalan di produksi.

---

## BAGIAN 1 — BOT UTAMA (sinyal resmi terkalibrasi)

### 1.1 Data & Sumber (keyless, multi-failover)
- XAUUSD: TwelveData → Binance PAXG → Kraken PAXG → Coinbase PAXG → Yahoo GC=F / XAUUSD=X
  (dikalibrasi offset spot Swissquote; hanya bar tertutup; buang bar jalan).
- Bot memakai 2 gaya produksi: **SCALPING** (HTF 1h → eksekusi 15m) dan **SWING** (HTF 4h → eksekusi 1h).

### 1.2 Indikator yang dihitung (semuanya kausal, anti look-ahead)
| Indikator | Parameter | Fungsi |
|---|---|---|
| EMA | 20 / 50 / 200 | arah tren & penentu HTF trend (+1/−1) |
| ATR | 14 (Wilder) | ukuran volatilitas → SL, TP, filter ruang gerak |
| RSI | 14 | kejenuhan; gerbang 30–70 (tidak beli >70, jual <30) |
| ADX/DI+DI− | 14 | kekuatan tren; ADX<18 = tolak; ADX turun = tolak |
| Efficiency Ratio | 20 bar | kualitas arah (deteksi choppy) |
| ATR percentile rank | rolling 100 | konteks volatilitas sekarang vs 100 bar terakhir |
| VWAP + VWAP Z-score | rolling 24 | nilai wajar intraday; |z|>2.2 = tolak (terlalu jauh) |
| Squeeze ratio | BB(20,4σ) / KC(3×ATR) | deteksi kompresi volatilitas (peluru) |
| MAD Z-score | 20 bar | outlier statistik harga; |z|>3 = tolak |
| Hurst Exponent | 300 bar | karakter persistensi; H<0.44 = tolak sebagai fakeout |
| Volume ratio | vs rata-rata | konfirmasi volume (breakout butuh vol ≥1.25×) |
| Slope EMA20 | diff(5) | kecepatan momentum jangka pendek |

### 1.3 Deteksi struktur pasar
- **Regime engine**: TREND / CHOPPY / UNKNOWN — gabungan ADX + Efficiency Ratio + ATR
  rank + posisi EMA20/EMA50. CHOPPY = skip total (jujur: pasar tanpa arah tidak diperdagangkan).
- **BOS (Break of Structure)**: swing high/low lookback 3, harus fresh ≤12 bar.
- **Breakout** (Donchian 20) dan **Pullback** ke zona EMA20–EMA50 dengan syarat candle
  (close position, body ratio, rasio wick ≤0.38).
- **Order Block (HTF)**: candle lawan arah diikuti pergerakan balik ≥0.8×ATR yang tidak
  tertembus balik — kausal, tanpa lookahead.
- **Liquidity Sweep + Reclaim (LTF)**: wick menembus low/high 10 bar lalu close balik
  kuat (close position ≥0.65 / ≤0.35).

### 1.4 Sistem skor (committee internal, ambang sinyal = 70)
Skor BUY/SELL dijumlahkan berlapis (maks ~100):
- Arah HTF (EMA50) : +18/8 · Struktur EMA200 : +18/10/0
- Trigger setup (breakout/pullback/OB-sweep) : +24
- BOS fresh ≤6 bar : +10, ≤12 bar : +6
- DI+ vs DI− : +12 (TREND) / +6 (lain)
- Posisi vs EMA20 + slope : +8
- VWAP sisi benar dgn z aman : +5
- Volume konfirmasi ≥1.25× : +5
- Slope makro EMA50 HTF (proksi D1) : +5 / penalti −6
- Konfluensi OB/sweep + trigger : +6
- **Filter lintas-aset**: momentum DXY 1h utk XAUUSD, momentum BTC 1h sebagai konfluensi
  ETHUSD (penalti bila lawan arah).

### 1.5 Komite strategi (shadow/calibrasi, nama konsep)
- **"pantulan" (Mean Reversion)**: rev1 (RSI 68/32, z≥2.2) & rev2 (RSI 65/35, z≥2.0) —
  fade ekstrem kembali ke rata-rata.
- **"level" (Breakout Level)**: Donchian 20 & 34 — tembus channel.
- **Kandidat shadow aktif**: th70 (skor 74), tp60 (TP 6R), sl26 (SL 2.6 ATR), hu55 (Hurst≥0.55), rydn.
- Semua kandidat WAJIB lolos: walk-forward 4 fold, OOS n≥20, PF>OOS, Monte Carlo
  (prob profit ≥55%), stress2x (biaya 2×) — kalau gagal → instrumen DISABLED (jujur).

### 1.6 Kalibrasi otomatis
- Rolling 90 hari: kalibrasi per instrumen/gaya; ambang skor & parameter adaptif.
- ML meta-labeling (Triple Barrier + CUSUM) → **TERKUNCI TIDAK LAYAK** (AUC ~0.5 =
  setara lempar koin, setelah 3 iterasi jujur dinyatakan gagal — tidak dipaksa).

### 1.7 Manajemen risiko (rem-rem)
- Lot = saldo × risiko% ÷ jarak SL (floor ke 0.01; overshoot >1.5× anggaran → TOLAK jujur).
- Risiko: scalping 0.5%, swing 0.75% (saldo riil $1.853.10 terverifikasi).
- SL = 1.8–2.2 ATR; TP = 1.8/3.0/4.2 ATR (scalping) & 2.2/4.0/5.5 ATR (swing);
  mode manual MT5: 1 posisi penuh, 1 SL + 1 TP2 (tanpa partial/trail).
- Cooldown 60–240 menit setelah trade/flip; weekly drawdown lock −3%; kill-switch DD −30% backtest;
  news gate USD (blackout rilis berdampak tinggi, fail-open + opsi fail-closed);
  blackout rollover 16:55–18:05 NY; weekend gap blackout; filter sesi scalping.
- Biaya jujur per instrumen: spread, slippage, fee — masuk semua backtest & audit.

---

## BAGIAN 2 — OP PRIBADI (Revo Analyst ra1.1.0, jalur independen)

> Sengaja DIBEDAKAN dari bot: lensa berbeda, tidak saling menunggu, berlabel
> "BUKAN sinyal kalibrasi bot". Data: D1 → H4 → H1 (hanya bar tertutup).

### 2.1 Indikator
| Indikator | TF | Fungsi |
|---|---|---|
| EMA 50/200 + slope | D1 | bias arah besar (BULL/BEAR/RANGE) |
| RSI 14 (dgn fix tren murni) | H1 | momentum; ekstrem satu arah = maksimum |
| MACD histogram (12/26/9) | H1 | konfirmasi arah momentum |
| ATR 14 | H1 | SL adaptif + jarak TP minimal 3× spread |

### 2.2 Struktur & likuiditas (konsep Smart Money)
- **Swing points** fraktal k=2 di H1 → **Equal Highs / Equal Lows** (klaster toleransi
  0.15%, ≥2 sentuhan) = likuiditas mengendap.
- **Deteksi Sweep**: wick menembus equal-level lalu candle close KEMBALI ke dalam —
  pemicu utama (sweep EQH → SELL; sweep EQL → BUY).
- **Zona Fibonacci** 38.2%–61.8% dari leg impuls H1 terakhir — harga di zona = setup.

### 2.3 Sesi & skor (0–100)
- Sesi: Asia / London / NY / Overlap; off-peak = penalti −10.
- Skor: bias D1 searah +30, momentum H1 searah +25, sweep +25, di zona fib +15,
  sesi likuid +10, R:R≥1.5 +10 (R:R<1.5 penalti −15).

### 2.4 Keputusan (jujur & konservatif)
- **OP** : skor ≥65 DAN R:R ≥1.5 → kirim notif "BUY/SELL sekarang, harga, SL, TP, alasan".
- **TUNGGU** : skor 45–64 → tidak disenden (anti-spam).
- **DIAM** : skor <45 → tanpa pesan (briefing hanya jam 07:00 & 12:00 UTC).
- Anti-duplikat: dedup 4 jam per arah; state persist ke branch `state-data`.

### 2.5 Jurnal pembanding (ra1.1.0)
- Setiap OP dicatat ke `analyst_journal.jsonl`: waktu, arah, entry, SL, TP, R:R, skor, sesi.
- Evaluasi konservatif: bar yang menyentuh SL dan TP di candle sama → **SL dinyatakan duluan**;
  bar entry sendiri dikecualikan (tanpa lookahead); timeout 48 jam.
- Statistik (n, TP/SL/timeout, ΣR, rata-rata R) tampil di pesan → bisa dijawab dengan
  ANGKA "mana yang jitu: bot atau analisa pribadi".

---

## BAGIAN 3 — PERBEDAAN INTI (kenapa dua-duanya berguna)

| Aspek | BOT UTAMA | OP PRIBADI (Analyst) |
|---|---|---|
| Kalibrasi | Walk-forward + Monte Carlo + OOS n≥20 | Belum terkalibrasi (jurnal mengumpulkan bukti) |
| Gaya mesin | Momentum/trend + breakout/pullback/OB | Smart Money: sweep likuiditas + retracement fib |
| Data | Multi-failover, multi-TF (1h/4h + 15m/1h) | D1/H4/H1 langsung |
| Frekuensi | 5 slot cron/jam + event-driven | 2× per jam (:13, :43) |
| Keputusan | Skor ≥70 + lolos semua rem | Skor ≥65 + R:R ≥1.5 |
| Status | TERVERIFIKASI produksi | PRELIMINER — pendapat kedua berlabel jujur |

## BAGIAN 4 — ATURAN KEBENARAN YANG MENGIKAT KEDUANYA
1. Tidak pernah menjanjikan akurasi (permintaan 95%/99% dijawab jujur permanen).
2. Hanya bar tertutup — tidak ada lookahead di kedua mesin.
3. Strategi gagal dinyatakan GAGAL (contoh nyata: SCALPING OOS PF=0.56 → di-vonis GAGAL;
   ML meta AUC~0.5 → TERKUNCI).
4. LLM/AI bahasa tidak boleh di jalur sinyal (non-deterministik, tak bisa di-backtest).
5. Setiap wawasan baru lewat lantai: docs/ → strategy/ → tests/ → shadow → produksi.
