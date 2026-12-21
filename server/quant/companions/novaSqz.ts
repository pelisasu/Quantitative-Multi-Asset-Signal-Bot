import { getConfig } from '../config.ts';
import {
  addCausalFeatures,
  checkBarFreshness,
  dropUnclosedBar,
  splitPriceIdentity,
} from '../dataPipeline.ts';
import { fetchOhlcvWithFailover } from '../multiFeedLoader.ts';
import {
  SignalStore,
  buildSignal,
  checkEnvironment,
  formatAlertHtml,
} from '../signalHygiene.ts';
import { escapeHtml, sendTelegramMessage } from '../telegram.ts';
import type { BuiltSignal, FeatureBar, OhlcvBar, PrimarySignal } from '../types.ts';
import {
  appendJsonlLine,
  normalizeEpochMs,
  readJsonState,
  writeJsonStateAtomic,
} from './stateIo.ts';

export const NOVA_SQZ_STATE_FILE = 'nova_sqz_state.json';
export const NOVA_SQZ_JOURNAL_FILE = 'nova_sqz_journal.jsonl';

export interface NovaSqzParams {
  vwapWindow: number;
  shortTrWindow: number;
  baseTrWindow: number;
  coilLookback: number;
  compressionRatioMax: number;
  expansionTrMult: number;
  exhaustionTrMult: number;
  clvThreshold: number;
  bandEntryMult: number;
  bandPrevMaxMult: number;
  volSurgeMult: number;
  minRiskAtrMult: number;
  maxRiskAtrMult: number;
  tp1RMult: number;
  tp2RMult: number;
  cooldownBars: number;
  maxHoldBars: number;
}

export const DEFAULT_NOVA_SQZ_PARAMS: NovaSqzParams = {
  vwapWindow: 24,
  shortTrWindow: 8,
  baseTrWindow: 48,
  coilLookback: 5,
  compressionRatioMax: 0.85,
  expansionTrMult: 1.15,
  exhaustionTrMult: 3.2,
  clvThreshold: 0.72,
  bandEntryMult: 0.5,
  bandPrevMaxMult: 1.0,
  volSurgeMult: 1.1,
  minRiskAtrMult: 1.0,
  maxRiskAtrMult: 2.2,
  tp1RMult: 1.4,
  tp2RMult: 2.6,
  cooldownBars: 6,
  maxHoldBars: 36,
};

export interface NovaSqzSnapshot {
  vwap: number;
  vwapStd: number;
  baselineTr: number;
  compressionRatioNow: number;
  minCompressionRecent: number;
  coiled: boolean;
  clv: number;
  trMultiple: number;
  volumeChecked: boolean;
  volumeRatio: number | null;
}

export interface NovaSqzState {
  sent_ids: string[];
  last_timestamps: Record<string, number>;
  last_signal: BuiltSignal | null;
  last_snapshot: NovaSqzSnapshot | null;
  updated_at: string | null;
}

export interface NovaSqzRunResult {
  engine: 'NOVA-SQZ';
  status:
    | 'signal_sent'
    | 'no_signal'
    | 'blocked_stale'
    | 'blocked_fallback'
    | 'blocked_env'
    | 'blocked_session'
    | 'duplicate_suppressed'
    | 'signal_ready_no_env'
    | 'telegram_error';
  source: string;
  bar_close_ts: string | null;
  signal: BuiltSignal | null;
  snapshot: NovaSqzSnapshot | null;
  reason: string;
}

export interface NovaSqzTrade {
  bar_index: number;
  timestamp: string;
  direction: 'BUY' | 'SELL';
  entry: number;
  sl: number;
  tp1: number;
  tp2: number;
  exit_index: number;
  exit_price: number;
  outcome: 'TP2' | 'SL' | 'TIMEOUT';
  pnl_r: number;
  compression_ratio: number;
  clv: number;
}

