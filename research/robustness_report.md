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
