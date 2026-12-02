import type { StoryEntityRow } from './story';

/**
 * 资料库列表投影的客户端（AM05）。
 *
 * 只做两件事：把查询串拼对、把服务端的 envelope 解析成**有类型的**结果。
 * 解析不通过就不给半个对象（`failed`），免得界面拿一个字段缺一半的行去渲染。
 */

export type MaterialStatusScope = 'unarchived' | 'archived' | 'all';
export type MaterialSort = 'name' | 'updated';

export interface MaterialLibraryItem {
  id: string;
  kind: string;
  type_id: string;
  type_label: string;
  base_kind: string;
  name: string;
  summary: string;
  aliases: string[];
  status: string;
  revision_id: string;
  tags: string[];
  highlight_order: number | null;
  display_fields: string[];
  /** 偏好行的 revision（“设为重点/取消重点”拿它做 CAS）；没有偏好行时是空串。 */
  preference_revision_id: string;
  /** 作者给这一条的资料类型挑的图标（白名单值）；预设条目是 null。 */
  icon?: string | null;
  /** 类型颜色令牌（白名单值）；预设条目是 null。 */
  color_token?: string | null;
  /** 作者勾到列表里的那两个字段的值（服务端整页一条查询带回）；解析后总会有（没有值就是 `{}`）。
   *  标成可选是为了让“还不需要它的调用方/旧夹具”也能构造这一行；运行时解析必填。 */
  display_values?: Record<string, unknown>;
  updated_at: string;
}

export interface MaterialLibraryPage {
  items: MaterialLibraryItem[];
  total: number;
  type_counts: Record<string, number>;
  has_more: boolean;
  limit: number;
  offset: number;
  collection_revision_id: string;
  /** 整页共用的显示字段标签（字段 id → 作者可读名）；解析后总会有（没有就是 `{}`）。
   *  和 `display_values` 一样标成可选：好让还不需要它的调用方与旧夹具也能构造这一页。 */
  display_field_labels?: Record<string, string>;
}

export type MaterialLibraryResult =
  | { kind: 'ok'; page: MaterialLibraryPage }
  | { kind: 'not-found' }
  | { kind: 'unauthorized' }
  | { kind: 'failed'; detail: string };

export interface MaterialLibraryQuery {
  q?: string;
  type_key?: string | null;
  status?: MaterialStatusScope;
  sort?: MaterialSort;
  limit?: number;
  offset?: number;
}

function toSearch(projectId: string, query: MaterialLibraryQuery): string {
  const params = new URLSearchParams({ project_id: projectId });
  if (query.q) params.set('q', query.q);
  if (query.type_key) params.set('type_key', query.type_key);
  if (query.status) params.set('status', query.status);
  if (query.sort) params.set('sort', query.sort);
  if (query.limit !== undefined) params.set('limit', String(query.limit));
  if (query.offset !== undefined) params.set('offset', String(query.offset));
  return params.toString();
}

function parseItem(payload: unknown): MaterialLibraryItem | null {
  if (!payload || typeof payload !== 'object') return null;
  const value = payload as Partial<MaterialLibraryItem>;
  if (
    typeof value.id !== 'string'
    || typeof value.kind !== 'string'
    || typeof value.type_id !== 'string'
    || typeof value.type_label !== 'string'
    || typeof value.name !== 'string'
    || typeof value.summary !== 'string'
    || typeof value.status !== 'string'
    || typeof value.revision_id !== 'string'
    || !Array.isArray(value.aliases)
    || !Array.isArray(value.tags)
    || !Array.isArray(value.display_fields)
    || !(value.highlight_order === null || typeof value.highlight_order === 'number')
  ) return null;
  return {
    id: value.id,
    kind: value.kind,
    type_id: value.type_id,
    type_label: value.type_label,
    base_kind: typeof value.base_kind === 'string' ? value.base_kind : value.kind,
    name: value.name,
    summary: value.summary,
    aliases: value.aliases.map(String),
    status: value.status,
    revision_id: value.revision_id,
    tags: value.tags.map(String),
    highlight_order: value.highlight_order,
    display_fields: value.display_fields.map(String),
    preference_revision_id: typeof value.preference_revision_id === 'string'
      ? value.preference_revision_id
      : '',
    // 兼容旧形状：没有这一把键就退化成空对象，而不是判整行无效。
    icon: typeof value.icon === 'string' ? value.icon : null,
    color_token: typeof value.color_token === 'string' ? value.color_token : null,
    display_values: value.display_values
      && typeof value.display_values === 'object'
      && !Array.isArray(value.display_values)
      ? { ...(value.display_values as Record<string, unknown>) }
      : {},
    updated_at: typeof value.updated_at === 'string' ? value.updated_at : '',
  };
}

