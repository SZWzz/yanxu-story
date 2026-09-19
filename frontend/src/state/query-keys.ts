/**
 * query key 约定：**项目作用域的 key 必须含 projectId**。
 *
 * 这是设计 §8.1 的核心机制——项目隔离从「必须小心遵守」变成结构性不可能违反：
 * 切换项目时旧 key 自然失效，串数据的 bug 无法构造出来。
 * 集中定义还有一个好处：`oracle` 断言「请求带对了 project_id」时，键与请求是同一处来源。
 */
export const projectKeys = {
  list: () => ["projects"] as const,
  notes: (projectId: string) => ["notes", projectId] as const,
  folders: (projectId: string) => ["folders", projectId] as const,
  templates: (projectId: string) => ["templates", projectId] as const,
  note: (projectId: string, path: string) => ["note", projectId, path] as const,
};
