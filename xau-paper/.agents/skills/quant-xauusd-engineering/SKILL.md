---
name: quant-xauusd-engineering
description: SOP riset & backtesting XAUUSD 3 gaya (Scalping M5, Intraday M15/H1, Swing H4/D1) anti-bias dengan biaya nyata dan eksekusi demo-saja.
user-invocable: true
---

# Skill: quant-xauusd-engineering

## 1. Kalkulasi Lot & Uji Kelayakan Modal
- 1 lot = 100 oz; langkah minimum 0.01 lot; **floor** ke bawah, JANGAN dibulatkan ke atas.
- PnL per 0.01 lot = $1 per $1 pergerakan XAUUSD.
- Jika pada 0.01 lot jarak SL menghasilkan risiko > 1% ekuitas ($10 pada modal $1.000)
  → trade DITOLAK. Hitung eksplisit **Modal Minimum Rekomendasi** per gaya:
  modal_min = SL_oz_persentil-95 × 100 × 1% ... dihitung dari distribusi SL sinyal:
  `min_capital = ceil( P95(SL_$ per 0.01 lot) / 0.01 )` (dibulatkan ke atas ke $100 terdekat).

## 2. Aturan Khusus SCALPING (M5)
- Entry HANYA saat likuiditas puncak: London Open 07:00–10:30 UTC &
  NY Open/Overlap 12:30–16:30 UTC.
- SL & TP realistis: jarak > 4× spread normal ($0.25–0.35/oz).
- WAJIB lolos Cost Stress Test: uji ulang dgn spread+slippage 1.5× dan 2.0×.

## 3. Aturan Khusus INTRADAY (M15/H1)
- Fokus ekspansi sesi London/NY (07:00–19:00 UTC).
- WAJIB force-close seluruh posisi sebelum 21:30 UTC (bebas overnight swap & weekend gap).
- Dilarang entry pada jendela rollover 21:55–23:05 UTC (spread spike $1.50/oz).

## 4. Aturan Khusus SWING (H4/D1)
- Tren struktural multi-hari; ATR trailing/stop; filter volatilitas.
- Wajib memperhitungkan overnight swap + triple swap Rabu + weekend gap.

## 5. Validasi Anti-Overfitting
- Split: In-Sample 60% → Walk-Forward 20% → **OOS Buta 20% terakhir, 1× saja**.
- ≤4 parameter bebas per strategi; sensitivity/plateau check.
- Monte Carlo 1.000 iterasi urutan trade → MaxDD p95 & p99.
- Intrabar konservatif: SL & TP di candle sama → SL yang kena dulu.
- Entry selalu open candle t+1 setelah sinyal close t (tanpa look-ahead).

## 6. Kejujuran
- Semua angka dari output eksekusi nyata (NO LOG NO CLAIM).
- Error asli dilaporkan (NO SILENT ERRORS).
- Gagal → nyatakan GAGAL/TIDAK LAYAK untuk gaya tersebut.
