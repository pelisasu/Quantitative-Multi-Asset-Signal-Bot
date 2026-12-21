import { escapeHtml, sendTelegramMessage } from '../telegram.ts';
import { formatUtcToWibSafe, readJsonState, writeJsonStateAtomic } from './stateIo.ts';

export const FUND1_STATE_FILE = 'fund1_state.json';

export type MacroRegime =
  | 'GOLD_TAILWIND'
  | 'GOLD_HEADWIND'
  | 'RISK_OFF_SPIKE'
  | 'NEUTRAL'
  | 'DATA_UNAVAILABLE';

export interface MacroMetric {
  symbol: string;
  label: string;
  last_close: number | null;
  change_5d_pct: number | null;
  change_20d_pct: number | null;
  last_date_utc: string | null;
  error?: string;
}

export interface Fund1State {
  last_sent_date: string | null;
  last_regime: MacroRegime | null;
  last_report_ts: string | null;
  metrics: MacroMetric[];
}

export interface Fund1RunResult {
  engine: 'FUND-1';
  status: 'report_sent' | 'duplicate_daily_skipped' | 'report_ready_no_env' | 'data_unavailable' | 'telegram_error';
  regime: MacroRegime;
  score: number;
  summary: string;
  metrics: MacroMetric[];
}

async function fetchYahooDailyCloses(symbol: string, timeoutMs = 9000): Promise<MacroMetric> {
  const labelMap: Record<string, string> = {
    'DX-Y.NYB': 'DXY (USD Index)',
    '^TNX': 'US10Y Yield',
    '^VIX': 'VIX Volatility',
  };
  const label = labelMap[symbol] ?? symbol;
  const url = `https://query1.finance.yahoo.com/v8/finance/chart/${encodeURIComponent(symbol)}?range=2mo&interval=1d`;
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const res = await fetch(url, {
      headers: { 'User-Agent': 'Mozilla/5.0 XAUUSD-FUND1/5.0' },
      signal: ctrl.signal,
    });
    if (!res.ok) {
      return {
        symbol,
        label,
        last_close: null,
        change_5d_pct: null,
        change_20d_pct: null,
        last_date_utc: null,
        error: `HTTP ${res.status}`,
      };
    }
    const json = (await res.json()) as any;
    const result = json?.chart?.result?.[0];
    const tsArr: number[] = Array.isArray(result?.timestamp) ? result.timestamp : [];
    const closesRaw: unknown[] = Array.isArray(result?.indicators?.quote?.[0]?.close)
      ? result.indicators.quote[0].close
      : [];

    const valid: Array<{ ms: number; close: number }> = [];
    const nowDayUtc = Math.floor(Date.now() / 86_400_000) * 86_400_000;
    for (let i = 0; i < Math.min(tsArr.length, closesRaw.length); i++) {
      const ms = Number(tsArr[i]) * 1000;
      const c = Number(closesRaw[i]);
      if (!Number.isFinite(ms) || !Number.isFinite(c) || c <= 0) continue;
      // Strict anti-lookahead: ignore unfinished today's intraday daily bar
      if (ms >= nowDayUtc) continue;
      valid.push({ ms, close: c });
    }
    if (valid.length < 6) {
      return {
        symbol,
        label,
        last_close: null,
        change_5d_pct: null,
        change_20d_pct: null,
        last_date_utc: null,
        error: `Too few closed daily bars (${valid.length})`,
      };
    }
    const last = valid[valid.length - 1];
    const c5 = valid[Math.max(0, valid.length - 6)].close;
    const c20 = valid.length >= 21 ? valid[valid.length - 21].close : valid[0].close;
    return {
      symbol,
      label,
      last_close: Math.round(last.close * 100) / 100,
      change_5d_pct: Math.round(((last.close / c5 - 1) * 100) * 100) / 100,
      change_20d_pct: Math.round(((last.close / c20 - 1) * 100) * 100) / 100,
      last_date_utc: new Date(last.ms).toISOString().slice(0, 10),
    };
  } catch (err) {
    return {
      symbol,
      label,
      last_close: null,
      change_5d_pct: null,
      change_20d_pct: null,
      last_date_utc: null,
      error: err instanceof Error ? err.message : String(err),
    };
  } finally {
    clearTimeout(timer);
  }
}

