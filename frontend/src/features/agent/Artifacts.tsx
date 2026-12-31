import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { PageEdit } from 'iconoir-react';

import { Button } from '../../components/ui/Button';
import { writtenChapterId } from '../../state/chapterWrite';
import { useChapterReadVersions } from '../../state/chapterReadVersions';
import { notifyChapterWorkflow } from '../../state/chapterWorkflowChanges';
import { ChapterNext } from '../chapters/ChapterNext';
import { usePlotNavigation } from '../plotNavigation';
import {
  artifactKindLabel,
  artifactsForTurn,
  PLACEMENT_LABEL,
  useArtifactsStore,
  type PreviewEntry,
  type TargetRead,
} from '../../state/artifacts';
import { textStats } from '../../domain/markdown';
import { applyUnavailable, lineDiff } from '../../domain/diff';
import { useDraftReviewStore } from '../../state/draftReview';
import { DraftDiffLines } from './DraftDiffLines';
import { TranscriptAction } from './TranscriptAction';
import {
  continueRecoveryCandidate,
  fetchProjectArtifact,
  fetchProjectArtifactPage,
  stageArtifactDraft,
  type AgentArtifactRow,
} from '../../services/agent';
import type { AgentAttemptView } from '../../domain/agentStream';
import { cn } from '../../lib/utils';
import { isPlotDraft } from './plotDraftFocus';
import { isDraftArtifact } from './draftTarget';
import { DraftCandidateReview } from './DraftCandidateReview';

const AppliedDraftDiff = lazy(() => import('./AppliedDraftDiff').then(module => ({ default: module.AppliedDraftDiff })));

/**
 * What the Agent produced for this turn, as an object the author can read, revise,
 * compare against its target and apply (T15 + T16).
 *
 * Drafts open their server preview in the dock on request. Only that preview
 * offers confirmation, passing versions and the author's decision without sending text.
 */
export function ArtifactList({
  projectId,
  sessionId,
  turnId,
  attempts = [],
  onOpenCandidate,
}: {
  projectId: string;
  sessionId: string;
  turnId: string;
  attempts?: AgentAttemptView[];
  /** 打开某一份修稿候选（候选 id 由服务端 manifest 给出，绝不拿成果 id 顶）。 */
  onOpenCandidate?: (candidateId: string) => void;
}) {
  // The selector must return the stored array itself: filtering inside it would hand
  // zustand a new array on every snapshot and React re-renders forever.
  const rows = useArtifactsStore((state) => state.rows);
  // Older sessions may still contain the former generic-answer artifact. The answer
  // itself is already in the transcript; keep only reviewable deliverables here.
  const mine = useMemo(
    () => artifactsForTurn(rows, turnId).filter((row) =>
      row.project_id === projectId && row.session_id === sessionId && row.kind !== 'assistant_answer'),
    [rows, turnId, projectId, sessionId],
  );
  if (mine.length === 0) return null;
  return (
    <ul className="flex flex-col gap-2" aria-label="本轮成果">
      {mine.map((row) => isDraftArtifact(row) ? (
        <DraftTrigger key={row.artifact_id} row={row} onOpenCandidate={onOpenCandidate} />
      ) : (
        <ArtifactCard
          key={row.incomplete ? row.artifact_id : row.artifact_id + ':' + row.artifact_version}
          projectId={projectId}
          sessionId={sessionId}
          row={row}
          attempts={attempts}
          onOpenCandidate={onOpenCandidate}
        />
      ))}
    </ul>
  );
}

const STATUS_LABEL: Record<AgentArtifactRow['status'], string> = {
  staged: '待审阅',
  superseded: '已被新版取代',
  applied: '已应用',
  discarded: '已丢弃',
};

function DraftTrigger({ row, onOpenCandidate }: {
  row: AgentArtifactRow;
  onOpenCandidate?: (candidateId: string) => void;
}) {
  const { project_id: projectId, session_id: sessionId, turn_id: turnId, artifact_id: artifactId } = row;
  const readOnly = row.status === 'staged' && !row.target_document_id;
  const current = useDraftReviewStore(({ active, selected }) => active && selected?.projectId === projectId &&
    selected.sessionId === sessionId && selected.turnId === turnId && selected.artifactId === artifactId);
  const path = useArtifactsStore(state => state.targets[artifactId]?.path);
  const status = useArtifactsStore(state => {
    if (row.status !== 'staged') return STATUS_LABEL[row.status];
    const review = state.reviews[artifactId];
    if (review?.version === row.artifact_version && review.appliedCandidate) return '修稿已写入';
    if (state.applying === artifactId) return '写入中';
    if (state.pendingApply[artifactId]) return '写入待核对';
    const preview = state.previews[artifactId];
    return preview?.kind === 'refused' && preview.status === 'stale' ? '原稿已变化' : STATUS_LABEL.staged;
  });
  const file = row.applied_result?.path || path ||
    (typeof row.source_manifest.path === 'string' ? row.source_manifest.path : '');
  const fileName = file.split('/').pop() ?? '';
  const name = /^\d+\.md$/i.test(fileName) ? fileName : fileName.replace(/\.md$/i, '');
  return (
    <li className="min-w-0">
      <TranscriptAction
        data-testid="draft-review-trigger"
        data-artifact={artifactId}
        icon={<PageEdit className="size-4 shrink-0" aria-hidden />}
        id={isPlotDraft(row) ? 'plot-draft-' + artifactId : undefined}
        title={readOnly ? '在右栏阅读草稿' : '在右栏查看正文对照'}
        current={current}
        action={readOnly ? '查看草稿' : name ? '查看对照' : '查看正文对照'}
        name={name}
        status={readOnly ? '仅供阅读' : status}
        tone={status === '原稿已变化' || status === '写入待核对' ? 'warning' : undefined}
        onClick={() => useDraftReviewStore.getState().openDraft({ projectId, sessionId, turnId, artifactId, onOpenCandidate })}
      />
    </li>
  );
}

