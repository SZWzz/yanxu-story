import { useCallback, useEffect, useRef, useState } from 'react';

import {
  confirmChapterReviewRevision,
  fetchChapterReviewRevisionState,
  fetchLatestNarrativeReviewReport,
  runNarrativeRun,
  stageNarrativeDraftCandidate,
  type ChapterReviewRevisionRequest,
  type ChapterReviewRevisionState,
  type ChapterGoalResult,
  type LatestNarrativeReviewProjection,
  type LatestNarrativeReviewResult,
  type StoryReviewFinding,
} from '../../services/story';
import { Button } from '../../components/ui/Button';
import { InlineNotice } from '../../components/ui/InlineNotice';
import { StatusPill } from '../../components/ui/StatusPill';
import { DraftCandidateReview } from './DraftCandidateReview';
import { useDocumentsStore, type EvidenceSelection } from '../../state/documents';
import { emptyReviewDraft, reviewDraftKey, useReviewDrafts } from '../../state/reviewDrafts';
import { authorErrorDetail, findingSeverityLabel } from '../../lib/authorLabels';
import { cn } from '../../lib/utils';
import { readStorageString, removeStorageItem, writeStorageString } from '../../lib/storage';

type LoadState =
  | { key: string; state: 'loading' }
  | { key: string; state: 'ready'; projection: LatestNarrativeReviewProjection }
  | { key: string; state: 'failed'; message: string };

type FreshnessCheckState =
  | { key: string; state: 'idle' }
  | { key: string; state: 'checking' }
  | { key: string; state: 'failed'; message: string };

type RevisionLoadState =
  | { key: string; state: 'loading'; reportRunId: string }
  | { key: string; state: 'ready'; reportRunId: string; revision: ChapterReviewRevisionState }
  | { key: string; state: 'failed'; reportRunId: string; message: string };

type RevisionActionState =
  | { reportRunId: string; state: 'confirming' | 'executing' }
  | { reportRunId: string; state: 'unknown'; message: string }
  | { reportRunId: string; state: 'failed'; message: string };

type PendingRevisionRetry = { reportRunId: string; request: ChapterReviewRevisionRequest };

function sourceScope(
  projectId: string,
  chapterId: string,
  projection: LatestNarrativeReviewProjection,
): string {
  return `${projectId}\u0000${chapterId}\u0000${projection.run?.id ?? ''}\u0000${projection.source_path ?? ''}`;
}

function currentSourceRevisionSignal(path: string | null): string | null {
  if (!path) return null;
  const state = useDocumentsStore.getState();
  const document = state.openDocuments.find((item) => item.path === path);
  if (!document) return null;
  const remote = state.remoteVersions[document.documentId];
  return [
    document.documentId,
    document.baseFingerprint ?? 'unknown',
    remote?.fingerprint ?? '',
    document.dirty ? 'dirty' : 'clean',
  ].join('\u0000');
}

function openDocumentRevisionSignals(): Map<string, string> {
  const state = useDocumentsStore.getState();
  return new Map(state.openDocuments.map((document) => {
    const remote = state.remoteVersions[document.documentId];
    return [document.path, [
      document.documentId,
      document.baseFingerprint ?? 'unknown',
      remote?.fingerprint ?? '',
      document.dirty ? 'dirty' : 'clean',
    ].join('\u0000')];
  }));
}

const RUN_LABEL: Record<string, string> = {
  queued: '排队中', running: '审稿中', succeeded: '已生成结果', failed: '审稿失败',
  canceled: '已取消', expired: '已过期', unknown: '结果未知', outcome_unknown: '结果未知',
};

const REVISION_STATUS_LABEL: Record<string, string> = {
  queued: '修稿任务排队中',
  running: '正在生成修稿',
  succeeded: '生成完成，正在暂存修稿候选',
  failed: '修稿生成失败',
  canceled: '修稿已取消',
  stale: '修稿来源已过期',
  outcome_unknown: '修稿结果未知，需核对',
};

const GOAL_LABEL: Record<ChapterGoalResult['status'], string> = {
  completed: '已找到原文依据',
  unmet: '未完成',
  unknown: '无法判断',
};

/** A compact summary of values already present in the current report projection. */
function ReviewInsightSummary({
  goals,
  results,
  findingCount,
  selectedCount,
}: {
  goals: Array<{ id: string; text: string }>;
  results: ChapterGoalResult[];
  findingCount: number;
  selectedCount: number;
}) {
  const byGoal = new Map(results.map((result) => [result.goal_id, result.status]));
  const counts = { completed: 0, unmet: 0, unknown: 0, missing: 0 };
  for (const goal of goals) {
    const status = byGoal.get(goal.id);
    if (status) counts[status] += 1;
    else counts.missing += 1;
  }
  if (goals.length === 0 && findingCount === 0 && selectedCount === 0) return null;
  return (
    <div
      aria-label="审稿结果摘要"
      className="mt-2 flex flex-wrap items-center gap-2 rounded-control border border-line bg-inset p-2"
      data-testid="review-insight-summary"
      role="group"
    >
      <StatusPill tone="green">目标完成 {counts.completed}</StatusPill>
      <StatusPill tone="orange">待达成 {counts.unmet}</StatusPill>
      <StatusPill tone="neutral">未判断 {counts.unknown}</StatusPill>
      {counts.missing > 0 ? <StatusPill tone="neutral">暂无结果 {counts.missing}</StatusPill> : null}
      <StatusPill tone="accent">其他发现 {findingCount}</StatusPill>
      {selectedCount > 0 ? <StatusPill tone="neutral">已选修稿 {selectedCount}</StatusPill> : null}
    </div>
  );
}

