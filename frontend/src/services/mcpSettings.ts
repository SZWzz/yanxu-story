/**
 * 外部工具（MCP）设置 API 客户端。
 *
 * 三条与后端合同一致的纪律：
 * * 秘密只写：草稿里的 `secrets` 只出现在保存请求里，读回来的只有 `secret_present`；
 * * 保存配置**不**触发发现或连接（发现是单独的显式动作）；
 * * 更新按 expected_revision 防止覆盖。冲突返回 409，结果未知时只重新读取。
 */

import { sendJson as send } from './httpClient';
import { matchingBindings, projectGrants } from './mcpGrantValidation';
import { matchesServer, serverOf } from './mcpServerValidation';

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
  arguments: Record<string, string | number | boolean | null | { from_argument: string } | { literal: unknown }>;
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
  | { kind: 'unknown'; detail: string }
  | { kind: 'failed'; detail: string }
  | { kind: 'refused'; message: string; status: number };

function unconfirmed() {
  return { kind: 'unknown' as const, detail: '更改结果未确认，请先重新读取设置。' };
}

async function write(method: 'POST' | 'PUT' | 'DELETE', url: string, body?: unknown) {
  const sent = await send(method, url, body);
  if ('kind' in sent) return sent.kind === 'failed' ? unconfirmed() : sent;
  if (sent.response.status === 408 || sent.response.status >= 500) return unconfirmed();
  return sent;
}

function detailOf(payload: unknown): string {
  const detail = (payload as { detail?: unknown } | null)?.detail;
  if (typeof detail === 'string') return detail;
  return '请求失败';
}

export async function fetchMcpServers(): Promise<
  McpResult<{ store_revision: number; servers: McpServerSummary[] }>
> {
  const result = await send('GET', '/api/mcp/servers');
  if ('kind' in result) return result;
  if (!result.response.ok) {
    return { kind: 'refused', message: detailOf(result.payload), status: result.response.status };
  }
  const body = result.payload as { store_revision?: unknown; servers?: unknown } | null;
  if (!Array.isArray(body?.servers) || typeof body.store_revision !== 'number' || !Number.isSafeInteger(body.store_revision)) {
    return { kind: 'failed', detail: '未读取到完整的外部服务列表。' };
  }
  const servers = body.servers.map(serverOf);
  if (servers.some(server => !server || server.store_revision !== body.store_revision)
    || new Set(servers.map(server => server?.server_id)).size !== servers.length) {
    return { kind: 'failed', detail: '外部服务配置不完整。' };
  }
  return { kind: 'ok', value: { store_revision: body.store_revision, servers: servers as McpServerSummary[] } };
}

export async function saveMcpServer(
  draft: McpServerDraft,
  options: { expectedRevision?: number } = {},
): Promise<McpResult<McpServerSummary>> {
  const editing = options.expectedRevision !== undefined;
  const result = await write(
    editing ? 'PUT' : 'POST',
    editing ? `/api/mcp/servers/${encodeURIComponent(draft.server_id)}` : '/api/mcp/servers',
    editing ? { ...draft, expected_revision: options.expectedRevision } : draft,
  );
  if ('kind' in result) return result;
  if (!result.response.ok) {
    return { kind: 'refused', message: detailOf(result.payload), status: result.response.status };
  }
  const server = serverOf(result.payload);
  if (!server || !matchesServer(server, draft)
    || (options.expectedRevision !== undefined && server.store_revision <= options.expectedRevision)) return unconfirmed();
  return { kind: 'ok', value: server };
}

export async function deleteMcpServer(
  serverId: string,
  expectedRevision: number,
): Promise<McpResult<{ server_id: string; revoked_grants: number }>> {
  const result = await write(
    'DELETE',
    `/api/mcp/servers/${encodeURIComponent(serverId)}?expected_revision=${expectedRevision}`,
  );
  if ('kind' in result) return result;
  if (!result.response.ok) {
    return { kind: 'refused', message: detailOf(result.payload), status: result.response.status };
  }
  const body = result.payload as Record<string, unknown> | null;
  if (body?.server_id !== serverId || body.deleted !== true || typeof body.revoked_grants !== 'number'
    || !Number.isSafeInteger(body.revoked_grants) || body.revoked_grants < 0) return unconfirmed();
  return { kind: 'ok', value: { server_id: serverId, revoked_grants: body.revoked_grants } };
}