const ATTEMPT_STATUS_LABEL: Record<string, string> = {
  queued: '排队中', running: '执行中', waiting_user: '等待确认', succeeded: '已完成',
  failed: '失败', canceled: '已取消', expired: '已过期', outcome_unknown: '结果未知',
  resolved: '已交接', reconciled: '已核对',
};

const RECOVERY_FAILURE_LABEL: Record<string, string> = {
  provider_failed: '模型服务中断',
  provider_timeout: '模型服务超时',
  provider_unavailable: '模型服务不可用',
  canceled: '作者取消',
  service_restarted: '应用服务已重启',
  lease_expired: '任务超过时限',
  usage_limit_exceeded: '用量达到上限',
};

export function ArtifactCard({
  projectId,
  sessionId,
  row,
  attempts,
  onOpenCandidate,
  docked = false,
}: {
  projectId: string;
  sessionId: string;
  row: AgentArtifactRow;
  attempts: AgentAttemptView[];
  onOpenCandidate?: (candidateId: string) => void;
  docked?: boolean;
}) {
  const body = useArtifactsStore((state) => state.bodies[row.artifact_id]);
  const target = useArtifactsStore((state) => state.targets[row.artifact_id]);
  const preview = useArtifactsStore((state) => state.previews[row.artifact_id]);
  const notice = useArtifactsStore((state) => state.notice);
  const loadingBody = useArtifactsStore((state) => state.loadingBody === row.artifact_id);
  const loadingTarget = useArtifactsStore((state) => state.loadingTarget === row.artifact_id);
  const previewing = useArtifactsStore((state) => state.previewing === row.artifact_id);
  const applying = useArtifactsStore((state) => state.applying === row.artifact_id);
  const pending = useArtifactsStore((state) => !!state.pendingApply[row.artifact_id]);
  const chapterVersion = useChapterReadVersions(state => row.target_chapter_id
    ? state.epochFor({ projectId, chapterId: row.target_chapter_id }) : 0);
  const checkedVersion = useRef(chapterVersion);
  const openBody = useArtifactsStore((state) => state.openBody);
  const recordRecoveryContinuation = useArtifactsStore((state) => state.recordRecoveryContinuation);
  const compare = useArtifactsStore((state) => state.compare);
  const revise = useArtifactsStore((state) => state.revise);
  const review = useArtifactsStore(state => {
    const entry = state.reviews[row.artifact_id];
    return entry?.version === row.artifact_version && row.status === 'staged' ? entry : undefined;
  });
  const updateReview = useArtifactsStore(state => state.updateReview);
  const markCandidateApplied = useCallback((appliedCandidate: string) => {
    updateReview(row, { appliedCandidate });
  }, [row, updateReview]);
  const editedText = review?.editedText;
  const [editing, setEditing] = useState(editedText !== undefined);
  const [saving, setSaving] = useState(false);
  const [more, setMore] = useState(false);
  const [copyOutcome, setCopyOutcome] = useState<'copied' | 'failed' | null>(null);
  const [continuing, setContinuing] = useState(false);
  const [continuationNotice, setContinuationNotice] = useState<string | null>(null);
  const [continuationComplete, setContinuationComplete] = useState(false);
  const [comparing, setComparing] = useState(docked && !!row.target_document_id && row.applicable);
  const firstComparison = useRef(docked && comparing);
  // The parent is keyed by artifact version. Keep a server-proven candidate link
  // across closing and reopening the diff, without changing the original artifact.
  const [reviewing, setReviewing] = useState<string | null>(null);
  const candidateId = review?.savedCandidate ?? (typeof row.source_manifest.draft_candidate_id === 'string'
    ? row.source_manifest.draft_candidate_id : null);
  const candidateOpen = !!reviewing && !!row.target_chapter_id;
  const candidateWritten = !!review?.appliedCandidate && candidateId === review.appliedCandidate;
  const [sourceArtifact, setSourceArtifact] = useState<AgentArtifactRow | null>(null);
  const [sourceUnavailable, setSourceUnavailable] = useState(false);
  const [sourceLoading, setSourceLoading] = useState(false);
  const [sourceBodyOpen, setSourceBodyOpen] = useState(false);
  const [sourcePickerOpen, setSourcePickerOpen] = useState(false);
  const [sourceOptions, setSourceOptions] = useState<AgentArtifactRow[]>([]);
  const [sourceCursor, setSourceCursor] = useState<string | null>(null);
  const [sourceHasMore, setSourceHasMore] = useState(false);
  const [sourcePageLoading, setSourcePageLoading] = useState(false);
  const [selectedParent, setSelectedParent] = useState('');
  const [sourceNotice, setSourceNotice] = useState<string | null>(null);
  const originAttempt = attempts.find((attempt) => attempt.id === row.attempt_id);
  const plot = isPlotDraft(row);
  const writtenChapter = writtenChapterId(row);
  const automatic = plot && row.status === 'staged' && !!row.target_document_id && row.applicable && !candidateWritten;
  const stale = preview?.kind === 'refused' && preview.status === 'stale';
  const ready = preview?.kind === 'ready' ? preview : null;
  const original = ready?.reviewContent ?? (ready?.placement === 'replace' ? ready.writtenText : body?.content);
  const draft = editedText ?? original ?? '';
  const showDetails = !plot || more;
  const readOnly = docked && row.status === 'staged' && !row.target_document_id;

  useEffect(() => {
    if (!readOnly && (!editing || original !== undefined) && !(plot && more)) return;
    void openBody(projectId, sessionId, row.artifact_id);
  }, [readOnly, editing, more, original, plot, openBody, projectId, sessionId, row.artifact_id]);

  useEffect(() => {
    if (row.status !== 'staged' || candidateOpen || candidateWritten || applying || editing) return;
    const refresh = firstComparison.current || checkedVersion.current !== chapterVersion;
    if ((refresh && (automatic || comparing)) || (automatic && !useArtifactsStore.getState().previews[row.artifact_id])) {
      firstComparison.current = false;
      checkedVersion.current = chapterVersion;
      void compare(projectId, sessionId, row.artifact_id, { refresh });
    }
  }, [applying, automatic, candidateOpen, candidateWritten, chapterVersion, compare, comparing, editing,
    projectId, row.artifact_id, row.status, sessionId]);

  function checkAgain() {
    if (!loadingTarget && !previewing) void compare(projectId, sessionId, row.artifact_id, { refresh: true });
  }

  async function saveText() {
    if (saving || original === undefined || draft === original || !draft.trim()) return;
    setSaving(true);
    try {
      const outcome = await revise(projectId, sessionId, row.artifact_id, {
        expectedArtifactVersion: row.artifact_version, content: draft,
      });
      if (outcome === 'ok') setEditing(false);
    } finally {
      setSaving(false);
    }
  }

  useEffect(() => {
    const parentId = row.parent_artifact_id;
    if (!parentId) {
      setSourceArtifact(null);
      setSourceUnavailable(false);
      setSourceLoading(false);
      setSourceBodyOpen(false);
      return;
    }
    const controller = new AbortController();
    setSourceArtifact(null);
    setSourceUnavailable(false);
    setSourceLoading(true);
    setSourceBodyOpen(false);
    void fetchProjectArtifact(projectId, parentId, controller.signal).then((result) => {
      if (controller.signal.aborted) return;
      if (result.kind === 'ok') setSourceArtifact(result.artifact);
      else setSourceUnavailable(true);
      setSourceLoading(false);
    }).catch(() => {
      if (controller.signal.aborted) return;
      setSourceUnavailable(true);
      setSourceLoading(false);
    });
    return () => controller.abort();
  }, [projectId, row.parent_artifact_id]);

  async function readSourcePage(cursor: string | null = null, replace = false) {
    setSourcePageLoading(true);
    setSourceNotice(null);
    const result = await fetchProjectArtifactPage(projectId, { limit: 100, cursor });
    setSourcePageLoading(false);
    if (result.kind !== 'ok') {
      setSourceNotice(
        result.kind === 'unauthorized'
          ? '当前项目不可读取来源成果。'
          : result.kind === 'failed'
            ? `读取来源列表失败：${result.detail}`
            : '来源成果列表暂不可用。',
      );
      return;
    }
    setSourceOptions((current) => {
      const combined = replace ? [] : current;
      const known = new Set(combined.map((item) => item.artifact_id));
      return [...combined, ...result.artifacts.filter((item) => !known.has(item.artifact_id))];
    });
    setSourceCursor(result.nextCursor);
    setSourceHasMore(result.hasMore);
  }

  function openSourcePicker() {
    setSelectedParent(row.parent_artifact_id ?? '');
    setSourceOptions([]);
    setSourceCursor(null);
    setSourceHasMore(false);
    setSourceNotice(null);
    setSourcePickerOpen(true);
    void readSourcePage(null, true);
  }

  async function saveSourceLink() {
    const outcome = await revise(projectId, sessionId, row.artifact_id, {
      expectedArtifactVersion: row.artifact_version,
      parentArtifactId: selectedParent || null,
    });
    if (outcome === 'ok') {
      setSourcePickerOpen(false);
      setSourceNotice(null);
      return;
    }
    setSourceNotice(
      outcome === 'conflict'
        ? '成果已被其他操作修订，请重新读取后再关联来源。'
        : outcome === 'not-found'
          ? '成果或来源已不可读取。'
          : '来源关系未保存；请检查成果状态后重试。',
    );
  }

  const targetLine = row.target_document_id
    ? `目标文档 ${target ? target.path : row.target_document_id}`
      : row.target_chapter_id
        ? `目标章节 ${row.target_chapter_id}`
        : '尚未选择目标文稿，仅供阅读';
  const revisionHistory = body?.revision_history ?? row.revision_history ?? [];
  const revisionHistoryTruncated =
    body?.revision_history_truncated ?? row.revision_history_truncated ?? false;
  const recovery = row.source_manifest.recovery;
  const recoveryFailureCode =
    recovery && typeof recovery === 'object' && 'failure_code' in recovery
      ? String(recovery.failure_code || '')
      : '';
  const recoveryResolution =
    recovery && typeof recovery === 'object' && 'resolution_state' in recovery
      ? String(recovery.resolution_state || 'open')
      : 'open';
  const recoveryResolutionLabel: Record<string, string> = {
    open: '待处理',
    continued: '已继续',
    discarded: '已丢弃',
  };
  const openRecoveryCandidate =
    row.incomplete && recoveryResolution === 'open' && !continuationComplete;

  async function continueIncompleteBody() {
    setContinuing(true);
    setContinuationNotice(null);
    const result = await continueRecoveryCandidate(projectId, sessionId, row.artifact_id);
    setContinuing(false);
    if (result.kind === 'accepted') {
      if (result.artifact) recordRecoveryContinuation(result.artifact);
      setContinuationComplete(true);
      setContinuationNotice(
        result.created
          ? '已创建独立续写任务；原残稿仍待阅读或复制。'
          : '该残稿已关联同一个续写任务；原残稿仍可阅读或复制。',
      );
      return;
    }
    setContinuationNotice(
      result.kind === 'context-stale'
        ? result.message
        : result.kind === 'request-conflict'
          ? result.message
          : result.kind === 'not-found'
            ? '找回的残稿已不可用；仍可复制当前已加载的正文。'
            : result.kind === 'unauthorized'
              ? '登录状态已失效，请重新登录后再继续。'
              : result.kind === 'failed' && result.detail === 'network'
                ? '请求暂未得到确认；再次点击会复用同一个续写任务。'
                : '续写任务未能创建；残稿仍可阅读或复制。',
    );
  }

  async function copyIncompleteBody() {
    const content = body?.content;
    if (content === undefined) return;
    try {
      await navigator.clipboard.writeText(content);
      setCopyOutcome('copied');
    } catch {
      setCopyOutcome('failed');
    }
  }

  return (
    <li
      className={cn('flex min-w-0 flex-col gap-2 bg-surface text-ui [overflow-wrap:anywhere]',
        docked ? 'p-4' : 'rounded-card border border-line p-3 shadow-hairline')}
      data-artifact={row.artifact_id}
      data-status={row.status}
      tabIndex={-1}
    >
      <p className="flex flex-wrap items-center gap-2">
        <span className="rounded-chip bg-inset px-2 py-0.5 text-meta font-medium text-ink-2">
          {plot ? '正文草稿' : artifactKindLabel(row.kind)}
        </span>
        {plot ? (
          <span className="min-w-0 break-all font-medium text-ink">{target?.path ?? row.applied_result?.path}</span>
        ) : (
          <>
            <span className="min-w-0 truncate font-medium text-ink">{row.title || '未命名成果'}</span>
            <span className="text-meta text-ink-3">第 {row.artifact_version} 版</span>
          </>
        )}
        {typeof row.source_manifest.plot_graph_id === 'string' && row.target_chapter_id &&
         typeof row.source_manifest.plot_revision === 'number' ? (
          <button type="button" className="text-meta text-accent hover:underline"
            onClick={() => usePlotNavigation.setState({ request: {
              projectId, sessionId, graphId: String(row.source_manifest.plot_graph_id),
              chapterId: String(row.target_chapter_id),
            } })}>
            依据剧情图 V{row.source_manifest.plot_revision}
          </button>
        ) : null}
        <span
          className={cn(
            'ml-auto rounded-chip px-2 py-0.5 text-meta font-medium',
            row.incomplete
              ? 'bg-orange-tint text-orange'
              : row.status === 'applied' || candidateWritten
                ? 'bg-green-tint text-green'
                : row.status === 'staged'
                  ? 'bg-accent-tint text-accent-ink'
                  : 'bg-hover-2 text-ink-3',
          )}
        >
          {row.incomplete
            ? `找回的残稿 · ${recoveryResolutionLabel[recoveryResolution] ?? STATUS_LABEL[row.status]}`
            : candidateWritten ? '修稿已写入' : stale ? '原稿已变化' : pending && !applying ? '写入待核对' : STATUS_LABEL[row.status]}
        </span>
      </p>

      {showDetails && <>
        <p className="text-meta text-ink-3 tabular-nums">
          {plot ? `第 ${row.artifact_version} 版 · ` : ''}
          {targetLine} · {row.content_chars} 个字符
          {originAttempt ? ` · 来自第 ${originAttempt.attempt_no} 次尝试（${ATTEMPT_STATUS_LABEL[originAttempt.status] ?? originAttempt.status}）` : ''}
        </p>
        <details className="break-all text-meta text-ink-3">
          <summary className="cursor-pointer">生成记录</summary>
          {row.base_fingerprint ? <p>原稿校验码 {row.base_fingerprint}</p> : null}
          {row.task_id ? <p>任务编号 {row.task_id}</p> : null}
          {row.item_id ? <p>目标编号 {row.item_id}</p> : null}
          <p>生成编号 {row.attempt_id}</p>
          {row.incomplete && recoveryFailureCode ? <p>错误代码 {recoveryFailureCode}</p> : null}
        </details>

        {row.incomplete ? (
          <p role="status" className="text-orange">
            {recoveryResolution === 'continued'
              ? '此残稿已用于创建独立续写任务；仍只可阅读和复制，不能应用。'
              : recoveryResolution === 'discarded'
                ? '此找回的残稿已丢弃，仍可阅读或复制已保存的正文。'
                : '生成中断，残稿只可阅读和复制，不能直接应用。'}
            {recoveryFailureCode
              ? ` 失败原因：${RECOVERY_FAILURE_LABEL[recoveryFailureCode] ?? '任务中断'}。`
              : ''}
            {continuationNotice ? ` ${continuationNotice}` : ''}
          </p>
        ) : null}

        {revisionHistory.length > 0 ? (
          <details className="rounded-control bg-inset px-2 py-1.5 text-ink-2" data-testid="artifact-revision-history">
            <summary className="cursor-pointer">版本记录（{revisionHistory.length}）</summary>
            {revisionHistoryTruncated ? (
              <p className="mt-1 text-ink-3">这里只显示最近的 100 条版本记录。</p>
            ) : null}
            <p className="mt-1 text-ink-3">这里只保留正文校验码和时间，旧版正文未保存。</p>
            <ol className="mt-1 flex flex-col gap-1">
              {revisionHistory.map((entry) => {
                const label = entry.type === 'artifact_staged'
                  ? '初次生成'
                  : entry.type === 'artifact_revised'
                    ? '作者修订'
                    : entry.type === 'artifact_applied'
                      ? '授权应用'
                      : entry.type;
                return (
                  <li key={`${entry.sequence}-${entry.type}`} className="border-l border-line pl-2">
                    <p>第 {entry.artifact_version} 版 · {label}{entry.status ? ` · ${STATUS_LABEL[entry.status as AgentArtifactRow['status']] ?? entry.status}` : ''}</p>
                    {entry.content_sha256 ? (
                      <p className="text-ink-3">正文校验码 <code className="break-all">{entry.content_sha256}</code></p>
                    ) : null}
                    <time className="text-ink-3" dateTime={entry.created_at}>{entry.created_at}</time>
                  </li>
                );
              })}
            </ol>
          </details>
        ) : null}

        {row.parent_artifact_id ? (
          <div className="flex flex-col gap-1 rounded-control bg-inset px-2 py-1.5" data-testid="artifact-source">
            {sourceArtifact ? (
              <>
                <p className="text-ink-2">
                  来源成果：{sourceArtifact.title || '未命名成果'} · 第 {sourceArtifact.artifact_version} 版
                  {sourceArtifact.status ? ` · ${STATUS_LABEL[sourceArtifact.status] ?? sourceArtifact.status}` : ''}
                </p>
                <details className="break-all text-ink-3">
                  <summary className="cursor-pointer">来源记录</summary>
                  {sourceArtifact.task_id ? <p>任务编号 {sourceArtifact.task_id}</p> : null}
                  {sourceArtifact.item_id ? <p>目标编号 {sourceArtifact.item_id}</p> : null}
                  <p>生成编号 {sourceArtifact.attempt_id}</p>
                </details>
                {sourceBodyOpen && sourceArtifact.content !== undefined ? (
                  <pre className="max-h-40 overflow-y-auto whitespace-pre-wrap rounded-control bg-field px-2 py-1.5 font-sans text-ui">
                    {sourceArtifact.content}
                  </pre>
                ) : (
                  <span>
                    <Button
                      size="xs"
                      variant="quiet"
                      disabled={sourceLoading || sourceArtifact.content === undefined}
                      onClick={() => setSourceBodyOpen(true)}
                    >
                      {sourceLoading ? '读取来源中' : '查看来源正文'}
                    </Button>
                  </span>
                )}
              </>
            ) : (
              <p role="status" className="text-ink-3">
                {sourceLoading
                  ? '正在读取来源成果…'
                  : sourceUnavailable
                    ? `暂时无法读取来源成果。原成果编号：${row.parent_artifact_id}`
                    : `来源成果编号：${row.parent_artifact_id}`}
              </p>
            )}
          </div>
        ) : null}

      </>}
      {row.status === 'applied' ? (
        <div className="flex flex-col gap-1 text-ink-3" data-testid="artifact-applied-result">
          {row.applied_result?.path && !plot ? <p>已保存到 {row.applied_result.path}</p> : null}
          {writtenChapter && <ChapterNext projectId={projectId} chapterId={writtenChapter} receipt
            revisionId={row.applied_result?.chapter_revision_id}
            documentId={row.applied_result?.document_id ?? row.target_document_id} path={row.applied_result?.path ?? target?.path}
            graphId={typeof row.source_manifest.plot_graph_id === 'string' ? row.source_manifest.plot_graph_id : undefined} />}
          {row.applied_result?.replayed ? <p>这次修改之前已保存，没有重复写入。</p> : null}
          {docked && (
            <Suspense fallback={<p role="status">正在读取历史版本…</p>}>
              <AppliedDraftDiff row={row} />
            </Suspense>
          )}
          <details>
            <summary className="cursor-pointer">修改记录</summary>
            <p>操作编号{' '}
              <code className="break-all">
                {row.applied_result?.operation_id ?? row.applied_operation_id ?? '旧记录未保存'}
              </code>
            </p>
            {row.applied_result?.content_fingerprint ? (
              <p>保存后的正文校验码 <code className="break-all">{row.applied_result.content_fingerprint}</code></p>
            ) : null}
            {row.applied_result?.chapter_revision_id ? (
              <p>章节版本编号 <code className="break-all">{row.applied_result.chapter_revision_id}</code></p>
            ) : null}
          </details>
        </div>
      ) : null}

      {candidateOpen && reviewing && row.target_chapter_id ? (
        <DraftCandidateReview projectId={projectId} chapterId={row.target_chapter_id} candidateId={reviewing}
          onClose={() => setReviewing(null)} onApplied={markCandidateApplied} />
      ) : candidateWritten && row.target_chapter_id ? (
        <>
          <ChapterNext receipt projectId={projectId} chapterId={row.target_chapter_id}
            documentId={row.target_document_id} path={target?.path} />
          <Button size="sm" variant="quiet" onClick={() => setReviewing(candidateId)}>查看已写入的修稿</Button>
        </>
      ) : null}
      {body && !automatic && !editing && !candidateOpen && !candidateWritten ? (
        <pre className="max-h-52 overflow-y-auto whitespace-pre-wrap rounded-control bg-inset px-2 py-1.5 font-sans text-ui">
          {body.content}
        </pre>
      ) : null}

      {(automatic || comparing) && !editing && !sourcePickerOpen && !candidateOpen && !candidateWritten && row.status === 'staged' ? (
        <ArtifactDiff
          projectId={projectId}
          sessionId={sessionId}
          row={row}
          target={target}
          preview={preview}
          loadingTarget={loadingTarget || previewing}
          applying={applying}
          linkedCandidateId={candidateId}
          onOpenCandidate={onOpenCandidate ?? (row.target_chapter_id ? setReviewing : undefined)}
          onSavedCandidate={id => {
            updateReview(row, { savedCandidate: id });
            if (!onOpenCandidate && row.target_chapter_id) setReviewing(id);
          }}
          pending={pending}
          onRefresh={checkAgain}
          compact={automatic && !comparing}
        />
      ) : null}

      {!editing && !sourcePickerOpen && !candidateOpen && !candidateWritten && <span className="flex flex-wrap items-center gap-2 border-t border-line-soft pt-2">
        {!body && !automatic ? (
          <Button
            size="xs"
            variant="quiet"
            disabled={loadingBody}
            onClick={() => void openBody(projectId, sessionId, row.artifact_id)}
          >
            {loadingBody ? '读取中' : '查看全文'}
          </Button>
        ) : null}
        {automatic && ready ? (
          <Button size="sm" variant="quiet" data-testid="artifact-compare" aria-pressed={comparing}
            onClick={() => setComparing(!comparing)}>
            {comparing ? '查看正文' : '对比原稿'}
          </Button>
        ) : !readOnly && !automatic && row.status === 'staged' && !row.incomplete && !comparing ? (
          <Button
            size="xs"
            variant="quiet"
            data-testid="artifact-compare"
            disabled={loadingTarget || previewing || !row.target_document_id}
            onClick={() => {
              setComparing(true);
              void openBody(projectId, sessionId, row.artifact_id);
              void compare(projectId, sessionId, row.artifact_id);
            }}
          >
            {loadingTarget || previewing ? '准备写入预览' : '对比目标'}
          </Button>
        ) : null}
        {row.incomplete && body ? (
          <Button size="xs" variant="quiet" onClick={() => void copyIncompleteBody()}>
            复制残稿
          </Button>
        ) : null}
        {openRecoveryCandidate && body ? (
          <Button
            size="xs"
            variant="accent"
            data-testid="recovery-continue"
            disabled={continuing}
            onClick={() => void continueIncompleteBody()}
          >
            {continuing ? '正在检查来源' : '从残稿继续'}
          </Button>
        ) : null}
        {row.incomplete && copyOutcome ? (
          <span role="status" className={copyOutcome === 'copied' ? 'text-ink-3' : 'text-orange'}>
            {copyOutcome === 'copied' ? '已复制' : '复制失败，请手动选择正文。'}
          </span>
        ) : null}
        {row.status === 'staged' && !row.incomplete ? (
          <Button
            size={plot ? 'sm' : 'xs'}
            variant="quiet"
            disabled={applying || (automatic && !ready)}
            onClick={() => setEditing(true)}
          >
            修订
          </Button>
        ) : null}
        {plot && (
          <Button size="sm" variant="quiet" aria-pressed={more} onClick={() => setMore(!more)}>
            {more ? '收起详情' : '更多操作'}
          </Button>
        )}
        {showDetails && row.status === 'staged' && !row.incomplete ? (
          <Button size="xs" variant="quiet" disabled={applying} onClick={openSourcePicker}>
            {row.parent_artifact_id ? '修改来源' : '关联来源'}
          </Button>
        ) : null}
        {showDetails && (row.incomplete ? openRecoveryCandidate : row.status === 'staged') ? (
          <Button
            size="xs"
            variant="quiet"
            disabled={applying}
            onClick={() => void revise(projectId, sessionId, row.artifact_id, {
              expectedArtifactVersion: row.artifact_version,
              status: 'discarded',
            })}
          >
            丢弃
          </Button>
        ) : null}
      </span>}

      {sourcePickerOpen ? (
        <span className="flex flex-col gap-1 rounded-control border border-line bg-surface px-2 py-1.5">
          <label className="flex flex-col gap-1 text-ink-2">
            来源成果
            <select
              aria-label="来源成果"
              value={selectedParent}
              onChange={(event) => setSelectedParent(event.target.value)}
              disabled={sourcePageLoading}
              className="rounded-control bg-field px-2 py-1 text-ink"
            >
              <option value="">不关联来源</option>
              {sourceOptions
                .filter((option) => option.artifact_id !== row.artifact_id)
                .map((option) => (
                  <option key={option.artifact_id} value={option.artifact_id}>
                    {option.title || '未命名成果'} · 第 {option.artifact_version} 版 · {STATUS_LABEL[option.status] ?? option.status}
                  </option>
                ))}
            </select>
          </label>
          {sourceHasMore ? (
            <Button
              size="xs"
              variant="quiet"
              disabled={sourcePageLoading || !sourceCursor}
              onClick={() => void readSourcePage(sourceCursor, false)}
            >
              {sourcePageLoading ? '读取中' : '加载更多来源'}
            </Button>
          ) : null}
          {sourceNotice ? <p role="status" className="text-orange">{sourceNotice}</p> : null}
          <span className="flex items-center gap-1">
            <Button
              size="xs"
              variant="accent"
              disabled={sourcePageLoading || selectedParent === (row.parent_artifact_id ?? '')}
              onClick={() => void saveSourceLink()}
            >
              保存来源关系
            </Button>
            <Button size="xs" variant="quiet" onClick={() => setSourcePickerOpen(false)}>
              取消
            </Button>
          </span>
        </span>
      ) : null}

      {sourceNotice && !sourcePickerOpen ? <p role="status" className="text-orange">{sourceNotice}</p> : null}

      {editing && original === undefined ? (
        <p role="status">{loadingBody ? '正在读取草稿…' : '未读到草稿。'}
          <Button size="xs" variant="quiet" onClick={() => setEditing(false)}>取消</Button>
        </p>
      ) : editing ? (
        <span className="flex flex-col gap-1">
          <textarea
            aria-label="成果正文"
            value={draft}
            disabled={saving}
            onChange={(event) => updateReview(row, { editedText: event.target.value })}
            rows={6}
            className="w-full resize-y rounded-control bg-surface px-2 py-1.5 text-ui shadow-inset-field"
          />
          <span className="flex items-center gap-1">
            <Button
              size="xs"
              variant="accent"
              disabled={saving || !draft.trim() || draft === original}
              onClick={() => void saveText()}
            >
              保存修订
            </Button>
            <Button size="xs" variant="quiet" disabled={saving} onClick={() => {
              updateReview(row, { editedText: undefined });
              setEditing(false);
            }}>
              放弃修改
            </Button>
          </span>
        </span>
      ) : null}

      {notice ? (
        <p role="alert" className="text-red">
          {notice}
        </p>
      ) : null}
    </li>
  );
}