export function parseMaterialLibraryPage(payload: unknown): MaterialLibraryPage | null {
  if (!payload || typeof payload !== 'object') return null;
  const value = payload as Partial<MaterialLibraryPage>;
  if (
    !Array.isArray(value.items)
    || typeof value.total !== 'number'
    || typeof value.has_more !== 'boolean'
    || typeof value.limit !== 'number'
    || typeof value.offset !== 'number'
    || !value.type_counts
    || typeof value.type_counts !== 'object'
  ) return null;
  const items: MaterialLibraryItem[] = [];
  for (const raw of value.items) {
    const item = parseItem(raw);
    if (item === null) return null;
    items.push(item);
  }
  return {
    items,
    total: value.total,
    type_counts: { ...(value.type_counts as Record<string, number>) },
    has_more: value.has_more,
    limit: value.limit,
    offset: value.offset,
    display_field_labels: value.display_field_labels
      && typeof value.display_field_labels === 'object'
      && !Array.isArray(value.display_field_labels)
      ? { ...(value.display_field_labels as Record<string, string>) }
      : {},
    collection_revision_id: typeof value.collection_revision_id === 'string'
      ? value.collection_revision_id
      : '',
  };
}

async function readPage(url: string): Promise<MaterialLibraryResult> {
  let response: Response;
  try {
    response = await fetch(url, { credentials: 'same-origin' });
  } catch (error) {
    if ((error as Error)?.name === 'AbortError') throw error;
    return { kind: 'failed', detail: 'network' };
  }
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  if (response.status === 404) return { kind: 'not-found' };
  if (!response.ok) {
    let detail = `http ${response.status}`;
    try {
      const payload = (await response.json()) as { detail?: unknown };
      if (typeof payload.detail === 'string') detail = payload.detail;
    } catch {
      // 保持 http 状态码那条通用说明。
    }
    return { kind: 'failed', detail };
  }
  let payload: unknown;
  try {
    payload = await response.json();
  } catch {
    return { kind: 'failed', detail: 'invalid-json' };
  }
  const page = parseMaterialLibraryPage(payload);
  if (page === null) return { kind: 'failed', detail: 'invalid-response' };
  return { kind: 'ok', page };
}

export function fetchMaterialLibrary(
  projectId: string,
  query: MaterialLibraryQuery = {},
): Promise<MaterialLibraryResult> {
  return readPage(`/api/story/materials/?${toSearch(projectId, query)}`);
}

export function fetchMaterialHighlights(
  projectId: string,
  query: Omit<MaterialLibraryQuery, 'sort'> = {},
): Promise<MaterialLibraryResult> {
  return readPage(`/api/story/materials/highlights?${toSearch(projectId, query)}`);
}

/** 列表行要的“这一条资料”最小形状：行组件只认这些字段，不假装手上有整份实体。 */
export type MaterialRowEntity = Pick<StoryEntityRow, 'id' | 'kind' | 'name' | 'summary' | 'aliases' | 'status'>;

export function materialRowEntity(item: MaterialLibraryItem): MaterialRowEntity {
  return {
    id: item.id,
    kind: item.kind,
    name: item.name,
    summary: item.summary,
    aliases: item.aliases,
    status: item.status,
  };
}

// ---------------------------------------------------------------------------
// 作者偏好（AM06）：重点/标签/显示字段。偏好自带 revision，改重点另带集合 revision。
// ---------------------------------------------------------------------------

export interface MaterialPreferences {
  entity_id: string;
  highlight_order: number | null;
  display_fields: string[];
  tags: string[];
  revision_id: string;
  collection_revision_id: string;
}

export interface MaterialPreferencePatch {
  highlight_order?: number | null;
  display_fields?: string[];
  tags?: string[];
}

export type MaterialPreferencesResult =
  | { kind: 'ok'; preferences: MaterialPreferences }
  | { kind: 'not-found' }
  | { kind: 'unauthorized' }
  | { kind: 'refused'; message: string; code?: string }
  | { kind: 'unknown-outcome'; detail: string }
  | { kind: 'failed'; detail: string };

export function parseMaterialPreferences(payload: unknown): MaterialPreferences | null {
  if (!payload || typeof payload !== 'object') return null;
  const value = payload as Partial<MaterialPreferences>;
  if (
    typeof value.entity_id !== 'string'
    || typeof value.revision_id !== 'string'
    || !(value.highlight_order === null || typeof value.highlight_order === 'number')
    || !Array.isArray(value.display_fields)
    || !Array.isArray(value.tags)
  ) return null;
  return {
    entity_id: value.entity_id,
    highlight_order: value.highlight_order,
    display_fields: value.display_fields.map(String),
    tags: value.tags.map(String),
    revision_id: value.revision_id,
    collection_revision_id: typeof value.collection_revision_id === 'string'
      ? value.collection_revision_id
      : '',
  };
}

function errorDetail(payload: unknown): { message: string; code?: string } {
  const detail = (payload as { detail?: unknown } | null)?.detail;
  if (typeof detail === 'string') return { message: detail };
  if (typeof detail !== 'object' || detail === null) return { message: 'http error' };
  const typed = detail as { message?: unknown; code?: unknown };
  return {
    message: typeof typed.message === 'string' ? typed.message : 'http error',
    code: typeof typed.code === 'string' ? typed.code : undefined,
  };
}

