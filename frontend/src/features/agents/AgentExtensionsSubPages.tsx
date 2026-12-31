import { authorErrorDetail } from '../../lib/authorLabels';
import { builtinExpertTitle, skillTitle } from '../../lib/expertSkillLabels';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Trash, Upload } from 'iconoir-react';
import { Button } from '../../components/ui/Button';
import { cn } from '../../lib/utils';
import {
  deleteAgentPrivateSkill,
  fetchAgentExtensions,
  installAgentPrivateSkillArchive,
  installAgentPrivateSkillCopy,
  saveAgentExtensions,
  saveAgentPrivateSkill,
  type AgentExtensionPluginItem,
  type AgentExtensionsResponse,
  type AgentPrivateSkill,
} from '../../services/simulations';
import { viewSettingsSkill } from '../../services/skills';
import { SkillsSettingsPanel } from '../settings/SkillsSettingsPanel';
import { PluginsSettingsPanel } from '../settings/PluginsSettingsPanel';

function scopeBadge(plugin: AgentExtensionPluginItem): { label: string; tone: string } {
  if (plugin.scope === 'global+agent') {
    return { label: '全局 + 智能体工具', tone: 'bg-accent-tint text-accent-ink' };
  }
  if (plugin.scope === 'agent' || plugin.has_agent_tools) {
    return { label: '智能体工具', tone: 'bg-accent-tint text-accent-ink' };
  }
  return { label: '仅全局', tone: 'bg-inset text-ink-2' };
}

function skillSearchKey(text: string) {
  return text.toLowerCase().replace(/\s+/g, '');
}