export interface NovaSqzBacktestSummary {
  engine: 'NOVA-SQZ';
  bars_total: number;
  trades: number;
  wins: number;
  losses: number;
  timeouts: number;
  win_rate_pct: number;
  total_r: number;
  expectancy_r: number;
  profit_factor: number | null;
  max_drawdown_r: number;
  avg_rr: number;
  skipped_end_of_data: number;
}

function round2(n: number): number {
  return Math.round(n * 100) / 100;
}

function computeTrueRange(bar: OhlcvBar, prevClose: number): number {
  const hl = bar.high - bar.low;
  const hc = Math.abs(bar.high - prevClose);
  const lc = Math.abs(bar.low - prevClose);
  return Math.max(hl, hc, lc);
}

/**
 * Strictly blocks thin/gap rollover hours (Fri >= 20:00 UTC and Sun < 23:00 UTC).
 */
export function isLiquidSessionUtc(isoUtc: string): boolean {
  const ms = Date.parse(isoUtc);
  if (!Number.isFinite(ms)) return false;
  const d = new Date(ms);
  const day = d.getUTCDay();
  const hour = d.getUTCHours();
  if (day === 6) return false;
  if (day === 5 && hour >= 20) return false;
  if (day === 0 && hour < 23) return false;
  return true;
}

/**
 * Computes strictly past-only rolling VWAP/TWAP dispersion, TR volatility-compression coil,
 * Close Location Value (CLV), and optional adaptive volume surge. Zero lookahead: only bars <= idx.
 */
export function computeNovaSqzSnapshot(
  bars: OhlcvBar[],
  idx: number,
  params: NovaSqzParams = DEFAULT_NOVA_SQZ_PARAMS
): NovaSqzSnapshot | null {
  const minRequired = Math.max(params.baseTrWindow + params.coilLookback + 2, params.vwapWindow + 2);
  if (idx < minRequired) return null;

  const cur = bars[idx];
  const prev = bars[idx - 1];
  if (!cur || !prev) return null;

  // 1) Past-only rolling VWAP/TWAP over [idx - vwapWindow .. idx - 1]
  const vStart = idx - params.vwapWindow;
  let sumVol = 0;
  let nonZeroVolCount = 0;
  let minVol = Infinity;
  let maxVol = -Infinity;
  for (let j = vStart; j <= idx - 1; j++) {
    const v = Number.isFinite(bars[j].volume) && bars[j].volume > 0 ? bars[j].volume : 0;
    sumVol += v;
    if (v > 0) nonZeroVolCount++;
    if (v < minVol) minVol = v;
    if (v > maxVol) maxVol = v;
  }
  const hasRealVolume = nonZeroVolCount >= Math.floor(params.vwapWindow * 0.6) && maxVol > minVol;

  let weightSum = 0;
  let tpWeighted = 0;
  for (let j = vStart; j <= idx - 1; j++) {
    const b = bars[j];
    const tp = (b.high + b.low + b.close) / 3;
    const w = hasRealVolume && b.volume > 0 ? b.volume : 1;
    weightSum += w;
    tpWeighted += tp * w;
  }
  if (!Number.isFinite(weightSum) || weightSum <= 0) return null;
  const vwap = tpWeighted / weightSum;

  let varWeighted = 0;
  for (let j = vStart; j <= idx - 1; j++) {
    const b = bars[j];
    const tp = (b.high + b.low + b.close) / 3;
    const w = hasRealVolume && b.volume > 0 ? b.volume : 1;
    const diff = tp - vwap;
    varWeighted += w * diff * diff;
  }
  const vwapStd = Math.sqrt(Math.max(varWeighted / weightSum, 0));
  if (!Number.isFinite(vwap) || !Number.isFinite(vwapStd) || vwapStd <= 0) return null;

  // 2) Past-only TR compression ratio helper at any index k <= idx
  const trAt = (k: number): number => computeTrueRange(bars[k], bars[k - 1].close);

  const avgTr = (endExclusive: number, len: number): number => {
    let s = 0;
    for (let j = endExclusive - len; j < endExclusive; j++) s += trAt(j);
    return s / len;
  };

  const baselineTr = avgTr(idx, params.baseTrWindow);
  if (!Number.isFinite(baselineTr) || baselineTr <= 0) return null;

  const compressionRatioNow = avgTr(idx, params.shortTrWindow) / baselineTr;
  let minCompressionRecent = compressionRatioNow;
  for (let shift = 0; shift < params.coilLookback; shift++) {
    const k = idx - shift;
    const baseK = avgTr(k, params.baseTrWindow);
    if (baseK > 0) {
      const ratioK = avgTr(k, params.shortTrWindow) / baseK;
      if (ratioK < minCompressionRecent) minCompressionRecent = ratioK;
    }
  }
  const coiled = minCompressionRecent <= params.compressionRatioMax;

  // 3) Current closed candle microstructure (range expansion + CLV)
  const curRange = cur.high - cur.low;
  if (!Number.isFinite(curRange) || curRange <= 0) return null;
  const clv = (cur.close - cur.low) / curRange;
  const trMultiple = trAt(idx) / baselineTr;

  // 4) Adaptive volume ratio (only enforced when feed carries genuine volume variance)
  let volumeRatio: number | null = null;
  if (hasRealVolume && Number.isFinite(cur.volume) && cur.volume > 0) {
    const volWindow = Math.min(20, params.vwapWindow);
    let vs = 0;
    for (let j = idx - volWindow; j <= idx - 1; j++) vs += Math.max(0, bars[j].volume || 0);
    const vMean = vs / volWindow;
    if (vMean > 0) volumeRatio = cur.volume / vMean;
  }

  return {
    vwap,
    vwapStd,
    baselineTr,
    compressionRatioNow,
    minCompressionRecent,
    coiled,
    clv,
    trMultiple,
    volumeChecked: volumeRatio !== null,
    volumeRatio,
  };
}

