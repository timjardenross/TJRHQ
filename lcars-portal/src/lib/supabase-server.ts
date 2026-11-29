'use server';

import { createServerClient } from '@supabase/ssr';
import { cookies } from 'next/headers';
import { getSupabasePublishableKey } from '@/lib/supabase-public-key';
import { serverExclusionFetch } from '@/lib/collection-exclusion';

export async function createSupabaseServerClient() {
  const cookieStore = await cookies();
  return createServerClient(
    process.env.NEXT_PUBLIC_SUPABASE_URL!,
    getSupabasePublishableKey()!,
    {
      global: { fetch: serverExclusionFetch() },
      cookies: {
        getAll() {
          return cookieStore.getAll();
        },
        setAll(cookiesToSet) {
          try {
            cookiesToSet.forEach(({ name, value, options }) =>
              cookieStore.set(name, value, options)
            );
          } catch {}
        },
      },
    }
  );
}

/** Real Captain session or null. Single-tenant app - any authenticated
 * session is the Captain - but a route with no session check at all is
 * reachable by anyone (WORKBENCH-REVIEW.md, 2026-07-18: found on 9 routes
 * that either mutated state, ran an expensive LLM/subprocess call, or read
 * Captain-only content with no gate beyond middleware.ts's page-level
 * redirect, which a direct API hit bypasses entirely). */
export async function requireSession() {
  const supabase = await createSupabaseServerClient();
  const { data: { user } } = await supabase.auth.getUser();
  if (!user) return null;
  const { data: { session } } = await supabase.auth.getSession();
  return session;
}

/** Server-validated Supabase user. getUser() verifies the access token with Supabase, so the
 * returned id is authoritative. Returns null when signed out or the token is rejected. */
export async function requireValidatedUser(): Promise<{ id: string } | null> {
  const supabase = await createSupabaseServerClient();
  const { data: { user }, error } = await supabase.auth.getUser();
  if (error || !user) return null;
  return user;
}
