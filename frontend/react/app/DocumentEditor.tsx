import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, createApiClient } from "../services/api-client";
import { createDocumentService } from "../services/document-service";
import { createStoryService } from "../services/story-service";
import type { WorkspaceSnapshot } from "./workspace-types";
import { invokeWorkspace, setWorkspaceNoteContent } from "./workspace-bridge";
import { STORYIDE_EVENTS } from "../state/events";

type DocumentEditorProps = {
  initialSnapshot: WorkspaceSnapshot;
  onMounted?: () => void;
};

type DocumentStatus = "idle" | "loading" | "ready" | "unsaved" | "saving" | "saved" | "conflict" | "unknown" | "error";

const api = createApiClient();
const documentService = createDocumentService(api);
const storyService = createStoryService(api);
const STORY_RULE_DOCUMENTS = new Set(["人物.md", "世界.md", "关系.md", "故事线.md"]);

function isStoryRuleDocument(path: string) {
  return !path.includes("/") && STORY_RULE_DOCUMENTS.has(path);
}

function documentKey(snapshot: WorkspaceSnapshot) {
  return `${snapshot.projectId}::${snapshot.currentNote}`;
}

function statusLabel(status: DocumentStatus) {
  return {
    idle: "",
    loading: "正在打开…",
    ready: "已保存",
    unsaved: "未保存",
    saving: "正在保存…",
    saved: "已保存",
    conflict: "发生冲突",
    unknown: "保存结果未知",
    error: "保存失败",
  }[status];
}

