import { create } from 'zustand';

export interface PlotRef { graph_id: string; revision: number; node_ids: string[] }
interface Scope { projectId: string; sessionId: string; chapterId: string }
interface Focus { projectId: string; sessionId: string | null; chapterId: string; graphId: string; nodeId?: string; batch?: boolean; token: number }
export interface PlotAttachment extends Scope { chapterTitle?: string; ref?: PlotRef }

interface PlotNavigation {
  request: (Scope & { graphId: string }) | null;
  consume: () => void;
  target: Focus | null;
  focus: (target: Omit<Focus, 'token'>) => void;
  attachment: PlotAttachment | null;
  attach: (attachment: PlotAttachment | null) => void;
  refresh: number;
  reload: () => void;
}
export const usePlotNavigation = create<PlotNavigation>((set) => ({
  request: null, consume: () => set({ request: null }),
  target: null, focus: (target) => set(s => ({ target: { ...target, token: (s.target?.token ?? 0) + 1 } })),
  attachment: null, attach: (attachment) => set({ attachment }),
  refresh: 0, reload: () => set(s => ({ refresh: s.refresh + 1 })),
}));
