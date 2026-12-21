import { useState } from 'react';

import type {
  BlueprintReferenceIsolation,
  BlueprintStylePreviewResult,
  BlueprintStyleProfile,
  BookBlueprintContent,
} from './types';
import { importBlueprintAnalysis, previewBlueprintStyle } from './services';
import { Button } from '../../components/ui/Button';
import { ProjectSelect } from '../../components/forms/ProjectSelect';
import { ProjectTextAreaField } from '../../components/forms/ProjectTextAreaField';
import { ProjectTextField } from '../../components/forms/ProjectTextField';

/**
 * 全书蓝图字段（B07 + 可编译文风引擎）。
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

const POV_DISTANCE_OPTIONS = [
  { id: 'unspecified', label: '未指定（跟随章节/对话要求）' },
  { id: 'close_third', label: '贴身第三人称限知（禁止全知跳视角）' },
  { id: 'first_person', label: '第一人称限知（仅写“我”所感）' },
  { id: 'omniscient', label: '节制全知视角（切换须分段）' },
];

const SENTENCE_RHYTHM_OPTIONS = [
  { id: 'unspecified', label: '默认自然节奏' },
  { id: 'action_short', label: '短句动作推动（少形容词）' },
  { id: 'balanced', label: '张弛交替（长短句错落）' },
  { id: 'atmospheric_long', label: '氛围细描（感官与时间质感）' },
  { id: 'dialogue_driven', label: '对白主导（靠话锋与停顿推进）' },
];

const SCENE_TYPE_OPTIONS = [
  { id: 'auto', label: '随章节标签切换（打斗/对峙/日常）' },
  { id: 'confrontation', label: '对峙戏' },
  { id: 'action', label: '打斗/突围' },
  { id: 'daily', label: '日常/过渡' },
  { id: 'investigation', label: '探案/查验' },
  { id: 'general', label: '常规叙事' },
];

const ANTI_AI_OPTIONS = [
  { id: 'strict', label: '严格（禁用“不禁/仿佛/空气凝固”等）' },
  { id: 'standard', label: '标准（禁用高频模板腔）' },
  { id: 'off', label: '关闭' },
];

function normalizedProfile(content: BookBlueprintContent): Required<BlueprintStyleProfile> {
  const current = content.style_profile ?? {};
  return {
    pov_distance: current.pov_distance || 'unspecified',
    sentence_rhythm: current.sentence_rhythm || 'unspecified',
    default_scene_type: current.default_scene_type || 'auto',
    anti_ai_strictness: current.anti_ai_strictness || 'standard',
    dialogue_ratio_hint: current.dialogue_ratio_hint || '',
    custom_banned_phrases: Array.isArray(current.custom_banned_phrases) ? current.custom_banned_phrases : [],
  };
}

function normalizedIsolation(content: BookBlueprintContent): BlueprintReferenceIsolation {
  const current = content.reference_isolation;
  return {
    source_analysis_path: current?.source_analysis_path || '',
    template_name: current?.template_name || '',
    forbidden_proper_nouns: Array.isArray(current?.forbidden_proper_nouns)
      ? current.forbidden_proper_nouns
      : [],
    local_replacement_hints: current?.local_replacement_hints ?? {},
  };
}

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
  const profile = normalizedProfile(content);
  const isolation = normalizedIsolation(content);
  const [preview, setPreview] = useState<BlueprintStylePreviewResult | null>(null);
  const [previewBusy, setPreviewBusy] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [phraseInput, setPhraseInput] = useState('');
  const [isoInput, setIsoInput] = useState('');
  const [importerOpen, setImporterOpen] = useState(false);
  const [analysisPath, setAnalysisPath] = useState('');
  const [analysisMarkdown, setAnalysisMarkdown] = useState('');
  const [importBusy, setImportBusy] = useState(false);
  const [importError, setImportError] = useState<string | null>(null);

  const updateIsolation = (patch: Partial<BlueprintReferenceIsolation>) => {
    onChange({ ...content, reference_isolation: { ...isolation, ...patch } });
  };

  const addIsolationNoun = () => {
    const clean = isoInput.trim();
    if (!clean) return;
    if (!isolation.forbidden_proper_nouns.includes(clean)) {
      updateIsolation({
        forbidden_proper_nouns: [...isolation.forbidden_proper_nouns, clean],
      });
    }
    setIsoInput('');
  };

  const removeIsolationNoun = (noun: string) => {
    updateIsolation({
      forbidden_proper_nouns: isolation.forbidden_proper_nouns.filter((item) => item !== noun),
    });
  };

  const runImportAnalysis = async () => {
    if (!projectId || typeof importBlueprintAnalysis !== 'function' || importBusy) return;
    if (!analysisPath.trim() && !analysisMarkdown.trim()) return;
    setImportBusy(true);
    setImportError(null);
    const res = await importBlueprintAnalysis(projectId, {
      sourcePath: analysisPath.trim(),
      markdownText: analysisMarkdown,
    });
    setImportBusy(false);
    if (res.kind !== 'ok') {
      setImportError(res.kind === 'refused' ? res.message : '导入拆书结构失败');
      return;
    }
    const imported = res.value;
    const mergedStructure = content.structure.trim()
      ? `${content.structure.trim()}\n\n${imported.suggested_structure}`.trim()
      : imported.suggested_structure;
    const mergedNouns = [...new Set([
      ...isolation.forbidden_proper_nouns,
      ...imported.reference_isolation.forbidden_proper_nouns,
    ])];
    onChange({
      ...content,
      structure: mergedStructure,
      reference_isolation: {
        ...imported.reference_isolation,
        forbidden_proper_nouns: mergedNouns,
        local_replacement_hints: {
          ...isolation.local_replacement_hints,
          ...imported.reference_isolation.local_replacement_hints,
        },
      },
    });
    setImporterOpen(false);
    setAnalysisPath('');
    setAnalysisMarkdown('');
  };

  const updateProfile = (patch: Partial<BlueprintStyleProfile>) => {
    const nextProfile: Required<BlueprintStyleProfile> = { ...profile, ...patch };
    onChange({ ...content, style_profile: nextProfile });
  };

  const addBannedPhrase = () => {
    const clean = phraseInput.trim();
    if (!clean) return;
    if (!profile.custom_banned_phrases.includes(clean)) {
      updateProfile({ custom_banned_phrases: [...profile.custom_banned_phrases, clean] });
    }
    setPhraseInput('');
  };

  const removeBannedPhrase = (phrase: string) => {
    updateProfile({
      custom_banned_phrases: profile.custom_banned_phrases.filter((item) => item !== phrase),
    });
  };

  const runPreview = async () => {
    if (!projectId || typeof previewBlueprintStyle !== 'function' || previewBusy) return;
    setPreviewBusy(true);
    setPreviewError(null);
    const sceneForPreview =
      profile.default_scene_type === 'auto' ? 'confrontation' : profile.default_scene_type;
    const result = await previewBlueprintStyle(projectId, {
      style_profile: profile,
      style_requirements: content.style_requirements,
      scene_type: sceneForPreview,
    });
    setPreviewBusy(false);
    if (result.kind === 'ok') {
      setPreview(result.value);
    } else {
      setPreviewError(result.kind === 'refused' ? result.message : '编译预览暂不可用');
    }
  };

  return (
    <div className="grid gap-2" data-testid="book-blueprint-editor">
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

      <section
        className="mt-1 grid gap-2 rounded-card border border-line bg-inset p-3"
        aria-label="结构化文风参数（Style Compiler）"
        data-testid="style-compiler-panel"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h4 className="text-ui font-semibold text-ink">结构化文风参数（Style Compiler）</h4>
          {projectId ? (
            <Button
              size="xs"
              variant="secondary"
              disabled={disabled || previewBusy}
              onClick={() => { void runPreview(); }}
            >
              {previewBusy ? '编译中…' : '预览编译指令'}
            </Button>
          ) : null}
        </div>
        <div className="grid gap-2 sm:grid-cols-2">
          <ProjectSelect
            label="默认叙事视角距离"
            ariaLabel="默认叙事视角距离"
            value={profile.pov_distance}
            disabled={disabled}
            options={POV_DISTANCE_OPTIONS}
            onChange={(value) => updateProfile({ pov_distance: value ?? 'unspecified' })}
          />
          <ProjectSelect
            label="句式与对话节奏"
            ariaLabel="句式与对话节奏"
            value={profile.sentence_rhythm}
            disabled={disabled}
            options={SENTENCE_RHYTHM_OPTIONS}
            onChange={(value) => updateProfile({ sentence_rhythm: value ?? 'unspecified' })}
          />
          <ProjectSelect
            label="当前启用场景子集"
            ariaLabel="当前启用场景子集"
            value={profile.default_scene_type}
            disabled={disabled}
            options={SCENE_TYPE_OPTIONS}
            onChange={(value) => updateProfile({ default_scene_type: value ?? 'auto' })}
          />
          <ProjectSelect
            label="AI 腔抑制强度"
            ariaLabel="AI 腔抑制强度"
            value={profile.anti_ai_strictness}
            disabled={disabled}
            options={ANTI_AI_OPTIONS}
            onChange={(value) => updateProfile({ anti_ai_strictness: value ?? 'standard' })}
          />
        </div>
        <div className="grid gap-2 sm:grid-cols-2">
          <ProjectTextField
            label="对话占比参考（选填）"
            ariaLabel="对话占比参考"
            value={profile.dialogue_ratio_hint}
            disabled={disabled}
            placeholder="例如 40~55%"
            onChange={(value) => updateProfile({ dialogue_ratio_hint: value })}
          />
          <div className="flex items-end gap-2">
            <ProjectTextField
              label="追加自定义禁用词"
              ariaLabel="追加自定义禁用词"
              className="min-w-0 flex-1"
              value={phraseInput}
              disabled={disabled}
              placeholder="例如：空气凝固 / 不禁"
              onChange={setPhraseInput}
            />
            <Button size="sm" variant="secondary" disabled={disabled || !phraseInput.trim()} onClick={addBannedPhrase}>
              添加禁用词
            </Button>
          </div>
        </div>
        {profile.custom_banned_phrases.length > 0 ? (
          <ul className="flex flex-wrap gap-1" aria-label="自定义禁用词表">
            {profile.custom_banned_phrases.map((phrase) => (
              <li key={phrase}>
                <Button
                  size="xs"
                  variant="quiet"
                  disabled={disabled}
                  aria-label={`移除禁用词 ${phrase}`}
                  onClick={() => removeBannedPhrase(phrase)}
                >
                  禁用：{phrase} ×
                </Button>
              </li>
            ))}
          </ul>
        ) : null}
        {previewError ? <p className="text-meta text-red" role="status">{previewError}</p> : null}
        {preview ? (
          <div
            className="rounded-control border border-line bg-surface p-2.5 text-meta"
            data-testid="style-compiler-preview"
          >
            <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
              <strong className="text-ink">
                编译预览（{preview.scene_label} · 约 {preview.estimated_tokens} tokens）
              </strong>
              <span className="rounded-full bg-inset px-2 py-0.5 text-accent">替代全量静态长规则</span>
            </div>
            <pre className="whitespace-pre-wrap break-words font-mono text-ink-2">{preview.compiled_text}</pre>
          </div>
        ) : null}
      </section>

      <section
        className="mt-1 grid gap-2 rounded-card border border-line bg-inset p-3"
        aria-label="参考拆书模板与专名防泄漏隔离表"
        data-testid="reference-isolation-panel"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h4 className="text-ui font-semibold text-ink">参考拆书模板与专名防泄漏隔离表</h4>
            <p className="text-meta text-ink-3">
              {isolation.template_name
                ? `已关联模板：${isolation.template_name} · 起草与审稿时自动扫描防串名`
                : '可从项目内拆书笔记导入结构骨架，并将参考书专名加入防泄漏隔离词表'}
            </p>
          </div>
          {projectId ? (
            <Button
              size="xs"
              variant="secondary"
              disabled={disabled}
              onClick={() => setImporterOpen((open) => !open)}
            >
              {importerOpen ? '收起导入' : '从拆书导入'}
            </Button>
          ) : null}
        </div>
        {importerOpen ? (
          <div className="grid gap-2 rounded-control border border-line bg-surface p-2.5">
            <ProjectTextField
              label="项目内拆书笔记路径（选填）"
              ariaLabel="项目内拆书笔记路径"
              value={analysisPath}
              disabled={disabled || importBusy}
              placeholder="例如：notes/参考样本甲拆书.md"
              onChange={setAnalysisPath}
            />
            <ProjectTextAreaField
              label="或直接粘贴拆书 Markdown"
              ariaLabel="粘贴拆书 Markdown"
              value={analysisMarkdown}
              rows={3}
              disabled={disabled || importBusy}
              onChange={setAnalysisMarkdown}
            />
            {importError ? <p className="text-meta text-red" role="status">{importError}</p> : null}
            <div className="flex justify-end gap-2">
              <Button size="xs" variant="ghost" disabled={importBusy} onClick={() => setImporterOpen(false)}>取消</Button>
              <Button
                size="xs"
                variant="primary"
                disabled={disabled || importBusy || (!analysisPath.trim() && !analysisMarkdown.trim())}
                onClick={() => { void runImportAnalysis(); }}
              >
                {importBusy ? '解析导入中…' : '提取结构与隔离专名'}
              </Button>
            </div>
          </div>
        ) : null}
        <div className="flex flex-wrap items-end gap-2">
          <ProjectTextField
            label="添加参考隔离专名"
            ariaLabel="添加参考隔离专名"
            className="min-w-0 flex-1"
            value={isoInput}
            disabled={disabled}
            placeholder="例如：顾长安 / 天机阁 / 太虚剑气"
            onChange={setIsoInput}
          />
          <Button size="sm" variant="secondary" disabled={disabled || !isoInput.trim()} onClick={addIsolationNoun}>
            + 添加隔离词
          </Button>
        </div>
        {isolation.forbidden_proper_nouns.length > 0 ? (
          <ul className="flex flex-wrap gap-1" aria-label="参考隔离词表">
            {isolation.forbidden_proper_nouns.map((noun) => (
              <li key={noun}>
                <Button
                  size="xs"
                  variant="quiet"
                  disabled={disabled}
                  aria-label={`移除隔离词 ${noun}`}
                  onClick={() => removeIsolationNoun(noun)}
                >
                  禁混入：{noun} ×
                </Button>
              </li>
            ))}
          </ul>
        ) : null}
      </section>

      <p className="text-meta text-ink-3">
        资料引用 {content.references.length} 条 · 故事线规划 {content.thread_plans.length} 条 · 章节备注{' '}
        {content.chapter_notes.length} 条
      </p>
    </div>
  );
}