function failureText(result: Exclude<LatestNarrativeReviewResult, { kind: 'ok' }>): string {
  if (result.kind === 'unauthorized') return '需要登录后才能读取审稿报告。';
  if (result.kind === 'not-found') return '章节不存在或已从当前项目移除。';
  if (result.kind === 'refused') return `读取审稿报告被拒绝：${result.message}`;
  return `读取审稿报告失败：${authorErrorDetail(result.detail)}`;
}

function outcomeTone(status: ChapterGoalResult['status'] | 'missing'): string {
  if (status === 'completed') return 'text-green';
  if (status === 'unmet') return 'text-orange';
  return 'text-ink-3';
}

function linkedReviewStorageKey(projectId: string, chapterId: string): string {
  return `storyide:chapter-review-revision:${encodeURIComponent(projectId)}:${encodeURIComponent(chapterId)}`;
}

function readLinkedReviewRunId(projectId: string, chapterId: string, fallback: string): string {
  return readStorageString(linkedReviewStorageKey(projectId, chapterId)) || fallback;
}

function rememberLinkedReviewRunId(projectId: string, chapterId: string, reportRunId: string): void {
  writeStorageString(linkedReviewStorageKey(projectId, chapterId), reportRunId);
}

function forgetLinkedReviewRunId(projectId: string, chapterId: string, reportRunId: string): void {
  const key = linkedReviewStorageKey(projectId, chapterId);
  if (readStorageString(key) === reportRunId) removeStorageItem(key);
}

function requestHash(value: string): string {
  let hash = 0x811c9dc5;
  for (let index = 0; index < value.length; index += 1) {
    hash ^= value.charCodeAt(index);
    hash = Math.imul(hash, 0x01000193);
  }
  return (hash >>> 0).toString(16).padStart(8, '0');
}

