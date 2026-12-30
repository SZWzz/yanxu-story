import { useCallback, useEffect, useRef, useState } from 'react';

import { Button } from '../../components/ui/Button';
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
  const [digest, setDigest] = useState<ObservationDigest | null>(null);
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
      setErrorMessage('观察清单读取失败，请检查服务是否在线。');
      return;
    }
    if (!mountedRef.current || projectIdRef.current !== targetProjectId || effectiveSignal?.aborted) return;
    if (result.kind === 'ok') {
      setDigest(result.value);
      setLoadState('ready');
      return;
    }
    setLoadState('failed');
    setErrorMessage(
      result.kind === 'refused'
        ? result.message
        : result.kind === 'failed'
          ? `观察清单读取失败：${result.detail}`
          : '观察清单暂不可访问。',
    );
  }, [projectId]);

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => {
      controller.abort();
    };
  }, [load, refreshToken]);

  const handleRunSettlements = async () => {
    if (running) return;
    const targetProjectId = projectId;
    setRunning(true);
    setErrorMessage(null);
    setNotice(null);
    const result = await runObservationDigestSettlements(targetProjectId);
    if (!mountedRef.current || projectIdRef.current !== targetProjectId) return;
    setRunning(false);
    if (result.kind === 'ok') {
      setNotice(`已触发批量结算：成功 ${result.value.total_settled} 章，跳过 ${result.value.total_skipped} 章，失败 ${result.value.total_failed} 章。`);
      onSettled?.();
      await load();
      return;
    }
    if (result.kind === 'unauthorized') {
      setErrorMessage('登录状态已失效，无法触发批量结算。');
      return;
    }
    setErrorMessage(`批量结算失败：${result.detail}`);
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
            : `切换写作模式失败：${saved.detail}`,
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
      aria-label="连续草稿观察清单"
      data-testid="workflow-digest-bar"
      className="grid gap-2 rounded-control border border-line bg-inset p-3"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="text-ui font-semibold text-ink">连续草稿观察清单</h3>
          {digest ? (
            <span
              data-testid="digest-cadence-mode-badge"
              className="rounded-full border border-line-strong bg-surface px-2 py-0.5 text-meta text-ink-2"
            >
              {isContinuous ? '连续草稿模式' : '逐章精修模式'}
            </span>
          ) : (
            <span className="text-meta text-ink-3">
              {loadState === 'loading' ? '正在读取…' : '观察清单不可用'}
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

      {digest ? (
        <div className="grid gap-2">
          <dl className="grid grid-cols-3 gap-2" data-testid="digest-counts">
            <div className="rounded-control border border-line bg-surface px-2.5 py-1.5">
              <dt className="text-meta text-ink-3">近期未结算章数</dt>
              <dd data-testid="digest-pending-settlements" className="text-title font-semibold text-ink tabular-nums">
                {digest.pending_settlement_chapter_count}
              </dd>
            </div>
            <div className="rounded-control border border-line bg-surface px-2.5 py-1.5">
              <dt className="text-meta text-ink-3">未豁免观察项</dt>
              <dd data-testid="digest-unwaived-observations" className="text-title font-semibold text-ink tabular-nums">
                {digest.unwaived_observation_count}
              </dd>
            </div>
            <div className="rounded-control border border-line bg-surface px-2.5 py-1.5">
              <dt className="text-meta text-ink-3">待审正典提案</dt>
              <dd data-testid="digest-pending-proposals" className="text-title font-semibold text-ink tabular-nums">
                {digest.pending_canon_proposal_count}
              </dd>
            </div>
          </dl>
          <p data-testid="digest-observation-breakdown" className="text-meta text-ink-2">
            接缝 {digest.unwaived_observation_counts.seam} · 文风 {digest.unwaived_observation_counts.style} · 盲读{' '}
            {digest.unwaived_observation_counts.blind_reader}
          </p>
          {!isContinuous ? (
            <p className="text-meta text-ink-3">
              逐章精修模式仍会逐章确认语义审稿；切换到连续草稿模式后，保存只自动标记待结算，语义观察项在下方集中复核。
            </p>
          ) : null}
          <div>
            <Button
              size="xs"
              variant="secondary"
              disabled={running || digest.pending_settlement_chapter_count === 0}
              onClick={() => { void handleRunSettlements(); }}
            >
              {running ? '批量结算中…' : '一键补跑待结算章节'}
            </Button>
          </div>
        </div>
      ) : null}

      <p className="text-meta text-ink-3">
        连续草稿模式只改变审批呈现与汇总方式，技术门禁（版本冲突、空正文、落盘失败）保持不变；语义审稿与正典提案仍由作者决定。
      </p>
    </section>
  );
}
