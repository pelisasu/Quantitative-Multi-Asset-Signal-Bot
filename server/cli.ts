import fs from 'node:fs';
import path from 'node:path';
import { BOT_VERSION, getConfig } from './quant/config.ts';
import {
  addCausalFeatures,
  checkBarFreshness,
  dropUnclosedBar,
  splitPriceIdentity,
} from './quant/dataPipeline.ts';
import { classifyRegime } from './quant/regimeEngine.ts';
import { computeHtfContext, generatePrimarySignal } from './quant/strategies.ts';
import {
  SignalStore,
  buildSignal,
  checkEnvironment,
  formatAlert,
  formatAlertHtml,
} from './quant/signalHygiene.ts';
import { fetchOhlcvWithFailover, loadLocalCsvHistory } from './quant/multiFeedLoader.ts';
import { runPipelineBacktest, runSelfTests } from './quant/backtest.ts';
import { sendTelegramErrorAlert, sendTelegramMessage } from './quant/telegram.ts';
import { runSirineEngine } from './quant/companions/sirine.ts';
import { runFund1Engine } from './quant/companions/fund1.ts';
import { runCompareEngine } from './quant/companions/compare.ts';
import { runRevoAnalystEngine } from './quant/companions/revo.ts';
import { backtestNovaSqz, runNovaSqzEngine } from './quant/companions/novaSqz.ts';
import { writeScoreboardArtifacts } from './quant/scoreboard.ts';
import type { BuiltSignal } from './quant/types.ts';

function getArg(flag: string, fallback: string): string {
  const idx = process.argv.indexOf(flag);
  if (idx !== -1 && process.argv[idx + 1]) return process.argv[idx + 1];
  return fallback;
}

function log(event: string, data: Record<string, unknown> = {}) {
  console.log(JSON.stringify({ ts: new Date().toISOString(), version: BOT_VERSION, event, ...data }));
}

const STATE_FILE = path.resolve(process.cwd(), 'state_latest_signals.json');

function loadPersistedState(): { sent_ids: string[]; last_timestamps: Record<string, number> } {
  try {
    if (fs.existsSync(STATE_FILE)) {
      const parsed = JSON.parse(fs.readFileSync(STATE_FILE, 'utf-8'));
      const rawMap =
        parsed.last_timestamps && typeof parsed.last_timestamps === 'object'
          ? parsed.last_timestamps
          : {};
      const normalized: Record<string, number> = {};
      for (const [k, v] of Object.entries(rawMap)) {
        const ms = typeof v === 'number' ? v : typeof v === 'string' ? Date.parse(v) : NaN;
        if (Number.isFinite(ms) && ms > 0) normalized[k] = ms;
      }
      return {
        sent_ids: Array.isArray(parsed.sent_ids) ? parsed.sent_ids.filter((x: unknown) => typeof x === 'string') : [],
        last_timestamps: normalized,
      };
    }
  } catch {
    // ignore corrupt state file and start clean
  }
  return { sent_ids: [], last_timestamps: {} };
}

function savePersistedState(state: {
  sent_ids: string[];
  last_timestamps: Record<string, number>;
  last_signal?: BuiltSignal | null;
  updated_at: string;
}) {
  const tmp = `${STATE_FILE}.tmp`;
  fs.writeFileSync(tmp, JSON.stringify(state, null, 2), 'utf-8');
  fs.renameSync(tmp, STATE_FILE);
}

