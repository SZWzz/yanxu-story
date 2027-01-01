import { useEffect, useRef, useState } from 'react';
import { GitBranch } from 'iconoir-react';
import type { AppLinkTarget } from '../../domain/appLinks';
import { readStorageString, writeStorageString } from '../../lib/storage';
import { sendJson, isTransportFailure } from '../../services/httpClient';
import { useAgentStore } from '../../state/agent';
import { useArtifactsStore } from '../../state/artifacts';
import { useChapterWorkflowChanges } from '../../state/chapterWorkflowChanges';
import { ComposerHint, HintAction, HintDismiss, HintSummary } from './composer/ComposerHint';
import { focusPlotDraft, pendingPlotDraft } from './plotDraftFocus';
import { workflowSourceFor } from '../../state/authorWorkflowSources';
import { usePlotAttachment, usePlotBuildStatus, usePlotNavigation, type PlotAttachment } from '../plotNavigation';
import { watchPlotSummaries } from '../plot/watchPlotSummaries';
import { auditing, hasUnknownOutcome, plotAuditLabel, type PlotSummary, type PlotStatus } from '../plot/types';

type Row = PlotSummary & { project_id: string; chapter_id: string; turn_id?: string; artifact_id?: string };
const labels: Partial<Record<PlotStatus, string>> = {
  building: '正在编排', review: '待你确认', stale: '需核对来源',
  outcome_unknown: '起草结果待核对',
  confirmed_pending: '已确认，等待起草', drafting: '正在起草', draft_ready: '草稿待应用',
};

function reviewStatus(row: Row) {
  if (row.status === 'applied' && plotAuditLabel(row)) return '已应用 · ' + plotAuditLabel(row);
  return hasUnknownOutcome(row) ? labels.outcome_unknown : plotAuditLabel(row) ?? labels[row.status];
}

function dismissalKey(row: Row) {
  return 'storyide:plot-dismissed:' + JSON.stringify([row.project_id, row.session_id, row.id]);
}

function dismissalVersion(row: Row) {
  if (row.status === 'applied' && row.audit_status === 'completed') return row.revision + ':' + row.audit_id;
  return reviewStatus(row) === labels.review ? String(row.revision) : null;
}

function ChapterCard({ chapterId, row, attachment, onOpen, onDismiss }: {
  chapterId: string; row?: Row; attachment?: PlotAttachment; onOpen?: (target: AppLinkTarget) => void;
  onDismiss?: () => void;
}) {
  const ref = attachment?.ref;
  const graphId = ref?.graph_id ?? row?.id;
  const revision = ref?.revision ?? row?.revision;
  const title = attachment?.chapterTitle || row?.title || '章节剧情';
  const state = usePlotBuildStatus(row) ?? (row && reviewStatus(row));
  const status = !attachment ? state : !ref ? '待编排'
    : row && row.revision !== ref.revision ? '版本已变化' : state === labels.review ? null : state;
  const closeLabel = attachment ? '移除剧情引用' : '关闭剧情图提示';
  const origin = row && (row.turn_id !== undefined || row.artifact_id !== undefined) ? row : undefined;
  const draft = useArtifactsStore(s => {
    if (row?.status !== 'draft_ready' || row.revision !== revision || hasUnknownOutcome(row)) return;
    const candidate = pendingPlotDraft(s.rows, row.project_id, row.session_id, row.id, row.revision, origin);
    return candidate?.target_chapter_id === chapterId ? candidate : undefined;
  });
  return (
    <ComposerHint icon={GitBranch} tone="active" wrapActions actions={(draft || attachment || onDismiss) && <>
      {draft && row && <HintAction className="text-accent-ink" onClick={() => {
        if (!focusPlotDraft(row.project_id, row.session_id, row.id, row.revision, origin)) {
          onOpen?.({ kind: 'conversation', sessionId: row.session_id, turnId: draft.turn_id, artifactId: draft.artifact_id });
        }
      }}>
        查看草稿
      </HintAction>}
      {(attachment || onDismiss) && <HintDismiss label={closeLabel} onClick={() => {
        if (!attachment) return onDismiss?.();
        const nav = usePlotNavigation.getState();
        if (nav.attachment === attachment) nav.attach(null);
      }} />}
    </>}>
      <HintAction data-testid="plot-review-card" disabled={!onOpen} title={title}
        className="flex h-auto min-h-7 flex-wrap justify-start gap-x-2 px-0 text-left leading-normal"
        onClick={() => onOpen?.({ kind: 'plot', chapterId, ...(graphId && { graphId }),
          ...(ref?.node_ids.length && { nodeId: ref.node_ids[0] }) })}>
        <span className="max-w-full truncate font-medium text-ink">{title}</span>
        {revision != null && <span className="text-ink-3 tabular-nums">V{revision}</span>}
        {ref && <span>{ref.node_ids.length ? ref.node_ids.length + ' 个节点' : '整图'}</span>}
        {status && (!draft || status !== labels.draft_ready) && <span className="text-accent-ink">{status}</span>}
      </HintAction>
    </ComposerHint>
  );
}

