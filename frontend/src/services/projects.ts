/**
 * 项目目录与生命周期（Figma 附录 A：007 项目切换器 / 008 新建项目 / 009 删除确认）。
 *
 * 三条界线：
 * - 目录里的两个数字（对话数 / 文稿数）是**服务端**数的，前端不许拿当前分页的条数当总数；
 * - 「未命名项目」是**另一类**东西：它是可认领的隐式项目，不是可删的项目，界面必须分开画；
 * - 删除是不可撤销的，服务端要求 `confirm=true`；界面的二次确认不是装饰。
 */

import {
  isTransportFailure as isTransport,
  numberOr,
  responseMessage as reason,
  sendJson as send,
  stringOr,
  type Failure,
  type Unauthorized,
} from './httpClient';
import { clearDeletedPlotCache } from './recovery';

export type { Failure, Unauthorized };
export type Refused = { kind: 'refused'; message: string; code?: string };

export interface ProjectSummary {
  id: string;
  name: string;
  description: string;
  /** 隐式项目（还没有名字）不会出现在可切换列表里，而是出现在 unclaimed 那一栏。 */
  isImplicit: boolean;
  conversations: number;
  documents: number;
}

export interface UnclaimedProject {
  id: string;
  hasStoryData: boolean;
  conversations: number;
  documents: number;
}

export interface ProjectCatalog {
  projects: ProjectSummary[];
  unclaimed: UnclaimedProject[];
  /** 后端报告的工作区绝对路径；旧服务端没有这个字段时为空。 */
  workspaceRoot?: string | null;
}

const BASE = '/api/story/projects';

function summaryOf(payload: unknown): ProjectSummary | null {
  const row = payload as Record<string, unknown> | null;
  if (!row || typeof row.id !== 'string' || !row.id.trim()) return null;
  return {
    id: row.id,
    name: stringOr(row.name),
    description: stringOr(row.description),
    isImplicit: row.is_implicit === true || row.is_implicit === 1,
    conversations: numberOr(row.conversations),
    documents: numberOr(row.documents),
  };
}

/**
 * 同一时刻的并发读只发一次请求（2026-11-22 审计 P2-8）。
 *
 * 首屏 `App` 与 `ProjectSetupDialog` 会同时要目录，两次都打同一个接口、同一份数据。
 * 这里只合并**在途**的那一次：读完之后立刻清掉，所以下一次调用仍然真的重新请求
 * （目录会变，缓存过期数据比多一个往返更糟）。失败也不留 —— 下一次要重新试。
 */
let catalogInFlight: Promise<
  { kind: 'ok'; catalog: ProjectCatalog } | Unauthorized | Failure
> | null = null;

/**
 * 刚读完的目录（2026-11-23 第三轮审计 P3）。
 *
 * 在途去重挡不住**串行**的重复读：`App` 与 `ProjectSwitcher` 各自 `useEffect` 读一次，
 * 第一次读完之后第二次又发 —— 冷启动 8 个 API 调用里 2 个是同一个目录请求。
 *
 * 这里留一个很短的窗口（1 秒）：同一轮渲染里的重复读合并，但过了窗口仍然真的重新请求
 * （目录会变，缓存过期数据比多一个往返更糟）。失败**不**进窗口 —— 下一次要重新试。
 */
const CATALOG_REUSE_MS = 1000;
let catalogRecent: {
  at: number;
  value: { kind: 'ok'; catalog: ProjectCatalog } | Unauthorized | Failure;
} | null = null;

export function fetchProjectCatalog(): Promise<
  { kind: 'ok'; catalog: ProjectCatalog } | Unauthorized | Failure
> {
  if (catalogInFlight) return catalogInFlight;
  if (catalogRecent && Date.now() - catalogRecent.at < CATALOG_REUSE_MS) {
    return Promise.resolve(catalogRecent.value);
  }
  const request = readProjectCatalog()
    .then((value) => {
      // 只有成功才进窗口：失败要让下一次重新试。
      if (catalogInFlight === request && value.kind === 'ok') catalogRecent = { at: Date.now(), value };
      return value;
    })
    .finally(() => {
      if (catalogInFlight === request) catalogInFlight = null;
    });
  catalogInFlight = request;
  return request;
}

