"""RN-075/076 — Kontrak musyawarah AI (ai_deliberate.py).

Dijaga test: AI hanya konsultan — payload terstruktur kecil, prompt melarang
sinyal, tanpa parameter terlarang gemini-4-hydrogen, non-fatal tanpa key.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _mod():
    spec = importlib.util.spec_from_file_location("ai_deliberate", ROOT / "ai_deliberate.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_model_is_hydrogen_with_flash_fallback():
    m = _mod()
    assert m.MODEL == "gemini-4-hydrogen"
    assert m.FALLBACK_MODELS == ["gemini-flash-latest"]


def test_generation_config_has_no_forbidden_params():
    import ast

    m = _mod()
    src = (ROOT / "ai_deliberate.py").read_text()
    tree = ast.parse(src)
    call_src = ""
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "_call":
            call_src = ast.get_source_segment(src, node)
    assert call_src, "fungsi _call harus ada"
    for forbidden in ("temperature", "top_p", "top_k",
                      "thinkingBudget", "cachedContent", "cached_content", "?key="):
        assert forbidden not in call_src, forbidden
    assert '"thinkingLevel": "low"' in call_src
    assert "x-goog-api-key" in call_src  # key lewat header, bukan ?key= di URL


def test_prompt_forbids_signals_and_requires_closing_line():
    m = _mod()
    prompt = m.PROMPT_TMPL.format(status="STATUS-DUMMY")
    assert "JANGAN memberi saran beli/jual" in prompt
    assert "Usulan hanya bahan review" in m.PROMPT_TMPL


def test_build_status_compact_and_informative(tmp_path, monkeypatch):
    m = _mod()
    monkeypatch.chdir(ROOT)  # pakai reports/ sungguhan bila ada
    status = m.build_status()
    assert 50 <= len(status) <= m.MAX_PAYLOAD_CHARS
    assert "PF" in status  # memuat angka engine


def test_no_key_exits_clean(monkeypatch):
    m = _mod()
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert m.main() == 0
