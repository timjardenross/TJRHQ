// NVD API terms: the notice appears wherever NVD-derived items are presented; a shortened NVD description is marked as shortened and the
// source is named as the CVE record retrieved via NVD, so our cut is not read as NVD's wording.

export const NVD_NOTICE = 'This product uses the NVD API but is not endorsed or certified by the NVD.';
export const NVD_RECORD_LABEL = 'CVE record retrieved via NVD';

// CVE Terms of Use (cve.org, read 29 Nov 2026): copies reproduce MITRE's copyright designation and this licence.
export const CVE_LICENCE = "MITRE hereby grants you a perpetual, worldwide, non-exclusive, no-charge, royalty-free, irrevocable copyright license to reproduce, prepare derivative works of, publicly display, publicly perform, sublicense, and distribute Common Vulnerabilities and Exposures (CVE\u2122). Any copy you make for such purposes is authorized provided that you reproduce MITRE's copyright designation and this license in any such copy.";
export const cveCopyright = (year: number = new Date().getFullYear()): string => `Copyright \u00a9 1999-${year}, The MITRE Corporation. CVE is a trademark of The MITRE Corporation.`;

export const isNvd = (sourceName: string | null | undefined): boolean => /\bnvd\b|\bnist cve\b/i.test(sourceName ?? '');

export const sourceLabel = (sourceName: string): string => (isNvd(sourceName) ? NVD_RECORD_LABEL : sourceName);

export function shortened(sourceName: string | null | undefined, text: string, limit: number): string {
  if (text.length <= limit) return text;
  return isNvd(sourceName) ? `${text.slice(0, limit).trimEnd()} … [truncated]` : text.slice(0, limit);
}

export function NvdNotice() {
  return (
    <div className="px-4 py-3 text-xs text-wb-ink2">
      <p>{NVD_NOTICE}</p>
      <p>{cveCopyright()} {CVE_LICENCE}</p>
    </div>
  );
}
