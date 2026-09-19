import { useEffect, useState } from "react";
import type { StoryContextRecord, WorkspaceSnapshot } from "./workspace-types";
import { invokeWorkspace } from "./workspace-bridge";
import { STORYIDE_EVENTS } from "../state/events";

type EditorSurfaceProps = {
  initialSnapshot: WorkspaceSnapshot;
};

function ContextEntity({ entity }: { entity: StoryContextRecord }) {
  return (
    <div className="flex items-stretch gap-1">
      <button type="button" className="min-w-0 flex-1 rounded px-3 py-2 text-left" style={{ background: "var(--bg-primary)", border: "1px solid var(--border-primary)" }} onClick={() => void invokeWorkspace("openStoryEntity", entity)}>
        <span className="block text-sm font-medium truncate" style={{ color: "var(--text-primary)" }}>{String(entity.name || entity.title || "未命名设定")}</span>
        <span className="block mt-1 text-xs" style={{ color: "var(--text-tertiary)" }}>{String(entity.kind || "设定")}</span>
      </button>
      <button type="button" className="shrink-0 rounded px-2 py-2 text-xs" style={{ color: "var(--text-secondary)", border: "1px solid var(--border-primary)" }} onClick={() => void invokeWorkspace("focusStoryEntityMention", entity)}>正文位置</button>
      <button type="button" className="shrink-0 rounded px-2 py-2 text-xs" style={{ color: "var(--accent-primary)", border: "1px solid var(--border-primary)" }} onClick={() => void invokeWorkspace("focusStoryEntityForAgent", entity)}>交给 Agent</button>
    </div>
  );
}

