"""R-31 research workflow — guard: dispatch-only (tanpa schedule, anti-spam)."""
import os

import yaml

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_r31_workflow_dispatch_only():
    y = yaml.safe_load(open(os.path.join(REPO, ".github/workflows/r31_research.yml"),
                            encoding="utf-8"))
    on = y[True]
    assert "workflow_dispatch" in on, "riset wajib on-demand"
    assert not (on.get("schedule") or []), "riset TANPA schedule (anti-spam)"
    assert y["concurrency"]["group"] == "research-pipeline"


def test_r31_script_keyless_and_safe():
    src = open(os.path.join(REPO, "xau-paper/research/run_r31_realyield.py"),
               encoding="utf-8").read()
    envs = set(__import__("re").findall(r'os\.environ\.get\("([A-Z_]+)"', src))
    assert envs <= {"TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"}, f"env terlarang: {envs}"
    for domain in ("api.twelvedata.com", "generativelanguage.googleapis.com", "api.metaapi.cloud"):
        assert domain not in src, f"riset ini keyless — ditemukan: {domain}"
