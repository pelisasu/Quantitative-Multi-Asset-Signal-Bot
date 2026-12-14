#!/usr/bin/env python3
"""FASE 4 — Backtest head-to-head 3 gaya XAUUSD pada data ASLI (Dukascopy).

Disiplin validasi:
- Split: In-Sample 60% → Walk-Forward 20% → OOS BUTA 20% terakhir (1×, tanpa ubah parameter).
- Sensitivity/plateau check grid kecil di IS+WF.
- Scalping: Cost Stress Test 1.0x/1.5x/2.0x (spread+slippage).
- Swing: modal $1.000 → mode Strict 1% (hitung penolakan min-lot) + Modal Minimum (P95 SL).
- Monte Carlo 1.000 iterasi + rezim Bull/Bear/Sideways.
- Semua angka dari eksekusi nyata → reports/BACKTEST_COMPARISON_3_STYLES.md + stdout.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from research.backtest_engine import (  # noqa: E402
    CostModel,
    classify_regime,
    compute_metrics,
    monte_carlo_dd,
    run_backtest,
)
from strategy import intraday_h1, scalping_m5, swing_h4  # noqa: E402
from strategy.common import atr, min_capital_for  # noqa: E402

DATA = ROOT / "data"
REPORTS = ROOT / "reports"

STYLES = {
    "SCALPING": dict(mod=scalping_m5, tf="m5", rule_hours=5 / 60, params={},
                     trailing=0.0, d1_regime_map=None),
    "INTRADAY": dict(mod=intraday_h1, tf="m15", rule_hours=15 / 60, params={},
                     trailing=0.0, d1_regime_map=None),
    "SWING": dict(mod=swing_h4, tf="h4", rule_hours=4.0, params={},
                  trailing=3.0, d1_regime_map=True),
}


def load(tf: str) -> pd.DataFrame:
    f = DATA / f"xauusd_{tf}.parquet"
    if not f.exists():
        raise FileNotFoundError(f"{f} tidak ada — jalankan research/fetch_data.py dulu.")
    return pd.read_parquet(f)


def split(df: pd.DataFrame):
    n = len(df)
    return (df.iloc[: int(n * 0.6)].reset_index(drop=True),
            df.iloc[int(n * 0.6): int(n * 0.8)].reset_index(drop=True),
            df.iloc[int(n * 0.8):].reset_index(drop=True))


def run_style(name: str, cfg: dict, df: pd.DataFrame, d1_reg: pd.Series | None,
              cost: CostModel | None = None, params: dict | None = None):
    cfg = {**cfg, "params": {**cfg["params"], **(params or {})}}
    df = df.copy()
    sig = cfg["mod"].generate_signals(df, cfg["params"])
    a = atr(df, 14)
    minlog = []  # catat jarak SL semua sinyal yang ditolak min-lot (audit v4: semua gaya)
    res = run_backtest(df, sig, style=name.lower(), cost=cost or CostModel(),
                       trailing_atr=cfg["trailing"], atr_series=a, min_capital_log=minlog)
    m = compute_metrics(res, bars=len(df), rule_hours=cfg["rule_hours"])
    # rezim per trade
    reg_stat = {}
    if d1_reg is not None and res.trades:
        # audit v4: peta dict tanggal -> rezim (reindex union menghasilkan index
        # duplikat sehingga .get() mengembalikan Series — bug ditemukan eksekusi nyata)
        reg_map = {pd.Timestamp(k).floor("D"): v for k, v in d1_reg.items()}
        for t in res.trades:
            key = pd.Timestamp(t["entry_ts"]).floor("D")
            r = reg_map.get(key, "Sideways")
            reg_stat.setdefault(r, []).append(t["pnl"])
    out = {"metrics": m, "res": res, "regime": {k: {"n": len(v), "sum": float(np.sum(v)),
            "wr": 100 * sum(1 for x in v if x > 0) / len(v)} for k, v in reg_stat.items()}}
    if minlog:
        out["sl_log"] = minlog
    return out


def fmt(m: dict) -> str:
    pf = m["profit_factor"]
    pf_s = "inf" if pf == float("inf") else f"{pf:.2f}"
    sh = m["sharpe"]; so = m["sortino"]; ca = m["calmar"]
    f = lambda x: "n/a" if (isinstance(x, float) and (math.isnan(x) or math.isinf(x))) else f"{x:.2f}"
    return (f"n={m['trades']:>4} | Net={m['net_return_pct']:+.2f}% | MaxDD={m['max_dd_pct']:.2f}% | "
            f"Sharpe={f(sh)} | Sortino={f(so)} | Calmar={f(ca)} | PF={pf_s} | "
            f"WR={m['win_rate_pct']:.1f}% | Exp=${m['expectancy_usd']:+.2f} | "
            f"Biaya=${m.get('total_cost_usd', 0.0):.2f} | "
            f"tolakMinLot={m['rejected_minlot']} | kill={m['kill'] or '-'}")


def main() -> None:
    lines = ["# BACKTEST COMPARISON — XAUUSD 3 GAYA (data asli Dukascopy spot, keyless)", "",
             f"_Dibuat: {pd.Timestamp.now(tz='UTC')}_  ", "Sumber: Dukascopy BID candles (XAUUSD spot OTC). "
             "Biaya: spread $0.30 (rollover $1.50), slippage $0.12/sisi, komisi $3.5/lot/sisi, "
             "swap long -$13/short +$1 per lot/malam (Rabu x3, asumsi broker-typical).", ""]
    d1 = load("d1")
    d1_reg = classify_regime(d1["close"], pd.DatetimeIndex(d1["ts"]))

    results = {}
    for name, cfg in STYLES.items():
        df = load(cfg["tf"])
        ins, wf, oos = split(df)
        print(f"\n=== {name} ({cfg['tf'].upper()}, {len(df):,} bar: {df.ts.min()} .. {df.ts.max()}) ===")
        lines += [f"\n## {name} — {cfg['tf'].upper()} ({len(df):,} bar, {df.ts.min()} s/d {df.ts.max()})", ""]
        # In-Sample + Walk-Forward
        r_is = run_style(name, cfg, ins, d1_reg)
        r_wf = run_style(name, cfg, wf, d1_reg)
        print(f"IS  : {fmt(r_is['metrics'])}")
        print(f"WF  : {fmt(r_wf['metrics'])}")
        lines += [f"- **IS (60%)**: {fmt(r_is['metrics'])}",
                  f"- **WF (20%)**: {fmt(r_wf['metrics'])}"]
        # sensitivity plateau (grid kecil, IS+WF digabung utk stabilitas)
        grids = {
            "SCALPING": [{"sl_atr": s, "tp_rr": t} for s in (1.2, 1.5, 2.0) for t in (1.2, 1.6, 2.0)],
            "INTRADAY": [{"sl_atr": s, "tp_rr": t} for s in (1.5, 2.0, 2.5) for t in (1.5, 2.0, 2.5)],
            "SWING": [{"atr_trail": t} for t in (2.5, 3.0, 3.5, 4.0)],
        }
        pf_grid = []
        iswf = pd.concat([ins, wf], ignore_index=True)
        for g in grids[name]:
            r_g = run_style(name, cfg, iswf, d1_reg, params=g)
            pf_grid.append(r_g["metrics"]["profit_factor"])
        pf_ok = sum(1 for p in pf_grid if p > 1.0)
        plateau = 100 * pf_ok / len(pf_grid)
        print(f"Sensitivity: {pf_ok}/{len(pf_grid)} kombinasi PF>1 (plateau {plateau:.0f}%) | PF grid: "
              + ", ".join("inf" if p == float("inf") else f"{p:.2f}" for p in pf_grid))
        lines.append(f"- **Sensitivity/plateau** (IS+WF): {pf_ok}/{len(pf_grid)} kombinasi PF>1 → {plateau:.0f}% "
                     f"| PF grid: " + ", ".join("inf" if p == float("inf") else f"{p:.2f}" for p in pf_grid))
        # Cost stress (scalping)
        if name == "SCALPING":
            lines.append("- **Cost Stress Test** (IS+WF):")
            print("Cost stress (IS+WF):")
            for mult in (1.0, 1.5, 2.0):
                r_s = run_style(name, cfg, iswf, d1_reg, cost=CostModel(spread_stress=mult))
                print(f"  {mult:.1f}x: {fmt(r_s['metrics'])}")
                lines.append(f"  - {mult:.1f}x biaya: {fmt(r_s['metrics'])}")
        # Modal minimum (swing strict)
        if name == "SWING":
            sl_arr = np.array(r_is.get("sl_log", []) + r_wf.get("sl_log", []))
            if len(sl_arr):
                p95 = float(np.percentile(sl_arr, 95))
                cap95 = min_capital_for(p95)
                print(f"Strict $1.000: ditolak (min-lot) IS+WF = {r_is['metrics']['rejected_minlot'] + r_wf['metrics']['rejected_minlot']} sinyal")
                print(f"Modal Minimum (P95 SL ${p95:.2f} × 100): ${cap95:,.0f}")
                lines.append(f"- **Strict $1.000**: sinyal ditolak min-lot IS+WF = {r_is['metrics']['rejected_minlot'] + r_wf['metrics']['rejected_minlot']}")
                lines.append(f"- **Modal Minimum** agar 95% sinyal layak (P95 SL ${p95:.2f}): **${cap95:,.0f}**")
            # swap stress 2x
            r_s2 = run_style(name, cfg, iswf, d1_reg, cost=CostModel(swap_stress=2.0))
            print(f"Swap stress 2x (IS+WF): Net={r_s2['metrics']['net_return_pct']:+.2f}%")
            lines.append(f"- **Swap stress 2x** (IS+WF): Net={r_s2['metrics']['net_return_pct']:+.2f}%")
        # ---------- OOS BUTA (1x) ----------
        r_oos = run_style(name, cfg, oos, d1_reg)
        mc = monte_carlo_dd([t["pnl"] for t in r_oos["res"].trades])
        m = r_oos["metrics"]
        m["mc_dd95"] = mc["p95"]; m["mc_dd99"] = mc["p99"]
        print(f"OOS : {fmt(m)} | MC-DD p95={mc['p95']:.2f}% p99={mc['p99']:.2f}%")
        print(f"Rezim OOS: " + (", ".join(f"{k}: n={v['n']} WR={v['wr']:.0f}% sum=${v['sum']:+.0f}"
                                      for k, v in r_oos['regime'].items()) or "n/a"))
        lines += ["", f"### OOS BUTA (20% terakhir — dijalankan 1x):",
                  f"- {fmt(m)}",
                  f"- **Monte Carlo (1.000 iterasi)**: MaxDD p95={mc['p95']:.2f}% p99={mc['p99']:.2f}% (dari modal $1.000)",
                  "- Rezim: " + (", ".join(f"{k}: n={v['n']}, WR={v['wr']:.0f}%, sum=${v['sum']:+.0f}"
                                           for k, v in r_oos["regime"].items()) or "n/a (jumlah trade < 1)")]
        results[name] = {"is": r_is["metrics"], "wf": r_wf["metrics"], "oos": m,
                         "sl_oos_log": r_oos.get("sl_log", [])}

    lines += ["", "## Ringkasan Head-to-Head (OOS Buta)", "",
              "| Gaya | Net% | MaxDD% | Sharpe | PF | WR% | n | Biaya$ | MC p95 DD% | Tolak MinLot | Modal Min (P95 OOS) |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
    for name, r in results.items():
        m = r["oos"]
        pf = m["profit_factor"]
        pf_s = "inf" if pf == float("inf") else f"{pf:.2f}"
        sh = m["sharpe"]
        sh_s = "n/a" if (isinstance(sh, float) and (math.isnan(sh) or math.isinf(sh))) else f"{sh:.2f}"
        # Modal Minimum dari SL sinyal OOS (khusus dicatat utk semua gaya — jujur)
        mincap_txt = "-"
        sl_oos = r.get("sl_oos_log", [])
        if sl_oos:
            p95 = float(np.percentile(np.array(sl_oos), 95))
            mincap_txt = f"${min_capital_for(p95):,.0f}"
        lines.append(f"| {name} | {m['net_return_pct']:+.2f} | {m['max_dd_pct']:.2f} | {sh_s} | "
                     f"{pf_s} | {m['win_rate_pct']:.1f} | {m['trades']} | {m.get('total_cost_usd', 0.0):.2f} | "
                     f"{m['mc_dd95']:.2f} | {m['rejected_minlot']} | {mincap_txt} |")
    REPORTS.mkdir(exist_ok=True)
    (REPORTS / "BACKTEST_COMPARISON_3_STYLES.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n[OK] Laporan: reports/BACKTEST_COMPARISON_3_STYLES.md")


if __name__ == "__main__":
    main()
