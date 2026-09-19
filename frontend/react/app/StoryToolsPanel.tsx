import { useEffect, useLayoutEffect, useState } from "react";
import { createApiClient } from "../services/api-client";
import { createStoryService } from "../services/story-service";
import { invokeWorkspace } from "./workspace-bridge";
import type { WorkspaceSnapshot } from "./workspace-types";

type StoryToolsPanelProps = { snapshot: WorkspaceSnapshot };
type StoryRecord = Record<string, any>;
type ToolView = "rag" | "jobs" | "backup" | "data";

const storyService = createStoryService(createApiClient());

function message(error: unknown) {
  return error instanceof Error ? error.message : String(error || "故事工具请求失败");
}

function list(response: unknown, key: string) {
  if (!response || typeof response !== "object") return [] as StoryRecord[];
  const value = (response as StoryRecord)[key] ?? (response as StoryRecord).items;
  return Array.isArray(value) ? value.filter((item): item is StoryRecord => Boolean(item && typeof item === "object")) : [];
}

export default function StoryToolsPanel({ snapshot }: StoryToolsPanelProps) {
  const [view, setView] = useState<ToolView>("jobs");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [ragQuery, setRagQuery] = useState("");
  const [ragResults, setRagResults] = useState<StoryRecord[]>([]);
  const [contextQuery, setContextQuery] = useState("");
  const [contextBundle, setContextBundle] = useState<StoryRecord | null>(null);
  const [jobs, setJobs] = useState<StoryRecord[]>([]);
  const [jobTask, setJobTask] = useState("story.direction");
  const [jobPrompt, setJobPrompt] = useState("");
  const [backups, setBackups] = useState<StoryRecord[]>([]);
  const [facts, setFacts] = useState<StoryRecord[]>([]);
  const [threads, setThreads] = useState<StoryRecord[]>([]);

  const projectId = snapshot.projectId.trim();

  const refreshJobs = async () => {
    if (!projectId) return;
    try {
      const result = await storyService.listJobs(projectId);
      setJobs(list(result, "jobs"));
    } catch (loadError) {
      setError(message(loadError));
    }
  };

  const refreshBackup = async () => {
    if (!projectId) return;
    try {
      const result = await storyService.listBackups(projectId);
      setBackups(list(result, "backups"));
    } catch (loadError) {
      setError(message(loadError));
    }
  };

  const refreshData = async () => {
    if (!projectId) return;
    try {
      const [factsResult, threadsResult] = await Promise.all([storyService.listFacts(projectId), storyService.listThreads(projectId)]);
      setFacts(list(factsResult, "facts"));
      setThreads(list(threadsResult, "threads"));
    } catch (loadError) {
      setError(message(loadError));
    }
  };

  useEffect(() => {
    if (snapshot.storyWorkspaceView !== "tools" || !snapshot.storyWorkspaceOpen || !snapshot.storyProjectReady) return;
    setError("");
    if (view === "jobs") void refreshJobs();
    if (view === "backup") void refreshBackup();
    if (view === "data") void refreshData();
  }, [projectId, snapshot.storyProjectReady, snapshot.storyWorkspaceOpen, snapshot.storyWorkspaceView, view]);

  useLayoutEffect(() => {
    if (snapshot.storyWorkspaceView !== "tools") return undefined;
    const removeLegacy = () => document.querySelectorAll<HTMLElement>('#story-tools:not([data-react-story-tools="true"])').forEach((node) => node.remove());
    removeLegacy();
    const observer = new MutationObserver(removeLegacy);
    observer.observe(document.body, { childList: true, subtree: true });
    return () => observer.disconnect();
  }, [snapshot.storyWorkspaceView]);

  const searchRag = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!projectId || !ragQuery.trim()) return;
    setBusy(true);
    setError("");
    try {
      const result = await storyService.ragSearch(projectId, ragQuery.trim(), 20);
      setRagResults(list(result, "results"));
    } catch (searchError) {
      setError(message(searchError));
    } finally {
      setBusy(false);
    }
  };

  const previewContext = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!projectId) return;
    setBusy(true);
    setError("");
    try {
      setContextBundle(await storyService.contextPreview(projectId, { query: contextQuery.trim(), scene: "chapter_generation", max_chars: 12000 }));
    } catch (contextError) {
      setError(message(contextError));
    } finally {
      setBusy(false);
    }
  };

  const createJob = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!projectId || !jobPrompt.trim()) return;
    setBusy(true);
    setError("");
    try {
      await storyService.createJob(projectId, { task: jobTask, prompt: jobPrompt.trim(), output_mode: "json" });
      setJobPrompt("");
      await refreshJobs();
    } catch (jobError) {
      setError(message(jobError));
    } finally {
      setBusy(false);
    }
  };

  const jobAction = async (job: StoryRecord, action: "run" | "cancel" | "retry") => {
    setBusy(true);
    setError("");
    try {
      if (action === "run") await storyService.runJob(projectId, String(job.id));
      if (action === "cancel") await storyService.cancelJob(projectId, String(job.id));
      if (action === "retry") await storyService.retryJob(projectId, String(job.id));
      await refreshJobs();
    } catch (jobError) {
      setError(message(jobError));
    } finally {
      setBusy(false);
    }
  };

  const createBackup = async () => {
    setBusy(true);
    setError("");
    try {
      await storyService.createBackup(projectId, { include_notes: true });
      await refreshBackup();
    } catch (backupError) {
      setError(message(backupError));
    } finally {
      setBusy(false);
    }
  };

  if (!snapshot.storyWorkspaceOpen || snapshot.storyWorkspaceView !== "tools" || !snapshot.storyProjectReady) return null;

  return (
    <div id="story-tools" className="story-workspace-content story-tools-content" data-react-story-tools="true">
      <section id="story-canon-boundary" className="story-overview-secondary rounded border" data-react-story-section="true" style={{ background: "var(--bg-secondary)", borderColor: "var(--border-primary)" }}><div className="p-4 flex flex-wrap items-center justify-between gap-3"><span className="text-sm" style={{ color: "var(--text-secondary)" }}>作者确认边界仍由当前 Agent 会话负责。</span><button type="button" className="rounded px-3 py-2 text-sm" style={{ color: "var(--accent-primary)", border: "1px solid var(--border-primary)" }} onClick={() => void invokeWorkspace("openAgentPanel")}>打开 Agent</button><button type="button" className="rounded px-3 py-2 text-sm" style={{ color: "var(--text-secondary)", border: "1px solid var(--border-primary)" }} onClick={() => void invokeWorkspace("openStoryWorkspace")}>查看 Story Commit</button></div></section>
      <header className="rounded border p-4" style={{ background: "var(--bg-secondary)", borderColor: "var(--border-primary)" }}><div className="flex flex-wrap items-start justify-between gap-3"><div><div className="text-xs font-semibold uppercase tracking-wide" style={{ color: "var(--text-tertiary)" }}>故事工具</div><h2 className="mt-1 text-lg font-semibold" style={{ color: "var(--text-primary)" }}>检索、任务、备份与故事数据</h2></div><div className="flex flex-wrap gap-2"><button id="story-tools-settings-link" type="button" className="rounded px-3 py-2 text-sm" style={{ color: "var(--text-secondary)", border: "1px solid var(--border-primary)" }} onClick={() => void invokeWorkspace("openSidebarPanel", "settings")}>打开全局设置</button><button type="button" className="rounded px-3 py-2 text-sm" style={{ color: "var(--text-secondary)", border: "1px solid var(--border-primary)" }} onClick={() => void invokeWorkspace("openStoryWorkspace")}>返回故事地图</button></div></div><nav className="mt-4 flex flex-wrap gap-2" role="tablist" aria-label="故事工具">{([["rag", "RAG"], ["jobs", "任务"], ["backup", "备份"], ["data", "数据"]] as const).map(([id, label]) => <button type="button" key={id} role="tab" className={`rounded px-3 py-2 text-sm${view === id ? " font-semibold" : ""}`} style={view === id ? { background: "var(--accent-light)", color: "var(--accent-primary)" } : { color: "var(--text-secondary)", border: "1px solid var(--border-primary)" }} aria-selected={view === id} onClick={() => setView(id)}>{label}</button>)}</nav></header>
      {error && <div className="rounded px-4 py-3 text-sm" role="alert" style={{ background: "var(--bg-secondary)", color: "var(--error)", border: "1px solid var(--error)" }}>{error}<button type="button" className="ml-2 rounded px-2 py-1 text-xs" style={{ border: "1px solid currentColor" }} onClick={() => setError("")}>关闭</button></div>}
      {view === "rag" && <section id="story-tool-rag" role="tabpanel" className="rounded border" style={{ background: "var(--bg-secondary)", borderColor: "var(--border-primary)" }}><div className="px-4 py-3" style={{ borderBottom: "1px solid var(--border-primary)" }}><h3 className="font-semibold" style={{ color: "var(--text-primary)" }}>RAG 检索</h3><p className="mt-1 text-xs" style={{ color: "var(--text-tertiary)" }}>检索结果只来自当前项目，并保留 provider unavailable/unknown 状态。</p></div><form className="p-4 flex flex-col gap-2 sm:flex-row" onSubmit={searchRag}><input value={ragQuery} onChange={(event) => setRagQuery(event.target.value)} className="flex-1 rounded px-3 py-2 text-sm" style={{ background: "var(--bg-primary)", color: "var(--text-primary)", border: "1px solid var(--border-primary)" }} placeholder="检索故事资料" aria-label="RAG 检索" /><button type="submit" className="rounded px-3 py-2 text-sm font-medium text-white" style={{ background: "var(--accent-primary)" }} disabled={busy}>搜索</button></form><div className="px-4 pb-4 space-y-2">{ragQuery && !busy && ragResults.length === 0 ? <p className="text-sm" style={{ color: "var(--text-tertiary)" }}>没有检索结果。</p> : ragResults.map((result, index) => <article key={String(result.id || result.path || index)} className="rounded p-3" style={{ background: "var(--bg-primary)", border: "1px solid var(--border-primary)" }}><div className="text-xs" style={{ color: "var(--text-tertiary)" }}>{String(result.path || result.source || "故事资料")}</div><p className="mt-2 text-sm whitespace-pre-wrap" style={{ color: "var(--text-secondary)" }}>{String(result.snippet || result.excerpt || result.text || result.content || "")}</p></article>)}</div><section id="story-context-builder" className="mx-4 mb-4 rounded border" style={{ background: "var(--bg-primary)", borderColor: "var(--border-primary)" }}><div className="px-3 py-3"><h3 className="font-semibold text-sm" style={{ color: "var(--text-primary)" }}>上下文预览</h3></div><form className="p-3 flex gap-2" onSubmit={previewContext}><input value={contextQuery} onChange={(event) => setContextQuery(event.target.value)} className="flex-1 rounded px-2 py-1.5 text-xs" style={{ background: "var(--bg-secondary)", color: "var(--text-primary)", border: "1px solid var(--border-primary)" }} placeholder="上下文问题" aria-label="上下文问题" /><button type="submit" className="rounded px-3 py-1.5 text-xs text-white" style={{ background: "var(--accent-primary)" }} disabled={busy}>生成预览</button></form>{contextBundle && <div className="px-3 pb-3 text-xs" role="status" style={{ color: "var(--text-secondary)" }}>上下文已生成：{Array.isArray(contextBundle.visible_sources) ? contextBundle.visible_sources.length : 0} 个来源。</div>}</section></section>}
      {view === "jobs" && <section id="story-tool-jobs" role="tabpanel" className="space-y-5"><div className="grid gap-5 lg:grid-cols-2"><section className="rounded border" style={{ background: "var(--bg-secondary)", borderColor: "var(--border-primary)" }}><div className="px-4 py-3"><h3 className="font-semibold" style={{ color: "var(--text-primary)" }}>创建任务</h3></div><form className="p-4 space-y-3" onSubmit={createJob}><select value={jobTask} onChange={(event) => setJobTask(event.target.value)} id="story-job-task" className="w-full rounded px-3 py-2 text-sm" style={{ background: "var(--bg-primary)", color: "var(--text-primary)", border: "1px solid var(--border-primary)" }}><option value="story.direction">故事方向</option><option value="story.outline">大纲</option><option value="story.draft">草稿</option><option value="story.review">检查</option></select><textarea value={jobPrompt} onChange={(event) => setJobPrompt(event.target.value)} rows={6} className="w-full rounded px-3 py-2 text-sm" style={{ background: "var(--bg-primary)", color: "var(--text-primary)", border: "1px solid var(--border-primary)" }} placeholder="任务说明" aria-label="任务说明" /><button type="submit" className="rounded px-3 py-2 text-sm font-medium text-white" style={{ background: "var(--accent-primary)" }} disabled={busy}>创建任务</button></form></section><section className="rounded border" style={{ background: "var(--bg-secondary)", borderColor: "var(--border-primary)" }}><div className="px-4 py-3 flex items-center justify-between"><h3 className="font-semibold" style={{ color: "var(--text-primary)" }}>任务队列</h3><button type="button" className="rounded px-2 py-1 text-xs" style={{ color: "var(--accent-primary)", border: "1px solid var(--border-primary)" }} onClick={() => void refreshJobs()}>刷新</button></div><div className="p-4 space-y-2">{jobs.length === 0 ? <p className="text-sm" style={{ color: "var(--text-tertiary)" }}>暂无任务。</p> : jobs.map((job) => <div key={String(job.id)} className="rounded p-3" style={{ background: "var(--bg-primary)", border: "1px solid var(--border-primary)" }}><div className="flex items-center justify-between gap-3"><span className="text-sm font-medium" style={{ color: "var(--text-primary)" }}>{String(job.task || "任务")}</span><span className="text-xs" style={{ color: "var(--text-tertiary)" }}>{String(job.status || "unknown")}</span></div><div className="mt-2 flex gap-2"><button type="button" className="rounded px-2 py-1 text-xs" style={{ color: "var(--accent-primary)", border: "1px solid var(--border-primary)" }} onClick={() => void jobAction(job, "run")}>运行</button><button type="button" className="rounded px-2 py-1 text-xs" style={{ color: "var(--text-secondary)", border: "1px solid var(--border-primary)" }} onClick={() => void jobAction(job, "cancel")}>取消</button><button type="button" className="rounded px-2 py-1 text-xs" style={{ color: "var(--accent-primary)", border: "1px solid var(--border-primary)" }} onClick={() => void jobAction(job, "retry")}>重试</button></div></div>)}</div></section></div></section>}
      {view === "backup" && <section id="story-tool-backup" role="tabpanel" className="rounded border p-4" style={{ background: "var(--bg-secondary)", borderColor: "var(--border-primary)" }}><div className="flex items-center justify-between gap-3"><div><h3 className="font-semibold" style={{ color: "var(--text-primary)" }}>备份与恢复</h3><p className="mt-1 text-xs" style={{ color: "var(--text-tertiary)" }}>恢复前仍由作者显式确认，不覆盖当前项目之外的数据。</p></div><button type="button" className="rounded px-3 py-2 text-sm text-white" style={{ background: "var(--accent-primary)" }} disabled={busy} onClick={() => void createBackup()}>创建备份</button></div><div className="mt-4 space-y-2">{backups.length === 0 ? <p className="text-sm" style={{ color: "var(--text-tertiary)" }}>暂无备份。</p> : backups.map((backup) => <div key={String(backup.id)} className="rounded p-3 text-sm" style={{ background: "var(--bg-primary)", border: "1px solid var(--border-primary)", color: "var(--text-secondary)" }}>{String(backup.id)} · {String(backup.created_at || "")}</div>)}</div></section>}
      {view === "data" && <section id="story-tool-data" role="tabpanel" className="grid gap-5 lg:grid-cols-2"><section className="rounded border p-4" style={{ background: "var(--bg-secondary)", borderColor: "var(--border-primary)" }}><h3 className="font-semibold" style={{ color: "var(--text-primary)" }}>事实</h3>{facts.length === 0 ? <p className="mt-3 text-sm" style={{ color: "var(--text-tertiary)" }}>暂无事实。</p> : facts.map((fact) => <div key={String(fact.id)} className="mt-2 rounded p-2 text-sm" style={{ background: "var(--bg-primary)", color: "var(--text-secondary)" }}>{String(fact.predicate || fact.id)}</div>)}</section><section className="rounded border p-4" style={{ background: "var(--bg-secondary)", borderColor: "var(--border-primary)" }}><h3 className="font-semibold" style={{ color: "var(--text-primary)" }}>故事线</h3>{threads.length === 0 ? <p className="mt-3 text-sm" style={{ color: "var(--text-tertiary)" }}>暂无故事线。</p> : threads.map((thread) => <div key={String(thread.id)} className="mt-2 rounded p-2 text-sm" style={{ background: "var(--bg-primary)", color: "var(--text-secondary)" }}>{String(thread.title || thread.id)}</div>)}</section></section>}
    </div>
  );
}
