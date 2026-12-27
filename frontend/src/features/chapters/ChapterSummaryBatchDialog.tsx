import { useEffect, useRef, useState } from 'react';
import { Spark } from 'iconoir-react';

import { Button } from '../../components/ui/Button';
import { handleFocusTrapKey } from '../../lib/focusTrap';
import {
  proposeChapterSummariesBatch,
  saveChapterSummary,
  type BatchChapterSummaryItem,
} from '../../services/chapterSummary';

const MAX_SUMMARY_CHARS = 500;

const SKIP_REASONS: Record<string, string> = {
  already_has_summary: '已有摘要',
  chapter_content_empty: '正文为空',
  batch_limit_reached: '超过本批上限',
};

export function ChapterSummaryBatchDialog({
  projectId,
  open,
  onClose,
  onChapterSaved,
  onChapterSavedDetail,
}: {
  projectId: string;
  open: boolean;
  onClose: () => void;
  onChapterSaved?: (chapterId: string, summary: string) => void;
  onChapterSavedDetail?: (
    chapterId: string,
    summary: string,
    contract: Record<string, unknown>,
    revisionId: string | null,
  ) => void;
}) {
  const [limit, setLimit] = useState(6);
  const [onlyMissing, setOnlyMissing] = useState(true);
  const [running, setRunning] = useState(false);
  const [items, setItems] = useState<BatchChapterSummaryItem[]>([]);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [savedIds, setSavedIds] = useState<Record<string, boolean>>({});
  const [savingId, setSavingId] = useState<string | null>(null);
  const [savingAll, setSavingAll] = useState(false);
  const [saveProgress, setSaveProgress] = useState<string | null>(null);
  const [summaryText, setSummaryText] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    if (!open) {
      abortRef.current?.abort();
      abortRef.current = null;
      return;
    }
    setLimit(6);
    setOnlyMissing(true);
    setRunning(false);
    setItems([]);
    setDrafts({});
    setSavedIds({});
    setSavingId(null);
    setSavingAll(false);
    setSaveProgress(null);
    setSummaryText(null);
    setError(null);
  }, [open, projectId]);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  if (!open) return null;

  const validUnsavedItems = items.filter((item) => {
    if (item.status !== 'proposed' || savedIds[item.chapterId]) return false;
    const len = (drafts[item.chapterId] ?? '').trim().length;
    return len > 0 && len <= MAX_SUMMARY_CHARS;
  });

  const runBatch = async () => {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setRunning(true);
    setError(null);
    setSummaryText(null);
    setSaveProgress(null);
    setSavedIds({});
    const res = await proposeChapterSummariesBatch(projectId, { onlyMissing, limit }, controller.signal);
    if (abortRef.current === controller) abortRef.current = null;
    setRunning(false);
    if (res.kind !== 'ok') {
      if (res.code === 'aborted') {
        setSummaryText('已取消本次批量起草。');
      } else {
        setError(res.message);
      }
      return;
    }
    setItems(res.value.items);
    const nextDrafts: Record<string, string> = {};
    for (const item of res.value.items) {
      if (item.status === 'proposed' && item.summaryDraft) {
        nextDrafts[item.chapterId] = item.summaryDraft;
      }
    }
    setDrafts(nextDrafts);
    setSummaryText(
      `已起草 ${res.value.totalProposed} 章 · 跳过 ${res.value.totalSkipped} 章 · 失败 ${res.value.totalFailed} 章（全部暂存，需确认后保存）。`,
    );
  };

  const cancelBatch = () => {
    abortRef.current?.abort();
    abortRef.current = null;
    setRunning(false);
    setSummaryText('已取消本次批量起草。');
  };

  const applyOne = async (item: BatchChapterSummaryItem): Promise<boolean> => {
    const text = (drafts[item.chapterId] ?? '').trim();
    if (!text || text.length > MAX_SUMMARY_CHARS) return false;
    setSavingId(item.chapterId);
    setError(null);
    const res = await saveChapterSummary(
      projectId,
      item.chapterId,
      item.contract ?? {},
      text,
      item.revisionId,
    );
    setSavingId(null);
    if (res.kind !== 'ok') {
      setError(`${item.title} 保存失败：${res.message}`);
      return false;
    }
    setSavedIds((prev) => ({ ...prev, [item.chapterId]: true }));
    onChapterSaved?.(item.chapterId, text);
    onChapterSavedDetail?.(item.chapterId, text, res.value.contract, res.value.revisionId);
    return true;
  };

  const applyAll = async () => {
    if (!validUnsavedItems.length || savingAll) return;
    setSavingAll(true);
    setError(null);
    let saved = 0;
    for (let i = 0; i < validUnsavedItems.length; i += 1) {
      const item = validUnsavedItems[i];
      setSaveProgress(`正在保存 ${i + 1} / ${validUnsavedItems.length}：${item.title}…`);
      const ok = await applyOne(item);
      if (!ok) {
        setSavingAll(false);
        setSaveProgress(`已完成 ${saved} / ${validUnsavedItems.length} 章，已停止。`);
        return;
      }
      saved += 1;
    }
    setSavingAll(false);
    setSaveProgress(`已全部保存 ${saved} 章。`);
  };

  const dismissOne = (chapterId: string) => {
    setItems((prev) => prev.filter((item) => item.chapterId !== chapterId));
  };

  const handleClose = () => {
    abortRef.current?.abort();
    abortRef.current = null;
    onClose();
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="批量补全章节摘要"
      data-testid="chapter-summary-batch-dialog"
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) handleClose();
      }}
      onKeyDown={(event) => {
        if (event.key === 'Escape') {
          event.stopPropagation();
          handleClose();
          return;
        }
        if (handleFocusTrapKey(event.nativeEvent, dialogRef.current)) {
          event.preventDefault();
        }
      }}
    >
      <div
        ref={dialogRef}
        className="flex max-h-[85vh] w-full max-w-[680px] flex-col gap-3 overflow-hidden rounded-card border border-line bg-surface p-4 text-ui shadow-md"
      >
        <header className="flex flex-wrap items-center justify-between gap-2 border-b border-line pb-2">
          <div>
            <h2 className="text-title font-semibold text-ink">批量补全缺失的章节摘要</h2>
            <p className="text-meta text-ink-3">仅生成只读草案，不会自动修改任何章节或正典。</p>
          </div>
          <Button size="sm" variant="quiet" onClick={handleClose}>关闭</Button>
        </header>

        <div className="flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-2 text-meta text-ink-2">
            <span>单批上限</span>
            <select
              aria-label="单批起草上限"
              className="h-8 rounded-control border border-line-strong bg-field px-2 text-ui text-ink"
              value={limit}
              disabled={running || savingAll}
              onChange={(event) => setLimit(Number(event.target.value))}
            >
              <option value={3}>3 章</option>
              <option value={6}>6 章</option>
              <option value={12}>12 章</option>
            </select>
          </label>
          <label className="flex items-center gap-2 text-meta text-ink-2">
            <input
              type="checkbox"
              checked={!onlyMissing}
              disabled={running || savingAll}
              onChange={(event) => setOnlyMissing(!event.target.checked)}
            />
            <span>包含已有摘要的章节</span>
          </label>
          <Button size="sm" variant="primary" disabled={running || savingAll} onClick={() => void runBatch()}>
            <Spark className="h-3.5 w-3.5" aria-hidden="true" />
            {running ? '正在起草…' : '开始起草草案'}
          </Button>
          {running ? (
            <Button size="sm" variant="secondary" onClick={cancelBatch}>取消起草</Button>
          ) : null}
          {!running && validUnsavedItems.length > 0 ? (
            <Button size="sm" variant="secondary" disabled={savingAll || savingId !== null} onClick={() => void applyAll()}>
              {savingAll ? '正在保存…' : `全部保存（${validUnsavedItems.length}）`}
            </Button>
          ) : null}
        </div>

        {summaryText ? <p role="status" className="text-meta text-ink-2">{summaryText}</p> : null}
        {saveProgress ? <p role="status" className="text-meta text-ink-2">{saveProgress}</p> : null}
        {error ? <p role="alert" className="text-meta text-red">{error}</p> : null}

        <div className="min-h-0 flex-1 space-y-2 overflow-y-auto pr-1">
          {items.map((item) => {
            const draftText = drafts[item.chapterId] ?? '';
            const trimmedLen = draftText.trim().length;
            const overLimit = trimmedLen > MAX_SUMMARY_CHARS;
            return (
              <section
                key={item.chapterId}
                className="space-y-2 rounded-control border border-line bg-inset p-3"
                data-testid={`batch-summary-item-${item.chapterId}`}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-medium text-ink">{item.title}</span>
                  {item.status === 'skipped' ? (
                    <span className="text-meta text-ink-3">已跳过：{SKIP_REASONS[item.reason ?? ''] ?? item.reason ?? '无需处理'}</span>
                  ) : item.status === 'failed' ? (
                    <span className="text-meta text-red">失败：{item.message ?? item.code ?? '未知错误'}</span>
                  ) : savedIds[item.chapterId] ? (
                    <span className="text-meta text-accent">已保存</span>
                  ) : (
                    <span className="flex items-center gap-2 text-meta text-ink-3">
                      <span className={`tabular-nums ${overLimit ? 'text-red' : ''}`}>
                        {trimmedLen} / {MAX_SUMMARY_CHARS}
                      </span>
                      <span>{item.model || '草案'}</span>
                    </span>
                  )}
                </div>
                {item.status === 'proposed' && !savedIds[item.chapterId] ? (
                  <>
                    {item.bodyTruncated ? (
                      <p className="text-meta text-orange">正文超 1.2 万字，摘要基于前 1.2 万字生成。</p>
                    ) : null}
                    <textarea
                      aria-label={`${item.title} 摘要草案`}
                      rows={3}
                      className="w-full resize-y rounded-control border border-line-strong bg-surface p-2 text-ui text-ink"
                      value={draftText}
                      onChange={(event) => setDrafts((prev) => ({ ...prev, [item.chapterId]: event.target.value }))}
                    />
                    {overLimit ? (
                      <p role="alert" className="text-meta text-red">
                        章节摘要不能超过 {MAX_SUMMARY_CHARS} 字，请精简后再保存。
                      </p>
                    ) : null}
                    <div className="flex flex-wrap gap-2">
                      <Button
                        size="xs"
                        variant="primary"
                        disabled={savingAll || savingId === item.chapterId || !trimmedLen || overLimit}
                        onClick={() => void applyOne(item)}
                      >
                        {savingId === item.chapterId ? '保存中…' : '采用此章摘要'}
                      </Button>
                      <Button size="xs" variant="quiet" disabled={savingAll} onClick={() => dismissOne(item.chapterId)}>
                        忽略
                      </Button>
                    </div>
                  </>
                ) : null}
              </section>
            );
          })}
        </div>
      </div>
    </div>
  );
}
