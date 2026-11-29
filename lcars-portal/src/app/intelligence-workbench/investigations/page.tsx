import { redirect } from 'next/navigation';
import { requireSession } from '@/lib/supabase-server';
import { readDetail } from '@/lib/investigation-detail';

export const dynamic = 'force-dynamic';

export default async function InvestigationsPage() {
  if (!(await requireSession())) redirect('/login');
  const detail = await readDetail();
  return (
    <main className="mx-auto max-w-3xl p-4">
      <h1 className="text-xl font-semibold">Investigations</h1>
      {detail ? (
        <>
          <p className="mt-1 text-sm">As written with the brief of {detail.date}.</p>
          <div className="mt-4 whitespace-pre-wrap break-words text-sm">{detail.lines.join('\n')}</div>
        </>
      ) : (
        <p className="mt-4 text-sm">No current detail is available. This is not a finding of low risk.</p>
      )}
    </main>
  );
}
