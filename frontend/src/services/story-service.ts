import { t } from "@app/i18n";
import { ApiClient, ApiError } from "@app/services/api-client";
import { storyKeys, type StoryResource } from "@app/state/query-keys";

/**
 * 故事域服务层：旧版 `storyRequest`（`app.js:2402-2437`）的等价搬运。
 *
 * 六条语义逐条来自那 36 行，一条都不能少（设计 §2.4）：
 * 1. 路径按**第一个** `?` 拆成 resource 与查询串（`:2403`），拼 URL 时用的仍是整段原始路径（`:2412`）；
 * 2. 以 `projects` 开头的路径**不拼** `project_id`（`:2404`）——那批端点是跨项目的目录/创建/认领/删除；
 * 3. 项目作用域的请求在没有活动项目时**本地抛错、不发请求**（`:2405-2407`）；
 * 4. `project_id` 用 `&`/`?` 正确拼接并 `encodeURIComponent`（`:2408-2410`）；
 * 5. 非 2xx 把后端 `detail` **原样**变成 `Error.message`（`:2422-2425`），
 *    `detail` 是对象时取 `message`、再取 `code`，都没有才用带状态码的兜底文案；
 * 6. GET 的并发去重语义——**由 query key 承担，不在这里手写 map**（设计 §2.1「搬运语义、不搬运实现」）。
 *
 * 第 5 条是承重的：故事域所有校验失败一律 400 + detail 原文（`backend/main.py:1088-1090`），
 * 旧版的冲突判定就是 `(error.message || '').includes('revision conflict')`（`app.js:5867`）。
 * 所以 message 必须**逐字承载**后端文案；本文件也刻意不按状态码分支（后端没有那条码分支可对应）。
 *
 * 纪律：不 import store、不发事件、不碰 DOM、不裸调网络（一律经 `ApiClient`）。
 */

/** 只带取消信号的请求选项（硬纪律 3：迟到响应靠取消/换代丢弃）。 */
export type StoryRequestOptions = { signal?: AbortSignal };

type StoryCallOptions = StoryRequestOptions & { method?: string; body?: unknown };

const JSON_HEADERS = { "content-type": "application/json" };

/* ------------------------------- 载荷形状 ------------------------------- */
/* 一律带索引签名：后端是 `dict` 直出，字段比旧版用到的多；TS 侧只声明读到的那部分。 */

export type StoryProject = { id: string; name?: string; description?: string; [key: string]: unknown };
export type StoryChapter = {
  id: string;
  note_path?: string;
  title?: string;
  status?: string;
  content?: string;
  /** CAS 字段：章节写请求必须回传它（`app.js:5860`）。 */
  current_revision_id?: string;
  updated_at?: string;
  [key: string]: unknown;
};
export type StoryEntity = {
  id: string;
  kind?: string;
  name?: string;
  aliases?: string[];
  summary?: string;
  status?: string;
  /** 实体的 CAS 字段是 `updated_at`（`app.js:6506`、`:6516`）。 */
  updated_at?: string;
  [key: string]: unknown;
};
export type StoryRelationType = { id?: string; key?: string; name?: string; [key: string]: unknown };
export type StoryRelationship = {
  id: string;
  source_entity_id?: string;
  target_entity_id?: string;
  relation_type?: string;
  revision_id?: string;
  [key: string]: unknown;
};
export type StoryProposal = {
  id: string;
  status?: string;
  kind?: string;
  created_at?: string;
  updated_at?: string;
  [key: string]: unknown;
};
export type StoryDiagnostic = { code: string; severity?: string; relationship_id?: string; [key: string]: unknown };
export type StoryCommit = { id: string; message?: string; created_at?: string; [key: string]: unknown };
/** 旧版对空响应的兜底形态（`app.js:2590`），key 名逐字保留。 */
export type StoryRuleDocuments = {
  project_id: string;
  format_version: number;
  documents: Record<string, unknown>;
  summary: Record<string, unknown>;
  [key: string]: unknown;
};
export type StoryCommitDiff = { [key: string]: unknown };
export type StoryDeliveryArtifact = { id?: string; format?: string; [key: string]: unknown };

export type StoryProposalQueryStatus = "pending" | "accepted";
export type StoryProposalStatus = StoryProposalQueryStatus | "rejected" | "committed" | "stale";

export type StoryChapterInput = { note_path: string; title: string; status: string; content?: string };
export type StoryChapterPatch = {
  content?: string;
  title?: string;
  status?: string;
  /** 必填：缺 CAS 字段的写请求等于放弃冲突检测（设计 §2.3）。 */
  expected_revision_id: string;
};
export type StoryEntityInput = { kind: string; name: string; summary?: string };
export type StoryEntityPatch = {
  kind: string;
  name: string;
  aliases: string[];
  summary: string;
  status: string;
  expected_updated_at: string;
};
export type StoryRelationshipInput = { [key: string]: unknown };

