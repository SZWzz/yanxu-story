import type { StoryContextRecord, WorkspaceSnapshot } from "./workspace-types";
import { emitStoryIDEEvent, STORYIDE_EVENTS } from "../state/events";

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
  const documentTreeRevision = JSON.stringify({
    notes: Array.isArray(root?.notes)
      ? root.notes.map((note: any) => [String(note?.path || ""), String(note?.type || "note")]).sort()
      : [],
    folders: Array.isArray(root?.allFolders) ? root.allFolders.map((folder: unknown) => String(folder || "")).sort() : [],
  });
  const list = (method: string): StoryContextRecord[] => {
    const value = call<unknown[]>(root, method);
    return Array.isArray(value) ? value.filter((item): item is StoryContextRecord => Boolean(item && typeof item === "object")) : [];
  };
  return {
    projectId: String(root?.storyProjectId || ""),
    documentTreeRevision,
    activePanel: String(root?.activePanel || "files"),
    storyWorkspaceOpen: Boolean(root?.storyWorkspaceOpen),
    storyWorkspaceView: String(root?.storyWorkspaceView || "overview"),
    storyProjectName: String(root?.storyProject?.name || ""),
    storyProjectClaimId: String(root?.storyProjectClaimId || ""),
    pendingCreateAction: String(root?.storyPendingCreateAction || ""),
    pendingProjectAction: String(root?.pendingProjectAction || ""),
    createNameModalOpen: Boolean(root?.showCreateNameModal),
    createNameModalKind: ["note", "folder", "chapter"].includes(String(root?.createNameModalKind || ""))
      ? String(root?.createNameModalKind) as "note" | "folder" | "chapter"
      : "",
    createNameModalTargetFolder: String(root?.createNameModalTargetFolder || ""),
    createNameModalInput: String(root?.createNameModalInput || ""),
    confirmModalOpen: Boolean(root?.showConfirmModal),
    confirmModalTitle: String(root?.confirmModalTitle || "请确认操作"),
    confirmModalMessage: String(root?.confirmModalMessage || ""),
    confirmModalCancelLabel: String(root?.confirmModalCancelLabel || "取消"),
    confirmModalConfirmLabel: String(root?.confirmModalConfirmLabel || "确认"),
    confirmModalDanger: Boolean(root?.confirmModalDanger),
    showGraph: Boolean(root?.showGraph),
    sidebarPanelCollapsed: Boolean(root?.sidebarPanelCollapsed),
    currentNote: String(root?.currentNote || ""),
    currentNoteName: String(root?.currentNoteName || ""),
    chapterId: String(chapter?.id || ""),
    currentNoteRevision: String(chapter?.current_revision_id || ""),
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
  const root = host();
  const result = call<unknown>(root, method, ...args);
  if (method === "openStoryProjectCreator" || method === "openStoryProjectClaimCreator") {
    // The Alpine fallback is still present in the source during migration.
    // Remove it immediately after the host action so a fast keyboard/mouse
    // interaction cannot target duplicate project-setup field IDs before the
    // React snapshot observer commits its view.
    document.getElementById("legacy-story-project-setup")?.remove();
  }
  if (root) {
    queueMicrotask(() => emitStoryIDEEvent(STORYIDE_EVENTS.workspaceState, readWorkspaceSnapshot()));
  }
  return result;
}

export function syncWorkspacePreferences(preferences: { theme?: string; locale?: string; translations?: unknown }) {
  const root = host();
  if (!root) return;
  if (typeof preferences.theme === "string") root.currentTheme = preferences.theme;
  if (typeof preferences.locale === "string") root.currentLocale = preferences.locale;
  if (preferences.translations && typeof preferences.translations === "object") root.translations = preferences.translations;
}

export function registerWorkspaceProject(project: Record<string, unknown>) {
  const root = host();
  if (!root || !Array.isArray(root.storyProjects) || !project?.id) return;
  const next = root.storyProjects.filter((item: any) => String(item?.id || "") !== String(project.id));
  root.storyProjects = [...next, project];
}

export function setWorkspaceProjectDraft(draft: { project_id: string; name: string; description: string }) {
  const root = host();
  if (!root) return;
  root.storyNewProjectDraft = { ...draft };
}

export function activateWorkspaceProject(project: Record<string, unknown>) {
  const root = host();
  const projectId = String(project?.id || "").trim();
  if (!root || !projectId) return;
  root.storyProjectId = projectId;
  root.storyProject = project;
  root.storyWorkspaceView = "overview";
  root.storyWorkspaceOpen = true;
  root.storyContextOpen = true;
  localStorage.setItem("storyProjectId", projectId);
  // Host state is an Alpine-owned object, so React surfaces need an explicit
  // handoff event instead of waiting for the polling observer to notice the
  // transition. This also makes the project-setup -> overview transition
  // deterministic for keyboard and screen-reader users.
  emitStoryIDEEvent(STORYIDE_EVENTS.workspaceState, readWorkspaceSnapshot());
}

export function setWorkspaceNoteContent(content: string) {
  const root = host();
  if (root) root.noteContent = content;
}

export function readWorkspaceNoteContent() {
  const editor = document.getElementById("note-editor");
  return editor instanceof HTMLTextAreaElement ? editor.value : String(host()?.noteContent || "");
}

export function openWorkspaceNewDropdownForFolder(folderPath: string) {
  const root = host();
  if (!root) return;
  root.dropdownTargetFolder = folderPath;
  const target = document.getElementById("global-new-button");
  const toggle = root.toggleNewDropdown;
  if (typeof toggle !== "function") return;
  toggle.call(root, { shiftKey: false, target });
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
