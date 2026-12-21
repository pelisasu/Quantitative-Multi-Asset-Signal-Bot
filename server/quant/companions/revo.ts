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
import { computeHtfContext } from '../strategies.ts';
import { escapeHtml, sendTelegramMessage } from '../telegram.ts';
import type { BuiltSignal, FeatureBar, PrimarySignal, RegimeResult } from '../types.ts';
import {
  appendJsonlLine,
  normalizeEpochMs,
  readJsonState,
  writeJsonStateAtomic,
} from './stateIo.ts';

export const ANALYST_STATE_FILE = 'analyst_state.json';
export const ANALYST_JOURNAL_FILE = 'analyst_journal.jsonl';
export const MAIN_STATE_FILE = 'state_latest_signals.json';

export interface AnalystState {
  sent_ids: string[];
  last_timestamps: Record<string, number>;
  last_signal: BuiltSignal | null;
  updated_at: string | null;
}

export interface RevoRunResult {
  engine: 'REVO-ANALYST';
  status: 'signal_sent' | 'no_signal' | 'blocked_stale' | 'blocked_fallback' | 'blocked_env' | 'duplicate_suppressed' | 'signal_ready_no_env' | 'telegram_error';
  source: string;
  bar_close_ts: string | null;
  signal: BuiltSignal | null;
  double_exposure_note: string | null;
  reason: string;
}

function round2(n: number): number {
  return Math.round(n * 100) / 100;
}

/**
 * Strictly causal Market Structure Shift (BOS/CHoCH) using past-only swing levels
 * (bars[i].swingHigh/swingLow are computed purely over [i - (2*sw+1), i - 1] in dataPipeline.ts).
 */
export function evaluateRevoStructure(
  features: FeatureBar[],
  idx: number,
  regime: RegimeResult
): PrimarySignal | null {
  if (idx < 30 || regime.regime === 'EXTREME_VOLATILITY') return null;
  const row = features[idx];
  const prev = features[idx - 1];
  if (!row || !prev) return null;
  if (row.atr === null || !Number.isFinite(row.atr) || row.atr <= 0) return null;
  if (row.swingHigh === null || row.swingLow === null) return null;
  if (prev.swingHigh === null || prev.swingLow === null) return null;
  if (row.emaFast === null || row.emaSlow === null) return null;
  if (row.rsi === null || !Number.isFinite(row.rsi)) return null;

  // Require fresh breakout crossing above/below prior causal swing level + candle body conviction
  const body = Math.abs(row.close - row.open);
  if (body < 0.25 * row.atr) return null;

  let direction: 'BUY' | 'SELL' | null = null;
  let structureTag = '';
  if (prev.close <= row.swingHigh && row.close > row.swingHigh && row.close > row.open && row.rsi < 72) {
    direction = 'BUY';
    structureTag = row.emaFast >= row.emaSlow ? 'Bullish BOS' : 'Bullish CHoCH';
  } else if (prev.close >= row.swingLow && row.close < row.swingLow && row.close < row.open && row.rsi > 28) {
    direction = 'SELL';
    structureTag = row.emaFast <= row.emaSlow ? 'Bearish BOS' : 'Bearish CHoCH';
  }
  if (!direction) return null;

  const atr = row.atr;
  const entry = row.close;
  const slDist = 1.4 * atr;
  const tp1Dist = 1.2 * atr;
  const tp2Dist = 2.8 * atr;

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
    setup: `${structureTag} (${direction})`,
    reason: `Closed body crossed past swing level (${direction === 'BUY' ? row.swingHigh.toFixed(2) : row.swingLow.toFixed(2)}), RSI=${row.rsi.toFixed(1)}`,
  };
}

function checkDoubleExposure(revoSig: BuiltSignal): string | null {
  const mainState = readJsonState<{ last_signal?: BuiltSignal | null }>(MAIN_STATE_FILE, {});
  const mainSig = mainState.last_signal;
  if (!mainSig || !mainSig.bar_close_ts) return null;
  const ageMs = Date.now() - Date.parse(mainSig.bar_close_ts);
  if (!Number.isFinite(ageMs) || ageMs > 12 * 3600_000) return null;
  if (mainSig.direction === revoSig.direction) {
    return `SEARAH dengan bot utama (${mainSig.direction} @ ${mainSig.entry_ref}) — jaga total risiko (hindari double-exposure!)`;
  }
  return `BERLAWANAN dengan bot utama (${mainSig.direction} @ ${mainSig.entry_ref}) — konflik arah, kurangi ukuran lot atau tunggu.`;
}

