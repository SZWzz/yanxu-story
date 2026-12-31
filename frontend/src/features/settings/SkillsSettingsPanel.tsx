import { authorErrorDetail } from '../../lib/authorLabels';
import { skillTitle } from '../../lib/expertSkillLabels';
import { useCallback, useEffect, useRef, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { SkillEditorPanel, SkillPreviewPanel } from './skills/SkillEditorPanel';
import { SkillHubSection } from './skills/SkillHubSection';
import { SkillInstallReviewPanel } from './skills/SkillInstallReviewPanel';
import {
  adaptInstallSettingsSkill,
  applyInstallSettingsSkill,
  applySettingsSkillManage,
  fetchSettingsSkills,
  inspectSettingsSkillStore,
  previewInstallSettingsSkill,
  previewSettingsSkillManage,
  searchSettingsSkillStore,
  uploadSettingsSkillArchive,
  viewSettingsSkill,
  type SkillArchiveUpload,
  type SkillCatalog,
  type SkillInstallPayload,
  type SkillInstallPreview,
  type SkillManagePayload,
  type SkillManagePreview,
  type SkillStoreCandidate,
  type SkillView,
} from '../../services/skills';

type CatalogState =
  | { kind: 'loading' }
  | { kind: 'ready'; catalog: SkillCatalog }
  | { kind: 'unauthorized' }
  | { kind: 'failed'; detail: string };

type ViewState =
  | { kind: 'idle' }
  | { kind: 'loading' }
  | { kind: 'ready'; skill: SkillView }
  | { kind: 'failed'; detail: string };

type EditorState =
  | { mode: 'create'; name: string; content: string; category: string; whenToUse: string; avoidWhen: string; allowedTools: string; requiresTools: string }
  | { mode: 'edit'; name: string; content: string; expectedHash: string; category: string; whenToUse: string; avoidWhen: string; allowedTools: string; requiresTools: string };

type PreviewState = {
  payload: SkillManagePayload;
  preview: SkillManagePreview;
};

type InstallPreviewState = {
  payload: SkillInstallPayload;
  preview: SkillInstallPreview;
};

type UninstallTarget = {
  name: string;
  fingerprint: string;
  from: 'list' | 'detail';
};

const SKILL_CATEGORY_OPTIONS: { id: string; label: string }[] = [
  { id: 'unclassified', label: '未归类（稍后再分）' },
  { id: 'story-planning', label: '故事规划' },
  { id: 'story-writing', label: '正文写作' },
  { id: 'story-review', label: '审阅与校对' },
  { id: 'research', label: '资料与研究' },
  { id: 'story-import', label: '旧稿导入' },
  { id: 'story-cover', label: '封面设计' },
  { id: 'workspace', label: '工作区操作' },
  { id: 'general', label: '通用' },
];

function splitCues(value: string): string[] {
  return value
    .split(/[\n,，、]/)
    .map((item) => item.trim())
    .filter(Boolean)
    .slice(0, 6);
}

function splitToolNames(value: string): string[] {
  return value
    .split(/[\n,，、\s]+/)
    .map((item) => item.trim())
    .filter(Boolean)
    .slice(0, 64);
}

function cuesFromMetadata(value: unknown): string {
  return Array.isArray(value) ? value.filter((cue): cue is string => typeof cue === 'string').join('\n') : '';
}

function buildManagePayload(editor: EditorState): SkillManagePayload {
  const common: SkillManagePayload = {
    action: editor.mode === 'create' ? 'create' : 'update',
    name: editor.name.trim(),
    content: editor.content,
    category: editor.category || 'unclassified',
    when_to_use: splitCues(editor.whenToUse),
    avoid_when: splitCues(editor.avoidWhen),
  };
  const allowedTools = splitToolNames(editor.allowedTools);
  const requiresTools = splitToolNames(editor.requiresTools);
  if (allowedTools.length) common.allowed_tools = allowedTools;
  if (requiresTools.length) common.requires_tools = requiresTools;
  return editor.mode === 'edit' ? { ...common, expected_hash: editor.expectedHash } : common;
}

const NEW_SKILL_TEMPLATE = `---
name: my-skill
description: 一句话说明这个技能什么时候使用。
---

# My Skill

1. 说明这个技能要完成什么。
2. 说明需要读取哪些资料、遵守哪些边界。
3. 说明如何核对结果。
`;

function sourceLabel(source: string): string {
  return source === 'builtin' ? '内置' : '项目';
}

function categoryLabel(category: string | undefined): string {
  if (!category || category === 'unclassified') return '未归类';
  return SKILL_CATEGORY_OPTIONS.find((option) => option.id === category)?.label ?? category;
}

function failureText(detail: string): string {
  if (detail === 'network') return '本地服务没有响应，技能目录暂时读不到。';
  return authorErrorDetail(detail);
}

/**
 * 设置 → 技能库。
 *
 * 列表是全宽两列卡片网格；点击卡片进入详情视图。项目技能卡片可卸载，卸载沿用
 * SkillRuntime 的 delete 预览 / 应用流程，移入可恢复的回收站。内置技能只读。
 * 安装、新建、编辑仍走“预览 → 确认”，技能文本不能授予工具权限。
 */
export function SkillsSettingsPanel({ projectId }: { projectId: string }) {
  const [catalogState, setCatalogState] = useState<CatalogState>({ kind: 'loading' });
  const [reload, setReload] = useState(0);
  const [selectedName, setSelectedName] = useState<string | null>(null);
  const [viewState, setViewState] = useState<ViewState>({ kind: 'idle' });
  const [editor, setEditor] = useState<EditorState | null>(null);
  const [preview, setPreview] = useState<PreviewState | null>(null);
  const [previewStale, setPreviewStale] = useState(false);
  const [installArchive, setInstallArchive] = useState<SkillArchiveUpload | null>(null);
  const [installPreview, setInstallPreview] = useState<InstallPreviewState | null>(null);
  const [installPreviewStale, setInstallPreviewStale] = useState(false);
  const [installCategory, setInstallCategory] = useState('unclassified');
  const [installCategoryDescription, setInstallCategoryDescription] = useState('');
  const [installWhenToUse, setInstallWhenToUse] = useState('');
  const [installAvoidWhen, setInstallAvoidWhen] = useState('');
  const [installAllowedTools, setInstallAllowedTools] = useState('');
  const [installRequiresTools, setInstallRequiresTools] = useState('');
  const [storeQuery, setStoreQuery] = useState('');
  const [storeResults, setStoreResults] = useState<SkillStoreCandidate[] | null>(null);
  const [storeMessage, setStoreMessage] = useState<string | null>(null);
  const [adaptMessage, setAdaptMessage] = useState<string | null>(null);
  const [uploadingArchive, setUploadingArchive] = useState(false);
  const [uninstallTarget, setUninstallTarget] = useState<UninstallTarget | null>(null);
  const [uninstallError, setUninstallError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const installInput = useRef<HTMLInputElement>(null);
  const cardRefs = useRef<Record<string, HTMLButtonElement | null>>({});
  const detailHeadingRef = useRef<HTMLHeadingElement>(null);
  const catalogGenRef = useRef(0);
  const viewGenRef = useRef(0);
  const activeProjectRef = useRef(projectId);

  useEffect(() => {
    activeProjectRef.current = projectId;
    catalogGenRef.current += 1;
    viewGenRef.current += 1;
  }, [projectId]);

  const loadCatalog = useCallback(async () => {
    const gen = ++catalogGenRef.current;
    const requestedProject = projectId;
    setCatalogState({ kind: 'loading' });
    const result = await fetchSettingsSkills(requestedProject);
    if (catalogGenRef.current !== gen || activeProjectRef.current !== requestedProject) return;
    if (result.kind === 'ok') setCatalogState({ kind: 'ready', catalog: result.catalog });
    else if (result.kind === 'unauthorized') setCatalogState({ kind: 'unauthorized' });
    else setCatalogState({ kind: 'failed', detail: result.detail });
  }, [projectId]);

  useEffect(() => {
    void loadCatalog();
  }, [loadCatalog, reload]);

  const selectSkill = async (name: string) => {
    const gen = ++viewGenRef.current;
    const requestedProject = projectId;
    setSelectedName(name);
    setEditor(null);
    setPreview(null);
    setPreviewStale(false);
    setInstallArchive(null);
    setInstallPreview(null);
    setUninstallTarget(null);
    setUninstallError(null);
    setError(null);
    setNotice(null);
    setViewState({ kind: 'loading' });
    const result = await viewSettingsSkill(requestedProject, name);
    if (viewGenRef.current !== gen || activeProjectRef.current !== requestedProject) return;
    if (result.kind === 'ok') setViewState({ kind: 'ready', skill: result.skill });
    else if (result.kind === 'unauthorized') setViewState({ kind: 'failed', detail: '需要登录。' });
    else setViewState({ kind: 'failed', detail: result.detail });
  };

  const backToList = useCallback(() => {
    const name = selectedName;
    setSelectedName(null);
    setViewState({ kind: 'idle' });
    setEditor(null);
    setPreview(null);
    setPreviewStale(false);
    setUninstallTarget(null);
    setUninstallError(null);
    setError(null);
    if (name) window.setTimeout(() => cardRefs.current[name]?.focus(), 0);
  }, [selectedName]);

  const startCreate = () => {
    setSelectedName(null);
    setViewState({ kind: 'idle' });
    setPreview(null);
    setPreviewStale(false);
    setInstallArchive(null);
    setInstallPreview(null);
    setUninstallTarget(null);
    setUninstallError(null);
    setError(null);
    setNotice(null);
    setEditor({
      mode: 'create',
      name: '',
      content: NEW_SKILL_TEMPLATE,
      category: 'unclassified',
      whenToUse: '',
      avoidWhen: '',
      allowedTools: '',
      requiresTools: '',
    });
  };

  const startEdit = (skill: SkillView) => {
    setPreview(null);
    setPreviewStale(false);
    setUninstallTarget(null);
    setUninstallError(null);
    setError(null);
    setNotice(null);
    const metadata = skill.metadata;
    setEditor({
      mode: 'edit',
      name: skill.name,
      content: skill.content,
      expectedHash: skill.fingerprint,
      category: (typeof metadata?.category === 'string' && metadata.category) || 'unclassified',
      whenToUse: cuesFromMetadata(metadata?.when_to_use),
      avoidWhen: cuesFromMetadata(metadata?.avoid_when),
      allowedTools: cuesFromMetadata(metadata?.allowed_tools),
      requiresTools: cuesFromMetadata(metadata?.requires_tools),
    });
  };

  const cancelEditor = () => {
    setEditor(null);
    setPreview(null);
    setPreviewStale(false);
    setError(null);
  };

  const updateEditor = (patch: Partial<Pick<EditorState, 'name' | 'content' | 'category' | 'whenToUse' | 'avoidWhen' | 'allowedTools' | 'requiresTools'>>) => {
    if (!editor) return;
    setEditor({ ...editor, ...patch });
    if (preview) setPreviewStale(true);
  };

  const previewSave = async () => {
    if (!editor || busy) return;
    const payload = buildManagePayload(editor);
    const name = payload.name;
    if (!name) {
      setError('请填写技能名称，只使用小写英文字母、数字和短横线。');
      return;
    }
    setBusy(true);
    setError(null);
    setNotice(null);
    const result = await previewSettingsSkillManage(projectId, payload);
    setBusy(false);
    if (result.kind === 'ok') {
      setPreview({ payload, preview: result.preview });
      setPreviewStale(false);
    }
    else if (result.kind === 'unauthorized') setError('需要登录。');
    else setError(authorErrorDetail(result.detail));
  };

  const applyPreview = async () => {
    if (!preview || previewStale || busy) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    const result = await applySettingsSkillManage(projectId, preview.payload);
    setBusy(false);
    if (result.kind === 'unauthorized') {
      setError('需要登录。');
      return;
    }
    if (result.kind === 'failed') {
      setError(authorErrorDetail(result.detail));
      return;
    }
    const applied = result.result;
    setPreview(null);
    setPreviewStale(false);
    setEditor(null);
    await loadCatalog();
    await selectSkill(applied.skill_name);
    setNotice(`已保存技能 ${applied.skill_name}。`);
  };

  const clearStoreSearch = () => {
    setStoreQuery('');
    setStoreResults(null);
    setStoreMessage(null);
  };

  const runStoreSearch = async (queryOverride?: string) => {
    const keyword = (queryOverride ?? storeQuery).trim();
    if (busy) return;
    if (!keyword) {
      setStoreResults(null);
      setStoreMessage(null);
      return;
    }
    setBusy(true);
    setStoreMessage(null);
    const result = await searchSettingsSkillStore(projectId, keyword);
    setBusy(false);
    if (result.kind !== 'ok') {
      setStoreMessage(result.kind === 'unauthorized' ? '需要登录。' : authorErrorDetail(result.detail));
      setStoreResults(null);
      return;
    }
    setStoreResults(result.items);
    setStoreMessage(`共 ${result.total} 个结果。下载后会检查技能包，确认前不会安装。`);
  };

  const refresh = async () => {
    setUninstallTarget(null);
    setUninstallError(null);
    setReload((value) => value + 1);
    if (selectedName) await selectSkill(selectedName);
    if (storeResults !== null || storeMessage !== null) {
      if (storeQuery.trim()) {
        await runStoreSearch(storeQuery);
      } else {
        setStoreResults(null);
        setStoreMessage(null);
      }
    }
  };

  const beginUninstall = async (name: string, from: 'list' | 'detail') => {
    if (busy) return;
    if (uninstallTarget?.name === name) {
      setUninstallTarget(null);
      setUninstallError(null);
      return;
    }
    setUninstallError(null);
    setError(null);
    setNotice(null);
    setBusy(true);
    const viewed = await viewSettingsSkill(projectId, name);
    setBusy(false);
    if (viewed.kind === 'ok') {
      setUninstallTarget({ name, fingerprint: viewed.skill.fingerprint, from });
    } else if (viewed.kind === 'unauthorized') {
      setError('需要登录。');
    } else {
      setError(authorErrorDetail(viewed.detail));
    }
  };

  const confirmUninstall = async () => {
    if (!uninstallTarget || busy) return;
    const target = uninstallTarget;
    setBusy(true);
    setUninstallError(null);
    const payload: SkillManagePayload = {
      action: 'delete',
      name: target.name,
      expected_hash: target.fingerprint,
    };
    const previewResult = await previewSettingsSkillManage(projectId, payload);
    if (previewResult.kind !== 'ok') {
      setBusy(false);
      if (previewResult.kind === 'unauthorized') setUninstallError('需要登录。');
      else setUninstallError(authorErrorDetail(previewResult.detail));
      return;
    }
    const applyResult = await applySettingsSkillManage(projectId, payload);
    setBusy(false);
    if (applyResult.kind !== 'ok') {
      if (applyResult.kind === 'unauthorized') setUninstallError('需要登录。');
      else setUninstallError(authorErrorDetail(applyResult.detail));
      return;
    }
    const applied = applyResult.result;
    setUninstallTarget(null);
    setUninstallError(null);
    await loadCatalog();
    if (target.from === 'detail') {
      setSelectedName(null);
      setViewState({ kind: 'idle' });
      setEditor(null);
      setPreview(null);
      setPreviewStale(false);
    }
    setNotice(`已卸载技能 ${applied.skill_name}。`);
  };

  const cancelUninstall = () => {
    setUninstallTarget(null);
    setUninstallError(null);
  };

  const buildInstallPayload = (archive: SkillArchiveUpload): SkillInstallPayload => ({
    archive_id: archive.archive_id,
    sha256: archive.sha256,
    category: installCategory,
    ...(installCategoryDescription && installCategory !== 'unclassified' ? { category_description: installCategoryDescription } : {}),
    when_to_use: splitCues(installWhenToUse),
    avoid_when: splitCues(installAvoidWhen),
    allowed_tools: splitToolNames(installAllowedTools),
    requires_tools: splitToolNames(installRequiresTools),
  });

  const stageStoreCandidate = async (candidate: SkillStoreCandidate) => {
    if (busy) return;
    setBusy(true);
    setError(null);
    setAdaptMessage(null);
    setStoreMessage(null);
    const result = await inspectSettingsSkillStore(projectId, {
      namespace: candidate.namespace, slug: candidate.slug, version: candidate.version ?? undefined,
    });
    setBusy(false);
    if (result.kind !== 'ok') {
      setError(result.kind === 'unauthorized' ? '需要登录。' : authorErrorDetail(result.detail));
      return;
    }
    const staged = result;
    setEditor(null);
    setPreview(null);
    setInstallArchive({
      project_id: staged.project_id, archive_id: staged.archive_id, filename: staged.filename,
      sha256: staged.sha256, size_bytes: staged.size_bytes,
    });
    setInstallCategory('unclassified');
    setInstallCategoryDescription('');
    setInstallWhenToUse('');
    setInstallAvoidWhen('');
    setInstallAllowedTools((staged.source_declarations?.allowed_tools ?? []).join(', '));
    setInstallRequiresTools((staged.source_declarations?.requires_tools ?? []).join(', '));
    // Raw package declarations are untrusted compatibility metadata (for
    // example Bash/Read), not host-adapted tools. Do not send them back as an
    // explicit adaptation; the author adapts them or asks AI for a suggestion.
    await runInstallPreview({
      archive_id: staged.archive_id, sha256: staged.sha256, category: 'unclassified',
      when_to_use: [], avoid_when: [],
    });
  };

  const suggestAdaptation = async () => {
    if (!installArchive || busy) return;
    setBusy(true);
    setAdaptMessage(null);
    const result = await adaptInstallSettingsSkill(projectId, {
      archive_id: installArchive.archive_id, sha256: installArchive.sha256,
    });
    setBusy(false);
    if (result.kind !== 'ok') {
      setAdaptMessage(result.kind === 'unauthorized' ? '需要登录后才能生成建议。' : `无法生成设置建议：${authorErrorDetail(result.detail)}`);
      return;
    }
    const adaptation = result;
    if (adaptation.status !== 'suggested' || !adaptation.suggestion) {
      setAdaptMessage(adaptation.detail ?? '模型没有给出可用建议。');
      return;
    }
    const suggestion = adaptation.suggestion;
    setInstallCategory(suggestion.category === 'unclassified' ? 'unclassified' : suggestion.category);
    setInstallCategoryDescription(suggestion.custom_category ?? (SKILL_CATEGORY_OPTIONS.some((option) => option.id === suggestion.category) ? '' : suggestion.category_description));
    setInstallWhenToUse(suggestion.when_to_use.join(', '));
    setInstallAvoidWhen(suggestion.avoid_when.join(', '));
    setInstallAllowedTools(suggestion.allowed_tools.join(', '));
    setInstallRequiresTools(suggestion.requires_tools.join(', '));
    setInstallPreviewStale(true);
    setAdaptMessage('已填入 AI 建议。请核对分类、使用时机和工具，更新预览后再安装。选择工具不会自动授权。');
  };

  const runInstallPreview = async (payload: SkillInstallPayload) => {
    setBusy(true);
    setError(null);
    const result = await previewInstallSettingsSkill(projectId, payload);
    setBusy(false);
    if (result.kind === 'ok') {
      setInstallPreview({ payload, preview: result.preview });
      setInstallPreviewStale(false);
    }
    else if (result.kind === 'unauthorized') setError('需要登录。');
    else setError(authorErrorDetail(result.detail));
  };

  const chooseArchive = async (file: File | null) => {
    if (!file || uploadingArchive || busy) return;
    if (!file.name.toLowerCase().endsWith('.zip')) {
      setError('请选择 ZIP 格式的技能压缩包。');
      return;
    }
    if (file.size <= 0 || file.size > 10 * 1024 * 1024) {
      setError(file.size <= 0 ? '技能压缩包是空的。' : '技能压缩包不能超过 10 MB。');
      return;
    }
    setError(null);
    setNotice(null);
    setEditor(null);
    setPreview(null);
    setPreviewStale(false);
    setUninstallTarget(null);
    setUninstallError(null);
    setInstallPreview(null);
    setInstallPreviewStale(false);
    setInstallArchive(null);
    setUploadingArchive(true);
    const result = await uploadSettingsSkillArchive(projectId, file);
    setUploadingArchive(false);
    if (result.kind !== 'ok') {
      if (result.kind === 'unauthorized') setError('需要登录后才能安装技能。');
      else setError(result.detail === 'network' ? '上传结果未确认，请重新选择压缩包。' : `技能压缩包上传失败：${authorErrorDetail(result.detail)}`);
      return;
    }
    setInstallArchive(result.attachment);
    setInstallCategory('unclassified');
    setInstallCategoryDescription('');
    setInstallWhenToUse('');
    setInstallAvoidWhen('');
    setInstallAllowedTools('');
    setInstallRequiresTools('');
    setAdaptMessage(null);
    await runInstallPreview({
      archive_id: result.attachment.archive_id,
      sha256: result.attachment.sha256,
      category: 'unclassified',
      when_to_use: [],
      avoid_when: [],
    });
  };

  const repreviewInstall = async () => {
    if (!installArchive || busy) return;
    setInstallPreview(null);
    await runInstallPreview(buildInstallPayload(installArchive));
  };

  const applyInstall = async () => {
    if (!installPreview || busy) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    const result = await applyInstallSettingsSkill(projectId, installPreview.payload);
    setBusy(false);
    if (result.kind === 'unauthorized') {
      setError('需要登录。');
      return;
    }
    if (result.kind === 'failed') {
      setError(authorErrorDetail(result.detail));
      return;
    }
    const installed = result.result;
    setInstallPreview(null);
    setInstallPreviewStale(false);
    setInstallArchive(null);
    await loadCatalog();
    await selectSkill(installed.skill_name);
    setNotice(`已安装技能 ${installed.skill_name}。`);
  };

  const cancelInstall = () => {
    setInstallArchive(null);
    setInstallPreview(null);
    setInstallPreviewStale(false);
    setAdaptMessage(null);
    setError(null);
  };

  useEffect(() => {
    if (!selectedName) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      if (editor) {
        cancelEditor();
        return;
      }
      if (preview) {
        setPreview(null);
        setPreviewStale(false);
        return;
      }
      backToList();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [selectedName, editor, preview, backToList]);

  useEffect(() => {
    if (selectedName && viewState.kind === 'ready' && !editor && !preview) {
      detailHeadingRef.current?.focus();
    }
  }, [selectedName, viewState.kind, editor, preview]);

  const catalog = catalogState.kind === 'ready' ? catalogState.catalog : null;
  const staleNames = new Set((catalog?.audit.stale ?? []).map((item) => item.name));
  const categoryOptionsFor = (current: string) => current && !SKILL_CATEGORY_OPTIONS.some((option) => option.id === current)
    ? [...SKILL_CATEGORY_OPTIONS, { id: current, label: `自定义：${current}` }]
    : SKILL_CATEGORY_OPTIONS;

  const editorPanel = editor ? (
    <SkillEditorPanel
      editor={editor}
      categoryOptions={categoryOptionsFor(editor.category)}
      busy={busy}
      onChange={updateEditor}
      onPreview={() => void previewSave()}
      onCancel={cancelEditor}
    />
  ) : null;

  const previewPanel = preview ? (
    <SkillPreviewPanel
      preview={preview}
      stale={previewStale}
      busy={busy}
      categoryLabel={categoryLabel}
      onApply={() => void applyPreview()}
      onCancel={() => { setPreview(null); setPreviewStale(false); }}
    />
  ) : null;

  const installReview = installArchive ? (
    <SkillInstallReviewPanel
      installArchive={installArchive}
      installPreview={installPreview}
      category={installCategory}
      categoryDescription={installCategoryDescription}
      whenToUse={installWhenToUse}
      avoidWhen={installAvoidWhen}
      allowedTools={installAllowedTools}
      requiresTools={installRequiresTools}
      stale={installPreviewStale}
      busy={busy}
      hasError={Boolean(error)}
      adaptMessage={adaptMessage}
      knownCategories={SKILL_CATEGORY_OPTIONS}
      categoryOptions={categoryOptionsFor(installCategory)}
      onCategoryChange={(value) => { setInstallCategory(value); setInstallPreviewStale(true); }}
      onCategoryDescriptionChange={(value) => { setInstallCategoryDescription(value); setInstallPreviewStale(true); }}
      onWhenToUseChange={(value) => { setInstallWhenToUse(value); setInstallPreviewStale(true); }}
      onAvoidWhenChange={(value) => { setInstallAvoidWhen(value); setInstallPreviewStale(true); }}
      onAllowedToolsChange={(value) => { setInstallAllowedTools(value); setInstallPreviewStale(true); }}
      onRequiresToolsChange={(value) => { setInstallRequiresTools(value); setInstallPreviewStale(true); }}
      onRepreview={() => void repreviewInstall()}
      onSuggestAdaptation={() => void suggestAdaptation()}
      onApply={() => void applyInstall()}
      onCancel={cancelInstall}
    />
  ) : null;

  const listView = (
    <>
      <header className="flex flex-wrap items-start gap-3">
        <div className="min-w-0 flex-1">
          <h2 className="text-title font-semibold text-ink">技能库</h2>
        </div>
        <div className="flex flex-wrap gap-2">
          <input
            ref={installInput}
            type="file"
            accept=".zip,application/zip,application/x-zip-compressed"
            aria-label="选择技能压缩包"
            className="hidden"
            onChange={(event) => {
              const file = event.target.files?.[0] ?? null;
              event.target.value = '';
              void chooseArchive(file);
            }}
          />
          <Button size="sm" variant="quiet" onClick={() => void refresh()}>刷新</Button>
          <Button size="sm" variant="accent" disabled={uploadingArchive || busy} onClick={() => installInput.current?.click()}>
            {uploadingArchive ? '正在上传…' : '安装技能'}
          </Button>
          <Button size="sm" variant="primary" onClick={startCreate}>新建技能</Button>
        </div>
      </header>

      {notice ? <p role="status" className="rounded-card border border-line bg-surface px-3 py-2 text-ui text-ink-2">{notice}</p> : null}
      {error ? <p role="alert" className="rounded-card border border-red/30 bg-surface px-3 py-2 text-ui text-red">{error}</p> : null}

      <SkillHubSection
        query={storeQuery}
        message={storeMessage}
        results={storeResults}
        busy={busy}
        onQueryChange={(next) => {
          setStoreQuery(next);
          if (!next.trim()) {
            setStoreResults(null);
            setStoreMessage(null);
          }
        }}
        onSearch={() => void runStoreSearch()}
        onClear={clearStoreSearch}
        onStageCandidate={(candidate) => void stageStoreCandidate(candidate)}
      />

      {installReview}
      {editorPanel}
      {previewPanel}

      {catalogState.kind === 'loading' ? <p role="status" className="text-ui text-ink-3">正在读取技能目录…</p> : null}
      {catalogState.kind === 'unauthorized' ? <p role="alert" className="text-ui text-red">需要登录后才能管理技能。</p> : null}
      {catalogState.kind === 'failed' ? (
        <p role="alert" className="text-ui text-red">{failureText(catalogState.detail)}</p>
      ) : null}

      {catalog ? (
        <div className="space-y-3">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-ui font-semibold text-ink">技能目录</h3>
            <span className="text-meta text-ink-3">{catalog.count} 个可用</span>
          </div>
          {catalog.skills.length === 0 ? (
            <p className="rounded-card border border-line bg-surface px-3 py-4 text-ui text-ink-2">
              还没有可用技能。点击「新建技能」创建。
            </p>
          ) : (
            <ul className="grid gap-3 @3xl:grid-cols-2" aria-label="技能列表">
              {catalog.skills.map((skill) => (
                <li key={skill.name}>
                  <div className="group relative rounded-card border border-line bg-surface transition-colors hover:border-line-strong hover:bg-hover">
                    <button
                      ref={(node) => { cardRefs.current[skill.name] = node; }}
                      type="button"
                      className={`block w-full rounded-card p-3 text-left ${skill.source === 'project' ? 'pr-20' : 'pr-3'}`}
                      aria-label={`查看技能 ${skillTitle(skill)}`}
                      onClick={() => void selectSkill(skill.name)}
                    >
                      <span className="flex flex-wrap items-center gap-2">
                        <span className="font-mono text-ui font-medium text-ink">{skillTitle(skill)}</span>
                        <span className="rounded-full border border-line px-2 py-0.5 text-meta text-ink-3">{sourceLabel(skill.source)}</span>
                        {staleNames.has(skill.name) ? (
                          <span className="rounded-full border border-orange/40 px-2 py-0.5 text-meta text-orange">长期未修改</span>
                        ) : null}
                      </span>
                      <span className="mt-1 block line-clamp-3 text-ui text-ink-2">{skill.description}</span>
                      <span className="mt-2 flex items-center justify-between gap-2">
                        <span className="min-w-0 break-all font-mono text-meta text-ink-3">{skill.path}</span>
                        <span className="shrink-0 text-ink-3 group-hover:text-accent-ink" aria-hidden="true">
                          <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d="m9 6 6 6-6 6" /></svg>
                        </span>
                      </span>
                    </button>
                    {skill.source === 'project' ? (
                      <Button
                        size="xs"
                        variant="quiet"
                        className="absolute right-2 top-2 px-2 text-ink-3 hover:bg-red-tint hover:text-red"
                        aria-label={`卸载技能 ${skill.name}`}
                        disabled={busy}
                        onClick={() => void beginUninstall(skill.name, 'list')}
                      >
                        <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v6M14 11v6" /></svg>
                        卸载
                      </Button>
                    ) : null}
                    {uninstallTarget?.name === skill.name ? (
                      <div className="mx-3 mb-3 space-y-2 rounded-control bg-inset px-3 py-2 text-ui text-ink-2" role="group" aria-label={`确认卸载技能 ${skill.name}`}>
                        <p className="m-0">卸载后移入回收站，确定吗？</p>
                        {uninstallError ? <p role="alert" className="m-0 text-red">{uninstallError}</p> : null}
                        <div className="flex flex-wrap items-center gap-2">
                          <Button size="xs" variant="danger" disabled={busy} onClick={() => void confirmUninstall()}>
                            {busy ? '正在卸载…' : '确认卸载'}
                          </Button>
                          <Button size="xs" variant="quiet" disabled={busy} onClick={cancelUninstall}>取消</Button>
                        </div>
                      </div>
                    ) : null}
                  </div>
                </li>
              ))}
            </ul>
          )}
          {catalog.skipped.length > 0 ? (
            <details className="rounded-card border border-line bg-surface p-3">
              <summary className="cursor-pointer text-ui font-medium text-ink-2">未加载的技能（{catalog.skipped.length}）</summary>
              <ul className="mt-2 space-y-2 text-meta text-ink-3">
                {catalog.skipped.map((item) => (
                  <li key={`${item.source}:${item.name}:${item.path}`}>
                    <span className="font-mono text-ink-2">{item.name}</span>
                    <span> · {item.reason}</span>
                    {item.error ? <span> · {item.error}</span> : null}
                  </li>
                ))}
              </ul>
            </details>
          ) : null}
        </div>
      ) : null}
    </>
  );

  const detailView = selectedName ? (
    <div className="space-y-4">
      <button
        type="button"
        className="inline-flex h-7 items-center gap-1 rounded-control px-1 text-ui text-ink-2 hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        onClick={backToList}
      >
        <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m15 6-6 6 6 6" /></svg>
        返回技能列表
      </button>

      {notice ? <p role="status" className="rounded-card border border-line bg-surface px-3 py-2 text-ui text-ink-2">{notice}</p> : null}
      {error ? <p role="alert" className="rounded-card border border-red/30 bg-surface px-3 py-2 text-ui text-red">{error}</p> : null}

      {editorPanel}
      {previewPanel}

      {!editor && !preview ? (
        viewState.kind === 'loading' ? (
          <p role="status" className="text-ui text-ink-3">正在读取技能内容…</p>
        ) : viewState.kind === 'failed' ? (
          <p role="alert" className="text-ui text-red">{authorErrorDetail(viewState.detail)}</p>
        ) : viewState.kind === 'ready' ? (
          <>
            <header className="flex flex-wrap items-start gap-3">
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <h2 ref={detailHeadingRef} tabIndex={-1} className="break-all font-mono text-display font-semibold text-ink outline-none">{skillTitle(viewState.skill)}</h2>
                  <span className="rounded-full border border-line px-2 py-0.5 text-meta text-ink-3">{sourceLabel(viewState.skill.source)}</span>
                  <span className="rounded-full border border-accent/30 bg-accent-tint px-2 py-0.5 text-meta text-accent-ink">{categoryLabel(viewState.skill.metadata?.category)}</span>
                </div>
                <p className="mt-1 max-w-[640px] text-ui text-ink-2">{viewState.skill.description}</p>
              </div>
              {viewState.skill.source === 'project' ? (
                <div className="flex shrink-0 flex-wrap gap-2">
                  <Button size="sm" variant="secondary" onClick={() => startEdit(viewState.skill)}>编辑</Button>
                  <Button
                    size="sm"
                    variant="quiet"
                    disabled={busy}
                    aria-label={`卸载技能 ${viewState.skill.name}`}
                    onClick={() => void beginUninstall(viewState.skill.name, 'detail')}
                  >
                    <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v6M14 11v6" /></svg>
                    卸载
                  </Button>
                </div>
              ) : null}
            </header>

            {viewState.skill.source !== 'project' ? (
              <p className="rounded-control bg-inset px-3 py-2 text-ui text-ink-2">内置技能只读。</p>
            ) : null}

            {uninstallTarget?.name === viewState.skill.name ? (
              <div className="space-y-2 rounded-control bg-inset px-3 py-2 text-ui text-ink-2" role="group" aria-label={`确认卸载技能 ${viewState.skill.name}`}>
                <p className="m-0">卸载后移入回收站，确定吗？</p>
                {uninstallError ? <p role="alert" className="m-0 text-red">{uninstallError}</p> : null}
                <div className="flex flex-wrap items-center gap-2">
                  <Button size="xs" variant="danger" disabled={busy} onClick={() => void confirmUninstall()}>
                    {busy ? '正在卸载…' : '确认卸载'}
                  </Button>
                  <Button size="xs" variant="quiet" disabled={busy} onClick={cancelUninstall}>取消</Button>
                </div>
              </div>
            ) : null}

            <div className="grid gap-3 @3xl:grid-cols-[minmax(0,1.55fr)_minmax(0,1fr)]">
              <section aria-label="技能内容预览" className="min-w-0 overflow-hidden rounded-card border border-line bg-surface">
                <header className="flex items-center justify-between gap-2 border-b border-line-soft px-3 py-2">
                  <h3 className="text-ui font-semibold text-ink">SKILL.md</h3>
                  <span className="text-meta text-ink-3">只读预览</span>
                </header>
                <pre aria-label="技能内容" className="max-h-[690px] overflow-auto whitespace-pre-wrap break-words bg-field p-3 font-mono text-meta text-ink-2">{viewState.skill.content}</pre>
              </section>

              <aside className="min-w-0 space-y-3">
                <section aria-label="技能信息" className="rounded-card border border-line bg-surface p-3">
                  <h3 className="text-ui font-semibold text-ink">技能信息</h3>
                  <dl className="mt-2 grid grid-cols-[max-content_minmax(0,1fr)] gap-x-3 gap-y-2 text-meta">
                    <dt className="text-ink-3">来源</dt>
                    <dd className="text-ink-2">{sourceLabel(viewState.skill.source)}</dd>
                    <dt className="text-ink-3">分类</dt>
                    <dd className="text-ink-2">
                      {categoryLabel(viewState.skill.metadata?.category)}
                      {viewState.skill.metadata?.category && viewState.skill.metadata.category !== 'unclassified' && categoryLabel(viewState.skill.metadata.category) !== viewState.skill.metadata.category ? (
                        <span className="ml-1 font-mono text-meta text-ink-3">{viewState.skill.metadata.category}</span>
                      ) : null}
                    </dd>
                    <dt className="text-ink-3">路径</dt>
                    <dd className="break-all font-mono text-meta text-ink-2">{viewState.skill.skill_path}</dd>
                    <dt className="text-ink-3">文件校验值</dt>
                    <dd className="break-all font-mono text-meta text-ink-2" title={viewState.skill.fingerprint}>{viewState.skill.fingerprint.slice(0, 16)}…</dd>
                    <dt className="text-ink-3">版本</dt>
                    <dd className="text-ink-2">{viewState.skill.metadata?.version || '未注明'}</dd>
                    <dt className="text-ink-3">许可</dt>
                    <dd className="text-ink-2">{viewState.skill.metadata?.license || '未注明'}</dd>
                    <dt className="text-ink-3">可用工具</dt>
                    <dd className="text-ink-2">
                      {viewState.skill.metadata?.allowed_tools?.length ? (
                        <span className="flex flex-wrap gap-1">
                          {viewState.skill.metadata.allowed_tools.map((tool) => (
                            <span key={tool} className="rounded-chip bg-inset px-2 py-0.5 font-mono text-meta text-ink-2">{tool}</span>
                          ))}
                        </span>
                      ) : '未注明'}
                    </dd>
                    <dt className="text-ink-3">必需工具</dt>
                    <dd className="text-ink-2">
                      {viewState.skill.metadata?.requires_tools?.length ? (
                        <span className="flex flex-wrap gap-1">
                          {viewState.skill.metadata.requires_tools.map((tool) => (
                            <span key={tool} className="rounded-chip bg-inset px-2 py-0.5 font-mono text-meta text-ink-2">{tool}</span>
                          ))}
                        </span>
                      ) : '未注明'}
                    </dd>
                  </dl>
                </section>

                <section aria-label="使用时机" className="rounded-card border border-line bg-surface p-3">
                  <h3 className="text-ui font-semibold text-ink">使用时机</h3>
                  {(() => {
                    const when = viewState.skill.metadata?.when_to_use ?? [];
                    const avoid = viewState.skill.metadata?.avoid_when ?? [];
                    if (when.length === 0 && avoid.length === 0) {
                      return <p className="mt-2 text-ui text-ink-3">未设置使用时机。</p>;
                    }
                    return (
                      <div className="mt-2 space-y-3">
                        <div>
                          <div className="text-meta text-ink-3">什么时候使用</div>
                          {when.length ? (
                            <ul className="mt-1 list-disc space-y-1 pl-4 text-ui text-ink-2">
                              {when.map((cue) => <li key={cue}>{cue}</li>)}
                            </ul>
                          ) : <p className="mt-1 text-ui text-ink-3">未设置</p>}
                        </div>
                        <div className="border-t border-line-soft pt-3">
                          <div className="text-meta text-ink-3">什么时候不用</div>
                          {avoid.length ? (
                            <ul className="mt-1 list-disc space-y-1 pl-4 text-ui text-ink-2">
                              {avoid.map((cue) => <li key={cue}>{cue}</li>)}
                            </ul>
                          ) : <p className="mt-1 text-ui text-ink-3">未设置</p>}
                        </div>
                      </div>
                    );
                  })()}
                </section>
              </aside>
            </div>
          </>
        ) : null
      ) : null}
    </div>
  ) : null;

  return (
    <section aria-label="技能库" data-testid="skills-settings-panel" className="space-y-4">
      {selectedName ? detailView : listView}
    </section>
  );
}
