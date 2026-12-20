import { useEffect, useState } from 'react';
import { FileJson } from 'lucide-react';
import type { ReportSummary } from '../api.ts';
import { apiJson } from '../api.ts';

export default function ReportsTab() {
  const [reports, setReports] = useState<ReportSummary[]>([]);
  const [selectedId, setSelectedId] = useState<string>('');
  const [content, setContent] = useState<{ meta: ReportSummary; data: any } | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    apiJson<{ reports: ReportSummary[] }>('/api/reports')
      .then((res) => {
        setReports(res.reports);
        if (res.reports.length > 0) {
          const preferred =
            res.reports.find((r) => r.id.includes('audit_real_1h_2y_swing')) ?? res.reports[0];
          setSelectedId(preferred.id);
        }
      })
      .catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, []);

  useEffect(() => {
    if (!selectedId) return;
    setError(null);
    apiJson<{ meta: ReportSummary; data: any }>(`/api/reports/${encodeURIComponent(selectedId)}`)
      .then(setContent)
      .catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, [selectedId]);

  const auditList = reports.filter((r) => r.group === 'audit');
  const researchList = reports.filter((r) => r.group === 'research');

  const d = content?.data;

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-4">
      <div className="space-y-4 rounded-lg border border-zinc-800 bg-zinc-900/70 p-3 lg:col-span-1">
        <div>
          <div className="mb-2 px-1 text-xs font-semibold uppercase tracking-wide text-zinc-400">
            Audit Reports ({auditList.length})
          </div>
          <div className="space-y-1">
            {auditList.map((r) => (
              <button
                key={r.id}
                onClick={() => setSelectedId(r.id)}
                className={`flex w-full items-center gap-2 rounded px-2.5 py-1.5 text-left text-xs transition ${
                  selectedId === r.id
                    ? 'bg-amber-500/20 text-amber-200 border border-amber-500/40'
                    : 'text-zinc-300 hover:bg-zinc-800 border border-transparent'
                }`}
              >
                <FileJson className="h-3.5 w-3.5 shrink-0" />
                <span className="truncate font-mono">{r.title}</span>
              </button>
            ))}
          </div>
        </div>

        <div>
          <div className="mb-2 px-1 text-xs font-semibold uppercase tracking-wide text-zinc-400">
            Research Studies ({researchList.length})
          </div>
          <div className="max-h-96 space-y-1 overflow-y-auto pr-1">
            {researchList.map((r) => (
              <button
                key={r.id}
                onClick={() => setSelectedId(r.id)}
                className={`flex w-full items-center gap-2 rounded px-2.5 py-1.5 text-left text-xs transition ${
                  selectedId === r.id
                    ? 'bg-amber-500/20 text-amber-200 border border-amber-500/40'
                    : 'text-zinc-300 hover:bg-zinc-800 border border-transparent'
                }`}
              >
                <FileJson className="h-3.5 w-3.5 shrink-0" />
                <span className="truncate font-mono">{r.title}</span>
              </button>
            ))}
          </div>
        </div>
      </div>

      <div className="space-y-4 lg:col-span-3">
        {error && (
          <div className="rounded border border-rose-500/40 bg-rose-500/10 p-3 text-sm text-rose-200">
            {error}
          </div>
        )}

        {content && (
          <>
            <div className="rounded-lg border border-zinc-800 bg-zinc-900/70 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="font-mono text-base font-semibold text-zinc-100">
                    {content.meta.title}
                  </h2>
                  <p className="font-mono text-xs text-zinc-400">{content.meta.file}</p>
                </div>
                {d?.quality_gate && (
                  <span
                    className={`rounded border px-2.5 py-1 font-mono text-xs font-semibold ${
                      d.quality_gate.passed
                        ? 'border-emerald-500/40 bg-emerald-500/15 text-emerald-300'
                        : 'border-rose-500/40 bg-rose-500/15 text-rose-300'
                    }`}
                  >
                    GATE: {d.quality_gate.status}
                  </span>
                )}
              </div>

              {d?.overall && d?.out_of_sample && (
                <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
                  <div className="rounded border border-zinc-800 bg-zinc-950 p-3">
                    <div className="text-[11px] text-zinc-400">Overall PF / WR</div>
                    <div className="mt-1 font-mono text-lg text-zinc-100">
                      {d.overall.profit_factor} / {d.overall.win_rate}%
                    </div>
                    <div className="font-mono text-[11px] text-zinc-500">
                      n={d.overall.trades} trades
                    </div>
                  </div>
                  <div className="rounded border border-zinc-800 bg-zinc-950 p-3">
                    <div className="text-[11px] text-zinc-400">OOS Expectancy</div>
                    <div className="mt-1 font-mono text-lg text-amber-400">
                      {d.out_of_sample.expectancy_r}R
                    </div>
                    <div className="font-mono text-[11px] text-zinc-500">
                      n={d.out_of_sample.trades} | PF {d.out_of_sample.profit_factor}
                    </div>
                  </div>
                  <div className="rounded border border-zinc-800 bg-zinc-950 p-3">
                    <div className="text-[11px] text-zinc-400">Stress 2× OOS</div>
                    <div className="mt-1 font-mono text-lg text-zinc-100">
                      {d.stress_2x_out_of_sample?.expectancy_r ?? 'n/a'}R
                    </div>
                    <div className="font-mono text-[11px] text-zinc-500">
                      PF {d.stress_2x_out_of_sample?.profit_factor ?? 'n/a'}
                    </div>
                  </div>
                  <div className="rounded border border-zinc-800 bg-zinc-950 p-3">
                    <div className="text-[11px] text-zinc-400">MC P95 DD</div>
                    <div className="mt-1 font-mono text-lg text-sky-300">
                      {d.monte_carlo?.max_dd_p95_pct ?? 'n/a'}%
                    </div>
                    <div className="font-mono text-[11px] text-zinc-500">
                      Ruin: {d.monte_carlo?.ruin_probability_pct ?? 'n/a'}%
                    </div>
                  </div>
                </div>
              )}

              {d?.quality_gate?.reasons?.length > 0 && (
                <div className="mt-3 rounded border border-rose-500/30 bg-rose-500/10 p-2.5 text-xs text-rose-200">
                  {d.quality_gate.reasons.join(' • ')}
                </div>
              )}
            </div>

            <div className="rounded-lg border border-zinc-800 bg-zinc-900/70 p-4">
              <div className="mb-2 text-xs font-semibold uppercase tracking-wide text-zinc-400">
                Raw JSON Payload
              </div>
              <pre className="max-h-[32rem] overflow-auto rounded border border-zinc-800 bg-zinc-950 p-3 font-mono text-xs text-zinc-300">
                {JSON.stringify(content.data, null, 2)}
              </pre>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
