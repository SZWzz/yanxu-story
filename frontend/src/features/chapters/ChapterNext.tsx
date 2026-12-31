import { useEffect, useRef, useState } from 'react';
import { Button } from '../../components/ui/Button';
import { readDocument } from '../../services/documents';
import { fetchStoryChapter } from '../../services/story';
import { isTransportFailure, sendJson } from '../../services/httpClient';
import { useArtifactsStore } from '../../state/artifacts';
import { focusPlotDraft, pendingPlotDraft } from '../agent/plotDraftFocus';
import { useChapterWorkflowChanges } from '../../state/chapterWorkflowChanges';
import { usePlotNavigation } from '../plotNavigation';
import { fetchChapterSettlement } from '../blueprint/services';
import { fetchChapterWorkflow } from '../blueprint/workflowService';
import { watchPlotSummaries } from '../plot/watchPlotSummaries';
import { plotApi } from '../plot/services';
import { plotAuditLabel, type PlotSummary } from '../plot/types';
import type { Batch } from '../plot/PlotBatchPanel';
import { useChapterActions, type ChapterNavigation } from './ChapterActions';

type Props = {
  projectId: string; chapterId: string; title?: string; path?: string;
  onDraftFocused?: () => void;
  documentId?: string | null; receipt?: boolean; graphId?: string; revisionId?: string | null;
};
type Destination = { chapterId: string; title: string; graphId?: string; paused?: boolean };

async function nextDestination(projectId: string, sessionId: string | null, chapterId: string,
  graphId: string | undefined, signal: AbortSignal): Promise<Destination | null> {
  if (sessionId) {
    const query = new URLSearchParams({ project_id: projectId, session_id: sessionId });
    const result = await sendJson('GET', '/api/story/plot-batches?' + query, undefined, signal);
    if (isTransportFailure(result) || !result.response.ok) throw Error();
    const batches = (result.payload as { items: Batch[] }).items;
    const queue = batches.find(batch => batch.project_id === projectId && batch.session_id === sessionId &&
      (batch.status === 'active' || batch.status === 'paused') &&
      batch.items.some(item => item.chapter_id === chapterId && (!graphId || item.graph_id === graphId)));
    if (queue) {
      const step = queue.items.find(item => item.chapter_id === queue.current_chapter_id);
      if (!step) throw Error();
      return { chapterId: step.chapter_id, title: step.title, graphId: step.graph_id || undefined, paused: queue.status === 'paused' };
    }
  }
  const result = await fetchChapterWorkflow(projectId, chapterId, { limit: 1 }, signal);
  if (result.kind !== 'ok' || result.page.project_id !== projectId || result.page.chapter_id !== chapterId) throw Error();
  const next = result.page.next_chapter;
  if (next === null) return null;
  if (!next?.id || !next.title) throw Error();
  return { chapterId: next.id, title: next.title };
}

function graphLabel(row: PlotSummary) {
  const audit = plotAuditLabel(row);
  if (row.status !== 'draft_ready' && row.status !== 'applied' && audit) return '剧情图 V' + row.revision + ' · ' + audit;
  if (row.status === 'applied') return '剧情图 V' + row.revision + ' · 已写入';
  const labels: Partial<Record<PlotSummary['status'], string>> = {
    editing: '继续编排', building: '查看推演', review: '审阅剧情图', confirmed_pending: '继续起草',
    drafting: '查看起草进度', draft_ready: '审阅草稿', stale: '核对剧情图来源', outcome_unknown: '核对起草结果',
  };
  return (row.outcome === 'outcome_unknown' ? '核对起草结果' : labels[row.status] ?? '查看剧情图') + ' V' + row.revision;
}

