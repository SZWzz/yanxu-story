import { create } from 'zustand';
import type { AuthorizationMode } from '../services/agent';

const AUTH_MODE_KEY = 'storyide.defaultAuthorizationMode.v1';
export const CHAT_DEFAULTS_CHANGED_EVENT = 'storyide:chat-defaults-changed';

function readAuthMode(): AuthorizationMode {
  try {
    const raw = window.localStorage.getItem(AUTH_MODE_KEY);
    if (raw === 'ask' || raw === 'auto' || raw === 'full') return raw;
    return 'auto';
  } catch {
    return 'auto';
  }
}

export function getDefaultNewChatAgent(projectId: string): string | null {
  try {
    return window.localStorage.getItem(`storyide.defaultNewChatAgent.${projectId}`) || null;
  } catch {
    return null;
  }
}

export function setDefaultNewChatAgent(projectId: string, agentId: string | null): void {
  try {
    const key = `storyide.defaultNewChatAgent.${projectId}`;
    if (agentId) window.localStorage.setItem(key, agentId);
    else window.localStorage.removeItem(key);
  } catch {
    /* ignore storage errors in restricted contexts */
  }
  window.dispatchEvent(new CustomEvent(CHAT_DEFAULTS_CHANGED_EVENT, { detail: { projectId, agentId } }));
}

export const useChatDefaultsStore = create<{
  defaultAuthorizationMode: AuthorizationMode;
  hydrate: () => void;
  setDefaultAuthorizationMode: (mode: AuthorizationMode) => void;
}>((set) => ({
  defaultAuthorizationMode: readAuthMode(),
  hydrate: () => set({ defaultAuthorizationMode: readAuthMode() }),
  setDefaultAuthorizationMode: (mode) => {
    try {
      window.localStorage.setItem(AUTH_MODE_KEY, mode);
    } catch {
      /* ignore storage errors in restricted contexts */
    }
    set({ defaultAuthorizationMode: mode });
    window.dispatchEvent(new CustomEvent(CHAT_DEFAULTS_CHANGED_EVENT, { detail: { defaultAuthorizationMode: mode } }));
  },
}));
