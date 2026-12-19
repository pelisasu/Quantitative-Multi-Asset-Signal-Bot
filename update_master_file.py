#!/usr/bin/env python3
"""RN-085 — Pembaruan otomatis BERKAS_INDUK_PROYEK.md.

Hanya blok di antara penanda DINAMIS yang ditimpa (identitas & aturan
tetap utuh). Sumber data: git log + status gate laporan audit terbaru.
Dipanggil workflow bot_audit (4x/hari); commit hanya bila isi berubah.
"""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FILE = ROOT / "BERKAS_INDUK_PROYEK.md"
AUDITS = ("reports/audit_real_1h_2y_swing.json", "reports/audit_real_15m_bot.json")
CHAMPION = "dual_macd_m5_fib (5,13)/(13,34) — +96.8R PF 2.61 (RN-082)"

MARKS = {
    "STATUS": ("<!-- DINAMIS:STATUS -->", "<!-- DINAMIS:STATUS:SELESAI -->"),
    "SEJARAH": ("<!-- DINAMIS:SEJARAH -->", "<!-- DINAMIS:SEJARAH:SELESAI -->"),
    "PANTAUAN": ("<!-- DINAMIS:PANTAUAN -->", "<!-- DINAMIS:PANTAUAN:SELESAI -->"),
}


def _git(*args: str) -> str:
    try:
        return subprocess.run(["git", *args], capture_output=True, text=True,
                              cwd=ROOT, timeout=30, check=True).stdout.strip()
    except (subprocess.SubprocessError, OSError):
        return ""


def render_status(now: str, last_commit: str, gates: dict[str, str]) -> str:
    lines = [f"- Pembaruan otomatis: **{now} UTC** | commit terakhir: `{last_commit}`",
             f"- Champion mesin: **{CHAMPION}** (angka replay, bukan jaminan live)."]
    for path, status in gates.items():
        lines.append(f"- Gate audit `{path.split('/')[-1]}`: **{status}**")
    return "\n".join(lines)


def render_history(rn_log: list[str]) -> str:
    return "\n".join(f"- {line}" for line in rn_log) or "- (log git tidak tersedia)"


def render_watch(gates: dict[str, str]) -> str:
    lines = [
        "- dual_macd_m15 Appel (8,21) rugi -5.1R — pembanding saja, jangan jadi sinyal live.",
        "- meanrev margin tipis (hilang di biaya 0.30R).",
        "- Live samples masih sedikit — kumpulkan terus; replay bukan jaminan live.",
        "- Riset berikutnya: data multi-tahun utk walk-forward M15, korelasi drawdown antar-mesin.",
    ]
    for path, status in gates.items():
        if status not in ("PASSED",):
            lines.append(f"- Gate `{path.split('/')[-1]}` status {status} — cek penyebabnya bila berubah.")
    return "\n".join(lines)


def replace_block(text: str, key: str, content: str) -> str:
    start, end = MARKS[key]
    if start not in text or end not in text:
        raise ValueError(f"penanda {key} hilang di berkas induk")
    head, rest = text.split(start, 1)
    _, tail = rest.split(end, 1)
    return f"{head}{start}\n{content}\n{end}{tail}"


def collect() -> tuple[str, str, dict[str, str], list[str]]:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
    last_commit = (_git("log", "-1", "--format=%h %s") or "tidak tersedia")[:80]
    gates: dict[str, str] = {}
    for path in AUDITS:
        try:
            d = json.loads((ROOT / path).read_text(encoding="utf-8"))
            gates[path] = (d.get("quality_gate") or {}).get("status", "TIDAK ADA")
        except (OSError, json.JSONDecodeError):
            gates[path] = "TIDAK ADA"
    raw = _git("log", "-12", "--format=%h %s", "--grep=^RN-")
    rn_log = raw.splitlines() if raw else []
    return now, last_commit, gates, rn_log


def main() -> int:
    if not FILE.exists():
        print("BERKAS_INDUK_PROYEK.md tidak ada — lewati")
        return 0
    now, last_commit, gates, rn_log = collect()
    text = FILE.read_text(encoding="utf-8")
    updated = replace_block(text, "STATUS", render_status(now, last_commit, gates))
    updated = replace_block(updated, "SEJARAH", render_history(rn_log))
    updated = replace_block(updated, "PANTAUAN", render_watch(gates))
    if updated == text:
        print("berkas induk sudah mutakhir — tidak ada perubahan")
        return 0
    FILE.write_text(updated, encoding="utf-8")
    print("berkas induk diperbarui")
    return 0


if __name__ == "__main__":
    sys.exit(main())