/**
 * query 描述符：**纯数据**，交给调用方的 `useQuery`/`useQueries`。
 * 服务层因此不 import react-query、也不 import store。
 */
export type StoryQueryDescriptor<TData = unknown> = {
  queryKey: readonly [string, string, StoryResource];
  queryFn: (context: { signal: AbortSignal }) => Promise<TData>;
  enabled: boolean;
};

/**
 * 十条 query 的具名集合，顺序 = 旧版 `Promise.all` 的顺序（`app.js:2566-2575`）。
 * `keyof` 即资源名集合，写后整组失效（G2）按它遍历。
 */
export type StoryQueries = {
  project: StoryQueryDescriptor<StoryProject>;
  chapters: StoryQueryDescriptor<{ chapters: StoryChapter[] }>;
  entities: StoryQueryDescriptor<{ entities: StoryEntity[] }>;
  relationTypes: StoryQueryDescriptor<{ relation_types: StoryRelationType[] }>;
  relationships: StoryQueryDescriptor<{ relationships: StoryRelationship[] }>;
  proposalsPending: StoryQueryDescriptor<{ proposals: StoryProposal[] }>;
  proposalsAccepted: StoryQueryDescriptor<{ proposals: StoryProposal[] }>;
  diagnostics: StoryQueryDescriptor<{ diagnostics: StoryDiagnostic[] }>;
  commits: StoryQueryDescriptor<{ commits: StoryCommit[] }>;
  rules: StoryQueryDescriptor<StoryRuleDocuments>;
};

export type StoryQueryName = keyof StoryQueries;

/* --------------------------------- 错误映射 --------------------------------- */

/**
 * 把 `ApiClient` 的 `ApiError` 换成旧版那个「message 就是后端 detail」的 `Error`。
 *
 * 为什么必须换：`ApiError.message` 取的是 `{code, message}` 那一族字段，而后端故事域发的是
 * FastAPI 的 `{detail: "…"}`，于是 api-client 的 message 是泛化文案（计划 2 的
 * `features/workspace/errors.ts` 把这条记为「关键事实」）。旧版 `storyRequest` 直接读 `detail`。
 */
function storyFailure(error: unknown): never {
  if (error instanceof ApiError) {
    const detail = (error.details as { detail?: unknown } | null | undefined)?.detail;
    if (detail !== null && typeof detail === "object") {
      const record = detail as Record<string, unknown>;
      throw new Error(String(record.message || record.code || `Story request failed (${error.status})`));
    }
    if (detail) throw new Error(String(detail));
    throw new Error(`Story request failed (${error.status})`);
  }
  // 取消（`RequestCanceledError`）与网络层失败**原样上抛**：它们是显式状态，不并入 detail 文案。
  throw error;
}

/* ---------------------------------- 服务 ---------------------------------- */

