// What browser reads must leave out (see lib/collection-exclusion.ts). Source ids and names only; signed-in session required.
import { NextResponse } from 'next/server';
import { createSupabaseServerClient, requireSession } from '@/lib/supabase-server';
import { exclusionFrom, restrictionSet, type RegistryRow } from '@/lib/collection-exclusion';

export const dynamic = 'force-dynamic';

export async function GET() {
  if (!(await requireSession())) return NextResponse.json({ error: 'unauthorised' }, { status: 401 });
  if (!restrictionSet(process.env)) return NextResponse.json({ exclusion: null });
  const sb = await createSupabaseServerClient();
  const { data, error } = await sb.from('intelligence_source_registry').select('source_id, source_name');
  const registry = !error && data?.length ? (data as RegistryRow[]) : null;
  return NextResponse.json({ exclusion: exclusionFrom(process.env, registry) });
}
