import { useEffect, useLayoutEffect, useMemo, useState } from "react";
import { createApiClient } from "../services/api-client";
import { createStoryService } from "../services/story-service";
import type { StoryEntity, StoryRelationship } from "../services/service-types";
import { createStoryStore, useStoryStore } from "../state/story-store";
import { invokeWorkspace, readWorkspaceNoteContent, setWorkspaceNoteContent } from "./workspace-bridge";
import type { WorkspaceSnapshot } from "./workspace-types";
import { STORYIDE_EVENTS } from "../state/events";
import StoryChaptersPanel from "./StoryChaptersPanel";
import StoryDeliveryPanel from "./StoryDeliveryPanel";
import StoryToolsPanel from "./StoryToolsPanel";

type StoryWorkspaceContentProps = {
  initialSnapshot: WorkspaceSnapshot;
  onMounted?: () => void;
};

type StoryRecord = Record<string, any>;

const api = createApiClient();
const storyService = createStoryService(api);
const storySections = [
  "story-continue-writing",
  "story-chapters",
  "story-settings-section",
  "story-relationships-section",
  "story-canon-boundary",
  "story-deterministic-checks",
  "story-story-control",
] as const;

function records(response: unknown, key: string): StoryRecord[] {
  if (!response || typeof response !== "object") return [];
  const value = (response as StoryRecord)[key] ?? (response as StoryRecord).items;
  return Array.isArray(value) ? value.filter((item): item is StoryRecord => Boolean(item && typeof item === "object")) : [];
}

function storyError(error: unknown) {
  return error instanceof Error ? error.message : String(error || "故事工作区加载失败");
}

function entityName(entities: StoryEntity[], id: unknown) {
  const match = entities.find((entity) => entity.id === String(id || ""));
  return match?.name || String(id || "未知设定");
}

function entityHasEvidence(entity: StoryRecord) {
  return Boolean(
    String(entity.summary || "").trim()
      || (Array.isArray(entity.aliases) && entity.aliases.some((alias: unknown) => String(alias || "").trim()))
      || entity.metadata?.story_rule_source,
  );
}

function isImportNoise(entity: StoryRecord) {
  const name = String(entity.name || "").trim();
  if (!name) return true;
  if (/^[a-z]{2,4}$/.test(name) && name === name.toLowerCase()) return true;
  if (/[\u3400-\u9fff]/.test(name) && /[a-z]{2,}/.test(name)) return true;
  return false || !entityHasEvidence(entity) && false;
}

function entityScore(entity: StoryRecord) {
  return (
    (String(entity.summary || "").trim() ? 4 : 0)
      + (Array.isArray(entity.aliases) ? entity.aliases.filter((alias: unknown) => String(alias || "").trim()).length * 2 : 0)
      + (entity.metadata?.story_rule_source ? 3 : 0)
      + (entity.kind ? 1 : 0)
  );
}

function visibleEntities(entities: StoryEntity[], query: string, showHidden: boolean) {
  const named = entities.filter((entity) => String(entity.name || "").trim());
  const filtered = named.filter((entity) => {
    if (!query.trim()) return true;
    const needle = query.trim().toLocaleLowerCase();
    return [entity.name, entity.kind, entity.summary, ...(Array.isArray(entity.aliases) ? entity.aliases : [])]
      .some((value) => String(value || "").toLocaleLowerCase().includes(needle));
  });
  if (showHidden) return filtered;
  const grouped = new Map<string, StoryEntity>();
  filtered.filter((entity) => !isImportNoise(entity as StoryRecord)).forEach((entity) => {
    const key = String(entity.name || "").trim().replace(/\s+/g, " ").toLocaleLowerCase();
    const current = grouped.get(key);
    if (!current || entityScore(entity as StoryRecord) > entityScore(current as StoryRecord)) grouped.set(key, entity);
  });
  return [...grouped.values()];
}

