import crypto from 'node:crypto';
import { getConfig } from './config.ts';
import { checkBarFreshness, getIntervalMs } from './dataPipeline.ts';
import { escapeHtml } from './telegram.ts';
import type { BuiltSignal, FeatureBar, PrimarySignal, QuantConfig } from './types.ts';

function round2(n: number): number {
  return Math.round(n * 100) / 100;
}

export const REQUIRED_SIGNAL_FIELDS: (keyof BuiltSignal)[] = [
  'timestamp',
  'bar_close_ts',
  'symbol',
  'timeframe',
  'tf',
  'regime',
  'style',
  'direction',
  'side',
  'entry_ref',
  'entry',
  'stop_loss',
  'sl',
  'take_profit_1',
  'take_profit_2',
  'tp',
  'rr',
  'atr',
  'signal_id',
  'dedup_key',
];

export function makeSignalId(
  symbol: string,
  timeframe: string,
  barCloseTs: string,
  direction: string
): string {
  return crypto
    .createHash('sha1')
    .update(`${symbol}|${timeframe}|${barCloseTs}|${direction}`)
    .digest('hex')
    .slice(0, 16);
}

/**
 * Build a full canonical signal packet (INV-01 / INV-02 / INV-04) and consistently
 * shift entry/SL/TP1/TP2 by calibrationOffset while preserving raw_entry_ref.
 */
export function buildSignal(
  df: FeatureBar[],
  idx: number,
  sig: PrimarySignal,
  opts: {
    symbol?: string;
    timeframe?: string;
    metaProbability?: number;
    sourceName?: string;
    calibrationOffset?: number;
    isFallbackHistorical?: boolean;
  } = {}
): BuiltSignal {
  const symbol = opts.symbol ?? 'XAUUSD';
  const timeframe = (opts.timeframe ?? 'H1').toUpperCase();
  const openMs = Date.parse(df[idx].timestamp);
  const barTs = new Date(openMs).toISOString().replace(/\.\d{3}Z$/, 'Z');
  const barCloseTs = Number.isFinite(openMs)
    ? new Date(openMs + getIntervalMs(timeframe)).toISOString().replace(/\.\d{3}Z$/, 'Z')
    : barTs;

  const rawOff = opts.calibrationOffset ?? 0;
  const off = Number.isFinite(rawOff) ? round2(rawOff) : 0;

  const entry = round2(sig.entry_ref + off);
  const sl = round2(sig.stop_loss + off);
  const tp1 = round2(sig.take_profit_1 + off);
  const tp2 = round2(sig.take_profit_2 + off);
  const risk = Math.abs(entry - sl);
  const reward = Math.abs(tp2 - entry);
  const rr = risk > 0 && Number.isFinite(reward / risk) ? round2(reward / risk) : 0;

  const signalId = makeSignalId(symbol, timeframe, barCloseTs, sig.direction);
  const dedupKey = `${symbol}:${timeframe}:${barCloseTs}:${sig.direction}:${signalId}`;

  const out: BuiltSignal = {
    ...sig,
    raw_entry_ref: sig.entry_ref,
    entry_ref: entry,
    entry,
    stop_loss: sl,
    sl,
    take_profit_1: tp1,
    take_profit_2: tp2,
    tp: tp2,
    rr,
    timestamp: barTs,
    bar_close_ts: barCloseTs,
    symbol,
    timeframe,
    tf: timeframe,
    side: sig.direction,
    signal_id: signalId,
    dedup_key: dedupKey,
    bar_index: idx,
    source_name: opts.sourceName ?? 'unknown',
    calibration_offset: off,
    is_fallback_historical: opts.isFallbackHistorical ?? false,
  };
  if (opts.metaProbability !== undefined && Number.isFinite(opts.metaProbability)) {
    out.meta_probability = Math.round(opts.metaProbability * 10000) / 10000;
  }
  return out;
}

export function validatePriceOrder(
  sig: Pick<
    BuiltSignal,
    'direction' | 'entry_ref' | 'stop_loss' | 'take_profit_1' | 'take_profit_2'
  >
): boolean {
  const { entry_ref: e, stop_loss: sl, take_profit_1: t1, take_profit_2: t2 } = sig;
  if (
    !Number.isFinite(e) ||
    !Number.isFinite(sl) ||
    !Number.isFinite(t1) ||
    !Number.isFinite(t2) ||
    e <= 0 ||
    sl <= 0 ||
    t1 <= 0 ||
    t2 <= 0
  ) {
    return false;
  }
  if (sig.direction === 'BUY') return sl < e && e < t1 && t1 < t2;
  if (sig.direction === 'SELL') return sl > e && e > t1 && t1 > t2;
  return false;
}

