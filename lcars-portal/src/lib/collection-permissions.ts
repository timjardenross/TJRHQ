// While any source is restricted to metadata (INTELLIGENCE_METADATA_ONLY_SOURCES, the collector's setting), the portal shows no stored
// feed summary from any source: text stored before a restriction would otherwise still be displayed. Titles, links and dates remain.
// Deliberately blunt: any value but empty or "none", and any similarly named variable, withholds. The portal process needs the setting.

const ENV = 'INTELLIGENCE_METADATA_ONLY_SOURCES';
const TEXT_FIELDS = ['raw_summary', 'enriched_summary', 'analysis_summary', 'summary'];

export function summariesWithheld(env: Record<string, string | undefined> = process.env): boolean {
  return Object.entries(env).some(([name, value]) => {
    if (!name.trim().toUpperCase().startsWith('INTELLIGENCE_METADATA')) return false;
    return name !== ENV || !['', 'none'].includes((value ?? '').trim().toLowerCase());
  });
}

export function withholdSummaries<T>(rows: T[] | null | undefined): T[] {
  const list = rows ?? [];
  if (!summariesWithheld()) return list;
  return list.map((row) => {
    const copy = { ...(row as Record<string, unknown>) };
    for (const field of TEXT_FIELDS) if (field in copy) copy[field] = null;
    return copy as T;
  });
}
