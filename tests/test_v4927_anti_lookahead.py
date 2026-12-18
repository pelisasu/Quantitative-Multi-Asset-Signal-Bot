"""Standar github-xauusd-architect (RN-050): guard anti-lookahead otomatis.

Larangan: evaluasi hanya pada candle close — dilarang `.shift(-n)`, `bfill()`,
`center=True` (rolling berpusat) di kode produksi bot.py & compare_bot.py.
Test ini mengunci larangan itu agar tidak masuk lewat PR di masa depan.
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

FORBIDDEN = [
    r"\.shift\(-",          # melihat candle masa depan
    r"\.bfill\(\)",         # mengisi mundur dari masa depan
    r"fillna\(method=.bfill",  # varian lama
    r"center=True",         # rolling window berpusat (bocor sisi kanan)
]

PRODUCTION_FILES = ["bot.py", "compare_bot.py"]


class AntiLookaheadTests(unittest.TestCase):
    def test_no_forbidden_patterns_in_production_code(self):
        for fname in PRODUCTION_FILES:
            src = (ROOT / fname).read_text()
            for pat in FORBIDDEN:
                m = re.search(pat, src)
                self.assertIsNone(
                    m,
                    f"{fname} memuat pola lookahead '{pat}' — evaluasi WAJIB pada "
                    f"candle close (standar github-xauusd-architect / RN-050)",
                )

    def test_guard_mengunci_file_yang_tepat(self):
        for fname in PRODUCTION_FILES:
            self.assertTrue((ROOT / fname).exists(), f"{fname} hilang — perbarui daftar PRODUCTION_FILES")


if __name__ == "__main__":
    unittest.main()
