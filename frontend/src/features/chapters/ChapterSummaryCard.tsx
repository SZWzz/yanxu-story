import { useEffect, useState } from 'react';
import { Spark } from 'iconoir-react';

import { Button } from '../../components/ui/Button';
import { proposeChapterSummary, saveChapterSummary } from '../../services/chapterSummary';
import { invalidateChapterRead } from '../../state/chapterReadVersions';
import { ChapterSummaryBatchDialog } from './ChapterSummaryBatchDialog';

const MAX_SUMMARY_CHARS = 500;

export interface ChapterSummaryCardProps {
  projectId?: string;
  chapterId?: string;
  value: string;
  contract?: Record<string, unknown>;
  expectedRevisionId?: string | null;
  disabled?: boolean;
  showSaveButton?: boolean;
  onChange?: (next: string) => void;
  onSaved?: (nextSummary: string, nextContract: Record<string, unknown>, revisionId: string | null) => void;
}

export function ChapterSummaryCard({
  projectId,
  chapterId,
  value,
  contract = {},
  expectedRevisionId,
  disabled = false,
  showSaveButton = false,
  onChange,
  onSaved,
}: ChapterSummaryCardProps) {
  const [draft, setDraft] = useState(value);
  const [proposing, setProposing] = useState(false);
  const [batchOpen, setBatchOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [staged, setStaged] = useState<{ text: string; model: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    setDraft(value);
  }, [value]);

  const currentText = onChange ? value : draft;
  const trimmedLen = currentText.trim().length;
  const overLimit = trimmedLen > MAX_SUMMARY_CHARS;

  const updateText = (next: string) => {
    setNotice(null);
    setError(null);
    if (onChange) onChange(next);
    else setDraft(next);
  };

  const handlePropose = async () => {
    if (!projectId || !chapterId) return;
    setProposing(true);
    setError(null);
    setNotice(null);
    const result = await proposeChapterSummary(projectId, chapterId);
    setProposing(false);
    if (result.kind === 'ok') {
      setStaged({ text: result.value.summaryDraft, model: result.value.model });
    } else {
      setError(result.message);
    }
  };

  const handleSave = async () => {
    if (!projectId || !chapterId || overLimit) return;
    setSaving(true);
    setError(null);
    setNotice(null);
    const result = await saveChapterSummary(projectId, chapterId, contract, currentText.trim(), expectedRevisionId);
    setSaving(false);
    if (result.kind === 'ok') {
      setNotice('已保存章节摘要。');
      onSaved?.(currentText.trim(), result.value.contract, result.value.revisionId);
    } else {
      setError(result.message);
    }
  };

  return (
    <section
      aria-label="章节摘要"
      className="rounded-control border border-line bg-surface p-2"
      data-testid="chapter-summary-card"
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-ui font-semibold text-ink-2">章节摘要</span>
        <span className="text-meta text-ink-3">续写后面的章节时，助手会参考这份摘要</span>
        <span
          className={`ml-auto text-meta tabular-nums ${overLimit ? 'text-red' : 'text-ink-3'}`}
          data-testid="chapter-summary-count"
        >
          {trimmedLen} / {MAX_SUMMARY_CHARS}
        </span>
        {projectId && chapterId ? (
          <div className="flex flex-wrap items-center gap-2">
            <Button
              size="xs"
              variant="secondary"
              disabled={disabled || proposing || saving}
              onClick={() => void handlePropose()}
            >
              <Spark className="size-3.5" aria-hidden />
              {proposing ? '正在起草…' : 'AI 起草摘要'}
            </Button>
            <Button
              size="xs"
              variant="quiet"
              disabled={disabled || proposing || saving}
              onClick={() => setBatchOpen(true)}
            >
              批量补全…
            </Button>
          </div>
        ) : null}
      </div>

      <textarea
        aria-label="章节摘要内容"
        className="mt-2 min-h-16 w-full resize-y rounded-control border border-line-strong bg-surface px-2 py-1.5 text-ui leading-6 text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-60"
        rows={3}
        value={currentText}
        disabled={disabled || saving}
        placeholder="用 150–320 字概括本章发生的事件、人物状态变化与遗留伏笔…"
        onChange={(event) => updateText(event.target.value)}
      />

      {staged ? (
        <div
          className="mt-2 rounded-control border border-line-soft bg-inset p-2"
          data-testid="chapter-summary-staged"
        >
          <p className="text-meta font-medium text-ink-2">
            待审摘要草案{staged.model ? `（${staged.model}）` : ''} 确认填入并保存后，才会更新章节信息
          </p>
          <p className="mt-1 whitespace-pre-wrap text-ui leading-6 text-ink">{staged.text}</p>
          <div className="mt-2 flex gap-2">
            <Button
              size="xs"
              variant="primary"
              disabled={disabled || saving}
              onClick={() => {
                updateText(staged.text);
                setStaged(null);
              }}
            >
              填入编辑框
            </Button>
            <Button
              size="xs"
              variant="quiet"
              onClick={() => setStaged(null)}
            >
              放弃
            </Button>
          </div>
        </div>
      ) : null}

      {overLimit ? (
        <p role="alert" className="mt-1 text-meta text-red">
          章节摘要不能超过 {MAX_SUMMARY_CHARS} 字，请精简后再保存。
        </p>
      ) : null}
      {error ? (
        <p role="alert" className="mt-1 text-meta text-red">{error}</p>
      ) : null}
      {notice ? (
        <p role="status" className="mt-1 text-meta text-ink-2">{notice}</p>
      ) : null}

      {showSaveButton && projectId && chapterId ? (
        <div className="mt-2 flex justify-end">
          <Button
            size="xs"
            variant="primary"
            disabled={disabled || saving || overLimit || currentText.trim() === value.trim()}
            onClick={() => void handleSave()}
          >
            {saving ? '正在保存…' : '保存摘要'}
          </Button>
        </div>
      ) : null}
      {projectId ? (
        <ChapterSummaryBatchDialog
          projectId={projectId}
          open={batchOpen}
          onClose={() => setBatchOpen(false)}
          onChapterSaved={(savedChapterId, savedText) => {
            invalidateChapterRead(projectId, savedChapterId);
            if (savedChapterId === chapterId) {
              updateText(savedText);
              setNotice('已保存章节摘要。');
            }
          }}
          onChapterSavedDetail={(savedChapterId, savedText, nextContract, nextRevisionId) => {
            invalidateChapterRead(projectId, savedChapterId);
            if (savedChapterId === chapterId) {
              onSaved?.(savedText, nextContract, nextRevisionId);
            }
          }}
        />
      ) : null}
    </section>
  );
}

export function ChapterContractSummarySection({
  projectId,
  chapterId,
  status,
  summary,
  contract,
  savedRevisionId,
  onSaved,
}: {
  projectId: string;
  chapterId: string;
  status: string;
  summary: string;
  contract: Record<string, unknown>;
  savedRevisionId: string | null;
  onSaved: (nextSummary: string, nextContract: Record<string, unknown>, revisionId: string | null) => void;
}) {
  return (
    <>
      {status === 'completed' && !summary ? (
        <p className="text-meta text-ink-3" data-testid="chapter-summary-missing-hint">
          尚无章节摘要，后续章节将仅摘录首尾段。
        </p>
      ) : null}
      <ChapterSummaryCard
        projectId={projectId}
        chapterId={chapterId}
        value={summary}
        contract={contract}
        expectedRevisionId={savedRevisionId}
        showSaveButton
        onSaved={onSaved}
      />
    </>
  );
}