export function createStoryService(api: ApiClient) {
  async function request<TData>(
    projectId: string,
    path: string,
    options: StoryCallOptions = {},
  ): Promise<TData> {
    const [resource, query = ""] = path.split("?");
    const projectScoped = !resource.startsWith("projects");
    if (projectScoped && !projectId) {
      // 语义 ③：文案来源与旧版 `storyLabel('project_required')`（app.js:2406）同一处，
      // 缺 key 时 `t()` 原样吐 key——回退形态照抄，不新增词条。
      throw new Error(t("story.project_required"));
    }
    // 语义 ①②④：内嵌查询串在前、`project_id` 在后；已有查询串用 `&`，没有才用 `?`。
    const projectQuery =
      projectScoped && projectId ? `${query ? "&" : "?"}project_id=${encodeURIComponent(projectId)}` : "";
    try {
      return await api.json<TData>(`/api/story/${path}${projectQuery}`, {
        method: options.method ?? "GET",
        ...(options.body === undefined
          ? {}
          : { headers: JSON_HEADERS, body: JSON.stringify(options.body) }),
        signal: options.signal,
      });
    } catch (error) {
      return storyFailure(error);
    }
  }

  return {
    /** 旧版 `storyRequest` 的等价入口：具名方法都只是它的包装。 */
    request,

    /* —— 十条读：顺序与 `app.js:2566-2575` 的 `Promise.all` 逐字相同 —— */

    getProject: (projectId: string, options: StoryRequestOptions = {}) =>
      request<StoryProject>(projectId, "project", options),
    listChapters: (projectId: string, options: StoryRequestOptions = {}) =>
      request<{ chapters: StoryChapter[] }>(projectId, "chapters", options),
    listEntities: (projectId: string, options: StoryRequestOptions = {}) =>
      request<{ entities: StoryEntity[] }>(projectId, "entities", options),
    listRelationTypes: (projectId: string, options: StoryRequestOptions = {}) =>
      request<{ relation_types: StoryRelationType[] }>(projectId, "relation-types", options),
    listRelationships: (projectId: string, options: StoryRequestOptions = {}) =>
      request<{ relationships: StoryRelationship[] }>(projectId, "relationships", options),
    listProposals: (
      projectId: string,
      status: StoryProposalQueryStatus,
      options: StoryRequestOptions = {},
    ) => request<{ proposals: StoryProposal[] }>(projectId, `proposals?status=${status}`, options),
    listDiagnostics: (projectId: string, options: StoryRequestOptions = {}) =>
      request<{ diagnostics: StoryDiagnostic[] }>(projectId, "diagnostics", options),
    listCommits: (projectId: string, options: StoryRequestOptions = {}) =>
      request<{ commits: StoryCommit[] }>(projectId, "commits", options),
    getRules: (projectId: string, options: StoryRequestOptions = {}) =>
      request<StoryRuleDocuments>(projectId, "rules", options),

    /* ---------------------------- 章节（Task 5） ---------------------------- */

    createChapter: (projectId: string, input: StoryChapterInput, options: StoryRequestOptions = {}) =>
      request<StoryChapter>(projectId, "chapters", { ...options, method: "POST", body: input }),
    /** body 里的 `expected_revision_id` 是承重的（`app.js:5856-5862`）。 */
    updateChapter: (
      projectId: string,
      chapterId: string,
      input: StoryChapterPatch,
      options: StoryRequestOptions = {},
    ) =>
      request<StoryChapter>(projectId, `chapters/${encodeURIComponent(chapterId)}`, {
        ...options,
        method: "PATCH",
        body: input,
      }),
    promoteDraft: (
      projectId: string,
      input: { note_path: string; title: string; content: string; status: string },
      options: StoryRequestOptions = {},
    ) => request<StoryChapter>(projectId, "drafts/promote", { ...options, method: "POST", body: input }),

    /* ---------------------------- 实体（Task 6） ---------------------------- */

    createEntity: (projectId: string, input: StoryEntityInput, options: StoryRequestOptions = {}) =>
      request<StoryEntity>(projectId, "entities", { ...options, method: "POST", body: input }),
    updateEntity: (
      projectId: string,
      entityId: string,
      input: StoryEntityPatch,
      options: StoryRequestOptions = {},
    ) =>
      request<StoryEntity>(projectId, `entities/${encodeURIComponent(entityId)}`, {
        ...options,
        method: "PATCH",
        body: input,
      }),
    /** `confirm: true` 是后端硬要求（`app.js:6540-6545`）；CAS 字段缺省时整键不出现。 */
    deleteEntity: (
      projectId: string,
      entityId: string,
      options: StoryRequestOptions & { expectedUpdatedAt?: string } = {},
    ) =>
      request<unknown>(projectId, `entities/${encodeURIComponent(entityId)}`, {
        ...options,
        method: "DELETE",
        body: { confirm: true, expected_updated_at: options.expectedUpdatedAt || undefined },
      }),

    /* ---------------------------- 关系（Task 7） ---------------------------- */

    createRelationship: (
      projectId: string,
      input: StoryRelationshipInput,
      options: StoryRequestOptions = {},
    ) => request<StoryRelationship>(projectId, "relationships", { ...options, method: "POST", body: input }),
    updateRelationship: (
      projectId: string,
      relationshipId: string,
      input: StoryRelationshipInput,
      options: StoryRequestOptions = {},
    ) =>
      request<StoryRelationship>(projectId, `relationships/${encodeURIComponent(relationshipId)}`, {
        ...options,
        method: "PATCH",
        body: input,
      }),
    deleteRelationship: (
      projectId: string,
      relationshipId: string,
      options: StoryRequestOptions & { expectedRevisionId?: string } = {},
    ) =>
      request<unknown>(projectId, `relationships/${encodeURIComponent(relationshipId)}`, {
        ...options,
        method: "DELETE",
        body: { confirm: true, expected_revision_id: options.expectedRevisionId || undefined },
      }),

    /* ---------------------- 审阅面：proposal 裁决（Task 8/9） ---------------------- */

    updateProposal: (
      projectId: string,
      proposalId: string,
      status: StoryProposalStatus,
      options: StoryRequestOptions = {},
    ) =>
      request<StoryProposal>(projectId, `proposals/${encodeURIComponent(proposalId)}`, {
        ...options,
        method: "PATCH",
        body: { status },
      }),

    /* ---------------------- 正典边界 / 历史（Task 8） ---------------------- */

    /** 旧版把 author 写死为 `'author'`（`app.js:6243-6247`），照抄不发挥。 */
    createCommit: (
      projectId: string,
      input: { message: string; author?: string },
      options: StoryRequestOptions = {},
    ) =>
      request<StoryCommit>(projectId, "commits", {
        ...options,
        method: "POST",
        body: { message: input.message, author: input.author ?? "author" },
      }),
    /** 后端对 restore **不要求** confirm（设计 §8 偏离 4：既有事实，前端不凭空加确认门）。 */
    restoreCommit: (projectId: string, commitId: string, options: StoryRequestOptions = {}) =>
      request<unknown>(projectId, `commits/${encodeURIComponent(commitId)}/restore`, {
        ...options,
        method: "POST",
        body: {},
      }),
    getCommitDiff: (projectId: string, commitId: string, options: StoryRequestOptions = {}) =>
      request<StoryCommitDiff>(projectId, `commits/${encodeURIComponent(commitId)}/diff`, options),

    /* -------------------------- 交付段（Task 9） -------------------------- */

    /** 旧版只用到这三条交付路由（设计 §10 风险 4：后端另有两条未被旧版使用，不搬）。 */
    listDeliveries: (projectId: string, options: StoryRequestOptions = {}) =>
      request<{ deliveries: StoryDeliveryArtifact[] }>(projectId, "deliveries?limit=20", options),
    previewDelivery: (projectId: string, format: string, options: StoryRequestOptions = {}) =>
      request<StoryDeliveryArtifact>(projectId, `deliveries/preview?format=${encodeURIComponent(format)}`, options),
    createDelivery: (
      projectId: string,
      input: { format: string; title: string },
      options: StoryRequestOptions = {},
    ) => request<StoryDeliveryArtifact>(projectId, "deliveries", { ...options, method: "POST", body: input }),
  };
}

