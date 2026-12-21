/**
 * Typed client for project Skill management in Settings.
 *
 * The settings page is author-facing: it lists project and built-in Skills,
 * views SKILL.md, and previews/applies create/update/delete through the same
 * SkillRuntime contract the Agent tool uses. It never grants tool authority.
 */

export type SkillSource = 'project' | 'builtin' | string;

export interface SkillDescriptor {
  name: string;
  description: string;
  path: string;
  source: SkillSource;
  license?: string | null;
  compatibility?: string | null;
  version?: string | null;
  metadata?: Record<string, unknown>;
  allowed_tools?: string[];
  platforms?: string[];
  requires_tools?: string[];
  category?: string;
  category_description?: string;
  when_to_use?: string[];
  avoid_when?: string[];
  fingerprint: string;
}

export interface SkillSkipped {
  name: string;
  path: string;
  source: SkillSource;
  reason: string;
  error?: string;
}

export interface SkillAudit {
  stale: { name: string; source: SkillSource; age_days: number }[];
  stale_after_days: number;
  count: number;
}

export interface SkillCatalog {
  project_id: string;
  skills: SkillDescriptor[];
  skipped: SkillSkipped[];
  count: number;
  audit: SkillAudit;
  fingerprint: string;
}

export interface SkillView {
  project_id: string;
  name: string;
  description: string;
  path: string;
  skill_path: string;
  source: SkillSource;
  fingerprint: string;
  content: string;
  kind: string;
  metadata?: SkillDescriptor;
  missing_required_tools?: string[] | null;
  required_tool_availability?: string;
}

export interface SkillClassification {
  category: string;
  category_description: string;
  when_to_use: string[];
  avoid_when: string[];
  allowed_tools?: string[];
  requires_tools?: string[];
}

export interface SkillManagePayload {
  action: 'create' | 'update' | 'delete';
  name: string;
  content?: string;
  expected_hash?: string | null;
  reason?: string;
  category?: string;
  category_description?: string;
  when_to_use?: string[];
  avoid_when?: string[];
  allowed_tools?: string[];
  requires_tools?: string[];
}

export interface SkillManagePreview {
  project_id: string;
  operation: string;
  summary: string;
  target: string;
  skill_name: string;
  action: string;
  risk: string;
  before_hash: string | null;
  after_hash: string | null;
  diff: string;
  reason: string;
  reversible: boolean;
  classification?: SkillClassification;
}

export interface SkillManageResult extends SkillManagePreview {
  status: string;
  trash_path?: string;
}

export interface SkillArchiveUpload {
  project_id: string;
  archive_id: string;
  filename: string;
  sha256: string;
  size_bytes: number;
}

export interface SkillInstallPreview {
  project_id: string;
  operation: string;
  summary: string;
  target: string;
  skill_name: string;
  description: string;
  classification: SkillClassification;
  archive_id: string;
  archive_hash: string;
  file_count: number;
  files: { path: string; size_bytes: number; sha256: string }[];
  source_declarations?: { allowed_tools?: string[]; requires_tools?: string[] };
  tool_summary?: { allowed_tools?: string[]; requires_tools?: string[]; high_risk_tools?: string[]; note?: string };
  risk: string;
  before_hash: string | null;
  after_hash: string | null;
  diff: string;
  reversible: boolean;
}

export interface SkillInstallResult extends SkillInstallPreview {
  status: string;
}

export interface SkillInstallPayload {
  archive_id: string;
  sha256: string;
  category?: string;
  category_description?: string;
  when_to_use?: string[];
  avoid_when?: string[];
  allowed_tools?: string[];
  requires_tools?: string[];
}

export type SkillResult<T> =
  | ({ kind: 'ok' } & T)
  | { kind: 'unauthorized' }
  | { kind: 'failed'; detail: string };

function query(projectId: string): string {
  return `project_id=${encodeURIComponent(projectId)}`;
}

function detailOf(body: unknown): string {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === 'string') return detail;
  if (detail && typeof detail === 'object') {
    const message = (detail as { message?: unknown }).message;
    if (typeof message === 'string') return message;
  }
  return '请求失败';
}

