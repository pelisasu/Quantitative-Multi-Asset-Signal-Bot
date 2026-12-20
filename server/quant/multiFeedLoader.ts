import fs from 'node:fs';
import path from 'node:path';
import { getConfig } from './config.ts';
import {
  countIntraweekGaps,
  dropUnclosedBar,
  filterWeekendBarsForXau,
  getIntervalMs,
  sanitizeOhlcv,
} from './dataPipeline.ts';
import type { FeedAttempt, FeedMeta, OhlcvBar } from './types.ts';

const FETCH_TIMEOUT_MS = 10_000;
const HOST_BREAKER_MS = 30 * 60_000;
const hostBreakerUntil = new Map<string, number>();

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function getHost(url: string): string {
  try {
    return new URL(url).host;
  } catch {
    return url;
  }
}

function isHostBlocked(url: string): boolean {
  const host = getHost(url);
  const until = hostBreakerUntil.get(host);
  if (!until) return false;
  if (Date.now() >= until) {
    hostBreakerUntil.delete(host);
    return false;
  }
  return true;
}

async function fetchJsonWithRetry(
  url: string,
  headers: Record<string, string> = {},
  maxAttempts = 2
): Promise<any> {
  if (isHostBlocked(url)) {
    throw new Error(`Host circuit breaker open for ${getHost(url)}`);
  }

  let lastErr: Error | null = null;
  for (let attempt = 1; attempt <= maxAttempts; attempt++) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), FETCH_TIMEOUT_MS);
    try {
      const res = await fetch(url, {
        headers: { 'User-Agent': 'XAUUSD-Quant-Bot/5.0.0-node', ...headers },
        signal: ctrl.signal,
      });
      if (res.status === 403 || res.status === 451) {
        hostBreakerUntil.set(getHost(url), Date.now() + HOST_BREAKER_MS);
        throw new Error(`HTTP ${res.status} (host cooled down 30m)`);
      }
      if (res.status === 429 || res.status >= 500) {
        lastErr = new Error(`HTTP ${res.status}`);
        if (attempt < maxAttempts) {
          const retryAfter = Number(res.headers.get('retry-after') ?? 0);
          const backoff = Number.isFinite(retryAfter) && retryAfter > 0
            ? Math.min(retryAfter * 1000, 4000)
            : 400 * attempt;
          await sleep(backoff);
          continue;
        }
        throw lastErr;
      }
      if (!res.ok) {
        throw new Error(`HTTP ${res.status}`);
      }
      return await res.json();
    } catch (err) {
      lastErr = err instanceof Error ? err : new Error(String(err));
      if (lastErr.message.includes('403') || lastErr.message.includes('451')) {
        throw lastErr;
      }
      if (attempt < maxAttempts) {
        await sleep(350 * attempt);
        continue;
      }
    } finally {
      clearTimeout(timer);
    }
  }
  throw lastErr ?? new Error('Unknown fetch error');
}

export function validateOhlcvIntegrity(bars: OhlcvBar[]): { ok: boolean; reason: string } {
  if (!bars || bars.length < 20) {
    return { ok: false, reason: `Too few bars: ${bars?.length ?? 0} < 20` };
  }
  let badHL = 0;
  let prevMs = -Infinity;
  for (const b of bars) {
    const ms = Date.parse(b.timestamp);
    if (!Number.isFinite(ms)) return { ok: false, reason: 'Invalid timestamp' };
    if (
      !Number.isFinite(b.open) ||
      !Number.isFinite(b.high) ||
      !Number.isFinite(b.low) ||
      !Number.isFinite(b.close)
    ) {
      return { ok: false, reason: 'NaN/Inf in OHLC' };
    }
    if (b.open <= 0 || b.high <= 0 || b.low <= 0 || b.close <= 0) {
      return { ok: false, reason: 'Non-positive price detected' };
    }
    if (b.high < Math.max(b.open, b.close) || b.low > Math.min(b.open, b.close)) {
      badHL++;
    }
    if (ms <= prevMs) return { ok: false, reason: 'Timestamps not strictly increasing' };
    prevMs = ms;
  }
  if (badHL > 0) return { ok: false, reason: `OHLC integrity broken on ${badHL} bars` };
  return { ok: true, reason: 'ok' };
}

