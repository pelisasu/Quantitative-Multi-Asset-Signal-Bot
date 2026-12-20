import { useState } from 'react';
import {
  ResponsiveContainer,
  AreaChart,
  Area,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
  ReferenceLine,
} from 'recharts';
import { Play } from 'lucide-react';
import type { BacktestResponse } from '../api.ts';
import { apiJson } from '../api.ts';

export default function BacktestTab() {
  const [source, setSource] = useState<'csv' | 'live'>('csv');
  const [interval, setIntervalValue] = useState('1h');
  const [ptMult, setPtMult] = useState('1.5');
  const [slMult, setSlMult] = useState('1.5');
  const [verticalBars, setVerticalBars] = useState('12');
  const [realYieldDelta, setRealYieldDelta] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<BacktestResponse | null>(null);

  async function runBacktest() {
    setLoading(true);
    setError(null);
    try {
      const qs = new URLSearchParams({
        source,
        interval,
        ptMult,
        slMult,
        verticalBars,
      });
      if (realYieldDelta.trim() !== '') qs.set('realYieldDelta', realYieldDelta.trim());
      const res = await apiJson<BacktestResponse>(`/api/backtest?${qs.toString()}`);
      setResult(res);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end gap-3 rounded-lg border border-zinc-800 bg-zinc-900/70 p-4">
        <div>
          <label className="mb-1 block text-xs text-zinc-400">Dataset</label>
          <select
            value={source}
            onChange={(e) => setSource(e.target.value as 'csv' | 'live')}
            className="rounded border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-sm text-zinc-100"
          >
            <option value="csv">Repo CSV (xauusd_15m_history.csv)</option>
            <option value="live">Live Multi-Feed (PAXG 1000 bars)</option>
          </select>
        </div>

        {source === 'live' && (
          <div>
            <label className="mb-1 block text-xs text-zinc-400">Interval</label>
            <select
              value={interval}
              onChange={(e) => setIntervalValue(e.target.value)}
              className="rounded border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-sm text-zinc-100"
            >
              <option value="1h">1h</option>
              <option value="4h">4h</option>
              <option value="15m">15m</option>
            </select>
          </div>
        )}

        <div>
          <label className="mb-1 block text-xs text-zinc-400">TB PT mult</label>
          <input
            type="number"
            step="0.1"
            value={ptMult}
            onChange={(e) => setPtMult(e.target.value)}
            className="w-20 rounded border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-sm font-mono text-zinc-100"
          />
        </div>

        <div>
          <label className="mb-1 block text-xs text-zinc-400">TB SL mult</label>
          <input
            type="number"
            step="0.1"
            value={slMult}
            onChange={(e) => setSlMult(e.target.value)}
            className="w-20 rounded border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-sm font-mono text-zinc-100"
          />
        </div>

        <div>
          <label className="mb-1 block text-xs text-zinc-400">Vertical bars</label>
          <input
            type="number"
            step="1"
            min="2"
            value={verticalBars}
            onChange={(e) => setVerticalBars(e.target.value)}
            className="w-20 rounded border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-sm font-mono text-zinc-100"
          />
        </div>

        <div>
          <label className="mb-1 block text-xs text-zinc-400">Real Yield Δ</label>
          <input
            type="number"
            step="0.05"
            placeholder="optional"
            value={realYieldDelta}
            onChange={(e) => setRealYieldDelta(e.target.value)}
            className="w-24 rounded border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-sm font-mono text-zinc-100"
          />
        </div>

        <button
          onClick={runBacktest}
          disabled={loading}
          className="inline-flex items-center gap-2 rounded bg-amber-500 px-4 py-1.5 text-sm font-medium text-zinc-950 hover:bg-amber-400 disabled:opacity-50"
        >
          <Play className="h-4 w-4" />
          {loading ? 'Running...' : 'Run Causal Pipeline'}
        </button>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-sm text-rose-200">
          {error}
        </div>
      )}

      {!result && !loading && (
        <div className="rounded-lg border border-zinc-800 bg-zinc-900/40 p-8 text-center text-sm text-zinc-400">
          Click <span className="font-medium text-amber-400">Run Causal Pipeline</span> to execute
          feature engineering, regime classification, CUSUM event sampling, Triple Barrier labeling,
          and signal hygiene replay on real OHLCV data.
        </div>
      )}

      {result && (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
            <div className="rounded-lg border border-zinc-800 bg-zinc-900/70 p-3.5">
              <div className="text-xs text-zinc-400">Bars Analyzed</div>
              <div className="mt-1 font-mono text-xl font-semibold text-zinc-100">
                {result.summary.bars_analyzed}
              </div>
              <div className="truncate font-mono text-[11px] text-zinc-500">
                {result.summary.source_name}
              </div>
            </div>
            <div className="rounded-lg border border-zinc-800 bg-zinc-900/70 p-3.5">
              <div className="text-xs text-zinc-400">Signals (Acc / Tot)</div>
              <div className="mt-1 font-mono text-xl font-semibold text-zinc-100">
                {result.summary.accepted_signals}{' '}
                <span className="text-sm text-zinc-500">
                  / {result.summary.primary_signals_total}
                </span>
              </div>
              <div className="text-[11px] text-zinc-500">
                {result.summary.rejected_signals} blocked by hygiene
              </div>
            </div>
            <div className="rounded-lg border border-zinc-800 bg-zinc-900/70 p-3.5">
              <div className="text-xs text-zinc-400">Cumulative R / MDD</div>
              <div
                className={`mt-1 font-mono text-xl font-semibold ${
                  result.summary.cumulative_r >= 0 ? 'text-emerald-400' : 'text-rose-400'
                }`}
              >
                {result.summary.cumulative_r >= 0 ? '+' : ''}
                {result.summary.cumulative_r.toFixed(2)}R
              </div>
              <div className="font-mono text-[11px] text-zinc-500">
                Max DD: {result.summary.max_drawdown_r.toFixed(2)}R
              </div>
            </div>
            <div className="rounded-lg border border-zinc-800 bg-zinc-900/70 p-3.5">
              <div className="text-xs text-zinc-400">CUSUM / TB Labels</div>
              <div className="mt-1 font-mono text-xl font-semibold text-sky-400">
                {result.summary.cusum_events}
              </div>
              <div className="font-mono text-[11px] text-zinc-500">
                +{result.triple_barrier.tp_hit} / -{result.triple_barrier.sl_hit} / 0:
                {result.triple_barrier.timeout}
              </div>
            </div>
            <div className="rounded-lg border border-zinc-800 bg-zinc-900/70 p-3.5">
              <div className="text-xs text-zinc-400">Profit Factor</div>
              <div className="mt-1 font-mono text-xl font-semibold text-zinc-100">
                {result.summary.profit_factor === null
                  ? 'no-loss'
                  : result.summary.profit_factor.toFixed(2)}
              </div>
              <div className="font-mono text-[11px] text-zinc-500">
                WR: {result.summary.win_rate_pct.toFixed(1)}% ({result.summary.wins}W/
                {result.summary.losses}L/{result.summary.timeouts}T)
              </div>
            </div>
          </div>

          <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-4 py-2.5 text-xs text-amber-200">
            <strong>Meta-Labeling Gate:</strong>{' '}
            {result.summary.meta_model_usable ? 'Sample threshold met' : 'LOCKED'} —{' '}
            {result.summary.meta_note}
          </div>

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
            <div className="rounded-lg border border-zinc-800 bg-zinc-900/70 p-4 lg:col-span-2">
              <h3 className="mb-3 text-sm font-semibold text-zinc-100">
                Cumulative R Replay (SL-First Ambiguous Bar Rule)
              </h3>
              <div className="h-60 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <AreaChart data={result.equity_curve}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#27272a" />
                    <XAxis dataKey="index" tick={{ fill: '#a1a1aa', fontSize: 11 }} />
                    <YAxis tick={{ fill: '#a1a1aa', fontSize: 11 }} width={48} />
                    <ReferenceLine y={0} stroke="#52525b" strokeDasharray="3 3" />
                    <Tooltip
                      contentStyle={{
                        backgroundColor: '#09090b',
                        borderColor: '#3f3f46',
                        fontSize: '12px',
                      }}
                    />
                    <Area
                      type="monotone"
                      dataKey="cumulativeR"
                      stroke="#fbbf24"
                      fill="#fbbf24"
                      fillOpacity={0.12}
                      strokeWidth={2}
                      isAnimationActive={false}
                    />
                  </AreaChart>
                </ResponsiveContainer>
              </div>
            </div>

            <div className="space-y-4">
              <div className="rounded-lg border border-zinc-800 bg-zinc-900/70 p-4">
                <h3 className="mb-2 text-sm font-semibold text-zinc-100">Regime Distribution</h3>
                <div className="space-y-1.5 font-mono text-xs">
                  {Object.entries(result.regime_counts).map(([k, v]) => (
                    <div key={k} className="flex items-center justify-between">
                      <span className="text-zinc-400">{k}</span>
                      <span className="text-zinc-100">{v}</span>
                    </div>
                  ))}
                </div>
              </div>

              <div className="rounded-lg border border-zinc-800 bg-zinc-900/70 p-4">
                <h3 className="mb-2 text-sm font-semibold text-zinc-100">Hygiene Rejections</h3>
                {Object.keys(result.rejected_counts).length === 0 ? (
                  <div className="text-xs text-zinc-500">No rejected signals.</div>
                ) : (
                  <div className="space-y-1.5 font-mono text-xs">
                    {Object.entries(result.rejected_counts).map(([k, v]) => (
                      <div key={k} className="flex items-center justify-between gap-2">
                        <span className="truncate text-zinc-400">{k}</span>
                        <span className="text-rose-300">{v}</span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          </div>

          <div className="rounded-lg border border-zinc-800 bg-zinc-900/70 p-4">
            <h3 className="mb-3 text-sm font-semibold text-zinc-100">
              Primary Signal Ledger ({result.signals.length})
            </h3>
            {result.signals.length === 0 ? (
              <div className="text-xs text-zinc-400">
                0 primary signals matched the strict regime/strategy criteria in this dataset.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left font-mono text-xs">
                  <thead className="border-b border-zinc-800 text-zinc-400">
                    <tr>
                      <th className="py-2 pr-3">Bar (UTC)</th>
                      <th className="py-2 pr-3">Dir</th>
                      <th className="py-2 pr-3">Style</th>
                      <th className="py-2 pr-3">Entry</th>
                      <th className="py-2 pr-3">SL</th>
                      <th className="py-2 pr-3">TP2</th>
                      <th className="py-2 pr-3">Hygiene</th>
                      <th className="py-2 pr-3">Result R</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-zinc-800/70">
                    {result.signals.slice(0, 60).map((s) => (
                      <tr key={`${s.signal_id}-${s.bar_index}`}>
                        <td className="py-1.5 pr-3 text-zinc-300">
                          {s.timestamp.slice(0, 16).replace('T', ' ')}
                        </td>
                        <td
                          className={`py-1.5 pr-3 font-semibold ${
                            s.direction === 'BUY' ? 'text-emerald-400' : 'text-rose-400'
                          }`}
                        >
                          {s.direction}
                        </td>
                        <td className="py-1.5 pr-3 text-zinc-300">{s.style}</td>
                        <td className="py-1.5 pr-3 text-zinc-200">{s.entry_ref.toFixed(2)}</td>
                        <td className="py-1.5 pr-3 text-zinc-400">{s.stop_loss.toFixed(2)}</td>
                        <td className="py-1.5 pr-3 text-zinc-400">{s.take_profit_2.toFixed(2)}</td>
                        <td className="py-1.5 pr-3">
                          {s.accepted ? (
                            <span className="text-emerald-400">accepted</span>
                          ) : (
                            <span className="text-amber-300">{s.hygiene_reason}</span>
                          )}
                        </td>
                        <td
                          className={`py-1.5 pr-3 ${
                            s.tb_return_r === undefined || s.tb_return_r === null
                              ? 'text-zinc-500'
                              : s.tb_return_r >= 0
                              ? 'text-emerald-400'
                              : 'text-rose-400'
                          }`}
                        >
                          {s.tb_return_r !== undefined && s.tb_return_r !== null
                            ? `${s.tb_return_r >= 0 ? '+' : ''}${s.tb_return_r.toFixed(2)}R`
                            : '—'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
}
