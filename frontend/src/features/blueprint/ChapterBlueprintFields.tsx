import { Button } from '../../components/ui/Button';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import { ProjectTextAreaField } from '../../components/forms/ProjectTextAreaField';
import { ChapterSummaryCard } from '../chapters/ChapterSummaryCard';
import {
  ChapterCognitionGapsSection,
  ChapterSceneBeatsSection,
} from './ChapterBeatsAndCognitionSections';
import { ChapterCastAndThreadsFields } from './ChapterCastAndThreadsFields';
import { ChapterContinuitySection } from './ChapterContinuitySection';
import type {
  BlueprintContinuityStatus,
  BlueprintPredecessorHandoff,
  ChapterBlueprintContent,
} from './types';

/**
 * 章节蓝图字段（B07 + 微观节拍 Scene Beats + 在场认知差提醒）。
 *
 * 目标、提纲与微观节拍都是**带稳定 ID 的列表**：旧项必须保留原 ID（审稿报告按它对齐），
 * 新增项在这里现铸一个新 ID。
 */

function newId(prefix: string): string {
  const random = globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(16).slice(2)}`;
  return `${prefix}_${random}`;
}

const TEXT_FIELDS: { key: keyof ChapterBlueprintContent; label: string; rows: number }[] = [
  { key: 'purpose', label: '本章目的', rows: 2 },
  { key: 'direction', label: '走向说明', rows: 3 },
  { key: 'conflict_and_emotion', label: '冲突与情绪要求', rows: 2 },
  { key: 'author_notes', label: '作者备注', rows: 2 },
];

export function ChapterBlueprintFields({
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
  content: ChapterBlueprintContent;
  actors?: ReadonlyArray<{ id: string; name: string }>;
  predecessorHandoff?: BlueprintPredecessorHandoff | null;
  continuityStatus?: BlueprintContinuityStatus | null;
  disabled?: boolean;
  settlementRefreshToken?: number;
  onOpenProposalLink?: (link: string) => void;
  onChange: (next: ChapterBlueprintContent) => void;
}) {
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

  return (
    <div className="grid gap-2" data-testid="chapter-blueprint-editor">
      <ChapterCognitionGapsSection
        projectId={projectId}
        chapterId={chapterId}
        entityKey={entityKey}
      />

      <ProjectTextField
        label="章节标题"
        value={content.title}
        disabled={disabled}
        className="text-ui font-medium text-ink-2"
        inputClassName="mt-1 min-h-9 rounded-control border border-line-strong bg-surface px-2 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-60"
        onChange={(value) => changeText('title', value)}
      />

      {TEXT_FIELDS.map((field) => (
        <ProjectTextAreaField
          key={String(field.key)}
          label={field.label}
          value={String(content[field.key] ?? '')}
          rows={field.rows}
          disabled={disabled}
          className="text-ui font-medium text-ink-2"
          textareaClassName="mt-1 min-h-11 w-full resize-y rounded-control border border-line-strong bg-surface px-2 py-1.5 text-ui leading-6 text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-60"
          onChange={(value) => changeText(field.key, value)}
        />
      ))}

      <ChapterSceneBeatsSection
        content={content}
        actors={actors}
        disabled={disabled}
        onChange={onChange}
      />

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

      <ChapterSummaryCard
        projectId={projectId}
        chapterId={chapterId}
        value={String(content.summary ?? '')}
        disabled={disabled}
        onChange={(next) => changeText('summary', next)}
      />

      <section aria-label="本章目标" className="rounded-control border border-line p-2">
        <div className="flex items-center gap-2">
          <h4 className="text-ui font-semibold text-ink-2">本章目标</h4>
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
          <p className="mt-1 text-ui text-ink-3">未设置目标；作者可以不填就采用。</p>
        ) : null}
        <ul className="mt-1 grid gap-1">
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

      <section aria-label="本章大纲" className="rounded-control border border-line p-2">
        <div className="flex items-center gap-2">
          <h4 className="text-ui font-semibold text-ink-2">本章大纲</h4>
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
        {content.outline.length === 0 ? <p className="mt-1 text-ui text-ink-3">未填写</p> : null}
        <ul className="mt-1 grid gap-1">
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

      <ChapterCastAndThreadsFields
        projectId={projectId}
        content={content}
        actors={actors}
        disabled={disabled}
        onChange={onChange}
      />

      <p className="text-meta text-ink-3">
        视角人物 {content.pov_entity_id ? (actors.find((a) => a.id === content.pov_entity_id)?.name ?? '已指定人物') : '未指定'} · 出场人物 {content.participant_entity_ids.length} 人 ·
        微观节拍 {sceneBeats.length} 个 · 故事线 {content.thread_plans.length} 条 · 资料引用 {content.references.length} 条
      </p>
    </div>
  );
}
