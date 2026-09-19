import { useSyncExternalStore } from "react";

export type SettingsStatus = "idle" | "loading" | "ready" | "dirty" | "saving" | "saved" | "error" | "unknown";

export type SettingsSnapshot = {
  draft: Record<string, unknown>;
  saved: Record<string, unknown>;
  version: number;
  savedVersion: number;
  status: SettingsStatus;
  error: string;
};

export type SettingsSaveRequest = {
  version: number;
  values: Record<string, unknown>;
};

const SENSITIVE_KEY = /(?:secret|password|token|api[_-]?key|private[_-]?key|credential)/i;

export function sanitizeSettings(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== "object" || Array.isArray(value)) return {};
  const clean: Record<string, unknown> = {};
  for (const [key, item] of Object.entries(value)) {
    if (SENSITIVE_KEY.test(key)) continue;
    if (Array.isArray(item)) {
      clean[key] = item.map((entry) => entry && typeof entry === "object" ? sanitizeSettings(entry) : entry);
    } else if (item && typeof item === "object") {
      clean[key] = sanitizeSettings(item);
    } else {
      clean[key] = item;
    }
  }
  return clean;
}

function equal(left: Record<string, unknown>, right: Record<string, unknown>) {
  return JSON.stringify(left) === JSON.stringify(right);
}

function message(error: unknown) {
  return error instanceof Error ? error.message : String(error || "设置保存失败");
}

export function createSettingsStore(initial: Record<string, unknown> = {}) {
  let state: SettingsSnapshot = {
    draft: sanitizeSettings(initial),
    saved: sanitizeSettings(initial),
    version: 0,
    savedVersion: 0,
    status: "ready",
    error: "",
  };
  const listeners = new Set<() => void>();
  const publish = (next: SettingsSnapshot) => {
    state = next;
    listeners.forEach((listener) => listener());
  };
  return {
    getSnapshot: () => state,
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    edit(patch: Record<string, unknown>) {
      const draft = sanitizeSettings({ ...state.draft, ...patch });
      publish({ ...state, draft, version: state.version + 1, status: equal(draft, state.saved) ? "ready" : "dirty", error: "" });
      return state;
    },
    beginSave(): SettingsSaveRequest {
      const request = { version: state.version, values: sanitizeSettings(state.draft) };
      publish({ ...state, status: "saving", error: "" });
      return request;
    },
    completeSave(request: SettingsSaveRequest, savedValues: Record<string, unknown>) {
      if (request.version !== state.version) return false;
      const saved = sanitizeSettings(savedValues);
      publish({ ...state, saved, savedVersion: request.version, status: equal(state.draft, saved) ? "saved" : "dirty", error: "" });
      return true;
    },
    fail(error: unknown, status: "error" | "unknown" = "error") {
      publish({ ...state, status, error: message(error) });
      return state;
    },
  };
}

export function useSettingsStore(store: ReturnType<typeof createSettingsStore>) {
  return useSyncExternalStore(store.subscribe, store.getSnapshot, store.getSnapshot);
}
