import fs from 'node:fs';
import path from 'node:path';

export function readJsonState<T>(fileName: string, fallback: T): T {
  const filePath = path.resolve(process.cwd(), fileName);
  try {
    if (!fs.existsSync(filePath)) return fallback;
    const raw = fs.readFileSync(filePath, 'utf-8').trim();
    if (!raw) return fallback;
    return JSON.parse(raw) as T;
  } catch {
    return fallback;
  }
}

export function writeJsonStateAtomic(fileName: string, data: unknown): void {
  const filePath = path.resolve(process.cwd(), fileName);
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
  const tmp = `${filePath}.tmp`;
  fs.writeFileSync(tmp, JSON.stringify(data, null, 2), 'utf-8');
  fs.renameSync(tmp, filePath);
}

export function appendJsonlLine(fileName: string, entry: Record<string, unknown>): void {
  const filePath = path.resolve(process.cwd(), fileName);
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
  fs.appendFileSync(filePath, `${JSON.stringify(entry)}\n`, 'utf-8');
}

export function normalizeEpochMs(val: unknown): number | null {
  if (typeof val === 'number' && Number.isFinite(val) && val > 0) return val;
  if (typeof val === 'string') {
    const parsed = Date.parse(val);
    if (Number.isFinite(parsed) && parsed > 0) return parsed;
  }
  return null;
}

export function formatUtcToWibSafe(isoUtc: string): string {
  const ms = Date.parse(isoUtc);
  if (!Number.isFinite(ms)) return 'n/a';
  const wib = new Date(ms + 7 * 3600_000);
  return `${wib.toISOString().slice(0, 16).replace('T', ' ')} WIB`;
}

export function computePastOnlyDonchian(
  bars: Array<{ high: number; low: number }>,
  idx: number,
  lookback: number
): { high: number; low: number } | null {
  if (idx < lookback || lookback < 2) return null;
  let hi = -Infinity;
  let lo = Infinity;
  for (let j = idx - lookback; j <= idx - 1; j++) {
    if (bars[j].high > hi) hi = bars[j].high;
    if (bars[j].low < lo) lo = bars[j].low;
  }
  if (!Number.isFinite(hi) || !Number.isFinite(lo) || hi <= lo) return null;
  return { high: hi, low: lo };
}
