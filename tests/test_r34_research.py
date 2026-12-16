"""R-34 research workflow — guard: dispatch-only (tanpa schedule, anti-spam)."""
import json
import os

import yaml

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_r34_workflow_dispatch_only():
    y = yaml.safe_load(open(os.path.join(REPO, ".github/workflows/r34_research.yml"),
                            encoding="utf-8"))
    on = y[True]
    assert "workflow_dispatch" in on, "riset wajib on-demand"
    assert not (on.get("schedule") or []), "riset TANPA schedule (anti-spam)"
    assert y["concurrency"]["group"] == "research-pipeline"


def test_r34_script_keyless_and_safe():
    src = open(os.path.join(REPO, "xau-paper/research/run_r34_new_macro_factors.py"),
               encoding="utf-8").read()
    envs = set(__import__("re").findall(r'os\.environ\.get\("([A-Z_]+)"', src))
    assert envs <= set(), f"env terlarang: {envs}"
    for domain in ("api.twelvedata.com", "generativelanguage.googleapis.com",
                   "api.metaapi.cloud", "fred.stlouisfed.org", "api.telegram.org"):
        assert domain not in src, f"riset ini keyless Yahoo-saja — ditemukan: {domain}"


def test_r34_report_no_new_factor_passed():
    p = os.path.join(REPO, "xau-paper/reports/R34_NEW_MACRO_FACTORS.json")
    if not os.path.exists(p):
        return
    r = json.load(open(p, encoding="utf-8"))
    passed = [name for name, row in r["factors"].items()
              if any(e["gate_pass"] for e in row.values())]
    assert not passed, f"faktor lolos gerbang tidak boleh masuk tanpa keputusan pemilik: {passed}"
