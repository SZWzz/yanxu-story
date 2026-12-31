import { useEffect, useId, useMemo, useState } from 'react';
import { ClipboardCheck, NavArrowRight, PageEdit } from 'iconoir-react';

import type { AppLinkTarget } from '../domain/appLinks';
import { isDraftArtifact, isReviewableDraft } from '../features/agent/draftTarget';
import { fetchProjectArtifactPage, type AgentArtifactRow } from '../services/agent';
import { fetchWorkspaceSummary } from '../services/simulations';
import { useArtifactsStore } from '../state/artifacts';
import { useChapterWorkflowChanges } from '../state/chapterWorkflowChanges';

export const dockStartRow = 'flex min-h-11 w-full min-w-0 items-center gap-3 rounded-control px-2 py-1.5 text-left text-ui transition-colors hover:bg-hover focus-visible:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent active:bg-hover-2 @md:px-3';

export function DockStartHeading({ children }: { children: string }) {
  return (
    <h4 className="flex items-center gap-3 text-meta font-medium text-ink-3">
      {children}
      <span aria-hidden className="h-px flex-1 bg-line" />
    </h4>
  );
}

const recentLimit = 40;
type Drafts = { rows: AgentArtifactRow[]; hasMore: boolean };

async function readDrafts(projectId: string, signal: AbortSignal): Promise<Drafts | null> {
  const result = await fetchProjectArtifactPage(projectId, { limit: recentLimit }, signal);
  return result.kind === 'ok' ? { rows: result.artifacts, hasMore: result.hasMore } : null;
}

async function readProposalCount(projectId: string): Promise<number | null> {
  const result = await fetchWorkspaceSummary(projectId);
  const summary = result.kind === 'ok' ? result.value : null;
  return summary?.project_id === projectId && summary.proposals_available &&
    Number.isSafeInteger(summary.pending_proposals_total) && summary.pending_proposals_total >= 0
    ? summary.pending_proposals_total : null;
}

function useStartRead<T>(projectId: string, read: (id: string, signal: AbortSignal) => Promise<T | null>, revision = 0) {
  const [value, setValue] = useState<T | 'failed' | null>(null);
  const [attempt, retry] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    // Skip effects already cleaned up during StrictMode's mount replay.
    void Promise.resolve().then(() => signal.aborted ? null : read(projectId, signal)).then(result => {
      if (!signal.aborted) setValue(result ?? 'failed');
    }).catch(() => {
      if (!signal.aborted) setValue('failed');
    });
    return () => controller.abort();
  }, [projectId, read, attempt, revision]);
  return [value, () => { setValue(null); retry(n => n + 1); }] as const;
}

function draftAction(row: AgentArtifactRow, applying: string | null, pending: Record<string, string> | null) {
  if (applying === row.artifact_id) return '正在写入';
  if (pending?.[row.artifact_id]) return '写入待核对';
  return row.target_document_id ? '审阅草稿' : '阅读草稿';
}

// A conversation switch clears the session store. Keep receipts, not draft bodies,
// so an older project summary cannot bring an already handled version back.
function useSettledDrafts(projectId: string) {
  const [settled, remember] = useState(() => new Map<string, number>());
  useEffect(() => {
    const record = (state: ReturnType<typeof useArtifactsStore.getState>) => {
      if (state.projectId !== projectId) return;
      const receipts = state.rows.filter(row => {
        if (row.project_id !== projectId || !isDraftArtifact(row)) return false;
        const review = state.reviews[row.artifact_id];
        return row.status !== 'staged' || (review?.version === row.artifact_version && review.appliedCandidate);
      });
      if (receipts.length) remember(previous => {
        const next = new Map(previous);
        for (const row of receipts) next.set(row.artifact_id, Math.max(next.get(row.artifact_id) ?? 0, row.artifact_version));
        return next;
      });
    };
    record(useArtifactsStore.getState());
    return useArtifactsStore.subscribe((state, previous) => {
      if (state.rows !== previous.rows || state.reviews !== previous.reviews) record(state);
    });
  }, [projectId]);
  return settled;
}

function RetryRead({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <div role="status" className="flex flex-wrap items-center gap-2 px-2 text-meta text-ink-2">
      暂时无法读取{label}
      <button type="button" aria-label={`重新读取${label}`} onClick={onClick}
        className="min-h-11 rounded-control px-2 text-ui font-medium hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">重试</button>
    </div>
  );
}

