import { authorErrorDetail } from '../../lib/authorLabels';
import { useCallback, useEffect, useRef, useState } from 'react';
import {
  Copy,
  Download,
  MoreHoriz,
  NavArrowRight,
  Plus,
  Trash,
  Upload,
} from 'iconoir-react';
import { Button } from '../../components/ui/Button';
import { cn } from '../../lib/utils';
import {
  SIMULATIONS_CHANGED_EVENT,
  createCustomAgent,
  deleteCustomAgent,
  exportAgentConfig,
  fetchAgentCapabilities,
  fetchCustomAgents,
  fetchProvidersPool,
  importAgentConfig,
  notifySimulationsChanged,
  updateCustomAgent,
  type AgentApprovalMode,
  type AgentAvatarColor,
  type AgentCapabilities,
  type AgentResponseStyle,
  type CustomAgent,
  type ProviderPoolItem,
  type SimulationRoleKind,
  type VerifierDescriptor,
} from '../../services/simulations';
import { fetchEntities, type StoryEntityRow } from '../../services/story';
import { fetchModelSettings } from '../../services/settings';
import { fetchSettingsSkills, type SkillDescriptor } from '../../services/skills';
import { fetchPlugins, type PluginSummary } from '../../services/plugins';
import { CustomAgentDialog } from '../simulation/CustomAgentDialog';
import { AgentSoulEditor } from './AgentSoulEditor';
import { BudgetEditor, CreativePreferences } from './AgentParticipationSettings';
import { AUTHORIZATION_MODE_OPTIONS } from '../agent/AuthorizationModeControl';
import { ProviderPoolManager } from './ProviderPoolManager';
import {
  AgentContextSubPage,
  AgentEnvironmentSubPage,
  AgentGroupPolicySubPage,
  AgentMemorySubPage,
  AgentModelSubPage,
  AgentPluginsSubPage,
  AgentPromptPreviewPanel,
  AgentSkillsSubPage,
  AgentTestSandboxSubPage,
} from './AgentSubPages';

const ROLE_LABELS: Record<SimulationRoleKind, string> = {
  director: '导演 / 主控',
  character: '角色扮演',
  analyst: '审校分析',
  critic: '节奏编辑',
};

const AVATAR_COLOR_CLASSES: Record<AgentAvatarColor, string> = {
  accent: 'bg-accent text-accent-foreground',
  neutral: 'bg-hover-2 text-ink',
  orange: 'bg-orange-tint text-orange',
  green: 'bg-green-tint text-green',
  red: 'bg-red-tint text-red',
};

const AVATAR_COLOR_LABELS: Record<AgentAvatarColor, string> = {
  accent: '靛蓝',
  neutral: '石墨',
  orange: '琥珀',
  green: '翡翠',
  red: '绯红',
};

const STYLE_LABELS: Record<AgentResponseStyle, string> = {
  default: '默认',
  concise: '简洁直接',
  detailed: '细致推敲',
  critical: '批判审校',
  creative: '创意发散',
};

const APPROVAL_LABELS: Record<AgentApprovalMode, string> = {
  inherit: '沿用默认',
  ask: AUTHORIZATION_MODE_OPTIONS.find((item) => item.id === 'ask')?.label ?? '请求批准',
  auto: AUTHORIZATION_MODE_OPTIONS.find((item) => item.id === 'auto')?.label ?? '帮我批准',
  full: AUTHORIZATION_MODE_OPTIONS.find((item) => item.id === 'full')?.label ?? '完全访问权限',
};

const DEFAULT_AGENT_ID = 'default';

const FALLBACK_DEFAULT_AGENT: CustomAgent = {
  agent_id: DEFAULT_AGENT_ID,
  is_default: true,
  name: '主执笔',
  role_kind: 'director',
  avatar_color: 'accent',
  response_style: 'default',
  entity_id: '',
  persona_prompt: '',
  soul_md: '',
  model: '',
  provider_route: '',
  approval_mode: 'inherit',
  allowed_tools: [],
  max_requests: 64,
  max_output_tokens: null,
  max_consecutive_turns: 3,
  run_deadline_seconds: null,
  verifier_id: '',
  enabled: true,
  created_at: 0,
  updated_at: 0,
};

type AgentSubPageKey =
  | 'identity'
  | 'role'
  | 'prompt'
  | 'style'
  | 'model'
  | 'context'
  | 'memory'
  | 'budget'
  | 'skills'
  | 'tools'
  | 'plugins'
  | 'approval'
  | 'verifier'
  | 'group_policy'
  | 'test'
  | 'environment';

const SUBPAGE_LABELS: Record<AgentSubPageKey, string> = {
  identity: '名称和颜色',
  role: '角色定位',
  prompt: '写作指令',
  style: '对话风格',
  model: 'AI 模型',
  context: '可参考的资料',
  memory: '智能体私人笔记',
  budget: '用量与发言限制',
  skills: '技能',
  tools: '动作',
  plugins: '插件',
  approval: '行动前询问',
  verifier: '回复检查',
  group_policy: '群聊协作策略',
  test: '快速试聊',
  environment: '独立环境',
};

const FALLBACK_VERIFIERS: VerifierDescriptor[] = [
  { id: 'non_empty', label: '检查空白回复', description: '确保输出不是空白文本。' },
  { id: 'json_valid', label: '检查 JSON 格式', description: '适合需要以 JSON 对象保存或处理回复的任务。' },
  { id: 'no_forbidden_terms', label: '文风禁忌词检查', description: '按项目文风卡的禁忌词列表检查输出。' },
  { id: 'pov_leak_guard', label: '检查角色是否说漏了秘密', description: '检查角色发言是否意外泄露未授权信息。' },
  { id: 'continuity_refs', label: '引用依据提示', description: '检查审校输出是否包含章节/设定引用。' },
];

export interface AgentsWorkspaceProps {
  projectId: string;
  projectName?: string;
  onChatWithAgent: (agent: { agentId: string; name: string; roleKind?: SimulationRoleKind } | null) => void;
  onOpenSettings?: () => void;
  /** 停靠在右侧 Dock 时隐藏页面自己的标题，避免与 Dock 标签重复。 */
  docked?: boolean;
}

/**
 * Unified 3-level `智能体` management workspace.
 * Both the project's default primary writer (`agent_id = "default"`) and every custom agent
 * share the exact same identity, SOUL.md (form + Markdown), model profile, context policy,
 * memory+facts, skills/plugins, tools, approval, verifier, test sandbox, and environment views.
 */
export function AgentsWorkspace(props: AgentsWorkspaceProps) {
  return <ProjectAgents key={props.projectId} {...props} />;
}

