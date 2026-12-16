"""R-36 research workflow — guard: dispatch-only (tanpa schedule, anti-spam)."""
import json
import os

import yaml

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_r36_workflow_dispatch_only():
    y = yaml.safe_load(open(os.path.join(REPO, ".github/workflows/r36_research.yml"),
                            encoding="utf-8"))
    on = y[True]
    assert "workflow_dispatch" in on, "riset wajib on-demand"
    assert not (on.get("schedule") or []), "riset TANPA schedule (anti-spam)"
    assert y["concurrency"]["group"] == "research-pipeline"


def test_r36_script_keyless_and_safe():
    src = open(os.path.join(REPO, "xau-paper/research/run_r36_nas100_recalibration.py"),
               encoding="utf-8").read()
    envs = set(__import__("re").findall(r'os\.environ\.get\("([A-Z_]+)"', src))
    assert envs <= set(), f"env terlarang: {envs}"
    for domain in ("api.twelvedata.com", "generativelanguage.googleapis.com",
                   "api.metaapi.cloud", "api.telegram.org"):
        assert domain not in src, f"riset ini keyless — ditemukan: {domain}"


def test_r36_gate_requirements_documented():
    src = open(os.path.join(REPO, "xau-paper/research/run_r36_nas100_recalibration.py"),
               encoding="utf-8").read()
    assert "10000" in src and "20000" in src, "ambang gerbang M30/H1 wajib eksplisit"
    p = os.path.join(REPO, "xau-paper/reports/R36_NAS100_DATA_AUDIT.json")
    if os.path.exists(p):
        r = json.load(open(p, encoding="utf-8"))
        assert r["verdict"]["status"] in ("MENUNGGU_DATA", "SIAP_KALIBRASI",
                                          "DATA_TIDAK_CUKUP")
