/**
 * 外部工具（MCP）设置 API 客户端。
 *
 * 三条与后端合同一致的纪律：
 * * 秘密只写：草稿里的 `secrets` 只出现在保存请求里，读回来的只有 `secret_present`；
 * * 保存配置**不**触发发现或连接（发现是单独的显式动作）；
 * * 写入用 `expected_revision` CAS，冲突作为 `conflict` 返回，不静默覆盖。
 */

export type McpTransport = 'stdio' | 'streamable_http';

export interface McpServerSummary {
  server_id: string;
  display_name: string;
  transport: McpTransport;
  protocol: string;
  enabled: boolean;
  revision: number;
  store_revision: number;
  command: string | null;
  args: string[];
  cwd: string | null;
  env: Record<string, string>;
  secret_env: string[];
  inherit_default_environment: boolean;
  url: string | null;
  secret_headers: string[];
  allow_loopback_http: boolean;
  limits: Record<string, number>;
  secret_present: Record<string, boolean>;
}

export interface McpServerDraft {
  server_id: string;
  display_name: string;
  transport: McpTransport;
  protocol: string;
  enabled: boolean;
  command?: string;
  args?: string[];
  cwd?: string | null;
  env?: Record<string, string>;
  secret_env?: string[];
  inherit_default_environment?: boolean;
  url?: string | null;
  secret_headers?: string[];
  allow_loopback_http?: boolean;
  secrets?: Record<string, string | null>;
}

export interface McpDiscoveredTool {
  name: string;
  title?: string | null;
  description: string;
  schema_ok: boolean;
  schema_error: string;
  annotations?: Record<string, unknown>;
}

export interface McpDiscovery {
  server_id: string;
  transport: McpTransport;
  protocol: string;
  complete: boolean;
  pages_read: number;
  duration_seconds: number;
  tools: McpDiscoveredTool[];
  excluded: string[];
}

export type McpStatusState =
  | 'disabled'
  | 'dependency_missing'
  | 'idle'
  | 'live'
  | 'stale'
  | 'failed'
  | 'not_configured';

export interface McpStatus {
  server_id: string;
  state: McpStatusState;
  reason: string;
  sdk_available: boolean;
  last_error: string;
  install_hint: string;
  connection_generation: number | null;
  runtime_generation: number;
  secret_present: Record<string, boolean>;
}

export interface McpVerification {
  /** 与该写工具同服务的**只读**工具；核对只调它，绝不重跑写。 */
  remote_name: string;
  /** 核对工具的实参：`{"<参数名>": "$<原调用参数名>"}` 或字面量。 */
  arguments: Record<string, string | number | boolean | null>;
  /** 什么算"已落地"：取 `field`（可空=整个结构化结果）与阈值/等值比较。 */
  applied_when: { field?: string; at_least?: number; equals?: unknown };
}

export interface McpToolBinding {
  remote_name: string;
  effects: Array<'read' | 'write' | 'propose'>;
  execution_mode: 'parallel' | 'sequential';
  policy_revision: string;
  verification?: McpVerification;
}

export interface ProjectMcpGrant {
  server_id: string;
  enabled: boolean;
  revision: number;
  policy_revision: string;
  bindings: McpToolBinding[];
  updated_at: string;
}

export type McpResult<T> =
  | { kind: 'ok'; value: T }
  | { kind: 'unauthorized' }
  | { kind: 'failed'; detail: string }
  | { kind: 'refused'; message: string; status: number };

async function send(
  path: string,
  method: string,
  body?: unknown,
): Promise<
  | { response: Response; payload: unknown }
  | { kind: 'unauthorized' }
  | { kind: 'failed'; detail: string }