export function checkEnvironment(
  df: FeatureBar[],
  idx: number,
  spread: number | null = null,
  cfg: QuantConfig = getConfig()
): { ok: boolean; reasons: string[] } {
  const row = df[idx];
  const reasons: string[] = [];
  if (!row) {
    return { ok: false, reasons: ['Missing bar row'] };
  }
  if (row.atr === null || !Number.isFinite(row.atr) || row.atr <= 0) {
    reasons.push('atr unavailable or <= 0');
  }
  if (row.atrZ !== null && row.atrZ !== undefined && row.atrZ >= cfg.hygiene.atr_spike_z) {
    reasons.push(`atr_z=${row.atrZ.toFixed(2)} extreme (>= ${cfg.hygiene.atr_spike_z})`);
  }
  const maxSpread = cfg.regime.base_spread_xau * cfg.hygiene.spread_cap_ratio;
  if (spread !== null && Number.isFinite(spread) && spread > maxSpread) {
    reasons.push(`spread=${spread.toFixed(2)} abnormal (> ${maxSpread.toFixed(2)})`);
  }
  return { ok: reasons.length === 0, reasons };
}

export class SignalStore {
  private signals: BuiltSignal[] = [];
  private lastTimestampMs: Record<string, number> = {};
  private sentAlertIds = new Set<string>();

  isDuplicate(signalId: string): boolean {
    return this.signals.some((s) => s.signal_id === signalId);
  }

  isAlertSent(signalId: string): boolean {
    return this.sentAlertIds.has(signalId);
  }

  markAlertSent(signalId: string): void {
    this.sentAlertIds.add(signalId);
  }

  /**
   * Restore persisted dedup IDs and cooldown timestamps from disk (used by CLI across runs).
   */
  hydrateState(sentIds: string[], lastTimestamps: Record<string, number>): void {
    for (const id of sentIds) {
      if (typeof id === 'string' && id.trim().length > 0) {
        this.sentAlertIds.add(id.trim());
      }
    }
    for (const [key, ms] of Object.entries(lastTimestamps)) {
      if (typeof ms === 'number' && Number.isFinite(ms) && ms > 0) {
        const prev = this.lastTimestampMs[key];
        this.lastTimestampMs[key] = prev !== undefined ? Math.max(prev, ms) : ms;
      }
    }
  }

  /**
   * Timestamp + timeframe aware cooldown (immune to rolling-window array index resets).
   */
  cooldownOk(
    symbol: string,
    timeframe: string,
    direction: string,
    barTimestampIso: string,
    cfg: QuantConfig = getConfig()
  ): boolean {
    const key = `${symbol}|${timeframe.toUpperCase()}|${direction}`;
    const lastMs = this.lastTimestampMs[key];
    if (lastMs === undefined) return true;
    const curMs = Date.parse(barTimestampIso);
    if (!Number.isFinite(curMs)) return false;
    const minDeltaMs = Math.floor(cfg.hygiene.cooldown_bars) * getIntervalMs(timeframe);
    return curMs - lastMs >= minDeltaMs;
  }

