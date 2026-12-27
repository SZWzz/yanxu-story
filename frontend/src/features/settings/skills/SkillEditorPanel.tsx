import { Button } from '../../../components/ui/Button';
import { ProjectSelect } from '../../../components/forms/ProjectSelect';
import { ProjectTextField } from '../../../components/forms/ProjectTextField';
import { COMMON_SKILL_TOOLS, skillRiskLabel } from '../../../lib/authorLabels';
import type { SkillManagePreview } from '../../../services/skills';

function parseToolNames(raw: string): string[] {
  return raw
    .split(/[,\n，]+/)
    .map((item) => item.trim())
    .filter(Boolean);
}

function toggleToolName(raw: string, toolId: string): string {
  const list = parseToolNames(raw);
  const next = list.includes(toolId)
    ? list.filter((item) => item !== toolId)
    : [...list, toolId];
  return next.join(', ');
}

export interface SkillEditorDraft {
  mode: 'create' | 'edit';
  name: string;
  content: string;
  category: string;
  whenToUse: string;
  avoidWhen: string;
  allowedTools: string;
  requiresTools: string;
}

export interface SkillPreviewState {
  preview: SkillManagePreview;
}

export function SkillEditorPanel({
  editor,
  categoryOptions,
  busy,
  onChange,
  onPreview,
  onCancel,
}: {
  editor: SkillEditorDraft;
  categoryOptions: { id: string; label: string }[];
  busy: boolean;
  onChange: (patch: Partial<SkillEditorDraft>) => void;
  onPreview: () => void;
  onCancel: () => void;
}) {
  return (
    <section aria-label="编辑技能" className="space-y-3 rounded-card border border-line bg-surface p-4">
      <h3 className="text-ui font-semibold text-ink">{editor.mode === 'create' ? '新建技能' : `编辑 ${editor.name}`}</h3>
      <ProjectTextField
        label="技能名称"
        ariaLabel="技能名称"
        value={editor.name}
        onChange={(value) => onChange({ name: value })}
        description="使用小写英文字母、数字和短横线"
        disabled={editor.mode === 'edit'}
        placeholder="chapter-review"
      />
      <label className="block text-ui font-medium text-ink-2" htmlFor="skill-content">
        SKILL.md
      </label>
      <textarea
        id="skill-content"
        aria-label="SKILL.md 内容"
        className="min-h-[320px] w-full rounded-control border border-line bg-field p-3 font-mono text-meta text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        value={editor.content}
        onChange={(event) => onChange({ content: event.target.value })}
        spellCheck={false}
      />
      <div className="grid gap-3 @3xl:grid-cols-2">
        <div className="space-y-2">
          <ProjectSelect
            id="skill-editor-category"
            label="技能分类"
            ariaLabel="技能分类"
            value={editor.category}
            options={categoryOptions}
            onChange={(value) => onChange({ category: value ?? 'unclassified' })}
            placeholder="选择分类"
          />
        </div>
        <div className="space-y-2">
          <label htmlFor="skill-editor-when" className="block text-meta font-medium text-ink-2">什么时候使用（可选）</label>
          <textarea
            id="skill-editor-when"
            aria-label="什么时候使用"
            className="min-h-[64px] w-full rounded-control border border-line bg-field p-2 text-ui text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            value={editor.whenToUse}
            onChange={(event) => onChange({ whenToUse: event.target.value })}
          />
        </div>
        <div className="space-y-2">
          <label htmlFor="skill-editor-avoid" className="block text-meta font-medium text-ink-2">什么时候不用（可选）</label>
          <textarea
            id="skill-editor-avoid"
            aria-label="什么时候不用"
            className="min-h-[64px] w-full rounded-control border border-line bg-field p-2 text-ui text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            value={editor.avoidWhen}
            onChange={(event) => onChange({ avoidWhen: event.target.value })}
          />
        </div>
        <div className="space-y-2 @3xl:col-span-2">
          <p className="text-meta font-medium text-ink-2">快速勾选常用工具（可再手动补充）</p>
          <div className="flex flex-wrap gap-1" role="group" aria-label="常用工具快捷选择">
            {COMMON_SKILL_TOOLS.map((tool) => {
              const selected = parseToolNames(editor.allowedTools).includes(tool.id);
              return (
                <Button
                  key={tool.id}
                  size="xs"
                  variant={selected ? 'primary' : 'secondary'}
                  aria-pressed={selected}
                  onClick={() => onChange({ allowedTools: toggleToolName(editor.allowedTools, tool.id) })}
                >
                  {tool.label}
                </Button>
              );
            })}
          </div>
        </div>
        <div className="space-y-2">
          <label htmlFor="skill-editor-allowed" className="block text-meta font-medium text-ink-2">允许工具声明（可选，逗号或换行分隔）</label>
          <textarea
            id="skill-editor-allowed"
            aria-label="允许工具声明"
            className="min-h-[64px] w-full rounded-control border border-line bg-field p-2 text-ui text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            value={editor.allowedTools}
            onChange={(event) => onChange({ allowedTools: event.target.value })}
          />
        </div>
        <div className="space-y-2">
          <label htmlFor="skill-editor-requires" className="block text-meta font-medium text-ink-2">依赖工具声明（可选，必须是允许工具的子集）</label>
          <textarea
            id="skill-editor-requires"
            aria-label="依赖工具声明"
            className="min-h-[64px] w-full rounded-control border border-line bg-field p-2 text-ui text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            value={editor.requiresTools}
            onChange={(event) => onChange({ requiresTools: event.target.value })}
          />
        </div>
      </div>
      <p className="text-meta text-ink-3">工具声明只是兼容提示，不会直接授予权限；实际可用工具由当前对话的授权模式决定。若依赖工具不可用，该技能会被自动跳过。</p>
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="primary" disabled={busy} onClick={onPreview}>
          {busy ? '正在生成预览…' : '预览变更'}
        </Button>
        <Button size="sm" variant="quiet" disabled={busy} onClick={onCancel}>取消</Button>
      </div>
    </section>
  );
}