export default function StoryWorkspaceContent({ initialSnapshot, onMounted }: StoryWorkspaceContentProps) {
  const [snapshot, setSnapshot] = useState(initialSnapshot);
  const [storyStore] = useState(() => createStoryStore());
  const story = useStoryStore(storyStore);
  const [relationTypes, setRelationTypes] = useState<StoryRecord[]>([]);
  const [commits, setCommits] = useState<StoryRecord[]>([]);
  const [loadError, setLoadError] = useState("");
  const [reloadKey, setReloadKey] = useState(0);
  const [activeSection, setActiveSection] = useState("story-continue-writing");
  const [entityQuery, setEntityQuery] = useState("");
  const [showHiddenEntities, setShowHiddenEntities] = useState(false);
  const [entityFormOpen, setEntityFormOpen] = useState(false);
  const [editingEntityId, setEditingEntityId] = useState("");
  const [entityDraft, setEntityDraft] = useState({ kind: "character", name: "", aliases: "", summary: "", status: "active", expected_updated_at: "" });
  const [entityBusy, setEntityBusy] = useState(false);
  const [pendingDeleteEntityId, setPendingDeleteEntityId] = useState("");
  const [commitMessage, setCommitMessage] = useState("");
  const [commitDiff, setCommitDiff] = useState<StoryRecord | null>(null);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [operationError, setOperationError] = useState("");
  const [refactorEntityId, setRefactorEntityId] = useState("");
  const [refactorReplacement, setRefactorReplacement] = useState("");
  const [refactorPreview, setRefactorPreview] = useState<StoryRecord | null>(null);
  const [refactorBusy, setRefactorBusy] = useState(false);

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
    const isOverview = snapshot.storyWorkspaceOpen && snapshot.storyWorkspaceView === "overview" && snapshot.storyProjectReady;
    if (!isOverview) return undefined;
    const removeLegacy = () => document.querySelectorAll<HTMLElement>('#story-overview-content:not([data-react-story-content="true"])').forEach((node) => node.remove());
    removeLegacy();
    const parent = document.getElementById("story-overview-scroll");
    if (!parent) return undefined;
    const observer = new MutationObserver(removeLegacy);
    observer.observe(parent, { childList: true, subtree: false });
    return () => observer.disconnect();
  }, [snapshot.storyWorkspaceOpen, snapshot.storyWorkspaceView, snapshot.storyProjectReady]);

  useEffect(() => {
    if (!snapshot.storyWorkspaceOpen || snapshot.storyWorkspaceView !== "overview" || !snapshot.storyProjectReady) return undefined;
    const projectId = snapshot.projectId.trim();
    if (!projectId) return undefined;
    const controller = new AbortController();
    const token = storyStore.beginProjectSwitch(projectId);
    setLoadError("");
    void Promise.allSettled([
      storyService.getProject(projectId, controller.signal),
      storyService.listChapters(projectId, controller.signal),
      storyService.listEntities(projectId, "", controller.signal),
      storyService.listRelationships(projectId, controller.signal),
      storyService.listRelationTypes(projectId, controller.signal),
      storyService.diagnostics(projectId, controller.signal),
      storyService.graph(projectId, "relationships", controller.signal),
      storyService.listCommits(projectId, controller.signal),
    ]).then((results) => {
      if (controller.signal.aborted) return;
      const failed = results.find((result) => result.status === "rejected");
      if (failed && failed.status === "rejected") {
        const message = storyError(failed.reason);
        setLoadError(message);
        storyStore.failProjectSwitch(token, failed.reason, failed.reason instanceof TypeError ? "unknown" : "error");
        return;
      }
      const values = results.map((result) => (result.status === "fulfilled" ? result.value : null));
      storyStore.applyProjectSnapshot(token, {
        project: (values[0] || null) as StoryRecord,
        chapters: records(values[1], "chapters"),
        entities: records(values[2], "entities"),
        relationships: records(values[3], "relationships"),
        diagnostics: records(values[5], "diagnostics"),
        graph: (values[6] || null) as StoryRecord,
      });
      setRelationTypes(records(values[4], "relation_types"));
      setCommits(records(values[7], "commits"));
      setLoadError("");
    });
    return () => controller.abort();
  }, [reloadKey, snapshot.projectId, snapshot.storyProjectReady, snapshot.storyWorkspaceOpen, snapshot.storyWorkspaceView, storyStore]);

  useEffect(() => {
    const scroller = document.getElementById("story-overview-scroll");
    if (!scroller) return undefined;
    const update = () => {
      if (scroller.scrollTop + scroller.clientHeight >= scroller.scrollHeight - 4) {
        setActiveSection("story-canon-boundary");
        return;
      }
      const anchor = scroller.getBoundingClientRect().top + Math.min(88, scroller.clientHeight * 0.16);
      const sections = storySections.map((id) => document.getElementById(id)).filter(Boolean) as HTMLElement[];
      const current = sections.filter((section) => section.getBoundingClientRect().top <= anchor + 1).pop();
      if (current) setActiveSection(current.id === "story-story-control" ? "story-canon-boundary" : current.id);
    };
    scroller.addEventListener("scroll", update, { passive: true });
    return () => scroller.removeEventListener("scroll", update);
  }, []);

  const entities = useMemo(() => story.entities as StoryEntity[], [story.entities]);
  const relationships = useMemo(() => story.relationships as StoryRelationship[], [story.relationships]);
  const diagnostics = useMemo(() => story.diagnostics as StoryRecord[], [story.diagnostics]);
  const filteredEntities = useMemo(() => visibleEntities(entities, entityQuery, showHiddenEntities), [entities, entityQuery, showHiddenEntities]);
  const hiddenCount = entities.filter((entity) => isImportNoise(entity as StoryRecord)).length;
  const duplicateCount = entities.length - new Set(entities.map((entity) => String(entity.name || "").trim().toLocaleLowerCase()).filter(Boolean)).size;

  const scrollTo = (id: string) => {
    setActiveSection(id === "story-story-control" ? "story-canon-boundary" : id);
    document.getElementById(id)?.scrollIntoView({ behavior: "auto", block: "start" });
  };

  const openEntity = (entity: StoryEntity) => {
    setEditingEntityId(entity.id);
    setEntityFormOpen(true);
    setEntityDraft({
      kind: String(entity.kind || "character"),
      name: String(entity.name || ""),
      aliases: Array.isArray(entity.aliases) ? entity.aliases.join(", ") : "",
      summary: String(entity.summary || ""),
      status: String(entity.status || "active"),
      expected_updated_at: String(entity.updated_at || ""),
    });
    scrollTo("story-settings-section");
  };

  const saveEntity = async (event: React.FormEvent) => {
    event.preventDefault();
    const projectId = snapshot.projectId.trim();
    if (!projectId || !entityDraft.name.trim()) return;
    setEntityBusy(true);
    setOperationError("");
    try {
      const input = {
        kind: entityDraft.kind,
        name: entityDraft.name.trim(),
        aliases: entityDraft.aliases.split(",").map((item) => item.trim()).filter(Boolean),
        summary: entityDraft.summary,
        status: entityDraft.status,
        ...(entityDraft.expected_updated_at ? { expected_updated_at: entityDraft.expected_updated_at } : {}),
      };
      if (editingEntityId) await storyService.updateEntity(projectId, editingEntityId, input);
      else await storyService.createEntity(projectId, input);
      setEntityFormOpen(false);
      setEditingEntityId("");
      setEntityDraft({ kind: "character", name: "", aliases: "", summary: "", status: "active", expected_updated_at: "" });
      setReloadKey((value) => value + 1);
    } catch (error) {
      setOperationError(storyError(error));
    } finally {
      setEntityBusy(false);
    }
  };

  const deleteEntity = async (entity: StoryEntity) => {
    const projectId = snapshot.projectId.trim();
    if (!projectId) return;
    if (pendingDeleteEntityId !== entity.id) {
      setPendingDeleteEntityId(entity.id);
      return;
    }
    setEntityBusy(true);
    setOperationError("");
    try {
      await storyService.deleteEntity(projectId, entity.id, String(entity.updated_at || ""));
      setPendingDeleteEntityId("");
      if (editingEntityId === entity.id) setEntityFormOpen(false);
      setReloadKey((value) => value + 1);
    } catch (error) {
      setOperationError(storyError(error));
    } finally {
      setEntityBusy(false);
    }
  };

  const createCommit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!snapshot.projectId.trim() || !commitMessage.trim()) return;
    setOperationError("");
    try {
      await storyService.createCommit(snapshot.projectId.trim(), { message: commitMessage.trim(), author: "author" });
      setCommitMessage("");
      setReloadKey((value) => value + 1);
    } catch (error) {
      setOperationError(storyError(error));
    }
  };

  const previewRefactor = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!snapshot.projectId.trim() || !snapshot.chapterId || !refactorEntityId || !refactorReplacement.trim()) return;
    setRefactorBusy(true);
    setOperationError("");
    try {
      const preview = await storyService.semanticRefactorPreview(snapshot.projectId.trim(), {
        chapter_id: snapshot.chapterId,
        entity_id: refactorEntityId,
        replacement: refactorReplacement.trim(),
        text: readWorkspaceNoteContent(),
      });
      setRefactorPreview(preview);
    } catch (error) {
      setRefactorPreview(null);
      setOperationError(storyError(error));
    } finally {
      setRefactorBusy(false);
    }
  };

  const applyRefactor = async () => {
    if (!snapshot.projectId.trim() || !snapshot.chapterId || !refactorPreview || !Array.isArray(refactorPreview.changes) || !refactorPreview.changes.length) return;
    setRefactorBusy(true);
    setOperationError("");
    try {
      const result = await storyService.semanticRefactorApply(snapshot.projectId.trim(), {
        chapter_id: snapshot.chapterId,
        entity_id: refactorPreview.entity_id || refactorEntityId,
        replacement: refactorPreview.replacement || refactorReplacement.trim(),
        expected_revision_id: snapshot.chapterRevision || snapshot.currentNoteRevision,
        input_fingerprint: refactorPreview.input_fingerprint,
      });
      const nextContent = String((result.chapter as StoryRecord | undefined)?.content || "");
      const editor = document.getElementById("note-editor");
      if (editor instanceof HTMLTextAreaElement) {
        const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")?.set;
        setter?.call(editor, nextContent);
        editor.dispatchEvent(new Event("input", { bubbles: true }));
      }
      setWorkspaceNoteContent(nextContent);
      setRefactorPreview(null);
      setRefactorReplacement("");
      void Promise.resolve(invokeWorkspace("refreshStorySemantics"));
    } catch (error) {
      setOperationError(storyError(error));
    } finally {
      setRefactorBusy(false);
    }
  };

  const storyProject = story.project as StoryRecord | null;
  if (!snapshot.storyWorkspaceOpen || !snapshot.storyProjectReady) return null;
  if (snapshot.storyWorkspaceView === "delivery") return <StoryDeliveryPanel snapshot={snapshot} />;
  if (snapshot.storyWorkspaceView === "tools") return <StoryToolsPanel snapshot={snapshot} />;
  if (snapshot.storyWorkspaceView !== "overview") return null;

  return (
    <div id="story-overview-content" className="story-workspace-content story-overview-content" data-react-story-content="true">
      <nav id="story-overview-nav" className="story-overview-nav" aria-label="故事地图">
        {[
          ["story-continue-writing", "继续写作"],
          ["story-chapters", "章节"],
          ["story-settings-section", "设定"],
          ["story-relationships-section", "关系"],
          ["story-canon-boundary", "正典变更"],
          ["story-deterministic-checks", "确定性检查"],
        ].map(([id, label]) => (
          <button type="button" key={id} className={`story-overview-nav-item${activeSection === id ? " is-active" : ""}`} aria-current={activeSection === id ? "true" : undefined} aria-controls={id} onClick={() => scrollTo(id)}>{label}</button>
        ))}
      </nav>

      <section id="story-continue-writing" className="story-overview-hero rounded border p-4" style={{ background: "var(--bg-secondary)", borderColor: "var(--border-primary)" }}>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="min-w-0"><div className="text-sm font-semibold" style={{ color: "var(--text-primary)" }}>继续写作</div><div className="mt-1 text-sm truncate" style={{ color: "var(--text-secondary)" }}>{snapshot.chapterTitle || "选择一个章节继续"}</div><div className="mt-1 text-xs" style={{ color: "var(--text-tertiary)" }}>{snapshot.taskHeadline}</div></div>
          <button type="button" className="btn btn-primary min-h-[40px] rounded px-3 py-1.5 text-xs" style={{ background: "var(--accent-primary)", color: "white" }} onClick={() => void invokeWorkspace(snapshot.chapterId ? "openStoryChapter" : "focusStoryChapterCreator", snapshot.chapterId ? { id: snapshot.chapterId } : undefined)}>{snapshot.chapterId ? "打开章节" : "新建章节"}</button>
        </div>
      </section>

      <div id="story-overview-summary" className="story-overview-summary"><div className="story-overview-stats"><span className="story-overview-stat">{entities.length} 个设定</span><span className="story-overview-stat">{story.chapters.length} 个章节</span><span className="story-overview-stat">{relationships.length} 个关系</span><span className="story-overview-stat">{diagnostics.length} 项检查</span><span className="story-overview-stat">{commits.length} 个提交</span></div><button type="button" className="btn btn-secondary story-overview-context-toggle" onClick={() => void invokeWorkspace("toggleStoryContext")}>显示上下文</button></div>

      <section id="story-map-agent-entry" className="story-map-entry" aria-labelledby="story-map-agent-entry-title"><div className="min-w-0"><div id="story-map-agent-entry-title" className="text-sm font-semibold" style={{ color: "var(--text-primary)" }}>故事创作入口</div><p className="mt-1 text-xs leading-5" style={{ color: "var(--text-secondary)" }}>结构化创作交给 Agent，作者确认后才会写入正典。</p></div><div className="flex flex-wrap items-center gap-2 shrink-0"><button type="button" className="rounded px-3 py-2 text-sm font-medium text-white" style={{ background: "var(--accent-primary)" }} onClick={() => void invokeWorkspace("openAgentPanel")}>打开 Agent</button><button id="story-map-settings-entry" type="button" className="rounded px-3 py-2 text-sm" style={{ color: "var(--text-secondary)", border: "1px solid var(--border-primary)" }} onClick={() => void invokeWorkspace("openSidebarPanel", "settings")}>打开全局设置</button></div></section>

      {story.status === "loading" && <p className="px-3 py-3 text-sm" role="status" style={{ color: "var(--text-tertiary)" }}>正在加载故事资料…</p>}
      {(story.status === "error" || story.status === "unknown") && <div className="mb-3 rounded border px-3 py-2 text-sm" role="alert" style={{ borderColor: "var(--error)", color: "var(--error)" }}>{loadError || story.error || (story.status === "unknown" ? "故事资料状态未知" : "故事资料加载失败")}<button type="button" className="ml-2 rounded px-2 py-1 text-xs" style={{ border: "1px solid currentColor" }} onClick={() => setReloadKey((value) => value + 1)}>重试</button></div>}
      {operationError && <p className="mb-3 text-sm" role="alert" style={{ color: "var(--error)" }}>{operationError}</p>}

      <StoryChaptersPanel initialSnapshot={snapshot} />

      <section id="story-semantic-refactor" className="rounded border p-4" style={{ background: "var(--bg-secondary)", borderColor: "var(--border-primary)" }}>
        <div className="flex items-center justify-between gap-3"><div><h2 className="text-sm font-semibold" style={{ color: "var(--text-primary)" }}>语义重构</h2><p className="mt-1 text-xs" style={{ color: "var(--text-tertiary)" }}>只对当前章节的显式故事引用生成 revision 预览。</p></div><span className="text-xs" style={{ color: "var(--text-tertiary)" }}>{snapshot.chapterId ? snapshot.chapterTitle : "未选择章节"}</span></div>
        <form className="mt-3 grid gap-2 sm:grid-cols-[1fr_1fr_auto]" onSubmit={previewRefactor}><select value={refactorEntityId} onChange={(event) => setRefactorEntityId(event.target.value)} className="rounded px-2 py-1.5 text-xs" style={{ background: "var(--bg-primary)", color: "var(--text-primary)", border: "1px solid var(--border-primary)" }} aria-label="选择设定"><option value="">选择设定</option>{entities.map((entity) => <option key={entity.id} value={entity.id}>{String(entity.name || entity.id)}</option>)}</select><input value={refactorReplacement} onChange={(event) => setRefactorReplacement(event.target.value)} className="rounded px-2 py-1.5 text-xs" style={{ background: "var(--bg-primary)", color: "var(--text-primary)", border: "1px solid var(--border-primary)" }} placeholder="新显示名" aria-label="新显示名" /><button type="submit" className="rounded px-2 py-1.5 text-xs" style={{ background: "var(--accent-light)", color: "var(--accent-primary)" }} disabled={refactorBusy || !snapshot.chapterId}>生成预览</button></form>
        {refactorPreview && <div className="mt-3 rounded p-3 text-xs" style={{ background: "var(--bg-primary)", border: "1px solid var(--border-primary)" }}><div className="flex items-center justify-between gap-3"><span style={{ color: "var(--text-secondary)" }}>{Array.isArray(refactorPreview.changes) ? refactorPreview.changes.length : 0} 项变更</span>{Array.isArray(refactorPreview.changes) && refactorPreview.changes.length > 0 && <button type="button" className="rounded px-2 py-1" style={{ background: "var(--accent-primary)", color: "white" }} disabled={refactorBusy} onClick={() => void applyRefactor()}>确认并生成新 revision</button>}</div>{Array.isArray(refactorPreview.changes) && refactorPreview.changes.map((change: StoryRecord, index: number) => <div key={`${change.reference_id || "change"}-${index}`} className="mt-2 grid gap-1 sm:grid-cols-2"><code className="break-all" style={{ color: "var(--text-tertiary)" }}>{String(change.original || "")}</code><code className="break-all" style={{ color: "var(--accent-primary)" }}>{String(change.replacement || "")}</code></div>)}</div>}
      </section>

      <div className="grid gap-5 lg:grid-cols-2">
        <section id="story-settings-section" className="story-overview-secondary rounded border" data-surface="story-overview-secondary" data-react-story-section="true" style={{ background: "var(--bg-secondary)", borderColor: "var(--border-primary)" }}>
          <div className="px-4 py-3 flex items-center gap-3" style={{ color: "var(--text-primary)", borderBottom: "1px solid var(--border-primary)" }}><div className="font-semibold flex-1">设定</div><input value={entityQuery} onChange={(event) => setEntityQuery(event.target.value)} className="w-44 max-w-[45%] rounded px-2 py-1.5 text-xs" style={{ background: "var(--bg-primary)", color: "var(--text-primary)", border: "1px solid var(--border-primary)" }} placeholder="筛选设定" aria-label="筛选设定" /></div>
          <div id="story-settings-list" className="story-settings-list p-4 space-y-2">
            {(hiddenCount > 0 || duplicateCount > 0) && <div className="story-data-notice" role="status"><span>原始数据未删除：{hiddenCount ? `${hiddenCount} 条导入噪声` : ""}{hiddenCount && duplicateCount ? "，" : ""}{duplicateCount ? `${duplicateCount} 条重复设定` : ""}。</span><button type="button" onClick={() => setShowHiddenEntities((value) => !value)}>{showHiddenEntities ? "显示清理视图" : "显示原始记录"}</button></div>}
            {story.status === "ready" && entities.length === 0 && <div className="story-empty-state" data-empty-state="story-settings" role="status"><p>还没有设定。</p><button type="button" className="mt-2 rounded px-3 py-2 text-sm" style={{ color: "var(--accent-primary)", border: "1px solid var(--border-primary)" }} onClick={() => { setEntityFormOpen(true); setEditingEntityId(""); }}>添加设定</button></div>}
            {entities.length > 0 && filteredEntities.length === 0 && <p className="story-empty-state" role="status">没有匹配的设定。</p>}
            {filteredEntities.map((entity) => <div key={entity.id} className="flex items-start justify-between gap-3 py-2" data-entity-name={String(entity.name || "")} style={{ borderBottom: "1px solid var(--border-primary)" }}><div className="min-w-0"><div className="font-medium" style={{ color: "var(--text-primary)" }}>{String(entity.name || "")}</div><div className="text-xs" style={{ color: "var(--text-tertiary)" }}>{String(entity.kind || "设定")} · {String(entity.status || "active")}</div></div><div className="flex items-start gap-2"><div className="text-xs text-right max-w-[16rem]" style={{ color: "var(--text-secondary)" }}>{String(entity.summary || "")}</div><button type="button" className="shrink-0 rounded px-2 py-1 text-xs" style={{ color: "var(--accent-primary)", border: "1px solid var(--border-primary)" }} onClick={() => openEntity(entity)} aria-label={`打开设定：${String(entity.name || "")}`}>打开</button>{pendingDeleteEntityId === entity.id ? <button type="button" className="shrink-0 rounded px-2 py-1 text-xs" style={{ color: "var(--error)", border: "1px solid var(--error)" }} disabled={entityBusy} onClick={() => void deleteEntity(entity)}>确认删除</button> : <button type="button" className="shrink-0 rounded px-2 py-1 text-xs" style={{ color: "var(--error)", border: "1px solid var(--error)" }} disabled={entityBusy} onClick={() => void deleteEntity(entity)} aria-label={`删除设定：${String(entity.name || "")}`}>删除设定</button>}</div></div>)}
            <button type="button" className="rounded px-3 py-2 text-sm" style={{ color: "var(--accent-primary)", border: "1px solid var(--border-primary)" }} onClick={() => { setEntityFormOpen(true); setEditingEntityId(""); setEntityDraft({ kind: "character", name: "", aliases: "", summary: "", status: "active", expected_updated_at: "" }); }}>添加设定</button>
            {entityFormOpen && <form className="mt-3 space-y-2 rounded border p-3" onSubmit={saveEntity}><div className="grid gap-2 sm:grid-cols-2"><select value={entityDraft.kind} onChange={(event) => setEntityDraft((draft) => ({ ...draft, kind: event.target.value }))} aria-label="设定类型" className="rounded px-2 py-1.5 text-sm" style={{ background: "var(--bg-primary)", color: "var(--text-primary)", border: "1px solid var(--border-primary)" }}><option value="character">人物</option><option value="world">世界</option><option value="place">地点</option><option value="organization">组织</option><option value="world_rule">世界规则</option></select><input value={entityDraft.name} onChange={(event) => setEntityDraft((draft) => ({ ...draft, name: event.target.value }))} aria-label="设定名称" placeholder="名称" className="rounded px-2 py-1.5 text-sm" style={{ background: "var(--bg-primary)", color: "var(--text-primary)", border: "1px solid var(--border-primary)" }} /></div><input value={entityDraft.aliases} onChange={(event) => setEntityDraft((draft) => ({ ...draft, aliases: event.target.value }))} aria-label="设定别名" placeholder="别名，用逗号分隔" className="w-full rounded px-2 py-1.5 text-sm" style={{ background: "var(--bg-primary)", color: "var(--text-primary)", border: "1px solid var(--border-primary)" }} /><textarea value={entityDraft.summary} onChange={(event) => setEntityDraft((draft) => ({ ...draft, summary: event.target.value }))} aria-label="设定定义" placeholder="定义" rows={3} className="w-full rounded px-2 py-1.5 text-sm" style={{ background: "var(--bg-primary)", color: "var(--text-primary)", border: "1px solid var(--border-primary)" }} /><div className="flex gap-2"><button type="submit" className="rounded px-3 py-2 text-sm text-white" style={{ background: "var(--accent-primary)" }} disabled={entityBusy}>{entityBusy ? "保存中…" : editingEntityId ? "保存设定" : "创建设定"}</button><button type="button" className="rounded px-3 py-2 text-sm" style={{ color: "var(--text-secondary)", border: "1px solid var(--border-primary)" }} onClick={() => setEntityFormOpen(false)}>取消</button></div></form>}
          </div>
        </section>

        <section id="story-relationships-section" className="story-overview-secondary rounded border" data-surface="story-overview-secondary" data-react-story-section="true" style={{ background: "var(--bg-secondary)", borderColor: "var(--border-primary)" }}><div className="px-4 py-3 font-semibold" style={{ color: "var(--text-primary)", borderBottom: "1px solid var(--border-primary)" }}>关系</div><div className="p-4 space-y-2">{relationships.length === 0 ? <div className="story-empty-state" data-empty-state="story-relationships" role="status"><p>还没有关系。可以从故事上下文中维护人物与世界的联系。</p><button type="button" className="mt-3 rounded px-3 py-2 text-sm font-medium" style={{ background: "var(--accent-light)", color: "var(--accent-primary)" }} onClick={() => void invokeWorkspace("focusStoryRelationshipCreator")}>创建关系</button></div> : relationships.map((relationship) => <div key={relationship.id} className="py-2" style={{ borderBottom: "1px solid var(--border-primary)" }}><div className="font-medium text-sm" style={{ color: "var(--text-primary)" }}>{entityName(entities, relationship.source_entity_id || relationship.source_id)} → {String(relationship.relation_type || "关系")} → {entityName(entities, relationship.target_entity_id || relationship.target_id)}</div><div className="text-xs mt-1" style={{ color: "var(--text-tertiary)" }}>{String(relationship.status || "active")} · {String(relationship.revision_id || "initial")}</div><button type="button" className="mt-2 rounded px-2 py-1 text-xs" style={{ color: "var(--error)", border: "1px solid var(--error)" }} onClick={() => void storyService.deleteRelationship(snapshot.projectId.trim(), relationship.id, String(relationship.revision_id || "")).then(() => setReloadKey((value) => value + 1)).catch((error) => setOperationError(storyError(error)))}>删除关系</button></div>)}</div></section>
      </div>

      <section id="story-canon-boundary" className="story-overview-secondary rounded border" data-surface="story-overview-secondary" data-react-story-section="true" style={{ background: "var(--bg-secondary)", borderColor: "var(--border-primary)" }}><div className="px-4 py-3 flex items-center justify-between" style={{ borderBottom: "1px solid var(--border-primary)" }}><div className="font-semibold" style={{ color: "var(--text-primary)" }}>正典变更</div><span className="text-xs" style={{ color: "var(--text-tertiary)" }}>{snapshot.proposalCount} 项待处理</span></div><div className="p-4 flex flex-wrap items-center justify-between gap-3"><p className="max-w-2xl text-sm leading-6" style={{ color: "var(--text-secondary)" }}>Agent 只提交候选操作；作者确认后才会写入正典并生成 Story Commit。</p><div className="flex flex-wrap gap-2 shrink-0"><button type="button" className="rounded px-3 py-2 text-sm" style={{ color: "var(--accent-primary)", border: "1px solid var(--border-primary)" }} onClick={() => void invokeWorkspace("openAgentPanel")}>打开 Agent</button><button type="button" className="rounded px-3 py-2 text-sm" style={{ color: "var(--text-secondary)", border: "1px solid var(--border-primary)" }} onClick={() => { setHistoryOpen(true); scrollTo("story-story-control"); }}>查看 Story Commit</button></div></div></section>

      <section id="story-deterministic-checks" className="story-overview-secondary rounded border" data-surface="story-overview-secondary" data-react-story-section="true" style={{ background: "var(--bg-secondary)", borderColor: "var(--border-primary)" }}><div className="px-4 py-3 flex items-center justify-between" style={{ borderBottom: "1px solid var(--border-primary)" }}><div className="font-semibold" style={{ color: "var(--text-primary)" }}>确定性检查</div><button type="button" className="rounded px-3 py-1.5 text-xs" style={{ background: "var(--accent-light)", color: "var(--accent-primary)" }} onClick={() => { setReloadKey((value) => value + 1); void invokeWorkspace("refreshStoryDiagnostics"); }}>运行检查</button></div><div className="p-4 space-y-2">{diagnostics.length === 0 ? <p className="story-empty-state" role="status">当前没有待处理问题。</p> : diagnostics.map((diagnostic, index) => <div key={`${diagnostic.code || "diagnostic"}-${index}`} className="flex items-center justify-between gap-3 py-2 text-sm" style={{ borderBottom: "1px solid var(--border-primary)" }}><span style={{ color: "var(--text-primary)" }}>{diagnostic.message || diagnostic.code || "检查项"}</span><span className="text-xs" style={{ color: "var(--text-tertiary)" }}>{diagnostic.severity || "info"}</span></div>)}</div></section>

      <section id="story-story-control" className="story-overview-secondary rounded border" data-surface="story-overview-secondary" data-react-story-section="true" style={{ background: "var(--bg-secondary)", borderColor: "var(--border-primary)" }}><div className="px-4 py-3 flex items-center justify-between" style={{ borderBottom: "1px solid var(--border-primary)" }}><div><div className="font-semibold" style={{ color: "var(--text-primary)" }}>故事控制</div><div className="text-xs mt-1" style={{ color: "var(--text-tertiary)" }}>用明确的 Story Commit 记录作者确认过的故事状态。</div></div><span className="text-xs" style={{ color: "var(--text-tertiary)" }}>{commits.length} 个提交</span></div><form className="p-4 flex flex-col sm:flex-row gap-2" onSubmit={createCommit}><input value={commitMessage} onChange={(event) => setCommitMessage(event.target.value)} className="flex-1 rounded px-3 py-2 text-sm" style={{ background: "var(--bg-primary)", color: "var(--text-primary)", border: "1px solid var(--border-primary)" }} placeholder="提交说明" aria-label="提交说明" /><button type="submit" className="rounded px-3 py-2 text-sm text-white" style={{ background: "var(--accent-primary)" }}>创建检查点</button></form><details id="story-history-disclosure" open={historyOpen} onToggle={(event) => setHistoryOpen(event.currentTarget.open)}><summary className="story-history-summary"><span>查看 Story Commit 历史</span><span className="text-xs font-normal" style={{ color: "var(--text-tertiary)" }}>{commits.length} 个提交</span></summary><div className="story-history-list px-4 pb-4 space-y-2">{commits.length === 0 ? <p className="story-empty-state" role="status">还没有提交。</p> : commits.map((commit) => <div key={String(commit.id)} className="flex items-start justify-between gap-3 py-2" style={{ borderBottom: "1px solid var(--border-primary)" }}><div className="min-w-0"><div className="text-sm font-medium truncate" style={{ color: "var(--text-primary)" }}>{commit.message}</div><div className="text-xs mt-1" style={{ color: "var(--text-tertiary)" }}>{[commit.author, commit.created_at].filter(Boolean).join(" · ")}</div></div><div className="flex shrink-0 items-center gap-2"><button type="button" className="rounded px-2 py-1 text-xs" style={{ color: "var(--text-secondary)", border: "1px solid var(--border-primary)" }} onClick={() => void storyService.commitDiff(snapshot.projectId.trim(), String(commit.id)).then(setCommitDiff).catch((error) => setOperationError(storyError(error)))}>比较</button><button type="button" className="rounded px-2 py-1 text-xs" style={{ color: "var(--accent-primary)", border: "1px solid var(--border-primary)" }} onClick={() => void storyService.restoreCommit(snapshot.projectId.trim(), String(commit.id)).then(() => setReloadKey((value) => value + 1)).catch((error) => setOperationError(storyError(error)))}>恢复</button></div>{commitDiff && commitDiff.base_commit_id === commit.id && <div className="basis-full pb-2 text-xs" style={{ color: "var(--text-secondary)" }}>已加载该提交的差异。</div>}</div>)}</div></details></section>

      <section id="story-graph-panel" className="rounded border p-4" style={{ background: "var(--bg-secondary)", borderColor: "var(--border-primary)" }}><div className="flex items-center justify-between gap-3"><div><h2 className="text-sm font-semibold" style={{ color: "var(--text-primary)" }}>故事图谱</h2><p className="mt-1 text-xs" style={{ color: "var(--text-tertiary)" }}>{Array.isArray((story.graph as StoryRecord | null)?.nodes) ? (story.graph as StoryRecord).nodes.length : 0} 个节点 · {Array.isArray((story.graph as StoryRecord | null)?.edges) ? (story.graph as StoryRecord).edges.length : 0} 条边</p></div><button type="button" className="rounded px-3 py-2 text-sm" style={{ color: "var(--accent-primary)", border: "1px solid var(--border-primary)" }} onClick={() => void invokeWorkspace("openStoryGraph", "relationships")}>打开图谱</button></div></section>
    </div>
  );
}
