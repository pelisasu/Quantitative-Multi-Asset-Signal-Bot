"""METAAPI MONITOR — pantau akun MT5 via MetaApi cloud, STRIKTNYA BACA-SAJA (v4.9.18).

Kontrak keamanan (dijaga tes):
- HANYA permintaan GET ke api.metaapi.cloud (accounts-api list). Tidak ada
  endpoint order/eksekusi apa pun di file ini — lihat tes penjaganya.
- Tanpa METAAPI_TOKEN -> exit rapi 0 (non-fatal).
- Gagal jaringan/API -> exit rapi 0, audit tidak boleh jatuh.
- Pesan Telegram berlabel "baca-saja".
"""
import json
import logging
import os
import sys
import urllib.error
import urllib.request

BOT_NAME = "METAAPI-MONITOR"
LABEL = "🔌 METAAPI MONITOR (baca-saja)"
ACCOUNTS_URL = "https://api.metaapi.cloud/accounts-api/2.0/accounts"


def list_accounts(token: str, timeout: int = 45):
    req = urllib.request.Request(
        ACCOUNTS_URL,
        method="GET",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json",
                 "User-Agent": BOT_NAME},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.load(r)
    return data if isinstance(data, list) else []


def build_message(accounts) -> str:
    lines = [LABEL, ""]
    if not accounts:
        lines.append("Belum ada akun MT5 yang terhubung di MetaApi.")
        lines.append("Hubungkan akun di app.metaapi.cloud (pakai password INVESTOR/read-only),")
        lines.append("lalu hasilnya otomatis muncul di sini tiap audit.")
    else:
        lines.append(f"{len(accounts)} akun terhubung:")
        for a in accounts:
            lines.append(
                f"\n• {a.get('name') or '(tanpa nama)'} — login {a.get('login')} @ {a.get('server')}\n"
                f"  currency {a.get('currency')} | state {a.get('state')} | koneksi {a.get('connectionStatus')}"
            )
    lines.append("\nℹ️ Modul ini hanya MEMBACA. Tidak ada perintah trading dari sini.")
    return "\n".join(lines)


def send_telegram(text: str) -> bool:
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat = os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        logging.info("[%s] TELEGRAM_* tidak diset — mode kering (cetak saja).", BOT_NAME)
        print(text)
        return False
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    body = json.dumps({"chat_id": chat, "text": text}).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return bool(json.load(r).get("ok", False))
    except (urllib.error.URLError, OSError, ValueError) as e:
        logging.warning("[%s] kirim Telegram gagal: %s", BOT_NAME, e)
        return False


def main() -> int:
    token = os.environ.get("METAAPI_TOKEN")
    if not token:
        logging.info("[%s] METAAPI_TOKEN tidak diset — lewati (non-fatal).", BOT_NAME)
        return 0
    try:
        accounts = list_accounts(token)
    except Exception as e:  # noqa: BLE001 — non-fatal by contract
        logging.warning("[%s] panggilan MetaApi gagal (tidak fatal): %s", BOT_NAME, e)
        return 0
    logging.info("[%s] %d akun terlihat, mengirim ringkasan...", BOT_NAME, len(accounts))
    send_telegram(build_message(accounts))
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    sys.exit(main())