> {
  let response: Response;
  try {
    response = await fetch(path, {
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
  const payload: unknown = await response.json().catch(() => null);
  return { response, payload };
}

function detailOf(payload: unknown): string {
  const detail = (payload as { detail?: unknown } | null)?.detail;
  if (typeof detail === 'string') return detail;
  return '请求失败';
}

function serverOf(raw: unknown): McpServerSummary | null {
  const body = raw as Record<string, unknown> | null;
  if (!body || typeof body.server_id !== 'string' || typeof body.transport !== 'string') return null;
  const present = body.secret_present;
  return {
    server_id: body.server_id,
    display_name: typeof body.display_name === 'string' ? body.display_name : body.server_id,
    transport: body.transport === 'streamable_http' ? 'streamable_http' : 'stdio',
    protocol: typeof body.protocol === 'string' ? body.protocol : '2025-11-25',
    enabled: body.enabled !== false,
    revision: Number(body.revision ?? 1),
    store_revision: Number(body.store_revision ?? 0),
    command: typeof body.command === 'string' ? body.command : null,
    args: Array.isArray(body.args) ? body.args.map(String) : [],
    cwd: typeof body.cwd === 'string' ? body.cwd : null,
    env: (body.env && typeof body.env === 'object' ? body.env : {}) as Record<string, string>,
    secret_env: Array.isArray(body.secret_env) ? body.secret_env.map(String) : [],
    inherit_default_environment: body.inherit_default_environment !== false,
    url: typeof body.url === 'string' ? body.url : null,
    secret_headers: Array.isArray(body.secret_headers) ? body.secret_headers.map(String) : [],
    allow_loopback_http: body.allow_loopback_http === true,
    limits: (body.limits && typeof body.limits === 'object' ? body.limits : {}) as Record<string, number>,
    secret_present: (present && typeof present === 'object' ? present : {}) as Record<string, boolean>,
  };
}

export async function fetchMcpServers(): Promise<
  McpResult<{ store_revision: number; servers: McpServerSummary[] }>
> {
  const result = await send('/api/mcp/servers', 'GET');
  if ('kind' in result) return result;
  if (!result.response.ok) {
    return { kind: 'refused', message: detailOf(result.payload), status: result.response.status };
  }
  const body = result.payload as { store_revision?: unknown; servers?: unknown } | null;
  const servers = Array.isArray(body?.servers)
    ? body.servers.map(serverOf).filter((item): item is McpServerSummary => item !== null)
    : [];
  return {
    kind: 'ok',
    value: { store_revision: Number(body?.store_revision ?? 0), servers },
  };
}

export async function saveMcpServer(
  draft: McpServerDraft,
  options: { expectedRevision?: number } = {},
): Promise<McpResult<McpServerSummary>> {
  const editing = options.expectedRevision !== undefined;
  const result = await send(
    editing ? `/api/mcp/servers/${encodeURIComponent(draft.server_id)}` : '/api/mcp/servers',
    editing ? 'PUT' : 'POST',
    editing ? { ...draft, expected_revision: options.expectedRevision } : draft,
  );
  if ('kind' in result) return result;
  if (!result.response.ok) {
    return { kind: 'refused', message: detailOf(result.payload), status: result.response.status };
  }
  const server = serverOf(result.payload);
  return server ? { kind: 'ok', value: server } : { kind: 'failed', detail: 'malformed response' };
}

export async function deleteMcpServer(
  serverId: string,
  expectedRevision: number,
): Promise<McpResult<{ server_id: string; revoked_grants: number }>> {
  const result = await send(
    `/api/mcp/servers/${encodeURIComponent(serverId)}?expected_revision=${expectedRevision}`,
    'DELETE',
  );
  if ('kind' in result) return result;
  if (!result.response.ok) {
    return { kind: 'refused', message: detailOf(result.payload), status: result.response.status };
  }
  const body = result.payload as { revoked_grants?: unknown } | null;
  return { kind: 'ok', value: { server_id: serverId, revoked_grants: Number(body?.revoked_grants ?? 0) } };
}

export async function discoverMcpServer(serverId: string): Promise<McpResult<McpDiscovery>> {
  const result = await send(`/api/mcp/servers/${encodeURIComponent(serverId)}/discover`, 'POST');
  if ('kind' in result) return result;
  if (!result.response.ok) {
    return { kind: 'refused', message: detailOf(result.payload), status: result.response.status };
  }
  const body = result.payload as Record<string, unknown> | null;
  const tools = Array.isArray(body?.tools)
    ? (body?.tools as Array<Record<string, unknown>>).map((tool) => ({
        name: String(tool.name ?? ''),
        title: typeof tool.title === 'string' ? tool.title : null,
        description: typeof tool.description === 'string' ? tool.description : '',
        schema_ok: tool.schema_ok !== false,
        schema_error: typeof tool.schema_error === 'string' ? tool.schema_error : '',
        annotations: (tool.annotations ?? {}) as Record<string, unknown>,
      }))
    : [];
  return {
    kind: 'ok',
    value: {
      server_id: String(body?.server_id ?? serverId),
      transport: (body?.transport === 'streamable_http' ? 'streamable_http' : 'stdio') as McpTransport,
      protocol: String(body?.protocol ?? ''),
      complete: body?.complete !== false,
      pages_read: Number(body?.pages_read ?? 1),
      duration_seconds: Number(body?.duration_seconds ?? 0),
      tools,
      excluded: Array.isArray(body?.excluded) ? (body?.excluded as unknown[]).map(String) : [],
    },
  };
}

export async function fetchMcpStatus(serverId: string): Promise<McpResult<McpStatus>> {
  const result = await send(`/api/mcp/servers/${encodeURIComponent(serverId)}/status`, 'GET');
  if ('kind' in result) return result;
  if (!result.response.ok) {
    return { kind: 'refused', message: detailOf(result.payload), status: result.response.status };
  }
  const body = result.payload as Record<string, unknown> | null;
  return {
    kind: 'ok',
    value: {
      server_id: String(body?.server_id ?? serverId),
      state: String(body?.state ?? 'idle') as McpStatusState,
      reason: String(body?.reason ?? ''),
      sdk_available: body?.sdk_available === true,
      last_error: typeof body?.last_error === 'string' ? body.last_error : '',
      install_hint: typeof body?.install_hint === 'string' ? body.install_hint : '',
      connection_generation:
        typeof body?.connection_generation === 'number' ? body.connection_generation : null,
      runtime_generation: Number(body?.runtime_generation ?? 0),
      secret_present: (body?.secret_present && typeof body.secret_present === 'object'
        ? body.secret_present
        : {}) as Record<string, boolean>,
    },
  };
}

export async function fetchProjectMcpBindings(
  projectId: string,
): Promise<McpResult<{ project_id: string; servers: ProjectMcpGrant[] }>> {
  const result = await send(`/api/projects/${encodeURIComponent(projectId)}/mcp-bindings`, 'GET');
  if ('kind' in result) return result;
  if (!result.response.ok) {
    return { kind: 'refused', message: detailOf(result.payload), status: result.response.status };
  }
  const body = result.payload as { project_id?: unknown; servers?: unknown } | null;
  const servers = Array.isArray(body?.servers)
    ? (body.servers as Array<Record<string, unknown>>).map((item) => ({
        server_id: String(item.server_id ?? ''),
        enabled: item.enabled === true,
        revision: Number(item.revision ?? 0),
        policy_revision: String(item.policy_revision ?? '1'),
        bindings: Array.isArray(item.bindings)
          ? (item.bindings as Array<Record<string, unknown>>).map((binding) => ({
              remote_name: String(binding.remote_name ?? ''),
              effects: Array.isArray(binding.effects) ? binding.effects.map(String) : [],
              execution_mode: String(binding.execution_mode ?? 'parallel'),
              policy_revision: String(binding.policy_revision ?? '1'),
            }))
          : [],
        updated_at: String(item.updated_at ?? ''),
      })) as ProjectMcpGrant[]
    : [];
  return { kind: 'ok', value: { project_id: String(body?.project_id ?? projectId), servers } };
}

export async function saveProjectMcpBinding(
  projectId: string,
  payload: {
    server_id: string;
    enabled: boolean;
    bindings: McpToolBinding[];
    expected_revision: number;
    policy_revision?: string;
  },
): Promise<McpResult<ProjectMcpGrant[]>> {
  const result = await send(`/api/projects/${encodeURIComponent(projectId)}/mcp-bindings`, 'PUT', payload);
  if ('kind' in result) return result;
  if (!result.response.ok) {
    return { kind: 'refused', message: detailOf(result.payload), status: result.response.status };
  }
  const body = result.payload as { servers?: unknown } | null;
  const servers = Array.isArray(body?.servers)
    ? (body.servers as Array<Record<string, unknown>>).map((item) => ({
        server_id: String(item.server_id ?? ''),
        enabled: item.enabled === true,
        revision: Number(item.revision ?? 0),
        policy_revision: String(item.policy_revision ?? '1'),
        bindings: Array.isArray(item.bindings)
          ? (item.bindings as Array<Record<string, unknown>>).map((binding) => ({
              remote_name: String(binding.remote_name ?? ''),
              effects: Array.isArray(binding.effects) ? binding.effects.map(String) : [],
              execution_mode: String(binding.execution_mode ?? 'parallel'),
              policy_revision: String(binding.policy_revision ?? '1'),
            }))
          : [],
        updated_at: String(item.updated_at ?? ''),
      })) as ProjectMcpGrant[]
    : [];
  return { kind: 'ok', value: servers };
}
