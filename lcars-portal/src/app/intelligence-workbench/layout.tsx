import type { ReactNode } from 'react';
import { NvdNotice } from '@/lib/nvd-attribution';

export default function IntelligenceWorkbenchLayout({ children }: { children: ReactNode }) {
  return (
    <>
      {children}
      <NvdNotice />
    </>
  );
}