export default function DocumentEditor({ initialSnapshot, onMounted }: DocumentEditorProps) {
  const [snapshot, setSnapshot] = useState(initialSnapshot);
  const [content, setContent] = useState("");
  const [status, setStatus] = useState<DocumentStatus>("idle");
  const [error, setError] = useState("");
  const [dirty, setDirty] = useState(false);
  const contentRef = useRef("");
  const savedContentRef = useRef("");
  const dirtyRef = useRef(false);
  const revisionRef = useRef(initialSnapshot.currentNoteRevision || "");
  const loadGeneration = useRef(0);
  const saveInFlight = useRef(false);
  const pendingSave = useRef(false);
  const pendingSyncStoryRules = useRef(false);
  const saveTimer = useRef<number | null>(null);
  const activeKey = documentKey(initialSnapshot);

  useEffect(() => {
    if (!snapshot.currentNote.trim()) return;
    onMounted?.();
  }, [onMounted, snapshot.currentNote]);

  useEffect(() => {
    const renameLegacyEditor = () => {
      document.querySelectorAll<HTMLElement>("textarea.legacy-editor-textarea, textarea#note-editor:not([data-react-document-editor])").forEach((node) => {
        if (node.id === "note-editor") node.id = "legacy-note-editor";
        node.dataset.reactLegacyFallback = "true";
      });
    };
    renameLegacyEditor();
    const parent = document.getElementById("main-content-area");
    if (!(parent instanceof HTMLElement)) return undefined;
    const observer = new MutationObserver(renameLegacyEditor);
    observer.observe(parent, { childList: true, subtree: true });
    return () => observer.disconnect();
  }, []);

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
    const path = snapshot.currentNote.trim();
    if (!projectId || !path) return;
    const generation = ++loadGeneration.current;
    const key = `${projectId}::${path}`;
    setStatus("loading");
    setError("");
    dirtyRef.current = false;
    setDirty(false);
    void documentService.open(projectId, path).then((document) => {
      if (generation !== loadGeneration.current) return;
      const nextContent = String(document.content ?? "");
      contentRef.current = nextContent;
      savedContentRef.current = nextContent;
      revisionRef.current = String(document.revision_id || document.revisionId || snapshot.currentNoteRevision || "");
      setContent(nextContent);
      setStatus("ready");
      setWorkspaceNoteContent(nextContent);
    }).catch((loadError) => {
      if (generation !== loadGeneration.current) return;
      setStatus("error");
      setError(loadError instanceof Error ? loadError.message : "文档打开失败");
    });
    return () => {
      if (saveTimer.current !== null) window.clearTimeout(saveTimer.current);
      saveTimer.current = null;
    };
  }, [snapshot.projectId, snapshot.currentNote, snapshot.currentNoteRevision]);

  const persist = useCallback(async (syncStoryRules = false) => {
    const projectId = snapshot.projectId.trim();
    const path = snapshot.currentNote.trim();
    const captured = contentRef.current;
    if (!projectId || !path || (!dirtyRef.current && !syncStoryRules)) return;
    if (saveInFlight.current) {
      pendingSave.current = true;
      pendingSyncStoryRules.current = pendingSyncStoryRules.current || syncStoryRules;
      return;
    }
    saveInFlight.current = true;
    setStatus("saving");
    setError("");
    try {
      let savedContent = captured;
      let nextRevision = revisionRef.current;
      if (snapshot.chapterId.trim()) {
        const chapter = await storyService.updateChapter(projectId, snapshot.chapterId, {
          content: captured,
          expected_revision_id: revisionRef.current || undefined,
        });
        savedContent = String(chapter.content ?? captured);
        nextRevision = String(chapter.current_revision_id || revisionRef.current || "");
        revisionRef.current = nextRevision;
        void Promise.resolve(invokeWorkspace("loadStoryState"));
      } else {
        const result = await documentService.save(projectId, path, {
          content: captured,
          syncStoryRules,
        });
        savedContent = String(result.content ?? captured);
        void (syncStoryRules
          ? Promise.allSettled([
            Promise.resolve(invokeWorkspace("loadStoryState")),
            Promise.resolve(invokeWorkspace("loadStoryRules")),
            Promise.resolve(invokeWorkspace("loadNotes", { silent: true })),
          ])
          : Promise.resolve());
      }
      if (contentRef.current === captured && documentKey(snapshot) === activeKey) {
        savedContentRef.current = savedContent;
        dirtyRef.current = false;
        setDirty(false);
        if (contentRef.current !== savedContent) {
          contentRef.current = savedContent;
          setContent(savedContent);
          setWorkspaceNoteContent(savedContent);
        }
        setStatus("saved");
      } else {
        dirtyRef.current = true;
        setDirty(true);
        setStatus("unsaved");
      }
    } catch (saveError) {
      if (saveError instanceof ApiError && saveError.status === 409) {
        setStatus("conflict");
        setError("文档已在其他位置更新，请重新打开后比较并决定保留哪一版。");
      } else {
        // A timeout or transport failure is explicitly unknown: the server may
        // have persisted the request even though the response was lost.
        setStatus(saveError instanceof TypeError ? "unknown" : "error");
        setError(saveError instanceof Error ? saveError.message : "保存结果未知");
      }
    } finally {
      saveInFlight.current = false;
      if (pendingSave.current) {
        const shouldSync = pendingSyncStoryRules.current;
        pendingSave.current = false;
        pendingSyncStoryRules.current = false;
        saveTimer.current = window.setTimeout(() => { void persist(shouldSync); }, 0);
      }
    }
  }, [activeKey, snapshot.chapterId, snapshot.currentNote, snapshot.projectId]);

  useEffect(() => {
    if (!dirty || !snapshot.projectId || !snapshot.currentNote) return;
    if (saveTimer.current !== null) window.clearTimeout(saveTimer.current);
    saveTimer.current = window.setTimeout(() => {
      saveTimer.current = null;
      void persist(false);
    }, 1000);
    return () => {
      if (saveTimer.current !== null) window.clearTimeout(saveTimer.current);
      saveTimer.current = null;
    };
  }, [content, dirty, persist, snapshot.currentNote, snapshot.projectId]);

  const onInput = (event: React.ChangeEvent<HTMLTextAreaElement>) => {
    const next = event.currentTarget.value;
    contentRef.current = next;
    dirtyRef.current = next !== savedContentRef.current;
    setContent(next);
    setDirty(dirtyRef.current);
    setStatus(dirtyRef.current ? "unsaved" : "ready");
    setError("");
    setWorkspaceNoteContent(next);
    void Promise.resolve(invokeWorkspace("updateSyntaxHighlight"));
    void Promise.resolve(invokeWorkspace("refreshStorySemanticsDebounced"));
  };

  const onBlur = () => {
    if (saveTimer.current !== null) window.clearTimeout(saveTimer.current);
    saveTimer.current = null;
    void persist(isStoryRuleDocument(snapshot.currentNote));
  };

  const onKeyDown = (event: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "s") {
      event.preventDefault();
      void persist(isStoryRuleDocument(snapshot.currentNote));
      return;
    }
    if (event.key === "Tab") {
      event.preventDefault();
      const target = event.currentTarget;
      const start = target.selectionStart;
      const end = target.selectionEnd;
      const next = `${target.value.slice(0, start)}  ${target.value.slice(end)}`;
      target.value = next;
      target.selectionStart = target.selectionEnd = start + 2;
      onInput({ currentTarget: target } as React.ChangeEvent<HTMLTextAreaElement>);
    }
  };

  if (!snapshot.currentNote) return null;

  return (
    <div className="react-document-editor flex flex-col h-full" data-react-document-editor-root>
      <textarea
        id="note-editor"
        data-react-document-editor="true"
        className="flex-1 w-full resize-none focus:outline-none editor-textarea"
        value={content}
        onChange={onInput}
        onBlur={onBlur}
        onKeyDown={onKeyDown}
        onCompositionStart={() => undefined}
        onCompositionEnd={() => undefined}
        onScroll={() => void Promise.resolve(invokeWorkspace("syncOverlayScroll"))}
        placeholder="开始写作…"
        aria-label="Markdown 正文"
        style={{ backgroundColor: "var(--bg-primary)", color: "var(--text-primary)" }}
      />
      <div id="react-document-status" className="flex min-h-[24px] items-center gap-2 px-3 py-1 text-xs" aria-live="polite" role={status === "error" || status === "conflict" ? "alert" : "status"} style={{ color: status === "error" || status === "conflict" ? "var(--error)" : "var(--text-tertiary)" }}>
        <span>{statusLabel(status)}</span>
        {error ? <span>{error}</span> : null}
      </div>
    </div>
  );
}
