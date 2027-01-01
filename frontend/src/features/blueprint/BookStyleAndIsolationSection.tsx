import { useLayoutEffect, useRef, useState } from 'react';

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
import { ANTI_AI_OPTIONS, POV_DISTANCE_OPTIONS, SCENE_TYPE_OPTIONS, SENTENCE_RHYTHM_OPTIONS } from './styleOptions';

const STYLE_PRESETS: ReadonlyArray<{
  id: string;
  label: string;
  patch: Partial<BlueprintStyleProfile>;
}> = [
  {
    id: 'gritty_action',
    label: '冷峻动作写实',
    patch: {
      pov_distance: 'close_third',
      sentence_rhythm: 'action_short',
      default_scene_type: 'action',
      anti_ai_strictness: 'strict',
    },
  },
  {
    id: 'suspense_investigation',
    label: '探案悬疑对峙',
    patch: {
      pov_distance: 'close_third',
      sentence_rhythm: 'balanced',
      default_scene_type: 'investigation',
      anti_ai_strictness: 'strict',
    },
  },
  {
    id: 'intimate_romance',
    label: '第一人称氛围',
    patch: {
      pov_distance: 'first_person',
      sentence_rhythm: 'atmospheric_long',
      default_scene_type: 'daily',
      anti_ai_strictness: 'standard',
    },
  },
  {
    id: 'ensemble_dialogue',
    label: '群像对话博弈',
    patch: {
      pov_distance: 'omniscient',
      sentence_rhythm: 'dialogue_driven',
      default_scene_type: 'confrontation',
      anti_ai_strictness: 'standard',
    },
  },
];

export function normalizedStyleProfile(content: BookBlueprintContent): Required<BlueprintStyleProfile> {
  const current = content.style_profile ?? {};
  return {
    pov_distance: current.pov_distance || 'unspecified',
    sentence_rhythm: current.sentence_rhythm || 'unspecified',
    default_scene_type: current.default_scene_type || 'auto',
    anti_ai_strictness: current.anti_ai_strictness || 'standard',
    dialogue_ratio_hint: current.dialogue_ratio_hint || '',
    custom_banned_phrases: Array.isArray(current.custom_banned_phrases) ? current.custom_banned_phrases : [],
    voice_exemplars: Array.isArray(current.voice_exemplars) ? current.voice_exemplars : [],
    contrast_pairs: Array.isArray(current.contrast_pairs) ? current.contrast_pairs : [],
  };
}

