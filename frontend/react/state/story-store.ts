import { useSyncExternalStore } from "react";

export type StoryStoreStatus = "idle" | "loading" | "ready" | "error" | "unknown";

export type StorySnapshot = {
  projectId: string;
  project: Record<string, unknown> | null;
  chapters: unknown[];
  entities: unknown[];
  relationships: unknown[];
  graph: Record<string, unknown> | null;
  diagnostics: unknown[];
  delivery: Record<string, unknown> | null;
  status: StoryStoreStatus;
  error: string;
  generation: number;
};

export type StoryProjectSwitchToken = { projectId: string; generation: number };

export type StoryStore = {
  getSnapshot: () => StorySnapshot;
  subscribe: (listener: () => void) => () => void;
  beginProjectSwitch: (projectId: string) => StoryProjectSwitchToken;
  applyProjectSnapshot: (token: StoryProjectSwitchToken, snapshot: Partial<StorySnapshot>) => boolean;
  failProjectSwitch: (token: StoryProjectSwitchToken, error: unknown, status?: "error" | "unknown") => boolean;
};

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : String(error || "故事工作区加载失败");
}

export function createEmptyStorySnapshot(): StorySnapshot {
  return {
    projectId: "",
    project: null,
    chapters: [],
    entities: [],
    relationships: [],
    graph: null,
    diagnostics: [],
    delivery: null,
    status: "idle",
    error: "",
    generation: 0,
  };
}

export function createStoryStore(initial: Partial<StorySnapshot> = {}): StoryStore {
  let state: StorySnapshot = { ...createEmptyStorySnapshot(), ...initial };
  const listeners = new Set<() => void>();
  const publish = (next: StorySnapshot) => {
    state = next;
    listeners.forEach((listener) => listener());
  };
  const isCurrent = (token: StoryProjectSwitchToken) => token.projectId === state.projectId && token.generation === state.generation;

  return {
    getSnapshot: () => state,
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    beginProjectSwitch(projectId) {
      const normalized = String(projectId || "").trim();
      if (!normalized) throw new Error("project_id is required for story workspace");
      const token = { projectId: normalized, generation: state.generation + 1 };
      // Clear project-owned collections at the boundary so a previous story
      // can never flash while the new project's request is pending.
      publish({ ...createEmptyStorySnapshot(), projectId: normalized, generation: token.generation, status: "loading" });
      return token;
    },
    applyProjectSnapshot(token, snapshot) {
      if (!isCurrent(token)) return false;
      publish({ ...state, ...snapshot, projectId: token.projectId, generation: token.generation, status: "ready", error: "" });
      return true;
    },
    failProjectSwitch(token, error, status = "error") {
      if (!isCurrent(token)) return false;
      publish({ ...state, status, error: errorMessage(error) });
      return true;
    },
  };
}

export function useStoryStore(store: StoryStore) {
  return useSyncExternalStore(store.subscribe, store.getSnapshot, store.getSnapshot);
}
