import { useSyncExternalStore } from "react";
import type { WorkspaceSnapshot } from "../app/workspace-types";

export type WorkspaceLoadStatus = "idle" | "loading" | "ready" | "error";

export type WorkspaceStoreState = {
  snapshot: WorkspaceSnapshot;
  projectId: string;
  generation: number;
  status: WorkspaceLoadStatus;
  error: string;
};

export type ProjectSwitchToken = {
  projectId: string;
  generation: number;
};

export type WorkspaceStore = {
  getSnapshot: () => WorkspaceStoreState;
  subscribe: (listener: () => void) => () => void;
  beginProjectSwitch: (projectId: string) => ProjectSwitchToken;
  applyProjectSnapshot: (token: ProjectSwitchToken, snapshot: WorkspaceSnapshot) => boolean;
  failProjectSwitch: (token: ProjectSwitchToken, error: unknown) => boolean;
};

export function createEmptyWorkspaceSnapshot(): WorkspaceSnapshot {
  return {
    projectId: "",
    documentTreeRevision: "",
    activePanel: "files",
    storyWorkspaceOpen: false,
    storyWorkspaceView: "overview",
    storyProjectName: "",
    storyProjectClaimId: "",
    pendingCreateAction: "",
    pendingProjectAction: "",
    createNameModalOpen: false,
    createNameModalKind: "",
    createNameModalTargetFolder: "",
    createNameModalInput: "",
    confirmModalOpen: false,
    confirmModalTitle: "请确认操作",
    confirmModalMessage: "",
    confirmModalCancelLabel: "取消",
    confirmModalConfirmLabel: "确认",
    confirmModalDanger: false,
    showGraph: false,
    sidebarPanelCollapsed: false,
    currentNote: "",
    currentNoteName: "",
    chapterId: "",
    currentNoteRevision: "",
    searchResultCount: 0,
    selectedTagCount: 0,
    outlineCount: 0,
    sharedCount: 0,
    backlinkCount: 0,
    storyProjectReady: false,
    contextOpen: false,
    editorContextOpen: false,
    settingsActiveSection: "settings-workspace-card",
    settingsDirty: false,
    chapterTitle: "",
    chapterStatus: "",
    chapterRevision: "",
    storyDirectionHint: "",
    contextEntities: [],
    contextRelationships: [],
    semanticDiagnostics: [],
    semanticReferences: [],
    taskDockOpen: false,
    statsExpanded: false,
    bottomDetailMode: "tasks",
    statsPluginEnabled: false,
    noteStats: null,
    taskHeadline: "",
    taskStats: [],
    proposalCount: 0,
    diagnosticCount: 0,
    commitCount: 0,
    jobCount: 0,
  };
}

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : String(error || "加载工作区失败");
}

export function createWorkspaceStore(initialSnapshot: WorkspaceSnapshot): WorkspaceStore {
  let state: WorkspaceStoreState = {
    snapshot: initialSnapshot,
    projectId: initialSnapshot.projectId,
    generation: 0,
    status: "idle",
    error: "",
  };
  const listeners = new Set<() => void>();

  const publish = (next: WorkspaceStoreState) => {
    state = next;
    listeners.forEach((listener) => listener());
  };

  const isCurrent = (token: ProjectSwitchToken) => (
    token.generation === state.generation && token.projectId === state.projectId
  );

  return {
    getSnapshot: () => state,

    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },

    beginProjectSwitch(projectId) {
      const normalized = String(projectId || "").trim();
      if (!normalized) throw new Error("project_id is required to switch workspace");
      const token = { projectId: normalized, generation: state.generation + 1 };
      publish({ ...state, projectId: normalized, generation: token.generation, status: "loading", error: "" });
      return token;
    },

    applyProjectSnapshot(token, snapshot) {
      if (!isCurrent(token)) return false;
      publish({
        ...state,
        snapshot: { ...snapshot, projectId: token.projectId },
        status: "ready",
        error: "",
      });
      return true;
    },

    failProjectSwitch(token, error) {
      if (!isCurrent(token)) return false;
      publish({ ...state, status: "error", error: errorMessage(error) });
      return true;
    },
  };
}

export function useWorkspaceStore(store: WorkspaceStore) {
  return useSyncExternalStore(store.subscribe, store.getSnapshot, store.getSnapshot);
}