export async function runRevoAnalystEngine(interval = '1h'): Promise<RevoRunResult> {
  const cfg = getConfig();
  const { bars, meta } = await fetchOhlcvWithFailover(interval, 300, true);
  if (meta.is_fallback_historical) {
    return {
      engine: 'REVO-ANALYST',
      status: 'blocked_fallback',
      source: meta.source_name,
      bar_close_ts: null,
      signal: null,
      double_exposure_note: null,
      reason: 'Historical fallback CSV cannot emit live analyst opinions',
    };
  }
  if (bars.length < 60) {
    return {
      engine: 'REVO-ANALYST',
      status: 'no_signal',
      source: meta.source_name,
      bar_close_ts: null,
      signal: null,
      double_exposure_note: null,
      reason: `Insufficient closed bars (${bars.length} < 60)`,
    };
  }

  const features = addCausalFeatures(bars, cfg, meta.spot_spread);
  const idx = features.length - 1;
  const latest = features[idx];
  const fresh = checkBarFreshness(latest.timestamp, meta.actual_interval, cfg.hygiene.max_signal_age_bars);
  if (!fresh.fresh) {
    return {
      engine: 'REVO-ANALYST',
      status: 'blocked_stale',
      source: meta.source_name,
      bar_close_ts: fresh.closeUtc,
      signal: null,
      double_exposure_note: null,
      reason: `Stale bar (${fresh.ageMinutes}m > max ${fresh.maxAllowedMinutes}m)`,
    };
  }

  const env = checkEnvironment(features, idx, meta.spot_spread, cfg);
  if (!env.ok) {
    return {
      engine: 'REVO-ANALYST',
      status: 'blocked_env',
      source: meta.source_name,
      bar_close_ts: fresh.closeUtc,
      signal: null,
      double_exposure_note: null,
      reason: env.reasons.join('; '),
    };
  }

  const regime = classifyRegime(features, idx, meta.spot_spread, 300, cfg);
  const primary = evaluateRevoStructure(features, idx, regime);
  if (!primary) {
    return {
      engine: 'REVO-ANALYST',
      status: 'no_signal',
      source: meta.source_name,
      bar_close_ts: fresh.closeUtc,
      signal: null,
      double_exposure_note: null,
      reason: 'No fresh BOS/CHoCH structure shift on latest closed bar',
    };
  }

  const htf = computeHtfContext(bars, meta.actual_interval);
  primary.htf_bias = htf.bias;
  primary.htf_aligned =
    htf.bias === 'NEUTRAL'
      ? null
      : (primary.direction === 'BUY' && htf.bias === 'BULL') ||
        (primary.direction === 'SELL' && htf.bias === 'BEAR');
  primary.htf_note = htf.note;

  let off = 0;
  try {
    off = splitPriceIdentity(meta.raw_feed_price, meta.calibration_offset, cfg).calibration_offset;
  } catch {
    off = 0;
  }

  const signal = buildSignal(features, idx, primary, {
    symbol: 'XAUUSD',
    timeframe: meta.actual_interval.toUpperCase(),
    sourceName: `revo:${meta.source_name}`,
    calibrationOffset: off,
    isFallbackHistorical: false,
  });

  const persistedRaw = readJsonState<Partial<AnalystState>>(ANALYST_STATE_FILE, {});
  const persisted: AnalystState = {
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
      engine: 'REVO-ANALYST',
      status: 'duplicate_suppressed',
      source: meta.source_name,
      bar_close_ts: signal.bar_close_ts,
      signal,
      double_exposure_note: null,
      reason: accepted.reason,
    };
  }

  const exposureNote = checkDoubleExposure(signal);
  const exposureLine = exposureNote ? `\n⚠️ <b>Exposure</b>: ${escapeHtml(exposureNote)}` : '';
  const html = `🧠 <b>[REVO-ANALYST / OPINI INDEPENDEN]</b>\n${formatAlertHtml(signal)}${exposureLine}`;
  const nowIso = new Date().toISOString();

  if (process.env.TELEGRAM_BOT_TOKEN && process.env.TELEGRAM_CHAT_ID) {
    const tg = await sendTelegramMessage(html, 3, { parseMode: 'HTML' });
    if (!tg.ok) {
      return {
        engine: 'REVO-ANALYST',
        status: 'telegram_error',
        source: meta.source_name,
        bar_close_ts: signal.bar_close_ts,
        signal,
        double_exposure_note: exposureNote,
        reason: tg.error ?? 'Telegram send failed',
      };
    }
    const key = `${signal.symbol}|${signal.timeframe.toUpperCase()}|${signal.direction}`;
    writeJsonStateAtomic(ANALYST_STATE_FILE, {
      sent_ids: [...new Set([...persisted.sent_ids, signal.signal_id])].slice(-500),
      last_timestamps: { ...normTs, [key]: Date.parse(signal.timestamp) },
      last_signal: signal,
      updated_at: nowIso,
    });
    appendJsonlLine(ANALYST_JOURNAL_FILE, {
      ts: nowIso,
      engine: 'REVO-ANALYST',
      signal_id: signal.signal_id,
      dedup_key: signal.dedup_key,
      symbol: signal.symbol,
      tf: signal.tf,
      side: signal.side,
      entry: signal.entry,
      sl: signal.sl,
      tp: signal.tp,
      rr: signal.rr,
      setup: signal.setup,
      htf_bias: htf.bias,
      double_exposure_note: exposureNote,
      bar_close_ts: signal.bar_close_ts,
    });
    return {
      engine: 'REVO-ANALYST',
      status: 'signal_sent',
      source: meta.source_name,
      bar_close_ts: signal.bar_close_ts,
      signal,
      double_exposure_note: exposureNote,
      reason: `Sent Revo Analyst opinion ${signal.signal_id}`,
    };
  }

  writeJsonStateAtomic(ANALYST_STATE_FILE, {
    sent_ids: persisted.sent_ids,
    last_timestamps: normTs,
    last_signal: signal,
    updated_at: nowIso,
  });
  return {
    engine: 'REVO-ANALYST',
    status: 'signal_ready_no_env',
    source: meta.source_name,
    bar_close_ts: signal.bar_close_ts,
    signal,
    double_exposure_note: exposureNote,
    reason: 'Telegram env missing — preview ready without marking sent',
  };
}
