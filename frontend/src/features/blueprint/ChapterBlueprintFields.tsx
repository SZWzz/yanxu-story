import { useWritingPosition } from './useWritingPosition';
import { clearCreativeHandoff, useCreativeHandoff } from '../../state/creativeHandoff';
import { useEffect, useState, type ReactNode } from 'react';
import { NavArrowRight } from 'iconoir-react';

import { Button } from '../../components/ui/Button';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import { ProjectTextAreaField } from '../../components/forms/ProjectTextAreaField';
import { continuityStatusLabel } from '../../lib/authorLabels';
import { ChapterSummaryCard } from '../chapters/ChapterSummaryCard';
import {
  ChapterCognitionGapsSection,
  ChapterSceneBeatsSection,
} from './ChapterBeatsAndCognitionSections';
import { ChapterCastAndThreadsFields } from './ChapterCastAndThreadsFields';
import { ChapterContinuitySection, isStaleContinuityStatus } from './ChapterContinuitySection';
import type {
  BlueprintContinuityStatus,
  BlueprintPredecessorHandoff,
  ChapterBlueprintContent,
} from './types';

/**
 * 章节蓝图字段：核心规划直显，细化约束（场景节拍、跨章承接、摘要与备注）渐进展开。
 *
 * 认知差提醒在无冲突时自动隐藏，有真实冲突时直显；跨章承接在状态过期时自动展开，
 * 确保不会漏掉需要重新核对的风险。
 *
 * 目标、提纲与场景节拍都是**带稳定 ID 的列表**：旧项必须保留原 ID（审稿报告按它对齐），
 * 新增项在这里现铸一个新 ID。
 */

