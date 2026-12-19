"""RN-074 — Modul notifikasi bersama (dedup 7 salinan send_telegram).

Satu implementasi untuk semua bot kecil: key dari environment (tidak pernah
hardcode), parse_mode HTML, preview dimatikan, pesan dipangkas 4000 karakter
(batas Telegram), timeout, selalu non-fatal (return bool, tidak pernah raise).
bot.py & compare_bot.py TIDAK memakai modul ini — keduanya punya mesin kirim
khusus (doctor-notes, retry berlapis, pending queue) yang justru tidak boleh
diseragamkan.
"""
from __future__ import annotations

import json
import logging
import os
import re
import urllib.error
import urllib.request

TG_API = "https://api.telegram.org"


def strip_html(text: str) -> str:
    """Buang tag HTML sisa formatting (dipakai juga oleh gemini_brief)."""
    return re.sub(r"<[^>]+>", "", text or "").strip()


def send_telegram(text: str, chat_id: str | None = None,
                  parse_html: bool = True, timeout: int = 20) -> bool:
    """Kirim pesan Telegram; False bila env kosong (mode kering, cetak saja)
    atau pengiriman gagal — TIDAK pernah raise (kontrak non-fatal)."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat = (chat_id or os.environ.get("TELEGRAM_CHAT_ID", "")).strip()
    if not token or not chat:
        logging.info("[notify] TELEGRAM_* tidak diset — mode kering (cetak saja).")
        print(text)
        return False
    payload: dict = {"chat_id": chat, "text": text[:4000]}
    if parse_html:
        payload["parse_mode"] = "HTML"
        payload["disable_web_page_preview"] = True
    req = urllib.request.Request(
        f"{TG_API}/bot{token}/sendMessage",
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return bool(json.load(r).get("ok", False))
    except (urllib.error.URLError, OSError, ValueError) as e:
        logging.warning("[notify] kirim Telegram gagal (non-fatal): %s", e)
        return False