/**
 * Pure independent challenger strategy:
 * Volatility Compression Coil -> TR Ignition Expansion -> Rolling VWAP Band Break -> CLV Conviction.
 */
export function evaluateNovaSqz(
  bars: OhlcvBar[],
  idx: number,
  params: NovaSqzParams = DEFAULT_NOVA_SQZ_PARAMS,
  options: { checkSession?: boolean } = {}
): { signal: PrimarySignal | null; snapshot: NovaSqzSnapshot | null; reason: string } {
  const cur = bars[idx];
  const prev = bars[idx - 1];
  if (!cur || !prev) return { signal: null, snapshot: null, reason: 'Missing bar' };

  if (options.checkSession && !isLiquidSessionUtc(cur.timestamp)) {
    return { signal: null, snapshot: null, reason: 'Illiquid weekend/rollover session blocked' };
  }

  const snap = computeNovaSqzSnapshot(bars, idx, params);
  if (!snap) return { signal: null, snapshot: null, reason: 'Insufficient history for VWAP/compression baseline' };

  if (!snap.coiled) {
    return {
      signal: null,
      snapshot: snap,
      reason: `No compression coil (minRatio=${snap.minCompressionRecent.toFixed(2)} > ${params.compressionRatioMax})`,
    };
  }
  if (snap.trMultiple < params.expansionTrMult) {
    return {
      signal: null,
      snapshot: snap,
      reason: `Expansion too weak (TR=${snap.trMultiple.toFixed(2)}x < ${params.expansionTrMult}x)`,
    };
  }
  if (snap.trMultiple > params.exhaustionTrMult) {
    return {
      signal: null,
      snapshot: snap,
      reason: `News/whipsaw cap hit (TR=${snap.trMultiple.toFixed(2)}x > ${params.exhaustionTrMult}x)`,
    };
  }
  if (snap.volumeChecked && snap.volumeRatio !== null && snap.volumeRatio < params.volSurgeMult) {
    return {
      signal: null,
      snapshot: snap,
      reason: `Volume surge absent (${snap.volumeRatio.toFixed(2)}x < ${params.volSurgeMult}x)`,
    };
  }

  const upperEntry = snap.vwap + params.bandEntryMult * snap.vwapStd;
  const upperPrevMax = snap.vwap + params.bandPrevMaxMult * snap.vwapStd;
  const lowerEntry = snap.vwap - params.bandEntryMult * snap.vwapStd;
  const lowerPrevMin = snap.vwap - params.bandPrevMaxMult * snap.vwapStd;

  let direction: 'BUY' | 'SELL' | null = null;
  if (
    cur.close > cur.open &&
    snap.clv >= params.clvThreshold &&
    cur.close > upperEntry &&
    prev.close <= upperPrevMax
  ) {
    direction = 'BUY';
  } else if (
    cur.close < cur.open &&
    snap.clv <= 1 - params.clvThreshold &&
    cur.close < lowerEntry &&
    prev.close >= lowerPrevMin
  ) {
    direction = 'SELL';
  }

  if (!direction) {
    return {
      signal: null,
      snapshot: snap,
      reason: `Coil ready (${snap.minCompressionRecent.toFixed(2)}) & TR=${snap.trMultiple.toFixed(2)}x, waiting for VWAP-band+CLV conviction (CLV=${snap.clv.toFixed(2)})`,
    };
  }

  const entry = cur.close;
  const atr = snap.baselineTr;
  const minRisk = params.minRiskAtrMult * atr;
  const maxRisk = params.maxRiskAtrMult * atr;

  // Dynamic invalidation anchored to VWAP / ignition candle extreme, bounded by ATR
  const rawStop =
    direction === 'BUY'
      ? Math.min(snap.vwap, cur.low) - 0.35 * atr
      : Math.max(snap.vwap, cur.high) + 0.35 * atr;
  const rawRisk = Math.abs(entry - rawStop);
  const boundedRisk = Math.min(Math.max(rawRisk, minRisk), maxRisk);

  const sl = direction === 'BUY' ? entry - boundedRisk : entry + boundedRisk;
  const tp1 = direction === 'BUY' ? entry + params.tp1RMult * boundedRisk : entry - params.tp1RMult * boundedRisk;
  const tp2 = direction === 'BUY' ? entry + params.tp2RMult * boundedRisk : entry - params.tp2RMult * boundedRisk;

  return {
    signal: {
      style: 'trend_pullback',
      regime: 'TREND_EXPANSION',
      direction,
      entry_ref: round2(entry),
      stop_loss: round2(sl),
      take_profit_1: round2(tp1),
      take_profit_2: round2(tp2),
      atr: round2(atr),
      bar_index: idx,
      setup: `NOVA-SQZ Volatility Ignition (${direction})`,
      reason: `Coil=${snap.minCompressionRecent.toFixed(2)} -> TR=${snap.trMultiple.toFixed(2)}x, VWAP=${snap.vwap.toFixed(2)}±${snap.vwapStd.toFixed(2)}, CLV=${snap.clv.toFixed(2)}${snap.volumeRatio !== null ? `, Vol=${snap.volumeRatio.toFixed(2)}x` : ''}`,
    },
    snapshot: snap,
    reason: 'OK',
  };
}

