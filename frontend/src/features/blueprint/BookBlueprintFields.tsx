import type { BookBlueprintContent } from './types';

/**
 * 全书蓝图字段（B07）。
 *
 * 纯受控表单：内容由调用方持有（工作副本 owner），这里只负责作者字段与可读标签，不自己
 * 存一份 state，也不做 hash/版本判断 —— 那些是服务端和 owner 的事。
 */

const TEXT_FIELDS: { key: keyof BookBlueprintContent; label: string; rows: number; hint?: string }[] = [
  { key: 'premise', label: '创作前提', rows: 3 },
  { key: 'themes', label: '主题', rows: 2 },
  { key: 'synopsis', label: '故事梗概', rows: 5 },
  { key: 'structure', label: '整体结构', rows: 3, hint: '卷册结构本版不做；这里只写整体安排。' },
  { key: 'style_requirements', label: '风格要求', rows: 2 },
  { key: 'author_notes', label: '作者备注', rows: 3 },
];

export function BookBlueprintFields({
  content,
  disabled,
  onChange,
}: {
  content: BookBlueprintContent;
  disabled?: boolean;
  onChange: (next: BookBlueprintContent) => void;
}) {
  return (
    <div className="grid gap-2" data-testid="book-blueprint-editor">
      {TEXT_FIELDS.map((field) => (
        <label key={String(field.key)} className="grid gap-0.5 text-[12px] font-medium text-ink-2">
          {field.label}
          <textarea
            aria-label={field.label}
            className="mt-0.5 min-h-11 w-full resize-y rounded-control border border-line bg-inset px-2 py-1.5 text-[13px] leading-6 text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-60"
            rows={field.rows}
            value={String(content[field.key] ?? '')}
            disabled={disabled}
            onChange={(event) => onChange({ ...content, [field.key]: event.currentTarget.value })}
          />
          {field.hint ? <span className="text-[11px] font-normal text-ink-3">{field.hint}</span> : null}
        </label>
      ))}
      <p className="text-[11px] text-ink-3">
        资料引用 {content.references.length} 条 · 故事线规划 {content.thread_plans.length} 条 · 章节备注{' '}
        {content.chapter_notes.length} 条（引用与故事线在资料面维护，这里只读计数）
      </p>
    </div>
  );
}