function newId(prefix: string): string {
  const random = globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(16).slice(2)}`;
  return `${prefix}_${random}`;
}

export function ChapterBlueprintFields({
  inlineActions,
  projectId,
  chapterId,
  content,
  actors = [],
  predecessorHandoff,
  continuityStatus,
  disabled,
  settlementRefreshToken,
  onOpenProposalLink,
  onChange,
}: {
  projectId?: string;
  chapterId?: string;
  inlineActions?: (text?: string) => ReactNode;
  content: ChapterBlueprintContent;
  actors?: ReadonlyArray<{ id: string; name: string }>;
  predecessorHandoff?: BlueprintPredecessorHandoff | null;
  continuityStatus?: BlueprintContinuityStatus | null;
  disabled?: boolean;
  settlementRefreshToken?: number;
  onOpenProposalLink?: (link: string) => void;
  onChange: (next: ChapterBlueprintContent) => void;
}) {
  const field = useWritingPosition(projectId, 'chapter:' + chapterId, !disabled && Boolean(chapterId));
  const [selection, setSelection] = useState<{value: string; text: string} | null>(null);
  const selected = selection && selection.value === content.direction ? selection.text : '';
  const priorOutline = !content.direction.trim() && (content.outline.map(item => item.text).filter(Boolean).join('\n')
    || content.purpose || content.goals.map(goal => goal.text).join('\n')
    || content.scene_beats?.map(scene => scene.title).join(' · '));
  const changeText = (key: keyof ChapterBlueprintContent, value: string) => {
    onChange({ ...content, [key]: value });
  };

  const sceneBeats = Array.isArray(content.scene_beats) ? content.scene_beats : [];
  const stageEntityIds = [
    ...(content.pov_entity_id ? [content.pov_entity_id] : []),
    ...content.participant_entity_ids,
    ...sceneBeats.flatMap((beat) => (beat.active_entity_id ? [beat.active_entity_id] : [])),
  ];
  const entityKey = [...new Set(stageEntityIds)].join(',');
  const continuityStale = isStaleContinuityStatus(continuityStatus);
  const [continuityOpen, setContinuityOpen] = useState(continuityStale);
  useEffect(() => {
    if (continuityStale) setContinuityOpen(true);
  }, [continuityStale]);
  const hasSummary = String(content.summary ?? '').trim().length > 0;
  const hasAuthorNotes = String(content.author_notes ?? '').trim().length > 0;
  const notesBadge = hasSummary ? '已填摘要' : hasAuthorNotes ? '已有备注' : '';

  return (
    <div className="@container grid gap-4" data-testid="chapter-blueprint-editor">
      <section id="chapter-core-fields" aria-label="核心走向" className="grid gap-2">
        {priorOutline && <div className="border-l-2 border-line pl-3 text-ui text-ink-2">
          <p className="text-meta text-ink-3">已有章纲</p>
          <p className="max-h-32 overflow-auto whitespace-pre-wrap leading-7 [overflow-wrap:anywhere]">{priorOutline}</p>
        </div>}
        <div onSelect={e => {
          const area = e.target;
          if (!(area instanceof HTMLTextAreaElement)) return;
          setSelection({ value: content.direction, text: area.value.slice(area.selectionStart, area.selectionEnd) });
        }}>
        <ProjectTextAreaField textareaRef={field} label="这一章会发生什么" value={content.direction} rows={8} disabled={disabled}
          placeholder="写下这一章发生的事，或只记一句想保留的对白。"
          textareaClassName="mt-1 min-h-24 border-line bg-surface text-body leading-7 text-ink"
          onChange={value => changeText('direction', value)} />
        </div>
        {inlineActions?.(selected.trim() ? selected : undefined)}
        <ChapterIdea projectId={projectId} chapterId={chapterId} disabled={disabled}
          direction={content.direction} onChange={next => changeText('direction', next)} />
      </section>

      <details className="blueprint-fold">
        <summary>展开章纲</summary>
        <div className="grid gap-3 py-3">
        <ProjectTextAreaField label="本章目的" value={content.purpose} rows={2} disabled={disabled}
          placeholder="这一章过后，什么会变得不一样？"
          textareaClassName="mt-1 border-line bg-surface text-body leading-7 text-ink"
          onChange={value => changeText('purpose', value)} />
          <ProjectTextField
            label="章节标题"
            value={content.title}
            disabled={disabled}
            className="text-ui font-medium text-ink-2"
            inputClassName="mt-1 min-h-9 rounded-control border border-line-strong bg-surface px-2 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-60"
            onChange={(value) => changeText('title', value)}
          />

          <ProjectTextAreaField
            label="冲突与情绪要求"
            value={String(content.conflict_and_emotion ?? '')}
            rows={2}
            disabled={disabled}
            className="text-ui font-medium text-ink-2"
            textareaClassName="mt-1 min-h-11 w-full resize-y rounded-control border border-line-strong bg-surface px-2 py-2 text-ui leading-6 text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-60"
            onChange={(value) => changeText('conflict_and_emotion', value)}
          />
          <div id="chapter-structure-fields" className="grid gap-3 @2xl:grid-cols-2">
            <section aria-label="本章目标" className="py-1">
              <div className="flex items-center gap-2">
                <h5 className="text-ui font-semibold text-ink-2">本章目标</h5>
                <Button
                  className="ml-auto"
                  size="xs"
                  variant="secondary"
                  disabled={disabled}
                  onClick={() => onChange({
                    ...content,
                    goals: [...content.goals, { id: newId('goal'), text: '' }],
                  })}
                >
                  添加目标
                </Button>
              </div>
              {content.goals.length === 0 ? (
                <p className="mt-2 text-ui text-ink-3">可以留空。</p>
              ) : null}
              <ul className="mt-2 grid gap-1">
                {content.goals.map((goal, index) => (
                  <li key={goal.id} className="flex items-center gap-1">
                    <ProjectTextField
                      label={`目标 ${index + 1}`}
                      labelClassName="sr-only"
                      className="min-w-0 flex-1"
                      inputClassName="min-h-9 rounded-control border border-line-strong bg-surface px-2 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-60"
                      value={goal.text}
                      disabled={disabled}
                      onChange={(value) => onChange({
                        ...content,
                        goals: content.goals.map((item) => (
                          item.id === goal.id ? { ...item, text: value } : item
                        )),
                      })}
                    />
                    <Button
                      size="xs"
                      variant="quiet"
                      className="text-red"
                      disabled={disabled}
                      onClick={() => onChange({ ...content, goals: content.goals.filter((item) => item.id !== goal.id) })}
                    >
                      删除目标 {index + 1}
                    </Button>
                  </li>
                ))}
              </ul>
            </section>

            <section aria-label="本章大纲" className="py-1">
              <div className="flex items-center gap-2">
                <h5 className="text-ui font-semibold text-ink-2">本章大纲</h5>
                <Button
                  className="ml-auto"
                  size="xs"
                  variant="secondary"
                  disabled={disabled}
                  onClick={() => onChange({
                    ...content,
                    outline: [...content.outline, { id: newId('beat'), text: '' }],
                  })}
                >
                  添加条目
                </Button>
              </div>
              {content.outline.length === 0 ? <p className="mt-2 text-ui text-ink-3">未填写</p> : null}
              <ul className="mt-2 grid gap-1">
                {content.outline.map((beat, index) => (
                  <li key={beat.id} className="flex items-center gap-1">
                    <span className="shrink-0 text-ui text-ink-3">{index + 1}.</span>
                    <ProjectTextField
                      label={`大纲条目 ${index + 1}`}
                      labelClassName="sr-only"
                      className="min-w-0 flex-1"
                      inputClassName="min-h-9 rounded-control border border-line-strong bg-surface px-2 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-60"
                      value={beat.text}
                      disabled={disabled}
                      onChange={(value) => onChange({
                        ...content,
                        outline: content.outline.map((item) => (
                          item.id === beat.id ? { ...item, text: value } : item
                        )),
                      })}
                    />
                    <Button
                      size="xs"
                      variant="quiet"
                      className="text-red"
                      disabled={disabled}
                      onClick={() => onChange({ ...content, outline: content.outline.filter((item) => item.id !== beat.id) })}
                    >
                      删除条目 {index + 1}
                    </Button>
                  </li>
                ))}
              </ul>
            </section>
          </div>

        </div>
      </details>
      <details className="blueprint-fold">
        <summary>人物与故事线</summary>
      <ChapterCognitionGapsSection
        projectId={projectId}
        chapterId={chapterId}
        entityKey={entityKey}
      />

      <section id="chapter-cast-fields" aria-label="人物与故事线" className="grid gap-2">
        <ChapterCastAndThreadsFields
          projectId={projectId}
          content={content}
          actors={actors}
          disabled={disabled}
          onChange={onChange}
        />
      </section>
      </details>

      <div className="grid gap-2">
        <details
          data-testid="chapter-beats-disclosure"
          className="group border-t border-line-soft pt-3"
        >
          <summary className="flex cursor-pointer list-none flex-wrap items-center gap-2 rounded-control outline-none focus-visible:ring-2 focus-visible:ring-accent [&::-webkit-details-marker]:hidden">
            <NavArrowRight aria-hidden className="size-3.5 shrink-0 text-ink-3 transition-transform group-open:rotate-90" />
            <span className="text-ui font-medium text-ink">本章场景</span>
            {sceneBeats.length > 0 && <span className="text-meta text-ink-3">{sceneBeats.length} 场</span>}
          </summary>
          <div className="mt-3">
            <ChapterSceneBeatsSection
              content={content}
              actors={actors}
              disabled={disabled}
              onChange={onChange}
            />
          </div>
        </details>

        <details
          open={continuityOpen}
          onToggle={(event) => setContinuityOpen(event.currentTarget.open)}
          data-testid="chapter-continuity-disclosure"
          className="group border-t border-line-soft pt-3"
        >
          <summary className="flex cursor-pointer list-none flex-wrap items-center gap-2 rounded-control outline-none focus-visible:ring-2 focus-visible:ring-accent [&::-webkit-details-marker]:hidden">
            <NavArrowRight aria-hidden className="size-3.5 shrink-0 text-ink-3 transition-transform group-open:rotate-90" />
            <span className="text-ui font-medium text-ink">跨章承接与章末回顾</span>
            <span
              className={
                continuityStale
                  ? 'rounded-chip border border-orange/40 bg-surface px-2 py-0.5 text-meta font-medium text-orange'
                  : 'rounded-chip bg-field px-2 py-0.5 text-meta text-ink-3'
              }
            >
              {continuityStale
                ? '需重新核对'
                : continuityStatus?.state
                  ? continuityStatusLabel(continuityStatus.state)
                  : '自动衔接'}
            </span>
          </summary>
          <div className="mt-3">
            <ChapterContinuitySection
              projectId={projectId}
              chapterId={chapterId}
              content={content}
              predecessorHandoff={predecessorHandoff}
              continuityStatus={continuityStatus}
              disabled={disabled}
              refreshToken={settlementRefreshToken}
              onOpenProposalLink={onOpenProposalLink}
              onChange={onChange}
            />
          </div>
        </details>

        <details
          data-testid="chapter-notes-disclosure"
          className="group border-t border-line-soft pt-3"
        >
          <summary className="flex cursor-pointer list-none flex-wrap items-center gap-2 rounded-control outline-none focus-visible:ring-2 focus-visible:ring-accent [&::-webkit-details-marker]:hidden">
            <NavArrowRight aria-hidden className="size-3.5 shrink-0 text-ink-3 transition-transform group-open:rotate-90" />
            <span className="text-ui font-medium text-ink">章节摘要与作者备注</span>
            {notesBadge && <span className="text-meta text-ink-3">{notesBadge}</span>}
          </summary>
          <div className="mt-3 grid gap-3">
            <ChapterSummaryCard
              projectId={projectId}
              chapterId={chapterId}
              value={String(content.summary ?? '')}
              disabled={disabled}
              onChange={(next) => changeText('summary', next)}
            />

            <ProjectTextAreaField
              label="作者备注"
              value={String(content.author_notes ?? '')}
              rows={2}
              disabled={disabled}
              className="text-ui font-medium text-ink-2"
              textareaClassName="mt-1 min-h-11 w-full resize-y rounded-control border border-line-strong bg-surface px-2 py-2 text-ui leading-6 text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-60"
              onChange={(value) => changeText('author_notes', value)}
            />
          </div>
        </details>
      </div>
    </div>
  );
}

function ChapterIdea({ projectId, chapterId, disabled, direction, onChange }: {
  projectId?: string; chapterId?: string; disabled?: boolean; direction: string; onChange: (text: string) => void;
}) {
  const idea = useCreativeHandoff(s => s.pending);
  const [undo, setUndo] = useState<{before: string; after: string} | null>(null);
  if (idea?.kind !== 'chapterIdea' || idea.projectId !== projectId || idea.chapterId !== chapterId) {
    return undo?.after === direction
      ? <Button size="sm" variant="quiet" disabled={disabled} onClick={() => { onChange(undo.before); setUndo(null); }}>撤销加入灵感</Button>
      : null;
  }
  return <div className="grid min-w-0 gap-2 border-l-2 border-line pl-3">
    <p className="whitespace-pre-wrap text-body text-ink-2 [overflow-wrap:anywhere]">{idea.text}</p>
    <div className="flex flex-wrap gap-1">
      <Button size="sm" variant="secondary" disabled={disabled} onClick={() => {
        const after = direction ? direction + '\n\n' + idea.text : idea.text;
        onChange(after);
        setUndo({ before: direction, after });
        clearCreativeHandoff(idea);
      }}>追加到本章走向</Button>
      <Button size="sm" variant="quiet" onClick={() => clearCreativeHandoff(idea)}>取消</Button>
    </div>
  </div>;
}