/**
 * Strictly causal bar-by-bar backtest with intrabar SL-priority and spread cost deduction.
 */
export function backtestNovaSqz(
  bars: OhlcvBar[],
  params: NovaSqzParams = DEFAULT_NOVA_SQZ_PARAMS,
  spreadPoints = 0.25
): { summary: NovaSqzBacktestSummary; trades: NovaSqzTrade[] } {
  const trades: NovaSqzTrade[] = [];
  let lastTradeIdx = -9999;
  let skippedEnd = 0;

  const startIdx = Math.max(params.baseTrWindow + params.coilLookback + 2, params.vwapWindow + 2);
  for (let i = startIdx; i < bars.length; i++) {
    if (i - lastTradeIdx < params.cooldownBars) continue;
    const { signal, snapshot } = evaluateNovaSqz(bars, i, params, { checkSession: true });
    if (!signal || !snapshot) continue;

    if (i + 1 >= bars.length) {
      skippedEnd++;
      continue;
    }

    const isBuy = signal.direction === 'BUY';
    const halfSpread = spreadPoints * 0.5;
    const entry = isBuy ? signal.entry_ref + halfSpread : signal.entry_ref - halfSpread;
    const sl = signal.stop_loss;
    const tp2 = signal.take_profit_2;
    const risk = Math.abs(entry - sl);
    if (!Number.isFinite(risk) || risk <= 0) continue;

    let outcome: 'TP2' | 'SL' | 'TIMEOUT' = 'TIMEOUT';
    let exitIdx = Math.min(bars.length - 1, i + params.maxHoldBars);
    let exitPrice = bars[exitIdx].close;

    for (let j = i + 1; j <= exitIdx; j++) {
      const b = bars[j];
      const hitSl = isBuy ? b.low <= sl : b.high >= sl;
      const hitTp = isBuy ? b.high >= tp2 : b.low <= tp2;
      // Strict conservative invariant: if both SL and TP touched in same bar, assume SL hit first
      if (hitSl) {
        outcome = 'SL';
        exitIdx = j;
        exitPrice = sl;
        break;
      }
      if (hitTp) {
        outcome = 'TP2';
        exitIdx = j;
        exitPrice = tp2;
        break;
      }
    }

    // Apply exit spread cost on market close/timeout
    const adjExit =
      outcome === 'TIMEOUT'
        ? isBuy
          ? exitPrice - halfSpread
          : exitPrice + halfSpread
        : exitPrice;
    const pnlR = isBuy ? (adjExit - entry) / risk : (entry - adjExit) / risk;

    trades.push({
      bar_index: i,
      timestamp: bars[i].timestamp,
      direction: signal.direction,
      entry: round2(entry),
      sl: round2(sl),
      tp1: signal.take_profit_1,
      tp2: round2(tp2),
      exit_index: exitIdx,
      exit_price: round2(adjExit),
      outcome,
      pnl_r: Math.round(pnlR * 100) / 100,
      compression_ratio: Math.round(snapshot.minCompressionRecent * 100) / 100,
      clv: Math.round(snapshot.clv * 100) / 100,
    });
    lastTradeIdx = i;
  }

  let wins = 0;
  let losses = 0;
  let timeouts = 0;
  let grossWinR = 0;
  let grossLossR = 0;
  let eq = 0;
  let peak = 0;
  let maxDd = 0;
  let sumRr = 0;

  for (const t of trades) {
    if (t.pnl_r > 0) {
      wins++;
      grossWinR += t.pnl_r;
    } else if (t.pnl_r < 0) {
      losses++;
      grossLossR += Math.abs(t.pnl_r);
    }
    if (t.outcome === 'TIMEOUT') timeouts++;
    eq += t.pnl_r;
    if (eq > peak) peak = eq;
    const dd = peak - eq;
    if (dd > maxDd) maxDd = dd;
    const risk = Math.abs(t.entry - t.sl);
    if (risk > 0) sumRr += Math.abs(t.tp2 - t.entry) / risk;
  }

  const totalR = Math.round(eq * 100) / 100;
  const n = trades.length;
  return {
    summary: {
      engine: 'NOVA-SQZ',
      bars_total: bars.length,
      trades: n,
      wins,
      losses,
      timeouts,
      win_rate_pct: n > 0 ? Math.round((wins / n) * 1000) / 10 : 0,
      total_r: totalR,
      expectancy_r: n > 0 ? Math.round((totalR / n) * 100) / 100 : 0,
      profit_factor: grossLossR > 0 ? Math.round((grossWinR / grossLossR) * 100) / 100 : null,
      max_drawdown_r: Math.round(maxDd * 100) / 100,
      avg_rr: n > 0 ? Math.round((sumRr / n) * 100) / 100 : 0,
      skipped_end_of_data: skippedEnd,
    },
    trades,
  };
}

