import crypto from 'node:crypto';
import { getConfig } from '../config.ts';
import { addCausalFeatures, checkBarFreshness, getIntervalMs } from '../dataPipeline.ts';
import { fetchOhlcvWithFailover } from '../multiFeedLoader.ts';
import { escapeHtml, sendTelegramMessage } from '../telegram.ts';
import type { FeatureBar } from '../types.ts';
import {
  computePastOnlyDonchian,
  formatUtcToWibSafe,
  normalizeEpochMs,
  readJsonState,
  writeJsonStateAtomic,
} from './stateIo.ts';

export const SIRINE_STATE_FILE = 'sirine_state.json';

export interface SirineEvent {
  event_id: string;
  kind: 'RSI_OVERBOUGHT' | 'RSI_OVERSOLD' | 'DONCHIAN55_BREAK_UP' | 'DONCHIAN55_BREAK_DOWN' | 'ATR_VOL_SPIKE';
  severity: 'HIGH' | 'EXTREME';
  bar_open_ts: string;
  bar_close_ts: string;
  price: number;
  detail: string;
}

export interface SirineState {
  sent_event_ids: string[];
  last_kind_ts: Record<string, number>;
  last_check_ts: string | null;
  last_events: SirineEvent[];
}

export interface SirineRunResult {
  engine: 'SIRINE-1';
  status: 'alert_sent' | 'no_extreme' | 'blocked_stale' | 'blocked_fallback' | 'duplicate_suppressed' | 'alert_ready_no_env' | 'telegram_error';
  source: string;
  bar_close_ts: string | null;
  events: SirineEvent[];
  reason: string;
}

function makeSirineId(kind: string, barCloseTs: string): string {
  return crypto.createHash('sha1').update(`SIRINE1|${kind}|${barCloseTs}`).digest('hex').slice(0, 14);
}

/**
 * Pure causal extreme-event detector on closed bar `idx` (strictly past-only Donchian-55, zero lookahead).
 */
export function detectSirineEvents(
  features: FeatureBar[],
  idx: number,
  timeframe = '1h'
): SirineEvent[] {
  const row = features[idx];
  if (!row) return [];
  const openMs = Date.parse(row.timestamp);
  if (!Number.isFinite(openMs)) return [];
  const closeIso = new Date(openMs + getIntervalMs(timeframe)).toISOString().replace(/\.\d{3}Z$/, 'Z');
  const events: SirineEvent[] = [];

  if (row.rsi !== null && Number.isFinite(row.rsi)) {
    if (row.rsi >= 75) {
      const kind = 'RSI_OVERBOUGHT';
      events.push({
        event_id: makeSirineId(kind, closeIso),
        kind,
        severity: row.rsi >= 82 ? 'EXTREME' : 'HIGH',
        bar_open_ts: row.timestamp,
        bar_close_ts: closeIso,
        price: Math.round(row.close * 100) / 100,
        detail: `RSI(14)=${row.rsi.toFixed(1)} (>=75 overbought)`,
      });
    } else if (row.rsi <= 25) {
      const kind = 'RSI_OVERSOLD';
      events.push({
        event_id: makeSirineId(kind, closeIso),
        kind,
        severity: row.rsi <= 18 ? 'EXTREME' : 'HIGH',
        bar_open_ts: row.timestamp,
        bar_close_ts: closeIso,
        price: Math.round(row.close * 100) / 100,
        detail: `RSI(14)=${row.rsi.toFixed(1)} (<=25 oversold)`,
      });
    }
  }

  // Strictly past-only Donchian-55 breakout (indices [idx-55 .. idx-1])
  const don = computePastOnlyDonchian(features, idx, 55);
  if (don) {
    if (row.close > don.high) {
      const kind = 'DONCHIAN55_BREAK_UP';
      events.push({
        event_id: makeSirineId(kind, closeIso),
        kind,
        severity: 'HIGH',
        bar_open_ts: row.timestamp,
        bar_close_ts: closeIso,
        price: Math.round(row.close * 100) / 100,
        detail: `Close ${row.close.toFixed(2)} > Donchian-55 high ${don.high.toFixed(2)}`,
      });
    } else if (row.close < don.low) {
      const kind = 'DONCHIAN55_BREAK_DOWN';
      events.push({
        event_id: makeSirineId(kind, closeIso),
        kind,
        severity: 'HIGH',
        bar_open_ts: row.timestamp,
        bar_close_ts: closeIso,
        price: Math.round(row.close * 100) / 100,
        detail: `Close ${row.close.toFixed(2)} < Donchian-55 low ${don.low.toFixed(2)}`,
      });
    }
  }

  if (row.atrZ !== null && Number.isFinite(row.atrZ) && row.atrZ >= 2.5) {
    const kind = 'ATR_VOL_SPIKE';
    events.push({
      event_id: makeSirineId(kind, closeIso),
      kind,
      severity: row.atrZ >= 3.2 ? 'EXTREME' : 'HIGH',
      bar_open_ts: row.timestamp,
      bar_close_ts: closeIso,
      price: Math.round(row.close * 100) / 100,
      detail: `ATR Z-score=${row.atrZ.toFixed(2)} (>=2.5 spike volatilitas)`,
    });
  }

  return events;
}

