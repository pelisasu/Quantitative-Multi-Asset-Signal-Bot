"""Kontrak audit RN-053 — vibe_github_xauusd_architect versi pemilik (Bagian 3-6).

Kontrak yang dikunci:
1. Sinyal default KAUSAL (mutation check: masa depan diubah, sinyal masa lalu
   tetap).
2. Data sintetis GAGAL gate produksi secara default (fail-closed).
3. File tata kelola wajib ada: CODEOWNERS, dependabot.yml.
4. Ekstra: sha256 jujur, static lookahead scanner mendeteksi pelanggaran,
   stress 2x biaya hanya mengubah biaya (bukan SL/TP distance), adapter
   bot.py tidak memutasi parameter historis.
"""

import hashlib
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from vibe_github_xauusd_architect import (
    XAUUSDConfig,
    compute_metrics,
    default_xauusd_signal_fn,
    evaluate_gate,
    generate_sample_xauusd,
    load_ohlc_csv,
    scan_static_lookahead,
    sha256_file,
    simulate_xauusd_trades,
    verify_causality,
)

ROOT = Path(__file__).resolve().parent.parent


def test_default_signal_is_causal():
    df = generate_sample_xauusd(n=400, seed=7)
    res = verify_causality(df, default_xauusd_signal_fn)
    assert res["passed"] is True, f"Causality violation: {res}"


def test_synthetic_data_fails_prod_gate_by_default():
    cfg = XAUUSDConfig(min_oos_trades=1, min_oos_expectancy_r=-10.0, max_mc_p95_dd_pct=99.0)
    gate = evaluate_gate(
        oos={"trades": 10, "expectancy_r": 0.5},
        mc={"max_dd_p95_pct": 5.0},
        causality={"passed": True},
        static_findings=[],
        cfg=cfg,
        data_source="SYNTHETIC",
        allow_synthetic_gate=False,
    )
    assert gate["passed"] is False
    assert any("sintetis" in r.lower() for r in gate["reasons"])


def test_insufficient_oos_sample_is_not_negative_edge():
    cfg = XAUUSDConfig(min_oos_trades=10, min_oos_expectancy_r=0.05, max_mc_p95_dd_pct=99.0)
    gate = evaluate_gate(
        oos={"trades": 2, "expectancy_r": -1.022},
        mc={"max_dd_p95_pct": 5.0},
        causality={"passed": True},
        static_findings=[],
        cfg=cfg,
        data_source="HISTORICAL_CSV:real.csv",
        allow_synthetic_gate=False,
    )
    assert gate["passed"] is False
    assert gate["status"] == "INSUFFICIENT_SAMPLE"
    assert any("bukan bukti edge negatif" in r for r in gate["reasons"])


def test_adequate_sample_negative_edge_still_fails():
    cfg = XAUUSDConfig(min_oos_trades=10, min_oos_expectancy_r=0.05, max_mc_p95_dd_pct=99.0)
    gate = evaluate_gate(
        oos={"trades": 25, "expectancy_r": -0.5},
        mc={"max_dd_p95_pct": 5.0},
        causality={"passed": True},
        static_findings=[],
        cfg=cfg,
        data_source="HISTORICAL_CSV:real.csv",
        allow_synthetic_gate=False,
    )
    assert gate["passed"] is False
    assert gate["status"] == "FAILED"
    assert any("OOS expectancy" in r for r in gate["reasons"])


def test_default_min_oos_trades_is_10():
    assert XAUUSDConfig().min_oos_trades == 10


def test_required_governance_files_exist():
    root = Path(__file__).resolve().parent.parent
    assert (root / ".github" / "CODEOWNERS").exists()
    assert (root / ".github" / "dependabot.yml").exists()


def test_sha256_file_matches_hashlib(tmp_path):
    p = tmp_path / "proof.bin"
    p.write_bytes(b"audit-contract-proof")
    assert sha256_file(p) == hashlib.sha256(b"audit-contract-proof").hexdigest()


def test_static_scanner_detects_planted_lookahead(tmp_path):
    bad = tmp_path / "planted_bad.py"
    bad.write_text("x = df.shift(-1)\n", encoding="utf-8")
    findings = scan_static_lookahead(tmp_path)
    assert any(f["file"] == "planted_bad.py" for f in findings)
    bad.unlink()


