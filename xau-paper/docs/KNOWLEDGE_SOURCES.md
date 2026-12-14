# KNOWLEDGE_SOURCES.md — Sumber Ilmu Resmi (diverifikasi sebelum coding)

## Dokumentasi API (verifikasi Fase 2)
- **MetaTrader5 Python** — https://www.mql5.com/en/docs/python_metatrader5
  (Windows-only; waktu UTC; TIDAK tersedia di sandbox Linux — dicatat jujur di DATA_AUDIT.md)
- **OANDA v20 REST** — https://developer.oanda.com/rest-live-v20/introduction/
  Practice host: `https://api-fxpractice.oanda.com` (butuh token pengguna; tidak keyless)
- **Dukascopy historical datafeed** — https://www.dukascopy.com/swiss/english/marketwatch/historical/
  Implementasi langsung format publik `.bi5` (LZMA, record 24-byte BE:
  offset-detik, O, C, L, H skala 1/1000, volume) — **terverifikasi empiris**
  terhadap harga XAUUSD Mei 2024 (O≈2355.70 ✓) SEBELUM dipakai.

## Engine rujukan desain (tidak di-fork)
- VectorBT — https://vectorbt.dev · NautilusTrader — https://nautilustrader.io
  (keputusan jujur: simulator vectorized/event-driven sendiri berbasis numpy/pandas
  agar aturan intrabar konservatif & biaya per-gaya bisa ditegakkan 100%)

## Literatur kuantitatif (konsep diterapkan)
- **López de Prado** — *Advances in Financial ML*: bahaya backtest overfitting;
  purged validation → OOS buta 1×; struktur label berbasis barrier (SL/TP).
- **Ernest Chan** — *Quantitative/Algorithmic Trading*: mean reversion vs
  momentum; data-snooping bias → ≤4 parameter + sensitivity plateau.
- **Robert Carver** — *Systematic Trading*: volatility targeting
  (sizing ATR), kendali turnover/biaya, swap sebagai biaya nyata.
- **David Aronson** — *Evidence-Based Technical Analysis*: signifikansi
  statistik; sinyal kebetulan ditolak (vonis dari OOS, bukan IS).

| Konsep | Implementasi |
|---|---|
| No look-ahead | sinyal t pakai data ≤ t; eksekusi open t+1; tes truncation 3 strategi |
| Intrabar konservatif | SL menang atas TP di candle sama (tes eksplisit) |
| Biaya nyata | spread+rollover spike, komisi ECN, slippage, swap (triple Rabu) |
| Overfitting guard | IS 60/WF 20/OOS 20 buta; grid plateau; MC 1.000 iterasi |
| Sizing | lot FLOOR 0.01; risiko 1%; tolak bila min-lot > anggaran (+modal minimum) |