export function formatSirineAlertHtml(events: SirineEvent[], sourceName: string, offset: number): string {
  const first = events[0];
  const safeOffset = Number.isFinite(offset) ? offset : 0;
  const offSign = safeOffset >= 0 ? '+' : '';
  const calPrice = Math.round((first.price + safeOffset) * 100) / 100;
  const lines = [
    `🚨 <b>SIRINE-1 — ALERT PASAR EKSTREM XAUUSD H1</b>`,
    `<i>Peringatan volatilitas/ekstrem — BUKAN sinyal OP!</i>`,
    `Bar close: <code>${escapeHtml(first.bar_close_ts.slice(0, 16).replace('T', ' '))} UTC</code> (= ${escapeHtml(formatUtcToWibSafe(first.bar_close_ts))})`,
    `Harga ref: <b>${calPrice.toFixed(2)}</b> (source: <code>${escapeHtml(sourceName)}</code>, offset ${offSign}${safeOffset.toFixed(2)})`,
    ``,
    ...events.map((e) => `• <b>[${escapeHtml(e.severity)}] ${escapeHtml(e.kind)}</b>: ${escapeHtml(e.detail)}`),
  ];
  return lines.join('\n');
}

export async function runSirineEngine(): Promise<SirineRunResult> {
  const cfg = getConfig();
  const { bars, meta } = await fetchOhlcvWithFailover('1h', 240, true);
  if (meta.is_fallback_historical) {
    return {
      engine: 'SIRINE-1',
      status: 'blocked_fallback',
      source: meta.source_name,
      bar_close_ts: null,
      events: [],
      reason: 'Historical fallback CSV cannot trigger live extreme alerts',
    };
  }
  if (bars.length < 70) {
    return {
      engine: 'SIRINE-1',
      status: 'no_extreme',
      source: meta.source_name,
      bar_close_ts: null,
      events: [],
      reason: `Insufficient closed H1 bars (${bars.length} < 70)`,
    };
  }

  const features = addCausalFeatures(bars, cfg, meta.spot_spread);
  const idx = features.length - 1;
  const latest = features[idx];
  const fresh = checkBarFreshness(latest.timestamp, meta.actual_interval, cfg.hygiene.max_signal_age_bars);
  if (!fresh.fresh) {
    return {
      engine: 'SIRINE-1',
      status: 'blocked_stale',
      source: meta.source_name,
      bar_close_ts: fresh.closeUtc,
      events: [],
      reason: `Stale H1 bar (${fresh.ageMinutes}m > max ${fresh.maxAllowedMinutes}m)`,
    };
  }

  const events = detectSirineEvents(features, idx, meta.actual_interval);
  const rawState = readJsonState<Partial<SirineState>>(SIRINE_STATE_FILE, {});
  const state: SirineState = {
    sent_event_ids: Array.isArray(rawState.sent_event_ids) ? rawState.sent_event_ids.filter((x): x is string => typeof x === 'string') : [],
    last_kind_ts: rawState.last_kind_ts && typeof rawState.last_kind_ts === 'object' ? rawState.last_kind_ts : {},
    last_check_ts: typeof rawState.last_check_ts === 'string' ? rawState.last_check_ts : null,
    last_events: Array.isArray(rawState.last_events) ? rawState.last_events : [],
  };
  const nowIso = new Date().toISOString();

  if (events.length === 0) {
    writeJsonStateAtomic(SIRINE_STATE_FILE, {
      ...state,
      last_check_ts: nowIso,
      last_events: [],
    });
    return {
      engine: 'SIRINE-1',
      status: 'no_extreme',
      source: meta.source_name,
      bar_close_ts: fresh.closeUtc,
      events: [],
      reason: 'Normal range / no extreme threshold breached',
    };
  }

  // Cooldown 4h per event kind + event_id dedup
  const COOLDOWN_MS = 4 * 3600_000;
  const sentSet = new Set(state.sent_event_ids);
  const freshEvents = events.filter((e) => {
    if (sentSet.has(e.event_id)) return false;
    const prevMs = normalizeEpochMs(state.last_kind_ts[e.kind]);
    const curMs = Date.parse(e.bar_close_ts);
    if (prevMs !== null && curMs - prevMs < COOLDOWN_MS) return false;
    return true;
  });

  if (freshEvents.length === 0) {
    writeJsonStateAtomic(SIRINE_STATE_FILE, {
      ...state,
      last_check_ts: nowIso,
      last_events: events,
    });
    return {
      engine: 'SIRINE-1',
      status: 'duplicate_suppressed',
      source: meta.source_name,
      bar_close_ts: fresh.closeUtc,
      events,
      reason: 'All extreme events suppressed by dedup/4h cooldown',
    };
  }

  const html = formatSirineAlertHtml(freshEvents, meta.source_name, meta.calibration_offset);
  if (process.env.TELEGRAM_BOT_TOKEN && process.env.TELEGRAM_CHAT_ID) {
    const tg = await sendTelegramMessage(html, 3, { parseMode: 'HTML' });
    if (!tg.ok) {
      return {
        engine: 'SIRINE-1',
        status: 'telegram_error',
        source: meta.source_name,
        bar_close_ts: fresh.closeUtc,
        events: freshEvents,
        reason: tg.error ?? 'Telegram send failed',
      };
    }
    const nextIds = [...new Set([...state.sent_event_ids, ...freshEvents.map((e) => e.event_id)])].slice(-400);
    const nextKindTs = { ...state.last_kind_ts };
    for (const e of freshEvents) nextKindTs[e.kind] = Date.parse(e.bar_close_ts);
    writeJsonStateAtomic(SIRINE_STATE_FILE, {
      sent_event_ids: nextIds,
      last_kind_ts: nextKindTs,
      last_check_ts: nowIso,
      last_events: freshEvents,
    });
    return {
      engine: 'SIRINE-1',
      status: 'alert_sent',
      source: meta.source_name,
      bar_close_ts: fresh.closeUtc,
      events: freshEvents,
      reason: `Sent ${freshEvents.length} extreme alert(s) to Telegram`,
    };
  }

  // Dry-run without Telegram env: never poison sent_event_ids
  writeJsonStateAtomic(SIRINE_STATE_FILE, {
    ...state,
    last_check_ts: nowIso,
    last_events: freshEvents,
  });
  return {
    engine: 'SIRINE-1',
    status: 'alert_ready_no_env',
    source: meta.source_name,
    bar_close_ts: fresh.closeUtc,
    events: freshEvents,
    reason: 'Telegram env missing — preview logged without marking sent',
  };
}