function idempotencyKeyFor(
  projectId: string,
  chapterId: string,
  reportRunId: string,
  request: Omit<ChapterReviewRevisionRequest, 'idempotency_key'>,
  forceNewAttempt = false,
): string {
  const signature = requestHash(JSON.stringify({
    report_fingerprint: request.report_fingerprint,
    selections: request.selections,
    author_instruction: request.author_instruction,
  }));
  const key = `${linkedReviewStorageKey(projectId, chapterId)}:${reportRunId}:${signature}`;
  try {
    if (forceNewAttempt) globalThis.localStorage?.removeItem(key);
    const stored = globalThis.localStorage?.getItem(key);
    if (stored) return stored;
    const random = globalThis.crypto?.randomUUID?.()
      ?? `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
    const generated = `chapter-review:${reportRunId}:${random}`;
    globalThis.localStorage?.setItem(key, generated);
    return generated;
  } catch {
    return `chapter-review:${reportRunId}:${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
  }
}

function revisionResultMessage(result: { kind: string; message?: string; detail?: string }): string {
  if (result.kind === 'unauthorized') return '需要登录后才能确认或读取修稿。';
  if (result.kind === 'not-found') return '审稿报告或修稿记录已不存在，请刷新报告。';
  if (result.kind === 'refused') return `暂时无法修稿：${result.message ?? '请刷新后重试。'}`;
  if (result.kind === 'unknown-outcome') return '修稿可能已开始，请先核对进度，再重试这次修稿。';
  return `修稿操作失败：${result.detail ?? '请刷新状态后重试。'}`;
}

function retryableStatus(status: string | undefined): boolean {
  return status === 'failed' || status === 'canceled' || status === 'stale';
}

/** One compact, chapter-scoped review card inside the existing task transcript. */
export function ChapterReviewBody({
  projectId,
  chapterId,
  refreshKey,
  as: Shell = 'div',
}: {
  projectId: string;
  chapterId: string;
  /** Changes when a task turn finishes; a button is also available for manual refresh. */
  refreshKey: string;
  /**
   * 外壳由入口决定（B07）：旧对话那一格仍是 `<li>`，蓝图面用 `<div>`。读报告那条路
   * （状态、取数、证据定位、候选 owner、修稿 CAS）只有这一份，两个面共用。
   */
  as?: 'li' | 'div';
}) {
  const [retry, setRetry] = useState(0);
  const requestKey = `${projectId}\u0000${chapterId}\u0000${refreshKey}\u0000${retry}`;
  const [loaded, setLoaded] = useState<LoadState>({ key: requestKey, state: 'loading' });
  const [freshnessCheck, setFreshnessCheck] = useState<FreshnessCheckState>({ key: requestKey, state: 'idle' });
  const [revisionLoad, setRevisionLoad] = useState<RevisionLoadState | null>(null);
  const [revisionAction, setRevisionAction] = useState<RevisionActionState | null>(null);
  const [candidateReviewId, setCandidateReviewId] = useState<string | null>(null);
  const requestKeyRef = useRef(requestKey);
  requestKeyRef.current = requestKey;
  const validatedSourceRef = useRef<{ scope: string; signal: string | null } | null>(null);
  const choiceActionEpoch = useRef(0);
  const revisionRequestEpoch = useRef(0);
  const candidateStageAttempts = useRef(new Set<string>());
  const revisionExecutionRequests = useRef(new Set<string>());
  const pendingRetry = useRef<PendingRevisionRetry | null>(null);

  const projection = loaded.key === requestKey && loaded.state === 'ready' ? loaded.projection : null;
  const sourcePath = projection?.source_path ?? null;
  const sourceSignal = useDocumentsStore((state) => {
    if (!sourcePath) return null;
    const document = state.openDocuments.find((item) => item.path === sourcePath);
    if (!document) return null;
    const remote = state.remoteVersions[document.documentId];
    return [
      document.documentId,
      document.baseFingerprint ?? 'unknown',
      remote?.fingerprint ?? '',
      document.dirty ? 'dirty' : 'clean',
    ].join('\u0000');
  });
  const sourceDirty = useDocumentsStore((state) => {
    if (!sourcePath) return false;
    return state.openDocuments.find((item) => item.path === sourcePath)?.dirty ?? false;
  });
  // 作者的选择与意见由 state/reviewDrafts owner 持有：服务端读取只更新报告本体。
  const reviewRunId = projection?.run?.id ?? '';
  const storedReviewDraft = useReviewDrafts(
    (state) => state.drafts[reviewDraftKey(projectId, chapterId, reviewRunId)] ?? null,
  );
  const runDraft = storedReviewDraft && storedReviewDraft.runId === reviewRunId
    ? storedReviewDraft
    : emptyReviewDraft(reviewRunId);
  const scope = projection ? sourceScope(projectId, chapterId, projection) : '';
  const validation = freshnessCheck.key === requestKey ? freshnessCheck : null;
  const sourceRevisionChanged = Boolean(
    sourcePath && sourceSignal && validatedSourceRef.current?.scope === scope
      && validatedSourceRef.current.signal !== sourceSignal,
  );

  const validateLatest = useCallback(async (
    expectedRunId: string,
    expectedSourcePath: string | null,
  ): Promise<LatestNarrativeReviewProjection | null> => {
    setFreshnessCheck({ key: requestKey, state: 'checking' });
    const checkedSignal = currentSourceRevisionSignal(expectedSourcePath);
    try {
      const result = await fetchLatestNarrativeReviewReport(projectId, chapterId);
      if (requestKeyRef.current !== requestKey) return null;
      if (result.kind !== 'ok') {
        setFreshnessCheck({ key: requestKey, state: 'failed', message: failureText(result) });
        return null;
      }

      const latest = result.projection;
      setLoaded({ key: requestKey, state: 'ready', projection: latest });
      validatedSourceRef.current = {
        scope: sourceScope(projectId, chapterId, latest),
        signal: latest.source_path === expectedSourcePath
          ? checkedSignal
          : currentSourceRevisionSignal(latest.source_path),
      };

      if (latest.run?.id !== expectedRunId) {
        setFreshnessCheck({
          key: requestKey,
          state: 'failed',
          message: '最近审稿结果已变化，请刷新并确认当前报告后再操作。',
        });
        return null;
      }

      const sourceChangedDuringCheck = currentSourceRevisionSignal(expectedSourcePath) !== checkedSignal;

      const latestIsFresh = latest.run.status === 'succeeded'
        && latest.goal_report?.freshness.state === 'fresh'
        && latest.source_path !== null;
      if (!latestIsFresh) {
        useReviewDrafts.getState().clearSelection(projectId, chapterId, expectedRunId);
      }
      setFreshnessCheck({ key: requestKey, state: 'idle' });
      return latestIsFresh && !sourceChangedDuringCheck ? latest : null;
    } catch {
      if (requestKeyRef.current === requestKey) {
        setFreshnessCheck({
          key: requestKey,
          state: 'failed',
          message: '无法重新核对章节版本；请刷新报告后重试。',
        });
      }
      return null;
    }
  }, [chapterId, projectId, requestKey]);

  const refreshRevisionState = useCallback(async (
    reportRunId: string,
    options: { quiet?: boolean } = {},
  ): Promise<ChapterReviewRevisionState | null> => {
    const epoch = ++revisionRequestEpoch.current;
    if (!options.quiet) setRevisionLoad({ key: requestKey, state: 'loading', reportRunId });
    try {
      const result = await fetchChapterReviewRevisionState(projectId, reportRunId);
      if (requestKeyRef.current !== requestKey || revisionRequestEpoch.current !== epoch) return null;
      if (result.kind === 'not-found' && reportRunId !== projection?.run?.id && projection?.run?.id) {
        forgetLinkedReviewRunId(projectId, chapterId, reportRunId);
        return refreshRevisionState(projection.run.id, options);
      }
      if (result.kind !== 'ok') {
        setRevisionLoad({
          key: requestKey,
          state: 'failed',
          reportRunId,
          message: revisionResultMessage(result),
        });
        return null;
      }

      if (result.state.revision_run && pendingRetry.current?.reportRunId === reportRunId) {
        pendingRetry.current = null;
        setRevisionAction((previous) => previous?.reportRunId === reportRunId ? null : previous);
      }
      setRevisionLoad({ key: requestKey, state: 'ready', reportRunId, revision: result.state });
      const run = result.state.revision_run;
      if (run?.status === 'succeeded' && !result.state.candidate && !candidateStageAttempts.current.has(run.id)) {
        candidateStageAttempts.current.add(run.id);
        const staged = await stageNarrativeDraftCandidate(projectId, run.id);
        if (requestKeyRef.current !== requestKey || revisionRequestEpoch.current !== epoch) return result.state;
        if (staged.kind === 'ok' || staged.kind === 'unknown-outcome') {
          const checked = await fetchChapterReviewRevisionState(projectId, reportRunId);
          if (requestKeyRef.current !== requestKey || revisionRequestEpoch.current !== epoch) return result.state;
          if (checked.kind === 'ok') {
            setRevisionLoad({ key: requestKey, state: 'ready', reportRunId, revision: checked.state });
            if (checked.state.candidate) setRevisionAction((previous) =>
              previous?.reportRunId === reportRunId ? null : previous,
            );
            else if (staged.kind === 'unknown-outcome') {
              setRevisionAction({
                reportRunId,
                state: 'unknown',
                message: '还不确定候选稿是否已保存。请刷新修稿状态后核对。',
              });
            }
            return checked.state;
          }
        }
        setRevisionAction({ reportRunId, state: 'failed', message: revisionResultMessage(staged) });
      }
      return result.state;
    } catch {
      if (requestKeyRef.current === requestKey && revisionRequestEpoch.current === epoch) {
        setRevisionLoad({
          key: requestKey,
          state: 'failed',
          reportRunId,
          message: '读取修稿状态时连接中断；刷新状态后重试。',
        });
      }
      return null;
    }
  }, [chapterId, projectId, projection?.run?.id, requestKey]);

  const executeRevisionRun = useCallback(async (
    reportRunId: string,
    revisionRunId: string,
  ): Promise<ChapterReviewRevisionState | null> => {
    if (revisionExecutionRequests.current.has(revisionRunId)) return null;
    revisionExecutionRequests.current.add(revisionRunId);
    setRevisionAction({ reportRunId, state: 'executing' });
    try {
      const execution = await runNarrativeRun(projectId, revisionRunId);
      const recovered = await refreshRevisionState(reportRunId, { quiet: true });
      if (!recovered?.revision_run) {
        if (execution.kind !== 'ok') {
          setRevisionAction({
            reportRunId,
            state: 'unknown',
            message: '修稿要求已确认，暂时无法核对进度。请刷新状态后重试。',
          });
        }
        return recovered;
      }
      if (recovered.revision_run.status === 'queued' && execution.kind !== 'ok') {
        setRevisionAction({
          reportRunId,
          state: 'unknown',
          message: '修稿要求已确认，修稿尚未开始。刷新后会再试一次。',
        });
      } else {
        setRevisionAction((previous) => previous?.reportRunId === reportRunId ? null : previous);
      }
      return recovered;
    } catch {
      const recovered = await refreshRevisionState(reportRunId, { quiet: true });
      if (recovered?.revision_run?.status === 'queued') {
        setRevisionAction({
          reportRunId,
          state: 'unknown',
          message: '修稿要求已确认，但连接中断了。刷新后会先核对进度，再重试这次修稿。',
        });
      }
      return recovered;
    } finally {
      revisionExecutionRequests.current.delete(revisionRunId);
    }
  }, [projectId, refreshRevisionState]);

  const refreshAndRunQueuedRevision = useCallback(async (
    reportRunId: string,
    options: { quiet?: boolean } = {},
  ): Promise<ChapterReviewRevisionState | null> => {
    const state = await refreshRevisionState(reportRunId, options);
    if (state?.revision_run?.status === 'queued') {
      return executeRevisionRun(state.report_run_id, state.revision_run.id);
    }
    return state;
  }, [executeRevisionRun, refreshRevisionState]);

  useEffect(() => {
    let current = true;
    setLoaded({ key: requestKey, state: 'loading' });
    setFreshnessCheck({ key: requestKey, state: 'idle' });
    const sourceSignalsAtStart = openDocumentRevisionSignals();
    void fetchLatestNarrativeReviewReport(projectId, chapterId).then((result) => {
      if (!current) return;
      if (result.kind === 'ok') {
        const sourcePath = result.projection.source_path;
        validatedSourceRef.current = {
          scope: sourceScope(projectId, chapterId, result.projection),
          signal: sourcePath ? sourceSignalsAtStart.get(sourcePath) ?? null : null,
        };
        setLoaded({ key: requestKey, state: 'ready', projection: result.projection });
      } else {
        setLoaded({ key: requestKey, state: 'failed', message: failureText(result) });
      }
    }).catch(() => {
      if (current) setLoaded({ key: requestKey, state: 'failed', message: '读取审稿报告时连接中断。' });
    });
    return () => { current = false; };
  }, [projectId, chapterId, requestKey]);

  const reportRunId = projection?.run?.id;
  useEffect(() => {
    if (!reportRunId) return;
    const linkedRunId = readLinkedReviewRunId(projectId, chapterId, reportRunId);
    void refreshAndRunQueuedRevision(linkedRunId);
    return () => { revisionRequestEpoch.current += 1; };
  }, [chapterId, projectId, reportRunId, requestKey, refreshAndRunQueuedRevision]);

  useEffect(() => {
    if (!revisionLoad || revisionLoad.key !== requestKey || revisionLoad.state !== 'ready') return;
    const status = revisionLoad.revision.revision_run?.status;
    if (status !== 'queued' && status !== 'running') return;
    const timer = window.setTimeout(() => {
      void refreshAndRunQueuedRevision(revisionLoad.reportRunId, { quiet: true });
    }, 2_000);
    return () => window.clearTimeout(timer);
  }, [revisionLoad, requestKey, refreshAndRunQueuedRevision]);

  useEffect(() => {
    if (!reportRunId || !sourcePath || sourceSignal === null || !sourceRevisionChanged) return;
    if (validation?.state === 'checking' || validation?.state === 'failed') return;
    void validateLatest(reportRunId, sourcePath);
  }, [reportRunId, sourcePath, sourceSignal, sourceRevisionChanged, validation?.state, validateLatest]);

  if (loaded.key !== requestKey || loaded.state === 'loading') {
    return <Shell className="rounded-control border border-line bg-surface px-3 py-2 text-ui text-ink-3" role="status">读取本章最近审稿…</Shell>;
  }
  if (loaded.state === 'failed') {
    return (
      <Shell data-testid="chapter-review-report">
        <InlineNotice
          tone="error"
          role="alert"
          actions={
            <Button size="xs" variant="secondary" onClick={() => setRetry((value) => value + 1)}>
              重新读取审稿
            </Button>
          }
        >
          {loaded.message}
        </InlineNotice>
      </Shell>
    );
  }

  if (!projection || !projection.run) return null;

  const report = projection.goal_report;
  const fresh = report?.freshness.state === 'fresh';
  const checkingFreshness = validation?.state === 'checking';
  const freshnessError = validation?.state === 'failed' ? validation.message : null;
  const canUseReview = projection.run.status === 'succeeded' && fresh
    && !checkingFreshness && !freshnessError && !sourceRevisionChanged && !sourceDirty;
  const canSelectGoals = canUseReview && report?.goal_state === 'configured';
  const selectedCount = Object.values(runDraft.items).filter((item) => item.included).length;
  const currentRevisionLoad = revisionLoad?.key === requestKey ? revisionLoad : null;
  const currentRevision = currentRevisionLoad?.state === 'ready' ? currentRevisionLoad.revision : null;
  const revisionRun = currentRevision?.revision_run ?? null;
  const currentReportRevision = currentRevisionLoad?.reportRunId === projection.run.id;
  const activeRevision = Boolean(
    revisionRun && (
      ['queued', 'running', 'outcome_unknown'].includes(revisionRun.status)
      || (currentReportRevision && revisionRun.status === 'succeeded')
    ),
  );
  const currentAction = revisionAction?.reportRunId === projection.run.id ? revisionAction : null;
  const retryRequest = pendingRetry.current?.reportRunId === projection.run.id ? pendingRetry.current : null;
  const revisionBusy = currentAction?.state === 'confirming' || currentAction?.state === 'executing';
  const canConfirmRevision = canUseReview && selectedCount > 0 && selectedCount <= 32
    && Boolean(projection.report_fingerprint) && currentRevisionLoad?.state === 'ready'
    && !activeRevision && !revisionBusy;
  const resultsById = new Map(report?.results.map((result) => [result.goal_id, result]) ?? []);
  const hasChoices = Boolean((report?.goals.length ?? 0) || projection.findings.length);

  const updateItem = (key: string, change: { included?: boolean; note?: string }) => {
    useReviewDrafts.getState().updateItem(projectId, chapterId, projection.run!.id, key, change);
  };

  const changeChoice = async (key: string, included: boolean) => {
    if (!included) {
      updateItem(key, { included: false });
      return;
    }
    const actionEpoch = choiceActionEpoch.current;
    const latest = await validateLatest(projection.run!.id, projection.source_path);
    if (latest?.run?.id === projection.run!.id && actionEpoch === choiceActionEpoch.current) {
      updateItem(key, { included: true });
    }
  };

  const openEvidence = async (evidence: EvidenceSelection & { revision_id: string }) => {
    // B11：报告的送审来源是候选时，证据属于**候选**（offset 是对候选成立的），
    // 所以要打开候选 owner 定位，而不是打开当前 Markdown。
    const candidateSourceId = projection.source_kind === 'candidate_review'
      ? projection.source_id ?? null
      : null;
    const latest = await validateLatest(projection.run!.id, projection.source_path);
    if (latest?.run?.id !== projection.run!.id) return;
    if (candidateSourceId) {
      setCandidateReviewId(candidateSourceId);
      return;
    }
    if (!latest.source_path) return;
    const latestReport = latest.goal_report;
    if (!latestReport || latestReport.chapter_revision_id !== evidence.revision_id) {
      setFreshnessCheck({
        key: requestKey,
        state: 'failed',
        message: '引用的原文和最新报告对应不同版本，请刷新报告后再打开原文。',
      });
      return;
    }
    useDocumentsStore.getState().requestOpenPath(latest.source_path, {
      start: evidence.start,
      end: evidence.end,
      quote: evidence.quote,
      expectedFingerprint: latestReport.body_hash,
    });
  };

  const clearSelection = () => {
    choiceActionEpoch.current += 1;
    useReviewDrafts.getState().clearSelection(projectId, chapterId, projection.run!.id);
  };

  const submitConfirmedRequest = async (
    reportRunId: string,
    request: ChapterReviewRevisionRequest,
  ) => {
    setRevisionAction({ reportRunId, state: 'confirming' });
    rememberLinkedReviewRunId(projectId, chapterId, reportRunId);
    try {
      const result = await confirmChapterReviewRevision(projectId, reportRunId, request);
      if (result.kind === 'ok') {
        pendingRetry.current = null;
        await executeRevisionRun(reportRunId, result.run.id);
        return;
      }
      if (result.kind === 'unknown-outcome') {
        pendingRetry.current = { reportRunId, request };
        setRevisionAction({ reportRunId, state: 'unknown', message: revisionResultMessage(result) });
        const recovered = await refreshAndRunQueuedRevision(reportRunId);
        if (recovered?.revision_run) {
          pendingRetry.current = null;
          setRevisionAction(null);
        }
        return;
      }
      setRevisionAction({ reportRunId, state: 'failed', message: revisionResultMessage(result) });
    } catch {
      pendingRetry.current = { reportRunId, request };
      setRevisionAction({
        reportRunId,
        state: 'unknown',
        message: '确认时连接中断，暂时无法确定修稿是否开始。请先核对进度，重试时会继续处理同一次修稿。',
      });
    }
  };

  const confirmRevision = async () => {
    if (!canConfirmRevision || !report || !projection.report_fingerprint) return;
    const expectedRunId = projection.run!.id;
    const latest = await validateLatest(expectedRunId, projection.source_path);
    if (!latest || latest.report_fingerprint !== projection.report_fingerprint) {
      setRevisionAction({
        reportRunId: expectedRunId,
        state: 'failed',
        message: '审稿报告已变化或无法核验；刷新后重新选择修稿项。',
      });
      return;
    }
    const selections = Object.entries(runDraft.items)
      .filter(([, item]) => item.included)
      .map(([key, item]) => ({ key, note: item.note }))
      .sort((left, right) => left.key.localeCompare(right.key));
    if (selections.length === 0 || selections.length > 32) return;
    const requestWithoutKey = {
      report_fingerprint: latest.report_fingerprint,
      selections,
      author_instruction: runDraft.instructions,
    };
    const retryableTerminal = currentReportRevision && revisionRun
      && ['failed', 'canceled', 'stale'].includes(revisionRun.status);
    const request: ChapterReviewRevisionRequest = {
      ...requestWithoutKey,
      idempotency_key: idempotencyKeyFor(
        projectId, chapterId, expectedRunId, requestWithoutKey, Boolean(retryableTerminal),
      ),
    };
    await submitConfirmedRequest(expectedRunId, request);
  };

  const retryUnknownConfirmation = async () => {
    const pending = retryRequest;
    if (!pending || revisionBusy) return;
    const recovered = await refreshAndRunQueuedRevision(pending.reportRunId);
    if (!recovered) return;
    if (recovered.revision_run) {
      pendingRetry.current = null;
      setRevisionAction(null);
      return;
    }
    await submitConfirmedRequest(pending.reportRunId, pending.request);
  };

  const openDraftCandidate = (candidateId: string) => setCandidateReviewId(candidateId);

  return (
    <Shell
      className="min-w-0 rounded-card border border-line bg-surface px-4 py-3"
      data-testid="chapter-review-report"
      data-review-run={projection.run.id}
    >
      <header className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <h3 className="text-ui font-semibold text-ink">本章最近审稿</h3>
        <span className={cn('text-ui', runTone(projection.run.status))} role="status">
          {RUN_LABEL[projection.run.status] ?? '审稿状态未知'}
        </span>
        <span className="text-ui text-ink-3">{projection.chapter.title}</span>
        <Button className="ml-auto min-h-11" size="sm" variant="quiet" onClick={() => setRetry((value) => value + 1)}>
          刷新
        </Button>
      </header>

      <p className="mt-1 text-ui text-ink-3">
        {report ? '审稿意见待作者核对。请勾选你希望修改的内容。' : '本次审稿缺少章节目标报告，暂时无法核对目标或生成修稿。'}
        {projection.run.error_code ? <span className="ml-1 font-mono">（{projection.run.error_code}）</span> : null}
      </p>

      {freshnessError ? <InlineNotice tone="error" role="alert" compact className="mt-2">{freshnessError}</InlineNotice> : null}
      {sourceDirty ? (
        <InlineNotice tone="warning" role="status" compact className="mt-2">
          当前章节有未保存修改；保存后会重新核对报告。
        </InlineNotice>
      ) : null}
      {sourceRevisionChanged ? (
        <InlineNotice tone="warning" role="status" compact className="mt-2">
          章节版本已变化，正在重新核对报告。
        </InlineNotice>
      ) : null}

      {report?.freshness.state === 'stale' ? (
        <InlineNotice tone="warning" role="status" compact className="mt-2">
          章节版本已变化。可以继续查看旧报告。请重新审稿后，再定位原文或选择修改内容。
        </InlineNotice>
      ) : null}

      {report?.goal_state === 'unconfigured' || report?.state === 'unconfigured' ? (
        <p className="mt-2 text-ui text-ink-2">本章没有配置目标，模型没有补写目标。</p>
      ) : null}

      <ReviewInsightSummary
        goals={report?.goals ?? []}
        results={report?.results ?? []}
        findingCount={projection.findings.length}
        selectedCount={selectedCount}
      />

      {report?.goals.length ? (
        <section className="mt-2" aria-label="章节目标判断">
          <h4 className="mb-1 text-meta font-medium uppercase tracking-wide text-ink-3">目标与原文依据</h4>
          <ul className="space-y-2">
            {report.goals.map((goal) => {
              const result = resultsById.get(goal.id);
              const status = result?.status ?? 'missing';
              const choiceKey = `goal:${goal.id}`;
              const choice = runDraft.items[choiceKey] ?? { included: false, note: '' };
              return (
                <li key={goal.id} className="min-w-0 rounded-control bg-inset px-2.5 py-2">
                  <div className="flex min-w-0 flex-wrap items-start gap-x-2 gap-y-1">
                    <p className="min-w-0 flex-1 text-ui leading-6 text-ink">{goal.text}</p>
                    <span className={cn('shrink-0 text-ui', outcomeTone(status))}>
                      {status === 'missing' ? '暂无判断' : GOAL_LABEL[status]}
                    </span>
                  </div>
                  <p className="mt-1 text-ui leading-5 text-ink-2">
                    {result?.reason ?? '这项目标暂无审稿结论。'}
                  </p>
                  {result?.evidence.map((evidence, index) => (
                    <EvidenceLine
                      key={`${evidence.revision_id}:${evidence.start}:${index}`}
                      evidence={evidence}
                      canNavigate={canUseReview && projection.source_path !== null}
                      onOpen={() => { void openEvidence(evidence); }}
                    />
                  ))}
                  <label className="mt-2 flex min-h-11 cursor-pointer items-center gap-2 text-ui text-ink-2">
                    <input
                      type="checkbox"
                      className="size-4 accent-accent"
                      aria-label={`纳入修稿：${goal.text}`}
                      checked={choice.included}
                      disabled={!canSelectGoals || activeRevision || !result}
                      onChange={(event) => { void changeChoice(choiceKey, event.currentTarget.checked); }}
                    />
                    纳入修稿
                  </label>
                  {choice.included ? (
                    <textarea
                      aria-label={`${goal.text}的改写意见`}
                      className="mt-1 min-h-11 w-full resize-y rounded-control border border-line bg-surface px-3 py-2 text-ui leading-6 text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
                      rows={2}
                      maxLength={20_000}
                      value={choice.note}
                      disabled={!canSelectGoals || activeRevision}
                      onChange={(event) => updateItem(choiceKey, { note: event.currentTarget.value })}
                    />
                  ) : null}
                </li>
              );
            })}
          </ul>
        </section>
      ) : null}

      {projection.findings.length ? (
        <section className="mt-2" aria-label="审稿发现">
          <h4 className="mb-1 text-meta font-medium uppercase tracking-wide text-ink-3">其他发现</h4>
          <ul className="space-y-2">
            {projection.findings.map((finding, index) => (
              <FindingRow
                key={`${finding.rule_id}:${index}`}
                finding={finding}
                choice={runDraft.items[`finding:${index}:${finding.rule_id}`] ?? { included: false, note: '' }}
                enabled={canUseReview && !activeRevision}
                onChange={(change) => {
                  if (change.included === true) void changeChoice(`finding:${index}:${finding.rule_id}`, true);
                  else updateItem(`finding:${index}:${finding.rule_id}`, change);
                }}
              />
            ))}
          </ul>
        </section>
      ) : null}

      {projection.run.status === 'succeeded' ? (
        <div className="mt-2 border-t border-line pt-2">
          {hasChoices ? (
            <div className="flex flex-wrap items-center gap-2">
              <p className="text-ui text-ink-2" role="status">已选 {selectedCount} 项</p>
              <Button size="sm" variant="quiet" disabled={selectedCount === 0 || activeRevision} onClick={clearSelection}>
                清空修稿选择
              </Button>
            </div>
          ) : null}
          <label className="mt-2 block text-ui font-medium text-ink-2" htmlFor={`review-instructions-${projection.run.id}`}>
            修稿时补充要求
          </label>
          <textarea
            id={`review-instructions-${projection.run.id}`}
            aria-label="修稿时补充要求"
            className="mt-1 min-h-11 w-full resize-y rounded-control border border-line bg-inset px-3 py-2 text-ui leading-6 text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
            rows={2}
            maxLength={20_000}
            value={runDraft.instructions}
            disabled={!canUseReview || activeRevision}
            onChange={(event) => {
              const instructions = event.currentTarget.value;
              useReviewDrafts.getState().setInstructions(projectId, chapterId, projection.run!.id, instructions);
            }}
          />
          <p className="mt-1 text-meta text-ink-3">你的选择和意见会保存在本机，刷新或收起都不会丢失。确认后可随时刷新查看修稿进度。</p>
          <section className="mt-3 rounded-control border border-line bg-surface p-2.5" aria-label="修稿生成状态">
            {currentRevisionLoad?.state === 'loading' ? (
              <p className="text-ui text-ink-3" role="status">读取已确认修稿状态…</p>
            ) : null}
            {currentRevisionLoad?.state === 'failed' ? (
              <p className="text-ui text-red" role="alert">{currentRevisionLoad.message}</p>
            ) : null}
            {revisionRun ? (
              <div className="mb-2">
                <p className="text-ui font-medium text-ink" role="status">
                  {revisionRun.status === 'succeeded' && currentRevision?.candidate
                    ? '修稿候选已暂存'
                    : REVISION_STATUS_LABEL[revisionRun.status] ?? `修稿状态：${revisionRun.status}`}
                </p>
                {currentRevisionLoad?.reportRunId !== projection.run.id ? (
                  <p className="mt-1 text-meta text-ink-3">此修稿来自之前的审稿报告，刷新后仍按原报告恢复。</p>
                ) : null}
                {revisionRun.error_code ? (
                  <p className="mt-1 font-mono text-meta text-red" role="alert">{revisionRun.error_code}</p>
                ) : null}
                {currentRevision?.candidate ? (
                  <div className="mt-2 flex flex-wrap items-center gap-2">
                    <span className="text-ui text-ink-2">候选基于章节版本 {currentRevision.candidate.source_review.chapter_revision_id}</span>
                    <Button
                      size="sm"
                      variant="quiet"
                      onClick={() => openDraftCandidate(currentRevision.candidate!.id)}
                    >
                      打开修稿候选
                    </Button>
                  </div>
                ) : null}
              </div>
            ) : null}
            {currentAction?.state === 'confirming' ? (
              <p className="mb-2 text-ui text-ink-3" role="status">正在保存你的选择，安排修稿…</p>
            ) : null}
            {currentAction?.state === 'executing' ? (
              <p className="mb-2 text-ui text-ink-3" role="status">已保存你的选择，正在开始修稿…</p>
            ) : null}
            {currentAction && 'message' in currentAction ? (
              <p className="mb-2 text-ui text-red" role={currentAction.state === 'unknown' ? 'status' : 'alert'}>
                {currentAction.message}
              </p>
            ) : null}
            <div className="flex flex-wrap items-center gap-2">
              <Button
                size="sm"
                variant="quiet"
                disabled={!canConfirmRevision}
                onClick={() => { void confirmRevision(); }}
              >
                {revisionBusy
                  ? currentAction?.state === 'executing' ? '正在启动…' : '正在确认…'
                  : retryableStatus(revisionRun?.status) ? '重新确认并生成修稿' : '确认并生成修稿'}
              </Button>
              <Button
                size="sm"
                variant="quiet"
                disabled={!currentRevisionLoad || currentRevisionLoad.state === 'loading'}
                onClick={() => {
                  void refreshAndRunQueuedRevision(currentRevisionLoad?.reportRunId ?? projection.run!.id);
                }}
              >
                刷新修稿状态
              </Button>
              {retryRequest && currentAction?.state === 'unknown' ? (
                <Button size="sm" variant="quiet" disabled={revisionBusy} onClick={() => { void retryUnknownConfirmation(); }}>
                  核对后重试
                </Button>
              ) : null}
            </div>
            {candidateReviewId ? (
              <DraftCandidateReview
                projectId={projectId}
                chapterId={chapterId}
                candidateId={candidateReviewId}
                onClose={() => setCandidateReviewId(null)}
              />
            ) : null}
          </section>
        </div>
      ) : null}
    </Shell>
  );
}

/**
 * 旧对话那一格的入口：外壳留在原地（`<li>`），读的主体与蓝图面共用同一个 body。
 * 抽 body 而不是复制一份，是因为「读哪份报告、证据属于谁、候选谁来开、修稿怎么 CAS」
 * 只许有一套说法。
 */
export function ChapterReviewReport(props: {
  projectId: string;
  chapterId: string;
  refreshKey: string;
}) {
  return <ChapterReviewBody {...props} as="li" />;
}

function EvidenceLine({
  evidence,
  canNavigate,
  onOpen,
}: {
  evidence: EvidenceSelection & { revision_id: string };
  canNavigate: boolean;
  onOpen: () => void;
}) {
  return (
    <div className="mt-1 flex min-w-0 flex-wrap items-start gap-2 border-l-2 border-line-strong pl-2.5 text-ui leading-5 text-ink-2">
      <blockquote className="min-w-0 flex-1 break-words">“{evidence.quote}”</blockquote>
      <Button
        className="min-h-11 shrink-0"
        size="sm"
        variant="quiet"
        disabled={!canNavigate}
        aria-label="查看原文"
        title={canNavigate ? '打开审稿时的版本，查看这段原文' : '当前版本找不到这段原文'}
        onClick={onOpen}
      >
        查看原文
      </Button>
    </div>
  );
}

function FindingRow({
  finding,
  choice,
  enabled,
  onChange,
}: {
  finding: StoryReviewFinding;
  choice: { included: boolean; note: string };
  enabled: boolean;
  onChange: (change: { included?: boolean; note?: string }) => void;
}) {
  const source = finding.source as Record<string, unknown> | undefined;
  const paragraphIndex = typeof source?.paragraph_index === 'number' ? source.paragraph_index : null;
  const excerpt = typeof source?.excerpt === 'string' ? source.excerpt : '';
  const suggestedReplacement = typeof source?.suggested_replacement === 'string' ? source.suggested_replacement : '';
  const severityTone = finding.severity === 'error'
    ? 'text-red'
    : finding.severity === 'warning'
      ? 'text-orange'
      : 'text-ink-3';

  return (
    <li className="rounded-control border border-line bg-inset px-2.5 py-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="min-w-0 flex-1 text-ui leading-6 text-ink">{finding.message}</p>
        <span className={cn('shrink-0 font-mono text-meta font-medium', severityTone)}>
          {findingSeverityLabel(finding.severity)}
        </span>
      </div>
      {excerpt ? (
        <p className="mt-1 border-l-2 border-line-strong pl-2 text-meta text-ink-2">
          {paragraphIndex ? `第 ${paragraphIndex} 段：` : ''}“{excerpt}”
          {suggestedReplacement ? `（建议替换：${suggestedReplacement}）` : ''}
        </p>
      ) : null}
      <label className="mt-1 flex min-h-11 cursor-pointer items-center gap-2 text-ui text-ink-2">
        <input
          type="checkbox"
          className="size-4 accent-accent"
          aria-label={`纳入修稿：${finding.message}`}
          checked={choice.included}
          disabled={!enabled}
          onChange={(event) => onChange({ included: event.currentTarget.checked })}
        />
        纳入修稿
      </label>
      {choice.included ? (
        <textarea
          aria-label={`${finding.message}的改写意见`}
          className="mt-1 min-h-11 w-full resize-y rounded-control border border-line bg-surface px-3 py-2 text-ui leading-6 text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
          rows={2}
          maxLength={20_000}
          value={choice.note}
          disabled={!enabled}
          onChange={(event) => onChange({ note: event.currentTarget.value })}
        />
      ) : null}
    </li>
  );
}

function runTone(status: string): string {
  if (status === 'succeeded') return 'text-green';
  if (status === 'failed' || status === 'canceled' || status === 'outcome_unknown' || status === 'unknown') return 'text-red';
  return 'text-orange';
}
