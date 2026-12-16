# xau-paper — Riset & Paper Trading XAUUSD 3 Gaya (Data Asli, Demo-Only)

Riset kuantitatif jujur untuk **XAUUSD** dengan 3 gaya: **SCALPING (M5)**,
**INTRADAY (M15/H1)**, **SWING (H4/D1)** — modal simulasi $1.000, risiko 1%/trade,
kill-switch MaxDD 15%. **WAJIB paper/demo** (tidak ada jalur uang asli).

<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:587090e4441e65990a3d5afb6b0f8e9e8b94af9beec36f2d5609e4aeadf712ad -->

## Hasil Riset (ANGKA NYATA — run 2026-12-14, data asli Dukascopy)

**Catatan validasi:** Hasil di bawah berasal dari versi simulator sebelum perbaikan TP, short intraday, biaya spread, dan swap. Hasil tersebut bersifat historis dan harus dihitung ulang pada data XAUUSD asli sebelum dipakai untuk menilai versi saat ini.


<!-- /coderabbit-ai-generated:v1 -->
Lengkap di `reports/AUDIT_REPORT.md` & `reports/BACKTEST_COMPARISON_3_STYLES.md`.

| Gaya | OOS Buta | Vonis |
|---|---|---|
| SCALPING M5 | n=75, Net **−13,40%**, PF 0,56, kill MAX_DD | **GAGAL** (biaya membunuh edge; plateau 0/9) |
| INTRADAY M15 | n=0 (99 sinyal ditolak min-lot); IS PF=0,99 | **GAGAL pada modal $1.000** |
| SWING H4 | n=0 (ditolak min-lot); Modal Minimum P95 **$10.583** | **Tidak bisa dieksekusi pada $1.000** |

**Kesimpulan jujur:** dengan modal $1.000–1.500 + broker min-lot 0.01, ketiga gaya
TIDAK LAYAK dalam bentuk yang diuji. Dinyatakan GAGAL tanpa polesan (aturan AGENTS.md).

## Sumber Data (asli, keyless)
**Dukascopy public datafeed** — candle BID XAUUSD spot OTC:
- `H1` per-bulan (5 tahun) → H4 & D1
- `M1` per-hari (2 tahun) → M5 & M15
Bukan data dummy. Bukan COMEX proxy. Format `.bi5` diverifikasi empiris.

## Peta Folder
```
xau-paper/
├── AGENTS.md                     # aturan mutlak kejujuran
├── .env.example                  # template kosong (tanpa kredensial)
├── .agents/skills/quant-xauusd-engineering/SKILL.md
├── data/                         # parquet hasil fetch (di-gitignore)
├── docs/KNOWLEDGE_SOURCES.md     # sumber ilmu & penerapannya
├── research/
│   ├── fetch_data.py             # unduh + resample (label left, closed left)
│   ├── fetch_m1_only.py          # resume M1 per hari (tahan throttle)
│   ├── audit_data.py             # → reports/DATA_AUDIT.md
│   ├── backtest_engine.py        # simulator event-driven + metrik + MC
│   └── run_backtest_3styles.py   # → reports/BACKTEST_COMPARISON_3_STYLES.md
├── strategy/
│   ├── common.py                 # indikator kausal + konstanta biaya XAUUSD
│   ├── scalping_m5.py            # kompresi → micro-breakout (sesi likuid)
│   ├── intraday_h1.py            # session breakout + EMA200, flat 21:30 UTC
│   └── swing_h4.py               # dual-EMA trend + chandelier ATR
├── execution/
│   ├── risk_guard.py             # sizing lot FLOOR, sesi, rollover, kill-switch
│   ├── broker_adapter.py         # DryRun (default) / MT5Demo / OANDA Practice
│   └── bot_runner.py             # paper runner --style, candle closed, idempoten
├── tests/
│   ├── test_xauusd_3styles.py    # anti-look-ahead, lot, sesi, intrabar konservatif
│   └── test_execution_safety.py  # sizing, kill-switch, adapter demo-only
└── reports/
    ├── DATA_AUDIT.md
    ├── BACKTEST_COMPARISON_3_STYLES.md
    ├── AUDIT_REPORT.md           # vonis akhir per gaya
    └── bot_runtime.log           # (di-gitignore)
```

## Cara Menjalankan
```bash
# 1. Data
python research/fetch_data.py        # (jika ter-throttle, jalankan ulang — resume otomatis)
python research/audit_data.py

# 2. Tes (wajib lulus semua sebelum backtest)
python -m pytest tests/ -q

# 3. Backtest head-to-head 3 gaya
python research/run_backtest_3styles.py

# 4. Paper run (dry-run default, demo-only)
python execution/bot_runner.py --style intraday
```

## Aturan Emas
Lihat `AGENTS.md`: NO LOG NO CLAIM · NO SILENT ERRORS · NO LOOK-AHEAD ·
CONSERVATIVE INTRABAR (SL menang) · BIAYA NYATA per gaya · GAGAL = DINYATAKAN GAGAL.
