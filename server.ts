import express from 'express';
import path from 'node:path';
import { createServer as createViteServer } from 'vite';
import { BOT_VERSION, getConfig, resetConfig, updateConfig } from './server/quant/config.ts';
import {
  addCausalFeatures,
  checkBarFreshness,
  dropUnclosedBar,
  splitPriceIdentity,
} from './server/quant/dataPipeline.ts';
import { classifyRegime } from './server/quant/regimeEngine.ts';
import { computeHtfContext, generatePrimarySignal, macroBias } from './server/quant/strategies.ts';
import {
  SignalStore,
  buildSignal,
  checkEnvironment,
  formatAlert,
  formatAlertHtml,
  validateSignalContract,
} from './server/quant/signalHygiene.ts';
import { fetchOhlcvWithFailover, loadLocalCsvHistory } from './server/quant/multiFeedLoader.ts';
import { runPipelineBacktest, runSelfTests } from './server/quant/backtest.ts';
import { listReports, loadReportById } from './server/quant/reportsLoader.ts';
import { sendTelegramMessage } from './server/quant/telegram.ts';
import { readJsonState } from './server/quant/companions/stateIo.ts';
import type { BuiltSignal } from './server/quant/types.ts';

const PORT = 3000;
const HOST = '0.0.0.0';
const liveSignalStore = new SignalStore();
const ALLOWED_INTERVALS = new Set(['5m', '15m', '30m', '1h', '4h', '1d']);

function logStructured(level: 'info' | 'warn' | 'error', event: string, data: Record<string, unknown> = {}) {
  console[level](
    JSON.stringify({
      ts: new Date().toISOString(),
      level,
      version: BOT_VERSION,
      event,
      ...data,
    })
  );
}

function parseOptionalNumber(val: unknown): number | null {
  if (val === undefined || val === null || val === '') return null;
  const n = Number(val);
  return Number.isFinite(n) ? n : null;
}

