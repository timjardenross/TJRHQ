import { describe, it, expect } from 'vitest';
import { mkdtemp, writeFile } from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { readDetail } from '@/lib/investigation-detail';

const NOW = new Date('2026-11-30T09:00:00+11:00');

async function dirWith(content: string) {
  const dir = await mkdtemp(path.join(os.tmpdir(), 'inv-'));
  await writeFile(path.join(dir, 'detail.txt'), content);
  return dir;
}

describe('investigation detail', () => {
  it.each(['2026-11-30', '2026-11-29'])('shows a section written %s', async (date) => {
    const dir = await dirWith(JSON.stringify({ date, lines: ['a', 'b'] }));
    expect(await readDetail(NOW, dir)).toEqual({ date, lines: ['a', 'b'] });
  });

  it.each([JSON.stringify({ date: '2026-11-27', lines: ['old'] }), 'not json', JSON.stringify({ date: '2026-11-30', lines: [1] })])(
    'shows nothing for %s', async (content) => {
      expect(await readDetail(NOW, await dirWith(content))).toBeNull();
    });

  it('shows nothing when there is no file', async () => {
    expect(await readDetail(NOW, path.join(os.tmpdir(), 'inv-none'))).toBeNull();
  });
});

describe('investigation detail across clock changes and month ends', () => {
  it.each([
    ['2026-10-05T00:30:00+11:00', '2026-10-04', '2026-10-03'],
    ['2026-04-06T00:30:00+10:00', '2026-04-05', '2026-04-04'],
    ['2026-04-05T23:30:00+10:00', '2026-04-04', '2026-04-03'],
    ['2027-01-01T00:10:00+11:00', '2026-12-31', '2026-12-30'],
  ])('at %s accepts %s and rejects %s', async (now, yesterday, older) => {
    const stored = async (date: string) => dirWith(JSON.stringify({ date, lines: ['x'] }));
    expect(await readDetail(new Date(now), await stored(yesterday))).not.toBeNull();
    expect(await readDetail(new Date(now), await stored(older))).toBeNull();
  });
});
