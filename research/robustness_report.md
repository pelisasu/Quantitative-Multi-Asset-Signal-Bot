# Laporan Ketahanan Mesin (RN-082) — biaya dasar 0.15R/trade


### dual_macd_m5  fast=(6, 17) slow=(12, 26) cool=6 minSpread=0.1
**A. Sensitivitas biaya**
| Biaya | n | WR% | SumR | PF | maxDD R |
|---|---|---|---|---|---|
| biaya 0.10R | 71 | 46.5 | 22.45 | 1.35 | -19.27 |
| biaya 0.15R | 71 | 46.5 | 18.9 | 1.28 | -20.17 |
| biaya 0.20R | 71 | 46.5 | 15.35 | 1.22 | -21.07 |
| biaya 0.30R | 71 | 46.5 | 8.25 | 1.11 | -23.25 |
**B. Geser titik OOS**
| Segmen | n | SumR | PF |
|---|---|---|---|
| OOS 30% | 18 | 1.7 | 1.1 |
| OOS 40% | 24 | 3.01 | 1.13 |
| OOS 50% | 33 | -3.22 | 0.91 |
**C. Tetangga span fast (±2, slow tetap)**: 4/25 kombinasi positif (n>=10)
- default (6, 17) -> SumR 18.9 | tetangga terbaik (6, 17) -> SumR 18.9 (n=71)

### dual_macd_m5_fib  fast=(5, 13) slow=(13, 34) cool=6 minSpread=0.1
**A. Sensitivitas biaya**
| Biaya | n | WR% | SumR | PF | maxDD R |
|---|---|---|---|---|---|
| biaya 0.10R | 83 | 67.5 | 100.92 | 2.72 | -25.6 |
| biaya 0.15R | 83 | 67.5 | 96.77 | 2.61 | -25.95 |
| biaya 0.20R | 83 | 67.5 | 92.62 | 2.51 | -26.3 |
| biaya 0.30R | 83 | 67.5 | 84.32 | 2.32 | -27.0 |
**B. Geser titik OOS**
| Segmen | n | SumR | PF |
|---|---|---|---|
| OOS 30% | 23 | 41.0 | 4.31 |
| OOS 40% | 33 | 51.77 | 4.5 |
| OOS 50% | 46 | 75.16 | 5.26 |
**C. Tetangga span fast (±2, slow tetap)**: 11/25 kombinasi positif (n>=10)
- default (5, 13) -> SumR 96.77 | tetangga terbaik (5, 13) -> SumR 96.77 (n=83)

### dual_macd_m15  fast=(8, 21) slow=(19, 39) cool=3 minSpread=0.08
**A. Sensitivitas biaya**
| Biaya | n | WR% | SumR | PF | maxDD R |
|---|---|---|---|---|---|
| biaya 0.10R | 24 | 37.5 | -3.91 | 0.85 | -11.03 |
| biaya 0.15R | 24 | 37.5 | -5.11 | 0.81 | -11.28 |
| biaya 0.20R | 24 | 37.5 | -6.31 | 0.78 | -11.58 |
| biaya 0.30R | 24 | 37.5 | -8.71 | 0.71 | -13.18 |
**B. Geser titik OOS**
| Segmen | n | SumR | PF |
|---|---|---|---|
| OOS 30% | 5 | 1.41 | 1.31 |
| OOS 40% | 9 | 1.76 | 1.16 |
| OOS 50% | 12 | -3.42 | 0.78 |
**C. Tetangga span fast (±2, slow tetap)**: 6/25 kombinasi positif (n>=10)
- default (8, 21) -> SumR -5.11 | tetangga terbaik (7, 20) -> SumR 12.1 (n=41)

