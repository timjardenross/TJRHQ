import type { ReactNode } from 'react';
import { NvdNotice } from '@/lib/nvd-attribution';

export default function BriefsLayout({ children }: { children: ReactNode }) {
  return (
    <>
      {children}
      <NvdNotice />
    </>
  );
}
