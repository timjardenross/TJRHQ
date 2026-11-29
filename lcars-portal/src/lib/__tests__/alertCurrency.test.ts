// Stored alerts must not be presented as current when their source is not collected, when they have not been seen
// recently, or when they are past their own expiry. Covers every portal reader.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const { tables, session } = vi.hoisted(() => ({ tables: {} as Record<string, unknown[]>, session: { current: {} as unknown } }));

// Each table query resolves to the whole table filtered by eq(); ordering and limits are irrelevant here.
vi.mock('@/lib/supabase-server', () => ({
  requireSession: async () => session.current,
  createSupabaseServerClient: async () => ({
    from: (table: string) => {
      const eqs: [string, unknown][] = [];
      const chain: Record<string, unknown> = {};
      for (const m of ['select', 'order', 'limit', 'in']) chain[m] = () => chain;
      chain.eq = (c: string, v: unknown) => { eqs.push([c, v]); return chain; };
      chain.then = (resolve: (r: unknown) => unknown) =>
        Promise.resolve({ data: (tables[table] ?? []).filter((r) => eqs.every(([c, v]) => (r as Record<string, unknown>)[c] === v)), error: null }).then(resolve);
      return chain;
    },
  }),
}));

import { GET as getAlerts } from '@/app/api/emergency-alerts/route';
import { GET as getSources } from '@/app/api/emergency-alerts/sources/route';
import { GET as getSilences } from '@/app/api/emergency-alerts/silences/route';
import { DEFAULT_BLOCKED_SOURCES, alertCurrency, blockedSources } from '@/lib/alertSourceControls';
import { assessCoverage, describeGaps } from '@/lib/alertCoverage';
import { buildAlertsSection } from '@/lib/tjrLifeSnapshot';
import { deriveCommandStatus, type CommandStatusInputs } from '@/lib/captainsChairSynthesis';
import { deriveIntelligenceHeadline } from '@/lib/commandState';

const ago = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString();
const row = (id: string, extra: Record<string, unknown> = {}) => ({
  id, source_key: 'nsw_rfs', jurisdiction: 'NSW', alert_type: 'bushfire', severity: 'emergency_warning', headline: id,
  is_active: true, last_seen_at: ago(5), expiry: null, ...extra,
});
const MIXED = () => [
  row('fresh'),
  row('stale', { last_seen_at: ago(46) }),
  row('expired', { expiry: ago(1) }),
  row('blocked', { source_key: 'wa_dfes', jurisdiction: 'WA' }),
  row('history', { is_active: false, last_seen_at: ago(5000) }),
];
const request = (query = '') => ({ nextUrl: new URL(`http://x/api/emergency-alerts${query}`) }) as never;

beforeEach(() => {
  delete process.env.EMERGENCY_ALERTS_BLOCKED_SOURCES;
  for (const key of Object.keys(tables)) delete tables[key];
});
afterEach(() => vi.restoreAllMocks());

describe('the rule', () => {
  it('classifies stored rows', () => {
    const blocked = blockedSources();
    expect(MIXED().slice(0, 4).map((r) => alertCurrency(r, blocked))).toEqual(['current', 'unverified', 'expired', 'blocked']);
    expect(alertCurrency(row('x', { last_seen_at: null }), blocked)).toBe('unverified');
    expect(alertCurrency(row('x', { expiry: 'garbage' }), blocked)).toBe('unverified');
  });

  it('a misspelled key keeps the default list blocked and logs an error', () => {
    const error = vi.spyOn(console, 'error').mockImplementation(() => {});
    for (const value of ['bom_nws', 'none,bom_nsw', ',']) {
      const got = blockedSources(value);
      for (const key of DEFAULT_BLOCKED_SOURCES) expect(got.has(key)).toBe(true);
    }
    expect(blockedSources('nsw_rfs,qld_fir').has('nsw_rfs')).toBe(true);
    expect(error).toHaveBeenCalled();
    expect(blockedSources('none').size).toBe(0);
    expect([...blockedSources(' nsw_rfs ')]).toEqual(['nsw_rfs']);
  });
});

