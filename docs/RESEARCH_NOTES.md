# RESEARCH NOTES — Catatan Riset Agent (permanen)

> Rumah ilmu hasil riset aktif. Setiap entri: pertanyaan → metode → temuan → status.
> Status: PRELIMINER (pengamatan, belum mengubah kode) / TERADOPSI (sudah masuk kode+tes) / DITOLAK (dengan angka).

---

## RN-001 · Efisiensi arah per jam UTC — XAUUSD 5 tahun (2026-12-14)
**Status: PRELIMINER — observasi, belum mengubah kode.**

**Pertanyaan:** jam berapa pasar emas "berjalan lurus" (baik utk strategi tren) vs hanya
"goyang" (berbahaya utk tren, menarik utk reversion)?

**Metode:** dari `xau-paper/data/xauusd_h1.parquet` (43.824 bar tertutup, Dukascopy BID,
2021-12 → 2026-11), efisiensi arah per jam UTC = Σ|Δclose| / Σ(high−low). Makin tinggi =
makin banyak pergerakan yang benar-benar berjalan (bukan bolak-balik).

**Temuan (urut efisiensi):**
- **Paling "goyang" (terburuk utk tren): OVERLAP 13:00–15:00 UTC** — range terbesar
  ($10.9–11.1/jam) tetapi efisiensi terendah (1.74–2.15) → volatilitas tinggi TAPI
  mayoritas hanya bolak-balik.
- **Paling seimbang (range layak + jalan lurus): London pagi 09:00–11:00 UTC**
  (ef 3.11–3.38, range $5.6–6.1) dan NY sore 17:00–18:00 UTC (ef 3.11–3.12, range $6.1).
- Asia dini hari 21:00–04:00: efisiensi tinggi TAPI range sangat tipis ($1.3–5.0) →
  tidak ada daging untuk XAU.

**Implikasi kandidat (belum diterapkan — wajib uji lebih dulu):**
1. Bot & analyst bisa menurunkan bobot tren di 13:00–15:00 UTC (jendela overlap) —
   disebut "jebakan overlap": terlihat ramai, sebenarnya goyang.
2. Konfirmasi silang dgn filter choppy ADX bot yang sudah ada — jika ADX sudah
   menangkap efek ini, tambahan filter jam tidak diperlukan (hindari parameter ganda).

**Langkah lanjut:** bandingkan statistik sinyal bot (shadow) per jam UTC; jika penolakan
"choppy" memang menumpuk di 13:00–15:00 UTC, temuan ini hanya konfirmasi (DITOLAK utk
kode baru). Jika tidak, buat filter jam kandidat + tes + shadow.

---

## RN-002 — Tindak Lanjut Audit Eksternal (AI Studio) — ANTRIAN RISET (2026-12-14)

Sumber: audit independen dari AI Studio atas bot.py v4.9.2 + revo_analyst ra1.1.0.
Setiap klaim diverifikasi ke kode asli. Yang terbukti & murah SUDAH diperbaiki di
ra1.2.0 (hard gate rollover/weekend/berita di analyst, peran H4, drift guard,
cron :02/:32, peringatan double-exposure, retry push state-data). Sisanya masuk
lantai riset di bawah ini — TIDAK diubah dari observasi tunggal.

### R-1. Ablasi filter Hurst 300 bar (P1/P2 — valid)
Klaim: gerbang mutlak Hurst<0.44 pada sampel 300 bar varians tinggi, memperkecil n OOS.
Rencana: uji OOS dengan/ tanpa filter Hurst (dan jendela 600-1000 bar); jika PF tidak
membaik signifikan -> lepaskan atau perpanjang. Metode DFA dipertimbangkan.

### R-2. Toleransi EQH/EQL statis 0.15% -> berbasis ATR (P2 — valid)
Klaim: 0.15% relatif harga, tidak adaptif thd volatilitas.
Rencana: toleransi = 0.25-0.30 x ATR(H1) di analyst; uji via jurnal OP sebelum aktif
(jurnal harus cukup n dulu, jangan reset pembanding tanpa bukti).

### R-3. Gerbang promosi statistik (P1 — valid sebagian)
Klaim: n>=20 OOS terlalu kecil + multiple testing 7 kandidat shadow.
Kebijakan saat ini: n>=20 = syarat MESIN menyala (bukan klaim terbukti); label jujur
sudah memisahkan PRELIMINER (<40) vs TERVERIFIKASI (>=100).
Rencana: syarat promosi shadow->produksi dinaikkan ke n>=40 + MC prob >=0.60 + MC DD95
< kill-switch. Dievaluasi saat ada kandidat mendekati ambang (jangan meniup funnel mati).

### R-4. Filter kalender XAUUSD utk bar PAXG weekend (P1 — valid, hati-hati)
Klaim: bar Sabtu-Minggu PAXG (24/7) bisa merusak EMA/ATR/VWAP saat evaluasi Senin pagi.
Fakta: arsitektur failover SUDAH satu-sumber-per-array (tidak ada stitching lintas
sumber - terverifikasi fetch_pair_locked), TAPI bar weekend PAXG belum disaring dgn
kalender spot.
Rencana: buang bar PAXG di luar jam spot (Jumat 17:00 NY - Minggu 18:00 NY) utk
instrumen session_filter=True; WAJIB regresi penuh + catat dampak ke statistik shadow
sebelum aktif (mengubah input seluruh indikator).

### R-5. Backtest memodelkan floor lot 0.01 + overshoot (P1 — valid)
Klaim: expectancy historis belum menghitung transaksi yang ditolak overshoot min-lot.
Rencana: tambahkan mode simulasi lot-floor (saldo $1.853.10, reject overshoot) di
backtest engine; bandingkan expectancy dgn/tanpa model sebelum dipakai keputusan.

### R-6. Jurnal analyst: buffer spread + timeout ganda (P2 — valid)
Klaim: evaluasi jurnal belum memasukkan spread dinamis; 48 jam bisa memotong pemenang.
Rencana: (a) hit SL/TP dgn spread buffer konservatif; (b) catat 2 metrik timeout:
hasil di 48 jam vs "dibiarkan sampai TP/SL murni (96 jam)". Butuh n jurnal cukup.

### R-7. Kalibrasi rolling 90 hari: regime lag (P2 — sebagian dibantah)
Klaim: adaptasi otomatis bisa telat mengikuti pergantian rezim.
Fakta: kalibrasi bot membandingkan kandidat baru vs baseline lama (tidak blind-tuning
semua threshold tiap 90 hari). Rencana: dokumentasikan syarat "kandidat baru harus
mengalahkan baseline di shadow >=2 minggu" bila belum ada.

### DIBANTAH DGN BUKTI KODE (tidak diperlukan tindakan)
1. "Backtest TP1-3 vs eksekusi manual 1 SL+1 TP2" — SUDAH diperbaiki sejak v4.8.7:
   EXIT_STYLE default "manual" (bot.py:99); backtest_mtf_fast memakai manual_exit
   (1 posisi penuh, 1 SL + 1 TP2, tanpa partial/trail) di seluruh WF/OOS/MC.
2. "Max Entry Drift tidak ada" — SUDAH ada sejak v4.8.6: MAX_ENTRY_DRIFT_FRAC=0.30
   (env-configurable) + batas umur sinyal 90 menit + baris "Berlaku s/d" di notifikasi.
3. "Cross-source stitching merusak volume" — TIDAK TERJADI: fetch_pair_locked
   mengembalikan histori PENUH dari SATU sumber saja (loop source_groups, return
   pada keberhasilan pertama); tidak pernah mencampur candle dua sumber dlm satu array.
4. "Race condition state-data" — pipeline bot SUDAH punya retry loop 3x dgn re-fetch
   (bot_audit.yml:202, signal_bot.yml:184); analyst kini ditambahkan juga (ra1.2.0).
   Saran pindah DB eksternal (Supabase/Redis) DITOLAK pemilik ("Tetap di github").
5. "Broker mikro-lot 0.001 / akun cent" — DITOLAK pemilik (tetap Headway, di GitHub).
   Proteksi overshoot 1.5x diperketat justru sebagai pelindung akun kecil.
6. "Naikkan risiko 1.25% utk kompensasi" — DITOLAK (melonggarkan rem di akun riil;
   disiplin risiko tidak dinegosiasikan lewat audit eksternal).

### R-8. Distribusi volume/rasio: PAXG (24/7, volume bursa kripto) vs TwelveData (tick volume spot) (P2 — usulan audit eksternal ra1.2.0)
Klaim: meski array tidak pernah lintas sumber (single-source-per-array, terverifikasi),
distribusi Volume Ratio >=1.25x dan VWAP(24) bisa BERBEDA antara feed PAXG dan feed
TwelveData — artinya skor +5 volume dan syarat konfirmasi breakout punya kalibrasi
implisit yang bergantung sumber aktif.
Rencana: studi riset murni (tanpa ubah kode produksi): hitung distribusi volume-ratio
per sumber pada histori masing-masing (persentil 75/90, mean, ekor), bandingkan; jika
beda signifikan -> normalisasi rasio per sumber atau matikan komponen +5 pada feed
non-tick-volume. Dieksekusi bersama R-4 (filter kalender PAXG weekend).

### Catatan ra1.2.1 — verifikasi sanity check audit eksternal (2026-12-14)
1. Interaksi gerbang -> TUNGGU vs anti-duplikat: AMAN by design. dedup_key memakai
   `arah-ACTION-bucket-4jam`; TUNGGU akibat gerbang mencatat key action=WAIT, OP sah
   di cron berikutnya (bucket sama) = key action=OP -> BEDA key -> tetap dievaluasi
   & terkirim. Anti-spam TUNGGU berulang di bucket sama tetap bekerja.
   Dikunci 2 tes regresi (test_gated_wait_does_not_block_later_op_same_bucket,
   test_gate_downgrade_never_journaled_as_op).
2. Sifat turunan gerbang (WAIT) tidak pernah masuk jurnal OP (jurnal hanya mengukur
   action=OP murni) — dijaga tes.

---

## RN-003 — Tindak Lanjut Audit Baris-Per-Baris Kedua (2026-12-14, bot.py v4.9.2)

### SUDAH DIPERBAIKI di v4.9.3 (semua terverifikasi bug nyata, dikunci 15 tes baru)
A1 usia cache berita selalu 0.0j (epoch float dibaca fromisoformat) · A2 offset
spot-calibrate memakai close bar tertutup berumur (kini bar berjalan ≈ live) ·
A3 `weekday() >= 5` menutup seluruh Minggu (pasar buka Minggu 18:00+ NY salah
diblokir) · A4 fallback spread gold_api 0.05 palsu (kini default per instrumen) ·
A5 replay shadow memakai biaya XAUUSD utk semua instrumen + tanpa max_hold_bars ·
A6 D1 briefing GC=F (futures, basis $10-40+) tidak terkalibrasi + label TF tidak
cocok dgn data nyata · A7 latest_signals.json tanpa status open_trades (skema
open_trades ditambah kolom signal_id + migrasi) · B2 jalur lolos `n<4` di
sparse_positive DIHAPUS (OOS semua-rugi tak bisa meloloskan PRELIMINER) ·
C2 median volume menyertakan bar nol · C3 shadow di audit skip diam-diam saat
data preloaded < 400 bar (kini tarik histori penuh).

### R-9. Celah paritas backtest vs live: 5 filter live tidak ada di kalibrasi (B1 — VALID, riset besar)
Filter live yang tidak dimodelkan backtest: (1) gerbang 5-lapis XAU (CHOPPY/LEWATI/
ruang<0.75), (2) modifikasi SL dari sl_ref hingga 1.30x (tp2 tetap ATR awal -> R:R
menyusut), (3) filter DXY 1h, (4) FRED DFII10, (5) BTC impulse utk ETH.
Rencana: dimodelkan bertahap di precompute_signals_for_threshold (mulai dgn #2 yang
mengubah R:R; sisanya sbg mask bar), lalu kalibrasi dijalankan ulang penuh + statistik
shadow direset dengan catatan eksplisit. BESAR — jangan setengah jalan.

### R-10. Basis harga lintas pasar (B4 — VALID)
NAS100: sinyal dari NDX (cash index) vs microstructure NQ=F (futures, basis bisa
ratusan poin) -> drift guard rawan salah tolak. XAUUSD via yahoo_gcf: GC=F tidak
diset spot_calibrate -> basis futures vs micro spot.
Rencana: kalibrasi basis per instrumen saat membandingkan micro_now vs entry
(mirip A2/A6), atau samakan sumber. Prioritas di bawah XAUUSD (fokus pemilik).

### R-11. Cabang SCALPING di _fetch_from_src belum menangani paxg/kraken + filter CME (A7b — VALID, dampak nol saat ini)
SCALPING saat ini DISABLED; sumber tak tertangani hanya gagal -> failover ke sumber
berikutnya (tidak ada error). Rencana: samakan penanganan saat scalping diaktifkan.

### C1 (dicatat, bukan bug): reseed shadow saat reset versi
Reset pertama setelah perubahan mesin mengosongkan shadow_signals -> eff_since=0 ->
bar historis masuk sebagai "hasil shadow" (backfill, bukan forward). Sudah ada catatan
baseline di _ensure_shadow_engine_continuity; riset R-3 (gerbang promosi n>=40) akan
menuntut n FORWARD murni sebelum promosi.

### R-5 (dinaikkan prioritas): model lot-floor 0.01 + saldo $1.853.10 + overshoot 1.5x di backtest
Audit kedua mengonfirmasi: SL swing 2.2xATR pada emas ~$3.700+ sering > $20.85
(batas overshoot) -> banyak sinyal live tertolak calc_lot sementara backtest mencatatnya.
Menjadi bagian dari R-9 (paritas) — dieksekusi bersama.

---

## RN-004 — Tindak Lanjut Audit Baris-Per-Baris Ketiga (2026-12-14, bot.py v4.9.3 → v4.9.4)

Audit eksternal ketiga mengklaim 8 bug + 3 celah paritas. **Verifikasi ke baris kode:
8 dari 8 bug TERKONFIRMASI** dan diperbaiki di v4.9.4 (lihat README v4.9.4 untuk
detail bukti baris). Catatan keputusan teknis yang tidak terlihat di README:

1. **BUG#1 → audit berbasis `open_trades.closed_ts`, bukan ts sinyal.** Setiap sinyal
   `notified=1` dijamin punya baris `open_trades` (INSERT dalam transaksi yang sama di
   run_live), jadi audit posisi tertutup adalah himpunan lengkap. Posisi masih OPEN
   saat audit → tidak masuk statistik sekarang, otomatis masuk audit berikutnya lewat
   `closed_ts > since` — akar bug (last_audit_ts maju padahal sinyal belum final)
   hilang secara struktural. R dari `r_result` monitor (bukan replay) = paritas
   biaya live penuh. Efek samping positif: fetched_cache replay (min_bars_override=10)
   dihapus dari run_audit → shadow selalu tarik histori penuh sendiri.
2. **BUG#3 → kausalitas dua arah.** Doktor menghapus cache di 48j → feed FF gagal →
   mode `"none"` → `news_blackout()` (yang hanya cek `"cache"`) bypass fail-closed.
   Perbaikannya harus keduanya; menghapus cache saja akan meninggalkan lubang.
3. **BUG#4 → definisi timeout diselaraskan ke monitor_open_trades**: SL → TP →
   timeout di bar yang sama; ex = close ± half_sp ± slip, clamp ke SL. Satu unit tes
   lama (perilaku N+1) diperbarui; tes baru membuktikan clamp (crash intra-bar tak
   lagi menghasilkan R < −1R) dan prioritas SL/TP di bar timeout.
4. **BUG#8c → kebijakan MC jujur**: OOS <5 trade → `mc_prob=0.0` (dua call-site:
   run_calibration + committee). Efek: `sparse_positive` otomatis tidak bisa lolos
   dengan OOS <5 trade (mc_prob >= 0.55 tidak terpenuhi) — konsisten dengan B2 v4.9.3.

### Celah paritas audit ketiga → digabung ke antrian yang sudah ada (jangan duplikasi)
- "5 filter live + modifikasi sl_ref tidak ada di kalibrasi" = **R-9** (RN-003).
- "simulasi lot-floor 0.01 + $1.853,10 + overshoot 1.5x di backtest" = **R-5** (RN-002/003).
- "basis NDX vs NQ=F / GC=F tanpa kalibrasi" = **R-10** (RN-003). BUG#5 (monitor
  skip fallback futures) menutup sisi TERPARAH R-10 untuk monitoring live; sisi
  evaluasi entry/drift tetap di R-10.
- Tambahan dari audit ketiga yang VALID dan masuk antrian: evaluasi jurnal analyst
  dengan spread buffer dinamis + dual-timeout 48j/96j (perluas R-6); C1 (shadow
  forward-only reseed) diperkuat — reset versi mulai mencatat dari now-2d.

### Status setelah v4.9.4
- 158 tes hijau + self-test PASS.
- Antrian riset aktif: R-9 + R-5 (dieksekusi bersama, terbesar), R-10, R-11, C1,
  R-1..R-4, R-6..R-8.

---

## RN-005 — Tindak Lanjut Audit Keempat (2026-12-14, bot.py v4.9.4 → v4.9.5)

Audit keempat: 3 edge-case operasional + 4 celah paritas/statistik. **Semua klaim
terverifikasi ke baris kode.** Yang diperbaiki langsung di v4.9.5 (lihat README);
yang mengubah kalkulasi produksi masuk antrian di bawah.

### Diperbaiki langsung (aman, bukan perubahan kalkulasi produksi)
1. Urutan run_audit: monitor sebelum rem risiko.
2. Retry: posisi CLOSED → expired; drift live > 0.30×SL → expired (harga
   tak tersedia → fail-open).
3. spot_calibrate: fallback live ticker Binance/Kraken saat forming bar belum
   terbit (awal jam); _fetch_spot_xau cache TTL 15 detik.
4. Sesi 5-lapis dari waktu bar; eatr dead code dihapus.
5. Mitigasi OB di analyze_xau_5layer_df = salinan persis aturan mesin backtest
   (evaluate_bar_pair_arrays) — ini PARITAS, bukan fitur baru: mesin backtest
   sudah menolak OB termitigasi sejak lama; live yang tertinggal.
6. Stress 2× pada OOS stitched per fold (committee + run_calibration). Kunci
   state `stress_pf_2x` TIDAK di-rename (artefak state), hanya maknanya kini
   OOS-murni. Efek: gate lebih ketat; saat ini tidak ada config ENABLED →
   dampak operasional nol.
7. strong_stitched_oos: oos_passes >= max(2, min_passes_req) saat n_folds >= 3.
8. Shadow forward-only saat reset versi (eff_since = since_ts) — C1 TERTUTUP.

### Antrian riset (mengubah kalkulasi produksi — lantai penuh)
- **R-9a (diperkuat): modifikasi sl_ref 1.30× di evaluate_signal.** Terkonfirmasi:
  tp1/tp2/tp3 dihitung SEBELUM sl digeser → R:R live menyusut vs kalibrasi; di
  saldo $1.853,10 pelebaran SL 30% hampir pasti menembus overshoot 1.5× dan
  sinyal dibunuh calc_lot. Keputusan (a) hapus sl_ref modification (paritas 100%)
  atau (b) geser tp2 proporsional + masukkan aturan yang sama ke kalibrasi —
  diputuskan lewat uji R-9, bukan tambal cepat.
- **R-5 (terbesar): live_sizing di backtest_mtf_fast** — param `live_sizing`
  memakai ACCOUNT balance + calc_lot + penolakan overshoot 1.5×; sl_grid 2.6 yang
  sering ditolak live akan jatuh sendiri di kalibrasi. Dieksekusi bersama R-9.
- **R-9b: verifikasi historis 5 filter live** (5-layer, DXY, DFII10, BTC impulse):
  DFII10 sudah ada _fred_series; 5-layer memakai df yang sudah ada — ukur dampak
  PF empiris sebelum mempertahankan filter, jangan sekadar membuang sinyal.

### Status setelah v4.9.5
- 171 tes hijau + self-test PASS. CI push hijau.
- Antrian aktif: R-9a + R-5 (bersama), R-9b, R-10, R-11, R-1..R-4, R-6..R-8.

## RN-006 — Tindak Lanjut Audit Kelima (2026-12-14, bot.py v4.9.5 → v4.9.6)

### Pertanyaan audit: "kenapa belum ada sinyal?" + 4 solusi
Verifikasi klaim-per-klaim terhadap kode asli + data state bot sendiri:

### Vonis klaim
1. **Jadwal & blackout — COCOK.** weekend_gap_blackout(): Minggu 18:00–20:00 NY
   (06:00–08:00 WIB) & Senin < 02:00 NY (12:00–14:00 WIB). NAS100 SWING buka
   09:30 NY (21:30 WIB). Sesuai klaim.
2. **"Penyebab paling besar = lot-floor/overshoot" — TERBANTAHKAN oleh data.**
   reject_counts aktual dari trading_signals_v4_2.db (branch state-data):
   scalping_off=552, disabled=209, score=68, choppy=67, gate=3, **risk=0**.
   calc_lot BELUM PERNAH menolak. Penyebab sebenarnya: SCALPING OFF via flag
   (BOT_ENABLE_SCALPING default "0"), semua SWING disabled oleh kalibrasi WF
   (XAUUSD SWING failed_wf 3/4, oos_pf=0.99 — disiplin: tidak dipaksa nyala),
   plus skor/choppy. Matematika klaim benar (0.75%×$1853.10=$13.90; 1.5×=$20.85;
   Tier A ×0.85=$11.81/$17.72) tapi bukan penyebab saat ini. Tetap relevan
   sebagai risiko masa depan → tetap di R-5.
3. **Kondisi choppy/konsolidasi pra-PPI — didukung data** (choppy=67, score=68).
4. **Kondisi kalibrasi — COCOK dan justru alasan utama** kosongnya sinyal.

### Keputusan per solusi
- **Solusi #2A DITERIMA (Edit A):** pelebaran SL via sl_ref DIHAPUS dari
  evaluate_signal (display-only). Paritas 100% dengan kalibrasi. Menutup sisi
  penggeseran R-9a lebih awal — sudah 2× di-flag, perubahannya satu arah
  (mengembalikan perilaku = hasil kalibrasi), aman tanpa uji calibrasi penuh.
  Sisa R-9a (apakah sl_ref perlu masuk kalibrasi) tetap di antrian.
- **Solusi #2B DITERIMA (Edit B):** tier_mult di floor min-lot. Bila lot = min_lot
  (tier_mult tak bisa memperkecil lot), uji tolak diulang dengan budget DASAR
  (0.75%/0.50% × live_risk_scale). Envelope keras TIDAK berubah: reject tetap
  >1.5× budget DASAR. Latent fix — baru berdampak saat SWING enabled.
- **Solusi #2C DITOLAK:** risiko swing 1.00%. Keputusan pemilik 0.5%/0.75%
  tidak dinegosiasikan. BOT_RISK_SWING env tersedia untuk keputusan pemilik.
- **Cent account:** sudah ditolak pemilik sebelumnya (tetap Headway Standard).
- **Solusi #3 (diversifikasi instrumen):** sebagian tercakup R-10/R-11; buka
  riset strategi komite untuk NAS100/ETH di RN-002 (sudah tercatat).
- **Solusi #4 → R-12 (BARU):** gaya INTRADAY M30 (HTF 4H/1H → entry 30m),
  SL 1.8–2.0×ATR30m (≈$9–16 di emas ~$3.700 — pas utk floor 0.01 di $1.853,10).
  Syarat mutlak: WF 4-fold + OOS n≥40 + Monte Carlo + Stress 2× pada OOS
  stitched. Lantai penuh docs → tests → shadow → produksi.

### Status
- 178 tes hijau + self-test PASS. CI push harus hijau sebelum laporan.
- Catatan Edit B: 2 panggilan calc_lot pada jalur floor (tiered → base).

### Lampiran RN-006 — Data Broker Headway (dari screenshot pemilik, 2026-12-14)
Sumber: layar Specification XAUUSD MT5 Headway (pemilik kirim).
- Volume: min 0,01 / maks 100 / step 0,01. Margin Hedge 100. Eksekusi pasar.
- Komisi: tidak ada baris komisi pada layar → biaya transaksi = spread saja.
- Swap (tipe "dalam Poin"): **LONG = -41,8 poin; SHORT = 0**.
  Konversi (0,01 lot = 1 oz, 1 poin = $0,01): SELL gratis per malam;
  BUY ≈ -$0,42/malam per 0,01 lot (≈ 3% dari budget swing $13,90/malam).
- Implikasi R-5: simulator live_sizing harus memasukkan swap BUY harian
  sebagai biaya carry utk posisi multi-hari; sisi SELL tidak terbebani.
- Implikasi strategi: di fase BEARISH (kondisi sekarang), gaya swing SELL
  tidak menanggung biaya tidur — satu keuntungan struktural kecil.

