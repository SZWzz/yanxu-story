import { useEffect, useRef } from 'react';

import { Button } from '../../components/ui/Button';
import { useAgentStore } from '../../state/agent';
import { useArtifactsStore } from '../../state/artifacts';
import { useDraftReviewStore } from '../../state/draftReview';
import { ArtifactCard } from './Artifacts';

export function DraftReviewPanel({ projectId, sessionId }: { projectId: string; sessionId: string }) {
  const { selected, active, closeDraft } = useDraftReviewStore();
  const target = selected?.projectId === projectId && selected.sessionId === sessionId ? selected : null;
  const row = useArtifactsStore(state => target && state.projectId === projectId && state.sessionId === sessionId
    ? state.rows.find(item => item.project_id === projectId && item.session_id === sessionId &&
      item.turn_id === target.turnId && item.artifact_id === target.artifactId)
    : undefined);
  const attempts = useAgentStore(state => target && state.projectId === projectId
    ? state.streams[sessionId]?.projection.turns[target.turnId]?.attempts : undefined);
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (!target || !active) return;
    const previous = document.activeElement;
    heading.current?.focus({ preventScroll: true });
    const escape = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !event.defaultPrevented && !event.isComposing) closeDraft();
    };
    window.addEventListener('keydown', escape);
    return () => {
      window.removeEventListener('keydown', escape);
      if (previous instanceof HTMLElement && previous.isConnected && document.activeElement === document.body) {
        previous.focus({ preventScroll: true });
      }
    };
  }, [active, target, closeDraft]);
  if (!target) return null;
  return (
    <section aria-label="正文对照" className="flex h-full min-w-0 flex-col bg-surface">
      <header className="flex items-center justify-between gap-2 border-b border-line px-4 py-2">
        <h2 ref={heading} tabIndex={-1} className="text-ui font-semibold text-ink outline-none">正文对照</h2>
        <Button size="xs" variant="quiet" aria-label="收起正文对照" onClick={closeDraft}>收起</Button>
      </header>
      <ul key={target.artifactId} className="min-h-0 flex-1 overflow-y-auto overscroll-contain">
        {row ? (
          <ArtifactCard key={row.artifact_version} projectId={projectId} sessionId={sessionId}
            row={row} attempts={attempts ?? []} onOpenCandidate={target.onOpenCandidate} docked />
        ) : <li role="status" className="p-4 text-ui text-ink-2">当前对话中找不到这份草稿。</li>}
      </ul>
    </section>
  );
}
