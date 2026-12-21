import fs from 'node:fs';
import path from 'node:path';
import { BOT_VERSION } from './config.ts';
import { escapeHtml } from './telegram.ts';
import { formatUtcToWibSafe, readJsonState } from './companions/stateIo.ts';

export interface EngineRow {
  engine: string;
  role: string;
  timeframe: string;
  sent_count: number;
  last_side: string | null;
  last_entry: number | null;
  last_sl: number | null;
  last_tp: number | null;
  last_rr: number | null;
  last_setup: string | null;
  last_bar_close_ts: string | null;
  updated_at: string | null;
  detail: string;
}

export interface JournalRecord {
  ts: string;
  engine: string;
  side: string;
  tf: string;
  entry: number;
  sl: number;
  tp: number;
  rr: number;
  setup: string;
  bar_close_ts: string;
}

export interface ScoreboardSnapshot {
  generated_at: string;
  generated_wib: string;
  version: string;
  macro_regime: string;
  macro_metrics: Array<{
    label: string;
    last_close: number | null;
    change_5d_pct: number | null;
    change_20d_pct: number | null;
    last_date_utc: string | null;
  }>;
  engines: EngineRow[];
  recent_journal: JournalRecord[];
  total_sent_signals: number;
}

function readJsonlTail(fileName: string, limit = 25): JournalRecord[] {
  const filePath = path.resolve(process.cwd(), fileName);
  try {
    if (!fs.existsSync(filePath)) return [];
    const raw = fs.readFileSync(filePath, 'utf-8').trim();
    if (!raw) return [];
    const lines = raw.split('\n').slice(-limit);
    const out: JournalRecord[] = [];
    for (const line of lines) {
      try {
        const obj = JSON.parse(line);
        if (!obj || typeof obj !== 'object') continue;
        if (typeof obj.entry !== 'number' || typeof obj.side !== 'string') continue;
        out.push({
          ts: String(obj.ts ?? obj.bar_close_ts ?? ''),
          engine: String(obj.engine ?? 'UNKNOWN'),
          side: String(obj.side),
          tf: String(obj.tf ?? obj.timeframe ?? '1H'),
          entry: Number(obj.entry),
          sl: Number(obj.sl ?? 0),
          tp: Number(obj.tp ?? 0),
          rr: Number(obj.rr ?? 0),
          setup: String(obj.setup ?? obj.engine ?? ''),
          bar_close_ts: String(obj.bar_close_ts ?? ''),
        });
      } catch {
        // skip malformed line
      }
    }
    return out;
  } catch {
    return [];
  }
}

function countIds(obj: any, key: string): number {
  return Array.isArray(obj?.[key]) ? obj[key].length : 0;
}

function numOrNull(v: unknown): number | null {
  return typeof v === 'number' && Number.isFinite(v) ? v : null;
}

function strOrNull(v: unknown): string | null {
  return typeof v === 'string' && v.trim() ? v : null;
}

function toSignalRow(engine: string, role: string, defaultTf: string, state: any, noteFallback: string): EngineRow {
  const sig = state?.last_signal && typeof state.last_signal === 'object' ? state.last_signal : null;
  return {
    engine,
    role,
    timeframe: strOrNull(sig?.tf ?? sig?.timeframe) ?? defaultTf,
    sent_count: countIds(state, 'sent_ids'),
    last_side: strOrNull(sig?.side ?? sig?.direction),
    last_entry: numOrNull(sig?.entry ?? sig?.entry_ref),
    last_sl: numOrNull(sig?.sl ?? sig?.stop_loss),
    last_tp: numOrNull(sig?.tp ?? sig?.take_profit_2),
    last_rr: numOrNull(sig?.rr),
    last_setup: strOrNull(sig?.setup),
    last_bar_close_ts: strOrNull(sig?.bar_close_ts ?? sig?.timestamp),
    updated_at: strOrNull(state?.updated_at),
    detail: sig ? `${sig.setup ?? sig.direction} @ ${Number(sig.entry ?? sig.entry_ref).toFixed(2)}` : noteFallback,
  };
}

