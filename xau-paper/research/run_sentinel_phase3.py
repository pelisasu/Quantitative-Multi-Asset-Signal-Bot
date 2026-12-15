"""SENTINEL Phase 3/4 first run: trend-pullback v0 di data H1 Dukascopy asli.

Status jujur: EKSPLORATORI full-sample (2021-12..2026-11) - BELUM walk-forward.
Ini adalah angka dasar strategi v0 + mesin backtest kausal + RiskEngine +
friction; WF multi-fold & kalibrasi menyusul di Phase 4 penuh. Dilarang
menarik kesimpulan adopsi dari angka eksploratori ini.

Dua varian (Blueprint guardrail #4): baseline friction & stress 2x.
Sizing = RiskEngine ($1.000 default SENTINEL, 0.75%, floor 0.01, overshoot
1.5x ditolak jujur). Kill-switch harian 3% aktif.
"""

from __future__ import annotations

import json
import logging
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO = os.path.dirname(os.path.dirname(_HERE))
sys.path.insert(0, _REPO)

from sentinel.analysis.data import load_parquet  # noqa: E402
from sentinel.backtest.engine import run_backtest  # noqa: E402
from sentinel.backtest.friction import Friction, stress_friction  # noqa: E402
from sentinel.config import SentinelConfig  # noqa: E402
from sentinel.strategy.engine import StrategyParams, generate_signals  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

REPORTS = os.path.join(os.path.dirname(_HERE), "reports")
os.makedirs(REPORTS, exist_ok=True)

logging.info("memuat H1 Dukascopy (closed bars, point-in-time loader) ...")
ds = load_parquet("1h")
logging.info(f"bar: {ds.n_bars} ({ds.df.index[0]} .. {ds.df.index[-1]}) sumber={ds.source}")

params = StrategyParams()
sigs = generate_signals(ds.df, params)
logging.info(f"sinyal strategi v0: {len(sigs)} "
             f"(long={sum(1 for s in sigs if s.direction == 'long')}, short={sum(1 for s in sigs if s.direction == 'short')})")

cfg = SentinelConfig()
base_fr = Friction(spread_pts=cfg.spread_pts, slippage_pts=cfg.slippage_pts, taker_fee_bps=cfg.taker_fee_bps)
res_base = run_backtest(ds.df, cfg, base_fr, signals=sigs, params=params)
res_stress = run_backtest(ds.df, cfg, stress_friction(cfg), signals=sigs, params=params)

# saldo riil pemilik (informasi): berapa sinyal yang akan ditolak overshoot
cfg_real = SentinelConfig(balance_usd=1853.10)
res_real = run_backtest(ds.df, cfg_real, base_fr, signals=sigs, params=params)

result = {
    "riset": "SENTINEL Phase 3/4 first run - strategi trend-pullback v0 (XAUUSD H1)",
    "status": "EKSPLORATORI full-sample - BUKAN walk-forward; dilarang jadi dasar adopsi",
    "data": {"sumber": ds.source, "n_bars": int(ds.n_bars),
             "rentang": f"{ds.df.index[0].date()} .. {ds.df.index[-1].date()}"},
    "strategi": {"nama": "trend-pullback v0 (deterministik, kausal)",
                  "n_sinyal": len(sigs),
                  "n_long": sum(1 for s in sigs if s.direction == "long"),
                  "n_short": sum(1 for s in sigs if s.direction == "short"),
                  "params": {"adx_min": params.adx_min, "tp_r": params.tp_r,
                              "max_sl_atr": params.max_sl_atr, "max_hold_bars": params.max_hold_bars,
                              "cooldown_bars": params.cooldown_bars, "warmup": params.warmup}},
    "baseline": res_base.as_dict(),
    "stress_2x": res_stress.as_dict(),
    "saldo_riil_1853": res_real.as_dict(),
    "catatan": "Sizing via RiskEngine (floor 0.01, overshoot 1.5x ditolak, kill-switch harian 3%, "
               "cap exposure). Ambiguitas intrabar diasumsikan SL duluan (pesimis). "
               "Phase 4 penuh: WF multi-fold + kalibrasi param + gate bot.",
}

out_json = os.path.join(REPORTS, "SENTINEL_PHASE3.json")
with open(out_json, "w", encoding="utf-8") as f:
    json.dump(result, f, ensure_ascii=False, indent=2, default=str)

print("\n===== SENTINEL Phase 3/4 first run (XAUUSD H1, eksploratori) =====")
print(f"Sinyal v0    : {len(sigs)} (L={result['strategi']['n_long']}/S={result['strategi']['n_short']})")
for label, r in (("baseline  ", res_base), ("stress 2x ", res_stress), ("saldo $1853", res_real)):
    d = r.as_dict()
    print(f"{label}: n={d['n_trades']:3d} WR={d['winrate']:.0%} PF={d['profit_factor']:.2f} "
          f"avgR={d['avg_r']:+.2f} totR={d['total_r']:+.1f} MDD={d['max_dd']:.1%} "
          f"rej(risk={d['rejected_risk']}, other={d['rejected_other']})")
print(f"Hasil JSON  : {out_json}")
