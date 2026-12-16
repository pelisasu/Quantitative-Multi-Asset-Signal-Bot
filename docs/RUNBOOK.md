# RUNBOOK Operasional — Signal Bot (v4.9.20+)

Panduan pemilik saat bot **sudah jalan**. Bot memutuskan *kapan* sinyal; runbook ini
untuk *Anda* — apa yang dilakukan saat Telegram berbunyi.

---

## 1. Peta sistem (siapa jalan kapan)

| Komponen | Jadwal | Status |
|---|---|---|
| `signal_bot` (live) | tiap ±5 menit, 24 jam | INTRADAY + SCALPING enabled |
| SCALPING (15m) | sesi London–NY: 08:00 UTC–14:00 NY (±15:00–21:00 WIB) | aktif |
| INTRADAY (30m) | 24 jam | aktif (fix RN-038) |
| SWING | — | ⏸ disabled oleh kalibrasi (gagal WF) |
| NAS100 / BTC / ETH | — | ⏸ disabled oleh kalibrasi |
| FUND-1 (makro) | 07:15 UTC = 14:15 WIB harian | aktif (v1.1 + modifier VIX) |
| Alarm data (RN-039) | otomatis saat gerbang data macet ≥12 eval (±1 jam) | aktif |

Sumber sinyal **hanya Telegram** (dan DB `signals` di branch `state-data`).

## 2. Saat sinyal terbit di Telegram

Format (EXIT_STYLE=manual):

```
🟢/🔴 XAUUSD INTRADAY | BUY/SELL | TIER A/A+
• Entry / SL / 🎯 TP2 (target utama, ref TP1/TP3)
• Lot + risk_usd (sudah dihitung dari saldo)
• Skor, regime, setup, sumber data
⏳ Berlaku s/d: <UTC> (= <WIB>) | batas keras 18/45 mnt
```

**Langkah eksekusi (MT5, manual):**
1. Cek **⏳ Berlaku s/d** — jika sudah lewat saat Anda membaca, **JANGAN entry**
   (bot menolak sinyal basi dengan alasan yang sama; SCALPING 18 mnt, INTRADAY 45 mnt).
2. Entry 1 posisi penuh dengan **lot dari pesan** (sudah termasuk sizing kalibrasi
   0,5% scalp / 0,75% intraday dari saldo).
3. Pasang **SL dan TP2 persis seperti pesan** — mode manual = 1 SL + 1 TP2,
   tanpa partial/trail. Ledger bot menghitung dengan asumsi itu.
4. Catatan di pesan soal geser SL ke BE+ setelah TP1: itu **opsi Anda** dan TIDAK
   tercermin di statistik bot — konsisten = statistik bisa dipercaya.
5. Satu bar/mode/instrumen tidak berulang (cooldown + dedup otomatis).

## 3. Alarm & notifikasi — arti dan aksi

| Pesan | Arti | Aksi |
|---|---|---|
| 🚨 **GERBANG DATA MACET** | ≥12 eval beruntun gagal ambil data (±1 jam) | Cek tab Actions → log `[eval] ... no fresh/sufficient data`; umumnya pulih sendiri; jika >8 jam, laporkan |
| ⚠️ **Bot Error** | exception fatal | Baca 3 baris pertama error di log Actions |
| 🛑 **SAFE MODE** | SL beruntun terdeteksi | Bot menahan sinyal baru — JANGAN dipaksa; tunggu pulih otomatis |
| 🔒 **Weekly Drawdown Lock** | rugi mingguan melewati batas | Stop trading manual; review pekanan |
| ⚠️ **WASPADA / ✅ PULIH** | performa 10 sinyal terakhir melemah/membaik | Informasi; kalibrasi yang memutuskan |

## 4. FUND-1 (14:15 WIB harian) — pesan makro

Isi: rezim makro aktif (DXY impuls + rasio Au/Ag, skor komposit −1..+1), kadang
🔄 FLIP REZIM (terkonfirmasi multi-hari), kadang ⚡ konteks fear-spike VIX.

**PENTING**: FUND-1 adalah **latar angin, bukan pemicu entry**. Tidak ada aksi
trading dari pesan ini. Sinyal tetap hanya dari `signal_bot`.

## 5. Prinsip yang JANGAN dilanggar

1. **Jangan edit `calibrated_params_v4_2.json` manual** — enabled/disabled ditentukan
   gerbang riset (WF/OOS/MC), bukan selera.
2. **Sinyal jarang itu benar.** ±1–3 sinyal/minggu per mode. 3 hari tanpa sinyal =
   normal; 272 kegagalan data = tidak normal (kini beralarm).
3. **Jangan naikkan frekuensi** dengan menurunkan threshold manual — itu cara
   menghapus edge yang sudah dibayar mahal dengan riset.
4. Semua keputusan reject tercatat di `reject_counts_detail` (branch `state-data`) —
   minta breakdown sebelum menyimpulkan "bot mati".

## 6. Troubleshooting cepat

| Gejala | Cek pertama |
|---|---|
| Tidak ada sinyal berhari-hari | Normal bila `< 1 minggu`; cek run terakhir di Actions apakah `[eval]` muncul tiap run |
| Run gagal (merah) | Log step "Execute bot" — error terakhir + `[fatal]` |
| Telegram sunyi tapi run hijau | Mungkin memang tanpa sinyal; bandingkan `reject_counts_detail` |
| Pesan 🚨 muncul berulang | Streak tak kunjung reset → sumber data utama down; tunggu pengingat 8 jam, cek log |
| Ingin status cepat | Minta breakdown 24–48 jam dari log Actions (pola laporan RN-039) |

## 7. Rujukan

- Riwayat riset & keputusan gerbang: `docs/RESEARCH_NOTES.md` (RN-001…RN-039)
- Playbook akun cent: `docs/CENT_ACCOUNT_PLAYBOOK.md`
- Scheduler eksternal: `docs/EXTERNAL_SCHEDULER_SETUP.md`
- Metodologi bot vs analyst: `docs/BOT_VS_ANALYST_METHODOLOGY.md`