  accept(
    sig: BuiltSignal,
    cfg: QuantConfig = getConfig(),
    opts: { enforceFreshness?: boolean; nowMs?: number } = {}
  ): { accepted: boolean; reason: string } {
    for (const f of REQUIRED_SIGNAL_FIELDS) {
      if (sig[f] === undefined || sig[f] === null || sig[f] === '') {
        return { accepted: false, reason: `Missing required field: ${f}` };
      }
    }
    if (!Number.isFinite(sig.atr) || sig.atr <= 0) {
      return { accepted: false, reason: 'Invalid ATR (must be finite and > 0)' };
    }
    if (!Number.isFinite(sig.rr) || sig.rr <= 0) {
      return { accepted: false, reason: 'Invalid R:R (must be finite and > 0)' };
    }
    if (!Number.isFinite(Date.parse(sig.timestamp))) {
      return { accepted: false, reason: 'Invalid bar timestamp' };
    }
    if (sig.is_fallback_historical && opts.enforceFreshness) {
      return { accepted: false, reason: 'Historical fallback dataset cannot emit live OP signal' };
    }
    if (!validatePriceOrder(sig)) {
      return { accepted: false, reason: 'Invalid price order (SL/Entry/TP1/TP2)' };
    }
    if (opts.enforceFreshness) {
      const fresh = checkBarFreshness(
        sig.timestamp,
        sig.timeframe,
        cfg.hygiene.max_signal_age_bars,
        opts.nowMs
      );
      if (fresh.isUnclosed) {
        return { accepted: false, reason: 'Unclosed forming bar blocked (INV-01 NO_LOOKAHEAD)' };
      }
      if (!fresh.fresh) {
        return {
          accepted: false,
          reason: `Stale signal (${fresh.ageMinutes}m > max ${fresh.maxAllowedMinutes}m)`,
        };
      }
    }
    if (this.isDuplicate(sig.signal_id)) {
      return { accepted: false, reason: 'Duplicate signal_id (anti-spam)' };
    }
    if (!this.cooldownOk(sig.symbol, sig.timeframe, sig.direction, sig.timestamp, cfg)) {
      return {
        accepted: false,
        reason: `Cooldown ${Math.floor(cfg.hygiene.cooldown_bars)} ${sig.timeframe} bars not elapsed`,
      };
    }
    this.signals.push(sig);
    this.lastTimestampMs[`${sig.symbol}|${sig.timeframe.toUpperCase()}|${sig.direction}`] =
      Date.parse(sig.timestamp);
    return { accepted: true, reason: 'ok' };
  }

  getState() {
    return {
      signals: [...this.signals].reverse(),
      last_timestamps: Object.fromEntries(
        Object.entries(this.lastTimestampMs).map(([k, ms]) => [k, new Date(ms).toISOString()])
      ),
      alerts_sent_count: this.sentAlertIds.size,
      total_accepted: this.signals.length,
    };
  }

  clear() {
    this.signals = [];
    this.lastTimestampMs = {};
    this.sentAlertIds.clear();
  }
}

export function formatUtcToWib(isoUtc: string): string {
  const ms = Date.parse(isoUtc);
  if (!Number.isFinite(ms)) return 'n/a';
  const wib = new Date(ms + 7 * 3600_000);
  return `${wib.toISOString().slice(0, 16).replace('T', ' ')} WIB`;
}

function getExecMaxMinutes(timeframe: string): number {
  const tfUpper = timeframe.toUpperCase();
  if (tfUpper === 'M5' || tfUpper === '5M') return 6;
  if (tfUpper === 'M15' || tfUpper === '15M') return 18;
  if (tfUpper === 'M30' || tfUpper === '30M') return 35;
  if (tfUpper === 'H4' || tfUpper === '4H') return 120;
  return 90;
}

export function formatAlert(sig: BuiltSignal): string {
  const arrow = sig.direction === 'BUY' ? '🟢' : '🔴';
  const meta =
    sig.meta_probability !== undefined ? ` | meta_p=${sig.meta_probability.toFixed(2)}` : '';
  const offSign = sig.calibration_offset >= 0 ? '+' : '';
  const tfUpper = sig.timeframe.toUpperCase();
  const execMaxMin = getExecMaxMinutes(tfUpper);

  const openMs = Date.parse(sig.timestamp);
  const closeIso =
    sig.bar_close_ts && Number.isFinite(Date.parse(sig.bar_close_ts))
      ? sig.bar_close_ts
      : Number.isFinite(openMs)
      ? new Date(openMs + getIntervalMs(tfUpper)).toISOString()
      : sig.timestamp;
  const closeMs = Date.parse(closeIso);
  const expiryUtc = Number.isFinite(closeMs) ? new Date(closeMs + execMaxMin * 60_000).toISOString() : '';

  const rr =
    Number.isFinite(sig.rr) && sig.rr > 0
      ? sig.rr
      : Math.abs(sig.entry_ref - sig.stop_loss) > 0
      ? Math.abs(sig.take_profit_2 - sig.entry_ref) / Math.abs(sig.entry_ref - sig.stop_loss)
      : 0;
  const warnFallback = sig.is_fallback_historical
    ? '\n⚠️ DATA HISTORIS FALLBACK — BUKAN SINYAL LIVE!'
    : '';

  return [
    `${arrow} ${sig.symbol} ${tfUpper} — ${sig.direction}${warnFallback}`,
    `Regime: ${sig.regime} | Style: ${sig.style}${meta}`,
    `Bar close: ${closeIso.slice(0, 16).replace('T', ' ')} UTC (= ${formatUtcToWib(closeIso)})`,
    expiryUtc ? `Valid until: ${expiryUtc.slice(0, 16).replace('T', ' ')} UTC (= ${formatUtcToWib(expiryUtc)})` : '',
    `Source: ${sig.source_name} (offset ${offSign}${sig.calibration_offset.toFixed(2)})`,
    `Entry : ${sig.entry_ref.toFixed(2)}${sig.raw_entry_ref && sig.calibration_offset !== 0 ? ` (raw ${sig.raw_entry_ref.toFixed(2)})` : ''}`,
    `SL    : ${sig.stop_loss.toFixed(2)}`,
    `TP1   : ${sig.take_profit_1.toFixed(2)}`,
    `TP2   : ${sig.take_profit_2.toFixed(2)} (R:R ${rr.toFixed(2)})`,
    `ATR   : ${sig.atr.toFixed(2)}`,
    `dedup_key: ${sig.dedup_key}`,
    `Execute <=${execMaxMin}m; skip if price drifted >30% of SL distance; no SL = no trade.`,
  ]
    .filter(Boolean)
    .join('\n');
}

