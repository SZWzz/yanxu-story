import { useCallback, useEffect, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import {
  applySettingsSkillManage,
  fetchSettingsSkills,
  previewSettingsSkillManage,
  viewSettingsSkill,
  type SkillCatalog,
  type SkillManagePayload,
  type SkillManagePreview,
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
  | { mode: 'create'; name: string; content: string }
  | { mode: 'edit'; name: string; content: string; expectedHash: string };

type PreviewState = {
  payload: SkillManagePayload;
  preview: SkillManagePreview;
};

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

function failureText(detail: string): string {
  if (detail === 'network') return '本地服务没有响应，技能目录暂时读不到。';
  return detail;
}

/**
 * 设置 → Agent 技能。
 *
 * 作者在这里查看项目 / 内置技能、阅读 SKILL.md，并通过“预览 → 确认”创建、修改或删除
 * 项目级技能。写入仍走 SkillRuntime 的 canonical `.storyide/skills/` 路径；内置技能只读，
 * 项目级同名技能可以覆盖内置技能。技能文本不能授予工具权限。
 */
export function SkillsSettingsPanel({ projectId }: { projectId: string }) {
  const [catalogState, setCatalogState] = useState<CatalogState>({ kind: 'loading' });
  const [reload, setReload] = useState(0);
  const [selectedName, setSelectedName] = useState<string | null>(null);
  const [viewState, setViewState] = useState<ViewState>({ kind: 'idle' });
  const [editor, setEditor] = useState<EditorState | null>(null);
  const [preview, setPreview] = useState<PreviewState | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadCatalog = useCallback(async () => {
    setCatalogState({ kind: 'loading' });
    const result = await fetchSettingsSkills(projectId);
    if (result.kind === 'ok') setCatalogState({ kind: 'ready', catalog: result.catalog });
    else if (result.kind === 'unauthorized') setCatalogState({ kind: 'unauthorized' });
    else setCatalogState({ kind: 'failed', detail: result.detail });
  }, [projectId]);

  useEffect(() => {
    void loadCatalog();
  }, [loadCatalog, reload]);

  const selectSkill = async (name: string) => {
    setSelectedName(name);
    setEditor(null);
    setPreview(null);
    setError(null);
    setNotice(null);
    setViewState({ kind: 'loading' });
    const result = await viewSettingsSkill(projectId, name);
    if (result.kind === 'ok') setViewState({ kind: 'ready', skill: result.skill });
    else if (result.kind === 'unauthorized') setViewState({ kind: 'failed', detail: '需要登录。' });
    else setViewState({ kind: 'failed', detail: result.detail });
  };

  const startCreate = () => {
    setSelectedName(null);
    setViewState({ kind: 'idle' });
    setPreview(null);
    setError(null);
    setNotice(null);
    setEditor({ mode: 'create', name: '', content: NEW_SKILL_TEMPLATE });
  };

  const startEdit = (skill: SkillView) => {
    setPreview(null);
    setError(null);
    setNotice(null);
    setEditor({
      mode: 'edit',
      name: skill.name,
      content: skill.content,
      expectedHash: skill.fingerprint,
    });
  };

  const cancelEditor = () => {
    setEditor(null);
    setPreview(null);
    setError(null);
  };

  const previewSave = async () => {
    if (!editor || busy) return;
    const name = editor.name.trim();
    if (!name) {
      setError('请填写技能名称（小写 kebab-case，例如 chapter-review）。');
      return;
    }
    const payload: SkillManagePayload = editor.mode === 'create'
      ? { action: 'create', name, content: editor.content }
      : { action: 'update', name, content: editor.content, expected_hash: editor.expectedHash };
    setBusy(true);
    setError(null);
    setNotice(null);
    const result = await previewSettingsSkillManage(projectId, payload);
    setBusy(false);
    if (result.kind === 'ok') setPreview({ payload, preview: result.preview });
    else if (result.kind === 'unauthorized') setError('需要登录。');
    else setError(result.detail);
  };

  const previewDelete = async (skill: SkillView) => {
    if (busy) return;
    const payload: SkillManagePayload = {
      action: 'delete',
      name: skill.name,
      expected_hash: skill.fingerprint,
    };
    setBusy(true);
    setError(null);
    setNotice(null);
    const result = await previewSettingsSkillManage(projectId, payload);
    setBusy(false);
    if (result.kind === 'ok') setPreview({ payload, preview: result.preview });
    else if (result.kind === 'unauthorized') setError('需要登录。');
    else setError(result.detail);
  };

  const applyPreview = async () => {
    if (!preview || busy) return;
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
      setError(result.detail);
      return;
    }
    const applied = result.result;
    setPreview(null);
    setEditor(null);
    setNotice(applied.action === 'delete' ? `已删除技能 ${applied.skill_name}。` : `已保存技能 ${applied.skill_name}。`);
    await loadCatalog();
    if (applied.action === 'delete') {
      setSelectedName(null);
      setViewState({ kind: 'idle' });
    } else {
      await selectSkill(applied.skill_name);
    }
  };

  const refresh = async () => {
    setReload((value) => value + 1);
    if (selectedName) await selectSkill(selectedName);
  };

  const catalog = catalogState.kind === 'ready' ? catalogState.catalog : null;
  const staleNames = new Set((catalog?.audit.stale ?? []).map((item) => item.name));

  return (
    <section aria-label="Agent 技能" data-testid="skills-settings-panel" className="space-y-6">
      <header className="flex flex-wrap items-start gap-3">
        <div className="min-w-0 flex-1">
          <h2 className="text-title font-semibold text-ink">Agent 技能</h2>
          <p className="mt-1 text-ui text-ink-2">
            管理项目级 Agent Skills。技能是给 Agent 的写作方法与流程，不是权限；写入前会先显示 diff，确认后才保存。
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button size="sm" variant="quiet" onClick={() => void refresh()}>刷新</Button>
          <Button size="sm" variant="primary" onClick={startCreate}>新建技能</Button>
        </div>
      </header>

      {notice ? <p role="status" className="rounded-card border border-line bg-surface px-3 py-2 text-ui text-ink-2">{notice}</p> : null}
      {error ? <p role="alert" className="rounded-card border border-red/30 bg-surface px-3 py-2 text-ui text-red">{error}</p> : null}

      {catalogState.kind === 'loading' ? <p role="status" className="text-ui text-ink-3">正在读取技能目录…</p> : null}
      {catalogState.kind === 'unauthorized' ? <p role="alert" className="text-ui text-red">需要登录后才能管理技能。</p> : null}
      {catalogState.kind === 'failed' ? (
        <p role="alert" className="text-ui text-red">{failureText(catalogState.detail)}</p>
      ) : null}

      {catalog ? (
        <div className="grid gap-6 @3xl:grid-cols-[minmax(0,0.9fr)_minmax(0,1.1fr)]">
          <div className="min-w-0 space-y-3">
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-ui font-semibold text-ink">技能目录</h3>
              <span className="text-meta text-ink-3">{catalog.count} 个可用</span>
            </div>
            {catalog.skills.length === 0 ? (
              <p className="rounded-card border border-line bg-surface px-3 py-4 text-ui text-ink-2">
                还没有可用技能。点击「新建技能」创建项目级技能，或在项目目录放入 <code className="font-mono">.storyide/skills/&lt;name&gt;/SKILL.md</code>。
              </p>
            ) : (
              <ul className="space-y-2" aria-label="技能列表">
                {catalog.skills.map((skill) => (
                  <li key={skill.name}>
                    <div className="rounded-card border border-line bg-surface p-3">
                      <div className="flex flex-wrap items-start gap-2">
                        <button
                          type="button"
                          className="min-w-0 flex-1 text-left"
                          aria-label={`查看技能 ${skill.name}`}
                          onClick={() => void selectSkill(skill.name)}
                        >
                          <span className="flex flex-wrap items-center gap-2">
                            <span className="font-mono text-ui font-medium text-ink">{skill.name}</span>
                            <span className="rounded-full border border-line px-2 py-0.5 text-meta text-ink-3">{sourceLabel(skill.source)}</span>
                            {staleNames.has(skill.name) ? (
                              <span className="rounded-full border border-orange/40 px-2 py-0.5 text-meta text-orange">长期未修改</span>
                            ) : null}
                          </span>
                          <span className="mt-1 block text-ui text-ink-2">{skill.description}</span>
                          <span className="mt-1 block break-all font-mono text-meta text-ink-3">{skill.path}</span>
                        </button>
                        <div className="flex shrink-0 flex-wrap gap-1">
                          <Button size="xs" variant="quiet" onClick={() => void selectSkill(skill.name)}>查看</Button>
                        </div>
                      </div>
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
            <p className="text-meta text-ink-3">
              内置技能只读；项目级同名技能可以覆盖内置技能。支持文件（<code className="font-mono">references/</code> 等）仍按项目目录维护。
            </p>
          </div>

          <div className="min-w-0 space-y-3">
            {editor ? (
              <section aria-label="编辑技能" className="space-y-3 rounded-card border border-line bg-surface p-4">
                <h3 className="text-ui font-semibold text-ink">{editor.mode === 'create' ? '新建技能' : `编辑 ${editor.name}`}</h3>
                <ProjectTextField
                  label="技能名称"
                  ariaLabel="技能名称"
                  value={editor.name}
                  onChange={(value) => setEditor({ ...editor, name: value })}
                  description="小写 kebab-case；目录名必须与 name 一致。"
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
                  onChange={(event) => setEditor({ ...editor, content: event.target.value })}
                  spellCheck={false}
                />
                <div className="flex flex-wrap gap-2">
                  <Button size="sm" variant="primary" disabled={busy} onClick={() => void previewSave()}>
                    {busy ? '正在生成预览…' : '预览变更'}
                  </Button>
                  <Button size="sm" variant="quiet" disabled={busy} onClick={cancelEditor}>取消</Button>
                </div>
              </section>
            ) : null}

            {preview ? (
              <section aria-label="技能变更预览" className="space-y-3 rounded-card border border-line bg-surface p-4">
                <h3 className="text-ui font-semibold text-ink">确认变更</h3>
                <p className="text-ui text-ink-2">{preview.preview.summary}</p>
                <dl className="grid grid-cols-[max-content_minmax(0,1fr)] gap-x-4 gap-y-1 text-meta">
                  <dt className="text-ink-3">目标</dt>
                  <dd className="break-all font-mono text-ink-2">{preview.preview.target}</dd>
                  <dt className="text-ink-3">风险</dt>
                  <dd className="text-ink-2">{preview.preview.risk}</dd>
                  <dt className="text-ink-3">可恢复</dt>
                  <dd className="text-ink-2">{preview.preview.reversible ? '是' : '否'}</dd>
                </dl>
                <pre aria-label="变更预览" className="max-h-[320px] overflow-auto whitespace-pre-wrap rounded-control border border-line bg-field p-3 font-mono text-meta text-ink-2">{preview.preview.diff || '（无文本差异）'}</pre>
                <div className="flex flex-wrap gap-2">
                  <Button size="sm" variant="primary" disabled={busy} onClick={() => void applyPreview()}>
                    {busy ? '正在应用…' : preview.payload.action === 'delete' ? '确认删除' : '确认应用'}
                  </Button>
                  <Button size="sm" variant="quiet" disabled={busy} onClick={() => setPreview(null)}>取消</Button>
                </div>
              </section>
            ) : null}

            {!editor && !preview ? (
              viewState.kind === 'loading' ? (
                <p role="status" className="text-ui text-ink-3">正在读取技能内容…</p>
              ) : viewState.kind === 'failed' ? (
                <p role="alert" className="text-ui text-red">{viewState.detail}</p>
              ) : viewState.kind === 'ready' ? (
                <section aria-label="技能详情" className="space-y-3 rounded-card border border-line bg-surface p-4">
                  <div className="flex flex-wrap items-start gap-2">
                    <div className="min-w-0 flex-1">
                      <h3 className="break-all font-mono text-ui font-semibold text-ink">{viewState.skill.name}</h3>
                      <p className="mt-1 text-ui text-ink-2">{viewState.skill.description}</p>
                    </div>
                    <span className="rounded-full border border-line px-2 py-0.5 text-meta text-ink-3">{sourceLabel(viewState.skill.source)}</span>
                  </div>
                  <dl className="grid grid-cols-[max-content_minmax(0,1fr)] gap-x-4 gap-y-1 text-meta">
                    <dt className="text-ink-3">路径</dt>
                    <dd className="break-all font-mono text-ink-2">{viewState.skill.skill_path}</dd>
                    <dt className="text-ink-3">分类</dt>
                    <dd className="text-ink-2">{viewState.skill.metadata?.category ?? 'unclassified'}</dd>
                    <dt className="text-ink-3">指纹</dt>
                    <dd className="break-all font-mono text-ink-2">{viewState.skill.fingerprint.slice(0, 16)}…</dd>
                    {viewState.skill.metadata?.allowed_tools?.length ? (
                      <>
                        <dt className="text-ink-3">允许工具</dt>
                        <dd className="break-all font-mono text-ink-2">{viewState.skill.metadata.allowed_tools.join(', ')}</dd>
                      </>
                    ) : null}
                    {viewState.skill.metadata?.requires_tools?.length ? (
                      <>
                        <dt className="text-ink-3">依赖工具</dt>
                        <dd className="break-all font-mono text-ink-2">{viewState.skill.metadata.requires_tools.join(', ')}</dd>
                      </>
                    ) : null}
                  </dl>
                  <pre aria-label="技能内容" className="max-h-[420px] overflow-auto whitespace-pre-wrap rounded-control border border-line bg-field p-3 font-mono text-meta text-ink-2">{viewState.skill.content}</pre>
                  <div className="flex flex-wrap gap-2">
                    {viewState.skill.source === 'project' ? (
                      <>
                        <Button size="sm" variant="primary" onClick={() => startEdit(viewState.skill)}>编辑</Button>
                        <Button size="sm" variant="quiet" disabled={busy} onClick={() => void previewDelete(viewState.skill)}>删除</Button>
                      </>
                    ) : (
                      <p className="text-meta text-ink-3">内置技能只读；可在项目级创建同名技能覆盖。</p>
                    )}
                  </div>
                </section>
              ) : (
                <p className="rounded-card border border-line bg-surface px-3 py-4 text-ui text-ink-2">
                  从左侧选择一个技能查看内容，或点击「新建技能」创建项目级技能。
                </p>
              )
            ) : null}
          </div>
        </div>
      ) : null}
    </section>
  );
}