### meanrev
**A. Sensitivitas biaya**
| Biaya | n | WR% | SumR | PF | maxDD R |
|---|---|---|---|---|---|
| biaya 0.10R | 47 | 44.7 | 8.68 | 1.3 | -6.6 |
| biaya 0.15R | 47 | 44.7 | 6.33 | 1.21 | -6.9 |
| biaya 0.20R | 47 | 44.7 | 3.98 | 1.13 | -7.2 |
| biaya 0.30R | 47 | 44.7 | -0.72 | 0.98 | -7.8 |
**B. Geser titik OOS** (300 bar pre-roll)
| Segmen | n | SumR | PF |
|---|---|---|---|
| OOS 30% | 22 | 0.57 | 1.04 |
| OOS 40% | 26 | 4.6 | 1.29 |
| OOS 50% | 30 | 5.75 | 1.31 |

### breakout
**A. Sensitivitas biaya**
| Biaya | n | WR% | SumR | PF | maxDD R |
|---|---|---|---|---|---|
| biaya 0.10R | 32 | 46.9 | 9.8 | 1.52 | -4.7 |
| biaya 0.15R | 32 | 46.9 | 8.2 | 1.42 | -5.05 |
| biaya 0.20R | 32 | 46.9 | 6.6 | 1.32 | -5.4 |
| biaya 0.30R | 32 | 46.9 | 3.4 | 1.15 | -6.1 |
**B. Geser titik OOS** (300 bar pre-roll)
| Segmen | n | SumR | PF |
|---|---|---|---|
| OOS 30% | 11 | 5.35 | 1.93 |
| OOS 40% | 17 | 7.45 | 1.81 |
| OOS 50% | 18 | 9.3 | 2.01 |

### turtle (1d)
**A. Sensitivitas biaya**
| Biaya | n | WR% | SumR | PF | maxDD R |
|---|---|---|---|---|---|
| biaya 0.10R | 13 | 46.2 | 3.7 | 1.48 | -2.2 |
| biaya 0.15R | 13 | 46.2 | 3.05 | 1.38 | -2.3 |
| biaya 0.20R | 13 | 46.2 | 2.4 | 1.29 | -2.4 |
| biaya 0.30R | 13 | 46.2 | 1.1 | 1.12 | -2.6 |

## Addendum RN-082 — Komite 4 Otak & Validasi Kandidat M15

Review independen (Gemini flash-latest, Groq gpt-oss-120b, NVIDIA nemotron-3-ultra;
OpenRouter free balik kosong) konsisten: jangan adopsi kandidat M15 sebelum lulus
(1) plateau, (2) stress biaya, (3) walk-forward bergulir. Hasil eksekusi ketiganya:

| Uji | (7,20)/(19,39) | (6,23)/(19,39) |
|---|---|---|
| Plateau (8 tetangga ±1, IS>0 & OOS>0) | 0/8 SEHAT — GUGUR | 0/8 SEHAT — GUGUR |
| Stress biaya | selamat s/d 0.40R (+1.85R) | mati di 0.30R (−6.3R) |
| Rolling WF 30d/10d ×7 | 4/7 positif, +2.7R | 4/7 positif, +32.1R |

**Keputusan (sesuai kriteria komite): TIDAK ADA perubahan angka mesin.**
Kedua kandidat = puncak sempit (overfit). dual_macd_m15 Appel (8,21) tetap rugi
(−5.1R) tapi perubahan dilarang bukti; perannya tetap pembanding, bukan sinyal live.
Champion terkonfirmasi: dual_macd_m5_fib (plateau 11/25, positif semua biaya & OOS).

## Addendum RN-089 — Siklus Sempurna Semua Mesin (2026-12-20)

Data segar yfinance GC=F: M5 13.319 bar (60d), M15 4.452 bar (resample), 1D 502 bar (2y).
Baseline reproduksi: fib (5,13) +96.78R PF 2.63 (konsisten RN-082); breakout +10.5R PF 1.61;
meanrev +1.72R PF 1.06; turtle +3.05R PF 1.38; m15 Appel tetap rugi (pembanding).