def test_repo_has_no_static_lookahead_findings():
    findings = scan_static_lookahead(ROOT)
    assert findings == [], f"lookahead ditemukan: {findings[:3]}"


def test_compute_metrics_empty_trades():
    import pandas as pd
    m = compute_metrics(pd.DataFrame(), 10_000.0)
    assert m["trades"] == 0 and m["expectancy_r"] == 0.0


def test_simulator_sl_first_conservative():
    idx = pd.date_range("2026-12-17", periods=5, freq="15min", tz="UTC")
    cfg = XAUUSDConfig(spread_points=0.0, slippage_points=0.0, allowed_utc_hours=tuple(range(24)))
    df = pd.DataFrame({
        "open": [100.0, 100.0, 100.0, 100.0, 100.0],
        "high": [100.5, 104.0, 100.5, 100.5, 100.5],
        "low": [99.5, 95.5, 100.5, 100.5, 100.5],
        "close": [100.0, 100.0, 100.0, 100.0, 100.0],
        "signal": ["LONG", "", "", "", ""],
        "sl_dist": [2.0, 0.0, 0.0, 0.0, 0.0],
        "tp_dist": [3.0, 0.0, 0.0, 0.0, 0.0],
    }, index=idx)
    trades = simulate_xauusd_trades(df, cfg)
    assert len(trades) == 1
    assert trades.iloc[0]["reason"] == "SL"          # SL & TP tersentuh bar sama -> SL dulu
    assert trades.iloc[0]["r_multiple"] == -1.0


def test_stress_2x_only_moves_costs_not_structure():
    idx = pd.date_range("2026-12-17", periods=6, freq="15min", tz="UTC")
    df = pd.DataFrame({
        "open": [100.0] * 6,
        "high": [101.0] * 6,
        "low": [99.0] * 6,
        "close": [100.0] * 6,
        "signal": ["LONG", "", "", "", "", ""],
        "sl_dist": [2.0, 0.0, 0.0, 0.0, 0.0, 0.0],
        "tp_dist": [3.0, 0.0, 0.0, 0.0, 0.0, 0.0],
    }, index=idx)
    cfg1 = XAUUSDConfig(spread_points=0.30, slippage_points=0.15, allowed_utc_hours=tuple(range(24)))
    cfg2 = XAUUSDConfig(spread_points=0.30, slippage_points=0.15, cost_stress_mult=2.0,
                        allowed_utc_hours=tuple(range(24)))
    t1 = simulate_xauusd_trades(df, cfg1).iloc[0]
    t2 = simulate_xauusd_trades(df, cfg2).iloc[0]
    assert t2["pnl_usd"] < t1["pnl_usd"]  # biaya 2x memperburuk hasil — wajib


def test_load_ohlc_csv_lowercase(tmp_path):
    idx = pd.date_range("2026-12-17", periods=8, freq="15min", tz="UTC")
    pd.DataFrame({
        "timestamp": idx.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5,
    }).to_csv(tmp_path / "ohlc.csv", index=False)
    df = load_ohlc_csv(tmp_path / "ohlc.csv")
    assert list(df.columns) == ["open", "high", "low", "close"]
    assert len(df) == 8


class _StubBot:
    TIMEFRAMES = {"SCALPING": {"sl_atr": 1.2, "tp_atr": (1.0, 2.0),
                               "htf_sec": 14400, "entry_sec": 900, "htf": "4h",
                               "max_hold_bars": 40,
                               "cooldown_same_min": 60, "cooldown_flip_min": 120},
                  "SWING": {"sl_atr": 2.2, "tp_atr": (2.2, 4.0),
                            "htf_sec": 14400, "entry_sec": 3600, "htf": "4h",
                            "max_hold_bars": 96,
                            "cooldown_same_min": 120, "cooldown_flip_min": 240}}
    GLOBAL = {"spread_pts": {"XAUUSD": 0.35}, "slippage_pts": {"XAUUSD": 0.15},
              "swing_lookback": 20}
    market_open_result = True
    scalping_session_result = True
    rollover_result = False
    weekend_result = False

    def compute_indicators(self, df):
        return df

    def extract_arrays(self, df):
        return {"Open": df["Open"]}

    def extract_causal_swings(self, df, lookback):
        return [], []

    def _to_epoch_sec(self, idx):
        return pd.Series([0.0] * len(idx))

    def precompute_signals_for_threshold(self, *args):
        n = len(args[6])
        return [("BUY", 5.0)] + [None] * (n - 1)

    def market_open(self, inst, now, mode=None):
        return self.market_open_result

    def scalping_session_ok(self, inst, now=None):
        return self.scalping_session_result

    def rollover_blackout(self, inst, now=None):
        return self.rollover_result

    def weekend_gap_blackout(self, inst, now=None):
        return self.weekend_result