export default function EditorSurface({ initialSnapshot }: EditorSurfaceProps) {
  const [snapshot, setSnapshot] = useState(initialSnapshot);

  useEffect(() => {
    const listener = (event: Event) => {
      const detail = (event as CustomEvent<WorkspaceSnapshot>).detail;
      if (detail) setSnapshot(detail);
    };
    window.addEventListener(STORYIDE_EVENTS.workspaceState, listener);
    return () => window.removeEventListener(STORYIDE_EVENTS.workspaceState, listener);
  }, []);

  useEffect(() => {
    // The React slice owns the chapter action bar and inline context drawer.
    // Keep the existing Markdown editor/preview and its controller intact.
    const removeLegacySurface = () => {
      document.querySelectorAll<HTMLElement>('#editor-story-actions:not([data-react-editor-surface="true"]), #editor-story-context-drawer:not([data-react-editor-surface="true"])').forEach((node) => node.remove());
    };
    removeLegacySurface();
    // Alpine inserts this block through x-if while a note is opened. Keep the
    // observer scoped to the active chapter so a delayed legacy insertion
    // cannot create duplicate IDs or competing context actions.
    const observer = new MutationObserver(removeLegacySurface);
    observer.observe(document.body, { childList: true, subtree: true });
    return () => observer.disconnect();
  }, []);

  if (!snapshot.currentNote || !snapshot.chapterTitle) return null;
  const contextOpen = snapshot.editorContextOpen;

  return (
    <div className="react-editor-surface" data-react-editor-surface>
      <div id="editor-story-actions" className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 flex-shrink-0" data-react-editor-surface="true" data-agent-workspace-state="idle" style={{ background: "var(--bg-primary)", borderBottom: "1px solid var(--border-primary)" }}>
        <div className="min-w-0 flex items-center gap-2 text-xs" style={{ color: "var(--text-secondary)" }}>
          <span className="shrink-0">本章</span>
          <span className="font-semibold truncate" style={{ color: "var(--text-primary)" }}>{snapshot.chapterTitle}</span>
          {snapshot.chapterStatus && <span className="shrink-0 rounded-full px-2 py-0.5" style={{ background: "var(--bg-tertiary)" }}>{snapshot.chapterStatus}</span>}
          {snapshot.storyDirectionHint && <span className="hidden md:inline shrink-0" style={{ color: "var(--text-tertiary)" }}>{snapshot.storyDirectionHint}</span>}
        </div>
        <div id="editor-story-action-group" className="editor-story-action-group shrink-0">
          <button id="editor-story-context" type="button" className="btn btn-secondary editor-story-action text-xs" onClick={() => void invokeWorkspace("toggleStoryEditorContext")} aria-expanded={contextOpen} aria-controls="editor-story-context-drawer">
            <svg className="editor-story-action-glyph" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.8" d="M4 7h16M4 12h10M4 17h16" /><circle cx="17" cy="12" r="2" strokeWidth="1.8" /></svg>
            <span>{contextOpen ? "关闭上下文" : "打开上下文"}</span>
          </button>
        </div>
      </div>
      {contextOpen && (
        <section id="editor-story-context-drawer" className="editor-story-context-drawer" data-react-editor-surface="true" role="region" aria-labelledby="editor-story-context-title">
          <div className="flex flex-wrap items-start justify-between gap-3 px-3 py-3">
            <div className="min-w-0">
              <div id="editor-story-context-title" className="text-sm font-semibold" style={{ color: "var(--text-primary)" }}>本章上下文</div>
              <div className="mt-1 text-xs leading-5" style={{ color: "var(--text-secondary)" }}>在不离开正文的情况下查看设定、关系和确定性检查。</div>
              <div className="mt-2 flex flex-wrap items-center gap-2 text-xs" style={{ color: "var(--text-tertiary)" }}>
                <span className="font-medium" style={{ color: "var(--text-primary)" }}>{snapshot.chapterTitle}</span>
                <span>{snapshot.chapterStatus}</span>
                {snapshot.chapterRevision && <span>{snapshot.chapterRevision}</span>}
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-2 shrink-0">
              <button type="button" className="min-h-[40px] rounded px-3 py-1.5 text-xs" style={{ color: "var(--text-secondary)", border: "1px solid var(--border-primary)" }} onClick={() => void invokeWorkspace("openStoryWorkspace")}>打开故事地图</button>
              <button type="button" className="min-h-[40px] rounded px-3 py-1.5 text-xs" style={{ color: "var(--text-secondary)", border: "1px solid var(--border-primary)" }} onClick={() => void invokeWorkspace("closeStoryEditorContext")}>关闭上下文</button>
            </div>
          </div>
          <div className="editor-story-context-scroll px-3 pb-3 space-y-3">
            <p className="text-xs leading-5" style={{ color: "var(--text-tertiary)" }}>本章涉及设定和正文证据会随当前章节更新。</p>
            <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
              <div className="rounded px-3 py-2" style={{ background: "var(--bg-primary)", border: "1px solid var(--border-primary)" }}><span className="block text-[11px]" style={{ color: "var(--text-tertiary)" }}>故事方向</span><span className="block mt-1 text-sm font-medium" style={{ color: "var(--text-primary)" }}>{snapshot.storyDirectionHint || "尚未设置"}</span></div>
              <div className="rounded px-3 py-2" style={{ background: "var(--bg-primary)", border: "1px solid var(--border-primary)" }}><span className="block text-[11px]" style={{ color: "var(--text-tertiary)" }}>Agent 写入边界</span><span className="block mt-1 text-sm font-medium" style={{ color: "var(--text-primary)" }}>作者确认后写入</span></div>
              <div className="rounded px-3 py-2" style={{ background: "var(--bg-primary)", border: "1px solid var(--border-primary)" }}><span className="block text-[11px]" style={{ color: "var(--text-tertiary)" }}>语义引用</span><span className="block mt-1 text-sm font-medium" style={{ color: "var(--text-primary)" }}>{snapshot.semanticReferences.length}</span></div>
              <div className="rounded px-3 py-2" style={{ background: "var(--bg-primary)", border: "1px solid var(--border-primary)" }}><span className="block text-[11px]" style={{ color: "var(--text-tertiary)" }}>确定性检查</span><span className="block mt-1 text-sm font-medium" style={{ color: "var(--text-primary)" }}>{snapshot.semanticDiagnostics.length}</span></div>
            </div>
            <details id="editor-story-linked-entities" className="rounded" style={{ border: "1px solid var(--border-primary)", background: "var(--bg-primary)" }} open>
              <summary className="flex items-center justify-between gap-2 px-3 py-2 text-xs font-semibold" style={{ color: "var(--text-primary)" }}><span>本章涉及设定</span><span style={{ color: "var(--text-tertiary)" }}>{snapshot.contextEntities.length}</span></summary>
              <div className="px-3 pb-3 space-y-1">
                {snapshot.contextEntities.length === 0 ? <p className="text-xs" style={{ color: "var(--text-tertiary)" }}>本章暂未关联设定。</p> : snapshot.contextEntities.map((entity) => <ContextEntity entity={entity} key={String(entity.id || entity.name)} />)}
              </div>
            </details>
            <details id="editor-story-linked-relationships" className="rounded" style={{ border: "1px solid var(--border-primary)", background: "var(--bg-primary)" }}>
              <summary className="flex items-center justify-between gap-2 px-3 py-2 text-xs font-semibold" style={{ color: "var(--text-primary)" }}><span>本章关系</span><span style={{ color: "var(--text-tertiary)" }}>{snapshot.contextRelationships.length}</span></summary>
              <div className="px-3 pb-3 space-y-1">{snapshot.contextRelationships.length === 0 ? <p className="text-xs" style={{ color: "var(--text-tertiary)" }}>本章暂未关联关系。</p> : snapshot.contextRelationships.map((relationship) => <div className="rounded px-2 py-1.5 text-xs" style={{ border: "1px solid var(--border-primary)", color: "var(--text-secondary)" }} key={String(relationship.id)}>{String(relationship.label || relationship.name || relationship.relation_type || "关系")}</div>)}</div>
            </details>
          </div>
        </section>
      )}
    </div>
  );
}
