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
import type { AgentArtifactRow } from '../../services/agent';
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
}: {
  projectId: string;
  sessionId: string;
  turnId: string;
}) {
  // The selector must return the stored array itself: filtering inside it would hand
  // zustand a new array on every snapshot and React re-renders forever.
  const rows = useArtifactsStore((state) => state.rows);
  const mine = useMemo(() => artifactsForTurn(rows, turnId), [rows, turnId]);
  if (mine.length === 0) return null;
  return (
    <ul className="flex flex-col gap-1.5" aria-label="本回合的成果">
      {mine.map((row) => (
        <ArtifactCard key={row.artifact_id} projectId={projectId} sessionId={sessionId} row={row} />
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

function ArtifactCard({
  projectId,
  sessionId,
  row,
}: {
  projectId: string;
  sessionId: string;
  row: AgentArtifactRow;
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
  const compare = useArtifactsStore((state) => state.compare);
  const revise = useArtifactsStore((state) => state.revise);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState('');
  const [comparing, setComparing] = useState(false);

  useEffect(() => {
    if (!editing || body) return;
    void openBody(projectId, sessionId, row.artifact_id);
  }, [editing, body, openBody, projectId, sessionId, row.artifact_id]);

  // A new version is a new review: the comparison the author opened was of the old text.
  useEffect(() => {
    setComparing(false);
  }, [row.artifact_version]);

  const targetLine = row.target_document_id
    ? `目标文档 ${target ? target.path : row.target_document_id}`
    : row.target_chapter_id
      ? `目标章节 ${row.target_chapter_id}`
      : '未绑定目标，只能阅读';

  return (
    <li
      className="flex flex-col gap-1 rounded-control border border-line bg-field px-2.5 py-2 text-[12px]"
      data-artifact={row.artifact_id}
      data-status={row.status}
    >
      <p className="flex flex-wrap items-center gap-2">
        <span className="font-medium text-ink">{artifactKindLabel(row.kind)}</span>
        <span className="truncate text-ink">{row.title || '未命名成果'}</span>
        <span className="text-ink-3">第 {row.artifact_version} 版</span>
        <span
          className={cn(
            'rounded-chip px-1.5 text-[11px]',
            row.status === 'staged' ? 'bg-inset text-ink-2' : 'bg-hover-2 text-ink-3',
            row.incomplete && 'text-orange',
          )}
        >
          {STATUS_LABEL[row.status]}
        </span>
      </p>

      <p className="text-ink-3">
        {targetLine} · {row.content_chars} 字
        {row.base_fingerprint ? ` · 基于 ${row.base_fingerprint.slice(0, 8)}` : ''}
      </p>

      {row.incomplete ? (
        <p role="status" className="text-orange">
          未完成的流式内容，只可阅读，不能应用。
        </p>
      ) : null}

      {row.status === 'applied' && row.applied_operation_id ? (
        <p className="text-ink-3">
          写入凭据 <code className="break-all">{row.applied_operation_id}</code>
        </p>
      ) : null}

      {body ? (
        <pre className="max-h-52 overflow-y-auto whitespace-pre-wrap rounded-control bg-inset px-2 py-1.5 font-sans text-[12px]">
          {body.content}
        </pre>
      ) : null}

      <span className="flex flex-wrap items-center gap-1">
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
        {row.status === 'staged' && !comparing ? (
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
        {row.status === 'staged' && !editing ? (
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
        {row.status === 'staged' ? (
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

      {comparing ? (
        <ArtifactDiff
          projectId={projectId}
          sessionId={sessionId}
          row={row}
          target={target}
          preview={preview}
          loadingTarget={loadingTarget || previewing}
          applying={applying}
        />
      ) : null}

      {editing ? (
        <span className="flex flex-col gap-1">
          <textarea
            aria-label="成果正文"
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            rows={6}
            className="w-full resize-y rounded-control bg-surface px-2 py-1.5 text-[12px] shadow-inset-field"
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
}: {
  projectId: string;
  sessionId: string;
  row: AgentArtifactRow;
  target: TargetRead | undefined;
  preview: PreviewEntry | undefined;
  loadingTarget: boolean;
  applying: boolean;
}) {
  const apply = useArtifactsStore((state) => state.apply);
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
      {unavailable ? <p role="status" className="text-orange">{unavailable}</p> : null}
      <ul className="max-h-64 overflow-y-auto rounded-control bg-inset px-2 py-1.5 font-mono text-[11px] leading-4">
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
