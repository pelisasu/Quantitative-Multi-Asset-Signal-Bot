from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Literal, Optional

import numpy as np
import pandas as pd

Side = Literal["LONG", "SHORT"]
SignalFn = Callable[[pd.DataFrame], pd.DataFrame]


@dataclass
class XAUUSDConfig:
    symbol: str = "XAUUSD"
    timeframe: str = "15m"
    spread_points: float = 0.30
    slippage_points: float = 0.15
    cost_stress_mult: float = 1.0
    commission_per_trade: float = 0.0
    risk_per_trade_usd: float = 100.0
    initial_equity_usd: float = 10_000.0
    is_ratio: float = 0.70
    max_holding_bars: int = 24
    allowed_utc_hours: tuple[int, ...] = tuple(range(7, 22))
    wf_train_bars: int = 240
    wf_test_bars: int = 80
    wf_step_bars: int = 80
    wf_anchored: bool = False
    mc_simulations: int = 1000
    mc_seed: int = 42
    mc_bootstrap: bool = False
    mc_ruin_dd_pct: float = 25.0
    min_oos_trades: int = 10
    min_oos_expectancy_r: float = 0.05
    max_mc_p95_dd_pct: float = 18.0
    require_historical_for_prod_gate: bool = True


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _probe_cli(cmd: list[str], cwd: Path) -> dict:
    try:
        proc = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, timeout=15)
        return {
            "status": "AVAILABLE" if proc.returncode == 0 else "UNAVAILABLE",
            "exit_code": proc.returncode,
            "stdout_tail": "\n".join(proc.stdout.splitlines()[-10:]),
            "stderr_tail": "\n".join(proc.stderr.splitlines()[-10:]),
        }
    except FileNotFoundError:
        return {"status": "UNKNOWN_NO_CLI", "exit_code": 127, "stdout_tail": "", "stderr_tail": "cli not found"}
    except Exception as exc:
        return {"status": "ERROR", "exit_code": -1, "stdout_tail": "", "stderr_tail": str(exc)}


def inspect_github_facilities(repo_root: Path) -> dict:
    gh_dir = repo_root / ".github"
    wf_dir = gh_dir / "workflows"
    workflows = sorted(
        [p.name for p in wf_dir.glob("*.yml")] + [p.name for p in wf_dir.glob("*.yaml")]
    ) if wf_dir.exists() else []
    wf_text = "\n".join(p.read_text(encoding="utf-8", errors="ignore") for p in wf_dir.glob("*.*")) if wf_dir.exists() else ""
    bot_candidates = sorted(
        [str(p.relative_to(repo_root)) for p in repo_root.glob("*.py") if "bot" in p.name.lower() or "scanner" in p.name.lower()]
    )

    file_checks = {
        "bot_candidates": bot_candidates,
        "workflows": workflows,
        "matrix": "matrix:" in wf_text,
        "concurrency": "concurrency:" in wf_text,
        "artifacts": "upload-artifact" in wf_text,
        "environments": "environment:" in wf_text,
        "dependabot": (gh_dir / "dependabot.yml").exists(),
        "codeowners": (gh_dir / "CODEOWNERS").exists() or (repo_root / "CODEOWNERS").exists(),
        "gitignore": (repo_root / ".gitignore").exists(),
        "vibe_skill": (repo_root / ".vibe" / "skills" / "github-xauusd-architect" / "SKILL.md").exists(),
        "contract_tests": (repo_root / "tests" / "test_audit_contract.py").exists(),
    }
    cli_probes = {
        "git_remote": _probe_cli(["git", "remote", "-v"], repo_root),
        "gh_auth": _probe_cli(["gh", "auth", "status"], repo_root),
    }
    return {"repo_root": str(repo_root.resolve()), "file_checks": file_checks, "cli_probes": cli_probes}


