// The portal's copy of intelligence/alert_source_controls.py: which official sources are not collected, and when a
// stored is_active alert may be presented as current. tests/test_alert_currency.py keeps the lists and the limit
// equal to the backend's. The environment override is read server side only; the browser gets the API's answer.

export const KNOWN_ALERT_SOURCES = [
  'act_esa', 'bom_act', 'bom_nsw', 'bom_nt', 'bom_qld', 'bom_sa', 'bom_tas', 'bom_vic', 'bom_wa',
  'nsw_rfs', 'nt_securent', 'qld_fire', 'sa_cfs', 'tas_fire', 'vic_emergency', 'wa_dfes',
];

export const DEFAULT_BLOCKED_SOURCES = [
  'bom_act', 'bom_nsw', 'bom_nt', 'bom_qld', 'bom_sa', 'bom_tas', 'bom_vic', 'bom_wa', 'sa_cfs', 'wa_dfes',
];

/** Collection runs every 15 minutes; three missed runs and a stored alert can no longer be vouched for. */
export const ALERT_STALE_AFTER_MINUTES = 45;
/** A last-seen time further ahead than this was not observed by our clock and proves nothing. */
export const ALERT_CLOCK_SKEW_MINUTES = 5;

// alert_sources.source_key -> domain_registry.domain_key (migration 0174).
export const SOURCE_DOMAIN_KEYS: Record<string, string> = {
  nsw_rfs: 'emergency_alert_nsw_rfs',
  vic_emergency: 'emergency_alert_vic',
  qld_fire: 'emergency_alert_qld',
  sa_cfs: 'emergency_alert_sa',
  act_esa: 'emergency_alert_act',
  wa_dfes: 'emergency_alert_wa',
  tas_fire: 'emergency_alert_tas',
  nt_securent: 'emergency_alert_nt',
  bom_nsw: 'emergency_alert_bom_nsw',
  bom_nt: 'emergency_alert_bom_nt',
  bom_qld: 'emergency_alert_bom_qld',
  bom_sa: 'emergency_alert_bom_sa',
  bom_tas: 'emergency_alert_bom_tas',
  bom_vic: 'emergency_alert_bom_vic',
  bom_wa: 'emergency_alert_bom_wa',
  bom_act: 'emergency_alert_bom_act',
};

export const NOT_COLLECTED_DETAIL =
  'Not collected: this publisher does not permit automated collection. Nothing here says whether its warnings are current or over - use the official warning services.';

export function blockedSources(value: string | undefined = process.env.EMERGENCY_ALERTS_BLOCKED_SOURCES): Set<string> {
  const raw = (value ?? '').trim().toLowerCase();
  if (!raw) return new Set(DEFAULT_BLOCKED_SOURCES);
  if (raw === 'none') return new Set();
  const keys = raw.split(',').map((k) => k.trim()).filter(Boolean);
  const unknown = keys.filter((k) => !KNOWN_ALERT_SOURCES.includes(k));
  if (unknown.length > 0 || keys.length === 0) {
    console.error('EMERGENCY_ALERTS_BLOCKED_SOURCES has unknown source key(s) - keeping the default list blocked:', unknown.join(', ') || raw);
    return new Set([...DEFAULT_BLOCKED_SOURCES, ...keys.filter((k) => KNOWN_ALERT_SOURCES.includes(k))]);
  }
  return new Set(keys);
}

export function futureLimitMs(now: number = Date.now()): number {
  return now + ALERT_CLOCK_SKEW_MINUTES * 60_000;
}

export type AlertCurrency = 'current' | 'blocked' | 'expired' | 'unverified';

export function staleCutoffMs(now: number = Date.now()): number {
  return now - ALERT_STALE_AFTER_MINUTES * 60_000;
}

export function alertCurrency(
  row: { source_key?: unknown; last_seen_at?: unknown; expiry?: unknown },
  blocked: Set<string>,
  now: number = Date.now(),
): AlertCurrency {
  if (typeof row.source_key === 'string' && blocked.has(row.source_key)) return 'blocked';
  if (typeof row.source_key !== 'string' || !KNOWN_ALERT_SOURCES.includes(row.source_key)) return 'unverified';
  if (row.expiry) {
    const expiry = Date.parse(String(row.expiry));
    if (Number.isNaN(expiry)) return 'unverified';
    if (expiry <= now) return 'expired';
  }
  const seen = Date.parse(String(row.last_seen_at));
  return seen >= staleCutoffMs(now) && seen <= futureLimitMs(now) ? 'current' : 'unverified';
}

export function notCollectedText(blocked: Set<string>): string | null {
  if (blocked.size === 0) return null;
  const keys = [...blocked];
  const bom = keys.filter((k) => k.startsWith('bom_')).map((k) => k.slice(4).toUpperCase()).sort();
  const names = [
    ...(bom.length ? [`BOM weather warnings (${bom.join(', ')})`] : []),
    ...keys.filter((k) => !k.startsWith('bom_')).map((k) => k.replace(/_/g, ' ').toUpperCase()).sort(),
  ];
  return `Not collected: ${names.join(', ')}. This is not an all-clear for them: check the official warning services.`;
}

export function unverifiedText(count: number): string | null {
  if (!count) return null;
  const noun = count === 1 ? 'alert is' : 'alerts are';
  return `${count} stored ${noun} past expiry or not recently verified and not shown as current. This is not an all-clear: check the official warning services.`;
}
