/**
 * 工作位置提示（B06 / Plan F05 归并项）。
 *
 * 这里**只**存恢复导航需要的 ID：项目、工作面、会话、蓝图作用域。刻意不存正文、不存
 * hash、不存版本「权威证明」、不存 provider 信息 —— 位置提示不是数据来源，它只是「作者上
 * 次站在哪里」。恢复动作也不得启动任务、不得打开 SSE、不得不经校验就把会话改绑到别的章。
 *
 * 版本号是格式的一部分：读不认识的版本就当作没有提示，而不是猜着读。
 */

import type { WorkspaceSection } from '../domain/workspace';

export const WORKSPACE_LOCATION_KEY = 'storyide:workspace-location';
export const WORKSPACE_LOCATION_VERSION = 1;

const SECTIONS: readonly WorkspaceSection[] = ['task', 'stage', 'story', 'graph', 'blueprint', 'plot', 'delivery'];

export interface WorkspaceLocationHint {
  v: typeof WORKSPACE_LOCATION_VERSION;
  projectId: string;
  section: WorkspaceSection;
  sessionId: string | null;
  blueprintScopeKey: string | null;
}

function isSection(value: unknown): value is WorkspaceSection {
  return typeof value === 'string' && (SECTIONS as readonly string[]).includes(value);
}

/**
 * 规范化一条提示；读不懂就返回 null（宁可回到默认工作面，也不打开错的项目/任务）。
 *
 * 旧格式（只有 `projectId` + `taskId`，没有版本号）迁移成 v1 的 task 位置：旧记录里没有
 * 工作面概念，而「任务」正是当年的默认面。
 */
export function parseWorkspaceLocation(raw: unknown): WorkspaceLocationHint | null {
  if (typeof raw === 'string') {
    try {
      return parseWorkspaceLocation(JSON.parse(raw));
    } catch {
      return null;
    }
  }
  if (!raw || typeof raw !== 'object') return null;
  const row = raw as Record<string, unknown>;
  const projectId = typeof row.projectId === 'string' ? row.projectId.trim() : '';
  if (!projectId) return null;

  if (row.v === WORKSPACE_LOCATION_VERSION) {
    return {
      v: WORKSPACE_LOCATION_VERSION,
      projectId,
      section: isSection(row.section) ? row.section : 'task',
      sessionId: typeof row.sessionId === 'string' && row.sessionId ? row.sessionId : null,
      blueprintScopeKey:
        typeof row.blueprintScopeKey === 'string' && row.blueprintScopeKey ? row.blueprintScopeKey : null,
    };
  }

  // 迁移：旧记录没有 v，字段名是 taskId。
  if (row.v === undefined && (typeof row.taskId === 'string' || row.taskId === null)) {
    return {
      v: WORKSPACE_LOCATION_VERSION,
      projectId,
      section: 'task',
      sessionId: typeof row.taskId === 'string' && row.taskId ? row.taskId : null,
      blueprintScopeKey: null,
    };
  }
  return null;
}

type StorageLike = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>;

function storageOf(explicit?: StorageLike | null): StorageLike | null {
  if (explicit) return explicit;
  try {
    return globalThis.localStorage ?? null;
  } catch {
    return null;
  }
}

export function readWorkspaceLocation(storage?: StorageLike | null): WorkspaceLocationHint | null {
  const target = storageOf(storage);
  if (!target) return null;
  try {
    return parseWorkspaceLocation(target.getItem(WORKSPACE_LOCATION_KEY));
  } catch {
    return null;
  }
}

export function writeWorkspaceLocation(
  hint: Omit<WorkspaceLocationHint, 'v'> & { v?: number },
  storage?: StorageLike | null,
): void {
  const target = storageOf(storage);
  if (!target) return;
  try {
    target.setItem(
      WORKSPACE_LOCATION_KEY,
      JSON.stringify({ ...hint, v: WORKSPACE_LOCATION_VERSION }),
    );
  } catch {
    // 存储被禁用（隐私模式）不该让导航崩掉：只是没有恢复而已。
  }
}

export function clearWorkspaceLocation(storage?: StorageLike | null): void {
  const target = storageOf(storage);
  if (!target) return;
  try {
    target.removeItem(WORKSPACE_LOCATION_KEY);
  } catch {
    // 同上。
  }
}

/**
 * 会话是否还能恢复：只有在**已加载的同一项目任务**里见过这个 id 才认。
 * 归档/别的项目/目录还没读回来，都按「不恢复会话」处理，不自动新建任务。
 */
export function sessionStillPresent(
  hint: WorkspaceLocationHint,
  tasks: readonly { id: string; archived?: boolean }[],
): boolean {
  if (!hint.sessionId) return false;
  return tasks.some((task) => task.id === hint.sessionId && !task.archived);
}
