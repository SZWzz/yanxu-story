import { useCallback, useEffect, useLayoutEffect, useMemo, useState } from "react";
import { createApiClient } from "../services/api-client";
import { createDocumentService } from "../services/document-service";
import { createStoryService } from "../services/story-service";
import type { StoryEntity, StoryRelationship } from "../services/service-types";
import { emitStoryIDEEvent, STORYIDE_EVENTS } from "../state/events";
import { invokeWorkspace } from "./workspace-bridge";
import type { WorkspaceSnapshot } from "./workspace-types";

type StorySidebarModule = "world" | "entities" | "relations" | "threads" | "rag" | "graph";
type StoryRecord = Record<string, any>;
type RuleDocument = StoryRecord & { entries?: StoryRecord[]; entry_count?: number; status?: string; exists?: boolean };
type StorySidebarPanelsProps = {
  initialSnapshot: WorkspaceSnapshot;
  onMounted?: () => void;
};

const api = createApiClient();
const documentService = createDocumentService(api);
const storyService = createStoryService(api);
const ruleModules: StorySidebarModule[] = ["world", "entities", "relations", "threads"];
const legacyPanelIds = [
  "story-world-panel",
  "story-entities-panel",
  "story-relations-panel",
  "story-threads-panel",
  "story-rag-panel",
  "story-graph-panel",
];

function responseRecords(response: unknown, key: string) {
  if (!response || typeof response !== "object") return [];
  const record = response as StoryRecord;
  const value = record[key] ?? record.items;
  return Array.isArray(value)
    ? value.filter((item): item is StoryRecord => Boolean(item && typeof item === "object"))
    : [];
}

function ruleDocuments(response: unknown) {
  if (!response || typeof response !== "object") return {} as Record<string, RuleDocument>;
  const value = (response as StoryRecord).documents;
  if (!value || typeof value !== "object") return {} as Record<string, RuleDocument>;
  return Object.fromEntries(Object.entries(value).map(([module, document]) => [
    module,
    document && typeof document === "object" ? document as RuleDocument : emptyRule(module),
  ]));
}

function emptyRule(module: string): RuleDocument {
  return { module, path: "", exists: false, status: "missing", entries: [], entry_count: 0 };
}

function ruleCount(document: RuleDocument | undefined) {
  return Number(document?.entry_count ?? document?.entries?.length ?? 0);
}

function ruleStatus(document: RuleDocument | undefined, loading: boolean) {
  if (loading) return "加载中…";
  if (!document?.exists) return "文档尚未创建";
  if (document.status === "invalid") return "文档格式有误";
  if (ruleCount(document) === 0 || document.status === "empty") return "文档已存在，尚无条目";
  return "已读取并识别";
}

function storyError(error: unknown) {
  return error instanceof Error ? error.message : String(error || "故事侧栏加载失败");
}

function notify(message: string, type: "error" | "success" | "info" = "info") {
  emitStoryIDEEvent(STORYIDE_EVENTS.toast, { message, type, durationMs: type === "error" ? 8_000 : 4_000, source: "react-story-sidebar" });
}

function moduleTitle(module: StorySidebarModule) {
  return {
    world: "世界设定",
    entities: "人物",
    relations: "关系与事实",
    threads: "故事线",
    rag: "检索与上下文",
    graph: "统一图谱",
  }[module];
}

function entryPath(module: StorySidebarModule) {
  const paths: Partial<Record<StorySidebarModule, string>> = {
    world: "世界.md",
    entities: "人物.md",
    relations: "关系.md",
    threads: "故事线.md",
  };
  return paths[module] || "";
}

function entityKind(entity: StoryEntity) {
  return String(entity.kind || entity.type || "设定");
}

function isWorldEntity(entity: StoryEntity) {
  return ["world", "world_rule", "place", "location", "term", "object", "item", "event"].includes(entityKind(entity));
}

function relationshipLabel(relationship: StoryRelationship, entities: StoryEntity[]) {
  const findName = (id: unknown, fallback: unknown) => entities.find((entity) => entity.id === String(id || ""))?.name || String(fallback || id || "未知设定");
  const source = findName(relationship.source_entity_id || relationship.source_id, relationship.source_name);
  const target = findName(relationship.target_entity_id || relationship.target_id, relationship.target_name);
  return `${source} → ${String(relationship.relation_type || relationship.predicate || "关系")} → ${target}`;
}

