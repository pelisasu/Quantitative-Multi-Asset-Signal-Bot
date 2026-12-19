#!/usr/bin/env python3
"""RN-075 — MUSYAWARAH AI: Gemini (AI Studio) mengusulkan perbaikan bot.

Kontrak (dijaga ketat):
- AI HANYA menerima RINGKASAN statistik terstruktur (hasil audit, ledger,
  snapshot replay) dan mengembalikan USULAN perbaikan dalam bahasa sederhana.
- AI TIDAK PERNAH menghasilkan sinyal, entry, SL/TP, atau mengubah kode.
- Setiap usulan dari AI WAJIB lewat review agent + test suite sebelum
  diterapkan (AI = konsultan, bukan pembuat keputusan).
- Tanpa GEMINI_API_KEY / gagal API -> exit 0, non-fatal. Model:
  gemini-4-hydrogen, key via header, tanpa parameter terlarang
  (temperature/top_p/top_k/cached_content/thinkingBudget).
"""
from __future__ import annotations

import json
import logging
import os
import sys
import urllib.error
import urllib.request

BOT_NAME = "AI-MUSYAWARAH"
MODEL = "gemini-4-hydrogen"
FALLBACK_MODELS = ["gemini-flash-latest"]
# RN-077: otak kedua via OpenRouter (opsional). Key dari env
# OPENROUTER_API_KEY; default openrouter/free (gratis, tidak memakai kredit);
# model bebas diubah lewat OPENROUTER_MODEL.
OR_URL = "https://openrouter.ai/api/v1/chat/completions"
OR_MODEL_DEFAULT = "openrouter/free"
OR_REFERER = "https://github.com/pelisasu/Quantitative-Multi-Asset-Signal-Bot"
OR_TITLE = "Quantitative-Multi-Asset-Signal-Bot"
# RN-078: otak ketiga via Groq (opsional, env GROQ_API_KEY) — dua peran:
# (1) otak cadangan bila rantai Gemini gagal total, (2) reviewer bila
# OpenRouter tidak dikonfigurasi. Model bebas diubah lewat GROQ_MODEL.
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODEL_DEFAULT = "openai/gpt-oss-120b"
# RN-079: otak keempat via NVIDIA NIM (env NVIDIA_API_KEY) — reviewer
# tambahan & fallback terakhir; model bebas diubah lewat NVIDIA_MODEL.
NV_URL = "https://integrate.api.nvidia.com/v1/chat/completions"
NV_MODEL_DEFAULT = "nvidia/nemotron-3-ultra-550b-a55b"
MAX_PAYLOAD_CHARS = 6000
MAX_OUTPUT_CHARS = 2200

ENGINE_SNAPSHOT = (
    "Snapshot replay RN-082 (GC=F 60d, biaya 0.15R/trade, uji ketahanan penuh): "
    "dual_macd_m5_fib n=83 SR +96.8R PF 2.61 — positif semua biaya 0.10-0.30R & semua "
    "potongan OOS 30/40/50%, plateau 11/25 (CHAMPION). breakout(EMA200) n=32 SR +8.2R "
    "positif semua biaya & OOS. dual_macd_m5 Appel n=71 +18.9R tapi OOS 50% negatif, "
    "tetangga 4/25 (rapuh). dual_macd_m15 Appel n=24 RUGI -5.1R; 2 kandidat ganti "
    "(7,20)/(6,23) positif IS+OOS tapi GUGUR uji plateau 0/8 tetangga (overfit) — "
    "ditolak komite 4 otak, angka tidak diubah. meanrev n=47 +6.3R, hilang di biaya "
    "0.30R. turtle(2y) n=13 +3.05R. Live pebanding: 5 sinyal meanrev-era SR -1.38R."
)

PROMPT_TMPL = (
    "Kamu konsultan kuantitatif senior untuk bot trading XAUUSD. Di bawah ini "
    "RINGKASAN STATUS bot (bukan ajakan memberi sinyal).\n\n"
    "ATURAN WAJIB:\n"
    "1. JANGAN memberi saran beli/jual, prediksi harga, atau angka entry/SL/TP baru.\n"
    "2. TUGASMU: usulkan 2-4 PERBAIKAN KUALITAS bot (mis. disiplin risiko, "
    "higiene sinyal, robustness uji, efisiensi operasional) yang paling bernilai "
    "saat ini, prioritas tertinggi dulu.\n"
    "3. Tiap usulan: 1 baris judul + 1-2 kalimat alasan + 1 kalimat risiko/hal "
    "yang harus diuji. Maksimal total 1800 karakter, teks biasa, bahasa Indonesia "
    "santai untuk pemilik bot.\n"
    "4. Akhiri dengan persis kalimat: 'Usulan hanya bahan review — keputusan "
    "tetap lewat uji otomatis sebelum diterapkan.'\n\n"
    "STATUS:\n{status}"
)


