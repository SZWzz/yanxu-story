/** `GET /api/licenses`：随包分发的第三方许可全文列表。 */

export interface LicenseNotice {
  name: string;
  bytes: number;
}

function isNotice(value: unknown): value is LicenseNotice {
  if (!value || typeof value !== 'object') return false;
  const row = value as Partial<LicenseNotice>;
  return typeof row.name === 'string' && typeof row.bytes === 'number';
}

export async function fetchLicenseNotices(signal?: AbortSignal): Promise<LicenseNotice[]> {
  const response = await fetch('/api/licenses', {
    credentials: 'same-origin',
    headers: { accept: 'application/json' },
    signal,
  });
  if (!response.ok) throw new Error(`http ${response.status}`);
  const body: unknown = await response.json().catch(() => null);
  const rows = (body as { licenses?: unknown } | null)?.licenses;
  if (!Array.isArray(rows)) throw new Error('malformed licenses payload');
  return rows.filter(isNotice);
}

export async function fetchLicenseText(name: string, signal?: AbortSignal): Promise<string> {
  const response = await fetch(`/api/licenses/${encodeURIComponent(name)}`, {
    credentials: 'same-origin',
    headers: { accept: 'text/plain' },
    signal,
  });
  if (!response.ok) throw new Error(`http ${response.status}`);
  return response.text();
}
