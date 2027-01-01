import { authorErrorDetail } from '../lib/authorLabels';
/**
 * Typed client for the local plugin host (`/api/plugins`).
 *
 * The server owns discovery and the enable flag; this layer only validates the shape,
 * because a malformed row must read as "列表读取失败" instead of rendering half a list
 * and letting the author toggle the wrong plugin.
 */

export interface PluginPageSummary {
  id: string;
  title: string;
  nav: string;
  layout: Record<string, unknown>;
}

/** A plugin contribution into a host page the app already owns. */
export interface PluginSlotSummary {
  id: string;
  slot: 'composer.dock' | 'settings.section' | string;
  title: string;
  layout: Record<string, unknown>;
}

export interface PluginSettingsProperty {
  type?: string;
  title?: string;
  description?: string;
  default?: unknown;
  enum?: unknown[];
  minimum?: number;
  maximum?: number;
}

export interface PluginSettingsSchema {
  properties?: Record<string, PluginSettingsProperty>;
  required?: string[];
}

export type PluginScope = 'global' | 'agent' | 'global+agent';

export interface PluginSummary {
  id: string;
  name: string;
  version: string;
  enabled: boolean;
  runtime?: 'python' | 'declarative';
  scope?: PluginScope;
  hasAgentTools?: boolean;
  toolNames?: string[];
  status?: 'running' | 'stopped' | 'error';
  error?: string | null;
  permissions?: string[];
  publisher?: string;
  fingerprint?: string;
  pages?: PluginPageSummary[];
  slots?: PluginSlotSummary[];
  settingsSchema?: PluginSettingsSchema | null;
}

export type PluginListResult =
  | {
      kind: 'ok';
      plugins: PluginSummary[];
      sandboxAvailable?: boolean;
      sandboxUnavailableReason?: string | null;
    }
  | { kind: 'unauthorized' }
  | { kind: 'failed'; detail: string };

export type PluginToggleResult =
  | { kind: 'ok'; enabled: boolean }
  | { kind: 'unauthorized' }
  | { kind: 'failed'; detail: string };


function parsePages(value: unknown): PluginPageSummary[] {
  if (!Array.isArray(value)) return [];
  return value.flatMap((item) => {
    if (!item || typeof item !== 'object') return [];
    const page = item as Record<string, unknown>;
    if (typeof page.id !== 'string' || typeof page.title !== 'string') return [];
    return [{
      id: page.id,
      title: page.title,
      nav: typeof page.nav === 'string' ? page.nav : 'workspace',
      layout: page.layout && typeof page.layout === 'object'
        ? page.layout as Record<string, unknown>
        : {},
    }];
  });
}

function parseSlots(value: unknown): PluginSlotSummary[] {
  if (!Array.isArray(value)) return [];
  return value.flatMap((item) => {
    if (!item || typeof item !== 'object') return [];
    const slot = item as Record<string, unknown>;
    if (typeof slot.id !== 'string' || typeof slot.slot !== 'string' || typeof slot.title !== 'string') {
      return [];
    }
    return [{
      id: slot.id,
      slot: slot.slot,
      title: slot.title,
      layout: slot.layout && typeof slot.layout === 'object'
        ? slot.layout as Record<string, unknown>
        : {},
    }];
  });
}

function parseSettingsSchema(value: unknown): PluginSettingsSchema | null {
  if (!value || typeof value !== 'object') return null;
  const schema = value as Record<string, unknown>;
  if (!schema.properties || typeof schema.properties !== 'object') return null;
  return schema as PluginSettingsSchema;
}

function pluginOf(value: unknown): PluginSummary | null {
  if (!value || typeof value !== 'object') return null;
  const body = value as Record<string, unknown>;
  if (typeof body.id !== 'string' || body.id.trim() === '') return null;
  if (typeof body.name !== 'string') return null;
  if (typeof body.enabled !== 'boolean') return null;
  const status = body.status === 'running' || body.status === 'stopped' || body.status === 'error'
    ? body.status
    : undefined;
  const scope: PluginScope | undefined =
    body.scope === 'global' || body.scope === 'agent' || body.scope === 'global+agent'
      ? body.scope
      : undefined;
  return {
    id: body.id,
    name: body.name.trim() || body.id,
    version: typeof body.version === 'string' ? body.version : '',
    enabled: body.enabled,
    ...(typeof body.runtime === 'string'
      ? { runtime: body.runtime === 'declarative' ? 'declarative' as const : 'python' as const }
      : {}),
    ...(scope ? { scope } : {}),
    ...(typeof body.has_agent_tools === 'boolean' ? { hasAgentTools: body.has_agent_tools } : {}),
    ...(Array.isArray(body.tool_names)
      ? { toolNames: body.tool_names.filter((item): item is string => typeof item === 'string') }
      : {}),
    status,
    error: typeof body.error === 'string' ? body.error : null,
    permissions: Array.isArray(body.permissions)
      ? body.permissions.filter((item): item is string => typeof item === 'string')
      : [],
    publisher: typeof body.publisher === 'string' ? body.publisher : '',
    fingerprint: typeof body.fingerprint === 'string' ? body.fingerprint : '',
    ...(parsePages(body.pages).length ? { pages: parsePages(body.pages) } : {}),
    ...(parseSlots(body.slots).length ? { slots: parseSlots(body.slots) } : {}),
    ...(parseSettingsSchema(body.settings_schema) ? {
      settingsSchema: parseSettingsSchema(body.settings_schema),
    } : {}),
  };
}

