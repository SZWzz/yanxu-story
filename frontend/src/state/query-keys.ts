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

/**
 * 故事域的资源名，**逐字**取自设计 §2.1 与 G1 的那一串。
 *
 * `proposals` 两条按 status 分 key（`proposals-pending` / `proposals-accepted`）：
 * 旧版 `loadStoryState()` 发的是两条不同查询串的 `GET /api/story/proposals`
 * （`app.js:2571-2572`），合成一条就会让 oracle 的逐位比对少一条请求。
 */
export type StoryResource =
  | "project"
  | "chapters"
  | "entities"
  | "relation-types"
  | "relationships"
  | "proposals-pending"
  | "proposals-accepted"
  | "diagnostics"
  | "commits"
  | "rules";

/**
 * 故事域的 query key：一律 `['story', projectId, <resource>]`。
 *
 * `projectId` 在**每一位上都必填**（可以是空串，但键的形状不变）。空串的 query 靠
 * `enabled: Boolean(projectId)` 门控（G4：`GET /api/story/project` 缺 project_id 会**写库**），
 * 所以「键含 projectId」与「query 被门控」两条必须同时成立才安全。
 */
/** 键的统一构造点：具名那十条只是它的别名，同一串字面量不写第二遍。 */
function storyResourceKey<TResource extends StoryResource>(projectId: string, resource: TResource) {
  return ["story", projectId, resource] as const;
}

export const storyKeys = {
  /** 项目作用域的公共前缀：写后整组失效与切项目时清缓存都用它。 */
  all: (projectId: string) => ["story", projectId] as const,
  /** 通用形态，给「按资源名拼 key」的循环用（十条 query 描述符就是它生成的）。 */
  resource: storyResourceKey,
  project: (projectId: string) => storyResourceKey(projectId, "project"),
  chapters: (projectId: string) => storyResourceKey(projectId, "chapters"),
  entities: (projectId: string) => storyResourceKey(projectId, "entities"),
  relationTypes: (projectId: string) => storyResourceKey(projectId, "relation-types"),
  relationships: (projectId: string) => storyResourceKey(projectId, "relationships"),
  proposalsPending: (projectId: string) => storyResourceKey(projectId, "proposals-pending"),
  proposalsAccepted: (projectId: string) => storyResourceKey(projectId, "proposals-accepted"),
  diagnostics: (projectId: string) => storyResourceKey(projectId, "diagnostics"),
  commits: (projectId: string) => storyResourceKey(projectId, "commits"),
  rules: (projectId: string) => storyResourceKey(projectId, "rules"),
};