### HOTFIX v4.9.6b — KeyError 'INTRADAY' (laporan pemilik, 2026-12-14T12:05Z)
- Audit pertama v4.9.6 jalan normal, TAPI briefing 5 lapis crash: `KeyError: 'INTRADAY'`.
- Akar: v4.9.5 #4 (sesi dari waktu bar) memakai `TIMEFRAMES[mode]["entry_sec"]`,
  sedangkan analyze_xau_5layer_df dipanggil dgn label SCALPING/INTRADAY/SWING
  (XAU_5LAYER_STYLES) — TIMEFRAMES tak punya kunci INTRADAY. Crash tiap briefing
  sejak v4.9.5; luput tes karena jalur briefing butuh data live.
- Fix: interval entry diinfer dari 10 diff timestamp terakhir (min, floor 60s;
  tahan gap akhir pekan), fallback dict label. Sesi tetap dari WAKTU BAR (paritas
  v4.9.5 #4 terjaga).
- Tes regresi: label 3 gaya tak crash; tanpa lookup TIMEFRAMES[mode] di fungsi;
  infer interval terverifikasi. 181 tes hijau + self-test PASS.


## RN-007 — Tindak Lanjut Audit Keenam (2026-12-14, bot.py v4.9.6 → v4.9.7)

### Vonis 8 klaim
1. "lot-floor membunuh ~95% sinyal" — DIBANTAH: reject_counts risk=0 (scalping_off
   600 / disabled 251 saat verifikasi). Matematikanya benar, penyebabnya salah.
1b. Kontradiksi correlation_cap_ok — NYATA: cap bucket 1.00% (< per-trade max
   efektif 1.125%) menolak trade pertama yang sah. FIX: cap 1.15% — paritas dgn
   envelope pemilik, bukan pelonggaran (2 posisi sebucket tetap mustahil).
2. ruang_atr=0 pada BREAKOUT — NYATA (latent, XAUUSD SWING disabled saat ini):
   tp_ref = ekstrem 25-bar; harga breakout = di luar ekstrem → ruang 0 → gate
   membunuh ~semua BREAKOUT. FIX: proyeksi target 1× leg di luar ekstrem.
3. Umur sinyal dari bar OPEN — NYATA: cron :32 menilai bar 1h dgn umur-from-open
   92 mnt > 90 → SWING selalu stale-skip di run kedua; delay Actions 1-10 mnt
   mematikan SCALPING di batas 18 mnt. FIX: `_signal_age_min` dari BAR CLOSE;
   display "Berlaku s/d" ikut dikoreksi.
4. api.binance.com 451 (runner US) — NYATA. FIX: fallback data-api.binance.vision
   (klines + bookTicker). SCALPING tanpa paxg/kraken/CME/spot-cal — NYATA. FIX:
   helper `_finalize_xau_entry_df` dipakai kedua cabang (paritas penuh).
5. Longgarkan kondisi strategi (14 AND pullback, body_ratio 0.42, sq_ratio 0.90,
   blocked_by_htf_sh) — klaim masuk akal tapi mengubah hasil kalibrasi → ANTRIAN
   RISET (R-13), bukan patch. Harus lewat lantai penuh.
6. "Kalibrasi mematikan semua instrumen" — BENAR, BY DESIGN (gerbang WF+MC+stress
   jujur). Bukan bug.
7. Paritas 5-filter live vs backtest — SUDAH tercatat RN-005 R-9b.
8. Flag scalping — kebijakan direvisi: flag = kill-switch default ON; kelayakan
   instrumen tetap diputuskan kalibrasi. XAUUSD:SCALPING (oos_pf 1.94, n=8) &
   BTCUSD:SCALPING (oos_pf 3.1, n=19, mc 0.988) enabled=True — status PRELIMINER
   diumumkan jujur ke pemilik; weekly-lock/hibernasi/heat tetap aktif.

### REJECT TOTAL
Rewrite v5.0.0 (134 KB) DITOLAK: mengubah rem risiko pemilik (overshoot 2.5×,
cap 2%/trade, heat 4%, weekly lock 4.5%) dan membuang seluruh riwayat perbaikan
teraudit. Prinsip: audit boleh menunjuk luka; penggantian tubuh bukan obat.

### Status
- 194 tes hijau + self-test PASS. CI push wajib hijau.
- Antrian baru: R-13 (ablasi kondisi strategi #5), NAS100 jam tutup 15:45 NY (minor).


## RN-008 — Adopsi Terukur "v5.0.0-XAU" (2026-12-14, bot.py v4.9.7 → v4.9.8)

### Konteks
Pemilik mengirim mesin "v5.0.0-XAU" (122 KB, khusus XAUUSD, 3 gaya) dan minta
digabung + dibandingkan. Prinsip yang sama dgn RN-007: adopsi ide, tolak tubuh.

### Diadopsi
1. Host circuit breaker (`_http_get` + `_HOST_BLOCKED_UNTIL`): 403/451 → cooldown
   host 30 menit; 429 TIDAK diblokir di lapisan ini (pemanggil pegang backoff/
   Retry-After). Seluruh 16 titik requests.get data dimigrasi; requests.get kini
   hanya ada 1 (di dalam _http_get).
2. _BINANCE_HOSTS vision-first (runner US pasti 451 di api.binance.com).
3. Anti-spam error Telegram (`_should_notify_error`): pesan identik < 60 menit
   → log saja. Faktor dedup difaktorkan agar teruji.

### Ditolak / Antrian
- Rem risiko mesin tsb (overshoot 2.50, hard cap 2%, weekly lock 4.5%,
  risk_pct_intraday 0.65%) — hak pemilik; ditolak tanpa keputusan eksplisit.
- Mode INTRADAY (H4→M15) = R-12 (wajib WF 4-fold + OOS n≥40 + MC + Stress2×).
- Pesan 6 baris — ditolak (pemilik terbiasa detail 5-lapis).
- In-run candle cache lintas-gaya & Yahoo pure-HTTP chart JSON → antrian R-14
  (hemat API, nilai sedang, risiko sedang).

### Status
- 205 tes hijau + self-test PASS. CI push wajib hijau.


## RN-009 — Assessment dokumen eksternal "ALGO TRADING / Institutional XAUUSD Trading Strategies" (2026-12-14)

Sumber: tautan Scribd #934941042 dari pemilik (isi penuh terblokir paywall; analisa
dari cuplikan resmi hasil pencarian — dianggap PRELIMINER). Dokumen saudari terindikasi
hasil generate AI (ada potongan percakapan chat di dalamnya) -> diperlakukan skeptis.

### Vonis per metodologi (dipetakan ke bot, TANPA menyalin teks)
1. Zona likuiditas institusional (EQH/EQL, sweep, OB) — SUDAH ADA (BSL/SSL, pemicu
   Sweep, OB di mesin 5-lapis & analyst).
2. Filter makro (DXY, imbal hasil riil) — SUDAH ADA (impuls DXY 1h + DFII10).
3. Hedge makro GC futures/TIPS — TOLAK (margin di luar skala modal $1.853,10).
4. Dark pool / block trade CME — TOLAK (butuh feed Bloomberg/L2 berbayar; tidak ada
   sumber keyless).
5. Meta-order detection / delta flip — TOLAK utk data (order flow L2 tak tersedia
   keyless); konsep sweep->pembalikan sudah ditiru mesin 5-lapis.
6. Sentimen kontrarian retail (StockTwits/Reddit) — antrian riset PRIORITAS RENDAH
   (bising, reliabilitas data rendah). = R-16.
7. Posisi komersial COT (CFTC, gratis & keyless) — KANDIDAT RISET KUAT sebagai filter
   bias SWING mingguan. = R-15 (baru).
8. Volume CME via GC=F — SUDAH terpakai (briefing D1, fallback, rasio volume).
9. VWAP/TPO per sesi — VWAP 24j sudah ada; TPO per sesi = R-17 (prioritas sedang).

Status: catatan permanen; tidak ada kode berubah dari bacaan cuplikan. Isi penuh bila
kelak diberikan -> verifikasi baris per baris dulu sebelum vonis baru.


## RN-010 — R-12 SELESAI: Mode INTRADAY (4h HTF -> 30m entry) — dari riset ke kode (2026-12-14/15)

### Riset (data asli keyless, MESIN kalibrasi bot sendiri)
- Data: Dukascopy BID XAUUSD (xau-paper/data): M1 2024-12-16..2026-12-11 di-resample
  30m (label left, closed left) = 24.960 bar; HTF = H4 asli (4.650 bar).
- Skrip: xau-paper/research/run_r12_intraday_m30.py; hasil JSON:
  xau-paper/reports/R12_INTRADAY_M30.json.
- TIMEFRAMES riset: SL 2.0 ATR, trail 1.30, hold 64 bar (32 jam), cooldown 90/180 mnt;
  grid sl (1.8, 2.0, 2.3) x tp (3.0, 3.8, 4.8, 6.0); threshold 66/70/74.

### Hasil (gates 100% identik run_calibration)
- WF 4-fold: 3/4 lulus (fold-4 OOS PF 0.92 GAGAL — dilaporkan apa adanya).
- OOS stitched: n=64, PF=1.55 | Full: n=149, PF=1.38, WR 33%, SQN 1.68, MDD 11.4%.
- Stress 2x pada OOS stitched: PF=1.60 | Monte Carlo (OOS): prob profit 95%.
- Gerbang bot: strict_pass=True. Gerbang R-12 (syarat pemilik n>=40): LULUS.
- Realitas floor lot di $1.853,10 (budget 0.75% = $13.90, batas overshoot 1.5x = $20.85):
  median SL $17.05; ~31% sinyal mentah melewati batas -> akan ditolak calc_lot (jujur;
  taut R-5: simulator lot-floor belum memodelkan ini).
- Catatan paritas: riset memakai SL ATR murni TANPA 5 filter live (5-lapis, DXY, DFII10)
  — celah paritas yang sama dgn SWING, tetap tercatat di R-9b.

### Adopsi terukur -> bot.py v4.9.9
1. TIMEFRAMES["INTRADAY"] (4h HTF / 30m entry, hasil riset di atas). Status PRELIMINER:
   kalibrasi WF+MC+stress tetap penentu enabled/disabled per instrumen.
2. Kill-switch env BOT_ENABLE_INTRADAY (default ON — kebijakan RN-007: flag = kill-switch).
3. Slot risiko sendiri: BOT_RISK_INTRADAY default 0.75% (SAMA dgn swing — TIDAK
   melonggarkan rem; usulan 0.65% v5.0.0-XAU tetap ditolak, RN-008).
4. Lapisan fetch: fetch_paxg param interval (default "1h" — SWING tak berubah);
   twelvedata iv_map +30m; coinbase INTRADAY via 900s + resample 2:1; yfinance 30m
   period "59d" (batas Yahoo); tgt histori paxg INTRADAY 12.000 bar (13 batch).
5. BUGFIX laten #1: fetch_paxg HARDCODE "1h" — SCALPING (15m) via PAXG menerima bar 1h
   tanpa resample (bar salah label TF) -> kini ikut tf["entry"].
6. BUGFIX laten #2: paxg/kraken di cabang SCALPING tak pernah mengisi df_htf ->
   source dilompati diam-diam -> kini HTF dibangun via resample.
7. run_live + kalibrasi harian/CLI + MAX_SIGNAL_AGE_MIN(45 mnt) + pesan startup.

### Status
- 140 tes hijau (termasuk 14 tes baru test_v499_r12_intraday.py) + self-test PASS.
- Mode INTRADAY mulai hidup setelah kalibrasi harian berikutnya menilai sumber data
  produksi (twelvedata/paxg); sampai saat itu dilaporkan disabled (jujur, by design).
- Antrian lanjutan: R-5 (lot-floor di backtest) makin penting dgn INTRADAY aktif;
  R-15 (COT), R-16 (sentimen), R-17 (TPO) dari RN-009.


## RN-011 — Keputusan Pemilik: Sistem Baru TERPISAH "SENTINEL" (Blueprint-native) (2026-12-15)

Sumber: "Complete AI Trading Analyst & Bot Master Blueprint" + keputusan pemilik
lewat sesi tanya-jawab terstruktur. Sistem lama (bot.py v4.9.9 + revo_analyst) TIDAK
tersentuh dan tetap produksi. Prinsip "adopsi ide, tolak tubuh" TIDAK dipakai di sini
karena pemilik secara eksplisit memilih bangun dari nol di folder terpisah — hak pemilik.

### Keputusan terkunci
1. Lokasi: folder mandiri `/sentinel` di repo yang sama (pemilik tidak ingin repo baru).
2. Pasar: XAUUSD fokus. 3. Eksekusi: paper + notifikasi Telegram (OP manual pemilik;
   tidak ada jalur order live — guardrail #7 Blueprint: mode "live" bahkan tidak ada
   di enum config sampai semua tahap lulus).
4. Nama: SENTINEL.

### Guardrail Blueprint -> status implementasi awal
1. Point-in-time: sentinel/analysis/data.py (bar tertutup saja, as_of discipline,
   provenance wajib) — TERUJI (tes as_of memotong bar berjalan).
2. No blind AI signals: tidak ada LLM di jalur sinyal (by design).
3. Bull + Bear case wajib: sentinel/analysis/report.py — TERUJI (kedua kasus tidak
   boleh kosong + level invalidasi). Catatan: versi v0 di SENTINEL dulu, adopsi balik
   ke laporan lama = antrian R-18 (keputusan pemilik: masuk antrian).
4. Friction: sentinel/backtest/friction.py (spread+slippage+fee, stress 2x first-class).
5. Hard risk engine FIRST: sentinel/risk/engine.py — TERUJI 8 skenario (sizing presisi,
   overshoot min-lot 1.5x DITOLAK jujur, SL wajib, sisi SL, kill-switch harian LATCH,
   cap exposure, drift guard 0.30).
6. Secrets: .env.example saja, tanpa kredensial.
7. Staged: backtest -> paper -> (belum ada) live.

### Katalog Blueprint: yang diambil vs ditolak
- Diambil (keputusan pemilik): VectorBT untuk ablasi cepat -> antrian R-19.
- Ditolak dengan alasan: penggantian sistem lama oleh framework eksternal
  (Freqtrade/Nautilus/LEAN/dll) — sistem lama tetap tubuh produksi; SENTINEL adalah
  satu-satunya jalur "dari nol" yang disetujui.
- Riset berikutnya sesuai keputusan pemilik: R-15 (filter COT CFTC keyless).

### Status
- 152 tes hijau (140 lama + 14 R-12 + 12 SENTINEL baru - overlap penomoran sebelumnya)
  + self-test PASS; smoke test laporan SENTINEL pada 43.824 bar H1 Dukascopy asli.
- Phase berikut: strategi deterministik (Phase 3) -> backtest engine + stress (Phase 4)
  -> paper broker + Telegram penuh (Phase 5). Semua lewat lantai tes yang sama.

## RN-012 — R-15: Filter Mingguan COT CFTC (Komersial & Spekulan) XAUUSD — VONIS: TIDAK DIADOPSI (2026-12-15)

### Sumber data (keyless, terverifikasi)
- Socrata API resmi CFTC `publicreporting.cftc.gov/resource/6dca-aqww.json`
  (futures-only), kontrak GOLD - COMMODITY EXCHANGE INC. (088691, CMX, 100 oz).
- 1.946 laporan mingguan (1986-01 .. 2026-12); cache `xau-paper/data/cot_gold_088691_futonly.csv`.
- Point-in-time fail-safe: nilai laporan (data Selasa) baru efektif = Selasa + 7 hari
  00:00 UTC (lewat dari rilis Jumat/Senin — telat boleh, lebih awal tidak boleh).
- z52 kausal: mean/std dari 52 laporan SEBELUM laporan berjalan (shift(1).rolling(52)).
- Cakupan di bar entry H1: 99,7% (43.680/43.824).

### Layer 1 — Event study (2021-12 .. 2026-11, n=258 laporan efektif)
- Korelasi linear ~nol: corr(spec_z, fwd20d ATR) = -0,004; corr(comm_z, fwd20d) = +0,007.
- Satu-satunya pola non-linear: spekulan SANGAT ramai long (spec_z >= +1,31; Q5):
  fwd20d median -2,0 ATR, WR 44% (n=52). Menarik sebagai observasi, TIDAK cukup
  sebagai edge (tidak linear, tidak lulus uji level strategi di bawah).

### Layer 2 — WF 4-fold di mesin kalibrasi bot (SWING H4->H1, gerbang identik)
| Varian | Veto | OOS n | OOS PF | Fold lulus | Full PF | Stress2x OOS | MC |
|---|---|---|---|---|---|---|---|
| baseline | — | 83 | 0,86 | 1/4 | 0,97 | 0,81 | 23% |
| G_spec (anti-kemasaan) | 16% sinyal | 74 | 0,81 | 1/4 | 0,97 | 0,78 | 18% |
| G_comm (ekstrem komersial) | 17% sinyal | 77 | 0,79 | 1/4 | 0,98 | 0,82 | 16% |

- Kedua gerbang justru MENURUNKAN PF OOS stitched vs baseline — sinyal yang diveto
  ternyata proporsional memuat pemenang. Vonis keduanya FALSE (syarat adopsi:
  OOS n>=40, PF > baseline, >=2 fold lulus).
- Catatan penting (bukan vonis): baseline SWING pada dataset Dukascopy riset ini
  sendiri GAGAL gerbang bot (OOS PF 0,86, 1/4 fold) — konsisten dengan sifat bot
  yang sangat selektif; angka riset ini memakai data BID historis, bukan feed live.

### Keputusan
- R-15 DITUTUP: TIDAK DIADOPSI ke produksi. Tidak ada wiring, tidak ada flag baru.
- Artefak: `xau-paper/research/run_r15_cot_filter.py`, `xau-paper/reports/R15_COT_FILTER.json`.
- Observasi Q5 (kemasaan spekulan ekstrem) disimpan sebagai catatan; jika suatu saat
  diuji ulang, wajib lewat lantai penuh lagi dgn n OOS jauh lebih besar (mis. multi-
  instrumen/log multi-dekade), bukan hanya 5 tahun emas.

## RN-013 — R-5: Lot-Floor Simulator di Backtest — IMPLEMENTASI + ANGKA RIIL (2026-12-15)

### Pertanyaan
Seberapa besar distorsi backtest continuous-size ($10.000 ideal) vs realitas akun
$1.853,10 (floor 0.01 + step 0.01 + penolakan overshoot 1.5x), khususnya pada mode
INTRADAY yang sudah diadopsi (R-12)?

### Implementasi (v4.9.10)
- `backtest_mtf_fast(..., live_sizing=False)`: sizing persis `calc_lot()` produksi —
  balance statis ACCOUNT, slot risiko per mode (SCALPING 0.50 / INTRADAY 0.75 /
  SWING 0.75), floor 0.01, penolakan overshoot 1.5x (sinyal ditolak = skip, parity
  live). Equity floor sim diskalakan proporsional (20% dari saldo, bukan konstanta
  $2.000 era sim $10k). Tanpa `live_sizing`, perilaku lama TIDAK berubah (tes regresi).
- Kalibrasi: kill-switch `BOT_CALIB_LIVE_SIZING` (default **OFF** — mengubah angka
  gerbang; keputusan menyala = pemilik). 4 call-site `run_calibration` tersambung.
- 6 tes baru (regresi 0, saldo riil, penolakan overshoot, kontrak calc_lot/slot
  risiko, saldo besar, flag default-off). Total 158 tes hijau + self-test PASS.

### Angka riset (Dukascopy asli, WF 4-fold identik R-12, INTRADAY H4->M30)
| Varian | OOS n | OOS PF | Fold lulus | Full PF | Stress2x | MC | Ditolak overshoot |
|---|---|---|---|---|---|---|---|
| baseline continuous $10k | 64 | **1,55** | 3/4 | 1,38 | 1,60 | 95% | 0 |
| live sizing $1.853,10 | 28 | **0,99** | 2/4 | 1,28 | 1,24 | 51% | **87** |

- Statistik floor-lot (316 sinyal mentah pick terakhir): median SL **$17,05** vs batas
  overshoot **$20,85**; **31,0%** sinyal mentah melewati batas (estimasi lama ~31% tepat).
- Di jendela OOS: **76% usaha entry ditolak** (87 dari 115) — konsentrasi di fold dgn
  ATR lebar; trade OOS turun 64 -> 28 (-56%).

### Interpretasi jujur (belum vonis adopsi)
- Dengan live_sizing, INTRADAY TIDAK lolos gerbang ketat di dataset riset ini
  (OOS PF 0,99 < 1,02; MC 51% < 55%). Ini BUKAN vonis bahwa mode live rusak —
  feed live berbeda (sl_ref, filter 5-lapis, feed multi-sumber), tapi distorsi
  continuous-size terbukti BESAR dan satu arah (menyembunyikan penolakan riil).
- Pilihan pemilik (tanpa melanggar rem):
  1. Biarkan default (kalibrasi continuous) — terima distorsi, angka gerbang optimis.
  2. `BOT_CALIB_LIVE_SIZING=1` — gerbang jujur-executable; INTRADAY kemungkinan
     dinonaktifkan kalibrasi (konservatif, saldo aman).
  3. Solusi struktural akun (cent/risiko berbeda) tetap hak pemilik & tidak diusulkan
     melewati batas yang sudah ditetapkan.
- Artefak: `xau-paper/research/run_r5_lotfloor.py`, `xau-paper/reports/R5_LOTFLOOR.json`.

## RN-014 — R-18: Format Bull/Bear Case + Invalidasi ke Laporan Sistem Lama (2026-12-15)

### Tujuan
Adopsi guardrail #3 Blueprint (setiap laporan analisa WAJIB memuat Bull Case DAN Bear
Case + level invalidasi) ke dua laporan sistem lama, tanpa mengubah logika sinyal:
1. `bot.py` — blok "Analisa 5 Lapis XAUUSD" di pesan Telegram OP manual
   (`analyze_xau_5layer_df` + `_format_xau_5layer_telegram`).
2. `revo_analyst.py` — pesan OP Pribadi (`analyze` + `format_message`).

### Desain (deterministik, kausal, tanpa field baru dari luar)
- Semua kasus diturunkan dari data yang SUDAH dihitung laporan (bias HTF, BSL/SSL,
  zona fib leg terakhir, SL rencana). Tidak ada look-ahead, tidak ada LLM.
- Kedua kasus selalu ada (juga saat verdict NO TRADE / NONE) — guardrail menolak
  laporan satu-sisi.
- Invalidasi: LONG batal bila tutup candle < level support/SSL; SHORT batal bila
  tutup candle > level resistance/BSL. Angka eksplisit di pesan.

### Lantai validasi
- Tes baru `tests/test_r18_bull_bear.py`: kedua kasus non-empty + invalidasi
  terurut + kedua formatter memuat BULL/BEAR/Invalidasi (bot & revo, data sintetis).
- Shadow: formatter dijalankan pada data sintetis via tes; perilaku sinyal/entry/
  exit TIDAK berubah (murni format pesan + field dict tambahan).

## RN-015 — SENTINEL Phase 3 (+Phase 4 first cut): Strategi Deterministik + Mesin Backtest Kausal (2026-12-15)

### Yang dibangun
- `sentinel/strategy/engine.py`: strategi **trend-pullback v0** deterministik & kausal
  (EMA20/50/200 + ADX>=20 + RSI + pullback reclaim; SL = swing 5-bar ± 0.5×ATR,
  cap 2.5×ATR; TP 2R; max_hold 48 bar; cooldown 8 bar). Semua sinyal WAJIB bawa SL.
- `sentinel/backtest/engine.py`: mesin backtest bar-per-bar **kausal** — entry open
  bar berikutnya, biaya friction (entry & exit adverse), ambiguitas intrabar diasumsikan
  **SL duluan** (pesimis), SEMUA order lewat `RiskEngine` dulu (sizing floor 0.01,
  overshoot 1.5x ditolak, kill-switch harian 3% LATCH, cap exposure) — sinyal ditolak
  dihitung jujur, tidak diam-diam diisi.
- 6 tes baru: determinisme, **kausalitas via invariansi truncation**, sisi SL wajib,
  sizing via RiskEngine, overshoot ditolak (bukan diam-diam dieksekusi), stress 2×
  tidak pernah lebih untung dari baseline. Total **171 tes hijau + self-test PASS**.

### Angka pertama di data asli (H1 Dukascopy, 43.824 bar, EKSPLORATORI full-sample)
| Varian | n | WR | PF | avg R | total R | MDD | ditolak |
|---|---|---|---|---|---|---|---|
| baseline ($1.000, 0.75%) | 626 | 34% | **0,90** | -0,07 | -46,4 | 41,5% | 445 (overshoot) |
| stress 2x | 597 | 32% | **0,74** | -0,20 | -118,2 | 94,8% | 439 + 1.617 kill-switch |
| saldo riil $1.853,10 | 797 | 36% | **0,98** | -0,01 | -11,6 | 33,1% | 185 (overshoot) |

### Interpretasi jujur
- **Strategi v0 BELUM punya edge** di full-sample eksploratori (PF < 1 di semua varian).
  Ini justru bukti SENTINEL bekerja: rem (RiskEngine, kill-switch, overshoot, stress)
  menahan kerugian dan mengungkap kegagalan SEBELUM uang riil.
