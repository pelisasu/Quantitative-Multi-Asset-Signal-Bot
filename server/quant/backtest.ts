import { getConfig } from './config.ts';
import {
  addCausalFeatures,
  checkBarFreshness,
  sanitizeOhlcv,
  splitPriceIdentity,
} from './dataPipeline.ts';
import { classifyRegime } from './regimeEngine.ts';
import { cusumFilter, tripleBarrierLabels } from './quantMl.ts';
import {
  SignalStore,
  buildSignal,
  checkEnvironment,
  formatAlertHtml,
  validatePriceOrder,
} from './signalHygiene.ts';
import { escapeHtml } from './telegram.ts';
import { computeHtfContext, applyHtfConsensus, generatePrimarySignal } from './strategies.ts';
import { detectSirineEvents } from './companions/sirine.ts';
import { classifyMacroRegime } from './companions/fund1.ts';
import { evaluateCompareBreakout } from './companions/compare.ts';
import { evaluateRevoStructure } from './companions/revo.ts';
import { computeNovaSqzSnapshot, evaluateNovaSqz } from './companions/novaSqz.ts';
import type { BuiltSignal, OhlcvBar, RegimeLabel } from './types.ts';

export interface BacktestSignalRow extends BuiltSignal {
  accepted: boolean;
  hygiene_reason: string;
  tb_label?: -1 | 0 | 1;
  tb_exit_ts?: string | null;
  tb_return_r?: number | null;
  exit_reason?: 'SL' | 'TP2' | 'TIMEOUT' | 'GAP_SL' | 'GAP_TP2' | 'SKIPPED_OPEN_POS' | 'SKIPPED_END_OF_DATA';
}

