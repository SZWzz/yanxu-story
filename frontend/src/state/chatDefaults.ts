import { useSyncExternalStore } from 'react';
import type { AuthorizationMode } from '../services/agent';

export const CHAT_DEFAULTS_CHANGED_EVENT = 'storyide:chat-defaults-changed';
const temporary = new Map<string, string | null>();
const authKey = (projectId: string) => `storyide.defaultAuthorizationMode.v2.${projectId}`;
const agentKey = (projectId: string) => `storyide.defaultNewChatAgent.${projectId}`;

function read(key: string) {
  if (temporary.has(key)) return temporary.get(key) ?? null;
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function write(key: string, value: string | null, detail: Record<string, unknown>) {
  try {
    if (value) window.localStorage.setItem(key, value);
    else window.localStorage.removeItem(key);
    temporary.delete(key);
  } catch {
    temporary.set(key, value);
  }
  window.dispatchEvent(new CustomEvent(CHAT_DEFAULTS_CHANGED_EVENT, { detail }));
  return !temporary.has(key);
}

function subscribe(listener: () => void) {
  window.addEventListener(CHAT_DEFAULTS_CHANGED_EVENT, listener);
  window.addEventListener('storage', listener);
  return () => {
    window.removeEventListener(CHAT_DEFAULTS_CHANGED_EVENT, listener);
    window.removeEventListener('storage', listener);
  };
}

function preference(projectId: string): AuthorizationMode | 'legacy-full' {
  const current = read(authKey(projectId));
  if (current === 'ask' || current === 'auto' || current === 'full') return current;
  // The old key had no project identity. Never grant full access to another book.
  const legacy = read('storyide.defaultAuthorizationMode.v1');
  return legacy === 'full' ? 'legacy-full' : legacy === 'ask' ? 'ask' : 'auto';
}

export function defaultAuthorizationMode(projectId: string): AuthorizationMode {
  const value = preference(projectId);
  return value === 'legacy-full' ? 'ask' : value;
}

export function useDefaultAuthorization(projectId: string) {
  const value = useSyncExternalStore(subscribe, () => preference(projectId));
  return {
    mode: value === 'legacy-full' ? 'ask' as const : value,
    needsReview: value === 'legacy-full',
    setMode: (mode: AuthorizationMode) => write(authKey(projectId), mode, { projectId, defaultAuthorizationMode: mode }),
  };
}

export function getDefaultNewChatAgent(projectId: string): string | null {
  return read(agentKey(projectId)) || null;
}

export function useDefaultNewChatAgent(projectId: string) {
  return useSyncExternalStore(subscribe, () => getDefaultNewChatAgent(projectId));
}

export function setDefaultNewChatAgent(projectId: string, agentId: string | null) {
  return write(agentKey(projectId), agentId, { projectId, agentId });
}