/**
 * Pure deterministic macro classifier from closed daily DXY, US10Y, and VIX deltas.
 */
export function classifyMacroRegime(metrics: MacroMetric[]): {
  regime: MacroRegime;
  score: number;
  summary: string;
} {
  const bySym = new Map(metrics.map((m) => [m.symbol, m]));
  const dxy = bySym.get('DX-Y.NYB');
  const us10y = bySym.get('^TNX');
  const vix = bySym.get('^VIX');

  const available = [dxy, us10y, vix].filter((m) => m && m.change_5d_pct !== null);
  if (available.length === 0) {
    return {
      regime: 'DATA_UNAVAILABLE',
      score: 0,
      summary: 'Semua feed makro keyless gagal/rate-limit — tidak membuat klaim bias fiktif.',
    };
  }

  let score = 0;
  const reasons: string[] = [];

  if (dxy?.change_5d_pct !== null && dxy?.change_5d_pct !== undefined) {
    if (dxy.change_5d_pct <= -0.5) {
      score += 1;
      reasons.push(`DXY melemah (${dxy.change_5d_pct.toFixed(2)}% 5d)`);
    } else if (dxy.change_5d_pct >= 0.5) {
      score -= 1;
      reasons.push(`DXY menguat (+${dxy.change_5d_pct.toFixed(2)}% 5d)`);
    }
  }

  if (us10y?.change_5d_pct !== null && us10y?.change_5d_pct !== undefined) {
    if (us10y.change_5d_pct <= -2.0) {
      score += 1;
      reasons.push(`US10Y turun (${us10y.change_5d_pct.toFixed(2)}% 5d)`);
    } else if (us10y.change_5d_pct >= 2.0) {
      score -= 1;
      reasons.push(`US10Y naik (+${us10y.change_5d_pct.toFixed(2)}% 5d)`);
    }
  }

  const vixSpike =
    (vix?.last_close !== null && vix?.last_close !== undefined && vix.last_close >= 24) ||
    (vix?.change_5d_pct !== null && vix?.change_5d_pct !== undefined && vix.change_5d_pct >= 20);
  if (vixSpike) {
    reasons.push(`VIX tinggi (${vix?.last_close?.toFixed(2) ?? 'n/a'}, ${vix?.change_5d_pct?.toFixed(1) ?? 'n/a'}% 5d)`);
    return {
      regime: 'RISK_OFF_SPIKE',
      score,
      summary: `${reasons.join('; ')} — volatilitas lintas-aset tinggi, waspada spike emas.`,
    };
  }

  if (score >= 1) {
    return {
      regime: 'GOLD_TAILWIND',
      score,
      summary: `${reasons.join('; ')} — makro cenderung mendukung kenaikan emas (bukan sinyal OP).`,
    };
  }
  if (score <= -1) {
    return {
      regime: 'GOLD_HEADWIND',
      score,
      summary: `${reasons.join('; ')} — makro cenderung menekan emas (bukan sinyal OP).`,
    };
  }
  return {
    regime: 'NEUTRAL',
    score,
    summary: reasons.length > 0 ? reasons.join('; ') : 'DXY/US10Y/VIX dalam rentang netral (bukan sinyal OP).',
  };
}

