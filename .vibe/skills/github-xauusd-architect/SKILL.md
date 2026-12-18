---
name: github-xauusd-architect
description: Playbook audit kuantitatif dan pemanfaatan fasilitas GitHub untuk bot trading XAUUSD berbasis bukti mesin.
---

# GitHub XAUUSD Bot Architect

- **Actions + Matrix + Cache + Artifacts:** Uji multi-TF (`5m`, `15m`, `1h`) secara paralel dengan `concurrency` agar run tidak tabrakan; simpan JSON & `proof_ledger.json`.
- **Schedule (cron) vs Eksekusi:** `cron` hanya untuk scanner/audit/alert; bukan untuk eksekusi order sensitif tick/spread/slippage.
- **Environments + Secrets + Variables:** Pisahkan `research`, `dry-run`, dan `live`; wajibkan reviewer pada `live`.
- **Governance & Supply Chain:** `CODEOWNERS`, `Dependabot`, Secret/Code Scanning, `.gitignore` kredensial, tag/release snapshot metrik.
- **Kausalitas & Biaya XAUUSD:** Hanya candle `close` final (`shift(-n)`, `bfill()`, `center=True` terlarang); pisahkan biaya entry/exit; wajib uji stress 2x, Walk-Forward, dan Monte Carlo P95.