async function runModeLive(interval: string) {
  const cfg = getConfig();
  const { bars, meta } = await fetchOhlcvWithFailover(interval, 350, true);
  if (meta.is_fallback_historical) {
    log('live_blocked_fallback', { source: meta.source_name, interval: meta.actual_interval });
    return;
  }
  const closed = dropUnclosedBar(bars, meta.actual_interval);
  if (closed.length < 60) {
    log('live_insufficient_closed_bars', { count: closed.length });
    return;
  }

  const features = addCausalFeatures(closed, cfg, meta.spot_spread);
  const idx = features.length - 1;
  const latest = features[idx];
  const fresh = checkBarFreshness(latest.timestamp, meta.actual_interval, cfg.hygiene.max_signal_age_bars);
  if (!fresh.fresh) {
    log('live_blocked_stale', {
      timestamp: latest.timestamp,
      isUnclosed: fresh.isUnclosed,
      ageMinutes: fresh.ageMinutes,
    });
    return;
  }

  const env = checkEnvironment(features, idx, meta.spot_spread, cfg);
  if (!env.ok) {
    log('live_blocked_env', { reasons: env.reasons });
    return;
  }

  const regime = classifyRegime(features, idx, meta.spot_spread, 300, cfg);
  const htf = computeHtfContext(closed, meta.actual_interval);
  const primary = generatePrimarySignal(features, idx, regime, null, cfg, htf);
  if (!primary) {
    log('live_no_signal', {
      source: meta.source_name,
      interval: meta.actual_interval,
      bar: latest.timestamp,
      regime: regime.regime,
      htf_bias: htf.bias,
      reason: regime.reason,
    });
    return;
  }

  let off = 0;
  try {
    off = splitPriceIdentity(meta.raw_feed_price, meta.calibration_offset, cfg).calibration_offset;
  } catch {
    off = 0;
  }

  const signal = buildSignal(features, idx, primary, {
    symbol: 'XAUUSD',
    timeframe: meta.actual_interval.toUpperCase(),
    sourceName: meta.source_name,
    calibrationOffset: off,
    isFallbackHistorical: false,
  });

  const persisted = loadPersistedState();
  const store = new SignalStore();
  store.hydrateState(persisted.sent_ids, persisted.last_timestamps);
  if (store.isAlertSent(signal.signal_id)) {
    log('live_duplicate_suppressed', { signal_id: signal.signal_id });
    return;
  }

  const accepted = store.accept(signal, cfg, { enforceFreshness: true });
  if (!accepted.accepted) {
    log('live_hygiene_rejected', { signal_id: signal.signal_id, reason: accepted.reason });
    return;
  }

  const alert = formatAlert(signal);
  const alertHtml = formatAlertHtml(signal);
  log('live_signal_ready', {
    signal_id: signal.signal_id,
    dedup_key: signal.dedup_key,
    direction: signal.direction,
    entry: signal.entry_ref,
    rr: signal.rr,
    bar_close_ts: signal.bar_close_ts,
    htf_bias: htf.bias,
  });

  let telegramSent = false;
  if (process.env.TELEGRAM_BOT_TOKEN && process.env.TELEGRAM_CHAT_ID) {
    const tg = await sendTelegramMessage(alertHtml, 3, { parseMode: 'HTML' });
    if (!tg.ok) {
      log('telegram_error', { error: tg.error, attempts: tg.attempts });
      process.exitCode = 1;
      return;
    }
    telegramSent = true;
    store.markAlertSent(signal.signal_id);
    log('telegram_sent', { signal_id: signal.signal_id, attempts: tg.attempts });
  } else {
    log('telegram_skipped_no_env', { preview: alert });
  }

  if (telegramSent) {
    const nextIds = [...new Set([...persisted.sent_ids, signal.signal_id])].slice(-500);
    const key = `${signal.symbol}|${signal.timeframe.toUpperCase()}|${signal.direction}`;
    persisted.last_timestamps[key] = Date.parse(signal.timestamp);
    savePersistedState({
      sent_ids: nextIds,
      last_timestamps: persisted.last_timestamps,
      last_signal: signal,
      updated_at: new Date().toISOString(),
    });
  } else {
    savePersistedState({
      sent_ids: persisted.sent_ids,
      last_timestamps: persisted.last_timestamps,
      last_signal: signal,
      updated_at: new Date().toISOString(),
    });
  }
}

