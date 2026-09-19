import { useEffect, useState } from "react";
import { createApiClient } from "../services/api-client";
import { createStoryService } from "../services/story-service";
import type { StoryChapter } from "../services/service-types";
import type { WorkspaceSnapshot } from "./workspace-types";
import { invokeWorkspace } from "./workspace-bridge";
import { STORYIDE_EVENTS } from "../state/events";

type StoryChaptersPanelProps = {
  initialSnapshot: WorkspaceSnapshot;
  onMounted?: () => void;
};

const api = createApiClient();
const storyService = createStoryService(api);

function normalizeNotePath(value: string) {
  const normalized = value.trim().replaceAll("\\", "/").replace(/^\/+|\/+$/g, "");
  if (!normalized || normalized.split("/").some((part) => !part || part === "." || part === "..")) return "";
  return /\.md$/i.test(normalized) ? normalized : `${normalized}.md`;
}

function chaptersFromResponse(response: unknown): StoryChapter[] {
  if (!response || typeof response !== "object") return [];
  const record = response as Record<string, unknown>;
  const values = Array.isArray(record.chapters) ? record.chapters : Array.isArray(record.items) ? record.items : [];
  return values.filter((item): item is StoryChapter => Boolean(item && typeof item === "object" && (item as StoryChapter).id));
}

