# Bot Sinyal Trading v4.6.0 (XAUUSD, BTCUSD, ETHUSD, NAS100 — Mode Swing)

Bot sinyal trading otomatis yang berjalan penuh di GitHub Actions (gratis, tanpa server).
Bot menganalisis pasar hanya dari **bar yang sudah tertutup** (anti-lookahead, anti-repaint),
lalu mengirim sinyal lengkap ke **Telegram**: arah, Entry, SL, TP1–TP3, lot, dan metrik kualitas.

> **Jujur dari awal:** backtest profit ≠ profit di masa depan. Semua angka di notifikasi
> adalah hasil pengukuran nyata, bukan janji. Bot dirancang untuk **memilih-milih** —
> mayoritas waktu ia mengirim `NO_SIGNAL`, dan itu perilaku yang benar.

## Status Mode (v4.9.0e)

- **121 tes hijau** + `--mode self-test` PASS.
- **Dokter Internal aktif (v4.9.0e)**: tiap audit, bot memeriksa 6 gejala kesehatannya sendiri dan memberikan obat otomatis yang aman (cache usang, shadow macet, kalibrasi telat); kegagalan Telegram beruntun dilaporkan KRITIS.
- **Saldo riil akun TERVERIFIKASI (v4.9.2)**: USD 1.853.10 — dari screenshot MT5 pemilik 2026-12-14 (saldo $1.853.10, equity $1.875.03, margin level 1335%). Ukuran lot & semua rem risiko dihitung dari saldo nyata; log startup mencantumkan saldo + risiko/trade per gaya.
- **Spesifikasi kontrak broker TERVERIFIKASI (v4.9.2)**: dari screenshot MT5 yang sama, 0.01 lot XAUUSD di Headway = 1 troy oz = $1 PnL per $1.00 pergerakan — COCOK dengan asumsi CONTRACT_OZ=100 yang dipakai bot sejak awal. Satu lubang data spesifikasi broker resmi tertutup.
- **Fitur baru: Analisis Berlapis XAUUSD** (`--mode layered`, jalan otomatis di tiap audit harian → Telegram): peta fase multi-TF (D1/H4/H1/M15/M5, GC=F keyless) → Fibonacci + Order Block → likuiditas (equal highs/lows) & sesi → pemicu BOS/CHoCH + ATR/RSI → **Invalidasi & Keputusan per gaya (SCALPING/INTRADAY/SWING)**. Aturan keputusan objektif & konservatif: pasar tutup → LEWATI; choppy (ADX<20) di luar zona kunci → LEWATI; tanpa BOS → TUNGGU KONFIRMASI; EKSEKUSI hanya bila tren + BOS searah + ADX≥25. Berlabel jelas "analisis, BUKAN sinyal" — tidak menulis ke DB, tidak menggantikan pipeline sinyal.

## Kenapa Bot Aman dari Blokir GitHub & Tidak Kehilangan Sinyal (v4.6.5)

- **Repo publik = menit Actions gratis tanpa batas** untuk runner standar.
  Bot ini tidak akan menguras kuota apa pun.
- **3 slot/jam pada menit tidak bulat (:08, :23, :53)** — makin banyak slot,
  makin kecil celah sinyal terlewat; menit tidak bulat terbukti lebih patuh
  di penjadwal GitHub (cron cepat */10-*/15 terbukti dibuang).
- **Eval instan pasca-audit** (trigger `workflow_run`) — begitu audit harian
  menyatakan sebuah instrumen LULUS kalibrasi, pengecekan sinyal langsung
  jalan tanpa menunggu slot cron berikutnya. Ini trigger event resmi,
  bukan sleep-loop, jadi tidak melanggar kebijakan GitHub.
- **Umur sinyal SWING 90 menit** — menutup lag penjadwal yang teramati
  (pernah 74 menit). Pelindung keras tetap: sinyal dibuang bila harga sudah
  bergeser >30% jarak SL.
- **Dead-man's switch dua lapis**: alarm Telegram bila run produksi diam
  >6 jam ATAU 3 run gagal beruntun.
- **Concurrency `cancel-in-progress: false`** — run tidak pernah saling bunuh,
  tidak ada evaluasi yang hilang di tengah jalan.

| Instrumen | Swing (H1/H4) | Scalping (15m/1h) |
|---|---|---|
| XAUUSD | ✅ aktif jika lolos kalibrasi harian | ⛔ dimatikan struktural |
| BTCUSD | ✅ aktif jika lolos kalibrasi harian | ⛔ dimatikan struktural |
| ETHUSD | ✅ aktif jika lolos kalibrasi harian | ⛔ dimatikan struktural |
| NAS100 | ⛔ gagal gerbang backtest manual | ⛔ dimatikan struktural |

**Kenapa scalping dimatikan?** GitHub Actions hanya bisa jalan tiap 15 menit (cron).
Sinyal scalping dari bar 15 menit basi dalam ±12 menit — saat notifikasi dibaca,
harga sudah tidak valid. Sama seperti menerka lampu lalu lintas yang sudah lewat.
Swing (bar 1 jam / 4 jam) tidak kehilangan apa-apa dengan jeda 15 menit.

## Cara Membaca Sinyal di Telegram

```
🟢 XAUUSD | SWING | BUY
Bar close: 2026-12-14 10:00 (UTC) | Skor: 78/100
Setup: trend_break (TREND)
Entry (market): 2650.00 | Sumber data: binance_paxg
SL: 2638.00
🎯 TP1: 2662.00 | TP2: 2692.00 (target utama) | TP3: 2710.00
Lot: 0.03 ($30) | ADX 27 | RSI 56 | 10:00 UTC
🧪 TP1/TP3 = info manajemen posisi; yang dites & dikalibrasi = SL + TP2 (gaya manual).
⚡ Eksekusi ≤15 mnt; skip jika harga geser >30% jarak SL; tanpa SL = tidak trade.
```

- **BUY/SELL** — arah posisi.
- **Entry (market)** — eksekusi di harga pasar saat Anda baca (boleh beda tipis dari angka).
- **Sumber data** — asal harga (rantai sumber gratis tanpa API key: PAXG Binance/Kraken/Coinbase,
  spot Swissquote; kalibrasi spot otomatis agar mendekati harga broker Anda).
- **SL** — stop loss. **Wajib dipasang. Tidak ada SL = tidak trade.**
- **TP2 (target utama)** — yang dites backtest & dikalibrasi (gaya eksekusi manual:
  1 posisi, 1 SL, 1 TP, tanpa trailing).
- **TP1/TP3** — level **informasi** untuk manajemen posisi (mis. tutup sebagian di TP1);
  bukan bagian hasil backtest, jadi jangan jadikan patokan harapan profit.
- **Lot** — dihitung dari saldo × risiko per trade ÷ jarak SL, dibulatkan ke kelipatan 0.01.
- Baris terakhir = metrik kualitas (skor konfluensi, ADX, RSI) + kontrak eksekusi.

### Riwayat versi terbaru