- Dilarang menarik kesimpulan adopsi dari angka eksploratori (belum WF).
- Langkah Phase 4 penuh: WF multi-fold + kalibrasi param (adx_min, tp_r, max_sl_atr,
  cooldown) + gerbang bot; strategi diulang/divariasikan atau dibunuh berdasarkan bukti.

### Artefak
- `xau-paper/research/run_sentinel_phase3.py`, `xau-paper/reports/SENTINEL_PHASE3.json`.

---

## RN-016 — Audit Eksternal v4.9.11: 8 Klaim Diverifikasi ke Kode → v4.9.12 (2026-12-15)
**Status: TERADOPSI (7 klaim valid diperbaiki; 1 dibantah sebagian dgn bukti kode).**

### Metode
Setiap klaim audit eksternal dicek langsung ke baris kode `bot.py` v4.9.11 SEBELUM
ditegakkan — tanpa mengiyakan buta.

### Vonis per klaim
| # | Klaim | Vonis | Bukti / Tindakan |
|---|---|---|---|
| 1 | SCALPING: resample HTF dari PAXG mentah SEBELUM kalibrasi spot | **VALID (KRITIS, laten)** | `else`-branch: `resample_ohlcv(df_ent)` utk paxg/kraken terjadi sebelum `_finalize_xau_entry_df` → HTF & LTF beda basis. FIX: finalize dulu, baru resample. Laten karena SCALPING live off (`scalping_off`). |
| 2 | SCALPING tanpa handler `coinbase` (BTC/ETH → yfinance 59d) | **VALID (KRITIS, laten)** | Handler twelvedata/yfinance/paxg/kraken saja; `coinbase` pertama di source_groups → selalu `(None, None)`. FIX: handler coinbase + HTF resample utk coinbase. |
| 3 | Pesan manual menyarankan BE+ padahal ledger = 1 SL + 1 TP2 | **VALID** | `format_signal_message` selalu menyuntik `be_hint`. FIX: mode manual kini jujur — "Catatan ledger: ... TIDAK tercermin di statistik bot"; mode staged tetap. |
| 4 | Umur retry dari `sig['ts']` (waktu eksekusi), bukan bar close | **VALID** | Paritas dgn `_signal_age_min` (bar_ts + entry_sec); fallback ke `ts` utk baris tanpa `bar_ts`. 2 tes baru (cron telat → expired; cron telat tapi bar segar → terkirim). |
| 5 | `stale_max_min` tanpa entri 30m (INTRADAY → default 150 mnt) | **VALID** | Tambah `"30m": 90` (konsisten skala ~3× durasi bar). |
| 6 | Briefing 5-lapis tidak sinkron dgn TIMEFRAMES | **SEBAGIAN** | Label DIBANTAH — sudah jujur sejak v4.9.3 (`XAU_5LAYER_STYLES`). Substansi INTRADAY valid: briefing pakai entry M15 ≠ live M30. FIX: briefing INTRADAY pakai pasangan 4h→30m sendiri; label → M30. SWING tetap D1→H1 (desain sengaja, terdokumentasi v4.9.0). |
| 7 | `drift_vs_sl` membandingkan mid live vs entry ber-spread+slippage | **VALID (minor)** | Bias ≈ (spread/2+slip)/SL ≈ 1.8% dari toleransi 30% utk XAU. FIX: payload sinyal bawa `mid_entry`; drift guard bandingkan mid-vs-mid (`_sig_mid_reference`, payload lama direkonstruksi). |
| 8 | `_REJECTS` global tanpa breakdown instrument/mode | **VALID** | Tambah `_REJECTS_DETAIL` (`inst:mode:kategori`) via context `_set_reject_ctx` di `evaluate_signal` & loop kandidat `run_live`; dipersist `reject_counts_detail` + baris "Breakdown penolakan" di laporan audit. |

### Temuan hygiene tambahan (dari lari tes penuh)
- 5 tes versi lama (v4.9.4–v4.9.8) gagal SEJAK v4.9.10+ karena perbandingan leksikal
  string (`"v4.9.11" < "v4.9.4"`) dan 1 tes sumber v4.9.6 pakai marker kode usang —
  sudah diperbaiki (bandingkan versi numerik, marker disesuaikan).
- Total: **260 tes hijau + self-test PASS** (dulu 171 dengan 6+ merah senyap).

### Yang TIDAK diubah
- Klaim audit soal CALIB_LIVE_SIZING=0, sparse_positive, dan paritas filter 5-lapis vs
  backtest: sudah terdokumentasi RN-013/RN-002 sebagai keputusan pemilik & antrian
  riset — bukan bug baru; tidak diulang di rilis ini.

## RN-017 — R-17 Filter Parity Audit: Verifikasi Historis Gerbang Live-Only (2026-12-15)
**Status: PRELIMINER (arah positif utk filter 5-lapis; TIDAK cukup utk diklaim; DXY & DFII10 nyaris tidak pernah veto di 5 th data — kandidat penurunan status, keputusan pemilik).**

### Latar
Item terakhir antrian RN-002: 5 gerbang yang hanya jalan di live (`evaluate_signal`) tidak
pernah diuji di backtest — performa OOS kalibrasi berasal dari versi strategi lebih longgar
(audit v4.9.2 Bagian B-1; v4.9.4 Bagian 2-3). R-17 menguji 3 gerbang XAUUSD yang datanya
bisa direkonstruksi historis, replay point-in-time (slice HTF hanya bar tertutup sebelum
entry close; DFII10 lag 1 hari; DXY dari bar indikator tertutup):
1. `analyze_xau_5layer_df` (veto CHOPPY/LEWATI, beda bias, BREAKOUT ruang_atr < 0.75)
2. DFII10 (delta 6-obs >= 0.15 & skor < max(th+8, 74))
3. DXY 1h impulse (surge/crash z>=0.85, rsi>=58/<=42 & (BREAKOUT atau skor < max(th+10, 78)))

### Metode
`xau-paper/research/filter_parity_lib.py` (mirror gerbang, tanpa bot.py di jalur kritis) +
`run_r17_filter_parity.py` (WF 4-fold identik `run_calibration`: grid sl(2.0,2.3,2.6) x
tp(3.0,3.8,4.8,6.0), IS-pick per fold, OOS stitched, stress 2x OOS, MC pada OOS saja).
Varian: baseline / G_5layer / G_dfii10 / G_dxy / G_all (gerbang dilewati jujur bila data
tidak tersedia; anti-multiple-testing: SEMUA varian dilaporkan). Data: Dukascopy XAUUSD
H1 43,824 bar + H4 (2021-12 → 2026-11), DFII10 FRED 1,277 obs (2021-11 → 2026-12-11),
DXY yfinance 1h 14,337 bar (hanya 2 th terakhir — cakupan parsial, dilaporkan jujur).

### Hasil (stitched OOS 4 fold)
| Varian | n | PF | passes | stress 2x | MC prob | Veto |
|---|---|---|---|---|---|---|
| baseline | 83 | 0.856 | 1/4 | 0.813 | 23% | — |
| G_5layer | 80 (-3) | 0.903 (+0.05) | **2/4** | 0.857 | 33% | 54 |
| G_dfii10 | 83 (+0) | 0.856 (+0.00) | 1/4 | 0.813 | 23% | **0** |
| G_dxy | 83 (+0) | 0.856 (+0.00) | 1/4 | 0.813 | 23% | **0** |
| G_all | 80 (-3) | 0.903 (+0.05) | **2/4** | 0.857 | 33% | 54 |

Semua varian memilih th=66 sl=2.6 tp=6.0 di seluruh fold.

### Vonis
- **Filter 5-lapis**: satu-satunya gerbang yang benar-benar memveto (54 dari 304 sinyal
  replay, ~18%). Arah positif konsisten: PF +0.05, passes 1/4 → 2/4, stress 2x +0.04.
  NAMUN delta PF +0.05 pada n=80 < 40-klaim dan tak ditopang uji signifikansi —
  **TERLALU KECIL UNTUK DIKLAIM sebagai penambah edge**. Bukti mendukung mempertahankannya
  di live sebagai *risk-reducer* (membuang 18% sinyal tanpa merusak PF stitched).
- **DFII10 & DXY**: 0 veto pada 1,797 / 912 bar replay yang tercakup. Dua kemungkinan:
  (a) kondisi veto memang hampir tak pernah terjadi bersamaan dgn sinyal skor-rendah di
  5 th ini, (b) gerbang efektifnya no-op (fail-open sering, threshold skor terlalu tinggi).
  Di data ini keduanya **tidak memberi proteksi maupun kerugian yang terukur** — kandidat
  diturunkan status ke informasional (tetap tampil di Telegram, bukan hard-blocker).
  **Keputusan pemilik** — tidak diubah unilateral (disiplin docs → uji → shadow → produksi).
- Baseline menegaskan temuan RN-015: mesin tren H4→H1 tanpa SENTINEL tidak punya edge
  (PF stitched 0.86, 1/4 fold lulus) — filter tidak menyelamatkan strategi yang lemah.

### Catatan jujur
- Cakupan DXY hanya 2 th terakhir (yfinance 730d) — 0 veto mungkin berbeda utk 2022-2023
  (rezim DXY naik tajam). Bila suatu saat DXY 1h historis > 2 th tersedia, rerun murah.
- Gerbang BTC 1h (ETHUSD) di luar lingkup (ETHUSD nonaktif kalibrasi; RN-016 sudah mencatat).
- Fetch DFII10 via urllib dari sandbox timeout; data diperoleh via endpoint fredgraph.csv
  (header `observation_date,DFII10` — parser `dfii10_build_series` toleran) dan di-cache ke
  `xau-paper/data/dfii10_daily.csv`. Validasi: 1,277 obs, spot-check 6 tanggal cocok nilai
  FRED asli, nol lonjakan antar-hari > 1.5, delta point-in-time teruji.
- 7 tes unit baru (`tests/test_r17_filter_parity.py`) termasuk uji kausalitas
  (korupsi bar masa depan tidak mengubah vonis masa lalu) & slice HTF bar-tutup-saja.
  Total: 267 tes hijau. bot.py tidak disentuh — tidak ada bump versi.

## RN-018 — Audit Eksternal v4.9.12: 8 Klaim Diverifikasi ke Kode → v4.9.13 (2026-12-15)
**Status: TERADOPSI (6 klaim valid diperbaiki; sisanya temuan bagian 3 sudah tercakup RN-002/RN-013/RN-017 — bukan bug baru).**

### Metode
Setiap klaim dicek ke baris kode `bot.py` v4.9.12 sebelum ditegakkan. Rangkuman R-17
(RN-017) dirilis di commit yang sama sebelumnya (`7346570`) — melengkapi jawaban
audit soal "4 gate live tidak pernah di-backtest": kini ada bukti empiris 5 tahun
(filter 5-lapis veto 18% dgn arah positif; DXY/DFII10 zero-veto → kandidat
informasional, keputusan pemilik).

### Vonis per klaim
| # | Klaim | Vonis | Bukti / Tindakan |
|---|---|---|---|
| 1 | `fetch_twelvedata` akses `r.status_code` tanpa cek None (host cooldown 403/451 → AttributeError tertelan → fetch gugur SENYAP) | **VALID** | `_http_get` return None saat cooldown/timeout/exception. FIX: `if r is None: break` + log eksplisit sebelum fallback sumber berikutnya. |
| 2 | `retry_pending_notifications` drift vs `float(sig_entry)` (ber-spread+slippage), SELECT tanpa `direction` | **VALID** | Tabel signals tidak simpan mid_entry → referensi mid direkonstruksi jalur legacy `_sig_mid_reference` (butuh direction → ditambah di SELECT). Paritas penuh dgn drift guard run_live v4.9.12. |
| 3a | Double-count penolakan: `cooldown_ok` note_reject("portfolio") + `run_live` note_reject("cooldown") | **VALID** | `cooldown_ok` kini return `(ok, alasan)` ('open'/'dup_bar'/'portfolio'/'cooldown_age'); pencatatan pindah ke pemanggil — tepat 1x per penolakan. |
| 3b | `scalping_off`/`intraday_off` dicatat sebelum `_set_reject_ctx` → breakdown menempel ke (inst,mode) iterasi sebelumnya | **VALID** | `_set_reject_ctx(inst, mode)` dipindah ke atas iterasi loop kandidat. |
| 3c | `htf_idx < 80` di evaluate_signal return None senyap | **VALID (minor)** | Tambah `note_reject("warmup")` — penolakan warmup HTF kini terlihat di breakdown. |
| 4 | Fallback `_ent_sec` 5-lapis `"INTRADAY": 900`, harusnya 1800 | **VALID (minor)** | FIX: 1800 (entry_sec M30 di TIMEFRAMES) — sesi/label 5-lapis tidak lagi meleset 1 bar saat diff timestamp gagal. |
| — | Bagian 3: CALIB_LIVE_SIZING=0, lot-floor $1,853.10, filter stacking, bucket korelasi, reset shadow per versi | **BUKAN BUG BARU** | Semua sudah terdokumentasi & tersegregasi: R-5 (v4.9.10) menyediakan `BOT_CALIB_LIVE_SIZING` (default OFF = keputusan pemilik RN-013), R-17 (RN-017) kini memberi bukti historis gate 5-lapis/DXY/DFII10, breakdown penolakan v4.9.12 adalah alat ukur yang disarankan audit sendiri. Keputusan menyalakannya / menurunkan status gate = milik pemilik. |

### Hasil
8 tes baru (`tests/test_v4913_audit8_fixes.py`): None-safety TwelveData, drift mid di
retry (2 tes), kontrak (ok, alasan) + tanpa pencatatan internal, urutan ctx off-flags,
kategori warmup, fallback _ent_sec. Fixture 3 file tes lama ditambah kolom `direction`
(skema kanonik memang selalu memilikinya). Total: **275 tes hijau + self-test PASS**.
Tidak ada perubahan logika sinyal/sizing/risk — hanya integritas data & observabilitas.

---

## RN-019 — v4.9.14: Eksekusi 3 Keputusan Pemilik (Live-Sizing Backtest, Demosi Gate Makro, Solusi Cent-Account)

**Tanggal:** 2026-12-15 | **Status: TERADOPSI** (semua disetujui pemilik: "1,2,3")
**Kommit:** v4.9.14 | **Jenis:** produksi (demosi gate) + riset (backtest) + konfigurasi/playbook

### Konteks
Di akhir v4.9.13 (RN-018) diajukan 3 keputusan pemilik. Pemilik menyetujui ketiganya.

### Keputusan 1 — Satu backtest jujur dengan `BOT_CALIB_LIVE_SIZING=1`
Dijalankan 2026-12-15T04:02Z, mode `backtest` (SWING + SCALPING + INTRADAY, semua
instrumen). **Caveat jujur lingkungan:** sandbox tanpa `TWELVEDATA_API_KEY` → histori
jatuh ke PAXG/Coinbase/yfinance yang lebih pendek; karenanya hasil INTRADAY =
"insufficient history" di sandbox. SWING/SCALPING cukup datanya untuk vonis arah.