| Mesin | Temuan grid/validasi | Putusan |
|---|---|---|
| dual_macd_m5_fib | champion terkonfirmasi ulang, replay identik laporan | TIDAK DIUBAH |
| dual_macd_m5 (6,17) | sehat, di bawah fib | TIDAK DIUBAH |
| dual_macd_m15 Appel | rugi; kandidat (7,20)/(6,23) sudah digugurkan RN-082 (plateau 0/8); WF multi-tahun butuh data M15 >60d (tidak tersedia via yfinance) | TIDAK DIUBAH (pembanding) |
| breakout | default (0.5, 1.2, 2.0, EMA200) = terbaik di grid: OOS +10.2R n=12 PF 3.22 | TIDAK DIUBAH |
| turtle 1d | positif tapi n=13 terlalu tipis utk tuning | TIDAK DIUBAH |
| meanrev | rsi2_max 15→20 lulus semua gerbang (bukti di bawah) | **ADOPSI** |

### Bukti adopsi meanrev rsi2_max 15→20 (biaya dasar 0.15R)
- Stress biaya (full sample): kandidat +4.60R @0.15R, +2.05R @0.20R, mati @0.30R (−3.05R);
  default +1.73R @0.15R, mati @0.20R (−0.57R). Kandidat unggul di SEMUA level biaya.
- Plateau rsi2 (z=2.2, block=2.5, tp=3.0): 10→+2.87 | 12.5→−0.57 | 15→+1.73 | 17.5→+1.73 |
  20→+4.60 | 22.5→+5.18 | 25→+5.18. Tetangga ±1 (17.5, 22.5) positif — bukan puncak sempit.
- IS/OOS 60/40 (tune_weak): kandidat OOS +4.03R (n=29); default OOS di bawahnya.
- Walk-forward bergulir 30d/10d: kandidat 3/3 fold positif (+11.51R total) vs default 2/3 (+5.75R).
- Keberatan komite dicatat: n=51 masih kecil, edge tipis (expectancy +0.09R), mati di biaya 0.30R —
  mesin tetap pembanding, bukan sinyal live; sampel live terus dikumpulkan.
- Perubahan: `RSI2_BUY_MAX` 15.0→20.0 (compare_bot.py, dua sisi simetris). SL/entry/gate tak disentuh.

## Addendum RN-091 — Harness Replay Revo & Penguatan Notifikasi (2026-12-20)

### Temuan forensik (penyebab jurnal/state kosong)
- Log run Revo: SEMUA pesan WAIT gagal terkirim (HTTP 400) — alasan dinamis
  "R:R 0.04 < 1.5" memuat '<' mentah yang menolak parser HTML Telegram.
  RN-090 memperbaikinya (escape + tes regresi).
- Cron GitHub memang sering skip (±3/hari dari 96 slot) — sudah ditambal
  piggyback keep-alive bot utama (dispatch bila umur run terakhir >40 menit).

### Replay taktik Revo (research/replay_revo.py, permanen)
Data GC=F H1 400d (7.539 bar; replay 3.602 bar setelah warmup D1≥210; IS/OOS 60/40;
biaya dasar 0.10R; gate rollover+weekend diterapkan; gate berita tak bisa direplay).
- Revo sangat selektif: 5 sinyal OP mentah / 165 WAIT / 158 NONE-berarah.
- SCORE_OP: 55 → OOS +6.79R (n=5) | 65 (default) → +2.38R (n=4) | 75 → 0 sinyal.
  n terlalu kecil utk adopsi (satu trade mengubah selisih) — TIDAK ADA perubahan
  ambang; kriteria n≥20 live ATAU replay cukup belum terpenuhi utk varian.
- MIN_RR 1.5 vs 2.0 identik (tidak ada setup di pita RR 1.5-2.0).
- Stress biaya OOS default: selamat s/d 0.30R (+1.58R).

### Penguatan rekayasa (bukan angka strategi)
- notify.py: fallback otomatis teks polos bila HTML ditolak Telegram + log
  deskripsi error (tanpa token) — notif hampir mustahil hilang karena format.