function ProjectAgents({
  projectId,
  projectName = '本地项目',
  onChatWithAgent,
  docked = false,
}: AgentsWorkspaceProps) {
  const [defaultAgent, setDefaultAgent] = useState<CustomAgent>(FALLBACK_DEFAULT_AGENT);
  const [agents, setAgents] = useState<CustomAgent[]>([]);
  const [capabilities, setCapabilities] = useState<AgentCapabilities | null>(null);
  const [providers, setProviders] = useState<ProviderPoolItem[]>([]);
  const [entities, setEntities] = useState<StoryEntityRow[]>([]);
  const [skills, setSkills] = useState<SkillDescriptor[]>([]);
  const [plugins, setPlugins] = useState<PluginSummary[]>([]);
  const [defaultModelLabel, setDefaultModelLabel] = useState('未配置模型');
  const [loading, setLoading] = useState(true);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [subPage, setSubPage] = useState<AgentSubPageKey | null>(null);
  const [providersViewOpen, setProvidersViewOpen] = useState(false);
  const [createOpen, setCreateOpen] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [moreOpen, setMoreOpen] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [exportOpen, setExportOpen] = useState(false);
  const [exportMemory, setExportMemory] = useState(false);
  const [exportSkills, setExportSkills] = useState(false);
  const [saving, setSaving] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const loadSeqRef = useRef(0);
  const importInputRef = useRef<HTMLInputElement>(null);

  const loadAll = useCallback(async () => {
    const seq = ++loadSeqRef.current;
    // The roster is useful without the model catalogue or the skill index.
    // Publish it as soon as it arrives, but only for this project and refresh.
    const roster = fetchCustomAgents(projectId).then(result => {
      if (seq !== loadSeqRef.current) return null;
      setLoading(false);
      if (result.kind === 'ok' && result.value.project_id === projectId) {
        setAgents(result.value.agents);
        setDefaultAgent(result.value.default_agent ?? FALLBACK_DEFAULT_AGENT);
        return null;
      }
      const message = result.kind === 'ok' ? '返回的作品不符' : result.detail || '未知错误';
      const failure = `智能体列表（${message}）`;
      setLoadError(failure);
      return failure;
    });
    const [agentRes, capRes, provRes, entRes, skillRes, pluginRes, modelRes] = await Promise.all([
      roster,
      fetchAgentCapabilities(projectId),
      fetchProvidersPool(projectId),
      fetchEntities(projectId, { limit: 100 }),
      fetchSettingsSkills(projectId),
      fetchPlugins(),
      fetchModelSettings(projectId),
    ]);
    if (seq !== loadSeqRef.current) return;
    const failures: string[] = [];
    const errText = (res: { kind: string; detail?: string }) => (
      res.kind === 'unauthorized' ? '登录已失效' : (res.detail || '未知错误')
    );
    if (agentRes) failures.push(agentRes);
    if (capRes.kind === 'ok') setCapabilities(capRes.value);
    else failures.push(`能力目录（${errText(capRes)}）`);
    if (provRes.kind === 'ok') setProviders(provRes.value.providers);
    else failures.push(`模型服务（${errText(provRes)}）`);
    if (entRes.kind === 'ok') setEntities(entRes.entities);
    else failures.push(`资料列表（${errText(entRes)}）`);
    if (skillRes.kind === 'ok') setSkills(skillRes.catalog.skills ?? []);
    else failures.push(`技能目录（${errText(skillRes)}）`);
    if (pluginRes.kind === 'ok') setPlugins(pluginRes.plugins);
    else failures.push(`插件列表（${errText(pluginRes)}）`);
    if (modelRes.kind === 'ok') {
      const provider = modelRes.settings.provider || '';
      const model = modelRes.settings.model || '';
      setDefaultModelLabel(model ? (provider ? `${provider}/${model}` : model) : '未配置模型');
    } else {
      failures.push(`默认模型（${errText(modelRes)}）`);
    }
    setLoadError(failures.length > 0 ? `部分数据读取失败：${failures.join('、')}` : null);
  }, [projectId]);

  useEffect(() => {
    void loadAll();
    return () => { loadSeqRef.current += 1; };
  }, [loadAll]);

  useEffect(() => {
    setNotice(null);
  }, [selectedId, subPage, providersViewOpen]);

  useEffect(() => {
    const onChanged = () => { void loadAll(); };
    window.addEventListener(SIMULATIONS_CHANGED_EVENT, onChanged);
    return () => window.removeEventListener(SIMULATIONS_CHANGED_EVENT, onChanged);
  }, [loadAll]);

  const isSelectedDefault = selectedId === DEFAULT_AGENT_ID;
  const selectedAgent =
    selectedId === DEFAULT_AGENT_ID
      ? defaultAgent
      : selectedId
        ? agents.find((a) => a.agent_id === selectedId) ?? null
        : null;

  useEffect(() => {
    if (selectedId && selectedId !== DEFAULT_AGENT_ID && !loading && !selectedAgent) {
      setSelectedId(null);
      setSubPage(null);
    }
  }, [loading, selectedAgent, selectedId]);

  const patchAgent = async (
    agentId: string,
    patch: Parameters<typeof updateCustomAgent>[2],
    message = '已保存设置。',
  ) => {
    setSaving(true);
    setNotice(null);
    const res = await updateCustomAgent(projectId, agentId, patch);
    setSaving(false);
    if (res.kind !== 'ok') {
      setNotice(`保存失败：${authorErrorDetail(res.detail)}`);
      return;
    }
    if (agentId === DEFAULT_AGENT_ID) {
      setDefaultAgent(res.value);
    } else {
      setAgents((prev) => prev.map((item) => (item.agent_id === agentId ? res.value : item)));
    }
    notifySimulationsChanged();
    setNotice(message);
  };

  const handleDeleteSelected = async () => {
    if (!selectedAgent || isSelectedDefault) return;
    setSaving(true);
    const res = await deleteCustomAgent(projectId, selectedAgent.agent_id);
    setSaving(false);
    setConfirmDelete(false);
    setMoreOpen(false);
    if (res.kind !== 'ok') {
      setNotice(`删除失败：${authorErrorDetail(res.detail)}`);
      return;
    }
    setSelectedId(null);
    setSubPage(null);
    notifySimulationsChanged();
    setNotice(`已删除智能体「${selectedAgent.name}」。`);
  };

  const handleDuplicate = async (agent: CustomAgent) => {
    setMoreOpen(false);
    setSaving(true);
    const exp = await exportAgentConfig(projectId, agent.agent_id, {
      includeMemory: false,
      includeSkills: true,
    });
    const payload =
      exp.kind === 'ok'
        ? { ...exp.value, name: `${agent.name} 副本`.slice(0, 80) }
        : {
            name: `${agent.name} 副本`.slice(0, 80),
            role_kind: agent.role_kind,
            avatar_color: agent.avatar_color ?? 'accent',
            response_style: agent.response_style ?? 'default',
            entity_id: agent.entity_id,
            persona_prompt: agent.persona_prompt,
            model: agent.model,
            provider_route: agent.provider_route,
            model_profile: agent.model_profile,
            context_policy: agent.context_policy,
            group_policy: agent.group_policy,
            specialties: agent.specialties ?? [],
            auto_participate: agent.auto_participate ?? true,
            approval_mode: agent.approval_mode ?? 'inherit',
            allowed_tools: agent.allowed_tools ?? [],
            max_requests: agent.max_requests,
            max_output_tokens: agent.max_output_tokens ?? null,
            max_consecutive_turns: agent.max_consecutive_turns ?? 3,
            run_deadline_seconds: agent.run_deadline_seconds ?? null,
            verifier_id: agent.verifier_id ?? '',
          };
    const res = await importAgentConfig(projectId, payload);
    setSaving(false);
    if (res.kind !== 'ok') {
      // Fallback for unit mocks that only stub POST /agents
      const legacy = await createCustomAgent(projectId, {
        name: `${agent.name} 副本`.slice(0, 80),
        role_kind: agent.role_kind,
        avatar_color: agent.avatar_color ?? 'accent',
        response_style: agent.response_style ?? 'default',
        entity_id: agent.entity_id,
        persona_prompt: agent.persona_prompt,
        model: agent.model,
        provider_route: agent.provider_route,
        specialties: agent.specialties ?? [],
        auto_participate: agent.auto_participate ?? true,
        approval_mode: agent.approval_mode ?? 'inherit',
        allowed_tools: agent.allowed_tools ?? [],
        max_requests: agent.max_requests,
        max_output_tokens: agent.max_output_tokens ?? null,
        max_consecutive_turns: agent.max_consecutive_turns ?? 3,
        verifier_id: agent.verifier_id ?? '',
      });
      if (legacy.kind !== 'ok') {
        setNotice(`复制失败：${authorErrorDetail(legacy.detail)}`);
        return;
      }
      notifySimulationsChanged();
      setSelectedId(legacy.value.agent_id);
      setSubPage(null);
      setNotice(`已复制为「${legacy.value.name}」。`);
      return;
    }
    notifySimulationsChanged();
    setSelectedId(res.value.agent_id);
    setSubPage(null);
    setNotice(`已复制为「${res.value.name}」。`);
  };

  const handleConfirmExport = async (agent: CustomAgent) => {
    setExportOpen(false);
    setMoreOpen(false);
    const exp = await exportAgentConfig(projectId, agent.agent_id, {
      includeMemory: exportMemory,
      includeSkills: exportSkills,
    });
    const payload =
      exp.kind === 'ok'
        ? exp.value
        : {
            schema_version: 2,
            name: agent.name,
            role_kind: agent.role_kind,
            avatar_color: agent.avatar_color ?? 'accent',
            response_style: agent.response_style ?? 'default',
            entity_id: agent.entity_id,
            soul_md: agent.soul_md ?? agent.persona_prompt,
            model: agent.model,
            provider_route: agent.provider_route,
            model_profile: agent.model_profile,
            context_policy: agent.context_policy,
            group_policy: agent.group_policy,
            specialties: agent.specialties ?? [],
            auto_participate: agent.auto_participate ?? true,
            approval_mode: agent.approval_mode ?? 'inherit',
            allowed_tools: agent.allowed_tools ?? [],
            max_requests: agent.max_requests,
            max_output_tokens: agent.max_output_tokens ?? null,
            max_consecutive_turns: agent.max_consecutive_turns ?? 3,
            run_deadline_seconds: agent.run_deadline_seconds ?? null,
            verifier_id: agent.verifier_id ?? '',
          };
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `${agent.name || agent.agent_id}.agent.json`;
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    setNotice('已导出智能体设置，不含 API 密钥。');
  };

  const handleImportFile = async (file: File) => {
    let parsed: Record<string, unknown>;
    try {
      parsed = JSON.parse(await file.text()) as Record<string, unknown>;
    } catch {
      setNotice('无法导入，请选择导出的智能体设置文件（JSON）。');
      return;
    }
    const name = String(parsed.name || '').trim();
    if (!name) {
      setNotice('导入失败，请检查文件中是否填写了智能体名称。');
      return;
    }
    try {
      const res = await importAgentConfig(projectId, parsed);
      if (res.kind !== 'ok') {
        setNotice(`导入失败：${authorErrorDetail(res.detail)}`);
        return;
      }
      notifySimulationsChanged();
      setSelectedId(res.value.agent_id);
      setSubPage(null);
      setNotice(`已导入智能体「${res.value.name}」。`);
    } catch (error) {
      setNotice(`导入失败：${error instanceof Error ? error.message : '网络异常，请重试。'}`);
    }
  };

  // ── Standalone Shared Provider Credential Pool Management ──
  if (providersViewOpen && !selectedId) {
    return (
      <section aria-label="模型服务" data-testid="agents-workspace" className="flex h-full min-h-0 flex-col overflow-y-auto bg-page">
        <div className="mx-auto flex w-full max-w-[920px] flex-col gap-5 px-6 py-6">
          <Breadcrumb
            items={[
              { label: '智能体', onClick: () => setProvidersViewOpen(false) },
              { label: '模型服务' },
            ]}
          />
          <h1 className="text-display font-semibold tracking-tight text-ink">模型服务</h1>
          {notice ? <p role="status" className="rounded-control bg-accent-tint px-3 py-2 text-meta text-accent-ink">{notice}</p> : null}
          <ProviderPoolManager
            projectId={projectId}
            providers={providers}
            onProvidersUpdated={setProviders}
            onNotice={setNotice}
          />
        </div>
      </section>
    );
  }

  // ── Unified L3 Sub-page (works identically for default & custom agents) ──
  if (selectedAgent && subPage) {
    const color = selectedAgent.avatar_color ?? 'accent';
    const style = selectedAgent.response_style ?? 'default';
    const approval = selectedAgent.approval_mode ?? 'inherit';
    const tools = selectedAgent.allowed_tools ?? [];
    const availableTools = capabilities?.tools ?? [];
    const availableVerifiers = capabilities?.verifiers?.length ? capabilities.verifiers : FALLBACK_VERIFIERS;
    const activeVerifierIds = (selectedAgent.verifier_id ?? '')
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean);

    return (
      <section aria-label="智能体子页面" data-testid="agents-workspace" className="flex h-full min-h-0 flex-col overflow-y-auto bg-page">
        <div className="mx-auto flex w-full max-w-[920px] flex-col gap-5 px-6 py-6">
          <Breadcrumb
            items={[
              { label: '智能体', onClick: () => { setSelectedId(null); setSubPage(null); } },
              { label: selectedAgent.name, onClick: () => setSubPage(null) },
              { label: SUBPAGE_LABELS[subPage] },
            ]}
          />
          <div className="flex items-center gap-3">
            <span
              aria-hidden
              className={cn(
                'grid size-8 shrink-0 place-items-center rounded-full text-ui font-semibold',
                AVATAR_COLOR_CLASSES[color],
              )}
            >
              {[...selectedAgent.name.trim()][0] ?? '·'}
            </span>
            <h1 className="text-display font-semibold tracking-tight text-ink">{SUBPAGE_LABELS[subPage]}</h1>
          </div>

          {notice ? (
            <p role="status" className="rounded-control bg-accent-tint px-3 py-2 text-meta text-accent-ink">
              {notice}
            </p>
          ) : null}

          {subPage === 'identity' ? (
            <div className="flex flex-col gap-4 rounded-card border border-line bg-surface p-4">
              <label className="flex flex-col gap-1">
                <span className="text-meta font-medium text-ink-2">名称</span>
                <input
                  aria-label="编辑智能体名称"
                  defaultValue={selectedAgent.name}
                  key={`name:${selectedAgent.agent_id}:${selectedAgent.name}`}
                  onBlur={(e) => {
                    const next = e.target.value.trim();
                    if (next && next !== selectedAgent.name) {
                      void patchAgent(selectedAgent.agent_id, { name: next });
                    }
                  }}
                  className="h-9 rounded-control border border-line bg-field px-3 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
                />
              </label>
              <div className="flex flex-col gap-2">
                <span className="text-meta font-medium text-ink-2">头像颜色</span>
                <div className="flex flex-wrap gap-2">
                  {(['accent', 'neutral', 'orange', 'green', 'red'] as AgentAvatarColor[]).map((c) => (
                    <button
                      key={c}
                      type="button"
                      onClick={() => void patchAgent(selectedAgent.agent_id, { avatar_color: c })}
                      className={cn(
                        'flex items-center gap-2 rounded-full border px-3 py-1 text-meta transition-colors',
                        color === c ? 'border-accent-ring bg-accent-tint text-accent-ink font-medium' : 'border-line bg-page text-ink-2 hover:bg-hover',
                      )}
                    >
                      <span aria-hidden className={cn('size-3 rounded-full', AVATAR_COLOR_CLASSES[c])} />
                      {AVATAR_COLOR_LABELS[c]}
                    </button>
                  ))}
                </div>
              </div>
              {!isSelectedDefault ? (
                <label className="flex cursor-pointer items-center justify-between gap-3 rounded-control border border-line bg-page px-3 py-2">
                  <div>
                    <div className="text-ui font-medium text-ink">启用该智能体</div>
                    <div className="text-meta text-ink-3">停用后不出现在新建群聊候选列表，保留已有历史记录。</div>
                  </div>
                  <input
                    type="checkbox"
                    aria-label="启用该智能体"
                    checked={selectedAgent.enabled !== false}
                    onChange={(e) => void patchAgent(selectedAgent.agent_id, { enabled: e.target.checked })}
                  />
                </label>
              ) : null}
            </div>
          ) : subPage === 'role' ? (
            <div className="flex flex-col gap-4 rounded-card border border-line bg-surface p-4">
              {!isSelectedDefault ? (
                <label className="flex flex-col gap-1">
                  <span className="text-meta font-medium text-ink-2">角色定位</span>
                  <select
                    aria-label="选择角色定位"
                    value={selectedAgent.role_kind}
                    onChange={(e) => void patchAgent(selectedAgent.agent_id, { role_kind: e.target.value as SimulationRoleKind })}
                    className="h-9 rounded-control border border-line bg-field px-2 text-ui text-ink"
                  >
                    {(Object.keys(ROLE_LABELS) as SimulationRoleKind[]).map((rk) => (
                      <option key={rk} value={rk}>{ROLE_LABELS[rk]}</option>
                    ))}
                  </select>
                </label>
              ) : (
                <p className="text-meta text-ink-3">主执笔是本项目的默认写作助手。你可以为它指定视角人物。</p>
              )}
              {!isSelectedDefault && selectedAgent.role_kind !== 'character' && !selectedAgent.entity_id ? (
                <CreativePreferences
                  key={[projectId, selectedAgent.agent_id, selectedAgent.updated_at].join('/')}
                  agent={selectedAgent}
                  saving={saving}
                  onSave={(patch) => void patchAgent(selectedAgent.agent_id, patch, '已保存协作偏好。')}
                />
              ) : null}
              {selectedAgent.role_kind === 'character' || isSelectedDefault || selectedAgent.entity_id ? (
                <label className="flex flex-col gap-1">
                  <span className="text-meta font-medium text-ink-2">指定视角人物（仅参考人物已知的信息）</span>
                  <select
                    aria-label="指定视角人物"
                    value={selectedAgent.entity_id}
                    onChange={(e) => void patchAgent(selectedAgent.agent_id, { entity_id: e.target.value })}
                    className="h-9 rounded-control border border-line bg-field px-2 text-ui text-ink"
                  >
                    <option value="">不指定人物</option>
                    {entities.map((ent) => (
                      <option key={ent.id} value={ent.id}>{ent.name}（{ent.id}）</option>
                    ))}
                  </select>
                </label>
              ) : null}
            </div>
          ) : subPage === 'prompt' ? (
            <div className="flex flex-col gap-4">
              <div className="rounded-card border border-line bg-surface p-4">
                <AgentSoulEditor
                  key={selectedAgent.agent_id}
                  initialMarkdown={selectedAgent.soul_md ?? selectedAgent.persona_prompt ?? ''}
                  initialSections={selectedAgent.soul_sections}
                  templates={capabilities?.soul_templates ?? []}
                  saving={saving}
                  onSave={({ soul_md, soul_sections }) =>
                    void patchAgent(
                      selectedAgent.agent_id,
                      { persona_prompt: soul_md, soul_md, soul_sections },
                      '已保存写作指令。',
                    )
                  }
                />
              </div>
              <AgentPromptPreviewPanel
                projectId={projectId}
                agentId={selectedAgent.agent_id}
                refreshKey={selectedAgent.updated_at}
              />
            </div>
          ) : subPage === 'style' ? (
            <div className="rounded-card border border-line bg-surface p-4">
              <div className="flex flex-wrap gap-2">
                {(['default', 'concise', 'detailed', 'critical', 'creative'] as AgentResponseStyle[]).map((st) => (
                  <button
                    key={st}
                    type="button"
                    onClick={() => void patchAgent(selectedAgent.agent_id, { response_style: st })}
                    className={cn(
                      'rounded-full border px-4 py-2 text-ui transition-colors',
                      style === st ? 'border-accent-ring bg-accent-tint text-accent-ink font-medium' : 'border-line bg-page text-ink-2 hover:bg-hover',
                    )}
                  >
                    {STYLE_LABELS[st]}
                  </button>
                ))}
              </div>
            </div>
          ) : subPage === 'model' ? (
            <AgentModelSubPage
              projectId={projectId}
              providers={providers}
              defaultModelLabel={defaultModelLabel}
              selectedProvider={selectedAgent.provider_route}
              selectedModel={selectedAgent.model}
              modelProfile={selectedAgent.model_profile}
              saving={saving}
              onNotice={setNotice}
              onSave={(provider_route, model, model_profile) =>
                void patchAgent(
                  selectedAgent.agent_id,
                  { provider_route, model, model_profile },
                  '已更新模型服务和所用模型。',
                )
              }
            />
          ) : subPage === 'context' ? (
            <AgentContextSubPage
              policy={selectedAgent.context_policy ?? {}}
              saving={saving}
              onSave={(context_policy) =>
                void patchAgent(selectedAgent.agent_id, { context_policy }, '已保存可参考的资料。')
              }
            />
          ) : subPage === 'memory' ? (
            <AgentMemorySubPage
              projectId={projectId}
              agentId={selectedAgent.agent_id}
              isDefault={isSelectedDefault}
              onNotice={setNotice}
            />
          ) : subPage === 'budget' ? (
            <div className="rounded-card border border-line bg-surface p-4">
              <BudgetEditor
                key={`budget:${selectedAgent.agent_id}:${selectedAgent.updated_at}`}
                maxRequests={selectedAgent.max_requests}
                maxOutputTokens={selectedAgent.max_output_tokens ?? null}
                maxConsecutiveTurns={selectedAgent.max_consecutive_turns ?? 3}
                runDeadlineSeconds={selectedAgent.run_deadline_seconds ?? null}
                saving={saving}
                onSave={(patch) => void patchAgent(selectedAgent.agent_id, patch, '已更新用量与发言限制设置。')}
              />
            </div>
          ) : subPage === 'skills' ? (
            <AgentSkillsSubPage
              projectId={projectId}
              agentId={selectedAgent.agent_id}
              agentLabel={selectedAgent.name}
              onNotice={setNotice}
            />
          ) : subPage === 'tools' ? (
            <div className="flex flex-col gap-2 rounded-card border border-line bg-surface p-4">
              <p className="mb-1 text-meta text-ink-3">控制该智能体允许使用的只读或协作能力范围。</p>
              {availableTools.map((tool) => {
                const checked = tools.includes(tool.id);
                return (
                  <label key={tool.id} className="flex cursor-pointer items-center gap-3 rounded-control border border-line bg-page px-3 py-2">
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={() => {
                        const next = checked ? tools.filter((id) => id !== tool.id) : [...tools, tool.id];
                        void patchAgent(selectedAgent.agent_id, { allowed_tools: next }, '已更新动作权限。');
                      }}
                    />
                    <div className="min-w-0 flex-1">
                      <div className="text-ui font-medium text-ink">{tool.label}</div>
                      <div className="text-meta text-ink-3">{tool.description}</div>
                    </div>
                  </label>
                );
              })}
            </div>
          ) : subPage === 'plugins' ? (
            <AgentPluginsSubPage
              projectId={projectId}
              agentId={selectedAgent.agent_id}
              agentLabel={selectedAgent.name}
              onNotice={setNotice}
            />
          ) : subPage === 'approval' ? (
            <div className="flex flex-col gap-2 rounded-card border border-line bg-surface p-4">
              <p className="text-meta text-ink-3">智能体的权限不能超过当前对话允许的范围。</p>
              {([
                { id: 'inherit' as const, label: '沿用默认', description: '跟随当前会话的授权模式。' },
                ...AUTHORIZATION_MODE_OPTIONS.map((option) => ({
                  id: option.id,
                  label: option.label,
                  description: option.hint,
                })),
              ]).map((mode) => (
                <button
                  key={mode.id}
                  type="button"
                  onClick={() => void patchAgent(selectedAgent.agent_id, { approval_mode: mode.id })}
                  className={cn(
                    'flex flex-col rounded-control border px-3 py-3 text-left transition-colors',
                    approval === mode.id
                      ? 'border-accent-ring bg-accent-tint'
                      : 'border-line bg-page hover:bg-hover',
                  )}
                >
                  <span className="text-ui font-medium text-ink">{mode.label}</span>
                  <span className="text-meta text-ink-3">{mode.description}</span>
                </button>
              ))}
            </div>
          ) : subPage === 'verifier' ? (
            <div className="flex flex-col gap-2 rounded-card border border-line bg-surface p-4">
              <p className="mb-1 text-meta text-ink-3">每次群聊发言或试聊后，按勾选的项目检查回复，发现问题会提醒你。</p>
              {availableVerifiers.map((verifier) => {
                const checked = activeVerifierIds.includes(verifier.id);
                return (
                  <label key={verifier.id} className="flex cursor-pointer items-center gap-3 rounded-control border border-line bg-page px-3 py-2">
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={() => {
                        const next = checked
                          ? activeVerifierIds.filter((id) => id !== verifier.id)
                          : [...activeVerifierIds, verifier.id];
                        void patchAgent(selectedAgent.agent_id, { verifier_id: next.join(',') }, '已更新回复检查设置。');
                      }}
                    />
                    <div className="min-w-0 flex-1">
                      <div className="text-ui font-medium text-ink">{verifier.label}</div>
                      <div className="text-meta text-ink-3">{verifier.description}</div>
                    </div>
                  </label>
                );
              })}
            </div>
          ) : subPage === 'group_policy' ? (
            <AgentGroupPolicySubPage
              policy={selectedAgent.group_policy ?? {}}
              saving={saving}
              onSave={(group_policy) =>
                void patchAgent(selectedAgent.agent_id, { group_policy }, '已保存群聊协作策略。')
              }
            />
          ) : subPage === 'test' ? (
            <AgentTestSandboxSubPage
              projectId={projectId}
              agentId={selectedAgent.agent_id}
              agentLabel={selectedAgent.name}
            />
          ) : (
            <AgentEnvironmentSubPage projectId={projectId} agentId={selectedAgent.agent_id} onNotice={setNotice} />
          )}
        </div>
      </section>
    );
  }

  // ── Unified L2 Overview (default & custom share the exact same layout) ──
  if (selectedAgent) {
    const color = selectedAgent.avatar_color ?? 'accent';
    const style = selectedAgent.response_style ?? 'default';
    const approval = selectedAgent.approval_mode ?? 'inherit';
    const tools = selectedAgent.allowed_tools ?? [];
    const availableTools = capabilities?.tools ?? [];
    const extSum = selectedAgent.extensions_summary;
    const modelSummary = selectedAgent.provider_route
      ? `${selectedAgent.provider_route}${selectedAgent.model ? `/${selectedAgent.model}` : ''}`
      : selectedAgent.model || `全局默认（${defaultModelLabel}）`;
    const skillsValue = extSum
      ? `已开 ${extSum.skills_enabled}/${extSum.skills_total}${extSum.private_skills_count ? ` · 私有 ${extSum.private_skills_count}` : ''}`
      : `${skills.length} 项可选`;
    const pluginsValue = extSum
      ? `智能体工具 ${extSum.plugins_enabled}/${extSum.plugins_total}`
      : `${plugins.length} 项已装`;
    const soulPreview = (selectedAgent.soul_md ?? selectedAgent.persona_prompt ?? '').trim();

    return (
      <section aria-label="智能体详情" data-testid="agents-workspace" className="flex h-full min-h-0 flex-col overflow-y-auto bg-page">
        <div className="mx-auto flex w-full max-w-[920px] flex-col gap-6 px-6 py-6">
          <div className="flex flex-col gap-2">
            <Breadcrumb
              items={[
                { label: '智能体', onClick: () => { setSelectedId(null); setSubPage(null); setConfirmDelete(false); setExportOpen(false); } },
                { label: selectedAgent.name },
              ]}
            />
            <div className="flex flex-wrap items-center gap-3">
              <span
                aria-hidden
                className={cn(
                  'grid size-10 shrink-0 place-items-center rounded-full text-title font-semibold',
                  AVATAR_COLOR_CLASSES[color],
                )}
              >
                {[...selectedAgent.name.trim()][0] ?? '·'}
              </span>
              <h1 className="text-display font-semibold tracking-tight text-ink">{selectedAgent.name}</h1>
              {isSelectedDefault ? (
                <span className="rounded-chip bg-green-tint px-2 py-1 text-meta font-medium text-green">默认 · {projectName}</span>
              ) : (
                <>
                  <span className="rounded-chip bg-accent-tint px-2 py-1 text-meta font-medium text-accent-ink">
                    {ROLE_LABELS[selectedAgent.role_kind] ?? selectedAgent.role_kind}
                  </span>
                  {selectedAgent.enabled === false ? (
                    <span className="rounded-chip bg-orange-tint px-2 py-1 text-meta font-medium text-orange">已停用</span>
                  ) : null}
                </>
              )}
              <div className="ml-auto flex items-center gap-2">
                <Button
                  variant="accent"
                  size="sm"
                  onClick={() =>
                    onChatWithAgent(
                      isSelectedDefault
                        ? null
                        : {
                            agentId: selectedAgent.agent_id,
                            name: selectedAgent.name,
                            roleKind: selectedAgent.role_kind,
                          },
                    )
                  }
                >
                  与智能体聊天
                </Button>
                <div className="relative">
                  <Button
                    variant="quiet"
                    size="sm"
                    aria-label="更多操作"
                    onClick={() => { setMoreOpen((v) => !v); setConfirmDelete(false); setExportOpen(false); }}
                    className="size-8 rounded-control border border-line bg-surface p-0"
                  >
                    <MoreHoriz className="size-4" aria-hidden />
                  </Button>
                  {moreOpen ? (
                    <div
                      role="menu"
                      className="absolute top-full right-0 z-30 mt-1 flex min-w-44 flex-col gap-1 rounded-card border border-line bg-surface p-1 shadow-overlay animate-[fade-up_150ms_var(--ease-out-strong)]"
                    >
                      {!isSelectedDefault ? (
                        <button type="button" role="menuitem" onClick={() => void handleDuplicate(selectedAgent)} className="flex items-center gap-2 rounded-control px-2 py-1 text-left text-ui text-ink transition-colors hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent">
                          <Copy className="size-4 text-ink-3" aria-hidden />
                          复制一份
                        </button>
                      ) : null}
                      <button type="button" role="menuitem" onClick={() => setExportOpen((v) => !v)} className="flex items-center gap-2 rounded-control px-2 py-1 text-left text-ui text-ink transition-colors hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent">
                        <Download className="size-4 text-ink-3" aria-hidden />
                        导出设置（JSON）
                      </button>
                      {exportOpen ? (
                        <div className="flex flex-col gap-1 rounded-control bg-inset px-2 py-2 text-meta">
                          <label className="flex cursor-pointer items-center gap-2 text-ink-2">
                            <input type="checkbox" checked={exportMemory} onChange={(e) => setExportMemory(e.target.checked)} />
                            包含工作记忆与事实
                          </label>
                          <label className="flex cursor-pointer items-center gap-2 text-ink-2">
                            <input type="checkbox" checked={exportSkills} onChange={(e) => setExportSkills(e.target.checked)} />
                            包含私有技能
                          </label>
                          <Button size="xs" variant="accent" onClick={() => void handleConfirmExport(selectedAgent)}>
                            确认导出
                          </Button>
                        </div>
                      ) : null}
                      {!isSelectedDefault ? (
                        <>
                          <div role="separator" className="my-1 border-t border-line-soft" />
                          {confirmDelete ? (
                            <div className="flex items-center gap-1 px-2 py-1">
                              <Button size="xs" variant="danger" disabled={saving} onClick={() => void handleDeleteSelected()}>
                                确认删除
                              </Button>
                              <Button size="xs" variant="quiet" onClick={() => setConfirmDelete(false)}>
                                取消
                              </Button>
                            </div>
                          ) : (
                            <button type="button" role="menuitem" onClick={() => setConfirmDelete(true)} className="flex items-center gap-2 rounded-control px-2 py-1 text-left text-ui text-red transition-colors hover:bg-red-tint focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-red">
                              <Trash className="size-4" aria-hidden />
                              删除智能体
                            </button>
                          )}
                        </>
                      ) : null}
                    </div>
                  ) : null}
                </div>
              </div>
            </div>
          </div>

          {notice ? (
            <p role="status" className="rounded-control bg-accent-tint px-3 py-2 text-meta text-accent-ink">
              {notice}
            </p>
          ) : null}

          <section className="flex flex-col gap-2">
            <h2 className="text-meta font-semibold text-ink-3">它是谁</h2>
            <div className="divide-y divide-line-soft overflow-hidden rounded-card border border-line bg-surface">
              <NavRow title="名称和颜色" value={selectedAgent.name} onClick={() => setSubPage('identity')} />
              <NavRow title="角色定位" value={isSelectedDefault ? '主执笔 / 主控' : (ROLE_LABELS[selectedAgent.role_kind] ?? selectedAgent.role_kind)} onClick={() => setSubPage('role')} />
              <NavRow title="写作指令" description={soulPreview ? soulPreview.slice(0, 72) : '可分项填写，也可用 Markdown 编辑'} onClick={() => setSubPage('prompt')} />
              <NavRow title="对话风格" value={STYLE_LABELS[style] ?? style} onClick={() => setSubPage('style')} />
            </div>
          </section>

          <section className="flex flex-col gap-2">
            <h2 className="text-meta font-semibold text-ink-3">它如何思考</h2>
            <div className="divide-y divide-line-soft overflow-hidden rounded-card border border-line bg-surface">
              <NavRow title="AI 模型" description="选择模型、思考强度和备用模型。" value={modelSummary} monoValue onClick={() => setSubPage('model')} />
              <NavRow title="可参考的资料" description="选择人物视角、可参考的资料和最近的对话条数。" value={`最近 ${selectedAgent.context_policy?.history_window ?? 24} 条`} monoValue onClick={() => setSubPage('context')} />
              <NavRow
                title={isSelectedDefault ? '项目故事记忆' : '智能体私人笔记'}
                description={isSelectedDefault
                  ? '全书通用偏好、约定与设定记忆（与对话共享）。'
                  : '仅对当前自定义智能体生效的工作笔记与补充记忆条目。'}
                onClick={() => setSubPage('memory')}
              />
              <NavRow title="用量与发言限制" value={`${selectedAgent.max_requests} 次请求 · 连续 ${selectedAgent.max_consecutive_turns ?? 3} 轮`} monoValue onClick={() => setSubPage('budget')} />
            </div>
          </section>

          <section className="flex flex-col gap-2">
            <h2 className="text-meta font-semibold text-ink-3">它能使用什么</h2>
            <div className="divide-y divide-line-soft overflow-hidden rounded-card border border-line bg-surface">
              <NavRow title="技能" description="独立开关内置/项目技能、安装专属副本或上传 .zip。" value={skillsValue} monoValue onClick={() => setSubPage('skills')} />
              <NavRow title="动作" description="允许它使用的只读或黑板能力。" value={`${availableTools.length} 个中 ${tools.length} 个已开启`} monoValue onClick={() => setSubPage('tools')} />
              <NavRow title="插件" description="选择这个智能体能用的插件，或管理应用中的所有插件。" value={pluginsValue} monoValue onClick={() => setSubPage('plugins')} />
            </div>
          </section>

          <section className="flex flex-col gap-2">
            <h2 className="text-meta font-semibold text-ink-3">它如何自主工作</h2>
            <div className="divide-y divide-line-soft overflow-hidden rounded-card border border-line bg-surface">
              <NavRow title="行动前询问" description="它何时先征求你的意见。" value={APPROVAL_LABELS[approval] ?? approval} onClick={() => setSubPage('approval')} />
              <NavRow title="回复检查" value={selectedAgent.verifier_id || '未启用'} monoValue onClick={() => setSubPage('verifier')} />
              {!isSelectedDefault ? (
                <NavRow
                  title="群聊协作策略"
                  value={selectedAgent.group_policy?.participation_mode === 'mention_only' ? '仅 @ 优先回应' : '自由参与'}
                  onClick={() => setSubPage('group_policy')}
                />
              ) : null}
            </div>
          </section>

          <section className="flex flex-col gap-2">
            <h2 className="text-meta font-semibold text-ink-3">运行环境</h2>
            <div className="divide-y divide-line-soft overflow-hidden rounded-card border border-line bg-surface">
              <NavRow title="快速试聊" description="发送测试消息，查看所用模型、回复时间和检查结果。" onClick={() => setSubPage('test')} />
              <NavRow
                title="独立环境"
                description={isSelectedDefault ? '.storyide/agent/' : `.storyide/agents/${selectedAgent.agent_id}/`}
                monoDesc
                onClick={() => setSubPage('environment')}
              />
            </div>
          </section>
        </div>
      </section>
    );
  }

  // ── L1: Agents Directory List ──
  const defaultColor = defaultAgent.avatar_color ?? 'accent';
  return (
    <section aria-label="智能体" data-testid="agents-workspace" className="flex h-full min-h-0 flex-col overflow-y-auto bg-page">
      <div className={cn('mx-auto flex w-full max-w-[960px] flex-col gap-6', docked ? 'px-4 py-4' : 'px-6 py-8')}>
        <header className="flex flex-wrap items-start justify-between gap-4">
          {!docked ? (
            <div className="flex flex-col gap-1">
              <h1 className="text-display font-semibold tracking-tight text-ink">智能体</h1>
              <p className="text-ui text-ink-3">你可以为本书的主执笔和其他智能体分别设置名字、写作指令、记忆、专属技能和模型。</p>
            </div>
          ) : null}
          <div className="flex items-center gap-2">
            <input
              ref={importInputRef}
              type="file"
              accept="application/json,.json"
              className="hidden"
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) void handleImportFile(file);
                e.target.value = '';
              }}
            />
            <Button size="sm" variant="quiet" className="border border-line bg-surface" onClick={() => importInputRef.current?.click()}>
              <Upload className="size-4" aria-hidden />
              导入智能体
            </Button>
            <Button size="sm" variant="accent" onClick={() => setCreateOpen(true)}>
              <Plus className="size-4" aria-hidden />
              创建智能体
            </Button>
          </div>
        </header>

        {loadError ? (
          <p role="alert" className="rounded-control bg-orange-tint px-3 py-2 text-meta text-orange">
            {loadError}
          </p>
        ) : null}

        {notice ? (
          <p role="status" className="rounded-control bg-accent-tint px-3 py-2 text-meta text-accent-ink">
            {notice}
          </p>
        ) : null}

        <section className="flex flex-col gap-2">
          <div className="flex items-center justify-between px-1">
            <h2 className="text-meta font-semibold text-ink-2">你的智能体</h2>
            <span className="font-mono text-meta text-ink-3 numeric">{agents.length + 1}</span>
          </div>
          <div className="grid grid-cols-1 gap-1 rounded-card border border-line bg-surface p-2 sm:grid-cols-2">
            <button
              type="button"
              onClick={() => { setSelectedId(DEFAULT_AGENT_ID); setSubPage(null); }}
              className="group flex items-center gap-3 rounded-control border border-transparent px-3 py-3 text-left transition-colors hover:border-line hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              <span aria-hidden className={cn('grid size-9 shrink-0 place-items-center rounded-full text-ui font-semibold', AVATAR_COLOR_CLASSES[defaultColor])}>
                {[...defaultAgent.name.trim()][0] ?? '执'}
              </span>
              <span className="min-w-0 flex-1">
                <span className="block truncate text-ui font-semibold text-ink">{defaultAgent.name}</span>
                <span className="block truncate text-meta text-ink-3">默认 · {projectName}</span>
              </span>
              <NavArrowRight className="size-4 shrink-0 text-ink-3 transition-[transform,color] duration-150 group-hover:translate-x-0.5 group-hover:text-ink-2" aria-hidden />
            </button>

            {loading ? (
              <div role="status" aria-label="正在读取智能体" className="flex items-center gap-3 rounded-control px-3 py-3">
                <span className="sr-only">正在读取智能体…</span>
                <span aria-hidden className="size-9 shrink-0 animate-pulse rounded-full bg-inset" />
                <span aria-hidden className="flex min-w-0 flex-1 flex-col gap-1">
                  <span className="h-4 w-24 animate-pulse rounded-chip bg-inset" />
                  <span className="h-3 w-36 animate-pulse rounded-chip bg-inset" />
                </span>
              </div>
            ) : (
              agents.map((agent) => {
                const color = agent.avatar_color ?? 'accent';
                return (
                  <button
                    key={agent.agent_id}
                    type="button"
                    onClick={() => { setSelectedId(agent.agent_id); setSubPage(null); }}
                    className={cn(
                      'group flex items-center gap-3 rounded-control border border-transparent px-3 py-3 text-left transition-colors hover:border-line hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
                      agent.enabled === false && 'opacity-65',
                    )}
                  >
                    <span
                      aria-hidden
                      className={cn(
                        'grid size-9 shrink-0 place-items-center rounded-full text-ui font-semibold',
                        AVATAR_COLOR_CLASSES[color],
                      )}
                    >
                      {[...agent.name.trim()][0] ?? '·'}
                    </span>
                    <span className="min-w-0 flex-1">
                      <span className="flex items-center gap-1">
                        <span className="truncate text-ui font-semibold text-ink">{agent.name}</span>
                        {agent.enabled === false ? (
                          <span className="shrink-0 rounded-chip bg-orange-tint px-1 text-meta text-orange">已停用</span>
                        ) : null}
                      </span>
                      <span className="block truncate text-meta text-ink-3">
                        {ROLE_LABELS[agent.role_kind] ?? agent.role_kind}
                        {agent.provider_route || agent.model
                          ? ` · ${[agent.provider_route, agent.model].filter(Boolean).join('/')}`
                          : ` · 沿用全局默认`}
                      </span>
                    </span>
                    <NavArrowRight className="size-4 shrink-0 text-ink-3 transition-[transform,color] duration-150 group-hover:translate-x-0.5 group-hover:text-ink-2" aria-hidden />
                  </button>
                );
              })
            )}
          </div>
          {!loading && agents.length === 0 ? (
            <p className="px-1 text-meta text-ink-3">还没有自定义智能体；可以从文件导入或创建一个。</p>
          ) : null}
        </section>

        <section className="flex flex-col gap-2">
          <h2 className="px-1 text-meta font-semibold text-ink-2">所有智能体共享</h2>
          <div className="flex items-center gap-3 rounded-card border border-line bg-surface px-4 py-3 transition-colors hover:border-line-strong">
            <div className="min-w-0 flex-1">
              <div className="text-ui font-medium text-ink">模型服务</div>
              <div className="text-meta text-ink-3">管理各家服务的 API 密钥和连接地址，也可以暂停某项服务。默认模型不会改变。</div>
            </div>
            <button
              type="button"
              onClick={() => setProvidersViewOpen(true)}
              className="shrink-0 rounded-control px-2 py-1 text-ui font-medium text-accent-ink transition-colors hover:bg-accent-tint focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              管理模型服务
            </button>
          </div>
        </section>
      </div>

      {createOpen ? (
        <CustomAgentDialog
          projectId={projectId}
          onClose={() => setCreateOpen(false)}
          onSaved={(saved) => {
            if (saved) {
              setSelectedId(saved.agent_id);
              setSubPage(null);
            }
          }}
        />
      ) : null}
    </section>
  );
}

