"""GEMINI BRIEF — penerjemah briefing 5 lapis XAUUSD ke bahasa sederhana (v4.9.18).

Kontrak jujur (dijaga tes):
- AI HANYA menerjemahkan/menjelaskan briefing yang dibuat bot sendiri
  (file xau_brief_last.txt, hasil run_xau_brief di bot.py).
- AI TIDAK PERNAH menghasilkan sinyal, saran entry, atau angka baru.
- Tanpa GEMINI_API_KEY -> keluar rapi (exit 0, non-fatal).
- Kegagalan jaringan/API -> keluar rapi (exit 0), audit tidak boleh jatuh.
"""
import json
import logging
import os
import re
import sys
import urllib.error
import urllib.request

BOT_NAME = "GEMINI-BRIEF"
# RN-073: migrasi ke gemini-4-hydrogen (stable, konteks 1M) — panduan
# aistudio.google.com/docs/models/gemini-4-hydrogen.md. Fallback tetap
# flash-latest. AI tetap HANYA penerjemah briefing, bukan pembuat sinyal.
MODEL = "gemini-4-hydrogen"
IN_FILE = "xau_brief_last.txt"
LABEL = "🤖 PENJELASAN AI (bukan sinyal trading)"
API_URL = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"

PROMPT_TMPL = (
    "Kamu adalah penerjemah untuk pemilik bot trading. Di bawah ini adalah BRIEFING "
    "PASAR yang dihasilkan oleh bot analisis (BUKAN oleh kamu).\n\n"
    "Tugasmu HANYA menjelaskan isi briefing ini dalam bahasa Indonesia yang SANGAT "
    "sederhana dan santai, untuk orang awam.\n\n"
    "ATURAN WAJIB:\n"
    "1. JANGAN memberi saran beli/jual baru apa pun.\n"
    "2. JANGAN mengubah, menambah, atau menebak angka apa pun.\n"
    "3. Jelaskan singkat arti tiap bagian (Fase, Fib, Likuiditas/BSL-SSL, Pemicu, "
    "Invalidasi/SL, Target/TP) sebagaimana tertulis di briefing.\n"
    "4. Akhiri dengan persis kalimat ini: 'Keputusan entry tetap menunggu sinyal "
    "resmi bot utama.'\n"
    "5. Maksimal 1500 karakter, teks biasa tanpa markdown.\n\n"
    "BRIEFING:\n{brief}"
)


def strip_html(text: str) -> str:
    """Buang tag HTML sisa formatting Telegram."""
    return re.sub(r"<[^>]+>", "", text or "").strip()


def build_prompt(brief: str) -> str:
    return PROMPT_TMPL.format(brief=brief)


FALLBACK_MODELS = ["gemini-flash-latest"]


def _generation_config(model: str) -> dict:
    """Konfigurasi per model: gemini-4-hydrogen tanpa temperature/top_p/top_k/
    cached_content, thinking pakai thinkingLevel (low/medium/high/xhigh);
    model 2.5/3.x lama tetap boleh temperature + thinkingBudget=0."""
    if model.startswith("gemini-4"):
        return {
            "maxOutputTokens": 900,
            "thinkingConfig": {"thinkingLevel": "low"},
        }
    return {
        "temperature": 0.4,
        "maxOutputTokens": 900,
        "thinkingConfig": {"thinkingBudget": 0},
    }


def _gemini_once(model: str, api_key: str, prompt: str, timeout: int) -> str:
    body = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": _generation_config(model),
    }).encode("utf-8")
    req = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}",
        data=body,
        method="POST",
        headers={"Content-Type": "application/json", "User-Agent": BOT_NAME},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.load(r)
    parts = (data.get("candidates") or [{}])[0].get("content", {}).get("parts", [])
    text = "".join(p.get("text", "") for p in parts).strip()
    if not text:
        raise ValueError("respons Gemini kosong")
    # buang fence markdown bila model menambahkannya
    text = re.sub(r"^```[a-zA-Z]*\n|\n```$", "", text).strip()
    return text


def call_gemini(api_key: str, prompt: str, timeout: int = 110) -> str:
    """Coba model utama lalu cadangan; 503/429/timeout -> retry + fallback."""
    import time
    last_err: Exception | None = None
    for model in [MODEL] + FALLBACK_MODELS:
        for attempt in (1, 2):
            try:
                return _gemini_once(model, api_key, prompt, timeout)
            except (urllib.error.HTTPError, urllib.error.URLError, OSError, ValueError) as e:
                last_err = e
                logging.warning("[%s] model %s percobaan %d gagal: %s", BOT_NAME, model, attempt, e)
                time.sleep(4)
    raise last_err if last_err else RuntimeError("semua model Gemini gagal")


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
            ok = json.load(r).get("ok", False)
        return bool(ok)
    except (urllib.error.URLError, OSError, ValueError) as e:
        logging.warning("[%s] kirim Telegram gagal: %s", BOT_NAME, e)
        return False


def main() -> int:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        logging.info("[%s] GEMINI_API_KEY tidak diset — lewati (non-fatal).", BOT_NAME)
        return 0
    if not os.path.exists(IN_FILE):
        logging.info("[%s] %s tidak ada (briefing gagal/belum jalan) — lewati.", BOT_NAME, IN_FILE)
        return 0
    brief = strip_html(open(IN_FILE, encoding="utf-8").read())
    if not brief:
        logging.info("[%s] briefing kosong — lewati.", BOT_NAME)
        return 0
    try:
        explanation = call_gemini(api_key, build_prompt(brief))
    except Exception as e:  # noqa: BLE001 — non-fatal by contract
        logging.warning("[%s] panggilan Gemini gagal (tidak fatal): %s", BOT_NAME, e)
        return 0
    msg = f"{LABEL}\n\n{explanation}"
    logging.info("[%s] penjelasan AI siap (%d karakter), mengirim...", BOT_NAME, len(msg))
    if not send_telegram(msg):
        logging.info("[%s] pesan tidak terkirim (dry mode / error) — tidak fatal.", BOT_NAME)
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    sys.exit(main())