export function AgentSkillsSubPage({
  projectId,
  agentId,
  agentLabel,
  onNotice,
  onExtensionsChanged,
}: {
  projectId: string;
  agentId: string;
  agentLabel: string;
  onNotice: (text: string) => void;
  onExtensionsChanged?: (ext: AgentExtensionsResponse) => void;
}) {
  const [tab, setTab] = useState<'assigned' | 'private' | 'library'>('assigned');
  const [data, setData] = useState<AgentExtensionsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [query, setQuery] = useState('');
  const [previewSkill, setPreviewSkill] = useState<{ name: string; content: string } | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [newName, setNewName] = useState('');
  const [newContent, setNewContent] = useState('');
  const [editingSkill, setEditingSkill] = useState<AgentPrivateSkill | null>(null);
  const [busy, setBusy] = useState(false);
  const archiveInputRef = useRef<HTMLInputElement>(null);
  const scope = useRef(0);

  const load = useCallback(async () => {
    const generation = scope.current;
    const res = await fetchAgentExtensions(projectId, agentId);
    if (scope.current !== generation) return;
    setLoading(false);
    if (res.kind === 'ok') {
      setData(res.value);
      onExtensionsChanged?.(res.value);
    } else {
      onNotice(`读取技能配置失败：${authorErrorDetail(res.detail)}`);
    }
  }, [agentId, onExtensionsChanged, onNotice, projectId]);

  useEffect(() => {
    setBusy(false);
    setData(null);
    setPreviewSkill(null);
    setLoading(true);
    void load();
    return () => { scope.current += 1; };
  }, [load]);

  const applyPolicy = async (
    patch: Parameters<typeof saveAgentExtensions>[2],
    message: string,
  ) => {
    const generation = scope.current;
    setBusy(true);
    const res = await saveAgentExtensions(projectId, agentId, patch);
    if (scope.current !== generation) return;
    setBusy(false);
    if (res.kind === 'ok') {
      setData(res.value);
      onExtensionsChanged?.(res.value);
      onNotice(message);
    } else {
      onNotice(`保存失败：${authorErrorDetail(res.detail)}`);
    }
  };

  const handleToggleSkill = (skillName: string, currentlyEnabled: boolean) => {
    if (!data) return;
    if (data.skills_mode === 'selected') {
      const next = currentlyEnabled
        ? data.enabled_skills.filter((name) => name !== skillName)
        : Array.from(new Set([...data.enabled_skills, skillName]));
      void applyPolicy({ skills_mode: 'selected', enabled_skills: next }, `已更新「${agentLabel}」的技能开关。`);
      return;
    }
    const nextDisabled = currentlyEnabled
      ? Array.from(new Set([...data.disabled_skills, skillName]))
      : data.disabled_skills.filter((name) => name !== skillName);
    void applyPolicy({ skills_mode: 'all', disabled_skills: nextDisabled }, `已更新「${agentLabel}」的技能开关。`);
  };

  const handleSwitchMode = (mode: 'all' | 'selected') => {
    if (!data || data.skills_mode === mode) return;
    if (mode === 'selected') {
      const currentlyEnabled = data.skills.filter((s) => s.enabled).map((s) => s.name);
      void applyPolicy(
        { skills_mode: 'selected', enabled_skills: currentlyEnabled },
        '已切换为「仅启用勾选」模式。',
      );
    } else {
      void applyPolicy(
        { skills_mode: 'all', disabled_skills: [] },
        '已切换为「默认全开（按需关闭）」模式。',
      );
    }
  };

  const handleInstallPrivateCopy = async (skillName: string) => {
    setBusy(true);
    const res = await installAgentPrivateSkillCopy(projectId, agentId, skillName);
    setBusy(false);
    if (res.kind === 'ok') {
      onNotice(`已将「${skillName}」安装到「${agentLabel}」私有目录，可独立修改。`);
      await load();
    } else {
      onNotice(`安装失败：${authorErrorDetail(res.detail)}`);
    }
  };

  const handleUploadArchive = async (file: File) => {
    setBusy(true);
    const res = await installAgentPrivateSkillArchive(projectId, agentId, file);
    setBusy(false);
    if (res.kind === 'ok') {
      onNotice(`已为「${agentLabel}」独立安装技能「${res.value.skill.name}」。`);
      await load();
      setTab('private');
    } else {
      onNotice(`安装失败：${authorErrorDetail(res.detail)}`);
    }
  };

  const handleSavePrivate = async () => {
    const name = editingSkill ? editingSkill.name : newName.trim();
    if (!name) return;
    setBusy(true);
    const res = await saveAgentPrivateSkill(projectId, agentId, name, newContent);
    setBusy(false);
    if (res.kind === 'ok') {
      setNewName('');
      setNewContent('');
      setEditingSkill(null);
      await load();
      onNotice(`已保存专属技能「${name}」。`);
    } else {
      onNotice(`保存失败：${authorErrorDetail(res.detail)}`);
    }
  };

  const handleDeletePrivate = async (name: string) => {
    const res = await deleteAgentPrivateSkill(projectId, agentId, name);
    if (res.kind === 'ok') {
      await load();
      onNotice(`已删除专属技能「${name}」。`);
    }
  };

  const handlePreview = async (name: string) => {
    if (previewSkill?.name === name) {
      setPreviewSkill(null);
      return;
    }
    const generation = scope.current;
    setPreviewLoading(true);
    const res = await viewSettingsSkill(projectId, name);
    if (scope.current !== generation) return;
    setPreviewLoading(false);
    if (res.kind === 'ok') {
      setPreviewSkill({ name, content: res.skill.content });
    } else {
      onNotice(`无法读取技能「${name}」详情`);
    }
  };

  const sharedSkills = data?.skills ?? [];
  const privateSkills = data?.private_skills ?? [];
  const hasExperts = sharedSkills.some((skill) => builtinExpertTitle(skill));
  const canPin = data?.is_default === false && Array.isArray(data.expert_skills);
  const pinnedMethods = data?.expert_skills ?? [];
  const enabledCount = sharedSkills.filter((s) => s.enabled).length;
  const needle = skillSearchKey(query);
  const filteredShared = needle
    ? sharedSkills.filter((skill) => [skill.name, skillTitle(skill), skill.description]
      .some((text) => skillSearchKey(text).includes(needle)))
    : sharedSkills;

  return (
    <div className="flex flex-col gap-4">
      <div role="tablist" aria-label="技能管理视图" className="inline-flex w-fit flex-wrap items-center gap-1 rounded-control border border-line-soft bg-inset p-1">
        {([
          ['assigned', `本智能体开关（${enabledCount}/${sharedSkills.length}）`],
          ['private', `专属技能（${privateSkills.length}）`],
          ['library', '公共技能库'],
        ] as const).map(([id, label]) => (
          <button
            key={id}
            type="button"
            role="tab"
            aria-selected={tab === id}
            onClick={() => setTab(id)}
            className={cn(
              'rounded-chip px-3 py-1 text-meta font-medium transition-colors',
              tab === id ? 'bg-surface text-ink shadow-hairline' : 'text-ink-2 hover:text-ink',
            )}
          >
            {label}
          </button>
        ))}
      </div>

      {loading ? (
        <p className="text-meta text-ink-3">正在读取智能体技能配置…</p>
      ) : tab === 'assigned' ? (
        <div className="rounded-card border border-line bg-surface p-4">
          <div className="mb-3 flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 className="text-ui font-semibold text-ink">内置与公共技能</h2>
              <p className="text-meta text-ink-3">
                {hasExperts && canPin
                  ? `「${agentLabel}」最多固定两种专家方法，主笔和受邀协作时都会使用。`
                  : hasExperts && data?.is_default
                    ? '关闭专家技能后，主执笔将不再邀请对应的内置专家。'
                    : `开关仅影响「${agentLabel}」。另存为专属技能后可以独立修改。`}
              </p>
            </div>
            <input
              type="search"
              aria-label="搜索技能"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="筛选技能…"
              className="h-8 w-44 rounded-control border border-line bg-field px-2 text-meta text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
            />
          </div>

          <div className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-control border border-line-soft bg-page px-3 py-2">
            <div className="flex flex-wrap items-center gap-1">
              <button
                type="button"
                disabled={busy}
                onClick={() => handleSwitchMode('all')}
                className={cn(
                  'rounded-chip px-2 py-1 text-meta font-medium transition-colors',
                  data?.skills_mode === 'all' ? 'bg-accent-tint text-accent-ink' : 'text-ink-3 hover:text-ink',
                )}
              >
                默认全开（按需关闭）
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => handleSwitchMode('selected')}
                className={cn(
                  'rounded-chip px-2 py-1 text-meta font-medium transition-colors',
                  data?.skills_mode === 'selected' ? 'bg-accent-tint text-accent-ink' : 'text-ink-3 hover:text-ink',
                )}
              >
                仅启用勾选
              </button>
            </div>
            <div className="flex items-center gap-2">
              <Button
                size="xs"
                variant="quiet"
                disabled={busy || sharedSkills.length === 0}
                onClick={() =>
                  void applyPolicy(
                    { skills_mode: 'all', disabled_skills: [] },
                    `已为「${agentLabel}」开启全部内置与公共技能。`,
                  )
                }
              >
                全部开启
              </Button>
              <Button
                size="xs"
                variant="quiet"
                disabled={busy || sharedSkills.length === 0}
                onClick={() =>
                  void applyPolicy(
                    { skills_mode: 'selected', enabled_skills: [] },
                    `已为「${agentLabel}」关闭全部内置与公共技能。`,
                  )
                }
              >
                全部关闭
              </Button>
            </div>
          </div>

          {filteredShared.length === 0 ? (
            <p className="text-meta text-ink-3">
              {sharedSkills.length === 0 ? '暂无内置或公共技能，可切换到「专属技能」或「公共技能库」添加。' : '没有匹配的技能。'}
            </p>
          ) : (
            <div className="flex flex-col gap-2">
              {filteredShared.map((skill) => {
                const open = previewSkill?.name === skill.name;
                const title = skillTitle(skill);
                const supportsPin = canPin && builtinExpertTitle(skill) && !skill.installed_private;
                const pinned = pinnedMethods.includes(skill.name);
                const copy = (
                  <Button
                    size="xs"
                    variant="quiet"
                    disabled={busy || pinned}
                    onClick={() => void handleInstallPrivateCopy(skill.name)}
                  >
                    {skill.installed_private ? '更新专属副本' : '另存为专属技能'}
                  </Button>
                );
                return (
                  <div key={skill.name} className="min-w-0 rounded-control border border-line bg-page">
                    <div className="flex flex-wrap items-center gap-3 px-3 py-2">
                      <input
                        type="checkbox"
                        aria-label={`启用技能 ${title}`}
                        disabled={busy}
                        checked={skill.enabled}
                        onChange={() => handleToggleSkill(skill.name, skill.enabled)}
                      />
                      <button
                        type="button"
                        aria-expanded={open}
                        onClick={() => void handlePreview(skill.name)}
                        className="min-w-0 grow basis-44 text-left break-words"
                      >
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-ui font-medium text-ink">{title}</span>
                          <span className="rounded-chip bg-inset px-1.5 text-meta text-ink-2">
                            {skill.source === 'builtin' ? '内置' : '项目'}
                          </span>
                          {skill.installed_private ? (
                            <span className="rounded-chip bg-green-tint px-1.5 text-meta text-green">
                              已安装专属副本
                            </span>
                          ) : null}
                        </div>
                        {skill.description ? <div className="text-meta text-ink-3">{skill.description}</div> : null}
                        {supportsPin && skill.name === 'expert-reader' ? (
                          <div className="text-meta text-ink-2">此处仅复用读感方法，盲读请邀请内置读者体验专家。</div>
                        ) : null}
                      </button>
                      <div className="ml-auto flex flex-wrap items-center gap-2">
                        {supportsPin ? (
                          <Button
                            size="xs"
                            variant="quiet"
                            aria-label={`${pinned ? '取消固定' : '固定'} ${title}`}
                            aria-pressed={pinned}
                            className={pinned ? 'bg-accent-tint text-accent-ink' : 'text-ink-2'}
                            disabled={busy || (!pinned && (!skill.enabled || pinnedMethods.length >= 2))}
                            onClick={() => void applyPolicy({
                              expert_skills: pinned
                                ? pinnedMethods.filter((name) => name !== skill.name)
                                : [...pinnedMethods, skill.name],
                            }, `已为「${agentLabel}」${pinned ? '取消固定' : '固定'}「${title}」的方法。`)}
                          >
                            {pinned ? '取消固定' : '固定'}
                          </Button>
                        ) : copy}
                        <button
                          type="button"
                          aria-expanded={open}
                          onClick={() => void handlePreview(skill.name)}
                          className="text-meta font-medium text-accent-ink hover:underline"
                        >
                          {open ? '收起' : '查看'}
                        </button>
                      </div>
                    </div>
                    {open ? (
                      <>
                        {supportsPin ? (
                          <div className="flex flex-wrap items-center justify-end gap-2 px-3 pb-2 text-meta text-ink-3">
                            {pinned ? '取消固定后可另存专属副本。' : copy}
                          </div>
                        ) : null}
                        <pre className="max-h-72 overflow-auto border-t border-line-soft bg-inset p-3 font-mono text-meta whitespace-pre-wrap text-ink-2">
                          {previewLoading ? '正在加载…' : previewSkill.content}
                        </pre>
                      </>
                    ) : null}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      ) : tab === 'private' ? (
        <div className="rounded-card border border-line bg-surface p-4">
          <div className="mb-3 flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 className="text-ui font-semibold text-ink">专属技能（{privateSkills.length}）</h2>
              <p className="text-meta text-ink-3">
                存放在「{agentLabel}」独立目录下的 skills/，修改或卸载不会影响其他智能体。
              </p>
            </div>
            <div>
              <input
                ref={archiveInputRef}
                type="file"
                accept=".zip,application/zip"
                className="hidden"
                aria-label="上传专属技能压缩包"
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  if (file) void handleUploadArchive(file);
                  e.target.value = '';
                }}
              />
              <Button
                size="xs"
                variant="quiet"
                disabled={busy}
                className="border border-line bg-page"
                onClick={() => archiveInputRef.current?.click()}
              >
                <Upload className="size-3" aria-hidden />
                上传 .zip 安装到此智能体
              </Button>
            </div>
          </div>

          <div className="mb-3 flex flex-col gap-2 rounded-control border border-line bg-page p-3">
            <input
              aria-label="专属技能名称"
              disabled={Boolean(editingSkill)}
              value={editingSkill ? editingSkill.name : newName}
              onChange={(e) => setNewName(e.target.value)}
              placeholder="技能 ID（如 timeline-audit）"
              className="h-8 rounded-control border border-line bg-surface px-2 font-mono text-ui text-ink"
            />
            <textarea
              aria-label="SKILL.md 内容"
              rows={4}
              value={newContent}
              onChange={(e) => setNewContent(e.target.value)}
              placeholder={'---\nname: timeline-audit\ndescription: 核查章节时间线\n---\n\n执行步骤…'}
              className="rounded-control border border-line bg-surface px-2 py-2 font-mono text-meta text-ink"
            />
            <div className="flex justify-end gap-2">
              {editingSkill ? (
                <Button size="xs" variant="quiet" onClick={() => { setEditingSkill(null); setNewContent(''); }}>
                  取消编辑
                </Button>
              ) : null}
              <Button size="xs" variant="accent" disabled={busy} onClick={() => void handleSavePrivate()}>
                {editingSkill ? '更新专属技能' : '创建专属技能'}
              </Button>
            </div>
          </div>

          {privateSkills.length === 0 ? (
            <p className="text-meta text-ink-3">尚未安装专属技能。可直接创建、上传 .zip，或从「本智能体开关」将内置技能安装为专属副本。</p>
          ) : (
            <ul className="divide-y divide-line-soft rounded-control border border-line">
              {privateSkills.map((skill) => (
                <li key={skill.name} className="flex items-center gap-2 px-3 py-2">
                  <button
                    type="button"
                    onClick={() => {
                      setEditingSkill(skill);
                      setNewContent(skill.content);
                    }}
                    className="min-w-0 flex-1 text-left"
                  >
                    <div className="font-mono text-ui font-medium text-ink">{skill.name}</div>
                    <div className="truncate text-meta text-ink-3">{skill.description || '点击查看/编辑 SKILL.md'}</div>
                  </button>
                  <button
                    type="button"
                    aria-label={`删除专属技能 ${skill.name}`}
                    onClick={() => void handleDeletePrivate(skill.name)}
                    className="grid size-7 shrink-0 place-items-center rounded-control text-ink-3 hover:bg-red-tint hover:text-red"
                  >
                    <Trash className="size-3" aria-hidden />
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      ) : (
        <div className="flex flex-col gap-3">
          <p className="rounded-control border border-line-soft bg-inset px-3 py-2 text-meta text-ink-2">
            这个项目里的智能体共用这些技能。你可以在「本智能体开关」里单独启用、停用或复制为专属技能。
          </p>
          <div className="rounded-card border border-line bg-surface p-4">
            <SkillsSettingsPanel projectId={projectId} />
          </div>
        </div>
      )}
    </div>
  );
}

export function AgentPluginsSubPage({
  projectId,
  agentId,
  agentLabel,
  onNotice,
  onExtensionsChanged,
}: {
  projectId: string;
  agentId: string;
  agentLabel: string;
  onNotice: (text: string) => void;
  onExtensionsChanged?: (ext: AgentExtensionsResponse) => void;
}) {
  const [tab, setTab] = useState<'assigned' | 'global'>('assigned');
  const [data, setData] = useState<AgentExtensionsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    const res = await fetchAgentExtensions(projectId, agentId);
    setLoading(false);
    if (res.kind === 'ok') {
      setData(res.value);
      onExtensionsChanged?.(res.value);
    } else {
      onNotice(`读取插件配置失败：${authorErrorDetail(res.detail)}`);
    }
  }, [agentId, onExtensionsChanged, onNotice, projectId]);

  useEffect(() => {
    setLoading(true);
    void load();
  }, [load]);

  useEffect(() => {
    const onPluginsChanged = () => { void load(); };
    window.addEventListener('storyide:plugins-changed', onPluginsChanged);
    return () => window.removeEventListener('storyide:plugins-changed', onPluginsChanged);
  }, [load]);

  const applyPolicy = async (
    patch: Parameters<typeof saveAgentExtensions>[2],
    message: string,
  ) => {
    setBusy(true);
    const res = await saveAgentExtensions(projectId, agentId, patch);
    setBusy(false);
    if (res.kind === 'ok') {
      setData(res.value);
      onExtensionsChanged?.(res.value);
      onNotice(message);
    } else {
      onNotice(`保存失败：${authorErrorDetail(res.detail)}`);
    }
  };

  const handleToggleAgentPlugin = (pluginId: string, currentlyEnabled: boolean) => {
    if (!data) return;
    if (data.plugins_mode === 'selected') {
      const next = currentlyEnabled
        ? data.enabled_plugins.filter((id) => id !== pluginId)
        : Array.from(new Set([...data.enabled_plugins, pluginId]));
      void applyPolicy({ plugins_mode: 'selected', enabled_plugins: next }, `已更新「${agentLabel}」的插件开关。`);
      return;
    }
    const nextDisabled = currentlyEnabled
      ? Array.from(new Set([...data.disabled_plugins, pluginId]))
      : data.disabled_plugins.filter((id) => id !== pluginId);
    void applyPolicy({ plugins_mode: 'global', disabled_plugins: nextDisabled }, `已更新「${agentLabel}」的插件开关。`);
  };

  const handleSwitchMode = (mode: 'global' | 'selected') => {
    if (!data || data.plugins_mode === mode) return;
    if (mode === 'selected') {
      const enabledIds = data.plugins.filter((p) => p.has_agent_tools && p.agent_enabled).map((p) => p.id);
      void applyPolicy(
        { plugins_mode: 'selected', enabled_plugins: enabledIds },
        '已切换为「仅启用勾选」模式。',
      );
    } else {
      void applyPolicy(
        { plugins_mode: 'global', disabled_plugins: [] },
        '已切换为「遵循全局状态」模式。',
      );
    }
  };

  const allPlugins = data?.plugins ?? [];
  const agentPlugins = allPlugins.filter((p) => p.has_agent_tools);
  const globalOnlyPlugins = allPlugins.filter((p) => !p.has_agent_tools);
  const effectiveAgentCount = agentPlugins.filter((p) => p.effective_enabled).length;

  return (
    <div className="flex flex-col gap-4">
      <div role="tablist" aria-label="插件管理视图" className="inline-flex w-fit flex-wrap items-center gap-1 rounded-control border border-line-soft bg-inset p-1">
        {([
          ['assigned', `本智能体开关（${effectiveAgentCount}/${agentPlugins.length}）`],
          ['global', `全局插件库（${allPlugins.length}）`],
        ] as const).map(([id, label]) => (
          <button
            key={id}
            type="button"
            role="tab"
            aria-selected={tab === id}
            onClick={() => setTab(id)}
            className={cn(
              'rounded-chip px-3 py-1 text-meta font-medium transition-colors',
              tab === id ? 'bg-surface text-ink shadow-hairline' : 'text-ink-2 hover:text-ink',
            )}
          >
            {label}
          </button>
        ))}
      </div>

      {loading ? (
        <p className="text-meta text-ink-3">正在读取插件配置…</p>
      ) : tab === 'assigned' ? (
        <div className="flex flex-col gap-4">
          <div className="rounded-card border border-line bg-surface p-4">
            <div className="mb-3 flex flex-wrap items-start justify-between gap-2">
              <div>
                <h2 className="text-ui font-semibold text-ink">为这个智能体选择工具插件</h2>
                <p className="text-meta text-ink-3">
                  先在「全局插件库」启用插件，再在这里为「{agentLabel}」开启。这里的开关只影响这个智能体。
                </p>
              </div>
              {agentPlugins.length > 0 ? (
                <div className="flex flex-wrap items-center gap-1 rounded-control border border-line-soft bg-inset p-1">
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => handleSwitchMode('global')}
                    className={cn(
                      'rounded-chip px-2 py-1 text-meta font-medium transition-colors',
                      data?.plugins_mode === 'global' ? 'bg-surface text-ink shadow-hairline' : 'text-ink-3 hover:text-ink',
                    )}
                  >
                    遵循全局
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => handleSwitchMode('selected')}
                    className={cn(
                      'rounded-chip px-2 py-1 text-meta font-medium transition-colors',
                      data?.plugins_mode === 'selected' ? 'bg-surface text-ink shadow-hairline' : 'text-ink-3 hover:text-ink',
                    )}
                  >
                    仅启用勾选
                  </button>
                </div>
              ) : null}
            </div>

            {agentPlugins.length === 0 ? (
              <div className="flex flex-col items-start gap-2">
                <p className="text-meta text-ink-3">当前没有已安装的「智能体工具」插件。可前往「全局插件库」安装或从市场发现。</p>
                <Button size="xs" variant="accent" onClick={() => setTab('global')}>
                  打开全局插件库
                </Button>
              </div>
            ) : (
              <div className="flex flex-col gap-2">
                {agentPlugins.map((plugin) => {
                  const badge = scopeBadge(plugin);
                  return (
                    <label
                      key={plugin.id}
                      className={cn(
                        'flex items-center gap-3 rounded-control border border-line bg-page px-3 py-2',
                        plugin.global_enabled ? 'cursor-pointer' : 'opacity-70',
                      )}
                    >
                      <input
                        type="checkbox"
                        aria-label={`为智能体启用插件 ${plugin.name || plugin.id}`}
                        disabled={busy || !plugin.global_enabled}
                        checked={plugin.agent_enabled}
                        onChange={() => handleToggleAgentPlugin(plugin.id, plugin.agent_enabled)}
                      />
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-ui font-medium text-ink">{plugin.name || plugin.id}</span>
                          <span className={cn('rounded-chip px-1.5 text-meta', badge.tone)}>{badge.label}</span>
                          <span className={cn('rounded-chip px-1.5 text-meta', plugin.global_enabled ? 'bg-green-tint text-green' : 'bg-orange-tint text-orange')}>
                            {plugin.global_enabled ? '全局已启用' : '全局已停用（需先在全局开启）'}
                          </span>
                        </div>
                        <div className="font-mono text-meta text-ink-3">
                          v{plugin.version}{plugin.publisher ? ` · ${plugin.publisher}` : ''}
                          {plugin.permissions.length > 0 ? ` · 权限: ${plugin.permissions.join(', ')}` : ''}
                        </div>
                      </div>
                    </label>
                  );
                })}
              </div>
            )}
          </div>

          <div className="rounded-card border border-line bg-surface p-4">
            <div className="mb-2 flex items-center justify-between gap-2">
              <div>
                <h2 className="text-ui font-semibold text-ink">全局插件（全应用生效）</h2>
                <p className="text-meta text-ink-3">
                  以下插件用于界面、文稿或搜索，对所有智能体生效。请在「全局插件库」统一管理。
                </p>
              </div>
              <Button size="xs" variant="quiet" onClick={() => setTab('global')}>
                管理全局插件
              </Button>
            </div>
            {globalOnlyPlugins.length === 0 ? (
              <p className="text-meta text-ink-3">当前没有仅全局生效的插件。</p>
            ) : (
              <ul className="divide-y divide-line-soft rounded-control border border-line">
                {globalOnlyPlugins.map((plugin) => (
                  <li key={plugin.id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2">
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-ui font-medium text-ink">{plugin.name || plugin.id}</span>
                        <span className="rounded-chip bg-inset px-1.5 text-meta text-ink-2">仅全局</span>
                      </div>
                      <div className="font-mono text-meta text-ink-3">
                        v{plugin.version}{plugin.publisher ? ` · ${plugin.publisher}` : ''}
                      </div>
                    </div>
                    <span className={cn('rounded-chip px-2 text-meta', plugin.global_enabled ? 'bg-green-tint text-green' : 'bg-inset text-ink-3')}>
                      {plugin.global_enabled ? '全局已启用' : '全局已停用'}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      ) : (
        <div className="flex flex-col gap-3">
          <p className="rounded-control border border-line-soft bg-inset px-3 py-2 text-meta text-ink-2">
            全局插件的安装、卸载与总开关作用于整个应用及所有智能体。若插件提供智能体工具，请切回「本智能体开关」按智能体独立控制。
          </p>
          <div className="rounded-card border border-line bg-surface p-4">
            <PluginsSettingsPanel />
          </div>
        </div>
      )}
    </div>
  );
}
