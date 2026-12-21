import { getConfig } from '../config.ts';
import {
  addCausalFeatures,
  checkBarFreshness,
  splitPriceIdentity,
} from '../dataPipeline.ts';
import { fetchOhlcvWithFailover } from '../multiFeedLoader.ts';
import { classifyRegime } from '../regimeEngine.ts';
import {
  SignalStore,
  buildSignal,
  checkEnvironment,
  formatAlertHtml,
} from '../signalHygiene.ts';
import { sendTelegramMessage } from '../telegram.ts';
import type { BuiltSignal, FeatureBar, PrimarySignal, RegimeResult } from '../types.ts';
import {
  computePastOnlyDonchian,
  normalizeEpochMs,
  readJsonState,
  writeJsonStateAtomic,
} from './stateIo.ts';

export const COMPARE_STATE_FILE = 'compare_state.json';

export interface CompareState {
  sent_ids: string[];
  last_timestamps: Record<string, number>;
  last_signal: BuiltSignal | null;
  updated_at: string | null;
}

export interface CompareRunResult {
  engine: 'COMPARE-BOT';
  status: 'signal_sent' | 'no_signal' | 'blocked_stale' | 'blocked_fallback' | 'blocked_env' | 'duplicate_suppressed' | 'signal_ready_no_env' | 'telegram_error';
  source: string;
  bar_close_ts: string | null;
  signal: BuiltSignal | null;
  reason: string;
}

function round2(n: number): number {
  return Math.round(n * 100) / 100;
}

/**
 * Independent TSMOM + past-only Donchian-20 breakout strategy (strictly causal, zero lookahead).
 * Distinct from main engine's trend_pullback / mean_reversion to serve as a true benchmark.
 */
export function evaluateCompareBreakout(
  features: FeatureBar[],
  idx: number,
  regime: RegimeResult
): PrimarySignal | null {
  if (idx < 25) return null;
  if (regime.regime === 'EXTREME_VOLATILITY') return null;

  const row = features[idx];
  if (!row || row.atr === null || !Number.isFinite(row.atr) || row.atr <= 0) return null;
  if (row.momentum10 === null || !Number.isFinite(row.momentum10)) return null;

  const don = computePastOnlyDonchian(features, idx, 20);
  if (!don) return null;

  let direction: 'BUY' | 'SELL' | null = null;
  if (row.close > don.high && row.momentum10 > 0) direction = 'BUY';
  else if (row.close < don.low && row.momentum10 < 0) direction = 'SELL';
  if (!direction) return null;

  const atr = row.atr;
  const entry = row.close;
  const slDist = 1.5 * atr;
  const tp1Dist = 1.5 * atr;
  const tp2Dist = 3.0 * atr;

  return {
    style: 'trend_pullback',
    regime: regime.regime,
    direction,
    entry_ref: round2(entry),
    stop_loss: round2(direction === 'BUY' ? entry - slDist : entry + slDist),
    take_profit_1: round2(direction === 'BUY' ? entry + tp1Dist : entry - tp1Dist),
    take_profit_2: round2(direction === 'BUY' ? entry + tp2Dist : entry - tp2Dist),
    atr: round2(atr),
    bar_index: idx,
    setup: `TSMOM+Donchian20 Breakout (${direction})`,
    reason: `close=${entry.toFixed(2)} broke past-only Donchian20 [${don.low.toFixed(2)}, ${don.high.toFixed(2)}], mom10=${(row.momentum10 * 100).toFixed(2)}%`,
  };
}