| Instrumen:Mode | Status | Folds | OOS trades | OOS PF | OOS MC | Catatan |
|---|---|---|---|---|---|---|
| XAUUSD:SWING | **DISABLED** | 0/3 | **0** | 0.00 | 0% | **0 trade bahkan in-sample** — semua mati di lot-floor $20.85. Pembunuh #1 terkonfirmasi empiris. |
| NAS100:SWING | DISABLED | 3/4 | 9 (<12) | 1.94 | 83% | Sinyal cukup baik tapi sampel OOS di bawah syarat (data sandbox lebih pendek). |
| BTCUSD:SWING | DISABLED | 1/4 | 18 | 1.27 | 65% | Gagal fold. |
| ETHUSD:SWING | DISABLED | 2/4 | 16 | 1.15 | 60% | Gagal fold. |
| XAUUSD:SCALPING | DISABLED | 1/3 | 4 | 1.56 | 0% | OOS <5 → MC in-sample dilarang (v4.9.3 #8). |
| NAS100:SCALPING | DISABLED | 1/3 | 7 | 0.44 | 18% | Lembar. |
| **BTCUSD:SCALPING** | **ENABLED** | 2/4 | **23** | **2.20** | **96%** | WR 55.3%, SQN 2.26, MDD 1.4%, STRESS2X 1.85 — **satu-satunya yang selamat dengan sizing riil di data sandbox**. |
| ETHUSD:SCALPING | DISABLED | 2/4 | 19 | 1.14 | 56% | Gagal fold. |
| Semua:INTRADAY | skip | — | — | — | — | "insufficient history" di sandbox (TwelveData absen). **Wajib diulang dari mesin pemilik** — di sana RN-013 sudah mencatat OOS PF 0.99/MC 51% dgn live sizing. |

**Vonis:** ilusi kalibrasi $10k terkonfirmasi di lapangan — XAUUSD:SWING mati total
(bukan "sinyal jarang", melainkan nol eksekusi) pada akun Standard; BTCUSD:SCALPING
adalah satu-satunya kombinasi yang terbukti executable pada saldo $1,853.10 di data
yang tersedia. File `calibrated_params_v4_2.json` hasil run ini TIDAK di-commit
(gitignored); produksi tetap memakai params pemilik hingga kalibrasi ulang dari
mesin pemilik.

### Keputusan 2 — Demosi DXY & DFII10 jadi INFORMASIONAL
Bukti R-17 (RN-017): 0 veto di replay WF 5 tahun → gerbang nyaris tak pernah aktif;
hard-veto hanya memotong paritas live-vs-backtest tanpa bukti manfaat.
- `evaluate_signal`: blok DXY & DFII10 kini hanya hard-veto jika `DXY_VETO` /
  `DFII10_VETO` aktif. Default: **INFORMASIONAL** (log `[eval] ... info: ...`, tidak
  memblokir, tidak dihitung penolakan).
- Kill-switch pemulihan hard-veto: `BOT_DXY_VETO=1` / `BOT_DFII10_VETO=1`.
- Gerbang **5-lapis TETAP hard-veto** (satu-satunya dgn bukti arah positif R-17).
- `BOT_VERSION` → v4.9.14 (perubahan perilaku live).

### Keputusan 3 — Solusi cent-account + kunci matematis
- Akun MT5 Cent Headway (1.0 lot = 1 oz, `XAU_PIP_VALUE=1.0`): SL $28 pada saldo
  $1,853.10 / risiko 0.75% → lot **0.49**, risiko riil **$13.72 = 0.7404%** — diterima
  tanpa penolakan overshoot. **Tidak ada perubahan logika `calc_lot`** — murni konfigurasi.
- Playbook lengkap + langkah verifikasi spesifikasi kontrak broker:
  `docs/CENT_ACCOUNT_PLAYBOOK.md`.
- Dikunci 5 tes presisi (`tests/test_v4914_demote_macro_gates.py`): varian USD
  ternormalisasi, varian native USc (BOT_BALANCE=185310 + pip 100 → identik),
  penolakan Standard SL $28, batas tepat SL $20 (warn tanpa tolak), SL $12 presisi.

### Hasil
10 tes baru hijau + assert versi → (4,9,14). Tanpa perubahan sinyal/entry/sizing;
yang berubah: 2 gerbang makro XAUUSD turun jadi informasional (default), flag
kill-switch tersedia untuk pemulihan. Disiplin risiko 0.75%/0.5%, kunci mingguan 3%,
hibernasi 3-SL — semua tidak disentuh.

---

## RN-020 — v4.9.15: R-19 Filter Relax Audit — vonis klaim "filter ketat saling menjegal & membuang sinyal bagus"

**Tanggal:** 2026-12-15 | **Status: TERADOPSI (riset); klaim eksternal DIBANTAH oleh data**
**Kommit:** v4.9.15 | **Jenis:** riset + knob riset default-off (perilaku produksi tidak berubah)

### Pertanyaan riset
Audit eksternal (v4.9.11 & v4.9.12) berulang kali mengklaim filter `evaluate_bar_pair_arrays`
"saling menjegal" (adx_collapsing, slope EMA20 wajib searah di pullback, fakeout_hurst < 0.44)
sehingga sinyal seret. Selama ini ditolak diperbaiki tanpa bukti. R-19 menjawabnya dengan data.

### Metode
- Knob riset env dibaca RUNTIME di `evaluate_bar_pair_arrays` (default = produksi ketat):
  `BOT_FX_ADX_COLLAPSE_OFF`, `BOT_FX_PB_SLOPE_OFF`, `BOT_FX_HURST_MIN` (default 0.44).
- WF 4-fold Dukascopy XAUUSD H1/H4 5 tahun; parameter per-fold dipilih dari in-sample saja;
  OOS di-stitch; SEMUA varian dilaporkan (anti multiple-testing). Identik pola R-15/R-17.
- 5 varian: baseline, V_adx, V_slope, V_hurst (0.40), V_all.

### Hasil (`xau-paper/reports/R19_FILTER_RELAX.json`)
| Varian | Raw sinyal | OOS n | OOS PF | ΔPF | Passes | Stress2x | MC |
|---|---|---|---|---|---|---|---|
| baseline (produksi) | 942 | 85 | 0.94 | — | 2/4 | 0.89 | 39% |
| V_adx (tanpa veto collapse) | 948 (+6) | 85 (+0) | 0.94 | +0.00 | 2/4 | 0.89 | 39% |
| V_slope (tanpa syarat slope) | 1284 (+342) | 105 (+20) | 0.84 | **−0.10** | 1/4 | 0.93 | 19% |
| V_hurst (0.40) | 964 (+22) | 89 (+4) | 0.97 | +0.03 | 2/4 | 0.92 | 41% |
| V_all | 1315 (+373) | 111 (+26) | 0.80 | **−0.14** | **0/4** | 0.95 | 12% |

### Vonis
1. **Klaim "filter membuang sinyal bagus" DIBANTAH**: melonggarkan filter menambah sinyal
   (+342 raw di V_slope) tetapi MENURUNKAN PF OOS (−0.10) dan passes (2/4→1/4); kombinasi
   semua varian jauh lebih buruk (PF 0.80, passes 0/4, MC 12%). Sinyal tambahan itu
   adalah sinyal jelek yang sebelumnya berhasil disaring.
2. **Veto adx_collapsing hampir tak pernah menjadi penentu** (raw +6, OOS +0) — klaim
   bahwa ia "membunuh pullback" tidak didukung data.
3. **V_hurst**: +0.03 PF pada +4 sinyal — di bawah ambang layak-klaim (perubahan dgn
   n efektif sekecil ini tidak dapat dibedakan dari noise); TIDAK diusulkan ke produksi.
4. **Kesimpulan praktis**: sinyal seret TIDAK disebabkan filter mesin. Akar terverifikasi:
   lot-floor akun Standard (R-5/RN-013/RN-019: XAUUSD:SWING 0 trade live-sizing) dan
   selektivitas skor — keduanya sudah ditangani/didokumentasikan. Filter ketat dipertahankan.

### Hasil teknis
- 7 tes baru (`tests/test_r19_filter_knobs.py`): knob dibaca runtime, veto collapse aktif
  di produksi & floor adx<18 tetap saat knob on, slope-hijau berjalan bersih & deterministik,
  ambang hurst dari env dgn default 0.44, hasil tanpa-env ≡ env eksplisit produksi, versi.
- Perilaku produksi v4.9.15 identik v4.9.14 (knob default off); bump versi mengikuti
  preseden R-5 (fitur riset yang mengubah angka gerbang bila dinyalakan).
- Total: 292 tes hijau + self-test PASS.

## RN-021 — R-20: Audit Modul Eksternal "XAUUSD-ZF ENGINE (V16.4-XAU)" (v4.9.15, riset-only)

**Konteks.** Pemilik menerima modul drop-in eksternal ("kolabarsaikan atau buat bot baru")
yang mengklaim: (a) tambalan bug v4.9.12, (b) paritas penuh live<->backtest dgn gerbang makro,
(c) mesin sinyal baru (drift ternormalisasi ATR `D_res`, indeks kerapuhan `ZF_xau`,
OU snap-back, turunan kedua kausal EMA5, setup `ZF_SNAPBACK`), dipasang via
`install_into_bot(globals())` (monkeypatch namespace bot).

### Vonis klaim per klaim (diverifikasi ke kode aktual)

| Klaim modul | Vonis | Bukti |
|---|---|---|
| Patch `fetch_twelvedata` guard `r is None` | SUDAH DIPERBAIKI sejak v4.9.13 | bot.py:912-913 |
| Patch `retry_pending_notifications` pakai `_sig_mid_reference` | SUDAH DIPERBAIKI sejak v4.9.13 | bot.py:3645-3647 |
| Patch anti double-count portfolio/cooldown | SUDAH DIPERBAIKI sejak v4.9.13 (`cooldown_ok -> Tuple[bool,str]`) | bot.py:4080/4157 |
| Patch fallback `_ent_sec` INTRADAY 1800 | SUDAH DIPERBAIKI sejak v4.9.13 | bot.py:2331 |
| Menghapus hard-gate 5-lapis | KONTRA keputusan pemilik R-17/RN-017 | 5-lapis satu-satunya filter dgn bukti arah positif di WF 5 th |
| Hard gate DXY/DFII10 di evaluator | KONTRA keputusan pemilik RN-019 | DXY/DFII10 sudah didemosi jadi informasional default |
| `BOT_ZF_LIVE_SIZING` default ON | KONTRA kebijakan kill-switch | fitur perubahan angka gerbang wajib default-off (RN-008/013) |
| Arsitektur monkeypatch `install_into_bot` | DITOLAK | meregres 292 tes hijau & jalur produksi terverifikasi |
| Sizing fallback (retry tanpa tier_mult saat reject) | BUTUH KEPUTUSAN PEMILIK | melonggarkan risiko efektif secara implisit |

### Uji head-to-head (R-20, `xau-paper/research/run_r20_zf_engine.py`)

Metodologi identik R-15/R-17/R-19: WF 4-fold Dukascopy H1/H4 5 tahun, grid & fold sama
persis utk kedua mesin, parameter dipilih in-sample saja, OOS di-stitch, semua varian
dilaporkan. Modul ditranskrip verbatim ke `xau-paper/research/zf_engine_lib.py`
(dgn `set_bot_namespace()` menggantikan monkeypatch) — **bot.py TIDAK disentuh**.

| Mesin | OOS n | OOS PF | Passes | Stress2x | MC | PF full-periode | Raw |
|---|---|---|---|---|---|---|---|
| Produksi (`evaluate_bar_pair_arrays`) | 85 | 0.94 | **2/4** | **0.89** | **39%** | **1.02** | 942 |
| ZF (V16.4-XAU) | 168 (+83) | 0.95 (+0.02) | **1/4** | 0.88 | 34% | 0.95 | 2689 (~2.9×) |

Detail fold ZF (th=74, sl=2.3, tp=3.8): GAGAL (n=37 pf=0.95), GAGAL (n=48 pf=0.89),
LULUS (n=41 pf=1.05), GAGAL (n=42 pf=0.92).

### Vonis

**KLAIM "ZF ENGINE LEBIH BAIK" DIBANTAH OLEH DATA.**
1. PF OOS +0.02 pada +83 sinyal = statistik identik (jauh di bawah ambang layak-klaim;
   kriteria R-20 mensyaratkan PF > baseline, passes tidak lebih buruk, stress2x >= 1.0 —
   ZF gagal 2 dari 3).
2. Passes fold 1/4 < 2/4 produksi; PF full-periode 0.95 < 1.02.
3. Frekuensi sinyal ~2.9× dgn PF sama = untuk akun $1,853.10 murni kerugian: biaya
   transaksi 2.9× lipat dan jauh lebih banyak sinyal mati di lot-floor calc_lot.
4. Gerbang fracture `zf>0.92` memang terjangkau secara matematis
   (max zf = 0.45 + 0.35 + 0.20*(2.8-1)/2 = 0.98) — diverifikasi tes — tetapi itu tidak
   menyelamatkan performa OOS-nya.

**Keputusan integrasi: TIDAK DIPASANG.** Mesin produksi saat inilah yang ditopang bukti.
`zf_engine_lib.py` + runner disimpan sebagai pustaka riset (research-only), bot.py tetap
v4.9.15 tanpa perubahan. 6 tes baru (`tests/test_r20_zf_engine.py`): boundedness & label,
kausalitas vol_stress (nol lookahead), rumus OU persis, gerbang fracture fungsional di batas
spread `max_spread_mult*base_sp`, determinisme, isolasi riset (bot.py bebas simbol ZF).
Total: 298 tes hijau + self-test PASS. Tanpa bump versi (bot.py tidak berubah).

## RN-022 — v4.9.16-XAU-NAS: Fokus Instrumen XAUUSD+NAS100 & Integrasi Zuhri Formalism (keputusan pemilik)

**Keputusan pemilik**: fokus eksklusif XAUUSD & NAS100; BTCUSD/ETHUSD dihapus bersih;
Zuhri Formalism dual-engine (XAUUSD-ZF V16.4 / NAS100-ZF V16.5) diintegrasikan ke mesin
produksi dengan paritas backtest-vs-live by construction. Ini keputusan pemilik setelah
R-20 (RN-021) — catatan jujur: hasil WF XAUUSD ZF-eksternal (lib riset) tidak mengungguli
baseline, tetapi spesifikasi integrasi ini BEDA (poin resonansi tambahan di skor sb/ss +
jalur ZF_SNAPBACK terkontrol skor 72-92), sehingga diukur ulang sendiri (di bawah).

### Perubahan
1. **Penghapusan BTCUSD/ETHUSD bersih**: INSTRUMENTS, GLOBAL (spread/slippage/fee),
   `_BTC_CACHE`, cabang mikrostruktur crypto, `_btc_intraday_impulse`, gate ETH-vs-BTC
   di evaluate_signal, tampilan btc_macro di Telegram. Handler coinbase PAXG untuk
   XAUUSD DIPERTAHANKAN. Guard anti-crash: `load_calibrated_params` membuang key
   instrumen yang sudah dihapus; `monitor_open_trades` mengarsipkan posisi warisan
   (`ARCHIVED_REMOVED`) alih-alih KeyError.
2. **NAS100:INTRADAY insufficient history diperbaiki**: history 30m yfinance dibatasi
   ~59 hari (~650 bar) sementara syarat lama 12000 bar -> min_ent 650; HTF diambil
   TERPISAH dari 1h 720d lalu di-resample H4 (EMA200 & struktur H4 matang penuh);
   twelvedata ikut jendela 5000; fold-3 kini n_ent>=3000; min_trades IS 5->4.
3. **ZF dual-engine di evaluate_bar_pair_arrays** (flags: BOT_ZF_ENGINE=1,
   BOT_ZF_ALLOW_SNAPBACK=1, BOT_ZF_5LAYER_VETO=0): poin resonansi kausal
   (d_res entry/HTF bertanda, vel/accel pada kurva Gaussian 5-bar sigma=1.2 kausal,
   decay dari ER, tabel poin per-instrumen XAUUSD/NAS100) ditambahkan ke sb/ss
   SEBELUM seleksi threshold; ZF_SNAPBACK = jalur reversion ekstrem (adx<34,
   d_res>=1.45, mad_z>=1.85, rsi>=66, dsb.) HANYA bila sinyal tren normal gagal,
   skor konservatif min(92, max(th,72)+4*decay); skip counter-HTF/overextended
   TAPI tetap dijegal OB-block & room-block HTF. Karena berada di evaluator tunggal,
   WF precompute & live evaluate_signal 100% sinkron.
4. **Veto 5-lapis jadi env-gated** (default informasional): hasil 5-lapis tetap
   dihitung utk Telegram & tier A+; hard-veto hanya bila BOT_ZF_5LAYER_VETO=1.
5. **SL grid per instrumen di run_calibration** (XAUUSD lebih rapat agar lolos
   calc_lot di $1,853.10; NAS100 sendiri) + tp_grid manual SCALPING (2.6-4.8).
6. **Workflow**: opsi dispatch `backtest` + BOT_CALIB_LIVE_SIZING=1 otomatis saat
   mode backtest -> calibrated_params di state-data terkalibrasi ulang bersih.

### Uji dampak (WF 4-fold Dukascopy XAUUSD H1/H4 5 th, grid lama 2.0-2.6 — apple-to-apple dgn R-19/R-20)
| Mesin | OOS n | OOS PF | Passes | Stress2x | MC | PF full |
|---|---|---|---|---|---|---|
| v4.9.15 (produksi lama) | 85 | 0.94 | 2/4 | 0.89 | 39% | 1.02 |
| **v4.9.16 (ZF terintegrasi)** | 91 | 0.94 | **2/4** | 0.90 | 37% | 0.99 |

**Vonis jujur: NETRAL** — +6 sinyal OOS, PF & passes identik, MC/full_pf dalam noise.
Integrasi TIDAK menurunkan kualitas XAUUSD pada grid lama. Manfaat yang diharapkan
ada di jalur yang sebelumnya mati total: NAS100:INTRADAY (fetch fix) dan sinyal
XAUUSD yang selamat dari lot-floor berkat SL grid rapat + snapback — keduanya butuh
kalibrasi ulang dgn data TwelveData dari mesin pemilik untuk diverifikasi.

### Verifikasi
- 298 tes hijau + self-test PASS + py_compile OK.
- Tes diupdate jujur mengikuti realita baru (bucket korelasi XAUUSD/NAS100, news/
  rollover/weekend untuk index, cache BTC dihapus, parsing versi ber-suffix,
  biaya replay per-instrumen pakai NAS100).
- Isolasi monkeypatch TETAP dilarang (tes r20): bot.py tidak mengimpor modul
  drop-in eksternal; ZF diimplementasikan native di mesin produksi.

## RN-023 — v4.9.17-XAU-NAS: XAUUSD:INTRADAY History Fetch (5500 bar) — instruksi pemilik

### Akar masalah
Kalibrasi CI (run 49481731904) menunjukkan XAUUSD:INTRADAY gagal karena syarat lama
`min_ent = 12000` bar 30m mustahil dipenuhi:
- TwelveData: paginasi plan mentok ~9.999 bar (SWING H1 dapat 9.999; 30m 12.000 tak tercapai).
- PAXG (Binance): 12.000 raw → ~8.100 pasca-filter CME (weekend + jam 17 NY) — tetap < 12.000.
Kedua sumber selalu ditolak → mode INTRADAY XAUUSD tidak pernah terkalibrasi.

### Perbaikan (native di bot.py `_fetch_from_src`, pola sama dgn fix NAS100 v4.9.16)
- `min_ent = min_bars_override if min_bars_override else 5500` (±114 hari 30m, cukup 4 fold WF).
- TwelveData: `outputsize = 10000` (paginasi 3×5000).
- PAXG: `tgt = max(min_ent, 11000)` raw (±7.400 pasca-CME ≥ 5500) dgn `max_batches = 12`.
- HTF tetap di-resample dari `df_ent` TERKALIBRASI di ekor fungsi (sanitize + multiplier/offset baku).
- SWING/SCALPING/NAS100/live-path (history=False) TIDAK berubah; `fetch_twelvedata` tidak disentuh.
- Catatan arsitektur: permintaan pemilik menyasar `_zf_fetch_from_src` di `zf_xau_nas_engine.py`
  (modul drop-in INERT — tidak diimpor bot.py). Sesuai preseden RN-022 (integrasi native),
  fix diimplementasikan native di bot.py; arsip drop-in ikut disinkronkan agar konsisten.

### Verifikasi
- 6 tes baru (`tests/test_v4917_xau_intraday_fetch.py`): TD out=10000/min=5500, PAXG tgt=11000/
  batches=12, min_bars_override dihormati, NAS100 & non-history & SWING tak berubah.
- 304 tes hijau + self-test ALL ASSERTIONS PASSED + py_compile OK.
- Dampak kalibrasi penuh (apakah XAUUSD:INTRADAY lolos WF) diuji via workflow MODE=backtest
  BOT_CALIB_LIVE_SIZING=1 — hasil jujur dilaporkan apa adanya.

## RN-024 — v4.9.17: Reliabilitas Penjadwal — repository_dispatch + Slot Cadangan (keputusan pemilik: opsi 3)

### Fakta pengamatan (2026-12-15)
- 30 run terakhir: 0 dipicu `schedule`; run terjadwal terakhir 2026-12-14T20:39Z;
  6 slot cron berturut-turut bolong hari ini (06:03–07:18 UTC). Workflow state = active.
- Kemarin pun eksekusi tidak pernah pas grid (17:14, 17:40, 17:56, 17:59, 20:39).
- Penyebab: keterbatasan infrastruktur GitHub Actions — run terjadwal tertunda/di-drop
  saat load tinggi. Bukan bug kode; workflow sehat.

### Perubahan (workflow-only; bot.py & versi tidak disentuh)
1. Trigger baru `repository_dispatch: types: [bot-tick]` — menerima tick dari penjadwal
   eksternal (cron-job.org/UptimeRobot) via fine-grained PAT (Contents: rw).
2. `MODE` kini `inputs.mode || client_payload.mode || 'live'` — tick eksternal selalu live.
3. Slot cadangan cron ekstra `:09` dan `:39` (total 7 slot/jam; semua menit bukan kelipatan 5,
   sesuai tes anti-round-minute). Repo publik → Actions minutes tidak dibatasi kuota.

### Strategi berlapis
- Lapisan dasar: cron GitHub 7 slot/jam.
- Lapisan presisi: external scheduler 15 menit (±detik) → repository_dispatch.
- Lapisan reaktif: workflow_run pasca-audit + push.
- Semua satu grup concurrency `bot-pipeline-${{ github.ref }}` (cancel-in-progress: false)
  → tidak pernah ada dua bot berjalan serentak; state DB/JSON aman.

### Panduan setup pemilik
- `docs/EXTERNAL_SCHEDULER_SETUP.md` — PAT fine-grained (hanya repo ini, Contents: rw),
  konfigurasi cron-job.org (URL/headers/body), verifikasi, rotasi token, troubleshooting.

### Verifikasi
- Tes workflow existing tetap hijau (cron off-round-minute, `workflow_run:` ada, dead-man).
- 304 tes passed; perubahan murni YAML — bot.py byte-identik.

### RN-024 Revisi (keputusan pemilik): workflow_dispatch, bukan repository_dispatch
Pemilik memilih pemicu `workflow_dispatch` dari cron-job.org agar Fine-Grained PAT
cukup **Actions: Read and write** (tanpa `Contents: write`):
- Blok `repository_dispatch` Dihapus kembali dari `signal_bot.yml`.
- `workflow_dispatch` existing dipertahankan (inputs.mode, default live) — dipakai
  penjadwal eksternal dengan body `{"ref":"main","inputs":{"mode":"live"}}`.
- `concurrency: bot-pipeline-${{ github.ref }}` + `cancel-in-progress: false`
  dieksplisitkan sebagai jaminan: run antrean tidak memotong penulisan state-data/db.
- Schedule cron GitHub (7 slot: 3,9,18,24,33,39,48) tetap sebagai cadangan pasif.
- Jadwal eksternal: `1,16,31,46 * * * *` UTC (M15 close +1 menit).
- Tes penjaga baru: kontrak workflow_dispatch + concurrency + schedule
  (`test_forensic_bot.py::test_external_scheduler_workflow_dispatch_contract`).
- Panduan lengkap: `docs/EXTERNAL_SCHEDULER_SETUP.md`.

## RN-025 — R-25 Synthetic Dice Lab (2026-12-15)

**Pertanyaan:** apakah ada keluarga strategi apapun yang bisa mengalahkan indeks sintetis
ber-volatilitas konstan (profil VOL_88 Headway) SETELAH biaya spread, tanpa data broker?

**Metode:** Monte Carlo random-walk log-normal, vol tahunan 88% (σ_bar M15 = 0.88×√(15/525600)),
spread 137 poin dari harga ~1.059.215 (0.01293% per putaran), SL=2σ_bar, TP=3σ_bar (RR 1:1.5),
120 jalur × 8.000 bar M15, seed tetap 2501. 6 keluarga strategi: MA-cross 20/50, momentum ROC20,
z-score mean-reversion (±2σ), RSI(14) 30/70, Bollinger breakout (20,2), dan **kontrol acak**
(entry acak tiap ~40 bar). Tanpa lookahead: sinyal di close, eksekusi di close, P&L memakai
harga aktual (bukan nilai SL/TP yang dibulatkan).

**Hasil (±330.000 trade):** semua keluarga strategi PF < 1.

| Strategi | n | WR | PF | avg R/trade |
|---|---|---|---|---|
| Bollinger breakout | 41.806 | 42.3% | 0.994 | −0.004 |
| MA-cross 20/50 | 93.923 | 42.2% | 0.986 | −0.011 |
| Momentum ROC20 | 87.215 | 42.0% | 0.979 | −0.016 |
| Kontrol acak | 18.666 | 41.8% | 0.977 | −0.017 |
| Z-score reversion | 36.293 | 42.0% | 0.977 | −0.018 |
| RSI 30/70 | 51.948 | 41.9% | 0.973 | −0.021 |

**Verdict:** PADA DADU JUJUR (random walk murni), TIDAK ADA strategi yang untung setelah
spread — termasuk kontrol acak, yang membuktikan simulator tidak bias (iterasi pertama lab
justru menangkap bias recorder sendiri: pencatatan SL/TP konstan menghasilkan "PF 1.06 palsu";
setelah P&L harga aktual, semua jatuh di bawah 1.0). Implikasi:

1. **VOL_88/TOT_100 tanpa data historis = tidak bisa diuji, dan prior tidak mendukung** —
   satu-satunya sisi untung yang mungkin adalah struktur non-acak di RNG broker, yang hanya
   bisa dibuktikan dengan data Headway sendiri. Keputusan pemilik menunda VOL_88 terkonfirmasi
   rasional (bukan menyerah — disiplin bukti).
2. **Peringatan perlindungan:** penjual "bot/EA sinyal sintetis akurat tinggi" menjual hal
   yang secara statistik tidak mungkin pada dadu jujur; jika klaim mereka benar, itu justru
   bukti RNG-nya TIDAK jujur — risiko yang lebih berbahaya lagi.
3. **Break-even edge:** biaya spread ≈ 0.0137R per trade pada RR 1:1.5 — kecil secara absolut,
   tapi pada dadu jujur tidak ada edge untuk menutupnya.

**Replikasi:** `python3 xau-paper/research/run_r25_synthetic_dice_lab.py` (butuh numpy).
Laporan: `xau-paper/reports/R25_SYNTHETIC_DICE_LAB.json`.

## RN-026 — R-26 Premium Flow Lab: PAXG vs GC=F (2026-12-15)

**Pertanyaan:** apakah premium PAXG (emas tokenized, permintaan sisi kripto) terhadap futures
emas GC=F memiliki daya ramal terhadap arah emas 1–4 jam ke depan?

**Metode:** PAXGUSDT 15m (Binance, 60d, paginated) digabung GC=F 15m (Yahoo, 60d, 4.491 bar)
→ 3.942 bar bersama. prem = (PAXG−GC)/GC; z-score rolling 24h/48h; IC Spearman terhadap
fwd return GC 1h/4h; analisis kuintil; plasebo permutasi 200×.

**Hasil:**
- IC z48h→fwd4h = **−0.0544** (n=3735), plasebo p95 = +0.0243 → terlihat di luar kebisingan.
- Arah konsisten negatif pada semua konfigurasi; maknanya: PAXG melonjak relatif terhadap
  futures → emas cenderung mendingin 4h ke depan (dan sebaliknya) — aliran emas-tokenized
  mendahului emas konvensional.
- Kuintil: Q0 (prem tertekan) +7.15 bps/4h vs Q4 (prem memanas) −12.11 bps/4h.

**Verdict: PROMISING (belum terbukti).** Kekhawatiran: hanya 60 hari/1 rezim, 4 konfigurasi
(multiple-comparisons), basis GC=F. Margin terhadap spread XAUUSD (~5–10 bps) ada tapi tipis.

**Langkah lanjut (R-27, berjalan otomatis):** perpanjang riwayat, walk-forward OOS, dan — hanya
jika lolos — usulan faktor informasional `BOT_PAXG_PREMIUM` (default OFF) ke pemilik dengan bukti.

**Replikasi:** `python3 xau-paper/research/run_r26_premium_flow_lab.py`.
Laporan: `xau-paper/reports/R26_PREMIUM_FLOW.json`.

## RN-027 — R-27 Premium Walk-Forward: verdict DIBANTAH (2026-12-15)

**Pengujian lanjutan RN-026 (R-26 "PROMISING") dengan data 12× lebih panjang:** PAXG 1h vs
GC=F 1h, ~2 tahun (2024-11-25 → 2026-12-15, 11.751 bar gabungan), 6 fold waktu sama panjang,
aturan eksekusi nyata (z<-1 long, z>+1 short, maks 16 bar, biaya 8 bps/putaran).

**Hasil walk-forward:**
- IC per fold: −0.087, −0.001, **+0.067**, −0.051, +0.004, +0.025 → **3/6 negatif, tanda bolak-balik**.
- IC keseluruhan 2 tahun: −0.0094 (level derau; vs −0.054 pada jendela 60 hari R-26).
- Aturan eksekusi: n=802, WR 37.7%, **PF 0.75**, total −7.784 bps, avg −9.7 bps/trade
  (≈ biaya 8 bps → sinyal tidak menambah apa pun di atas biaya).
- Semua 6 fold rugi (−894, −1693, −3266, −1051, −440, −441 bps).
- Buy&Hold emas periode sama +4.109 bps → strategi tertinggal −11.893 bps.

**Verdict: DIBANTAH.** IC negatif R-26 terbukti spesifik rezim 60 hari terakhir, bukan
sifat stabil faktor. Faktor premium PAXG TIDAK layak dijadikan kompas trading, dan usulan
`BOT_PAXG_PREMIUM` DIBATALKAN — tidak pernah diusulkan ke produksi karena gerbang ini.

**Peluang yang terselamatkan:** jika R-26 langsung dipasang ke bot, backtest aturan menunjukkan
kerugian ±7.800 bps / 802 trade. Gerbang walk-forward bekerja sesuai fungsinya.

**Replikasi:** `python3 xau-paper/research/run_r27_premium_walkforward.py`
(butuh pandas, numpy, scipy, yfinance). Laporan: `xau-paper/reports/R27_PREMIUM_WALKFORWARD.json`.

## RN-028 — R-28 Plafon Data NAS100 (2026-12-15)

**Pertanyaan:** seberapa dalam data gratis untuk NAS100, dan apa penghalang sesungguhnya
yang membuat 3 mode NAS100 dinonaktifkan kalibrasi?

**Pengukuran (Yahoo NQ=F, diukur langsung 2026-12-15):**
- 30m (TF entry INTRADAY): **2.248 bar** — cocok dengan ent=2185 pada cal-scan produksi.
  Ini plafon struktural Yahoo untuk interval 30m (maks ~60 hari) — TIDAK bisa diperdalam
  dari sumber yang sama.
- 1h: 13.732 bar (SWING aman secara kedalaman — kegagalannya fold-instability, bukan data).
- 15m (TF entry SCALPING): 4.492 bar (~47 hari) — cukup untuk n, tapi fold tidak stabil
  (oos_PF 1.04–1.49, OOS_MC 48–69% pada cal-scan terakhir).

**Sumber alternatif diuji dari sandbox:** Stooq 404 (tak terjangkau), Kaggle direct download
404 (butuh login). Dukascopy lokal kosong (hanya .gitkeep).

**Kesimpulan & opsi ke pemilik:**
1. **Terima status quo (disarankan sementara):** NAS100 tetap disabled oleh gerbang kalibrasi —
   keputusan yang benar untuk data sekarang; tidak ada risiko.
2. **Buka jalur data dalam (owner-side, 5 menit, browser saja):** unduh dataset NAS100
   multi-timeframe dari Kaggle (novandraanugrah/nasdaq-100-nas100-historical-price-data)
   setelah login browser, lalu upload CSV ke repo (Add file → Upload files). Setelah file ada,
   R-29 akan memverifikasi kualitasnya (gap/price-sanity) sebelum dipakai kalibrasi ulang.
3. TwelveData berbayar untuk indeks (perlu pengecekan cakupan simbol sebelum dibeli —
   jangan beli berdasarkan klaim).

**Verdict:** kegagalan NAS100:INTRADAY = **kekurangan data struktural** (2.248 bar < kebutuhan
kalibrasi adil); NAS100:SWING = **instabilitas strategi**, bukan data. Keduanya ditangani
gerbang secara benar.

## RN-030 — R-30: Validasi Faktor Makro Emas + Deliberasi Gemini (2026-12-15)

**Konteks**: pemilik memberi kunci Gemini (AI Studio), TwelveData, DeepSeek, MetaApi
untuk dipakai KUSUS riset — runtime bot wajib 100% keyless (batasan pemilik, anti-limit).

**Metode**: XAU/USD harian 5.000 bar sejak 2007-10-30 (TwelveData, riset-saja);
faktor keyless Yahoo 12 thn (3.014 hari terselaraskan); faktor di-lag 1 hari
(publication lag), target = forward log-return 20 hari; Spearman IC; 5 fold;
uji monotonik kuintil. Protokol gerbang mengikuti cetak biru deliberasi Gemini.

**Hasil (IC / konsistensi fold / monotonik)**:
| Faktor | IC | Fold | Mono | Keputusan |
|---|---|---|---|---|
| Impuls DXY (−Δ20 DX-Y.NYB) | +0.090 | 4/5 | YA | **LOLOS** — bobot 0.6 |
| Rasio Au/Ag (Δ20 GC/SLV) | +0.092 | 4/5 | tidak | **LOLOS** — bobot 0.4 (non-monotonik) |
| Kurva yield (Δ20 TNX−IRX) | +0.015 | 3/5 | tidak | GUGUR |
| Cu/Au (Δ20 HG/GC) | +0.016 | 3/5 | tidak | GUGUR |
| Momentum GC=20h (kontrol) | +0.082 | 2/5 | tidak | GUGUR (tak stabil) |

**Deliberasi Gemini (2 ronde)** — dipakai: protokol validasi (IC>0.04, 4/5 fold,
monotonik, horison 20h), anti look-ahead FRED (pakai seri market-derived), pelajaran
regime decoupling 2022-24 (real yield naik tapi emas ATH — jangan pakai beta statis),
COT decay utk data mingguan. Poin-5 (CDS proxy ETF) = kandidat eksperimen R-31.
Gemini ronde-2 gagal jalan (503/timeout) — desain final diputuskan internal.

**FUND-1 v1 (hasil)**: bot rezim fundamental KEYLESS — komposit 0.6·z(−ΔDXY20) +
0.4·z(ΔAuAg20), z rolling-252 point-in-time, bucket ±0.35 (GOLD-FRIENDLY/NETRAL/
GOLD-HOSTILE), flip butuh persistensi 2 hari. Cron harian 07:15 UTC. Pesan berlabel
"bukan sinyal trading". 6 guard test (keyless dijaga: hanya env TELEGRAM + domain
raw.githubusercontent/api.telegram.org). Dry-run nyata: skor −0.20 → NETRAL.
DeepSeek: kunci valid tapi saldo kosong (402) — diabaikan per pemilik.
**Real yield (DFII10) = R-31**: validasi di runner (FRED diblokir sandbox), belum masuk skor.

## RN-031 — Deliberasi 2-Ronde Gemini (blind) atas desain FUND-1 v1 (2026-12-16)

**Metode**: prompt review identik dikirim ke gemini-flash-latest 2× secara independen
(blind, temperature 0.7, thinkingBudget 0). Kedua ronde sukses (3.193 / 3.521 char).
Mistral diabaikan (plan Free tidak lagi menyertakan API — 402 permanen, per Des 2026).

**KONVERGENSI (kedua ronde independen setuju)**:
1. Bobot 0.6/0.4 tidak berdasar statistik — IC kedua faktor hampir identik
   (+0.090 vs +0.092) ⇒ pembobotan IC-proporsional ≈ 50/50. (Arah koreksi berbeda — lihat divergensi.)
2. **Au/Ag non-monotonik TIDAK boleh jadi komponen linear kontinu.** Keduanya:
   demote ke informasional/modifier biner (R1: stress dampener |z|>2;
   R2: filter biner GC/SLV vs MA-60). Non-monotonik + kombinasi linear = degradasi OOS.
3. **Mismatch horizon**: fitur Δ20-hari vs target forward-20-JAM ⇒ noise struktural.
   Keduanya: validasi ulang IC dengan target fwd 5–10 hari (regime drift), bukan 20 jam.
4. **Failure mode terbesar SAMA PERSIS**: decoupling de-dollarisasi/stagflasi
   2022-24 — DXY naik + emas naik bersamaan ⇒ FUND-1 salah label GOLD-HOSTILE
   di bull market generasi. (Konsisten dengan pitfall RN-030.)
5. **Mitigasi keyless SAMA PERSIS**: proxy real-yield via **TIP/IEF** (Yahoo, keyless!)
   — Δ20(TIP/IEF) menangkap kompresi real-rate yang menutupi kekuatan DXY; plus
   rolling-corr GC-DXY (ρ>0 ⇒ dampen bobot DXY ke 0).

**DIVERGENSI (jujur dicatat)**:
- Cutoff bucket ±0.35: R1 "terlalu ketat, turunkan ke 0.25"; R2 "terlalu longgar,
  naikkan ke 0.50". Kontradiksi langsung ⇒ cutoff sensitif terhadap asumsi.
- Arah bobot: R1 → 50/50; R2 → 0.70/0.30 (Au/Ag dihukum).

**KEPUTUSAN (disiplin gerbang — tidak ada perubahan tanpa bukti)**:
FUND-1 v1 TIDAK diubah. Cutoff divergen ⇒ pertahankan ±0.35 sampai diukur empiris.
Rencana **R-32 (keyless, Yahoo-saja, sandbox-runnable)**:
(a) re-validasi IC target fwd 5d & 10d; (b) uji faktor TIP/IEF (real-yield proxy —
menjempan R-31 yang terhalang FRED); (c) ukur okupansi rezim historis utk kalibrasi
cutoff; (d) uji Au/Ag modifier-biner vs linear. FUND-1 v2 hanya jika lolos gerbang
IC + fold + persetujuan pemilik.

## RN-032 — R-32: Re-validasi FUND-1 v1 (horizon 5d/10d, TIP/IEF, cutoff, Au/Ag biner) (2026-12-16)

**Eksekusi rencana RN-031** penuh di sandbox — 100% keyless Yahoo (tanpa FRED, tanpa kunci).
Sampel 3.262 hari terselaraskan (2013-12-19 → 2026-12-14); GC=F, SLV, DX-Y.NYB, TIP, IEF.
Protokol gerbang RN-030: faktor lag-1 hari, Spearman IC, 5 fold interleaved, monotonik kuintil.
Target diuji di TIGA horizon (fwd 5d/10d/20d) untuk menjawab keluhan mismatch horizon.

**(a) Mismatch horizon 20h vs 20d — TERJAWAB, kekhawatiran Gemini TIDAK terkonfirmasi:**
| Faktor | IC 5d | IC 10d | IC 20d | Gerbang |
|---|---|---|---|---|
| Impuls DXY (−Δ20 DXY) | +0.045 | **+0.073** | +0.096 | LOLOS di 10d (5/5 fold, mono) |
| Momentum Au/Ag (Δ20 GC/SLV) | +0.021 | +0.039 | +0.066 | GUGUR di semua horizon (non-monotonik) |
| **FUND-1 v1 komposit** | +0.054 | **+0.086** | +0.122 | **LOLOS di 5d & 10d** (5/5 fold, mono) |

DXY-impuls justru LEBIH KUAT di 10d/20d daripada 5d — fitur Δ20 tidak noise pada target
menengah. Au/Ag sendirian memang lemah (konvergensi Gemini benar TENTANG KOMPONENNYA), tetapi
komposit 0.6/0.4 lebih robust dari kedua komponennya di semua horizon (diversifikasi bekerja).

**(b) TIP/IEF (proxy real-yield keyless) — GUGUR, R-31 ditutup:**
IC −0.075 / **−0.091** / −0.126 (5d/10d/20d), 5/5 fold konsisten TAPI tanda NEGATIF
(bertentangan dengan hipotesis real-yield) dan non-monotonik di semua horizon. Kemungkinan
penyebab: rasio TIP/IEF tercemar pergerakan breakeven (ekspektasi inflasi), bukan real-yield
bersih — saat ekspektasi inflasi naik TIP mengungguli IEF tanpa real yield turun.
**Keputusan: TIDAK masuk FUND-1.** Varian komposit v2a (+TIP/IEF 0.25) IC turun ke +0.048,
non-monotonik → gugur juga.

**(c) Kalibrasi cutoff empiris (jawaban divergensi Gemini 0.25 vs 0.50):**
| Cutoff | Okupansi (F/N/H) | Flip persist-2/thn | mean fwd10d F vs H | Hit-rate F / H |
|---|---|---|---|---|
| 0.25 | 21.6 / 56.0 / 22.4% | 25.5 | +67.6 vs −5.1 bps | 0.605 / 0.502 |
| **0.35** | **15.1 / 70.5 / 14.4%** | **19.8** | **+73.8 vs −19.8 bps** | **0.613 / 0.473** |
| 0.50 | 7.4 / 85.7 / 7.0% | 12.7 | +39.0 vs −18.5 bps | 0.586 / 0.478 |

**±0.35 TERKONFIRMASI empiris**: separasi bucket terlebar (+93.6 bps), okupansi seimbang,
churn moderat. 0.25 = lebih berisik (flip 25.5/thn); 0.50 = FRIENDLY terlalu jarang & melemah
(+39.0 bps < NETRAL +40.1) — inilah bukti yang tidak bisa diberikan kedua ronde Gemini.

**(d) Au/Ag modifier-biner vs linear — semua varian gugur di horizon primer 10d:**
- v2b dampened (mod 1.0/0.5 vs MA60): IC +0.085 (≈ v1), non-monotonik.
- v2c filtered (off jika < MA60): IC +0.083, non-monotonik (lolos di 5d & 20d, tidak di 10d).
- v2d dampener rolling-corr DXY (ρ>0 → bobot 0): IC turun +0.079, non-monotonik.
Tidak ada varian yang mengungguli v1 di 10d → usulan demosi Au/Ag tidak diadopsi.
(Kejujuran: mono kuintil sensitif — v2b lolos mono di 20d, v2c di 5d; tidak ada yang konsisten
di ketiganya, v1 satu-satunya lolos mono di 2 dari 3 horizon termasuk primer 10d.)

**KEPUTUSAN GERBANG: FUND-1 v1 TETAP, tanpa perubahan kode.** Cutoff ±0.35 kini berbasis ukuran,
bukan opini. Gagal validasi TIP/IEF menutup R-31 (jalur FRED tidak diperlukan). Rekomendasi
R-33 (opsional): uji horizon target 10d sebagai horizon kanonik FUND-1 (saat ini bot mengirim
harian dengan z-252; tidak ada perubahan tanpa keputusan pemilik). Guard keyless R-32:
hanya Yahoo + print/Telegram-opsional, tanpa kunci — sama dengan R-31.

**Replikasi:** `python3 xau-paper/research/run_r32_fund1_revalidation.py` (butuh pandas, numpy).
Laporan: `xau-paper/reports/R32_FUND1_REVALIDATION.json`.

## RN-033 — R-33: Kalibrasi operasional FUND-1 pada horizon kanonik 10d (2026-12-16)

**Pertanyaan**: apakah parameter operasional FUND-1 v1 (persistence 2 hari, z-252, cutoff
0.35) optimal pada horizon fwd10d yang tervalidasi R-32? Keyless Yahoo, 3.262 hari,
simulasi kausal (rezim terkonfirmasi hanya fungsi bucket masa lalu).

**(a) Baseline bucket mentah (tanpa persistence) di fwd10d** — cocok persis dgn R-32c
(sanitas antar-runner): FRIENDLY +73.8 bps vs HOSTILE −19.8 bps, spread 93.6 bps,
hit-rate 0.613 / 0.473.

**(b) Persistence (simulasi kausal, edge-capture = spread terwujud / baseline)**:
| Persist | Spread fwd10d | Capture | Flip/thn | Align% |
|---|---|---|---|---|
| 1 | 93.6 bps | 1.000 | 24.8 | 100% |
| **2 (v1)** | **86.1 bps** | **0.920** | **14.3** | **92.3%** |
| 3 | 94.7 bps | 1.012 | 10.5 | 87.9% |
| 5 | 89.7 bps | 0.958 | 7.6 | 81.4% |
| 10 | 71.1 bps | 0.760 | 3.9 | 72.8% |

Persist=2 menangkap 92% edge teoretis dgn churn moderat; persist=3 secara titik lebih
tinggi (101%) tapi selisih ±7 bps berada dalam zona derau — dan pada prokomposit
eksperimen awal (z dari jumlah tertimbang, deviasi definisi yang sudah dikoreksi)
ranking-nya NON-MONOTONIK (2→3→5: 86%→56%→103%) = bukti sensitivitas sampling.
Persist≥10 jelas merusak (capture 76%).

**(c) Z-window (gerbang fwd10d, persist=2)**:
| Window | IC | Mono | Spread kondisional |
|---|---|---|---|
| 126 | +0.072 | tidak | 56.8 bps |
| **252 (v1)** | **+0.086** | **YA — satu-satunya lolos gerbang** | 93.6 bps |
| 504 | +0.105 | tidak | 104.0 bps |

z-504 punya IC & spread tertinggi TAPI non-monotonik → disiplin gerbang: tidak diubah
dengan satu ukuran kuintil yang sensitif (pelajaran R-32d).

**KEPUTUSAN GERBANG: parameter operasional FUND-1 v1 TERVERIFIKASI — tidak ada perubahan.**
Persistence 2 & z-252 & cutoff 0.35 kini punya dasar empiris penuh di horizon kanonik 10d.

**Replikasi:** `python3 xau-paper/research/run_r33_horizon_canonical.py`.
Laporan: `xau-paper/reports/R33_HORIZON_CANONICAL.json`.

## RN-034 — R-34: Riset faktor makro keyless baru — SEMUA GUGUR (2026-12-16)

**Kandidat** (momentum Δ, z-252, lag 1 hari, gerbang RN-030 pada fwd10d & fwd20d,
3.262 hari): stres kredit Δ20(HYG/LQD), impuls inflasi Δ20(USO), fear Δ10/Δ20(^VIX),
reflasi Δ20(XLE/XLU).

| Faktor | IC 10d | IC 20d | Fold 20d | Keputusan |
|---|---|---|---|---|
| Stres kredit (HYG/LQD) | −0.061 | −0.091 | 5/5 | **GUGUR** — non-monotonik |
| Impuls inflasi (USO) | −0.026 | −0.083 | 5/5 | **GUGUR** — non-monotonik |
| Fear VIX (Δ10) | +0.026 | +0.011 | 5/5 | **GUGUR** — IC di bawah gerbang |
| Fear VIX (Δ20) | +0.038 | +0.066 | 5/5 | **GUGUR** — non-monotonik |
| Reflasi (XLE/XLU) | +0.002 | −0.046 | 5/5 (2/5 di 10d) | **GUGUR** |

**Temuan jujur**:
1. Stres kredit sign-nya NEGATIF (stres HYG/LQD naik → emas justru turun) — bertentangan
   dgn narasi risk-off; konsisten dgn ko-movemen dolar saat stres kredit. Bukan faktor
   linear yang layak, apalagi non-monotonik di kedua horizon.
2. VIX Δ20 → fwd20d adalah near-miss menarik (IC +0.066, 5/5 fold konsisten) tapi gagal
   monotonik — dicatat sebagai kandidat eksplorasi bentuk-nonlinear di masa depan,
   BUKAN masuk FUND-1.
3. Gerbang kembali membuktikan fungsinya: 5 kandidat baru, 0 lolos — FUND-1 v1 tetap
   komposit terbaik yang pernah lolos gerbang sejak R-30.

**KEPUTUSAN: tidak ada faktor baru.** FUND-1 v1 (0.6·z(−ΔDXY20) + 0.4·z(ΔAuAg20),
z-252, cutoff 0.35, persist 2) tetap final untuk v1.

**Replikasi:** `python3 xau-paper/research/run_r34_new_macro_factors.py`.
Laporan: `xau-paper/reports/R34_NEW_MACRO_FACTORS.json`.

## RN-035 — R-35: Eksplorasi nonlinear VIX Δ20 — fear-spike LOLOS gerbang modifier (2026-12-16)

**Latar**: R-34 menemukan Δ20(^VIX) → fwd20d IC +0.066 (5/5 fold) tapi kuintil
non-monotonik = indikasi hubungan nonlinear. R-35 menguji bentuk nonlinear eksplisit
dengan validasi stabilitas antar-5-fold (bukan gerbang linear), 3.263 hari, semua
ambang kausal (expanding, shift(1)).

**(a) Profil kuintil STABIL antar fold**: korelasi profil antar-fold 0.66 (fwd10d) /
0.58 (fwd20d); tanda Q5−Q1 POSITIF **5/5 fold di kedua horizon** — kuintil tertinggi
momentum fear sistematis punya return maju tertinggi. Pola non-monotonik R-34 bukan
derau: hubungannya cembung (ekor).

**(b) Ekor biner fear-spike** (Δ20 VIX > kuantil-80 expanding kausal):
| Horizon | n | mean fwd | hit-rate | per-fold terburuk | Vonis |
|---|---|---|---|---|---|
| fwd10d | 656 | +48.9 bps | 0.579 | +35.9 bps / hit 0.543 | gugur (hit 1 fold < 0.55) |
| **fwd20d** | **648** | **+108.3 bps** | **0.597** | **+80.0 bps / hit 0.561** | **LOLOS-modifier** |

**(c) Interaksi level**: fwd20d — level-VIX-tinggi × momentum-naik = +107.0 bps
(hit 0.585) vs level-rendah × momentum-turun = +49.1 bps (hit 0.526). Sinyal terkuat
saat fear NAIK di level VIX tinggi.

**Kejujuran metodologis**: (1) jendela fwd20d saling tumpang-tindih → n efektif lebih
kecil dari 648, signifikansi statistik terbatas; (2) 2013-2026 adalah bull market emas —
semua sel rata-rata positif, jadi edge-nya RELATIF antar-sel, bukan absolut; (3) ambang
kuantil-80 dipilih ex-ante dari temuan R-34, bukan dipilih dari grid (anti cherry-picking).

**KEPUTUSAN**: fear-spike VIX Δ20 → fwd20d **lolos gerbang MODIFIER INFORMASIONAL**
(bukan komponen linear FUND-1, bukan sinyal trading). Kandidat penerapan yang butuh
keputusan pemilik: (i) catatan kontekstual di pesan FUND-1 saat spike aktif; (ii) kandidat
alert SIRINE. Tidak ada perubahan produksi tanpa persetujuan.

**Replikasi:** `python3 xau-paper/research/run_r35_vix_nonlinear.py`.
Laporan: `xau-paper/reports/R35_VIX_NONLINEAR.json`.

## RN-036 — R-36: Jalur pemulihan NAS100 — ingest & audit data owner-upload (2026-12-16)

**Retes sumber (2026-12-16)**: Stooq tetap mengembalikan HTML (bukan CSV) — tak terpakai;
Yahoo tetap 422 untuk 30m >60 hari — plafon struktural RN-028 berlaku. Kalibrasi penuh
menunggu data owner (Kaggle via browser).

**Yang dibangun**: `xau-paper/research/run_r36_nas100_recalibration.py` — memindai
`xau-paper/data/*.csv` (nama mengandung NAS/NDX/NQ/USTEC), parsing fleksibel
(MetaTrader `Gmt time` maupun yfinance-like, pemisah ,/;/tab), audit integritas
(high>=low, positif, close dalam rentang, gap median/p99.9, duplikat), infer timeframe,
lalu **gerbang siap-kalibrasi** sesuai kebutuhan kalibrasi adil: M30 ≥ 10.000 bar,
H1 ≥ 20.000 bar. Bila lolos → tulis `nas100_<tf>_clean.parquet` sebagai input R-37
(cal-scan produksi). Tanpa data → keluar rapi dgn instruksi (non-fatal).

**Parsing teruji**: CSV gaya MetaTrader (12.000 bar M30) dan yfinance-like (21.000 bar H1)
— TF ter-infer benar, sanity pass.

**Yang diminta dari pemilik** (5 menit, browser saja):
1. Buka `kaggle.com/datasets/novandraanugrah/nasdaq-100-nas100-historical-price-data` → Download
2. Di GitHub repo: Add file → Upload files → `xau-paper/data/` → upload CSV yang
   namanya mengandung NAS/NDX/NQ/USTEC (M30/H1 paling penting)
3. Jalankan ulang `python3 xau-paper/research/run_r36_nas100_recalibration.py` — vonis
   SIAP_KALIBRASI / DATA_TIDAK_CUKUP + laporan JSON

**Replikasi:** `python3 xau-paper/research/run_r36_nas100_recalibration.py`.
Laporan: `xau-paper/reports/R36_NAS100_DATA_AUDIT.json`.

## RN-037 — R-37: Cal-scan NAS100 pada data owner (9 thn) — ketiga mode TETAP DISABLED (2026-12-16)

**Konteks**: R-36 memverifikasi data owner-upload lolos gerbang (M30 103.693 bar, H1 51.889,
M15 206.703, 2016-11-15 → 2025-10-01, sanity OK) — ±46× kedalaman Yahoo 30m yang dulu
men-disable NAS100 (RN-028). R-37 menjalankan MESIN KALIBRASI PRODUKSI bot.py PERSIS
(grid SL/TP NAS100 RN-022, threshold 66/70/74, WF 4-fold, OOS stitched, stress 2x, MC)
pada data tersebut (jendela entry dibatasi 30-40k bar terakhir; HTF 4h resample kausal).

**Hasil (semua gerbang produksi, anti-look-ahead dijaga)**:
| Mode | Folds | OOS n / PF | Full PF (n) | MC | Stress 2x | Vonis |
|---|---|---|---|---|---|---|
| INTRADAY (30m) | 1/4 | 36 / 0.37 | 0.26 (79) | 1% | 0.36 | ⛔ DISABLED |
| SWING (1h) | 0/4 | 45 / 0.73 | 1.12 (93) | 14% | 1.15 | ⛔ DISABLED |
| SCALPING (15m) | 1/4 | 47 / 0.74 | 1.01 (92) | 18% | 0.75 | ⛔ DISABLED |

**Kesimpulan penting (menjawab RN-028 secara final)**: dengan data 10-46× lebih dalam,
ketiga mode NAS100 TETAP gagal gerbang — OOS stitched PF 0.37-0.74 (semua < 1.02),
MC 1-18% (jauh di bawah ambang), fold pass 0-1/4. **Kegagalan NAS100 bukan kekurangan
data, melainkan ketidakcocokan strategi** (sinyal MTF + exit produksi tidak menghasilkan
edge OOS pada NAS100 2016-2025). Opsi "unlock via data" RN-028 kini TELAH DIUJI dan
TERBUKTI tidak mengubah vonis.

**Keputusan gerbang: NAS100 tetap DISABLED di produksi.** `calibrated_params_v4_2.json`
TIDAK disentuh; hasil cal-scan disimpan sebagai kandidat informasional
(`NAS100_calibrated_candidate.json`) dgn penanda "bukan produksi". Peningkatan NAS100 di
masa depan butuh strategi yang berbeda (bukan sekadar re-kalibrasi parameter yang sama).

**Replikasi:** `python3 xau-paper/research/run_r36_nas100_recalibration.py && python3
xau-paper/research/run_r37_nas100_calscan.py` (butuh CSV owner di xau-paper/data/).
Laporan: `xau-paper/reports/R37_NAS100_CALSCAN.json`.

## RN-038 — Bugfix struktural: XAUUSD:INTRADAY live TIDAK PERNAH dievaluasi — "no fresh/sufficient data" di setiap run (2026-12-16, v4.9.19)

**Gejala produksi**: sejak mode INTRADAY enabled, `reject_counts_detail` mencatat
`XAUUSD:INTRADAY:data = 272` (dan terus bertambah ±1 per 5 menit) — SETIAP run live
mencetak `[eval] XAUUSD INTRADAY | skip: no fresh/sufficient data` tanpa satu pun
evaluasi kandidat. Sinyal INTRADAY mustahil muncul. Reproduksi 100% lokal (sandbox,
jaringan asli): `fetch_pair_locked("XAUUSD","INTRADAY")` → `(None, None, None)`.

**Akar (bug sejak R-12/v4.9.9, laten karena hanya menyerang live)**:
- Jalur live INTRADAY menarik hanya `min_bars_entry` = 240 bar 30m; PAXG batch
  pertama memberi 1000 bar raw → ~681 pasca-CME → resample HTF 4h = **93 bar**.
- Syarat HTF live = `min_bars_htf` = 160 → `sanitize_and_drop_unclosed` selalu
  mengembalikan None → SEMUA sumber (twelvedata 400 bar → 50 bar 4h; kraken ≤720;
  coinbase; yfinance 15d → ~70 bar 4h) gagal gerbang yang sama.
- SCALPING (15m→1h ≈ 170 bar) dan SWING (1h→4h ≈ 172 bar) lolos karena rasio
  resample berbeda — itulah mengapa bug ini hanya mematikan INTRADAY.
- Uji kuantitatif: `test_old_tgt_240_fails_htf_min_bars` membuktikan 681 bar 30m
  pasca-CME selalu < 160 bar 4h.

**Fix (3 titik, live INTRADAY saja — SWING/SCALPING/history tak tersentuh)**:
1. `bot.py` paxg live INTRADAY: `tgt = min_bars_htf × (htf_sec/entry_sec) × 1.5`
   (= 1920 raw 30m → ~1363 pasca-CME → HTF 184 ≥ 160; terverifikasi jaringan asli).
2. `bot.py` twelvedata live INTRADAY: `_td_out` 400 → 2000.
3. `bot.py` TIMEFRAMES INTRADAY `period_entry` 15d → 45d (jalur yfinance live;
   45d ≈ 1470 bar pasca-CME → HTF ~180; batas Yahoo 30m tetap 59d, aman).

**Efek samping dijaga**: bar ekstra hanya memperpanjang warm-up indikator (EMA/ATR/
RSI di bar terakhir tak berubah oleh sejarah lebih panjang di belakangnya — justru
lebih matang); kalibrasi (`calibrated_params_v4_2.json`) tidak disentuh; jalur
history (riset) identik (tgt 11000/max_batches 12 tetap, dijaga guard test).
Kraken & Coinbase tetap tak mampu melayani INTRADAY live (batas endpoint < 160 bar
4h) — menerima binance_paxg sebagai sumber utama + yahoo_gcf fallback baru.

**Guard test**: `tests/test_v4919_intraday_live_htf.py` (10 tes: tgt paxg/twelvedata/
yfinance live, SWING & history tak berubah, matematika HTF sintetis CME-aware,
regresi perilaku lama). Suite penuh: 360 passed.

**Dampak ekspektasi sinyal**: setelah merge, INTRADAY dievaluasi di SETIAP run 24
jam (satu-satunya mode enabled non-sesi). Frekuensi sinyal tetap ditentukan
kalibrasi (±1-3/minggu per mode; SCALPING hanya sesi London-NY 08:00-14:00 NY).
Bot TIDAK dijanjikan langsung bersinyal — yang dijanjikan: gerbang data tidak lagi
menyumbat, semua reject berikutnya adalah keputusan strategi sungguhan.

**Replikasi**: `python3 -c "import bot; print(bot.fetch_pair_locked('XAUUSD','INTRADAY'))"`.

## RN-039 — Bot siap tempur: alarm anti-kemarau gerbang data + sumber mati dibuang (2026-12-16, v4.9.20)

**Latar**: RN-038 membuktikan 272 kegagalan data XAUUSD:INTRADAY berlangsung
BERHARI-HARI tanpa satu pun alarm — bot diam, pemilik tidak tahu. Breakdown log 48
jam (386 run di-parse): 90% evaluasi INTRADAY (294/328) tergelINC di gerbang data;
SCALPING sehat (128 evaluasi sesi, 85 sampai tahap skor, 0 lolos threshold — pasar
choppy/RANGE). Mode lain disabled oleh kalibrasi (sesuai desain).

**Perubahan (2, keduanya operasional — tidak menyentuh logika sinyal/kalibrasi)**:
1. **Alarm anti-kemarau (data-fail streak)**: setiap evaluasi mode ENABLED yang
   gagal gerbang data menaikkan streak di state (`data_fail_streak`); satu evaluasi
   sukses mengembalikannya ke 0. Saat streak mencapai 12 (≈1 jam dgn run 5-menit)
   bot mengirim peringatan Telegram, lalu mengingatkan tiap +96 (≈8 jam) sampai
   pulih. Bunyi alarm menyertakan sumber terburuk run tsb. Anti-spam: hanya pada
   ambang, tidak per run.
2. **Sumber mati dihapus**: `yahoo_xauusd` (XAUUSD=X) 404/delisted di SETIAP run
   (bukti log) — dibuang dari rantai fallback; `yahoo_gcf` (GC=F) tetap.

**Jaminan**: logika sinyal, kalibrasi, sizing, jalur riset TIDAK disentuh (diff
hanya: 2 akumulator, 1 helper `data_fail_alert`, wiring gerbang data & finally,
hapus 1 sumber, versi). Guard: `tests/test_v4920_battle_ready.py` (8 tes: ambang
alarm 12/96, reset, penghitungan gerbang data di evaluate_signal, sumber). Suite:
368 passed.

**Checklist siap tempur hari ini (2026-12-16)**:
- INTRADAY: evaluasi 24 jam (v4.9.19), gerbang data sehat, pasca-merge 4/4 sampai
  tahap strategi (choppy).
- SCALPING: sesi London–NY ±15:00–21:00 WIB.
- FUND-1 v1.1: cron 07:15 UTC = 14:15 WIB — run pertama hari ini.
- Jika gerbang data macet lagi: alarm Telegram < 1 jam setelah insiden.

## RN-040 — Race condition state: kalibrasi segar hasil audit ditimpa cache basi run live dalam ≤40 detik — black-out sinyal berulang (2026-12-16, v4.9.21)

**Gejala**: sejak 07:14 UTC, SEMUA evaluasi XAUUSD ditolak
`skip: kalibrasi tidak valid: kalibrasi kedaluwarsa atau bertanggal masa depan`
(`updated_at` file = 2026-12-15T07:14, umur >24 jam > CALIBRATE_INTERVAL_H).
Guard RN-039 tidak berbunyi karena ini bukan kegagalan data.

**Akar (terbukti per-commit di branch state-data)**:
1. Kalibrasi harian hanya dieksekusi oleh audit (`run_audit` →
   `run_daily_calibration_if_due`); umur file divalidasi ketat 24 jam.
2. Run live me-restore state dari actions/cache (berisi salinan file kalibrasi
   basi) lalu MENIMPA state-data dengan seluruh isi workspace-nya — termasuk
   file kalibrasi basi.
3. Bukti: commit `b9853fe` (audit 09:50:17) memuat kalibrasi segar
   `updated_at=2026-12-16T09:47:13` (SCALPING OOS PF 2.66, INTRADAY 1.84, keduanya
   ENABLED); ≤40 detik kemudian 3 commit sinkronisasi run live mengembalikan file
   ke `2026-12-15T07:14:08`. Hasil: kalibrasi segar selalu dimusnahkan, black-out
   berulang sampai audit berikutnya — dan seterusnya.
4. Sebelumnya tak terlihat: validasi kedaluwarsa + INTRADAY hidup (RN-038) baru
   membuka jalur yang mengekspos race ini.

**Fix (v4.9.21, hanya workflow signal_bot.yml + versi)**:
1. Persist durable state run live TIDAK lagi memuat `calibrated_params_v4_2.json`
   — satu-satunya penulis file kalibrasi adalah audit.
2. Restore durable state run live SELALU me-refresh file kalibrasi dari
   state-data (tanpa syarat "hanya jika tidak ada di cache").
3. Cache bot state (restore & save) tidak lagi menyimpan file kalibrasi.
Audit (bot_audit.yml) tidak diubah — tetap penulis tunggal.

**Efek**: begitu PR merge, run live berikutnya langsung menarik kalibrasi segar
dari state-data (commit b9853fe, umur <24 jam) → evaluasi SCALPING & INTRADAY
hidup lagi tanpa perlu audit baru. Black-out tak dapat terulang: file basi dari
cache tak punya jalur kembali ke state-data.

**Guard test**: `tests/test_v4921_cal_race.py` (5 tes kontrak workflow).
Suite: 392 passed.

## RN-041 (2026-12-16, v4.9.22) — FUND-1 piggyback: run live memicu slot makro harian

**Gejala.** Slot FUND-1 07:15 UTC 2026-12-16 di-drop scheduler GitHub total
(tidak ada run sampai 08:15+). FUND-1 hanya 1 slot/hari → satu drop = satu
hari tanpa laporan makro. Upaya lapis kedua via cron-job.org (PR #19) gagal
di lapangan: pemilik berulang kali kena 401 Unauthorized saat menyalin header
`Authorization` (format Bearer/token mudah salah ketik).

**Akar masalah.** Dua pemicu eksternal (GitHub cron + cronjob manual) sama-sama
rapuh untuk slot 1×/hari, sementara pemicu yang terbukti presisi di produksi
adalah tick live eksternal `bot-live-tick` tiap 5 menit (RN-024).

**Perbaikan.** Langkah baru "Trigger FUND-1 daily (piggyback on live tick)"
di `signal_bot.yml`, berjalan pada run live:
- Gate waktu: hanya pada/after 07:15 UTC (14:15 WIB).
- Gate idempoten: cek `total_count` run FUND-1 hari ini via API; dispatch hanya
  bila 0 (aman terhadap cron GitHub yang berhasil & dispatch ganda).
- Dispatch `fund1_bot.yml` via `gh api` dengan `GITHUB_TOKEN` bawaan
  (`permissions: actions: write` — workflow_dispatch adalah pengecualian resmi
  aturan "events from GITHUB_TOKEN").
- `continue-on-error: true`: kegagalan piggyback tak pernah memblokir sinyal live.
- Cron GitHub FUND-1 dibiarkan; `concurrency: fund1-pipeline`
  (`cancel-in-progress: false`) mencegah balapan antar pemicu.

**Efek.** Laporan makro FUND-1 dijamin maksimal ~5 menit setelah 07:15 UTC
(±14:15–14:20 WIB) setiap hari, tanpa setup tambahan pemilik. Cronjob
`fund1-daily` di cron-job.org tidak diperlukan (hapus bila sempat dibuat).

**Guard test**: `tests/test_v4922_fund1_piggyback.py` (5 tes kontrak workflow).

## RN-042 (2026-12-16, v4.9.23) — Termometer sinyal harian di Telegram audit

**Latar.** Pemilik bertanya "kapan sinyal pertama muncul?" — selama ini satu-satunya
jawaban terukur ada di log Actions (skor kandidat vs ambang), yang tidak bisa
dibaca harian tanpa akses teknis. Penolakan gate sehat (skor kurang) tidak
kelihatan dari luar, terasa seperti "bot diam tanpa alasan".

**Perbaikan.** Termometer sinyal harian (laporan jujur jarak, BUKAN alarm):
- Run live mencatat skor kandidat terbaik per `instrument:mode` (dari diag
  penolakan `score<NN`, `max(sb, ss)`) ke state key `signal_thermo` — digabung
  max lintas run (`thermo_merge_daily`), reset otomatis per tanggal UTC.
- Audit (digest Telegram) menambah baris:
  `🌡️ Termometer sinyal: XAUUSD:SCALPING 65/74 (−9) | ...` — plus
  "belum ada kandidat terevaluasi hari ini" bila kosong.
- Semua kegagalan termometer non-fatal (try/except, tidak menyentuh gating,
  risk engine, maupun persist state lain).

**Efek.** Setiap audit Telegram (±4×/hari) pemilik melihat seberapa dekat
kandidat terbaik ke ambang kalibrasi — "seberapa dekat sinyal pertama" kini
terukur, bukan tebakan.

**Guard test**: `tests/test_v4923_thermo.py` (11 tes: parse diag, record max,
reset harian, merge lintas run, kontrak wiring). Suite: 234 passed.

## RN-043 (2026-12-16, v4.9.24 / COMPARE v1.0) — Bot pebanding XAUUSD independen

**Permintaan pemilik.** Bot pembanding khusus XAUUSD (SCALPING/INTRADAY/SWING)
dengan metode yang BERBEDA dari bot utama, otomatis penuh — sinyal langsung ke
Telegram tanpa klik apa pun.

**Prinsip desain.** Pebanding bermakna hanya jika keluarga metodenya berbeda:
bot utama = skor komposit momentum + kalibrasi WF/MC; pebanding = tiga mesin
klasik independen yang saling lepas:
- SCALPING: mean-reversion statistik — deviasi VWAP harian (z-score), RSI(2)
  ekstrem, diblokir bila slope linreg 50-bar signifikan (|t| ≥ 2.5) karena
  mean-reversion dibunuh tren. SL 1.6×ATR14, TP 1.3×ATR14, cooldown 45 menit.
- INTRADAY: breakout sesi — range London 07:00–10:00 UTC; entry ekspansi NY
  12:00–17:00 UTC hanya pada bar penembusan pertama, dikonfirmasi arah vs VWAP;
  range wajib ≥ 0.5×ATR14. SL 1.2×ATR, TP 2R. Maks 1×/hari/arahan.
- SWING: Turtle — Donchian 55 hari, SL 2×ATR20, TP 4×ATR20 (exit sistematis
  kebijakan: kanal lawan 20 hari), maks 1×/hari/arahan.
- Anti-dobel: maks 1 posisi OPEN per mode + cooldown/dedup harian.
- Outcome jujur-konservatif: bila satu bar menyentuh SL dan TP sekaligus, SL
  dihitung lebih dulu. Hasil dicatat dalam R-multiple di compare_state.db.

**Operasi.** Workflow `compare_bot.yml`: 6 slot cron/jam (pola RN-024) +
piggyback keep-alive dari tick live bot utama (dispatch hanya bila run
terakhir > 12 menit; `continue-on-error`). State sqlite dipersist ke branch
`compare-state` — TERPISAH dari state-data bot utama (risiko nol saling
menimpa). Data: TwelveData XAU/USD → fallback yfinance GC=F (keyless).
Telegram: prefiks 🔵 [PEBANDING] agar tidak tertukar dengan bot utama;
rekap harian 21:05–21:20 UTC (04:05–04:20 WIB).

**Guard test**: `tests/test_v4924_compare_bot.py` (13 tes: indikator, 3 mesin,
aturan SL-first, self-test bawaan, kontrak workflow, kontrak perbedaan metode).
Suite: 247 passed.

## RN-044 (2026-12-16, v4.9.25) — Keep-alive generik: piggyback membangunkan SIRINE-1 & Revo Analyst

**Temuan audit 14:30 UTC.** SIRINE-1 (cron jam :11) tanpa run 8 jam; Revo
Analyst (cron :02/:32) tanpa run 10 jam — padahal state workflow "active" dan
jadwalnya sempat sukses. Pola identik FUND-1 (RN-041): scheduler GitHub
mem-bintangi/mem-drop jadwal low-frequency di bawah beban, sementara tick
eksternal bot utama tetap presisi tiap 5 menit.

**Perbaikan.**
1. Step piggyback RN-043 digeneralisasi jadi "Trigger side bots piggyback
   (keep-alive)": loop over (workflow, umur-maks) — compare_bot 720s,
   sirine_bot 3600s, revo_analyst 2400s. Dispatch hanya bila run terakhir
   lebih tua; kegagalan satu dispatch tidak menghentikan yang lain
   (per-item `|| echo`), dan step tetap `continue-on-error`.
2. Slot cron cadangan: sirine +`:41`, revo +`:17`/`:47`.

**Guard test**: kontrak workflow diperbarui (umur-maks per bot + slot cadangan
≥2 cron per workflow samping). Suite: 247 passed.

## RN-045 (2026-12-16, COMPARE v1.1) — hotfix mesin mean-reversion: insiden z=250

**Gejala.** Dua sinyal SCALPING pertama pebanding (sinyal #1 & #2) tampil dengan
z=250/z=248 — nilai mustahil (z wajar ±2–3). Kredibilitas mesin langsung dipertanyakan pemilik.

**Akar masalah.** Jangkar "VWAP" v1.0 adalah proxy RMS dari typical price — secara
konstruksi mengikuti harga terlalu rapat, sehingga deviasi close−jangkar ≈ nol dan
rolling-std deviasinya bisa degenerate ke ~0.03 → z = dev/sd meledak. Bukan pasar
ekstrem; statistik jangkarnya yang salah.

**Perbaikan (COMPARE v1.1).**
1. Jangkar mean-reversion: SMA 48-bar (stabil, tidak degenerate), deviasi
   dinormalisasi **ATR14** (selalu ≥ noise bar) — `dev = (close−SMA48)/ATR14`.
   Trigger |dev| ≥ 2.2 ATR + RSI(2) ekstrem + filter tren (tak berubah).
2. Konfirmasi breakout sesi: ganti proxy VWAP → **open harian** (jangkar objektif).
3. Cap harian SCALPING: maks 3 sinyal per arah/hari (anti-spam).
4. Pesan Telegram kini menampilkan `dev=+2.6 ATR, rsi2=91, t=−1.9` — terbaca & jujur.
5. Guard: `test_sma_dev_atr_sane_magnitude` (|dev| < 10 ATR untuk data wajar) +
   tes "outside window" diperbaiki (sebelumnya salah bangun, lolos kebetulan).

**Guard test**: suite 248 passed; self-test 6/6 lulus.

## RN-046 — Notif instan hasil sinyal "TERCAPAI/GAGAL" (v4.9.24 / COMPARE v1.2)

**Permintaan pemilik.** Setiap sinyal (bot utama + semua pebanding) WAJIB melaporkan
hasilnya begitu TP/SL tersentuh — bukan menunggu rekap (pebanding: 21:05 UTC; utama:
audit 4×/hari).

**Desain.**
1. **Bot utama** (`notify_closed_trade_results`): watermark kolom `open_trades.result_notified`
   (0 = belum dikirim). Dipanggil di `run_live` (cron 5-menit, setelah monitor) dan di audit —
   posisi yang tertutup monitor langsung terkirim. Pesan: 🎯 TERCAPAI +R / ❌ GAGAL (SL)
   / ⏱ TIMEOUT + Entry→Exit + agregat ΣR & WR.
2. **Pebanding** (`notify_closed_signals`): kolom `signals.notified`, dipanggil di `run_live`
   tepat setelah `resolve_outcomes`. Pesan: 🎯 TP TERCAPAI / ❌ SL TERSENTUH + R + harga.
3. **Idempoten & tahan-gagal**: baris hanya ditandai SETELAH `send_telegram` sukses;
   kirim gagal otomatis dicoba di run berikutnya. Seluruh jalur non-fatal (live tidak
   boleh runtuh gara-gara notifikasi).
4. Batas 10 notif per run — anti-banjir bila banyak posisi tertutup serentak.
5. Bump versi = reset tabel shadow by-design (kontinuitas mesin dicatat di audit).

**Audit**: idempotensi ditest (kirim ulang = 0), retry setelah gagal kirim ditest,
OPEN/r_result NULL diabaikan, label SL/TIMEOUT benar. Suite penuh 256 lulus.

## RN-047 — Telaah forensik pasca 2 sinyal perdana (v4.9.24) + fix race state

**Cakupan.** Autopsi 2 trade perdana bot utama (2026-12-16), bedah statistik
penolakan, audit jalur sinyal, dan audit infrastruktur state. Data pasar:
GC=F 15m (premium ~20 poin vs spot — bentuk gerak valid utk rekonstruksi).

### 1. Autopsi trade

| Trade | Hasil | Rekonstruksi |
|---|---|---|
| #1 SELL @3656.73 (11:45 bar) | 🎯 +2.56R (TP2 13:46) | Turun tajam 13:00–13:30 (bar GC=F −26 poin); TP tercapai 45 mnt. Analisa bearish benar. |
| #2 SELL @3631.95 (15:00 bar) | ❌ −1.01R (SL 19:31) | Entry di area bawah hari, 24 poin di bawah exit #1; rally 18:45–19:31 menyapu SL. |

**Temuan #2 (hipotesis berbobot, n=2 — bukan kesimpulan statistik):**
1. **SL buta struktur**: SL 3644.96 ditempatkan *di bawah* BSL 3647.22 yang
   dikerjakan sendiri oleh analisa 5 lapis — posisi klasik magnet sweep
   likuiditas. SL saat ini murni `entry ± sl_mult×ATR` (bot.py ~2771);
   peta likuiditas tidak masuk rumus SL.
2. **Entry mengejar ekstensi**: SELL diterima pada RSI 38 (floor
   `rsi_min_sell=30` longgar) hanya 3j17m setelah TP #1, 24 poin lebih rendah,
   dekat SSL 3626.60 — profil "late short" pada gerak yang sudah jalan jauh.
   Filter overextension ada (rsi/mad_z/vwap_z) tapi ambangnya longgar.
3. **Cooldown 60 mnt** lulus wajar; tidak ada guard "re-entry arah sama pada
   ekstensi harian".

### 2. Bug sistemik DITEMUKAN & DIPERBAIKI: race state-data vs cache Actions

**Bukti.** 5 run audit sukses pada 2026-12-16 (01:13 dispatch, 09:45, 11:30,
18:49, 21:54 schedule) — tapi state-data menunjukkan `last_audit_ts=01:14:32Z`.
**Akar.** Step "Restore durable state" hanya menyalin DB dari state-data bila
file belum ada (`if [ ! -f ]`) — cache Actions (lineage run live lama) selalu
ada, jadi DB state-data hasil audit terabaikan; live lalu push DB lineage lama
balik ke state-data. Audit state (last_audit_ts, kalibrasi, circuit breaker,
hibernasi, reject stats) bisa tergulir balik diam-diam. RN-040 sudah
memperbaiki pola ini untuk `calibrated_params` saja; kini diperluas ke DB
(state-data SELALU menang; cache hanya fallback run pertama) di
signal_bot.yml & bot_audit.yml.

**Guard**: `test_workflow_restores_state_data_over_stale_cache` (pytest).
Catatan jujur: test lama `..._only_for_missing_cache` mengunci perilaku lama
dan TIDAK terkoleksi `python -m unittest discover` — kini diganti & terverifikasi
via pytest. Pelajaran: kontrak workflow WAJIB diuji di koleksi yang jalan di CI.

### 3. Jalur INTRADAY (276 reject `data` kumulatif)

Run live terbaru (23:56 UTC): data INTRADAY sukses (`twelvedata_xau close=3671`),
ditolak gate kualitas `adx_collapsing (14.8<11.1)` — perilaku normal. Reject
`data` kemungkinan besar historis/intermiten (TD credit/rate atau yfinance di
runner GitHub). Status: PANTAU, bukan kerusakan aktif.

### 4. Usulan metode (WAJIB lewat gate riset — bukan tempelan)

1. **Struktur-SL (shadow)**: SL = max(ATR-based, BSL/SSL + 0.25×ATR). Butuh
   seri swing per bar di mesin replay shadow — desain dulu, uji paritas.
2. **Late-entry guard**: tolak/reduksi skor bila entry < X×ATR dari ekstrem
   N-bar searah sinyal.
3. **rsi_min_sell 30 → kaji ulang** via walk-forward, bukan feeling.
4. **Shadow reset per bump versi** membatasi sampel A/B — pertimbangkan reset
   hanya bila mesin inti (bukan workflow/infra) berubah.

**Verifikasi**: unittest 256/256; pytest readiness (regressions) lulus;
YAML valid; self-test bot lulus.

## RN-048 — Shadow varian struktur-SL (slstr) & late-entry guard (extg)

**Dasar.** Tindak-lanjut RN-047 (autopsi trade #2): (a) SL murni ATR menempatkan
stop DI BAWAH BSL yang dikenali analisa 5 lapis sendiri (magnet sweep);
(b) tidak ada guard utk entry yang mengejar ekstensi harian.

**Desain (disiplin 1 variabel per varian, threshold/TP mengikuti baseline):**
1. `slstr` — SL struktural: SELL → SL = max(SL-ATR, swing_high(12 bar) + 0.25×ATR);
   BUY → min(SL-ATR, swing_low(12 bar) − 0.25×ATR). Hanya MELEBAR, tidak pernah
   mengencangkan. Kausal: window berakhir di bar sinyal (tanpa lookahead).
2. `extg` — late-entry guard: skip SELL bila fill ≤ min-low(32 bar) + 0.5×ATR
   (mengejar dasar); skip BUY bila fill ≥ max-high(32 bar) − 0.5×ATR.

**Mekanika.** Keduanya hidup di mesin shadow forward-murni (`_shadow_eval_cache`
+ 2 helper murni yang bisa diunit-test). BOT_VERSION TIDAK di-bump — skor mesin
tidak berubah, jadi statistik shadow lama TETAP valid (pola RN-047 #4: reset
hanya saat mesin inti berganti). Varian baru mengumpulkan data mulai sekarang;
adopsi hanya bila PF forward ≥ baseline pada n≥20 (aturan promosi yang sudah ada).

**Guard test** (`tests/test_v4925_shadow_variants.py`, 17 test): widening/
never-tighten kedua arah, input degenerate (ATR 0/NaN), registry, wiring, dan
2 test integrasi replay (SL tersimpan melebar; sinyal chase di-skip, sinyal
sehat lolos).

**Verifikasi**: unittest 273/273; `bot.py --mode self-test` lulus.

## RN-050 — Adopsi standar "github-xauusd-architect"

Standar kerja untuk semua perubahan bot ke depan: (1) pemisahan lapisan GitHub
(riset/scanner/state/keamanan/kontrol-perubahan), (2) standar akurasi XAUUSD
(close-only, biaya realistis, filter rezim/sesi, WF + MC wajib), (3) output PR
wajib memuat: kode + dampak workflow/gate + risiko overfitting/lookahead yang
dicegah.

**Audit kepatuhan (2026-12-18):**
- Anti-lookahead: NOL pola terlarang (`shift(-n)`, `bfill`, `center=True`) di
  bot.py & compare_bot.py → kini DIKUNCI test `test_v4927_anti_lookahead.py`.
- Biaya realistis: spread/2 + slippage + fee_bps per instrumen ✅ (statis-
  konservatif; spread dinamis = opsi riset, bukan kebutuhan mendesak).
- Filter rezim & sesi ✅ (ADX, regime, session, news, rollover).
- Gate riset ✅ (IS/OOS, walk-forward multi-fold, OOS Monte Carlo, stress2x —
  kalibrasi menolak instrumen yang gagal, cek `failed_wf(...)`).
- Cron sebagai scanner/alert ✅; eksekusi order sensitif-tick sengaja TIDAK di
  serverless (mode manual, keputusan pemilik).
- Kekurangan yang diisi: CodeQL (security scanning) mingguan + per-PR;
  dependabot (RN-049) sudah jalan.

**Catatan pemilik (setelan browser):** Secret scanning + push protection,
Environments (required reviewer utk run manual yang menulis state), branch
protection `main` & `state-data`.

## RN-052 (2026-12-18, COMPARE v1.2 + bayangan) — Varian bayangan `tslope`: filter tren tanpa mengubah sinyal live

**Konteks.** Telaah presisi (18 Des) menunjukkan kelemahan struktural mean-reversion
pembanding: sinyal #3 (12/17 17:36 SELL @3699.21, t=−0.2) dan #4 (12/17 18:21 SELL
@3714.04, t=+2.2) adalah fade melawan rally kuat — dua-duanya SL −1.00R. Blokir
`slope_tstat ≥ 2.5` sudah ada, tapi t rendah ≠ aman saat jangkar SMA48 sendiri
masih bergerak melawan arah trade.

**Desain (pola RN-048):** varian bayangan `tslope` di compare_bot.py — sinyal live
TIDAK berubah sama sekali (engine, dedup, notif, versi tetap v1.2). Setiap sinyal
live baru juga dicatat di tabel `shadow_signals` (live_id UNIQUE) bersama flag
`aligned` = searah/tidaknya arah trade vs slope SMA48(15m; 1d utk SWING) selama
8 bar terakhir, ternormalisasi ATR14 (ambang 0.10×ATR; di bawahnya 'flat' =
varian tetap entry). Saat sinyal live ditutup (aturan SL-first yang sama):
- `aligned=1` → hasil varian = hasil live (varian ikut entry);
- `aligned=0` → hasil varian = 0.0R (varian akan skip fade tersebut);
- `live_r` selalu menyimpan hasil live → ΣR varian vs ΣR live pada set sinyal
  yang sama, pembandingan adil.

**Adopsi:** hanya bila n≥20 DAN ΣR varian > ΣR live (aturan RN-048). Rekap harian
21:05 UTC kini menampilkan baris "🧪 Bayangan tslope" bila ada sampel.

**Bukti non-regresi:** 18 test baru (`tests/test_v4928_compare_tshadow.py`) +
298 test lama lulus; self-test subprocess lulus; test anti-lookahead (RN-050)
tetap lulus — `trend_slope_dir` hanya memakai bar selesai (iloc[-1] vs
iloc[-1−lookback]), tanpa `shift(-n)`/`bfill`/`center=True`. `_close_shadow`
non-fatal (kegagalan bayangan tak boleh mengganggu resolusi sinyal live).

## RN-053 (2026-12-18) — Gate audit v2: modul versi pemilik (WF/MC penuh) + adapter bot.py + data asli

**Konteks.** Pemilik mengirim ulang handoff dengan Bagian 3-6 LENGKAP: modul
audit `vibe_github_xauusd_architect.py` v2 (XAUUSDConfig, walk-forward, Monte
Carlo, causality mutation-check, simulator biaya, gate produksi fail-closed),
test kontrak, CODEOWNERS, dependabot. Modul RN-051 versi Vibe digantikan.

**Eksekusi langkah 1-5 handoff (bukti di `reports/proof_ledger.json`, sha256
tercantum per entri):**
- Inventaris fasilitas GitHub → `github_facilities` dalam audit JSON (file +
  probe `git remote -v` / `gh auth status`).
- Audit forensik baris-terkunci → tetap di `reports/audit_forensic_bot.md`
  (RN-051) + addendum RN-053.
- Adapter bot.py (`make_bot_signal_fn`) → lulus uji non-mutasi parameter.
- Smoke synthetic → `PASSED_SYNTHETIC_SMOKE` (exit 0).
- Stress 2x biaya → tercatat di ledger; hasil asli memburuk konsisten.
- **Gate data asli (GC=F 15m, 60 hari, 4.452 bar): FAILED untuk kedua sinyal**
  (EMA bawaan: MC P95 DD 25.88%>18%; adapter bot.py: OOS exp −1.022R, n=2).
  Klaim "PASSED" produksi = belum ada dasarnya. Kausalitas & scan lookahead
  bot live: LULUS/NOL temuan.

**Keputusan yang butuh manusia:** (1) sumber data lebih panjang (≥1-2 tahun
15m) agar OOS ≥30 trade sebelum gate produksi bisa dinilai adil; (2) paritas
harness vs replay bot (filter sesi/news/termal) bila ingin audit mencerminkan
perilaku live penuh; (3) setelan browser: Environments/branch protection/
CODEOWNERS efektif setelah diaktifkan di server GitHub.

**Non-regresi:** pytest 518 lulus (termasuk 11 test kontrak baru + perbaikan 2
test kontrak workflow lama yang tertinggal dari RN-044); unittest suite OK.
**Dependabot:** versi repo (Sabtu, limit 3, labels) dipertahankan — superset
dari versi handoff, menghindari banjir PR.

## RN-054 (2026-12-18) — Celah RN-053 dikerjakan: gate produksi PASSED pertama (SWING, 2 tahun data asli)

**Perbaikan adapter (paritas, RN-053 celah #2):**
- BUG FIX: htf_rule adapter sebelumnya HARDCODED salah (SCALPING→4h); kini
  dibaca dari `TIMEFRAMES[mode]["htf"]` (SCALPING=1h, SWING/INTRADAY=4h).
- `session_parity=True` (default): sinyal di-nol-kan di luar gerbang waktu
  bot.py SENDIRI — `market_open`, `scalping_session_ok`, `rollover_blackout`,
  `weekend_gap_blackout` — dievaluasi di close bar (semua fungsi murni
  timestamp, kausal). Sisa gap paritas: filter news (kalender historis tak
  tersedia) & filter termal/choppy non-waktu (riset lanjutan).

**Sumber data panjang (RN-053 celah #1):** yfinance GC=F 1h = 730 hari penuh
(15m hanya 60 hari) → mode SWING bot (entry 1h, HTF 4h) bisa diaudit pada
2 TAHUN data asli. Stooq hourly: diblokir JavaScript challenge (jujur gagal);
Dukascopy tick = opsi berat berikutnya. SCALPING (entry 15m) tetap terbatas
60 hari via yfinance — butuh CSV broker/Dukascopy.

**HASIL — audit produksi pertama yang lulus penuh** (`reports/audit_real_1h_2y_swing.json`,
2 tahun GC=F 1h asli, 13.777 bar, adapter bot.py mode SWING th=74, stress 2x):
| Metrik | In-Sample | **Out-of-Sample** |
|---|---|---|
| Trade | 105 | **44 (SUFFICIENT_SAMPLE ≥30)** |
| Expectancy | +0.189R | **+0.309R** |
| Profit Factor | 1.33 | **1.58** |
| Win rate | 43.8% | 47.7% |
| Max DD | 13.2% | 7.0% |
- Stress 2x biaya OOS: +0.294R, PF 1.55 — **tetap lulus**.
- Monte Carlo (1000 sim): P95 DD 12.87% < 18%, ruin 0%.
- Causality mutation-check: LULUS. Scan lookahead repo: NOL temuan.
- **GATE: PASSED** (status produksi, bukan smoke) — pertama kali di repo ini.

**Catatan jujur yang menyertai PASSED:**
1. Walk-forward ringkasan 169 fold: hanya 16% positif — artefak jendela WF
   berbasis bar (240/80) pada sinyal JARANG (~1 trade/92 bar): mayoritas fold
   uji kosong (expectancy 0, dihitung non-positif), bukan kerugian. Perlu WF
   berbasis trade utk penilaian adil — dijadwalkan RN-055.
2. Harness tetap menyederhanakan: tanpa filter news, tanpa trailing/BE/TP1
   bertahap milik bot (exit SL/TP/time saja), spread statis. Tick asli (celah
   #4) tetap tak tersedia; proxy = tangga stress biaya 2x/3x/5x.
3. Modus SCALPING pada 60 hari (RN-053) tetap FAILED — keputusan adopsi
   per-mode, bukan menyetujui semuanya.

**Celah #3 (setelan browser) — checklist pemilik (±5 menit):**
1. Settings → Branches → Add rule: `main` → ✅ Require PR sebelum merge,
   ✅ Required approvals 1, ✅ Require status checks → pilih CodeQL; ulangi
   utk `state-data` (✅ lock branch).
2. Settings → Environments → New: `live` → ✅ Required reviewers = pelisasu.
3. CODEOWNERS otomatis efektif setelah branch protection aktif.
4. Settings → Code security → ✅ Secret scanning + ✅ Push protection.

## RN-055 (2026-12-18) — Walk-forward berbasis trade: catatan WF RN-054 tertutup dengan jujur

**Masalah.** WF bar-based (240/80) pada sinyal SWING yang jarang (~1 trade/92
bar) menghasilkan mayoritas fold uji KOSONG → 16% "positif" adalah artefak,
bukan penilaian sebenarnya.

**Solusi.** `run_walk_forward_trades(trades, cfg, n_folds=8)`: trade dibagi
kronologis rata per fold (±19 trade/fold pada dataset 2 tahun); fold tanpa
trade tidak dihitung gagal. Sinyal bot fix (tanpa re-optimisasi) — WF = uji
stabilitas kronologis. Tersedia di payload `walk_forward_trades`.

**Hasil pada data yang sama (SWING 2 th GC=F 1h, adapter bot.py, stress 2x):**
- Gate keseluruhan: **PASSED** (tetap).
- WF-trade: **6/8 fold positif (75%)**, avg +0.235R, min fold −0.383R (fold 2:
  26% WR — periode reversal pasar; fold 8 terkuat +0.746R).
- Makna: keuntungan TIDAK terkonsentrasi di satu periode; penurunan di fold
  2 & 7 dilaporkan terbuka sebagai karakter strategi, bukan disembunyikan.

**Test:** 2 test baru (kronologi fold, fold kosong/single) → pytest 522 lulus.

## RN-056 (2026-12-18) — Koreksi penting: paritas penuh MENURUNKAN klaim PASSED SWING

**Yang ditambahkan.** `position_parity=True` (default) di adapter: tiruan
cooldown live bot — sinyal diabaikan selama `max_hold_bars` dari sinyal
terakhir yang disimpan (bot: reject "open") + `cooldown_same/flip_min` antar
sinyal (bot: reject "cooldown_age"). Ditambah temuan bahwa filter rezim/choppy
/ADX/spike TERNYATA sudah tercakup otomatis (mereka hidup di dalam
`precompute_signals_for_threshold` → `evaluate_bar_pair_arrays` bot.py:2936).

**Koreksi hasil SWING 2 tahun (bukti `reports/audit_real_1h_2y_swing.json`):**
| | Tanpa paritas posisi (RN-054/55) | Dengan paritas penuh |
|---|---|---|
| Total trade | 149 | **49** (~100 sinyal bertumpuk dihapus) |
| In-Sample | +0.189R | **−0.211R (negatif)** |
| OOS | 44 tr, +0.309R | **16 tr (PRELIMINER)**, +0.394R, PF 1.78 |
| WF-trade | 75% positif | **29% positif** (7 fold) |
| Gate | PASSED | PASSED (teknis: OOS exp & MC lulus) — tapi n=16 < 30 |

**Makna jujur:** klaim PASSED RN-054/055 sebagian ditopang posisi bertumpuk
yang DILARANG bot live. Setelah paritas: IS negatif, OOS belum memadai,
stabilitas fold rendah. **Keputusan adopsi SWING TIDAK bisa diambil dari
angka ini.** Gate teknis tetap lulus (OOS +0.394R, MC P95 13.6%, stress 2x
+0.379R) — tapi itu bukan izin mengklaim akurat.

**SCALPING data panjang (celah #2):** Dukascopy 503/timeout dari sandbox;
Stooq JS-blocked; yfinance 15m max 60 hari. Status jujur: TIDAK BISA saat
ini. **Solusi zero-click yang diusulkan (RN-057 kandidat):** bot mengarsip
CSV 15m harian ke branch state-data → dataset panjang terkumpul otomatis
seiring waktu (6-12 bulan → audit SCALPING adil).

**Test:** 1 test paritas posisi baru → pytest 523 lulus. Sisa gap paritas:
filter news (kalender historis tak tersedia), 5-layer XAU live-only, spread
dinamis.

## RN-057 (2026-12-18) — Arsip data 15m zero-click: dataset panjang mengumpulkan dirinya sendiri

**Masalah (warisan RN-056):** audit SCALPING adil butuh riwayat 15m >= 1-2
tahun; tidak ada sumber gratis yang terjangkau dari CI (yfinance 15m max 60
hari, Dukascopy 503, Stooq JS-blocked).

**Solusi:** `data_archiver.py` + step baru di `bot_audit.yml` (4x/hari):
- Fetch 15m GC=F (keyless), buang bar berjalan, merge idempoten ke
  `data/xauusd_15m_history.csv` (dup ts: nilai lama menang — bar close final),
  urut, retensi 800 hari.
- File dipersist ke branch state-data bersama DB (satu commit, retry race
  yang sudah terbukti); di-restore di run berikutnya.
- Backfill 5d per run → run yang terlewat menyembuhkan diri sendiri.
- Non-fatal: gagal fetch tidak menjatuhkan run audit.
- Proyeksi: ±96 bar/hari → ±35 ribu bar/tahun (±2 MB). Dalam 6-12 bulan,
  audit SCALPING dengan sampel memadai menjadi mungkin — tanpa sentuhan
  pemilik.

**Bukti jalan:** smoke lokal 370 bar terarsip (2026-12-14 → 12-18, sha256
fdb1b129…); pytest 526 lulus (19 test kontrak: merge idempoten, prune,
kontrak workflow).

## RN-058 (2026-12-18) — cron audit ikut dijaga keep-alive (arsip RN-057 terlambat 4,7 jam)

**Kejadian.** 2026-12-18 08:04 UTC: verifikasi arsip 15m (RN-057) menunjukkan
`data/xauusd_15m_history.csv` belum ada di state-data — padahal PR #46 sudah
merge 07:56. Akar: cron audit 00:05 baru dieksekusi GitHub 04:50 (molor
4,7 jam), dan slot berikutnya (08:05) belum muncul setelah 12 menit polling.
Scheduler GitHub kembali mem-bintangi jadwal low-frequency — pola yang sama
yang menyelenakan SIRINE (RN-044). Dispatch manual oleh sesi Vibe ditolak
403 (batas izin permanen, bukan masalah kredensial).

**Solusi (satu baris + komentar).** Entri `"bot_audit.yml:18000"` ditambahkan
ke loop keep-alive piggyback RN-044 di signal_bot.yml: tick bot utama (tiap
5 menit, scheduler eksternal — tidak pernah drop) men-dispatch audit bila run
audit terakhir > 5 jam. Ambang 5 jam < gap terpanjang jadwal audit (8,5 jam),
jadi cron normal selalu menang dan piggyback hanya menambal slot yang molor.

**Kenapa aman dari dispatch ganda:**
1. `bot_audit.yml` sudah punya `workflow_dispatch` (sejak v4.9.17).
2. Concurrency group `bot-pipeline` mengantrekan run, tidak pernah paralel
   (proteksi non-fast-forward persist state yang sudah terbukti).
3. Setelah dispatch, `created_at` run baru menyegarkan umur → tick berikutnya
   tidak men-dispatch lagi.

**Kontrak:** test workflow (test_v4924_compare_bot.py) memverifikasi entri
`bot_audit.yml:18000` di loop keep-alive + trigger workflow_dispatch di
bot_audit.yml.

## RN-059 (2026-12-18) — overhaul mesin pembanding dari replay 60d + jawaban data utk aturan "SL seminim mungkin"

**Metode.** Replay ketiga mesin compare_bot (fungsi live asli, diimpor apa
adayanya) pada GC=F 15m 60 hari (4.469 bar, 2026-10-09 → 12-18), entry di
open bar berikut, biaya $0.35/sisi, resolusi SL-first — semantik sama
dengan resolusi live.

**Hasil replay (live vs varian):**
| Konfigurasi | n | WR | ΣR | PF |
|---|---|---|---|---|
| Live apa adanya (3 mesin) | 117 | 48% | −23.05R | 0.70 |
| — meanrev | 74 | 45% | −4.33R | 0.88 |
| — breakout | 43 | 53% | **−18.72R** | **0.54** |
| Meanrev + gate tslope | 41 | 49% | **+0.63R** | 1.03 |
| Gap-guard 0.5×SL (uji) | 116 | 47% | −24.87R | 0.68 |

**Keputusan (berbasis bukti, bukan selera):**
1. **Breakout DIPARKIR dari live** (`BREAKOUT_ENABLED=False`): PF 0.50,
   avg −0.49R/trade pada n=42 — satu-satunya penyumbang kerugian dominan.
   Kode & self-test tetap utk riset.
2. **Meanrev wajib melewati gate tslope** (`MEANREV_TSLOPE_GATE=True`):
   fade melawan slope SMA48 diblok. Konsisten dgn forensik 5 OP live
   (#3/#4 fade vs rally +$79–85, #5 pisau jatuh).
3. **SL tidak disentuh.** Uji pemilik "SL seminim mungkin" pada bot utama
   SCALPING (adapter paritas penuh, 17 sinyal 60d): SL 1.0x ΣR +1.10R
   (PF 1.11) → 0.75x −1.65R → 0.5x −5.13R. MAE median ~1.0–1.2R di semua
   varian: trade bernafas ~1R melawan posisi sebelum jalan — menyempitkan
   SL mengubah winner jadi loser (WR 41%→18%). SL live = pas-menempel.
4. Gap-guard DITOLAK oleh data: hanya memblok 1 entry yang justru +1.82R.
5. Turtle: 0 trade replay (data harian < 55 bar) — dibiarkan apa adanya.

**Caveat jujur:** meanrev+tslope +0.63R pada 60 hari = margin tipis
(PF 1.03), BUKAN klaim strategi terbukti; adopsi penuh tetap diukur via
shadow n≥20 + arsip panjang RN-057. Bot utama SCALPING 60d ini ΣR +1.10R
(n=17, PRELIMINER — belum memenuhi gate n≥30).

**Kontrak:** 3 test baru (TestRN059EngineOverhaul) + item self-test.

## RN-060 (2026-12-18) — dual MACD (preset pemilik): direplay dulu, hanya mode SWING H4 yang lolos masuk

**Permintaan pemilik:** tambahkan `dual_macd_pure` (2 MACD murni) sebagai
mesin pembanding. Diputuskan sesuai disiplin: REPLAY DULU, baru pasang.

**Replay (GC=F riil; biaya $0.35/sisi; SL=swing 12-bar ±0.15 ATR; exit =
SL keras atau cross-balik MACD):**
| Mode | Data | n | WR | ΣR | PF | Vonis |
|---|---|---|---|---|---|---|
| scalping M5 | 60d | 96 | 40% | −13.05R | 0.72 | GAGAL |
| intraday M15 | 60d | 35 | 46% | −5.54R | 0.61 | GAGAL |
| **swing H4** | **2y (730d 1h)** | 15 | **60%** | **+4.89R** | **1.86** | dipasang |

**Yang dipasang (mode SWING2, terpisah dari Turtle):**
- `engine_dual_macd(df1h)`: cross garis MACD(8,21) vs (12,26) di H4 close,
  cooldown 6 bar-H4 (via DB), re-entry searah diblok, chop |f−s|/ATR<0.06,
  SL swing H4 ±0.15 ATR, tolak SL>4 ATR (aturan SL_TOO_WIDE strategi).
- `resolve_outcomes` mendapat jalur SWING2: resolve pada bar H4, keluar
  SUNGGUHAN saat cross-balik MACD (soft exit milik strategi) — SL tetap
  dicek intrabar lebih dulu; TP 3R hanya backstop arsitektur.
- Data 1h baru di-fetch (`get_bars("60min",700,"1h","60d")`); kosong →
  engine skip non-fatal.

**Asumsi jujur yang dicatat:** `spread_ratio` di file preset tidak
didefinisikan → dipakai |fast−slow|/ATR14. Data M1 (butuh scalping asli)
tak tersedia via yfinance → mode scalping direplay proxy M5.

**Caveat:** swing H4 n=15 pada 2 tahun — belum memenuhi n≥30 gate; mesin
berlabel eksplisit "eksperimen", dinilai ulang saat n≥20 sinyal live.

## RN-061 (2026-12-18) — dual MACD diklarifikasi pemilik: versi MURNI tanpa SL & tanpa TP

**Klarifikasi pemilik:** posisi keluar HANYA saat persilangan balik MACD —
tanpa SL, tanpa TP. Implementasi RN-060 (SL swing + TP backstop) dikoreksi.

**Replay ulang versi murni (exit = cross balik saja; 1R = 1×ATR di entry):**
| Mode | n | WR | ΣR | PF | worst |
|---|---|---|---|---|---|
| scalping M5 | 112 | 54% | −0.80R | 0.99 | −10.26R |
| intraday M15 | 42 | 48% | −1.14R | 0.97 | −4.37R |
| **swing H4 (2y)** | 15 | **73%** | **+29.81R** | **3.81** | −4.86R |

**Pelajaran:** buang SL justru menaikkan H4 dari PF 1.86 → 3.81 — SL memotong
momen momentum yang justru jadi sumber profit strategi ini. Desain pemilik
benar utk H4. Scalping/intraday tetap tidak dipasang (PF < 1).

**Perubahan kode:** engine tanpa SL/TP (kolom sl/tp = 0, kompatibilitas
skema); resolve_outcomes SWING2 keluar HANYA di cross balik (R = PnL / ATR
entry); notifikasi Telegram berlabel "Tanpa SL/TP — kerugian tak terbatas
sampai exit". Peringatan jujur yang menyertai: tanpa SL, satu OP bisa
rugi jauh melebihi 1R (worst replay −10.26R di M5, −4.86R di H4) — mesin
ini tetap HANYA di bot pembanding A/B tanpa uang nyata.

## RN-062 (2026-12-18) — hasil racik parameter Dual MACD (grid IS/OOS) + mesin INTRADAY2

**Permintaan pemilik:** racik angka MACD terbaik utk scalping, intraday,
swing — dari rumus persilangan 2 MACD versi murni. Disiplin: grid 32
kombinasi (8 fast × 4 slow), CARI di IS 70% pertama, UJI jujur di OOS 30%
terakhir. Aturan sama dgn RN-061: exit hanya cross balik, 1R = ATR entry.

**Hasil racik (kandidat = positif di IS DAN OOS):**
| Mode | Resep terpilih | IS | OOS | Catatan |
|---|---|---|---|---|
| swing H4 | **(8,21)/(12,26) preset** | +20.2R PF 3.95 | +7.9R PF 2.50 | preset pemilik SUDAH optimal — tidak diubah |
| intraday M15 | **(8,21)/(19,39)** | +7.0R PF 1.57 | +9.2R PF 2.18 | kandidat terkuat → dipasang INTRADAY2 |
| scalping M5 | (6,17)/(10,30) | +13.1R PF 1.49 | +11.1R PF 2.55 | kandidat di atas kertas; TIDAK dipasang (worst −10R tanpa SL, M1 tak tersedia live) |

**Pola struktural:** slow MACD lebih lambat (19,39 / 10,30) memangkas
whipsaw; fast (8,21) menang di semua mode.

**Yang dipasang:** `engine_dual_macd_m15` (mode INTRADAY2, resep 8,21/19,39,
murni tanpa SL/TP, cooldown 3 bar-M15, chop 0.08, re-entry diblok) —
resolve pada bar M15 via cross balik, R = PnL/ATR entry. Eksperimen A/B,
tanpa uang nyata; dinilai ulang n≥20.

**Kejujuran:** jendela OOS M5/M15 (27 Nov–18 Des) = fase tren turun yang
ramah momentum — resep ini kandidat terbaik yg bisa dibuktikan data saat
ini, bukan jaminan. Hakim final = sampel live.

## RN-063 (2026-12-18) — akar sinyal Dual MACD bolong (laporan pemilik) + perbaikan lookback

**Laporan pemilik:** silang MACD M15 terlihat di MT5 (19:11 WIB), notifikasi
bot tidak datang. Diagnosa: run bot 11:10–12:11 UTC semuanya "no crossover".

**Akar & faktor yang ditemukan:**
1. Engine lama hanya memeriksa SATU bar terakhir — silang pada bar
   sebelumnya bolong bila timing fetch geser (run gagal/jeda). Di data
   GC=F, silang naik terjadi di bar 10:45 UTC (f−s −0.393→+0.533).
2. Sumber data bot = TwelveData (spot) dulu, yfinance (GC=F futures)
   cadangan — silang di spot vs futures bisa beda waktu/ada-tdk.
3. Silang yang terlihat pemilik mungkin di candle BERJALAN (screenshot
   menunjukkan countdown) — bot sengaja hanya menilai candle tertutup
   (anti-repaint); silang intrabar bisa hilang saat close.

**Perbaikan (RN-063):**
- Kedua engine dual-MACD kini memindai 4 bar tertutup terakhir
  (`DM_CROSS_LOOKBACK=4`) — silang tidak bolong lagi bila satu run ketinggalan.
- Dedup per-bar via tabel meta (`last_<mode>_bar`): satu silang = paling
  banyak satu notifikasi, tidak dobel antar-run.
- Log "no crossover" kini memuat angka f−s — diagnosis masa depan terlihat
  di log, bukan tebakan.

**Kontrak:** 3 test baru (cross bar lama tetap kirim; dedup anti-dobel;
reason bermuatan angka).

## RN-064 (2026-12-18) — SCALPING2: Dual MACD M5 preset pemilik "M5_balanced"

**Permintaan pemilik:** pasang profil JSON M5_balanced sebagai mesin
pembanding tambahan — MACD cepat (6,17, signal 5), MACD lambat (12,26,
signal 9), `min_spread_ratio` 0.10, `cooldown_bars` 6, `max_reentries_same_
direction` 1, versi MURNI: tanpa SL/TP, keluar HANYA saat cross balik.

**Replay jujur SEBELUM dipasang** (GC=F 5m, 60 hari, 13.407 bar, aturan sama
persis dgn engine): **n=72, WR 49%, ΣR +32.95R, PF 1.48, worst −4.75R** —
positif tapi jauh di bawah SWING2 (PF 3.81, 2y H4) dan INTRADAY2 (OOS PF
2.18). WR 49% + worst −4.75R = tanpa SL, satu posisi lawan-tren panjang bisa
menghapus banyak kemenangan kecil. Status: EKSPERIMEN A/B, bukan rekomendasi
uang nyata; sampel live penentu.

**Implementasi:** mesin 6 `engine_dual_macd_m5` (mode SCALPING2) di
compare_bot.py — scan 4 bar tertutup (`DM_CROSS_LOOKBACK`, warisan RN-063),
dedup per-bar via meta, cooldown 6 bar-M5 (30 menit), chop |f−s|/ATR<0.10,
re-entry searah diblok, resolve exit cross-balik pada bar M5 (1R = ATR M5 di
entry), notif "Tanpa SL/TP" ala SWING2/INTRADAY2. Data 5m: TwelveData lalu
yfinance 5m/60d. Parameter `signal` (5 vs 9) hanya tampilan histogram MT5 —
aturan silang dual_macd_pure memakai garis utama kedua MACD.

**Kontrak:** 7 test baru (TestRN064Scalping2): fire BUY murni, silang bar
lama tetap kirim, dedup anti-dobel, diam tanpa silang (f−s bernomor), chop
filter, resolve tutup saat cross balik, resep+format notif. Full suite:
545 passed. Self-test: SEMUA LULUS.

## RN-065 (2026-12-18) — varian bayangan "v22gates": 2 gerbang terbaik Pine v2.2

**Konteks:** pemilik membagikan strategy Pine "Dual MACD Pure v2.2 [Bot-Ready
Forensic]". Bedah forensik: engineering bagus (bar-close only, HTF non-repaint
idiom `lookahead_on`+[1] benar, pivot divergence non-repaint), TETAPI bertentangan
dgn aturan terbukti pemilik sendiri — memasang kembali SL+TP1+TP2+BE+soft-exit
(padahal data: SL memotong momen, H4 PF 3.81→1.86; M5 dgn SL PF 0.72 gagal),
melanggar `extra_indicators_allowed:false`, dan memuat 30+ angka ajaib tanpa
bukti backtest (risiko overfit). Keputusan pemilik: JANGAN pasang utuh; uji 2
gerbang terbaiknya sebagai varian bayangan.

**Dua gerbang yang diuji (port jujur):**
1. **Chop veto** (Pine `crossCount12>=3`): silang garis-MACD-cepat vs
   signal-EMA(5)-nya >= 3 kali dalam 12 bar tertutup -> veto.
2. **HTF bias** (Pine `f_htfSlowHealth`, idiom non-repaint): kesehatan
   slow-MACD pada bar HTF TERTUTUP sebelumnya (bar -2) — SCALPING2 -> M15
   slow (12,26,9); INTRADAY2 -> H1 slow (19,39,9); BUY wajib bull, SELL
   wajib bear, netral = lolos. SWING2 tidak dinilai (Pine: H4 standalone).

**Implementasi:** `insert_shadow_v22` (strategy `v22gates`) — menilai setiap
sinyal SCALPING2/INTRADAY2 live TANPA mengubahnya; `aligned=1` = varian akan
mengikuti, `aligned=0` = varian akan skip (0.0R, `live_r` tetap dicatat).
`_close_shadow` digeneralisasi: menutup SEMUA baris varian untuk satu sinyal
live (tslope + v22gates) dgn aturan sama. Digest otomatis menampilkan baris
"🧪 Bayangan v22gates". Aturan adopsi tetap: n>=20 DAN ΣR varian > ΣR live.

**Yang TIDAK diambil dari v2.2 (dan alasannya):** SL/TP/BE/soft-exit ( SL
memotong momen — data RN-060/061), skor 5 gerbang & divergence (indikator
tambahan + 30+ angka ajaib tanpa bukti), risk sizing 10x leverage (di luar
ifikasi bot pembanding yang tidak menyentuh uang nyata).

**Kontrak:** 5 test baru (TestRN065V22Gates): chop veto menangkap whipsaw,
HTF bear memveto BUY, tren bersih lolos dua gerbang, `_close_shadow` menutup
ua varian sekaligus dgn R benar, shadow_stats memuat v22gates. Full suite:
550 passed. Self-test: LULUS.

## RN-066 (2026-12-18) — SCALPING2F (preset "Fibonacci Gold" Pine v2.3) + gerbang bayangan "wibsess"

**Konteks:** pemilik membagikan Pine v2.3 "XAUUSD Tuned" (v2.2 + preset MACD
Fibonacci, filter sesi WIB 13:30–23:30, tuning SL gold). Bagian SL/skor/
divergence kembali ditolak (alasan RN-065). Dua hal baru diuji dgn replay
nyata SEBELUM dipasang (GC=F 5m, 60 hari, 13.417 bar, aturan murni tanpa
SL/TP, aturan identik antar preset):

| Varian | n | WR | ΣR | PF | worst |
|---|---|---|---|---|---|
| Appel (6,17)/(12,26) — terpasang | 72 | 49% | +32.92R | 1.48 | −4.75R |
| Appel + sesi WIB | 41 | 44% | +13.86R | 1.30 | −4.75R |
| Fib (5,13)/(13,34) | 91 | 66% | +88.92R | 2.11 | −18.58R |
| Fib + sesi WIB | 35 | 66% | +42.99R | 2.43 | −11.08R |

**Bacaan jujur:** Fib menonjol (PF 2.11 vs 1.48) TAPI worst −18.58R — satu
posisi tanpa-SL lawan tren panjang menghapus hasil berminggu-minggu; itu
wajah asli strategi tanpa SL. Sesi WIB: efek campuran (Appel turun, Fib
naik), n kecil — belum simpel bisa disimpulkan. Karena itu KEPUTUSAN:
adu langsung LIVE, bukan memercayai replay.

**Implementasi:**
1. Mesin ke-7 `SCALPING2F` (`engine_dual_macd_m5_fib`): fast (5,13,5),
   slow (13,34,8), M5 murni tanpa SL/TP, exit cross balik, 1R = ATR M5,
   cooldown 6 bar, chop 0.10 ATR, re-entry searah diblok, dedup per-bar.
   Aturan identik dgn SCALPING2 (Appel) — head-to-head Appel vs Fib pada
   data & aturan sama; sampel live penentu (n≥20 masing-masing).
2. Varian bayangan ketiga `wibsess` (`insert_shadow_wib`): gerbang sesi
   WIB 13:30–23:30 (Asia/Jakarta, input.session v2.3) — aligned=1 hanya
   bila sinyal lahir dalam sesi; posisi tetap dikelola 24 jam (sesuai
   v2.3). Dipasang untuk semua sinyal dual-MACD (SCALPING2/INTRADAY2/
   SCALPING2F) tanpa mengubah sinyal live.
3. `insert_shadow_v22` mengenali SCALPING2F: chop gate pakai fast Fib
   (5,13); HTF M5 pakai slow Fib (13,34) sesuai htfSlow Pine v2.3.

**Kontrak:** 5 test baru (TestRN066FibM5WibSess): fire BUY murni, dedup,
resolve tutup saat cross balik, gerbang WIB dalam/luar sesi, resep+nama+
notif. Full suite: 555 passed. Self-test: LULUS.

## RN-067 (2026-12-18/19) — audit gagal sejak 09:50 UTC: persist durable-state tumbang oleh subdir arsip

**Temuan saat "cek":** bot_audit.yml failure 09:50/14:51(fail)/18:20 UTC
(cancel), log: `cp: cannot create regular file
'/tmp/durable-state/data/xauusd_15m_history.csv'`. Akar: langkah persist
`mkdir -p /tmp/durable-state` saja — sejak RN-057/058 arsip
`data/xauusd_15m_history.csv` masuk FILES, cp ke subdir yang belum ada ->
`set -euo pipefail` -> job exit 1 SEBELUM commit -> arsip tak pernah sampai
ke state-data (tree tanpa file itu; restore tiap run gagal lalu backfill 5d
rebuild lalu hilang lagi). Efet samping: keluaran audit (calibrated params)
tak terpersist sejak 09:50. DB utama AMAN — signal_bot sync state-data tiap
5 menit ("state sync run=..." normal sampai 20:36).

**Perbaikan:** guard `mkdir -p "$(dirname "$f")"` di kedua sisi (copy &
restore) loop persist — bot_audit.yml DAN signal_bot.yml (pola sama, pencegahan).

**Kontrak:** 2 test baru di test_audit_contract.py: (1) kedua workflow wajib
memuat guard mkdir dirname; (2) simulasi shell loop persist dgn file subdir
harus lolos. Full suite: 557 passed. Self-test compare: LULUS.

## RN-068 (2026-12-19) — bedah forensik dual_macd_mtf_v4.0 pemilik + port "v40gates"

**Alat v4.0 (MTF, dari pemilik) diuji pakai alatnya sendiri di data nyata
GC=F 5m 60d (13.523 bar):**

1. **Unit test bawaan: 2/7 GAGAL.** `test_spread_ratio_resilient...` tren
   naik stabil terbaca BEARISH; `test_reentry...` 2.400 bar sintetis nol
   sinyal valid.
2. **Akar (matematis):** silang dua garis MACD beda-span mengukur KURVATUR,
   bukan arah. Pada tren linear, MACD pasangan (n1,n2) = (n2−n1)/2 × slope —
   pasangan span panjang bernilai LEBIH BESAR (H1: (19,39)→10s vs (6,17)→5.5s)
   sehingga tanda mf−ms TERBALIK di tren stabil → bias arah salah sistematis,
   BUY diblok & SELL diizinkan melawan tren.
3. **WFO alat sendiri (biaya 0.35):** M5 IS −152.75 / OOS −59.15, WR OOS 30%,
   fold positif 6/90 = GAGAL; M15 lemah positif (OOS +70.20, 8/33 fold).
   Jauh di bawah engine terpasang (M5 Appel PF 1.48; INTRADAY2 OOS PF 2.18).

**Keputusan pemilik:** JANGAN pasang v4.0 utuh; port ide bagus saja.

**Port (varian bayangan ke-4 `v40gates`, tanpa mengubah sinyal live):**
1. Veto `EXTENDED_CROSSOVER` — silang dgn |mf−ms| ekstrem (ratio v4.0:
   penyebut = range macd_slow 20 bar; ambang 2.80 M5 / 3.00 M15) -> skip.
2. Veto `SLOW_SLOPE_MISALIGNED` — slope macd_slow wajib searah sinyal.
EMA seed-SMA v4.0 TIDAK dipindah (mengubah angka engine terdokumentasi
RN-060..064). Bug bias arah v4.0 TIDAK dibawa.

**Bonus perbaikan:** `test_retry_expired_when_position_already_closed`
ternyata TERGANTUNG JAM — gagal bila dijalankan di jendela rollover blackout
NY 16:55–18:05 (terbukti gagal 3× konsisten pada 21:55–23:05 UTC lalu lolos
setelah blackout di-stub). Dipatok stub blackout agar deterministik.

**Kontrak:** 6 test baru (v40: extended veto, slope BUY/SELL, pass, koneksi
shadow; blackout test deterministik). Full suite: **561 passed, 0 failed**
(diverifikasi DI DALAM jendela blackout). Self-test compare: LULUS.

## RN-069 — Forensik akhir pekan: bug exit `resolve_outcomes` + bar berjalan (2026-12-18/19)

Mandat pemilik: "deteksi, analisa, sempurnakan semua bot; hanya terapkan yang
terbukti akurat." Dua bug live ditemukan, keduanya dibuktikan dulu sebelum
diperbaiki; dua kandidat perbaikan lain DITOLAK karena buktinya tidak cukup.

### Bug #1 (parah): pemindai exit melewati bar pertama setelah entry
- `resolve_outcomes` untuk engine murni (SWING2/INTRADAY2/SCALPING2/SCALPING2F)
  memindai exit mulai bar setelah `created_utc` DAN me-skip bar pertamanya
  (`if k == 0: continue`) — sisa logika SL/TP era RN-060 yang terbawa mentah
  saat RN-061 mengganti aturan ke "keluar saat cross balik".
- Akibat ganda: (a) pembalikan cepat 1–3 bar setelah entry TIDAK PERNAH
  menutup posisi (setelah garis berbalik, kondisi "cross turun baru" tak
  terpenuhi lagi sampai ada siklus cross berikutnya) → posisi menggantung
  OPEN melawan aturan murni pemilik; (b) `dedup_ok` memblok sinyal baru
  pada mode yang masih OPEN → sinyal berikutnya TERSUMBAT total.
- **Ukuran dampak (replay GC=F 5m 60d, 13.523 bar, aturan benar vs bug):**
  Appel n=72 ΣR +29.23→+30.08; Fib n=92 ΣR +95.02→+94.51 — agregat mirip,
  tapi 6 trade Appel exit-cepat (hold ≤3 bar, avg −2.85R) dibiar menggantung:
  laporan R tidak konsisten dgn aturan yang dijanjikan ke pemilik.
- **Fix:** kolom `entry_bar_utc` (timestamp bar silang dari engine, migrasi
  otomatis via `_ensure_column` di titik pakai — DB lama & self-test aman);
  resolve memindai `bars >= entry_bar + 1 TF` (aman utk anchor open maupun
  close) dan skip `k==0` dihapus. Fallback baris legacy: mulai setelah
  `created_utc` tanpa skip.

### Bug #2 (repaint live): bar berjalan ikut dievaluasi
- **Bukti empiris:** `yf.download("GC=F", 5m)` mengembalikan bar BELUM TUTUP;
  cron compare (:07 :22 :37 :52) selalu berada di tengah bar M5 → engine
  bisa menembak sinyal dari silang bar setengah jadi yang bisa batal saat
  bar tutup. Replay audit memakai bar tertutup → live ≠ replay.
- **Fix:** `_drop_forming(df, tf_sec, now)` membuang bar terakhir bila
  `index + TF > now`, diterapkan pada df15/df1d/df1h/df5 di `run_live`
  (resolve & engine menerima frame yang sama → konsisten).
- Bot utama TIDAK terdampak: `precompute_signals_for_threshold` berhenti di
  `n_ent − 2` (dua bar terakhir tak pernah dievaluasi).

### Kandidat yang DIUJI lalu DITOLAK (kontrak jujur)
- **Sinyal stale (silang balik sebelum terkirim):** 0 kejadian dalam 60 hari
  → tidak ada perubahan engine.
- **Gate weekend-gap utk entry murni:** 60d hanya 0–1 trade lintas akhir
  pekan, ΣR lintas weekend +0.89R; worst loss berasal dari pembalikan
  intraday (konsekuensi bawaan tanpa SL, bukan gap) → tidak ditambah gate
  tanpa bukti.

### Kontrak
- 5 test baru (entry_bar_utc disimpan; pembalikan bar-pertama menutup; baris
  legacy tetap tertutup; migrasi kolom; _drop_forming). Full suite:
  **566 passed, 0 failed**. Self-test compare: LULUS.
- Efek samping yang disengaja: sinyal lama yang tergantung OPEN karena bug #1
  akan tertutup pada run pertama setelah merge (bisa muncul notif hasil
  retroaktif — memang itu R yang sebenarnya menurut aturan).

## RN-070 — Arsip 15m gagal selamanya: redirect `>` membuat file kosong (2026-12-19)

Bukti run 50409499255 (23:21 UTC, pasca-fix #56): audit SUKSES tapi anotasi
"arsip 15m gagal (tidak fatal)" + log `EmptyDataError: No columns to parse
from file`.

**Rantai akar:**
1. Langkah restore bot_audit.yml: `git show "origin/state-data:...csv" >
   data/xauusd_15m_history.csv || echo` — shell redirect `>` MEMBUAT file
   kosong DULU, baru `git show` gagal (arsip memang belum pernah ada di
   state-data), lalu `|| echo` menenangkan. File KOSONG tertinggal.
2. `data_archiver.update_history_file`: `path.exists()` True → `read_csv`
   file kosong → EmptyDataError → exit 3 non-fatal, SETIAP run.
3. Arsip 15m tidak pernah tumbuh — dataset panjang audit SCALPING adil
   (RN-057) tertunda tanpa batas.

**Fix dua lapis:**
- bot_audit.yml: cek `git cat-file -e` dulu, redirect hanya bila file ada.
- data_archiver.py: file kosong/korup/kolom-tidak-lengkap → dianggap "belum
  ada riwayat", arsip mulai segar (tahan trik apapun dari sisi workflow).

**Kontrak:** 3 test baru (file kosong, file korup, contract restore-step).
Full suite **569 passed, 0 failed**. Smoke end-to-end file-kosong-nyata +
fetch jaringan: arsip segar tertulis.

## RN-071 — Riset berbasis literatur: filter tren H1 → varian bayangan `h1trend` (2026-12-19)

Mandat pemilik: jadikan bot semakin andal, bersumber ilmu yang valid.
**Fondasi ilmu (terverifikasi lewat pencarian web):**
- Moskowitz, Ooi & Pedersen (2012), *Journal of Financial Economics* 104:228-250
  — time-series momentum signifikan di 58 futures; arah = tanda momentum
  masa lalu (URL: sciencedirect.com/science/article/pii/S0304405X11002613).
- Hurst, Ooi & Pedersen (2017), *Journal of Portfolio Management* 44(1) —
  bukti trend-following 1880-2016 (67 pasar), Sharpe rata-rata ~0.4;
  posisi di-skalakan volatilitas.
Implikasi: arah sinyal dual-MACD kami selaras dengan bukti akademis
(momentum); peningkatan yang didukung bukti = **filter arah tren lebih
tinggi** + **kesabaran terhadap drawdown** (Sharpe 0.4 = rentetan rugi adalah
BAGIAN NORMAL sistem ini, bukan kerusakan).

**Eksperimen (GC=F 5m 60d, 13.523 bar, aturan exit benar pasca-RN-069):**
Grid filter sengaja kecil; uji paired per-fold (6×10 hari) + 4 definisi tren
untuk kekokohan + sensitivitas biaya:

| Varian | Appel ΣR/PF/maxDD | Fib ΣR/PF/maxDD | Paired fold |
|---|---|---|---|
| Dasar | +29.2 / 1.40 / −22.6 | +95.0 / 2.22 / −23.2 | — |
| F1 tren-H1 (ema8>21) | +28.6 / 2.06 / −10.5 | +75.3 / 3.43 / −11.7 | Appel +9.9R (3/6), **Fib −20.5R (1/6)** |
| F2 vol<=2x median | +22.0 / 1.31 | +86.1 / 2.11 | melemahkan Appel |
| F3 sesi 7-20UTC | +18.0 / 1.37 | +33.7 / 1.58 | memangkas pemenang |

Temuan kunci:
1. F1 (tren-H1) memperbaiki profil risiko Appel drastis (maxDD setengahnya,
   streak rugi 9→4) dan makin tahan biaya (biaya 0.30R/trade: dasar ΣR +7.6
   vs tren +18.7) — TAPI justru memangkas ΣR Fib (menang 1-2/6 fold paired):
   **bukti campuran → TIDAK boleh menyentuh sinyal live.**
2. WFO adaptif (pilih filter per-fold dari IS) TIDAK mengungguli dasar —
   seleksi dari sampel kecil miskin; konsisten dengan literatur multiple-testing.
3. Ekspektasi jujur full-sample: Appel E[R]=+0.41R/trade (CI95 ΣR bootstrap
   [−20.6, +80.6], P(ΣR<0)=13%); Fib E[R]=+1.03R ([+22.0, +163.9], P=1%).
   P(≥5 rugi beruntun) ≈ 100% (Appel) / 32% (Fib) — rentetan rugi adalah
   statistik wajar, bukan tanda bot rusak.

**Yang diterapkan: varian bayangan ke-5 `h1trend`** (definisi ema8>21 H1
dipatok a-priori SEBELUM melihat hasil per-definisi — anti data-snooping):
- aligned=1 hanya bila sinyal M5 searah tren H1; tren dari bar H1 TERTUTUP
  (bar H1 berjalan dibuang); data kurang = ikut live (netral).
- Hanya menilai SCALPING2/SCALPING2F (tempat buktinya ada); SWING2/INTRADAY2
  ikut live. Keputusan adopsi: n>=20 per kontrak RN-052.

**Kontrak:** 5 test baru. Full suite **574 passed, 0 failed**; self-test LULUS.

## RN-072 — Perbaikan mesin lemah berbasis harness riset permanen (2026-12-19)

**Masalah:** keputusan replay RN-059..071 memakai skrip ad-hoc di /tmp yang hilang
tiap sandbox berganti; mesin meanrev (ΣR −1.38R live) dan breakout (diparkir
RN-059, PF 0.50) belum ada jalan perbaikan yang bisa diaudit.

**Yang dibangun (permanen di repo):**
- `research/replay_engines.py` — replay semua engine compare-bot pada CSV nyata
  dgn aturan live persis (SL-first, biaya 0.15R/trade, exit cross-balik utk
  mesin murni). Dipakai: `python research/replay_engines.py --csv <f> --engine all`.
- `research/tune_weak.py` — grid tuning IS/OOS (60/40): parameter dipilih di IS,
  divalidasi di OOS; kombinasi overfit langsung terlihat.

**Snapshot semua engine (GC=F 60d, biaya 0.15R/trade):**
| engine | n | ΣR | PF |
|---|---|---|---|
| dual_macd_m5 (Appel) | 71 | +18.9R | 1.28 |
| dual_macd_m5_fib | 83 | +96.8R | 2.61 |
| meanrev | 50 | −1.3R | 0.94 |
| breakout | 44 | +3.4R | 1.11 |
| turtle (2y, harian) | 13 | +3.1R | 1.38 |

**Dua perbaikan diterapkan (IS/OOS positif dua-duanya, SL tidak disentuh):**
1. Meanrev: TP 1.3→3.0 ×ATR. Akar masalah = TP rapat memotong winner (RR 0.81
   lawan SL 1.6). Grid 162 kombinasi: TP 3.0 → IS +0.58R & OOS +5.75R; full
   n=47 ΣR +6.33R PF 1.21 (dari −1.31R). Entry (z 2.2, rsi2 15, gate tslope
   2.5) & SL 1.6 tidak diubah.
2. Breakout: dihidupkan kembali dgn filter tren EMA200 (entry hanya searah).
   Grid 54 kombinasi: EMA200 + TP 2.0R + SL 1.2 → IS +2.15R & OOS +6.05R
   (PF 1.88 OOS); full n=32 ΣR +8.20R PF 1.42. Tanpa filter IS tetap −2.6R;
   SL 1.0 lebih buruk (IS −0.5R) — filter tren, bukan SL, adalah perbaikannya.

**Catatan jujur:** bug replay sendiri ditemukan & diperbaiki saat sesi ini
(harga exit `0.0` saat posisi tak pernah tertutup → Fib sempat terbaca
−1286R; setelah fix +96.8R). Semua angka di atas adalah REPLAY, bukan jaminan
live; biaya 0.15R mungkin berbeda dgn eksekusi nyata; n kecil (13-83) —
sampel live yang memutuskan.

**Kontrak:** self-test 9/9 LULUS (label RN-072); full suite **574 passed,
0 failed**. Commit langsung ke main tanpa PR (permintaan pemilik).

## RN-076 — Kolaborasi AI Studio + uji stabilitas 6 fold (2026-12-19)

**Musyawarah AI (RN-075 berjalan):** `ai_deliberate.py` — Gemini
gemini-4-hydrogen menerima ringkasan status (≤6.000 char) dan mengembalikan
USULAN perbaikan (bukan sinyal) 1×/hari di audit 13:xx UTC (20:35 WIB) →
Telegram + `reports/ai_deliberation_last.md` (artifact). Kontrak dijaga test
(`tests/test_ai_deliberate.py`): prompt melarang sinyal, tanpa parameter
terlarang, key via header, non-fatal. AI = konsultan; diterapkan hanya setelah
review + test suite.

**Uji stabilitas 6 fold waktu (GC=F 5m 60d, ~10 hari/fold, biaya 0.15R):**
- dual_macd_m5_fib: **5/6 fold positif** (+15.3, +13.4, −4.3, +25.3, +25.4,
  +20.5) total +95.6R — satu fold negatif akibat SATU trade worst −19.4R
  (posisi lawan tren panjang tanpa SL, sifat mesin murni).
- dual_macd_m5 (Appel): 3/6 positif (−2.4, +10.8, +19.3, −8.2, −4.0, +7.1)
  total +22.5R — labil antar fold.

**Implikasi:** Fib tampil sebagai mesin terkuat & terkonsisten; Appel
median-nya tetap positif tapi butuh filter (eksperimen bayangan h1trend
RN-071 sedang mengukurnya). TIDAK ada perubahan live: keputusan adopsi tetap
menunggu n≥20 sampel live per kontrak RN-052. Risiko terbesar Fib = satu
trade tanpa-SL lawan tren (worst −19.4R); proteksi tingkat akun (heat limit,
weekly lock) adalah pembatasnya.
