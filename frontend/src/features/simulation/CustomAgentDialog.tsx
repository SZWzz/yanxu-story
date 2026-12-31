import { authorErrorDetail } from '../../lib/authorLabels';
import { useEffect, useState } from 'react';
import { Plus, Refresh, Trash, Xmark } from 'iconoir-react';
import { Button } from '../../components/ui/Button';
import { cn } from '../../lib/utils';
import {
  createCustomAgent,
  deleteCustomAgent,
  fetchAgentCapabilities,
  fetchProviderPoolModels,
  fetchProvidersPool,
  notifySimulationsChanged,
  updateCustomAgent,
  type AgentApprovalMode,
  type AgentAvatarColor,
  type AgentContextPolicy,
  type AgentFallbackModel,
  type AgentGroupPolicy,
  type AgentModelProfile,
  type AgentResponseStyle,
  type AgentSoulSections,
  type AgentTemplate,
  type CustomAgent,
  type ProviderPoolItem,
  type SimulationRoleKind,
  type SoulTemplate,
} from '../../services/simulations';
import { fetchEntities, type StoryEntityRow } from '../../services/story';
import {
  composeSoulMarkdownClient,
  parseSoulMarkdownClient,
} from '../agents/AgentSoulEditor';
import {
  COLOR_OPTIONS,
  FALLBACK_APPROVAL_MODES,
  FALLBACK_TOOLS,
  FALLBACK_VERIFIERS,
  REASONING_OPTIONS,
  ROLE_OPTIONS,
  SOUL_FIELD_META,
  STYLE_OPTIONS,
  TAB_ITEMS,
  type DialogTab,
} from './customAgentOptions';

