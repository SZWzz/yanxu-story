export interface EvidencePresentation {
  source: string | null;
  locator: string | null;
  quote: string | null;
  display: string;
  openPath: string | null;
}

function textField(record: Record<string, unknown>, key: string): string | null {
  const value = record[key];
  return typeof value === 'string' && value.trim() ? value.trim() : null;
}

function sourcePath(source: string | null): string | null {
  if (!source || /^(?:[a-z]+:|\/\/)/i.test(source)) return null;
  return /(?:\.md|\.txt|\.markdown)$/i.test(source) || /[\\/]/.test(source)
    ? source
    : null;
}

/** Purely formats stored references; it does not resolve, validate, or invent evidence. */
export function presentEvidence(value: unknown): EvidencePresentation {
  if (typeof value === 'string') {
    const source = value.trim() || null;
    return { source, locator: null, quote: null, display: source ?? '', openPath: sourcePath(source) };
  }
  if (typeof value !== 'object' || value === null || Array.isArray(value)) {
    return { source: null, locator: null, quote: null, display: '', openPath: null };
  }
  const record = value as Record<string, unknown>;
  const source = textField(record, 'source');
  const locator = textField(record, 'locator');
  const quote = textField(record, 'quote');
  return {
    source,
    locator,
    quote,
    display: [source, locator, quote].filter((part): part is string => part !== null).join(' · '),
    openPath: sourcePath(source),
  };
}

export function presentEvidenceList(values: unknown[]): EvidencePresentation[] {
  return values.map(presentEvidence).filter((row) => Boolean(row.display));
}
