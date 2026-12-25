import type { BookBlueprintContent } from './types';
import { BookStyleAndIsolationSection } from './BookStyleAndIsolationSection';
import { Button } from '../../components/ui/Button';
import { ProjectTextAreaField } from '../../components/forms/ProjectTextAreaField';

/**
 * 全书蓝图字段（B07 + 可编译文风引擎 + 拆书防串味隔离）。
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
  projectId,
  content,
  disabled,
  onChange,
}: {
  projectId?: string;
  content: BookBlueprintContent;
  disabled?: boolean;
  onChange: (next: BookBlueprintContent) => void;
}) {
  const scrollTo = (id: string) => {
    document.getElementById(id)?.scrollIntoView?.({ behavior: 'smooth', block: 'start' });
  };

  return (
    <div className="grid gap-3" data-testid="book-blueprint-editor">
      <nav aria-label="全书蓝图分段跳转" className="flex flex-wrap items-center gap-2 border-b border-line-soft pb-2">
        <Button size="xs" variant="quiet" onClick={() => scrollTo('book-core-fields')}>
          核心设定
        </Button>
        <Button size="xs" variant="quiet" onClick={() => scrollTo('book-style-isolation')}>
          文风与拆书
        </Button>
      </nav>

      <div id="book-core-fields" className="grid gap-2">
        {TEXT_FIELDS.map((field) => (
          <ProjectTextAreaField
            key={String(field.key)}
            label={field.label}
            value={String(content[field.key] ?? '')}
            rows={field.rows}
            disabled={disabled}
            description={field.hint}
            className="text-ui font-medium text-ink-2"
            textareaClassName="mt-1 min-h-11 w-full resize-y rounded-control border border-line-strong bg-surface px-2 py-1.5 text-ui leading-6 text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-60"
            onChange={(value) => onChange({ ...content, [field.key]: value })}
          />
        ))}
      </div>

      <div id="book-style-isolation">
        <BookStyleAndIsolationSection
          projectId={projectId}
          content={content}
          disabled={disabled}
          onChange={onChange}
        />
      </div>
    </div>
  );
}
