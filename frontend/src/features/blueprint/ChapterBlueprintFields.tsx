import { Button } from '../../components/ui/Button';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import { ProjectTextAreaField } from '../../components/forms/ProjectTextAreaField';
import type { ChapterBlueprintContent } from './types';

/**
 * 章节蓝图字段（B07）。
 *
 * 目标与提纲是**带稳定 ID 的列表**：旧目标必须保留原 ID（审稿报告按它对齐），新增项在这里
 * 现铸一个新 ID。所以目标不是「一行一条文本」的自由文本框 —— 那会在每次保存时换掉旧 ID，
 * 把「未完成的目标」变成一条新目标。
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
  content,
  disabled,
  onChange,
}: {
  content: ChapterBlueprintContent;
  disabled?: boolean;
  onChange: (next: ChapterBlueprintContent) => void;
}) {
  const changeText = (key: keyof ChapterBlueprintContent, value: string) => {
    onChange({ ...content, [key]: value });
  };

  return (
    <div className="grid gap-2" data-testid="chapter-blueprint-editor">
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

      <section aria-label="情节节拍" className="rounded-control border border-line p-2">
        <div className="flex items-center gap-2">
          <h4 className="text-ui font-semibold text-ink-2">提纲 / 情节节拍</h4>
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
            添加节拍
          </Button>
        </div>
        {content.outline.length === 0 ? <p className="mt-1 text-ui text-ink-3">未填写</p> : null}
        <ul className="mt-1 grid gap-1">
          {content.outline.map((beat, index) => (
            <li key={beat.id} className="flex items-center gap-1">
              <span className="shrink-0 text-ui text-ink-3">{index + 1}.</span>
              <ProjectTextField
                label={`节拍 ${index + 1}`}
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
                删除节拍 {index + 1}
              </Button>
            </li>
          ))}
        </ul>
      </section>

      <p className="text-meta text-ink-3">
        视角人物 {content.pov_entity_id ?? '未指定'} · 出场人物 {content.participant_entity_ids.length} 人 ·
        资料引用 {content.references.length} 条
      </p>
    </div>
  );
}
