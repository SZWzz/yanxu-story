import { useLayoutEffect, useState } from "react";
import { createApiClient } from "../services/api-client";
import { createStoryService } from "../services/story-service";
import { invokeWorkspace } from "./workspace-bridge";
import type { WorkspaceSnapshot } from "./workspace-types";

type StoryDeliveryPanelProps = { snapshot: WorkspaceSnapshot };
type DeliveryRecord = Record<string, any>;

const storyService = createStoryService(createApiClient());

function errorText(error: unknown) {
  return error instanceof Error ? error.message : String(error || "交付预览失败");
}

export default function StoryDeliveryPanel({ snapshot }: StoryDeliveryPanelProps) {
  const [format, setFormat] = useState("markdown");
  const [title, setTitle] = useState(snapshot.storyProjectName);
  const [preview, setPreview] = useState<DeliveryRecord | null>(null);
  const [deliveries, setDeliveries] = useState<DeliveryRecord[]>([]);
  const [status, setStatus] = useState<"loading" | "ready" | "error" | "unknown">("loading");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const load = async (nextFormat = format) => {
    const projectId = snapshot.projectId.trim();
    if (!projectId) return;
    setStatus("loading");
    setError("");
    try {
      const [nextPreview, history] = await Promise.all([
        storyService.getDeliveryPreview(projectId, nextFormat),
        storyService.listDeliveries(projectId),
      ]);
      setPreview(nextPreview);
      const values = Array.isArray(history.deliveries) ? history.deliveries : [];
      setDeliveries(values.filter((item): item is DeliveryRecord => Boolean(item && typeof item === "object")));
      setStatus("ready");
    } catch (loadError) {
      setStatus(loadError instanceof TypeError ? "unknown" : "error");
      setError(errorText(loadError));
    }
  };

  useLayoutEffect(() => {
    if (snapshot.storyWorkspaceView !== "delivery" || !snapshot.storyWorkspaceOpen || !snapshot.storyProjectReady) return;
    void load();
  }, [snapshot.projectId, snapshot.storyProjectReady, snapshot.storyWorkspaceOpen, snapshot.storyWorkspaceView]);

  useLayoutEffect(() => {
    if (snapshot.storyWorkspaceView !== "delivery") return undefined;
    const removeLegacy = () => document.querySelectorAll<HTMLElement>('#story-delivery:not([data-react-story-delivery="true"])').forEach((node) => node.remove());
    removeLegacy();
    const parent = document.body;
    const observer = new MutationObserver(removeLegacy);
    observer.observe(parent, { childList: true, subtree: true });
    return () => observer.disconnect();
  }, [snapshot.storyWorkspaceView]);

  const create = async () => {
    const projectId = snapshot.projectId.trim();
    if (!projectId || preview?.status !== "ready") return;
    setBusy(true);
    setError("");
    try {
      const artifact = await storyService.createDelivery(projectId, { format, title: title.trim() || snapshot.storyProjectName });
      setDeliveries((current) => [artifact, ...current]);
    } catch (createError) {
      setError(errorText(createError));
    } finally {
      setBusy(false);
    }
  };

  if (!snapshot.storyWorkspaceOpen || snapshot.storyWorkspaceView !== "delivery" || !snapshot.storyProjectReady) return null;

  return (
    <div id="story-delivery" className="story-workspace-content story-delivery-content" data-react-story-delivery="true">
      <header className="rounded border p-4" style={{ background: "var(--bg-secondary)", borderColor: "var(--border-primary)" }}><div className="flex flex-wrap items-start justify-between gap-3"><div><div className="text-xs font-semibold uppercase tracking-wide" style={{ color: "var(--text-tertiary)" }}>交付</div><h2 className="mt-1 text-lg font-semibold" style={{ color: "var(--text-primary)" }}>生成有序的故事文件</h2><p className="mt-2 text-sm" style={{ color: "var(--text-secondary)" }}>交付只读取当前项目已确认的章节，不改变正文和正典。</p></div><button type="button" className="rounded px-3 py-2 text-sm" style={{ color: "var(--text-secondary)", border: "1px solid var(--border-primary)" }} onClick={() => void invokeWorkspace("openStoryWorkspace")}>返回故事地图</button></div></header>
      {error && <div className="rounded border px-4 py-3 text-sm" role="alert" style={{ borderColor: "var(--error)", color: "var(--error)" }}>{error}<button type="button" className="ml-2 rounded px-2 py-1 text-xs" style={{ border: "1px solid currentColor" }} onClick={() => void load()}>重试</button></div>}
      <section className="rounded border p-4" style={{ background: "var(--bg-secondary)", borderColor: "var(--border-primary)" }}><div className="flex flex-wrap items-end gap-3"><label><span className="block text-sm font-medium mb-1" style={{ color: "var(--text-primary)" }}>格式</span><select id="story-delivery-format" value={format} onChange={(event) => { setFormat(event.target.value); void load(event.target.value); }} className="min-h-[44px] rounded px-3 py-2 text-sm" style={{ background: "var(--bg-primary)", color: "var(--text-primary)", border: "1px solid var(--border-primary)" }}><option value="markdown">Markdown</option><option value="html">HTML</option></select></label><label className="min-w-[16rem] flex-1"><span className="block text-sm font-medium mb-1" style={{ color: "var(--text-primary)" }}>交付标题</span><input id="story-delivery-title" value={title} onChange={(event) => setTitle(event.target.value)} className="min-h-[44px] w-full rounded px-3 py-2 text-sm" style={{ background: "var(--bg-primary)", color: "var(--text-primary)", border: "1px solid var(--border-primary)" }} /></label><button type="button" className="min-h-[44px] rounded px-4 py-2 text-sm" style={{ color: "var(--accent-primary)", border: "1px solid var(--accent-primary)" }} onClick={() => void load()}>刷新预检</button><button type="button" className="min-h-[44px] rounded px-4 py-2 text-sm font-medium text-white" style={{ background: "var(--accent-primary)" }} disabled={busy || preview?.status !== "ready"} onClick={() => void create()}>{busy ? "生成中…" : "生成交付文件"}</button></div><div className="mt-4 flex flex-wrap items-center gap-3 text-sm"><span style={{ color: "var(--text-primary)" }}>交付状态</span><span className="rounded-full px-2.5 py-1 text-xs" style={{ background: preview?.status === "ready" ? "var(--accent-light)" : "var(--bg-tertiary)", color: preview?.status === "ready" ? "var(--accent-primary)" : "var(--error)" }}>{status === "loading" ? "loading" : preview?.status || status}</span><span className="text-xs" style={{ color: "var(--text-tertiary)" }}>{preview ? `${preview.chapter_count || 0} 个章节` : ""}</span></div></section>
      <section className="rounded border p-4" style={{ background: "var(--bg-secondary)", borderColor: "var(--border-primary)" }}><h3 className="font-semibold" style={{ color: "var(--text-primary)" }}>交付顺序</h3><div className="mt-3 space-y-2">{(Array.isArray(preview?.chapters) ? preview.chapters : []).map((chapter: DeliveryRecord) => <div key={String(chapter.id)} className="flex items-center justify-between gap-3 rounded border px-3 py-3" style={{ background: "var(--bg-primary)", borderColor: "var(--border-primary)" }}><span className="min-w-0 truncate text-sm" style={{ color: "var(--text-primary)" }}>{chapter.title}</span><span className="shrink-0 text-xs" style={{ color: "var(--text-tertiary)" }}>{chapter.note_path}</span></div>)}</div></section>
      <section className="rounded border p-4" style={{ background: "var(--bg-secondary)", borderColor: "var(--border-primary)" }}><h3 className="font-semibold" style={{ color: "var(--text-primary)" }}>交付历史</h3>{deliveries.length === 0 ? <p className="mt-3 text-sm" style={{ color: "var(--text-tertiary)" }}>还没有交付文件。</p> : <div className="mt-3 space-y-2">{deliveries.map((artifact) => <a key={String(artifact.id)} className="flex min-h-[44px] items-center justify-between gap-3 rounded border px-3 py-2 text-sm" style={{ color: "var(--accent-primary)", borderColor: "var(--border-primary)" }} href={`/api/story/deliveries/${encodeURIComponent(String(artifact.id))}/download?project_id=${encodeURIComponent(snapshot.projectId)}`} target="_blank" rel="noopener">{String(artifact.manifest?.title || title)} · {String(artifact.format || format)}</a>)}</div>}</section>
    </div>
  );
}