/**
 * HTML-escaped Telegram alert (safe with parse_mode='HTML' per INV-07).
 */
export function formatAlertHtml(sig: BuiltSignal): string {
  const arrow = sig.direction === 'BUY' ? '🟢' : '🔴';
  const tfUpper = escapeHtml(sig.timeframe.toUpperCase());
  const execMaxMin = getExecMaxMinutes(sig.timeframe);
  const offSign = sig.calibration_offset >= 0 ? '+' : '';
  const openMs = Date.parse(sig.timestamp);
  const closeIso =
    sig.bar_close_ts && Number.isFinite(Date.parse(sig.bar_close_ts))
      ? sig.bar_close_ts
      : Number.isFinite(openMs)
      ? new Date(openMs + getIntervalMs(sig.timeframe)).toISOString()
      : sig.timestamp;
  const closeMs = Date.parse(closeIso);
  const expiryUtc = Number.isFinite(closeMs) ? new Date(closeMs + execMaxMin * 60_000).toISOString() : '';
  const warnFallback = sig.is_fallback_historical
    ? '\n⚠️ <b>DATA HISTORIS FALLBACK — BUKAN SINYAL LIVE!</b>'
    : '';
  const rawNote =
    sig.raw_entry_ref && sig.calibration_offset !== 0
      ? ` (raw ${sig.raw_entry_ref.toFixed(2)})`
      : '';
  const meta =
    sig.meta_probability !== undefined ? ` | meta_p=${sig.meta_probability.toFixed(2)}` : '';

  return [
    `${arrow} <b>${escapeHtml(sig.symbol)} ${tfUpper} — ${escapeHtml(sig.direction)}</b>${warnFallback}`,
    `Regime: <code>${escapeHtml(sig.regime)}</code> | Style: <code>${escapeHtml(sig.style)}</code>${escapeHtml(meta)}`,
    `Bar close: <code>${escapeHtml(closeIso.slice(0, 16).replace('T', ' '))} UTC</code> (= ${escapeHtml(formatUtcToWib(closeIso))})`,
    expiryUtc
      ? `Valid until: <code>${escapeHtml(expiryUtc.slice(0, 16).replace('T', ' '))} UTC</code> (= ${escapeHtml(formatUtcToWib(expiryUtc))})`
      : '',
    `Source: <code>${escapeHtml(sig.source_name)}</code> (offset ${offSign}${sig.calibration_offset.toFixed(2)})`,
    `Entry : <b>${sig.entry_ref.toFixed(2)}</b>${escapeHtml(rawNote)}`,
    `SL    : <b>${sig.stop_loss.toFixed(2)}</b>`,
    `TP1   : ${sig.take_profit_1.toFixed(2)}`,
    `TP2   : <b>${sig.take_profit_2.toFixed(2)}</b> (R:R ${sig.rr.toFixed(2)})`,
    `ATR   : ${sig.atr.toFixed(2)}`,
    `dedup_key: <code>${escapeHtml(sig.dedup_key)}</code>`,
    `<i>Execute &lt;=${execMaxMin}m; skip if price drifted &gt;30% of SL distance; no SL = no trade.</i>`,
  ]
    .filter(Boolean)
    .join('\n');
}
