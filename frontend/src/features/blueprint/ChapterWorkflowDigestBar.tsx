import { authorErrorDetail } from '../../lib/authorLabels';
import { useCallback, useEffect, useRef, useState } from 'react';

import { useChapterActions } from '../chapters/ChapterActions';
import { AuditReport } from '../chapters/AuditReport';
import { Button } from '../../components/ui/Button';
import { useChapterWorkflowChanges } from '../../state/chapterWorkflowChanges';
import {
  fetchObservationDigest,
  runObservationDigestSettlements,
} from './services';
import type { ObservationDigest } from './types';

export function ChapterWorkflowDigestBar({
  projectId,
  refreshToken,
  onSettled,
  onModeChanged,
}: {
  projectId: string;
  refreshToken?: number;
  onSettled?: () => void;
  onModeChanged?: (mode: 'single_polish' | 'continuous_draft') => void;
}) {
  const navigation = useChapterActions();
  const actions = navigation?.projectId === projectId ? navigation : null;
  const [digest, setDigest] = useState<ObservationDigest | null>(null);
  const [version, notify] = useChapterWorkflowChanges(projectId, 'digest');
  const [loadState, setLoadState] = useState<'loading' | 'ready' | 'failed'>('loading');
  const [running, setRunning] = useState(false);
  const [switching, setSwitching] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const projectIdRef = useRef(projectId);
  const mountedRef = useRef(true);
  const loadAbortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      loadAbortRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    projectIdRef.current = projectId;
    setDigest(null);
    setNotice(null);
    setErrorMessage(null);
    setRunning(false);
    setSwitching(false);
    setLoadState('loading');
  }, [projectId]);

  const load = useCallback(async (signal?: AbortSignal) => {
    const targetProjectId = projectId;
    loadAbortRef.current?.abort();
    const controller = signal ? null : new AbortController();
    const effectiveSignal = signal ?? controller?.signal;
    if (controller) loadAbortRef.current = controller;
    setLoadState('loading');
    setErrorMessage(null);
    let result: Awaited<ReturnType<typeof fetchObservationDigest>>;
    try {
      result = await fetchObservationDigest(targetProjectId, effectiveSignal);
    } catch (error) {
      if ((error as Error)?.name === 'AbortError') return;
      if (!mountedRef.current || projectIdRef.current !== targetProjectId) return;
      setLoadState('failed');
      setErrorMessage('无法读取章节待办，请检查服务是否在线。');
      return;
    }
    if (!mountedRef.current || projectIdRef.current !== targetProjectId || effectiveSignal?.aborted) return;
    if (result.kind === 'ok' && result.value.project_id === targetProjectId) {
      setDigest(result.value);
      setLoadState('ready');
      return;
    }
    setLoadState('failed');
    setErrorMessage(
      result.kind === 'refused'
        ? result.message
        : result.kind === 'failed'
          ? `无法读取章节待办：${authorErrorDetail(result.detail)}`
          : '观察清单暂不可访问。',
    );
  }, [projectId]);

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => {
      controller.abort();
    };
  }, [load, refreshToken, version]);

  const handleRunSettlements = async () => {
    if (running) return;
    const targetProjectId = projectId;
    setRunning(true);
    setErrorMessage(null);
    setNotice(null);
    const result = await runObservationDigestSettlements(targetProjectId);
    if (result.kind === 'ok' && result.value.total_settled > 0) notify('settlement');
    if (!mountedRef.current || projectIdRef.current !== targetProjectId) return;
    setRunning(false);
    if (result.kind === 'ok') {
      setNotice(`章末回顾已处理完毕：成功 ${result.value.total_settled} 章，跳过 ${result.value.total_skipped} 章，失败 ${result.value.total_failed} 章。`);
      onSettled?.();
      await load();
      return;
    }
    if (result.kind === 'unauthorized') {
      setErrorMessage('登录状态已失效，请重新登录后再生成章末回顾。');
      return;
    }
    setErrorMessage(`批量生成章末回顾失败：${authorErrorDetail(result.detail)}`);
  };

  const handleToggleMode = async () => {
    if (!digest || switching) return;
    const targetProjectId = projectId;
    const next = digest.drafting_cadence_mode === 'continuous_draft' ? 'single_polish' : 'continuous_draft';
    setSwitching(true);
    setErrorMessage(null);
    setNotice(null);
    try {
      const { saveStoryProject } = await import('../../services/retrieval');
      const saved = await saveStoryProject(targetProjectId, { draftingCadenceMode: next });
      if (!mountedRef.current || projectIdRef.current !== targetProjectId) return;
      if (saved.kind === 'ok') {
        setDigest((current) => current ? {
          ...current,
          drafting_cadence_mode: next,
          blocking_review_prompt: next !== 'continuous_draft',
        } : current);
        onModeChanged?.(next);
        setNotice(next === 'continuous_draft' ? '已切换到连续草稿模式。' : '已切换回逐章精修模式。');
      } else if (saved.kind === 'unauthorized') {
        setErrorMessage('登录状态已失效，无法切换写作模式。');
      } else {
        setErrorMessage(
          saved.kind === 'refused'
            ? `切换写作模式失败：${saved.message}`
            : `切换写作模式失败：${authorErrorDetail(saved.detail)}`,
        );
      }
    } catch {
      if (!mountedRef.current || projectIdRef.current !== targetProjectId) return;
      setErrorMessage('切换写作模式失败，请检查服务是否在线。');
    }
    if (mountedRef.current && projectIdRef.current === targetProjectId) {
      setSwitching(false);
    }
  };

  const isContinuous = digest?.drafting_cadence_mode === 'continuous_draft';

  return (
    <section
      aria-label="章节待办"
      data-testid="workflow-digest-bar"
      className="grid gap-2 rounded-control border border-line bg-inset p-3"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="text-ui font-semibold text-ink">章节待办</h3>
          {digest ? (
            <span
              data-testid="digest-cadence-mode-badge"
              className="rounded-full border border-line-strong bg-surface px-2 py-0.5 text-meta text-ink-2"
            >
              {isContinuous ? '连续草稿模式' : '逐章精修模式'}
            </span>
          ) : (
            <span className="text-meta text-ink-3">
              {loadState === 'loading' ? '正在读取…' : '暂时无法读取待办'}
            </span>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-1">
          <Button size="xs" variant="quiet" disabled={running || switching} onClick={() => { void load(); }}>
            刷新
          </Button>
          <Button
            size="xs"
            variant="secondary"
            disabled={!digest || switching}
            onClick={() => { void handleToggleMode(); }}
          >
            {switching ? '切换中…' : isContinuous ? '切回逐章精修' : '切换到连续草稿模式'}
          </Button>
        </div>
      </div>

      {errorMessage ? (
        <p role="alert" data-testid="digest-error" className="rounded-control border border-red/40 bg-surface px-2.5 py-1.5 text-meta text-red">
          {errorMessage}
        </p>
      ) : null}
      {notice ? <p role="status" className="text-meta text-green">{notice}</p> : null}

      {digest?.project_id === projectId ? (
        <div className="grid gap-2">
          <dl className="grid grid-cols-3 gap-2" data-testid="digest-counts">
            <div className="rounded-control border border-line bg-surface px-2.5 py-1.5">
              <dt className="text-meta text-ink-3">待回顾的章节</dt>
              <dd data-testid="digest-pending-settlements" className="text-title font-semibold text-ink tabular-nums">
                {digest.pending_settlement_chapter_count}
              </dd>
            </div>
            <div className="rounded-control border border-line bg-surface px-2.5 py-1.5">
              <dt className="text-meta text-ink-3">待查看的提醒</dt>
              <dd data-testid="digest-unwaived-observations" className="text-title font-semibold text-ink tabular-nums">
                {digest.unwaived_observation_count}
              </dd>
            </div>
            <div className="rounded-control border border-line bg-surface px-2.5 py-1.5">
              <dt className="text-meta text-ink-3">待审设定提案</dt>
              <dd data-testid="digest-pending-proposals" className="text-title font-semibold text-ink tabular-nums">
                {digest.pending_canon_proposal_count}
              </dd>
            </div>
          </dl>
          <p data-testid="digest-observation-breakdown" className="text-meta text-ink-2">
            衔接 {digest.unwaived_observation_counts.seam} · 文风 {digest.unwaived_observation_counts.style} · 盲读{' '}
            {digest.unwaived_observation_counts.blind_reader}
          </p>
          {actions && loadState === 'ready' ? (
            <div className="flex max-h-64 flex-wrap items-start gap-1 overflow-auto">
              {digest.pending_settlement_chapter_ids.map(id => {
                const title = digest.chapter_titles?.[id];
                return title ? <Button key={id} size="xs" variant="secondary"
                  onClick={() => actions.workflow(id, 'continuity')}>回顾《{title}》</Button> : null;
              })}
              {digest.observations?.map(row => {
                const title = row.chapter_id && digest.chapter_titles?.[row.chapter_id];
                const kind = { seam: '衔接', blind_reader: '盲读', style: '文风' }[row.kind];
                return (
                  <div key={row.finding_id} className="flex min-w-0 basis-full flex-wrap items-center gap-1 border-t border-line-soft pt-1">
                    {title && row.kind !== 'style' ? (
                      <Button size="xs" variant="quiet"
                        onClick={() => actions.workflow(row.chapter_id!, row.kind === 'seam' ? 'continuity' : 'review')}>
                        {kind}《{title}》
                      </Button>
                    ) : <span className="text-meta">{kind}{title ? '《' + title + '》' : ''}</span>}
                    <span className="min-w-0 flex-1 truncate text-meta" title={row.message}>{row.message}</span>
                    <AuditReport projectId={projectId} issue={row} />
                  </div>
                );
              })}
              {digest.pending_canon_proposal_ids?.map((proposalId, index, ids) => (
                <Button key={proposalId} size="xs" variant="secondary"
                  onClick={() => actions.open({ kind: 'version-proposals', proposalId })}>
                  审阅设定提案{ids.length > 1 ? ' ' + (index + 1) : ''}
                </Button>
              ))}
            </div>
          ) : null}
          {!isContinuous ? (
            <p className="text-meta text-ink-3">
              逐章精修时，每章写完就能核对审稿意见。切换到连续草稿后，可先写完几章，再一起生成章末回顾、查看提醒。
            </p>
          ) : null}
          <p className="text-meta text-ink-3">写作节奏决定何时回顾。连写的顺序和承接方式由剧情图里的连写队列决定。</p>
          <div>
            <Button
              size="xs"
              variant="secondary"
              disabled={running || digest.pending_settlement_chapter_count === 0}
              onClick={() => { void handleRunSettlements(); }}
            >
              {running ? '正在生成回顾…' : '补齐章末回顾'}
            </Button>
          </div>
        </div>
      ) : null}

      <p className="text-meta text-ink-3">
        连续草稿模式下，你可以集中审阅建议和设定提案。遇到版本冲突、正文为空或保存失败时，仍需先处理才能继续。
      </p>
    </section>
  );
}