/** 目标现状 ↔ 服务器算出的写入结果，并且是唯一能发起写入的地方。 */
function ArtifactDiff({
  projectId,
  sessionId,
  row,
  target,
  preview,
  loadingTarget,
  applying,
  pending,
  linkedCandidateId,
  onSavedCandidate,
  onOpenCandidate,
  onRefresh,
  compact,
}: {
  projectId: string;
  sessionId: string;
  row: AgentArtifactRow;
  target: TargetRead | undefined;
  preview: PreviewEntry | undefined;
  loadingTarget: boolean;
  applying: boolean;
  pending: boolean;
  linkedCandidateId: string | null;
  onSavedCandidate: (id: string) => void;
  onOpenCandidate?: (candidateId: string) => void;
  onRefresh: () => void;
  compact: boolean;
}) {
  const apply = useArtifactsStore((state) => state.apply);
  const [staging, setStaging] = useState(false);
  const [stageError, setStageError] = useState('');
  const saveDraft = async () => {
    setStaging(true);
    setStageError('');
    try {
      const result = await stageArtifactDraft(projectId, sessionId, row.artifact_id, row.artifact_version);
      if (result.kind === 'ok') {
        onSavedCandidate(result.candidateId);
        if (row.target_chapter_id) notifyChapterWorkflow(projectId, 'narrative', row.target_chapter_id);
      }
      else setStageError(result.kind === 'failed' ? result.detail : '未获授权，请重新打开项目。');
    } finally {
      setStaging(false);
    }
  };
  // Only a computed write can be reviewed or started from: the server's own answer is what
  // the diff, the label and the precondition version all come from.
  const ready = preview?.kind === 'ready' ? preview : null;
  const diff = useMemo(
    () => (target && ready ? lineDiff(target.content, ready.writtenText) : null),
    [target, ready],
  );
  const unavailable = diff ? applyUnavailable(diff) : null;

  const plot = isPlotDraft(row);
  if (loadingTarget) return <p role="status" className="text-ink-3">正在核对原稿…</p>;
  if (!target || !ready) {
    return (
      <div className="flex flex-wrap items-center gap-2">
        {preview?.kind === 'refused' ? (
          <p role="alert" className="text-red" data-testid="artifact-refused">
            {preview.detail || '这份草稿暂时无法写入。'}
          </p>
        ) : <p role="status" className="text-ink-3">未能核对写入预览。</p>}
        <Button variant="secondary" size="sm" onClick={onRefresh}>重新核对</Button>
      </div>
    );
  }

  const replace = ready.placement === 'replace';
  const unchanged = target.content === ready.writtenText;
  const placement = replace ? '替换整章' : target.content.trim() ? '追加到章末' : '写入空章';
  return (
    <div className="flex flex-col gap-2">
      {plot && (
        <div className="flex flex-col gap-1 text-ui">
          <p className="text-ink-2 tabular-nums">{placement} · 写入后 {textStats(ready.writtenText).characters} 字</p>
          {ready.replacementHash && (
            <p role="status" className="text-orange">
              原计划续写，这份草稿从章首写起。确认后会替换原稿，不会追加到章末。
            </p>
          )}
        </div>
      )}
      {!compact && (
        <div className="flex flex-col gap-1" data-testid="artifact-diff">
        <p className="text-ink-3">
          {PLACEMENT_LABEL[ready.placement]} · 与 {target.path} 比较：
          {diff ? ` +${diff.stats.added} −${diff.stats.removed} 行` : ''}
          {diff && diff.stats.added === 0 && diff.stats.removed === 0 ? '（内容与目标一致）' : ''}
        </p>
        {!plot && <p className="text-ink-3" data-testid="artifact-scope">这里会一次应用整份成果。</p>}
        {linkedCandidateId ? (
          onOpenCandidate ? (
            <Button
              size="xs"
              variant="quiet"
              data-testid="artifact-paragraph-merge"
              onClick={() => onOpenCandidate(linkedCandidateId)}
            >
              按段落选择{!row.target_chapter_id && `（候选 ${linkedCandidateId}）`}
            </Button>
          ) : (
            <p className="text-ink-3" role="status">
              这份成果关联到修稿候选 {linkedCandidateId}；可在候选面板中逐段选择。
            </p>
          )
        ) : null}
        {diff && <DraftDiffLines diff={diff} />}
        </div>
      )}
      {unavailable ? <p role="status" className="text-orange">{unavailable}</p> : null}
      <span className="flex flex-wrap items-center gap-2">
        {pending && !applying && <Button size="sm" variant="secondary" onClick={onRefresh}>重新核对</Button>}
        {unchanged ? <span role="status" className="text-ink-2">正文没有变化，无需写入。</span> : row.status === 'staged' ? (
          <Button
            size={plot ? 'md' : 'xs'}
            variant="accent"
            data-testid="artifact-apply"
            disabled={!row.applicable || applying || staging || diff?.coarse === true}
            onClick={() =>
              void apply(projectId, sessionId, row.artifact_id, {
                artifactVersion: row.artifact_version,
                targetVersion: ready.targetVersion,
                ...(ready.replacementHash ? { replacementHash: ready.replacementHash } : {}),
              })
            }
          >
            {applying ? '写入中…' : pending ? '重试写入' : !plot ? '应用到目标文档' : replace ? '确认替换整章' : '确认写入正文'}
          </Button>
        ) : (
          <span className="text-ink-3">{STATUS_LABEL[row.status]}的成果不能再次写入</span>
        )}
        {row.status === 'staged' && !row.applicable ? (
          <span className="text-ink-3">这份成果当前不可应用</span>
        ) : null}
        {!compact && row.status === 'staged' && row.applicable && !linkedCandidateId && row.source_manifest?.plot_confirmation_id ? (
          <Button size="xs" variant="quiet" disabled={applying || staging} onClick={() => void saveDraft()}>
            {staging ? '保存中' : '存为修稿候选'}
          </Button>
        ) : null}
      </span>
      {stageError ? <span role="alert" className="text-red">{stageError}</span> : null}
      {compact && (
        <pre data-testid="artifact-preview" tabIndex={0} aria-label="写入后的正文"
          className="max-h-52 overflow-y-auto whitespace-pre-wrap break-words rounded-control bg-inset px-3 py-2 font-sans text-body leading-relaxed text-ink">
          {ready.writtenText}
        </pre>
      )}
    </div>
  );
}