export async function fetchPlugins(signal?: AbortSignal): Promise<PluginListResult> {
  let response: Response;
  try {
    response = await fetch('/api/plugins', {
      credentials: 'same-origin',
      headers: { accept: 'application/json' },
      signal,
    });
  } catch (error) {
    if ((error as Error)?.name === 'AbortError') throw error;
    return { kind: 'failed', detail: 'network' };
  }
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  if (!response.ok) return { kind: 'failed', detail: `http_${response.status}` };
  const payload: unknown = await response.json().catch(() => null);
  const body = (payload ?? {}) as Record<string, unknown>;
  const rows = body.plugins;
  if (!Array.isArray(rows)) return { kind: 'failed', detail: '插件列表格式无法识别' };
  const plugins = rows.map(pluginOf);
  if (plugins.some((row) => row === null)) {
    return { kind: 'failed', detail: '插件列表里有无法识别的条目' };
  }
  return {
    kind: 'ok',
    plugins: plugins as PluginSummary[],
    ...(typeof body.sandbox_available === 'boolean' ? { sandboxAvailable: body.sandbox_available } : {}),
    ...(body.sandbox_unavailable_reason !== undefined
      ? { sandboxUnavailableReason: typeof body.sandbox_unavailable_reason === 'string' ? body.sandbox_unavailable_reason : null }
      : {}),
  };
}

export async function togglePlugin(id: string, enabled: boolean): Promise<PluginToggleResult> {
  let response: Response;
  try {
    response = await fetch(`/api/plugins/${encodeURIComponent(id)}/toggle`, {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'content-type': 'application/json', accept: 'application/json' },
      body: JSON.stringify({ enabled }),
    });
  } catch (error) {
    if ((error as Error)?.name === 'AbortError') throw error;
    return { kind: 'failed', detail: 'network' };
  }
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  const payload: unknown = await response.json().catch(() => null);
  if (!response.ok) return { kind: 'failed', detail: detailOf(payload, `http_${response.status}`) };
  const body = (payload ?? {}) as Record<string, unknown>;
  if (body.success !== true || body.plugin !== id || body.enabled !== enabled || (enabled && body.status === 'error')) {
    return { kind: 'failed', detail: '插件状态没有确认' };
  }
  return { kind: 'ok', enabled: body.enabled };
}

export interface PluginMountSummary {
  name: string;
  path: string;
  title?: string;
}

export interface PluginMaterialFieldSummary {
  key: string;
  label: string;
  type: string;
  options?: string[];
  max_length?: number;
}

export interface PluginMaterialTypeSummary {
  key: string;
  label: string;
  base_kind: string;
  fields: PluginMaterialFieldSummary[];
}

export interface PluginBlueprintFieldSummary {
  key: string;
  label: string;
  type?: string;
}

export interface PluginManifestSummary {
  id: string;
  name: string;
  version: string;
  publisher: string;
  description: string;
  permissions: string[];
  runtime?: string;
  mountedSkills?: PluginMountSummary[];
  mountedKnowledge?: PluginMountSummary[];
  materialTypes?: PluginMaterialTypeSummary[];
  blueprintFields?: PluginBlueprintFieldSummary[];
}

function parseMounts(value: unknown): PluginMountSummary[] {
  if (!Array.isArray(value)) return [];
  return value.flatMap((item) => {
    if (!item || typeof item !== 'object') return [];
    const row = item as Record<string, unknown>;
    if (typeof row.name !== 'string' || typeof row.path !== 'string') return [];
    return [{
      name: row.name,
      path: row.path,
      ...(typeof row.title === 'string' ? { title: row.title } : {}),
    }];
  });
}