- **v4.9.0e** — **Dokter Internal (permintaan pemilik: bot periksa & sembuhkan dirinya sendiri)**: setiap audit harian kini menjalankan 6 pemeriksaan mandiri + obat otomatis yang AMAN & IDEMPOTEN: (1) integritas DB state (PRAGMA quick_check); (2) cache kalender berita usang >48j → dibersihkan agar fetch segar dicoba; (3) evaluasi shadow macet >26j → penanda direset; (4) kalibrasi lewat jadwal >36j → penanda direset agar dicoba ulang; (5) **Telegram buta** (gagal kirim ≥3× beruntun, diukur via pencatatan hasil `send_telegram` baru) → 🔴 KRITIS, dilaporkan butuh tindakan manual (cek Secrets); (6) posisi manual zombie OPEN >7 hari → pengingat jurnal. Sehat → satu baris `🩺 Dokter Internal: ✅ SEHAT`. Filosofi: gejala ber-obat-aman diberikan langsung (self-heal di run berikutnya), sisanya dilaporkan jujur untuk eskalasi — TIDAK menyentuh mesin scoring/risiko. CLI baru `--mode doctor`. 8 tes baru (total 121).
- **v4.9.0d** — **saldo asli akun diterapkan**: pemilik mengonfirmasi saldo Headway = **USD 1.500** (sebelumnya asumsi default $10.000). Default `BOT_BALANCE` diubah 10000→1500 di kode + fallback kedua workflow + README; log startup kini mencantumkan saldo dasar & risiko/trade per gaya (transparansi penuh di log CI). Konsekuensi jujur yang DIDOKUMENTASIKAN: dgn lot minimum broker 0.01, sinyal ber-SL lebar bisa ditolak proteksi overshoot (risiko min-lot > 1,5× anggaran) — itu pelindung akun, bukan bug; tes lama yg diam-diam bergantung pd saldo default kini mengunci saldo eksplisit (`_pinned_balance`) agar tidak peka ke konfigurasi. 4 tes baru (total 113). BOT_VERSION tidak berubah (mesin scoring sentuh → statistik shadow tidak direset).
- **v4.9.0c** — perbaikan metodologis (mandat penuh pemilik): ditemukan bahwa statistik shadow lama (n=9 dst.) dibuat mesin scoring PRA-v4.9.0, sementara baris baru memakai mesin baru (poin OB-sweep + penolakan htf_tight_chop) — mencampurnya = n/PF menyesatkan. Kini ada **penjaga kontinuitas mesin shadow**: saat BOT_VERSION berganti, tabel shadow direset otomatis + dievaluasi ulang penuh dgn mesin terbaru, dan reset-nya DILAPORKAN terbuka di audit (data lama tetap aman di riwayat git state-data). 2 tes baru (total 109).
- **v4.9.0b** — sesi perawatan terjadwal (pasar tutup) per mandat pemilik: (1) verifikasi end-to-end jalur berita pasca-fix parser — fetch → filter USD-high → write-back state DB → fallback 7-hari dinyatakan KOHEREN (4 event USD High minggu ini terbaca benar); (2) **dead-man kini `if: always()`** — ditemukan buta bila langkah briefing gagal; (3) briefing 5-lapis dibuat non-fatal (kegagalan sementara tidak menjatuhkan run audit); (4) sumber D1 briefing diurutkan keyless dulu (yfinance) sebelum TwelveData/H4. 3 tes workflow baru (total 107).
- **v4.9.0** — adopsi terverifikasi atas file pihak ketiga `v5.1.0-mentor` yang dikirim pemilik (prosedur sama dgn v4.8.7: seluruh 23 fungsi berubah + 8 fungsi baru dibedah, suite dijalankan, lalu adaptasi). Diterima karena bukti: (1) **FIX #1 (bug nyata, terverifikasi ke sumber)** — parser kalender ForexFactory lama memakai format `%Y-%m-%d` padahal XML asli `MM-DD-YYYY` zona ET → SEMUA event gagal parse → blackout berita selama ini buta; kini MM-DD-YYYY + konversi ET→UTC; (2) **FIX #5** — replay audit/backtest kini memodelkan spread+slippage+gap-open+fee (SL terkena gap memberi hasil < -1R, jujur); (3) **gerbang makro baru di evaluate_signal** (mengencangkan, tidak melonggarkan): XAU ditahan bila melawan DXY 1h surge/crash, melawan delta yield riil DFII10, atau melawan bias 5-lapis; ETH ditahan bila melawan leader BTC 1h; (4) **analisis 5-lapis terintegrasi**: kini jadi gerbang live + dilampirkan ke pesan sinyal + `--mode xau-brief` (briefing 3 gaya dgn timeframe sesuai permintaan: SCALPING M15/M5→M5/M1, INTRADAY H4/H1→M15/M5, SWING D1/H4→H1/M15; D1 via sumber keyless — adaptasi kami); (5) FIX #3a/b — kalibrasi PAXG→spot hanya utk live (tidak menggeser bar historis) + bar akhir pekan sepi dibuang dari feed kripto utk XAU; (6) FIX #4 — jitter-catch selaras ke bar -1; (7) send_telegram: validasi format token + log error detail + fail-fast 4xx; (8) `--mode check` gagal keras bila Telegram gagal; (9) TwelveData paginasi + cache symbol buruk; (10) setup_logging force+line-buffered. **Dipulihkan dari v4.8.8 (mentor menghapusnya): transparansi shadow instrumen nonaktif** — audit tidak boleh menghilangkan baris diam-diam. Dibantah/diganti dengan alasan: `_la_*`/`--mode layered` v4.8.9 digantikan sistem 5-lapis mentor yang lebih dalam (teruji 104 tes); versi disatukan v5.1.0-mentor → **v4.9.0** (konstanta tunggal).
- **v4.8.9** — fitur permintaan pemilik: **analisis berlapis XAUUSD otomatis**. Mode CLI baru `--mode layered` + step baru di `bot_audit.yml` (jalan 2×/hari bersama audit) yang mengirim ke Telegram: (1) peta fase & struktur multi-TF (D1/H4/H1/M15/M5 dari GC=F keyless; EMA-stack + sekuens swing HH/HL/LH/LL); (2) leg impuls terbesar + Fibonacci retracement 38.2/50/61.8/78.6 + extension 1.618 (dinormalisasi arah leg) + Order Block (candle berlawanan terdekat sebelum impuls); (3) likuiditas (equal highs/lows berklaster) + label sesi (Asia/London/overlap/NY/rollover/akhir pekan); (4) pemicu BOS/CHoCH dari swing terkini TF eksekusi + ATR/RSI/ADX; (5) **Invalidasi & Keputusan per gaya SCALPING/INTRADAY/SWING** dengan aturan konservatif: pasar tutup → LEWATI; ADX<20 di luar zona kunci → LEWATI; choppy di zona kunci → TUNGGU; tren tanpa BOS → TUNGGU; EKSEKUSI hanya tren+BOS+ADX≥25. Ditemukan & diperbaiki saat QA: fib terbalik utk leg turun, pemicu memakai swing purba (kini TF sekunder 30 bar terakhir), "WIB" dobel. 10 tes baru (total 109 hijau). Tetap berlabel "analisis, BUKAN sinyal".
- **v4.8.8** — tindak lanjut audit harian 22:38 UTC (dipaste pemilik): (1) **fix tampilan news gate `unknown`** — `news_gate_status()` membaca status fallback SEBELUM `news_blackout()` (yang memicu fetch & update fallback), sehingga mode tertangkap `unknown` palsu; urutan dibalik (fetch dulu, baca belakangan) + 2 tes; (2) **transparansi shadow nonaktif** — akar hilangnya baris shadow ETH ditemukan di log run 22:38: kalibrasi 90-hari MENONAKTIFKAN `ETHUSD:SWING`, `ETHUSD:SCALPING`, `BTCUSD:SWING` (failed walk-forward), dan aturan lama melewatkan kunci nonaktif diam-diam; kini kunci nonaktif yang punya histori shadow tetap muncul dengan catatan jujur "instrumen NONAKTIF oleh kalibrasi — histori aman di DB" (data ETH 213 baris terverifikasi utuh) + 2 tes; (3) **slot cron `:35` → `:37`** — tes menangkap slot cadangan v4.8.7b berada di menit bulat (habis dibagi 5) yang justru rawan dibuang scheduler; (4) tes ekspor JSON tidak lagi memakai tanggal hardcoded (retak saat jam melampaui jendela 24 jam). 99 tes hijau.
- **v4.8.7b** — ketahanan jadwal: +2 slot cron cadangan produksi, audit dead-man ke-2 harian (16:45 UTC) usai insiden scheduler 13 jam; pemulihan otomatis via `workflow_run` terbukti bekerja (audit 19:28 mendeteksi, produksi hidup 19:29).
- **v4.8.7** — adopsi terverifikasi atas hardening pihak ketiga (bot.py `v4.8.6-hardened` yang dikirim pemilik): seluruh 51 fungsi dibedah (diff token) sebelum diadopsi, 95 tes hijau. Perbaikan nyata yang diadopsi: (1) **write-back cache berita ke state DB** — bug lama: circuit breaker 7-hari HANYA membaca `news_cache` tapi tak pernah ada yang menulisnya; kini tiap fetch sukses menyimpan kalender → failover berita benar-benar berfungsi; (2) **exit-parity gaya manual** — buku audit & backtest kini menghitung R gaya manual (1 posisi penuh, exit di TP2/SL, tanpa partial/trail) saat `BOT_EXIT_STYLE=manual`, menyelaraskan audit dengan eksekusi manual Anda; (3) **effective_balance** (opsional, default mati) — equity = saldo + PnL terealisasi untuk heat/correlation cap/weekly lock saat `BOT_TRACK_EQUITY=1`; (4) **TTL cache FRED 30 menit** + **cache mikrostruktur 30 detik** per instrumen (mengurangi panggilan jaringan); (5) **--mode self-test** — pengujian deterministik tanpa jaringan di runner; (6) User-Agent memakai BOT_VERSION (bukan hardcode v4.5); (7) audit harian memakai ulang data yang sudah diambil (lebih sedikit fetch); (8) kalibrasi SCALPING hanya saat ENABLE_SCALPING; (9) `latest_signals.json` kini memuat exit_style + batas umur/drift untuk executor; (10) format notifikasi: TP2 = target utama, TP1/TP3 sebagai referensi + label "Mode manual: 1 posisi penuh, 1 SL + 1 TP2". Adaptasi kami: versi tunggal v4.8.7 (bukan "-hardened"), komentar audit-trail dipulihkan, API `_fred_last` (obs_lookback), 4 tes baru. 95 tes hijau.
- **v4.8.6** — tindak lanjut audit forensik kedua (16 temuan; diverifikasi satu per satu): (1) **HIGH-03** — feed tanpa volume riil (Yahoo XAUUSD=X/^NDX) tidak lagi mengarang VWAP sintetis: vwap = NaN → skor vwap dilewati kedua arah (dulu fallback ke entry membuat +5 bias); (2) **CRIT-03** — minimum total trade OOS naik 4→20 (`BOT_MIN_OOS_TRADES`) sebelum varian/instrumen boleh aktif otomatis, sejajar gerbang promosi shadow; (3) **HIGH-05** — drift guard kini env-configurable (`BOT_MAX_ENTRY_DRIFT_FRAC`, default tetap 0.30); (4) **CRIT-01** — spesifikasi kontrak (pip/lot) ditampilkan di log setiap run agar wajib dicocokkan dengan broker MT5 (nilai sudah env-configurable sejak lama: XAU_PIP_VALUE dll.); (5) **LOW-01** — 7 artefak warisan (db/json/png lama) dihapus dari repo + .gitignore; (6) **LOW-02** — error fetch/parse news feed kini dicatat jenisnya. Terbantahkan dengan bukti: MED-05/HIGH-01 (rollover blackout 16:55–18:05 NY sudah ada), CRIT-02 (concurrency group tunggal `bot-pipeline` sudah menyatukan live+audit), MED-01 (penolakan lot dihitung & tampil di audit). Ditunda jujur: HMAC latest_signals.json (menunggu EA), kalibrasi mingguan, pemecahan file. 7 tes baru (total 91 hijau).
- **v4.8.5** — tindak lanjut audit forensik eksternal bot.py (perbaikan gap nyata, bukti utk yang sudah ada): (1) **RSK-01** news gate kini transparan — status sumber kalender (feed langsung / cache X jam / tanpa kalender + tanda USANG) tampil di Audit Forensik harian, log eksplisit saat cache usang, dan opsi `BOT_NEWS_STALE_BLOCK=1` utk menahan sinyal saat cache melewati batas usang (default tetap fail-open, perilaku tidak berubah); (2) **EXE-01** notif sinyal kini menampilkan batas waktu keras: "Berlaku s/d <UTC> (= WIB) | batas keras 90 mnt" — setelah itu sinyal sah tapi tidak boleh dieksekusi; (3) **ARC-04** fail-fast: startup berhenti dengan pesan jelas jika numpy/pandas hilang (bukan gagal tersembunyi); (4) **ARC-01** judul header dibersihkan + komentar eksplisit bahwa nama file `v4_2` adalah ID artefak state (bukan versi kode — mengganti nama akan memutus kontinuitas DB di branch state-data). Temuan lain diverifikasi: RSK-02 sudah tertangani stress-test biaya 2× di gerbang promosi; ARC-03 penolakan sudah dipersist ke state DB; DAT-01 XAU sudah multi-feed + kalibrasi spot; ARC-02 file-split tetap ditunda sengaja (keputusan XAUUSD_BLUEPRINT.md Bagian 6). 8 uji baru (total 84 hijau).
- **v4.8.4** — jam WIB di notif sinyal: baris "Bar close" kini memuat waktu Indonesia Barat (mis. 05:00 UTC = 12:00 WIB). Internal bot tetap UTC penuh (keamanan bar/gate/dedup); WIB hanya tampilan notif. 3 uji konversi baru (lintas tengah malam, format ISO, gagal-parse = kosong).
- **v4.8.3** — satu konstanta BOT_VERSION utk semua judul Telegram & log (judul audit tadinya masih "Bot v4.5" — hardcode lama terlewat 3 rilis).
- **v4.8.2** — tampilan jujur sentinel PF: kandidat bayangan dgn nol loss
  kini tampil `PF=tanpa-loss(n-min)`, bukan `PF=999` (angka sentinel lama
  bisa terbaca sbg PF nyata). Verifikasi forensik: seluruh angka audit
  harian cocok 100% dgn database produksi state-data.
