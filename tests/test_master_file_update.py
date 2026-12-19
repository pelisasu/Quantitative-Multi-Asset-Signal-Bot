"""RN-085 — Kontrak pembaruan otomatis BERKAS_INDUK_PROYEK.md."""
from pathlib import Path

import update_master_file as um

ROOT = Path(__file__).resolve().parent.parent


def test_markers_exist_in_master_file():
    text = (ROOT / "BERKAS_INDUK_PROYEK.md").read_text(encoding="utf-8")
    for start, end in um.MARKS.values():
        assert start in text and end in text


def test_replace_block_is_idempotent():
    text = (ROOT / "BERKAS_INDUK_PROYEK.md").read_text(encoding="utf-8")
    once = um.replace_block(text, "STATUS", "- isi uji")
    twice = um.replace_block(once, "STATUS", "- isi uji")
    assert once == twice
    assert "- isi uji" in once


def test_replace_block_missing_marker_raises():
    import pytest
    with pytest.raises(ValueError):
        um.replace_block("tanpa penanda", "STATUS", "x")


def test_render_status_contains_commit_and_gates():
    out = um.render_status("2026-12-19 06:00", "abc123 RN-084", {"reports/a.json": "PASSED"})
    assert "abc123" in out and "PASSED" in out and "dual_macd_m5_fib" in out


def test_full_update_is_idempotent(tmp_path, monkeypatch):
    target = tmp_path / "BERKAS_INDUK_PROYEK.md"
    target.write_text(
        (ROOT / "BERKAS_INDUK_PROYEK.md").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    monkeypatch.setattr(um, "FILE", target)
    monkeypatch.setattr(um, "collect", lambda: (
        "2026-12-19 06:00", "abc123 RN-084",
        {"reports/audit_real_1h_2y_swing.json": "PASSED",
         "reports/audit_real_15m_bot.json": "INSUFFICIENT_SAMPLE"},
        ["abc123 RN-084: uji"],
    ))
    assert um.main() == 0
    first = target.read_text(encoding="utf-8")
    assert "abc123" in first and "INSUFFICIENT_SAMPLE" in first
    assert um.main() == 0
    assert target.read_text(encoding="utf-8") == first