function parseMaterialTypes(value: unknown): PluginMaterialTypeSummary[] {
  if (!Array.isArray(value)) return [];
  return value.flatMap((item) => {
    if (!item || typeof item !== 'object') return [];
    const row = item as Record<string, unknown>;
    if (typeof row.key !== 'string' || typeof row.label !== 'string') return [];
    const fields = Array.isArray(row.fields) ? row.fields.flatMap((field) => {
      if (!field || typeof field !== 'object') return [];
      const entry = field as Record<string, unknown>;
      if (typeof entry.key !== 'string' || typeof entry.label !== 'string') return [];
      return [{
        key: entry.key,
        label: entry.label,
        type: typeof entry.type === 'string' ? entry.type : 'text',
        ...(Array.isArray(entry.options)
          ? { options: entry.options.filter((option): option is string => typeof option === 'string') }
          : {}),
        ...(typeof entry.max_length === 'number' ? { max_length: entry.max_length } : {}),
      }];
    }) : [];
    return [{
      key: row.key,
      label: row.label,
      base_kind: typeof row.base_kind === 'string' ? row.base_kind : 'generic',
      fields,
    }];
  });
}

function parseBlueprintFields(value: unknown): PluginBlueprintFieldSummary[] {
  if (!Array.isArray(value)) return [];
  return value.flatMap((item) => {
    if (!item || typeof item !== 'object') return [];
    const row = item as Record<string, unknown>;
    if (typeof row.key !== 'string' || typeof row.label !== 'string') return [];
    return [{
      key: row.key,
      label: row.label,
      ...(typeof row.type === 'string' ? { type: row.type } : {}),
    }];
  });
}

export interface PluginInspection {
  manifest: PluginManifestSummary;
  fingerprint: string;
  publicKey: string;
  trusted: boolean;
  archiveSha256: string;
}

export type PluginInspectResult =
  | { kind: 'ok'; inspection: PluginInspection }
  | { kind: 'unauthorized' }
  | { kind: 'failed'; detail: string };

export type PluginInstallResult =
  | { kind: 'unknown'; detail: string }
  | { kind: 'ok'; plugins: PluginSummary[] }
  | { kind: 'unauthorized' }
  | { kind: 'failed'; detail: string };

function detailOf(payload: unknown, fallback: string): string {
  const detail = (payload as { detail?: unknown } | null)?.detail;
  if (typeof detail === 'string') return detail;
  if (detail && typeof detail === 'object') {
    const message = (detail as { message?: unknown }).message;
    if (typeof message === 'string' && message.trim()) return message;
  }
  return fallback;
}

async function readRows(payload: unknown): Promise<PluginSummary[] | null> {
  const rows = (payload as { plugins?: unknown } | null)?.plugins;
  if (!Array.isArray(rows)) return null;
  const plugins = rows.map(pluginOf);
  return plugins.some((row) => row === null) ? null : (plugins as PluginSummary[]);
}

export async function inspectPlugin(file: File): Promise<PluginInspectResult> {
  const form = new FormData();
  form.append('file', file);
  let response: Response;
  try {
    response = await fetch('/api/plugins/inspect', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { accept: 'application/json' },
      body: form,
    });
  } catch {
    return { kind: 'failed', detail: '本地服务没有响应。' };
  }
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  const payload: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    return { kind: 'failed', detail: detailOf(payload, `插件包无法读取（${authorErrorDetail(`http_${response.status}`)}）。`) };
  }
  const body = (payload ?? {}) as Record<string, unknown>;
  const manifest = body.manifest as Record<string, unknown> | undefined;
  if (
    !manifest
    || typeof manifest.id !== 'string'
    || typeof manifest.name !== 'string'
    || typeof manifest.version !== 'string'
    || typeof body.fingerprint !== 'string' || !body.fingerprint.trim()
    || typeof body.archive_sha256 !== 'string' || !/^[a-f0-9]{64}$/.test(body.archive_sha256)
    || !Array.isArray(manifest.permissions) || !manifest.permissions.every(item => typeof item === 'string')
    || (manifest.runtime !== 'python' && manifest.runtime !== 'declarative')
  ) {
    return { kind: 'failed', detail: '无法读取插件包信息，请检查文件是否完整。' };
  }
  return {
    kind: 'ok',
    inspection: {
      manifest: {
        id: manifest.id,
        name: manifest.name,
        version: manifest.version,
        publisher: typeof manifest.publisher === 'string' ? manifest.publisher : '',
        description: typeof manifest.description === 'string' ? manifest.description : '',
        permissions: manifest.permissions,
        runtime: manifest.runtime,
        mountedSkills: parseMounts(manifest.mounted_skills),
        mountedKnowledge: parseMounts(manifest.mounted_knowledge),
        materialTypes: parseMaterialTypes(manifest.material_types),
        blueprintFields: parseBlueprintFields(manifest.blueprint_fields),
      },
      fingerprint: body.fingerprint,
      publicKey: typeof body.public_key === 'string' ? body.public_key : '',
      trusted: body.trusted === true,
      archiveSha256: body.archive_sha256,
    },
  };
}

