"""Wrapper: jalankan suite pipeline kuant XAUUSD (backtest_and_tests.py) via unittest discover.

Menghubungkan suite riset ke CI tanpa mengubah pola repo (python -m unittest discover -s tests).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import backtest_and_tests  # noqa: E402


def load_tests(loader, tests, pattern):
    return loader.loadTestsFromModule(backtest_and_tests)