- **v4.8.1** — perbaikan BUG UNIT krusial di quant_ml: barrier Triple Barrier
  kini persentase (close × (1 ± mult×vol)) dan CUSUM memakai log-return —
  sebelumnya barrier cuma ±0,2 sen di harga 3700 sehingga semua label noise
  (event 2.168/2.199 bar = hampir tiap bar). Kini 394 event bermakna.
  Rantai failover + Yahoo GC=F (keyless, futures — premium tercatat jujur).
  Fitur meta diperkaya (sesi, jarak swing, ema-gap, vol-ratio). Hasil jujur:
  AUC meta tetap ~0,5 dan TIDAK stabil (0,38–0,61) → meta-model dinyatakan
  TIDAK LAYAK utk produksi (3 iterasi habis), tetap terkunci bukti.
- **v4.8.0** — loader multi-feed + failover otomatis (`multi_feed_loader.py`)
  sesuai AGENTS.md v2: rantai sumber berurutan, timeout/error/invalid → pindah
  otomatis, sumber ber-API-key dilewati transparan (Sifting.io terverifikasi
  401 tanpa key; AlgoSpecial terverifikasi HTML — dua-duanya tidak keyless).
  Validasi integritas OHLC (high≥max(o,c), low≤min(o,c)), kalibrasi MT5
  terukur via Swissquote spot dengan cap ±0,5%, skema sinyal + `source_name`
  & `calibration_offset`. 7 uji failover/integritas baru (total 72 hijau).
  Demo hidup: primary dimatikan → failover ke Kraken PAXG sukses.
