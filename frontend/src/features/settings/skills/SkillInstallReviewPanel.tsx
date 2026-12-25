import { Button } from '../../../components/ui/Button';
import { ProjectSelect } from '../../../components/forms/ProjectSelect';
import { ProjectTextField } from '../../../components/forms/ProjectTextField';
import type {
  SkillArchiveUpload,
  SkillInstallPreview,
} from '../../../services/skills';

export function SkillInstallReviewPanel({
  installArchive,
  installPreview,
  category,
  categoryDescription,
  whenToUse,
  avoidWhen,
  allowedTools,
  requiresTools,
  stale,
  busy,
  hasError,
  adaptMessage,
  knownCategories,
  categoryOptions,
  onCategoryChange,
  onCategoryDescriptionChange,
  onWhenToUseChange,
  onAvoidWhenChange,
  onAllowedToolsChange,
  onRequiresToolsChange,
  onRepreview,
  onSuggestAdaptation,
  onApply,
  onCancel,
}: {
  installArchive: SkillArchiveUpload;
  installPreview: { preview: SkillInstallPreview } | null;
  category: string;
  categoryDescription: string;
  whenToUse: string;
  avoidWhen: string;
  allowedTools: string;
  requiresTools: string;
  stale: boolean;
  busy: boolean;
  hasError: boolean;
  adaptMessage: string | null;
  knownCategories: { id: string; label: string }[];
  categoryOptions: { id: string; label: string }[];
  onCategoryChange: (value: string) => void;
  onCategoryDescriptionChange: (value: string) => void;
  onWhenToUseChange: (value: string) => void;
  onAvoidWhenChange: (value: string) => void;
  onAllowedToolsChange: (value: string) => void;
  onRequiresToolsChange: (value: string) => void;
  onRepreview: () => void;
  onSuggestAdaptation: () => void;
  onApply: () => void;
  onCancel: () => void;
}) {
  if (!installPreview) {
    return (
      <section aria-label="安装技能" data-testid="skill-install-review" className="space-y-3 rounded-card border border-line bg-surface p-4">
        <header className="flex flex-wrap items-start justify-between gap-2">
          <div className="min-w-0">
            <h3 className="text-ui font-semibold text-ink">安装技能压缩包</h3>
            <p className="mt-1 break-all text-ui text-ink-2">{installArchive.filename} · {installArchive.size_bytes} bytes</p>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button size="xs" variant="quiet" disabled={busy} onClick={onCancel}>取消</Button>
            <Button size="xs" variant="quiet" disabled={busy} onClick={onRepreview}>重新生成预览</Button>
          </div>
        </header>
        {hasError ? null : <p role="status" className="text-ui text-ink-3">正在读取压缩包并生成安装预览…</p>}
      </section>
    );
  }

  return (
    <section aria-label="安装技能" data-testid="skill-install-review" className="space-y-3 rounded-card border border-line bg-surface p-4">
      <header className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <h3 className="text-ui font-semibold text-ink">安装技能：{installPreview.preview.skill_name}</h3>
          <p className="mt-1 break-all text-ui text-ink-2">{installPreview.preview.description || installArchive.filename}</p>
          <p className="mt-1 break-all font-mono text-meta text-ink-3">来源：{installArchive.filename} · {installPreview.preview.file_count} 个文件</p>
        </div>
        <Button size="xs" variant="quiet" disabled={busy} onClick={onCancel}>取消</Button>
      </header>
      <p className="text-ui text-ink-2">
        将安装到 <code className="break-all font-mono text-meta">{installPreview.preview.target}</code>。
      </p>
      <div className="grid gap-3 @3xl:grid-cols-2">
        <div className="space-y-2">
          <label htmlFor="skill-install-category" className="block text-meta font-medium text-ink-2">技能分类</label>
          <ProjectSelect
            id="skill-install-category"
            label="技能分类"
            ariaLabel="技能分类"
            value={category}
            options={categoryOptions}
            onChange={(value) => onCategoryChange(value ?? 'unclassified')}
            placeholder="选择分类"
          />
          {category && !knownCategories.some((option) => option.id === category) ? (
            <ProjectTextField
              label="自定义分类定义"
              ariaLabel="自定义分类定义"
              value={categoryDescription}
              onChange={onCategoryDescriptionChange}
              placeholder="简要说明这个自定义分类的适用范围"
            />
          ) : null}
        </div>
        <div className="space-y-2">
          <label htmlFor="skill-install-when" className="block text-meta font-medium text-ink-2">什么时候使用（逗号 / 换行分隔，可选）</label>
          <textarea
            id="skill-install-when"
            aria-label="什么时候使用"
            className="min-h-[64px] w-full rounded-control border border-line bg-field p-2 text-ui text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            value={whenToUse}
            onChange={(event) => onWhenToUseChange(event.target.value)}
          />
        </div>
        <div className="space-y-2">
          <label htmlFor="skill-install-avoid" className="block text-meta font-medium text-ink-2">什么时候不用（可选）</label>
          <textarea
            id="skill-install-avoid"
            aria-label="什么时候不用"
            className="min-h-[64px] w-full rounded-control border border-line bg-field p-2 text-ui text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            value={avoidWhen}
            onChange={(event) => onAvoidWhenChange(event.target.value)}
          />
        </div>
      </div>
      <div className="space-y-2">
        <div className="grid gap-3 @3xl:grid-cols-2">
          <div className="space-y-2">
            <label htmlFor="skill-install-allowed" className="block text-meta font-medium text-ink-2">允许工具声明（可选，逗号 / 换行分隔）</label>
            <textarea
              id="skill-install-allowed"
              aria-label="允许工具声明"
              placeholder="例如：read_chapter, write_file"
              className="min-h-[64px] w-full rounded-control border border-line bg-field p-2 text-ui text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              value={allowedTools}
              onChange={(event) => onAllowedToolsChange(event.target.value)}
            />
          </div>
          <div className="space-y-2">
            <label htmlFor="skill-install-requires" className="block text-meta font-medium text-ink-2">依赖工具声明（可选，必须是允许工具的子集）</label>
            <textarea
              id="skill-install-requires"
              aria-label="依赖工具声明"
              placeholder="例如：read_chapter"
              className="min-h-[64px] w-full rounded-control border border-line bg-field p-2 text-ui text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              value={requiresTools}
              onChange={(event) => onRequiresToolsChange(event.target.value)}
            />
          </div>
        </div>
        <p className="text-meta text-ink-3">工具声明只是兼容元数据：不授予权限，也不改变会话的授权模式；实际能用什么由宿主当轮声明与授权决定。</p>
        {installPreview.preview.source_declarations && (installPreview.preview.source_declarations.allowed_tools?.length || installPreview.preview.source_declarations.requires_tools?.length) ? (
          <p className="text-meta text-ink-3">原包声明：允许 {installPreview.preview.source_declarations.allowed_tools?.join(', ') || '未声明'}；依赖 {installPreview.preview.source_declarations.requires_tools?.join(', ') || '未声明'}。</p>
        ) : null}
        {installPreview.preview.tool_summary?.high_risk_tools?.length ? (
          <p className="text-meta text-ink-3">声明涉及的高风险工具：{installPreview.preview.tool_summary.high_risk_tools.join(', ')}（需宿主授权，本包不会自动获得）。</p>
        ) : null}
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" variant="secondary" disabled={busy} onClick={onSuggestAdaptation}>AI 建议适配</Button>
          {adaptMessage ? <p role="status" className="text-meta text-ink-2">{adaptMessage}</p> : null}
        </div>
      </div>
      {installPreview.preview.diff ? (
        <pre aria-label="安装预览" className="max-h-[320px] overflow-auto whitespace-pre-wrap rounded-control border border-line bg-field p-3 font-mono text-meta text-ink-2">{installPreview.preview.diff}</pre>
      ) : null}
      {stale ? <p role="status" className="text-meta text-orange">分类或提示已修改，请更新预览后再安装。</p> : null}
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" variant="secondary" disabled={busy} onClick={onRepreview}>
          {busy ? '正在生成预览…' : '更新预览'}
        </Button>
        <Button size="sm" variant="primary" disabled={busy || stale} onClick={onApply}>
          {busy ? '正在安装…' : '确认安装'}
        </Button>
      </div>
    </section>
  );
}