def build_status() -> str:
    parts = [ENGINE_SNAPSHOT]
    for path in ("reports/audit_real_1h_2y_swing.json", "reports/audit_real_15m_bot.json"):
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            qg = d.get("quality_gate") or {}
            parts.append(
                f"{path}: bars={d.get('bars_count')} sumber={d.get('data_source')} "
                f"gate={qg.get('status', qg.get('passed', '?'))}"
            )
        except Exception as e:  # noqa: BLE001 — ringkasan boleh kurang, non-fatal
            logging.info("[%s] %s tidak terbaca: %s", BOT_NAME, path, e)
    status = "\n".join(parts)
    return status[:MAX_PAYLOAD_CHARS]


def _call(model: str, api_key: str, prompt: str, timeout: int = 90) -> str:
    body = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "maxOutputTokens": 1200,
            "thinkingConfig": {"thinkingLevel": "low"},
        },
    }).encode("utf-8")
    req = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        data=body, method="POST",
        headers={"Content-Type": "application/json", "User-Agent": BOT_NAME,
                 "x-goog-api-key": api_key},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.load(r)
    parts = (data.get("candidates") or [{}])[0].get("content", {}).get("parts", [])
    text = "".join(p.get("text", "") for p in parts).strip()
    if not text:
        raise ValueError("respons Gemini kosong")
    return text[:MAX_OUTPUT_CHARS]


def call_gemini(api_key: str, prompt: str) -> str:
    last_err: Exception | None = None
    for model in [MODEL] + FALLBACK_MODELS:
        for attempt in (1, 2):
            try:
                return _call(model, api_key, prompt)
            except (urllib.error.HTTPError, urllib.error.URLError, OSError, ValueError) as e:
                last_err = e
                logging.warning("[%s] %s percobaan %d gagal: %s", BOT_NAME, model, attempt, e)
    raise last_err if last_err else RuntimeError("semua model gagal")


CRITIC_PROMPT = (
    "Kamu reviewer kuantitatif independen. Berikut usulan perbaikan bot trading "
    "dari konsultan AI lain. NILAI KRITIS: tandai usulan yang berisiko "
    "(mengubah parameter ter-audit, menambah overfitting, atau menjanjikan "
    "profit), setujui yang aman, maksimal 900 karakter, bahasa Indonesia.\n\n"
    "USULAN:\n{advice}"
)


def _call_openrouter(model: str, key: str, prompt: str, timeout: int = 90) -> str:
    body = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 1000,
    }).encode("utf-8")
    req = urllib.request.Request(
        OR_URL, data=body, method="POST",
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {key}",
                 "HTTP-Referer": OR_REFERER,
                 "X-Title": OR_TITLE},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.load(r)
    txt = ((data.get("choices") or [{}])[0].get("message", {}).get("content") or "").strip()
    if not txt:
        raise ValueError("respons OpenRouter kosong")
    return txt[:MAX_OUTPUT_CHARS]


def _call_groq(model: str, key: str, prompt: str, timeout: int = 90) -> str:
    body = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 1200,
    }).encode("utf-8")
    req = urllib.request.Request(
        GROQ_URL, data=body, method="POST",
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {key}",
                 "User-Agent": BOT_NAME},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.load(r)
    txt = ((data.get("choices") or [{}])[0].get("message", {}).get("content") or "").strip()
    if not txt:
        raise ValueError("respons Groq kosong")
    return txt[:MAX_OUTPUT_CHARS]


def _groq_key_and_model() -> tuple[str, str] | None:
    key = os.environ.get("GROQ_API_KEY")
    if not key:
        return None
    return key, os.environ.get("GROQ_MODEL", GROQ_MODEL_DEFAULT)


def _call_nvidia(model: str, key: str, prompt: str, timeout: int = 120) -> str:
    body = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 1200,
    }).encode("utf-8")
    req = urllib.request.Request(
        NV_URL, data=body, method="POST",
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {key}",
                 "User-Agent": BOT_NAME},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.load(r)
    txt = ((data.get("choices") or [{}])[0].get("message", {}).get("content") or "").strip()
    if not txt:
        raise ValueError("respons NVIDIA kosong")
    return txt[:MAX_OUTPUT_CHARS]


