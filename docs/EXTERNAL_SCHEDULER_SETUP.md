# Panduan External Scheduler — repository_dispatch (RN-024)

## Kenapa perlu?
Cron bawaan GitHub Actions (`schedule:`) **tidak dijamin tepat waktu**: saat load
tinggi run bisa tertunda 20–60 menit atau di-drop total (terbukti: 6 slot
berturut-turut bolong pada 2026-12-15). Penjadwal eksternal memicu
`repository_dispatch` yang dieksekusi GitHub **dalam hitungan detik**.

Strategi berlapis (opsi 3):
1. Cron GitHub (5 slot + 2 slot cadangan :09/:39) — tetap jalan sebagai lapisan dasar.
2. External scheduler tiap 15 menit — lapisan presisi.
3. `workflow_run` (pasca-audit) + `push` — lapisan reaktif.

Semua masuk grup concurrency `bot-pipeline-main` → tidak pernah balapan.

---

## Langkah 1 — Buat Fine-Grained PAT (sekali saja)

1. GitHub → klik avatar → **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**.
2. Isi:
   - **Token name**: `bot-tick-scheduler`
   - **Expiration**: 90 hari (ingat untuk diperbarui; taruh pengingat)
   - **Resource owner**: `pelisasu`
   - **Repository access**: **Only select repositories** → pilih `Quantitative-Multi-Asset-Signal-Bot`
3. Permissions:
   - **Contents**: Read and write *(syarat wajib untuk endpoint `/dispatches`)*
   - Permissions lain: tidak perlu — jangan beri lebih.
4. Generate → **salin token** (format `github_pat_...`). Token hanya ditampilkan sekali.

> Keamanan: token ini hanya berlaku untuk 1 repo ini, dengan izin minimal.
> Simpan HANYA di penjadwal eksternal — jangan pernah commit ke repo.

## Langkah 2 — Daftar cron-job.org (gratis)

1. Buka https://cron-job.org → daftar → verifikasi email.
2. **Cronjobs → Create cronjob**:
   - **Title**: `bot-tick`
   - **URL**: `https://api.github.com/repos/pelisasu/Quantitative-Multi-Asset-Signal-Bot/dispatches`
   - **Method/schedule**: Every 15 minutes
   - **Advanced → Headers** → tambah 2 header:
     | Header | Value |
     |---|---|
     | `Authorization` | `Bearer github_pat_XXXX` (token dari Langkah 1) |
     | `Accept` | `application/vnd.github+json` |
   - **Advanced → Request body** → aktifkan, pilih Raw:
     ```json
     {"event_type": "bot-tick"}
     ```
3. **Save** → tombol **Enable** → uji dengan **"Run now"** sekali.

Alternatif: UptimeRobot/Actionflow — syaratnya sama: POST JSON dengan 2 header itu.

## Langkah 3 — Verifikasi

1. Setelah "Run now", buka repo → **Actions** → muncul run
   "Quantitative Multi-Asset Signal Bot" dengan event **`repository_dispatch`**.
2. Log baris `[run] v4.9.17-XAU-NAS mode=live ...` → berarti rantai lengkap:
   external scheduler → repository_dispatch → bot live → Telegram.
3. Telegram Bapak akan menerima pesan siklus (audit ringkas/sinyal bila ada).

## Catatan Operasional

- **Mode**: pemicu eksternal selalu `mode=live` (default). Untuk backtest/audit
  tetap manual via Actions → Run workflow.
- **Rotasi token**: PAT fine-grained maksimal 1 tahun; saat mendekati kedaluwarsa,
  buat token baru, ganti di cron-job.org, lalu cabut yang lama.
- **Rate limit**: endpoint `/dispatches` cukup longgar untuk 4 request/jam dari
  satu penjadwal.
- **Jika Telegram tidak menerima apa pun >1 jam**: cek Actions (apakah ada run
  repository_dispatch). Tidak ada → token kedaluwarsa/di-revoke. Ada tapi gagal →
  baca log `Execute bot` dan jalankan `--mode doctor`.
- Bot tetap punya **dead-man's switch** di audit harian + guard stale-state, jadi
  kegagalan scheduler eksternal tidak membuat bot diam tanpa jejak.
