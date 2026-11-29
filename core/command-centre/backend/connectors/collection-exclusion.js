/**
 * Leaves stored rows of sources without permission out, using the collector's own setting
 * INTELLIGENCE_METADATA_ONLY_SOURCES (see intelligence/collection_permissions.py): an entry (source name or id)
 * excludes the source unless its mode is "full" or "metadata+ai". Unset, empty or "none": nothing changes.
 * A setting that cannot be trusted, or a registry that cannot be read, excludes every row.
 */
const ENV = 'INTELLIGENCE_METADATA_ONLY_SOURCES';

const norm = (value) => String(value ?? '').split(/\s+/).filter(Boolean).join(' ').toLowerCase();

function parseSetting(env) {
  const entries = new Map();
  let trusted = !Object.keys(env).some((name) => name !== ENV && name.trim().toUpperCase().startsWith('INTELLIGENCE_METADATA'));
  for (const part of String(env[ENV] || '').split(',')) {
    const at = part.indexOf('=');
    const name = norm(at < 0 ? part : part.slice(0, at));
    if (!name || name === 'none') continue;
    const given = at < 0 ? '' : norm(part.slice(at + 1));
    const mode = given === 'full' || given === 'metadata+ai' ? given : 'metadata';
    if (entries.has(name) && entries.get(name) !== mode) trusted = false;
    entries.set(name, mode);
  }
  return { entries, trusted };
}

async function permittedRows(rows, readRegistry, env = process.env) {
  const { entries, trusted } = parseSetting(env);
  if (trusted && ![...entries.values()].some((mode) => mode !== 'full')) return rows;
  if (!trusted) return [];
  let registry;
  try {
    registry = await readRegistry();
  } catch {
    return [];
  }
  if (!Array.isArray(registry) || !registry.length) return [];
  const keys = (row) => [norm(row.source_id), norm(row.source_name)];
  const known = new Set(registry.flatMap(keys));
  if ([...entries.keys()].some((entry) => !known.has(entry))) return [];
  const barred = new Set(registry.filter((row) => keys(row).some((key) => entries.get(key) === 'metadata')).map((row) => row.source_id));
  const registered = new Set(registry.map((row) => row.source_id));
  return rows.filter((row) => registered.has(row.source_id) && !barred.has(row.source_id));
}

module.exports = { permittedRows };
