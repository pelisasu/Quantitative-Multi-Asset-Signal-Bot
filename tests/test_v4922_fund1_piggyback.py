"""v4.9.22 (RN-041) — kontrak workflow: FUND-1 dipicu piggyback oleh run live.

Insiden 2026-12-16: scheduler GitHub me-drop slot FUND-1 07:15 UTC total
(tidak ada run sampai 08:15+). FUND-1 hanya 1 slot/hari, jadi satu drop =
satu hari kosong laporan makro. Cron-job.org untuk FUND-1 juga gagal di
lapangan (autentikasi header rumit bagi pemilik). Kontrak baru:
1. Run live (scheduler eksternal RN-024, presisi tiap 5 menit) memicu
   fund1_bot.yml lewat workflow_dispatch GITHUB_TOKEN.
2. Hanya pada/after 07:15 UTC (14:15 WIB).
3. Hanya bila belum ada run FUND-1 hari ini (idempoten, cek API).
4. Kegagalan langkah ini tidak boleh memblokir run live (continue-on-error).
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

WF = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    ".github", "workflows", "signal_bot.yml",
)


def _wf_text() -> str:
    with open(WF, encoding="utf-8") as fh:
        return fh.read()


class TestFund1PiggybackContract(unittest.TestCase):
    def test_permissions_grant_actions_write(self):
        src = _wf_text()
        self.assertIn(
            "actions: write",
            src,
            "signal_bot.yml wajib punya permissions actions:write (RN-041)",
        )

    def test_piggyback_step_exists_before_persist(self):
        src = _wf_text()
        step = src.find("Trigger FUND-1 daily (piggyback on live tick)")
        persist = src.find("Persist durable state (state-data branch)")
        restore = src.find("Restore durable state (state-data branch")
        self.assertGreater(step, -1, "langkah piggyback FUND-1 hilang (RN-041)")
        self.assertGreater(step, restore, "piggyback harus setelah restore state")
        self.assertGreater(persist, step, "piggyback harus sebelum persist state")

    def test_piggyback_gated_to_live_mode_and_time(self):
        src = _wf_text()
        step = src[src.find("Trigger FUND-1 daily"):]
        self.assertIn(
            "github.event.inputs.mode || 'live') == 'live'",
            step,
            "piggyback hanya untuk mode live (RN-041)",
        )
        self.assertIn(
            '-lt 715',
            step,
            "piggyback wajib gate waktu >= 07:15 UTC (RN-041)",
        )

    def test_piggyback_idempotent_by_daily_run_check(self):
        src = _wf_text()
        step = src[src.find("Trigger FUND-1 daily"):]
        self.assertIn(
            "fund1_bot.yml/runs?created=",
            step,
            "piggyback wajib cek run FUND-1 hari ini sebelum dispatch (RN-041)",
        )
        self.assertIn(
            "fund1_bot.yml/dispatches",
            step,
            "piggyback wajib dispatch fund1_bot.yml (RN-041)",
        )

    def test_piggyback_never_blocks_live_run(self):
        src = _wf_text()
        step = src[src.find("Trigger FUND-1 daily"):]
        self.assertIn(
            "continue-on-error: true",
            step,
            "kegagalan piggyback tidak boleh memblokir run live (RN-041)",
        )


if __name__ == "__main__":
    unittest.main()
