import { describe, it, expect, vi } from 'vitest';
import { browserExclusionFetch, exclusionFrom, narrow, serverExclusionFetch } from '@/lib/collection-exclusion';

const KEY = 'INTELLIGENCE_METADATA_ONLY_SOURCES';
const REGISTRY = [{ source_id: 'id-a', source_name: 'Made-up Wire' }, { source_id: 'id-b', source_name: 'Open "Source"' }];
const EVENTS = 'https://db.example.test/rest/v1/intelligence_events?select=raw_title';
const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200 });

function recorder() {
  const asked: string[] = [];
  const base = vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url.includes('intelligence_source_registry')) return json(REGISTRY);
    asked.push(decodeURIComponent(url).replace(/\+/g, ' '));
    return json([]);
  });
  return { asked, base: base as unknown as typeof fetch };
}

describe('collection exclusion', () => {
  it.each([[undefined], [''], ['none'], ['Made-up Wire=full']])('changes nothing for %s', async (value) => {
    const { asked, base } = recorder();
    await serverExclusionFetch({ [KEY]: value }, base)(EVENTS);
    expect(asked).toEqual([EVENTS]);
  });

  it.each([['Made-up Wire'], ['made-up   wire'], ['id-a'], ['id-a=metadata']])('leaves out %s on lists and counts', async (value) => {
    const { asked, base } = recorder();
    const guarded = serverExclusionFetch({ [KEY]: value }, base);
    await guarded(EVENTS);
    await guarded(EVENTS, { method: 'HEAD' });
    await guarded('https://db.example.test/rest/v1/content_signals?select=*');
    expect(asked[0]).toContain('source_id=in.(id-b)');
    expect(asked[1]).toContain('source_id=in.(id-b)');
    expect(asked[2]).toContain('source_name=in.("Open \\"Source\\"")');
  });

  it('keeps a source with headline AI permission, and still only registered sources', () => {
    const exclusion = exclusionFrom({ [KEY]: 'Made-up Wire=metadata+ai' }, REGISTRY);
    expect(narrow(new URL(EVENTS), exclusion).searchParams.getAll('source_id')).toEqual(['in.(id-a,id-b)']);
  });

  it('reads nothing when no registered source is permitted', () => {
    const exclusion = exclusionFrom({ [KEY]: 'id-a,id-b' }, REGISTRY);
    expect(narrow(new URL(EVENTS), exclusion).searchParams.get('event_id')).toBe('is.null');
  });

  it.each([
    [{ [KEY]: 'No such source' }],
    [{ [KEY]: 'id-a,id-a=metadata+ai' }],
    [{ INTELLIGENCE_METADATA_ONLY_SOURCE: 'id-a' }],
  ])('excludes every row when the setting cannot be trusted: %o', (env) => {
    expect(narrow(new URL(EVENTS), exclusionFrom(env, REGISTRY)).searchParams.get('event_id')).toBe('is.null');
  });

  it('excludes every row when the registry cannot be read', () => {
    expect(exclusionFrom({ [KEY]: 'id-a' }, null)).toEqual({ all: true });
  });

  it('does not touch writes or other tables', async () => {
    const { asked, base } = recorder();
    const guarded = serverExclusionFetch({ [KEY]: 'id-a' }, base);
    await guarded(EVENTS, { method: 'PATCH' });
    await guarded('https://db.example.test/rest/v1/personal_tasks?select=*');
    expect(asked.every((url) => !url.includes('source_id=in.'))).toBe(true);
  });

  it('excludes everything in the browser when the server gives no answer', async () => {
    const asked: string[] = [];
    const base = (async (input: RequestInfo | URL) => {
      if (String(input) === '/api/collection-exclusions') return new Response('', { status: 500 });
      asked.push(String(input));
      return json([]);
    }) as typeof fetch;
    await browserExclusionFetch(base)(EVENTS);
    expect(asked[0]).toContain('event_id=is.null');
  });
});

describe('a source name shared with a barred source', () => {
  const shared = [{ source_id: 'barred-id', source_name: 'Shared Name' }, { source_id: 'open-id', source_name: 'shared  name' },
    { source_id: 'other-id', source_name: 'Other' }];
  const signals = new URL('https://db.example.test/rest/v1/content_signals?select=*');

  it('is withheld from content signals while the events filter keeps the permitted id', () => {
    const exclusion = exclusionFrom({ INTELLIGENCE_METADATA_ONLY_SOURCES: 'barred-id' }, shared);
    expect(narrow(signals, exclusion).searchParams.get('source_name')).toBe('in.("Other")');
    expect(narrow(new URL(EVENTS), exclusion).searchParams.get('source_id')).toBe('in.(open-id,other-id)');
  });

  it('reads no content signal when every name is shared with a barred source', () => {
    const exclusion = exclusionFrom({ INTELLIGENCE_METADATA_ONLY_SOURCES: 'barred-id' }, shared.slice(0, 2));
    expect(narrow(signals, exclusion).searchParams.get('event_id')).toBe('is.null');
  });
});
