"""Execution mechanics on tracked historical NAS100 prices; no XAU performance claim."""
import json
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
from execution import bot_runner as runner
from execution.risk_guard import RiskGuard
from research.backtest_engine import _exit_price, run_backtest
from strategy.common import SLIPPAGE


@lru_cache(maxsize=1)
def historical():
    data = pd.read_csv(Path(__file__).parents[1] / 'data' / '1h_data.csv', sep='\t')
    data['ts'] = pd.to_datetime(data['DateTime'], format='%Y.%m.%d %H:%M:%S', utc=True)
    return data.rename(columns={'Open': 'open', 'High': 'high', 'Low': 'low',
                                'Close': 'close', 'Volume': 'volume'}).sort_values('ts').reset_index(drop=True)


def test_take_profit_fills_at_target_with_actual_candles():
    data = historical()
    row = data[(data.high > data.open) & (data.low < data.open)].iloc[0]
    long_tp, short_tp = (row.open + row.high) / 2, (row.open + row.low) / 2
    assert _exit_price(1, row.open, row.low - 1, long_tp, row.high, row.low, row.ts, 1.0)[0] == long_tp - SLIPPAGE
    assert _exit_price(-1, row.open, row.high + 1, short_tp, row.high, row.low, row.ts, 1.0)[0] == short_tp + SLIPPAGE


def test_intraday_backtest_executes_short_with_actual_candles():
    data = historical()
    chosen = None
    for i in range(1, len(data)):
        bar = data.iloc[i]
        entry = bar.open - SLIPPAGE
        minute = bar.ts.hour * 60 + bar.ts.minute
        if (bar.ts.weekday() < 5 and not 21 * 60 + 55 <= minute <= 23 * 60 + 5
                and bar.high + .30 < entry + 6 and bar.low + .30 <= entry - 2):
            chosen = i
            break
    assert chosen is not None
    frame = data.iloc[chosen-1:chosen+1].reset_index(drop=True)
    sig = pd.DataFrame({'long_entry': [False, False], 'short_entry': [True, False],
                        'sl_dist': [6., 6.], 'tp_dist': [2., 2.]})
    res = run_backtest(frame, sig, 'intraday')
    assert len(res.trades) == 1 and res.trades[0]['side'] == 'SHORT' and res.trades[0]['reason'] == 'TP'


def test_paper_runner_restores_position_and_processes_next_bar(monkeypatch, tmp_path):
    data = historical()
    chosen = None
    for i in range(1, len(data)-1):
        bar, after = data.iloc[i], data.iloc[i+1]
        entry = float(bar.open) + .30 + SLIPPAGE
        if (bar.ts.weekday() < 5 and bar.ts.hour < 21 and after.ts.weekday() < 5
                and bar.low > entry - 6 and bar.high < entry + 6
                and (after.low <= entry - 6 or after.high >= entry + 6)):
            chosen = i
            break
    assert chosen is not None
    frame = data.iloc[chosen-1:chosen+2].reset_index(drop=True)
    def signals(df):
        out = pd.DataFrame({'long_entry': [False] * len(df), 'short_entry': [False] * len(df),
                            'sl_dist': [6.] * len(df), 'tp_dist': [6.] * len(df)})
        out.loc[0, 'long_entry'] = True
        return out
    monkeypatch.setattr(runner, 'STATE', tmp_path / 'runner_state.json')
    monkeypatch.setitem(runner.STRATEGY_FOR_STYLE, 'swing', SimpleNamespace(generate_signals=signals))
    monkeypatch.setattr(runner, 'load_data', lambda _: frame.iloc[:2].copy())
    runner.run('swing', 1000.)
    state = json.loads(runner.STATE.read_text())['swing']
    assert state['position'] is not None
    monkeypatch.setattr(runner, 'load_data', lambda _: frame.copy())
    runner.run('swing', 1000.)
    state = json.loads(runner.STATE.read_text())['swing']
    assert state['position'] is None and state['balance'] != 1000.


def test_backtest_kill_switch_marks_open_position_to_market():
    data = historical()
    chosen = None
    for i in range(1, len(data)):
        bar = data.iloc[i]
        entry = bar.open + .30 + SLIPPAGE
        if (bar.ts.weekday() < 5 and bar.ts.hour < 21 and bar.low > entry - 6
                and bar.high < entry + 20 and bar.close < entry - 1.5):
            chosen = i
            break
    assert chosen is not None
    frame = data.iloc[chosen-1:chosen+1].reset_index(drop=True)
    sig = pd.DataFrame({'long_entry': [True, False], 'short_entry': [False, False],
                        'sl_dist': [6., 6.], 'tp_dist': [20., 20.]})
    result = run_backtest(frame, sig, 'intraday', max_dd_kill=.001, daily_loss_limit=.99)
    assert result.kill_reason == 'MAX_DD'
    assert len(result.trades) == 1 and result.trades[0]['reason'] == 'KILL'


def test_kill_switch_is_checked_even_during_rollover():
    guard = RiskGuard(style='intraday')
    t = historical().iloc[0].ts.replace(hour=22, minute=0)
    guard.register_equity(t, 1000.)
    assert guard.allow_entry(t, 1.5, 800.)[1] == 'KILL_MAX_DD'