function panelButtonStyle(kind: "primary" | "secondary" | "danger" = "secondary") {
  if (kind === "primary") return { background: "var(--accent-primary)", color: "white" };
  if (kind === "danger") return { color: "var(--error)", border: "1px solid var(--error)" };
  return { color: "var(--accent-primary)", border: "1px solid var(--border-primary)" };
}

function ProjectRequired({ onOpen }: { onOpen: () => void }) {
  return (
    <div className="rounded-lg p-3" style={{ background: "var(--bg-secondary)", border: "1px dashed var(--border-primary)" }}>
      <div className="text-sm font-semibold" style={{ color: "var(--text-primary)" }}>需要先打开项目</div>
      <p className="mt-1 text-xs leading-5" style={{ color: "var(--text-tertiary)" }}>故事侧栏的数据始终绑定到当前项目，不会跨项目读取或写入。</p>
      <button type="button" className="mt-3 w-full rounded px-2 py-1.5 text-xs font-medium" style={panelButtonStyle("primary")} onClick={onOpen}>打开或创建项目</button>
    </div>
  );
}

function RuleDocumentCard({
  module,
  document,
  loading,
  busy,
  onOpen,
  children,
}: {
  module: StorySidebarModule;
  document: RuleDocument | undefined;
  loading: boolean;
  busy: boolean;
  onOpen: () => void;
  children?: React.ReactNode;
}) {
  const path = entryPath(module);
  return (
    <div className="rounded-lg p-3" style={{ background: "var(--bg-secondary)", border: "1px solid var(--border-primary)" }}>
      <div className="flex items-center justify-between gap-2">
        <span className="text-sm font-medium truncate" style={{ color: "var(--text-primary)" }}>{path}</span>
        <span className="text-xs shrink-0" style={{ color: "var(--text-secondary)" }}>{ruleStatus(document, loading)}</span>
      </div>
      <button type="button" className="mt-3 w-full rounded px-2 py-1.5 text-xs font-medium" style={panelButtonStyle()} onClick={onOpen} disabled={busy}>
        {busy ? "打开中…" : "打开文档"}
      </button>
      <div className="mt-3 text-xs" style={{ color: "var(--text-secondary)" }}>已识别 {ruleCount(document)} 条</div>
      {ruleCount(document) === 0 ? <div className="mt-2 text-xs leading-5" style={{ color: "var(--text-tertiary)" }}>文档已存在，尚无条目</div> : null}
      {children}
    </div>
  );
}

