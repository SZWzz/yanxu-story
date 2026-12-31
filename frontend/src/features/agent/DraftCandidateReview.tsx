import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { recoveryStore } from '../../services/recovery';
import {
  applyDraftCandidate,
  fetchDraftCandidate,
  fetchStoryChapter,
  rejectDraftCandidate,
  saveDraftCandidate,
  type DraftCandidateView,
  type StoryChapterRow,
} from '../../services/story';
import { cn } from '../../lib/utils';
import { composeParagraphSelection, paragraphDiff, type ParagraphReviewDiff } from '../../domain/diff';
import {
  candidateRecoveryDocumentId,
  draftRecoveryDecision,
  normalizeRecoveryRecord,
} from '../../domain/recovery';
import { documentWriteBlockers } from '../../domain/documentWriteBlockers';
import { ChapterNext } from '../chapters/ChapterNext';
import { chapterWritten } from '../../state/chapterWrite';
import { useChapterReadVersions } from '../../state/chapterReadVersions';
import { notifyChapterWorkflow } from '../../state/chapterWorkflowChanges';
import {
  candidateDraftDirty,
  candidateIdentityKey,
  useCandidateReviewDrafts,
} from '../../state/candidateReviewDrafts';

export { documentWriteBlockers };

type LoadedReview = {
  candidate: DraftCandidateView;
  chapter: StoryChapterRow & { content: string };
  diff: ParagraphReviewDiff;
};

type LoadState =
  | { state: 'loading' }
  | { state: 'failed'; message: string }
  | { state: 'ready'; value: LoadedReview };

const CHANGE_LABEL: Record<string, string> = {
  replace: '替换',
  split: '拆分',
  merge: '合并',
  insert: '新增',
  delete: '删除',
  move: '移动',
};
const CHANGE_PAGE_SIZE = 50;
const REVIEW_REQUEST_MAX_BYTES = 512 * 1024;

function failureMessage(result: { kind: string; detail?: string; message?: string }): string {
  return result.kind === 'refused'
    ? result.message ?? '暂时不能这样修改，请刷新候选稿后再试。'
    : result.detail ?? '无法完成这次操作。';
}

function isFresh(value: LoadedReview): boolean {
  const { candidate, chapter } = value;
  return candidate.status === 'staged'
    && candidate.freshness?.state === 'fresh'
    && candidate.base_revision_id === chapter.current_revision_id
    && (!candidate.source_review?.body_hash || candidate.source_review.body_hash === chapter.content_hash)
    && (!candidate.source_review?.chapter_revision_id
      || candidate.source_review.chapter_revision_id === chapter.current_revision_id);
}

function hasSavedWorkingCopy(candidate: DraftCandidateView): boolean {
  return candidate.has_working_copy === true
    || (typeof candidate.original_content_hash === 'string'
      && candidate.content_hash !== candidate.original_content_hash);
}

function acceptedIdsForSavedCandidate(candidate: DraftCandidateView, diff: ParagraphReviewDiff): Set<string> {
  if (diff.coarse) return new Set();
  return hasSavedWorkingCopy(candidate) ? new Set(diff.changes.map((change) => change.id)) : new Set();
}

function initialPendingContent(candidate: DraftCandidateView, diff: ParagraphReviewDiff): string {
  return diff.coarse || hasSavedWorkingCopy(candidate)
    ? candidate.content
    : composeParagraphSelection(diff, new Set());
}

function previewHashForContent(candidate: DraftCandidateView, content: string): string | null {
  return content === candidate.content ? candidate.content_hash ?? null : null;
}

