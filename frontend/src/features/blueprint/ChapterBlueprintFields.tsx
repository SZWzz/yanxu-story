import { useEffect, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { ProjectSelect } from '../../components/forms/ProjectSelect';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import { ProjectTextAreaField } from '../../components/forms/ProjectTextAreaField';
import { cn } from '../../lib/utils';
import { fetchChapterCognitionGaps } from './services';
import type {
  BlueprintSceneBeat,
  ChapterBlueprintContent,
  ChapterCognitionGapsResponse,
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

const BEAT_KIND_OPTIONS = [
  { id: 'opening', label: '开篇切入' },
  { id: 'conflict', label: '冲突回合' },
  { id: 'reveal', label: '信息投喂' },
  { id: 'hook', label: '章末钩子' },
];

function stanceBadgeClass(stance: string): string {
  if (stance === 'knows') return 'border-green/30 bg-surface text-green';
  if (stance === 'unaware') return 'border-red/30 bg-surface text-red';
  return 'border-line-strong bg-surface text-orange';
}

export function ChapterBlueprintFields({
  projectId,
  chapterId,
  content,
  disabled,
  onChange,
}: {
  projectId?: string;
  chapterId?: string;
  content: ChapterBlueprintContent;
  disabled?: boolean;
  onChange: (next: ChapterBlueprintContent) => void;
}) {
  const [gaps, setGaps] = useState<ChapterCognitionGapsResponse | null>(null);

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

  useEffect(() => {
    if (!projectId || (!chapterId && !entityKey) || typeof fetchChapterCognitionGaps !== 'function') {
      setGaps(null);
      return;
    }
    const controller = new AbortController();
    void fetchChapterCognitionGaps(
      projectId,
      {
        chapterId,
        entityIds: entityKey ? entityKey.split(',') : undefined,
      },
      controller.signal,
    )
      .then((res) => {
        if (!controller.signal.aborted && res.kind === 'ok') {
          setGaps(res.value);
        }
      })
      .catch(() => {});
    return () => controller.abort();
  }, [projectId, chapterId, entityKey]);

  const updateBeat = (beatId: string, patch: Partial<BlueprintSceneBeat>) => {
    onChange({
      ...content,
      scene_beats: sceneBeats.map((item) => (item.id === beatId ? { ...item, ...patch } : item)),
    });
  };

  return (
    <div className="grid gap-2" data-testid="chapter-blueprint-editor">
      {gaps && gaps.items.length > 0 ? (
        <section
          aria-label="在场人物认知差提醒"
          data-testid="chapter-cognition-gaps"
          className="grid gap-2 rounded-card border border-line bg-inset p-3"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h4 className="text-ui font-semibold text-ink">在场人物认知差提醒（写前注入 · 防穿帮）</h4>
            <span className="text-meta text-ink-3">来源：认知库 cognitions（{gaps.gap_count} 组对比）</span>
          </div>
          <ul className="grid gap-2">
            {gaps.items.flatMap((item) =>
              item.hints.map((hint) => (
                <li
                  key={`${item.record_id}:${hint.entity_id}`}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-control border border-line bg-surface px-2.5 py-1.5 text-meta"
                >
                  <span className="font-medium text-ink">
                    {hint.entity_name} <span className="font-normal text-ink-2">对「{item.record_label}」</span>
                  </span>
                  <span className={cn('rounded-full border px-2 py-0.5 font-medium', stanceBadgeClass(hint.stance))}>
                    {hint.stance_label}
                    {hint.content ? `（${hint.content}）` : ''}
                  </span>
                </li>
              )),
            )}
          </ul>
        </section>
      ) : null}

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

      <section aria-label="章节微观节拍" className="rounded-card border border-line bg-inset p-2.5" data-testid="chapter-scene-beats">
        <div className="flex items-center gap-2">
          <h4 className="text-ui font-semibold text-ink">章节微观节拍（Scene Beats）</h4>
          <Button
            className="ml-auto"
            size="xs"
            variant="secondary"
            disabled={disabled}
            onClick={() => onChange({
              ...content,
              scene_beats: [
                ...sceneBeats,
                {
                  id: newId('sb'),
                  title: '',
                  beat_kind: 'conflict',
                  active_entity_id: null,
                  subtext: '',
                  thread_node_id: null,
                  hook_label: '',
                },
              ],
            })}
          >
            + 添加节拍
          </Button>
        </div>
        {sceneBeats.length === 0 ? (
          <p className="mt-1 text-ui text-ink-3">尚未拆解微观节拍；可设置潜台词与章末钩子指导起草。</p>
        ) : null}
        <ul className="mt-2 grid gap-2">
          {sceneBeats.map((beat, index) => (
            <li key={beat.id} className="grid gap-2 rounded-control border border-line bg-surface p-2.5">
              <div className="grid gap-2 sm:grid-cols-3">
                <ProjectTextField
                  label={`节拍 ${index + 1} 标题`}
                  value={beat.title}
                  disabled={disabled}
                  placeholder="例如：茶棚试探（开篇切入）"
                  onChange={(value) => updateBeat(beat.id, { title: value })}
                />
                <ProjectSelect
                  label={`节拍 ${index + 1} 类型`}
                  ariaLabel={`节拍 ${index + 1} 类型`}
                  value={beat.beat_kind || 'conflict'}
                  disabled={disabled}
                  options={BEAT_KIND_OPTIONS}
                  onChange={(value) => updateBeat(beat.id, { beat_kind: value ?? 'conflict' })}
                />
                <ProjectTextField
                  label={`节拍 ${index + 1} 断章钩子`}
                  value={beat.hook_label ?? ''}
                  disabled={disabled}
                  placeholder="选填：如 危机迫近"
                  onChange={(value) => updateBeat(beat.id, { hook_label: value })}
                />
              </div>
              <ProjectTextAreaField
                label={`节拍 ${index + 1} 潜台词与动作约束`}
                value={beat.subtext}
                rows={2}
                disabled={disabled}
                placeholder="例如：顾遥借谈粮价试探伤势；陆远旁听但对印信不知情"
                onChange={(value) => updateBeat(beat.id, { subtext: value })}
              />
              <div className="flex items-center justify-end">
                <Button
                  size="xs"
                  variant="quiet"
                  className="text-red"
                  disabled={disabled}
                  onClick={() => onChange({
                    ...content,
                    scene_beats: sceneBeats.filter((item) => item.id !== beat.id),
                  })}
                >
                  删除节拍 {index + 1}
                </Button>
              </div>
            </li>
          ))}
        </ul>
      </section>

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

      <p className="text-meta text-ink-3">
        视角人物 {content.pov_entity_id ?? '未指定'} · 出场人物 {content.participant_entity_ids.length} 人 ·
        微观节拍 {sceneBeats.length} 个 · 资料引用 {content.references.length} 条
      </p>
    </div>
  );
}
