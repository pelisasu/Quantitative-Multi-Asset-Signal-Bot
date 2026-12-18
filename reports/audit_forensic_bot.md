# Audit Forensik bot.py — RN-051 (github-xauusd-architect)

Metode: grep/sed pada file aktual + eksekusi gate smoke. Semua baris merujuk
`main` per 2026-12-18. Kaidah: Zero-Claim (tanpa sitasi = UNVERIFIED).

## (a) Lookahead bias — TIDAK DITEMUKAN
| Bukti | Sitasi |
|---|---|
| Nol pola terlarang (`shift(-`, `bfill(`, `center=True`) | grep bot.py compare_bot.py → 0 match (run ini) |
| Larangan dikunci test otomatis | tests/test_v4927_anti_lookahead.py:17-22 (`FORBIDDEN = [r"\.shift\(-", ...]`) |
| Replay hanya mengevaluasi bar SETELAH bar sinyal | bot.py:4556-4557 (`start = _parse_ts(bar_ts)... + 1.0`; `if sec[i] <= start: continue`) |

## (b) Risk management / loss > 1R — 1 temuan SEDANG (jujur: gap risk)
| # | Temuan | Sitasi | Dampak |
|---|---|---|---|
| S1 | **Gap open melewati SL → loss bisa < −1R**, dimodelkan konsisten di replay (`ex = ao + slip` tanpa clamp ke SL pada exit SL-bar) | bot.py:4601 (SELL), bot.py:4588 (BUY) | Realistis (paritas dengan live); risiko inherent pasar, terutama weekend/news |
| M1 | Mitigasi berlapis ada: weekly drawdown lock 3% | bot.py:140, 2352-2354 | Lock sinyal s/d Senin bila PnL mingguan ≤ −3% |
| M2 | Hibernasi setelah streak SL | bot.py:141 (`HIBERNATE_SL_STREAK=3`) | Henti sementara setelah 3 SL beruntun |
| M3 | Heat cap portofolio + correlation cap + 1 posisi/(inst,mode) | bot.py:4328, 4342-4346, 4360-4363 | `total_open + new ≤ bal × max_total_heat_pct` |
| M4 | Lot di-cap | bot.py:221 (`min_lot 0.01, max_lot 5.0, step 0.01`) | Sizing tak lepas kendali |

## (c) Paritas live vs backtest — OK
| Bukti | Sitasi |
|---|---|
| Replay menyatakan paritas penuh dgn monitor (spread/2+slippage+gap+fee) | bot.py:4559 |
| Timeout paritas monitor (cek SL/TP dulu, clamp ke SL) | bot.py:4580-4588 |
| Biaya per instrumen terpusat | bot.py:194-196 (spread 0.35 / slip 0.15 XAU) |
| Catatan jujur: `taker_fee_bps XAUUSD = 0.0` — asumsi komisi nol; broker dg komisi → PF riil sedikit lebih rendah | bot.py:196 |

## (d) SQLite & loop edge case — 2 temuan MINOR
| # | Temuan | Sitasi | Dampak |
|---|---|---|---|
| m1 | WAL + busy_timeout 5000 aktif | bot.py:3729-3730 | Antrean write antar-step dalam 1 job aman |
| m2 | Multi-writer lintas workflow (live/audit/side) dimitigasi concurrency group + fix RN-047 (state-data selalu menang) | signal_bot.yml:51-53; PR #27 | Residual risk rendah: race cache→push masih mungkin di jeda sangat sempit; pantau `last_audit_ts` di digest mingguan |

## (e) Overfitting — gate berlapis aktif
| Bukti | Sitasi |
|---|---|
| Enabled hanya bila: fold WF lulus, OOS PF ≥ 1.02, MC prob ≥ ambang, stress2x PF ≥ 1.0 | bot.py:3371-3377 |
| Label jujur PRELIMINER vs TERKONFIRMASI(n≥40) | bot.py:3379 |
| Varian baru diuji forward-murni di shadow, adopsi bila PF ≥ baseline n≥20 | bot.py SHADOW_CANDIDATES (slstr/extg, RN-048) |

## Kesimpulan
- KRITIS: **0**. SEDANG: 1 (gap risk > 1R — inherent, sudah dimodelkan & termitigasi berlapis). MINOR: 2.
- Tidak ada perubahan parameter historis pada PR ini (anti-drift kontrak dipatuhi).
- Klaim live-ready: **DILARANG** dari gate smoke SYNTHETIC — validasi penuh butuh data asli + IS/OOS + WF + MC.