function ChapterRecapAction({ projectId, chapterId, receipt, actions }: Props & { actions: ChapterNavigation }) {
  const [version] = useChapterWorkflowChanges(projectId, 'settlement', chapterId);
  const [note, setNote] = useState('');
  useEffect(() => {
    if (receipt) return;
    const controller = new AbortController();
    const { signal } = controller;
    void fetchChapterSettlement(projectId, chapterId, signal).then(result => {
      if (signal.aborted) return;
      if (result.kind !== 'ok' || result.value?.chapter_id !== chapterId || result.value.project_id !== projectId) {
        setNote('');
        return;
      }
      const { effective_settlement: active, latest_settlement: last } = result.value;
      if (active && (active.chapter_id !== chapterId || active.project_id !== projectId)) return setNote('');
      if (last?.status === 'failed') setNote('回顾生成失败');
      else if (active?.freshness?.state === 'stale' || (!active && last?.status === 'pending')) setNote('回顾待更新');
      else if (active?.freshness?.state === 'fresh' && active.canon_proposal?.status === 'pending') setNote('设定待审');
      else setNote('');
    }).catch(() => { if (!signal.aborted) setNote(''); });
    return () => controller.abort();
  }, [projectId, chapterId, receipt, version]);

  return <Button size="xs" variant={receipt ? 'secondary' : 'quiet'} aria-label="本章回顾"
    onClick={() => actions.workflow(chapterId, 'continuity')}>
    {note ? <span className="text-orange">{note}</span> : '本章回顾'}
  </Button>;
}

export function ChapterNext(props: Props) {
  const actions = useChapterActions();
  if (!actions || props.projectId !== actions.projectId) return null;
  return <Actions key={JSON.stringify([props.projectId, actions.sessionId, props.chapterId, props.graphId])} {...props} actions={actions} />;
}

