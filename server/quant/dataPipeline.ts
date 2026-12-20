import { getConfig } from './config.ts';
import type { FeatureBar, OhlcvBar, QuantConfig } from './types.ts';

export const INTERVAL_MS_MAP: Record<string, number> = {
  '5m': 5 * 60_000,
  '15m': 15 * 60_000,
  '30m': 30 * 60_000,
  '1h': 60 * 60_000,
  '4h': 4 * 60 * 60_000,
  '1d': 24 * 60 * 60_000,
};

export function getIntervalMs(interval: string): number {
  const norm = interval.toLowerCase().replace(/^m(\d+)$/, '$1m').replace(/^h(\d+)$/, '$1h').replace(/^d(\d+)$/, '$1d');
  return INTERVAL_MS_MAP[norm] ?? 60 * 60_000;
}

function mean(values: number[]): number {
  let sum = 0;
  for (let i = 0; i < values.length; i++) sum += values[i];
  return sum / values.length;
}

function sampleStd(values: number[]): number {
  if (values.length < 2) return NaN;
  const m = mean(values);
  let acc = 0;
  for (let i = 0; i < values.length; i++) {
    const d = values[i] - m;
    acc += d * d;
  }
  return Math.sqrt(acc / (values.length - 1));
}

function round2(n: number): number {
  return Math.round(n * 100) / 100;
}

/**
 * Clean & validate OHLCV bars strictly:
 * valid UTC timestamps, finite & strictly positive OHLC, high >= max(open,close),
 * low <= min(open,close), sorted ascending, deduplicated keeping last bar.
 */
export function sanitizeOhlcv(bars: OhlcvBar[]): OhlcvBar[] {
  if (!Array.isArray(bars) || !bars.length) return [];
  const byTs = new Map<number, OhlcvBar>();
  for (const b of bars) {
    const ms = Date.parse(b.timestamp);
    if (!Number.isFinite(ms)) continue;
    if (
      !Number.isFinite(b.open) ||
      !Number.isFinite(b.high) ||
      !Number.isFinite(b.low) ||
      !Number.isFinite(b.close)
    ) {
      continue;
    }
    if (b.open <= 0 || b.high <= 0 || b.low <= 0 || b.close <= 0) continue;
    if (b.high < Math.max(b.open, b.close) || b.low > Math.min(b.open, b.close) || b.high < b.low) {
      continue;
    }
    byTs.set(ms, {
      timestamp: new Date(ms).toISOString(),
      open: b.open,
      high: b.high,
      low: b.low,
      close: b.close,
      volume: Number.isFinite(b.volume) && b.volume >= 0 ? b.volume : 0,
    });
  }
  return Array.from(byTs.entries())
    .sort((a, b) => a[0] - b[0])
    .map(([, bar]) => bar);
}

/**
 * Filter out crypto PAXG bars during dead gold-market weekend window (Sat UTC / Fri >=22:00 UTC / Sun <22:00 UTC)
 * so EMA/ATR/Hurst reflect liquid XAUUSD sessions.
 */
export function filterWeekendBarsForXau(bars: OhlcvBar[]): { filtered: OhlcvBar[]; removed: number } {
  const kept: OhlcvBar[] = [];
  let removed = 0;
  for (const b of bars) {
    const d = new Date(b.timestamp);
    const day = d.getUTCDay(); // 0=Sun, 5=Fri, 6=Sat
    const hour = d.getUTCHours();
    const isClosedWeekend =
      day === 6 || (day === 5 && hour >= 22) || (day === 0 && hour < 22);
    if (isClosedWeekend) {
      removed++;
      continue;
    }
    kept.push(b);
  }
  return { filtered: kept, removed };
}

/**
 * Count missing-candle gaps (> 1.5x expected interval) excluding normal weekend breaks (> 36h).
 */
export function countIntraweekGaps(bars: OhlcvBar[], interval: string): number {
  const stepMs = getIntervalMs(interval);
  let gaps = 0;
  for (let i = 1; i < bars.length; i++) {
    const dt = Date.parse(bars[i].timestamp) - Date.parse(bars[i - 1].timestamp);
    if (dt > stepMs * 1.5 && dt < 36 * 3600_000) {
      gaps++;
    }
  }
  return gaps;
}

/**
 * Separate raw_feed_price, calibration_offset, and execution_price.
 * Rejects non-finite values and offsets exceeding ±max_calibration_offset_pct.
 */
