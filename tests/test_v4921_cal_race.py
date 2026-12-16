"""v4.9.21 (RN-040) — kontrak workflow: file kalibrasi hanya ditulis audit, run live hanya membaca.

Insiden 2026-12-16: audit 09:46 UTC mengkalibrasi ulang & push state-data (commit
b9853fe, updated_at 09:47) — 40 detik kemudian run live menyinkronkan state dari
cache basinya dan MENIMPA file kalibrasi segar dengan yang kedaluwarsa. Semua
evaluasi ditolak "kalibrasi kedaluwarsa" hingga audit berikutnya (yang lagi-lagi
ditimpa). Kontrak baru:
1. Persist durable state dari run live TIDAK memuat calibrated_params_v4_2.json.
2. Restore durable state run live SELALU me-refresh file kalibrasi dari state-data.
3. Cache bot state tidak lagi menyimpan file kalibrasi.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bot  # noqa: E402

WF = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".github", "workflows", "signal_bot.yml")


def _wf_text() -> str:
    with open(WF, encoding="utf-8") as fh:
        return fh.read()


class TestCalibrationOwnershipContract(unittest.TestCase):
    def test_live_persist_excludes_calibrated_params(self):
        src = _wf_text()
        self.assertIn(
            'FILES="trading_signals_v4_2.db committee_params_v1.json latest_signals.json"',
            src,
            "Persist run live wajib tidak memuat calibrated_params_v4_2.json (RN-040)",
        )

    def test_live_restore_always_refreshes_cal_from_state_data(self):
        src = _wf_text()
        self.assertIn(
            'git show "origin/state-data:calibrated_params_v4_2.json" > calibrated_params_v4_2.json',
            src,
            "Restore wajib me-refresh kalibrasi dari state-data tanpa syarat (RN-040)",
        )

    def test_bot_state_cache_excludes_calibrated_params(self):
        src = _wf_text()
        for step in ("Restore bot state cache", "Save bot state cache"):
            idx = src.index(step)
            block = src[idx : idx + 900]
            self.assertNotIn(
                "calibrated_params_v4_2.json",
                block,
                f"Step '{step}' tidak boleh lagi menyimpan file kalibrasi (RN-040)",
            )

    def test_audit_workflow_remains_the_writer(self):
        audit = os.path.join(os.path.dirname(WF), "bot_audit.yml")
        with open(audit, encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn("calibrated_params_v4_2.json", src, "Audit tetap penulis file kalibrasi")

    def test_bot_version_bumped(self):
        self.assertTrue(bot.BOT_VERSION.startswith("v4.9.24"))


if __name__ == "__main__":
    unittest.main()