export function buildScoreboardSnapshot(): ScoreboardSnapshot {
  const nowIso = new Date().toISOString();
  const main = readJsonState<any>('state_latest_signals.json', {});
  const sirine = readJsonState<any>('sirine_state.json', {});
  const fund1 = readJsonState<any>('fund1_state.json', {});
  const compare = readJsonState<any>('compare_state.json', {});
  const revo = readJsonState<any>('analyst_state.json', {});
  const nova = readJsonState<any>('nova_sqz_state.json', {});

  const sirineEvents = Array.isArray(sirine?.last_events) ? sirine.last_events : [];
  const sirineDetail =
    sirineEvents.length > 0
      ? sirineEvents.map((e: any) => String(e?.kind ?? '')).filter(Boolean).join(', ')
      : 'Normal range / tidak ada ekstrem';

  const novaSnap = nova?.last_snapshot;
  const novaFallback =
    novaSnap && typeof novaSnap.minCompressionRecent === 'number'
      ? `Coil=${novaSnap.minCompressionRecent.toFixed(2)}, TR=${Number(novaSnap.trMultiple ?? 0).toFixed(2)}x, CLV=${Number(novaSnap.clv ?? 0).toFixed(2)}`
      : 'Belum ada sinyal tersimpan';

  const engines: EngineRow[] = [
    toSignalRow('MAIN', 'EMA Pullback + MeanRev + HTF', '1H', main, 'Belum ada sinyal live tersimpan'),
    toSignalRow('NOVA-SQZ', 'Compression + VWAP + CLV (Mandiri)', '15M', nova, novaFallback),
    toSignalRow('REVO-ANALYST', 'BOS/CHoCH Structure Shift', '1H', revo, 'Belum ada sinyal struktur'),
    toSignalRow('COMPARE-BOT', 'TSMOM + Donchian-20', '1H', compare, 'Belum ada sinyal pembanding'),
    {
      engine: 'SIRINE-1',
      role: 'Radar Ekstrem (Non-OP)',
      timeframe: '1H',
      sent_count: countIds(sirine, 'sent_event_ids'),
      last_side: sirineEvents.length > 0 ? 'ALERT' : null,
      last_entry: sirineEvents.length > 0 ? numOrNull(sirineEvents[0]?.price) : null,
      last_sl: null,
      last_tp: null,
      last_rr: null,
      last_setup: sirineEvents.length > 0 ? sirineDetail : null,
      last_bar_close_ts: sirineEvents.length > 0 ? strOrNull(sirineEvents[0]?.bar_close_ts) : null,
      updated_at: strOrNull(sirine?.last_check_ts),
      detail: sirineDetail,
    },
    {
      engine: 'FUND-1',
      role: 'Rezim Makro Harian (Non-OP)',
      timeframe: '1D',
      sent_count: strOrNull(fund1?.last_sent_date) ? 1 : 0,
      last_side: strOrNull(fund1?.last_regime),
      last_entry: null,
      last_sl: null,
      last_tp: null,
      last_rr: null,
      last_setup: strOrNull(fund1?.last_sent_date) ? `Sent ${fund1.last_sent_date}` : null,
      last_bar_close_ts: null,
      updated_at: strOrNull(fund1?.last_report_ts),
      detail: strOrNull(fund1?.last_regime) ?? 'DATA_UNAVAILABLE',
    },
  ];

  const macroMetrics = Array.isArray(fund1?.metrics)
    ? fund1.metrics.map((m: any) => ({
        label: String(m?.label ?? m?.symbol ?? ''),
        last_close: numOrNull(m?.last_close),
        change_5d_pct: numOrNull(m?.change_5d_pct),
        change_20d_pct: numOrNull(m?.change_20d_pct),
        last_date_utc: strOrNull(m?.last_date_utc),
      }))
    : [];

  const mergedJournal = [
    ...readJsonlTail('analyst_journal.jsonl', 30),
    ...readJsonlTail('nova_sqz_journal.jsonl', 30),
  ]
    .sort((a, b) => Date.parse(b.ts) - Date.parse(a.ts))
    .slice(0, 30);

  const totalSent = engines
    .filter((e) => e.role.indexOf('Non-OP') === -1)
    .reduce((sum, e) => sum + e.sent_count, 0);

  return {
    generated_at: nowIso,
    generated_wib: formatUtcToWibSafe(nowIso),
    version: BOT_VERSION,
    macro_regime: strOrNull(fund1?.last_regime) ?? 'UNKNOWN',
    macro_metrics: macroMetrics,
    engines,
    recent_journal: mergedJournal,
    total_sent_signals: totalSent,
  };
}

