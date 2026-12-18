---
name: github-xauusd-architect
description: Orkestrasi penuh fasilitas GitHub untuk merancang, merakit, mengaudit, dan merilis bot trading XAUUSD dengan bukti anti-halusinasi.
---

# GitHub XAUUSD Bot Architect (Full-Facility Playbook)

## Matriks Fasilitator GitHub -> Peran XAUUSD
- **Actions + Matrix + Artifacts + Cache:** Uji multi-timeframe (`5m`, `15m`, `1h`) secara paralel; simpan JSON/CSV metrik sebagai artifact ber-retention.
- **Actions `workflow_dispatch` + `concurrency`:** Cegah race condition antar run paralel; izinkan override `symbol`, `spread`, `slippage`, dan ambang gate.
- **Actions `schedule` (cron):** Hanya untuk scanner, audit berkala, dan alert non-latency-critical; **bukan** eksekutor order sensitif tick/slippage.
- **Environments + Required Reviewers + Secrets/Variables:** Pisahkan `research`, `dry-run`, dan `live`; simpan kredensial di Secrets dan parameter non-rahasia di Variables.
- **Releases, Tags & GHCR:** Kunci versi engine/parameter (`vX.Y.Z`) beserta snapshot metrik OOS/WF/MC.
- **Branch Protection, PRs & CODEOWNERS:** Wajibkan review sebelum mengubah logika sinyal, risk sizing, atau gate.
- **Dependabot, Secret Scanning & Code Scanning:** Cegah kebocoran key, drift dependensi, dan pola kode berbahaya.
- **Issues & Discussions:** Catat hipotesis, anomali data feed, dan post-mortem loss > 1R.

## Kontrak Anti-Halusinasi & Akurasi XAUUSD
- **Bukti wajib:** Setiap klaim file, baris, metrik, atau status gate harus merujuk ke artifact & `exit_code` nyata.
- **Kausalitas ketat:** Hanya candle `close` final. Dilarang `shift(-n)`, `bfill()`, `center=True`, atau membaca bar aktif.
- **Biaya realistis:** Sertakan spread, slippage, komisi, dan aturan exit yang konsisten.
- **Validasi berlapis:** Static & runtime causality check, IS/OOS split kronologis, Walk-Forward, dan Monte Carlo P95 drawdown.