export function splitPriceIdentity(
  rawFeedPrice: number,
  calibrationOffset = 0,
  cfg: QuantConfig = getConfig()
) {
  const capPct = cfg.price.max_calibration_offset_pct;
  if (!Number.isFinite(rawFeedPrice) || rawFeedPrice <= 0) {
    throw new Error(`Invalid raw_feed_price: ${rawFeedPrice}`);
  }
  if (!Number.isFinite(calibrationOffset)) {
    throw new Error(`Invalid non-finite calibration_offset: ${calibrationOffset}`);
  }
  const offsetPct = (Math.abs(calibrationOffset) / rawFeedPrice) * 100;
  if (offsetPct > capPct) {
    throw new Error(
      `Calibration offset ${calibrationOffset >= 0 ? '+' : ''}${calibrationOffset.toFixed(2)} (${offsetPct.toFixed(2)}%) exceeds cap ${capPct}%`
    );
  }
  return {
    raw_feed_price: round2(rawFeedPrice),
    calibration_offset: round2(calibrationOffset),
    execution_price: round2(rawFeedPrice + calibrationOffset),
  };
}

/**
 * Drop the final bar(s) if their close time has not yet passed (strict anti-lookahead on live feeds).
 */
export function dropUnclosedBar(
  bars: OhlcvBar[],
  interval: string,
  nowMs = Date.now()
): OhlcvBar[] {
  if (!bars.length) return [];
  const stepMs = getIntervalMs(interval);
  let end = bars.length;
  while (end > 0) {
    const lastMs = Date.parse(bars[end - 1].timestamp);
    if (!Number.isFinite(lastMs) || lastMs + stepMs > nowMs) {
      end--;
    } else {
      break;
    }
  }
  return bars.slice(0, end);
}

/**
 * Check if the latest closed bar is fresh enough for actionable OP signals.
 */
export function checkBarFreshness(
  barTimestamp: string,
  interval: string,
  maxAgeBars: number,
  nowMs = Date.now()
): { fresh: boolean; ageMinutes: number; maxAllowedMinutes: number; closeUtc: string; isUnclosed: boolean } {
  const stepMs = getIntervalMs(interval);
  const openMs = Date.parse(barTimestamp);
  const closeMs = openMs + stepMs;
  const isUnclosed = Number.isFinite(openMs) && nowMs < closeMs;
  const ageMinutes = Number.isFinite(closeMs)
    ? Math.max(0, Math.round(((nowMs - closeMs) / 60_000) * 10) / 10)
    : Infinity;
  const maxAllowedMinutes = Math.round(((maxAgeBars * stepMs) / 60_000) * 10) / 10;
  return {
    fresh: Number.isFinite(openMs) && !isUnclosed && nowMs - closeMs <= maxAgeBars * stepMs,
    ageMinutes,
    maxAllowedMinutes,
    closeUtc: Number.isFinite(closeMs) ? new Date(closeMs).toISOString() : '',
    isUnclosed,
  };
}

/**
 * Add strictly causal features matching data_pipeline.py:
 * Every feature at index t uses only data at indices <= t.
 */
