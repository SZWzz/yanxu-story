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
  /**
   * **保留位——本切片没有任何调用方，且不得有。**
   *
   * 这个键就是「把当前文档放进 query cache」的那把钥匙，而设计 §8.2 记录在案的丢字
   * 缺陷正是那样发生的：保存 → revision 变化 → 重新拉取 → 覆盖作者的缓冲区。
   * 因此当前文档由 `@app/state/document-session` 持有：**只在打开时读一次**
   * （`DocumentSurface` 直接调 `documentService.read`，结果交给会话 store）、
   * **只在保存时写**，全程不进 React Query。
   *
   * 这把键在 Task 2 就落地了（当时计划写的是「留到 Task 7 才定义」，实现提前加上了），
   * Task 7 的处置是**保留并补上这条规则**——它在本切片依然没有调用方，而且按设计不该有。
   * `document-session.test.ts` 与 `DocumentSurface.test.tsx` 里各有一条读源码的结构断言，
   * 钉住「正文的读写路径上没有 react-query」。
   */
  note: (projectId: string, path: string) => ["note", projectId, path] as const,
};