def scan_static_lookahead(repo_root: Path) -> list[dict]:
    # "xau-paper" dikecualikan dengan sengaja: skrip riset memakai shift(-n)
    # untuk MEMBANGUN label forward-return (tujuan riset, bukan fitur live).
    # Bot live (bot.py, compare_bot.py, dll.) tetap dipindai penuh.
    excluded = {".venv", "venv", ".git", "__pycache__", "tests", "node_modules", "xau-paper"}
    patterns = [
        (r"\.shift\(\s*-\d+", "shift(-n) membaca masa depan"),
        (r"\.bfill\(", "bfill() mengisi masa lalu dari masa depan"),
        (r"center\s*=\s*True", "rolling(center=True) memakai window masa depan"),
    ]
    findings: list[dict] = []
    this_file = Path(__file__).resolve()
    for path in sorted(repo_root.rglob("*.py")):
        if any(part in excluded for part in path.parts) or path.resolve() == this_file:
            continue
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
        for i, line in enumerate(lines, start=1):
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            for pat, desc in patterns:
                if re.search(pat, line):
                    findings.append({"file": str(path.relative_to(repo_root)), "line": i, "snippet": s[:200], "reason": desc})
    return findings


def default_xauusd_signal_fn(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    prev_close = out["close"].shift(1)
    tr = pd.concat([
        out["high"] - out["low"],
        (out["high"] - prev_close).abs(),
        (out["low"] - prev_close).abs(),
    ], axis=1).max(axis=1)
    atr = tr.rolling(14, min_periods=14).mean().ffill()
    ema_fast = out["close"].ewm(span=13, adjust=False).mean()
    ema_slow = out["close"].ewm(span=34, adjust=False).mean()
    up = (ema_fast.shift(1) <= ema_slow.shift(1)) & (ema_fast > ema_slow)
    dn = (ema_fast.shift(1) >= ema_slow.shift(1)) & (ema_fast < ema_slow)
    warmup = atr.isna()
    out["signal"] = np.where(warmup, "", np.where(up, "LONG", np.where(dn, "SHORT", "")))
    out["sl_dist"] = (atr * 1.5).clip(lower=2.0)
    out["tp_dist"] = (atr * 3.0).clip(lower=4.0)
    return out


def make_bot_signal_fn(bot: Any = None, instrument: str = "XAUUSD", mode: str = "SCALPING",
                       threshold: Optional[int] = None,
                       session_parity: bool = True,
                       position_parity: bool = True) -> SignalFn:
    """Adapter (langkah 4 handoff): bungkus jalur sinyal & SL/TP bot.py apa
    adanya menjadi SignalFn (df -> df dengan kolom signal/sl_dist/tp_dist)
    TANPA mengubah parameter historis (threshold default & TIMEFRAMES).
    Sinyal di bar i dieksekusi di open bar i+1 — semantik yang sama dengan
    simulator di bawah; SL/TP = TIMEFRAMES sl_atr/tp_atr × ATR per bar.
    session_parity=True (RN-054): sinyal di-nol-kan di luar gerbang waktu
    milik bot.py sendiri (market_open, scalping_session_ok, rollover_blackout,
    weekend_gap_blackout) — semua fungsi murni timestamp, tetap kausal.
    position_parity=True (RN-056): tiruan cooldown live — 1 posisi per
    inst+mode (sinyal baru diabaikan selama max_hold_bars dari sinyal
    terakhir yang DISIMPAN) + cooldown_same/flip_min antar sinyal."""
    if bot is None:
        import bot as bot  # noqa: F811
    tf = bot.TIMEFRAMES[mode]
    sl_atr = float(tf["sl_atr"])
    tp_mult = float(tf["tp_atr"][1])
    th = int(threshold) if threshold else 74
    spread = float(bot.GLOBAL["spread_pts"].get(instrument, 0.35))
    slip = float(bot.GLOBAL["slippage_pts"].get(instrument, 0.15))
    tfm = bot.TIMEFRAMES[mode]
    htf_rule = tfm["htf"]

    def _time_gates_ok(dt_close) -> bool:
        if not session_parity:
            return True
        if not bot.market_open(instrument, dt_close, mode=mode):
            return False
        if mode == "SCALPING" and not bot.scalping_session_ok(instrument, dt_close):
            return False
        if bot.rollover_blackout(instrument, dt_close):
            return False
        if bot.weekend_gap_blackout(instrument, dt_close):
            return False
        return True

    def signal_fn(df: pd.DataFrame) -> pd.DataFrame:
        ent = df.rename(columns={c: c.capitalize() for c in df.columns})
        ent = ent[["Open", "High", "Low", "Close"]].astype(float).copy()
        if "Volume" not in ent.columns:
            ent["Volume"] = 0.0
        agg = {"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}
        htf = ent.resample(htf_rule, label="right", closed="right").agg(agg).dropna()
        df_htf = bot.compute_indicators(htf)
        df_ent = bot.compute_indicators(ent)
        htf_a, ent_a = bot.extract_arrays(df_htf), bot.extract_arrays(df_ent)
        htf_sh, htf_sl = bot.extract_causal_swings(df_htf, lookback=int(bot.GLOBAL["swing_lookback"]))
        htf_close_ts = bot._to_epoch_sec(df_htf.index) + tfm["htf_sec"]
        ent_close_ts = bot._to_epoch_sec(df_ent.index) + tfm["entry_sec"]
        ent_dts = [ts.to_pydatetime() for ts in df_ent.index]
        sc = bot.precompute_signals_for_threshold(
            htf_a, htf_sh, htf_sl, htf_close_ts, ent_a, ent_close_ts, ent_dts,
            instrument, mode, th)
        out = df.copy()
        sig = [""] * len(out)
        sl_dist = [0.0] * len(out)
        tp_dist = [0.0] * len(out)
        n = len(ent_dts)
        sec_per_bar = float(tfm["entry_sec"])
        cd_same_bars = float(tfm["cooldown_same_min"]) * 60.0 / sec_per_bar
        cd_flip_bars = float(tfm["cooldown_flip_min"]) * 60.0 / sec_per_bar
        last_idx = -10 ** 9
        last_dir: Optional[str] = None
        for i, s in enumerate(sc):
            if s is None or i + 1 >= n:
                continue
            direction, atr = s
            atr = float(atr)
            # Sinyal diketahui di close bar i (bot mengeksekusi di open bar
            # i+1 — sama dengan semantik simulator: signal[i] -> open[i+1]).
            # Gerbang waktu bot dievaluasi di close bar i, seperti run_live.
            dt_close = ent_dts[i] + pd.Timedelta(seconds=int(tfm["entry_sec"]))
            if not _time_gates_ok(dt_close):
                continue
            if position_parity:
                if i - last_idx < int(tfm["max_hold_bars"]):
                    continue  # posisi sebelumnya masih "OPEN" (bot: reject 'open')
                if last_idx >= 0:
                    gap_bars = (ent_dts[i] - ent_dts[last_idx]).total_seconds() / sec_per_bar
                    need = cd_same_bars if (last_dir is None or direction == last_dir) else cd_flip_bars
                    if gap_bars < need:
                        continue  # bot: reject 'cooldown_age'
            sig[i] = "LONG" if direction == "BUY" else "SHORT"
            sl_dist[i] = sl_atr * atr
            tp_dist[i] = tp_mult * atr
            last_idx = i
            last_dir = direction
        out["signal"] = sig
        out["sl_dist"] = sl_dist
        out["tp_dist"] = tp_dist
        return out

    return signal_fn


def verify_causality(df: pd.DataFrame, signal_fn: SignalFn) -> dict:
    base = signal_fn(df.copy())
    n = len(df)
    violations = []
    for cut in [int(n * 0.45), int(n * 0.75)]:
        if not (20 < cut < n - 5):
            continue
        mut = df.copy()
        cols = [c for c in ("open", "high", "low", "close") if c in mut.columns]
        mut.iloc[cut:, mut.columns.get_indexer(cols)] *= 1.25
        out_mut = signal_fn(mut)
        diff = base["signal"].iloc[:cut].fillna("") != out_mut["signal"].iloc[:cut].fillna("")
        if diff.any():
            violations.append({"cutoff": cut, "changed_rows": int(diff.sum())})
    return {"passed": len(violations) == 0, "violations": violations}


def load_ohlc_csv(csv_path: Path) -> pd.DataFrame:
    df = pd.read_csv(csv_path)
    required = {"open", "high", "low", "close"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"CSV kehilangan kolom wajib: {sorted(missing)}")
    time_col = next((c for c in ("timestamp", "time", "datetime", "date") if c in df.columns), None)
    if time_col:
        idx = pd.to_datetime(df[time_col], utc=True, errors="coerce")
        df = df.assign(_idx=idx).dropna(subset=["_idx"]).set_index("_idx").sort_index()
    return df[["open", "high", "low", "close"]].astype(float)


def generate_sample_xauusd(n: int = 1200, seed: int = 42) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2026-01-01", periods=n, freq="15min", tz="UTC")
    rets = rng.normal(0.00015, 0.0025, size=n)
    close = 2700.0 * np.cumprod(1.0 + rets)
    high = close + rng.uniform(0.6, 3.8, size=n)
    low = close - rng.uniform(0.6, 3.8, size=n)
    open_ = np.roll(close, 1)
    open_[0] = close[0]
    return pd.DataFrame({"open": open_, "high": high, "low": low, "close": close}, index=idx)


def simulate_xauusd_trades(df: pd.DataFrame, cfg: XAUUSDConfig) -> pd.DataFrame:
    records: list[dict] = []
    n = len(df)
    mult = cfg.cost_stress_mult
    entry_cost = ((cfg.spread_points / 2.0) + cfg.slippage_points) * mult
    exit_cost = ((cfg.spread_points / 2.0) + cfg.slippage_points) * mult
    has_tz = hasattr(df.index, "hour")

    for i in range(n - 2):
        side = str(df["signal"].iloc[i]) if "signal" in df.columns else ""
        if side not in ("LONG", "SHORT"):
            continue
        if has_tz and int(df.index[i].hour) not in cfg.allowed_utc_hours:
            continue
        entry_bar = i + 1
        raw_entry = float(df["open"].iloc[entry_bar])
        sl_dist = float(df["sl_dist"].iloc[i])
        tp_dist = float(df["tp_dist"].iloc[i])
        if not (np.isfinite(sl_dist) and np.isfinite(tp_dist)) or sl_dist <= 0 or tp_dist <= 0:
            continue

        if side == "LONG":
            entry_price, sl_price, tp_price = raw_entry + entry_cost, raw_entry + entry_cost - sl_dist, raw_entry + entry_cost + tp_dist
        else:
            entry_price, sl_price, tp_price = raw_entry - entry_cost, raw_entry - entry_cost + sl_dist, raw_entry - entry_cost - tp_dist

        exit_bar = min(entry_bar + cfg.max_holding_bars, n - 1)
        raw_exit = float(df["close"].iloc[exit_bar])
        exit_price = (raw_exit - exit_cost) if side == "LONG" else (raw_exit + exit_cost)
        reason = "TIME_EXIT"

        for j in range(entry_bar, exit_bar + 1):
            hi, lo = float(df["high"].iloc[j]), float(df["low"].iloc[j])
            if side == "LONG":
                if lo <= sl_price:
                    exit_price, reason, exit_bar = sl_price - exit_cost, "SL", j
                    break
                if hi >= tp_price:
                    exit_price, reason, exit_bar = tp_price - exit_cost, "TP", j
                    break
            else:
                if hi >= sl_price:
                    exit_price, reason, exit_bar = sl_price + exit_cost, "SL", j
                    break
                if lo <= tp_price:
                    exit_price, reason, exit_bar = tp_price + exit_cost, "TP", j
                    break

        pnl_pts = (exit_price - entry_price) if side == "LONG" else (entry_price - exit_price)
        r_mult = (pnl_pts / sl_dist) - ((cfg.commission_per_trade * mult) / cfg.risk_per_trade_usd)
        records.append({
            "time": str(df.index[i]),
            "side": side,
            "reason": reason,
            "r_multiple": r_mult,
            "pnl_usd": r_mult * cfg.risk_per_trade_usd,
        })
    return pd.DataFrame(records)


def compute_metrics(trades: pd.DataFrame, initial_equity: float) -> dict:
    if trades.empty:
        return {"trades": 0, "win_rate": 0.0, "profit_factor": 0.0, "expectancy_r": 0.0, "max_drawdown_pct": 0.0, "net_pnl_usd": 0.0}
    wins = trades[trades["pnl_usd"] > 0]["pnl_usd"]
    losses = trades[trades["pnl_usd"] < 0]["pnl_usd"]
    gp = float(wins.sum()) if not wins.empty else 0.0
    gl = abs(float(losses.sum())) if not losses.empty else 0.0
    pf = float(gp / gl) if gl > 0 else 999.0
    eq = initial_equity + trades["pnl_usd"].cumsum()
    peak = eq.cummax()
    dd = ((peak - eq) / peak.replace(0, np.nan)) * 100.0
    return {
        "trades": int(len(trades)),
        "win_rate": round(float(len(wins) / len(trades) * 100.0), 2),
        "profit_factor": round(pf, 2) if np.isfinite(pf) else 999.0,
        "expectancy_r": round(float(trades["r_multiple"].mean()), 3),
        "max_drawdown_pct": round(float(dd.max()) if not dd.empty else 0.0, 2),
        "net_pnl_usd": round(float(trades["pnl_usd"].sum()), 2),
    }


def run_walk_forward(df: pd.DataFrame, cfg: XAUUSDConfig) -> dict:
    folds = []
    start_tr, end_tr, fold = 0, cfg.wf_train_bars, 0
    while end_tr + cfg.wf_test_bars <= len(df):
        tr = simulate_xauusd_trades(df.iloc[start_tr:end_tr], cfg)
        te = simulate_xauusd_trades(df.iloc[end_tr : end_tr + cfg.wf_test_bars], cfg)
        fold += 1
        folds.append({"fold": fold, "train": compute_metrics(tr, cfg.initial_equity_usd), "test": compute_metrics(te, cfg.initial_equity_usd)})
        end_tr += cfg.wf_step_bars
        if not cfg.wf_anchored:
            start_tr += cfg.wf_step_bars
    if not folds:
        return {"folds_count": 0, "summary": {}}
    exps = [f["test"]["expectancy_r"] for f in folds]
    return {"folds_count": len(folds), "summary": {"positive_folds_ratio": round(sum(1 for x in exps if x > 0) / len(folds), 2), "avg_test_expectancy_r": round(float(np.mean(exps)), 3)}}


def run_walk_forward_trades(trades: pd.DataFrame, cfg: XAUUSDConfig, n_folds: int = 8) -> dict:
    """WF berbasis TRADE (RN-055): sinyal bot fix (tanpa re-optimisasi), jadi
    WF di sini = uji STABILITAS kronologis. Trade dibagi rata per fold waktu;
    fold tanpa trade tidak dihitung sebagai 'gagal' (beda dengan WF berbasis
    bar yang menghukum sinyal jarang dengan fold kosong)."""
    if trades.empty:
        return {"folds_count": 0, "folds_with_trades": 0, "folds": [], "summary": {}}
    t = trades.reset_index(drop=True)
    size = max(1, int(np.ceil(len(t) / n_folds)))
    folds = []
    for i in range(0, len(t), size):
        chunk = t.iloc[i:i + size]
        if chunk.empty:
            continue
        m = compute_metrics(chunk, cfg.initial_equity_usd)
        folds.append({
            "fold": len(folds) + 1,
            "trades": m["trades"],
            "expectancy_r": m["expectancy_r"],
            "profit_factor": m["profit_factor"],
            "win_rate": m["win_rate"],
        })
    with_trades = [f for f in folds if f["trades"] > 0]
    exps = [f["expectancy_r"] for f in with_trades]
    return {
        "folds_count": len(folds),
        "folds_with_trades": len(with_trades),
        "folds": folds,
        "summary": {
            "positive_folds_ratio": round(sum(1 for e in exps if e > 0) / len(exps), 2) if exps else 0.0,
            "avg_expectancy_r": round(float(np.mean(exps)), 3) if exps else 0.0,
            "min_fold_expectancy_r": round(float(np.min(exps)), 3) if exps else 0.0,
        },
    }


def run_monte_carlo(trades: pd.DataFrame, cfg: XAUUSDConfig) -> dict:
    if trades.empty:
        return {"max_dd_median_pct": 0.0, "max_dd_p95_pct": 0.0, "max_dd_p99_pct": 0.0, "ruin_probability_pct": 0.0}
    pnl = trades["pnl_usd"].to_numpy(dtype=float)
    rng = np.random.default_rng(cfg.mc_seed)
    dds = np.empty(cfg.mc_simulations, dtype=float)
    ruins = 0
    for i in range(cfg.mc_simulations):
        sample = rng.choice(pnl, size=len(pnl), replace=True) if cfg.mc_bootstrap else rng.permutation(pnl)
        eq = np.concatenate(([cfg.initial_equity_usd], cfg.initial_equity_usd + np.cumsum(sample)))
        peak = np.maximum.accumulate(eq)
        dd = float(np.max(np.where(peak > 0, (peak - eq) / peak * 100.0, 0.0)))
        dds[i] = dd
        if dd >= cfg.mc_ruin_dd_pct:
            ruins += 1
    return {
        "simulations": cfg.mc_simulations,
        "max_dd_median_pct": round(float(np.percentile(dds, 50)), 2),
        "max_dd_p95_pct": round(float(np.percentile(dds, 95)), 2),
        "max_dd_p99_pct": round(float(np.percentile(dds, 99)), 2),
        "ruin_probability_pct": round(ruins / cfg.mc_simulations * 100.0, 2),
    }


def evaluate_gate(oos: dict, mc: dict, causality: dict, static_findings: list[dict], cfg: XAUUSDConfig, data_source: str, allow_synthetic_gate: bool) -> dict:
    # RN-081: gate jujur secara statistik. Ekspektasi dari < min_oos_trades
    # trade adalah noise (kasus nyata: 2 trade OOS diberi status FAILED).
    # Sampel tipis = INSUFFICIENT_SAMPLE (passed tetap False — tidak pernah
    # hijau dari sampel tipis), bukan bukti edge negatif.
    reasons = []
    sample_short = oos["trades"] < cfg.min_oos_trades
    if data_source == "SYNTHETIC" and cfg.require_historical_for_prod_gate and not allow_synthetic_gate:
        reasons.append("Data sintetis dilarang lulus gate produksi")
    if static_findings:
        reasons.append(f"Static lookahead findings: {len(static_findings)}")
    if not causality.get("passed", False):
        reasons.append("Causality check gagal")
    if sample_short:
        reasons.append(
            f"Sampel OOS kurang: {oos['trades']} trade < min {cfg.min_oos_trades} — "
            f"ekspektasi {oos['expectancy_r']:.3f}R tidak dapat dinilai (bukan bukti edge negatif)"
        )
    else:
        if oos["expectancy_r"] <= cfg.min_oos_expectancy_r:
            reasons.append(f"OOS expectancy {oos['expectancy_r']:.3f}R <= {cfg.min_oos_expectancy_r:.3f}R")
        if mc["max_dd_p95_pct"] > cfg.max_mc_p95_dd_pct:
            reasons.append(f"MC P95 DD {mc['max_dd_p95_pct']:.2f}% > {cfg.max_mc_p95_dd_pct:.2f}%")
    if not reasons:
        status = "PASSED_SYNTHETIC_SMOKE" if data_source == "SYNTHETIC" else "PASSED"
    elif sample_short and len(reasons) == 1:
        status = "INSUFFICIENT_SAMPLE"
    else:
        status = "FAILED"
    return {"passed": len(reasons) == 0, "status": status, "reasons": reasons}


def append_proof_ledger(ledger_path: Path, entry: dict) -> None:
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(ledger_path.read_text(encoding="utf-8")) if ledger_path.exists() else {"entries": []}
    if "entries" not in data:
        # Migrasi ledger skema lama (RN-051): isi lama disimpan utuh di "legacy".
        legacy = dict(data)
        data.clear()
        data["legacy"] = legacy
        data["entries"] = []
    data["entries"].append(entry)
    ledger_path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def send_telegram_summary(results: list[dict], token: str, chat_id: str) -> None:
    lines = ["<b>Vibe XAUUSD Multi-TF Audit</b>"]
    for r in results:
        gate, oos, mc = r["quality_gate"], r["out_of_sample"], r["monte_carlo"]
        lines.append(f"TF <b>{r['config']['timeframe']}</b> [{r['data_source']}]: {gate['status']} | OOS {oos['trades']}tr {oos['expectancy_r']:.3f}R | P95 {mc['max_dd_p95_pct']:.2f}%")
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=urllib.parse.urlencode({"chat_id": chat_id, "text": "\n".join(lines), "parse_mode": "HTML"}).encode(),
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20):
        pass


def run_architect_audit(df: pd.DataFrame, cfg: XAUUSDConfig, data_source: str, allow_synthetic_gate: bool, signal_fn: SignalFn = default_xauusd_signal_fn, repo_root: Path | None = None) -> dict:
    root = repo_root or Path.cwd()
    gh_audit = inspect_github_facilities(root)
    static_findings = scan_static_lookahead(root)
    causality = verify_causality(df, signal_fn)
    signaled = signal_fn(df.copy())
    split = int(len(signaled) * cfg.is_ratio)
    is_tr = simulate_xauusd_trades(signaled.iloc[:split], cfg)
    oos_tr = simulate_xauusd_trades(signaled.iloc[split:], cfg)
    all_tr = pd.concat([is_tr, oos_tr], ignore_index=True)

    stress_cfg = XAUUSDConfig(**{**asdict(cfg), "cost_stress_mult": cfg.cost_stress_mult * 2.0})
    stress_oos_tr = simulate_xauusd_trades(signaled.iloc[split:], stress_cfg)

    is_m = compute_metrics(is_tr, cfg.initial_equity_usd)
    oos_m = compute_metrics(oos_tr, cfg.initial_equity_usd)
    stress_oos_m = compute_metrics(stress_oos_tr, cfg.initial_equity_usd)
    all_m = compute_metrics(all_tr, cfg.initial_equity_usd)
    wf = run_walk_forward(signaled, cfg)
    wf_trades = run_walk_forward_trades(all_tr, cfg)
    mc = run_monte_carlo(all_tr, cfg)
    gate = evaluate_gate(oos_m, mc, causality, static_findings, cfg, data_source, allow_synthetic_gate)
    sample_flag = "PRELIMINER" if oos_m["trades"] < 30 else "SUFFICIENT_SAMPLE"

    return {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "data_source": data_source,
        "sample_adequacy": sample_flag,
        "bars_count": int(len(df)),
        "config": asdict(cfg),
        "github_facilities": gh_audit,
        "static_lookahead_findings": static_findings,
        "causality": causality,
        "overall": all_m,
        "in_sample": is_m,
        "out_of_sample": oos_m,
        "stress_2x_out_of_sample": stress_oos_m,
        "walk_forward": wf,
        "walk_forward_trades": wf_trades,
        "monte_carlo": mc,
        "quality_gate": gate,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-root", default=".")
    parser.add_argument("--timeframe", default="15m")
    parser.add_argument("--data-csv", default="")
    parser.add_argument("--allow-synthetic-gate", action="store_true")
    parser.add_argument("--spread", type=float, default=0.30)
    parser.add_argument("--slippage", type=float, default=0.15)
    parser.add_argument("--cost-stress-mult", type=float, default=1.0)
    parser.add_argument("--min-oos-exp", type=float, default=0.05)
    parser.add_argument("--min-oos-trades", type=int, default=10)
    parser.add_argument("--max-mc-p95-dd", type=float, default=18.0)
    parser.add_argument("--output", default="reports/vibe_xauusd_audit.json")
    parser.add_argument("--ledger", default="reports/proof_ledger.json")
    parser.add_argument("--reports-glob", default="")
    parser.add_argument("--notify-summary", action="store_true")
    parser.add_argument("--telegram-token", default="")
    parser.add_argument("--telegram-chat-id", default="")
    parser.add_argument("--strict-gate", action="store_true")
    args = parser.parse_args()

    if args.notify_summary:
        files = sorted(Path(".").glob(args.reports_glob or "reports/audit_*.json"))
        results = [json.loads(p.read_text(encoding="utf-8")) for p in files]
        if results and args.telegram_token and args.telegram_chat_id:
            send_telegram_summary(results, args.telegram_token, args.telegram_chat_id)
        return

    if args.data_csv:
        csv_path = Path(args.data_csv)
        df = load_ohlc_csv(csv_path)
        data_source = f"HISTORICAL_CSV:{csv_path}"
    else:
        df = generate_sample_xauusd()
        data_source = "SYNTHETIC"

    cfg = XAUUSDConfig(
        timeframe=args.timeframe,
        spread_points=args.spread,
        slippage_points=args.slippage,
        cost_stress_mult=args.cost_stress_mult,
        min_oos_expectancy_r=args.min_oos_exp,
        min_oos_trades=args.min_oos_trades,
        max_mc_p95_dd_pct=args.max_mc_p95_dd,
    )
    payload = run_architect_audit(df=df, cfg=cfg, data_source=data_source, allow_synthetic_gate=args.allow_synthetic_gate, repo_root=Path(args.repo_root))
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    exit_code = 1 if (args.strict_gate and not payload["quality_gate"]["passed"]) else 0
    append_proof_ledger(Path(args.ledger), {
        "timestamp_utc": payload["generated_at_utc"],
        "timeframe": args.timeframe,
        "cost_stress_mult": args.cost_stress_mult,
        "data_source": data_source,
        "output_file": str(out),
        "output_sha256": sha256_file(out),
        "gate_status": payload["quality_gate"]["status"],
        "exit_code": exit_code,
    })
    print(json.dumps({"data_source": data_source, "quality_gate": payload["quality_gate"], "ledger_file": args.ledger}, indent=2))
    if exit_code != 0:
        raise SystemExit(exit_code)


if __name__ == "__main__":
    main()