export function addCausalFeatures(
  bars: OhlcvBar[],
  cfg: QuantConfig = getConfig(),
  spread?: number | null
): FeatureBar[] {
  const n = bars.length;
  const atrW = Math.max(1, Math.floor(cfg.regime.atr_window));
  const emaFastSpan = Math.max(1, Math.floor(cfg.strategy.ema_fast));
  const emaSlowSpan = Math.max(1, Math.floor(cfg.strategy.ema_slow));
  const sw = Math.max(1, Math.floor(cfg.strategy.swing_lookback));
  const vw = Math.max(2, Math.floor(cfg.quant_ml.vol_window));
  const vwMin = Math.floor(vw / 2);
  const zw = Math.max(2, Math.floor(cfg.strategy.zscore_window));
  const zwMin = Math.floor(zw / 2);
  const rsiW = Math.max(1, Math.floor(cfg.strategy.rsi_window));

  const alphaFast = 2 / (emaFastSpan + 1);
  const alphaSlow = 2 / (emaSlowSpan + 1);
  const alphaRsi = 1 / rsiW;

  const trArr: number[] = new Array(n);
  const atrArr: (number | null)[] = new Array(n).fill(null);
  const logRetArr: (number | null)[] = new Array(n).fill(null);

  let emaFast = 0;
  let emaSlow = 0;
  let avgGain = 0;
  let avgLoss = 0;
  let rsiInitialized = false;

  const out: FeatureBar[] = new Array(n);

  for (let i = 0; i < n; i++) {
    const b = bars[i];
    const prevClose = i > 0 ? bars[i - 1].close : NaN;
    const tr =
      i === 0
        ? b.high - b.low
        : Math.max(b.high - b.low, Math.abs(b.high - prevClose), Math.abs(b.low - prevClose));
    trArr[i] = tr;

    // Causal Wilder ATR (smoothed to align with Wilder RSI and MT5 standard)
    let atr: number | null = null;
    if (i + 1 === atrW) {
      let sum = 0;
      for (let j = 0; j < atrW; j++) sum += trArr[j];
      atr = sum / atrW;
    } else if (i + 1 > atrW && atrArr[i - 1] !== null) {
      atr = ((atrArr[i - 1] as number) * (atrW - 1) + tr) / atrW;
    }
    atrArr[i] = atr;

    // EMA adjust=False
    if (i === 0) {
      emaFast = b.close;
      emaSlow = b.close;
    } else {
      emaFast = alphaFast * b.close + (1 - alphaFast) * emaFast;
      emaSlow = alphaSlow * b.close + (1 - alphaSlow) * emaSlow;
    }

    // Past-only swing high/low using window [i - (2*sw+1), i - 1]
    let swingHigh: number | null = null;
    let swingLow: number | null = null;
    const swWin = 2 * sw + 1;
    const swMin = sw + 1;
    const swEnd = i - 1;
    const swStart = Math.max(0, swEnd - swWin + 1);
    if (swEnd >= 0 && swEnd - swStart + 1 >= swMin) {
      let hi = -Infinity;
      let lo = Infinity;
      for (let j = swStart; j <= swEnd; j++) {
        if (bars[j].high > hi) hi = bars[j].high;
        if (bars[j].low < lo) lo = bars[j].low;
      }
      swingHigh = hi;
      swingLow = lo;
    }

    // Log return & rolling volatility
    if (i > 0 && bars[i - 1].close > 0 && b.close > 0) {
      logRetArr[i] = Math.log(b.close / bars[i - 1].close);
    }
    let retVol: number | null = null;
    const rvStart = Math.max(0, i - vw + 1);
    const rvVals: number[] = [];
    for (let j = rvStart; j <= i; j++) {
      if (logRetArr[j] !== null) rvVals.push(logRetArr[j] as number);
    }
    if (rvVals.length >= vwMin) {
      const s = sampleStd(rvVals);
      retVol = Number.isFinite(s) ? s : null;
    }

    // Short vol ratio (6-bar window)
    let volRatio: number | null = null;
    const svVals: number[] = [];
    for (let j = Math.max(0, i - 5); j <= i; j++) {
      if (logRetArr[j] !== null) svVals.push(logRetArr[j] as number);
    }
    if (svVals.length >= 3 && retVol !== null && retVol > 0) {
      const sv = sampleStd(svVals);
      if (Number.isFinite(sv)) volRatio = sv / retVol;
    }

    // Momentum
    const momentum10 = i >= 10 && bars[i - 10].close > 0 ? b.close / bars[i - 10].close - 1 : null;
    const ret3 = i >= 3 && bars[i - 3].close > 0 ? b.close / bars[i - 3].close - 1 : null;

    // Wilder RSI (ewm alpha=1/window, adjust=False)
    let rsi: number | null = null;
    if (i > 0) {
      const delta = b.close - bars[i - 1].close;
      const gain = Math.max(0, delta);
      const loss = Math.max(0, -delta);
      if (!rsiInitialized) {
        avgGain = gain;
        avgLoss = loss;
        rsiInitialized = true;
      } else {
        avgGain = alphaRsi * gain + (1 - alphaRsi) * avgGain;
        avgLoss = alphaRsi * loss + (1 - alphaRsi) * avgLoss;
      }
      if (i >= rsiW) {
        if (avgLoss === 0) {
          rsi = avgGain === 0 ? 50 : 100;
        } else {
          const rs = avgGain / avgLoss;
          rsi = 100 - 100 / (1 + rs);
        }
      }
    }

    // Z-score of close
    let zscore: number | null = null;
    const zStart = Math.max(0, i - zw + 1);
    if (i - zStart + 1 >= zwMin) {
      const slice: number[] = [];
      for (let j = zStart; j <= i; j++) slice.push(bars[j].close);
      const m = mean(slice);
      const s = sampleStd(slice);
      if (Number.isFinite(s) && s > 0) {
        zscore = (b.close - m) / s;
      }
    }

    // ATR Z-score
    let atrZ: number | null = null;
    if (atr !== null) {
      const aVals: number[] = [];
      for (let j = Math.max(0, i - vw + 1); j <= i; j++) {
        if (atrArr[j] !== null) aVals.push(atrArr[j] as number);
      }
      if (aVals.length >= vwMin) {
        const m = mean(aVals);
        const s = sampleStd(aVals);
        if (Number.isFinite(s) && s > 0) {
          atrZ = (atr - m) / s;
        }
      }
    }

    const hour = new Date(b.timestamp).getUTCHours();
    const hourSin = Math.sin((2 * Math.PI * hour) / 24);
    const hourCos = Math.cos((2 * Math.PI * hour) / 24);

    out[i] = {
      ...b,
      tr,
      atr,
      emaFast,
      emaSlow,
      swingHigh,
      swingLow,
      retVol,
      momentum10,
      rsi,
      zscore,
      atrZ,
      hourSin,
      hourCos,
      distSwingHi: atr !== null && atr > 0 && swingHigh !== null ? (swingHigh - b.close) / atr : null,
      distSwingLo: atr !== null && atr > 0 && swingLow !== null ? (b.close - swingLow) / atr : null,
      emaGap: atr !== null && atr > 0 ? (emaFast - emaSlow) / atr : null,
      ret3,
      volRatio,
      spread: spread ?? null,
    };
  }

  return out;
}