describe('API routes', () => {
  it('the alert list leaves out blocked, expired and unverified active rows, and says so', async () => {
    tables.alerts = MIXED();
    const body = await (await getAlerts(request('?activeOnly=false'))).json();
    expect(body.alerts.map((a: { id: string }) => a.id)).toEqual(['fresh', 'history']);
    expect(body.notShown).toBe(2);
    expect(body.notCollected).toMatch(/Not collected: .*SA CFS, WA DFES.*not an all-clear.*official warning services/);
  });

  it('source counts only current alerts and marks blocked sources', async () => {
    tables.alerts = MIXED();
    tables.alert_sources = ['nsw_rfs', 'wa_dfes'].map((k) => ({ source_key: k, jurisdiction: 'X', source_name: k, active: true, fetch_interval_minutes: 15 }));
    tables.domain_heartbeats_latest = [{ domain_key: 'emergency_alert_wa', status: 'ok', checked_at: ago(1), detail: 'old run' }];
    const { sources } = await (await getSources()).json();
    expect(sources.map((s: { alertCount: number }) => s.alertCount)).toEqual([1, 0]);
    expect(sources[1]).toMatchObject({ blocked: true, status: 'skipped' });
    expect(sources[1].lastAction).toMatch(/Not collected/);
    const coverage = assessCoverage(sources);
    expect(coverage.gaps.find((g) => g.sourceKey === 'wa_dfes')?.issue).toBe('not_collected');
    expect(describeGaps(coverage.gaps).join()).toMatch(/not collected.*official warning services/);
  });

  it('silences count only current alerts', async () => {
    tables.alerts = MIXED().map((r) => ({ ...r, severity: 'advice' }));  // Emergency Warnings are unsilenceable
    tables.alert_silences = [{ id: 's', reason: 'r', starts_at: ago(10), ends_at: ago(-10), match_jurisdiction: 'NSW', match_alert_type: null, match_severity: null, match_source_key: null }];
    const { silences } = await (await getSilences()).json();
    expect(silences[0].matchingActiveAlertCount).toBe(1);
  });
});

describe('command surfaces never read an unseen alert as an all-clear', () => {
  const note = 'Not collected: SA CFS. This is not an all-clear.';

  it('environment line', () => {
    const inputs = {
      posture: 'STEADY', postureMessage: '', availableCapacity: 'green', hasCheckinToday: true, humanSystemsUnavailable: false,
      operationalRisk: 'GREEN', operationalRiskUnknown: false, escalateCount: 0, interruptNow: 0, emergencyCount: 0,
      emergencyWorstTier: null, emergencyFreshness: 'fresh', emergencyCaveat: note, hqPosture: 'normal', hqSummary: null, hqUnavailable: false,
    } as unknown as CommandStatusInputs;
    const line = deriveCommandStatus(inputs).environmentLine;
    expect(line).toContain(note);
    expect(line).not.toContain('no emergency alerts,');
  });

  it('intelligence headline detail', () => {
    for (const briefingWarningsCount of [0, 1]) {
      const result = deriveIntelligenceHeadline({
        briefingError: false, briefingWarningsCount, operationalRisk: 'GREEN', operationalRiskUnknown: false,
        emergencyWorstTier: null, emergencyHeadline: null, emergencyCaveat: note,
      });
      expect(result.detail).toContain(note);
      expect(result.detail).not.toContain('No active emergency conditions');
    }
  });
});

describe('TJR Life snapshot', () => {
  it('asks only for current alerts of collected sources and states what is left out', async () => {
    const calls: [string, unknown[]][] = [];
    const sb = {
      from: (table: string) => {
        let head = false;
        const chain: Record<string, unknown> = {};
        for (const m of ['eq', 'in', 'is', 'not', 'or', 'gte', 'lte', 'order', 'limit']) {
          chain[m] = (...args: unknown[]) => { if (table === 'alerts') calls.push([m, args]); return chain; };
        }
        chain.select = (_c: string, o?: { head?: boolean }) => { head = Boolean(o?.head); return chain; };
        chain.then = (resolve: (r: unknown) => unknown) => Promise.resolve({ data: [], count: head ? 3 : null, error: null }).then(resolve);
        return chain;
      },
    } as never;
    const now = new Date('2026-10-15T02:00:00.000Z');
    const section = await buildAlertsSection(sb, now);
    expect(section.notice).toMatch(/Not collected: .*WA DFES.*official warning services.*3 stored alerts/);
    expect(calls.filter(([m]) => m === 'gte')).toHaveLength(8);
    expect(calls.find(([m]) => m === 'gte')?.[1]).toEqual(['last_seen_at', '2026-10-15T01:15:00.000Z']);
    const excluded = calls.filter(([m, a]) => m === 'not' && a[0] === 'source_key');
    expect(excluded).toHaveLength(9);
    expect(excluded[0][1][2]).toBe(`(${DEFAULT_BLOCKED_SOURCES.join(',')})`);
  });
});