export async function discoverMcpServer(serverId: string): Promise<McpResult<McpDiscovery>> {
  const result = await send('POST', `/api/mcp/servers/${encodeURIComponent(serverId)}/discover`);
  if ('kind' in result) return result;
  if (!result.response.ok) {
    return { kind: 'refused', message: detailOf(result.payload), status: result.response.status };
  }
  const body = result.payload as Record<string, unknown> | null;
  if (body?.server_id !== serverId || body.complete !== true
    || (body.transport !== 'stdio' && body.transport !== 'streamable_http')
    || !Array.isArray(body.tools) || !body.tools.every(tool => tool && typeof tool.name === 'string'
      && tool.name.trim() && typeof tool.schema_ok === 'boolean')
    || new Set(body.tools.map(item => item.name)).size !== body.tools.length) {
    return { kind: 'failed', detail: '工具目录不完整，请重新获取后再授权。' };
  }
  const tools = (body.tools as Array<Record<string, unknown>>).map((tool) => ({
    name: String(tool.name ?? ''),
    title: typeof tool.title === 'string' ? tool.title : null,
    description: typeof tool.description === 'string' ? tool.description : '',
    schema_ok: tool.schema_ok !== false,
    schema_error: typeof tool.schema_error === 'string' ? tool.schema_error : '',
    annotations: (tool.annotations ?? {}) as Record<string, unknown>,
  }));
  return {
    kind: 'ok',
    value: {
      server_id: serverId,
      transport: body.transport,
      protocol: String(body?.protocol ?? ''),
      complete: true,
      pages_read: Number(body?.pages_read ?? 1),
      duration_seconds: Number(body?.duration_seconds ?? 0),
      tools,
      excluded: Array.isArray(body?.excluded) ? (body?.excluded as unknown[]).map(String) : [],
    },
  };
}

export async function fetchMcpStatus(serverId: string): Promise<McpResult<McpStatus>> {
  const result = await send('GET', `/api/mcp/servers/${encodeURIComponent(serverId)}/status`);
  if ('kind' in result) return result;
  if (!result.response.ok) {
    return { kind: 'refused', message: detailOf(result.payload), status: result.response.status };
  }
  const body = result.payload as Record<string, unknown> | null;
  if (body?.server_id !== serverId || typeof body.state !== 'string'
    || !['disabled', 'dependency_missing', 'idle', 'live', 'stale', 'failed', 'not_configured'].includes(body.state)) {
    return { kind: 'failed', detail: '无法确认服务状态。' };
  }
  return {
    kind: 'ok',
    value: {
      server_id: serverId,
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
  const result = await send('GET', `/api/projects/${encodeURIComponent(projectId)}/mcp-bindings`);
  if ('kind' in result) return result;
  if (!result.response.ok) {
    return { kind: 'refused', message: detailOf(result.payload), status: result.response.status };
  }
  const servers = projectGrants(result.payload, projectId);
  if (!servers) return { kind: 'failed', detail: '本项目的工具授权无法核对。' };
  return { kind: 'ok', value: { project_id: projectId, servers } };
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
  const result = await write('PUT', `/api/projects/${encodeURIComponent(projectId)}/mcp-bindings`, payload);
  if ('kind' in result) return result;
  if (!result.response.ok) {
    return { kind: 'refused', message: detailOf(result.payload), status: result.response.status };
  }
  const servers = projectGrants(result.payload, projectId);
  const grant = servers?.find(item => item.server_id === payload.server_id);
  if (!servers || !grant || grant.enabled !== payload.enabled || grant.revision !== payload.expected_revision + 1
    || grant.policy_revision !== (payload.policy_revision ?? '1')
    || !matchingBindings(grant.bindings, payload.bindings)) return unconfirmed();
  return { kind: 'ok', value: servers };
}
