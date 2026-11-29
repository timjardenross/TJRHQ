// The full contextual section the brief generator wrote (intelligence/investigation_brief.py). Shown as written; nothing is
// derived or reworded here. Missing, unreadable or older than a day: nothing is shown as current.
import { readFile } from 'node:fs/promises';
import path from 'node:path';

export type Detail = { date: string; lines: string[] } | null;

const melbourne = (when: Date) => new Intl.DateTimeFormat('en-CA', { timeZone: 'Australia/Melbourne' }).format(when);

export async function readDetail(now: Date = new Date(), dir = process.env.INTEL_INVESTIGATIONS_DIR || '/var/lib/tjrhq/investigations'): Promise<Detail> {
  try {
    const stored = JSON.parse(await readFile(path.join(dir, 'detail.txt'), 'utf8')) as { date?: unknown; lines?: unknown };
    const today = melbourne(now);
    // the previous calendar date, not 24 hours ago: a day is 23 or 25 hours long where the clocks change
    const [year, month, day] = today.split('-').map(Number);
    const current = [today, new Date(Date.UTC(year, month - 1, day - 1)).toISOString().slice(0, 10)];
    if (typeof stored.date !== 'string' || !current.includes(stored.date)) return null;
    if (!Array.isArray(stored.lines) || !stored.lines.every((line) => typeof line === 'string')) return null;
    return { date: stored.date, lines: stored.lines };
  } catch {
    return null;
  }
}