export function formatScoreboardMarkdown(snap: ScoreboardSnapshot): string {
  const lines: string[] = [
    `## XAUUSD Quant Armada — Live Status (${snap.generated_wib})`,
    ``,
    `**Versi:** \`${snap.version}\` | **Rezim Makro (FUND-1):** \`${snap.macro_regime}\` | **Total Sinyal OP Tersimpan:** \`${snap.total_sent_signals}\``,
    ``,
    `| Mesin | Peran | TF | Terkirim | Arah/Status | Entry | SL | TP2 | R:R | Bar Close (WIB) |`,
    `| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |`,
  ];

  for (const e of snap.engines) {
    const entry = e.last_entry !== null ? e.last_entry.toFixed(2) : '-';
    const sl = e.last_sl !== null ? e.last_sl.toFixed(2) : '-';
    const tp = e.last_tp !== null ? e.last_tp.toFixed(2) : '-';
    const rr = e.last_rr !== null ? e.last_rr.toFixed(2) : '-';
    const barWib = e.last_bar_close_ts ? formatUtcToWibSafe(e.last_bar_close_ts) : '-';
    lines.push(
      `| **${e.engine}** | ${e.role} | \`${e.timeframe}\` | ${e.sent_count} | ${e.last_side ?? '-'} | ${entry} | ${sl} | ${tp} | ${rr} | ${barWib} |`
    );
  }

  if (snap.macro_metrics.length > 0) {
    lines.push(``, `### Makro Harian (FUND-1)`);
    for (const m of snap.macro_metrics) {
      const c5 = m.change_5d_pct !== null ? `${m.change_5d_pct >= 0 ? '+' : ''}${m.change_5d_pct.toFixed(2)}%` : 'n/a';
      const c20 = m.change_20d_pct !== null ? `${m.change_20d_pct >= 0 ? '+' : ''}${m.change_20d_pct.toFixed(2)}%` : 'n/a';
      lines.push(
        `- **${m.label}**: ${m.last_close !== null ? m.last_close.toFixed(2) : 'n/a'} (5d ${c5}, 20d ${c20}) [${m.last_date_utc ?? '-'}]`
      );
    }
  }

  if (snap.recent_journal.length > 0) {
    lines.push(``, `### Jurnal Sinyal Terbaru (Max 10)`);
    lines.push(`| Waktu (WIB) | Mesin | TF | Side | Entry | SL | TP | R:R | Setup |`);
    lines.push(`| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |`);
    for (const j of snap.recent_journal.slice(0, 10)) {
      lines.push(
        `| ${formatUtcToWibSafe(j.ts)} | ${j.engine} | \`${j.tf}\` | ${j.side} | ${j.entry.toFixed(2)} | ${j.sl.toFixed(2)} | ${j.tp.toFixed(2)} | ${j.rr.toFixed(2)} | ${j.setup.replace(/\|/g, '/')} |`
      );
    }
  }

  lines.push(
    ``,
    `> *Dashboard read-only otomatis dari branch \`state-data\` (tanpa secret). Bukan jaminan profit — selalu gunakan disiplin risiko/lot terkecil.*`
  );
  return lines.join('\n');
}

