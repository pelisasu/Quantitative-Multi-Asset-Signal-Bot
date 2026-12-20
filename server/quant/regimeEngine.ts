import { getConfig } from './config.ts';
import type { FeatureBar, QuantConfig, RegimeResult } from './types.ts';

function linearSlope(xs: number[], ys: number[]): number {
  const n = xs.length;
  let sumX = 0;
  let sumY = 0;
  let sumXX = 0;
  let sumXY = 0;
  for (let i = 0; i < n; i++) {
    sumX += xs[i];
    sumY += ys[i];
    sumXX += xs[i] * xs[i];
    sumXY += xs[i] * ys[i];
  }
  const denom = n * sumXX - sumX * sumX;
  if (denom === 0) return NaN;
  return (n * sumXY - sumX * sumY) / denom;
}

function variance(vals: number[]): number {
  const n = vals.length;
  if (n === 0) return NaN;
  let sum = 0;
  for (let i = 0; i < n; i++) sum += vals[i];
  const m = sum / n;
  let acc = 0;
  for (let i = 0; i < n; i++) {
    const d = vals[i] - m;
    acc += d * d;
  }
  return acc / n; // np.var default ddof=0
}

/**
 * Hurst exponent via variance of lagged differences on log price (matching regime_engine.py).
 * H ~ 0.5 random walk; > 0.5 trending; < 0.5 mean-reverting.
 */
export function hurstExponent(prices: number[], maxLag = 20): number | null {
  const clean = prices.filter((p) => Number.isFinite(p) && p > 0);
  if (clean.length < maxLag * 4) return null;
  const logp = clean.map((p) => Math.log(p));

  const logLags: number[] = [];
  const logVars: number[] = [];
  for (let lag = 2; lag <= maxLag; lag++) {
    const diffs: number[] = new Array(logp.length - lag);
    for (let i = lag; i < logp.length; i++) {
      diffs[i - lag] = logp[i] - logp[i - lag];
    }
    const v = variance(diffs);
    if (Number.isFinite(v) && v > 0) {
      logLags.push(Math.log(lag));
      logVars.push(Math.log(v));
    }
  }
  if (logLags.length < 5) return null;
  const slope = linearSlope(logLags, logVars);
  return Number.isFinite(slope) ? 0.5 * slope : null;
}

/**
 * Classify market regime causally using only bars <= idx.
 */
export function classifyRegime(
  df: FeatureBar[],
  idx: number,
  spread: number | null = null,
  hurstWindow = 300,
  cfg: QuantConfig = getConfig()
): RegimeResult {
  if (idx < Math.floor(cfg.regime.atr_window) || idx >= df.length) {
    return {
      regime: 'TRANSITION',
      hurst: null,
      atr: null,
      atrZ: null,
      reason: 'Insufficient bars for regime classification',
    };
  }
  const row = df[idx];
  const atr = row.atr;
  const atrZ = row.atrZ;

  // 1) EXTREME_VOLATILITY (fail-closed highest priority)
  if (atrZ !== null && atrZ >= cfg.regime.atr_spike_z) {
    return {
      regime: 'EXTREME_VOLATILITY',
      hurst: null,
      atr,
      atrZ,
      reason: `atr_z=${atrZ.toFixed(2)} >= spike (${cfg.regime.atr_spike_z})`,
    };
  }
  if (spread !== null && atr !== null && atr > 0) {
    const maxSpread = cfg.regime.base_spread_xau * cfg.regime.spread_cap_ratio;
    if (spread > maxSpread) {
      return {
        regime: 'EXTREME_VOLATILITY',
        hurst: null,
        atr,
        atrZ,
        reason: `spread=${spread.toFixed(2)} exceeds cap (${maxSpread.toFixed(2)})`,
      };
    }
  }

  // 2) Hurst on trailing window [<= idx]
  const h0 = Math.max(0, idx - hurstWindow + 1);
  const closes = df.slice(h0, idx + 1).map((b) => b.close);
  const hurst = hurstExponent(closes);

  // 3) EMA direction + ATR expansion
  let trendDir = 0;
  if (row.emaFast !== null && row.emaSlow !== null) {
    if (row.emaFast > row.emaSlow) trendDir = 1;
    else if (row.emaFast < row.emaSlow) trendDir = -1;
  }
  const expanding = atrZ !== null && atrZ >= cfg.regime.atr_expansion_z;

  // 4) Bounded range check
  const lb = Math.floor(cfg.regime.range_band_lookback);
  const h0r = Math.max(0, idx - lb + 1);
  let maxH = -Infinity;
  let minL = Infinity;
  for (let j = h0r; j <= idx; j++) {
    if (df[j].high > maxH) maxH = df[j].high;
    if (df[j].low < minL) minL = df[j].low;
  }
  const band = maxH - minL;
  const quiet = atrZ === null || atrZ < cfg.regime.atr_expansion_z;
  const bounded = atr !== null && band < cfg.regime.range_band_atr_mult * atr;

  if (hurst !== null && trendDir !== 0 && expanding && hurst >= cfg.regime.hurst_trending_min) {
    return {
      regime: 'TREND_EXPANSION',
      hurst,
      atr,
      atrZ,
      reason: `H=${hurst.toFixed(2)} >= ${cfg.regime.hurst_trending_min} & ATR expanding & EMA aligned`,
    };
  }
  if (hurst !== null && quiet && bounded && hurst <= cfg.regime.hurst_meanrev_max) {
    return {
      regime: 'RANGE_CONSOLIDATION',
      hurst,
      atr,
      atrZ,
      reason: `H=${hurst.toFixed(2)} <= ${cfg.regime.hurst_meanrev_max} & range bounded & vol quiet`,
    };
  }
  return {
    regime: 'TRANSITION',
    hurst,
    atr,
    atrZ,
    reason: 'Transition zone / mixed signals (filter tightened)',
  };
}
