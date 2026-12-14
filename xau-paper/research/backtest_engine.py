"""FASE 4 — Mesin simulasi bar-by-bar event-driven untuk XAUUSD (3 gaya).

Aturan ketat (AGENTS.md):
- Sinyal bar t-1 → eksekusi di OPEN bar t (tidak ada look-ahead).
- CONSERVATIVE INTRABAR FILL: SL & TP tersentuh di candle sama → SL dianggap kena dulu.
- Gap: SL gap → exit di open (lebih buruk dari SL); TP gap → exit di TP (konservatif).
- Biaya: spread (normal/rollover) + slippage per sisi + komisi $3.5/lot/sisi + swap.
- Lot FLOOR ke 0.01; risiko > anggaran → trade DITOLAK (dicatat).
- Kill-switch: Daily -3% & Total -15% (flat + berhenti entry).
- INTRADAY: wajib flat sebelum 21:30 UTC. Entry diblokir saat rollover 21:55-23:05.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from strategy.common import (
    COMMISSION_PER_LOT_SIDE,
    CONTRACT_OZ,
    MIN_LOT,
    SLIPPAGE,
    spread_at,
    swap_cost,
)


@dataclass
class CostModel:
    spread_stress: float = 1.0  # 1.0 / 1.5 / 2.0 (cost stress test scalping)
    swap_stress: float = 1.0


@dataclass
class Position:
    side: int  # +1 long, -1 short
    lots: float
    entry_px: float
    sl: float
    tp: float  # 0 = tanpa TP (trailing only)
    entry_ts: pd.Timestamp
    high_water: float = -math.inf  # utk chandelier trailing
    low_water: float = math.inf
    nights: int = 0
    wednesdays: int = 0
    entry_cost: float = 0.0  # biaya sisi entry dalam USD: (setengah spread + slippage) x oz


@dataclass
class Result:
    trades: list = field(default_factory=list)
    equity: pd.Series | None = None
    rejected: int = 0
    kill_reason: str = ""
    peak: float = 1000.0


def _exit_price(side: int, open_px: float, sl: float, tp: float, high: float, low: float, ts, stress: float):
    """Kembalikan (exit_px, reason) konservatif; (None, '') bila tidak keluar bar ini."""
    slippage = SLIPPAGE * stress
    if side > 0:
        sl_hit = low <= sl
        tp_hit = (tp > 0) and (high >= tp)
        if sl_hit:  # konservatif: SL menang meski TP juga tersentuh
            if open_px <= sl:
                return open_px - slippage, "SL_gap"
            return sl - slippage, "SL"
        if tp_hit:
            return min(open_px, tp) - slippage, "TP"  # gap di atas TP → tetap diisi di TP (konservatif)
    else:
        sl_hit = high >= sl
        tp_hit = (tp > 0) and (low <= tp)
        if sl_hit:
            if open_px >= sl:
                return open_px + slippage, "SL_gap"
            return sl + slippage, "SL"
        if tp_hit:
            return max(open_px, tp) + slippage, "TP"
    return None, ""


def run_backtest(
    df: pd.DataFrame,
    sig: pd.DataFrame,
    style: str,
    capital0: float = 1000.0,
    risk_pct: float = 0.01,
    daily_loss_limit: float = 0.03,
    max_dd_kill: float = 0.15,
    cost: CostModel | None = None,
    trailing_atr: float = 0.0,       # >0 → chandelier trailing (swing)
    atr_series: pd.Series | None = None,
    min_capital_log: list | None = None,
) -> Result:
    assert style in ("scalping", "intraday", "swing"), style
    cost = cost or CostModel()
    n = len(df)
    o = df["open"].to_numpy(float)
    h = df["high"].to_numpy(float)
    l = df["low"].to_numpy(float)
    c = df["close"].to_numpy(float)
    ts = pd.DatetimeIndex(df["ts"])
    long_sig = sig["long_entry"].to_numpy(bool)
    short_sig = sig["short_entry"].to_numpy(bool)
    sl_d = sig["sl_dist"].to_numpy(float)
    tp_d = sig["tp_dist"].to_numpy(float)
    atr_arr = atr_series.to_numpy(float) if atr_series is not None else None

    equity = capital0
    peak = capital0
    day_start_eq = capital0
    cur_day = ts[0].date()
    res = Result(peak=peak)
    pos: Position | None = None
    halted = False

    def _spread(tsx, stress):
        return spread_at(tsx, stress) * cost.spread_stress

    def _close_pos(i, px, reason):
        nonlocal equity, pos
        p = pos
        slip = SLIPPAGE * cost.spread_stress
        exit_adj = px if reason in ("SL_gap", "EOD", "KILL", "CROSS") else px
        # biaya exit: setengah spread (masuk harga) sudah diwakili sisi berlawanan;
        # model: PnL dihitung bid-to-bid; tambah slippage exit + komisi sisi 2
        pnl = (exit_adj - p.entry_px) * CONTRACT_OZ * p.lots * p.side
        comm = COMMISSION_PER_LOT_SIDE * p.lots * 2  # entry+exit
        sw = 0.0
        if style == "swing" and p.nights > 0:
            sw = swap_cost(p.lots, p.side, p.nights, p.wednesdays) * cost.swap_stress
        total = pnl - comm + sw
        equity += total
        # v4 audit: biaya total per trade (spread penuh + slippage 2 sisi + komisi RT)
        cost_usd = p.entry_cost + (SLIPPAGE * cost.spread_stress) * CONTRACT_OZ * p.lots + comm
        res.trades.append({
            "side": "LONG" if p.side > 0 else "SHORT", "lots": p.lots,
            "entry_ts": p.entry_ts, "exit_ts": ts[i], "entry": p.entry_px, "exit": exit_adj,
            "reason": reason, "pnl": total, "cost_usd": round(cost_usd, 2),
        })
        pos = None

    for i in range(1, n):
        t = ts[i]
        # ---------- kelola hari & kill-switch ----------
        if t.date() != cur_day:
            cur_day = t.date()
            day_start_eq = equity
        peak_now = max(res.peak, equity)
        res.peak = peak_now
        if not halted and (equity <= peak_now * (1 - max_dd_kill) or equity <= day_start_eq * (1 - daily_loss_limit)):
            halted = True
            res.kill_reason = "MAX_DD" if equity <= peak_now * (1 - max_dd_kill) else "DAILY_LOSS"
            if pos is not None:
                _close_pos(i, o[i] - _spread(t, cost.spread_stress) / 2 * pos.side, "KILL")

        def _check_exit(i, pos):
            """Cek SL/TP/force-close pada bar i (konservatif)."""
            px, reason = _exit_price(pos.side, o[i], pos.sl, pos.tp, h[i], l[i], t, cost.spread_stress)
            if px is None:
                m = t.hour * 60 + t.minute
                if style == "intraday" and m >= 21 * 60 + 30:
                    px, reason = o[i], "EOD"  # force-close 21:30 UTC
                elif style == "swing" and (t - pos.entry_ts).days >= 30:
                    px, reason = o[i], "TIME30D"
            if px is not None:
                _close_pos(i, px, reason)
                return True
            return False

        # ---------- kelola posisi terbuka ----------
        if pos is not None:
            # trailing chandelier (swing) — pakai ATR bar sebelumnya (tanpa look-ahead)
            if trailing_atr > 0 and atr_arr is not None and not math.isnan(atr_arr[i - 1]):
                if pos.side > 0:
                    pos.high_water = max(pos.high_water, h[i - 1])
                    pos.sl = max(pos.sl, pos.high_water - trailing_atr * atr_arr[i - 1])
                else:
                    pos.low_water = min(pos.low_water, l[i - 1])
                    pos.sl = min(pos.sl, pos.low_water + trailing_atr * atr_arr[i - 1])
            # swap harian untuk swing (dibebankan pukul 22:00 UTC; Rabu triple)
            if style == "swing" and t.hour == 22:
                pos.nights += 1
                if t.weekday() == 2:
                    pos.wednesdays += 1

            _check_exit(i, pos)

        # ---------- entry baru (sinyal bar i-1) ----------
        if pos is None and not halted:
            m = t.hour * 60 + t.minute
            in_rollover = (21 * 60 + 55) <= m <= (23 * 60 + 5)
            go_long = long_sig[i - 1] and not in_rollover
            go_short = short_sig[i - 1] and not in_rollover and style != "intraday"  # intraday: long-only? tidak — boleh dua arah
            if go_long or go_short:
                side = 1 if go_long else -1
                dist = sl_d[i - 1]
                if not (dist > 0) or not math.isfinite(dist):
                    continue
                lots = math.floor((equity * risk_pct) / (dist * CONTRACT_OZ) / 0.01) * 0.01
                if lots < MIN_LOT:
                    res.rejected += 1
                    if min_capital_log is not None:
                        min_capital_log.append(dist)
                    continue
                sprd = _spread(t, cost.spread_stress)
                slip = SLIPPAGE * cost.spread_stress
                entry_px = o[i] + side * (sprd / 2 + slip)  # bayar ask utk long
                # komisi round-turn dibebankan penuh saat exit (lihat _close_pos);
                # tidak dipotong di sini agar tidak double-count (audit v4).
                tp = entry_px + side * tp_d[i - 1] if tp_d[i - 1] > 0 else 0.0
                pos = Position(side=side, lots=lots, entry_px=entry_px,
                               sl=entry_px - side * dist, tp=tp, entry_ts=t,
                               high_water=entry_px, low_water=entry_px,
                               entry_cost=(sprd / 2 + slip) * CONTRACT_OZ * lots)
                # v2 (audit-ditemukan): SL/TP WAJIB dicek juga pada bar entry —
                # kalau tidak, simulator terlalu optimis (menghilangkan gerakan
                # merugikan di bar masuk).
                _check_exit(i, pos)

        # ---------- mark-to-market ----------
        if pos is not None:
            unreal = (c[i] - pos.entry_px) * CONTRACT_OZ * pos.lots * pos.side
        else:
            unreal = 0.0
        res.equity = equity  # update terakhir (bukan full curve utk hemat memori)

    if pos is not None:  # akhir data → tutup di close terakhir (jujur)
        _close_pos(n - 1, c[n - 1] - _spread(ts[n - 1], cost.spread_stress) / 2 * pos.side, "END_DATA")

    # kurva ekuitas sederhana utk metrik: mulai capital0 + kumulatif PnL trade
    pnls = [tr["pnl"] for tr in res.trades]
    eq = [capital0]
    for x in pnls:
        eq.append(eq[-1] + x)
    res.equity = pd.Series(eq)
    return res


# ---------------- metrik ----------------

def compute_metrics(res: Result, bars: int, rule_hours: float) -> dict:
    tr = res.trades
    eq = res.equity
    wins = [t["pnl"] for t in tr if t["pnl"] > 0]
    losses = [t["pnl"] for t in tr if t["pnl"] <= 0]
    net = eq.iloc[-1] - eq.iloc[0]
    years = (bars * rule_hours) / (24 * 365.25)
    cagr = ((eq.iloc[-1] / eq.iloc[0]) ** (1 / years) - 1) if years > 0.2 and eq.iloc[-1] > 0 else float("nan")
    roll = eq.cummax()
    dd = (eq - roll) / roll
    maxdd = float(dd.min()) if len(dd) else 0.0
    # durasi DD terlama (dalam hari)
    longest = 0.0
    run_start = None
    for i in range(len(eq)):
        if eq.iloc[i] < eq.cummax().iloc[i]:
            if run_start is None:
                run_start = i
            longest = max(longest, (i - run_start) * rule_hours / 24)
        else:
            run_start = None
    ret_std = float(np.std([t["pnl"] / 1000 for t in tr], ddof=1)) if len(tr) > 1 else float("nan")
    avg_ret = float(np.mean([t["pnl"] / 1000 for t in tr])) if tr else 0.0
    sharpe = (avg_ret / ret_std) * math.sqrt(max(len(tr), 1)) if ret_std and ret_std > 0 and len(tr) > 1 else float("nan")
    downside = [t["pnl"] / 1000 for t in tr if t["pnl"] < 0]
    dstd = float(np.std(downside, ddof=1)) if len(downside) > 1 else float("nan")
    sortino = (avg_ret / dstd) * math.sqrt(max(len(tr), 1)) if dstd and dstd > 0 and len(tr) > 1 else float("nan")
    gross_w, gross_l = sum(wins), -sum(losses)
    pf = (gross_w / gross_l) if gross_l > 1e-9 else (float("inf") if gross_w > 0 else 0.0)
    wr = len(wins) / len(tr) if tr else 0.0
    payoff = (gross_w / len(wins)) / (gross_l / len(losses)) if wins and losses else float("nan")
    expectancy = float(np.mean([t["pnl"] for t in tr])) if tr else 0.0
    return {
        "trades": len(tr), "net_return_pct": 100 * net / eq.iloc[0], "cagr_pct": cagr * 100,
        "max_dd_pct": -maxdd * 100, "dd_longest_days": longest,
        "sharpe": sharpe, "sortino": sortino, "calmar": (cagr / (-maxdd)) if maxdd < 0 and not math.isnan(cagr) else float("nan"),
        "profit_factor": pf, "win_rate_pct": wr * 100, "payoff": payoff,
        "expectancy_usd": expectancy, "rejected_minlot": res.rejected,
        "total_cost_usd": round(sum(float(t.get("cost_usd", 0.0)) for t in tr), 2),
        # mandat kejujuran: label sampel — TIDAK ADA klaim "terbukti" di bawah 100 OOS
        "sample_status": ("PRELIMINER (n<40)" if len(tr) < 40 else
                          "CUKUP (40-99)" if len(tr) < 100 else "TERVERIFIKASI (n>=100)"),
        "kill": res.kill_reason,
    }


def monte_carlo_dd(trades_pnl: list, capital0: float = 1000.0, iters: int = 1000, seed: int = 42) -> dict:
    """MC acak urutan trade → MaxDD p95 & p99 (fraksi ekuitas awal)."""
    rng = np.random.default_rng(seed)
    arr = np.asarray(trades_pnl, float)
    if len(arr) < 2:
        return {"p95": float("nan"), "p99": float("nan")}
    dds = []
    for _ in range(iters):
        sh = rng.permutation(arr)
        eq = capital0 + np.cumsum(sh)
        peak = np.maximum.accumulate(eq)
        dd = (eq - peak) / peak
        dds.append(-dd.min())
    dds = np.asarray(dds)
    return {"p95": float(np.percentile(dds, 95) * 100), "p99": float(np.percentile(dds, 99) * 100)}


def classify_regime(d1_close: pd.Series, d1_ts: pd.DatetimeIndex) -> pd.Series:
    """Rezim harian: Bull/Bear/Sideways via EMA200 D1 + slope 10 hari."""
    # audit v4: kerjakan di index posisi lalu pasang kembali index waktu —
    # menghindari Unalignable boolean Series bila d1_close ber-RangeIndex.
    # (bug ditemukan oleh eksekusi nyata, bukan tes sintetis)
    d1_close = d1_close.reset_index(drop=True)
    e = d1_close.ewm(span=200, min_periods=200, adjust=False).mean()
    slope = e - e.shift(10)
    reg = pd.Series("Sideways", index=d1_close.index)
    reg[(d1_close > e) & (slope > 0)] = "Bull"
    reg[(d1_close < e) & (slope < 0)] = "Bear"
    reg.index = d1_ts
    return reg
