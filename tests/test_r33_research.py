"""R-33 research workflow — guard: dispatch-only (tanpa schedule, anti-spam)."""
import json
import os

import yaml

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_r33_workflow_dispatch_only():
    y = yaml.safe_load(open(os.path.join(REPO, ".github/workflows/r33_research.yml"),
                            encoding="utf-8"))
    on = y[True]
    assert "workflow_dispatch" in on, "riset wajib on-demand"
    assert not (on.get("schedule") or []), "riset TANPA schedule (anti-spam)"
    assert y["concurrency"]["group"] == "research-pipeline"


def test_r33_script_keyless_and_safe():
    src = open(os.path.join(REPO, "xau-paper/research/run_r33_horizon_canonical.py"),
               encoding="utf-8").read()
    envs = set(__import__("re").findall(r'os\.environ\.get\("([A-Z_]+)"', src))
    assert envs <= set(), f"env terlarang: {envs}"
    for domain in ("api.twelvedata.com", "generativelanguage.googleapis.com",
                   "api.metaapi.cloud", "fred.stlouisfed.org", "api.telegram.org"):
        assert domain not in src, f"riset ini keyless Yahoo-saja — ditemukan: {domain}"


def test_r33_report_operational_params_unchanged():
    p = os.path.join(REPO, "xau-paper/reports/R33_HORIZON_CANONICAL.json")
    if not os.path.exists(p):
        return
    r = json.load(open(p, encoding="utf-8"))
    zw = r["c_z_window"]
    assert zw["252"]["gate"]["gate_pass"], "z-252 wajib satu-satunya lolos gerbang R-33c"
    assert not zw["504"]["gate"]["gate_pass"], "z-504 non-monotonik — tidak boleh lolos"