export default function StoryChaptersPanel({ initialSnapshot, onMounted }: StoryChaptersPanelProps) {
  const [snapshot, setSnapshot] = useState(initialSnapshot);
  const [chapters, setChapters] = useState<StoryChapter[]>([]);
  const [path, setPath] = useState("");
  const [title, setTitle] = useState("");
  const [status, setStatus] = useState("planned");
  const [loadState, setLoadState] = useState<"idle" | "loading" | "ready" | "error" | "saving">("idle");
  const [error, setError] = useState("");

  useEffect(() => {
    onMounted?.();
    const removeLegacy = () => document.querySelectorAll<HTMLElement>('#story-chapters:not([data-react-story-chapters="true"])').forEach((node) => node.remove());
    removeLegacy();
    const parent = document.getElementById("story-overview-scroll");
    if (!parent) return undefined;
    const observer = new MutationObserver(removeLegacy);
    observer.observe(parent, { childList: true, subtree: true });
    return () => observer.disconnect();
  }, [onMounted]);

  useEffect(() => {
    const listener = (event: Event) => {
      const detail = (event as CustomEvent<WorkspaceSnapshot>).detail;
      if (detail) setSnapshot(detail);
    };
    window.addEventListener(STORYIDE_EVENTS.workspaceState, listener);
    return () => window.removeEventListener(STORYIDE_EVENTS.workspaceState, listener);
  }, []);

  useEffect(() => {
    const projectId = snapshot.projectId.trim();
    if (!projectId || !snapshot.storyProjectReady || !snapshot.storyWorkspaceOpen || snapshot.storyWorkspaceView !== "overview") return;
    let active = true;
    setLoadState("loading");
    setError("");
    void storyService.listChapters(projectId).then((response) => {
      if (!active) return;
      setChapters(chaptersFromResponse(response));
      setLoadState("ready");
    }).catch((loadError) => {
      if (!active) return;
      setLoadState("error");
      setError(loadError instanceof Error ? loadError.message : "章节加载失败");
    });
    return () => { active = false; };
  }, [snapshot.projectId, snapshot.storyProjectReady, snapshot.storyWorkspaceOpen, snapshot.storyWorkspaceView, snapshot.chapterRevision]);

  const createChapter = async (event: React.FormEvent) => {
    event.preventDefault();
    const projectId = snapshot.projectId.trim();
    const notePath = normalizeNotePath(path);
    const chapterTitle = title.trim() || notePath.split("/").pop()?.replace(/\.md$/i, "") || "新章节";
    if (!projectId || !notePath) {
      setError("请输入章节 Markdown 路径");
      return;
    }
    setLoadState("saving");
    setError("");
    try {
      const chapter = await storyService.createChapter(projectId, { note_path: notePath, title: chapterTitle, status });
      setChapters((current) => [...current.filter((item) => item.id !== chapter.id), chapter]);
      setPath("");
      setTitle("");
      setStatus("planned");
      setLoadState("ready");
      await Promise.resolve(invokeWorkspace("loadStoryState"));
      await Promise.resolve(invokeWorkspace("openStoryChapter", chapter));
    } catch (createError) {
      setLoadState("error");
      setError(createError instanceof Error ? createError.message : "章节创建失败");
    }
  };

  if (!snapshot.storyWorkspaceOpen || snapshot.storyWorkspaceView !== "overview" || !snapshot.storyProjectReady) return null;

  return (
    <section id="story-chapters" data-react-story-chapters="true" className="rounded border" style={{ background: "var(--bg-secondary)", borderColor: "var(--border-primary)" }}>
      <div className="px-4 py-3 flex items-center justify-between" style={{ color: "var(--text-primary)", borderBottom: "1px solid var(--border-primary)" }}>
        <div>
          <div className="font-semibold">章节</div>
          <div className="text-xs mt-1" style={{ color: "var(--text-tertiary)" }}>Markdown 正文和 Story revision 共享同一个项目边界。</div>
        </div>
          <div className="flex items-center gap-2">
            <button type="button" className="rounded px-2 py-1 text-xs" style={{ color: "var(--accent-primary)", border: "1px solid var(--border-primary)" }} onClick={() => void Promise.resolve(invokeWorkspace("refreshStorySemantics"))} disabled={!snapshot.chapterId}>语义检查</button>
            <span className="text-xs" style={{ color: "var(--text-tertiary)" }}>{chapters.length}</span>
          </div>
      </div>
      <form className="p-4 grid gap-2 sm:grid-cols-[1.2fr_1fr_9rem_auto]" onSubmit={createChapter}>
        <input value={path} onChange={(event) => setPath(event.target.value)} className="rounded px-3 py-2 text-sm" style={{ background: "var(--bg-primary)", color: "var(--text-primary)", border: "1px solid var(--border-primary)" }} placeholder="章节/第一章.md" aria-label="章节路径" />
        <input id="story-chapter-title" value={title} onChange={(event) => setTitle(event.target.value)} className="rounded px-3 py-2 text-sm" style={{ background: "var(--bg-primary)", color: "var(--text-primary)", border: "1px solid var(--border-primary)" }} placeholder="章节标题" aria-label="章节标题" />
        <select value={status} onChange={(event) => setStatus(event.target.value)} className="rounded px-3 py-2 text-sm" style={{ background: "var(--bg-primary)", color: "var(--text-primary)", border: "1px solid var(--border-primary)" }} aria-label="章节状态">
          <option value="planned">计划中</option>
          <option value="drafting">写作中</option>
          <option value="review">待审阅</option>
          <option value="completed">已完成</option>
        </select>
        <button type="submit" className="rounded px-3 py-2 text-sm font-medium text-white" style={{ background: "var(--accent-primary)" }} disabled={loadState === "saving"}>{loadState === "saving" ? "创建中…" : "绑定章节"}</button>
      </form>
      {loadState === "loading" ? <p className="px-4 pb-4 text-sm" style={{ color: "var(--text-tertiary)" }} role="status">正在加载章节…</p> : null}
      {error ? <p className="px-4 pb-4 text-sm" style={{ color: "var(--error)" }} role="alert">{error}</p> : null}
      <div className="px-4 pb-4 space-y-2">
        {loadState === "ready" && chapters.length === 0 ? <p className="story-empty-state" role="status">还没有章节。</p> : null}
        {chapters.map((chapter) => (
          <div key={chapter.id} className="flex items-center justify-between gap-3 py-2" style={{ borderBottom: "1px solid var(--border-primary)" }}>
            <div className="min-w-0">
              <div className="font-medium truncate" style={{ color: "var(--text-primary)" }}>{chapter.title || chapter.note_path}</div>
              <div className="text-xs mt-1 truncate" style={{ color: "var(--text-tertiary)" }}>{chapter.note_path} · {chapter.current_revision_id || "initial"}</div>
            </div>
            <div className="flex items-center gap-2 shrink-0">
              <span className="text-xs" style={{ color: "var(--text-secondary)" }}>{chapter.status || "planned"}</span>
              <button type="button" className="rounded px-2 py-1 text-xs" style={{ color: "var(--accent-primary)", border: "1px solid var(--border-primary)" }} onClick={() => void Promise.resolve(invokeWorkspace("openStoryChapter", chapter))}>打开正文</button>
            </div>
          </div>
        ))}
      </div>
  </section>
  );
}