/** Only mounted on the start page. Each project gets a new instance; no bodies are downloaded. */
export function DockStartPending({ projectId, onOpenAppLink }: {
  projectId: string;
  onOpenAppLink: (target: AppLinkTarget) => void;
}) {
  const [proposalChange] = useChapterWorkflowChanges(projectId, 'proposal');
  const [draftPage, retryDraft] = useStartRead(projectId, readDrafts);
  const [proposalCount, retryProposals] = useStartRead(projectId, readProposalCount, proposalChange);
  const [expanded, setExpanded] = useState(false);
  const draftListId = useId();

  // A live turn may stage or apply a draft after the project summaries were read.
  const liveRows = useArtifactsStore(state => state.projectId === projectId ? state.rows : null);
  const settled = useSettledDrafts(projectId);
  const applying = useArtifactsStore(state => state.projectId === projectId ? state.applying : null);
  const pending = useArtifactsStore(state => state.projectId === projectId ? state.pendingApply : null);
  const drafts = useMemo(() => {
    const rows = new Map<string, AgentArtifactRow>();
    const summaries = draftPage && draftPage !== 'failed' ? draftPage.rows : [];
    for (const row of [...summaries, ...(liveRows ?? [])]) {
      if (row?.project_id !== projectId ||
          ![row.session_id, row.turn_id, row.artifact_id].every(id => typeof id === 'string' && id.trim())) continue;
      const previous = rows.get(row.artifact_id);
      if (!previous || row.artifact_version > previous.artifact_version ||
          (row.artifact_version === previous.artifact_version && row.status !== 'staged')) rows.set(row.artifact_id, row);
    }
    return [...rows.values()]
      .filter(row => isReviewableDraft(row) && (settled.get(row.artifact_id) ?? 0) < row.artifact_version)
      .sort((a, b) => String(b.created_at ?? '').localeCompare(String(a.created_at ?? '')));
  }, [draftPage, projectId, liveRows, settled]);

  if (!drafts.length && !proposalCount && draftPage !== 'failed') return null;
  return (
    <section aria-label="待处理" className="flex flex-col gap-1">
      <DockStartHeading>待处理</DockStartHeading>
      {drafts.length > 0 && (
        <>
          <ul id={draftListId} aria-label="待审草稿">
            {(expanded ? drafts : drafts.slice(0, 2)).map(row => (
              <li key={row.artifact_id}>
                <button type="button" className={dockStartRow} title={row.title}
                  onClick={() => onOpenAppLink({
                    kind: 'conversation', sessionId: row.session_id, turnId: row.turn_id, artifactId: row.artifact_id, openDraft: true,
                  })}>
                  <PageEdit className="size-4 shrink-0 text-ink-2" aria-hidden />
                  <span className="min-w-0 flex-1 truncate font-medium">{row.title || '未命名草稿'}</span>
                  <span className="shrink-0 text-meta text-ink-3">{draftAction(row, applying, pending)}</span>
                  <NavArrowRight className="size-4 shrink-0 text-ink-3" aria-hidden />
                </button>
              </li>
            ))}
          </ul>
          {drafts.length > 2 && (
            <button type="button" aria-expanded={expanded} aria-controls={draftListId}
              className="numeric min-h-11 self-start rounded-control px-3 text-meta text-ink-2 hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              onClick={() => setExpanded(value => !value)}>{expanded ? '收起草稿' : `另有 ${drafts.length - 2} 份草稿`}</button>
          )}
          {draftPage && draftPage !== 'failed' && draftPage.hasMore && (
            <p className="px-3 text-meta text-ink-3">仅显示近期成果和当前对话中的草稿</p>
          )}
        </>
      )}
      {draftPage === 'failed' && <RetryRead label="草稿" onClick={retryDraft} />}
      {typeof proposalCount === 'number' && proposalCount > 0 && (
        <button type="button" className={dockStartRow} onClick={() => onOpenAppLink({ kind: 'version-proposals' })}>
          <ClipboardCheck className="size-4 shrink-0 text-ink-2" aria-hidden />
          <span className="numeric min-w-0 flex-1 font-medium">{proposalCount} 份待审提案</span>
          <NavArrowRight className="size-4 shrink-0 text-ink-3" aria-hidden />
        </button>
      )}
      {proposalCount === 'failed' && <RetryRead label="提案" onClick={retryProposals} />}
    </section>
  );
}