export async function runFund1Engine(options?: { skipHttpIfFreshDaily?: boolean }): Promise<Fund1RunResult> {
  const state = readJsonState<Fund1State>(FUND1_STATE_FILE, {
    last_sent_date: null,
    last_regime: null,
    last_report_ts: null,
    metrics: [],
  });
  const nowIso = new Date().toISOString();
  const todayUtc = nowIso.slice(0, 10);

  if (options?.skipHttpIfFreshDaily && state.last_sent_date === todayUtc && state.last_report_ts) {
    const ageMs = Date.now() - Date.parse(state.last_report_ts);
    if (Number.isFinite(ageMs) && ageMs >= 0 && ageMs < 6 * 3600_000) {
      return {
        engine: 'FUND-1',
        status: 'duplicate_daily_skipped',
        regime: state.last_regime ?? 'NEUTRAL',
        score: 0,
        summary: 'Already sent today (fresh <6h) — skipped Yahoo HTTP fetch',
        metrics: state.metrics,
      };
    }
  }

  const metrics = await Promise.all([
    fetchYahooDailyCloses('DX-Y.NYB'),
    fetchYahooDailyCloses('^TNX'),
    fetchYahooDailyCloses('^VIX'),
  ]);
  const { regime, score, summary } = classifyMacroRegime(metrics);

  if (regime === 'DATA_UNAVAILABLE') {
    writeJsonStateAtomic(FUND1_STATE_FILE, {
      ...state,
      last_regime: regime,
      last_report_ts: nowIso,
      metrics,
    });
    return { engine: 'FUND-1', status: 'data_unavailable', regime, score, summary, metrics };
  }

  // Anti-spam: 1 daily digest unless regime flipped
  if (state.last_sent_date === todayUtc && state.last_regime === regime) {
    return { engine: 'FUND-1', status: 'duplicate_daily_skipped', regime, score, summary, metrics };
  }

  const lines = [
    `🌍 <b>FUND-1 — REZIM MAKRO EMAS (KEYLESS)</b>`,
    `<i>Konteks fundamental harian — BUKAN sinyal OP langsung.</i>`,
    `Waktu: <code>${escapeHtml(nowIso.slice(0, 16).replace('T', ' '))} UTC</code> (= ${escapeHtml(formatUtcToWibSafe(nowIso))})`,
    `Rezim: <b>${escapeHtml(regime)}</b> (skor ${score >= 0 ? '+' : ''}${score})`,
    ``,
    ...metrics.map((m) =>
      m.last_close !== null
        ? `• <b>${escapeHtml(m.label)}</b>: ${m.last_close.toFixed(2)} (5d ${m.change_5d_pct! >= 0 ? '+' : ''}${m.change_5d_pct!.toFixed(2)}%, 20d ${m.change_20d_pct! >= 0 ? '+' : ''}${m.change_20d_pct!.toFixed(2)}%) [${escapeHtml(m.last_date_utc ?? '')}]`
        : `• <b>${escapeHtml(m.label)}</b>: n/a (${escapeHtml(m.error ?? 'unavailable')})`
    ),
    ``,
    `Catatan: ${escapeHtml(summary)}`,
  ];

  if (process.env.TELEGRAM_BOT_TOKEN && process.env.TELEGRAM_CHAT_ID) {
    const tg = await sendTelegramMessage(lines.join('\n'), 3, { parseMode: 'HTML' });
    if (!tg.ok) {
      return {
        engine: 'FUND-1',
        status: 'telegram_error',
        regime,
        score,
        summary: tg.error ?? 'Telegram send failed',
        metrics,
      };
    }
    writeJsonStateAtomic(FUND1_STATE_FILE, {
      last_sent_date: todayUtc,
      last_regime: regime,
      last_report_ts: nowIso,
      metrics,
    });
    return { engine: 'FUND-1', status: 'report_sent', regime, score, summary, metrics };
  }

  writeJsonStateAtomic(FUND1_STATE_FILE, {
    ...state,
    last_regime: regime,
    last_report_ts: nowIso,
    metrics,
  });
  return { engine: 'FUND-1', status: 'report_ready_no_env', regime, score, summary, metrics };
}
