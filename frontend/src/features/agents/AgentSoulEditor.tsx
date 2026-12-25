import { useEffect, useId, useRef, useState } from 'react';
import { Download, Upload } from 'iconoir-react';
import { Button } from '../../components/ui/Button';
import { cn } from '../../lib/utils';
import type { AgentSoulSections, SoulTemplate } from '../../services/simulations';

const SECTION_META: Array<{ key: keyof AgentSoulSections; label: string; placeholder: string; rows: number }> = [
  { key: 'mission', label: '职责目标', placeholder: '它负责什么？解决哪类写作/审校问题？', rows: 2 },
  { key: 'constraints', label: '硬性禁忌', placeholder: '每行一条，例如：不得改写已定正典设定、不得泄露未解锁 POV 信息', rows: 3 },
  { key: 'tone', label: '语气与表达风格', placeholder: '例如：冷峻克制，重动作与感官细节，少做空泛总结', rows: 2 },
  { key: 'output_format', label: '输出格式要求', placeholder: '例如：按【严重/中等/提示】分级输出，或直接给出正文', rows: 2 },
  { key: 'examples', label: '示范片段（可选）', placeholder: '放一段你希望它模仿的语气/结构示例', rows: 2 },
];

const HEADING_MAP: Record<string, keyof AgentSoulSections> = {
  职责目标: 'mission',
  职责: 'mission',
  目标: 'mission',
  硬性禁忌: 'constraints',
  禁忌: 'constraints',
  边界与禁忌: 'constraints',
  语气与表达风格: 'tone',
  语气: 'tone',
  风格: 'tone',
  输出格式要求: 'output_format',
  输出格式: 'output_format',
  示范片段: 'examples',
  示例: 'examples',
  示范: 'examples',
};

export function composeSoulMarkdownClient(sections: AgentSoulSections): string {
  const blocks: string[] = [];
  for (const meta of SECTION_META) {
    const val = (sections[meta.key] ?? '').trim();
    if (val) blocks.push(`## ${meta.label}\n${val}`);
  }
  const extra = (sections.extra ?? '').trim();
  if (extra) blocks.push(extra);
  return blocks.join('\n\n').trim();
}

export function parseSoulMarkdownClient(rawText: string): AgentSoulSections {
  const out: AgentSoulSections = { mission: '', constraints: '', tone: '', output_format: '', examples: '', extra: '' };
  const raw = rawText.trim();
  if (!raw) return out;
  let current: keyof AgentSoulSections | null = null;
  const buckets: Record<string, string[]> = { mission: [], constraints: [], tone: [], output_format: [], examples: [], extra: [] };
  for (const line of raw.split(/\r?\n/)) {
    const match = /^#{1,3}\s+(.+?)\s*$/.exec(line.trim());
    if (match) {
      const mapped = HEADING_MAP[match[1].trim()];
      if (mapped) {
        current = mapped;
        continue;
      }
      current = null;
      buckets.extra.push(line);
      continue;
    }
    if (current) buckets[current].push(line);
    else buckets.extra.push(line);
  }
  for (const key of Object.keys(buckets) as Array<keyof AgentSoulSections>) {
    out[key] = buckets[key].join('\n').trim();
  }
  return out;
}

