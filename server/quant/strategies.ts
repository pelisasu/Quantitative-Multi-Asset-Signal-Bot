import { getConfig } from './config.ts';
import type { FeatureBar, PrimarySignal, QuantConfig, RegimeResult } from './types.ts';

function round2(n: number): number {
  return Math.round(n * 100) / 100;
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

export function generatePrimarySignal(
  df: FeatureBar[],
  idx: number,
  regime: RegimeResult,
  realYieldDelta: number | null = null,
  cfg: QuantConfig = getConfig()
): PrimarySignal | null {
  let sig: PrimarySignal | null = null;
  if (regime.regime === 'TREND_EXPANSION') {
    sig = trendPullback(df, idx, regime, cfg);
  } else if (regime.regime === 'RANGE_CONSOLIDATION') {
    sig = meanReversion(df, idx, regime, cfg);
  }
  return applyMacroFilter(sig, realYieldDelta);
}
