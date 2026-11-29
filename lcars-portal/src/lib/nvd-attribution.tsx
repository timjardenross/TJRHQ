// NVD API terms: the notice appears wherever NVD-derived items are presented; a shortened NVD description is marked as shortened and the
// source is named as the CVE record retrieved via NVD, so our cut is not read as NVD's wording.

export const NVD_NOTICE = 'This product uses the NVD API but is not endorsed or certified by the NVD.';
export const NVD_RECORD_LABEL = 'CVE record retrieved via NVD';

export const isNvd = (sourceName: string | null | undefined): boolean => /\bnvd\b|\bnist cve\b/i.test(sourceName ?? '');

export const sourceLabel = (sourceName: string): string => (isNvd(sourceName) ? NVD_RECORD_LABEL : sourceName);

export function shortened(sourceName: string | null | undefined, text: string, limit: number): string {
  if (text.length <= limit) return text;
  return isNvd(sourceName) ? `${text.slice(0, limit).trimEnd()} … [truncated]` : text.slice(0, limit);
}

export function NvdNotice() {
  return <p className="px-4 py-3 text-xs text-wb-ink2">{NVD_NOTICE}</p>;
}
