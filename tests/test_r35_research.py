"""R-35 research workflow — guard: dispatch-only (tanpa schedule, anti-spam)."""
import json
import os

import yaml

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_r35_workflow_dispatch_only():
    y = yaml.safe_load(open(os.path.join(REPO, ".github/workflows/r35_research.yml"),
                            encoding="utf-8"))
    on = y[True]
    assert "workflow_dispatch" in on, "riset wajib on-demand"
    assert not (on.get("schedule") or []), "riset TANPA schedule (anti-spam)"
    assert y["concurrency"]["group"] == "research-pipeline"


def test_r35_script_keyless_and_safe():
    src = open(os.path.join(REPO, "xau-paper/research/run_r35_vix_nonlinear.py"),
               encoding="utf-8").read()
    envs = set(__import__("re").findall(r'os\.environ\.get\("([A-Z_]+)"', src))
    assert envs <= set(), f"env terlarang: {envs}"
    for domain in ("api.twelvedata.com", "generativelanguage.googleapis.com",
                   "api.metaapi.cloud", "fred.stlouisfed.org", "api.telegram.org"):
        assert domain not in src, f"riset ini keyless Yahoo-saja — ditemukan: {domain}"


def test_r35_modifier_claims_are_bounded():
    """Klaim R-35 maksimal modifier informasional — tidak boleh masuk skor linear."""
    src = open(os.path.join(REPO, "docs/RESEARCH_NOTES.md"), encoding="utf-8").read()
    assert "MODIFIER INFORMASIONAL" in src and "bukan sinyal" in src.lower()
    p = os.path.join(REPO, "xau-paper/reports/R35_VIX_NONLINEAR.json")
    if os.path.exists(p):
        r = json.load(open(p, encoding="utf-8"))
        t20 = r["targets"]["fwd20d"]["b_fear_spike_tail"]
        assert t20["modifier_pass"] is True or t20["modifier_pass"] is False