export function normalizedReferenceIsolation(content: BookBlueprintContent): BlueprintReferenceIsolation {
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

/**
 * Shared Book Style Compiler + Reference Isolation & Analysis Import sections.
 * Used by both BookBlueprintFields and NarrativeStudioWorkspace.
 */
export function BookStyleAndIsolationSection({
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
  const profile = normalizedStyleProfile(content);
  const isolation = normalizedReferenceIsolation(content);
  const previewKey = (style: BlueprintStyleProfile) => JSON.stringify([
    projectId, style, content.style_requirements, isolation.forbidden_proper_nouns,
  ]);
  const [example, setExample] = useState<{ key: string; value?: BlueprintStylePreviewResult; error?: string }>();
  const currentExample = example && example.key === previewKey(profile) ? example : undefined;
  const preview = currentExample?.value;
  const previewError = currentExample?.error;
  useLayoutEffect(() => {
    if (example && !currentExample) setExample(undefined);
  }, [example, currentExample]);
  const [previewBusy, setPreviewBusy] = useState(false);
  const [copiedPreview, setCopiedPreview] = useState(false);
  const [phraseInput, setPhraseInput] = useState('');
  const [exemplarInput, setExemplarInput] = useState('');
  const [aiPatternInput, setAiPatternInput] = useState('');
  const [preferredInput, setPreferredInput] = useState('');
  const [isoInput, setIsoInput] = useState('');
  const [importerOpen, setImporterOpen] = useState(false);
  const [analysisPath, setAnalysisPath] = useState('');
  const [analysisMarkdown, setAnalysisMarkdown] = useState('');
  const [importBusy, setImportBusy] = useState(false);
  const [importError, setImportError] = useState<string | null>(null);
  const editor = useRef<{ projectId?: string; content: BookBlueprintContent; disabled?: boolean; onChange: typeof onChange } | null>(null);
  useLayoutEffect(() => {
    editor.current = { projectId, content, disabled, onChange };
    return () => { editor.current = null; };
  }, [projectId, content, disabled, onChange]);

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
    const latest = editor.current;
    if (!latest) return;
    setImportBusy(false);
    if (latest.projectId !== projectId || latest.disabled || latest.content.structure !== content.structure
      || JSON.stringify(normalizedReferenceIsolation(latest.content)) !== JSON.stringify(isolation)) {
      setImportError('大纲或参考资料已有变化，请核对后重新导入。');
      return;
    }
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
    latest.onChange({
      ...latest.content,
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

  const addExemplar = () => {
    const clean = exemplarInput.trim();
    if (!clean || profile.voice_exemplars.length >= 2) return;
    if (!profile.voice_exemplars.includes(clean)) {
      updateProfile({ voice_exemplars: [...profile.voice_exemplars, clean] });
    }
    setExemplarInput('');
  };

  const removeExemplar = (index: number) => {
    updateProfile({
      voice_exemplars: profile.voice_exemplars.filter((_, idx) => idx !== index),
    });
  };

  const addContrastPair = () => {
    const aiPattern = aiPatternInput.trim();
    const preferred = preferredInput.trim();
    if (!aiPattern || !preferred || profile.contrast_pairs.length >= 12) return;
    const filtered = profile.contrast_pairs.filter((item) => item.ai_pattern !== aiPattern);
    updateProfile({ contrast_pairs: [...filtered, { ai_pattern: aiPattern, preferred }] });
    setAiPatternInput('');
    setPreferredInput('');
  };

  const removeContrastPair = (aiPattern: string) => {
    updateProfile({
      contrast_pairs: profile.contrast_pairs.filter((item) => item.ai_pattern !== aiPattern),
    });
  };

  const runPreview = async (overrideProfile?: Required<BlueprintStyleProfile>) => {
    if (!projectId || typeof previewBlueprintStyle !== 'function' || previewBusy) return;
    const activeProfile = overrideProfile ?? profile;
    setPreviewBusy(true);
    setExample(undefined);
    const sceneForPreview =
      activeProfile.default_scene_type === 'auto' ? 'confrontation' : activeProfile.default_scene_type;
    const payload: Parameters<typeof previewBlueprintStyle>[1] = {
      style_profile: activeProfile,
      style_requirements: content.style_requirements,
      scene_type: sceneForPreview,
    };
    if (isolation.forbidden_proper_nouns.length > 0) {
      payload.forbidden_proper_nouns = isolation.forbidden_proper_nouns;
    }
    const result = await previewBlueprintStyle(projectId, payload);
    setPreviewBusy(false);
    const key = previewKey(activeProfile);
    setExample(result.kind === 'ok' ? { key, value: result.value }
      : { key, error: result.kind === 'refused' ? result.message : '暂时无法预览文风要求' });
  };

  const applyPreset = (presetPatch: Partial<BlueprintStyleProfile>) => {
    const nextProfile: Required<BlueprintStyleProfile> = { ...profile, ...presetPatch };
    onChange({ ...content, style_profile: nextProfile });
    void runPreview(nextProfile);
  };

  return (
    <div className="grid gap-4">
      <section
        className="grid gap-3 rounded-card border border-line bg-inset p-4"
        aria-label="文风设置"
        data-testid="style-compiler-panel"
      >
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div className="grid gap-1">
            <h4 className="text-ui font-semibold text-ink">文风设置</h4>
            <p className="text-meta text-ink-3">写作时只参考适合当前场景的文风要求。</p>
          </div>
          {projectId ? (
            <Button
              size="xs"
              variant="secondary"
              disabled={disabled || previewBusy}
              onClick={() => { void runPreview(); }}
            >
              {previewBusy ? '正在整理…' : '预览文风要求'}
            </Button>
          ) : null}
        </div>
        <div className="flex flex-wrap items-center gap-1" role="group" aria-label="快捷文风预设">
          <span className="text-meta text-ink-3">一键预设：</span>
          {STYLE_PRESETS.map((preset) => (
            <Button
              key={preset.id}
              size="xs"
              variant="quiet"
              disabled={disabled}
              onClick={() => applyPreset(preset.patch)}
            >
              {preset.label}
            </Button>
          ))}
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
            label="适用场景"
            ariaLabel="适用场景"
            value={profile.default_scene_type}
            disabled={disabled}
            options={SCENE_TYPE_OPTIONS}
            onChange={(value) => updateProfile({ default_scene_type: value ?? 'auto' })}
          />
          <ProjectSelect
            label="减少 AI 腔"
            ariaLabel="减少 AI 腔"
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
        <details className="rounded-control border border-line-soft bg-surface p-2">
          <summary className="cursor-pointer select-none text-ui font-medium text-ink">
            语感示范样稿（{profile.voice_exemplars.length}/2）与纠偏对照表（{profile.contrast_pairs.length}/12）
          </summary>
          <div className="mt-2 grid gap-2">
            <div className="flex flex-wrap items-end gap-2">
              <ProjectTextAreaField
                label="添加语感示范样稿（仅学习句长与停顿节奏）"
                ariaLabel="添加语感示范样稿"
                className="min-w-0 flex-1"
                value={exemplarInput}
                rows={2}
                disabled={disabled || profile.voice_exemplars.length >= 2}
                placeholder="粘贴 1 段代表本书语气与节奏的示范文本（最多 2 段）"
                onChange={setExemplarInput}
              />
              <Button
                size="sm"
                variant="secondary"
                disabled={disabled || profile.voice_exemplars.length >= 2 || !exemplarInput.trim()}
                onClick={addExemplar}
              >
                添加样稿
              </Button>
            </div>
            {profile.voice_exemplars.length > 0 ? (
              <ul className="grid gap-2" aria-label="语感示范样稿列表">
                {profile.voice_exemplars.map((sample, index) => (
                  <li key={`${index}-${sample.slice(0, 12)}`} className="flex items-start justify-between gap-2 rounded-control border border-line bg-inset p-2 text-meta text-ink-2">
                    <span className="min-w-0 flex-1 whitespace-pre-wrap break-words">{sample}</span>
                    <Button size="xs" variant="quiet" disabled={disabled} onClick={() => removeExemplar(index)}>
                      移除
                    </Button>
                  </li>
                ))}
              </ul>
            ) : null}
            <div className="grid gap-2 sm:grid-cols-[1fr_1fr_auto] sm:items-end">
              <ProjectTextField
                label="避免的 AI 腔模式"
                ariaLabel="避免的 AI 腔模式"
                value={aiPatternInput}
                disabled={disabled || profile.contrast_pairs.length >= 12}
                placeholder="例如：心中五味杂陈"
                onChange={setAiPatternInput}
              />
              <ProjectTextField
                label="建议改写表达"
                ariaLabel="建议改写表达"
                value={preferredInput}
                disabled={disabled || profile.contrast_pairs.length >= 12}
                placeholder="例如：盯着茶杯沿的豁口不语"
                onChange={setPreferredInput}
              />
              <Button
                size="sm"
                variant="secondary"
                disabled={disabled || profile.contrast_pairs.length >= 12 || !aiPatternInput.trim() || !preferredInput.trim()}
                onClick={addContrastPair}
              >
                添加对照
              </Button>
            </div>
            {profile.contrast_pairs.length > 0 ? (
              <ul className="grid gap-2" aria-label="替换生硬表达的示例">
                {profile.contrast_pairs.map((pair) => (
                  <li key={pair.ai_pattern} className="flex items-center justify-between gap-2 rounded-control border border-line bg-inset px-2 py-1 text-meta text-ink-2">
                    <span className="min-w-0 flex-1 break-words">
                      避免：{pair.ai_pattern} → 改用：{pair.preferred}
                    </span>
                    <Button size="xs" variant="quiet" disabled={disabled} onClick={() => removeContrastPair(pair.ai_pattern)}>
                      移除
                    </Button>
                  </li>
                ))}
              </ul>
            ) : null}
          </div>
        </details>
        {previewError ? <p className="text-meta text-red" role="status">{previewError}</p> : null}
        {preview ? (
          <div
            className="rounded-control border border-line bg-surface p-2 text-meta"
            data-testid="style-compiler-preview"
          >
            <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
              <strong className="text-ink">
                文风示例预览（{preview.scene_label} · 约 {preview.estimated_tokens} tokens）
              </strong>
              <div className="flex items-center gap-2">
                {Number.isSafeInteger(preview.voice_card_count) && <span>声音卡 {preview.voice_card_count} 张</span>}
                <Button
                  size="xs"
                  variant="quiet"
                  onClick={() => {
                    void navigator.clipboard?.writeText(preview.compiled_text).then(() => {
                      setCopiedPreview(true);
                      setTimeout(() => setCopiedPreview(false), 1800);
                    }).catch(() => {});
                  }}
                >
                  {copiedPreview ? '已复制' : '复制文风要求'}
                </Button>
              </div>
            </div>
            <p className="mb-2 text-ink-2">示例假设所有配卡角色出场。当前章按已采用的文风、场景和实际出场人物选用。</p>
            <pre className="whitespace-pre-wrap break-words font-mono text-ink-2">{preview.compiled_text}</pre>
          </div>
        ) : null}
      </section>

      <section
        className="grid gap-3 rounded-card border border-line bg-inset p-4"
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
          <div className="grid gap-2 rounded-control border border-line bg-surface p-2">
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
        ) : (
          <p className="text-meta text-ink-3">尚未添加参考隔离专名。</p>
        )}
      </section>
    </div>
  );
}