async function fetchBinancePaxg(
  baseUrl: string,
  interval: string,
  limit: number
): Promise<OhlcvBar[]> {
  let rows: any[] = [];
  let endTime: number | null = null;
  let remaining = Math.min(Math.max(limit, 50), 2000);
  while (remaining > 0) {
    const batch = Math.min(remaining, 1000);
    const params = new URLSearchParams({
      symbol: 'PAXGUSDT',
      interval,
      limit: String(batch),
    });
    if (endTime !== null) params.set('endTime', String(endTime - 1));
    const data = await fetchJsonWithRetry(`${baseUrl}/api/v3/klines?${params.toString()}`);
    if (!Array.isArray(data) || !data.length) break;
    rows = data.concat(rows);
    endTime = Number(data[0][0]);
    remaining -= data.length;
    if (data.length < batch) break;
  }
  const bars: OhlcvBar[] = rows.map((r) => ({
    timestamp: new Date(Number(r[0])).toISOString(),
    open: Number(r[1]),
    high: Number(r[2]),
    low: Number(r[3]),
    close: Number(r[4]),
    volume: Number(r[5]),
  }));
  return sanitizeOhlcv(bars);
}

async function fetchKrakenPaxg(interval: string, limit: number): Promise<OhlcvBar[]> {
  const ivMap: Record<string, number> = {
    '5m': 5,
    '15m': 15,
    '30m': 30,
    '1h': 60,
    '4h': 240,
    '1d': 1440,
  };
  const iv = ivMap[interval] ?? 60;
  const data = await fetchJsonWithRetry(
    `https://api.kraken.com/0/public/OHLC?pair=PAXGUSD&interval=${iv}`
  );
  const result = data?.result;
  if (!result || typeof result !== 'object') throw new Error('Kraken missing result');
  const pairKey = Object.keys(result).find((k) => k !== 'last');
  if (!pairKey || !Array.isArray(result[pairKey])) {
    throw new Error('Kraken missing pair OHLC array');
  }
  const slice = result[pairKey].slice(-limit);
  const bars: OhlcvBar[] = slice.map((x: any[]) => ({
    timestamp: new Date(Number(x[0]) * 1000).toISOString(),
    open: Number(x[1]),
    high: Number(x[2]),
    low: Number(x[3]),
    close: Number(x[4]),
    volume: Number(x[6]),
  }));
  return sanitizeOhlcv(bars);
}

async function fetchCoinbasePaxg(interval: string, limit: number): Promise<OhlcvBar[]> {
  if (interval === '4h') {
    const hourly = await fetchCoinbasePaxg('1h', 300);
    const buckets = new Map<number, OhlcvBar[]>();
    for (const b of hourly) {
      const ms = Date.parse(b.timestamp);
      const bucket = Math.floor(ms / (4 * 3600_000)) * (4 * 3600_000);
      const arr = buckets.get(bucket) ?? [];
      arr.push(b);
      buckets.set(bucket, arr);
    }
    const aggregated: OhlcvBar[] = [];
    for (const [bucket, arr] of Array.from(buckets.entries()).sort((a, b) => a[0] - b[0])) {
      if (arr.length < 4) continue;
      aggregated.push({
        timestamp: new Date(bucket).toISOString(),
        open: arr[0].open,
        high: Math.max(...arr.map((x) => x.high)),
        low: Math.min(...arr.map((x) => x.low)),
        close: arr[arr.length - 1].close,
        volume: arr.reduce((s, x) => s + x.volume, 0),
      });
    }
    return sanitizeOhlcv(aggregated.slice(-limit));
  }
  const granMap: Record<string, number> = {
    '5m': 300,
    '15m': 900,
    '1h': 3600,
    '1d': 86400,
  };
  const gran = granMap[interval];
  if (!gran) throw new Error(`Coinbase unsupported interval: ${interval}`);
  const data = await fetchJsonWithRetry(
    `https://api.exchange.coinbase.com/products/PAXG-USD/candles?granularity=${gran}`
  );
  if (!Array.isArray(data) || !data.length) throw new Error('Coinbase empty response');
  const bars: OhlcvBar[] = data.map((x: any[]) => ({
    timestamp: new Date(Number(x[0]) * 1000).toISOString(),
    open: Number(x[3]),
    high: Number(x[2]),
    low: Number(x[1]),
    close: Number(x[4]),
    volume: Number(x[5]),
  }));
  return sanitizeOhlcv(bars).slice(-limit);
}

export function loadLocalCsvHistory(): { bars: OhlcvBar[]; source: string; interval: string } {
  const csvPath = path.resolve(process.cwd(), 'data', 'xauusd_15m_history.csv');
  if (!fs.existsSync(csvPath)) {
    throw new Error(`Historical CSV not found at ${csvPath}`);
  }
  const raw = fs.readFileSync(csvPath, 'utf-8');
  const lines = raw.trim().split(/\r?\n/);
  const bars: OhlcvBar[] = [];
  for (let i = 1; i < lines.length; i++) {
    const parts = lines[i].split(',').map((p) => p.trim());
    if (parts.length < 5) continue;
    const rawVol = parts.length >= 6 && parts[5] !== '' ? Number(parts[5]) : 0;
    bars.push({
      timestamp: parts[0],
      open: Number(parts[1]),
      high: Number(parts[2]),
      low: Number(parts[3]),
      close: Number(parts[4]),
      volume: Number.isFinite(rawVol) && rawVol >= 0 ? rawVol : 0,
    });
  }
  const clean = sanitizeOhlcv(bars);
  const check = validateOhlcvIntegrity(clean);
  if (!check.ok) {
    throw new Error(`Local CSV failed OHLCV integrity check: ${check.reason}`);
  }
  return { bars: clean, source: 'local_csv_xauusd_15m (GC=F)', interval: '15m' };
}

