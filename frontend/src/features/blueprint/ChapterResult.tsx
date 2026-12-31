import { useEffect, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { fetchArtifact } from '../../services/agent/artifacts';
import { isObjectRecord, isTransport, send, STORY_ENDPOINT } from '../../services/storyClient';
import { DraftCandidateReview } from '../agent/DraftCandidateReview';
import { useChapterActions } from '../chapters/ChapterActions';
import type { ChapterWorkflowItem } from './types';

type ResultRef = Pick<ChapterWorkflowItem, 'locator' | 'source_hash'> & {
  plot?: { id: string; revision: number };
};
type Props = { projectId: string; chapterId: string; item: ResultRef; onClose: () => void };

// Only author-facing fields of the result are readable here. A run also contains
// its input, context manifest and job payload, which are not part of the work.
function prose(value: unknown): string {
  if (typeof value === 'string') return value.trim();
  if (Array.isArray(value)) return value.map(prose).filter(Boolean).join('\n\n');
  if (!isObjectRecord(value)) return '';
  return ['title', 'summary', 'content', 'text', 'outline', 'direction', 'directions', 'beats',
    'draft', 'markdown', 'goal_report', 'goals', 'results', 'scenes', 'items', 'findings', 'message', 'reason', 'suggestion', 'recommendation', 'advice']
    .map(key => prose(value[key])).filter(Boolean).join('\n');
}

async function readResult({ projectId, chapterId, item }: Omit<Props, 'onClose'>, signal: AbortSignal) {
  const ref = item.locator;
  if (ref.kind === 'agent_artifact') {
    const result = await fetchArtifact(projectId, ref.session_id, ref.artifact_id, signal);
    if (result.kind !== 'ok') return null;
    const row = result.artifact;
    if (row.project_id !== projectId || row.target_chapter_id !== chapterId ||
        row.session_id !== ref.session_id || row.turn_id !== ref.turn_id || row.artifact_id !== ref.artifact_id ||
        (item.source_hash && item.source_hash !== row.content_sha256)) return null;
    if (item.plot && (row.source_manifest?.plot_graph_id !== item.plot.id ||
        row.source_manifest?.plot_revision !== item.plot.revision || row.incomplete ||
        row.kind !== 'chapter_continuation' || row.status !== 'staged')) return null;
    return row.content || null;
  }
  if (ref.kind !== 'narrative_run') return null;
  const url = STORY_ENDPOINT + '/narrative-runs/' + encodeURIComponent(ref.run_id)
    + '?' + new URLSearchParams({ project_id: projectId });
  const response = await send('GET', url, undefined, signal);
  if (isTransport(response) || !response.response.ok) return null;
  const run = response.payload;
  if (!isObjectRecord(run) || run.project_id !== projectId || run.chapter_id !== chapterId ||
      run.id !== ref.run_id || run.status !== 'succeeded' || !isObjectRecord(run.result)) return null;
  return prose(run.result.output ?? run.result.outline ?? run.result.direction) || null;
}

export function ChapterResult(props: Props) {
  const { projectId, chapterId, item, onClose } = props;
  const ref = item.locator;
  const actions = useChapterActions();
  const [body, setBody] = useState<string | null>();
  useEffect(() => {
    if (item.locator.kind === 'draft_candidate') return;
    const controller = new AbortController();
    const { signal } = controller;
    void readResult({ projectId, chapterId, item }, signal).catch(() => null)
      .then(text => { if (!signal.aborted) setBody(text); });
    return () => controller.abort();
  }, [projectId, chapterId, item]);
  if (ref.kind === 'draft_candidate') {
    return <DraftCandidateReview projectId={projectId} chapterId={chapterId} candidateId={ref.candidate_id}
      expectedRunId={ref.run_id} onClose={onClose} />;
  }
  return (
    <section aria-label="原始成果" className="bg-page p-3">
      <div className="flex items-center justify-end gap-2">
        {ref.kind === 'agent_artifact' && actions?.projectId === projectId ? (
          <Button size="sm" variant="quiet" onClick={() => {
            actions.open({ kind: 'conversation', sessionId: ref.session_id, turnId: ref.turn_id, artifactId: ref.artifact_id });
            onClose();
          }}>打开原对话</Button>
        ) : null}
        <Button size="sm" variant="quiet" onClick={onClose}>收起</Button>
      </div>
      {body === undefined ? <p role="status">正在读取原件…</p> : body
        ? <div className="max-h-96 overflow-auto whitespace-pre-wrap break-words leading-relaxed">{body}</div>
        : <p role="alert">无法读取这版成果，请刷新本章记录或检查原任务。</p>}
    </section>
  );
}