- **v4.7.0** — pipeline kuantitatif modular XAUUSD terbangun penuh sesuai
  AGENTS.md: `config.py`, `data_pipeline.py`, `regime_engine.py`,
  `strategies.py`, `quant_ml.py` (CUSUM + Triple Barrier + Meta-Labeling
  TimeSeriesSplit), `signal_higiene.py`, `backtest_and_tests.py`. 24 unit
  test baru (total 65, semua hijau) termasuk uji anti-look-ahead otomatis
  (mengubah data masa depan TIDAK boleh mengubah keputusan di t). Run data
  emas asli 2.199 bar PAXG H1: 13 sinyal primer lolos higiene; meta-model
  OOS AUC 0,47–0,53 = tidak ada kekuatan prediksi → TIDAK masuk produksi.
  Angka jelek dilaporkan jujur; tidak ada janji akurasi 99%.
- **v4.6.11** — cetak biru arsitektur resmi: `XAUUSD_BLUEPRINT.md` di akar repo.
  Berisi spesifikasi multi-gaya XAUUSD (rezim pasar, Hurst, CUSUM, Triple Barrier,
  Meta-Labeling) + peta pemetaan jujur: setiap modul spesifikasi (data_loader,
  regime_detector, strategies_classical, signal_dispatcher, backtest_runner) sudah
  hidup dan teruji di `bot.py`; modul ML (`quant_meta_filter`) tetap terkunci sampai
  >= 100 sampel OOS kumulatif — di luar itu adalah data mining, bukan bukti.
- **v4.6.10** — dua kandidat bukti baru di lab bayangan: `hu55` (sinyal tren hanya saat
  Hurst ≥0,55) dan `rydn` (arah XAU mengikuti arah perubahan real yield FRED, data
  strictly-past). Kandidat baru otomatis backfill sejarah penuh. Bukti awal (preliminer):
  keduanya tidak menyelamatkan mesin tren XAU (PF 0,50 / 0,63) — mesin tren XAU tetap
  mati, dan itu dicatat jujur.
- **v4.6.9** — audit penuh terhadap Knowledge Base XAUUSD ber-YAML: semua pagar patuh.
  Penolakan karena spread melebar kini punya kategori sendiri (`spread_wide`) di laporan
  mingguan "kenapa bot diam" — tidak lagi tercampur kategori umum.
- **v4.6.8** — transparansi kalibrasi emas di health-check: harga mentah PAXG vs spot vs
  offset terpisah jelas (raw/offset/eksekusi tidak dicampur), + Hurst resmi tampil di
  diagnostik evaluasi (label rezim harus jujur — 0.5 = acak, bukan "trending").
- **v4.6.7** — kurikulum kuantitatif open-access diterapkan: konteks makro emas keyless
  dari FRED (real yield 10Y TIPS + indeks dolar) tampil di tiap health-check, plus kalkulator
  Hurst versi benar (untuk membedakan tren/acak/pantulan — pelajaran dari label APEX yang salah).
- **v4.6.6** — umpan sinyal mesin-terbaca `latest_signals.json` di branch `state-data`
  (bekal executor MT5 otomatis, mis. EA di VPS gratis Headway). Otak tetap 100% di GitHub.
- **v4.6.5** — 3 slot cron/jam + eval instan pasca-audit (workflow_run) + umur sinyal
  SWING 90 mnt — paket anti-sinyal-terlewat tanpa melanggar kebijakan GitHub.
- **v4.6.4** — sinyal Telegram kini menampilkan TP1/TP2/TP3 lengkap + label jujur mana yang
  dites, dan sumber data asal harga.
- **v4.6.3** — rantai data emas 100% gratis tanpa API key (Swissquote spot, gold-api,
  PAXG Binance/Kraken/Coinbase) + kalibrasi harga spot ke candle PAXG.
- **v4.6.1** — mesin komite (pantulan & level) masuk laboratorium bayangan untuk instrumen
  yang sedang dicekal (jalan pulang XAU berbasis bukti).
- **v4.6.0** — komite keluarga strategi: champion tiap keluarga (tren/pantulan/level)
  via walk-forward; suara lintas keluarga aktif saat ≥2 keluarga lolos.

**Aturan main Anda:** eksekusi tidak wajib. Kalau harga sudah lari jauh (>30% jarak SL),
lewati — bot juga otomatis membatalkan sinyal basi seperti itu.

## Rem Keselamatan (berjalan otomatis)

1. **Weekly drawdown lock −3%**: rugi minggu berjalan mencapai 3% saldo → sinyal baru dikunci sampai Senin.
2. **Safe mode / hibernasi**: 3 SL beruntun → bot berhenti 24 jam dan memberi tahu Telegram.
3. **Gerbang berita**: 45 menit sebelum/sesudah rilis USD berdampak tinggi (FOMC, NFP, CPI) → tidak ada sinyal.
4. **Gap Senin**: 2 jam pertama setelah pasar buka Senin → tidak ada sinyal (spread belum stabil).
5. **Akhir pekan & rollover**: sinyal emas/indeks diblokir di luar jam pasar.
6. **Idempotensi**: satu bar = satu sinyal unik (`signal_id`), tidak akan dobel walau run ulang.
7. **Sinyal basi dibuang**: umur sinyal melewati batas atau harga geser >30% jarak SL → tidak dikirim.

## Rem Keselamatan Tambahan (v4.5.1–v4.5.4)

8. **WASPADA otomatis**: 10 trade terakhir memburuk (winrate ≤30% atau rata-rata R ≤ −0,30) →
   risiko per trade otomatis diturunkan 50% + peringatan Telegram; pulih sendiri saat performa membaik.
9. **Laboratorium bayangan (shadow mode)**: varian strategi kandidat diuji diam-diam di data live
   (tidak dikirim ke Telegram); baru naik ke produksi setelah ≥20 sinyal bayangan terbukti lebih baik.
10. **Kontrak eksekusi di setiap sinyal**: "Eksekusi ≤15 mnt; skip jika harga geser >30% jarak SL;
    tanpa SL = tidak trade."
11. **State permanen**: database + parameter kalibrasi disimpan di branch `state-data` (tahan
    terhadap pembersihan cache GitHub) — rem keselamatan tidak pernah kehilangan ingatan lagi.
12. **Alarm bot diam**: produksi tidak jalan >6 jam → alarm Telegram (tidak lagi hanya saat run gagal).

## Yang Berjalan di GitHub (Anda Tidak Perlu Apa-Apa)