function Breadcrumb({ items }: { items: Array<{ label: string; onClick?: () => void }> }) {
  return (
    <nav aria-label="智能体路径" className="flex flex-wrap items-center gap-1 text-meta text-ink-3">
      {items.map((item, idx) => (
        <span key={`${item.label}:${idx}`} className="flex items-center gap-1">
          {idx > 0 ? <span aria-hidden className="text-line-strong">›</span> : null}
          {item.onClick ? (
            <button
              type="button"
              onClick={item.onClick}
              className="rounded-chip px-1 py-0.5 transition-colors hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              {item.label}
            </button>
          ) : (
            <span className="px-1 font-medium text-ink-2">{item.label}</span>
          )}
        </span>
      ))}
    </nav>
  );
}

function NavRow({
  title,
  description,
  value,
  monoValue = false,
  monoDesc = false,
  onClick,
}: {
  title: string;
  description?: string;
  value?: string;
  monoValue?: boolean;
  monoDesc?: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="group flex w-full items-center gap-3 px-4 py-3 text-left transition-colors hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent"
    >
      <div className="min-w-0 flex-1">
        <div className="text-ui font-medium text-ink">{title}</div>
        {description ? (
          <div className={cn('truncate text-meta text-ink-3', monoDesc && 'font-mono')}>
            {description}
          </div>
        ) : null}
      </div>
      {value ? (
        <span className={cn('max-w-[260px] truncate text-meta text-ink-2', monoValue && 'font-mono numeric')}>
          {value}
        </span>
      ) : null}
      <NavArrowRight className="size-4 shrink-0 text-ink-3 transition-[transform,color] duration-150 group-hover:translate-x-0.5 group-hover:text-ink-2" aria-hidden />
    </button>
  );
}
