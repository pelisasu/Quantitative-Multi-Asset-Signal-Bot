import { getConfig } from './config.ts';
import type { FeatureBar, QuantConfig, TripleBarrierLabel } from './types.ts';

function round4(n: number): number {
  return Math.round(n * 10000) / 10000;
}

/**
 * Symmetric CUSUM event filter on log-returns (matching quant_ml.py v4.8.1).
 */
export function cusumFilter(
  bars: FeatureBar[],
  thresholdVolMult?: number,
  cfg: QuantConfig = getConfig()
): number[] {
  const mult = thresholdVolMult ?? cfg.quant_ml.cusum_threshold_vol;
  const events: number[] = [];
  let sPos = 0;
  let sNeg = 0;
  for (let t = 1; t < bars.length; t++) {
    const v = bars[t].retVol;
    if (v === null || v <= 0) continue;
    if (bars[t - 1].close <= 0 || bars[t].close <= 0) continue;
    const thr = mult * v;
    const r = Math.log(bars[t].close / bars[t - 1].close);
    sPos = Math.max(0, sPos + r);
    sNeg = Math.min(0, sNeg + r);
    if (sPos >= thr) {
      events.push(t);
      sPos = 0;
    } else if (sNeg <= -thr) {
      events.push(t);
      sNeg = 0;
    }
  }
  return events;
}

/**
 * Triple Barrier Labeling with percentage barriers scaled by log-return volatility
 * and intrabar SL-priority when both barriers are touched in the same bar.
 */
export function tripleBarrierLabels(
  bars: FeatureBar[],
  events: number[],
  options: {
    ptMult?: number;
    slMult?: number;
    verticalBars?: number;
    directions?: Record<number, -1 | 1>;
    useHighLow?: boolean;
  } = {},
  cfg: QuantConfig = getConfig()
): TripleBarrierLabel[] {
  const pt = options.ptMult ?? cfg.quant_ml.tb_pt_mult;
  const sl = options.slMult ?? cfg.quant_ml.tb_sl_mult;
  const vb = Math.floor(options.verticalBars ?? cfg.quant_ml.tb_vertical_bars);
  const useHighLow = options.useHighLow ?? true;

  const n = bars.length;
  const rows: TripleBarrierLabel[] = [];

  for (const t0 of events) {
    if (t0 < 0 || t0 >= n) continue;
    const c0 = bars[t0].close;
    const v = bars[t0].retVol;
    if (v === null || v <= 0) continue;

    const dir: -1 | 1 = options.directions?.[t0] ?? 1;
    const upper = c0 * (1 + (dir > 0 ? pt : sl) * v);
    const lower = c0 * (1 - (dir > 0 ? sl : pt) * v);

    let label: -1 | 0 | 1 = 0;
    let hitBar: number | null = null;
    const endIdx = Math.min(t0 + 1 + vb, n);
    for (let j = t0 + 1; j < endIdx; j++) {
      const hi = useHighLow ? bars[j].high : bars[j].close;
      const lo = useHighLow ? bars[j].low : bars[j].close;
      const upperHit = hi >= upper;
      const lowerHit = lo <= lower;
      if (upperHit || lowerHit) {
        // Both touched in same bar => SL priority for event direction
        label = upperHit && lowerHit ? ((-dir) as -1 | 1) : upperHit ? 1 : -1;
        hitBar = j;
        break;
      }
    }

    if (hitBar === null && t0 + vb >= n) continue; // incomplete horizon
    rows.push({
      event_idx: t0,
      timestamp: bars[t0].timestamp,
      close_event: round4(c0),
      upper: round4(upper),
      lower: round4(lower),
      label,
      hit_idx: hitBar,
      vertical_timeout: label === 0,
    });
  }

  return rows;
}
