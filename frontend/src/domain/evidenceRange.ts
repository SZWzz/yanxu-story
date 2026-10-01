import type { EvidenceSelection } from '../state/documents';

/** Convert Python's code-point offsets into the UTF-16 offsets used by CodeMirror. */
export function codePointOffsetToUtf16(text: string, offset: number): number | null {
  if (!Number.isInteger(offset) || offset < 0) return null;
  let codePoints = 0;
  let utf16 = 0;
  for (const character of text) {
    if (codePoints === offset) return utf16;
    codePoints += 1;
    utf16 += character.length;
  }
  return codePoints === offset ? utf16 : null;
}

/** A source quote may be opened only while the exact text still occupies its range. */
export function locateEvidenceRange(
  text: string,
  evidence: EvidenceSelection,
): { start: number; end: number } | null {
  const start = codePointOffsetToUtf16(text, evidence.start);
  const end = codePointOffsetToUtf16(text, evidence.end);
  if (start === null || end === null || end <= start || text.slice(start, end) !== evidence.quote) {
    return null;
  }
  return { start, end };
}

export function evidenceMatchesSourceRevision(
  evidence: EvidenceSelection,
  serverFingerprint: string,
  draft: { baseFingerprint: string | null; dirty: boolean } | undefined,
): boolean {
  const expectedFingerprint = evidence.expectedFingerprint;
  if (expectedFingerprint === undefined) return true;
  if (!expectedFingerprint) return false;
  return serverFingerprint === expectedFingerprint
    && draft?.baseFingerprint === expectedFingerprint
    && !draft.dirty;
}
