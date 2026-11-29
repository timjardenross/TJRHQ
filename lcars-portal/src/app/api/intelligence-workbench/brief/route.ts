// Phase B — single brief detail (Screens 2/3/4). Read-only.
// GET /api/intelligence-workbench/brief?id=<brief_id>
// Returns the brief, its linked signals (real Phase A columns incl. score_breakdown),
// and the audit timeline (audit_events where details.record_id = brief_id).

import { NextRequest, NextResponse } from 'next/server';
import { createSupabaseServerClient, requireSession } from '@/lib/supabase-server';
import { withholdSummaries } from '@/lib/collection-permissions';

export async function GET(req: NextRequest) {
  const session = await requireSession();
  if (!session) {
    return NextResponse.json({ error: 'Unauthorized' }, { status: 401 });
  }
  const id = req.nextUrl.searchParams.get('id');
  if (!id) return NextResponse.json({ error: 'missing id' }, { status: 400 });

  try {
    const sb = await createSupabaseServerClient();

    const { data: briefRows } = await sb
      .from('intelligence_briefs')
      .select(
        // HQ V1 Integration QA §7 fix: sources_failed/sources_stale were
        // computed by brief_generator.py but never selected here — the one
        // screen with a human approval gate had no coverage/freshness
        // signal at all for the reviewer approving/publishing this brief.
        'brief_id,generated_at,period_start,period_end,overall_risk,approval_status,approval_audit,executive_snapshot,bottom_line,emerging_themes,forward_watch,signal_ids,published_at,sources_checked,sources_available,sources_failed,sources_stale',
      )
      .eq('brief_id', id)
      .limit(1);
    const brief = briefRows?.[0] ?? null;
    if (!brief) return NextResponse.json({ brief: null, signals: [], audit: [] });

    // 2026-07-18: expanded to include canonical_url/published_at/collected_at
    // and the OR-specific classification columns (operational_relevance,
    // customer_impact, banking_relevance, cps230_relevance, dependency_risk,
    // confidence, event_type) — these existed on intelligence_events but were
    // never selected here, so the signal detail view had nothing to show
    // beyond title/sector/geography/score even though the data was there.
    const SIGNAL_COLUMNS =
      'event_id,raw_title,raw_summary,sector,geography,risk_rating,rank_score,source_tier,' +
      'score_breakdown,confidence_level,cluster_similarity,analysis_summary,signal_status,' +
      'canonical_url,published_at,collected_at,event_type,operational_relevance,customer_impact,' +
      'banking_relevance,cps230_relevance,dependency_risk,confidence';

    const ids: string[] = brief.signal_ids ?? [];
    let signals: unknown[] = [];
    if (ids.length) {
      const { data } = await sb
        .from('intelligence_events')
        .select(SIGNAL_COLUMNS)
        .in('event_id', ids)
        .not('raw_title', 'ilike', 'CVE-%')
        .order('rank_score', { ascending: false });
      signals = withholdSummaries<unknown>(data);
    } else {
      const { data } = await sb
        .from('intelligence_events')
        .select(SIGNAL_COLUMNS)
        .eq('brief_id', id)
        .not('raw_title', 'ilike', 'CVE-%')
        .order('rank_score', { ascending: false })
        .limit(20);
      signals = withholdSummaries<unknown>(data);
    }

    const { data: audit } = await sb
      .from('audit_events')
      .select('id,category,actor,action,outcome,details,created_at')
      .eq('details->>record_id', id)
      .order('created_at', { ascending: true })
      .limit(50);

    return NextResponse.json({ brief, signals, audit: audit ?? [] });
  } catch (err) {
    console.error('[intelligence-workbench/brief] read failed:', err);
    return NextResponse.json(
      { error: 'brief_read_failed' },
      { status: 500 },
    );
  }
}
