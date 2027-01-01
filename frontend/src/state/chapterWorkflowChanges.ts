import { useEffect, useRef, useState } from 'react';
import type { AgentEventPayload } from '../domain/agentStream';

type Change = 'prose' | 'settlement' | 'seam' | 'blind' | 'audit' | 'narrative' | 'adoption' | 'proposal' | 'canon';
type Reader = 'plot' | 'blueprint' | 'digest' | 'settlement' | 'seam' | 'blind' | 'narrative' | 'proposal';
type Notice = { projectId: string; change: Change; chapterId?: string; sender?: object };

// Only signal mounted readers. The reports and their freshness stay on the server.
const readers = new Set<(notice: Notice) => void>();

export function notifyChapterWorkflow(projectId: string, change: Change, chapterId?: string, sender?: object) {
  for (const read of readers) read({ projectId, change, chapterId, sender });
}

function affected(reader: Reader, chapterId: string | undefined, notice: Notice) {
  const change = notice.change;
  if (change === 'adoption') return reader === 'plot';
  // Audit freshness includes the project's canon head, even across chapters.
  if (change === 'canon') return reader !== 'narrative';
  if (reader === 'digest') return change !== 'narrative';
  if (reader === 'proposal') return change === 'proposal';
  if (change === 'narrative' && reader === 'plot') return !chapterId || !notice.chapterId || chapterId === notice.chapterId;
  if (reader === 'plot') return change === 'prose' || change === 'settlement' || change === 'seam';
  if (reader === 'blueprint') return change === 'prose' || change === 'settlement';
  // A seam depends on the previous chapter too. A blind reading can span several chapters.
  if (change === 'prose' && (reader === 'seam' || reader === 'blind')) return true;
  if (chapterId && notice.chapterId && chapterId !== notice.chapterId) return false;
  return change === 'prose' || reader === change || (reader === 'settlement' && change === 'proposal');
}

/** Skip the writer's own response. Another mounted view of the same report still reloads. */
export function useChapterWorkflowChanges(projectId: string, reader: Reader, chapterId?: string) {
  const sender = useRef(null);
  const [version, bump] = useState(0);
  useEffect(() => {
    const read = (notice: Notice) => {
      if (projectId === notice.projectId && sender !== notice.sender && affected(reader, chapterId, notice)) {
        bump(n => n + 1);
      }
    };
    readers.add(read);
    return () => { readers.delete(read); };
  }, [projectId, reader, chapterId]);
  return [version, (change: Change) => notifyChapterWorkflow(projectId, change, chapterId, sender)] as const;
}

const toolChanges = new Map<string, Change>([
  ['run_chapter_settlement', 'settlement'], ['run_chapter_seam_review', 'seam'],
  ['run_blind_reader_review', 'blind'], ['create_story_audit', 'audit'],
  ['propose_canon_from_settlement', 'proposal'], ['stage_story_changeset', 'proposal'], ['stage_material_change', 'proposal'],
  ['apply_story_proposals', 'canon'], ['reject_story_proposals', 'proposal'],
  ['create_story_narrative_run', 'narrative'], ['run_story_narrative', 'narrative'],
]);

export function noteWorkflowTool(projectId: string, event: AgentEventPayload) {
  if (event.type !== 'tool_finished' || event.status !== 'succeeded') return;
  const change = toolChanges.get(String(event.payload?.tool_name));
  if (!change) return;
  const result = event.payload?.result as Record<string, unknown> | undefined;
  if (result?.status === 'failed' || (result?.project_id && result.project_id !== projectId)) return;
  notifyChapterWorkflow(projectId, change, typeof result?.chapter_id === 'string' ? result.chapter_id : undefined);
}
