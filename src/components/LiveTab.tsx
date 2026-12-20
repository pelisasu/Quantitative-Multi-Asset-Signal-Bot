import { useState } from 'react';
import {
  ResponsiveContainer,
  LineChart,
  Line,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
} from 'recharts';
import {
  RefreshCw,
  ShieldCheck,
  ShieldAlert,
  Send,
  Database,
  CheckCircle2,
  XCircle,
  MinusCircle,
} from 'lucide-react';
import type { LiveResponse, SignalPayload } from '../api.ts';
import { apiJson } from '../api.ts';

interface Props {
  data: LiveResponse | null;
  loading: boolean;
  error: string | null;
  interval: string;
  setIntervalValue: (v: string) => void;
  realYieldDelta: string;
  setRealYieldDelta: (v: string) => void;
  onRefresh: () => void;
  onSignalStored: () => void;
}

const REGIME_STYLES: Record<string, string> = {
  TREND_EXPANSION: 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300',
  RANGE_CONSOLIDATION: 'border-sky-500/40 bg-sky-500/10 text-sky-300',
  EXTREME_VOLATILITY: 'border-rose-500/40 bg-rose-500/10 text-rose-300',
  TRANSITION: 'border-amber-500/40 bg-amber-500/10 text-amber-300',
};

export default function LiveTab({
  data,
  loading,
  error,
  interval,
  setIntervalValue,
  realYieldDelta,
  setRealYieldDelta,
  onRefresh,
  onSignalStored,
}: Props) {
  const [actionMsg, setActionMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  async function handleStore(sig: SignalPayload) {
    setBusy(true);
    setActionMsg(null);
    try {
      const res = await apiJson<{ accepted: boolean; reason: string }>('/api/signals/evaluate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ signal: sig }),
      });
      setActionMsg({
        ok: res.accepted,
        text: res.accepted ? `Accepted & stored (${sig.signal_id})` : `Rejected: ${res.reason}`,
      });
      onSignalStored();
    } catch (e) {
      setActionMsg({ ok: false, text: e instanceof Error ? e.message : String(e) });
    } finally {
      setBusy(false);
    }
  }

  async function handleNotify(sig: SignalPayload) {
    setBusy(true);
    setActionMsg(null);
    try {
      await apiJson<{ ok: boolean }>('/api/signals/notify', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ signal: sig }),
      });
      setActionMsg({ ok: true, text: 'Telegram alert sent successfully.' });
    } catch (e) {
      setActionMsg({ ok: false, text: e instanceof Error ? e.message : String(e) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-5">
      {/* Controls bar */}
      <div className="flex flex-wrap items-end gap-3 rounded-lg border border-zinc-800 bg-zinc-900/70 p-4">
        <div>
          <label className="mb-1 block text-xs text-zinc-400">Timeframe</label>
          <select
            value={interval}
            onChange={(e) => setIntervalValue(e.target.value)}
            className="rounded border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-sm text-zinc-100 focus:border-amber-500 focus:outline-none"
          >
            <option value="15m">15m</option>
            <option value="1h">1h (H1 Swing)</option>
            <option value="4h">4h (H4 Swing)</option>
          </select>
        </div>

        <div>
          <label className="mb-1 block text-xs text-zinc-400">
            Real Yield Δ (DFII10, optional)
          </label>
          <input
            type="number"
            step="0.05"
            placeholder="e.g. -0.15"
            value={realYieldDelta}
            onChange={(e) => setRealYieldDelta(e.target.value)}
            className="w-36 rounded border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-sm text-zinc-100 focus:border-amber-500 focus:outline-none"
          />
        </div>

        <button
          onClick={onRefresh}
          disabled={loading}
          className="inline-flex items-center gap-2 rounded bg-amber-500 px-4 py-1.5 text-sm font-medium text-zinc-950 hover:bg-amber-400 disabled:opacity-50"
        >
          <RefreshCw className={`h-4 w-4 ${loading ? 'animate-spin' : ''}`} />
          {loading ? 'Fetching Feed...' : 'Evaluate Closed Bar'}
        </button>

        {data && (
          <div className="ml-auto text-right text-xs text-zinc-400">
            <div>
              Active source:{' '}
              <span className="font-mono text-zinc-200">{data.feed.source_name}</span>
            </div>
            <div>
              Last closed bar:{' '}
              <span className="font-mono text-zinc-200">
                {data.latest_bar.timestamp.replace('T', ' ').slice(0, 19)} UTC
              </span>
              {data.bars_dropped_unclosed > 0 && (
                <span className="ml-2 text-amber-400">
                  ({data.bars_dropped_unclosed} forming bar dropped)
                </span>
              )}
            </div>
          </div>
        )}
      </div>

      {error && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-sm text-rose-200">
          {error}
        </div>
      )}

      {data && (
        <>
          {(data.gate_block_reason || data.feed.is_fallback_historical) && (
            <div className="rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-200">
              <span className="font-semibold">Live OP Gate Blocked: </span>
              {data.gate_block_reason ?? 'Historical fallback dataset active (not live data).'}
              {data.freshness && (
                <span className="ml-2 font-mono text-amber-300">
                  (bar age {data.freshness.ageMinutes}m / max {data.freshness.maxAllowedMinutes}m)
                </span>
              )}
              {data.feed.actual_interval &&
                data.requested_interval &&
                data.feed.actual_interval !== data.requested_interval && (
                  <span className="ml-2 font-mono text-amber-300">
                    [requested {data.requested_interval}, actual {data.feed.actual_interval}]
                  </span>
                )}
            </div>
          )}

          {/* KPI strip */}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-lg border border-zinc-800 bg-zinc-900/70 p-4">
              <div className="text-xs uppercase tracking-wide text-zinc-400">
                Price Identity Split
              </div>
              <div className="mt-1 font-mono text-2xl font-semibold text-amber-400">
                ${data.price_identity.execution_price.toFixed(2)}
              </div>
              <div className="mt-1 space-y-0.5 font-mono text-xs text-zinc-400">
                <div>Raw feed: {data.price_identity.raw_feed_price.toFixed(2)}</div>
                <div>
                  Offset: {data.price_identity.calibration_offset >= 0 ? '+' : ''}
                  {data.price_identity.calibration_offset.toFixed(2)}
                </div>
              </div>
            </div>

            <div className="rounded-lg border border-zinc-800 bg-zinc-900/70 p-4">
              <div className="text-xs uppercase tracking-wide text-zinc-400">Market Regime</div>
              <div
                className={`mt-2 inline-block rounded border px-2 py-0.5 font-mono text-xs font-semibold ${
                  REGIME_STYLES[data.regime.regime] ?? 'border-zinc-700 text-zinc-200'
                }`}
              >
                {data.regime.regime}
              </div>
              <div className="mt-2 text-xs text-zinc-400">{data.regime.reason}</div>
            </div>

            <div className="rounded-lg border border-zinc-800 bg-zinc-900/70 p-4">
              <div className="text-xs uppercase tracking-wide text-zinc-400">Causal Indicators</div>
              <div className="mt-2 grid grid-cols-2 gap-x-3 gap-y-1 font-mono text-xs">
                <span className="text-zinc-400">Hurst:</span>
                <span className="text-right text-zinc-100">
                  {data.regime.hurst !== null ? data.regime.hurst.toFixed(3) : 'n/a'}
                </span>
                <span className="text-zinc-400">ATR / Z:</span>
                <span className="text-right text-zinc-100">
                  {data.latest_bar.atr ?? 'n/a'} / {data.latest_bar.atr_z ?? 'n/a'}
                </span>
                <span className="text-zinc-400">RSI(14):</span>
                <span className="text-right text-zinc-100">{data.latest_bar.rsi ?? 'n/a'}</span>
                <span className="text-zinc-400">Z-Score:</span>
                <span className="text-right text-zinc-100">{data.latest_bar.zscore ?? 'n/a'}</span>
              </div>
            </div>

            <div className="rounded-lg border border-zinc-800 bg-zinc-900/70 p-4">
              <div className="text-xs uppercase tracking-wide text-zinc-400">
                Environment & Macro Gate
              </div>
              <div className="mt-2 flex items-center gap-2 text-sm">
                {data.environment.ok ? (
                  <ShieldCheck className="h-4 w-4 text-emerald-400" />
                ) : (
                  <ShieldAlert className="h-4 w-4 text-rose-400" />
                )}
                <span className={data.environment.ok ? 'text-emerald-300' : 'text-rose-300'}>
                  {data.environment.ok ? 'Environment Clear' : 'Blocked by Guard'}
                </span>
              </div>
              <div className="mt-1.5 font-mono text-xs text-zinc-400">
                Macro bias:{' '}
                <span className="text-zinc-200">
                  {data.macro.bias === 1
                    ? 'BUY (+1)'
                    : data.macro.bias === -1
                    ? 'SELL (-1)'
                    : 'NEUTRAL (0)'}
                </span>
              </div>
              {data.feed.spot_spread !== null && (
                <div className="mt-0.5 font-mono text-xs text-zinc-400">
                  Swissquote spread: ${data.feed.spot_spread.toFixed(2)}
                </div>
              )}
            </div>
          </div>

          {/* Chart */}
          <div className="rounded-lg border border-zinc-800 bg-zinc-900/70 p-4">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-sm font-semibold text-zinc-100">
                XAUUSD Closed Bars with Causal EMA20 / EMA50
              </h2>
              <div className="flex items-center gap-4 text-xs text-zinc-400">
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-0.5 w-3 bg-amber-400" /> Close
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-0.5 w-3 bg-emerald-400" /> EMA20
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-0.5 w-3 bg-sky-400" /> EMA50
                </span>
              </div>
            </div>
            <div className="h-72 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={data.chart_bars}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#27272a" />
                  <XAxis
                    dataKey="time"
                    tick={{ fill: '#a1a1aa', fontSize: 11 }}
                    minTickGap={36}
                  />
                  <YAxis
                    domain={['auto', 'auto']}
                    tick={{ fill: '#a1a1aa', fontSize: 11 }}
                    width={64}
                  />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: '#09090b',
                      borderColor: '#3f3f46',
                      fontSize: '12px',
                    }}
                  />
                  <Line
                    type="monotone"
                    dataKey="close"
                    stroke="#fbbf24"
                    dot={false}
                    strokeWidth={1.8}
                    isAnimationActive={false}
                  />
                  <Line
                    type="monotone"
                    dataKey="emaFast"
                    stroke="#34d399"
                    dot={false}
                    strokeWidth={1.3}
                    isAnimationActive={false}
                  />
                  <Line
                    type="monotone"
                    dataKey="emaSlow"
                    stroke="#38bdf8"
                    dot={false}
                    strokeWidth={1.3}
                    isAnimationActive={false}
                  />
                </LineChart>
              </ResponsiveContainer>
            </div>
          </div>

          {/* Signal evaluation & failover log */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <div className="rounded-lg border border-zinc-800 bg-zinc-900/70 p-4">
              <h2 className="mb-3 text-sm font-semibold text-zinc-100">Latest Signal Evaluation</h2>
              {data.signal ? (
                <div className="space-y-3">
                  <div className="flex items-center justify-between">
                    <span
                      className={`rounded border px-2.5 py-0.5 font-mono text-xs font-bold ${
                        data.signal.direction === 'BUY'
                          ? 'border-emerald-500/40 bg-emerald-500/15 text-emerald-300'
                          : 'border-rose-500/40 bg-rose-500/15 text-rose-300'
                      }`}
                    >
                      {data.signal.direction} — {data.signal.style}
                    </span>
                    <span className="font-mono text-xs text-zinc-400">
                      ID: {data.signal.signal_id}
                    </span>
                  </div>
                  <pre className="overflow-x-auto rounded border border-zinc-800 bg-zinc-950 p-3 font-mono text-xs leading-relaxed text-zinc-200">
                    {data.alert_preview}
                  </pre>
                  <div className="flex flex-wrap gap-2">
                    <button
                      onClick={() => handleStore(data.signal!)}
                      disabled={busy}
                      className="inline-flex items-center gap-1.5 rounded border border-emerald-500/40 bg-emerald-500/15 px-3 py-1.5 text-xs font-medium text-emerald-200 hover:bg-emerald-500/25 disabled:opacity-50"
                    >
                      <Database className="h-3.5 w-3.5" /> Run Hygiene & Store
                    </button>
                    <button
                      onClick={() => handleNotify(data.signal!)}
                      disabled={busy}
                      className="inline-flex items-center gap-1.5 rounded border border-sky-500/40 bg-sky-500/15 px-3 py-1.5 text-xs font-medium text-sky-200 hover:bg-sky-500/25 disabled:opacity-50"
                    >
                      <Send className="h-3.5 w-3.5" /> Send to Telegram
                    </button>
                  </div>
                  {actionMsg && (
                    <div
                      className={`text-xs ${actionMsg.ok ? 'text-emerald-300' : 'text-amber-300'}`}
                    >
                      {actionMsg.text}
                    </div>
                  )}
                </div>
              ) : (
                <div className="rounded border border-zinc-800 bg-zinc-950 p-4 text-sm text-zinc-300">
                  <div className="font-mono font-semibold text-zinc-100">NO_SIGNAL</div>
                  <p className="mt-1 text-xs text-zinc-400">
                    No primary setup passed the causal regime and strategy gates on the latest
                    closed bar. Remaining flat is the expected selective behavior of this bot.
                  </p>
                  <p className="mt-2 font-mono text-xs text-zinc-500">
                    Reason: {data.regime.reason}
                  </p>
                </div>
              )}
            </div>

            <div className="rounded-lg border border-zinc-800 bg-zinc-900/70 p-4">
              <h2 className="mb-1 text-sm font-semibold text-zinc-100">
                Multi-Feed Failover Log
              </h2>
              <p className="mb-3 text-xs text-zinc-400">{data.feed.spot_note}</p>
              <div className="space-y-2">
                {data.feed.attempts.map((a, idx) => (
                  <div
                    key={`${a.source}-${idx}`}
                    className="flex items-start gap-2.5 rounded border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs"
                  >
                    {a.status === 'ok' ? (
                      <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-400" />
                    ) : a.status === 'skipped' ? (
                      <MinusCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-zinc-500" />
                    ) : (
                      <XCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-rose-400" />
                    )}
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono text-zinc-200">{a.source}</span>
                        <span className="font-mono uppercase text-zinc-500">{a.status}</span>
                      </div>
                      <div className="mt-0.5 text-zinc-400">{a.reason}</div>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