- **Workflow produksi** (`signal_bot.yml`): cron per jam di menit :23 dan :53 (jadwal frekuensi
  tinggi terbukti dibuang penjadwal GitHub), durasi < 60 detik, tanpa loop sleep. **Tambahan
  v4.5.5/v4.5.7**: workflow juga jalan otomatis tiap kali kode di-push ke `main` — ini jadi
  pemicu andal saat penjadwal GitHub mogok (terbukti beberapa slot cron dibuang tanpa jejak).
- **Workflow audit harian** (`bot_audit.yml`): tiap pagi 04:05 UTC — evaluasi sinyal live (slot
  harian kedua), kalibrasi ulang walk-forward, audit forensik (setiap sinyal di-replay vs harga
  nyata), deteksi *strategy decay* (label **"PERLU KALIBRASI ULANG"** ke Telegram kalau performa
  live turun jauh di bawah baseline backtest), laporan penolakan ("kenapa bot diam?"), laporan
  mingguan tiap Senin, dan **dead-man's switch** (alarm kalau bot diam >6 jam atau 3 run gagal
  beruntun). Sejak v4.5.7 audit juga jalan otomatis tiap push ke `main`.
- **State** (database SQLite + parameter kalibrasi) disimpan permanen di branch `state-data`
  (dipulihkan otomatis tiap run; GitHub Actions Cache hanya cadangan) — tidak pernah di-commit
  ke `main`.

## Jalan Menuju Eksekusi Otomatis (v4.6.6+)

Eksekusi otomatis **tidak mungkin 100% di GitHub** (MT5 butuh terminal Windows hidup;
GitHub = Linux sementara; Headway tidak punya API publik). Solusinya dua lapis:

1. **Otak tetap di GitHub (gratis, sudah jalan)** — setiap sinyal kini diekspor ke
   `latest_signals.json` di branch `state-data`, bisa dibaca mesin lewat URL publik:
   `https://raw.githubusercontent.com/pelisasu/Quantitative-Multi-Asset-Signal-Bot/state-data/latest_signals.json`
2. **Tangan di terminal MT5** — sebuah EA kecil membaca URL itu tiap menit dan mengeksekusi
   dengan SL/TP menempel sejak awal. Rumahnya: **VPS gratis Headway** (untuk klien yang
   memenuhi syarat volume/saldo — tanyakan ke support Headway) atau PC Windows sendiri.
   Aturan tetap: **DEMO dulu 2-4 minggu**, risiko ≤0.5%, batas rugi harian −3%.

## Komite Keluarga Strategi (v4.6.0+)

Strategi kini dikelompokkan jadi 3 keluarga: **tren** (engine utama, sudah live), **pantulan**
(fade kondisi ekstrem RSI + z-score), dan **level** (tarik-balik di batas kanal Donchian).

- **Lapis 1 (sudah jalan)**: setiap keluarga ikut lomba yang SAMA dan KETAT dengan engine tren —
  walk-forward 4 fold, out-of-sample terpisah, uji biaya 2×, Monte Carlo 500. Hanya juara yang
  lulus SEMUA gerbang yang boleh lanjut. Hasil perdana (jujur):
  - ETHUSD **level** (lvl20): LULUS — OOS PF 1.34 (n=39, PRELIMINER), Full PF 1.30, WR 39%,
    MDD 6.9%, MC 79%, stress 2× 1.01.
  - BTCUSD pantulan & level, ETHUSD pantulan: GAGAL gerbang (OOS PF 0.60–0.85) → dimatikan,
    tidak dipaksakan.
- **Lapis 2 (voting lintas keluarga)**: baru dibangun setelah ≥2 keluarga punya juara yang lulus
  untuk instrumen yang sama. Sinyal masuk Telegram hanya kalau ≥2 dari 3 keluarga sepakat —
  jumlah sinyal jadi LEBIH SEDIKIT, bukan lebih banyak.
- Diuji via `python bot.py --mode committee` (tidak menyentuh jalur produksi live/audit).
  Hasil juara tersimpan di `committee_params_v1.json`.

## Cara Mengubah Risiko (satu tempat, tanpa sentuh kode)

Buka **Settings > Secrets and variables > Actions > tab Variables**:

| Nama variabel | Default | Arti |
|---|---|---|
| `BOT_BALANCE` | `1853.10` | Saldo akun Anda (USD) — saldo riil terverifikasi screenshot MT5 sejak v4.9.2 |
| `BOT_RISK_PCT` | lihat `bot.py` (≈0.75%) | Risiko per trade (% saldo) |

Semakin kecil saldo, makin sering lot minimum 0.01 tidak cukup kecil → bot menolak
sinyal (proteksi bawaan, bukan bug).

## Cara Mematikan Bot (sementara / permanen)

- Sementara: tab **Actions > Quantitative Multi-Asset Signal Bot > ⋯ > Disable workflow**.
- Permanen: hapus file `.github/workflows/signal_bot.yml` via commit, atau disable kedua workflow.

## Jurnal Eksekusi Manual (Mohon Diisi Setelah Trade)

Untuk membandingkan sinyal bot vs hasil nyata di MT5, catat ringkas per trade —
balas notifikasi Telegram-nya atau simpan di catatan dengan format:

```
YYYY-MM-DD | XAUUSD SWING BUY | Entry 2650.00 | SL 2638.00 TP 2692.00 | Lot 0.03
Hasil: TP / SL / batal manual | R: +2.0 / -1.0 | Catatan: (mis. eksekusi telat 5 menit)
```

Data ini yang dibandingkan audit forensik harian dengan teori backtest — kalau realita
jauh lebih buruk (slippage, eksekusi telat), angka audit akan menunjukkannya.

## Struktur Teknis (ringkas)

- `bot.py` — semua: data layer (failover multi-sumber gratis + kalibrasi anchor spot),
  mesin sinyal deterministik (konfluensi skor + filter rezim ADX/EMA multi-timeframe),
  kalibrasi walk-forward + Monte Carlo dengan gerbang `PF(OOS) ≥ 1.05` dan `MC ≥ 55%`,
  backtest gaya eksekusi manual (spread + slippage, SL-prioritas di bar ambigu),
  gerbang keselamatan, SQLite state, notifikasi Telegram.
- `tests/test_forensic_bot.py` — 15 unit test invarian (urutan harga, lot 0.01,
  jam pasar/gap Senin, news gate, weekly lock, hibernasi, dedup, SL-prioritas replay).
  CI **merah** jika ada perubahan kode yang melanggar konstanta keselamatan.
- `.github/workflows/signal_bot.yml` + `bot_audit.yml` — produksi + audit.

## Revo Analyst — OP Pribadi (jalur KEDUA, independen)

- `revo_analyst.py` + `.github/workflows/revo_analyst.yml` — analisa **OP pribadi**
  dengan metodologi terpisah dari bot utama: bias D1 (EMA50/200+slope), momentum 1h
  (RSI+MACD), likuiditas (equal highs/lows + deteksi sweep), zona fib 38.2–61.8%,
  sesi & biaya (TP ≥ 3× spread, R:R ≥ 1.5). Skor konfluensi ≥65 → notif
  **"BUY/SELL sekarang"**; 45–64 → "TUNGGU"; <45 → **diam** (anti-spam), briefing
  singkat hanya di buka sesi London/NY.
- Cron sendiri (menit 13/43), state anti-duplikat di branch `state-data`
  (`analyst_state.json`). Hanya bar tertutup (candle berjalan dibuang — no lookahead).