export async function fetchSpotXauSwissquote(): Promise<{
  bid: number;
  ask: number;
  mid: number;
  spread: number;
} | null> {
  try {
    const payload = await fetchJsonWithRetry(
      'https://forex-data-feed.swissquote.com/public-quotes/bboquotes/instrument/XAU/USD',
      {},
      2
    );
    if (Array.isArray(payload) && payload.length > 0) {
      const ts = Number(payload[0]?.ts);
      if (Number.isFinite(ts) && ts > 0 && Date.now() - ts > 15 * 60_000) {
        return null; // Reject stale spot quote (>15m old)
      }
      const prof = payload[0]?.spreadProfilePrices;
      if (Array.isArray(prof) && prof.length > 0) {
        const bid = Number(prof[0].bid);
        const ask = Number(prof[0].ask);
        if (
          Number.isFinite(bid) &&
          Number.isFinite(ask) &&
          bid > 100 &&
          ask < 50_000 &&
          ask >= bid
        ) {
          return {
            bid,
            ask,
            mid: Math.round(((bid + ask) / 2) * 100) / 100,
            spread: Math.round((ask - bid) * 100) / 100,
          };
        }
      }
    }
  } catch {
    return null;
  }
  return null;
}

export async function fetchOhlcvWithFailover(
  interval = '1h',
  limit = 500,
  allowLocalFallback = true
): Promise<{ bars: OhlcvBar[]; meta: FeedMeta }> {
  const cfg = getConfig();
  const configuredOffset = cfg.feeds.calibration_offset_mt5;
  const capPct = cfg.price.max_calibration_offset_pct;
  const attempts: FeedAttempt[] = [];

  const chain: Array<{ name: string; fn: () => Promise<OhlcvBar[]> }> = [
    {
      name: 'binance_vision_paxg',
      fn: () => fetchBinancePaxg('https://data-api.binance.vision', interval, limit + 40),
    },
    {
      name: 'binance_paxg',
      fn: () => fetchBinancePaxg('https://api.binance.com', interval, limit + 40),
    },
    {
      name: 'kraken_paxg',
      fn: () => fetchKrakenPaxg(interval, limit + 40),
    },
    {
      name: 'coinbase_paxg',
      fn: () => fetchCoinbasePaxg(interval, limit + 40),
    },
  ];

  const skippedKeyed: FeedAttempt[] = [
    {
      source: 'sifting_io',
      status: 'skipped',
      reason: 'Requires X-API-Key (401 without key) — skipped in keyless mode',
    },
    {
      source: 'algospecial',
      status: 'skipped',
      reason: 'Returns HTML webpage rather than OHLCV JSON — skipped',
    },
  ];

  let selectedBars: OhlcvBar[] | null = null;
  let sourceName = '';
  let actualInterval = interval;
  let isFallbackHistorical = false;
  let weekendRemoved = 0;

  for (const src of chain) {
    try {
      const raw = await src.fn();
      const check = validateOhlcvIntegrity(raw);
      if (!check.ok) {
        attempts.push({ source: src.name, status: 'invalid', reason: check.reason });
        continue;
      }
      // Remove low-liquidity gold-closed weekend candles from 24/7 PAXG crypto feeds
      const { filtered, removed } = filterWeekendBarsForXau(raw);
      const usable = filtered.length >= 60 ? filtered : raw;
      weekendRemoved = filtered.length >= 60 ? removed : 0;

      const sliced = usable.slice(-limit);
      const lastClose = sliced[sliced.length - 1].close;
      if (!Number.isFinite(configuredOffset) || (Math.abs(configuredOffset) / lastClose) * 100 > capPct) {
        attempts.push({
          source: src.name,
          status: 'invalid',
          reason: `Configured offset ${configuredOffset} exceeds cap ±${capPct}%`,
        });
        continue;
      }
      attempts.push({
        source: src.name,
        status: 'ok',
        reason: `Loaded ${sliced.length} valid OHLCV bars${weekendRemoved > 0 ? ` (${weekendRemoved} weekend bars filtered)` : ''}`,
      });
      selectedBars = sliced;
      sourceName = src.name;
      actualInterval = interval;
      isFallbackHistorical = false;
      break;
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      attempts.push({ source: src.name, status: 'failed', reason: msg.slice(0, 140) });
    }
  }

  if (!selectedBars && allowLocalFallback) {
    const local = loadLocalCsvHistory();
    selectedBars = local.bars.slice(-limit);
    sourceName = local.source;
    actualInterval = local.interval; // Honest TF (15m), never masquerade as H1/H4
    isFallbackHistorical = true;
    attempts.push({
      source: local.source,
      status: 'ok',
      reason: `Offline/failover fallback loaded ${selectedBars.length} historical ${local.interval} bars (NOT live)`,
    });
  }

  attempts.push(...skippedKeyed);

  if (!selectedBars || !selectedBars.length) {
    throw new Error(`All price sources failed. Log: ${JSON.stringify(attempts)}`);
  }

  // Drop unclosed forming bars BEFORE computing meta price/offset/gaps so FeedMeta matches the signal bar strictly
  let barsDroppedUnclosed = 0;
  if (!isFallbackHistorical) {
    const closed = dropUnclosedBar(selectedBars, actualInterval);
    barsDroppedUnclosed = selectedBars.length - closed.length;
    if (closed.length >= 20) {
      selectedBars = closed;
    } else if (closed.length === 0) {
      throw new Error(`All ${selectedBars.length} bars from ${sourceName} are unclosed/future`);
    }
  }

  const lastBar = selectedBars[selectedBars.length - 1];
  const lastRaw = lastBar.close;
  const lastAgeMs = Date.now() - Date.parse(lastBar.timestamp);
  const stepMs = getIntervalMs(actualInterval);
  const gapsDetected = countIntraweekGaps(selectedBars, actualInterval);

  const spot = await fetchSpotXauSwissquote();
  let effectiveOffset = configuredOffset;
  let spotNote = 'Spot quote unavailable — using configured offset (fail-closed)';

  if (isFallbackHistorical) {
    effectiveOffset = 0;
    spotNote = 'Historical CSV dataset (GC=F futures, 15m); live spot calibration & live OP emission disabled';
  } else if (spot && lastRaw > 0) {
    // Only measure live spot offset when the latest reference bar is fresh (<= 2.05x interval from open time,
    // covering the just-closed bar across its entire following candle)
    const maxSpread = cfg.regime.base_spread_xau * cfg.regime.spread_cap_ratio;
    const spreadWarn =
      spot.spread > maxSpread ? ` [ABNORMAL SPREAD > ${maxSpread.toFixed(2)}]` : '';
    if (configuredOffset !== 0) {
      effectiveOffset = configuredOffset;
      spotNote = `Using explicit configured offset=${configuredOffset >= 0 ? '+' : ''}${configuredOffset.toFixed(2)} (Swissquote mid=${spot.mid.toFixed(2)}, spread=${spot.spread.toFixed(2)})${spreadWarn}`;
    } else if (lastAgeMs <= stepMs * 2.05) {
      const measured = Math.round((spot.mid - lastRaw) * 100) / 100;
      const pct = (Math.abs(measured) / lastRaw) * 100;
      if (Number.isFinite(measured) && pct <= capPct) {
        effectiveOffset = measured;
        spotNote = `Swissquote mid=${spot.mid.toFixed(2)} (spread ${spot.spread.toFixed(2)}), delta=${measured >= 0 ? '+' : ''}${measured.toFixed(2)} (${pct.toFixed(2)}%)${spreadWarn}`;
      } else {
        effectiveOffset = 0;
        spotNote = `Swissquote delta=${measured >= 0 ? '+' : ''}${measured.toFixed(2)} (${pct.toFixed(2)}%) exceeds cap ±${capPct}% — clamped to 0${spreadWarn}`;
      }
    } else {
      effectiveOffset = 0;
      spotNote = `Latest feed bar is older than ${Math.round((stepMs * 2.05) / 60_000)}m — skipped live spot offset to avoid baking price drift into calibration${spreadWarn}`;
    }
  }

  const meta: FeedMeta = {
    source_name: sourceName,
    actual_interval: actualInterval,
    is_fallback_historical: isFallbackHistorical,
    attempts,
    raw_feed_price: Math.round(lastRaw * 100) / 100,
    calibration_offset: effectiveOffset,
    calibrated_price: Math.round((lastRaw + effectiveOffset) * 100) / 100,
    bars: selectedBars.length,
    spot_mid: spot?.mid ?? null,
    spot_spread: spot?.spread ?? null,
    spot_note: spotNote,
    gaps_detected: gapsDetected,
    weekend_bars_filtered: weekendRemoved,
    bars_dropped_unclosed: barsDroppedUnclosed,
  };

  return { bars: selectedBars, meta };
}