export function runPipelineBacktest(
  rawBars: OhlcvBar[],
  opts: {
    symbol?: string;
    timeframe?: string;
    sourceName?: string;
    calibrationOffset?: number;
    realYieldDelta?: number | null;
    ptMult?: number;
    slMult?: number;
    verticalBars?: number;
    spread?: number | null;
    slippage?: number | null;
    allowOverlap?: boolean;
  } = {}
) {
  const cfg = getConfig();
  const cleanBars = sanitizeOhlcv(rawBars);
  const features = addCausalFeatures(cleanBars, cfg, opts.spread ?? null);
  const symbol = opts.symbol ?? 'XAUUSD';
  const timeframe = (opts.timeframe ?? 'H1').toUpperCase();
  const sourceName = opts.sourceName ?? 'unknown';
  const calOffset = opts.calibrationOffset ?? 0;
  const realYieldDelta = opts.realYieldDelta ?? null;

  const spreadPts = opts.spread ?? cfg.execution.spread_points;
  const slipPts = opts.slippage ?? cfg.execution.slippage_points;
  const halfSpread = Math.max(0, spreadPts) / 2;
  const slip = Math.max(0, slipPts);
  const allowOverlap = opts.allowOverlap ?? false;

  const store = new SignalStore();
  const regimeCounts: Record<RegimeLabel, number> = {
    TREND_EXPANSION: 0,
    RANGE_CONSOLIDATION: 0,
    EXTREME_VOLATILITY: 0,
    TRANSITION: 0,
  };

  const rawSignals: BacktestSignalRow[] = [];
  const rejectedCounts: Record<string, number> = {};

  for (let i = 0; i < features.length; i++) {
    const reg = classifyRegime(features, i, opts.spread ?? null, 300, cfg);
    regimeCounts[reg.regime]++;

    const primary = generatePrimarySignal(features, i, reg, realYieldDelta, cfg);
    if (!primary) continue;

    const env = checkEnvironment(features, i, opts.spread ?? null, cfg);
    const built = buildSignal(features, i, primary, {
      symbol,
      timeframe,
      sourceName,
      calibrationOffset: calOffset,
    });

    if (!env.ok) {
      const key = `env:${env.reasons.join(';')}`;
      rejectedCounts[key] = (rejectedCounts[key] ?? 0) + 1;
      rawSignals.push({ ...built, accepted: false, hygiene_reason: env.reasons.join('; ') });
      continue;
    }

    const res = store.accept(built, cfg);
    if (!res.accepted) {
      rejectedCounts[res.reason] = (rejectedCounts[res.reason] ?? 0) + 1;
      rawSignals.push({ ...built, accepted: false, hygiene_reason: res.reason });
    } else {
      rawSignals.push({ ...built, accepted: true, hygiene_reason: 'ok' });
    }
  }

  // CUSUM events + Triple Barrier labeling
  const cusumEvents = cusumFilter(features, undefined, cfg);
  const cusumLabels = tripleBarrierLabels(
    features,
    cusumEvents,
    {
      ptMult: opts.ptMult ?? cfg.quant_ml.tb_pt_mult,
      slMult: opts.slMult ?? cfg.quant_ml.tb_sl_mult,
      verticalBars: opts.verticalBars ?? cfg.quant_ml.tb_vertical_bars,
      useHighLow: true,
    },
    cfg
  );

  const tbCounts = {
    tp_hit: cusumLabels.filter((l) => l.label === 1).length,
    sl_hit: cusumLabels.filter((l) => l.label === -1).length,
    timeout: cusumLabels.filter((l) => l.label === 0).length,
    total_labeled: cusumLabels.length,
  };

  // Manual-style replay with spread + slippage + gap-open + optional single-position lock
  const verticalBars = Math.floor(opts.verticalBars ?? cfg.quant_ml.tb_vertical_bars);
  let cumulativeR = 0;
  let peakR = 0;
  let maxDdR = 0;
  let wins = 0;
  let losses = 0;
  let timeouts = 0;
  let skippedOverlap = 0;
  let skippedEndOfData = 0;
  let grossWinR = 0;
  let grossLossR = 0;
  let activeExitIdx = -1;

  const equityCurve: Array<{ index: number; timestamp: string; cumulativeR: number; label: string }> = [
    { index: 0, timestamp: features[0]?.timestamp ?? '', cumulativeR: 0, label: 'Start' },
  ];

  for (const s of rawSignals) {
    if (!s.accepted) continue;
    if (s.bar_index + 1 >= features.length) {
      s.exit_reason = 'SKIPPED_END_OF_DATA';
      skippedEndOfData++;
      continue;
    }
    if (!allowOverlap && s.bar_index <= activeExitIdx) {
      s.exit_reason = 'SKIPPED_OPEN_POS';
      skippedOverlap++;
      rejectedCounts['open_position_overlap'] = (rejectedCounts['open_position_overlap'] ?? 0) + 1;
      continue;
    }

    const slDist = Math.abs(s.entry_ref - s.stop_loss);
    if (!Number.isFinite(slDist) || slDist <= 0) continue;

    // Realistic market entry fill on next bar or close + half-spread + slippage
    const entryFill =
      s.direction === 'BUY'
        ? s.entry_ref + halfSpread + slip
        : s.entry_ref - halfSpread - slip;

    const sl = s.stop_loss;
    const tp = s.take_profit_2;

    let outcome: -1 | 0 | 1 = 0;
    let exitReason: BacktestSignalRow['exit_reason'] = 'TIMEOUT';
    let exitIdx: number | null = null;
    let exitPrice = entryFill;
    const maxJ = Math.min(s.bar_index + verticalBars, features.length - 1);

    for (let j = s.bar_index + 1; j <= maxJ; j++) {
      const b = features[j];
      const barOpen = b.open + calOffset;
      const barHigh = b.high + calOffset;
      const barLow = b.low + calOffset;

      if (s.direction === 'BUY') {
        if (barOpen <= sl) {
          outcome = -1;
          exitReason = 'GAP_SL';
          exitPrice = barOpen - halfSpread - slip;
          exitIdx = j;
          break;
        }
        if (barLow <= sl) {
          outcome = -1;
          exitReason = 'SL';
          exitPrice = sl - halfSpread - slip;
          exitIdx = j;
          break;
        }
        if (barOpen >= tp) {
          outcome = 1;
          exitReason = 'GAP_TP2';
          exitPrice = barOpen - halfSpread - slip;
          exitIdx = j;
          break;
        }
        if (barHigh >= tp) {
          outcome = 1;
          exitReason = 'TP2';
          exitPrice = tp - halfSpread;
          exitIdx = j;
          break;
        }
      } else {
        if (barOpen >= sl) {
          outcome = -1;
          exitReason = 'GAP_SL';
          exitPrice = barOpen + halfSpread + slip;
          exitIdx = j;
          break;
        }
        if (barHigh >= sl) {
          outcome = -1;
          exitReason = 'SL';
          exitPrice = sl + halfSpread + slip;
          exitIdx = j;
          break;
        }
        if (barOpen <= tp) {
          outcome = 1;
          exitReason = 'GAP_TP2';
          exitPrice = barOpen + halfSpread + slip;
          exitIdx = j;
          break;
        }
        if (barLow <= tp) {
          outcome = 1;
          exitReason = 'TP2';
          exitPrice = tp + halfSpread;
          exitIdx = j;
          break;
        }
      }
    }

    if (exitIdx === null) {
      const exitBar = features[maxJ];
      const rawExit = exitBar.close + calOffset;
      exitPrice =
        s.direction === 'BUY' ? rawExit - halfSpread - slip : rawExit + halfSpread + slip;
      exitIdx = maxJ;
      exitReason = 'TIMEOUT';
      timeouts++;
    } else if (outcome === 1) {
      wins++;
    } else {
      losses++;
    }

    const rRaw =
      s.direction === 'BUY' ? (exitPrice - entryFill) / slDist : (entryFill - exitPrice) / slDist;
    const r = Math.round(rRaw * 100) / 100;

    // Unified profit factor accounting includes timeout PnL as well
    if (r > 0) grossWinR += r;
    else if (r < 0) grossLossR += Math.abs(r);

    activeExitIdx = exitIdx;
    s.tb_label = outcome;
    s.exit_reason = exitReason;
    s.tb_exit_ts = features[exitIdx]?.timestamp ?? null;
    s.tb_return_r = r;

    cumulativeR = Math.round((cumulativeR + r) * 100) / 100;
    if (cumulativeR > peakR) peakR = cumulativeR;
    const dd = peakR - cumulativeR;
    if (dd > maxDdR) maxDdR = dd;
    equityCurve.push({
      index: equityCurve.length,
      timestamp: s.timestamp,
      cumulativeR,
      label: `${s.direction} (${exitReason}) ${r >= 0 ? '+' : ''}${r.toFixed(2)}R`,
    });
  }

  const acceptedCount = rawSignals.filter((s) => s.accepted).length;
  const closedTrades = wins + losses + timeouts;
  const profitFactor =
    grossLossR > 0 ? Math.round((grossWinR / grossLossR) * 100) / 100 : grossWinR > 0 ? null : 0;

  return {
    summary: {
      symbol,
      timeframe,
      source_name: sourceName,
      bars_analyzed: features.length,
      range_start: features[0]?.timestamp ?? null,
      range_end: features[features.length - 1]?.timestamp ?? null,
      primary_signals_total: rawSignals.length,
      accepted_signals: acceptedCount,
      executed_trades: closedTrades,
      skipped_overlap: skippedOverlap,
      skipped_end_of_data: skippedEndOfData,
      rejected_signals: rawSignals.length - acceptedCount,
      cusum_events: cusumEvents.length,
      meta_min_samples: cfg.quant_ml.meta_min_samples,
      meta_model_usable: cusumLabels.length >= cfg.quant_ml.meta_min_samples && acceptedCount >= 100,
      meta_note:
        'Meta-labeling remains locked by proof gate until >= 100 OOS primary events (honest v4.8.1 audit finding).',
      cost_model: { spread_points: spreadPts, slippage_points: slipPts, gap_open: true, single_position: !allowOverlap },
      wins,
      losses,
      timeouts,
      win_rate_pct: closedTrades > 0 ? Math.round((wins / closedTrades) * 1000) / 10 : 0,
      profit_factor: profitFactor,
      profit_factor_note:
        grossLossR === 0 && grossWinR > 0 ? 'no-loss (avoiding fake 999 sentinel)' : 'unified (includes timeouts)',
      cumulative_r: cumulativeR,
      max_drawdown_r: Math.round(maxDdR * 100) / 100,
    },
    regime_counts: regimeCounts,
    rejected_counts: rejectedCounts,
    triple_barrier: tbCounts,
    equity_curve: equityCurve,
    signals: rawSignals.slice().reverse(),
    chart_bars: features.slice(-180).map((b) => ({
      timestamp: b.timestamp,
      time: b.timestamp.slice(5, 16).replace('T', ' '),
      close: Math.round(b.close * 100) / 100,
      emaFast: b.emaFast !== null ? Math.round(b.emaFast * 100) / 100 : null,
      emaSlow: b.emaSlow !== null ? Math.round(b.emaSlow * 100) / 100 : null,
      rsi: b.rsi !== null ? Math.round(b.rsi * 10) / 10 : null,
      zscore: b.zscore !== null ? Math.round(b.zscore * 100) / 100 : null,
    })),
    sample_cusum_labels: cusumLabels.slice(-40).reverse(),
  };
}