- Setiap pesan wajib berlabel: **analisa independen, BUKAN sinyal kalibrasi bot**.
  Dua jalur ini sengaja TIDAK saling menunggu — Prof menerima dua sudut pandang.
- Uji live 2026-12-14 (data asli): bias BEARISH + momentum BEAR, skor 55, tanpa
  trigger → keputusan "diam". 101 tes total hijau (12 tes baru khusus analyst).

## v4.9.8 — Adopsi Terukur dari Mesin "v5.0.0-XAU" (rekayasa bagus diambil, rem risiko tetap)

- Pemilik mengirim mesin rewrite "v5.0.0-XAU" khusus XAUUSD dan minta digabung. Prinsip tetap: **ide rekayasa bagus diadopsi sebagai patch terukur; penggantian total tetap ditolak** (mesin itu membawa overshoot 2,5×, hard cap 2%/trade, weekly lock 4,5% — melanggar keputusan pemilik).
- **Diadopsi (3 item):**
  1. **Host circuit breaker** — host yang membalas HTTP 403/451 diistirahatkan 30 menit sepanjang run (anti-ban, anti-buang waktu); semua 16 titik data HTTP kini lewat `_http_get`. 429 tetap jadi keputusan pemanggil (backoff/Retry-After masing-masing).
  2. **`data-api.binance.vision` diurutkan PERTAMA** — runner US pasti gagal di api.binance.com; jangan buang 1 request gagal tiap panggilan.
  3. **Anti-spam Telegram** — pesan error identik dalam 60 menit tidak dikirim ulang (cukup dicatat di log).
- **Ditolak dari mesin itu:** rem risiko longgar (lihat atas), mode INTRADAY tanpa validasi (= R-12, wajib lantai penuh), pesan Telegram 6 baris (informasi 5-lapis dinilai lebih bermanfaat bagi pemilik).
- **Status:** 205 tes hijau + self-test PASS.

## v4.9.7 — Audit Keenam: 4 Bug Nyata Diperbaiki, 1 Klaim Dibantah Data, Rewrite v5.0.0 DITOLAK

- Audit eksternal keenam mengirim 8 klaim penyebab "0 sinyal" + **rewrite total bot.py "v5.0.0" (134 KB)**. Vonis klaim-per-klaim (diverifikasi ke kode asli + data state):
  | # | Klaim | Vonis | Tindakan |
  |---|---|---|---|
  | 1 | lot-floor membunuh ~95% sinyal | **DIBANTAH** (risk=0 di reject_counts) | — |
  | 1b | bucket-cap 1.00% < per-trade overshoot 1.125% → kontradiksi | **NYATA** | cap 1.15% (paritas envelope; 2 posisi sebucket tetap terkunci) |
  | 2 | ruang_atr=0 membunuh sinyal BREAKOUT | **NYATA** (latent) | proyeksi target 1× leg di luar ekstrem |
  | 3 | umur sinyal diukur dari bar OPEN → cron telat membunuh sinyal segar | **NYATA** | kini dari BAR CLOSE (`_signal_age_min`) |
  | 4 | api.binance.com HTTP 451 di runner US; SCALPING tanpa paxg/kraken | **NYATA** | fallback `data-api.binance.vision`; helper `_finalize_xau_entry_df` = paritas penuh SWING/SCALPING (CME + kalibrasi spot) |
  | 5 | longgarkan 14 kondisi strategi | RISET | masuk antrian (ubah hasil kalibrasi — bukan patch) |
  | 6 | "kalibrasi mematikan semua instrumen" | BENAR tapi BY DESIGN | gerbang jujur, bukan bug |
  | 7 | paritas 5-filter vs backtest | SUDAH DIANTRIAN | RN-005 R-9b |
  | 8 | flag scalping mati | kebijakan direvisi | flag = kill-switch default **ON**; kelayakan tetap oleh kalibrasi (XAUUSD & BTCUSD SCALPING enabled=True, PRELIMINER diumumkan jujur) |
- **REJECT TOTAL rewrite v5.0.0**: overshoot 2.5×, cap 2%/trade, heat 4%, weekly lock 4.5% = melanggar keputusan pemilik (0.5%/0.75%) dan menghapus puluhan perbaikan teraudit.
- **Status:** 194 tes hijau + self-test PASS.

## v4.9.6 — Audit Kelima: "Kenapa Belum Ada Sinyal?" — Vonis Berbasis Data + 2 Perbaikan Terukur

- **Bantahan besar dengan bukti data bot sendiri** — analisa eksternal mengklaim "penyebab paling besar = penolakan lot-floor/overshoot". Data aktual `trading_signals_v4_2.db` (branch `state-data`) membantahnya:

  | Alasan tolak | Jumlah |
  |---|---|
  | scalping_off (flag mati) | 552 |
  | disabled (kalibrasi WF) | 209 |
  | score (< ambang) | 68 |
  | choppy (regime) | 67 |
  | **risk (overshoot lot)** | **0** |

  Matematika klaim COCOK (swing 0.75% = $13.90, cap 1.5× = $20.85; Tier A ×0.85 = $11.81 / $17.72) — tapi `risk=0` berarti `calc_lot()` BELUM PERNAH menolak. Penyebab sebenarnya: SCALPING OFF via flag + semua SWING disabled oleh kalibrasi walk-forward (XAUUSD SWING failed_wf 3/4, oos_pf=0.99) + skor/choppy. Klaim lot-floor tetap relevan sebagai risiko masa depan (R-5).
- **Diterima A (paritas sl_ref)** — pelebaran SL hingga 1.30× via `sl_ref` DIHAPUS dari `evaluate_signal()`. `sl_ref` kini display-only (tetap tampil di Telegram sebagai informasi). R:R live = persis hasil kalibrasi. Ditutup lebih awal dari RN-005 R-9a karena sudah 2× di-flag audit dan aman (tidak mengubah kalkulasi kalibrasi).
- **Diterima B (tier_mult tak membunuh sinyal di floor min-lot)** — pada lot minimum 0.01, tier_mult 0.85 tidak mampu memperkecil lot; kini bila tiered budget tertolak di floor, uji ulang dengan budget DASAR (0.75%/0.50%). Rem keras TIDAK berubah: penolakan tetap pada overshoot > 1.5× budget DASAR (envelope $20.85/$13.90). Risiko per trade maksimum efektif tetap ≤ ~1.13%.
- **Ditolak C (naik risiko swing ke 1.00%)** — keputusan pemilik: 0.5% scalp / 0.75% swing TIDAK DINEGOSIASIKAN. Env `BOT_RISK_SWING` tersedia bila suatu saat pemilik memutuskan sendiri.
- **Cent account** — sudah pernah ditolak pemilik sebelumnya (tetap di Headway Standard).
- **Solusi #3 (diversifikasi) & #4 (gaya M30 INTRADAY)** — masuk antrian riset sebagai **R-12**: gaya INTRADAY M30 (4H/1H → 30m, SL 1.8–2.0×ATR30m ≈ $9–16) dengan syarat mutlak WF 4-fold + OOS n≥40 + Monte Carlo + Stress 2×.
- **HOTFIX v4.9.6b (laporan pemilik 12:05Z):** briefing 5 lapis crash `KeyError: 'INTRADAY'` —
  regresi v4.9.5 #4 (blok sesi memakai `TIMEFRAMES[mode]` padahal label 5-lapis = SCALPING/INTRADAY/SWING).
  Kini interval bar diinfer dari data (tahan gap akhir pekan); tes regresi 3 buah ditambahkan. **181 tes hijau + self-test PASS.**

