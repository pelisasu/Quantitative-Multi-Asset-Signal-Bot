import type { QuantConfig } from './types.ts';

export const BOT_VERSION = 'v5.0.0-node-hardened';

export const DEFAULT_CONFIG: QuantConfig = {
  regime: {
    hurst_trending_min: 0.55,
    hurst_meanrev_max: 0.45,
    atr_window: 14,
    atr_expansion_z: 1.5,
    atr_spike_z: 3.0,
    spread_cap_ratio: 2.8,
    base_spread_xau: 0.35,
    range_band_lookback: 48,
    range_band_atr_mult: 6.0,
  },
  strategy: {
    ema_fast: 20,
    ema_slow: 50,
    rsi_window: 14,
    rsi_long_max: 70.0,
    rsi_short_min: 30.0,
    pullback_touch_atr: 0.35,
    pullback_lookback: 5,
    zscore_window: 48,
    zscore_entry: 2.0,
    sl_atr_mult: 1.5,
    tp1_atr_mult: 1.0,
    tp2_atr_mult: 2.5,
    swing_lookback: 3,
  },
  quant_ml: {
    cusum_threshold_vol: 2.0,
    vol_window: 48,
    tb_pt_mult: 1.5,
    tb_sl_mult: 1.5,
    tb_vertical_bars: 12,
    meta_min_samples: 100,
    meta_prob_threshold: 0.6,
    ts_splits: 5,
    random_state: 42,
  },
  hygiene: {
    cooldown_bars: 6,
    max_signal_age_bars: 3,
    atr_spike_z: 3.0,
    spread_cap_ratio: 2.8,
  },
  execution: {
    spread_points: 0.35,
    slippage_points: 0.15,
  },
  feeds: {
    calibration_offset_mt5: 0.0,
  },
  price: {
    max_calibration_offset_pct: 0.5,
  },
};

const CONFIG_BOUNDS: Record<string, [number, number]> = {
  'regime.hurst_trending_min': [0.5, 0.95],
  'regime.hurst_meanrev_max': [0.05, 0.5],
  'regime.atr_window': [2, 200],
  'regime.atr_expansion_z': [0.1, 10],
  'regime.atr_spike_z': [0.5, 20],
  'regime.spread_cap_ratio': [1.0, 10.0],
  'regime.base_spread_xau': [0.01, 20.0],
  'regime.range_band_lookback': [5, 500],
  'regime.range_band_atr_mult': [0.5, 50],
  'strategy.ema_fast': [2, 200],
  'strategy.ema_slow': [5, 500],
  'strategy.rsi_window': [2, 100],
  'strategy.rsi_long_max': [50, 99],
  'strategy.rsi_short_min': [1, 50],
  'strategy.pullback_touch_atr': [0.01, 5],
  'strategy.pullback_lookback': [1, 50],
  'strategy.zscore_window': [5, 300],
  'strategy.zscore_entry': [0.5, 6],
  'strategy.sl_atr_mult': [0.2, 10],
  'strategy.tp1_atr_mult': [0.2, 20],
  'strategy.tp2_atr_mult': [0.4, 30],
  'strategy.swing_lookback': [1, 30],
  'quant_ml.cusum_threshold_vol': [0.2, 10],
  'quant_ml.vol_window': [6, 300],
  'quant_ml.tb_pt_mult': [0.2, 10],
  'quant_ml.tb_sl_mult': [0.2, 10],
  'quant_ml.tb_vertical_bars': [1, 200],
  'quant_ml.meta_min_samples': [20, 5000],
  'quant_ml.meta_prob_threshold': [0.5, 0.99],
  'quant_ml.ts_splits': [2, 20],
  'quant_ml.random_state': [0, 999999],
  'hygiene.cooldown_bars': [0, 200],
  'hygiene.max_signal_age_bars': [1, 50],
  'hygiene.atr_spike_z': [0.5, 20],
  'hygiene.spread_cap_ratio': [1.0, 10.0],
  'execution.spread_points': [0.0, 20.0],
  'execution.slippage_points': [0.0, 20.0],
  'feeds.calibration_offset_mt5': [-200.0, 200.0],
  'price.max_calibration_offset_pct': [0.05, 2.0],
};

let runtimeConfig: QuantConfig = structuredClone(DEFAULT_CONFIG);

export function getConfig(): QuantConfig {
  return runtimeConfig;
}

export function updateConfig(
  patch: Partial<{ [K in keyof QuantConfig]: Partial<QuantConfig[K]> }>
): { config: QuantConfig; rejected: string[] } {
  const next = structuredClone(runtimeConfig);
  const rejected: string[] = [];

  (Object.keys(patch) as (keyof QuantConfig)[]).forEach((section) => {
    const partialSection = patch[section];
    if (!partialSection || typeof partialSection !== 'object') return;
    const target = next[section] as Record<string, number>;
    for (const [k, v] of Object.entries(partialSection)) {
      if (!(k in target)) continue;
      if (typeof v !== 'number' || !Number.isFinite(v)) {
        rejected.push(`${section}.${k}: must be a finite number`);
        continue;
      }
      const bound = CONFIG_BOUNDS[`${section}.${k}`];
      if (bound && (v < bound[0] || v > bound[1])) {
        rejected.push(`${section}.${k}: ${v} out of safe range [${bound[0]}, ${bound[1]}]`);
        continue;
      }
      target[k] = v;
    }
  });

  // Cross-field structural invariants
  if (next.strategy.ema_fast >= next.strategy.ema_slow) {
    rejected.push('strategy.ema_fast must be < strategy.ema_slow');
    next.strategy.ema_fast = runtimeConfig.strategy.ema_fast;
    next.strategy.ema_slow = runtimeConfig.strategy.ema_slow;
  }
  if (next.strategy.tp1_atr_mult >= next.strategy.tp2_atr_mult) {
    rejected.push('strategy.tp1_atr_mult must be < strategy.tp2_atr_mult');
    next.strategy.tp1_atr_mult = runtimeConfig.strategy.tp1_atr_mult;
    next.strategy.tp2_atr_mult = runtimeConfig.strategy.tp2_atr_mult;
  }
  if (next.regime.hurst_meanrev_max >= next.regime.hurst_trending_min) {
    rejected.push('regime.hurst_meanrev_max must be < regime.hurst_trending_min');
    next.regime.hurst_meanrev_max = runtimeConfig.regime.hurst_meanrev_max;
    next.regime.hurst_trending_min = runtimeConfig.regime.hurst_trending_min;
  }

  runtimeConfig = next;
  return { config: runtimeConfig, rejected };
}

export function resetConfig(): QuantConfig {
  runtimeConfig = structuredClone(DEFAULT_CONFIG);
  return runtimeConfig;
}