export interface SelfTestResult {
  name: string;
  passed: boolean;
  detail: string;
}

function makeSyntheticBars(n = 260): OhlcvBar[] {
  const bars: OhlcvBar[] = [];
  let price = 3700;
  const startMs = Date.parse('2026-01-01T00:00:00Z');
  for (let i = 0; i < n; i++) {
    const wave = Math.sin(i / 8) * 6 + i * 0.08;
    const drift = ((i % 7) - 3) * 0.9;
    const open = price;
    const close = 3700 + wave + drift;
    const high = Math.max(open, close) + 2.5 + (i % 3);
    const low = Math.min(open, close) - 2.5 - ((i + 1) % 3);
    bars.push({
      timestamp: new Date(startMs + i * 3600_000).toISOString(),
      open,
      high,
      low,
      close,
      volume: 1000 + (i % 50) * 10,
    });
    price = close;
  }
  return bars;
}

export function runSelfTests(): {
  all_passed: boolean;
  total: number;
  passed: number;
  tests: SelfTestResult[];
} {
  const results: SelfTestResult[] = [];
  const cfg = getConfig();

  // 1) Anti-Look-Ahead Test
  {
    const base = makeSyntheticBars(240);
    const altered = base.map((b, i) =>
      i > 180
        ? { ...b, open: b.open * 1.35, high: b.high * 1.4, low: b.low * 1.3, close: b.close * 1.35 }
        : b
    );
    const f1 = addCausalFeatures(base, cfg);
    const f2 = addCausalFeatures(altered, cfg);
    const r1 = classifyRegime(f1, 180, null, 300, cfg);
    const r2 = classifyRegime(f2, 180, null, 300, cfg);
    const ok =
      f1[180].atr === f2[180].atr &&
      f1[180].emaFast === f2[180].emaFast &&
      f1[180].rsi === f2[180].rsi &&
      f1[180].zscore === f2[180].zscore &&
      r1.regime === r2.regime &&
      r1.hurst === r2.hurst;
    results.push({
      name: 'Anti-Look-Ahead (Causal Invariance)',
      passed: ok,
      detail: ok
        ? 'Mutating bars > 180 (+35% spike) produced 0 change in features/regime at t=180.'
        : 'Leakage detected between future bars and index 180!',
    });
  }

  // 2) Price Order Invariant (including NaN rejection)
  {
    const buyGood = validatePriceOrder({
      direction: 'BUY',
      entry_ref: 3700,
      stop_loss: 3685,
      take_profit_1: 3710,
      take_profit_2: 3725,
    });
    const buyBad = validatePriceOrder({
      direction: 'BUY',
      entry_ref: 3700,
      stop_loss: 3710,
      take_profit_1: 3720,
      take_profit_2: 3730,
    });
    const sellGood = validatePriceOrder({
      direction: 'SELL',
      entry_ref: 3700,
      stop_loss: 3715,
      take_profit_1: 3690,
      take_profit_2: 3675,
    });
    const nanBad = validatePriceOrder({
      direction: 'BUY',
      entry_ref: NaN,
      stop_loss: 3685,
      take_profit_1: 3710,
      take_profit_2: 3725,
    });
    const ok = buyGood && !buyBad && sellGood && !nanBad;
    results.push({
      name: 'Price Order & NaN Guard Invariant',
      passed: ok,
      detail: ok
        ? 'BUY/SELL monotonic checks pass; inverted SL and NaN rejected.'
        : 'Price order/NaN guard failed.',
    });
  }

  // 3) Timestamp + Timeframe Cooldown across Rolling Window
  {
    const store = new SignalStore();
    const baseSig: BuiltSignal = {
      timestamp: '2026-01-10T10:00:00Z',
      bar_close_ts: '2026-01-10T11:00:00Z',
      symbol: 'XAUUSD',
      timeframe: 'H1',
      tf: 'H1',
      regime: 'TREND_EXPANSION',
      style: 'trend_pullback',
      direction: 'BUY',
      side: 'BUY',
      entry_ref: 3700,
      entry: 3700,
      stop_loss: 3685,
      sl: 3685,
      take_profit_1: 3710,
      take_profit_2: 3725,
      tp: 3725,
      rr: 1.67,
      atr: 10,
      signal_id: 'sig_ts_01',
      dedup_key: 'XAUUSD:H1:2026-01-10T11:00:00Z:BUY:sig_ts_01',
      bar_index: 348,
      source_name: 'self_test',
      calibration_offset: 0,
      setup: 'test',
      reason: 'test',
    };
    const r1 = store.accept(baseSig, cfg);
    const rDup = store.accept(baseSig, cfg);
    // Rolling window keeps bar_index=348 but timestamp advances 2h (< 6h cooldown)
    const rCool = store.accept(
      {
        ...baseSig,
        signal_id: 'sig_ts_02',
        dedup_key: 'XAUUSD:H1:2026-01-10T13:00:00Z:BUY:sig_ts_02',
        timestamp: '2026-01-10T12:00:00Z',
        bar_close_ts: '2026-01-10T13:00:00Z',
        bar_index: 348,
      },
      cfg
    );
    // Same bar_index=348, timestamp advances 6h (>= 6h cooldown) => MUST be accepted!
    const rAfter = store.accept(
      {
        ...baseSig,
        signal_id: 'sig_ts_03',
        dedup_key: 'XAUUSD:H1:2026-01-10T17:00:00Z:BUY:sig_ts_03',
        timestamp: '2026-01-10T16:00:00Z',
        bar_close_ts: '2026-01-10T17:00:00Z',
        bar_index: 348,
      },
      cfg
    );
    const ok = r1.accepted && !rDup.accepted && !rCool.accepted && rAfter.accepted;
    results.push({
      name: 'Rolling-Window Timestamp Cooldown & Dedup',
      passed: ok,
      detail: ok
        ? 'Same bar_index=348 across rolling fetches properly blocked at +2h and accepted at +6h.'
        : 'Timestamp cooldown check failed on rolling window.',
    });
  }

  // 4) Triple Barrier Intrabar SL-Priority
  {
    const startMs = Date.parse('2026-01-01T00:00:00Z');
    const bars: OhlcvBar[] = [];
    for (let i = 0; i < 60; i++) {
      bars.push({
        timestamp: new Date(startMs + i * 3600_000).toISOString(),
        open: 3700,
        high: 3702,
        low: 3698,
        close: 3700 + (i % 2 === 0 ? 1 : -1),
        volume: 100,
      });
    }
    bars[41] = { ...bars[41], high: 3800, low: 3600 };
    const feats = addCausalFeatures(bars, cfg);
    const lblBuy = tripleBarrierLabels(
      feats,
      [40],
      { directions: { 40: 1 }, verticalBars: 5, useHighLow: true },
      cfg
    );
    const lblSell = tripleBarrierLabels(
      feats,
      [40],
      { directions: { 40: -1 }, verticalBars: 5, useHighLow: true },
      cfg
    );
    const ok = lblBuy[0]?.label === -1 && lblSell[0]?.label === 1;
    results.push({
      name: 'Triple Barrier Intrabar SL-Priority',
      passed: ok,
      detail: ok
        ? 'Ambiguous bar touching both barriers assigns SL first (-1 for BUY, +1 for SELL).'
        : 'Triple Barrier ambiguous bar did not prioritize SL.',
    });
  }

  // 5) Calibration Offset Cap (±0.5%) & NaN Guard
  {
    const okSmall = splitPriceIdentity(3700, 10, cfg).execution_price === 3710;
    let rejectedBig = false;
    let rejectedNaN = false;
    try {
      splitPriceIdentity(3700, 50, cfg);
    } catch {
      rejectedBig = true;
    }
    try {
      splitPriceIdentity(3700, NaN, cfg);
    } catch {
      rejectedNaN = true;
    }
    const ok = okSmall && rejectedBig && rejectedNaN;
    results.push({
      name: 'Price Identity Separation, ±0.5% Cap & NaN Guard',
      passed: ok,
      detail: ok
        ? 'Offset +10 accepted; +50 (1.35%) and NaN offsets rejected.'
        : 'Calibration offset guard failed.',
    });
  }

  // 6) Strict OHLCV Sanitizer (rejects corrupted high/low & negative prices)
  {
    const dirty: OhlcvBar[] = [
      { timestamp: '2026-01-01T00:00:00Z', open: 3700, high: 3705, low: 3695, close: 3702, volume: 10 },
      { timestamp: '2026-01-01T01:00:00Z', open: 3700, high: 3699, low: 3695, close: 3702, volume: 10 }, // high < open
      { timestamp: '2026-01-01T02:00:00Z', open: 3700, high: 3710, low: -5, close: 3702, volume: 10 },   // low <= 0
      { timestamp: '2026-01-01T03:00:00Z', open: NaN, high: 3710, low: 3695, close: 3702, volume: 10 },  // NaN
    ];
    const clean = sanitizeOhlcv(dirty);
    const ok = clean.length === 1 && clean[0].timestamp === '2026-01-01T00:00:00.000Z';
    results.push({
      name: 'Strict OHLCV Sanitizer (NaN/Corrupt Bars)',
      passed: ok,
      detail: ok
        ? 'Kept 1 valid bar and dropped 3 corrupted bars (high<open, low<=0, NaN).'
        : `Expected 1 valid bar, got ${clean.length}.`,
    });
  }

  // 7) Stale Bar & Historical Fallback Rejection Gate
  {
    const nowMs = Date.parse('2026-12-20T12:00:00Z');
    const fresh = checkBarFreshness('2026-12-20T10:00:00Z', '1h', 3, nowMs);
    const stale = checkBarFreshness('2026-12-18T00:00:00Z', '1h', 3, nowMs);
    const store = new SignalStore();
    const fallbackRes = store.accept(
      {
        timestamp: '2026-12-20T10:00:00Z',
        bar_close_ts: '2026-12-20T11:00:00Z',
        symbol: 'XAUUSD',
        timeframe: 'H1',
        tf: 'H1',
        regime: 'TREND_EXPANSION',
        style: 'trend_pullback',
        direction: 'BUY',
        side: 'BUY',
        entry_ref: 3700,
        entry: 3700,
        stop_loss: 3685,
        sl: 3685,
        take_profit_1: 3710,
        take_profit_2: 3725,
        tp: 3725,
        rr: 1.67,
        atr: 10,
        signal_id: 'fb_test_1',
        dedup_key: 'XAUUSD:H1:2026-12-20T11:00:00Z:BUY:fb_test_1',
        bar_index: 10,
        source_name: 'local_csv',
        calibration_offset: 0,
        is_fallback_historical: true,
        setup: 'test',
        reason: 'test',
      },
      cfg,
      { enforceFreshness: true, nowMs }
    );
    const ok = fresh.fresh && !stale.fresh && !fallbackRes.accepted;
    results.push({
      name: 'Stale Bar & Historical Fallback Live Gate',
      passed: ok,
      detail: ok
        ? 'Fresh H1 bar allowed; 59h stale bar & historical CSV fallback blocked from live emission.'
        : 'Stale/fallback gate failed.',
    });
  }

  // 8) Calibrated Signal Offset Parity
  {
    const feats = addCausalFeatures(makeSyntheticBars(80), cfg);
    const built = buildSignal(
      feats,
      70,
      {
        style: 'trend_pullback',
        regime: 'TREND_EXPANSION',
        direction: 'BUY',
        entry_ref: 3700,
        stop_loss: 3685,
        take_profit_1: 3710,
        take_profit_2: 3725,
        atr: 10,
        bar_index: 70,
        setup: 'test',
        reason: 'test',
      },
      { calibrationOffset: 8.5, sourceName: 'binance_vision_paxg' }
    );
    const ok =
      built.raw_entry_ref === 3700 &&
      built.entry_ref === 3708.5 &&
      built.stop_loss === 3693.5 &&
      built.take_profit_1 === 3718.5 &&
      built.take_profit_2 === 3733.5;
    results.push({
      name: 'Calibration Offset Applied to Entry/SL/TP',
      passed: ok,
      detail: ok
        ? 'Offset +8.50 shifted Entry/SL/TP1/TP2 uniformly while preserving raw_entry_ref=3700.'
        : 'Signal calibration offset parity failed.',
    });
  }

  // 9) Canonical INV-04 Contract, Unclosed Future Bar Block & HTML Safety (INV-07)
  {
    const nowMs = Date.parse('2026-12-20T12:30:00Z');
    const unclosedCheck = checkBarFreshness('2026-12-20T12:00:00Z', '1h', 3, nowMs);
    const feats = addCausalFeatures(makeSyntheticBars(80), cfg);
    const built = buildSignal(
      feats,
      70,
      {
        style: 'trend_pullback',
        regime: 'TREND_EXPANSION',
        direction: 'BUY',
        entry_ref: 3700,
        stop_loss: 3685,
        take_profit_1: 3710,
        take_profit_2: 3725,
        atr: 10,
        bar_index: 70,
        setup: 'test',
        reason: 'test',
      },
      { sourceName: 'feed<script>&test', timeframe: 'H1' }
    );
    const html = formatAlertHtml(built);
    const ok =
      unclosedCheck.isUnclosed &&
      !unclosedCheck.fresh &&
      built.tf === 'H1' &&
      built.side === 'BUY' &&
      built.entry === 3700 &&
      built.sl === 3685 &&
      built.tp === 3725 &&
      built.rr === 1.67 &&
      built.dedup_key.includes(built.signal_id) &&
      built.bar_close_ts !== built.timestamp &&
      !html.includes('<script>') &&
      html.includes(escapeHtml('feed<script>&test'));
    results.push({
      name: 'Canonical Contract, Unclosed Bar Block & HTML Safety',
      passed: ok,
      detail: ok
        ? 'Unclosed H1 bar blocked; canonical tf/side/entry/sl/tp/rr/bar_close_ts/dedup_key & HTML escaping verified.'
        : 'Canonical schema, unclosed bar rejection, or HTML escaping failed.',
    });
  }

  // 10) In-Flight Alert Mutex, ISO Hydration, sentIds Dedup & Contract Mismatch Rejection
  {
    const store = new SignalStore();
    const feats = addCausalFeatures(makeSyntheticBars(80), cfg);
    const sig = buildSignal(
      feats,
      70,
      {
        style: 'trend_pullback',
        regime: 'TREND_EXPANSION',
        direction: 'BUY',
        entry_ref: 3700,
        stop_loss: 3685,
        take_profit_1: 3710,
        take_profit_2: 3725,
        atr: 10,
        bar_index: 70,
        setup: 'test',
        reason: 'test',
      },
      { timeframe: 'H1' }
    );
    const lock1 = store.tryAcquireAlertLock(sig.signal_id);
    const lock2 = store.tryAcquireAlertLock(sig.signal_id); // MUST be blocked while in-flight
    store.releaseAlertLock(sig.signal_id);
    const lock3 = store.tryAcquireAlertLock(sig.signal_id);
    store.releaseAlertLock(sig.signal_id);

    store.hydrateState(['already_sent_id'], { 'XAUUSD|H1|BUY': '2026-01-03T18:00:00Z' });
    const dupSent = store.accept(
      { ...sig, signal_id: 'already_sent_id', timestamp: '2026-01-04T10:00:00Z' },
      cfg
    );
    const isoCoolBlocked = store.accept(
      { ...sig, signal_id: 'iso_cool_sig', timestamp: '2026-01-03T20:00:00Z' },
      cfg
    );
    const mismatchBlocked = store.accept(
      { ...sig, signal_id: 'mismatch_sig', side: 'SELL' },
      cfg
    );

    const ok =
      lock1 && !lock2 && lock3 && !dupSent.accepted && !isoCoolBlocked.accepted && !mismatchBlocked.accepted;
    results.push({
      name: 'Alert Mutex, ISO Hydration & Contract Mismatch Guard',
      passed: ok,
      detail: ok
        ? 'Concurrent double-send lock, ISO cooldown hydration, sentAlertIds dedup, and side!==direction rejection verified.'
        : 'Mutex, ISO hydration, or contract mismatch guard failed.',
    });
  }

  // 11) Causal HTF Consensus & Counter-Trend Pullback Veto
  {
    const upBars: OhlcvBar[] = [];
    const startMs = Date.parse('2026-01-01T00:00:00Z');
    for (let i = 0; i < 160; i++) {
      const p = 3500 + i * 2.5;
      upBars.push({
        timestamp: new Date(startMs + i * 3600_000).toISOString(),
        open: p - 1,
        high: p + 2,
        low: p - 2,
        close: p,
        volume: 100,
      });
    }
    const htf = computeHtfContext(upBars, '1h');
    const sellPullback = applyHtfConsensus(
      {
        style: 'trend_pullback',
        regime: 'TREND_EXPANSION',
        direction: 'SELL',
        entry_ref: 3900,
        stop_loss: 3915,
        take_profit_1: 3890,
        take_profit_2: 3875,
        atr: 10,
        bar_index: 159,
        setup: 'test',
        reason: 'test',
      },
      htf
    );
    const buyPullback = applyHtfConsensus(
      {
        style: 'trend_pullback',
        regime: 'TREND_EXPANSION',
        direction: 'BUY',
        entry_ref: 3900,
        stop_loss: 3885,
        take_profit_1: 3910,
        take_profit_2: 3925,
        atr: 10,
        bar_index: 159,
        setup: 'test',
        reason: 'test',
      },
      htf
    );
    const ok = htf.bias === 'BULL' && sellPullback === null && buyPullback?.htf_aligned === true;
    results.push({
      name: 'Causal HTF Consensus & Counter-Trend Veto',
      passed: ok,
      detail: ok
        ? `Closed ${htf.htf_timeframe} BULL bias vetoed SELL trend_pullback and annotated BUY htf_aligned=true.`
        : `Expected BULL HTF veto, got bias=${htf.bias}.`,
    });
  }

  // 12) SIRINE-1 Past-Only Donchian-55 & Extreme Alert Detector
  {
    const bars: OhlcvBar[] = [];
    const startMs = Date.parse('2026-02-01T00:00:00Z');
    for (let i = 0; i < 80; i++) {
      const base = 3600 + (i % 4);
      bars.push({
        timestamp: new Date(startMs + i * 3600_000).toISOString(),
        open: base,
        high: base + 2,
        low: base - 2,
        close: base + 0.5,
        volume: 100,
      });
    }
    bars.push({
      timestamp: new Date(startMs + 80 * 3600_000).toISOString(),
      open: 3603,
      high: 3645,
      low: 3602,
      close: 3642,
      volume: 500,
    });
    const feats = addCausalFeatures(bars, cfg);
    const events = detectSirineEvents(feats, feats.length - 1, '1h');
    const kinds = new Set(events.map((e) => e.kind));
    const ok = kinds.has('DONCHIAN55_BREAK_UP') && kinds.has('RSI_OVERBOUGHT');
    results.push({
      name: 'SIRINE-1 Past-Only Donchian-55 & RSI Extremes',
      passed: ok,
      detail: ok
        ? `Detected ${Array.from(kinds).join(', ')} with zero lookahead.`
        : `Unexpected SIRINE events: ${Array.from(kinds).join(', ')}`,
    });
  }

  // 13) FUND-1 Macro Regime Classifier & Honest Degraded Mode
  {
    const tailwind = classifyMacroRegime([
      { symbol: 'DX-Y.NYB', label: 'DXY', last_close: 101, change_5d_pct: -1.1, change_20d_pct: -2.0, last_date_utc: '2026-12-18' },
      { symbol: '^TNX', label: 'US10Y', last_close: 4.1, change_5d_pct: -3.5, change_20d_pct: -5.0, last_date_utc: '2026-12-18' },
      { symbol: '^VIX', label: 'VIX', last_close: 15.2, change_5d_pct: 1.0, change_20d_pct: -2.0, last_date_utc: '2026-12-18' },
    ]);
    const spike = classifyMacroRegime([
      { symbol: 'DX-Y.NYB', label: 'DXY', last_close: 103, change_5d_pct: 0.2, change_20d_pct: 0.5, last_date_utc: '2026-12-18' },
      { symbol: '^TNX', label: 'US10Y', last_close: 4.3, change_5d_pct: 0.1, change_20d_pct: 0.2, last_date_utc: '2026-12-18' },
      { symbol: '^VIX', label: 'VIX', last_close: 28.5, change_5d_pct: 32.0, change_20d_pct: 40.0, last_date_utc: '2026-12-18' },
    ]);
    const offline = classifyMacroRegime([
      { symbol: 'DX-Y.NYB', label: 'DXY', last_close: null, change_5d_pct: null, change_20d_pct: null, last_date_utc: null, error: 'HTTP 429' },
    ]);
    const ok =
      tailwind.regime === 'GOLD_TAILWIND' &&
      spike.regime === 'RISK_OFF_SPIKE' &&
      offline.regime === 'DATA_UNAVAILABLE';
    results.push({
      name: 'FUND-1 Macro Regime & Honest Degraded Mode',
      passed: ok,
      detail: ok
        ? 'Correctly classified GOLD_TAILWIND, RISK_OFF_SPIKE, and DATA_UNAVAILABLE on missing feeds.'
        : 'FUND-1 macro classification mismatch.',
    });
  }

  // 14) COMPARE-BOT Independent TSMOM + Donchian-20 Breakout
  {
    const bars: OhlcvBar[] = [];
    const startMs = Date.parse('2026-03-01T00:00:00Z');
    for (let i = 0; i < 60; i++) {
      bars.push({
        timestamp: new Date(startMs + i * 3600_000).toISOString(),
        open: 3700,
        high: 3703,
        low: 3697,
        close: 3700 + (i % 3 === 0 ? 1 : 0),
        volume: 100,
      });
    }
    bars.push({
      timestamp: new Date(startMs + 60 * 3600_000).toISOString(),
      open: 3701,
      high: 3720,
      low: 3700,
      close: 3718,
      volume: 400,
    });
    const feats = addCausalFeatures(bars, cfg);
    const sig = evaluateCompareBreakout(feats, feats.length - 1, {
      regime: 'TREND_EXPANSION',
      hurst: 0.6,
      atr: feats[feats.length - 1].atr,
      atrZ: 1.8,
      reason: 'test',
    });
    const built = sig ? buildSignal(feats, feats.length - 1, sig, { timeframe: 'H1' }) : null;
    const ok = built !== null && built.side === 'BUY' && built.rr === 2 && validatePriceOrder(built);
    results.push({
      name: 'COMPARE-BOT TSMOM+Donchian-20 Benchmark Engine',
      passed: ok,
      detail: ok
        ? `Generated valid BUY breakout (R:R=${built!.rr.toFixed(2)}, SL<Entry<TP1<TP2).`
        : 'COMPARE-BOT breakout test failed.',
    });
  }

  // 15) REVO-ANALYST BOS/CHoCH Structure Shift Engine
  {
    const bars: OhlcvBar[] = [];
    const startMs = Date.parse('2026-04-01T00:00:00Z');
    for (let i = 0; i < 60; i++) {
      const p = 3800 + Math.sin(i / 4) * 4 + (i % 2 === 0 ? -1.1 : 1.1);
      bars.push({
        timestamp: new Date(startMs + i * 3600_000).toISOString(),
        open: p - 0.6,
        high: p + 1.5,
        low: p - 1.5,
        close: p,
        volume: 100,
      });
    }
    bars.push({
      timestamp: new Date(startMs + 60 * 3600_000).toISOString(),
      open: 3803.0,
      high: 3808.5,
      low: 3802.6,
      close: 3807.8,
      volume: 350,
    });
    const feats = addCausalFeatures(bars, cfg);
    const sig = evaluateRevoStructure(feats, feats.length - 1, {
      regime: 'TRANSITION',
      hurst: 0.5,
      atr: feats[feats.length - 1].atr,
      atrZ: 1.0,
      reason: 'test',
    });
    const ok = sig !== null && sig.direction === 'BUY' && (sig.setup.includes('BOS') || sig.setup.includes('CHoCH'));
    results.push({
      name: 'REVO-ANALYST Causal BOS/CHoCH Structure Engine',
      passed: ok,
      detail: ok
        ? `Detected ${sig!.setup} on closed body breakout above causal swing high.`
        : 'REVO-ANALYST BOS/CHoCH test failed.',
    });
  }

  // 16) NOVA-SQZ Independent Challenger (Compression Coil + VWAP + CLV + Zero Lookahead)
  {
    const bars: OhlcvBar[] = [];
    const startMs = Date.parse('2026-05-04T08:00:00Z'); // Monday liquid UTC session
    for (let i = 0; i < 40; i++) {
      const mid = 3750 + (i % 2 === 0 ? 3 : -3);
      bars.push({
        timestamp: new Date(startMs + i * 3600_000).toISOString(),
        open: mid - 1.5,
        high: mid + 5.5,
        low: mid - 5.5,
        close: mid + 1.5,
        volume: 100 + (i % 5) * 10,
      });
    }
    for (let i = 40; i < 56; i++) {
      const mid = 3750 + (i % 2 === 0 ? 0.6 : -0.6);
      bars.push({
        timestamp: new Date(startMs + i * 3600_000).toISOString(),
        open: mid - 0.5,
        high: mid + 1.5,
        low: mid - 1.5,
        close: mid + 0.5,
        volume: 80 + (i % 3) * 5,
      });
    }
    // Clean bullish expansion ignition candle out of coil
    bars.push({
      timestamp: new Date(startMs + 56 * 3600_000).toISOString(),
      open: 3751.0,
      high: 3763.5,
      low: 3750.5,
      close: 3762.2,
      volume: 280,
    });
    const idx = bars.length - 1;
    const snapA = computeNovaSqzSnapshot(bars, idx);
    const evA = evaluateNovaSqz(bars, idx, undefined, { checkSession: true });

    // Mutate future bars sharply (+20%) to verify zero look-ahead
    const mutated = [
      ...bars,
      {
        timestamp: new Date(startMs + 57 * 3600_000).toISOString(),
        open: 4500,
        high: 4600,
        low: 4400,
        close: 4550,
        volume: 9999,
      },
    ];
    const snapB = computeNovaSqzSnapshot(mutated, idx);
    const evB = evaluateNovaSqz(mutated, idx, undefined, { checkSession: true });

    const causalMatch =
      snapA !== null &&
      snapB !== null &&
      snapA.vwap === snapB.vwap &&
      snapA.minCompressionRecent === snapB.minCompressionRecent &&
      evA.signal?.entry_ref === evB.signal?.entry_ref;

    const sig = evA.signal;
    const built = sig
      ? buildSignal(addCausalFeatures(bars, cfg), idx, sig, { timeframe: 'H1', sourceName: 'nova_sqz:test' })
      : null;

    const ok =
      causalMatch &&
      built !== null &&
      built.side === 'BUY' &&
      built.rr >= 2.55 &&
      validatePriceOrder(built);

    results.push({
      name: 'NOVA-SQZ Compression-VWAP-CLV & Zero Lookahead',
      passed: ok,
      detail: ok
        ? `Fired BUY ignition (Coil=${snapA!.minCompressionRecent.toFixed(2)}, TR=${snapA!.trMultiple.toFixed(2)}x, CLV=${snapA!.clv.toFixed(2)}, R:R=${built!.rr.toFixed(2)}), 0 future leakage.`
        : `NOVA-SQZ test failed: ${evA.reason} (causal=${causalMatch})`,
    });
  }

  const passed = results.filter((r) => r.passed).length;
  return {
    all_passed: passed === results.length,
    total: results.length,
    passed,
    tests: results,
  };
}
