"""METAAPI-MONITOR (v4.9.18) — guard test modul baca-saja.

Kontrak keamanan yang dijaga:
- STRIKT baca-saja: TIDAK ADA endpoint eksekusi trading di source.
- Tanpa METAAPI_TOKEN -> exit rapi 0.
- Workflow audit memanggil modul ini non-fatal.
"""
import os
import subprocess
import sys

import yaml

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _src() -> str:
    with open(os.path.join(REPO, "metaapi_monitor.py"), encoding="utf-8") as f:
        return f.read()


def test_strict_read_only_contract():
    src = _src()
    assert "baca-saja" in src, "label baca-saja wajib ada"
    for forbidden in ("createMarket", "createLimit", "modifyPosition", "closePosition",
                      "deposit", "withdraw", "trading-positions", "cancelOrder"):
        assert forbidden not in src, f"endpoint eksekusi terlarang ditemukan: {forbidden}"
    assert 'ACCOUNTS_URL = "https://api.metaapi.cloud/accounts-api/2.0/accounts"' in src
    assert 'method="GET"' in src, "panggilan MetaApi wajib GET (baca)"


def test_graceful_without_token():
    env = {k: v for k, v in os.environ.items() if not k.startswith(("METAAPI_", "TELEGRAM_"))}
    r = subprocess.run([sys.executable, os.path.join(REPO, "metaapi_monitor.py")],
                       capture_output=True, text=True, env=env, timeout=60, cwd=REPO)
    assert r.returncode == 0, f"harus exit rapi tanpa token, dapat {r.returncode}: {r.stderr[-300:]}"


def test_build_message_empty_and_filled():
    sys.path.insert(0, REPO)
    import metaapi_monitor as m

    msg_empty = m.build_message([])
    assert "Belum ada akun MT5" in msg_empty
    acc = {"name": "Headway", "login": "12345", "server": "Headway-Real",
           "currency": "USD", "state": "DEPLOYED", "connectionStatus": "CONNECTED"}
    msg = m.build_message([acc])
    assert "Headway-Real" in msg and "CONNECTED" in msg
    assert "hanya MEMBACA" in msg


def test_workflow_step_wired():
    y = yaml.safe_load(open(os.path.join(REPO, ".github/workflows/bot_audit.yml"), encoding="utf-8"))
    steps = y["jobs"]["daily-audit"]["steps"]
    idx = next((i for i, s in enumerate(steps) if "metaapi_monitor.py" in str(s.get("run", ""))), None)
    assert idx is not None, "step metaapi_monitor wajib ada di workflow audit"
    step = steps[idx]
    assert step.get("if") == "always()", "gagal monitor tidak boleh menjatuhkan audit"
    assert step["env"].get("METAAPI_TOKEN") == "${{ secrets.METAAPI_TOKEN }}"
    assert "metaapi_monitor.py ||" in step["run"], "panggilan wajib non-fatal"
