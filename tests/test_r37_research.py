"""R-37 research workflow — guard: dispatch-only (tanpa schedule, anti-spam)."""
import json
import os

import yaml

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_r37_workflow_dispatch_only():
    y = yaml.safe_load(open(os.path.join(REPO, ".github/workflows/r37_research.yml"),
                            encoding="utf-8"))
    on = y[True]
    assert "workflow_dispatch" in on, "riset wajib on-demand"
    assert not (on.get("schedule") or []), "riset TANPA schedule (anti-spam)"
    assert y["concurrency"]["group"] == "research-pipeline"


def test_r37_script_uses_production_engine_and_separate_candidate():
    src = open(os.path.join(REPO, "xau-paper/research/run_r37_nas100_calscan.py"),
               encoding="utf-8").read()
    assert "backtest_mtf_fast" in src and "monte_carlo_prob_profit" in src, \
        "wajib memakai mesin produksi bot.py, bukan mesin sendiri"
    assert "PARAMS_PATH" not in src, "cal-scan riset TIDAK boleh menyentuh params produksi"
    assert src.count("json.dump") == 2, "hanya laporan JSON + kandidat yang boleh ditulis"
    assert "NAS100_calibrated_candidate.json" in src, "hasil wajib file kandidat terpisah"


def test_r37_report_verdicts():
    p = os.path.join(REPO, "xau-paper/reports/R37_NAS100_CALSCAN.json")
    if not os.path.exists(p):
        return
    r = json.load(open(p, encoding="utf-8"))
    for mode, m in r["modes"].items():
        assert m["enabled"] in (True, False) and "reason" in m
