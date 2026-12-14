# AUDIT REPORT — XAUUSD 3 GAYA (Audit Independen Skeptis, FASE 6)

_Dibuat: 2026-12-14 UTC_ · Auditor: proses audit internal (skeptis, independen dari penulis strategi)
_Data: Dukascopy BID spot OTC asli (keyless) — 0 duplikat, 0 NaN, 0 OHLC invalid, 0 bar hilang (lihat `DATA_AUDIT.md`)_
_Tes: `pytest` 27/27 LULUS (anti-look-ahead, konservatif intrabar, lot/sesi, biaya, kill-switch, demo-only)_

---

## Vonis Akhir Per Gaya (Out-of-Sample Buta, modal $1.000, risiko 1%)

| Gaya | Net% | MaxDD% | PF | WR% | n OOS | MC p95 DD% | Vonis |
|---|---|---|---|---|---|---|---|
| SCALPING M5 | **−13,40** | 15,07 (kill MAX_DD) | 0,56 | 38,7 | 75 | 16,89 | **GAGAL / DITOLAK** |
| INTRADAY M15 | 0,00 (0 trade) | — | — | — | 0 | — | **GAGAL pada modal $1.000** (semua sinyal ditolak min-lot; IS sendiri PF=0,99 = tanpa edge) |
| SWING H4 | 0,00 (0 trade) | — | — | — | 0 | — | **TIDAK BISA DIEKSEKUSI pada $1.000** — Modal Minimum (P95 SL) **$10.583** (IS+WF: $5.968) |

**Kesimpulan utuh:** dengan modal $1.000 (dan juga saldo riil $1.500) serta broker min-lot 0.01, **ketiga gaya TIDAK LAYAK** dalam bentuk yang diuji ini. Scalping hancur oleh biaya; Intraday & Swing tidak bisa memenuhi batas risiko 1% karena SL ATR lebih lebar dari $10–15/oz pada 0.01 lot. Ini DILAPORKAN TERANG-TERANGAN sesuai AGENTS.md (KEJUJURAN MUTLAK).

---

## Temuan Audit

### [KRITIS]
- **K-1 · SCALPING tanpa edge setelah biaya.** OOS n=75: PF=0,56, Net −13,40%, kill-switch MAX_DD (15%) terpicu di dalam periode OOS. Plateau sensitivitas **0/9** kombinasi parameter PF>1 → bukan masalah pemilihan parameter; strukturnya yang kalah oleh spread+slippage+komisi (biaya OOS $42,32 ≈ 4,2% modal; IS $54,28). Cost stress 1,5x/2,0x makin buruk. **Ditolak untuk demo maupun live.**
- **K-2 · INTRADAY & SWING mustahil pada modal kecil.** 99 dari 99 sinyal OOS Intraday ditolak min-lot (risiko SL > $10 pada 0.01 lot); Swing Modal Minimum P95 = **$10.583**. Dengan modal $1.500 sekalipun, sebagian besar sinyal tetap ditolak (guard bekerja = proteksi akun, bukan bug).

### [TINGGI]
- **T-1 · INTRADAY tanpa edge bahkan dengan modal penuh.** IS n=104: PF=0,99 (Net −0,60%). Break-even minus. Plateau 44% tidak menolong — kandidat tidak layak dilanjutkan tanpa hipotesis baru.
- **T-2 · SWING sampel terlalu kecil untuk klaim apa pun.** Hanya 4 trade di IS (n<40 = PRELIMINER); WF & OOS 0 trade. Tidak ada klaim kelayakan yang boleh dibuat, meski angka IS tampak bagus (PF 2,53 pada n=4 = makna statistik nol).
- **T-3 · Rezim OOS bear-dominan utk scalping** (Bear n=44, sum −$81) — namun Bull/Sideways juga rugi → kegagalan bukan sekadar efek rezim.

### [SEDANG]
- **S-1 · Cakupan H1 berakhir 2026-11-30 23:00** (Desember 2026 belum lengkap saat fetch), sedangkan M1 berakhir 2026-12-11 (12–13 Des = akhir pekan; 14 Des berjalan). D1/H4 mengikuti H1. Diakui jujur; tidak memengaruhi arah vonis.
- **S-2 · Swap dimodelkan broker-typical** (long −$13/short +$1 per lot/malam, Rabu ×3), bukan dari rate Headway riil. Stress 2x swap sudah diuji (tidak mengubah vonis).
- **S-3 · 1 wick ekstrem M15 (5,53%) & 9 bar H4 / 18 bar D1** — proporsi kecil, konsisten dgn peristiwa pasar riil; tidak ada indikasi error feed (0 bar hilang, 0 duplikat).

### [RENDAH]
- **R-1 · Bug ditemukan eksekusi nyata & SUDAH DIPERBAIKI** (bukti NO SILENT ERRORS):
  1. `classify_regime`: index RangeIndex vs DatetimeIndex → `Unalignable boolean Series` (crash) — diperbaiki, diberi komentar audit.
  2. Pemetaan rezim per-trade via `reindex.union` menghasilkan index duplikat → `unhashable Series` — diganti dict-map.
  3. `DatetimeIndex.weekday` deprecated → `day_of_week`.
  4. **Komisi dobel**: potongan komisi entry di equity live + komisi round-turn di exit → dibuat konsisten (RT penuh di exit saja).
  5. Metrik belum melaporkan biaya: ditambah `cost_usd` per trade + `total_cost_usd` + label kejujuran sampel (`PRELIMINER n<40` / `CUKUP` / `TERVERIFIKASI n≥100`) — mandate anti-klaim berlebih.
- **R-2 · Fetch M1 paralel 4 worker** menyebabkan 4 hari gagal (503/reset); di-retry dan **semua lengkap** (520 hari × 1.440 mnt = 748.800 bar, nol gap).

### Yang TIDAK ditemukan (diverifikasi)
- Tidak ada look-ahead: sinyal bar t hanya dari data ≤ t−1; resample `label='left', closed='left'`; trailing pakai ATR bar i−1; tes identitas potongan-vs-penuh lulus.
- Tidak ada silent error: semua kegagalan fetch dicetak; tidak ada `except: pass` di jalur data.
- Intrabar konservatif terverifikasi tes (SL menang saat SL & TP tersentuh di candle yang sama).
- Kill-switch (daily −3% / total −15%) aktif terbukti dalam eksekusi nyata (scalping OOS ter-kill).

---

## Rekomendasi (tanpa melonggarkan disiplin)
1. **Jangan demo-kan strategi ini apa adanya.** Scalping ditolak; Intraday/Swing butuh modal ≥ ~$6.000–10.600 ATAU strategi dengan SL jauh lebih ketat (hipotesis baru, bukan optimasi ulang).
2. Jalur paling jujur ke depan: kembalikan fokus pada **mesin sinyal utama repo (v4.9.x)** yang sudah jalan produksi, pakai proyek ini sebagai pembanding ilmiah — biaya riil terbukti memakan ±4% modal/tahun pada gaya M5.
3. Jika ingin lanjut riset modal kecil: hipotesis harus menargetkan SL < $8–10/oz (≈ <1,3× ATR M15) DAN PF OOS > 1 dengan n ≥ 40 sebelum status apa pun dinaikkan.

_Vonis keseluruhan proyek: GAGAL / BUTUH RISET ULANG untuk modal $1.000–1.500 (jujur, tanpa polesan). Kerangka pengujian, data, dan disiplin audit LAYAK dan dipertahankan._
