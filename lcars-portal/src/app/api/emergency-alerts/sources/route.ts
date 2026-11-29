// Emergency Alert Hub — source health API (migration 0174).
//
// Reuses the platform's existing crawl-health mechanism (domain_heartbeats,
// migration 0071 — same one agent-status/route.ts reads) rather than a
// bespoke fetch_logs/crawl_runs table: every emergency_alert_* domain_key
// heartbeats through intelligence/emergency_alerts.py exactly like any
// other scheduled job. This route joins that real health data onto
// alert_sources so the workbench's own Source Health panel is genuinely
// live, not a link-out to the Agent/Job dashboard.

import { NextResponse } from 'next/server';
import { createSupabaseServerClient, requireSession } from '@/lib/supabase-server';
import { errorDetail } from '@/lib/errorDetail';
import { NOT_COLLECTED_DETAIL, SOURCE_DOMAIN_KEYS, alertCurrency, blockedSources } from '@/lib/alertSourceControls';

/** What the latest ingestion run saw for a source (emergency_alert_source_integrity, migration 0252). */
export interface SourceIntegrity {
  checkedAt: string;
  status: 'ok' | 'failed';
  itemsSeen: number;
  accepted: number;
  excluded: Record<string, number>;
  invalid: Record<string, number>;
  unmapped: Record<string, number>;
  newestItemAt: string | null;
  warnings: string[];
}

export interface EmergencyAlertSourceEntry {
  sourceKey: string;
  jurisdiction: string;
  sourceName: string;
  sourceType: string;
  baseUrl: string;
  feedUrl: string | null;
  active: boolean;
  fetchIntervalMinutes: number;
  notes: string | null;
  status: 'ok' | 'failed' | 'skipped' | 'unknown';
  lastRun: string | null;
  lastAction: string | null;
  alertCount: number;
  /** The platform does not collect this source: its silence says nothing. */
  blocked?: boolean;
  /** null until migration 0252 is applied and the source has run once. */
  integrity?: SourceIntegrity | null;
}

function toIntegrity(row: Record<string, unknown> | undefined): SourceIntegrity | null {
  if (!row) return null;
  return {
    checkedAt: String(row.checked_at),
    status: row.status === 'failed' ? 'failed' : 'ok',
    itemsSeen: Number(row.items_seen ?? 0),
    accepted: Number(row.accepted ?? 0),
    excluded: (row.excluded ?? {}) as Record<string, number>,
    invalid: (row.invalid ?? {}) as Record<string, number>,
    unmapped: (row.unmapped ?? {}) as Record<string, number>,
    newestItemAt: row.newest_item_at ? String(row.newest_item_at) : null,
    warnings: Array.isArray(row.warnings) ? row.warnings.map(String) : [],
  };
}

export async function GET() {
  const session = await requireSession();
  if (!session) {
    return NextResponse.json({ error: 'Unauthorized' }, { status: 401 });
  }

  try {
    const sb = await createSupabaseServerClient();

    const [sourcesRes, heartbeatsRes, countsRes, integrityRes] = await Promise.all([
      sb.from('alert_sources').select('*').order('jurisdiction', { ascending: true }),
      sb.from('domain_heartbeats_latest')
        .select('domain_key, status, detail, error_message, checked_at')
        .in('domain_key', Object.values(SOURCE_DOMAIN_KEYS)),
      sb.from('alerts').select('source_key, last_seen_at, expiry').eq('is_active', true),
      sb.from('emergency_alert_source_integrity')
        .select('source_key, checked_at, status, items_seen, accepted, excluded, invalid, unmapped, newest_item_at, warnings'),
    ]);

    if (sourcesRes.error) throw sourcesRes.error;
    if (heartbeatsRes.error) throw heartbeatsRes.error;
    if (countsRes.error) throw countsRes.error;
    // Optional: the table only exists once migration 0252 is applied. Never fail the
    // whole source-health response over it - the panel just shows no integrity detail.
    const integrityBySource = new Map(
      (integrityRes.error ? [] : integrityRes.data ?? []).map((row) => [row.source_key as string, row])
    );

    const heartbeatByDomainKey = new Map(
      (heartbeatsRes.data ?? []).map((row) => [row.domain_key, row])
    );
    const blockedSet = blockedSources();
    const activeCountBySource = new Map<string, number>();
    for (const row of countsRes.data ?? []) {
      if (alertCurrency(row, blockedSet) !== 'current') continue;
      activeCountBySource.set(row.source_key, (activeCountBySource.get(row.source_key) ?? 0) + 1);
    }

    const sources: EmergencyAlertSourceEntry[] = (sourcesRes.data ?? []).map((src) => {
      const domainKey = SOURCE_DOMAIN_KEYS[src.source_key];
      const heartbeat = domainKey ? heartbeatByDomainKey.get(domainKey) : undefined;
      const rawStatus = heartbeat?.status;
      const status: EmergencyAlertSourceEntry['status'] =
        rawStatus === 'ok' || rawStatus === 'failed' || rawStatus === 'skipped' ? rawStatus : 'unknown';

      const blocked = blockedSet.has(src.source_key);
      return {
        blocked,
        sourceKey: src.source_key,
        jurisdiction: src.jurisdiction,
        sourceName: src.source_name,
        sourceType: src.source_type,
        baseUrl: src.base_url,
        feedUrl: src.feed_url,
        active: src.active,
        fetchIntervalMinutes: src.fetch_interval_minutes,
        notes: src.notes,
        status: blocked ? 'skipped' : status,
        lastRun: heartbeat?.checked_at ?? null,
        lastAction: blocked ? NOT_COLLECTED_DETAIL : status === 'failed' ? (heartbeat?.error_message ?? heartbeat?.detail ?? null) : (heartbeat?.detail ?? null),
        alertCount: activeCountBySource.get(src.source_key) ?? 0,
        integrity: blocked ? null : toIntegrity(integrityBySource.get(src.source_key)),
      };
    });

    return NextResponse.json({ sources, fetchedAt: new Date().toISOString() });
  } catch (err) {
    const detail = errorDetail(err);
    return NextResponse.json({ error: 'Emergency alert source query failed', detail }, { status: 500 });
  }
}
