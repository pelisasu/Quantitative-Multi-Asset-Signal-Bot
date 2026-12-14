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