export type StoryService = ReturnType<typeof createStoryService>;

/* ------------------------------ 十条 query 描述符 ------------------------------ */

/**
 * 立十条**独立** query（G1）：旧版 `loadStoryState()` 的十条并发就是十条（`app.js:2557-2600`），
 * 聚合成本切片禁止的形态——oracle 逐位比对的正是请求序列（设计 §2.1）。
 *
 * `enabled: Boolean(projectId)` 是 G4 的落点，也是本文件唯一的安全边界：
 * `GET /api/story/project` 在**省略 `project_id`** 时 `create_if_missing=True`
 * （`backend/main.py:1253-1256` → `backend/story_state.py:577-585`），一条「读」接口
 * 造成两笔写（隐式项目 + 子 Agent 档案）。少了这道守卫，「读一个项目」就变成
 * 「创建项目 + 建 Agent 档案」。`retry` 刻意不写：沿用 `createQueryClient()` 的默认值。
 *
 * URL 由 `request()` 按旧版的顺序逐字拼装（`project_id` **永远拼在最后**），
 * 不走 `URLSearchParams`：后者会把 `project_id` 挪到最前，单测全绿、oracle 才红。
 */
export function storyQueries(projectId: string, service: StoryService): StoryQueries {
  const enabled = Boolean(projectId);
  const descriptor = <TData>(
    resource: StoryResource,
    queryFn: (signal: AbortSignal) => Promise<TData>,
  ): StoryQueryDescriptor<TData> => ({
    queryKey: storyKeys.resource(projectId, resource),
    queryFn: ({ signal }) => queryFn(signal),
    enabled,
  });
  return {
    project: descriptor("project", (signal) => service.getProject(projectId, { signal })),
    chapters: descriptor("chapters", (signal) => service.listChapters(projectId, { signal })),
    entities: descriptor("entities", (signal) => service.listEntities(projectId, { signal })),
    relationTypes: descriptor("relation-types", (signal) => service.listRelationTypes(projectId, { signal })),
    relationships: descriptor("relationships", (signal) => service.listRelationships(projectId, { signal })),
    proposalsPending: descriptor("proposals-pending", (signal) =>
      service.listProposals(projectId, "pending", { signal }),
    ),
    proposalsAccepted: descriptor("proposals-accepted", (signal) =>
      service.listProposals(projectId, "accepted", { signal }),
    ),
    diagnostics: descriptor("diagnostics", (signal) => service.listDiagnostics(projectId, { signal })),
    commits: descriptor("commits", (signal) => service.listCommits(projectId, { signal })),
    rules: descriptor("rules", (signal) => service.getRules(projectId, { signal })),
  };
}