def test_bot_adapter_wraps_without_param_mutation():
    import copy
    from vibe_github_xauusd_architect import make_bot_signal_fn
    b = _StubBot()
    snap_tf = copy.deepcopy(b.TIMEFRAMES)
    snap_gl = copy.deepcopy(b.GLOBAL)
    idx = pd.date_range("2026-12-17", periods=8, freq="15min", tz="UTC")
    df = pd.DataFrame({"open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0}, index=idx)
    out = make_bot_signal_fn(b, mode="SCALPING")(df)
    assert b.TIMEFRAMES == snap_tf and b.GLOBAL == snap_gl
    assert list(out.columns[-3:]) == ["signal", "sl_dist", "tp_dist"]
    assert out["signal"].iloc[0] == "LONG"
    assert out["sl_dist"].iloc[0] == pytest.approx(1.2 * 5.0)
    assert out["tp_dist"].iloc[0] == pytest.approx(2.0 * 5.0)


def test_session_parity_zeroes_signals_outside_bot_gates():
    from vibe_github_xauusd_architect import make_bot_signal_fn
    idx = pd.date_range("2026-12-17", periods=8, freq="15min", tz="UTC")
    df = pd.DataFrame({"open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0}, index=idx)
    b = _StubBot()
    assert make_bot_signal_fn(b, mode="SWING")(df)["signal"].iloc[0] == "LONG"
    b.market_open_result = False
    assert make_bot_signal_fn(b, mode="SWING")(df)["signal"].iloc[0] == ""
    b.market_open_result = True
    b.rollover_result = True
    assert make_bot_signal_fn(b, mode="SWING")(df)["signal"].iloc[0] == ""
    b.rollover_result = False
    b.weekend_result = True
    assert make_bot_signal_fn(b, mode="SWING")(df)["signal"].iloc[0] == ""
    b.weekend_result = False
    b.scalping_session_result = False
    assert make_bot_signal_fn(b, mode="SCALPING")(df)["signal"].iloc[0] == ""
    assert make_bot_signal_fn(b, mode="SCALPING", session_parity=False)(df)["signal"].iloc[0] == "LONG"


def test_bot_adapter_reads_htf_from_timeframes_not_hardcoded():
    from vibe_github_xauusd_architect import make_bot_signal_fn
    b = _StubBot()
    seen = []
    orig = b.compute_indicators
    def spy(df):
        seen.append(len(df))
        return orig(df)
    b.compute_indicators = spy
    idx = pd.date_range("2026-12-17", periods=48, freq="15min", tz="UTC")
    df = pd.DataFrame({"open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0}, index=idx)
    make_bot_signal_fn(b, mode="SWING")(df)
    assert len(seen) == 2 and min(seen) < len(df)  # 15m -> 4h resample memperkecil bar HTF


def test_wf_trades_ignores_empty_folds_and_counts_chronology():
    import pandas as pd
    from vibe_github_xauusd_architect import XAUUSDConfig, run_walk_forward_trades
    cfg = XAUUSDConfig()
    # 6 win + 2 loss tersebar kronologis -> 4 fold @2 trade
    rows = [{"pnl_usd": 100.0, "r_multiple": 1.0}] * 6 + [{"pnl_usd": -50.0, "r_multiple": -0.5}] * 2
    res = run_walk_forward_trades(pd.DataFrame(rows), cfg, n_folds=4)
    assert res["folds_count"] == 4 and res["folds_with_trades"] == 4
    assert res["summary"]["positive_folds_ratio"] == 0.75  # 3 fold all-win, 1 fold mixed
    assert res["summary"]["min_fold_expectancy_r"] < 0


def test_wf_trades_empty_and_single():
    import pandas as pd
    from vibe_github_xauusd_architect import XAUUSDConfig, run_walk_forward_trades
    cfg = XAUUSDConfig()
    assert run_walk_forward_trades(pd.DataFrame(), cfg)["folds_count"] == 0
    one = run_walk_forward_trades(pd.DataFrame([{"pnl_usd": 10.0, "r_multiple": 0.1}]), cfg, n_folds=4)
    assert one["folds_with_trades"] == 1 and one["summary"]["positive_folds_ratio"] == 1.0


def test_position_parity_enforces_open_and_cooldown():
    from vibe_github_xauusd_architect import make_bot_signal_fn
    b = _StubBot()
    # stub precompute: sinyal BUY di SEMUA bar (ATR 5.0) — tanpa paritas posisi
    # semua bar jadi sinyal; dengan paritas, hanya yang lolos max_hold+cooldown.
    b.precompute_signals_for_threshold = lambda *a: [("BUY", 5.0)] * len(a[6])
    idx = pd.date_range("2026-12-17", periods=48, freq="15min", tz="UTC")
    df = pd.DataFrame({"open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0}, index=idx)
    out = make_bot_signal_fn(b, mode="SCALPING")(df)
    n_par = int((out["signal"] == "LONG").sum())
    out_free = make_bot_signal_fn(b, mode="SCALPING", position_parity=False)(df)
    n_free = int((out_free["signal"] == "LONG").sum())
    assert n_free == len(df) - 1      # tanpa paritas: semua bar kecuali terakhir (tak ada bar entry i+1)
    assert 0 < n_par < n_free         # dengan paritas: posisi tidak bertumpuk
    kept = [i for i, s in enumerate(out["signal"]) if s == "LONG"]
    tf = b.TIMEFRAMES["SCALPING"]
    for a, c in zip(kept, kept[1:]):
        assert c - a >= tf["max_hold_bars"]  # tak ada sinyal saat posisi masih open


def test_archiver_merge_dedupe_sort_idempotent():
    import pandas as pd
    from data_archiver import COLUMNS, merge_history, prune_history
    old = pd.DataFrame([
        {"ts": "2026-12-17T00:00:00Z", "o": 1.0, "h": 2.0, "l": 0.5, "c": 1.5, "source": "yf_gc15m"},
        {"ts": "2026-12-17T00:15:00Z", "o": 1.5, "h": 2.5, "l": 1.0, "c": 2.0, "source": "yf_gc15m"},
    ])
    new = pd.DataFrame([
        {"ts": "2026-12-17T00:15:00Z", "o": 9.9, "h": 9.9, "l": 9.9, "c": 9.9, "source": "yf_gc15m"},  # dup: nilai lama menang
        {"ts": "2026-12-17T00:30:00Z", "o": 2.0, "h": 3.0, "l": 1.5, "c": 2.5, "source": "yf_gc15m"},
    ])
    m = merge_history(old, new)
    assert list(m["ts"]) == ["2026-12-17T00:00:00Z", "2026-12-17T00:15:00Z", "2026-12-17T00:30:00Z"]
    assert float(m.loc[m["ts"] == "2026-12-17T00:15:00Z", "c"].iloc[0]) == 2.0  # bukan 9.9
    assert list(m.columns) == COLUMNS
    m2 = merge_history(m, new)  # idempoten
    assert len(m2) == len(m)


def test_archiver_prune_old_rows():
    import pandas as pd
    from data_archiver import prune_history
    df = pd.DataFrame({"ts": ["2020-01-01T00:00:00Z", "2026-12-18T00:00:00Z"],
                       "o": [1.0, 1.0], "h": [1.0, 1.0], "l": [1.0, 1.0], "c": [1.0, 1.0],
                       "source": ["yf_gc15m"] * 2})
    pr = prune_history(df, days=800)
    assert list(pr["ts"]) == ["2026-12-18T00:00:00Z"]


def test_workflow_has_archiver_steps():
    import yaml
    src = (ROOT / ".github" / "workflows" / "bot_audit.yml").read_text(encoding="utf-8")
    assert "data_archiver.py" in src
    assert "data/xauusd_15m_history.csv" in src
    y = yaml.safe_load(src)
    assert "contents: write" in str(y) or y["permissions"]["contents"] == "write"


def test_persist_step_survives_subdir_files():
    """RN-067: persist durable-state gagal sejak file arsip masuk FILES —
    cp ke /tmp/durable-state/data/... tanpa mkdir dirname -> job audit exit 1
    dan arsip 15m tak pernah sampai ke state-data. Guard mkdir -p
    $(dirname) wajib ada di kedua sisi (copy + restore) kedua workflow."""
    for wf_name in ("bot_audit.yml", "signal_bot.yml"):
        src = (ROOT / ".github" / "workflows" / wf_name).read_text(encoding="utf-8")
        assert 'mkdir -p "/tmp/durable-state/$(dirname "$f")"' in src, (
            f"{wf_name}: guard mkdir dirname hilang di sisi copy")
        assert 'mkdir -p "$(dirname "$f")"' in src, (
            f"{wf_name}: guard mkdir dirname hilang di sisi restore")
    audit_src = (ROOT / ".github" / "workflows" / "bot_audit.yml").read_text(encoding="utf-8")
    assert 'data/xauusd_15m_history.csv' in audit_src


def test_persist_loop_logic_with_subdir(tmp_path):
    """Simulasi shell persist: file di subdir harus tersalin & dipulihkan
    tanpa error — regresi langsung bug cp /tmp/durable-state/data/."""
    import subprocess
    script = """
set -euo pipefail
FILES="a.db data/xauusd_15m_history.csv"
mkdir -p /tmp/ds-test-$$/data data
echo db > a.db
echo baris15m > data/xauusd_15m_history.csv
for f in $FILES; do [ -f "$f" ] && { mkdir -p "/tmp/ds-test-$$/$(dirname "$f")"; cp "$f" "/tmp/ds-test-$$/$f"; rm -f "$f"; }; done
rm -rf data
for f in $FILES; do [ -f "/tmp/ds-test-$$/$f" ] && { mkdir -p "$(dirname "$f")"; cp "/tmp/ds-test-$$/$f" "$f"; }; done
grep -q baris15m data/xauusd_15m_history.csv
grep -q db a.db
"""
    r = subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                       cwd=str(tmp_path))  # RN-068: cwd tmp agar repo tak tercemar file uji
    assert r.returncode == 0, f"loop persist gagal: {r.stderr}"


def test_archiver_tolerates_empty_existing_file(tmp_path):
    """RN-070: restore step dengan redirect `>` meninggalkan file KOSONG saat
    arsip belum ada di state-data -> read_csv EmptyDataError -> arsip gagal
    di SETIAP run (terbukti di run 50409499255). File kosong/korup wajib
    diperlakukan sebagai 'belum ada riwayat' dan arsip mulai segar."""
    import pandas as pd
    from unittest import mock
    from data_archiver import COLUMNS, update_history_file

    p = tmp_path / "xauusd_15m_history.csv"
    p.write_text("", encoding="utf-8")
    new = pd.DataFrame([
        {"ts": "2026-12-18T23:00:00Z", "o": 1.0, "h": 2.0, "l": 0.5, "c": 1.5,
         "source": "yf_gc15m"},
    ])
    with mock.patch("data_archiver.fetch_recent_15m", return_value=new):
        stats = update_history_file(path=p)
    assert stats["rows_before"] == 0 and stats["rows_after"] == 1
    got = pd.read_csv(p, dtype={"ts": str, "source": str})
    assert list(got.columns) == COLUMNS and len(got) == 1


def test_archiver_tolerates_corrupt_existing_file(tmp_path):
    import pandas as pd
    from unittest import mock
    from data_archiver import update_history_file

    p = tmp_path / "xauusd_15m_history.csv"
    p.write_text("kacau,bukan,kolom\n1,2\n", encoding="utf-8")
    new = pd.DataFrame([
        {"ts": "2026-12-18T23:00:00Z", "o": 1.0, "h": 2.0, "l": 0.5, "c": 1.5,
         "source": "yf_gc15m"},
    ])
    with mock.patch("data_archiver.fetch_recent_15m", return_value=new):
        stats = update_history_file(path=p)
    assert stats["rows_after"] == 1


def test_workflow_restore_does_not_redirect_before_existence_check():
    """RN-070: langkah restore arsip wajib cek keberadaan file di state-data
    (git cat-file -e) SEBELUM redirect — redirect `>` selalu membuat file
    (kosong) walau git show gagal."""
    src = (ROOT / ".github" / "workflows" / "bot_audit.yml").read_text(encoding="utf-8")
    assert 'git cat-file -e "origin/state-data:data/xauusd_15m_history.csv"' in src
    assert 'git show "origin/state-data:data/xauusd_15m_history.csv" > data/xauusd_15m_history.csv 2>/dev/null' not in src
