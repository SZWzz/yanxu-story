import type { ReactNode } from 'react';
import type { BlueprintContent } from './types';

export function BlueprintFieldGroup({ name, hint, children }: { name: string; hint: string; children: ReactNode }) {
  return (
    <section aria-label={name} className="flex min-w-0 flex-col gap-2">
      <header className="flex min-h-5 flex-wrap items-center gap-2">
        <h3 className="text-ui font-medium text-ink-2">{name}</h3>
        <span className="text-meta text-ink-3">{hint}</span>
      </header>
      <div className="grid min-w-0 gap-3">{children}</div>
    </section>
  );
}

function Field({ label, value, children }: { label: string; value?: string; children?: ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-1.5 rounded-card bg-field px-4 py-3.5">
      <dt className="text-meta text-ink-3">{label}</dt>
      <dd className={`whitespace-pre-wrap break-words text-body ${value || children ? 'text-ink' : 'text-ink-3'}`}>
        {children ?? (value || '未填写')}
      </dd>
    </div>
  );
}

/** Figma 的分组阅读面；所有文字来自当前服务端蓝图，不补造示例内容。 */
export function BlueprintContentView({ content }: { content: BlueprintContent }) {
  if (content.kind === 'book') {
    return (
      <div className="flex min-w-0 flex-col gap-5" data-testid="book-blueprint-fields">
        <BlueprintFieldGroup name="立意" hint="这本书要说什么">
          <dl className="grid gap-3"><Field label="创作前提" value={content.premise} /><Field label="主题" value={content.themes} /></dl>
        </BlueprintFieldGroup>
        <BlueprintFieldGroup name="故事" hint="发生了什么">
          <dl className="grid gap-3"><Field label="故事梗概" value={content.synopsis} /><Field label="整体结构" value={content.structure} /></dl>
        </BlueprintFieldGroup>
        <BlueprintFieldGroup name="执行" hint="怎么写">
          <dl className="grid gap-3 @xl:grid-cols-2"><Field label="风格要求" value={content.style_requirements} /><Field label="作者备注" value={content.author_notes} /></dl>
        </BlueprintFieldGroup>
      </div>
    );
  }
  return (
    <div className="flex min-w-0 flex-col gap-5" data-testid="chapter-blueprint-fields">
      <BlueprintFieldGroup name="本章目标" hint="这一章要完成什么">
        <dl className="grid gap-3">
          <Field label="本章目的" value={content.purpose} />
          {content.goals.length ? <Field label="目标清单"><ul className="list-disc space-y-1 pl-5">{content.goals.map((goal) => <li key={goal.id}>{goal.text}</li>)}</ul></Field> : null}
          <Field label="冲突与情绪要求" value={content.conflict_and_emotion} />
        </dl>
      </BlueprintFieldGroup>
      <BlueprintFieldGroup name="怎么写" hint="从哪开始、怎么走">
        <dl className="grid gap-3">
          <Field label="走向说明" value={content.direction} />
          {content.outline.length ? <Field label="提纲 / 情节节拍"><ol className="list-decimal space-y-1 pl-5">{content.outline.map((beat) => <li key={beat.id}>{beat.text}</li>)}</ol></Field> : null}
        </dl>
      </BlueprintFieldGroup>
      <BlueprintFieldGroup name="备注" hint="给自己看的"><dl><Field label="作者备注" value={content.author_notes} /></dl></BlueprintFieldGroup>
    </div>
  );
}

export function bookFieldCount(content: BlueprintContent): number | null {
  return content.kind === 'book'
    ? [content.premise, content.themes, content.synopsis, content.structure, content.style_requirements, content.author_notes].filter((value) => value.trim()).length
    : null;
}
