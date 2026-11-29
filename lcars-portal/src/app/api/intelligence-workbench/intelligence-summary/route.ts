import { NextRequest, NextResponse } from 'next/server';
import { shortened, sourceLabel } from '@/lib/nvd-attribution';
import { createSupabaseServerClient, requireSession } from '@/lib/supabase-server';
import { withholdSummaries } from '@/lib/collection-permissions';

async function getIntelligenceSummary(sb: any, days: number, includeSuppressed: boolean) {
  const since = new Date(Date.now() - days * 86_400_000).toISOString();

  let query = sb
    .from('intelligence_events')
    .select('event_id, raw_title, raw_summary, canonical_url, sector, risk_rating, published_at, criticality_score, rank_score, collected_at, source_id, osint_confidence_level, intelligence_source_registry(source_name, reliability_tier, reliability_score)')
    .gte('collected_at', since)
    // Top-N rather than an absolute rank_score cutoff — see threat-assessment/
    // route.ts for why: the corrected SRS scoring means today's realistic
    // ceiling is well under the fixed >=50 this used to require.
    .order('rank_score', { ascending: false })
    // 50 was too small a pool: a single prolific source (e.g. Cloudflare
    // Status template entries) can fill most of it, leaving too few
    // candidates left over for MEDIUM/LOW once HIGH-tier noise is removed.
    .limit(150);

  if (!includeSuppressed) query = query.eq('suppressed', false);
  query = query.neq('signal_status', 'DUPLICATE');

  const { data: signals, error: signalsErr } = await query;
  if (signalsErr) throw new Error(`Failed to fetch signals: ${signalsErr.message}`);

  const signalList: any[] = withholdSummaries(signals as any[] | null).map((s: any) => ({
    event_id: s.event_id,
    raw_title: s.raw_title,
    summary: s.raw_summary ? shortened(s.intelligence_source_registry?.source_name, s.raw_summary, 220) : null,
    canonical_url: s.canonical_url,
    sector: s.sector,
    risk_rating: s.risk_rating,
    published_at: s.published_at,
    criticality_score: s.criticality_score,
    confidence_level: (s.osint_confidence_level || 'UNKNOWN').toLowerCase(),
    source_name: sourceLabel(s.intelligence_source_registry?.source_name || 'Unknown'),
    rank_score: s.rank_score,
  }));

  return {
    domain: 'intelligence-summary',
    high: signalList.filter((s: any) => s.confidence_level === 'high').slice(0, 15),
    medium: signalList.filter((s: any) => s.confidence_level === 'medium').slice(0, 15),
    // LOW is ~90% of daily volume (corroboration-gated promotion keeps most
    // signals here) — an 8-item cap made the dashboard look unchanged
    // day-to-day even with hundreds of new rows landing underneath.
    low: signalList.filter((s: any) => s.confidence_level === 'low').slice(0, 25),
    unknowns: [
      { title: 'Internal network security', impact: 'Blind to internal compromise', need: 'SIEM integration' },
      { title: 'Supply chain threats', impact: 'Third-party compromise', need: 'Vendor monitoring' },
      { title: 'Zero-day activity', impact: 'Unpatched vulnerabilities in use', need: 'EDR, threat hunting' },
    ],
  };
}

export async function GET(req: NextRequest) {
  const session = await requireSession();
  if (!session) {
    return NextResponse.json({ error: 'Unauthorized' }, { status: 401 });
  }

  const days = Number(req.nextUrl.searchParams.get('days')) || 7;
  const includeSuppressed = req.nextUrl.searchParams.get('suppressed') === 'true';

  try {
    const sb = await createSupabaseServerClient();
    return NextResponse.json(await getIntelligenceSummary(sb, days, includeSuppressed));
  } catch (err) {
    console.error('[intelligence-summary] read failed:', err);
    return NextResponse.json(
      { error: 'summary_read_failed', detail: err instanceof Error ? err.message : 'Unknown error' },
      { status: 500 },
    );
  }
}