export async function runNovaSqzEngine(interval = '1h'): Promise<NovaSqzRunResult> {
  const cfg = getConfig();
  const { bars, meta } = await fetchOhlcvWithFailover(interval, 300, true);
  if (meta.is_fallback_historical) {
    return {
      engine: 'NOVA-SQZ',
      status: 'blocked_fallback',
      source: meta.source_name,
      bar_close_ts: null,
      signal: null,
      snapshot: null,
      reason: 'Historical fallback CSV cannot emit live NOVA-SQZ signals',
    };
  }
  const closed = dropUnclosedBar(bars, meta.actual_interval);
  if (closed.length < 70) {
    return {
      engine: 'NOVA-SQZ',
      status: 'no_signal',
      source: meta.source_name,
      bar_close_ts: null,
      signal: null,
      snapshot: null,
      reason: `Insufficient closed bars (${closed.length} < 70)`,
    };
  }

  const features: FeatureBar[] = addCausalFeatures(closed, cfg, meta.spot_spread);
  const idx = features.length - 1;
  const latest = features[idx];
  const fresh = checkBarFreshness(latest.timestamp, meta.actual_interval, cfg.hygiene.max_signal_age_bars);
  if (!fresh.fresh) {
    return {
      engine: 'NOVA-SQZ',
      status: 'blocked_stale',
      source: meta.source_name,
      bar_close_ts: fresh.closeUtc,
      signal: null,
      snapshot: null,
      reason: `Stale bar (${fresh.ageMinutes}m > max ${fresh.maxAllowedMinutes}m)`,
    };
  }

  const env = checkEnvironment(features, idx, meta.spot_spread, cfg);
  if (!env.ok) {
    return {
      engine: 'NOVA-SQZ',
      status: 'blocked_env',
      source: meta.source_name,
      bar_close_ts: fresh.closeUtc,
      signal: null,
      snapshot: null,
      reason: env.reasons.join('; '),
    };
  }

  if (!isLiquidSessionUtc(latest.timestamp)) {
    return {
      engine: 'NOVA-SQZ',
      status: 'blocked_session',
      source: meta.source_name,
      bar_close_ts: fresh.closeUtc,
      signal: null,
      snapshot: null,
      reason: 'Weekend/rollover thin session blocked',
    };
  }

  const evaluated = evaluateNovaSqz(closed, idx, DEFAULT_NOVA_SQZ_PARAMS, { checkSession: true });
  const nowIso = new Date().toISOString();
  const persistedRaw = readJsonState<Partial<NovaSqzState>>(NOVA_SQZ_STATE_FILE, {});
  const persisted: NovaSqzState = {
    sent_ids: Array.isArray(persistedRaw.sent_ids) ? persistedRaw.sent_ids.filter((x): x is string => typeof x === 'string') : [],
    last_timestamps: persistedRaw.last_timestamps && typeof persistedRaw.last_timestamps === 'object' ? persistedRaw.last_timestamps : {},
    last_signal: persistedRaw.last_signal ?? null,
    last_snapshot: persistedRaw.last_snapshot ?? null,
    updated_at: typeof persistedRaw.updated_at === 'string' ? persistedRaw.updated_at : null,
  };

  if (!evaluated.signal) {
    writeJsonStateAtomic(NOVA_SQZ_STATE_FILE, {
      ...persisted,
      last_snapshot: evaluated.snapshot,
      updated_at: nowIso,
    });
    return {
      engine: 'NOVA-SQZ',
      status: 'no_signal',
      source: meta.source_name,
      bar_close_ts: fresh.closeUtc,
      signal: null,
      snapshot: evaluated.snapshot,
      reason: evaluated.reason,
    };
  }

  let off = 0;
  try {
    off = splitPriceIdentity(meta.raw_feed_price, meta.calibration_offset, cfg).calibration_offset;
  } catch {
    off = 0;
  }

  const signal = buildSignal(features, idx, evaluated.signal, {
    symbol: 'XAUUSD',
    timeframe: meta.actual_interval.toUpperCase(),
    sourceName: `nova_sqz:${meta.source_name}`,
    calibrationOffset: off,
    isFallbackHistorical: false,
  });

  const normTs: Record<string, number> = {};
  for (const [k, v] of Object.entries(persisted.last_timestamps || {})) {
    const ms = normalizeEpochMs(v);
    if (ms !== null) normTs[k] = ms;
  }

  const store = new SignalStore();
  store.hydrateState(persisted.sent_ids, normTs);
  const accepted = store.accept(signal, cfg, { enforceFreshness: true });
  if (!accepted.accepted) {
    return {
      engine: 'NOVA-SQZ',
      status: 'duplicate_suppressed',
      source: meta.source_name,
      bar_close_ts: signal.bar_close_ts,
      signal,
      snapshot: evaluated.snapshot,
      reason: accepted.reason,
    };
  }

  const snap = evaluated.snapshot!;
  const extraLine = `\n🔬 <b>NOVA-SQZ Telemetry</b>: Coil=<code>${snap.minCompressionRecent.toFixed(2)}</code> | TR=<code>${snap.trMultiple.toFixed(2)}x</code> | CLV=<code>${snap.clv.toFixed(2)}</code> | VWAP=<code>${escapeHtml((snap.vwap + off).toFixed(2))}</code>`;
  const html = `⚡ <b>[NOVA-SQZ / CHALLENGER MANDIRI]</b>\n<i>Strategi orisinal: Compression Coil + Rolling VWAP + CLV Ignition</i>\n${formatAlertHtml(signal)}${extraLine}`;

  if (process.env.TELEGRAM_BOT_TOKEN && process.env.TELEGRAM_CHAT_ID) {
    const tg = await sendTelegramMessage(html, 3, { parseMode: 'HTML' });
    if (!tg.ok) {
      return {
        engine: 'NOVA-SQZ',
        status: 'telegram_error',
        source: meta.source_name,
        bar_close_ts: signal.bar_close_ts,
        signal,
        snapshot: snap,
        reason: tg.error ?? 'Telegram send failed',
      };
    }
    const key = `${signal.symbol}|${signal.timeframe.toUpperCase()}|${signal.direction}`;
    writeJsonStateAtomic(NOVA_SQZ_STATE_FILE, {
      sent_ids: [...new Set([...persisted.sent_ids, signal.signal_id])].slice(-500),
      last_timestamps: { ...normTs, [key]: Date.parse(signal.timestamp) },
      last_signal: signal,
      last_snapshot: snap,
      updated_at: nowIso,
    });
    appendJsonlLine(NOVA_SQZ_JOURNAL_FILE, {
      ts: nowIso,
      engine: 'NOVA-SQZ',
      signal_id: signal.signal_id,
      dedup_key: signal.dedup_key,
      symbol: signal.symbol,
      tf: signal.tf,
      side: signal.side,
      entry: signal.entry,
      sl: signal.sl,
      tp: signal.tp,
      rr: signal.rr,
      coil_ratio: Math.round(snap.minCompressionRecent * 100) / 100,
      tr_mult: Math.round(snap.trMultiple * 100) / 100,
      clv: Math.round(snap.clv * 100) / 100,
      bar_close_ts: signal.bar_close_ts,
    });
    return {
      engine: 'NOVA-SQZ',
      status: 'signal_sent',
      source: meta.source_name,
      bar_close_ts: signal.bar_close_ts,
      signal,
      snapshot: snap,
      reason: `Sent NOVA-SQZ signal ${signal.signal_id}`,
    };
  }

  writeJsonStateAtomic(NOVA_SQZ_STATE_FILE, {
    sent_ids: persisted.sent_ids,
    last_timestamps: normTs,
    last_signal: signal,
    last_snapshot: snap,
    updated_at: nowIso,
  });
  return {
    engine: 'NOVA-SQZ',
    status: 'signal_ready_no_env',
    source: meta.source_name,
    bar_close_ts: signal.bar_close_ts,
    signal,
    snapshot: snap,
    reason: 'Telegram env missing — preview ready without marking sent',
  };
}