export function DraftCandidateReview({
  projectId,
  chapterId,
  candidateId,
  expectedRunId,
  onClose,
  onApplied,
}: {
  projectId: string;
  chapterId: string;
  candidateId: string;
  expectedRunId?: string;
  onClose?: () => void;
  onApplied?: (candidateId: string) => void;
}) {
  const [load, setLoad] = useState<LoadState>({ state: 'loading' });
  const [saving, setSaving] = useState(false);
  const [rejecting, setRejecting] = useState(false);
  const [confirmReject, setConfirmReject] = useState(false);
  const [activeTab, setActiveTab] = useState<'paragraphs' | 'preview'>('paragraphs');
  const [remoteChanged, setRemoteChanged] = useState(false);
  const [applying, setApplying] = useState(false);
  const [unknownApply, setUnknownApply] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [page, setPage] = useState(0);
  const loadEpoch = useRef(0);
  const identity = useMemo(() => ({ projectId, chapterId, candidateId }), [projectId, chapterId, candidateId]);
  const identityKey = candidateIdentityKey(identity);
  const chapterVersion = useChapterReadVersions(state => state.epochFor(identity));
  const lastVersion = useRef(chapterVersion);
  const draft = useCandidateReviewDrafts((state) => state.drafts[identityKey] ?? null);
  const receiveDraft = useCandidateReviewDrafts((state) => state.receive);
  const editDraft = useCandidateReviewDrafts((state) => state.edit);
  const undoDraft = useCandidateReviewDrafts((state) => state.undo);
  const settleDraft = useCandidateReviewDrafts((state) => state.settle);
  const restoreDraft = useCandidateReviewDrafts((state) => state.restore);

  const belongs = useCallback((candidate: DraftCandidateView) =>
    candidate.id === candidateId && (!candidate.project_id || candidate.project_id === projectId)
    && (candidate.chapter_id === chapterId || (!candidate.chapter_id && expectedRunId === undefined && !onApplied))
    && (expectedRunId === undefined || candidate.narrative_run_id === expectedRunId),
  [candidateId, chapterId, expectedRunId, onApplied, projectId]);

  const reload = useCallback(async (recheckWrite = false) => {
    const epoch = ++loadEpoch.current;
    setLoad({ state: 'loading' });
    setMessage(null);
    try {
      const [candidateResult, chapterResult] = await Promise.all([
        fetchDraftCandidate(projectId, candidateId),
        fetchStoryChapter(projectId, chapterId),
      ]);
      if (loadEpoch.current !== epoch) return;
      if (candidateResult.kind !== 'ok') {
        setLoad({ state: 'failed', message: `无法读取修稿候选：${failureMessage(candidateResult)}` });
        return;
      }
      if (chapterResult.kind !== 'ok') {
        setLoad({ state: 'failed', message: `无法读取原稿章节：${failureMessage(chapterResult)}` });
        return;
      }
      const candidate = candidateResult.candidate;
      const chapter = chapterResult.chapter;
      if (chapter.id !== chapterId || chapter.project_id !== projectId || !belongs(candidate)) {
        setLoad({ state: 'failed', message: '候选稿与本章记录不符，请刷新成果列表。' });
        return;
      }
      const diff = paragraphDiff(chapter.content, candidate.content);
      const nextAccepted = acceptedIdsForSavedCandidate(candidate, diff);
      const nextContent = initialPendingContent(candidate, diff);
      const decision = receiveDraft(identity, {
        baseCandidateHash: candidate.content_hash ?? '',
        baseContent: nextContent,
        baseAcceptedIds: [...nextAccepted],
        baseManualEdit: false,
        content: nextContent,
        acceptedIds: [...nextAccepted],
        manualEdit: false,
        previewHash: nextContent === candidate.content ? candidate.content_hash ?? null : null,
      }, { content_hash: candidate.content_hash ?? '' });
      setLoad({ state: 'ready', value: { candidate, chapter, diff } });
      setRemoteChanged(decision === 'compare-remote');
      setPage(0);
      if (recheckWrite && candidate.status === 'applied') {
        chapterWritten(projectId, chapterId, chapter.note_path);
        setMessage('已重新读取候选并确认修订已写入章节。');
      }
    } catch {
      if (loadEpoch.current === epoch) setLoad({ state: 'failed', message: '读取候选或章节时发生意外错误。' });
    }
  }, [belongs, candidateId, chapterId, identity, projectId, receiveDraft]);

  useEffect(() => {
    void reload();
    return () => { loadEpoch.current += 1; };
  }, [reload]);

  const ready = load.state === 'ready' ? load.value : null;
  const pendingContent = draft?.content ?? '';
  const acceptedIds = useMemo(() => new Set(draft?.acceptedIds ?? []), [draft?.acceptedIds]);
  const manualEdit = draft?.manualEdit ?? false;
  const previewHash = draft?.previewHash ?? null;
  const undoDepth = draft?.undo.length ?? 0;
  const stale = ready ? ready.candidate.status === 'stale' || (ready.candidate.status === 'staged' && !isFresh(ready)) : true;
  const resolved = ready?.candidate.status === 'applied' || ready?.candidate.status === 'rejected';
  const dirty = draft ? candidateDraftDirty(draft) : false;
  const recoveryKey = candidateRecoveryDocumentId(chapterId, candidateId);

  useEffect(() => {
    if (ready?.candidate.status === 'applied') onApplied?.(candidateId);
  }, [ready?.candidate.status, candidateId, onApplied]);

  useEffect(() => {
    if (lastVersion.current === chapterVersion || saving || applying || rejecting) return;
    lastVersion.current = chapterVersion;
    if (!resolved) void reload();
  }, [chapterVersion, reload, resolved, saving, applying, rejecting]);

  // 整页刷新后把上次未保存的工作副本放回 owner。基础 hash 不同就不假装能安全
  // 恢复：仍然保留本地文字，但让作者比较后再决定（不静默 rebase）。
  useEffect(() => {
    if (load.state !== 'ready') return;
    const value = load.value;
    let active = true;
    void recoveryStore
      .load(projectId, recoveryKey)
      .then((row) => {
        const currentDraft = useCandidateReviewDrafts.getState().read(identity);
        if (!active || (currentDraft && candidateDraftDirty(currentDraft))) return;
        const local = normalizeRecoveryRecord(row);
        if (!local || local.kind !== 'candidate') return;
        const decision = draftRecoveryDecision(local, {
          content: value.candidate.content,
          fingerprint: value.candidate.content_hash ?? '',
        });
        if (decision.kind === 'none' || decision.kind === 'discard') return;
        restoreDraft(identity, local.draft);
        setMessage(decision.kind === 'restore'
          ? '已恢复上次未保存的候选稿修改。'
          : '本机还有一份基于其他版本的未保存草稿，请先对比内容再决定。');
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [identity, load, projectId, recoveryKey, restoreDraft]);

  // 把脏工作副本镜像进同一个 recovery owner（防抖）；重新变干净时删掉，
  // 陈旧副本不会反过来遮住服务端版本。
  useEffect(() => {
    if (!ready || !draft) return;
    if (!candidateDraftDirty(draft)) {
      void recoveryStore.remove(projectId, recoveryKey).catch(() => {});
      return;
    }
    const timer = setTimeout(() => {
      void recoveryStore
        .save({
          kind: 'candidate',
          projectId,
          documentId: recoveryKey,
          path: '',
          draft: draft.content,
          baseFingerprint: draft.baseCandidateHash,
          savedAt: new Date().toISOString(),
          chapterId,
          candidateId,
        })
        .catch(() => {});
    }, 600);
    return () => clearTimeout(timer);
  }, [candidateId, chapterId, draft, projectId, ready, recoveryKey]);
  const saveBytes = ready
    ? new TextEncoder().encode(JSON.stringify({
      content: pendingContent,
      expected_content_hash: ready.candidate.content_hash ?? '',
      expected_revision_id: ready.chapter.current_revision_id,
    })).byteLength
    : 0;
  const withinRequestLimit = saveBytes <= REVIEW_REQUEST_MAX_BYTES;
  const canSave = Boolean(ready)
    && ready?.candidate.status === 'staged'
    && !stale
    && !saving
    && !applying
    && !unknownApply
    && dirty
    && withinRequestLimit
    && Boolean(ready?.candidate.content_hash);
  const canApply = Boolean(ready)
    && ready?.candidate.status === 'staged'
    && !stale
    && !dirty
    && !saving
    && !applying
    && !unknownApply
    && Boolean(previewHash)
    && previewHash === ready?.candidate.content_hash;
  const changeCount = ready?.diff.changes.length ?? 0;
  const pageCount = Math.max(1, Math.ceil(changeCount / CHANGE_PAGE_SIZE));
  const visibleChanges = ready?.diff.changes.slice(page * CHANGE_PAGE_SIZE, (page + 1) * CHANGE_PAGE_SIZE) ?? [];

  const toggleAccepted = (changeId: string, accepted: boolean) => {
    if (!ready || manualEdit || stale || ready.candidate.status !== 'staged') return;
    const next = new Set(acceptedIds);
    if (accepted) next.add(changeId);
    else next.delete(changeId);
    const content = composeParagraphSelection(ready.diff, next);
    editDraft(identity, {
      acceptedIds: [...next],
      content,
      previewHash: previewHashForContent(ready.candidate, content),
      pushUndo: true,
    });
    setMessage(null);
  };

  const setAllAccepted = (acceptAll: boolean) => {
    if (!ready || manualEdit || stale || ready.candidate.status !== 'staged') return;
    const next = acceptAll ? new Set(ready.diff.changes.map((change) => change.id)) : new Set<string>();
    const content = composeParagraphSelection(ready.diff, next);
    editDraft(identity, {
      acceptedIds: [...next],
      content,
      previewHash: previewHashForContent(ready.candidate, content),
      pushUndo: true,
    });
    setMessage(null);
  };

  const rejectCandidate = async () => {
    if (!ready || resolved || rejecting) return;
    setRejecting(true);
    setMessage(null);
    try {
      const result = await rejectDraftCandidate(projectId, candidateId);
      if (result.kind === 'ok') {
        setLoad({ state: 'ready', value: { ...ready, candidate: { ...ready.candidate, status: 'rejected' } } });
        setConfirmReject(false);
        void recoveryStore.remove(projectId, recoveryKey).catch(() => {});
        setMessage('候选已放弃，未改动章节正文。');
        notifyChapterWorkflow(projectId, 'narrative', chapterId);
        return;
      }
      setMessage(`放弃候选失败：${failureMessage(result)}`);
    } catch {
      setMessage('放弃候选结果未确认，请刷新后核对。');
    } finally {
      setRejecting(false);
    }
  };

  const editManually = (content: string) => {
    if (!ready || stale || ready.candidate.status !== 'staged') return;
    editDraft(identity, {
      content,
      manualEdit: true,
      previewHash: previewHashForContent(ready.candidate, content),
      pushUndo: true,
    });
    setMessage(null);
  };

  const undo = () => {
    if (!undoDepth) return;
    undoDraft(identity);
    setMessage(null);
  };

  const discardManualEdit = () => {
    if (!ready) return;
    const content = composeParagraphSelection(ready.diff, acceptedIds);
    editDraft(identity, {
      content,
      manualEdit: false,
      previewHash: previewHashForContent(ready.candidate, content),
      pushUndo: true,
    });
    setMessage(null);
  };

  const save = async () => {
    if (!ready || !canSave || !draft) return;
    setSaving(true);
    setMessage(null);
    const sentGeneration = draft.generation;
    const sentAccepted = [...draft.acceptedIds];
    const sentManualEdit = draft.manualEdit;
    const confirmSave = (updated: DraftCandidateView, confirmedMessage: string) => {
      setLoad({ state: 'ready', value: { ...ready, candidate: updated } });
      const settled = settleDraft(identity, sentGeneration, {
        previewHash: updated.content_hash,
        baseCandidateHash: updated.content_hash ?? '',
        baseContent: draft.content,
        baseAcceptedIds: sentAccepted,
        baseManualEdit: sentManualEdit,
      });
      setRemoteChanged(false);
      setMessage(settled ? confirmedMessage : '已保存上一版。你刚刚又改了内容，请再保存一次。');
      notifyChapterWorkflow(projectId, 'narrative', chapterId);
    };
    try {
      const content = draft.content;
      const result = await saveDraftCandidate(projectId, candidateId, {
        content,
        expected_content_hash: ready.candidate.content_hash ?? '',
        expected_revision_id: ready.chapter.current_revision_id,
      });
      if (result.kind === 'ok' && result.receipt.id === candidateId && result.receipt.status === 'staged' &&
          result.receipt.base_revision_id === ready.chapter.current_revision_id) {
        const updated = {
          ...ready.candidate,
          content,
          content_hash: result.receipt.content_hash,
          base_revision_id: result.receipt.base_revision_id,
          updated_at: result.receipt.updated_at,
          has_working_copy: result.receipt.has_working_copy,
          freshness: result.receipt.freshness,
        };
        confirmSave(updated, '');
        return;
      }
      if (result.kind === 'unknown-outcome' || result.kind === 'ok') {
        const reconciled = await fetchDraftCandidate(projectId, candidateId);
        if (reconciled.kind === 'ok' && belongs(reconciled.candidate)) {
          if (reconciled.candidate.content === content && reconciled.candidate.content_hash &&
              reconciled.candidate.status === 'staged' && reconciled.candidate.base_revision_id === ready.chapter.current_revision_id) {
            confirmSave(reconciled.candidate, '已重新读取候选并确认刚才的保存结果。');
            return;
          }
          setLoad({ state: 'ready', value: { ...ready, candidate: reconciled.candidate } });
        }
        editDraft(identity, { previewHash: null });
        setMessage('保存结果尚未确认。当前编辑仍保留在本页，请刷新候选后核对。');
        return;
      }
      editDraft(identity, { previewHash: null });
      setMessage(`保存未完成：${failureMessage(result)}`);
    } catch {
      editDraft(identity, { previewHash: null });
      setMessage('保存结果未知。请刷新候选状态核对后再继续。');
    } finally {
      setSaving(false);
    }
  };

  const apply = async () => {
    if (!ready || !canApply) return;
    const blocked = documentWriteBlockers(ready.chapter.note_path);
    if (blocked) {
      setMessage(blocked);
      return;
    }
    setApplying(true);
    setMessage(null);
    try {
      const latest = await fetchStoryChapter(projectId, chapterId);
      if (latest.kind !== 'ok') {
        editDraft(identity, { previewHash: null });
        setMessage(`无法重新核对章节版本，未写入：${failureMessage(latest)}`);
        return;
      }
      if (
        latest.chapter.id !== chapterId || latest.chapter.project_id !== projectId
        || latest.chapter.current_revision_id !== ready.chapter.current_revision_id
        || latest.chapter.content_hash !== ready.chapter.content_hash
      ) {
        setLoad({ state: 'ready', value: { ...ready, chapter: latest.chapter } });
        editDraft(identity, { previewHash: null });
        setMessage('章节版本已变化；请重新载入候选并核对新的预览。');
        return;
      }
      const result = await applyDraftCandidate(projectId, candidateId, {
        expected_revision_id: ready.chapter.current_revision_id,
        expected_candidate_hash: ready.candidate.content_hash ?? '',
      });
      if (result.kind === 'ok' && result.receipt.draft.id === candidateId && result.receipt.draft.status === 'applied'
          && result.receipt.chapter.id === chapterId) {
        setLoad({ state: 'ready', value: { ...ready, candidate: { ...ready.candidate, status: 'applied',
          applied_revision_id: result.receipt.draft.applied_revision_id } } });
        chapterWritten(projectId, chapterId, latest.chapter.note_path);
        void recoveryStore.remove(projectId, recoveryKey).catch(() => {});
        setMessage('修订已写入章节。');
        return;
      }
      if (result.kind === 'unknown-outcome' || result.kind === 'ok') {
        setUnknownApply(true);
        const reconciled = await fetchDraftCandidate(projectId, candidateId);
        if (reconciled.kind === 'ok' && belongs(reconciled.candidate) && reconciled.candidate.status === 'applied') {
          setLoad({ state: 'ready', value: { ...ready, candidate: reconciled.candidate } });
          chapterWritten(projectId, chapterId, latest.chapter.note_path);
          void recoveryStore.remove(projectId, recoveryKey).catch(() => {});
          setMessage('已重新读取候选并确认修订已写入章节。');
          return;
        }
        setMessage('写入结果未知；已核对候选状态，仍无法确认。请检查章节正文后再处理。');
        return;
      }
      editDraft(identity, { previewHash: null });
      setMessage(`未写入章节：${failureMessage(result)}`);
    } catch {
      setUnknownApply(true);
      setMessage('写入结果未知。请先检查章节正文和候选稿状态，避免重复修改。');
    } finally {
      setApplying(false);
    }
  };

  return (
    <section className="mt-3 rounded-control border border-line bg-surface p-3" aria-label="修稿候选审阅">
      <header className="flex flex-wrap items-center gap-2">
        <h4 className="text-ui font-semibold text-ink">
          {resolved ? '修稿候选（已处理）' : unknownApply ? '修稿候选（写入待核对）' : '修稿候选（尚未应用）'}
        </h4>
        {ready && !resolved && !unknownApply && !ready.diff.coarse && ready.diff.changes.length > 0 ? (
          <div className="flex flex-wrap items-center gap-1">
            <Button size="xs" variant="quiet" disabled={stale || manualEdit || saving || applying} onClick={() => setAllAccepted(true)}>
              全部接受
            </Button>
            <Button size="xs" variant="quiet" disabled={stale || manualEdit || saving || applying} onClick={() => setAllAccepted(false)}>
              全部取消
            </Button>
          </div>
        ) : null}
        {ready?.candidate.status === 'staged' && !unknownApply ? (
          confirmReject ? (
            <div className="flex items-center gap-1">
              <Button size="xs" variant="danger" disabled={rejecting} onClick={() => { void rejectCandidate(); }}>
                {rejecting ? '正在放弃…' : '确认放弃'}
              </Button>
              <Button size="xs" variant="quiet" disabled={rejecting} onClick={() => setConfirmReject(false)}>
                取消
              </Button>
            </div>
          ) : (
            <Button size="xs" variant="quiet" className="text-red" disabled={saving || applying} onClick={() => setConfirmReject(true)}>
              放弃此候选
            </Button>
          )
        ) : null}
        <Button className="ml-auto" size="sm" variant="quiet" onClick={() => { void reload(!resolved); }}
          disabled={load.state === 'loading' || saving || applying || rejecting}>
          刷新候选和章节
        </Button>
        {onClose ? <Button size="sm" variant="quiet" onClick={onClose}>收起</Button> : null}
      </header>

      {load.state === 'loading' ? <p className="mt-2 text-ui text-ink-3" role="status">读取候选和章节正文…</p> : null}
      {load.state === 'failed' ? <p className="mt-2 text-ui text-red" role="alert">{load.message}</p> : null}

      {ready ? (
        <>
          {ready.candidate.status === 'applied' && <ChapterNext receipt projectId={projectId} chapterId={chapterId}
            title={ready.chapter.title} path={ready.chapter.note_path}
            revisionId={typeof ready.candidate.applied_revision_id === 'string' ? ready.candidate.applied_revision_id : undefined} />}
          {resolved ? (
            <p className="mt-2 text-ui text-ink-3" role="status">
              {ready.candidate.status === 'rejected' ? '候选已放弃，当前为只读。' : '候选已处理，当前为只读。'}
            </p>
          ) : null}
          {stale ? (
            <p className="mt-2 rounded-control bg-inset p-2 text-ui text-orange" role="alert">
              章节版本已变化或来源无法确认。此候选稿只能查看，不能保存或写入正文。
            </p>
          ) : null}
          {remoteChanged ? (
            <p className="mt-2 rounded-control bg-inset p-2 text-ui text-orange" role="status">
              候选稿已有新版本；已保留你的本地编辑，请比较后再决定。
            </p>
          ) : null}
          {ready.diff.coarse ? (
            <p className="mt-2 rounded-control bg-inset p-2 text-ui text-orange" role="status">
              正文较长，已切换为全文手动编辑模式；单次保存容量有限，超长时请适当精简后保存。
            </p>
          ) : null}

          <div className="mt-3 flex items-center gap-1 border-b border-line pb-2" role="tablist" aria-label="审阅视图切换">
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === 'paragraphs'}
              onClick={() => setActiveTab('paragraphs')}
              className={cn(
                'rounded-control px-3 py-1.5 text-ui font-medium transition-colors',
                activeTab === 'paragraphs' ? 'bg-accent-tint text-accent-ink' : 'text-ink-2 hover:bg-hover hover:text-ink',
              )}
            >
              逐段审阅
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === 'preview'}
              onClick={() => setActiveTab('preview')}
              className={cn(
                'rounded-control px-3 py-1.5 text-ui font-medium transition-colors',
                activeTab === 'preview' ? 'bg-accent-tint text-accent-ink' : 'text-ink-2 hover:bg-hover hover:text-ink',
              )}
            >
              合并后全文预览与微调
            </button>
          </div>

          <div hidden={activeTab !== 'paragraphs'}>
            {!ready.diff.coarse && ready.diff.changes.length > 0 ? (
              <section className="mt-3" aria-label="段落修改选择">
                <div className="flex flex-wrap items-center gap-2">
                  <h5 className="text-ui font-semibold text-ink">逐段采用或保留</h5>
                  <span className="text-ui text-ink-3">
                    默认保留原稿；勾选即采用对应修改。
                  </span>
                </div>
                <div className="mt-2 grid gap-2" data-testid="candidate-diff-rows">
                  {visibleChanges.map((change, index) => {
                    const absoluteIndex = page * CHANGE_PAGE_SIZE + index + 1;
                    const label = CHANGE_LABEL[change.kind] ?? '修改';
                    const excerpt = (change.draftText || change.originalText).replace(/\s+/gu, ' ').slice(0, 70);
                    const acceptsChange = acceptedIds.has(change.id);
                    return (
                      <article
                        key={change.id}
                        data-testid="candidate-diff-row"
                        data-change-kind={change.kind}
                        data-accepted={acceptsChange}
                        className={cn(
                          'overflow-hidden rounded-card border bg-surface shadow-hairline transition-colors',
                          acceptsChange ? 'border-accent/40' : 'border-line',
                        )}
                      >
                        <label className="flex min-h-11 cursor-pointer items-center gap-2 px-3 py-2 text-ui text-ink">
                          <input
                            type="checkbox"
                            aria-label={`接受修稿：${label}第 ${absoluteIndex} 处`}
                            checked={acceptedIds.has(change.id)}
                            disabled={stale || resolved || unknownApply || manualEdit || saving || applying}
                            onChange={(event) => toggleAccepted(change.id, event.currentTarget.checked)}
                          />
                          <span className="min-w-0 flex-1">接受修稿：{label}{change.kind === 'move' ? '段落移动' : '段落'} · {excerpt || '空段落'}</span>
                          <span className={cn(
                            'shrink-0 rounded-chip px-2 py-0.5 text-meta tabular-nums',
                            acceptsChange ? 'bg-accent-tint text-accent-ink' : 'bg-inset text-ink-3',
                          )}>
                            {acceptsChange ? '将采用' : '保留原稿'}
                          </span>
                        </label>
                        <details className="border-t border-line text-ui">
                          <summary className="cursor-pointer px-3 py-2 text-ink-3">查看原稿与修稿</summary>
                          <div className="grid gap-2 border-t border-line bg-inset p-2 md:grid-cols-2" aria-label={`第 ${absoluteIndex} 处改动对比`}>
                            <section className="min-w-0 overflow-hidden rounded-control border border-red/20 bg-red-tint/35">
                              <h6 className="border-b border-red/15 px-2.5 py-1.5 text-meta font-medium text-red">原稿段落</h6>
                              <pre className="max-h-40 overflow-auto whitespace-pre-wrap break-words px-2.5 py-2 text-ui leading-5 text-ink-2">{change.originalText || '（无原段）'}</pre>
                            </section>
                            <section className="min-w-0 overflow-hidden rounded-control border border-green/20 bg-green-tint/35">
                              <h6 className="border-b border-green/15 px-2.5 py-1.5 text-meta font-medium text-green">修稿段落</h6>
                              <pre className="max-h-40 overflow-auto whitespace-pre-wrap break-words px-2.5 py-2 text-ui leading-5 text-ink-2">{change.draftText || '（无修稿段）'}</pre>
                            </section>
                          </div>
                        </details>
                      </article>
                    );
                  })}
                </div>
                {pageCount > 1 ? (
                  <div className="mt-2 flex items-center gap-2">
                    <Button size="sm" variant="quiet" disabled={page === 0} onClick={() => setPage((value) => value - 1)}>上页</Button>
                    <span className="font-mono numeric text-ui text-ink-3">第 {page + 1} / {pageCount} 页 · 共 {changeCount} 处</span>
                    <Button size="sm" variant="quiet" disabled={page + 1 >= pageCount} onClick={() => setPage((value) => value + 1)}>下页</Button>
                  </div>
                ) : null}
                {manualEdit && !stale && !resolved && !unknownApply ? (
                  <p className="mt-2 flex flex-wrap items-center gap-2 text-ui text-ink-3">
                    手工编辑已保留；段落选择暂时锁定。
                    <Button size="xs" variant="quiet" onClick={discardManualEdit}>放弃手工编辑并重算段落选择</Button>
                  </p>
                ) : null}
              </section>
            ) : !ready.diff.coarse ? (
              <p className="mt-3 text-ui text-ink-3">未检测到段落差异，可切换到「合并后全文预览与微调」查看。</p>
            ) : null}
          </div>

          <div className={cn(activeTab !== 'preview' && !ready.diff.coarse && 'hidden')}>
            <label className="mt-3 block text-ui font-semibold text-ink" htmlFor={`candidate-editor-${candidateId}`}>
              混合修订正文
            </label>
            <textarea
              id={`candidate-editor-${candidateId}`}
              aria-label="混合修订正文"
              className="mt-1 min-h-64 w-full resize-y rounded-control border border-line bg-inset px-3 py-2 font-mono text-ui leading-6 text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
              value={pendingContent}
              disabled={stale || resolved || unknownApply || saving || applying}
              onChange={(event) => editManually(event.currentTarget.value)}
            />
          </div>

          {message ? <p className="mt-2 text-ui text-ink-2" role="status">{message}</p> : null}
          {dirty && !withinRequestLimit ? (
            <p className="mt-2 text-ui text-red" role="alert">稿件太长，无法一次保存。本机保留了全文，请精简后再试。</p>
          ) : null}
          {!resolved && !unknownApply && !stale && (!dirty && previewHash && previewHash === ready.candidate.content_hash ? (
            <p className="mt-2 text-ui text-green" role="status">修改稿已保存，可点击「确认并写入正文」。</p>
          ) : (
            <p className="mt-2 text-ui text-ink-3" role="status">当前结果尚未保存，请先保存混合稿后再写入正文。</p>
          ))}

          {!resolved && !unknownApply && <>
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <Button size="sm" variant="quiet" disabled={stale || !undoDepth || saving || applying} onClick={undo}>撤销上一步</Button>
            <Button size="sm" variant="quiet" disabled={!canSave} onClick={() => { void save(); }}>
              {saving ? '正在保存…' : '保存混合稿'}
            </Button>
            <Button size="sm" variant="accent" disabled={!canApply} onClick={() => { void apply(); }}>
              {applying ? '正在核对并写入…' : '确认并写入正文'}
            </Button>
          </div>
          <p className="mt-2 text-meta text-ink-3">
            写入前会再次核对章节是否为最新版本。
          </p>
          </>}
        </>
      ) : null}
    </section>
  );
}