function Actions({ actions, projectId, chapterId, title, receipt, path, documentId, graphId, revisionId, onDraftFocused }: Props & { actions: ChapterNavigation }) {
  const [reading, setReading] = useState(false);
  const [missing, setMissing] = useState(false);
  const read = useRef<AbortController | null>(null);
  useEffect(() => () => read.current?.abort(), []);
  const openDocument = async () => {
    if (reading) return;
    const controller = new AbortController();
    read.current = controller;
    setReading(true);
    setMissing(false);
    let currentPath = '';
    try {
      if (documentId) {
        const result = await readDocument(projectId, documentId, controller.signal);
        if (result.kind === 'ok') currentPath = result.path;
      } else {
        const result = await fetchStoryChapter(projectId, chapterId);
        if (result.kind === 'ok' && result.chapter.id === chapterId && result.chapter.project_id === projectId) {
          currentPath = result.chapter.note_path;
        }
      }
    } catch { /* A receipt path may have been reused. Never reopen it on a read error. */ }
    if (controller.signal.aborted) return;
    setReading(false);
    if (currentPath) actions.document(currentPath);
    else setMissing(true);
  };
  const container = useRef<HTMLDivElement>(null);
  const [visible, setVisible] = useState(!receipt || typeof IntersectionObserver === 'undefined');
  const [graphs, setGraphs] = useState<PlotSummary[] | null>(null);
  const [next, setNext] = useState<Destination | 'failed' | null>();
  const [attempt, retry] = useState(0);
  const [version] = useChapterWorkflowChanges(projectId, 'plot', chapterId);
  const refresh = usePlotNavigation(state => state.refresh);
  const { sessionId } = actions;
  // A long timeline may have hundreds of old receipts. Only read visible ones.
  useEffect(() => {
    if (visible || !container.current) return;
    const observer = new IntersectionObserver(entries => {
      if (entries.some(entry => entry.isIntersecting)) setVisible(true);
    });
    observer.observe(container.current);
    return () => observer.disconnect();
  }, [visible]);

  useEffect(() => {
    if (!visible) return;
    const controller = new AbortController();
    const { signal } = controller;
    setNext(undefined);
    void nextDestination(projectId, sessionId, chapterId, graphId, signal)
      .then(row => { if (!signal.aborted) setNext(row); })
      .catch(() => { if (!signal.aborted) setNext('failed'); });
    return () => controller.abort();
  }, [visible, projectId, sessionId, chapterId, graphId, attempt, refresh, version]);

  useEffect(() => {
    if (receipt || !visible) return;
    return watchPlotSummaries(plotApi(projectId, chapterId).list, rows => {
      const active = rows.filter(row => !['applied', 'canceled'].includes(row.status));
      setGraphs(active.length ? active : rows.filter(row => row.status === 'applied'));
    });
  }, [visible, projectId, chapterId, receipt, refresh, version]);

  const sourceTitle = title || path?.split('/').pop()?.replace(/\.md$/i, '') || '本章';
  const plot = graphs?.length === 1 ? graphs[0] : null;
  const draftAudit = plot && (plot.status === 'draft_ready' || plot.status === 'applied') && plotAuditLabel(plot);
  const openPlot = () => {
    if (plot?.status === 'draft_ready' && !plot.outcome && sessionId && plot.session_id === sessionId) {
      const draft = pendingPlotDraft(useArtifactsStore.getState().rows, projectId, sessionId, plot.id, plot.revision);
      if (draft?.target_chapter_id === chapterId && focusPlotDraft(projectId, sessionId, plot.id, plot.revision, {
        chapter_id: chapterId, turn_id: draft.turn_id, artifact_id: draft.artifact_id,
      })) {
        onDraftFocused?.();
        return;
      }
    }
    actions.open({ kind: 'plot', chapterId, graphId: plot?.id });
  };
  return <div ref={container} className="flex min-w-0 flex-wrap items-center gap-1" aria-label="本章下一步">
    {!receipt && <Button size="xs" variant="secondary" onClick={openPlot}>
      {plot ? graphLabel(plot) : graphs?.length === 0 ? '编排本章' : graphs ? '选择剧情图' : '本章剧情图'}
    </Button>}
    {!receipt && draftAudit && <Button size="xs" variant="quiet"
      className={plot.audit_status === 'completed' ? 'text-green' : 'text-orange'}
      onClick={() => actions.open({ kind: 'plot', chapterId, graphId: plot.id })}>{draftAudit}</Button>}
    {receipt && <Button size="xs" variant="quiet" disabled={reading} onClick={() => void openDocument()}>打开正文</Button>}
    {missing && <span role="alert" className="text-meta text-orange">未找到对应文稿，请刷新目录。</span>}
    <ChapterRecapAction actions={actions} projectId={projectId} chapterId={chapterId} receipt={receipt} />
    {!receipt && <Button size="xs" variant="quiet" onClick={() => actions.task({
      chapterId, title: sourceTitle, readOnly: true,
      text: '请核对《' + sourceTitle + '》已保存的正文' + (revisionId ? '（版本 ' + revisionId + '）' : '')
        + '，检查它与前后章的衔接，按原文列出矛盾和修改建议。缺少正文时注明，先不修改。',
    })}>请助手核对</Button>}
    {next === 'failed' ? <Button size="xs" variant="quiet" onClick={() => retry(n => n + 1)}>重读写作顺序</Button>
      : next ? <Button size="xs" variant="quiet" onClick={() => {
        if (next.paused === undefined && actions.continueChapter) {
          actions.continueChapter({ chapterId: next.chapterId, title: next.title });
        } else {
          actions.open({ kind: 'plot', chapterId: next.chapterId, graphId: next.graphId,
            ...((next.paused || next.chapterId === chapterId) && { batch: true }) });
        }
      }}>
        {next.paused ? '查看已暂停的连写' : next.chapterId === chapterId ? '返回连写队列' : '继续《' + next.title + '》'}
      </Button> : next === null && actions.openBookTask ? (
        <Button size="xs" variant="quiet" onClick={() => actions.openBookTask?.({
          title: '规划下一章', readOnly: true,
          text: '请接着末章《' + sourceTitle + '》（' + chapterId + '）已保存的结尾和有效回顾，结合全书大纲，提出下一章的两种走向。先讨论，不建章。',
        })}>规划下一章</Button>
      ) : null}
  </div>;
}