export function AgentSoulEditor({
  initialMarkdown,
  initialSections,
  templates = [],
  saving = false,
  compact = false,
  saveLabel = '保存 SOUL.md',
  onSave,
}: {
  initialMarkdown: string;
  initialSections?: AgentSoulSections;
  templates?: SoulTemplate[];
  saving?: boolean;
  compact?: boolean;
  saveLabel?: string;
  onSave: (payload: { soul_md: string; soul_sections: AgentSoulSections }) => void;
}) {
  const [mode, setMode] = useState<'form' | 'markdown'>('form');
  const [markdown, setMarkdown] = useState(initialMarkdown);
  const [sections, setSections] = useState<AgentSoulSections>(
    () => initialSections ?? parseSoulMarkdownClient(initialMarkdown),
  );
  const [dirty, setDirty] = useState(false);
  const [importError, setImportError] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const tabsId = useId();
  const initialSig = JSON.stringify({ initialMarkdown, initialSections: initialSections ?? null });
  const lastSyncedSigRef = useRef(initialSig);

  useEffect(() => {
    if (initialSig === lastSyncedSigRef.current) return;
    if (dirty) return;
    lastSyncedSigRef.current = initialSig;
    setMarkdown(initialMarkdown);
    setSections(initialSections ?? parseSoulMarkdownClient(initialMarkdown));
    setImportError(null);
  }, [dirty, initialMarkdown, initialSections, initialSig]);

  const updateSection = (key: keyof AgentSoulSections, value: string) => {
    const nextSections = { ...sections, [key]: value };
    setDirty(true);
    setSections(nextSections);
    setMarkdown(composeSoulMarkdownClient(nextSections));
  };

  const updateMarkdown = (value: string) => {
    setDirty(true);
    setMarkdown(value);
    setSections(parseSoulMarkdownClient(value));
  };

  const applyTemplate = (tpl: SoulTemplate) => {
    const nextSections: AgentSoulSections = { ...tpl.sections, extra: '' };
    setDirty(true);
    setSections(nextSections);
    setMarkdown(composeSoulMarkdownClient(nextSections));
  };

  const handleExportMd = () => {
    const blob = new Blob([markdown], { type: 'text/markdown;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = 'SOUL.md';
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  const handleImportMd = async (file: File) => {
    try {
      const text = await file.text();
      setImportError(null);
      updateMarkdown(text);
    } catch (error) {
      setImportError(error instanceof Error ? `导入失败：${error.message}` : '导入失败：无法读取该文件。');
    }
  };

  const handleTabKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
    if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
      event.preventDefault();
      setMode((prev) => (prev === 'form' ? 'markdown' : 'form'));
    }
  };

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div
          role="tablist"
          aria-label="SOUL.md 编辑模式"
          onKeyDown={handleTabKeyDown}
          className="inline-flex items-center gap-1 rounded-control border border-line-soft bg-inset p-1"
        >
          <button
            id={`${tabsId}-tab-form`}
            type="button"
            role="tab"
            aria-selected={mode === 'form'}
            aria-controls={`${tabsId}-panel-form`}
            tabIndex={mode === 'form' ? 0 : -1}
            onClick={() => setMode('form')}
            className={cn(
              'rounded-chip px-3 py-1 text-meta font-medium transition-colors',
              mode === 'form' ? 'bg-surface text-ink shadow-hairline' : 'text-ink-2 hover:text-ink',
            )}
          >
            结构化表单
          </button>
          <button
            id={`${tabsId}-tab-markdown`}
            type="button"
            role="tab"
            aria-selected={mode === 'markdown'}
            aria-controls={`${tabsId}-panel-markdown`}
            tabIndex={mode === 'markdown' ? 0 : -1}
            onClick={() => setMode('markdown')}
            className={cn(
              'rounded-chip px-3 py-1 text-meta font-medium transition-colors',
              mode === 'markdown' ? 'bg-surface text-ink shadow-hairline' : 'text-ink-2 hover:text-ink',
            )}
          >
            Markdown 源码
          </button>
        </div>
        <div className="flex items-center gap-1">
          <input
            ref={fileRef}
            type="file"
            accept=".md,text/markdown,text/plain"
            className="hidden"
            onChange={(e) => {
              const file = e.target.files?.[0];
              if (file) void handleImportMd(file);
              e.target.value = '';
            }}
          />
          <Button size="xs" variant="quiet" onClick={() => fileRef.current?.click()}>
            <Upload className="size-3" aria-hidden />
            导入 .md
          </Button>
          <Button size="xs" variant="quiet" onClick={handleExportMd} disabled={!markdown.trim()}>
            <Download className="size-3" aria-hidden />
            导出 .md
          </Button>
        </div>
      </div>

      {templates.length > 0 ? (
        <div className="flex flex-wrap items-center gap-1">
          <span className="text-meta text-ink-3">套用模板：</span>
          {templates.map((tpl) => (
            <button
              key={tpl.id}
              type="button"
              onClick={() => applyTemplate(tpl)}
              title={tpl.description}
              className="rounded-chip border border-line bg-page px-2 py-1 text-meta text-ink-2 transition-colors hover:border-accent-ring hover:bg-accent-tint hover:text-accent-ink"
            >
              {tpl.label}
            </button>
          ))}
        </div>
      ) : null}

      {importError ? (
        <p role="alert" className="rounded-control bg-orange-tint px-3 py-2 text-meta text-orange">
          {importError}
        </p>
      ) : null}

      {mode === 'form' ? (
        <div
          id={`${tabsId}-panel-form`}
          role="tabpanel"
          aria-labelledby={`${tabsId}-tab-form`}
          className={cn('grid gap-3', compact ? 'grid-cols-1' : 'grid-cols-1 sm:grid-cols-2')}
        >
          {SECTION_META.map((meta) => (
            <label
              key={meta.key}
              className={cn(
                'flex flex-col gap-1',
                !compact && (meta.key === 'constraints' || meta.key === 'examples') && 'sm:col-span-2',
              )}
            >
              <span className="text-meta font-medium text-ink-2">{meta.label}</span>
              <textarea
                aria-label={meta.label}
                rows={meta.rows}
                value={sections[meta.key] ?? ''}
                onChange={(e) => updateSection(meta.key, e.target.value)}
                placeholder={meta.placeholder}
                className="resize-y rounded-control border border-line bg-field px-3 py-2 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
              />
            </label>
          ))}
          {sections.extra ? (
            <label className={cn('flex flex-col gap-1', !compact && 'sm:col-span-2')}>
              <span className="text-meta font-medium text-ink-3">其他自定义段落</span>
              <textarea
                aria-label="其他自定义段落"
                rows={2}
                value={sections.extra}
                onChange={(e) => updateSection('extra', e.target.value)}
                className="resize-y rounded-control border border-line bg-field px-3 py-2 font-mono text-meta text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
              />
            </label>
          ) : null}
        </div>
      ) : (
        <div id={`${tabsId}-panel-markdown`} role="tabpanel" aria-labelledby={`${tabsId}-tab-markdown`}>
          <textarea
            aria-label="SOUL.md Markdown 内容"
            rows={compact ? 8 : 12}
            value={markdown}
            onChange={(e) => updateMarkdown(e.target.value)}
            placeholder={'## 职责目标\n说明职责范围…\n\n## 硬性禁忌\n列出边界与禁区…'}
            className="w-full resize-y rounded-control border border-line bg-field px-3 py-2 font-mono text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
          />
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line-soft pt-2">
        <span className="text-meta text-ink-3">
          保存后写入独立目录 SOUL.md，对下一轮发言立即生效（不影响历史消息）。
        </span>
        <Button
          size="sm"
          variant="accent"
          disabled={saving}
          onClick={() => {
            setDirty(false);
            lastSyncedSigRef.current = initialSig;
            onSave({ soul_md: markdown.trim(), soul_sections: sections });
          }}
        >
          {saving ? '保存中…' : saveLabel}
        </Button>
      </div>
    </div>
  );
}
