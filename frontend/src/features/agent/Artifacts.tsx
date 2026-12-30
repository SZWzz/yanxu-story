import { useEffect, useMemo, useState } from 'react';

import { Button } from '../../components/ui/Button';
import {
  artifactKindLabel,
  artifactsForTurn,
  PLACEMENT_LABEL,
  useArtifactsStore,
  type PreviewEntry,
  type TargetRead,
} from '../../state/artifacts';
import { applyUnavailable, lineDiff, mergeRows } from '../../domain/diff';
import {
  continueRecoveryCandidate,
  fetchProjectArtifact,
  fetchProjectArtifactPage,
  type AgentArtifactRow,
} from '../../services/agent';
import type { AgentAttemptView } from '../../domain/agentStream';
import { cn } from '../../lib/utils';

/**
 * What the Agent produced for this turn, as an object the author can read, revise,
 * compare against its target and apply (T15 + T16).
 *
 * Applying is reachable only through the card's own 对比 panel: a write the author has
 * not seen next to the file it will change is the one thing this screen must not offer,
 * and the text itself never travels from the browser — the server reads the stored bytes.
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
    () => artifactsForTurn(rows, turnId).filter((row) => row.kind !== 'assistant_answer'),
    [rows, turnId],
  );
  if (mine.length === 0) return null;
  return (
    <ul className="flex flex-col gap-2" aria-label="本回合的成果">
        {mine.map((row) => (
        <ArtifactCard
          key={row.artifact_id}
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
  service_restarted: '服务重启',
  lease_expired: '租约过期',
  usage_limit_exceeded: '用量达到上限',
};

function ArtifactCard({
  projectId,
  sessionId,
  row,
  attempts,
  onOpenCandidate,
}: {
  projectId: string;
  sessionId: string;
  row: AgentArtifactRow;
  attempts: AgentAttemptView[];
  onOpenCandidate?: (candidateId: string) => void;
}) {
  const body = useArtifactsStore((state) => state.bodies[row.artifact_id]);
  const target = useArtifactsStore((state) => state.targets[row.artifact_id]);
  const preview = useArtifactsStore((state) => state.previews[row.artifact_id]);
  const notice = useArtifactsStore((state) => state.notice);
  const loadingBody = useArtifactsStore((state) => state.loadingBody === row.artifact_id);
  const loadingTarget = useArtifactsStore((state) => state.loadingTarget === row.artifact_id);
  const previewing = useArtifactsStore((state) => state.previewing === row.artifact_id);
  const applying = useArtifactsStore((state) => state.applying === row.artifact_id);
  const openBody = useArtifactsStore((state) => state.openBody);
  const recordRecoveryContinuation = useArtifactsStore((state) => state.recordRecoveryContinuation);
  const compare = useArtifactsStore((state) => state.compare);
  const revise = useArtifactsStore((state) => state.revise);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState('');
  const [copyOutcome, setCopyOutcome] = useState<'copied' | 'failed' | null>(null);
  const [continuing, setContinuing] = useState(false);
  const [continuationNotice, setContinuationNotice] = useState<string | null>(null);
  const [continuationComplete, setContinuationComplete] = useState(false);
  const [comparing, setComparing] = useState(false);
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

  useEffect(() => {
    if (!editing || body) return;
    void openBody(projectId, sessionId, row.artifact_id);
  }, [editing, body, openBody, projectId, sessionId, row.artifact_id]);

  // A new version is a new review: the comparison the author opened was of the old text.
  useEffect(() => {
    setComparing(false);
  }, [row.artifact_version]);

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
        : '未绑定目标，只能阅读';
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
            ? '恢复候选已不可用；仍可复制当前已加载的正文。'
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
      className="flex flex-col gap-2 rounded-card border border-line bg-surface p-3 text-ui shadow-hairline"
      data-artifact={row.artifact_id}
      data-status={row.status}
    >
      <p className="flex flex-wrap items-center gap-2">
        <span className="rounded-chip bg-inset px-2 py-0.5 text-meta font-medium text-ink-2">
          {artifactKindLabel(row.kind)}
        </span>
        <span className="min-w-0 truncate font-medium text-ink">{row.title || '未命名成果'}</span>
        <span className="text-meta text-ink-3">第 {row.artifact_version} 版</span>
        <span
          className={cn(
            'ml-auto rounded-chip px-2 py-0.5 text-meta font-medium',
            row.incomplete
              ? 'bg-orange-tint text-orange'
              : row.status === 'applied'
                ? 'bg-green-tint text-green'
                : row.status === 'staged'
                  ? 'bg-accent-tint text-accent-ink'
                  : 'bg-hover-2 text-ink-3',
          )}
        >
          {row.incomplete
            ? `恢复候选 · ${recoveryResolutionLabel[recoveryResolution] ?? STATUS_LABEL[row.status]}`
            : STATUS_LABEL[row.status]}
        </span>
      </p>

      <p className="text-meta text-ink-3 tabular-nums">
        {targetLine} · {row.content_chars} 字
        {row.base_fingerprint ? ` · 基于 ${row.base_fingerprint.slice(0, 8)}` : ''}
        {row.task_id ? ` · 任务 ${row.task_id}` : ''}
        {row.item_id ? ` · 目标项 ${row.item_id}` : ''}
        {originAttempt
          ? ` · 来自第 ${originAttempt.attempt_no} 次尝试（${ATTEMPT_STATUS_LABEL[originAttempt.status] ?? originAttempt.status}）`
          : ` · 执行记录 ${row.attempt_id}`}
      </p>

      {row.incomplete ? (
        <p role="status" className="text-orange">
          {recoveryResolution === 'continued'
            ? '此残稿已用于创建独立续写任务；仍只可阅读和复制，不能应用。'
            : recoveryResolution === 'discarded'
              ? '此恢复候选已丢弃，仍可阅读或复制已保存的正文。'
              : '未完成的流式内容，只可阅读和复制，不能应用。'}
          {recoveryFailureCode
            ? ` 失败原因：${RECOVERY_FAILURE_LABEL[recoveryFailureCode] ?? '任务中断'}（${recoveryFailureCode}）。`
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
          <p className="mt-1 text-ink-3">记录包含正文指纹和时间；旧版正文未保存。</p>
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
                    <p className="text-ink-3">正文指纹 <code className="break-all">{entry.content_sha256}</code></p>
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
              {sourceArtifact.task_id || sourceArtifact.item_id ? (
                <p className="text-ink-3">
                  {sourceArtifact.task_id ? `来源任务 ${sourceArtifact.task_id}` : ''}
                  {sourceArtifact.task_id && sourceArtifact.item_id ? ' · ' : ''}
                  {sourceArtifact.item_id ? `目标项 ${sourceArtifact.item_id}` : ''}
                </p>
              ) : null}
              <p className="text-ink-3" title={sourceArtifact.attempt_id}>
                来源执行记录 <code className="break-all">{sourceArtifact.attempt_id}</code>
              </p>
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
                  ? `来源成果当前不可读取，保留原关联 ID：${row.parent_artifact_id}`
                  : `来源成果 ID：${row.parent_artifact_id}`}
            </p>
          )}
        </div>
      ) : null}

      {row.status === 'applied' ? (
        <div className="flex flex-col gap-1 text-ink-3" data-testid="artifact-applied-result">
          <p>
            写入凭据{' '}
            <code className="break-all">
              {row.applied_result?.operation_id ?? row.applied_operation_id ?? '旧记录未保存操作编号'}
            </code>
          </p>
          {row.applied_result?.path ? <p>写入目标 {row.applied_result.path}</p> : null}
          {row.applied_result?.content_fingerprint ? (
            <p>写入后指纹 <code className="break-all">{row.applied_result.content_fingerprint}</code></p>
          ) : null}
          {row.applied_result?.chapter_revision_id ? (
            <p>章节修订 <code className="break-all">{row.applied_result.chapter_revision_id}</code></p>
          ) : null}
          {row.applied_result?.replayed ? <p>本次确认复用了同一笔已完成写入记录。</p> : null}
        </div>
      ) : null}

      {body ? (
        <pre className="max-h-52 overflow-y-auto whitespace-pre-wrap rounded-control bg-inset px-2 py-1.5 font-sans text-ui">
          {body.content}
        </pre>
      ) : null}

      <span className="flex flex-wrap items-center gap-2 border-t border-line-soft pt-2">
        {!body ? (
          <Button
            size="xs"
            variant="quiet"
            disabled={loadingBody}
            onClick={() => void openBody(projectId, sessionId, row.artifact_id)}
          >
            {loadingBody ? '读取中' : '查看全文'}
          </Button>
        ) : null}
        {row.status === 'staged' && !row.incomplete && !comparing ? (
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
        {row.status === 'staged' && !row.incomplete && !editing ? (
          <Button
            size="xs"
            variant="quiet"
            onClick={() => {
              setDraft(body?.content ?? '');
              setEditing(true);
            }}
          >
            修订
          </Button>
        ) : null}
        {row.status === 'staged' && !row.incomplete && !sourcePickerOpen ? (
          <Button size="xs" variant="quiet" onClick={openSourcePicker}>
            {row.parent_artifact_id ? '修改来源' : '关联来源'}
          </Button>
        ) : null}
        {row.incomplete ? (openRecoveryCandidate ? (
          <Button
            size="xs"
            variant="quiet"
            onClick={() => void revise(projectId, sessionId, row.artifact_id, {
              expectedArtifactVersion: row.artifact_version,
              status: 'discarded',
            })}
          >
            丢弃
          </Button>
        ) : null) : row.status === 'staged' ? (
          <Button
            size="xs"
            variant="quiet"
            onClick={() => void revise(projectId, sessionId, row.artifact_id, {
              expectedArtifactVersion: row.artifact_version,
              status: 'discarded',
            })}
          >
            丢弃
          </Button>
        ) : null}
      </span>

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
              disabled={sourcePageLoading}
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

      {comparing ? (
        <ArtifactDiff
          projectId={projectId}
          sessionId={sessionId}
          row={row}
          target={target}
          preview={preview}
          loadingTarget={loadingTarget || previewing}
          applying={applying}
          onOpenCandidate={onOpenCandidate}
        />
      ) : null}

      {editing ? (
        <span className="flex flex-col gap-1">
          <textarea
            aria-label="成果正文"
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            rows={6}
            className="w-full resize-y rounded-control bg-surface px-2 py-1.5 text-ui shadow-inset-field"
          />
          <span className="flex items-center gap-1">
            <Button
              size="xs"
              variant="accent"
              disabled={draft.trim() === ''}
              onClick={() => {
                setEditing(false);
                void revise(projectId, sessionId, row.artifact_id, {
                  expectedArtifactVersion: row.artifact_version,
                  content: draft,
                });
              }}
            >
              保存修订
            </Button>
            <Button size="xs" variant="quiet" onClick={() => setEditing(false)}>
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
  onOpenCandidate,
}: {
  projectId: string;
  sessionId: string;
  row: AgentArtifactRow;
  target: TargetRead | undefined;
  preview: PreviewEntry | undefined;
  loadingTarget: boolean;
  applying: boolean;
  onOpenCandidate?: (candidateId: string) => void;
}) {
  const apply = useArtifactsStore((state) => state.apply);
  /**
   * 段落级选择只对**服务端能证明**关联到修稿候选的成果开放（B12）：候选 id 只从
   * manifest 里读，绝不把 artifact_id 当候选 id 用。没有关联就保持整份差异/应用这条路。
   */
  const linkedCandidateId =
    typeof row.source_manifest?.draft_candidate_id === 'string' && row.source_manifest.draft_candidate_id !== ''
      ? row.source_manifest.draft_candidate_id
      : null;
  // Only a computed write can be reviewed or started from: the server's own answer is what
  // the diff, the label and the precondition version all come from.
  const ready = preview?.kind === 'ready' ? preview : null;
  const diff = useMemo(
    () => (target && ready ? lineDiff(target.content, ready.writtenText) : null),
    [target, ready],
  );
  const blocks = useMemo(() => (diff ? mergeRows(diff.rows) : []), [diff]);
  const unavailable = diff ? applyUnavailable(diff) : null;

  if (preview && preview.kind === 'refused') {
    return (
      <p role="alert" className="text-red" data-testid="artifact-refused">
        {preview.detail || `这份成果现在不可应用（${preview.status}）。`}
      </p>
    );
  }
  if (!target || !ready) {
    return (
      <p role="status" className="text-ink-3">
        {loadingTarget ? '正在读取目标并计算写入结果…' : '还没有读到目标文档，无法比较。'}
      </p>
    );
  }

  return (
    <span className="flex flex-col gap-1" data-testid="artifact-diff">
      <p className="text-ink-3">
        {PLACEMENT_LABEL[ready.placement]} · 与 {target.path} 比较：
        {diff ? ` +${diff.stats.added} −${diff.stats.removed} 行` : ''}
        {diff && diff.stats.added === 0 && diff.stats.removed === 0 ? '（内容与目标一致）' : ''}
      </p>
      <p className="text-ink-3" data-testid="artifact-scope">
        这里比较与应用的都是整份成果；段落级选择只在这份成果关联修稿候选时出现。
      </p>
      {linkedCandidateId ? (
        onOpenCandidate ? (
          <Button
            size="xs"
            variant="quiet"
            data-testid="artifact-paragraph-merge"
            onClick={() => onOpenCandidate(linkedCandidateId)}
          >
            按段落选择（候选 {linkedCandidateId}）
          </Button>
        ) : (
          <p className="text-ink-3" role="status">
            这份成果关联到修稿候选 {linkedCandidateId}；段落级选择在候选面板里做。
          </p>
        )
      ) : null}
      {unavailable ? <p role="status" className="text-orange">{unavailable}</p> : null}
      <ul className="max-h-64 overflow-y-auto rounded-control bg-inset px-2 py-1.5 font-mono text-meta leading-4">
        {blocks.map((block, index) => (
          <li
            // Positions are stable for a fixed pair of texts; the content never changes
            // in place without the version changing too.
            key={`${index}-${block.kind}`}
            className={cn(
              'whitespace-pre-wrap',
              block.kind === 'add' && 'text-green',
              block.kind === 'del' && 'text-red',
              block.kind === 'same' && 'text-ink-3',
            )}
          >
            {block.kind === 'same' && block.texts.length > 3
              ? `… ${block.texts.length} 行未改动`
              : block.texts.map((text, offset) => (
                  <span key={offset} className="block">
                    {block.kind === 'add' ? '+ ' : block.kind === 'del' ? '- ' : ''}
                    {text === '' ? ' ' : text}
                  </span>
                ))}
          </li>
        ))}
      </ul>
      <span className="flex items-center gap-1">
        {row.status === 'staged' ? (
          <Button
            size="xs"
            variant="accent"
            data-testid="artifact-apply"
            disabled={!row.applicable || applying || diff?.coarse === true}
            onClick={() =>
              void apply(projectId, sessionId, row.artifact_id, {
                artifactVersion: row.artifact_version,
                targetVersion: ready.targetVersion,
              })
            }
          >
            {applying ? '写入中' : '应用到目标文档'}
          </Button>
        ) : (
          <span className="text-ink-3">{STATUS_LABEL[row.status]}的成果不再提供写入入口</span>
        )}
        {row.status === 'staged' && !row.applicable ? (
          <span className="text-ink-3">这份成果当前不可应用</span>
        ) : null}
      </span>
    </span>
  );
}
