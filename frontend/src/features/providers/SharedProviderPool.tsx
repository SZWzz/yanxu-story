import { authorErrorDetail } from '../../lib/authorLabels';
import { useCallback, useEffect, useId, useRef, useState } from 'react';
import { Refresh } from 'iconoir-react';

import { Button } from '../../components/ui/Button';
import { cn } from '../../lib/utils';
import {
  SIMULATIONS_CHANGED_EVENT,
  clearProviderPoolKey,
  fetchProviderPoolModels,
  fetchProvidersPool,
  notifySimulationsChanged,
  testProviderPoolEntry,
  updateProviderPoolEntry,
  type ProviderPoolItem,
} from '../../services/simulations';
import { TEST_LABEL, useSettingsStore } from '../../state/settings';
import { SettingsDetails } from '../settings/SettingsDetails';

export interface SharedProviderPoolProps {
  projectId: string;
  /** Controlled provider list (used by AgentsWorkspace). When omitted, fetches its own list. */
  providers?: ProviderPoolItem[];
  onProvidersUpdated?: (items: ProviderPoolItem[]) => void;
  onNotice?: (text: string) => void;
  /** Allows Settings › 模型服务 to promote any configured provider to the global default. */
  allowSetGlobalDefault?: boolean;
  onDirtyChange?: (dirty: boolean) => void;
  discardToken?: number;
  onOpenAgents?: () => void;
}

/**
 * Unified Shared Provider Credential Pool view used by BOTH `设置 › 模型服务`
 * and `智能体 › 模型服务凭据池`. Never exposes stored API keys and never shows a
 * conflicting offline form beneath configured pool rows.
 */
