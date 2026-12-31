import { useEffect, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { useChapterWorkflowChanges } from '../../state/chapterWorkflowChanges';
import { ChapterNext } from '../chapters/ChapterNext';
import { useChapterActions } from '../chapters/ChapterActions';
import { ChapterReviewBody } from '../agent/ChapterReviewReport';
import { ChapterBlindReaderPanel } from './ChapterBlindReaderPanel';
import { ChapterSeamReviewPanel } from './ChapterSeamReviewPanel';
import { ChapterSettlementPanel } from './ChapterSettlementPanel';
import { ChapterWorkflowDigestBar } from './ChapterWorkflowDigestBar';
import { ChapterWorkflowPanel } from './ChapterWorkflowPanel';
import { WorkflowSourceSelection } from './WorkflowSourceSelection';
import type {
  BlueprintChapterSummary,
  BlueprintCurrent,
  WorkflowLocator,
} from './types';

export type WorkflowStage = 'drafting' | 'continuity' | 'review' | 'all';

const STAGE_ITEMS: ReadonlyArray<{
  id: WorkflowStage;
  label: string;
  hint: string;
  summary: string;
}> = [
  {
    id: 'drafting',
    label: '起草与来源',
    hint: '选择起草依据，查看本章写作记录',
    summary: '确定本章起草依据，查看已生成的提纲、草稿与修订记录。',
  },
  {
    id: 'continuity',
    label: '回顾与衔接',
    hint: '查看章末回顾，检查两章是否衔接',
    summary: '核对章末的人物处境和新增事实，看看本章开头能否接上上一章结尾。',
  },
  {
    id: 'review',
    label: '盲读与审稿',
    hint: '请模拟读者试读，查看审稿意见',
    summary: '选择不同类型的读者，了解他们初读这一章时的感受和疑问。',
  },
  {
    id: 'all',
    label: '全部面板',
    hint: '同屏展开全部起草与审稿面板',
    summary: '对照查看起草依据、章末回顾、衔接检查和盲读反馈。',
  },
];

export interface ChapterWorkflowWorkspaceProps {
  projectId: string;
  chapterId: string | null;
  chapters?: BlueprintChapterSummary[];
  current: BlueprintCurrent;
  composerDraft: string;
  authorSourceKey: string | null;
  workflowSyncVersion: number;
  onSelectSource: (source: Record<string, unknown> | null, key: string | null) => void;
  onPrefill: (text: string) => void;
  onSettlementChanged?: () => void;
  onAuditChanged: () => void;
  stageRequest?: { stage?: WorkflowStage; token: number } | null;
  onOpenLocator?: (locator: WorkflowLocator) => void;
  onSelectChapter?: (scopeKey: string) => void;
  onOpenOutline?: () => void;
  initialStage?: WorkflowStage;
}

/**
 * 章节工作流与审稿工作区：将原本纵向堆叠的 7 个面板组织为顶栏摘要 + 3 阶段（及全展对照）工作流。
 *
 * 默认落在「起草与来源」，保留与起草链路一致的第一眼聚焦，同时减少并发信息噪音。
 */
export function ChapterWorkflowWorkspace({
  projectId,
  chapterId,
  chapters = [],
  current,
  composerDraft,
  authorSourceKey,
  workflowSyncVersion,
  onSelectSource,
  onPrefill,
  onSettlementChanged,
  onAuditChanged,
  stageRequest,
  onOpenLocator,
  onSelectChapter,
  onOpenOutline,
  initialStage = 'drafting',
}: ChapterWorkflowWorkspaceProps) {
  const actions = useChapterActions();
  const [stage, setStage] = useState<WorkflowStage>(stageRequest?.stage ?? initialStage);
  useEffect(() => {
    if (stageRequest?.stage) setStage(stageRequest.stage);
  }, [stageRequest]);
  const [narrativeVersion] = useChapterWorkflowChanges(projectId, 'narrative', chapterId ?? undefined);
  const activeMeta = STAGE_ITEMS.find((item) => item.id === stage) ?? STAGE_ITEMS[0]!;
  const firstChapter = chapters[0] ?? null;

  const showDrafting = stage === 'drafting' || stage === 'all';
  const showContinuity = stage === 'continuity' || stage === 'all';
  const showReview = stage === 'review' || stage === 'all';

  return (
    <div className="flex min-w-0 flex-col gap-4" data-testid="chapter-workflow-workspace">
      {actions?.projectId === projectId && chapterId ? (
        <ChapterNext projectId={projectId} chapterId={chapterId} revisionId={current.chapter_revision_id}
          title={chapters.find(row => row.chapter_id === chapterId)?.title ?? (current.content.kind === 'chapter' ? current.content.title : undefined)} />
      ) : <p className="text-meta text-ink-3" data-testid="workflow-orientation-note">
        你可以在对话中请助手读稿，也可以在这里查看反馈、忽略提醒或重新检查。
      </p>}
      <details className="text-ui text-ink-2">
        <summary className="cursor-pointer">章节待办与写作节奏</summary>
        <ChapterWorkflowDigestBar
          projectId={projectId}
          refreshToken={workflowSyncVersion}
          onSettled={onSettlementChanged}
        />
      </details>

      {!chapterId ? (
        <div
          className="flex flex-col gap-3 rounded-card border border-line bg-page p-4"
          data-testid="workflow-book-scope-empty"
        >
          <p className="text-ui text-ink-2">
            请先选择一章，再查看起草依据、章末回顾和盲读反馈。
          </p>
          <div className="flex flex-wrap items-center gap-2">
            {firstChapter && onSelectChapter ? (
              <Button
                size="sm"
                variant="secondary"
                onClick={() => onSelectChapter(firstChapter.scope_key)}
              >
                {`选择「${firstChapter.title || '未命名章节'}」`}
              </Button>
            ) : null}
            {onOpenOutline ? (
              <Button size="sm" variant="quiet" onClick={onOpenOutline}>
                在全书大纲中选章
              </Button>
            ) : null}
          </div>
        </div>
      ) : (
        <div className="flex min-w-0 flex-col gap-4">
          <div className="flex min-w-0 flex-col gap-2">
            <div
              role="tablist"
              aria-label="起草与审稿步骤"
              className="flex min-w-0 max-w-full flex-wrap items-center gap-1 rounded-control bg-inset p-1"
            >
              {STAGE_ITEMS.map((item) => {
                const selected = stage === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    role="tab"
                    id={`workflow-stage-tab-${item.id}`}
                    aria-selected={selected}
                    aria-controls="workflow-stage-panel"
                    title={item.hint}
                    onClick={() => setStage(item.id)}
                    className={
                      selected
                        ? 'h-7 shrink-0 whitespace-nowrap rounded-control bg-surface px-3 text-ui font-medium text-ink shadow-btn focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent'
                        : 'h-7 shrink-0 whitespace-nowrap rounded-control px-3 text-ui text-ink-2 hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent'
                    }
                  >
                    {item.label}
                  </button>
                );
              })}
            </div>
            <p className="text-meta text-ink-3" data-testid="workflow-stage-summary">
              {activeMeta.summary}
            </p>
          </div>

          <div
            role="tabpanel"
            id="workflow-stage-panel"
            aria-labelledby={`workflow-stage-tab-${stage}`}
            className="flex min-w-0 flex-col gap-4"
          >
            {showDrafting ? (
              <div className="flex min-w-0 flex-col gap-4" data-testid="workflow-stage-drafting">
                {stage === 'all' ? (
                  <h3 className="border-t border-line-soft pt-3 text-ui font-semibold text-ink">
                    1 · 起草与来源
                  </h3>
                ) : null}
                <WorkflowSourceSelection
                  key={JSON.stringify([projectId, chapterId])}
                  refreshToken={narrativeVersion}
                  projectId={projectId}
                  chapterId={chapterId}
                  adoptedRevisionId={current.alignment === 'adopted' ? current.adopted_revision_id : null}
                  blueprintPreview={current.content.kind === 'chapter'
                    ? current.content.direction || current.content.purpose || current.content.outline[0]?.text
                      || current.content.scene_beats?.[0]?.title || current.content.title
                    : undefined}
                  blueprintHash={current.content_hash}
                  bookRevisionId={current.target_ref.book_revision_id}
                  bookHash={current.target_ref.book_hash}
                  baseRevisionId={current.chapter_revision_id}
                  currentDraft={composerDraft}
                  selectedKey={authorSourceKey}
                  onSelect={onSelectSource}
                  onPrefill={onPrefill}
                />
                <ChapterWorkflowPanel
                  refreshToken={narrativeVersion}
                  projectId={projectId}
                  chapterId={chapterId}
                  targetRef={current.target_ref}
                  inspectResults
                  onOpenLocator={onOpenLocator}
                />
              </div>
            ) : null}

            {showContinuity ? (
              <div className="flex min-w-0 flex-col gap-4" data-testid="workflow-stage-continuity">
                {stage === 'all' ? (
                  <h3 className="border-t border-line-soft pt-3 text-ui font-semibold text-ink">
                    2 · 回顾与衔接
                  </h3>
                ) : null}
                <ChapterSettlementPanel
                  projectId={projectId}
                  chapterId={chapterId}
                  refreshToken={workflowSyncVersion}
                  onSettled={onSettlementChanged}
                />
                <ChapterSeamReviewPanel
                  projectId={projectId}
                  chapterId={chapterId}
                  onAuditChanged={onAuditChanged}
                />
              </div>
            ) : null}

            {showReview ? (
              <div className="flex min-w-0 flex-col gap-4" data-testid="workflow-stage-review">
                {stage === 'all' ? (
                  <h3 className="border-t border-line-soft pt-3 text-ui font-semibold text-ink">
                    3 · 盲读与审稿
                  </h3>
                ) : null}
                <ChapterBlindReaderPanel
                  projectId={projectId}
                  chapterId={chapterId}
                  onAuditChanged={onAuditChanged}
                />
                <ChapterReviewBody
                  projectId={projectId}
                  chapterId={chapterId}
                  refreshKey={`chapter:${chapterId}:${narrativeVersion}`}
                />
              </div>
            ) : null}
          </div>
        </div>
      )}
    </div>
  );
}