export function SkillPreviewPanel({
  preview,
  stale,
  busy,
  categoryLabel,
  onApply,
  onCancel,
}: {
  preview: SkillPreviewState;
  stale: boolean;
  busy: boolean;
  categoryLabel: (category: string) => string;
  onApply: () => void;
  onCancel: () => void;
}) {
  const previewClassification = preview.preview.classification;
  return (
    <section aria-label="技能变更预览" className="space-y-3 rounded-card border border-line bg-surface p-4">
      <h3 className="text-ui font-semibold text-ink">确认变更</h3>
      <p className="text-ui text-ink-2">{preview.preview.summary}</p>
      <dl className="grid grid-cols-[max-content_minmax(0,1fr)] gap-x-4 gap-y-1 text-meta">
        {previewClassification ? (
          <>
            <dt className="text-ink-3">分类</dt>
            <dd className="text-ink-2">
              <span>{categoryLabel(previewClassification.category)}</span>
              {previewClassification.category !== 'unclassified' && categoryLabel(previewClassification.category) !== previewClassification.category ? (
                <span className="ml-1 font-mono text-meta text-ink-3">{previewClassification.category}</span>
              ) : null}
            </dd>
            <dt className="text-ink-3">什么时候使用</dt>
            <dd className="text-ink-2">{previewClassification.when_to_use.length ? previewClassification.when_to_use.join('；') : '未设置'}</dd>
            <dt className="text-ink-3">什么时候不用</dt>
            <dd className="text-ink-2">{previewClassification.avoid_when.length ? previewClassification.avoid_when.join('；') : '未设置'}</dd>
            <dt className="text-ink-3">允许工具声明</dt>
            <dd className="text-ink-2">{previewClassification.allowed_tools?.length ? previewClassification.allowed_tools.join('、') : '未声明'}</dd>
            <dt className="text-ink-3">依赖工具声明</dt>
            <dd className="text-ink-2">{previewClassification.requires_tools?.length ? previewClassification.requires_tools.join('、') : '无硬依赖'}</dd>
          </>
        ) : null}
        <dt className="text-ink-3">目标</dt>
        <dd className="break-all font-mono text-ink-2">{preview.preview.target}</dd>
        <dt className="text-ink-3">风险</dt>
        <dd className="text-ink-2">{skillRiskLabel(preview.preview.risk)}</dd>
        <dt className="text-ink-3">可恢复</dt>
        <dd className="text-ink-2">{preview.preview.reversible ? '是' : '否'}</dd>
      </dl>
      <pre aria-label="变更预览" className="max-h-[320px] overflow-auto whitespace-pre-wrap rounded-control border border-line bg-field p-3 font-mono text-meta text-ink-2">{preview.preview.diff || '（无文本差异）'}</pre>
      {stale ? <p role="status" className="text-meta text-orange">分类、提示或内容已修改，请更新预览后再保存。</p> : null}
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="primary" disabled={busy || stale} onClick={onApply}>
          {busy ? '正在应用…' : '确认应用'}
        </Button>
        <Button size="sm" variant="quiet" disabled={busy} onClick={onCancel}>取消</Button>
      </div>
    </section>
  );
}