## v4.9.5 — Audit Keempat: 3 Edge-Case Operasional + 3 Penguatan Statistik (semua klaim terverifikasi)

- Audit eksternal keempat atas v4.9.4 diverifikasi klaim-per-klaim. **Semua klaim TERKONFIRMASI**; yang aman diperbaiki langsung, yang mengubah kalkulasi produksi masuk antrian riset (RN-005):
  1. **Urutan run_audit()** — `monitor_open_trades()` kini di baris PALING ATAS, sebelum rem risiko (circuit breaker / weekly lock / early warning membaca status posisi yang segar, bukan basi).
  2. **Retry makin ketat** — sinyal yang posisinya SUDAH tertutup → `notified=-1` (basi); harga live sudah geser > 0.30× SL (`MAX_ENTRY_DRIFT_FRAC`) → expired; harga tak tersedia → fail-open (umur & blackout sudah lolos).
  3. **Kalibrasi offset PAXG tahan “awal jam”** — saat forming bar belum terbit, offset kini memakai live ticker Binance/Kraken (fungsi sudah ada di kode); `_fetch_spot_xau()` diberi cache TTL 15 detik agar feed Swissquote tidak dipukul dua kali per siklus.
  4. **Sesi 5-lapis dari waktu BAR** (close bar terakhir), bukan jam sistem — label jujur untuk bar yang dianalisa dan tetap benar saat replay/audit; dead code `eatr` dihapus.
  5. **Mitigasi OB = paritas penuh dgn mesin backtest** — `analyze_xau_5layer_df()` kini menolak OB yang sudah ditembus balik (close kembali melewati zona), persis aturan `evaluate_bar_pair_arrays()`; OB jebol tidak lagi menarik `sl_ref`.
  6. **Stress 2× pada OOS STITCHED** — dulu dihitung di full range (mayoritas in-sample) sehingga strategi yang sudah negatif di OOS murni saat biaya 2× bisa lolos; kini per fold lalu digabung (committee + run_calibration).
  7. **`strong_stitched_oos` wajib ≥2 fold lulus** saat folds ≥3 — satu periode tren ekstrem tidak lagi meloloskan strategi lewat 1 fold.
  8. **Shadow murni forward** — reset versi tidak lagi menanam histori masa lalu sebagai “hasil shadow” (`eff_since = since_ts` juga saat tabel kosong; menutup C1).
- **Masuk antrian riset RN-005** (mengubah kalkulasi produksi, wajib lantai docs→uji→shadow→produksi): modifikasi `sl_ref` 1.30× yang menyusutkan R:R live vs kalibrasi (= R-9), model `live_sizing` $1.853,10 + floor 0.01 + overshoot 1.5× di backtest (= R-5), dan verifikasi historis 5 filter live (= R-9).
- **171 tes hijau + self-test PASS.**

## v4.9.4 — Audit Baris-Per-Baris Ketiga: 8 Bug Terverifikasi Diperbaiki

- Audit eksternal ketiga atas v4.9.3 diverifikasi klaim-per-klaim ke baris kode. **8 dari 8 bug terbukti & diperbaiki** (22 tes baru mengunci masing-masing):
  1. **BUG#1 (KRITIS)** — `run_audit()` melewatkan PERMANEN sinyal SWING yang masih terbuka saat audit berjalan (replay → None → skip, sementara `last_audit_ts` tetap maju) → statistik WR/PF/decay buta terhadap mayoritas trade SWING. Kini audit berbasis **posisi TERTUTUP** (`open_trades WHERE status!='OPEN' AND closed_ts > since`), `monitor_open_trades()` dipanggil dulu agar status segar; posisi yang masih terbuka otomatis teraudit pada run berikutnya setelah ditutup. R memakai `r_result` monitor (paritas live spread/slip/fee) — lebih otoritatif dari replay.
  2. **BUG#2 (KRITIS)** — `update_weekly_lock()` tanpa pelindung → notifikasi "🔒 Weekly Drawdown Lock" spam 5×/jam selama seminggu penuh setelah lock aktif. Kini `if weekly_drawdown_locked(conn): return True` di baris pertama.
  3. **BUG#3 (KRITIS)** — dua lubang berita sekaligus: (a) doktor menghapus `news_cache` di usia >48 jam padahal feed ForexFactory adalah kalender MINGGUAN (cache 50j masih memuat jadwal FOMC/NFP/CPI Kamis–Jumat) — kini cache DIPERTAHANKAN, cukup peringatan; (b) `news_blackout()` hanya menahan mode `"cache"` — begitu cache hilang dan mode jatuh ke `"none"`, bot trading TANPA kalender walau `BOT_NEWS_STALE_BLOCK=1` — kini mode `"none"` ikut fail-closed.
  4. **BUG#4 (KRITIS)** — timeout `_replay_signal_manual()` mengecek di bar ke-N+1 SEBELUM cek SL/TP (SL/TP di bar timeout diabaikan), exit tanpa slippage dan tanpa clamp ke SL (bisa mencatat rugi lebih dalam dari −1R), dan `run_audit` memanggil tanpa `max_hold_bars`. Kini paritas penuh dgn `monitor_open_trades`: SL/TP dicek dulu di bar ke-N, timeout di bar yang sama, exit = close ± half_sp ± slip, di-clamp ke SL.
  5. **BUG#5 (TINGGI)** — `monitor_open_trades` bisa menutup posisi berbasis SPOT memakai candle FUTURES fallback (GC=F/NQ=F, basis $10–40+/puluhan poin, tanpa kalibrasi) → SL/TP palsu. Kini monitoring DITUNDA (log jujur `[monitor-skip]`) ketika fallback jatuh ke futures padahal sumber terkunci bukan futures.
  6. **BUG#6 (TINGGI)** — `_raw_last_close` untuk kalibrasi offset bisa berasal dari bar TERTUTUP (API tak menyertakan forming bar / `_cme_ok` membuang bar jam 17/weekend). Kini hanya dipakai bila umur bar terakhir < `entry_sec`; selain itu kalibrasi DILEWATI dengan log jujur.
  7. **BUG#7 (TINGGI)** — `retry_pending_notifications()` mengirim ulang sinyal hingga usia 30 menit flat (LEBIH TUA dari umur valid SCALPING 18 menit) tanpa cek blackout. Kini batas umur per mode (`MAX_SIGNAL_AGE_MIN`), tahan saat news/rollover blackout, dan sinyal lewat umur ditandai `notified=-1` (expired).
  8. **BUG#8 (SEDANG)** — (a) histori PAXG 5.000 bar → ~3.400 setelah filter CME = hanya 2 fold; kini 8.500 → ~5.800 bar = 3 fold; (b) dead code `tp_grid` 2.2/2.0 di bawah gerbang R:R 1.35 dihapus (tak pernah teruji, nol perubahan perilaku); (c) Monte Carlo TIDAK LAGI memakai data in-sample saat OOS <5 trade — `mc_prob=0.0` jujur.
- **3 celah paritas** dari audit yang sama identik dengan antrian riset yang sudah ada → digabung ke RN-004 (R-9/R-5/R-10), tidak diduplikasi.
- **158 tes hijau + self-test PASS.**

## v4.9.3 — Audit Baris-Per-Baris Kedua: 9 Bug Nyata Diperbaiki (semua terverifikasi ke kode)

