// Leaves stored rows of sources without permission out of what the portal reads, using the collector's own setting,
// INTELLIGENCE_METADATA_ONLY_SOURCES (see intelligence/collection_permissions.py): an entry (source name or id) excludes the source
// unless its mode is "full" or "metadata+ai". Applied to every GET/HEAD of events and content signals, so lists and counts agree.
// Unset, empty or "none": nothing changes. A setting that cannot be trusted, or a registry that cannot be read, excludes every row.

const ENV = 'INTELLIGENCE_METADATA_ONLY_SOURCES';
const AI_MODE = 'metadata+ai';
const GUARDED = /\/rest\/v1\/(intelligence_events|content_signals)$/;
const CACHE_MS = 60_000;

// Under any restriction only registered, permitted sources are read: a row whose source cannot be identified is left out.
export type Exclusion = null | { all: true } | { all: false; ids: string[]; names: string[] };
export type RegistryRow = { source_id: string; source_name: string };
type Env = Record<string, string | undefined>;

const norm = (value: unknown): string => String(value ?? '').split(/\s+/).filter(Boolean).join(' ').toLowerCase();

/** Entry -> mode, and whether the setting itself can be trusted. */
export function parseSetting(env: Env): { entries: Map<string, string>; trusted: boolean } {
  const entries = new Map<string, string>();
  let trusted = !Object.keys(env).some((name) => name !== ENV && name.trim().toUpperCase().startsWith('INTELLIGENCE_METADATA'));
  for (const part of (env[ENV] ?? '').split(',')) {
    const at = part.indexOf('=');
    const name = norm(at < 0 ? part : part.slice(0, at));
    if (!name || name === 'none') continue;
    const given = at < 0 ? '' : norm(part.slice(at + 1));
    const mode = given === 'full' || given === AI_MODE ? given : 'metadata';
    if (entries.has(name) && entries.get(name) !== mode) trusted = false;
    entries.set(name, mode);
  }
  return { entries, trusted };
}

export function restrictionSet(env: Env): boolean {
  const { entries, trusted } = parseSetting(env);
  return !trusted || [...entries.values()].some((mode) => mode !== 'full');
}

export function exclusionFrom(env: Env, registry: RegistryRow[] | null): Exclusion {
  if (!restrictionSet(env)) return null;
  const { entries, trusted } = parseSetting(env);
  if (!trusted || !registry) return { all: true };
  const known = new Set(registry.flatMap((row) => [norm(row.source_id), norm(row.source_name)]));
  if ([...entries.keys()].some((entry) => !known.has(entry))) return { all: true };
  const barred = (row: RegistryRow) => [norm(row.source_id), norm(row.source_name)].some((key) => entries.get(key) === 'metadata');
  const permitted = registry.filter((row) => !barred(row));
  // content signals carry a name only, and registry names are not unique: a name shared with any barred source is withheld
  const barredNames = new Set(registry.filter(barred).map((row) => norm(row.source_name)));
  const names = permitted.map((row) => row.source_name).filter((name) => !barredNames.has(norm(name)));
  return { all: false, ids: permitted.map((row) => row.source_id), names: [...new Set(names)] };
}

/** The same request, narrowed. PostgREST combines repeated filters with AND, so a caller's own filters still apply. */
export function narrow(url: URL, exclusion: Exclusion): URL {
  const table = GUARDED.exec(url.pathname)?.[1];
  if (!table || !exclusion) return url;
  const out = new URL(url.toString());
  if (exclusion.all || !(table === 'intelligence_events' ? exclusion.ids : exclusion.names).length) {
    out.searchParams.append('event_id', 'is.null');
  } else if (table === 'intelligence_events') {
    out.searchParams.append('source_id', `in.(${exclusion.ids.join(',')})`);
  } else {
    const quoted = exclusion.names.map((n) => `"${n.replace(/\\/g, '\\\\').replace(/"/g, '\\"')}"`);
    out.searchParams.append('source_name', `in.(${quoted.join(',')})`);
  }
  return out;
}

async function readRegistry(origin: string, headers: Headers, base: typeof fetch): Promise<RegistryRow[] | null> {
  try {
    const own = new Headers();
    for (const name of ['apikey', 'authorization']) {
      const value = headers.get(name);
      if (value) own.set(name, value);
    }
    const reply = await base(`${origin}/rest/v1/intelligence_source_registry?select=source_id,source_name`, { headers: own, cache: 'no-store' });
    const rows = reply.ok ? await reply.json() : null;
    return Array.isArray(rows) && rows.length ? (rows as RegistryRow[]) : null;
  } catch {
    return null;
  }
}

function narrowingFetch(resolve: (url: URL, headers: Headers) => Promise<Exclusion>, base: typeof fetch): typeof fetch {
  return async (input, init) => {
    const raw = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url;
    const method = (init?.method ?? (input instanceof Request ? input.method : 'GET')).toUpperCase();
    if (method !== 'GET' && method !== 'HEAD') return base(input, init);
    let url: URL;
    try {
      url = new URL(raw);
    } catch {
      return base(input, init);
    }
    if (!GUARDED.test(url.pathname)) return base(input, init);
    const headers = new Headers(init?.headers ?? (input instanceof Request ? input.headers : undefined));
    const exclusion = await resolve(url, headers);
    if (!exclusion) return base(input, init);
    return base(narrow(url, exclusion).toString(), { ...init, method, headers });
  };
}

/** For server clients: the setting is read from this process. */
export function serverExclusionFetch(env: Env = process.env, base: typeof fetch = (...args) => fetch(...args)): typeof fetch {
  let cached: { at: number; key: string; value: Exclusion } | null = null;
  return narrowingFetch(async (url, headers) => {
    if (!restrictionSet(env)) return null;
    const key = `${env[ENV] ?? ''}|${url.origin}`;
    if (cached && cached.key === key && Date.now() - cached.at < CACHE_MS) return cached.value;
    const registry = await readRegistry(url.origin, headers, base);
    const value = exclusionFrom(env, registry);
    if (registry) cached = { at: Date.now(), key, value };              // a failed read is not remembered
    return value;
  }, base);
}

/** For browser clients, which cannot see the setting: the portal server says what to leave out. No answer excludes everything. */
export function browserExclusionFetch(base: typeof fetch = (...args) => fetch(...args)): typeof fetch {
  let cached: { at: number; value: Exclusion } | null = null;
  return narrowingFetch(async () => {
    if (cached && Date.now() - cached.at < CACHE_MS) return cached.value;
    try {
      const reply = await base('/api/collection-exclusions', { cache: 'no-store' });
      if (!reply.ok) return { all: true };
      const value = ((await reply.json()) as { exclusion: Exclusion }).exclusion;
      if (value === undefined) return { all: true };
      cached = { at: Date.now(), value };
      return value;
    } catch {
      return { all: true };
    }
  }, base);
}
