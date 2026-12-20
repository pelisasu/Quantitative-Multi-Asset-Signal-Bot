export interface OhlcvBar {
  timestamp: string; // ISO-8601 UTC
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export interface FeatureBar extends OhlcvBar {
  tr: number;
  atr: number | null;
  emaFast: number | null;
  emaSlow: number | null;
  swingHigh: number | null;
  swingLow: number | null;
  retVol: number | null;
  momentum10: number | null;
  rsi: number | null;
  zscore: number | null;
  atrZ: number | null;
  hourSin: number;
  hourCos: number;
  distSwingHi: number | null;
  distSwingLo: number | null;
  emaGap: number | null;
  ret3: number | null;
  volRatio: number | null;
  spread?: number | null;
}

export type RegimeLabel =
  | 'TREND_EXPANSION'
  | 'RANGE_CONSOLIDATION'
  | 'EXTREME_VOLATILITY'
  | 'TRANSITION';

export interface RegimeResult {
  regime: RegimeLabel;
  hurst: number | null;
  atr: number | null;
  atrZ: number | null;
  reason: string;
}

export interface PrimarySignal {
  style: 'trend_pullback' | 'mean_reversion';
  regime: RegimeLabel;
  direction: 'BUY' | 'SELL';
  entry_ref: number;
  stop_loss: number;
  take_profit_1: number;
  take_profit_2: number;
  atr: number;
  bar_index: number;
  setup: string;
  reason: string;
  macro_aligned?: boolean;
  htf_bias?: 'BULL' | 'BEAR' | 'NEUTRAL';
  htf_aligned?: boolean | null;
  htf_note?: string;
}

export interface BuiltSignal extends PrimarySignal {
  timestamp: string; // bar open ISO-8601 UTC
  bar_close_ts: string; // bar close ISO-8601 UTC (INV-01 / INV-02 / INV-04)
  symbol: string;
  timeframe: string;
  tf: string; // canonical alias of timeframe
  side: 'BUY' | 'SELL'; // canonical alias of direction
  entry: number; // canonical alias of calibrated entry_ref
  sl: number; // canonical alias of calibrated stop_loss
  tp: number; // canonical alias of calibrated take_profit_2
  rr: number; // risk-reward ratio (|tp - entry| / |entry - sl|)
  signal_id: string;
  dedup_key: string; // canonical persistent idempotency key
  source_name: string;
  calibration_offset: number;
  raw_entry_ref?: number;
  is_fallback_historical?: boolean;
  meta_probability?: number;
}

export interface FeedAttempt {
  source: string;
  status: 'ok' | 'skipped' | 'failed' | 'invalid';
  reason: string;
}

export interface FeedMeta {
  source_name: string;
  actual_interval: string;
  is_fallback_historical: boolean;
  attempts: FeedAttempt[];
  raw_feed_price: number;
  calibration_offset: number;
  calibrated_price: number;
  bars: number;
  spot_mid: number | null;
  spot_spread: number | null;
  spot_note: string;
  gaps_detected: number;
  weekend_bars_filtered: number;
  bars_dropped_unclosed?: number;
}

export interface TripleBarrierLabel {
  event_idx: number;
  timestamp: string;
  close_event: number;
  upper: number;
  lower: number;
  label: -1 | 0 | 1;
  hit_idx: number | null;
  vertical_timeout: boolean;
}

export interface QuantConfig {
  regime: {
    hurst_trending_min: number;
    hurst_meanrev_max: number;
    atr_window: number;
    atr_expansion_z: number;
    atr_spike_z: number;
    spread_cap_ratio: number;
    base_spread_xau: number;
    range_band_lookback: number;
    range_band_atr_mult: number;
  };
  strategy: {
    ema_fast: number;
    ema_slow: number;
    rsi_window: number;
    rsi_long_max: number;
    rsi_short_min: number;
    pullback_touch_atr: number;
    pullback_lookback: number;
    zscore_window: number;
    zscore_entry: number;
    sl_atr_mult: number;
    tp1_atr_mult: number;
    tp2_atr_mult: number;
    swing_lookback: number;
  };
  quant_ml: {
    cusum_threshold_vol: number;
    vol_window: number;
    tb_pt_mult: number;
    tb_sl_mult: number;
    tb_vertical_bars: number;
    meta_min_samples: number;
    meta_prob_threshold: number;
    ts_splits: number;
    random_state: number;
  };
  hygiene: {
    cooldown_bars: number;
    max_signal_age_bars: number;
    atr_spike_z: number;
    spread_cap_ratio: number;
  };
  execution: {
    spread_points: number;
    slippage_points: number;
  };
  feeds: {
    calibration_offset_mt5: number;
  };
  price: {
    max_calibration_offset_pct: number;
  };
}