/** 新建/认领/删除之后必须让下一次读真的打到服务端。 */
export function invalidateProjectCatalog(): void {
  catalogInFlight = null;
  catalogRecent = null;
}

async function readProjectCatalog(): Promise<
  { kind: 'ok'; catalog: ProjectCatalog } | Unauthorized | Failure
> {
  const result = await send('GET', BASE);
  if (isTransport(result)) return result;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const body = (result.payload ?? {}) as Record<string, unknown>;
  const invalid = { kind: 'failed', detail: '无法核对项目列表，请刷新后重试。' } as const;
  const pending = body.unclaimed_projects === undefined ? [] : body.unclaimed_projects;
  if (!Array.isArray(body.projects) || !Array.isArray(pending)) return invalid;
  const projects: ProjectSummary[] = [];
  for (const entry of body.projects) {
    const project = summaryOf(entry);
    if (!project) return invalid;
    projects.push(project);
  }
  const unclaimed: UnclaimedProject[] = [];
  for (const row of pending) {
    if (typeof row?.id !== 'string' || !row.id.trim()) return invalid;
    unclaimed.push({
      id: row.id,
      hasStoryData: row.has_story_data === true,
      conversations: numberOr(row.conversations),
      documents: numberOr(row.documents),
    });
  }
  const workspaceRoot = typeof body.workspace_root === 'string' && body.workspace_root
    ? body.workspace_root
    : null;
  return { kind: 'ok', catalog: { projects, unclaimed, workspaceRoot } };
}

export type ProjectWriteResult =
  | { kind: 'ok'; project: ProjectSummary }
  | Refused
  | Unauthorized
  | Failure;

async function writeProject(url: string, id: string, body: { name: string; description: string; project_id?: string }): Promise<ProjectWriteResult> {
  const result = await send('POST', url, body);
  invalidateProjectCatalog();
  if (isTransport(result)) return result;
  const unknown = { kind: 'failed', detail: '无法确认保存结果，请核对项目列表。' } as const;
  if (result.response.status >= 500) return unknown;
  if (result.response.status >= 400) {
    const code = (result.payload as { detail?: { code?: string } } | null)?.detail?.code;
    return { kind: 'refused', message: reason(result.payload), code };
  }
  const project = summaryOf(result.payload);
  if (!result.response.ok || !project || (id && project.id !== id) || project.isImplicit
      || !project.name.trim() || project.name !== body.name.trim()) return unknown;
  return { kind: 'ok', project };
}

export function createProject(args: { projectId?: string; name: string; description?: string }) {
  return writeProject(BASE, args.projectId?.trim() ?? '', {
    project_id: args.projectId ?? '',
    name: args.name,
    description: args.description ?? '',
  });
}

export function claimProject(projectId: string, args: { name: string; description?: string }) {
  return writeProject(`${BASE}/${encodeURIComponent(projectId)}/claim`, projectId, {
    name: args.name,
    description: args.description ?? '',
  });
}

/**
 * 删除一个项目。`confirm: true` 是服务端的硬要求 —— 少了它，服务端会拒，
 * 而后端那样设计是对的：一次误点不该把磁盘上的文件带走。
 */
export async function deleteProject(projectId: string): Promise<{ kind: 'ok' } | Refused | Unauthorized | Failure> {
  const result = await send('DELETE', `${BASE}/${encodeURIComponent(projectId)}`, { confirm: true });
  invalidateProjectCatalog();
  const unknown = { kind: 'failed', detail: '无法核对项目删除结果，请刷新项目列表。' } as const;
  if (isTransport(result)) return result.kind === 'unauthorized' ? result : unknown;
  if (result.response.status >= 500) return unknown;
  if (result.response.status >= 400) {
    const code = (result.payload as { detail?: { code?: string } } | null)?.detail?.code;
    return { kind: 'refused', message: reason(result.payload), code };
  }
  const receipt = result.payload as { deleted?: boolean; project_id?: string; id?: string } | null;
  if (!result.response.ok || receipt?.deleted !== true || (receipt.project_id ?? receipt.id) !== projectId) {
    return unknown;
  }
  // 浏览器存储不可用时不能将已成功的服务端删除误报为失败。
  await clearDeletedPlotCache(projectId).catch(() => {});
  return { kind: 'ok' };
}