export function CustomAgentDialog({
  projectId,
  agent = null,
  onClose,
  onSaved,
}: {
  projectId: string;
  agent?: CustomAgent | null;
  onClose: () => void;
  onSaved?: (saved: CustomAgent | null) => void;
}) {
  const isEdit = Boolean(agent);
  const [tab, setTab] = useState<DialogTab>('identity');

  // ── Identity & SOUL.md ──
  const [name, setName] = useState(agent?.name ?? '');
  const [roleKind, setRoleKind] = useState<SimulationRoleKind>(agent?.role_kind ?? 'analyst');
  const [avatarColor, setAvatarColor] = useState<AgentAvatarColor>(agent?.avatar_color ?? 'accent');
  const [responseStyle, setResponseStyle] = useState<AgentResponseStyle>(agent?.response_style ?? 'default');
  const [entityId, setEntityId] = useState(agent?.entity_id ?? '');
  const [enabled, setEnabled] = useState<boolean>(agent?.enabled !== false);
  const initialSoul = agent?.soul_md ?? agent?.persona_prompt ?? '';
  const [soulMode, setSoulMode] = useState<'form' | 'markdown'>('form');
  const [soulMarkdown, setSoulMarkdown] = useState(initialSoul);
  const [soulSections, setSoulSections] = useState<AgentSoulSections>(
    () => agent?.soul_sections ?? parseSoulMarkdownClient(initialSoul),
  );

  // ── Model & Params ──
  const [providerRoute, setProviderRoute] = useState(agent?.provider_route ?? '');
  const [model, setModel] = useState(agent?.model ?? '');
  const [reasoningEffort, setReasoningEffort] = useState(agent?.model_profile?.reasoning_effort ?? '');
  const [contextWindowOverride, setContextWindowOverride] = useState(
    agent?.model_profile?.context_window_override ? String(agent.model_profile.context_window_override) : '',
  );
  const [temperature, setTemperature] = useState(
    agent?.model_profile?.temperature !== null && agent?.model_profile?.temperature !== undefined
      ? String(agent.model_profile.temperature)
      : '',
  );
  const [topP, setTopP] = useState(
    agent?.model_profile?.top_p !== null && agent?.model_profile?.top_p !== undefined
      ? String(agent.model_profile.top_p)
      : '',
  );
  const [timeoutSeconds, setTimeoutSeconds] = useState(
    agent?.model_profile?.timeout_seconds ? String(agent.model_profile.timeout_seconds) : '',
  );
  const [maxRetries, setMaxRetries] = useState(String(agent?.model_profile?.max_retries ?? 0));
  const [fallbackPolicy, setFallbackPolicy] = useState<'strict' | 'chain'>(
    agent?.model_profile?.fallback_policy ?? 'strict',
  );
  const [fallbackModels, setFallbackModels] = useState<AgentFallbackModel[]>(
    agent?.model_profile?.fallback_models ?? [],
  );
  const [catalogModels, setCatalogModels] = useState<string[]>([]);
  const [catalogBusy, setCatalogBusy] = useState(false);

  // ── Capabilities & Autonomy ──
  const [allowedTools, setAllowedTools] = useState<string[]>(agent?.allowed_tools ?? []);
  const [approvalMode, setApprovalMode] = useState<AgentApprovalMode>(agent?.approval_mode ?? 'inherit');
  const [verifierIds, setVerifierIds] = useState<string[]>(() =>
    (agent?.verifier_id ?? '').split(',').map((s) => s.trim()).filter(Boolean),
  );

  // ── Context & Group Collaboration ──
  const [contextPolicy, setContextPolicy] = useState<AgentContextPolicy>({
    perspective: agent?.context_policy?.perspective ?? 'author',
    chapter_scope: agent?.context_policy?.chapter_scope ?? 'latest',
    inject_blueprint: agent?.context_policy?.inject_blueprint ?? true,
    inject_world_rules: agent?.context_policy?.inject_world_rules ?? true,
    inject_style_card: agent?.context_policy?.inject_style_card ?? true,
    inject_resources: agent?.context_policy?.inject_resources ?? true,
    history_window: agent?.context_policy?.history_window ?? 24,
    memory_write_mode: agent?.context_policy?.memory_write_mode ?? 'ask',
    memory_inject_limit: agent?.context_policy?.memory_inject_limit ?? 30,
    inject_private_skills_body: agent?.context_policy?.inject_private_skills_body ?? false,
  });
  const [groupPolicy, setGroupPolicy] = useState<AgentGroupPolicy>({
    participation_mode: agent?.group_policy?.participation_mode ?? 'free',
    skip_bias: agent?.group_policy?.skip_bias ?? 'balanced',
  });

  // ── Budgets & Circuit Breaker ──
  const [maxRequests, setMaxRequests] = useState(agent?.max_requests ?? 8);
  const [maxOutputTokens, setMaxOutputTokens] = useState(
    agent?.model_profile?.max_output_tokens
      ? String(agent.model_profile.max_output_tokens)
      : agent?.max_output_tokens
        ? String(agent.max_output_tokens)
        : '',
  );
  const [maxConsecutiveTurns, setMaxConsecutiveTurns] = useState(agent?.max_consecutive_turns ?? 3);
  const [runDeadlineSeconds, setRunDeadlineSeconds] = useState(
    agent?.run_deadline_seconds ? String(agent.run_deadline_seconds) : '',
  );

  // ── Remote Metadata ──
  const [entities, setEntities] = useState<StoryEntityRow[]>([]);
  const [providers, setProviders] = useState<ProviderPoolItem[]>([]);
  const [defaultModelLabel, setDefaultModelLabel] = useState('全局默认');
  const [templates, setTemplates] = useState<AgentTemplate[]>([]);
  const [soulTemplates, setSoulTemplates] = useState<SoulTemplate[]>([]);
  const [toolOptions, setToolOptions] = useState(FALLBACK_TOOLS);
  const [approvalOptions, setApprovalOptions] = useState(FALLBACK_APPROVAL_MODES);
  const [verifierOptions, setVerifierOptions] = useState(FALLBACK_VERIFIERS);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    void fetchEntities(projectId, { limit: 100 }).then((res) => {
      if (live && res.kind === 'ok' && Array.isArray(res.entities)) setEntities(res.entities);
    });
    void fetchProvidersPool(projectId).then((res) => {
      if (live && res.kind === 'ok' && Array.isArray(res.value.providers)) {
        setProviders(res.value.providers.filter((p) => p.configured));
        if (res.value.default_model) {
          setDefaultModelLabel(
            res.value.default_provider
              ? `${res.value.default_provider}/${res.value.default_model}`
              : res.value.default_model,
          );
        }
      }
    });
    void fetchAgentCapabilities(projectId).then((res) => {
      if (live && res.kind === 'ok') {
        setTemplates(Array.isArray(res.value.agent_templates) ? res.value.agent_templates : []);
        setSoulTemplates(Array.isArray(res.value.soul_templates) ? res.value.soul_templates : []);
        if (Array.isArray(res.value.tools) && res.value.tools.length > 0) setToolOptions(res.value.tools);
        if (Array.isArray(res.value.approval_modes) && res.value.approval_modes.length > 0) {
          setApprovalOptions(res.value.approval_modes);
        }
        if (Array.isArray(res.value.verifiers) && res.value.verifiers.length > 0) {
          setVerifierOptions(res.value.verifiers);
        }
      }
    });
    return () => { live = false; };
  }, [projectId]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !busy) onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [busy, onClose]);

  const reasoningEnabled = Boolean(reasoningEffort && reasoningEffort !== 'none' && reasoningEffort !== 'disabled');
  const activeColorMeta = COLOR_OPTIONS.find((c) => c.value === avatarColor) ?? COLOR_OPTIONS[0];
  const activeRoleLabel = ROLE_OPTIONS.find((r) => r.value === roleKind)?.label ?? roleKind;

  const updateSoulField = (key: keyof AgentSoulSections, value: string) => {
    const next = { ...soulSections, [key]: value };
    setSoulSections(next);
    setSoulMarkdown(composeSoulMarkdownClient(next));
  };

  const updateSoulRaw = (value: string) => {
    setSoulMarkdown(value);
    setSoulSections(parseSoulMarkdownClient(value));
  };

  const applySoulTemplate = (tpl: SoulTemplate) => {
    const next: AgentSoulSections = { ...tpl.sections, extra: '' };
    setSoulSections(next);
    setSoulMarkdown(composeSoulMarkdownClient(next));
  };

  const applyAgentTemplate = (tpl: AgentTemplate) => {
    setName(tpl.name);
    setRoleKind(tpl.role_kind);
    setAvatarColor(tpl.avatar_color);
    setResponseStyle(tpl.response_style);
    setAllowedTools(tpl.allowed_tools);
    const isBlindReader =
      tpl.id === 'blind_reader_reviewer'
      || (tpl.allowed_tools.includes('blind_reader_review') && !tpl.allowed_tools.includes('read_blueprint'));
    if (isBlindReader) {
      setContextPolicy((prev) => ({
        ...prev,
        inject_blueprint: false,
        inject_world_rules: false,
        inject_resources: false,
      }));
    } else if (tpl.role_kind === 'character') {
      setContextPolicy((prev) => ({
        ...prev,
        perspective: 'pov',
        inject_blueprint: true,
        inject_world_rules: true,
        inject_resources: true,
      }));
    } else {
      setContextPolicy((prev) => ({
        ...prev,
        inject_blueprint: true,
        inject_world_rules: true,
        inject_resources: true,
      }));
    }
    const soul = soulTemplates.find((s) => s.id === tpl.soul_template_id);
    if (soul) applySoulTemplate(soul);
  };

  const loadModels = async (pid?: string) => {
    const target = pid ?? providerRoute;
    if (!target) return;
    setCatalogBusy(true);
    const res = await fetchProviderPoolModels(projectId, target);
    setCatalogBusy(false);
    if (res.kind === 'ok' && Array.isArray(res.value.models)) {
      setCatalogModels(res.value.models);
    }
  };

  const addFallbackSlot = () => {
    if (fallbackModels.length >= 2 || providers.length === 0) return;
    const candidate = providers.find((p) => p.id !== providerRoute) ?? providers[0];
    setFallbackModels((prev) => [...prev, { provider: candidate.id, model: candidate.default_model || candidate.id }]);
  };

  const handleSave = async () => {
    if (!name.trim()) {
      setTab('identity');
      setError('请填写智能体名称');
      return;
    }
    setBusy(true);
    setError(null);
    const parsedMaxOut = maxOutputTokens.trim() ? Math.max(64, Math.min(32768, Math.round(Number(maxOutputTokens)))) : null;
    const parsedDeadline = runDeadlineSeconds.trim() ? Math.max(5, Math.min(600, Math.round(Number(runDeadlineSeconds)))) : null;
    const modelProfile: AgentModelProfile = {
      reasoning_effort: reasoningEffort,
      context_window_override: contextWindowOverride.trim()
        ? Math.max(1024, Math.min(2000000, Math.round(Number(contextWindowOverride))))
        : null,
      max_output_tokens: parsedMaxOut,
      temperature: temperature.trim() ? Math.max(0, Math.min(2, Number(temperature))) : null,
      top_p: topP.trim() ? Math.max(0.05, Math.min(1, Number(topP))) : null,
      timeout_seconds: timeoutSeconds.trim() ? Math.max(5, Math.min(300, Number(timeoutSeconds))) : null,
      max_retries: Math.max(0, Math.min(3, Number(maxRetries) || 0)),
      fallback_policy: fallbackPolicy,
      fallback_models: fallbackPolicy === 'chain' ? fallbackModels.filter((f) => f.provider && f.model) : [],
    };
    const finalSoul = soulMarkdown.trim();
    const payload = {
      name: name.trim(),
      role_kind: roleKind,
      avatar_color: avatarColor,
      response_style: responseStyle,
      entity_id: roleKind === 'character' ? entityId.trim() : '',
      persona_prompt: finalSoul,
      soul_md: finalSoul,
      soul_sections: soulSections,
      provider_route: providerRoute,
      model: model.trim(),
      model_profile: modelProfile,
      context_policy: contextPolicy,
      group_policy: groupPolicy,
      approval_mode: approvalMode,
      allowed_tools: allowedTools,
      max_requests: Math.max(1, Math.min(128, Number(maxRequests) || 32)),
      max_output_tokens: parsedMaxOut,
      max_consecutive_turns: Math.max(1, Math.min(16, Number(maxConsecutiveTurns) || 3)),
      run_deadline_seconds: parsedDeadline,
      verifier_id: verifierIds.join(','),
      enabled,
    };
    const res = agent
      ? await updateCustomAgent(projectId, agent.agent_id, payload)
      : await createCustomAgent(projectId, payload);
    setBusy(false);
    if (res.kind !== 'ok') {
      setError(`保存失败：${authorErrorDetail(res.detail)}`);
      return;
    }
    notifySimulationsChanged();
    onSaved?.(res.value);
    onClose();
  };

  const handleDelete = async () => {
    if (!agent) return;
    setBusy(true);
    setError(null);
    const res = await deleteCustomAgent(projectId, agent.agent_id);
    setBusy(false);
    if (res.kind !== 'ok') {
      setError(`删除失败：${authorErrorDetail(res.detail)}`);
      return;
    }
    notifySimulationsChanged();
    onSaved?.(null);
    onClose();
  };

  const modelSummary = providerRoute
    ? `${providerRoute}${model.trim() ? `/${model.trim()}` : ''}`
    : model.trim() || `全局默认（${defaultModelLabel}）`;

  return (
    <div
      role="presentation"
      onClick={(event) => {
        if (event.target === event.currentTarget && !busy) onClose();
      }}
      className="fixed inset-0 z-50 flex items-center justify-center bg-scrim p-4"
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label={isEdit ? '编辑智能体' : '新建智能体'}
        className="flex max-h-[90vh] w-full max-w-[760px] flex-col rounded-window border border-line bg-surface text-ink shadow-overlay"
      >
        {/* ── Header with live identity preview ── */}
        <header className="flex shrink-0 items-center gap-3 border-b border-line-soft px-5 py-4">
          <span
            aria-hidden
            className={cn(
              'grid size-10 shrink-0 place-items-center rounded-full text-title font-semibold',
              activeColorMeta.swatch,
            )}
          >
            {[...(name.trim() || '新')][0]}
          </span>
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="truncate text-title font-semibold">
                {isEdit ? `编辑智能体：${name.trim() || agent?.name}` : '新建智能体'}
              </h2>
              <span className="rounded-chip bg-accent-tint px-2 py-1 text-meta font-medium text-accent-ink">
                {activeRoleLabel}
              </span>
              {!enabled ? (
                <span className="rounded-chip bg-orange-tint px-2 py-1 text-meta font-medium text-orange">
                  已停用
                </span>
              ) : null}
            </div>
            <p className="truncate font-mono text-meta text-ink-3">{modelSummary}</p>
          </div>
          <button
            type="button"
            onClick={onClose}
            disabled={busy}
            aria-label="关闭弹窗"
            className="grid size-8 shrink-0 place-items-center rounded-control text-ink-2 hover:bg-hover hover:text-ink"
          >
            <Xmark className="size-4" aria-hidden />
          </button>
        </header>

        {/* ── Tabs ── */}
        <div
          role="tablist"
          aria-label="智能体配置分组"
          className="flex shrink-0 gap-1 overflow-x-auto border-b border-line-soft bg-page px-5 py-2"
        >
          {TAB_ITEMS.map((item) => (
            <button
              key={item.id}
              type="button"
              role="tab"
              aria-selected={tab === item.id}
              onClick={() => setTab(item.id)}
              className={cn(
                'shrink-0 rounded-chip px-3 py-1 text-meta font-medium transition-colors',
                tab === item.id
                  ? 'bg-surface text-ink shadow-hairline'
                  : 'text-ink-2 hover:bg-hover hover:text-ink',
              )}
            >
              {item.label}
            </button>
          ))}
        </div>

        {/* ── Body ── */}
        <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">
          {error ? (
            <p role="alert" className="mb-3 rounded-control bg-red-tint px-3 py-2 text-meta text-red">
              {error}
            </p>
          ) : null}

          {tab === 'identity' ? (
            <div className="flex flex-col gap-4">
              {!isEdit && templates.length > 0 ? (
                <div className="flex flex-col gap-2">
                  <span className="text-meta font-medium text-ink-2">从模板快速填充</span>
                  <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                    {templates.map((tpl) => (
                      <button
                        key={tpl.id}
                        type="button"
                        onClick={() => applyAgentTemplate(tpl)}
                        className="flex flex-col items-start gap-1 rounded-control border border-line bg-page px-3 py-2 text-left transition-colors hover:border-accent-ring hover:bg-accent-tint"
                      >
                        <span className="text-ui font-medium text-ink">{tpl.name}</span>
                        <span className="text-meta text-ink-3">
                          {ROLE_OPTIONS.find((r) => r.value === tpl.role_kind)?.label ?? tpl.role_kind}
                        </span>
                      </button>
                    ))}
                  </div>
                </div>
              ) : null}

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <label className="flex flex-col gap-1">
                  <span className="text-meta font-medium text-ink-2">名称</span>
                  <input
                    autoFocus
                    aria-label="智能体名称"
                    placeholder="例如：连续性审校员 / 沈砚"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    className="h-9 rounded-control border border-line bg-field px-3 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
                  />
                </label>

                <label className="flex flex-col gap-1">
                  <span className="text-meta font-medium text-ink-2">对话风格</span>
                  <select
                    aria-label="对话风格"
                    value={responseStyle}
                    onChange={(e) => setResponseStyle(e.target.value as AgentResponseStyle)}
                    className="h-9 rounded-control border border-line bg-field px-2 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
                  >
                    {STYLE_OPTIONS.map((opt) => (
                      <option key={opt.value} value={opt.value}>{opt.label}</option>
                    ))}
                  </select>
                </label>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <span className="text-meta font-medium text-ink-2">头像颜色</span>
                {COLOR_OPTIONS.map((opt) => (
                  <button
                    key={opt.value}
                    type="button"
                    onClick={() => setAvatarColor(opt.value)}
                    className={cn(
                      'flex items-center gap-1 rounded-full border px-2 py-1 text-meta transition-colors',
                      avatarColor === opt.value
                        ? 'border-accent-ring bg-accent-tint font-medium text-accent-ink'
                        : 'border-line bg-page text-ink-2 hover:bg-hover',
                    )}
                  >
                    <span aria-hidden className={cn('size-3 rounded-full', opt.swatch)} />
                    {opt.label}
                  </button>
                ))}
              </div>

              <div className="flex flex-col gap-2">
                <span className="text-meta font-medium text-ink-2">角色类型</span>
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  {ROLE_OPTIONS.map((opt) => (
                    <button
                      key={opt.value}
                      type="button"
                      onClick={() => {
                        setRoleKind(opt.value);
                        if (opt.value === 'character') {
                          setContextPolicy((prev) => ({ ...prev, perspective: 'pov' }));
                        }
                      }}
                      className={cn(
                        'flex flex-col rounded-control border px-3 py-2 text-left transition-colors',
                        roleKind === opt.value
                          ? 'border-accent-ring bg-accent-tint'
                          : 'border-line bg-page hover:bg-hover',
                      )}
                    >
                      <span className="text-ui font-medium text-ink">{opt.label}</span>
                      <span className="text-meta text-ink-3">{opt.hint}</span>
                    </button>
                  ))}
                </div>
              </div>

              {roleKind === 'character' ? (
                <label className="flex flex-col gap-1">
                  <span className="text-meta font-medium text-ink-2">指定视角人物（仅参考人物已知的信息）</span>
                  {entities.length > 0 ? (
                    <select
                      aria-label="指定视角人物"
                      value={entityId}
                      onChange={(e) => {
                        const id = e.target.value;
                        setEntityId(id);
                        if (!name.trim() && id) {
                          const found = entities.find((item) => item.id === id);
                          if (found) setName(found.name);
                        }
                      }}
                      className="h-9 rounded-control border border-line bg-field px-2 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
                    >
                      <option value="">不指定人物</option>
                      {entities.map((ent) => (
                        <option key={ent.id} value={ent.id}>
                          {ent.name}（{ent.id}）
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      aria-label="人物资料编号"
                      placeholder="例如：ent_shen"
                      value={entityId}
                      onChange={(e) => setEntityId(e.target.value)}
                      className="h-9 rounded-control border border-line bg-field px-3 font-mono text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
                    />
                  )}
                </label>
              ) : null}

              {/* ── Dual Form + Markdown SOUL.md ── */}
              <div className="flex flex-col gap-2 rounded-card border border-line bg-page p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-ui font-medium text-ink">人设与写作指令</span>
                  <div className="inline-flex items-center gap-1 rounded-control border border-line-soft bg-inset p-1">
                    <button
                      type="button"
                      onClick={() => setSoulMode('form')}
                      className={cn(
                        'rounded-chip px-2 py-1 text-meta font-medium',
                        soulMode === 'form' ? 'bg-surface text-ink shadow-hairline' : 'text-ink-3 hover:text-ink',
                      )}
                    >
                      分项填写
                    </button>
                    <button
                      type="button"
                      onClick={() => setSoulMode('markdown')}
                      className={cn(
                        'rounded-chip px-2 py-1 text-meta font-medium',
                        soulMode === 'markdown' ? 'bg-surface text-ink shadow-hairline' : 'text-ink-3 hover:text-ink',
                      )}
                    >
                      Markdown 源码
                    </button>
                  </div>
                </div>

                {soulTemplates.length > 0 ? (
                  <div className="flex flex-wrap items-center gap-1">
                    <span className="text-meta text-ink-3">角色模板：</span>
                    {soulTemplates.map((tpl) => (
                      <button
                        key={tpl.id}
                        type="button"
                        onClick={() => applySoulTemplate(tpl)}
                        className="rounded-chip border border-line bg-surface px-2 py-1 text-meta text-ink-2 hover:border-accent-ring hover:bg-accent-tint hover:text-accent-ink"
                      >
                        {tpl.label}
                      </button>
                    ))}
                  </div>
                ) : null}

                {soulMode === 'form' ? (
                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                    {SOUL_FIELD_META.map((meta) => (
                      <label
                        key={meta.key}
                        className={cn(
                          'flex flex-col gap-1',
                          (meta.key === 'constraints' || meta.key === 'examples') && 'sm:col-span-2',
                        )}
                      >
                        <span className="text-meta text-ink-2">{meta.label}</span>
                        <textarea
                          aria-label={meta.label}
                          rows={meta.rows}
                          value={soulSections[meta.key] ?? ''}
                          onChange={(e) => updateSoulField(meta.key, e.target.value)}
                          placeholder={meta.placeholder}
                          className="resize-y rounded-control border border-line bg-field px-3 py-2 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
                        />
                      </label>
                    ))}
                  </div>
                ) : (
                  <textarea
                    aria-label="人设与职责指令"
                    rows={7}
                    value={soulMarkdown}
                    onChange={(e) => updateSoulRaw(e.target.value)}
                    placeholder={'## 职责目标\n说明这个智能体的职责…\n\n## 硬性禁忌\n列出边界与禁区…'}
                    className="resize-y rounded-control border border-line bg-field px-3 py-2 font-mono text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
                  />
                )}
              </div>
            </div>
          ) : tab === 'model' ? (
            <div className="flex flex-col gap-4">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <label className="flex flex-col gap-1">
                  <span className="text-meta font-medium text-ink-2">模型服务</span>
                  <select
                    aria-label="选择模型服务"
                    value={providerRoute}
                    onChange={(e) => {
                      const next = e.target.value;
                      setProviderRoute(next);
                      setCatalogModels([]);
                      const found = providers.find((p) => p.id === next);
                      if (found && !model.trim()) setModel(found.default_model);
                      if (next) void loadModels(next);
                    }}
                    className="h-9 rounded-control border border-line bg-field px-2 text-ui text-ink"
                  >
                    <option value="">沿用全局默认（{defaultModelLabel}）</option>
                    {providers.map((p) => (
                      <option key={p.id} value={p.id}>{p.label}</option>
                    ))}
                  </select>
                </label>

                <label className="flex flex-col gap-1">
                  <span className="text-meta font-medium text-ink-2">模型名称（留空沿用默认）</span>
                  <div className="flex gap-1">
                    <input
                      aria-label="模型覆写"
                      list="dialog-model-catalog"
                      placeholder="留空沿用默认模型"
                      value={model}
                      onChange={(e) => setModel(e.target.value)}
                      className="h-9 min-w-0 flex-1 rounded-control border border-line bg-field px-3 font-mono text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
                    />
                    <datalist id="dialog-model-catalog">
                      {catalogModels.map((m) => <option key={m} value={m} />)}
                    </datalist>
                    {providerRoute ? (
                      <Button
                        size="sm"
                        variant="quiet"
                        disabled={catalogBusy}
                        aria-label="刷新模型列表"
                        onClick={() => void loadModels()}
                      >
                        <Refresh className={cn('size-4', catalogBusy && 'animate-spin')} aria-hidden />
                      </Button>
                    ) : null}
                  </div>
                </label>
              </div>

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                <label className="flex flex-col gap-1">
                  <span className="text-meta text-ink-2">推理强度 / 思考模式</span>
                  <select
                    aria-label="推理强度"
                    value={reasoningEffort}
                    onChange={(e) => setReasoningEffort(e.target.value)}
                    className="h-9 rounded-control border border-line bg-field px-2 text-ui text-ink"
                  >
                    {REASONING_OPTIONS.map((opt) => (
                      <option key={opt.value} value={opt.value}>{opt.label}</option>
                    ))}
                  </select>
                </label>
                <label className="flex flex-col gap-1">
                  <span className="text-meta text-ink-2">
                    Temperature {reasoningEnabled ? '（思考开启忽略）' : ''}
                  </span>
                  <input
                    type="number"
                    step="0.1"
                    min={0}
                    max={2}
                    disabled={reasoningEnabled}
                    placeholder="默认"
                    value={temperature}
                    onChange={(e) => setTemperature(e.target.value)}
                    className="h-9 rounded-control border border-line bg-field px-3 font-mono text-ui text-ink disabled:opacity-50"
                  />
                </label>
                <label className="flex flex-col gap-1">
                  <span className="text-meta text-ink-2">
                    Top-p {reasoningEnabled ? '（思考开启忽略）' : ''}
                  </span>
                  <input
                    type="number"
                    step="0.05"
                    min={0.05}
                    max={1}
                    disabled={reasoningEnabled}
                    placeholder="默认"
                    value={topP}
                    onChange={(e) => setTopP(e.target.value)}
                    className="h-9 rounded-control border border-line bg-field px-3 font-mono text-ui text-ink disabled:opacity-50"
                  />
                </label>
                <label className="flex flex-col gap-1">
                  <span className="text-meta text-ink-2">模型可读长度（Token）</span>
                  <input
                    type="number"
                    min={1024}
                    max={2000000}
                    placeholder="自动读取"
                    value={contextWindowOverride}
                    onChange={(e) => setContextWindowOverride(e.target.value)}
                    className="h-9 rounded-control border border-line bg-field px-3 font-mono text-ui text-ink"
                  />
                </label>
                <label className="flex flex-col gap-1">
                  <span className="text-meta text-ink-2">请求超时（秒）</span>
                  <input
                    type="number"
                    min={5}
                    max={120}
                    placeholder="默认 30"
                    value={timeoutSeconds}
                    onChange={(e) => setTimeoutSeconds(e.target.value)}
                    className="h-9 rounded-control border border-line bg-field px-3 font-mono text-ui text-ink"
                  />
                </label>
                <label className="flex flex-col gap-1">
                  <span className="text-meta text-ink-2">连接暂时失败时的重试次数</span>
                  <input
                    type="number"
                    min={0}
                    max={3}
                    value={maxRetries}
                    onChange={(e) => setMaxRetries(e.target.value)}
                    className="h-9 rounded-control border border-line bg-field px-3 font-mono text-ui text-ink"
                  />
                </label>
              </div>

              <div className="rounded-card border border-line bg-page p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-ui font-medium text-ink">模型不可用时</span>
                  <div className="inline-flex items-center gap-1 rounded-control border border-line-soft bg-inset p-1">
                    <button
                      type="button"
                      onClick={() => setFallbackPolicy('strict')}
                      className={cn(
                        'rounded-chip px-2 py-1 text-meta font-medium',
                        fallbackPolicy === 'strict' ? 'bg-surface text-ink shadow-hairline' : 'text-ink-3 hover:text-ink',
                      )}
                    >
                      停止并提醒我，不切换模型
                    </button>
                    <button
                      type="button"
                      onClick={() => setFallbackPolicy('chain')}
                      className={cn(
                        'rounded-chip px-2 py-1 text-meta font-medium',
                        fallbackPolicy === 'chain' ? 'bg-surface text-ink shadow-hairline' : 'text-ink-3 hover:text-ink',
                      )}
                    >
                      备用模型顺序
                    </button>
                  </div>
                </div>
                {fallbackPolicy === 'chain' ? (
                  <div className="mt-3 flex flex-col gap-2">
                    {fallbackModels.map((fb, idx) => (
                      <div key={`${fb.provider}-${idx}`} className="flex flex-wrap items-center gap-2">
                        <select
                          aria-label={`备选模型服务 ${idx + 1}`}
                          value={fb.provider}
                          onChange={(e) => {
                            const pid = e.target.value;
                            const found = providers.find((p) => p.id === pid);
                            setFallbackModels((prev) =>
                              prev.map((row, i) => (i === idx ? { provider: pid, model: found?.default_model || row.model } : row)),
                            );
                          }}
                          className="h-8 rounded-control border border-line bg-field px-2 text-meta text-ink"
                        >
                          {providers.map((p) => <option key={p.id} value={p.id}>{p.label}</option>)}
                        </select>
                        <input
                          aria-label={`备选模型 ${idx + 1}`}
                          value={fb.model}
                          onChange={(e) =>
                            setFallbackModels((prev) => prev.map((row, i) => (i === idx ? { ...row, model: e.target.value } : row)))
                          }
                          className="h-8 min-w-0 flex-1 rounded-control border border-line bg-field px-2 font-mono text-meta text-ink"
                        />
                        <Button size="xs" variant="quiet" onClick={() => setFallbackModels((prev) => prev.filter((_, i) => i !== idx))}>
                          移除
                        </Button>
                      </div>
                    ))}
                    {fallbackModels.length < 2 && providers.length > 0 ? (
                      <Button size="xs" variant="quiet" className="self-start" onClick={addFallbackSlot}>
                        <Plus className="size-3" aria-hidden />
                        添加备选模型
                      </Button>
                    ) : null}
                  </div>
                ) : (
                  <p className="mt-2 text-meta text-ink-3">所选服务不可用时会停止并提醒你，消息不会转发给其他服务。</p>
                )}
              </div>
            </div>
          ) : tab === 'capabilities' ? (
            <div className="flex flex-col gap-4">
              <div className="flex flex-col gap-2">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-ui font-medium text-ink">允许使用的动作（只读/协作）</span>
                  <div className="flex gap-1">
                    <Button size="xs" variant="quiet" onClick={() => setAllowedTools(toolOptions.map((t) => t.id))}>全选</Button>
                    <Button size="xs" variant="quiet" onClick={() => setAllowedTools([])}>清空</Button>
                  </div>
                </div>
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  {toolOptions.map((tool) => {
                    const checked = allowedTools.includes(tool.id);
                    return (
                      <label key={tool.id} className="flex cursor-pointer items-start gap-2 rounded-control border border-line bg-page px-3 py-2">
                        <input
                          type="checkbox"
                          className="mt-1"
                          checked={checked}
                          onChange={() =>
                            setAllowedTools((prev) =>
                              checked ? prev.filter((id) => id !== tool.id) : [...prev, tool.id],
                            )
                          }
                        />
                        <span className="min-w-0 flex-1">
                          <span className="block text-ui font-medium text-ink">{tool.label}</span>
                          <span className="block text-meta text-ink-3">{tool.description}</span>
                        </span>
                      </label>
                    );
                  })}
                </div>
              </div>

              <div className="flex flex-col gap-2 border-t border-line-soft pt-3">
                <span className="text-ui font-medium text-ink">授权模式</span>
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  {approvalOptions.map((opt) => (
                    <button
                      key={opt.id}
                      type="button"
                      onClick={() => setApprovalMode(opt.id)}
                      className={cn(
                        'flex flex-col rounded-control border px-3 py-2 text-left transition-colors',
                        approvalMode === opt.id
                          ? 'border-accent-ring bg-accent-tint'
                          : 'border-line bg-page hover:bg-hover',
                      )}
                    >
                      <span className="text-ui font-medium text-ink">{opt.label}</span>
                      <span className="text-meta text-ink-3">{opt.description}</span>
                    </button>
                  ))}
                </div>
              </div>

              <div className="flex flex-col gap-2 border-t border-line-soft pt-3">
                <span className="text-ui font-medium text-ink">回复检查（可多选）</span>
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  {verifierOptions.map((v) => {
                    const checked = verifierIds.includes(v.id);
                    return (
                      <label key={v.id} className="flex cursor-pointer items-start gap-2 rounded-control border border-line bg-page px-3 py-2">
                        <input
                          type="checkbox"
                          className="mt-1"
                          checked={checked}
                          onChange={() =>
                            setVerifierIds((prev) =>
                              checked ? prev.filter((id) => id !== v.id) : [...prev, v.id],
                            )
                          }
                        />
                        <span className="min-w-0 flex-1">
                          <span className="block text-ui font-medium text-ink">{v.label}</span>
                          <span className="block text-meta text-ink-3">{v.description}</span>
                        </span>
                      </label>
                    );
                  })}
                </div>
              </div>

              <label className="flex cursor-pointer items-center justify-between gap-3 rounded-control border border-line bg-page px-3 py-2">
                <span>
                  <span className="block text-ui font-medium text-ink">创建后立即启用</span>
                  <span className="block text-meta text-ink-3">停用后不出现在新建群聊候选列表，但保留配置。</span>
                </span>
                <input
                  type="checkbox"
                  checked={enabled}
                  onChange={(e) => setEnabled(e.target.checked)}
                />
              </label>
            </div>
          ) : tab === 'context' ? (
            <div className="flex flex-col gap-4">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <label className="flex flex-col gap-1">
                  <span className="text-meta font-medium text-ink-2">默认视角</span>
                  <select
                    aria-label="默认视角"
                    value={contextPolicy.perspective}
                    onChange={(e) =>
                      setContextPolicy((prev) => ({
                        ...prev,
                        perspective: e.target.value as AgentContextPolicy['perspective'],
                      }))
                    }
                    className="h-9 rounded-control border border-line bg-field px-2 text-ui text-ink"
                  >
                    <option value="author">全书作者视角</option>
                    <option value="chapter_bounded">截至当前章节进度</option>
                    <option value="pov">只看视角人物知道的事</option>
                  </select>
                </label>
                <label className="flex flex-col gap-1">
                  <span className="text-meta font-medium text-ink-2">如何保存记忆</span>
                  <select
                    aria-label="如何保存记忆"
                    value={contextPolicy.memory_write_mode}
                    onChange={(e) =>
                      setContextPolicy((prev) => ({
                        ...prev,
                        memory_write_mode: e.target.value as AgentContextPolicy['memory_write_mode'],
                      }))
                    }
                    className="h-9 rounded-control border border-line bg-field px-2 text-ui text-ink"
                  >
                    <option value="read_only">仅读取</option>
                    <option value="ask">提案待确认</option>
                    <option value="auto">自动保存记忆</option>
                  </select>
                </label>
                <label className="flex flex-col gap-1">
                  <span className="text-meta font-medium text-ink-2">参考最近几条消息（4–80）</span>
                  <input
                    type="number"
                    min={4}
                    max={80}
                    value={contextPolicy.history_window ?? 24}
                    onChange={(e) =>
                      setContextPolicy((prev) => ({
                        ...prev,
                        history_window: Math.max(4, Math.min(80, Number(e.target.value) || 24)),
                      }))
                    }
                    className="h-9 rounded-control border border-line bg-field px-3 font-mono text-ui text-ink"
                  />
                </label>
                <label className="flex flex-col gap-1">
                  <span className="text-meta font-medium text-ink-2">最多参考几条长期记忆（0–100）</span>
                  <input
                    type="number"
                    min={0}
                    max={100}
                    value={contextPolicy.memory_inject_limit ?? 30}
                    onChange={(e) =>
                      setContextPolicy((prev) => ({
                        ...prev,
                        memory_inject_limit: Math.max(0, Math.min(100, Number(e.target.value) || 0)),
                      }))
                    }
                    className="h-9 rounded-control border border-line bg-field px-3 font-mono text-ui text-ink"
                  />
                </label>
              </div>

              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                {([
                  ['inject_blueprint', '参考蓝图目标'],
                  ['inject_world_rules', '参考世界观规则'],
                  ['inject_style_card', '遵循文风卡要求'],
                  ['inject_resources', '参考角色资源账本'],
                  ['inject_private_skills_body', '群聊时使用专属技能全文'],
                ] as const).map(([key, label]) => (
                  <label key={key} className="flex cursor-pointer items-center gap-2 rounded-control border border-line bg-page px-3 py-2 text-ui text-ink">
                    <input
                      type="checkbox"
                      checked={Boolean(contextPolicy[key])}
                      onChange={(e) => setContextPolicy((prev) => ({ ...prev, [key]: e.target.checked }))}
                    />
                    {label}
                  </label>
                ))}
              </div>

              <div className="grid grid-cols-1 gap-3 border-t border-line-soft pt-3 sm:grid-cols-2">
                <label className="flex flex-col gap-1">
                  <span className="text-meta font-medium text-ink-2">何时在群聊中发言</span>
                  <select
                    aria-label="何时在群聊中发言"
                    value={groupPolicy.participation_mode}
                    onChange={(e) =>
                      setGroupPolicy((prev) => ({
                        ...prev,
                        participation_mode: e.target.value as 'free' | 'mention_only',
                      }))
                    }
                    className="h-9 rounded-control border border-line bg-field px-2 text-ui text-ink"
                  >
                    <option value="free">自由参与讨论</option>
                    <option value="mention_only">仅在被 @ 时优先回应</option>
                  </select>
                </label>
                <label className="flex flex-col gap-1">
                  <span className="text-meta font-medium text-ink-2">发言积极性</span>
                  <select
                    aria-label="发言积极性"
                    value={groupPolicy.skip_bias}
                    onChange={(e) =>
                      setGroupPolicy((prev) => ({
                        ...prev,
                        skip_bias: e.target.value as 'balanced' | 'selective' | 'active',
                      }))
                    }
                    className="h-9 rounded-control border border-line bg-field px-2 text-ui text-ink"
                  >
                    <option value="balanced">均衡（有新观点时发言）</option>
                    <option value="selective">克制（仅关键漏洞打断）</option>
                    <option value="active">积极（主动补充推动）</option>
                  </select>
                </label>
              </div>
            </div>
          ) : (
            <div className="flex flex-col gap-4">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <label className="flex flex-col gap-1">
                  <span className="text-meta font-medium text-ink-2">单场请求上限（1–128）</span>
                  <input
                    aria-label="单场请求上限"
                    type="number"
                    min={1}
                    max={128}
                    value={maxRequests}
                    onChange={(e) => setMaxRequests(Math.max(1, Math.min(128, Number(e.target.value) || 32)))}
                    className="h-9 rounded-control border border-line bg-field px-3 font-mono text-ui text-ink"
                  />
                </label>
                <label className="flex flex-col gap-1">
                  <span className="text-meta font-medium text-ink-2">单轮最大输出 Tokens（64–32768）</span>
                  <input
                    aria-label="单轮最大输出 Tokens"
                    type="number"
                    min={64}
                    max={32768}
                    placeholder="不限"
                    value={maxOutputTokens}
                    onChange={(e) => setMaxOutputTokens(e.target.value)}
                    className="h-9 rounded-control border border-line bg-field px-3 font-mono text-ui text-ink"
                  />
                </label>
                <label className="flex flex-col gap-1">
                  <span className="text-meta font-medium text-ink-2">连续发言上限（轮）（1–16）</span>
                  <input
                    aria-label="连续发言上限（轮）"
                    type="number"
                    min={1}
                    max={16}
                    value={maxConsecutiveTurns}
                    onChange={(e) => setMaxConsecutiveTurns(Math.max(1, Math.min(16, Number(e.target.value) || 3)))}
                    className="h-9 rounded-control border border-line bg-field px-3 font-mono text-ui text-ink"
                  />
                </label>
                <label className="flex flex-col gap-1">
                  <span className="text-meta font-medium text-ink-2">单次运行超时（5–600 秒）</span>
                  <input
                    aria-label="单次运行超时"
                    type="number"
                    min={5}
                    max={600}
                    placeholder="默认"
                    value={runDeadlineSeconds}
                    onChange={(e) => setRunDeadlineSeconds(e.target.value)}
                    className="h-9 rounded-control border border-line bg-field px-3 font-mono text-ui text-ink"
                  />
                </label>
              </div>

              <div className="rounded-card border border-line bg-page p-3 text-meta text-ink-2">
                <div className="mb-2 font-semibold text-ink">当前配置摘要</div>
                <dl className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                  <div><dt className="text-ink-3">角色</dt><dd className="font-medium text-ink">{activeRoleLabel}</dd></div>
                  <div><dt className="text-ink-3">模型</dt><dd className="truncate font-mono text-ink">{modelSummary}</dd></div>
                  <div><dt className="text-ink-3">备用模型</dt><dd className="text-ink">{fallbackPolicy === 'chain' ? `共 ${fallbackModels.length} 项` : '停止并提醒我'}</dd></div>
                  <div><dt className="text-ink-3">视角</dt><dd className="text-ink">{contextPolicy.perspective === 'pov' ? '人物视角' : contextPolicy.perspective === 'chapter_bounded' ? '按章节截断' : '全书作者'}</dd></div>
                  <div><dt className="text-ink-3">动作权限</dt><dd className="font-mono text-ink">{allowedTools.length} 项</dd></div>
                  <div><dt className="text-ink-3">回复检查</dt><dd className="font-mono text-ink">{verifierIds.length} 项</dd></div>
                  <div><dt className="text-ink-3">参考的消息条数</dt><dd className="font-mono text-ink">{contextPolicy.history_window ?? 24} 条</dd></div>
                  <div><dt className="text-ink-3">预算</dt><dd className="font-mono text-ink">{maxRequests} 次 · {maxConsecutiveTurns} 轮</dd></div>
                </dl>
              </div>
            </div>
          )}
        </div>

        {/* ── Footer ── */}
        <footer className="flex shrink-0 flex-wrap items-center gap-2 border-t border-line-soft px-5 py-3">
          {isEdit ? (
            confirmDelete ? (
              <div className="flex items-center gap-2">
                <Button size="sm" variant="danger" disabled={busy} onClick={() => void handleDelete()}>
                  确认删除
                </Button>
                <Button size="sm" variant="quiet" disabled={busy} onClick={() => setConfirmDelete(false)}>
                  取消
                </Button>
              </div>
            ) : (
              <Button
                size="sm"
                variant="quiet"
                disabled={busy}
                className="text-red hover:bg-red-tint"
                onClick={() => setConfirmDelete(true)}
              >
                <Trash className="size-4" aria-hidden />
                删除
              </Button>
            )
          ) : (
            <span className="text-meta text-ink-3">
              已选：{allowedTools.length} 个动作 · {verifierIds.length} 项回复检查 · 最近 {contextPolicy.history_window ?? 24} 条
            </span>
          )}
          <div className="ml-auto flex items-center gap-2">
            <Button size="sm" variant="quiet" disabled={busy} onClick={onClose}>
              取消
            </Button>
            <Button size="sm" variant="accent" disabled={busy} onClick={() => void handleSave()}>
              {busy ? '保存中…' : isEdit ? '保存修改' : '创建智能体'}
            </Button>
          </div>
        </footer>
      </div>
    </div>
  );
}