export async function runCompareEngine(interval = '1h'): Promise<CompareRunResult> {
  const cfg = getConfig();
  const { bars, meta } = await fetchOhlcvWithFailover(interval, 300, true);
  if (meta.is_fallback_historical) {
    return {
      engine: 'COMPARE-BOT',
      status: 'blocked_fallback',
      source: meta.source_name,
      bar_close_ts: null,
      signal: null,
      reason: 'Historical fallback CSV cannot emit live benchmark OP signals',
    };
  }
  if (bars.length < 60) {
    return {
      engine: 'COMPARE-BOT',
      status: 'no_signal',
      source: meta.source_name,
      bar_close_ts: null,
      signal: null,
      reason: `Insufficient closed bars (${bars.length} < 60)`,
    };
  }

  const features = addCausalFeatures(bars, cfg, meta.spot_spread);
  const idx = features.length - 1;
  const latest = features[idx];
  const fresh = checkBarFreshness(latest.timestamp, meta.actual_interval, cfg.hygiene.max_signal_age_bars);
  if (!fresh.fresh) {
    return {
      engine: 'COMPARE-BOT',
      status: 'blocked_stale',
      source: meta.source_name,
      bar_close_ts: fresh.closeUtc,
      signal: null,
      reason: `Stale bar (${fresh.ageMinutes}m > max ${fresh.maxAllowedMinutes}m)`,
    };
  }

  const env = checkEnvironment(features, idx, meta.spot_spread, cfg);
  if (!env.ok) {
    return {
      engine: 'COMPARE-BOT',
      status: 'blocked_env',
      source: meta.source_name,
      bar_close_ts: fresh.closeUtc,
      signal: null,
      reason: env.reasons.join('; '),
    };
  }

  const regime = classifyRegime(features, idx, meta.spot_spread, 300, cfg);
  const primary = evaluateCompareBreakout(features, idx, regime);
  if (!primary) {
    return {
      engine: 'COMPARE-BOT',
      status: 'no_signal',
      source: meta.source_name,
      bar_close_ts: fresh.closeUtc,
      signal: null,
      reason: 'No TSMOM + Donchian-20 breakout on latest closed bar',
    };
  }

  let off = 0;
  try {
    off = splitPriceIdentity(meta.raw_feed_price, meta.calibration_offset, cfg).calibration_offset;
  } catch {
    off = 0;
  }

  const signal = buildSignal(features, idx, primary, {
    symbol: 'XAUUSD',
    timeframe: meta.actual_interval.toUpperCase(),
    sourceName: `compare:${meta.source_name}`,
    calibrationOffset: off,
    isFallbackHistorical: false,
  });

  const persistedRaw = readJsonState<Partial<CompareState>>(COMPARE_STATE_FILE, {});
  const persisted: CompareState = {
    sent_ids: Array.isArray(persistedRaw.sent_ids) ? persistedRaw.sent_ids.filter((x): x is string => typeof x === 'string') : [],
    last_timestamps: persistedRaw.last_timestamps && typeof persistedRaw.last_timestamps === 'object' ? persistedRaw.last_timestamps : {},
    last_signal: persistedRaw.last_signal ?? null,
    updated_at: typeof persistedRaw.updated_at === 'string' ? persistedRaw.updated_at : null,
  };
  const normTs: Record<string, number> = {};
  for (const [k, v] of Object.entries(persisted.last_timestamps)) {
    const ms = normalizeEpochMs(v);
    if (ms !== null) normTs[k] = ms;
  }

  const store = new SignalStore();
  store.hydrateState(persisted.sent_ids, normTs);
  const accepted = store.accept(signal, cfg, { enforceFreshness: true });
  if (!accepted.accepted) {
    return {
      engine: 'COMPARE-BOT',
      status: 'duplicate_suppressed',
      source: meta.source_name,
      bar_close_ts: signal.bar_close_ts,
      signal,
      reason: accepted.reason,
    };
  }

  const html = `📊 <b>[COMPARE-BOT / PEMBANDING INDEPENDEN]</b>\n${formatAlertHtml(signal)}`;
  const nowIso = new Date().toISOString();

  if (process.env.TELEGRAM_BOT_TOKEN && process.env.TELEGRAM_CHAT_ID) {
    const tg = await sendTelegramMessage(html, 3, { parseMode: 'HTML' });
    if (!tg.ok) {
      return {
        engine: 'COMPARE-BOT',
        status: 'telegram_error',
        source: meta.source_name,
        bar_close_ts: signal.bar_close_ts,
        signal,
        reason: tg.error ?? 'Telegram send failed',
      };
    }
    const key = `${signal.symbol}|${signal.timeframe.toUpperCase()}|${signal.direction}`;
    writeJsonStateAtomic(COMPARE_STATE_FILE, {
      sent_ids: [...new Set([...persisted.sent_ids, signal.signal_id])].slice(-500),
      last_timestamps: { ...normTs, [key]: Date.parse(signal.timestamp) },
      last_signal: signal,
      updated_at: nowIso,
    });
    return {
      engine: 'COMPARE-BOT',
      status: 'signal_sent',
      source: meta.source_name,
      bar_close_ts: signal.bar_close_ts,
      signal,
      reason: `Sent benchmark signal ${signal.signal_id}`,
    };
  }

  writeJsonStateAtomic(COMPARE_STATE_FILE, {
    sent_ids: persisted.sent_ids,
    last_timestamps: normTs,
    last_signal: signal,
    updated_at: nowIso,
  });
  return {
    engine: 'COMPARE-BOT',
    status: 'signal_ready_no_env',
    source: meta.source_name,
    bar_close_ts: signal.bar_close_ts,
    signal,
    reason: 'Telegram env missing — preview ready without marking sent',
  };
}
