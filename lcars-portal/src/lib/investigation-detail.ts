// The full contextual section the brief generator wrote (intelligence/investigation_brief.py). Shown as written; nothing is
// derived or reworded here. Missing, unreadable or older than a day: nothing is shown as current.
import { readFile } from 'node:fs/promises';
import path from 'node:path';

export type Detail = { date: string; lines: string[] } | null;

const melbourne = (when: Date) => new Intl.DateTimeFormat('en-CA', { timeZone: 'Australia/Melbourne' }).format(when);

export async function readDetail(now: Date = new Date(), dir = process.env.INTEL_INVESTIGATIONS_DIR || '/var/lib/tjrhq/investigations'): Promise<Detail> {
  try {
    const stored = JSON.parse(await readFile(path.join(dir, 'detail.txt'), 'utf8')) as { date?: unknown; lines?: unknown };
    const current = [melbourne(now), melbourne(new Date(now.getTime() - 86_400_000))];
    if (typeof stored.date !== 'string' || !current.includes(stored.date)) return null;
    if (!Array.isArray(stored.lines) || !stored.lines.every((line) => typeof line === 'string')) return null;
    return { date: stored.date, lines: stored.lines };
  } catch {
    return null;
  }
}