export default function StorySidebarPanels({ initialSnapshot, onMounted }: StorySidebarPanelsProps) {
  const [snapshot, setSnapshot] = useState(initialSnapshot);
  const [entities, setEntities] = useState<StoryEntity[]>([]);
  const [relationships, setRelationships] = useState<StoryRelationship[]>([]);
  const [threads, setThreads] = useState<StoryRecord[]>([]);
  const [facts, setFacts] = useState<StoryRecord[]>([]);
  const [rules, setRules] = useState<Record<string, RuleDocument>>({});
  const [graph, setGraph] = useState<StoryRecord>({ nodes: [], edges: [] });
  const [loadState, setLoadState] = useState<"idle" | "loading" | "ready" | "error">("idle");
  const [loadError, setLoadError] = useState("");
  const [busyModule, setBusyModule] = useState("");
  const [deleteBusyId, setDeleteBusyId] = useState("");
  const [reloadKey, setReloadKey] = useState(0);
  const [ragQuery, setRagQuery] = useState("");
  const [ragResults, setRagResults] = useState<StoryRecord[]>([]);
  const [ragState, setRagState] = useState<"idle" | "loading" | "ready" | "error">("idle");

  const activeModule = useMemo<StorySidebarModule | "">(() => {
    const match = /^story-(world|entities|relations|threads|rag|graph)$/.exec(snapshot.activePanel);
    return (match?.[1] as StorySidebarModule | undefined) || "";
  }, [snapshot.activePanel]);

  useEffect(() => {
    onMounted?.();
    const listener = (event: Event) => {
      const detail = (event as CustomEvent<WorkspaceSnapshot>).detail;
      if (detail) setSnapshot(detail);
    };
    window.addEventListener(STORYIDE_EVENTS.workspaceState, listener);
    return () => window.removeEventListener(STORYIDE_EVENTS.workspaceState, listener);
  }, [onMounted]);

  useLayoutEffect(() => {
    const removeLegacy = () => {
      for (const id of legacyPanelIds) {
        document.querySelectorAll<HTMLElement>(`#${id}:not([data-react-story-sidebar="true"])`).forEach((node) => node.remove());
      }
    };
    removeLegacy();
    const parent = document.querySelector(".sidebar-panel") || document.body;
    const observer = new MutationObserver(removeLegacy);
    observer.observe(parent, { childList: true, subtree: true });
    return () => observer.disconnect();
  }, []);

  const refresh = useCallback(async (projectId: string, signal: AbortSignal, initial = false) => {
    if (initial) setLoadState("loading");
    const results = await Promise.allSettled([
      storyService.listEntities(projectId, "", signal),
      storyService.listRelationships(projectId, signal),
      storyService.listFacts(projectId, signal),
      storyService.listThreads(projectId, signal),
      storyService.listRules(projectId, signal),
      storyService.graph(projectId, "unified", signal),
    ]);
    if (signal.aborted) return;
    const firstError = results.find((result) => result.status === "rejected");
    if (firstError && firstError.status === "rejected") {
      setLoadError(storyError(firstError.reason));
      if (initial) setLoadState("error");
    } else if (initial) {
      setLoadState("ready");
      setLoadError("");
    }
    const value = <T,>(index: number, fallback: T): T => {
      const result = results[index];
      return result?.status === "fulfilled" ? result.value as T : fallback;
    };
    setEntities(responseRecords(value(0, {}), "entities") as StoryEntity[]);
    setRelationships(responseRecords(value(1, {}), "relationships") as StoryRelationship[]);
    setFacts(responseRecords(value(2, {}), "facts"));
    setThreads(responseRecords(value(3, {}), "threads"));
    setRules(ruleDocuments(value(4, {})));
    setGraph(value(5, { nodes: [], edges: [] }) as StoryRecord);
  }, []);

  useEffect(() => {
    const projectId = snapshot.projectId.trim();
    if (!projectId || !snapshot.storyProjectReady) {
      setEntities([]);
      setRelationships([]);
      setThreads([]);
      setFacts([]);
      setRules({});
      setGraph({ nodes: [], edges: [] });
      setLoadState("idle");
      setLoadError("");
      return undefined;
    }
    let disposed = false;
    let inFlight = false;
    let controller = new AbortController();
    const poll = async (initial = false) => {
      if (disposed || inFlight) return;
      inFlight = true;
      controller.abort();
      controller = new AbortController();
      try {
        await refresh(projectId, controller.signal, initial);
      } finally {
        inFlight = false;
      }
    };
    void poll(true);
    const timer = window.setInterval(() => void poll(false), 900);
    return () => {
      disposed = true;
      controller.abort();
      window.clearInterval(timer);
    };
  }, [refresh, reloadKey, snapshot.projectId, snapshot.storyProjectReady]);

  const openEntry = useCallback(async (module: StorySidebarModule) => {
    const projectId = snapshot.projectId.trim();
    const path = entryPath(module);
    if (!projectId || !path) {
      invokeWorkspace("openStoryProjectCreator");
      return;
    }
    setBusyModule(module);
    setLoadError("");
    try {
      const result = await storyService.ensureStoryEntry(projectId, module);
      await Promise.resolve(invokeWorkspace("loadNotes", { silent: true }));
      await Promise.resolve(invokeWorkspace("loadNote", String(result.path || path)));
      await Promise.resolve(invokeWorkspace("loadStoryRules"));
      setReloadKey((value) => value + 1);
    } catch (error) {
      setLoadError(storyError(error));
      notify(storyError(error), "error");
    } finally {
      setBusyModule("");
    }
  }, [snapshot.projectId]);

  const confirmDelete = useCallback(async (options: { title: string; message: string; confirmLabel: string }) => {
    const result = await Promise.resolve(invokeWorkspace("confirmModalAsk", options));
    return result === true;
  }, []);

  const deleteEntity = useCallback(async (entity: StoryEntity) => {
    const projectId = snapshot.projectId.trim();
    if (!projectId || !entity.id || deleteBusyId) return;
    const confirmed = await confirmDelete({
      title: "删除设定",
      message: `确定删除“${entity.name || "未命名设定"}”吗？此操作会同步更新人物、世界等作者文档。`,
      confirmLabel: "删除设定",
    });
    if (!confirmed) return;
    setDeleteBusyId(entity.id);
    try {
      await storyService.deleteEntity(projectId, entity.id, String(entity.updated_at || ""));
      await Promise.all([
        Promise.resolve(invokeWorkspace("loadStoryState")),
        Promise.resolve(invokeWorkspace("refreshStoryAuthorDocuments")),
      ]);
      setReloadKey((value) => value + 1);
      notify("设定已删除", "success");
    } catch (error) {
      setLoadError(storyError(error));
      notify(storyError(error), "error");
    } finally {
      setDeleteBusyId("");
    }
  }, [confirmDelete, deleteBusyId, snapshot.projectId]);

  const deleteRelationship = useCallback(async (relationship: StoryRelationship) => {
    const projectId = snapshot.projectId.trim();
    if (!projectId || !relationship.id || deleteBusyId) return;
    const confirmed = await confirmDelete({
      title: "删除关系",
      message: `确定删除“${relationshipLabel(relationship, entities)}”吗？此操作会同步更新关系作者文档。`,
      confirmLabel: "删除关系",
    });
    if (!confirmed) return;
    setDeleteBusyId(relationship.id);
    try {
      await storyService.deleteRelationship(projectId, relationship.id, String(relationship.revision_id || ""));
      await Promise.all([
        Promise.resolve(invokeWorkspace("loadStoryState")),
        Promise.resolve(invokeWorkspace("refreshStoryAuthorDocuments")),
      ]);
      setReloadKey((value) => value + 1);
      notify("关系已删除", "success");
    } catch (error) {
      setLoadError(storyError(error));
      notify(storyError(error), "error");
    } finally {
      setDeleteBusyId("");
    }
  }, [confirmDelete, deleteBusyId, entities, snapshot.projectId]);

  const searchRag = async (event: React.FormEvent) => {
    event.preventDefault();
    const projectId = snapshot.projectId.trim();
    const query = ragQuery.trim();
    if (!projectId || !query) {
      setRagResults([]);
      return;
    }
    setRagState("loading");
    try {
      const response = await storyService.ragSearch(projectId, query, 20);
      setRagResults(responseRecords(response, "results"));
      setRagState("ready");
    } catch (error) {
      setRagResults([]);
      setRagState("error");
      setLoadError(storyError(error));
    }
  };

  const renderProjectRequired = () => <ProjectRequired onOpen={() => invokeWorkspace("openStoryProjectCreator")} />;
  const projectName = snapshot.storyProjectName || snapshot.projectId;
  const rule = (module: StorySidebarModule) => rules[module] || emptyRule(module);
  const showPanel = (module: StorySidebarModule) => activeModule === module && !(module === "graph" && snapshot.showGraph);
  const panelProps = (module: StorySidebarModule) => ({
    id: `story-${module}-panel`,
    "data-react-story-sidebar": "true",
    className: "flex flex-col h-full",
    hidden: !showPanel(module),
    "aria-labelledby": `react-story-${module}-title`,
  });

  return (
    <>
      <section {...panelProps("world")}>
        <PanelHeader id="react-story-world-title" title="世界设定" />
        <div className="flex-1 overflow-y-auto custom-scrollbar p-3 space-y-3">
          {!snapshot.storyProjectReady ? renderProjectRequired() : <>
            <div><div className="text-sm font-semibold" style={{ color: "var(--text-primary)" }}>{projectName}</div><p className="mt-1 text-xs leading-5" style={{ color: "var(--text-tertiary)" }}>世界规则和地点设定来自当前项目的作者文档。</p></div>
            <RuleDocumentCard module="world" document={rule("world")} loading={loadState === "loading"} busy={busyModule === "world"} onOpen={() => void openEntry("world")}>
              {entities.filter(isWorldEntity).length ? <RecordList items={entities.filter(isWorldEntity)} onDelete={deleteEntity} deleteBusyId={deleteBusyId} /> : null}
            </RuleDocumentCard>
          </>}
          {loadError ? <ErrorText message={loadError} /> : null}
        </div>
      </section>

      <section {...panelProps("entities")}>
        <PanelHeader id="react-story-entities-title" title="人物" />
        <div className="flex-1 overflow-y-auto custom-scrollbar p-3 space-y-3">
          {!snapshot.storyProjectReady ? renderProjectRequired() : <>
            <p className="text-xs leading-5" style={{ color: "var(--text-tertiary)" }}>人物 Markdown 和结构化人物记录共享同一个项目边界。</p>
            <RuleDocumentCard module="entities" document={rule("entities")} loading={loadState === "loading"} busy={busyModule === "entities"} onOpen={() => void openEntry("entities")}>
              {entities.filter((entity) => !isWorldEntity(entity)).length ? <RecordList items={entities.filter((entity) => !isWorldEntity(entity))} onDelete={deleteEntity} deleteBusyId={deleteBusyId} /> : null}
            </RuleDocumentCard>
          </>}
          {loadError ? <ErrorText message={loadError} /> : null}
        </div>
      </section>

      <section {...panelProps("relations")}>
        <PanelHeader id="react-story-relations-title" title="关系与事实" />
        <div className="flex-1 overflow-y-auto custom-scrollbar p-3 space-y-3">
          {!snapshot.storyProjectReady ? renderProjectRequired() : <>
            <p className="text-xs leading-5" style={{ color: "var(--text-tertiary)" }}>关系、事实和两端人物均按当前项目读取。</p>
            <RuleDocumentCard module="relations" document={rule("relations")} loading={loadState === "loading"} busy={busyModule === "relations"} onOpen={() => void openEntry("relations")}>
              {relationships.length ? <div className="mt-3 space-y-2"><div className="text-xs font-medium" style={{ color: "var(--text-secondary)" }}>结构化关系</div>{relationships.map((relationship) => <div key={relationship.id} data-story-relationship-id={relationship.id} className="flex items-start justify-between gap-2 rounded px-2 py-1.5" style={{ background: "var(--bg-primary)" }}><div className="min-w-0 text-xs" style={{ color: "var(--text-secondary)" }}>{relationshipLabel(relationship, entities)}</div><button type="button" className="shrink-0 rounded px-2 py-1 text-[11px]" style={panelButtonStyle("danger")} disabled={deleteBusyId === relationship.id} onClick={() => void deleteRelationship(relationship)}>{deleteBusyId === relationship.id ? "删除中…" : "删除关系"}</button></div>)}</div> : null}
              {facts.length ? <div className="mt-3 text-xs" style={{ color: "var(--text-tertiary)" }}>事实 {facts.length} 条</div> : null}
            </RuleDocumentCard>
          </>}
          {loadError ? <ErrorText message={loadError} /> : null}
        </div>
      </section>

      <section {...panelProps("threads")}>
        <PanelHeader id="react-story-threads-title" title="故事线" />
        <div className="flex-1 overflow-y-auto custom-scrollbar p-3 space-y-3">
          {!snapshot.storyProjectReady ? renderProjectRequired() : <>
            <p className="text-xs leading-5" style={{ color: "var(--text-tertiary)" }}>故事线是可审阅的结构化叙事计划，文档内容仍由作者编辑。</p>
            <RuleDocumentCard module="threads" document={rule("threads")} loading={loadState === "loading"} busy={busyModule === "threads"} onOpen={() => void openEntry("threads")}>
              {threads.length ? <div className="mt-3 space-y-1">{threads.slice(0, 5).map((thread) => <div key={String(thread.id)} className="rounded px-2 py-1 text-xs" style={{ background: "var(--bg-primary)", color: "var(--text-secondary)" }}>{String(thread.title || "未命名故事线")}{thread.summary ? ` · ${String(thread.summary)}` : ""}</div>)}</div> : null}
            </RuleDocumentCard>
          </>}
          {loadError ? <ErrorText message={loadError} /> : null}
        </div>
      </section>

      <section {...panelProps("rag")}>
        <PanelHeader id="react-story-rag-title" title="检索与上下文" />
        <div className="flex-1 overflow-y-auto custom-scrollbar p-3 space-y-3">
          {!snapshot.storyProjectReady ? renderProjectRequired() : <>
            <p className="text-xs leading-5" style={{ color: "var(--text-tertiary)" }}>检索请求只使用当前项目边界，结果不会自动改写正文或设定。</p>
            <form onSubmit={searchRag} className="space-y-2">
              <label className="sr-only" htmlFor="story-sidebar-rag-query">检索内容</label>
              <textarea id="story-sidebar-rag-query" value={ragQuery} onChange={(event) => setRagQuery(event.target.value)} rows={3} className="w-full rounded px-2 py-2 text-xs resize-y" style={{ background: "var(--bg-primary)", color: "var(--text-primary)", border: "1px solid var(--border-primary)" }} placeholder="输入需要检索的故事上下文" />
              <button type="submit" className="w-full rounded px-2 py-1.5 text-xs font-medium" style={panelButtonStyle("primary")} disabled={ragState === "loading"}>{ragState === "loading" ? "检索中…" : "开始检索"}</button>
            </form>
            <div className="text-xs" style={{ color: "var(--text-tertiary)" }}>{ragResults.length} 条结果{ragState === "error" ? " · 检索失败" : ragState === "ready" ? " · 已完成" : ""}</div>
            {ragResults.slice(0, 5).map((result, index) => <div key={String(result.id || result.path || index)} className="rounded px-2 py-1.5 text-xs" style={{ background: "var(--bg-secondary)", color: "var(--text-secondary)" }}>{String(result.title || result.name || result.path || result.content || "检索结果")}</div>)}
          </>}
          {loadError ? <ErrorText message={loadError} /> : null}
        </div>
      </section>

      <section {...panelProps("graph")}>
        <PanelHeader id="react-story-graph-title" title="统一图谱" />
        <div className="flex-1 overflow-y-auto custom-scrollbar p-3 space-y-3">
          {!snapshot.storyProjectReady ? renderProjectRequired() : <>
            <p className="text-xs leading-5" style={{ color: "var(--text-tertiary)" }}>图谱只读展示当前项目的结构化连接；详细交互继续由统一图谱浮层承载。</p>
            <div className="rounded-lg p-3" style={{ background: "var(--bg-secondary)", border: "1px solid var(--border-primary)" }}>
              <div className="flex items-center justify-between gap-2"><span className="text-sm font-medium" style={{ color: "var(--text-primary)" }}>当前图谱</span><span className="text-xs" style={{ color: "var(--text-secondary)" }}>{Array.isArray(graph.nodes) ? graph.nodes.length : 0} / {Array.isArray(graph.edges) ? graph.edges.length : 0}</span></div>
              <button type="button" className="mt-3 w-full rounded px-2 py-1.5 text-xs font-medium" style={panelButtonStyle()} onClick={() => void invokeWorkspace("openStoryGraph", "unified")}>打开统一图谱</button>
            </div>
          </>}
          {loadError ? <ErrorText message={loadError} /> : null}
        </div>
      </section>
    </>
  );
}

