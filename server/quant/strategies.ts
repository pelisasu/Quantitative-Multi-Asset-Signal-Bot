import { getConfig } from './config.ts';
import { getIntervalMs } from './dataPipeline.ts';
import type { FeatureBar, OhlcvBar, PrimarySignal, QuantConfig, RegimeResult } from './types.ts';

function round2(n: number): number {
  return Math.round(n * 100) / 100;
}

export interface HtfContext {
  htf_timeframe: string;
  bars_used: number;
  bias: 'BULL' | 'BEAR' | 'NEUTRAL';
  note: string;
}

function getHigherTimeframe(ltf: string): string | null {
  const norm = ltf.toLowerCase();
  if (norm === '5m' || norm === 'm5') return '15m';
  if (norm === '15m' || norm === 'm15') return '1h';
  if (norm === '30m' || norm === 'm30') return '4h';
  if (norm === '1h' || norm === 'h1') return '4h';
  if (norm === '4h' || norm === 'h4') return '1d';
  return null;
}

/**
 * Derive a strictly causal higher-timeframe bias by aggregating only completed UTC buckets
 * from closed LTF bars (<= idx). Zero external calls, zero lookahead.
 */
export function computeHtfContext(
  closedBars: OhlcvBar[],
  ltfInterval: string,
  fastSpan = 10,
  slowSpan = 21
): HtfContext {
  const htf = getHigherTimeframe(ltfInterval);
  if (!htf) {
    return {
      htf_timeframe: 'N/A',
      bars_used: 0,
      bias: 'NEUTRAL',
      note: `No higher timeframe configured for ${ltfInterval}`,
    };
  }
  const ltfMs = getIntervalMs(ltfInterval);
  const htfMs = getIntervalMs(htf);
  const expectedPerBucket = Math.max(2, Math.round(htfMs / ltfMs));

  const buckets = new Map<number, OhlcvBar[]>();
  for (const b of closedBars) {
    const ms = Date.parse(b.timestamp);
    if (!Number.isFinite(ms)) continue;
    const bucket = Math.floor(ms / htfMs) * htfMs;
    const arr = buckets.get(bucket) ?? [];
    arr.push(b);
    buckets.set(bucket, arr);
  }

  // Only include completed HTF buckets (no partially formed HTF bar!)
  const sortedKeys = Array.from(buckets.keys()).sort((a, b) => a - b);
  const htfCloses: number[] = [];
  for (const k of sortedKeys) {
    const arr = buckets.get(k)!;
    const lastOpenMs = Date.parse(arr[arr.length - 1].timestamp);
    const bucketEndMs = k + htfMs;
    const isBucketClosed = Number.isFinite(lastOpenMs) && lastOpenMs + ltfMs >= bucketEndMs;
    if (arr.length >= Math.min(expectedPerBucket, 2) && isBucketClosed) {
      htfCloses.push(arr[arr.length - 1].close);
    }
  }

  if (htfCloses.length < slowSpan + 2) {
    return {
      htf_timeframe: htf.toUpperCase(),
      bars_used: htfCloses.length,
      bias: 'NEUTRAL',
      note: `Insufficient closed ${htf.toUpperCase()} buckets (${htfCloses.length}/${slowSpan + 2}) — degraded neutral`,
    };
  }

  const aFast = 2 / (fastSpan + 1);
  const aSlow = 2 / (slowSpan + 1);
  let eFast = htfCloses[0];
  let eSlow = htfCloses[0];
  for (let i = 1; i < htfCloses.length; i++) {
    eFast = aFast * htfCloses[i] + (1 - aFast) * eFast;
    eSlow = aSlow * htfCloses[i] + (1 - aSlow) * eSlow;
  }
  const lastClose = htfCloses[htfCloses.length - 1];
  if (eFast > eSlow && lastClose > eSlow) {
    return {
      htf_timeframe: htf.toUpperCase(),
      bars_used: htfCloses.length,
      bias: 'BULL',
      note: `${htf.toUpperCase()} closed EMA${fastSpan}>EMA${slowSpan} & close>${eSlow.toFixed(2)}`,
    };
  }
  if (eFast < eSlow && lastClose < eSlow) {
    return {
      htf_timeframe: htf.toUpperCase(),
      bars_used: htfCloses.length,
      bias: 'BEAR',
      note: `${htf.toUpperCase()} closed EMA${fastSpan}<EMA${slowSpan} & close<${eSlow.toFixed(2)}`,
    };
  }
  return {
    htf_timeframe: htf.toUpperCase(),
    bars_used: htfCloses.length,
    bias: 'NEUTRAL',
    note: `${htf.toUpperCase()} closed structure mixed`,
  };
}

function buildBaseSignal(
  style: 'trend_pullback' | 'mean_reversion',
  direction: 'BUY' | 'SELL',
  idx: number,
  row: FeatureBar,
  regime: RegimeResult,
  setup: string,
  cfg: QuantConfig
): PrimarySignal | null {
  const atr = row.atr;
  const entry = row.close;
  if (atr === null || !Number.isFinite(atr) || atr <= 0 || !Number.isFinite(entry) || entry <= 0) {
    return null;
  }
  const slM = cfg.strategy.sl_atr_mult;
  const tp1M = cfg.strategy.tp1_atr_mult;
  const tp2M = cfg.strategy.tp2_atr_mult;

  const sl = direction === 'BUY' ? entry - slM * atr : entry + slM * atr;
  const tp1 = direction === 'BUY' ? entry + tp1M * atr : entry - tp1M * atr;
  const tp2 = direction === 'BUY' ? entry + tp2M * atr : entry - tp2M * atr;

  return {
    style,
    regime: regime.regime,
    direction,
    entry_ref: round2(entry),
    stop_loss: round2(sl),
    take_profit_1: round2(tp1),
    take_profit_2: round2(tp2),
    atr: round2(atr),
    bar_index: idx,
    setup,
    reason: regime.reason,
  };
}

