# Panduan External Scheduler — workflow_dispatch (RN-024, revisi keputusan pemilik)

## Kenapa perlu?
Cron bawaan GitHub Actions (`schedule:`) **tidak dijamin tepat waktu**: saat load
tinggi run bisa tertunda 20–60 menit atau di-drop total (terbukti: 6 slot
berturut-turut bolong pada 2026-12-15). Pemicu `workflow_dispatch` yang dipanggil
penjadwal eksternal dieksekusi GitHub **dalam hitungan detik**.

Keputusan pemilik: pakai **workflow_dispatch** (bukan repository_dispatch) supaya
Fine-Grained PAT cukup dengan izin minimal **Actions: Read and write**
(tanpa `Contents: write`).

Strategi berlapis:
1. Cron GitHub 7 slot/jam (3,9,18,24,33,39,48) — cadangan pasif, tetap ada.
2. cron-job.org `*/5 * * * *` UTC (tiap 5 menit, menit :00/:05/:10/...) — lapisan
   presisi. Konfigurasi aktual produksi (terverifikasi dari 12+ run
   `workflow_dispatch` beruntun pada 2026-12-16, v4.9.20; jitter nyata 12–30 detik
   setelah menit). Rapat 5 menit menjaga sinyal SCALPING (umur maks 18 mnt) dan
   INTRADAY (45 mnt) tetap segar.
3. `workflow_run` (pasca-audit) + `push` — lapisan reaktif.

Semua masuk grup `concurrency: bot-pipeline-${{ github.ref }}` dengan
`cancel-in-progress: false` → jika dua pemicu datang bersamaan, run antrean
**tidak pernah memotong** run sebelumnya di tengah penulisan state-data/bot.db.

---

## Langkah 1 — Buat Fine-Grained PAT (sekali saja)

1. GitHub → klik avatar → **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**.
2. Isi:
   - **Token name**: `bot-live-scheduler`
   - **Expiration**: 90 hari (pasang pengingat untuk rotasi)
   - **Resource owner**: `pelisasu`
   - **Repository access**: **Only select repositories** → pilih `Quantitative-Multi-Asset-Signal-Bot`
3. Permissions → **Repository permissions** → **Actions**: **Read and write**.
   - Semua permission lain: **No access** (tidak perlu Contents/Metadata diubah —
     Metadata otomatis read-only dan memang wajib).
4. **Generate token** → salin (format `github_pat_...`). Hanya ditampilkan sekali.

## Langkah 2 — Konfigurasi cron-job.org (gratis)

1. Buka https://cron-job.org → daftar → verifikasi email.
2. **Cronjobs → Create cronjob**, isi persis:
   - **Title**: `bot-live-tick`
   - **URL** (endpoint persis repo ini):
     ```
     https://api.github.com/repos/pelisasu/Quantitative-Multi-Asset-Signal-Bot/actions/workflows/signal_bot.yml/dispatches
     ```
   - **Method**: `POST` (atau `POST/GET` dropdown → pilih POST)
   - **Schedule**: tab *Cron Expression* (atau "Advanced") → masukkan:
     ```
     */5 * * * *
     ```
     (jalur tiap 5 menit pada menit :00/:05/:10/... — konfigurasi aktual produksi
     sejak v4.9.20; timezone cron-job.org set **UTC** di pengaturan akun.)
3. **Advanced → Headers** → tambah 3 header:
   | Header | Value |
   |---|---|
   | `Authorization` | `Bearer github_pat_XXXX` (token Langkah 1) |
   | `Accept` | `application/vnd.github+json` |
   | `X-GitHub-Api-Version` | `2022-11-28` |
4. **Advanced → Request body** → aktifkan, pilih **Raw / application/json**:
   ```json
   {"ref": "main", "inputs": {"mode": "live"}}
   ```
5. **Save** → **Enable** → tekan **"Run now"** sekali untuk uji.

## Langkah 3 — Verifikasi

1. Repo → **Actions** → muncul run "Quantitative Multi-Asset Signal Bot" dengan
   pemicu **`workflow_dispatch`** pada commit terbaru (`main`).
2. Di log step *Execute bot*, baris `[run] v4.9.17-XAU-NAS mode=live ...` → rantai
   lengkap: cron-job.org → workflow_dispatch → bot live → Telegram.
3. Selanjutnya run akan muncul otomatis tiap 5 menit (`:00, :05, :10, :15, ...` UTC).

## Catatan Operasional

- **Mode**: tick eksternal selalu `mode=live`. Untuk `backtest`/`audit` tetap
  manual via Actions → Run workflow → pilih mode.
- **Token kedaluwarsa**: jika run berhenti muncul, hampir pasti PAT kedaluwarsa/
  di-revoke — buat token baru, ganti nilai header `Authorization` di cron-job.org.
- **Uji cepat dari terminal** (opsional):
  ```bash
  curl -X POST \
    -H "Authorization: Bearer github_pat_XXXX" \
    -H "Accept: application/vnd.github+json" \
    -d '{"ref":"main","inputs":{"mode":"live"}}' \
    https://api.github.com/repos/pelisasu/Quantitative-Multi-Asset-Signal-Bot/actions/workflows/signal_bot.yml/dispatches
  ```
  Respons kosong HTTP 204 = sukses.
- Bot tetap punya **dead-man's switch** di audit harian + guard stale-state, jadi
  kegagalan scheduler eksternal tidak membuat bot diam tanpa jejak.

---

## Langkah 4 — Cronjob kedua: FUND-1 Bot (sekali sehari, 07:15 UTC = 14:15 WIB)

**Kenapa perlu?** Cron `schedule:` GitHub untuk FUND-1 (1×/hari) mengalami
dropped slot yang sama dengan bot utama: slot 07:15 UTC 2026-12-16 dilewatkan
total oleh GitHub (tidak ada run sampai 08:15+). Karena FUND-1 hanya 1 slot
per hari, satu drop = satu hari kosong. Lapisan eksternal wajib.

1. cron-job.org → **Create cronjob**, isi persis:
   - **Title**: `fund1-daily`
   - **URL**:
     ```
     https://api.github.com/repos/pelisasu/Quantitative-Multi-Asset-Signal-Bot/actions/workflows/fund1_bot.yml/dispatches
     ```
   - **Method**: `POST`
   - **Schedule** (Cron Expression, timezone akun **UTC**):
     ```
     15 7 * * *
     ```
2. **Advanced → Headers** — sama persis dengan cronjob `bot-live-tick`
   (`Authorization: Bearer github_pat_XXXX` — PAT yang sama dipakai, sudah
   cukup izinnya karena hanya butuh Actions: Read and write).
3. **Advanced → Request body** (Raw / application/json):
   ```json
   {"ref": "main"}
   ```
   (workflow FUND-1 punya `workflow_dispatch` tanpa input — body cukup ref.)
4. **Save → Enable → "Run now"** sekali untuk uji; verifikasi muncul run
   "FUND-1 (Bot Rezim Fundamental — KEYLESS)" dengan pemicu
   `workflow_dispatch` di tab Actions.

> Catatan: cron FUND-1 bawaan GitHub dibiarkan tetap ada — antrean
> `concurrency: fund1-pipeline` (`cancel-in-progress: false`) memastikan dua
> pemicu yang datang hampir bersamaan tidak pernah balapan; run kedua hanya
> antre dan menulis state sama.
