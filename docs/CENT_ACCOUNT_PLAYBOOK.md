# Playbook Cent-Account XAUUSD (Headway MT5) — Solusi Lot-Floor

**Status: TERADOPSI (keputusan pemilik, RN-019 / v4.9.14). Tidak ada perubahan
logika `calc_lot` — solusi ini murni konfigurasi env + tipe akun.**

## 1. Masalah yang diselesaikan

Pada akun Standard, `XAU_PIP_VALUE=100.0` berarti 1 lot = 100 oz → 0.01 lot
(minimum) = 1 oz → setiap $1 pergerakan SL = $1 risiko. Dengan saldo
$1,853.10 dan risiko SWING 0.75% ($13.90), batas penolakan
`max_risk_overshoot=1.50` pada lot minimum adalah **$20.85**. Pada harga emas
$3,700+ dengan ATR H1 $12–20, SL = 2.0–2.6 × ATR menembus $24–52 → hampir
semua sinyal XAUUSD ditolak `calc_lot()` (`note_reject("risk")`). Ini
terkonfirmasi empiris: backtest live-sizing 2026-12-15 menghasilkan
XAUUSD SWING dengan **0 trade** (semua mati di lot-floor).

## 2. Solusi: akun MT5 Cent di Headway

Akun Cent memiliki ukuran kontrak 100× lebih kecil: **1.0 lot = 1 oz** (bukan
100 oz), saldo ditampilkan dalam USc. Nilai $ P/L per 1.0 lot per $1 gerak
emas = **1.0** (dibanding 100.0 di akun Standard).

### Konfigurasi env (varian A — USD ternormalisasi, direkomendasikan)

```
BOT_BALANCE=1853.10        # saldo dalam USD
XAU_PIP_VALUE=1.0          # $ P/L per 1.0 lot per $1 gerak emas (cent account)
```

Hasil `calc_lot` (terkunci oleh `tests/test_v4914_demote_macro_gates.py`):

| SL | raw lot | lot MT5 | risiko riil | % saldo | keputusan |
|---|---|---|---|---|---|
| $12 | 1.158 | **1.15** | $13.80 | 0.7447% | diterima |
| $20 | 0.695 | **0.69** | $13.80 | 0.7447% | diterima |
| $28 | 0.496 | **0.49** | $13.72 | 0.7404% | diterima |
| $45 | 0.309 | **0.30** | $13.50 | 0.7285% | diterima |

### Varian B — satuan native MT5 (USc)

```
BOT_BALANCE=185310         # saldo sesuai tampilan MT5 cent (USc)
XAU_PIP_VALUE=100.0        # USc P/L per 1.0 lot per $1 gerak emas
```

Hasil identik: SL $28 → lot **0.49**, risiko 1372 USc = $13.72.

## 3. Langkah verifikasi sebelum pindah dana (wajib)

1. Di MT5 Headway, klik kanan simbol XAUUSD pada akun Cent → *Specification*
   → catat **Contract Size**. Harus bernilai sedemikian rupa sehingga
   1.0 lot = 1 oz (yakni Contract Size = 1). Jika ternyata berbeda
   (mis. 100), hitung ulang: `XAU_PIP_VALUE = Contract_Size / 100` untuk
   varian A, atau biarkan 100× untuk varian B.
2. Bandingkan **spread & swap** akun Cent vs Standard pada XAUUSD. Jika
   spread Cent > 2× Standard, pertimbangkan biayanya (bot memakai
   `spread_pts` live dari Swissquote untuk kalkulasi; spread broker nyata
   muncul sebagai slippage eksekusi Anda).
3. Set env di GitHub repo variables / `.env` mesin eksekusi, lalu jalankan
   `python bot.py --mode self-test` dan satu siklus `--mode live` — cek log
   `[startup]` menampilkan saldo & jatah risiko yang benar.
4. (Opsional, disarankan) Jalankan ulang kalibrasi `BOT_CALIB_LIVE_SIZING=1
   python bot.py --mode backtest` **dari mesin owner** (TwelveData aktif →
   histori penuh) agar angka gerbang WF/MC dihitung dengan sizing Cent.

## 4. Efek pada disiplin risiko: TIDAK ADA yang dilonggarkan

- `BOT_RISK_SWING=0.75`, `BOT_RISK_SCALP=0.50`, `max_risk_overshoot=1.50`
  tetap apa adanya. Yang berubah hanyalah **presisi** ukuran posisi:
  risiko riil menyentuh 0.74–0.75% target alih-alih melompat ke 1.51%
  (atau ditolak).
- Weekly drawdown lock 3% dan hibernasi 3 SL beruntun bekerja persis sama.

## 5. Kejujuran ilmiah (RN-019)

Live-sizing backtest membuktikan floor 0.01 di akun Standard adalah
pembunuh #1 sinyal XAUUSD (0 trade OOS pada SWING). Solusi Cent membuat
setiap SL ($12–$45) tereksekusi pada risiko 0.73–0.75% — memulihkan
sampler sinyal yang diuji kalibrasi, TANPA mengubah satu baris logika
risiko. Spesifikasi kontrak riil broker harus diverifikasi di langkah 3
sebelum produksi.