async function main() {
  const mode = getArg('--mode', 'self-test');
  const interval = getArg('--interval', '1h');

  if (mode === 'self-test') {
    const res = runSelfTests();
    console.log(JSON.stringify(res, null, 2));
    if (!res.all_passed) process.exit(1);
    return;
  }

  if (mode === 'backtest' || mode === 'audit') {
    const csv = loadLocalCsvHistory();
    const report = runPipelineBacktest(csv.bars, {
      symbol: 'XAUUSD',
      timeframe: csv.interval.toUpperCase(),
      sourceName: csv.source,
    });
    const outPath = path.resolve(process.cwd(), 'reports', 'audit_node_latest.json');
    fs.mkdirSync(path.dirname(outPath), { recursive: true });
    fs.writeFileSync(outPath, JSON.stringify(report.summary, null, 2), 'utf-8');
    console.log(JSON.stringify(report.summary, null, 2));
    return;
  }

  if (mode === 'check') {
    const res = runSelfTests();
    const hasTg = Boolean(process.env.TELEGRAM_BOT_TOKEN && process.env.TELEGRAM_CHAT_ID);
    log('check_status', { all_tests_passed: res.all_passed, passed: res.passed, total: res.total, telegram_configured: hasTg });
    if (!res.all_passed) process.exit(1);
    return;
  }

  if (mode === 'live') {
    await runModeLive(interval);
    return;
  }

  if (mode === 'sirine') {
    const res = await runSirineEngine();
    log('sirine_result', res as unknown as Record<string, unknown>);
    if (res.status === 'telegram_error') process.exitCode = 1;
    return;
  }

  if (mode === 'fund1') {
    const res = await runFund1Engine();
    log('fund1_result', res as unknown as Record<string, unknown>);
    if (res.status === 'telegram_error') process.exitCode = 1;
    return;
  }

  if (mode === 'compare') {
    const res = await runCompareEngine(interval);
    log('compare_result', res as unknown as Record<string, unknown>);
    if (res.status === 'telegram_error') process.exitCode = 1;
    return;
  }

  if (mode === 'revo') {
    const res = await runRevoAnalystEngine(interval);
    log('revo_result', res as unknown as Record<string, unknown>);
    if (res.status === 'telegram_error') process.exitCode = 1;
    return;
  }

  if (mode === 'nova-sqz') {
    const res = await runNovaSqzEngine(interval);
    log('nova_sqz_result', res as unknown as Record<string, unknown>);
    if (res.status === 'telegram_error') process.exitCode = 1;
    return;
  }

  if (mode === 'scoreboard') {
    const outDir = getArg('--out', 'public_scoreboard');
    const res = writeScoreboardArtifacts(outDir);
    log('scoreboard_generated', {
      out_dir: res.outDir,
      macro_regime: res.snapshot.macro_regime,
      total_sent_signals: res.snapshot.total_sent_signals,
      journal_rows: res.snapshot.recent_journal.length,
    });
    return;
  }

  if (mode === 'nova-sqz-backtest') {
    const csv = loadLocalCsvHistory();
    const csvReport = backtestNovaSqz(csv.bars);
    let liveH1Report: Record<string, unknown> | null = null;
    try {
      const live = await fetchOhlcvWithFailover('1h', 720, true);
      if (!live.meta.is_fallback_historical && live.bars.length >= 100) {
        const closed = dropUnclosedBar(live.bars, live.meta.actual_interval);
        const h1 = backtestNovaSqz(closed);
        liveH1Report = {
          source: live.meta.source_name,
          interval: live.meta.actual_interval,
          ...h1.summary,
        };
      }
    } catch (err) {
      liveH1Report = { error: err instanceof Error ? err.message : String(err) };
    }
    console.log(
      JSON.stringify(
        {
          csv_15m: { source: csv.source, interval: csv.interval, ...csvReport.summary },
          live_h1: liveH1Report,
        },
        null,
        2
      )
    );
    return;
  }

  if (mode === 'all-live') {
    const startedMs = Date.now();
    let mainOk = true;
    let mainError: string | null = null;
    try {
      await runModeLive(interval);
    } catch (err) {
      mainOk = false;
      mainError = err instanceof Error ? err.message : String(err);
      log('all_live_main_error', { error: mainError });
    }

    const settled = await Promise.allSettled([
      runSirineEngine(),
      runFund1Engine({ skipHttpIfFreshDaily: true }),
      runCompareEngine(interval),
      runRevoAnalystEngine(interval),
      runNovaSqzEngine('15m'),
    ]);

    const fmt = (res: PromiseSettledResult<any>) =>
      res.status === 'fulfilled'
        ? {
            status: res.value?.status,
            bar_close_ts: res.value?.bar_close_ts ?? null,
            regime: res.value?.regime,
            reason: res.value?.reason ?? res.value?.summary,
          }
        : { status: 'engine_error', error: res.reason instanceof Error ? res.reason.message : String(res.reason) };

    const [sirineRes, fund1Res, compareRes, revoRes, novaRes] = settled;
    const summary = {
      elapsed_ms: Date.now() - startedMs,
      main: mainOk ? { status: 'ok', interval } : { status: 'engine_error', error: mainError },
      sirine: fmt(sirineRes),
      fund1: fmt(fund1Res),
      compare: fmt(compareRes),
      revo: fmt(revoRes),
      nova_sqz: fmt(novaRes),
    };
    log('all_live_result', summary);

    const anyTgError = settled.some(
      (s) => s.status === 'fulfilled' && s.value?.status === 'telegram_error'
    );
    const anyCompanionReject = settled.some((s) => s.status === 'rejected');
    const anyFatalReject = !mainOk;
    if (anyTgError || anyFatalReject || anyCompanionReject) {
      process.exitCode = 1;
    }
    return;
  }

  if (mode === 'all-companions') {
    const [sirine, fund1, compare, revo, novaSqz] = await Promise.all([
      runSirineEngine(),
      runFund1Engine(),
      runCompareEngine(interval),
      runRevoAnalystEngine(interval),
      runNovaSqzEngine('15m'),
    ]);
    log('all_companions_result', {
      sirine: { status: sirine.status, reason: sirine.reason },
      fund1: { status: fund1.status, regime: fund1.regime, score: fund1.score },
      compare: { status: compare.status, reason: compare.reason },
      revo: { status: revo.status, reason: revo.reason },
      nova_sqz: { status: novaSqz.status, reason: novaSqz.reason },
    });
    if (
      sirine.status === 'telegram_error' ||
      fund1.status === 'telegram_error' ||
      compare.status === 'telegram_error' ||
      revo.status === 'telegram_error' ||
      novaSqz.status === 'telegram_error'
    ) {
      process.exitCode = 1;
    }
    return;
  }

  throw new Error(`Unsupported mode: ${mode}`);
}

main().catch(async (err) => {
  const msg = err instanceof Error ? err.message : String(err);
  console.error(JSON.stringify({ level: 'error', error: msg }));
  if (process.env.TELEGRAM_BOT_TOKEN && process.env.TELEGRAM_CHAT_ID) {
    await sendTelegramErrorAlert('CLI Engine Failure', msg).catch(() => {});
  }
  process.exit(1);
});