export function trendPullback(
  df: FeatureBar[],
  idx: number,
  regime: RegimeResult,
  cfg: QuantConfig = getConfig()
): PrimarySignal | null {
  const row = df[idx];
  if (!row || regime.regime !== 'TREND_EXPANSION') return null;
  if (row.atr === null || !Number.isFinite(row.atr) || row.atr <= 0) return null;
  if (row.emaFast === null || row.emaSlow === null) return null;
  // Fail-closed: never invent neutral RSI=50 when indicator is uninitialized
  if (row.rsi === null || !Number.isFinite(row.rsi)) return null;

  let direction: 'BUY' | 'SELL';
  if (row.emaFast > row.emaSlow) direction = 'BUY';
  else if (row.emaFast < row.emaSlow) direction = 'SELL';
  else return null;

  const lb = Math.floor(cfg.strategy.pullback_lookback);
  const radius = cfg.strategy.pullback_touch_atr * row.atr;
  let touched = false;
  for (let j = Math.max(0, idx - lb + 1); j <= idx; j++) {
    const barJ = df[j];
    const emaJ = barJ.emaFast;
    if (emaJ === null || !Number.isFinite(emaJ)) continue;
    // Compare bar j's wick against bar j's own causal EMA (no cross-bar EMA misalignment)
    if (direction === 'BUY' && Math.abs(barJ.low - emaJ) <= radius) touched = true;
    else if (direction === 'SELL' && Math.abs(barJ.high - emaJ) <= radius) touched = true;
  }
  if (!touched) return null;

  if (direction === 'BUY') {
    if (row.close <= row.emaFast) return null;
    if (row.rsi >= cfg.strategy.rsi_long_max) return null;
  } else {
    if (row.close >= row.emaFast) return null;
    if (row.rsi <= cfg.strategy.rsi_short_min) return null;
  }

  return buildBaseSignal(
    'trend_pullback',
    direction,
    idx,
    row,
    regime,
    `Pullback to EMA${Math.floor(cfg.strategy.ema_fast)} (${direction})`,
    cfg
  );
}

export function meanReversion(
  df: FeatureBar[],
  idx: number,
  regime: RegimeResult,
  cfg: QuantConfig = getConfig()
): PrimarySignal | null {
  const row = df[idx];
  if (!row || regime.regime !== 'RANGE_CONSOLIDATION') return null;
  if (row.atr === null || !Number.isFinite(row.atr) || row.atr <= 0) return null;
  if (row.zscore === null || !Number.isFinite(row.zscore)) return null;
  if (Math.abs(row.zscore) < cfg.strategy.zscore_entry) return null;

  const direction: 'BUY' | 'SELL' = row.zscore > 0 ? 'SELL' : 'BUY';
  return buildBaseSignal(
    'mean_reversion',
    direction,
    idx,
    row,
    regime,
    `zscore=${row.zscore >= 0 ? '+' : ''}${row.zscore.toFixed(2)} outside band, fade to mean`,
    cfg
  );
}

/**
 * Macro bias from 10Y real yield (DFII10) delta in percentage points.
 * Falling real yield -> gold BUY (+1); rising real yield -> gold SELL (-1).
 */
export function macroBias(realYieldDelta: number | null): -1 | 0 | 1 {
  if (realYieldDelta === null || !Number.isFinite(realYieldDelta)) return 0;
  if (realYieldDelta <= -0.1) return 1;
  if (realYieldDelta >= 0.1) return -1;
  return 0;
}

export function applyMacroFilter(
  sig: PrimarySignal | null,
  realYieldDelta: number | null
): PrimarySignal | null {
  if (!sig) return null;
  const bias = macroBias(realYieldDelta);
  if (bias === 0) return sig;
  if ((sig.direction === 'BUY' && bias > 0) || (sig.direction === 'SELL' && bias < 0)) {
    return { ...sig, macro_aligned: true };
  }
  return null;
}

/**
 * Apply explicit MTF conflict resolution (INV-02 / INV-04):
 * - trend_pullback entries opposing closed HTF trend are vetoed.
 * - mean_reversion entries retain signal but annotate htf_aligned/htf_note explicitly.
 */
export function applyHtfConsensus(
  sig: PrimarySignal | null,
  htf?: HtfContext | null
): PrimarySignal | null {
  if (!sig || !htf) return sig;
  if (htf.bias === 'NEUTRAL') {
    return { ...sig, htf_bias: 'NEUTRAL', htf_aligned: null, htf_note: htf.note };
  }
  const aligned =
    (sig.direction === 'BUY' && htf.bias === 'BULL') ||
    (sig.direction === 'SELL' && htf.bias === 'BEAR');
  if (!aligned && sig.style === 'trend_pullback') {
    return null; // Explicit veto: never take trend pullback against closed HTF bias
  }
  return { ...sig, htf_bias: htf.bias, htf_aligned: aligned, htf_note: htf.note };
}

export function generatePrimarySignal(
  df: FeatureBar[],
  idx: number,
  regime: RegimeResult,
  realYieldDelta: number | null = null,
  cfg: QuantConfig = getConfig(),
  htf?: HtfContext | null
): PrimarySignal | null {
  let sig: PrimarySignal | null = null;
  if (regime.regime === 'TREND_EXPANSION') {
    sig = trendPullback(df, idx, regime, cfg);
  } else if (regime.regime === 'RANGE_CONSOLIDATION') {
    sig = meanReversion(df, idx, regime, cfg);
  }
  sig = applyMacroFilter(sig, realYieldDelta);
  return applyHtfConsensus(sig, htf);
}