- revo_analyst.py ra1.2.3: jurnal OP tercatat SEKALI per dedup-key walau kirim
  Telegram gagal (state last_journalled_key terpisah dari last_key pengiriman).
- Putusan: parameter taktik Revo TIDAK DIUBAH (bukti belum cukup); infrastruktur
  diperkuat. Replay diulang tiap siklus — sampel tumbuh otomatis.

## Addendum RN-092 — Audit Forensik Ulang (2026-12-20)

1. Kesehatan pipeline: signal_bot/bot_audit/compare/revo/sirine/fund1 SEMUA hijau.
   TEMUAN: weekly_digest.yml TIDAK PERNAH jalan sejak RN-049 (0 run; cron mingguan
   di-drop scheduler — pola RN-044; piggyback lama hanya menjaga 4 workflow).
   PERBAIKAN: weekly_digest.yml:604800 masuk piggyback keep-alive signal_bot.
2. Gerbang anti-halusinasi dgn data segar (GC=F 15m 4.452 bar, 130 trade = SUFFICIENT):
   status FAILED secara jujur — expectancy keseluruhan −0.143R (PF 0.78),
   OOS +0.046R (< ambang 0.05R), MC P95 DD 31.3% (> 18%), ruin 43%, WF positif 33%.
   Artinya: jalur 15m bot TIDAK layak produksi utk saat ini. Konsisten dgn sejarah
   (dual_macd_m15 Appel rugi −5.1R; kandidat M15 overfit digugurkan RN-082).
   TIDAK ADA angka yang diubah tanpa bukti penuh; jalur M5 champion (fib)
   tetap terkonfirmasi terpisah (+96.8R, plateau 11/25). Tindak lanjut: jalur
   15m diperlakukan penelitian, bukan dasar OP.
3. Self-review diff RN-089..091: kontrak non-fatal notify terjaga (HTTPError
   ditangkap sebelum keluar send_telegram; fallback polos non-raise); jurnal
   dedup key terpisah dari dedup kirim (tanpa duplikasi dalam bucket 4 jam).
4. Revo bias-check: swing/fib/sweep semuanya dari bar TERTUTUP (konfirmasi fractal
   k=2 butuh bar berikutnya — sudah lewat saat analisa); tanpa lookahead.
   Catatan jujur: resolve jurnal dibatasi jendela 300 bar H1 — entri >12.5 hari
   resolve sbg TIMEOUT (konservatif).
5. replay_revo.py: dead code dihapus; hasil replay identik (5 OP / 165 WAIT).

## Addendum RN-093 — Mesin Kandidat Insinyur: GUGUR, Tidak Diadopsi (2026-12-20)

Permintaan pemilik: mesin pembanding murni karya insinyur dgn metode yang belum
ada di repo. Kandidat: **pullback_trend_h1** — gerbang rezim ADX/DMI Wilder (belum
ada di repo), entry pullback ke EMA21 searah tren EMA200, dua varian exit diuji.

Data: GC=F H1 400d (4.283 bar efektif setelah warmup EMA200), IS/OOS 60/40,
biaya dasar 0.10R, satu posisi, tanpa lookahead.

| Percobaan | Desain exit | Hasil OOS | Plateau | WF bergulir | Putusan |
|---|---|---|---|---|---|
| #1 | chandelier trailing 3xATR | −9.35R (n=42, WR 23.8%) | 0/10 tetangga sehat | 4/10, −36.1R | GUGUR |
| #2 | TP 2R tetap + SL 2xATR | −15.74R (n=43, WR 25.6%) | 0/10 tetangga sehat | 2/10, −54.3R | GUGUR |

