import { useCallback, useEffect, useState } from 'react';
import { Activity, BarChart3, FileText, ShieldCheck } from 'lucide-react';
import type { LiveResponse, SignalStoreState } from './api.ts';
import { apiJson } from './api.ts';
import LiveTab from './components/LiveTab.tsx';
import BacktestTab from './components/BacktestTab.tsx';
import ReportsTab from './components/ReportsTab.tsx';
import SelfTestTab from './components/SelfTestTab.tsx';

type Tab = 'live' | 'backtest' | 'reports' | 'selftest';

export default function App() {
  const [tab, setTab] = useState<Tab>('live');
  const [interval, setIntervalValue] = useState('1h');
  const [realYieldDelta, setRealYieldDelta] = useState('');
  const [liveData, setLiveData] = useState<LiveResponse | null>(null);
  const [liveLoading, setLiveLoading] = useState(false);
  const [liveError, setLiveError] = useState<string | null>(null);
  const [store, setStore] = useState<SignalStoreState | null>(null);

  const fetchStore = useCallback(async () => {
    try {
      const s = await apiJson<SignalStoreState>('/api/signals');
      setStore(s);
    } catch {
      // ignore transient error
    }
  }, []);

  const fetchLive = useCallback(async () => {
    setLiveLoading(true);
    setLiveError(null);
    try {
      const qs = new URLSearchParams({ interval, limit: '350' });
      if (realYieldDelta.trim() !== '') qs.set('realYieldDelta', realYieldDelta.trim());
      const res = await apiJson<LiveResponse>(`/api/live?${qs.toString()}`);
      setLiveData(res);
    } catch (e) {
      setLiveError(e instanceof Error ? e.message : String(e));
    } finally {
      setLiveLoading(false);
    }
  }, [interval, realYieldDelta]);

  useEffect(() => {
    fetchLive();
    fetchStore();
  }, [fetchLive, fetchStore]);

  const navItems: Array<{ id: Tab; label: string; icon: typeof Activity }> = [
    { id: 'live', label: 'Live Signal Engine', icon: Activity },
    { id: 'backtest', label: 'Backtest & Quant ML', icon: BarChart3 },
    { id: 'reports', label: 'Audit & Research', icon: FileText },
    { id: 'selftest', label: 'Self-Test & Config', icon: ShieldCheck },
  ];

  return (
    <div className="min-h-screen bg-zinc-950 text-zinc-100">
      <header className="border-b border-zinc-800 bg-zinc-950/90 backdrop-blur">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-4 py-4 sm:px-6">
          <div>
            <h1 className="text-lg font-semibold tracking-tight text-zinc-100">
              XAUUSD Quant Signal Bot
            </h1>
            <p className="text-xs text-zinc-400">
              Closed-bar causal pipeline • Multi-feed failover • Anti-lookahead verified
            </p>
          </div>
          <nav className="flex flex-wrap gap-1.5">
            {navItems.map((item) => {
              const Icon = item.icon;
              const active = tab === item.id;
              return (
                <button
                  key={item.id}
                  onClick={() => setTab(item.id)}
                  className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition ${
                    active
                      ? 'bg-amber-500 text-zinc-950'
                      : 'border border-zinc-800 bg-zinc-900 text-zinc-300 hover:border-zinc-700 hover:text-zinc-100'
                  }`}
                >
                  <Icon className="h-3.5 w-3.5" />
                  {item.label}
                </button>
              );
            })}
          </nav>
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6">
        {tab === 'live' && (
          <LiveTab
            data={liveData}
            loading={liveLoading}
            error={liveError}
            interval={interval}
            setIntervalValue={setIntervalValue}
            realYieldDelta={realYieldDelta}
            setRealYieldDelta={setRealYieldDelta}
            onRefresh={fetchLive}
            onSignalStored={fetchStore}
          />
        )}
        {tab === 'backtest' && <BacktestTab />}
        {tab === 'reports' && <ReportsTab />}
        {tab === 'selftest' && <SelfTestTab store={store} onRefreshStore={fetchStore} />}
      </main>
    </div>
  );
}
