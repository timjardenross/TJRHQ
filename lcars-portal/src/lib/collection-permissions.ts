// The portal shows stored feed summaries ONLY when INTELLIGENCE_METADATA_ONLY_SOURCES (the collector's setting) says "none" outright.
// Unset, empty, a restriction, an unreadable value or a similarly named variable all withhold them: text stored before a restriction
// would otherwise still be displayed. Titles, links and dates remain. The portal process must therefore be given the setting.

const ENV = 'INTELLIGENCE_METADATA_ONLY_SOURCES';
const TEXT_FIELDS = ['raw_summary', 'enriched_summary', 'analysis_summary', 'summary'];

export function summariesWithheld(env: Record<string, string | undefined> = process.env): boolean {
  const misspelled = Object.keys(env).some((name) => name !== ENV && name.trim().toUpperCase().startsWith('INTELLIGENCE_METADATA'));
  return misspelled || (env[ENV] ?? '').trim().toLowerCase() !== 'none';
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