Kesimpulan komite: ide insinyur TIDAK mengalahkan mesin yang ada. Dua percobaan
desain diungkap open-book (bukan grid-fishing); setelah dua gugur beruntun,
pencarian DIHENTIKAN — melanjutkan = pabrik overfit. Harness tetap tersimpan
(research/replay_pullback.py) dan bisa diuji ulang saat data memanjang.
Champion tetap dual_macd_m5_fib. Pelajaran: ADX-regime + pullback belum punya
edge pada GC=F periode ini; bukti negatif juga ilmu.

### Sisi yang jadi: rekap akhir pekan semua mesin (RN-093)
- weekly_digest.py: rekap per mesin pebanding (7 hari + akumulasi sepanjang umur)
  + jurnal OP Revo Analyst (n/TP/SL/timeout/ΣR) — sebelumnya hanya total gabungan.
- workflow weekly_digest.yml: kini menarik analyst_journal.jsonl dari state-data.
- Pemicu digest mingguan diperbaiki RN-092 (piggyback) — Minggu ini pertama kalinya
  rekap lengkap semua mesin terkirim ke Telegram pemilik.

## Addendum RN-094 — Mesin TSMOM H4 (SWING3) LULUS Semua Gerbang, Diadopsi sebagai Pembanding (2026-12-20)

Setelah pullback_trend_h1 gugur (RN-093), kandidat berikutnya dari keluarga metode
yang belum ada di repo: **Time-Series Momentum (TSMOM)** — tren harga absolut vs
dirinya sendiri, bukan crossover dua MACD/EMA. Sinyal: momentum 30 bar-H4 berubah
tanda → ikuti arah barunya; exit HANYA saat momentum berbalik lagi (dual-MACD murni
style, tanpa SL/TP tetap). Mesin paling sederhana & paling tua di literatur akademik
(Moskowitz-Ooi-Pedersen 2012), belum ada di repo.

Data: GC=F H1 400d (5.335 bar H1 → 1.320 bar H4), IS/OOS 60/40, biaya dasar 0.10R,
satu posisi, tanpa lookahead. Lookback dipilih dgn gerbang penuh (bukan grid-fishing
— satu parameter, plateau wajib sehat).

| Gerbang | Hasil | Status |
|---|---|---|
| IS (240d) | +39.52R | LULUS |
| OOS (160d) | +14.75R (n=125, PF 1.72) | LULUS |
| Plateau lookback 27–36 | tetangga 27 & 33 positif dua-duanya | LULUS |
| Stress biaya 0.10→0.40R | masih +17.13R di 0.40R | LULUS |
| Walk-forward 19 fold | 16/19 positif, Σ +87.66R | LULUS |

Putusan komite: diadopsi sebagai **mesin pembanding ke-8 (SWING3)** di compare_bot.py,
murni eksperimen — BUKAN sinyal live. Adopsi penuh butuh n≥20 sampel live (aturan tetap).
Champion tetap dual_macd_m5_fib. Catatan jujur: lookback 30 dipilih dari grid ±1;
hasil replay bukan jaminan live; monitoring via rekap akhir pekan (RN-093).

## Addendum RN-095 — Korelasi Drawdown Antar-Mesin: MESIN BERAGAM, PORTOFOLIO SEHAT (2026-12-20)

Pertanyaan pemilik: bila semua mesin rugi bersamaan di kondisi pasar yang sama,
rekap bagus per-mesin bisa menipu. Alat baru: research/drawdown_correlation.py —
mereplay 6 mesin di JENDELA SAMA (data M5 60d, 2026-10-11..12-18, biaya 0.10R),
lalu mengukur korelasi R-harian dan drawdown. Turtle 1d tidak ikut (butuh EMA200
harian = 200+ hari; jendela M5 hanya 60d) — diulang saat data memanjang.

| Temuan | Angka | Arti |
|---|---|---|
| Korelasi R-harian rata-rata | +0.04 (15 pasangan) | Mesin benar-benar berbeda, bukan kembaran |
| Korelasi tertinggi | +0.25 (dual_macd_m5 × meanrev) | Masih rendah; aman |
| Korelasi terendah | −0.23 (fib × m15) | Ada mesin yang saling menopang |
| maxDD portofolio bobot 1/6 | −2.68R | vs rata-rata individual −10.33R → diversifikasi ≈ 4× lebih dangkal |
| Hari rugi bersamaan tertinggi | 71% (m5 × SWING3) | TSMOM jendela pendek ikut arah M5 |