async function createApp() {
  const app = express();
  app.use(express.json({ limit: '1mb' }));

  app.get('/api/health', (_req, res) => {
    res.json({
      ok: true,
      version: BOT_VERSION,
      telegram_configured: Boolean(process.env.TELEGRAM_BOT_TOKEN && process.env.TELEGRAM_CHAT_ID),
      storage: 'in-memory (SignalStore)',
      timestamp: new Date().toISOString(),
    });
  });

  app.get('/api/config', (_req, res) => {
    res.json({ version: BOT_VERSION, config: getConfig() });
  });

  app.post('/api/config', (req, res) => {
    const body = req.body;
    if (!body || typeof body !== 'object') {
      res.status(400).json({ error: 'Invalid JSON body' });
      return;
    }
    const { config, rejected } = updateConfig(body);
    if (rejected.length > 0) {
      logStructured('warn', 'config_update_partial_reject', { rejected });
    }
    res.json({ version: BOT_VERSION, config, rejected });
  });

  app.post('/api/config/reset', (_req, res) => {
    res.json({ version: BOT_VERSION, config: resetConfig(), rejected: [] });
  });

  app.get('/api/live', async (req, res) => {
    try {
      const intervalParam = String(req.query.interval ?? '1h');
      const interval = ALLOWED_INTERVALS.has(intervalParam) ? intervalParam : '1h';
      const limitRaw = Number(req.query.limit ?? 350);
      const limit = Math.min(Math.max(Number.isFinite(limitRaw) ? limitRaw : 350, 80), 1000);
      const realYieldDelta = parseOptionalNumber(req.query.realYieldDelta);

      const { bars, meta } = await fetchOhlcvWithFailover(interval, limit, true);
      const activeInterval = meta.actual_interval;
      // Strict anti-lookahead: never fall back to unclosed forming bars
      const closedBars = meta.is_fallback_historical
        ? bars
        : dropUnclosedBar(bars, activeInterval);

      if (closedBars.length < 60) {
        res.status(422).json({
          error: `Insufficient closed bars (${closedBars.length} < 60) after dropping unclosed candles`,
          feed: meta,
        });
        return;
      }

      const cfg = getConfig();
      const features = addCausalFeatures(closedBars, cfg, meta.spot_spread);
      const idx = features.length - 1;
      const latest = features[idx];
      const freshness = checkBarFreshness(
        latest.timestamp,
        activeInterval,
        cfg.hygiene.max_signal_age_bars
      );
      const regime = classifyRegime(features, idx, meta.spot_spread, 300, cfg);
      const env = checkEnvironment(features, idx, meta.spot_spread, cfg);

      let priceIdentity;
      try {
        priceIdentity = splitPriceIdentity(meta.raw_feed_price, meta.calibration_offset, cfg);
      } catch {
        priceIdentity = splitPriceIdentity(meta.raw_feed_price, 0, cfg);
      }

      // Block live signal emission if env unsafe, data stale, or historical fallback
      const htfContext = computeHtfContext(closedBars, activeInterval);
      const liveEligible = env.ok && freshness.fresh && !meta.is_fallback_historical;
      const primary = liveEligible
        ? generatePrimarySignal(features, idx, regime, realYieldDelta, cfg, htfContext)
        : null;

      let signal: BuiltSignal | null = null;
      let alertPreview: string | null = null;
      let gateBlockReason: string | null = null;

      if (!liveEligible) {
        const reasons: string[] = [];
        if (meta.is_fallback_historical) {
          reasons.push('historical_fallback_dataset (all live feeds unavailable)');
        }
        if (!freshness.fresh) {
          reasons.push(`stale_bar (${freshness.ageMinutes}m > max ${freshness.maxAllowedMinutes}m)`);
        }
        if (!env.ok) {
          reasons.push(...env.reasons);
        }
        gateBlockReason = reasons.join('; ');
      }

      if (primary) {
        signal = buildSignal(features, idx, primary, {
          symbol: 'XAUUSD',
          timeframe: activeInterval.toUpperCase(),
          sourceName: meta.source_name,
          calibrationOffset: priceIdentity.calibration_offset,
          isFallbackHistorical: meta.is_fallback_historical,
        });
        alertPreview = formatAlert(signal);
      }

      res.json({
        version: BOT_VERSION,
        interval: activeInterval,
        requested_interval: interval,
        feed: meta,
        freshness,
        gate_block_reason: gateBlockReason,
        price_identity: priceIdentity,
        latest_bar: {
          timestamp: latest.timestamp,
          open: Math.round(latest.open * 100) / 100,
          high: Math.round(latest.high * 100) / 100,
          low: Math.round(latest.low * 100) / 100,
          close: Math.round(latest.close * 100) / 100,
          volume: Math.round(latest.volume * 100) / 100,
          atr: latest.atr !== null ? Math.round(latest.atr * 100) / 100 : null,
          atr_z: latest.atrZ !== null ? Math.round(latest.atrZ * 100) / 100 : null,
          ema_fast: latest.emaFast !== null ? Math.round(latest.emaFast * 100) / 100 : null,
          ema_slow: latest.emaSlow !== null ? Math.round(latest.emaSlow * 100) / 100 : null,
          rsi: latest.rsi !== null ? Math.round(latest.rsi * 10) / 10 : null,
          zscore: latest.zscore !== null ? Math.round(latest.zscore * 100) / 100 : null,
          swing_high: latest.swingHigh !== null ? Math.round(latest.swingHigh * 100) / 100 : null,
          swing_low: latest.swingLow !== null ? Math.round(latest.swingLow * 100) / 100 : null,
        },
        regime,
        htf_context: htfContext,
        macro: {
          real_yield_delta: realYieldDelta,
          bias: macroBias(realYieldDelta),
        },
        environment: env,
        signal,
        alert_preview: alertPreview,
        bars_dropped_unclosed: (meta.bars_dropped_unclosed ?? 0) + (bars.length - closedBars.length),
        chart_bars: features.slice(-140).map((b) => ({
          timestamp: b.timestamp,
          time: b.timestamp.slice(5, 16).replace('T', ' '),
          close: Math.round(b.close * 100) / 100,
          emaFast: b.emaFast !== null ? Math.round(b.emaFast * 100) / 100 : null,
          emaSlow: b.emaSlow !== null ? Math.round(b.emaSlow * 100) / 100 : null,
          rsi: b.rsi !== null ? Math.round(b.rsi * 10) / 10 : null,
          zscore: b.zscore !== null ? Math.round(b.zscore * 100) / 100 : null,
        })),
      });
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      logStructured('error', 'api_live_failed', { error: msg });
      res.status(502).json({ error: msg });
    }
  });

  app.get('/api/backtest', async (req, res) => {
    try {
      const sourceParam = String(req.query.source ?? 'csv');
      const intervalParam = String(req.query.interval ?? '1h');
      const interval = ALLOWED_INTERVALS.has(intervalParam) ? intervalParam : '1h';
      const limitRaw = Number(req.query.limit ?? 1000);
      const limit = Math.min(Math.max(Number.isFinite(limitRaw) ? limitRaw : 1000, 100), 2000);
      const realYieldDelta = parseOptionalNumber(req.query.realYieldDelta);
      const ptMult = parseOptionalNumber(req.query.ptMult) ?? undefined;
      const slMult = parseOptionalNumber(req.query.slMult) ?? undefined;
      const verticalBars = parseOptionalNumber(req.query.verticalBars) ?? undefined;

      let bars;
      let sourceName = '';
      let tf = 'M15';
      let calOffset = 0;

      if (sourceParam === 'live') {
        const fetched = await fetchOhlcvWithFailover(interval, limit, true);
        bars = fetched.meta.is_fallback_historical
          ? fetched.bars
          : dropUnclosedBar(fetched.bars, fetched.meta.actual_interval);
        sourceName = fetched.meta.source_name;
        tf = fetched.meta.actual_interval.toUpperCase();
        calOffset = fetched.meta.calibration_offset;
      } else {
        const csv = loadLocalCsvHistory();
        bars = csv.bars;
        sourceName = csv.source;
        tf = csv.interval.toUpperCase();
      }

      const report = runPipelineBacktest(bars, {
        symbol: 'XAUUSD',
        timeframe: tf,
        sourceName,
        calibrationOffset: calOffset,
        realYieldDelta,
        ptMult,
        slMult,
        verticalBars,
      });

      res.json(report);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      logStructured('error', 'api_backtest_failed', { error: msg });
      res.status(500).json({ error: msg });
    }
  });

  app.get('/api/signals', (_req, res) => {
    res.json(liveSignalStore.getState());
  });

  app.post('/api/signals/evaluate', (req, res) => {
    const sig = req.body?.signal as BuiltSignal | undefined;
    if (!sig || typeof sig !== 'object') {
      res.status(400).json({ accepted: false, reason: 'Missing signal object' });
      return;
    }
    const result = liveSignalStore.accept(sig, getConfig(), { enforceFreshness: true });
    logStructured(result.accepted ? 'info' : 'warn', 'signal_evaluate', {
      signal_id: sig.signal_id,
      accepted: result.accepted,
      reason: result.reason,
    });
    res.json({ ...result, store: liveSignalStore.getState() });
  });

  app.delete('/api/signals', (_req, res) => {
    liveSignalStore.clear();
    res.json(liveSignalStore.getState());
  });

  app.post('/api/signals/notify', async (req, res) => {
    const sig = req.body?.signal as BuiltSignal | undefined;
    if (!sig || typeof sig !== 'object') {
      res.status(400).json({ ok: false, error: 'Missing signal payload' });
      return;
    }
    if (sig.is_fallback_historical) {
      res.status(400).json({
        ok: false,
        error: 'Blocked: cannot send historical fallback signal to Telegram',
      });
      return;
    }
    const contract = validateSignalContract(sig);
    if (!contract.ok) {
      res.status(400).json({
        ok: false,
        error: `Blocked: ${contract.reason}`,
      });
      return;
    }
    const cfg = getConfig();
    const fresh = checkBarFreshness(sig.timestamp, sig.timeframe, cfg.hygiene.max_signal_age_bars);
    if (fresh.isUnclosed) {
      res.status(400).json({
        ok: false,
        error: 'Blocked: cannot send signal from unclosed forming bar',
      });
      return;
    }
    if (!fresh.fresh) {
      res.status(400).json({
        ok: false,
        error: `Blocked: stale signal (${fresh.ageMinutes}m > max ${fresh.maxAllowedMinutes}m)`,
      });
      return;
    }
    if (!liveSignalStore.tryAcquireAlertLock(sig.signal_id)) {
      res.status(409).json({
        ok: false,
        error: `Duplicate/in-flight alert blocked: signal_id ${sig.signal_id}`,
      });
      return;
    }

    try {
      const text = formatAlert(sig);
      const html = formatAlertHtml(sig);
      const tg = await sendTelegramMessage(html, 3, { parseMode: 'HTML' });
      if (!tg.ok) {
        logStructured('error', 'telegram_send_failed', {
          signal_id: sig.signal_id,
          error: tg.error,
          attempts: tg.attempts,
        });
        res.status(tg.attempts === 0 ? 400 : 502).json({
          ok: false,
          error: tg.error,
          attempts: tg.attempts,
          preview: text,
        });
        return;
      }

      liveSignalStore.markAlertSent(sig.signal_id);
      logStructured('info', 'telegram_send_ok', {
        signal_id: sig.signal_id,
        attempts: tg.attempts,
      });
      res.json({ ok: true, attempts: tg.attempts, sent_text: text });
    } finally {
      liveSignalStore.releaseAlertLock(sig.signal_id);
    }
  });

  app.get('/api/reports', (_req, res) => {
    res.json({ reports: listReports() });
  });

  app.get('/api/reports/:id', (req, res) => {
    const id = decodeURIComponent(req.params.id);
    const loaded = loadReportById(id);
    if (!loaded) {
      res.status(404).json({ error: 'Report not found' });
      return;
    }
    res.json(loaded);
  });

  app.get('/api/self-test', (_req, res) => {
    res.json(runSelfTests());
  });

  app.get('/api/companions', (_req, res) => {
    res.json({
      version: BOT_VERSION,
      sirine: readJsonState('sirine_state.json', null),
      fund1: readJsonState('fund1_state.json', null),
      compare: readJsonState('compare_state.json', null),
      revo: readJsonState('analyst_state.json', null),
      nova_sqz: readJsonState('nova_sqz_state.json', null),
    });
  });

  if (process.env.NODE_ENV !== 'production') {
    const vite = await createViteServer({
      server: { middlewareMode: true, hmr: false },
      appType: 'spa',
    });
    app.use(vite.middlewares);
  } else {
    const distDir = path.resolve(process.cwd(), 'dist');
    app.use(express.static(distDir));
    app.get('*', (_req, res) => {
      res.sendFile(path.join(distDir, 'index.html'));
    });
  }

  app.listen(PORT, HOST, () => {
    logStructured('info', 'server_started', { url: `http://${HOST}:${PORT}` });
  });
}

createApp().catch((err) => {
  logStructured('error', 'server_start_failed', {
    error: err instanceof Error ? err.message : String(err),
  });
  process.exit(1);
});
