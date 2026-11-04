import { create } from 'zustand';
import type { StoryEntityRow } from '../../../services/story';

export type RecentMaterial = Pick<StoryEntityRow, 'id' | 'project_id' | 'name' | 'kind'>;
export const EMPTY_RECENT_MATERIALS: readonly RecentMaterial[] = [];
const RECENT_LIMIT = 6;
const PROJECT_LIMIT = 8;

/** Session-only navigation history. No novel content or project database writes. */
export const useMaterialRecents = create<{
  byProject: Record<string, readonly RecentMaterial[]>;
  remember: (projectId: string, entity: RecentMaterial) => void;
  remove: (projectId: string, entityId: string) => void;
  clear: (projectId: string) => void;
}>()((set) => ({
  byProject: {},
  remember: (projectId, entity) => {
    if (entity.project_id !== projectId) return;
    set(({ byProject }) => {
      const others = Object.entries(byProject).filter(([id]) => id !== projectId).slice(-(PROJECT_LIMIT - 1));
      const entry = { id: entity.id, project_id: projectId, name: entity.name, kind: entity.kind };
      return { byProject: Object.fromEntries([...others, [projectId, [entry, ...(byProject[projectId] ?? []).filter((row) => row.id !== entity.id)].slice(0, RECENT_LIMIT)]]) };
    });
  },
  remove: (projectId, entityId) => set(({ byProject }) => ({ byProject: {
    ...byProject, [projectId]: (byProject[projectId] ?? []).filter((row) => row.id !== entityId),
  } })),
  clear: (projectId) => set(({ byProject }) => {
    const remaining = { ...byProject };
    delete remaining[projectId];
    return { byProject: remaining };
  }),
}));