Catatan jujur:
- Jendela 69 hari = PRELIMINER. Ulangi tiap data memanjang.
- SWING3_tsmom di jendela 60d: ΣR −1.25R (n=14, WR 0%) — hasil 400d (RN-094)
  TIDAK terulang di jendela pendek. Bukti gerbang tetap dari 400d; ini alasan
  kenapa SWING3 = eksperimen pembanding, bukan sinyal live.
- Kesimpulan: struktur portofolio SEHAT — kerugian tidak menumpuk di mesin yang
  sama; DD portofolio jauh lebih dangkal daripada mesin tunggal.

## Addendum RN-096 — Data Multi-Tahun (Dukascopy) & Putusan Komite: BEBERAPA ANGKA LAMA TIDAK TERULANG (2026-12-20)

Yahoo membatasi 15m/5m = 60 hari & 1h = 730 hari. Solusi: Dukascopy XAUUSD spot
candle 1-menit gratis, 2 tahun penuh (2025-01-01..2026-12-18, 712 hari, 68.352
bar 15m / 205.056 bar 5m / 4.272 bar H4, tanpa NA). Alat permanen:
research/dukascopy_data.py. PERINGATAN JUJUR: ini SPOT, bukan GC=F futures —
instrumen berbeda dari semua validasi sebelumnya; perbandingan tidak apple-to-apple.

### Hasil replay 2 tahun (biaya 0.15R, aturan live)

| Mesin | 2y spot ΣR | n | PF | Catatan |
|---|---|---|---|---|
| dual_macd_m5_fib (champion) | +16.8R | 1014 | 1.01 | JAUH lebih lemah dari 400d GC=F (+96.8R) |
| dual_macd_m5 | −46.1R | 875 | 0.96 | Negatif di spot |
| dual_macd_m15 | +138.4R | 322 | 1.22 | Positif, tapi worst trade −63.6R (ekor ekstrem) |
| meanrev | −127.8R | 731 | 0.77 | Konfirmasi catatan RN-092: margin tipis → rugi di 2y |
| breakout | −14.4R | 409 | 0.95 | Tipis negatif |
| TSMOM lb=30 (SWING3) | FULL +153.1R | 288 | 1.49 | TAPI **OOS 2y = −35.2R** — bukti RN-094 TIDAK terulang |

### Gerbang audit 15m bot, data 2y (68.352 bar): FAILED — bukan lagi INSUFFICIENT_SAMPLE
- 1.383 trade (sampel PENUH): OOS expectancy −0.038R < +0.05R; MC P95 DD 105.9%;
  ruin probability 100%. Jalur 15m bot TIDAK punya edge di spot 2 tahun.

### Putusan & tindak lanjut komite
1. Utang INSUFFICIENT_SAMPLE LUNAS: penyebabnya bukan cuma sampel — jalur 15m
   bot gagal gerbang saat sampel cukup. Jangan berharap dari jalur 15m bot.
2. Champion dual_macd_m5_fib: angka resmi tetap dari GC=F (RN-082). Di spot 2y
   hanya PF 1.01 — selisih instrumen (futures vs spot) & periode belum bisa
   dipisahkan; TETAP butuh n≥20 sampel live sebelum klaim apa pun.
3. SWING3 (TSMOM) makin jelas HARUS tetap eksperimen: OOS 2y negatif.
4. meanrev: rugi besar di 2y — kandidat pensiun dari pembanding aktif bila
   pola berlanjut.
5. Semua replay = data masa lalu, bukan jaminan live. Tidak ada angka strategi
   yang diubah RN-096 (aturan tak terganggu tetap).
