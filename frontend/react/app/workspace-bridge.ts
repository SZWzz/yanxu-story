import type { StoryContextRecord, WorkspaceSnapshot } from "./workspace-types";

type WorkspaceHost = Record<string, any>;

function host(): WorkspaceHost | null {
  return (window as Window & { $root?: WorkspaceHost }).$root || null;
}

function call<T>(root: WorkspaceHost | null, method: string, ...args: unknown[]): T | undefined {
  const handler = root?.[method];
  if (typeof handler !== "function") return undefined;
  try {
    return handler.apply(root, args) as T;
  } catch (_) {
    return undefined;
  }
}

function clone<T>(value: T, fallback: T): T {
  if (value === undefined || value === null) return fallback;
  try {
    return JSON.parse(JSON.stringify(value)) as T;
  } catch (_) {
    return fallback;
  }
}

export function readWorkspaceSnapshot(): WorkspaceSnapshot {
  const root = host();
  const chapter = call<StoryContextRecord | null>(root, "storyCurrentChapter") || null;
  const list = (method: string): StoryContextRecord[] => {
    const value = call<unknown[]>(root, method);
    return Array.isArray(value) ? value.filter((item): item is StoryContextRecord => Boolean(item && typeof item === "object")) : [];
  };
  return {
    activePanel: String(root?.activePanel || "files"),
    storyWorkspaceOpen: Boolean(root?.storyWorkspaceOpen),
    storyWorkspaceView: String(root?.storyWorkspaceView || "overview"),
    storyProjectName: String(root?.storyProject?.name || ""),
    storyProjectClaimId: String(root?.storyProjectClaimId || ""),
    showGraph: Boolean(root?.showGraph),
    sidebarPanelCollapsed: Boolean(root?.sidebarPanelCollapsed),
    currentNote: String(root?.currentNote || ""),
    currentNoteName: String(root?.currentNoteName || ""),
    searchResultCount: Array.isArray(root?.searchResults) ? root.searchResults.length : 0,
    selectedTagCount: Array.isArray(root?.selectedTags) ? root.selectedTags.length : 0,
    outlineCount: Array.isArray(root?.outline) ? root.outline.length : 0,
    sharedCount: Array.isArray(root?._sharedNotePathsList) ? root._sharedNotePathsList.length : 0,
    backlinkCount: Array.isArray(root?.backlinks) ? root.backlinks.length : 0,
    storyProjectReady: Boolean(call<boolean>(root, "storyProjectReady")),
    contextOpen: Boolean(root?.storyContextOpen),
    editorContextOpen: Boolean(root?.storyEditorContextOpen),
    settingsActiveSection: String(root?.settingsActiveSection || "settings-workspace-card"),
    settingsDirty: Boolean(call<boolean>(root, "settingsHasUnsavedChanges")),
    chapterTitle: String(chapter?.title || ""),
    chapterStatus: String(chapter?.status || ""),
    chapterRevision: String(chapter?.current_revision_id || ""),
    storyDirectionHint: String(call<unknown>(root, "storyEditorWorkspaceHint") || ""),
    contextEntities: list("storyContextEntities"),
    contextRelationships: list("storyContextRelationships"),
    semanticDiagnostics: list("storySemanticDiagnostics"),
    semanticReferences: list("storySemanticReferences"),
    taskDockOpen: Boolean(root?.storyTaskDockOpen),
    statsExpanded: Boolean(root?.statsExpanded),
    bottomDetailMode: root?.storyBottomDetailMode === "stats" ? "stats" : "tasks",
    statsPluginEnabled: Boolean(root?.statsPluginEnabled),
    noteStats: clone<StoryContextRecord | null>(root?.noteStats || null, null),
    taskHeadline: String(call<unknown>(root, "storyTaskDockHeadline") || ""),
    taskStats: clone<StoryContextRecord[]>(call<StoryContextRecord[]>(root, "storyTaskDockStatsItems") || [], []),
    proposalCount: Array.isArray(root?.storyProposals) ? root.storyProposals.length : 0,
    diagnosticCount: Array.isArray(root?.storyDiagnostics) ? root.storyDiagnostics.length : 0,
    commitCount: Array.isArray(root?.storyCommits) ? root.storyCommits.length : 0,
    jobCount: Array.isArray(root?.storyJobs) ? root.storyJobs.length : 0,
  };
}

export function invokeWorkspace(method: string, ...args: unknown[]) {
  return call<unknown>(host(), method, ...args);
}

export function setWorkspaceBottomDetailMode(mode: "tasks" | "stats") {
  const root = host();
  if (root) root.storyBottomDetailMode = mode;
}

export function observeWorkspace(onChange: (snapshot: WorkspaceSnapshot) => void) {
  let disposed = false;
  const emit = () => {
    if (!disposed) onChange(readWorkspaceSnapshot());
  };
  emit();
  const timer = window.setInterval(emit, 160);
  return () => {
    disposed = true;
    window.clearInterval(timer);
  };
}