async function request<T>(
  method: string,
  url: string,
  body?: unknown,
): Promise<{ kind: 'ok'; value: T } | { kind: 'unauthorized' } | { kind: 'failed'; detail: string }> {
  try {
    const response = await fetch(url, {
      method,
      credentials: 'same-origin',
      headers: body === undefined ? undefined : { 'content-type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
    const payload: unknown = await response.json().catch(() => null);
    if (!response.ok) return { kind: 'failed', detail: detailOf(payload) };
    return { kind: 'ok', value: payload as T };
  } catch {
    return { kind: 'failed', detail: 'network' };
  }
}

function isDescriptor(value: unknown): value is SkillDescriptor {
  if (!value || typeof value !== 'object') return false;
  const row = value as Record<string, unknown>;
  return (
    typeof row.name === 'string' &&
    typeof row.description === 'string' &&
    typeof row.path === 'string' &&
    typeof row.source === 'string' &&
    typeof row.fingerprint === 'string' &&
    /^[0-9a-f]{64}$/.test(row.fingerprint)
  );
}

export async function fetchSettingsSkills(projectId: string): Promise<SkillResult<{ catalog: SkillCatalog }>> {
  const result = await request<SkillCatalog>('GET', `/api/agent/skills?${query(projectId)}`);
  if (result.kind !== 'ok') return result;
  const payload = result.value;
  if (
    !payload ||
    payload.project_id !== projectId ||
    !Array.isArray(payload.skills) ||
    !Array.isArray(payload.skipped) ||
    typeof payload.count !== 'number' ||
    typeof payload.fingerprint !== 'string' ||
    !payload.skills.every(isDescriptor)
  ) {
    return { kind: 'failed', detail: 'Skill 目录响应结构无效' };
  }
  return { kind: 'ok', catalog: payload };
}

export async function viewSettingsSkill(
  projectId: string,
  name: string,
  path?: string,
): Promise<SkillResult<{ skill: SkillView }>> {
  const result = await request<SkillView>(
    'POST',
    `/api/agent/skills/${encodeURIComponent(name)}/view?${query(projectId)}`,
    path ? { path } : {},
  );
  if (result.kind !== 'ok') return result;
  const payload = result.value;
  if (
    !payload ||
    payload.project_id !== projectId ||
    payload.name !== name ||
    typeof payload.content !== 'string' ||
    typeof payload.fingerprint !== 'string' ||
    typeof payload.source !== 'string'
  ) {
    return { kind: 'failed', detail: 'Skill 内容响应结构无效' };
  }
  return { kind: 'ok', skill: payload };
}

export async function previewSettingsSkillManage(
  projectId: string,
  payload: SkillManagePayload,
): Promise<SkillResult<{ preview: SkillManagePreview }>> {
  const result = await request<SkillManagePreview>(
    'POST',
    `/api/agent/skills/manage/preview?${query(projectId)}`,
    payload,
  );
  if (result.kind !== 'ok') return result;
  const preview = result.value;
  if (
    !preview ||
    preview.project_id !== projectId ||
    typeof preview.diff !== 'string' ||
    typeof preview.target !== 'string' ||
    typeof preview.action !== 'string'
  ) {
    return { kind: 'failed', detail: 'Skill 变更预览响应结构无效' };
  }
  return { kind: 'ok', preview };
}

export async function applySettingsSkillManage(
  projectId: string,
  payload: SkillManagePayload,
): Promise<SkillResult<{ result: SkillManageResult }>> {
  const result = await request<SkillManageResult>(
    'POST',
    `/api/agent/skills/manage/apply?${query(projectId)}`,
    payload,
  );
  if (result.kind !== 'ok') return result;
  const applied = result.value;
  if (
    !applied ||
    applied.project_id !== projectId ||
    typeof applied.status !== 'string' ||
    typeof applied.target !== 'string'
  ) {
    return { kind: 'failed', detail: 'Skill 变更结果响应结构无效' };
  }
  return { kind: 'ok', result: applied };
}

export async function uploadSettingsSkillArchive(
  projectId: string,
  file: File,
): Promise<SkillResult<{ attachment: SkillArchiveUpload }>> {
  const form = new FormData();
  form.append('file', file);
  let response: Response;
  try {
    response = await fetch(`/api/agent/skills/install/archive?${query(projectId)}`, {
      method: 'POST',
      credentials: 'same-origin',
      body: form,
    });
  } catch {
    return { kind: 'failed', detail: 'network' };
  }
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  const payload = (await response.json().catch(() => null)) as SkillArchiveUpload | null;
  if (!response.ok) return { kind: 'failed', detail: detailOf(payload) };
  if (
    !payload ||
    payload.project_id !== projectId ||
    typeof payload.archive_id !== 'string' || !/^[0-9a-f]{32}$/.test(payload.archive_id) ||
    typeof payload.filename !== 'string' || payload.filename !== file.name ||
    typeof payload.sha256 !== 'string' || !/^[0-9a-f]{64}$/.test(payload.sha256) ||
    typeof payload.size_bytes !== 'number' || payload.size_bytes !== file.size
  ) {
    return { kind: 'failed', detail: 'Skill 压缩包上传响应无效' };
  }
  return { kind: 'ok', attachment: payload };
}

export async function previewInstallSettingsSkill(
  projectId: string,
  payload: SkillInstallPayload,
): Promise<SkillResult<{ preview: SkillInstallPreview }>> {
  const result = await request<SkillInstallPreview>(
    'POST',
    `/api/agent/skills/install/preview?${query(projectId)}`,
    payload,
  );
  if (result.kind !== 'ok') return result;
  const preview = result.value;
  if (
    !preview ||
    preview.project_id !== projectId ||
    typeof preview.skill_name !== 'string' ||
    typeof preview.target !== 'string' ||
    typeof preview.diff !== 'string' ||
    typeof preview.archive_id !== 'string' ||
    typeof preview.archive_hash !== 'string' ||
    !Array.isArray(preview.files)
  ) {
    return { kind: 'failed', detail: 'Skill 安装预览响应结构无效' };
  }
  return { kind: 'ok', preview };
}

export interface SkillAdaptationSuggestion {
  category: string;
  category_description: string;
  when_to_use: string[];
  avoid_when: string[];
  allowed_tools: string[];
  requires_tools: string[];
  custom_category?: string;
}

export interface SkillAdaptationResult {
  project_id: string;
  status: string;
  detail?: string;
  suggestion?: SkillAdaptationSuggestion;
  reason?: string;
  note?: string;
  unknown_tools?: string[];
  archive_id?: string;
  archive_hash?: string | null;
}

export async function adaptInstallSettingsSkill(
  projectId: string,
  payload: { archive_id: string; sha256?: string },
): Promise<SkillResult<SkillAdaptationResult>> {
  const response = await request<SkillAdaptationResult>(
    'POST',
    `/api/agent/skills/install/adapt?${query(projectId)}`,
    payload,
  );
  if (response.kind !== 'ok') return response;
  return { kind: 'ok', ...response.value };
}

export interface SkillStoreCandidate {
  coordinate: string;
  namespace: string;
  slug: string;
  name: string;
  version: string | null;
  description: string;
  category: string | null;
  publisher: string | null;
  publisher_verified: boolean;
  verified: boolean;
  downloads: number;
  stars: number;
  source_url: string;
}

export interface SkillStoreSearchResult {
  project_id: string;
  status: string;
  trust: string;
  note: string;
  query: string;
  total: number;
  items: SkillStoreCandidate[];
}

export async function searchSettingsSkillStore(
  projectId: string,
  keyword: string,
): Promise<SkillResult<SkillStoreSearchResult>> {
  const response = await request<SkillStoreSearchResult>(
    'POST',
    `/api/agent/skills/store/search?${query(projectId)}`,
    { keyword, limit: 10 },
  );
  if (response.kind !== 'ok') return response;
  return { kind: 'ok', ...response.value };
}

export interface SkillStoreInspectResult extends SkillArchiveUpload {
  status: string;
  source: { store: string; namespace: string; slug: string; version: string; canonical: string; source_url: string };
  skill_name: string;
  description: string;
  files: { path: string; size_bytes: number }[];
  skill_markdown: string;
  source_declarations?: { allowed_tools?: string[]; requires_tools?: string[] };
  untrusted_content: boolean;
}

export async function inspectSettingsSkillStore(
  projectId: string,
  payload: { namespace: string; slug: string; version?: string | null },
): Promise<SkillResult<SkillStoreInspectResult>> {
  const response = await request<SkillStoreInspectResult>(
    'POST',
    `/api/agent/skills/store/inspect?${query(projectId)}`,
    payload,
  );
  if (response.kind !== 'ok') return response;
  return { kind: 'ok', ...response.value };
}

export async function applyInstallSettingsSkill(
  projectId: string,
  payload: SkillInstallPayload,
): Promise<SkillResult<{ result: SkillInstallResult }>> {
  const result = await request<SkillInstallResult>(
    'POST',
    `/api/agent/skills/install/apply?${query(projectId)}`,
    payload,
  );
  if (result.kind !== 'ok') return result;
  const applied = result.value;
  if (
    !applied ||
    applied.project_id !== projectId ||
    typeof applied.status !== 'string' ||
    typeof applied.target !== 'string' ||
    typeof applied.skill_name !== 'string'
  ) {
    return { kind: 'failed', detail: 'Skill 安装结果响应结构无效' };
  }
  return { kind: 'ok', result: applied };
}
