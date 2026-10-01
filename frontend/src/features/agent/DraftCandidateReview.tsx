import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { Button } from '../../components/ui/Button';
import {
  applyDraftCandidate,
  fetchDraftCandidate,
  fetchStoryChapter,
  saveDraftCandidate,
  type DraftCandidateView,
  type StoryChapterRow,
} from '../../services/story';
import { cn } from '../../lib/utils';
import { composeParagraphSelection, paragraphDiff, type ParagraphReviewDiff } from '../../domain/diff';

type LoadedReview = {
  candidate: DraftCandidateView;
  chapter: StoryChapterRow & { content: string };
  diff: ParagraphReviewDiff;
};

type EditSnapshot = {
  content: string;
  acceptedIds: string[];
  manualEdit: boolean;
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
    ? result.message ?? '服务端拒绝了这次操作。'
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
  onClose,
}: {
  projectId: string;
  chapterId: string;
  candidateId: string;
  onClose?: () => void;
}) {
  const [load, setLoad] = useState<LoadState>({ state: 'loading' });
  const [pendingContent, setPendingContent] = useState('');
  const [acceptedIds, setAcceptedIds] = useState<Set<string>>(new Set());
  const [manualEdit, setManualEdit] = useState(false);
  const [undoHistory, setUndoHistory] = useState<EditSnapshot[]>([]);
  const [previewHash, setPreviewHash] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [applying, setApplying] = useState(false);
  const [unknownApply, setUnknownApply] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [comparisonSide, setComparisonSide] = useState<'original' | 'draft'>('original');
  const [page, setPage] = useState(0);
  const loadEpoch = useRef(0);

  const reload = useCallback(async () => {
    const epoch = ++loadEpoch.current;
    setLoad({ state: 'loading' });
    setMessage(null);
    setUnknownApply(false);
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
      const diff = paragraphDiff(chapter.content, candidate.content);
      const nextAccepted = acceptedIdsForSavedCandidate(candidate, diff);
      const nextContent = initialPendingContent(candidate, diff);
      const value = { candidate, chapter, diff };
      setLoad({ state: 'ready', value });
      setAcceptedIds(nextAccepted);
      setPendingContent(nextContent);
      setManualEdit(false);
      setUndoHistory([]);
      setPreviewHash(nextContent === candidate.content ? candidate.content_hash ?? null : null);
      setPage(0);
    } catch {
      if (loadEpoch.current === epoch) setLoad({ state: 'failed', message: '读取候选或章节时发生意外错误。' });
    }
  }, [candidateId, chapterId, projectId]);

  useEffect(() => {
    void reload();
    return () => { loadEpoch.current += 1; };
  }, [reload]);

  const ready = load.state === 'ready' ? load.value : null;
  const stale = ready ? ready.candidate.status === 'staged' && !isFresh(ready) : true;
  const resolved = Boolean(ready && ready.candidate.status !== 'staged');
  const dirty = ready ? pendingContent !== initialPendingContent(ready.candidate, ready.diff) : false;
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
  const currentPreview = useMemo(() => ready && previewHash === ready.candidate.content_hash
    ? ready.candidate.content
    : null, [previewHash, ready]);

  const rememberEdit = () => {
    setUndoHistory((previous) => [
      ...previous.slice(-49),
      { content: pendingContent, acceptedIds: [...acceptedIds], manualEdit },
    ]);
  };

  const toggleAccepted = (changeId: string, accepted: boolean) => {
    if (!ready || manualEdit || stale || ready.candidate.status !== 'staged') return;
    rememberEdit();
    const next = new Set(acceptedIds);
    if (accepted) next.add(changeId);
    else next.delete(changeId);
    const content = composeParagraphSelection(ready.diff, next);
    setAcceptedIds(next);
    setPendingContent(content);
    setPreviewHash(previewHashForContent(ready.candidate, content));
    setMessage(null);
  };

  const editManually = (content: string) => {
    if (!ready || stale || ready.candidate.status !== 'staged') return;
    rememberEdit();
    setPendingContent(content);
    setManualEdit(true);
    setPreviewHash(previewHashForContent(ready.candidate, content));
    setMessage(null);
  };

  const undo = () => {
    const previous = undoHistory[undoHistory.length - 1];
    if (!previous) return;
    setUndoHistory((stack) => stack.slice(0, -1));
    setPendingContent(previous.content);
    setAcceptedIds(new Set(previous.acceptedIds));
    setManualEdit(previous.manualEdit);
    setPreviewHash(previous.content === ready?.candidate.content ? ready.candidate.content_hash ?? null : null);
    setMessage(null);
  };

  const discardManualEdit = () => {
    if (!ready) return;
    rememberEdit();
    const content = composeParagraphSelection(ready.diff, acceptedIds);
    setPendingContent(content);
    setManualEdit(false);
    setPreviewHash(content === ready.candidate.content ? ready.candidate.content_hash ?? null : null);
    setMessage(null);
  };

  const save = async () => {
    if (!ready || !canSave) return;
    setSaving(true);
    setMessage(null);
    try {
      const content = pendingContent;
      const result = await saveDraftCandidate(projectId, candidateId, {
        content,
        expected_content_hash: ready.candidate.content_hash ?? '',
        expected_revision_id: ready.chapter.current_revision_id,
      });
      if (result.kind === 'ok') {
        const updated = {
          ...ready.candidate,
          content,
          content_hash: result.receipt.content_hash,
          base_revision_id: result.receipt.base_revision_id,
          updated_at: result.receipt.updated_at,
          has_working_copy: result.receipt.has_working_copy,
          freshness: result.receipt.freshness,
        };
        setLoad({ state: 'ready', value: { ...ready, candidate: updated } });
        setPreviewHash(result.receipt.content_hash);
        setMessage('混合稿已保存；下方预览绑定当前候选 hash 和章节版本。');
        return;
      }
      if (result.kind === 'unknown-outcome') {
        const reconciled = await fetchDraftCandidate(projectId, candidateId);
        if (reconciled.kind === 'ok' && reconciled.candidate.content === content) {
          setLoad({ state: 'ready', value: { ...ready, candidate: reconciled.candidate } });
          setPreviewHash(reconciled.candidate.content_hash ?? null);
          setMessage('已重新读取候选并确认刚才的保存结果。');
          return;
        }
        if (reconciled.kind === 'ok') {
          setLoad({ state: 'ready', value: { ...ready, candidate: reconciled.candidate } });
        }
        setPreviewHash(null);
        setMessage('保存结果尚未确认。当前编辑仍保留在本页，已读取最新候选版本；检查后可再次保存。');
        return;
      }
      setPreviewHash(null);
      setMessage(`保存未完成：${failureMessage(result)}`);
    } catch {
      setPreviewHash(null);
      setMessage('保存结果未知。请刷新候选状态核对后再继续。');
    } finally {
      setSaving(false);
    }
  };

  const apply = async () => {
    if (!ready || !canApply) return;
    setApplying(true);
    setMessage(null);
    try {
      const latest = await fetchStoryChapter(projectId, chapterId);
      if (latest.kind !== 'ok') {
        setPreviewHash(null);
        setMessage(`无法重新核对章节版本，未写入：${failureMessage(latest)}`);
        return;
      }
      if (
        latest.chapter.current_revision_id !== ready.chapter.current_revision_id
        || latest.chapter.content_hash !== ready.chapter.content_hash
      ) {
        setLoad({ state: 'ready', value: { ...ready, chapter: latest.chapter } });
        setPreviewHash(null);
        setMessage('章节版本已变化；请重新载入候选并核对新的预览。');
        return;
      }
      const result = await applyDraftCandidate(projectId, candidateId, {
        expected_revision_id: ready.chapter.current_revision_id,
        expected_candidate_hash: ready.candidate.content_hash ?? '',
      });
      if (result.kind === 'ok') {
        setLoad({ state: 'ready', value: { ...ready, candidate: { ...ready.candidate, status: 'applied' } } });
        setMessage('修订已写入章节。');
        return;
      }
      if (result.kind === 'unknown-outcome') {
        setUnknownApply(true);
        const reconciled = await fetchDraftCandidate(projectId, candidateId);
        if (reconciled.kind === 'ok' && reconciled.candidate.status === 'applied') {
          setLoad({ state: 'ready', value: { ...ready, candidate: reconciled.candidate } });
          setMessage('已重新读取候选并确认修订已写入章节。');
          return;
        }
        setMessage('写入结果未知；已核对候选状态，仍无法确认。请检查章节正文后再处理。');
        return;
      }
      setPreviewHash(null);
      setMessage(`未写入章节：${failureMessage(result)}`);
    } catch {
      setUnknownApply(true);
      setMessage('写入结果未知。请先检查章节正文和候选状态，不要盲目重试。');
    } finally {
      setApplying(false);
    }
  };

  return (
    <section className="mt-3 rounded-control border border-line bg-surface p-3" aria-label="修稿候选审阅">
      <header className="flex flex-wrap items-center gap-2">
        <h4 className="text-[14px] font-semibold text-ink">
          {resolved ? '修稿候选（已处理）' : '修稿候选（尚未应用）'}
        </h4>
        <Button className="ml-auto" size="sm" variant="quiet" onClick={() => { void reload(); }} disabled={load.state === 'loading'}>
          刷新候选和章节
        </Button>
        {onClose ? <Button size="sm" variant="quiet" onClick={onClose}>收起</Button> : null}
      </header>

      {load.state === 'loading' ? <p className="mt-2 text-[12px] text-ink-3" role="status">读取候选和章节正文…</p> : null}
      {load.state === 'failed' ? <p className="mt-2 text-[12px] text-red" role="alert">{load.message}</p> : null}

      {ready ? (
        <>
          {resolved ? (
            <p className="mt-2 text-[13px] text-ink-3" role="status">候选已处理，当前为只读。</p>
          ) : null}
          {stale ? (
            <p className="mt-2 rounded-control bg-inset p-2 text-[13px] text-orange" role="alert">
              章节版本已变化或来源无法核验；候选仅可查看，不能保存或写入正文。
            </p>
          ) : null}
          {ready.diff.coarse ? (
            <p className="mt-2 rounded-control bg-inset p-2 text-[13px] text-orange" role="status">
              正文超过段落对比预算，未省略差异或执行自动合并。当前以完整原稿和候选作为手动编辑区；保存请求超过 512 KiB 时会明确拒绝。
            </p>
          ) : null}

          {!ready.diff.coarse && ready.diff.changes.length > 0 ? (
            <section className="mt-3" aria-label="段落修改选择">
              <div className="flex flex-wrap items-center gap-2">
                <h5 className="text-[13px] font-semibold text-ink">逐段采用或保留</h5>
                <span className="text-[12px] text-ink-3">
                  默认保留原稿；拆分和合并作为一个整体选择，唯一移动段落联动处理。
                </span>
              </div>
              <div className="mt-2 grid gap-2">
                {visibleChanges.map((change, index) => {
                  const absoluteIndex = page * CHANGE_PAGE_SIZE + index + 1;
                  const label = CHANGE_LABEL[change.kind] ?? '修改';
                  const excerpt = (change.draftText || change.originalText).replace(/\s+/gu, ' ').slice(0, 70);
                  return (
                    <article key={change.id} className="rounded-control border border-line p-2">
                      <label className="flex min-h-11 items-center gap-2 text-[13px] text-ink">
                        <input
                          type="checkbox"
                          aria-label={`接受修稿：${label}第 ${absoluteIndex} 处`}
                          checked={acceptedIds.has(change.id)}
                          disabled={stale || resolved || manualEdit || saving || applying}
                          onChange={(event) => toggleAccepted(change.id, event.currentTarget.checked)}
                        />
                        <span>接受修稿：{label}{change.kind === 'move' ? '段落移动' : '段落'} · {excerpt || '空段落'}</span>
                      </label>
                      <details className="mt-1 text-[12px]">
                        <summary className="cursor-pointer text-ink-3">查看原稿与修稿</summary>
                        <div className="mt-2 grid gap-2 md:grid-cols-2">
                          <pre className="max-h-40 overflow-auto whitespace-pre-wrap break-words rounded-control bg-inset p-2">{change.originalText || '（无原段）'}</pre>
                          <pre className="max-h-40 overflow-auto whitespace-pre-wrap break-words rounded-control bg-inset p-2">{change.draftText || '（无修稿段）'}</pre>
                        </div>
                      </details>
                    </article>
                  );
                })}
              </div>
              {pageCount > 1 ? (
                <div className="mt-2 flex items-center gap-2">
                  <Button size="sm" variant="quiet" disabled={page === 0} onClick={() => setPage((value) => value - 1)}>上页</Button>
                  <span className="text-[12px] text-ink-3">第 {page + 1} / {pageCount} 页 · 共 {changeCount} 处</span>
                  <Button size="sm" variant="quiet" disabled={page + 1 >= pageCount} onClick={() => setPage((value) => value + 1)}>下页</Button>
                </div>
              ) : null}
              {manualEdit ? (
                <p className="mt-2 flex flex-wrap items-center gap-2 text-[12px] text-ink-3">
                  手工编辑已保留；段落选择暂时锁定。
                  <Button size="xs" variant="quiet" onClick={discardManualEdit}>放弃手工编辑并重算段落选择</Button>
                </p>
              ) : null}
            </section>
          ) : null}

          <section className="mt-3 rounded-control border border-line p-2" aria-label="正文对比">
            <div className="mb-2 flex items-center gap-2 md:hidden" role="group" aria-label="切换对比内容">
              <Button size="sm" variant={comparisonSide === 'original' ? 'accent' : 'quiet'} onClick={() => setComparisonSide('original')}>原稿</Button>
              <Button size="sm" variant={comparisonSide === 'draft' ? 'accent' : 'quiet'} onClick={() => setComparisonSide('draft')}>修稿</Button>
            </div>
            <div className="grid gap-2 md:grid-cols-2">
              <section className={cn(comparisonSide !== 'original' && 'hidden md:block')} aria-label="章节原稿">
                <h5 className="text-[12px] font-semibold text-ink-2">原稿 · {ready.chapter.current_revision_id}</h5>
                <pre className="mt-1 max-h-72 overflow-auto whitespace-pre-wrap break-words rounded-control bg-inset p-2 text-[12px] leading-5 text-ink">{ready.chapter.content}</pre>
              </section>
              <section className={cn(comparisonSide !== 'draft' && 'hidden md:block')} aria-label="修稿候选原文">
                <h5 className="text-[12px] font-semibold text-ink-2">当前候选内容</h5>
                <pre className="mt-1 max-h-72 overflow-auto whitespace-pre-wrap break-words rounded-control bg-inset p-2 text-[12px] leading-5 text-ink">{ready.candidate.content}</pre>
              </section>
            </div>
          </section>

          <label className="mt-3 block text-[13px] font-semibold text-ink" htmlFor={`candidate-editor-${candidateId}`}>
            混合修订正文
          </label>
          <textarea
            id={`candidate-editor-${candidateId}`}
            aria-label="混合修订正文"
            className="mt-1 min-h-64 w-full resize-y rounded-control border border-line bg-inset px-3 py-2 font-mono text-[13px] leading-6 text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
            value={pendingContent}
            disabled={stale || resolved || saving || applying}
            onChange={(event) => editManually(event.currentTarget.value)}
          />

          {message ? <p className="mt-2 text-[13px] text-ink-2" role="status">{message}</p> : null}
          {dirty && !withinRequestLimit ? (
            <p className="mt-2 text-[13px] text-red" role="alert">混合稿保存请求超过 512 KiB；已保留当前本地全文，请缩减后重试。</p>
          ) : null}
          {previewHash && previewHash === ready.candidate.content_hash ? (
            <section className="mt-3 rounded-control border border-line bg-inset p-2" aria-label="改动预览">
              <p className="text-[12px] text-ink-3">预览版本 {previewHash} · 目标章节版本 {ready.chapter.current_revision_id}</p>
              {currentPreview !== null ? (
                <pre className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap break-words rounded-control bg-surface p-2 text-[12px] leading-5 text-ink">{currentPreview}</pre>
              ) : null}
            </section>
          ) : (
            <p className="mt-2 text-[12px] text-ink-3" role="status">当前结果尚未保存；保存后会生成绑定候选 hash 与章节版本的预览。</p>
          )}

          <div className="mt-3 flex flex-wrap items-center gap-2">
            <Button size="sm" variant="quiet" disabled={!undoHistory.length || saving || applying} onClick={undo}>撤销上一步</Button>
            <Button size="sm" variant="quiet" disabled={!canSave} onClick={() => { void save(); }}>
              {saving ? '正在保存…' : '保存混合稿'}
            </Button>
            <Button size="sm" variant="accent" disabled={!canApply} onClick={() => { void apply(); }}>
              {applying ? '正在核对并写入…' : '确认并写入正文'}
            </Button>
          </div>
          <p className="mt-2 text-[12px] text-ink-3">
            写入前会再次核对章节版本；按钮只在保存后的预览 hash 与当前候选一致时可用。
          </p>
        </>
      ) : null}
    </section>
  );
}