export function SharedProviderPool({
  projectId,
  providers: controlledProviders,
  onProvidersUpdated,
  onNotice,
  allowSetGlobalDefault = true,
  onDirtyChange,
  discardToken,
  onOpenAgents,
}: SharedProviderPoolProps) {
  const [internalProviders, setInternalProviders] = useState<ProviderPoolItem[]>([]);
  const [loading, setLoading] = useState(!controlledProviders);
  const [loadFailed, setLoadFailed] = useState(false);
  const loadGeneration = useRef(0);
  const providers = controlledProviders ?? internalProviders;

  const [selectedId, setSelectedId] = useState<string>('');
  const [apiKey, setApiKey] = useState('');
  const [setAsDefault, setSetAsDefault] = useState(false);
  const [models, setModels] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [localNotice, setLocalNotice] = useState<string | null>(null);
  const [testVerdict, setTestVerdict] = useState<{
    kind: 'testing' | 'connected' | 'failed';
    message: string;
    detail?: string;
  } | null>(null);
  const [catalogOpen, setCatalogOpen] = useState<boolean | null>(null);
  const [filter, setFilter] = useState('');
  const [pendingSwitch, setPendingSwitch] = useState<ProviderPoolItem | null>(null);
  const catalogId = useId();
  const editHeading = useRef<HTMLHeadingElement>(null);
  const connectionGeneration = useRef(0);
  const globalSettings = useSettingsStore((state) => state.settings);
  const loadGlobalSettings = useSettingsStore((state) => state.load);

  const reportNotice = useCallback((text: string) => {
    setLocalNotice(text);
    onNotice?.(text);
  }, [onNotice]);

  const loadPool = useCallback(async () => {
    const generation = ++loadGeneration.current;
    const res = await fetchProvidersPool(projectId);
    if (loadGeneration.current !== generation) return;
    setLoadFailed(res.kind !== 'ok');
    if (res.kind === 'ok') {
      setInternalProviders(res.value.providers);
      onProvidersUpdated?.(res.value.providers);
    }
    setLoading(false);
  }, [projectId, onProvidersUpdated]);

  useEffect(() => {
    if (controlledProviders) {
      setLoading(false);
      setLoadFailed(false);
      return;
    }
    setLoading(true);
    void loadPool();
    return () => { loadGeneration.current += 1; };
  }, [controlledProviders, loadPool]);

  useEffect(() => {
    if (controlledProviders) return;
    const onChanged = () => { void loadPool(); };
    window.addEventListener(SIMULATIONS_CHANGED_EVENT, onChanged);
    return () => window.removeEventListener(SIMULATIONS_CHANGED_EVENT, onChanged);
  }, [controlledProviders, loadPool]);

  const active = providers.find((p) => p.id === selectedId)
    ?? providers.find((p) => p.is_global_default || p.is_project_default)
    ?? providers.find((p) => p.configured || p.has_api_key || p.id === 'local-openai')
    ?? providers[0]
    ?? null;

  const isGlobalDefault = (item: ProviderPoolItem) => Boolean(item.is_global_default || item.is_project_default);
  const hasGlobalDefault = providers.some(isGlobalDefault);

  useEffect(() => {
    if (!controlledProviders) {
      void loadGlobalSettings(projectId);
    }
  }, [controlledProviders, loadGlobalSettings, projectId]);

  // Store only edits. A refreshed pool can change the saved defaults without
  // replacing a field the author is typing into.
  const activeId = active?.id;
  const isDefault = active !== null && isGlobalDefault(active);
  const saved = {
    baseUrl: active?.base_url ?? '',
    defaultModel: active?.default_model ?? '',
    timeoutSec: String(active?.timeout_seconds ?? 120),
    reasoningEffort: active?.reasoning_effort || (isDefault && globalSettings?.reasoningEffort) || 'none',
    contextWindowOverride: active?.context_window && active.context_window > 0
      && (!active.context_window_source || active.context_window_source === 'manual')
      ? String(active.context_window)
      : isDefault && globalSettings?.provider === active?.id
        && globalSettings?.contextWindowSource === 'manual' && globalSettings.contextWindow !== null
        ? String(globalSettings.contextWindow)
        : '',
  };
  const [edits, setEdits] = useState<Partial<typeof saved>>({});
  const { baseUrl, defaultModel, timeoutSec, reasoningEffort, contextWindowOverride } = { ...saved, ...edits };
  const edit = (field: keyof typeof saved, value: string) => {
    setEdits((current) => {
      const next = { ...current };
      if (value === saved[field]) delete next[field];
      else next[field] = value;
      return next;
    });
  };

  useEffect(() => {
    if (activeId) setSelectedId(activeId);
    setPendingSwitch(null);
    setEdits({});
    setApiKey('');
    setSetAsDefault(false);
    setLocalNotice(null);
  }, [activeId, projectId, discardToken]);

  useEffect(() => {
    setModels([]);
  }, [activeId, projectId, discardToken, baseUrl, apiKey]);

  useEffect(() => {
    connectionGeneration.current += 1;
    setTestVerdict(null);
  }, [activeId, projectId, discardToken, baseUrl, apiKey, defaultModel, active?.has_api_key]);

  const dirty = active !== null && (
    apiKey.trim() !== ''
    || (allowSetGlobalDefault && !isDefault && hasGlobalDefault && setAsDefault)
    || (Object.keys(edits) as (keyof typeof saved)[]).some((field) => edits[field] !== saved[field])
  );

  useEffect(() => {
    onDirtyChange?.(dirty);
  }, [dirty, onDirtyChange]);

  const finishProviderSave = (allChangesSaved: boolean) => {
    setApiKey((current) => current === apiKey ? '' : current);
    if (!allChangesSaved) return;
    setEdits((current) => current === edits ? {} : current);
    setSetAsDefault((current) => current === setAsDefault ? false : current);
  };

  const applyUpdated = (items: ProviderPoolItem[]) => {
    if (!controlledProviders) setInternalProviders(items);
    onProvidersUpdated?.(items);
    notifySimulationsChanged();
  };

  const selectProvider = (item: ProviderPoolItem, discard = false) => {
    if (busy) return;
    if (activeId !== item.id && dirty && !discard) {
      setPendingSwitch(item);
      return;
    }
    setPendingSwitch(null);
    setSelectedId(item.id);
    setFilter('');
    setCatalogOpen(false);
    editHeading.current?.focus();
  };
  const windowValue = contextWindowOverride.trim() ? Number(contextWindowOverride) : null;
  const nextTimeout = Number(timeoutSec);
  const validationError = windowValue !== null && (!Number.isSafeInteger(windowValue) || windowValue < 1024)
    ? '上下文长度需为至少 1024 的整数，留空可恢复模型默认值。'
    : !Number.isFinite(nextTimeout) || nextTimeout < 5 || nextTimeout > 300
      ? '最长等待时间需在 5 到 300 秒之间。'
      : edits.baseUrl !== undefined && !baseUrl.trim() ? '请填写服务地址。'
      : edits.defaultModel !== undefined && !defaultModel.trim() ? '请填写默认模型。' : '';

  const handleSave = async (makeDefault = false) => {
    if (!active || busy || validationError) return;
    setBusy(true);
    setTestVerdict(null);
    const shouldPromoteDefault = allowSetGlobalDefault && !active.disabled
      && (makeDefault || !hasGlobalDefault || setAsDefault || isGlobalDefault(active));
    const res = await updateProviderPoolEntry(projectId, active.id, {
      ...(apiKey.trim() ? { api_key: apiKey.trim() } : {}),
      ...(baseUrl.trim() ? { base_url: baseUrl.trim() } : {}),
      ...(defaultModel.trim() ? { default_model: defaultModel.trim() } : {}),
      ...(reasoningEffort ? { reasoning_effort: reasoningEffort } : {}),
      timeout_seconds: nextTimeout,
      ...(edits.contextWindowOverride !== undefined ? { context_window: windowValue } : {}),
    });
    if (res.kind !== 'ok') {
      setBusy(false);
      reportNotice(`保存失败：${authorErrorDetail(res.detail)}`);
      return;
    }
    if (shouldPromoteDefault) {
      const outcome = await useSettingsStore.getState().save({
        provider: active.id,
        ...(baseUrl.trim() ? { baseUrl: baseUrl.trim() } : {}),
        ...(defaultModel.trim() ? { model: defaultModel.trim() } : {}),
        ...(apiKey.trim() ? { apiKey: apiKey.trim() } : {}),
        ...(reasoningEffort ? { reasoningEffort } : {}),
        timeoutSeconds: nextTimeout,
        ...(edits.contextWindowOverride !== undefined || windowValue !== null ? { contextWindow: windowValue } : {}),
      });
      setBusy(false);
      finishProviderSave(outcome === 'ok');
      applyUpdated(res.value.providers);
      if (outcome === 'ok') {
        reportNotice(
          !hasGlobalDefault
            ? `已保存「${active.label}」并自动设为默认模型服务。`
            : `已保存「${active.label}」并设为默认模型服务。`,
        );
      } else {
        const detail = useSettingsStore.getState().notice || useSettingsStore.getState().detail || '无法更改默认模型。';
        reportNotice(`已保存服务设置，但设为默认失败：${authorErrorDetail(detail)}`);
      }
      return;
    }
    setBusy(false);
    finishProviderSave(true);
    applyUpdated(res.value.providers);
    reportNotice(`已更新「${active.label}」的设置。`);
  };

  const handleToggleDisabled = async () => {
    if (!active) return;
    setBusy(true);
    const res = await updateProviderPoolEntry(projectId, active.id, { disabled: !active.disabled });
    setBusy(false);
    if (res.kind === 'ok') {
      applyUpdated(res.value.providers);
      reportNotice(active.disabled ? `已启用「${active.label}」。` : `已停用「${active.label}」。`);
    } else {
      reportNotice(`操作失败：${authorErrorDetail(res.detail)}`);
    }
  };

  const handleClearKey = async () => {
    if (!active) return;
    setBusy(true);
    const res = await clearProviderPoolKey(projectId, active.id);
    setBusy(false);
    if (res.kind === 'ok') {
      applyUpdated(res.value.providers);
      reportNotice(`已清除「${active.label}」的 API 密钥。`);
    } else {
      reportNotice(`清除失败：${authorErrorDetail(res.detail)}`);
    }
  };

  const handleLoadModels = async () => {
    if (!active) return;
    setBusy(true);
    const generation = connectionGeneration.current;
    const res = await fetchProviderPoolModels(projectId, active.id, {
      ...(baseUrl.trim() ? { base_url: baseUrl.trim() } : {}),
      ...(apiKey.trim() ? { api_key: apiKey.trim() } : {}),
    });
    setBusy(false);
    if (generation !== connectionGeneration.current) return;
    if (res.kind === 'ok') {
      setModels(res.value.models ?? []);
      reportNotice(res.value.models?.length ? `已获取 ${res.value.models.length} 个模型。` : (res.value.message || '服务商未提供模型列表。'));
    } else {
      reportNotice(`无法获取模型列表：${authorErrorDetail(res.detail)}`);
    }
  };

  const handleTest = async () => {
    if (!active) return;
    setBusy(true);
    setTestVerdict({ kind: 'testing', message: '正在测试连接…' });
    const generation = connectionGeneration.current;
    const res = await testProviderPoolEntry(projectId, active.id, {
      model: defaultModel.trim() || active.default_model,
      ...(baseUrl.trim() ? { base_url: baseUrl.trim() } : {}),
      ...(apiKey.trim() ? { api_key: apiKey.trim() } : {}),
    });
    setBusy(false);
    if (generation !== connectionGeneration.current) return;
    if (res.kind !== 'ok') {
      setTestVerdict({ kind: 'failed', message: `测试失败：${authorErrorDetail(res.detail)}` });
      return;
    }
    if (res.value.status === 'succeeded') {
      setTestVerdict({ kind: 'connected', message: `连接正常：${res.value.provider}/${res.value.model}` });
    } else {
      const code = res.value.code || '';
      const label = code === 'provider_unavailable' ? TEST_LABEL.unreachable : '不可用';
      const message = code === 'provider_unavailable'
        ? `${label}，请检查服务地址、模型名称和密钥。`
        : `${label}：${authorErrorDetail(code || res.value.message)}`;
      setTestVerdict({ kind: 'failed', message, detail: [code, res.value.message].filter(Boolean).join(' · ') });
    }
  };

  const configured = providers.filter(p => p.configured || p.has_api_key || p.id === 'local-openai' || isGlobalDefault(p));
  const unconfigured = providers.filter(p => !configured.includes(p));
  const showUnconfigured = catalogOpen ?? (unconfigured.length <= 3 && !hasGlobalDefault);
  const search = filter.trim().toLowerCase();
  const matches = unconfigured.filter(p => [p.label, p.id, p.default_model]
    .some(text => text.toLowerCase().includes(search)));
  const localUnchecked = (item: ProviderPoolItem) => item.id === 'local-openai' && !item.has_api_key
    && !isGlobalDefault(item) && (active?.id !== item.id || testVerdict?.kind !== 'connected');

  return (
    <div className="flex flex-col gap-4" data-testid="shared-provider-pool">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 className="text-title font-semibold text-ink">模型服务</h2>
          <p className="mt-1 text-meta text-ink-3">
            为写作和对话选择默认模型。密钥会加密保存在本机，各项目共用。也可以在{' '}
            {onOpenAgents ? (
              <button
                type="button"
                onClick={onOpenAgents}
                className="font-medium text-accent-ink underline underline-offset-2 hover:opacity-80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                智能体 › AI 模型
              </button>
            ) : '「智能体 › AI 模型」'}
            {' '}为每个智能体单独选择模型。
          </p>
        </div>
      </div>

      {loadFailed ? (
        <div role="alert" className="flex flex-wrap items-center gap-2 text-ui text-orange">
          未能读取模型服务。{providers.length > 0 && '以下是上次读取的配置。'}
          <Button size="sm" disabled={loading} onClick={() => { setLoading(true); void loadPool(); }}>重新读取模型服务</Button>
        </div>
      ) : null}

      {!loading && !loadFailed && !hasGlobalDefault && allowSetGlobalDefault ? (
        <p
          role="status"
          data-testid="no-global-default-banner"
          className="rounded-control border border-orange/30 bg-orange-tint px-3 py-2 text-meta text-orange"
        >
          还没有默认模型。选择已有服务，或添加模型服务。首次保存会自动设为默认。
        </p>
      ) : null}

      {localNotice && !onNotice ? (
        <p role="status" className="rounded-control bg-accent-tint px-3 py-2 text-meta text-accent-ink">
          {localNotice}
        </p>
      ) : null}

      {loading ? (
        <p role="status" className="text-ui text-ink-3">正在读取模型服务…</p>
      ) : (
        <div className="@container space-y-2">
          <div className="grid grid-cols-1 gap-2 @2xl:grid-cols-2">
            {configured.map((item) => (
              <button
                key={item.id}
                type="button"
                disabled={busy}
                aria-pressed={active?.id === item.id}
                onClick={() => selectProvider(item)}
                className={cn(
                  'flex min-w-0 flex-col gap-1 rounded-control border px-3 py-2 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
                  active?.id === item.id ? 'border-accent-ring bg-accent-tint' : 'border-line bg-page hover:border-line-strong hover:bg-hover',
                )}
              >
                <div className="flex w-full flex-wrap items-center justify-between gap-2">
                  <span className="break-words text-ui font-medium text-ink">{item.label}</span>
                  <span className="flex shrink-0 items-center gap-1">
                    {isGlobalDefault(item) ? (
                      <span className="rounded-chip bg-accent-tint px-1.5 text-meta font-medium text-accent-ink">
                        默认
                      </span>
                    ) : null}
                    <span
                      className={cn(
                        'rounded-chip px-1.5 text-meta font-medium',
                        item.disabled
                          ? 'bg-orange-tint text-orange'
                          : localUnchecked(item)
                            ? 'bg-inset text-ink-2'
                            : 'bg-green-tint text-green',
                      )}
                    >
                      {item.disabled
                        ? '已停用'
                        : localUnchecked(item)
                          ? '本地服务（未检测）'
                          : '已配置'}
                    </span>
                  </span>
                </div>
                <span className="w-full truncate font-mono text-meta text-ink-3" title={item.default_model || item.id}>
                  {item.default_model || item.id}
                </span>
              </button>
            ))}
          </div>

          {unconfigured.length > 0 ? (
            <div>
              <Button size="sm" variant="secondary" aria-expanded={showUnconfigured} aria-controls={catalogId}
                onClick={() => { setCatalogOpen(!showUnconfigured); setFilter(''); }}>
                {showUnconfigured ? '收起其他服务' : `添加模型服务（${unconfigured.length} 个）`}
              </Button>
              <div id={catalogId} hidden={!showUnconfigured}>
                {unconfigured.length > 3 && (
                  <input type="search" aria-label="查找模型服务" placeholder="按服务商或模型名称查找"
                    className="mt-2 h-9 w-full rounded-control border border-line bg-field px-3 text-ui"
                    value={filter} onChange={event => setFilter(event.target.value)} />
                )}
                {matches.length === 0 && <p role="status" className="mt-2 text-meta text-ink-2">没有匹配的服务，请换个名称。</p>}
                <div className="mt-2 grid max-h-64 grid-cols-1 gap-2 overflow-y-auto @sm:grid-cols-2 @2xl:grid-cols-3">
                  {matches.map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      disabled={busy}
                      aria-pressed={active?.id === item.id}
                      onClick={() => selectProvider(item)}
                      className={cn(
                        'flex min-w-0 flex-col rounded-control border px-3 py-2 text-left transition-colors focus-visible:outline-none focus-visible:inset-ring-2 focus-visible:inset-ring-accent',
                        active?.id === item.id ? 'border-accent-ring bg-accent-tint' : 'border-line bg-page hover:border-line-strong hover:bg-hover',
                      )}
                    >
                      <span className="truncate text-meta font-medium text-ink">{item.label}</span>
                      <span className="truncate font-mono text-meta text-ink-3">{item.default_model || item.id}</span>
                    </button>
                  ))}
                </div>
              </div>
            </div>
          ) : null}
          {pendingSwitch && (
            <div role="alert" className="flex flex-wrap items-center gap-2 rounded-control bg-orange-tint p-3 text-ui">
              <span>切换到「{pendingSwitch.label}」会放弃当前服务未保存的修改。</span>
              <Button size="sm" onClick={() => setPendingSwitch(null)}>继续编辑</Button>
              <Button size="sm" variant="quiet" onClick={() => selectProvider(pendingSwitch, true)}>放弃并切换</Button>
            </div>
          )}
        </div>
      )}

      {active ? (
        <div className="@container border-t border-line-soft pt-4">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 ref={editHeading} tabIndex={-1} className="break-words text-ui font-semibold text-ink">
                编辑服务：{active.label}
                {isGlobalDefault(active) ? (
                  <span className="ml-2 rounded-chip bg-accent-tint px-1.5 text-meta font-medium text-accent-ink">
                    默认
                  </span>
                ) : null}
              </h3>
              <p className="font-mono text-meta text-ink-3">{active.id}</p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {allowSetGlobalDefault && !isGlobalDefault(active) && !active.disabled ? (
                <Button size="sm" variant="secondary" disabled={busy || Boolean(validationError)} onClick={() => void handleSave(true)}>
                  设为默认
                </Button>
              ) : null}
              <Button size="xs" variant="quiet" disabled={busy} onClick={() => void handleToggleDisabled()}>
                {active.disabled ? '启用此服务' : '停用此服务'}
              </Button>
              {active.has_api_key ? (
                <Button size="xs" variant="quiet" className="text-red" disabled={busy} onClick={() => void handleClearKey()}>
                  清除密钥
                </Button>
              ) : null}
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 @lg:grid-cols-2">
            <label className="flex min-w-0 flex-col gap-1 @lg:col-span-2">
              <span className="text-meta font-medium text-ink-2">
                API 密钥（{active.has_api_key ? '已加密保存，留空不替换' : '未配置'}）
              </span>
              <input
                type="password"
                aria-label="模型服务 API 密钥"
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
                placeholder={active.has_api_key ? '输入新密钥以替换' : '输入 API Key'}
                className="h-9 rounded-control border border-line-strong bg-field px-3 font-mono text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
              />
            </label>
            <label className="flex flex-col gap-1">
              <span className="text-meta font-medium text-ink-2">服务地址（Base URL）</span>
              <input
                aria-label="模型服务地址（Base URL）"
                value={baseUrl}
                onChange={(e) => edit('baseUrl', e.target.value)}
                className="h-9 rounded-control border border-line-strong bg-field px-3 font-mono text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
              />
            </label>
            <label className="flex flex-col gap-1">
              <span className="text-meta font-medium text-ink-2">默认模型</span>
              <div className="flex gap-1">
                <input
                  aria-label="服务默认模型"
                  list={`pool-models-${active.id}`}
                  value={defaultModel}
                  onChange={(e) => edit('defaultModel', e.target.value)}
                  className="h-9 min-w-0 flex-1 rounded-control border border-line-strong bg-field px-3 font-mono text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
                />
                <datalist id={`pool-models-${active.id}`}>
                  {models.map((m) => <option key={m} value={m} />)}
                </datalist>
                <Button size="sm" variant="quiet" disabled={busy} onClick={() => void handleLoadModels()} aria-label="获取模型列表">
                  <Refresh className="size-4" aria-hidden />
                </Button>
              </div>
            </label>
            <label className="flex flex-col gap-1">
              <span className="text-meta font-medium text-ink-2">最长等待时间（秒）</span>
              <input
                type="number"
                min={5}
                max={300}
                value={timeoutSec}
                onChange={(e) => edit('timeoutSec', e.target.value)}
                className="h-9 rounded-control border border-line-strong bg-field px-3 font-mono text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
              />
            </label>
            <label className="flex flex-col gap-1">
              <span className="text-meta font-medium text-ink-2">推理强度（思考模式）</span>
              <select
                aria-label="推理强度"
                value={reasoningEffort}
                onChange={(e) => edit('reasoningEffort', e.target.value)}
                className="h-9 rounded-control border border-line-strong bg-field px-3 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                <option value="none">关闭或使用默认值</option>
                <option value="low">低</option>
                <option value="medium">中</option>
                <option value="high">高</option>
                <option value="xhigh">极高</option>
                <option value="max">最大</option>
              </select>
            </label>
            <label className="flex flex-col gap-1">
              <span className="text-meta font-medium text-ink-2">上下文长度上限（可选，单位为 token）</span>
              <input
                type="number"
                aria-label="上下文长度上限"
                min={1024}
                step={1}
                value={contextWindowOverride}
                onChange={(e) => edit('contextWindowOverride', e.target.value)}
                placeholder="留空则使用模型默认"
                className="h-9 rounded-control border border-line-strong bg-field px-3 font-mono text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
              />
            </label>
            {allowSetGlobalDefault && !isGlobalDefault(active) && !active.disabled ? (
              <label className="flex items-center gap-2 @lg:col-span-2 text-meta text-ink-2">
                <input
                  type="checkbox"
                  checked={!hasGlobalDefault || setAsDefault}
                  disabled={!hasGlobalDefault}
                  onChange={(e) => setSetAsDefault(e.target.checked)}
                />
                <span>
                  同时设为默认模型
                  {!hasGlobalDefault ? '（还没有默认模型，保存后自动设为默认）' : '（用于写作与对话）'}
                </span>
              </label>
            ) : null}
          </div>

          {validationError && <p role="alert" className="mt-2 text-ui text-orange">{validationError}</p>}
          <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-line-soft pt-3">
            <div className="flex min-w-0 flex-wrap items-center gap-2">
              <Button size="sm" variant="secondary" disabled={busy} onClick={() => void handleTest()}>
                测试连接
              </Button>
              {testVerdict ? (
                <div
                  role="status"
                  data-testid="connection-verdict"
                  className={cn(
                    'min-w-0 break-words rounded-chip px-2 py-1 text-meta font-medium',
                    testVerdict.kind === 'connected'
                      ? 'bg-green-tint text-green'
                      : testVerdict.kind === 'testing'
                        ? 'bg-inset text-ink-2'
                        : 'bg-orange-tint text-orange',
                  )}
                >
                  {testVerdict.message}
                  {testVerdict.detail ? <SettingsDetails title="查看连接详情">{testVerdict.detail}</SettingsDetails> : null}
                </div>
              ) : null}
            </div>
            <Button size="sm" variant="accent" disabled={busy || Boolean(validationError)} onClick={() => void handleSave()}>
              {busy ? '保存中…' : '保存设置'}
            </Button>
          </div>
        </div>
      ) : null}
    </div>
  );
}
