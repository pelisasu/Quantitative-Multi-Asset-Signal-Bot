#!/usr/bin/env python3
"""vibe_github_xauusd_architect — Gate runner & adapter sinyal bot.py (RN-051).

CATATAN JUJUR: "Bagian 3" dari handoff pemilik TIDAK ikut terpaste (terpotong).
Modul ini ditulis oleh Vibe mengikuti kontrak Bagian 0 (fail-closed):
  - hasil dari generate_sample_xauusd() SELALU bertanda data_source "SYNTHETIC"
    dan tidak boleh dipakai mengklaim strategi siap live;
  - adapter signal_fn HANYA membungkus fungsi & parameter historis bot.py apa
    adanya (threshold, sl_atr, tp_atr dari TIMEFRAMES) — tanpa mengubah nilai;
  - --strict-gate gagal (exit 2) bila gate tidak lulus; --allow-synthetic-gate
    hanya mengizinkan jalur SMOKE (bukan klaim live).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import pandas as pd

REPORTS = Path("reports")
LEDGER_PATH = REPORTS / "proof_ledger.json"
DATA_SOURCE = "SYNTHETIC"  # jangan diubah tanpa sumber data asli terverifikasi


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    h.update(p.read_bytes())
    return h.hexdigest()


def run_cmd(cmd: List[str], cwd: Optional[str] = None) -> Dict[str, Any]:
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=600)
    return {
        "command": " ".join(cmd),
        "exit_code": r.returncode,
        "stdout_tail": r.stdout[-2000:],
        "stderr_tail": r.stderr[-2000:],
    }


def generate_sample_xauusd(n: int, freq: str, base: float = 3650.0, seed: int = 7) -> pd.DataFrame:
    """SYNTHETIC OHLC — smoke test CI saja. BUKAN data pasar XAUUSD asli."""
    rnd = random.Random(seed)
    idx = pd.date_range("2026-01-01", periods=n, freq=freq, tz="UTC")
    rows, p = [], base
    for _ in range(n):
        o = p
        c = o + rnd.gauss(0, 1.5)
        h = max(o, c) + abs(rnd.gauss(0, 0.8))
        l = min(o, c) - abs(rnd.gauss(0, 0.8))
        rows.append({"Open": o, "High": h, "Low": l, "Close": c, "Volume": 10.0})
        p = c
    return pd.DataFrame(rows, index=idx)


def make_signal_fn(bot: Any, instrument: str = "XAUUSD", mode: str = "SCALPING",
                   threshold: Optional[int] = None) -> Callable[[Any, Any], List[Dict[str, Any]]]:
    """Adapter signal_fn: membungkus jalur sinyal bot.py TANPA mengubah
    parameter historis (threshold default & TIMEFRAMES sl_atr/tp_atr)."""
    tf = bot.TIMEFRAMES[mode]
    sl_atr = float(tf["sl_atr"])
    tp_mult = float(tf["tp_atr"][1])
    th = int(threshold) if threshold else 74
    spread = float(bot.GLOBAL["spread_pts"].get(instrument, 0.35))
    slip = float(bot.GLOBAL["slippage_pts"].get(instrument, 0.15))

    def signal_fn(df_htf: pd.DataFrame, df_ent: pd.DataFrame) -> List[Dict[str, Any]]:
        df_htf = bot.compute_indicators(df_htf)
        df_ent = bot.compute_indicators(df_ent)
        htf_a, ent_a = bot.extract_arrays(df_htf), bot.extract_arrays(df_ent)
        htf_sh, htf_sl = bot.extract_causal_swings(df_htf, lookback=int(bot.GLOBAL["swing_lookback"]))
        tfm = bot.TIMEFRAMES[mode]
        htf_close_ts = bot._to_epoch_sec(df_htf.index) + tfm["htf_sec"]
        ent_close_ts = bot._to_epoch_sec(df_ent.index) + tfm["entry_sec"]
        ent_dts = [ts.to_pydatetime() for ts in df_ent.index]
        sc = bot.precompute_signals_for_threshold(
            htf_a, htf_sh, htf_sl, htf_close_ts, ent_a, ent_close_ts, ent_dts,
            instrument, mode, th)
        out: List[Dict[str, Any]] = []
        n = len(ent_dts)
        for i, s in enumerate(sc):
            if s is None or i + 1 >= n:
                continue
            direction, atr = s
            atr = float(atr)
            if direction == "BUY":
                fill = float(ent_a["Open"][i + 1]) + spread / 2.0 + slip
                sl_p, tp_p = fill - sl_atr * atr, fill + tp_mult * atr
            else:
                fill = float(ent_a["Open"][i + 1]) - spread / 2.0 - slip
                sl_p, tp_p = fill + sl_atr * atr, fill - tp_mult * atr
            out.append({
                "data_source": DATA_SOURCE,
                "instrument": instrument, "mode": mode, "direction": direction,
                "bar_ts": ent_dts[i].strftime("%Y-%m-%dT%H:%M:%SZ"),
                "entry": round(fill, 4), "sl": round(sl_p, 4), "tp": round(tp_p, 4),
                "atr": round(atr, 4), "threshold": th,
                "sl_atr": sl_atr, "tp_mult": tp_mult,
            })
        return out

    return signal_fn


def structural_gate(signals: List[Dict[str, Any]], allow_synthetic: bool) -> Dict[str, Any]:
    """Gate struktural SMOKE: sinyal harus valid & koheren. BUKAN validasi live
    (itu butuh data asli + IS/OOS + WF + Monte Carlo penuh)."""
    reasons: List[str] = []
    if not signals:
        reasons.append("tidak ada sinyal dari adapter")
    for s in signals:
        e, sl, tp = s["entry"], s["sl"], s["tp"]
        if s["direction"] == "BUY" and not (sl < e < tp):
            reasons.append(f"BUY tidak koheren di {s['bar_ts']}")
        if s["direction"] == "SELL" and not (tp < e < sl):
            reasons.append(f"SELL tidak koheren di {s['bar_ts']}")
        if min(e, sl, tp) <= 0:
            reasons.append("harga non-positif")
    n = len(signals)
    metrics = {
        "data_source": DATA_SOURCE,
        "n_signals": n,
        "n_invalid": sum(1 for r in reasons if "koheren" in r or "non-positif" in r),
        "smoke_only": True,
        "live_ready_claim": "DILARANG — data SYNTHETIC & tanpa WF/MC penuh",
    }
    ok = (not reasons) and n > 0
    if DATA_SOURCE == "SYNTHETIC" and not allow_synthetic:
        reasons.append("data SYNTHETIC tanpa --allow-synthetic-gate")
    metrics["gate"] = "SMOKE_PASS" if ok and allow_synthetic else "FAIL"
    metrics["reasons"] = reasons[:20]
    return metrics


def main() -> int:
    ap = argparse.ArgumentParser(description="Anti-halusinasi gate & adapter smoke test")
    ap.add_argument("--strict-gate", action="store_true")
    ap.add_argument("--allow-synthetic-gate", action="store_true")
    ap.add_argument("--mode", default="SCALPING", choices=["SCALPING", "INTRADAY", "SWING"])
    args = ap.parse_args()
    REPORTS.mkdir(exist_ok=True)
    ledger: Dict[str, Any] = {"generated_utc": now_iso(), "data_source": DATA_SOURCE,
                              "notes": "Bagian 3/4/5 handoff NOT_PROVIDED — modul ditulis oleh Vibe sesuai kontrak Bagian 0.",
                              "steps": []}

    ledger["steps"].append({"step": "import bot.py", **run_cmd([sys.executable, "-c", "import bot; print(bot.BOT_VERSION)"])})

    import bot  # noqa: E402
    signal_fn = make_signal_fn(bot, mode=args.mode)
    df_htf = generate_sample_xauusd(600, "4h")
    df_ent = generate_sample_xauusd(3000, "15min")
    signals = signal_fn(df_htf, df_ent)
    metrics = structural_gate(signals, args.allow_synthetic_gate)
    ledger["gate_metrics"] = metrics

    (REPORTS / "signals_sample.json").write_text(json.dumps(signals[:50], indent=2))
    ledger["artifacts"] = {
        "signals_sample.json": sha256_file(REPORTS / "signals_sample.json"),
        "SKILL.md": sha256_file(Path(".vibe/skills/github-xauusd-architect/SKILL.md")),
        "vibe_github_xauusd_architect.py": sha256_file(Path(__file__)),
    }
    ledger["steps"].append({"step": "write_ledger", "exit_code": 0})
    LEDGER_PATH.write_text(json.dumps(ledger, indent=2))

    print(json.dumps(metrics, indent=2))
    if args.strict_gate and metrics["gate"] != "SMOKE_PASS":
        print("[strict-gate] GAGAL", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