export function PlotReviewCard({ projectId, sessionId, onOpen }: {
  projectId: string; sessionId: string; onOpen?: (target: AppLinkTarget) => void;
}) {
  const [rows, setRows] = useState<Row[]>([]);
  const [dismissed, setDismissed] = useState<Record<string, string>>({});
  const previous = useRef(new Map<string, Row>());
  const refresh = usePlotNavigation(s => s.refresh);
  // A write in one chapter can invalidate the next chapter's source in this session.
  const [workflowVersion] = useChapterWorkflowChanges(projectId, 'plot');
  const hasAuthorSource = useAgentStore(state => !!workflowSourceFor(state, projectId, sessionId));
  const plot = usePlotAttachment(projectId, sessionId, hasAuthorSource);
  useEffect(() => {
    const path = '/api/story/plot-graphs/session/' + encodeURIComponent(sessionId) + '?' + new URLSearchParams({ project_id: projectId });
    return watchPlotSummaries<Row>(async signal => {
      const result = await sendJson('GET', path, undefined, signal);
      if (isTransportFailure(result) || !result.response.ok) throw Error();
      const items = (result.payload as { items?: Row[] }).items;
      if (!Array.isArray(items)) throw Error();
      return items.filter(row => row.project_id === projectId && row.session_id === sessionId);
    }, scoped => {
      setRows(scoped);
      const key = (row: Row) => JSON.stringify([projectId, sessionId, row.id]);
      // A retry can start and finish between reads while this tab is in the background.
      const settled = scoped.some(row => {
        const prior = previous.current.get(key(row));
        return prior && !auditing(row.audit_status) && (auditing(prior.audit_status) ||
          (row.audit_id && row.audit_id !== prior.audit_id));
      });
      previous.current = new Map(scoped.map(row => [key(row), row]));
      if (settled) void useAgentStore.getState().refreshSession(projectId, sessionId);
    });
  }, [projectId, sessionId, refresh, workflowVersion]);
  const dismiss = (row: Row) => {
    const key = dismissalKey(row);
    const revision = dismissalVersion(row);
    if (!revision) return;
    writeStorageString(key, revision);
    setDismissed(current => ({ ...current, [key]: revision }));
  };
  const scoped = onOpen ? rows.filter(row => row.session_id === sessionId && row.project_id === projectId && reviewStatus(row)) : [];
  const linked = plot?.ref && scoped.find(row => row.id === plot.ref?.graph_id && row.chapter_id === plot.chapterId);
  const visible = scoped.filter(row => {
    if (row === linked) return false;
    const revision = dismissalVersion(row);
    if (!revision) return true;
    const key = dismissalKey(row);
    return (dismissed[key] ?? readStorageString(key)) !== revision;
  });
  if (!plot && !visible.length) return null;
  const cards = visible.map(row => <ChapterCard key={row.id} chapterId={row.chapter_id} row={row} onOpen={onOpen}
    onDismiss={dismissalVersion(row) ? () => dismiss(row) : undefined} />);
  // Keep the attached chapter (or the first review) in view without crowding out the other hints.
  const leading = plot ? 0 : 1;
  const more = cards.length - leading;
  return <div aria-label="章节剧情" className="min-w-0 divide-y divide-line/70">
    {plot && <ChapterCard chapterId={plot.chapterId} row={linked} attachment={plot} onOpen={onOpen} />}
    {more > 1 ? <>
      {cards.slice(0, leading)}
      <details className="group" key={JSON.stringify([projectId, sessionId])}>
        <HintSummary className="py-1 pr-1 pl-9 text-meta text-ink-3 pointer-coarse:py-0">
          <span>其他剧情图（{more}）</span>
        </HintSummary>
        <div className="divide-y divide-line/70">{cards.slice(leading)}</div>
      </details>
    </> : cards}
  </div>;
}
