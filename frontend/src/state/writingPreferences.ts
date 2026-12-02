import { create } from 'zustand';

export interface WritingPreferences { fontSize: number; lineHeight: number; width: number }
export const DEFAULT_WRITING_PREFERENCES: WritingPreferences = { fontSize: 16, lineHeight: 1.9, width: 768 };
const KEY = 'storyide.writing-preferences.v1';
function validated(raw: unknown): WritingPreferences {
  const value = raw && typeof raw === 'object' ? raw as Partial<WritingPreferences> : {};
  return {
    fontSize: [16, 18, 20].includes(value.fontSize ?? 0) ? value.fontSize! : 16,
    lineHeight: [1.7, 1.9, 2.2].includes(value.lineHeight ?? 0) ? value.lineHeight! : 1.9,
    width: [640, 768, 896].includes(value.width ?? 0) ? value.width! : 768,
  };
}
function readStored(): WritingPreferences {
  try { return validated(JSON.parse(localStorage.getItem(KEY) ?? 'null')); }
  catch { return { ...DEFAULT_WRITING_PREFERENCES }; }
}
export const useWritingPreferences = create<{
  preferences: WritingPreferences;
  hydrate: () => void;
  update: (patch: Partial<WritingPreferences>) => void;
  reset: () => void;
}>((set, get) => ({
  preferences: readStored(),
  hydrate: () => set({ preferences: readStored() }),
  update: patch => {
    const preferences = validated({ ...get().preferences, ...patch });
    try { localStorage.setItem(KEY, JSON.stringify(preferences)); } catch { /* Apply for this session when storage is unavailable. */ }
    set({ preferences });
  },
  reset: () => set({ preferences: { ...DEFAULT_WRITING_PREFERENCES } }),
}));
