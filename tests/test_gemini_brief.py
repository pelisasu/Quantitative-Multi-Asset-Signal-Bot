"""GEMINI-BRIEF (v4.9.18) — guard test penerjemah briefing AI.

Kontrak jujur yang dijaga:
- AI hanya MENERJEMAHKAN briefing bot sendiri; tidak pernah membuat sinyal.
- Tanpa GEMINI_API_KEY / file briefing -> exit rapi 0 (non-fatal).
- Workflow audit memanggil gemini_brief.py SETELAH step xau-brief.
"""
import os
import subprocess
import sys

import yaml

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _src(name: str) -> str:
    with open(os.path.join(REPO, name), encoding="utf-8") as f:
        return f.read()


def test_honest_disclaimer_in_source():
    src = _src("gemini_brief.py")
    assert "bukan sinyal trading" in src, "label jujur wajib ada"
    import re
    # frasa boleh terpecah antar literal string di source -> normalisasi
    norm = re.sub(r"\s+", " ", src.replace("'", "").replace('"', ""))
    assert "menunggu sinyal resmi bot utama" in norm, "penutup wajib mengarah ke sinyal resmi bot utama"
    assert "JANGAN memberi saran beli/jual baru" in src, "prompt wajib melarang saran entry"


def test_prompt_and_strip_html():
    sys.path.insert(0, REPO)
    import gemini_brief as g

    assert g.strip_html("<b>Hi</b> <code>123</code>") == "Hi 123"
    p = g.build_prompt("BRIEF DUMMY")
    assert "BRIEF DUMMY" in p
    assert "BUKAN oleh kamu" in p
    assert "sinyal resmi bot utama" in p


def test_graceful_without_key():
    sys.path.insert(0, REPO)
    import gemini_brief as g

    env = {k: v for k, v in os.environ.items() if not k.startswith(("GEMINI_", "TELEGRAM_"))}
    r = subprocess.run([sys.executable, os.path.join(REPO, "gemini_brief.py")],
                       capture_output=True, text=True, env=env, timeout=60, cwd=REPO)
    assert r.returncode == 0, f"harus exit rapi tanpa kunci, dapat {r.returncode}: {r.stderr[-300:]}"


def test_bot_writes_brief_file():
    src = _src("bot.py")
    assert "xau_brief_last.txt" in src, "run_xau_brief wajib menulis file briefing utk penerjemah AI"


def test_workflow_step_after_xau_brief():
    y = yaml.safe_load(open(os.path.join(REPO, ".github/workflows/bot_audit.yml"), encoding="utf-8"))
    steps = y["jobs"]["daily-audit"]["steps"]
    names_runs = [s.get("name", "") + " " + str(s.get("run", "")) for s in steps]
    idx_brief = next((i for i, s in enumerate(names_runs) if "--mode xau-brief" in s), None)
    idx_gem = next((i for i, s in enumerate(names_runs) if "gemini_brief.py" in s), None)
    assert idx_brief is not None, "step xau-brief wajib ada"
    assert idx_gem is not None, "step gemini_brief wajib ada"
    assert idx_gem > idx_brief, "gemini_brief wajib JALAN SETELAH xau-brief (butuh file briefing)"
    step = steps[idx_gem]
    assert step.get("if") == "always()", "gagal AI tidak boleh menjatuhkan audit"
    env = step.get("env", {})
    assert env.get("GEMINI_API_KEY") == "${{ secrets.GEMINI_API_KEY }}"
    assert "gemini_brief.py ||" in step["run"], "panggilan wajib non-fatal (|| warning)"