export async function patchMaterialPreferences(
  projectId: string,
  entityId: string,
  patch: MaterialPreferencePatch,
  expectedRevisionId: string,
  options: { expectedCollectionRevision?: string } = {},
): Promise<MaterialPreferencesResult> {
  const body: Record<string, unknown> = { ...patch, expected_revision_id: expectedRevisionId };
  if (options.expectedCollectionRevision !== undefined) {
    body.expected_collection_revision = options.expectedCollectionRevision;
  }
  let response: Response;
  try {
    response = await fetch(
      `/api/story/materials/${encodeURIComponent(entityId)}/preferences?project_id=${encodeURIComponent(projectId)}`,
      {
        method: 'PATCH',
        credentials: 'same-origin',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify(body),
      },
    );
  } catch (error) {
    if ((error as Error)?.name === 'AbortError') throw error;
    return { kind: 'failed', detail: 'network' };
  }
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  if (response.status === 404) return { kind: 'not-found' };
  if (response.status === 503) return { kind: 'unknown-outcome', detail: 'outcome_unknown' };
  let payload: unknown = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }
  if (response.status === 409) {
    const detail = errorDetail(payload);
    return { kind: 'refused', message: detail.message, code: detail.code ?? 'revision_conflict' };
  }
  if (!response.ok) return { kind: 'failed', detail: errorDetail(payload).message };
  const preferences = parseMaterialPreferences(payload);
  if (preferences === null) return { kind: 'failed', detail: 'invalid-response' };
  return { kind: 'ok', preferences };
}

// ---------------------------------------------------------------------------
// 作者类型目录与扩展字段（AM14）：与上面的读投影分开，写入口都带 revision。
// ---------------------------------------------------------------------------

export interface MaterialType {
  id: string;
  label: string;
  base_kind: string;
  active: boolean;
  revision_id: string;
  sort_order: number;
  icon: string | null;
  color_token: string | null;
  is_builtin: boolean;
}

export interface MaterialFieldDefinition {
  id: string;
  type_key: string;
  owner_entity_id: string | null;
  label: string;
  value_type: string;
  config: Record<string, unknown>;
  active: boolean;
  sort_order: number;
  revision_id: string;
  is_private: boolean;
}

export type MaterialValueType = 'text' | 'long_text' | 'number' | 'choice' | 'reference';

export type MaterialWriteResult<T> =
  | { kind: 'ok'; value: T }
  | { kind: 'not-found' }
  | { kind: 'unauthorized' }
  | { kind: 'refused'; message: string; code?: string }
  | { kind: 'too-large'; detail: string }
  | { kind: 'unknown-outcome'; detail: string }
  | { kind: 'failed'; detail: string };

