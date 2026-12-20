export interface TelegramSendResult {
  ok: boolean;
  error?: string;
  status?: number;
  attempts: number;
}

const TELEGRAM_TIMEOUT_MS = 10_000;
const TELEGRAM_MAX_LEN = 4096;

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export function escapeHtml(input: string): string {
  return String(input)
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#39;');
}

function truncateTelegram(text: string): string {
  if (text.length <= TELEGRAM_MAX_LEN) return text;
  return `${text.slice(0, TELEGRAM_MAX_LEN - 20)}\n...(truncated)`;
}

function backoffWithJitter(attempt: number, retryAfterSec?: number): number {
  const jitter = Math.floor(Math.random() * 300);
  if (retryAfterSec !== undefined && Number.isFinite(retryAfterSec) && retryAfterSec > 0) {
    return Math.min(retryAfterSec * 1000, 15_000) + jitter;
  }
  return Math.min(500 * 2 ** (attempt - 1), 8_000) + jitter;
}

export async function sendTelegramMessage(
  text: string,
  maxAttempts = 3,
  opts: { parseMode?: 'HTML' | 'plain' } = {}
): Promise<TelegramSendResult> {
  const token = process.env.TELEGRAM_BOT_TOKEN?.trim();
  const chatId = process.env.TELEGRAM_CHAT_ID?.trim();
  if (!token || !chatId) {
    return {
      ok: false,
      error: 'TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID is not configured',
      attempts: 0,
    };
  }
  if (!/^\d+:[A-Za-z0-9_-]{20,}$/.test(token)) {
    return {
      ok: false,
      error: 'TELEGRAM_BOT_TOKEN format appears invalid',
      attempts: 0,
    };
  }

  const safeText = truncateTelegram(text);
  const payload: Record<string, string> = {
    chat_id: chatId,
    text: safeText,
  };
  if (opts.parseMode === 'HTML') {
    payload.parse_mode = 'HTML';
  }

  let lastErr = '';
  let lastStatus: number | undefined;
  for (let attempt = 1; attempt <= maxAttempts; attempt++) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), TELEGRAM_TIMEOUT_MS);
    try {
      const res = await fetch(`https://api.telegram.org/bot${token}/sendMessage`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
        signal: ctrl.signal,
      });
      lastStatus = res.status;
      if (res.ok) {
        return { ok: true, status: res.status, attempts: attempt };
      }
      const errText = await res.text().catch(() => '');
      lastErr = `Telegram HTTP ${res.status}: ${errText.slice(0, 180)}`;
      // Fail-fast on non-429 4xx client errors
      if (res.status >= 400 && res.status < 500 && res.status !== 429) {
        return { ok: false, error: lastErr, status: res.status, attempts: attempt };
      }
      if (attempt < maxAttempts) {
        let retryAfterHeader = Number(res.headers.get('retry-after') ?? 0);
        if (!retryAfterHeader && res.status === 429) {
          try {
            const parsed = JSON.parse(errText);
            retryAfterHeader = Number(parsed?.parameters?.retry_after ?? 0);
          } catch {
            retryAfterHeader = 0;
          }
        }
        await sleep(backoffWithJitter(attempt, retryAfterHeader));
      }
    } catch (err) {
      lastErr = err instanceof Error ? err.message : String(err);
      if (attempt < maxAttempts) {
        await sleep(backoffWithJitter(attempt));
      }
    } finally {
      clearTimeout(timer);
    }
  }
  return { ok: false, error: lastErr, status: lastStatus, attempts: maxAttempts };
}

/**
 * Separated system/error alert channel formatter (INV-07: never mixed with OP signal format).
 */
export async function sendTelegramErrorAlert(
  title: string,
  detail: string
): Promise<TelegramSendResult> {
  const safeMsg = [
    `⚠️ <b>SYSTEM ALERT: ${escapeHtml(title)}</b>`,
    `UTC: <code>${escapeHtml(new Date().toISOString().slice(0, 19).replace('T', ' '))}</code>`,
    `Detail: <code>${escapeHtml(detail.slice(0, 800))}</code>`,
  ].join('\n');
  return sendTelegramMessage(safeMsg, 2, { parseMode: 'HTML' });
}