- Audit eksternal kedua (membaca bot.py baris demi baris) diverifikasi klaim-per-klaim. **9 bug terbukti & diperbaiki** (15 tes baru mengunci masing-masing):
  1. **A1** — usia cache berita di Status Sistem selalu 0.0j (epoch float dibaca `fromisoformat` → gagal diam-diam). Kini helper `news_cache_age_h()` (epoch dulu, fallback ISO, gagal = “TIDAK TERBACA” jujur).
  2. **A2** — offset `spot_calibrate` dihitung dari close bar TERTUTUP (berumur 15–59 menit) vs harga live → pergeseran pasar ikut masuk ke offset. Kini dihitung dari harga bar BERJALAN (≈ live) sebelum bar jalan dibuang.
  3. **A3** — `weekday() >= 5` salah menutup SELURUH hari Minggu (Python: Sabtu=5, Minggu=6) → pasar yang sudah buka Minggu 18:00+ NY salah dilabel “Market Tutup” dan memblokir briefing. Kini `== 5`.
  4. **A4** — fallback spread tanpa BBO (gold_api) turun palsu ke 0.05 (7× lebih murah dari nyata). Kini default per instrumen (XAU 0.35).
  5. **A5** — replay shadow memakai biaya XAUUSD untuk semua instrumen + tanpa batas hold. Kini `instrument=inst` + `max_hold_bars` (paritas backtest/monitor).
  6. **A6** — D1 briefing memakai GC=F (futures, basis $10–40+) tanpa kalibrasi vs data spot; label TF juga tidak cocok dengan data nyata. Kini offset terkalibrasi (cap 2%) + label jujur (SCALPING H1→M15, INTRADAY H4→M15, SWING D1→H1).
  7. **A7** — `latest_signals.json` tidak membawa status posisi. Kini skema `open_trades` + kolom `signal_id` (dgn migrasi) → LEFT JOIN → status CLOSED ikut terekspor; analyst tidak lagi memperingatkan double-exposure untuk sinyal yang sudah selesai.
  8. **B2** — jalur lolos `n<4` di `sparse_positive` DIHAPUS: OOS 0–3 trade SEMUA RUGI tidak bisa lagi meloloskan status PRELIMINER (wajib OOS PF≥1.10 + MC≥55%).
  9. **C2/C3** — median volume mengecualikan bar volume-0 (vol_ratio tak melonjak semu); shadow di audit tidak lagi skip diam-diam saat data preloaded <400 bar (tarik histori penuh).
- **Diakui valid tapi masuk riset (RN-003 R-9/R-10/R-11/C1)**: 5 filter live yang belum dimodelkan backtest (gerbang 5-lapis, modifikasi SL 1.30×, DXY, FRED, BTC impulse) + model lot-floor di backtest (R-5 dinaikkan prioritas) — perubahan besar, wajib lewat lantai riset penuh, bukan tambal sulam.
- **136 tes hijau + self-test PASS.**

## ra1.2.0 — Tindak Lanjut Audit Eksternal (AI Studio): Gerbang Perlindungan Analyst + Cron Bar

- Audit eksternal dari AI Studio diverifikasi klaim-per-klaim ke kode asli. Yang terbukti & langsung diperbaiki:
  1. **Hard gate perlindungan di OP Pribadi** (audit P0): OP kini DIBLOKIR (turun ke TUNGGU) saat rollover 16:55–18:05 NY, weekend gap, atau berita USD dampak tinggi — aturan dipinjam dari bot agar identik; gagal import → fail-open jujur.
  2. **Peringatan double-exposure** (audit P0): analyst membaca `latest_signals.json` (sinyal aktif bot utama) → bila ada sinyal XAUUSD <24 jam, pesan memuat peringatan eksplisit "JANGAN buka 2 posisi searah".
  3. **Peran H4 nyata** (audit P2): H4 kini konfirmasi (+5 searah) / penalti (−10 melawan bias D1) — sebelumnya data menganggur.
  4. **Drift guard** (audit P2): bila harga live sudah geser >0.35×ATR dari bar tertutup → setup dianggap basi, OP turun ke TUNGGU.
  5. **Cron analyst digeser ke menit :02/:32** (audit P2) — sebelumnya :13/:43 membuat bar H1 basi 13–43 menit saat dieksekusi.
  6. **Retry push state-data di analyst** (audit P3) — anti-race dengan pipeline bot (bot pipelines sudah punya retry 3×).
- Klaim audit yang DIBANTAH dengan bukti kode: exit-parity backtest↔manual (sudah sejak v4.8.7), max entry drift (sudah sejak v4.8.6), cross-source stitching (arsitektur sudah satu-sumber-per-array), pindah DB eksternal (ditolak pemilik — "Tetap di github"), risiko 1.25% (ditolak — melonggarkan rem).
- Item riset lanjutan dicatat di `docs/RESEARCH_NOTES.md` RN-002 (ablasi Hurst, toleransi EQH/EQL berbasis ATR, gerbang promosi n≥40, filter kalender PAXG weekend, model lot-floor di backtest, buffer spread jurnal).
- 119 tes hijau (8 tes baru).

## v4.9.2 — Saldo Riil Terverifikasi dari Screenshot MT5 + Spesifikasi Kontrak Cocok

- Pemilik mengirim screenshot MT5 Headway (XAUUSD, posisi SELL terbuka): **Saldo $1.853.10**, Equity $1.875.03, Margin $140.41, Margin Level 1335.40%. Dua fakta penting:
  1. **Kontrak broker COCOK dengan model bot**: 0.01 lot = 1 troy oz = $1 PnL per $1.00 pergerakan XAUUSD — sesuai `CONTRACT_OZ=100`. Asumsi inti lot/risk sejak awal benar; tidak perlu ubah mesin.
  2. **Saldo riil lebih besar dari angka lama** ($1.500 → $1.853.10): default `BOT_BALANCE` di `bot.py` + fallback kedua workflow diperbarui. Risiko/trade otomatis naik proporsional di run berikutnya (scalping 0.5% ≈ $9.27, swing 0.75% ≈ $13.90) — sinyal ber-SL lebar yang tadinya ditolak overshoot kini punya peluang lebih besar lolos anggaran min-lot.
- Pembaruan dilakukan lewat jalur file (pembaruan repo variable via API tidak tersedia di jalur kerja ini).
- Tes saldo lama diperbarui mengunci saldo terverifikasi 1853.10; tes matematika lot tetap mengunci saldo eksplisit (tidak peka konfigurasi).

## v4.9.1 — Rutinitas Pagi 05:05 WIB + Laporan Untung/Rugi (permintaan pemilik)

- Audit harian kini 3 slot: **05:05 WIB** (22:05 UTC — jendela permintaan pemilik
  05:00–06:00), 11:05 WIB, 23:45 WIB. Setiap audit: Dokter Internal (cek & obat
  otomatis) → **Status Sistem** (versi, saldo, skala risiko, hibernasi, jumlah
  sinyal, gap cron, usia cache berita) → **Untung/Rugi Realisasi** (bot utama:
  n OP, WR, ΣR, PnL $; OP Pribadi analyst dari `analyst_journal.jsonl`).
- Laporan dirancang KOMPLIT agar bisa di-copy dari Telegram dan langsung
  ditindaklanjuti (diagnosa/perbaikan) tanpa perlu log CI.
- `run_live` kini mencatat `last_live_run_ts` → gap cron terukur di Status Sistem.
- 111 tes hijau (5 tes baru: matematika P/L, status nol jujur, agregat jurnal
  analyst, jurnal hilang jujur, slot cron 05:05 WIB).