export function renderScoreboardHtml(snap: ScoreboardSnapshot): string {
  const macroBadgeClass =
    snap.macro_regime === 'GOLD_TAILWIND'
      ? 'badge-green'
      : snap.macro_regime === 'GOLD_HEADWIND' || snap.macro_regime === 'RISK_OFF_SPIKE'
        ? 'badge-amber'
        : 'badge-slate';

  const engineCards = snap.engines
    .map((e) => {
      const sideBadge =
        e.last_side === 'BUY'
          ? '<span class="badge badge-green">BUY</span>'
          : e.last_side === 'SELL'
            ? '<span class="badge badge-red">SELL</span>'
            : e.last_side
              ? `<span class="badge badge-amber">${escapeHtml(e.last_side)}</span>`
              : '<span class="badge badge-slate">WAIT</span>';
      const levels =
        e.last_entry !== null
          ? `<div class="levels"><span>Entry <b>${e.last_entry.toFixed(2)}</b></span><span>SL <b>${e.last_sl?.toFixed(2) ?? '-'}</b></span><span>TP <b>${e.last_tp?.toFixed(2) ?? '-'}</b></span><span>RR <b>${e.last_rr?.toFixed(2) ?? '-'}</b></span></div>`
          : `<div class="levels muted">${escapeHtml(e.detail)}</div>`;
      const barTime = e.last_bar_close_ts ? formatUtcToWibSafe(e.last_bar_close_ts) : e.updated_at ? `cek ${formatUtcToWibSafe(e.updated_at)}` : '-';
      return `<article class="card">
        <div class="card-head">
          <div>
            <h3>${escapeHtml(e.engine)} <span class="tf">${escapeHtml(e.timeframe)}</span></h3>
            <p class="role">${escapeHtml(e.role)}</p>
          </div>
          ${sideBadge}
        </div>
        ${levels}
        <div class="card-foot">
          <span>Terkirim: <b>${e.sent_count}</b></span>
          <span>${escapeHtml(barTime)}</span>
        </div>
      </article>`;
    })
    .join('\n');

  const macroRows = snap.macro_metrics
    .map((m) => {
      const c5 = m.change_5d_pct !== null ? `${m.change_5d_pct >= 0 ? '+' : ''}${m.change_5d_pct.toFixed(2)}%` : 'n/a';
      const c20 = m.change_20d_pct !== null ? `${m.change_20d_pct >= 0 ? '+' : ''}${m.change_20d_pct.toFixed(2)}%` : 'n/a';
      return `<div class="macro-item">
        <span class="macro-label">${escapeHtml(m.label)}</span>
        <span class="macro-val">${m.last_close !== null ? m.last_close.toFixed(2) : 'n/a'}</span>
        <span class="macro-delta">5d ${escapeHtml(c5)} · 20d ${escapeHtml(c20)}</span>
      </div>`;
    })
    .join('\n');

  const journalRows = snap.recent_journal
    .map((j) => {
      const cls = j.side === 'BUY' ? 'txt-green' : 'txt-red';
      return `<tr>
        <td>${escapeHtml(formatUtcToWibSafe(j.ts))}</td>
        <td><b>${escapeHtml(j.engine)}</b></td>
        <td>${escapeHtml(j.tf)}</td>
        <td class="${cls}"><b>${escapeHtml(j.side)}</b></td>
        <td>${j.entry.toFixed(2)}</td>
        <td>${j.sl.toFixed(2)}</td>
        <td>${j.tp.toFixed(2)}</td>
        <td>${j.rr.toFixed(2)}</td>
        <td>${escapeHtml(j.setup)}</td>
      </tr>`;
    })
    .join('\n');

  return `<!doctype html>
<html lang="id">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>XAUUSD Quant Armada — Live Scoreboard</title>
  <style>
    :root { color-scheme: dark; --bg:#0b1020; --panel:#131b31; --line:#24304f; --text:#e6ecf8; --muted:#93a4c7; --green:#22c55e; --red:#ef4444; --amber:#f59e0b; --accent:#38bdf8; }
    * { box-sizing: border-box; }
    body { margin:0; font-family: ui-sans-serif, system-ui, -apple-system, Segoe UI, Roboto, sans-serif; background: radial-gradient(circle at top, #172342, var(--bg) 55%); color: var(--text); padding: 20px; }
    .wrap { max-width: 1120px; margin: 0 auto; }
    header { display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:12px; margin-bottom:20px; padding-bottom:14px; border-bottom:1px solid var(--line); }
    h1 { margin:0; font-size:1.35rem; letter-spacing:0.2px; }
    .sub { color:var(--muted); font-size:0.85rem; margin:4px 0 0; }
    .pill-row { display:flex; flex-wrap:wrap; gap:8px; align-items:center; }
    .badge { display:inline-block; padding:4px 10px; border-radius:999px; font-size:0.75rem; font-weight:700; letter-spacing:0.4px; }
    .badge-green { background:rgba(34,197,94,.16); color:#4ade80; border:1px solid rgba(34,197,94,.35); }
    .badge-red { background:rgba(239,68,68,.16); color:#f87171; border:1px solid rgba(239,68,68,.35); }
    .badge-amber { background:rgba(245,158,11,.16); color:#fbbf24; border:1px solid rgba(245,158,11,.35); }
    .badge-slate { background:rgba(148,163,184,.14); color:#cbd5e1; border:1px solid rgba(148,163,184,.3); }
    .grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(290px,1fr)); gap:14px; margin-bottom:20px; }
    .card { background:var(--panel); border:1px solid var(--line); border-radius:12px; padding:14px 16px; }
    .card-head { display:flex; justify-content:space-between; align-items:flex-start; gap:8px; margin-bottom:10px; }
    .card h3 { margin:0; font-size:1rem; }
    .tf { color:var(--accent); font-size:0.75rem; font-weight:600; margin-left:6px; }
    .role { margin:3px 0 0; font-size:0.78rem; color:var(--muted); }
    .levels { display:flex; flex-wrap:wrap; gap:10px; font-size:0.84rem; padding:10px 0; border-top:1px solid rgba(255,255,255,.06); border-bottom:1px solid rgba(255,255,255,.06); }
    .levels.muted { color:var(--muted); }
    .card-foot { display:flex; justify-content:space-between; font-size:0.76rem; color:var(--muted); margin-top:10px; }
    .section { background:var(--panel); border:1px solid var(--line); border-radius:12px; padding:14px 16px; margin-bottom:18px; }
    .section h2 { margin:0 0 12px; font-size:1rem; }
    .macro-grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(200px,1fr)); gap:10px; }
    .macro-item { background:rgba(255,255,255,.03); border:1px solid var(--line); border-radius:10px; padding:10px 12px; display:flex; flex-direction:column; gap:4px; }
    .macro-label { font-size:0.76rem; color:var(--muted); }
    .macro-val { font-size:1.15rem; font-weight:700; }
    .macro-delta { font-size:0.75rem; color:var(--accent); }
    .table-wrap { overflow-x:auto; }
    table { width:100%; border-collapse:collapse; font-size:0.8rem; min-width:680px; }
    th, td { text-align:left; padding:8px 10px; border-bottom:1px solid var(--line); white-space:nowrap; }
    th { color:var(--muted); font-weight:600; }
    .txt-green { color:#4ade80; }
    .txt-red { color:#f87171; }
    footer { text-align:center; color:var(--muted); font-size:0.75rem; margin-top:20px; }
  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <div>
        <h1>XAUUSD Quant Armada — Live Scoreboard</h1>
        <p class="sub">Diperbarui: ${escapeHtml(snap.generated_wib)} · Versi ${escapeHtml(snap.version)} · Read-only (0 secret)</p>
      </div>
      <div class="pill-row">
        <span class="badge ${macroBadgeClass}">MAKRO: ${escapeHtml(snap.macro_regime)}</span>
        <span class="badge badge-slate">TOTAL OP: ${snap.total_sent_signals}</span>
      </div>
    </header>

    <section class="grid">${engineCards}</section>

    <section class="section">
      <h2>Konteks Makro Harian (FUND-1)</h2>
      <div class="macro-grid">${macroRows || '<p class="sub">Belum ada data makro.</p>'}</div>
    </section>

    <section class="section">
      <h2>Jurnal Sinyal Terbaru (Max 30)</h2>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Waktu (WIB)</th><th>Mesin</th><th>TF</th><th>Side</th><th>Entry</th><th>SL</th><th>TP</th><th>R:R</th><th>Setup</th></tr></thead>
          <tbody>${journalRows || '<tr><td colspan="9" class="sub">Belum ada riwayat jurnal tersimpan.</td></tr>'}</tbody>
        </table>
      </div>
    </section>

    <footer>Data diambil otomatis dari branch state-data. Bukan saran keuangan / tanpa jaminan profit — selalu kelola risiko &amp; gunakan akun demo atau lot terkecil.</footer>
  </div>
</body>
</html>`;
}

export function writeScoreboardArtifacts(outDir = 'public_scoreboard'): {
  snapshot: ScoreboardSnapshot;
  markdown: string;
  outDir: string;
} {
  const snapshot = buildScoreboardSnapshot();
  const markdown = formatScoreboardMarkdown(snapshot);
  const absDir = path.resolve(process.cwd(), outDir);
  fs.mkdirSync(absDir, { recursive: true });
  fs.writeFileSync(path.join(absDir, 'index.html'), renderScoreboardHtml(snapshot), 'utf-8');
  fs.writeFileSync(path.join(absDir, 'data.json'), JSON.stringify(snapshot, null, 2), 'utf-8');
  fs.writeFileSync(path.join(absDir, 'summary.md'), markdown, 'utf-8');
  return { snapshot, markdown, outDir: absDir };
}