function PanelHeader({ id, title }: { id: string; title: string }) {
  return <div className="flex-shrink-0 px-3 py-2 border-b" style={{ borderColor: "var(--border-primary)" }}><span id={id} className="text-xs font-semibold uppercase tracking-wide" style={{ color: "var(--text-tertiary)" }}>{title}</span></div>;
}

function RecordList({ items, onDelete, deleteBusyId }: { items: StoryEntity[]; onDelete: (entity: StoryEntity) => void; deleteBusyId: string }) {
  return <div className="mt-3 space-y-2"><div className="text-xs font-medium" style={{ color: "var(--text-secondary)" }}>结构化设定</div>{items.map((entity) => <div key={entity.id} data-story-entity-id={entity.id} className="flex items-center justify-between gap-2 rounded px-2 py-1.5" style={{ background: "var(--bg-primary)" }}><div className="min-w-0"><div className="truncate text-xs font-medium" style={{ color: "var(--text-primary)" }}>{entity.name || "未命名设定"}</div><div className="text-[10px]" style={{ color: "var(--text-tertiary)" }}>{entityKind(entity)}</div></div><button type="button" className="shrink-0 rounded px-2 py-1 text-[11px]" style={panelButtonStyle("danger")} disabled={deleteBusyId === entity.id} onClick={() => onDelete(entity)}>{deleteBusyId === entity.id ? "删除中…" : "删除设定"}</button></div>)}</div>;
}

function ErrorText({ message }: { message: string }) {
  return <div className="text-xs leading-5" style={{ color: "var(--error, #b91c1c)" }} role="alert">{message}</div>;
}
