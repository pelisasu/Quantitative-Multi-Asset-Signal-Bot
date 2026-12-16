"""R-32 research workflow — guard: dispatch-only (tanpa schedule, anti-spam)."""
import os

import yaml

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_r32_workflow_dispatch_only():
    y = yaml.safe_load(open(os.path.join(REPO, ".github/workflows/r32_research.yml"),
                            encoding="utf-8"))
    on = y[True]
    assert "workflow_dispatch" in on, "riset wajib on-demand"
    assert not (on.get("schedule") or []), "riset TANPA schedule (anti-spam)"
    assert y["concurrency"]["group"] == "research-pipeline"


def test_r32_script_keyless_and_safe():
    src = open(os.path.join(REPO, "xau-paper/research/run_r32_fund1_revalidation.py"),
               encoding="utf-8").read()
    envs = set(__import__("re").findall(r'os\.environ\.get\("([A-Z_]+)"', src))
    assert envs <= {"TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"}, f"env terlarang: {envs}"
    for domain in ("api.twelvedata.com", "generativelanguage.googleapis.com",
                   "api.metaapi.cloud", "fred.stlouisfed.org"):
        assert domain not in src, f"riset ini keyless Yahoo-saja — ditemukan: {domain}"


def test_r32_report_cutoff_decision():
    import json
    p = os.path.join(REPO, "xau-paper/reports/R32_FUND1_REVALIDATION.json")
    if not os.path.exists(p):
        return
    r = json.load(open(p, encoding="utf-8"))
    cal = r["c_cutoff_calibration"]
    assert "0.35" in cal, "cutoff 0.35 wajib diukur"
    assert r["a_b_ic_by_target"]["FUND1_v1 (0.6 dxy + 0.4 auag)"]["fwd10d"]["gate_pass"], \
        "FUND-1 v1 wajib lolos gerbang di horizon primer 10d"
