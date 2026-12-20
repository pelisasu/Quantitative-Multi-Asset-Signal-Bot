export interface FeedAttempt {
  source: string;
  status: 'ok' | 'skipped' | 'failed' | 'invalid';
  reason: string;
}

export interface SignalPayload {
  timestamp: string;
  bar_close_ts?: string;
  symbol: string;
  timeframe: string;
  tf?: string;
  regime: string;
  style: string;
  direction: 'BUY' | 'SELL';
  side?: 'BUY' | 'SELL';
  entry_ref: number;
  entry?: number;
  stop_loss: number;
  sl?: number;
  take_profit_1: number;
  take_profit_2: number;
  tp?: number;
  rr?: number;
  atr: number;
  signal_id: string;
  dedup_key?: string;
  bar_index: number;
  source_name: string;
  calibration_offset: number;
  raw_entry_ref?: number;
  is_fallback_historical?: boolean;
  setup: string;
  reason: string;
  macro_aligned?: boolean;
}

export interface ChartBar {
  timestamp: string;
  time: string;
  close: number;
  emaFast: number | null;
  emaSlow: number | null;
  rsi: number | null;
  zscore: number | null;
}

export interface LiveResponse {
  version: string;
  interval: string;
  requested_interval?: string;
  freshness?: {
    fresh: boolean;
    ageMinutes: number;
    maxAllowedMinutes: number;
  };
  gate_block_reason?: string | null;
  feed: {
    source_name: string;
    actual_interval?: string;
    is_fallback_historical?: boolean;
    gaps_detected?: number;
    weekend_bars_filtered?: number;
    attempts: FeedAttempt[];
    raw_feed_price: number;
    calibration_offset: number;
    calibrated_price: number;
    bars: number;
    spot_mid: number | null;
    spot_spread: number | null;
    spot_note: string;
  };
  price_identity: {
    raw_feed_price: number;
    calibration_offset: number;
    execution_price: number;
  };
  latest_bar: {
    timestamp: string;
    open: number;
    high: number;
    low: number;
    close: number;
    volume: number;
    atr: number | null;
    atr_z: number | null;
    ema_fast: number | null;
    ema_slow: number | null;
    rsi: number | null;
    zscore: number | null;
    swing_high: number | null;
    swing_low: number | null;
  };
  regime: {
    regime: string;
    hurst: number | null;
    atr: number | null;
    atrZ: number | null;
    reason: string;
  };
  htf_context?: {
    htf_timeframe: string;
    bars_used: number;
    bias: 'BULL' | 'BEAR' | 'NEUTRAL';
    note: string;
  };
  macro: {
    real_yield_delta: number | null;
    bias: -1 | 0 | 1;
  };
  environment: {
    ok: boolean;
    reasons: string[];
  };
  signal: SignalPayload | null;
  alert_preview: string | null;
  bars_dropped_unclosed: number;
  chart_bars: ChartBar[];
}

export interface BacktestResponse {
  summary: {
    symbol: string;
    timeframe: string;
    source_name: string;
    bars_analyzed: number;
    range_start: string | null;
    range_end: string | null;
    primary_signals_total: number;
    accepted_signals: number;
    rejected_signals: number;
    cusum_events: number;
    meta_min_samples: number;
    meta_model_usable: boolean;
    meta_note: string;
    wins: number;
    losses: number;
    timeouts: number;
    win_rate_pct: number;
    profit_factor: number | null;
    profit_factor_note: string;
    cumulative_r: number;
    max_drawdown_r: number;
  };
  regime_counts: Record<string, number>;
  rejected_counts: Record<string, number>;
  triple_barrier: {
    tp_hit: number;
    sl_hit: number;
    timeout: number;
    total_labeled: number;
  };
  equity_curve: Array<{ index: number; timestamp: string; cumulativeR: number; label: string }>;
  signals: Array<
    SignalPayload & {
      accepted: boolean;
      hygiene_reason: string;
      tb_label?: -1 | 0 | 1;
      tb_exit_ts?: string | null;
      tb_return_r?: number | null;
    }
  >;
  chart_bars: ChartBar[];
  sample_cusum_labels: Array<{
    event_idx: number;
    timestamp: string;
    close_event: number;
    upper: number;
    lower: number;
    label: -1 | 0 | 1;
    hit_idx: number | null;
    vertical_timeout: boolean;
  }>;
}

export interface ReportSummary {
  id: string;
  title: string;
  group: 'audit' | 'research';
  file: string;
  sizeBytes: number;
}

export interface SelfTestResponse {
  all_passed: boolean;
  total: number;
  passed: number;
  tests: Array<{ name: string; passed: boolean; detail: string }>;
}

export interface SignalStoreState {
  signals: SignalPayload[];
  last_timestamps: Record<string, string>;
  alerts_sent_count?: number;
  total_accepted: number;
}

export async function apiJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  const data = await res.json();
  if (!res.ok) {
    throw new Error(data?.error || `HTTP ${res.status}`);
  }
  return data as T;
}