export async function installPlugin(
  file: File,
  fingerprint: string,
  trust: boolean,
  archiveSha256: string,
): Promise<PluginInstallResult> {
  const form = new FormData();
  form.append('file', file);
  form.append('fingerprint', fingerprint);
  form.append('archive_sha256', archiveSha256);
  form.append('trust', trust ? 'true' : 'false');
  const unknown = { kind: 'unknown', detail: '未能确认安装，请核对最新插件列表。' } as const;
  let response: Response;
  try {
    response = await fetch('/api/plugins/install', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { accept: 'application/json' },
      body: form,
    });
  } catch {
    return unknown;
  }
  if (response.status >= 500 || response.status === 408) return unknown;
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  const payload: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    return { kind: 'failed', detail: detailOf(payload, `安装没有完成（${authorErrorDetail(`http_${response.status}`)}）。`) };
  }
  const plugins = await readRows(payload);
  const installed = pluginOf((payload as { installed?: unknown } | null)?.installed);
  if (!installed || !plugins || installed.fingerprint !== fingerprint || !installed.version
    || !plugins.some(row => row.id === installed.id && row.fingerprint === fingerprint
      && row.version === installed.version && row.enabled === installed.enabled)) return unknown;
  return { kind: 'ok', plugins };
}

export async function uninstallPlugin(id: string): Promise<PluginInstallResult> {
  let response: Response;
  try {
    response = await fetch(`/api/plugins/${encodeURIComponent(id)}`, {
      method: 'DELETE',
      credentials: 'same-origin',
      headers: { accept: 'application/json' },
    });
  } catch {
    return { kind: 'failed', detail: '本地服务没有响应。' };
  }
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  const payload: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    return { kind: 'failed', detail: detailOf(payload, `卸载没有完成（${authorErrorDetail(`http_${response.status}`)}）。`) };
  }
  const plugins = await readRows(payload);
  const receipt = payload as { plugin?: unknown; success?: unknown } | null;
  if (!plugins || receipt?.plugin !== id || receipt.success !== true || plugins.some(row => row.id === id)) {
    return { kind: 'failed', detail: '暂时无法确认是否卸载成功，请刷新插件列表核对。' };
  }
  return { kind: 'ok', plugins };
}


export type PluginSettingsResult =
  | { kind: 'ok'; values: Record<string, unknown>; schema: PluginSettingsSchema | null }
  | { kind: 'unauthorized' }
  | { kind: 'failed'; detail: string };

export async function fetchPluginSettings(id: string): Promise<PluginSettingsResult> {
  let response: Response;
  try {
    response = await fetch(`/api/plugins/${encodeURIComponent(id)}/settings`, {
      credentials: 'same-origin',
      headers: { accept: 'application/json' },
    });
  } catch {
    return { kind: 'failed', detail: '本地服务没有响应。' };
  }
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  const payload: unknown = await response.json().catch(() => null);
  if (!response.ok) return { kind: 'failed', detail: detailOf(payload, `设置读取失败（${authorErrorDetail(`http_${response.status}`)}）。`) };
  const body = (payload ?? {}) as Record<string, unknown>;
  const values = body.values;
  if (!values || typeof values !== 'object' || Array.isArray(values)) return { kind: 'failed', detail: '无法读取插件设置，请刷新后重试。' };
  return {
    kind: 'ok',
    values: values as Record<string, unknown>,
    schema: parseSettingsSchema(body.schema),
  };
}

export async function savePluginSettings(
  id: string,
  values: Record<string, unknown>,
): Promise<PluginSettingsResult | { kind: 'unknown' }> {
  let response: Response;
  try {
    response = await fetch(`/api/plugins/${encodeURIComponent(id)}/settings`, {
      method: 'PUT',
      credentials: 'same-origin',
      headers: { 'content-type': 'application/json', accept: 'application/json' },
      body: JSON.stringify(values),
    });
  } catch {
    return { kind: 'unknown' };
  }
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  if (response.status === 408 || response.status >= 500) return { kind: 'unknown' };
  const payload: unknown = await response.json().catch(() => null);
  if (!response.ok) return { kind: 'failed', detail: detailOf(payload, `设置保存失败（${authorErrorDetail(`http_${response.status}`)}）。`) };
  const body = (payload ?? {}) as Record<string, unknown>;
  const saved = body.values as Record<string, unknown> | undefined;
  if (!saved || typeof saved !== 'object' || Array.isArray(saved)
    || Object.keys(values).some(key => JSON.stringify(saved[key]) !== JSON.stringify(values[key]))) {
    return { kind: 'unknown' };
  }
  return { kind: 'ok', values: saved, schema: null };
}
