// Emergency Alert Hub — alert list API (migration 0174).
//
// Reads the canonical `alerts` table (intelligence/emergency_alerts.py is
// the only writer). Filters match the brief's own requirement: jurisdiction,
// alert type, severity, active/inactive state. Default view is latest
// active alerts first, per the source brief's "Product behavior" section.

import { NextRequest, NextResponse } from 'next/server';
import { createSupabaseServerClient, requireSession } from '@/lib/supabase-server';
import { errorDetail } from '@/lib/errorDetail';
import { bomProductLink } from '@/lib/alertLinks';
import { alertCurrency, blockedSources, notCollectedText } from '@/lib/alertSourceControls';

export interface EmergencyAlertEntry {
  id: string;
  sourceKey: string;
  jurisdiction: string;
  alertType: string;
  severity: string;
  headline: string;
  description: string | null;
  location: string | null;
  issuedAt: string | null;
  updatedAtSrc: string | null;
  expiry: string | null;
  status: string;
  isActive: boolean;
  canonicalUrl: string | null;
  rawText: string | null;
  latitude: number | null;
  longitude: number | null;
  lastSeenAt: string;
  emailSentAt: string | null;
  emailFailedAt: string | null;
  emailFailureReason: string | null;
  /** CAP fields as given by the source (SA CFS and VIC warnings only; null elsewhere). Not the AWS severity tier. */
  capUrgency: string | null;
  capCertainty: string | null;
  capSeverity: string | null;
  capEvent: string | null;
}

const MAX_ROWS = 500;

export async function GET(request: NextRequest) {
  const session = await requireSession();
  if (!session) {
    return NextResponse.json({ error: 'Unauthorized' }, { status: 401 });
  }

  const params = request.nextUrl.searchParams;
  const jurisdiction = params.get('jurisdiction');
  const severity = params.get('severity');
  const alertType = params.get('alertType');
  const activeOnly = params.get('activeOnly') !== 'false'; // default true

  try {
    const sb = await createSupabaseServerClient();

    let query = sb
      .from('alerts')
      .select('id, source_key, jurisdiction, alert_type, severity, headline, description, location, issued_at, updated_at_src, expiry, status, is_active, canonical_url, raw_text, latitude, longitude, last_seen_at, emergency_email_sent_at, emergency_email_failed_at, emergency_email_failure_reason, cap_urgency, cap_certainty, cap_severity, cap_event')
      .order('last_seen_at', { ascending: false })
      .limit(MAX_ROWS);

    if (activeOnly) query = query.eq('is_active', true);
    if (jurisdiction) query = query.eq('jurisdiction', jurisdiction);
    if (severity) query = query.eq('severity', severity);
    if (alertType) query = query.eq('alert_type', alertType);

    const { data, error } = await query;
    if (error) throw error;

    // An active row is only sent when it can be presented as current. Inactive rows are history and say so.
    const blocked = blockedSources();
    let notShown = 0;
    const presentable = (data ?? []).filter((row) => {
      if (!row.is_active) return true;
      const currency = alertCurrency(row, blocked);
      if (currency === 'expired' || currency === 'unverified') notShown += 1;
      return currency === 'current';
    });

    const alerts: EmergencyAlertEntry[] = presentable.map((row) => ({
      id: row.id,
      sourceKey: row.source_key,
      jurisdiction: row.jurisdiction,
      alertType: row.alert_type,
      severity: row.severity,
      headline: row.headline,
      description: row.description,
      location: row.location,
      issuedAt: row.issued_at,
      updatedAtSrc: row.updated_at_src,
      expiry: row.expiry,
      status: row.status,
      isActive: row.is_active,
      canonicalUrl: row.canonical_url ?? bomProductLink(row.source_key, row.raw_text),
      rawText: row.raw_text,
      latitude: row.latitude,
      longitude: row.longitude,
      lastSeenAt: row.last_seen_at,
      emailSentAt: row.emergency_email_sent_at,
      emailFailedAt: row.emergency_email_failed_at,
      emailFailureReason: row.emergency_email_failure_reason,
      capUrgency: row.cap_urgency ?? null,
      capCertainty: row.cap_certainty ?? null,
      capSeverity: row.cap_severity ?? null,
      capEvent: row.cap_event ?? null,
    }));

    return NextResponse.json({ alerts, notShown, notCollected: notCollectedText(blocked), fetchedAt: new Date().toISOString() });
  } catch (err) {
    const detail = errorDetail(err);
    return NextResponse.json({ error: 'Emergency alert query failed', detail }, { status: 500 });
  }
}
