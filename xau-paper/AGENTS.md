# AGENTS.md — Aturan Mutlak Proyek `xau-paper` (XAUUSD 3 Gaya)

Berlaku untuk SEMUA agent (manusia/AI). Pelanggaran = hasil kerja DITOLAK.

## 1. NO LOG, NO CLAIM
Dilarang keras memakai data harga dummy/random/sintetis atau mengklaim metrik
(Win Rate, Return, Sharpe, Max DD, PF, dll.) yang bukan berasal langsung dari
output eksekusi terminal pada data historis ASLI. Semua angka harus reproducible.

## 2. NO SILENT ERRORS
Data gagal ditarik / library error / koneksi putus → HENTIKAN dan laporkan
traceback aslinya. Dilarang `try-except: pass` atau fallback palsu.

## 3. NO LOOK-AHEAD BIAS
Keputusan sinyal candle t HANYA memakai data sampai close candle t-1
(eksekusi di open candle t+1). Dilarang `shift(-n)`, data masa depan, atau
normalisasi/fit global sebelum split data.

## 4. CONSERVATIVE INTRABAR FILL
Jika dalam 1 candle harga menyentuh SL **dan** TP bersamaan → simulator WAJIB
menganggap **STOP-LOSS kena lebih dulu** (skenario terburuk).

## 5. REAL XAUUSD COSTS PER STYLE
- Spread normal $0.25–$0.35/oz; rollover spread spike $1.50/oz pada 21:55–23:05 UTC.
- Komisi ECN $7/lot round-turn = $0.07 per 0.01 lot.
- Slippage $0.10–$0.15/oz per sisi.
- Swing wajib memperhitungkan overnight swap (termasuk **triple swap Rabu**).

## 6. KEJUJURAN MUTLAK
Jika salah satu/semua gaya hancur oleh spread, terlalu sedikit sampel, gagal
OOS, atau tidak layak untuk modal $1.000 karena lot minimum 0.01 → laporkan
kegagalannya terang-terangan. Gagal = GAGAL, tanpa polesan.

## 7. KEAMANAN EKSEKUSI
WAJIB paper/dry-run/demo (MT5 Demo / OANDA fxTrade Practice / DryRunSimulator).
`USE_DEMO_ONLY=true` wajib; adapter uang asli DILARANG dan ditolak keras.

## 8. KONFIGURASI
- Instrumen: XAUUSD (1.00 lot = 100 oz; min 0.01 lot; $1 gerak = $1 PnL di 0.01 lot)
- 3 gaya: SCALPING (M5) | INTRADAY (M15/H1, flat sebelum rollover) | SWING (H4/D1)
- Modal simulasi: $1.000 | Risiko maks 1% ekuitas/trade ($10) | Kill-switch MaxDD 15%
- DILARANG Martingale / Averaging-Down / Grid tanpa SL. Lot dibulatkan FLOOR ke 0.01;
  bila 0.01 lot menghasilkan risiko > $10 → trade DITOLAK (catat modal minimum yang dibutuhkan).