async function materialRequest<T>(
  method: 'GET' | 'POST' | 'PATCH' | 'DELETE',
  url: string,
  body: unknown,
  parse: (payload: unknown) => T | null,
): Promise<MaterialWriteResult<T>> {
  let response: Response;
  try {
    response = await fetch(url, {
      method,
      credentials: 'same-origin',
      headers: body === undefined ? undefined : { 'content-type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch (error) {
    if ((error as Error)?.name === 'AbortError') throw error;
    return { kind: 'failed', detail: 'network' };
  }
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  if (response.status === 404) return { kind: 'not-found' };
  if (response.status === 503) return { kind: 'unknown-outcome', detail: 'outcome_unknown' };
  let payload: unknown = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }
  if (response.status === 413) return { kind: 'too-large', detail: 'payload_too_large' };
  if (response.status === 409) {
    const detail = errorDetail(payload);
    return { kind: 'refused', message: detail.message, code: detail.code ?? 'conflict' };
  }
  if (!response.ok) return { kind: 'failed', detail: errorDetail(payload).message };
  const parsed = parse(payload);
  if (parsed === null) return { kind: 'failed', detail: 'invalid-response' };
  return { kind: 'ok', value: parsed };
}

function typesOf(payload: unknown): MaterialType[] | null {
  const rows = (payload as { types?: unknown } | null)?.types;
  if (!Array.isArray(rows)) return null;
  for (const row of rows) {
    const typed = row as Partial<MaterialType>;
    if (typeof typed.id !== 'string' || typeof typed.label !== 'string' || typeof typed.base_kind !== 'string') {
      return null;
    }
  }
  return rows as MaterialType[];
}

function fieldsOf(payload: unknown): MaterialFieldDefinition[] | null {
  const rows = (payload as { fields?: unknown } | null)?.fields;
  if (!Array.isArray(rows)) return null;
  for (const row of rows) {
    const typed = row as Partial<MaterialFieldDefinition>;
    if (typeof typed.id !== 'string' || typeof typed.label !== 'string' || typeof typed.value_type !== 'string') {
      return null;
    }
  }
  return rows as MaterialFieldDefinition[];
}

function oneOf<T>(payload: unknown, key: keyof T): T | null {
  if (!payload || typeof payload !== 'object') return null;
  return typeof (payload as T)[key] === 'string' ? (payload as T) : null;
}

export function fetchMaterialTypes(
  projectId: string,
  options: { includeInactive?: boolean } = {},
): Promise<MaterialWriteResult<MaterialType[]>> {
  const params = new URLSearchParams({ project_id: projectId });
  if (options.includeInactive) params.set('include_inactive', 'true');
  return materialRequest('GET', `/api/story/materials/types?${params.toString()}`, undefined, typesOf);
}

export function createMaterialType(
  projectId: string,
  label: string,
  baseKind = 'generic',
): Promise<MaterialWriteResult<MaterialType>> {
  return materialRequest(
    'POST',
    `/api/story/materials/types?project_id=${encodeURIComponent(projectId)}`,
    { label, base_kind: baseKind },
    (payload) => oneOf<MaterialType>(payload, 'id'),
  );
}

export function patchMaterialType(
  projectId: string,
  typeId: string,
  patch: Partial<Pick<MaterialType, 'label' | 'active' | 'sort_order' | 'icon' | 'color_token'>>,
  expectedRevisionId: string,
): Promise<MaterialWriteResult<MaterialType>> {
  return materialRequest(
    'PATCH',
    `/api/story/materials/types/${encodeURIComponent(typeId)}?project_id=${encodeURIComponent(projectId)}`,
    { ...patch, expected_revision_id: expectedRevisionId },
    (payload) => oneOf<MaterialType>(payload, 'id'),
  );
}

export interface MaterialEntryCreated {
  id: string;
  kind: string;
  type_id: string;
  model_policy: string;
}

export function createMaterialEntry(
  projectId: string,
  typeId: string,
  name: string,
  summary = '',
): Promise<MaterialWriteResult<MaterialEntryCreated>> {
  return materialRequest(
    'POST',
    `/api/story/materials/?project_id=${encodeURIComponent(projectId)}`,
    { type_id: typeId, name, summary },
    (payload) => {
      const row = payload as Partial<MaterialEntryCreated> | null;
      if (typeof row?.id !== 'string' || typeof row?.kind !== 'string' || typeof row?.type_id !== 'string') {
        return null;
      }
      return {
        id: row.id,
        kind: row.kind,
        type_id: row.type_id,
        model_policy: typeof row.model_policy === 'string' ? row.model_policy : 'author_only',
      };
    },
  );
}

export function fetchMaterialFields(
  projectId: string,
  typeKey: string,
  options: { ownerEntityId?: string; includeInactive?: boolean } = {},
): Promise<MaterialWriteResult<MaterialFieldDefinition[]>> {
  const params = new URLSearchParams({ project_id: projectId, type_key: typeKey });
  if (options.ownerEntityId) params.set('owner_entity_id', options.ownerEntityId);
  if (options.includeInactive) params.set('include_inactive', 'true');
  return materialRequest('GET', `/api/story/materials/fields?${params.toString()}`, undefined, fieldsOf);
}

export function createMaterialField(
  projectId: string,
  args: {
    typeKey: string;
    label: string;
    valueType: MaterialValueType;
    ownerEntityId?: string;
    config?: Record<string, unknown>;
  },
): Promise<MaterialWriteResult<MaterialFieldDefinition>> {
  return materialRequest(
    'POST',
    `/api/story/materials/fields?project_id=${encodeURIComponent(projectId)}`,
    {
      type_key: args.typeKey,
      label: args.label,
      value_type: args.valueType,
      owner_entity_id: args.ownerEntityId ?? null,
      config: args.config ?? {},
    },
    (payload) => oneOf<MaterialFieldDefinition>(payload, 'id'),
  );
}

export interface MaterialValuesSnapshot {
  /** 条目的**作者资料类型**（server 按绑定给）；详情面板拿它取字段目录。 */
  type_key?: string;
  entity_id: string;
  revision_id: string;
  definitions: MaterialFieldDefinition[];
  values: Record<string, unknown>;
  document_sync?: { path: string; changed: boolean; operation_id: string | null };
}

function valuesOf(payload: unknown): MaterialValuesSnapshot | null {
  const typed = payload as Partial<MaterialValuesSnapshot> | null;
  if (!typed || typeof typed.entity_id !== 'string' || typeof typed.revision_id !== 'string') return null;
  if (!Array.isArray(typed.definitions) || !typed.values || typeof typed.values !== 'object') return null;
  return typed as MaterialValuesSnapshot;
}

export function writeMaterialValues(
  projectId: string,
  entityId: string,
  values: Record<string, unknown>,
  expectedRevisionId: string,
): Promise<MaterialWriteResult<MaterialValuesSnapshot>> {
  return materialRequest(
    'PATCH',
    `/api/story/materials/${encodeURIComponent(entityId)}/values?project_id=${encodeURIComponent(projectId)}`,
    { values, expected_revision_id: expectedRevisionId },
    valuesOf,
  );
}

export function fetchMaterialValues(
  projectId: string,
  entityId: string,
): Promise<MaterialWriteResult<MaterialValuesSnapshot>> {
  return materialRequest(
    'GET',
    `/api/story/materials/${encodeURIComponent(entityId)}/values?project_id=${encodeURIComponent(projectId)}`,
    undefined,
    valuesOf,
  );
}

// ---------------------------------------------------------------------------
// 作者模板（AM18）：定义 + 预览/应用。预览与执行用同一个 preview_hash 配对。
// ---------------------------------------------------------------------------

export interface MaterialTemplate {
  id: string;
  label: string;
  type_key: string;
  field_ids: string[];
  active: boolean;
  revision_id: string;
}

export interface MaterialTemplatePreview {
  preview_hash: string;
  entity_id: string;
  entity_revision: string;
  template_id: string;
  template_revision: string;
  type_key: string;
  selected_field_ids: string[];
  add_fields: string[];
  existing_fields: string[];
  values_written: number;
}

export interface MaterialTemplateApplyResult {
  entity_id: string;
  template_id: string;
  added_field_ids: string[];
  existing_field_ids: string[];
  revision_id: string;
  values_written: number;
}

function templatesOf(payload: unknown): MaterialTemplate[] | null {
  const rows = (payload as { templates?: unknown } | null)?.templates;
  if (!Array.isArray(rows)) return null;
  for (const row of rows) {
    const typed = row as Partial<MaterialTemplate>;
    if (typeof typed.id !== 'string' || typeof typed.label !== 'string' || !Array.isArray(typed.field_ids)) {
      return null;
    }
  }
  return rows as MaterialTemplate[];
}

export function fetchMaterialTemplates(
  projectId: string,
  typeKey?: string,
): Promise<MaterialWriteResult<MaterialTemplate[]>> {
  const params = new URLSearchParams({ project_id: projectId });
  if (typeKey) params.set('type_key', typeKey);
  return materialRequest('GET', `/api/story/materials/templates?${params.toString()}`, undefined, templatesOf);
}

export function createMaterialTemplate(
  projectId: string,
  args: { typeKey: string; label: string; fieldIds: string[] },
): Promise<MaterialWriteResult<MaterialTemplate>> {
  return materialRequest(
    'POST',
    `/api/story/materials/templates?project_id=${encodeURIComponent(projectId)}`,
    { type_key: args.typeKey, label: args.label, field_ids: args.fieldIds },
    (payload) => oneOf<MaterialTemplate>(payload, 'id'),
  );
}

export function patchMaterialTemplate(
  projectId: string,
  templateId: string,
  patch: Partial<Pick<MaterialTemplate, 'label' | 'field_ids' | 'active'>>,
  expectedRevisionId: string,
): Promise<MaterialWriteResult<MaterialTemplate>> {
  return materialRequest(
    'PATCH',
    `/api/story/materials/templates/${encodeURIComponent(templateId)}?project_id=${encodeURIComponent(projectId)}`,
    { ...patch, expected_revision_id: expectedRevisionId },
    (payload) => oneOf<MaterialTemplate>(payload, 'id'),
  );
}

function previewOf(payload: unknown): MaterialTemplatePreview | null {
  const typed = payload as Partial<MaterialTemplatePreview> | null;
  if (!typed || typeof typed.preview_hash !== 'string' || !Array.isArray(typed.add_fields)) return null;
  return typed as MaterialTemplatePreview;
}

export function previewMaterialTemplate(
  projectId: string,
  entityId: string,
  args: {
    templateId: string;
    entityRevisionId: string;
    templateRevisionId: string;
    selectedFieldIds?: string[];
  },
): Promise<MaterialWriteResult<MaterialTemplatePreview>> {
  return materialRequest(
    'POST',
    `/api/story/materials/${encodeURIComponent(entityId)}/template-preview?project_id=${encodeURIComponent(projectId)}`,
    {
      template_id: args.templateId,
      entity_revision_id: args.entityRevisionId,
      template_revision_id: args.templateRevisionId,
      selected_field_ids: args.selectedFieldIds,
    },
    previewOf,
  );
}

export function applyMaterialTemplate(
  projectId: string,
  entityId: string,
  args: {
    templateId: string;
    entityRevisionId: string;
    templateRevisionId: string;
    previewHash: string;
    selectedFieldIds?: string[];
  },
): Promise<MaterialWriteResult<MaterialTemplateApplyResult>> {
  return materialRequest(
    'POST',
    `/api/story/materials/${encodeURIComponent(entityId)}/template-apply?project_id=${encodeURIComponent(projectId)}`,
    {
      template_id: args.templateId,
      entity_revision_id: args.entityRevisionId,
      template_revision_id: args.templateRevisionId,
      preview_hash: args.previewHash,
      selected_field_ids: args.selectedFieldIds,
    },
    (payload) => {
      const row = payload as Partial<MaterialTemplateApplyResult> | null;
      return typeof row?.revision_id === 'string' && Array.isArray(row.added_field_ids)
        ? (row as MaterialTemplateApplyResult)
        : null;
    },
  );
}

// ---------------------------------------------------------------------------
// 资料复制（AM20）：预览 + 执行 + 回执读取。执行必须带同一个 preview_hash 与 operation_id。
// ---------------------------------------------------------------------------

export interface MaterialCopyPreview {
  preview_hash: string;
  source_revision: string;
  source_kind: string;
  selected_paths: string[];
  copy_payload: {
    source_id: string;
    source_kind: string;
    new_name: string;
    summary: string;
    profile: Record<string, unknown> | null;
    fields: Array<{ field_id: string; value: unknown }>;
    reference_fields: Array<{ field_id: string; value: unknown; target_entity_id: string }>;
  };
}

export interface MaterialCopyResult {
  status: string;
  replayed: boolean;
  entity_id?: string;
  source_id?: string;
  new_name?: string;
  selected_paths?: string[];
  operation?: Record<string, unknown>;
}

function copyPreviewOf(payload: unknown): MaterialCopyPreview | null {
  const typed = payload as Partial<MaterialCopyPreview> | null;
  if (!typed || typeof typed.preview_hash !== 'string' || !typed.copy_payload) return null;
  if (typeof typed.copy_payload.source_id !== 'string') return null;
  return typed as MaterialCopyPreview;
}

export function previewMaterialCopy(
  projectId: string,
  sourceId: string,
  args: { newName: string; selectedPaths: string[]; sourceRevision: string },
): Promise<MaterialWriteResult<MaterialCopyPreview>> {
  return materialRequest(
    'POST',
    `/api/story/materials/${encodeURIComponent(sourceId)}/copy-preview?project_id=${encodeURIComponent(projectId)}`,
    { new_name: args.newName, selected_paths: args.selectedPaths, source_revision: args.sourceRevision },
    copyPreviewOf,
  );
}

export function executeMaterialCopy(
  projectId: string,
  sourceId: string,
  args: {
    newName: string;
    selectedPaths: string[];
    sourceRevision: string;
    previewHash: string;
    operationId: string;
  },
): Promise<MaterialWriteResult<MaterialCopyResult>> {
  return materialRequest(
    'POST',
    `/api/story/materials/${encodeURIComponent(sourceId)}/copy?project_id=${encodeURIComponent(projectId)}`,
    {
      new_name: args.newName,
      selected_paths: args.selectedPaths,
      source_revision: args.sourceRevision,
      preview_hash: args.previewHash,
      operation_id: args.operationId,
    },
    (payload) => {
      const row = payload as Partial<MaterialCopyResult> | null;
      return typeof row?.status === 'string' ? (row as MaterialCopyResult) : null;
    },
  );
}

export function fetchMaterialOperation(
  projectId: string,
  operationId: string,
): Promise<MaterialWriteResult<Record<string, unknown>>> {
  return materialRequest(
    'GET',
    `/api/story/materials/operations/${encodeURIComponent(operationId)}?project_id=${encodeURIComponent(projectId)}`,
    undefined,
    (payload) => (payload && typeof (payload as { status?: unknown }).status === 'string'
      ? (payload as Record<string, unknown>)
      : null),
  );
}


export interface MaterialCandidateRow {
  proposal_id: string;
  entity_id: string;
  kind: string;
  status: string;
  source_revision: string;
  reason: string;
  changed_fields: string[];
  new_attribute_suggestions: number;
  applyable: boolean;
  created_at: string;
  updated_at: string;
}

export interface MaterialCandidateField {
  path: string;
  label: string;
  before: unknown;
  after: unknown;
}

export interface MaterialCandidateSuggestion {
  name: string;
  kind: string;
  note: string;
  /** New candidates carry the initial value; absent only on older name-only suggestions. */
  value?: unknown;
}

export interface MaterialCandidatePreview {
  proposal_id: string;
  entity_id: string;
  status: string;
  source_revision: string;
  entity_revision: string;
  updated_at: string;
  preview_hash: string;
  available_paths: string[];
  selected_paths: string[];
  fields: MaterialCandidateField[];
  requested: Record<string, unknown>;
  new_attribute_suggestions: MaterialCandidateSuggestion[];
  suggestions_state: string;
  applyable: boolean;
  blocked_reason: string | null;
}

export interface MaterialCandidateApplyResult {
  replayed: boolean;
  proposal_id: string;
  selection_proposal_id: string;
  story_commit_id: string;
  entity: StoryEntityRow;
  applied_paths: string[];
  pending_suggestions: MaterialCandidateSuggestion[];
  preview_hash: string;
}

function isStoryEntityRow(value: unknown): value is StoryEntityRow {
  const row = value as Partial<StoryEntityRow> | null;
  return Boolean(
    row
    && typeof row === 'object'
    && typeof row.id === 'string'
    && typeof row.project_id === 'string'
    && typeof row.kind === 'string'
    && typeof row.name === 'string'
    && typeof row.summary === 'string'
    && Array.isArray(row.aliases)
    && row.aliases.every((alias) => typeof alias === 'string')
    && typeof row.status === 'string'
    && typeof row.metadata === 'object'
    && row.metadata !== null
    && !Array.isArray(row.metadata)
    && typeof row.revision_id === 'string'
    && (row.source_stamp === null || typeof row.source_stamp === 'string')
    && typeof row.created_at === 'string'
    && typeof row.updated_at === 'string'
  );
}

function candidateApplyResultOf(payload: unknown): MaterialCandidateApplyResult | null {
  const row = payload as Partial<MaterialCandidateApplyResult> | null;
  if (
    !row
    || typeof row !== 'object'
    || typeof row.replayed !== 'boolean'
    || typeof row.proposal_id !== 'string'
    || typeof row.selection_proposal_id !== 'string'
    || typeof row.story_commit_id !== 'string'
    || !isStoryEntityRow(row.entity)
    || !Array.isArray(row.applied_paths)
    || !row.applied_paths.every((path) => typeof path === 'string')
    || !Array.isArray(row.pending_suggestions)
    || typeof row.preview_hash !== 'string'
  ) {
    return null;
  }
  return row as MaterialCandidateApplyResult;
}

function candidateRowOf(payload: unknown): MaterialCandidateRow | null {
  const typed = payload as Partial<MaterialCandidateRow> | null;
  if (!typed || typeof typed.proposal_id !== 'string' || typeof typed.entity_id !== 'string') {
    return null;
  }
  return {
    proposal_id: typed.proposal_id,
    entity_id: typed.entity_id,
    kind: typeof typed.kind === 'string' ? typed.kind : '',
    status: typeof typed.status === 'string' ? typed.status : '',
    source_revision: typeof typed.source_revision === 'string' ? typed.source_revision : '',
    reason: typeof typed.reason === 'string' ? typed.reason : '',
    changed_fields: Array.isArray(typed.changed_fields) ? typed.changed_fields.map(String) : [],
    new_attribute_suggestions:
      typeof typed.new_attribute_suggestions === 'number' ? typed.new_attribute_suggestions : 0,
    applyable: typed.applyable === true,
    created_at: typeof typed.created_at === 'string' ? typed.created_at : '',
    updated_at: typeof typed.updated_at === 'string' ? typed.updated_at : '',
  };
}

function candidatePreviewOf(payload: unknown): MaterialCandidatePreview | null {
  const typed = payload as Partial<MaterialCandidatePreview> | null;
  if (!typed || typeof typed.proposal_id !== 'string' || typeof typed.preview_hash !== 'string') {
    return null;
  }
  if (typeof typed.entity_revision !== 'string' || !Array.isArray(typed.fields)) return null;
  return {
    proposal_id: typed.proposal_id,
    entity_id: typeof typed.entity_id === 'string' ? typed.entity_id : '',
    status: typeof typed.status === 'string' ? typed.status : '',
    source_revision: typeof typed.source_revision === 'string' ? typed.source_revision : '',
    entity_revision: typed.entity_revision,
    updated_at: typeof typed.updated_at === 'string' ? typed.updated_at : '',
    preview_hash: typed.preview_hash,
    available_paths: Array.isArray(typed.available_paths) ? typed.available_paths.map(String) : [],
    selected_paths: Array.isArray(typed.selected_paths) ? typed.selected_paths.map(String) : [],
    fields: typed.fields,
    requested: (typed.requested ?? {}) as Record<string, unknown>,
    new_attribute_suggestions: Array.isArray(typed.new_attribute_suggestions)
      ? typed.new_attribute_suggestions
      : [],
    suggestions_state: typeof typed.suggestions_state === 'string' ? typed.suggestions_state : '',
    applyable: typed.applyable === true,
    blocked_reason: typeof typed.blocked_reason === 'string' ? typed.blocked_reason : null,
  };
}

/** 作者侧：本项目里待采用的资料候选（只读，不带任何隐藏值）。 */
export function fetchMaterialCandidates(
  projectId: string,
  entityId: string,
  limit = 20,
): Promise<MaterialWriteResult<MaterialCandidateRow[]>> {
  const query = new URLSearchParams({
    project_id: projectId,
    entity_id: entityId,
    limit: String(limit),
  });
  return materialRequest(
    'GET',
    `/api/story/materials/candidates?${query.toString()}`,
    undefined,
    (payload) => {
      const rows = (payload as { candidates?: unknown } | null)?.candidates;
      if (!Array.isArray(rows)) return null;
      const parsed = rows.map(candidateRowOf);
      return parsed.some((row) => row === null) ? null : (parsed as MaterialCandidateRow[]);
    },
  );
}

/** 作者预览：before/after 与这一版选择的指纹。 */
export function fetchMaterialCandidatePreview(
  projectId: string,
  proposalId: string,
  selectedPaths?: string[],
): Promise<MaterialWriteResult<MaterialCandidatePreview>> {
  const query = new URLSearchParams({ project_id: projectId });
  if (selectedPaths && selectedPaths.length) query.set('selected_paths', selectedPaths.join(','));
  return materialRequest(
    'GET',
    `/api/story/materials/candidates/${encodeURIComponent(proposalId)}/preview?${query.toString()}`,
    undefined,
    candidatePreviewOf,
  );
}

/** 作者逐项采用：只提交勾选的字段，带预览的版本与指纹做 CAS。 */
export function applyMaterialCandidate(
  projectId: string,
  proposalId: string,
  args: {
    selectedPaths: string[];
    entityRevision: string;
    previewHash: string;
    operationId: string;
  },
): Promise<MaterialWriteResult<MaterialCandidateApplyResult>> {
  return materialRequest(
    'POST',
    `/api/story/materials/candidates/${encodeURIComponent(proposalId)}/apply?project_id=${encodeURIComponent(projectId)}`,
    {
      selected_paths: args.selectedPaths,
      entity_revision: args.entityRevision,
      preview_hash: args.previewHash,
      operation_id: args.operationId,
    },
    candidateApplyResultOf,
  );
}


export interface MaterialFieldPromotionPreview {
  field_id: string;
  label: string;
  type_key: string;
  status: 'private' | 'already_shared';
  owner_entity_id: string | null;
  affected_entry_count: number;
  sample_entry_names: string[];
  keeps_values: boolean;
  copies_values: boolean;
  field_revision_id: string;
  preview_hash: string;
}

function fieldPromotionPreviewOf(payload: unknown): MaterialFieldPromotionPreview | null {
  const typed = payload as Partial<MaterialFieldPromotionPreview> | null;
  if (!typed || typeof typed.field_id !== 'string' || typeof typed.status !== 'string') return null;
  if (typeof typed.affected_entry_count !== 'number') return null;
  return {
    field_id: typed.field_id,
    label: typeof typed.label === 'string' ? typed.label : '',
    type_key: typeof typed.type_key === 'string' ? typed.type_key : '',
    status: typed.status === 'already_shared' ? 'already_shared' : 'private',
    owner_entity_id: typeof typed.owner_entity_id === 'string' ? typed.owner_entity_id : null,
    affected_entry_count: typed.affected_entry_count,
    sample_entry_names: Array.isArray(typed.sample_entry_names)
      ? typed.sample_entry_names.map(String)
      : [],
    keeps_values: typed.keeps_values !== false,
    copies_values: typed.copies_values === true,
    field_revision_id: typeof typed.field_revision_id === 'string' ? typed.field_revision_id : '',
    preview_hash: typeof typed.preview_hash === 'string' ? typed.preview_hash : '',
  };
}

/** 私有字段提升为共享前的影响预览（只读）。 */
export function fetchMaterialFieldPromotionPreview(
  projectId: string,
  fieldId: string,
): Promise<MaterialWriteResult<MaterialFieldPromotionPreview>> {
  return materialRequest(
    'GET',
    `/api/story/materials/fields/${encodeURIComponent(fieldId)}/promotion-preview?project_id=${encodeURIComponent(projectId)}`,
    undefined,
    fieldPromotionPreviewOf,
  );
}

/** 作者确认提升：带字段 revision 与预览指纹配对。 */
export function promoteMaterialField(
  projectId: string,
  fieldId: string,
  args: { expectedRevisionId: string; previewHash: string },
): Promise<MaterialWriteResult<MaterialFieldDefinition>> {
  return materialRequest(
    'POST',
    `/api/story/materials/fields/${encodeURIComponent(fieldId)}/promote?project_id=${encodeURIComponent(projectId)}`,
    { expected_revision_id: args.expectedRevisionId, preview_hash: args.previewHash },
    (payload) => {
      const row = payload as Partial<MaterialFieldDefinition> | null;
      return typeof row === 'object' && row !== null && typeof row.id === 'string'
        ? (row as MaterialFieldDefinition)
        : null;
    },
  );
}


export interface MaterialOperationReconcile {
  operation_id: string;
  verdict: 'consistent' | 'inconsistent' | 'pending' | 'unknown';
  status: string | null;
  entity_id: string | null;
}

/** 核对一条复制回执成没成：只看已有事实，不重跑。 */
export function reconcileMaterialOperation(
  projectId: string,
  operationId: string,
): Promise<MaterialWriteResult<MaterialOperationReconcile>> {
  return materialRequest(
    'GET',
    `/api/story/materials/operations/${encodeURIComponent(operationId)}/reconcile?project_id=${encodeURIComponent(projectId)}`,
    undefined,
    (payload) => {
      const verdict = (payload as { reconcile?: Partial<MaterialOperationReconcile> } | null)?.reconcile;
      if (!verdict || typeof verdict.operation_id !== 'string' || typeof verdict.verdict !== 'string') {
        return null;
      }
      return {
        operation_id: verdict.operation_id,
        verdict: verdict.verdict as MaterialOperationReconcile['verdict'],
        status: typeof verdict.status === 'string' ? verdict.status : null,
        entity_id: typeof verdict.entity_id === 'string' ? verdict.entity_id : null,
      };
    },
  );
}


/**
 * 拒绝一条资料候选（作者侧）：通用审批入口**只改状态、不写资料**，
 * 所以拒绝之后这条候选永远不会被采用，条目一个字都不动。
 */
export function rejectMaterialCandidate(
  projectId: string,
  proposalId: string,
): Promise<MaterialWriteResult<{ id: string; status: string }>> {
  return materialRequest(
    'PATCH',
    `/api/story/proposals/${encodeURIComponent(proposalId)}?project_id=${encodeURIComponent(projectId)}`,
    { status: 'rejected' },
    (payload) => {
      const row = payload as { id?: unknown; status?: unknown } | null;
      return row && typeof row.id === 'string' && typeof row.status === 'string'
        ? { id: row.id, status: row.status }
        : null;
    },
  );
}
