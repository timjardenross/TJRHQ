import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { afterEach, describe, expect, it } from 'vitest';

import { summariesWithheld, withholdSummaries } from '../collection-permissions';

const ENV = 'INTELLIGENCE_METADATA_ONLY_SOURCES';
const row = { event_id: 'e1', raw_title: 'T', raw_summary: 'RESTRICTED', analysis_summary: 'RESTRICTED', enriched_summary: 'RESTRICTED', summary: 'RESTRICTED', canonical_url: 'u' };
const clear = () => Object.keys(process.env).filter((k) => k.trim().toUpperCase().startsWith('INTELLIGENCE_METADATA')).forEach((k) => delete process.env[k]);

describe('stored feed summaries in the portal', () => {
  afterEach(clear);

  it.each([[ENV, 'Example Wire'], [ENV, 'typo,'], [ENV, 'Example Wire=full'], ['INTELLIGENCE_METADATA_ONLY_SOURCE', 'x'], [ENV.toLowerCase(), 'x']])(
    'are withheld while %s=%s', (name, value) => {
      clear();
      process.env[name] = value;
      const [out] = withholdSummaries([row]);
      expect(JSON.stringify(out)).not.toContain('RESTRICTED');
      expect([out.raw_title, out.canonical_url]).toEqual(['T', 'u']);
    });

  it.each([undefined, '', '  ', 'non', 'off', 'false'])('are withheld when the setting is %j: it fails closed', (value) => {
    clear();
    if (value !== undefined) process.env[ENV] = value;
    expect(summariesWithheld()).toBe(true);
    expect(JSON.stringify(withholdSummaries([row]))).not.toContain('RESTRICTED');
  });

  it('are withheld when a similarly named variable sits beside an explicit none', () => {
    clear();
    process.env[ENV] = 'none';
    process.env.INTELLIGENCE_METADATA_ONLY_SOURCE = 'x';
    expect(summariesWithheld()).toBe(true);
  });

  it.each(['none', ' NONE '])('are shown only when the setting says %j', (value) => {
    clear();
    process.env[ENV] = value;
    expect(summariesWithheld()).toBe(false);
    expect(withholdSummaries([row])[0].raw_summary).toBe('RESTRICTED');
  });

  it('copes with no rows', () => {
    process.env[ENV] = 'x';
    expect(withholdSummaries(null)).toEqual([]);
  });

  // every server route that reads a stored summary must pass it through the filter
  it.each([
    'app/api/intelligence-workbench/today/route.ts', 'app/api/intelligence-workbench/intelligence-summary/route.ts',
    'app/api/intelligence-workbench/brief/route.ts', 'app/api/briefs/[id]/route.ts', 'app/api/intelligence/route.ts',
  ])('%s applies it', (route) => {
    const text = readFileSync(join(__dirname, '..', '..', route), 'utf8');
    expect(text).toMatch(/withholdSummaries(<[a-z]+>)?\(/);
  });

  it('no other server route reads a stored feed summary', () => {
    const { execSync } = require('node:child_process');
    const found = String(execSync("grep -rlE 'raw_summary|enriched_summary|analysis_summary' src/app/api src/lib --include=*.ts | grep -v __tests__ || true", { cwd: join(__dirname, '..', '..', '..') })).split('\n').filter(Boolean).sort();
    expect(found).toEqual([
      'src/app/api/briefs/[id]/route.ts', 'src/app/api/intelligence-workbench/brief/route.ts', 'src/app/api/intelligence-workbench/intelligence-summary/route.ts',
      'src/app/api/intelligence-workbench/today/route.ts', 'src/app/api/intelligence/route.ts', 'src/lib/ask.ts', 'src/lib/collection-permissions.ts',
    ]);
  });
});