def _emergency_brain(prompt: str) -> tuple[str | None, str]:
    """Rantai cadangan otak utama: Groq -> NVIDIA -> OpenRouter.
    Kembalikan (None, "") bila tidak ada key / semuanya gagal (non-fatal)."""
    g = _groq_key_and_model()
    if g:
        try:
            return _call_groq(g[1], g[0], prompt), f"groq:{g[1]}"
        except (urllib.error.HTTPError, urllib.error.URLError, OSError, ValueError) as e:
            logging.warning("[%s] Groq %s gagal (non-fatal): %s", BOT_NAME, g[1], e)
    nv = os.environ.get("NVIDIA_API_KEY")
    if nv:
        model = os.environ.get("NVIDIA_MODEL", NV_MODEL_DEFAULT)
        try:
            return _call_nvidia(model, nv, prompt), f"nvidia:{model}"
        except (urllib.error.HTTPError, urllib.error.URLError, OSError, ValueError) as e:
            logging.warning("[%s] NVIDIA %s gagal (non-fatal): %s", BOT_NAME, model, e)
    orkey = os.environ.get("OPENROUTER_API_KEY")
    if orkey:
        model = os.environ.get("OPENROUTER_MODEL", OR_MODEL_DEFAULT)
        try:
            return _call_openrouter(model, orkey, prompt), f"openrouter:{model}"
        except (urllib.error.HTTPError, urllib.error.URLError, OSError, ValueError) as e:
            logging.warning("[%s] OpenRouter %s gagal (non-fatal): %s", BOT_NAME, model, e)
    return None, ""


def second_opinion(advice: str) -> str | None:
    """Review independen: OpenRouter -> Groq -> NVIDIA. None bila tak ada yang
    tersedia / semua gagal (non-fatal)."""
    key = os.environ.get("OPENROUTER_API_KEY")
    if key:
        model = os.environ.get("OPENROUTER_MODEL", OR_MODEL_DEFAULT)
        try:
            return _call_openrouter(model, key, CRITIC_PROMPT.format(advice=advice))
        except (urllib.error.HTTPError, urllib.error.URLError, OSError, ValueError) as e:
            logging.warning("[%s] OpenRouter %s gagal (non-fatal): %s", BOT_NAME, model, e)
    g = _groq_key_and_model()
    if g:
        try:
            return _call_groq(g[1], g[0], CRITIC_PROMPT.format(advice=advice))
        except (urllib.error.HTTPError, urllib.error.URLError, OSError, ValueError) as e:
            logging.warning("[%s] Groq %s gagal (non-fatal): %s", BOT_NAME, g[1], e)
    nv_key = os.environ.get("NVIDIA_API_KEY")
    if nv_key:
        model = os.environ.get("NVIDIA_MODEL", NV_MODEL_DEFAULT)
        try:
            return _call_nvidia(model, nv_key, CRITIC_PROMPT.format(advice=advice))
        except (urllib.error.HTTPError, urllib.error.URLError, OSError, ValueError) as e:
            logging.warning("[%s] NVIDIA %s gagal (non-fatal): %s", BOT_NAME, model, e)
    return None


def send_telegram(text: str) -> bool:
    from notify import send_telegram as _send
    return _send(text)


def main() -> int:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        logging.info("[%s] GEMINI_API_KEY tidak diset — lewati (non-fatal).", BOT_NAME)
        return 0
    status = build_status()
    if len(status) < 50:
        logging.info("[%s] status terlalu tipis — lewati.", BOT_NAME)
        return 0
    try:
        advice = call_gemini(api_key, PROMPT_TMPL.format(status=status))
        brain = "gemini-4-hydrogen"
    except Exception as e:  # noqa: BLE001 — non-fatal by contract
        logging.warning("[%s] rantai Gemini gagal: %s — coba otak cadangan", BOT_NAME, e)
        advice, brain = _emergency_brain(PROMPT_TMPL.format(status=status))
        if advice is None:
            return 0
    msg = f"🧠 <b>MUSYAWARAH AI</b> [{brain}] (usulan perbaikan bot — bukan sinyal)\n\n{advice}"
    ok = send_telegram(msg)
    review = second_opinion(advice)
    if review:
        ok2 = send_telegram(f"🔍 <b>REVIEW AI KEDUA</b> (reviewer independen — bukan sinyal)\n\n{review}")
        advice = advice + "\n\n---\n\nREVIEW AI KEDUA:\n" + review
        logging.info("[%s] review kedua terkirim (%s).", BOT_NAME, "OK" if ok2 else "dry")
    try:
        with open("reports/ai_deliberation_last.md", "w", encoding="utf-8") as f:
            f.write(f"# Musyawarah AI ({MODEL})\n\n{advice}\n")
        logging.info("[%s] usulan disimpan ke reports/ai_deliberation_last.md", BOT_NAME)
    except OSError as e:
        logging.warning("[%s] simpan berkas gagal (non-fatal): %s", BOT_NAME, e)
    print(advice)
    logging.info("[%s] usulan AI terkirim (%s).", BOT_NAME, "Telegram OK" if ok else "dry mode")
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    sys.exit(main())
