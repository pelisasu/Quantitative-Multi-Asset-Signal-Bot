import { useEffect, useState } from 'react';
import { CheckCircle2, XCircle, Play, Trash2, RotateCcw, Save } from 'lucide-react';
import type { SelfTestResponse, SignalStoreState } from '../api.ts';
import { apiJson } from '../api.ts';

interface Props {
  store: SignalStoreState | null;
  onRefreshStore: () => void;
}

export default function SelfTestTab({ store, onRefreshStore }: Props) {
  const [tests, setTests] = useState<SelfTestResponse | null>(null);
  const [config, setConfig] = useState<Record<string, Record<string, number>> | null>(null);
  const [cfgMsg, setCfgMsg] = useState<string | null>(null);
  const [loadingTests, setLoadingTests] = useState(false);

  async function runTests() {
    setLoadingTests(true);
    try {
      const res = await apiJson<SelfTestResponse>('/api/self-test');
      setTests(res);
    } finally {
      setLoadingTests(false);
    }
  }

  async function loadConfig() {
    const res = await apiJson<{ config: Record<string, Record<string, number>> }>('/api/config');
    setConfig(res.config);
  }

  useEffect(() => {
    runTests();
    loadConfig();
  }, []);

  function updateField(section: string, key: string, raw: string) {
    const n = Number(raw);
    if (!Number.isFinite(n) || !config) return;
    setConfig({
      ...config,
      [section]: {
        ...config[section],
        [key]: n,
      },
    });
  }

  async function saveConfig() {
    if (!config) return;
    const res = await apiJson<{
      config: Record<string, Record<string, number>>;
      rejected?: string[];
    }>('/api/config', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(config),
    });
    setConfig(res.config);
    if (res.rejected && res.rejected.length > 0) {
      setCfgMsg(`Saved with rejected values: ${res.rejected.join('; ')}`);
    } else {
      setCfgMsg('Runtime config saved in memory.');
    }
  }

  async function resetCfg() {
    const res = await apiJson<{ config: Record<string, Record<string, number>> }>(
      '/api/config/reset',
      { method: 'POST' }
    );
    setConfig(res.config);
    setCfgMsg('Restored default config.');
  }

  async function clearStore() {
    await apiJson('/api/signals', { method: 'DELETE' });
    onRefreshStore();
  }

  return (
    <div className="space-y-5">
      {/* Deterministic Self-Tests */}
      <div className="rounded-lg border border-zinc-800 bg-zinc-900/70 p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold text-zinc-100">
              Deterministic Invariant Self-Tests
            </h2>
            <p className="text-xs text-zinc-400">
              Verifies anti-lookahead causality, price-order validation, SHA-1 dedup/cooldown,
              Triple Barrier SL priority, and calibration offset capping.
            </p>
          </div>
          <button
            onClick={runTests}
            disabled={loadingTests}
            className="inline-flex items-center gap-1.5 rounded bg-amber-500 px-3 py-1.5 text-xs font-medium text-zinc-950 hover:bg-amber-400 disabled:opacity-50"
          >
            <Play className="h-3.5 w-3.5" /> Re-run Tests
          </button>
        </div>

        {tests && (
          <div className="space-y-2">
            {tests.tests.map((t) => (
              <div
                key={t.name}
                className="flex items-start gap-2.5 rounded border border-zinc-800 bg-zinc-950 px-3 py-2.5"
              >
                {t.passed ? (
                  <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />
                ) : (
                  <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
                )}
                <div>
                  <div className="text-xs font-semibold text-zinc-100">{t.name}</div>
                  <div className="text-xs text-zinc-400">{t.detail}</div>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* In-Memory Signal Store */}
      <div className="rounded-lg border border-zinc-800 bg-zinc-900/70 p-4">
        <div className="mb-3 flex items-center justify-between">
          <div>
            <h2 className="text-sm font-semibold text-zinc-100">
              Accepted Signal Store ({store?.total_accepted ?? 0})
            </h2>
            <p className="text-xs text-zinc-400">
              In-memory dedup/cooldown ledger (replaces local SQLite WAL in this environment).
            </p>
          </div>
          <button
            onClick={clearStore}
            className="inline-flex items-center gap-1.5 rounded border border-zinc-700 px-2.5 py-1 text-xs text-zinc-300 hover:bg-zinc-800"
          >
            <Trash2 className="h-3.5 w-3.5" /> Clear Store
          </button>
        </div>
        {store && store.signals.length > 0 ? (
          <div className="space-y-2">
            {store.signals.map((s) => (
              <div
                key={s.signal_id}
                className="flex flex-wrap items-center justify-between gap-2 rounded border border-zinc-800 bg-zinc-950 px-3 py-2 font-mono text-xs"
              >
                <span className="text-zinc-200">
                  {s.direction} {s.symbol} {s.timeframe} @ {s.entry_ref.toFixed(2)}
                </span>
                <span className="text-zinc-400">
                  SL {s.stop_loss.toFixed(2)} | TP2 {s.take_profit_2.toFixed(2)}
                </span>
                <span className="text-zinc-500">{s.signal_id}</span>
              </div>
            ))}
          </div>
        ) : (
          <div className="text-xs text-zinc-500">
            No live signals stored yet. Use the Live tab to evaluate and store a signal.
          </div>
        )}
      </div>

      {/* Config editor */}
      {config && (
        <div className="rounded-lg border border-zinc-800 bg-zinc-900/70 p-4">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold text-zinc-100">Runtime Pipeline Config</h2>
              <p className="text-xs text-zinc-400">
                Explicit thresholds ported directly from config.py.
              </p>
            </div>
            <div className="flex gap-2">
              <button
                onClick={resetCfg}
                className="inline-flex items-center gap-1.5 rounded border border-zinc-700 px-3 py-1.5 text-xs text-zinc-200 hover:bg-zinc-800"
              >
                <RotateCcw className="h-3.5 w-3.5" /> Reset
              </button>
              <button
                onClick={saveConfig}
                className="inline-flex items-center gap-1.5 rounded bg-amber-500 px-3 py-1.5 text-xs font-medium text-zinc-950 hover:bg-amber-400"
              >
                <Save className="h-3.5 w-3.5" /> Apply
              </button>
            </div>
          </div>
          {cfgMsg && <div className="mb-3 text-xs text-emerald-300">{cfgMsg}</div>}
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
            {Object.entries(config).map(([section, entries]) => (
              <div key={section} className="rounded border border-zinc-800 bg-zinc-950 p-3">
                <div className="mb-2 font-mono text-xs font-semibold uppercase text-amber-400">
                  {section}
                </div>
                <div className="space-y-1.5">
                  {Object.entries(entries).map(([k, v]) => (
                    <div key={k} className="flex items-center justify-between gap-2 text-xs">
                      <label className="truncate font-mono text-zinc-400">{k}</label>
                      <input
                        type="number"
                        step="any"
                        value={v}
                        onChange={(e) => updateField(section, k, e.target.value)}
                        className="w-24 rounded border border-zinc-700 bg-zinc-900 px-2 py-0.5 text-right font-mono text-zinc-100"
                      />
                    </div>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
