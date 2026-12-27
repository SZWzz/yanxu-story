/** Typed client for `GET /api/license`（本机授权状态，不含签名）。 */

export type LicenseState = 'none' | 'active' | 'invalid';

export interface LicenseStatus {
  state: LicenseState;
  plan: string;
  license_id: string;
  holder: string;
  features: string[];
  verified: boolean;
  /** 只对 `invalid` 有意义：bad_json / bad_schema / signature / no_public_key / … */
  reason: string;
}

function isStatus(value: unknown): value is LicenseStatus {
  if (!value || typeof value !== 'object') return false;
  const body = value as Partial<LicenseStatus>;
  return (
    (body.state === 'none' || body.state === 'active' || body.state === 'invalid') &&
    Array.isArray(body.features) &&
    body.features.every((item) => typeof item === 'string')
  );
}

/**
 * 读不到就抛：调用方必须把"读取失败"和"免费档"分开显示，不能把 500 静默成没授权。
 */
export async function fetchLicense(signal?: AbortSignal): Promise<LicenseStatus> {
  const response = await fetch('/api/license', {
    credentials: 'same-origin',
    headers: { accept: 'application/json' },
    signal,
  });
  if (!response.ok) throw new Error(`http ${response.status}`);
  const body: unknown = await response.json().catch(() => null);
  if (!isStatus(body)) throw new Error('malformed license payload');
  return {
    state: body.state,
    plan: typeof body.plan === 'string' ? body.plan : '',
    license_id: typeof body.license_id === 'string' ? body.license_id : '',
    holder: typeof body.holder === 'string' ? body.holder : '',
    features: body.features,
    verified: body.verified === true,
    reason: typeof body.reason === 'string' ? body.reason : '',
  };
}

export async function importLicenseFile(file: File): Promise<LicenseStatus> {
  const form = new FormData();
  form.append('file', file);
  const response = await fetch('/api/license/import', {
    method: 'POST',
    credentials: 'same-origin',
    headers: { accept: 'application/json' },
    body: form,
  });
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = body && typeof body === 'object' && 'detail' in body ? String((body as { detail?: unknown }).detail ?? '') : '';
    throw new Error(detail || `http ${response.status}`);
  }
  if (!isStatus(body)) throw new Error('malformed license payload');
  return {
    state: body.state,
    plan: typeof body.plan === 'string' ? body.plan : '',
    license_id: typeof body.license_id === 'string' ? body.license_id : '',
    holder: typeof body.holder === 'string' ? body.holder : '',
    features: body.features,
    verified: body.verified === true,
    reason: typeof body.reason === 'string' ? body.reason : '',
  };
}
