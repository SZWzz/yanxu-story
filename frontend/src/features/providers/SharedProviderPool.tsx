import { authorErrorDetail } from '../../lib/authorLabels';
import { useCallback, useEffect, useState } from 'react';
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
  const [verifiedIds, setVerifiedIds] = useState<Record<string, boolean>>({});
  const [showUnconfigured, setShowUnconfigured] = useState(true);
  const globalSettings = useSettingsStore((state) => state.settings);
  const loadGlobalSettings = useSettingsStore((state) => state.load);

  const reportNotice = useCallback((text: string) => {
    setLocalNotice(text);
    onNotice?.(text);
  }, [onNotice]);

  const loadPool = useCallback(async () => {
    const res = await fetchProvidersPool(projectId);
    if (res.kind === 'ok') {
      setInternalProviders(res.value.providers);
      onProvidersUpdated?.(res.value.providers);
    }
    setLoading(false);
  }, [projectId, onProvidersUpdated]);

  useEffect(() => {
    if (controlledProviders) {
      setLoading(false);
      return;
    }
    setLoading(true);
    void loadPool();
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
      ? String(active.context_window)
      : isDefault && globalSettings?.contextWindowSource === 'manual' && globalSettings.contextWindow !== null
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
    setEdits({});
    setApiKey('');
    setSetAsDefault(false);
    setModels([]);
    setTestVerdict(null);
    setLocalNotice(null);
  }, [activeId, projectId, discardToken]);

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

  const handleSave = async () => {
    if (!active) return;
    setBusy(true);
    setTestVerdict(null);
    const shouldPromoteDefault = allowSetGlobalDefault && (!hasGlobalDefault || setAsDefault || isGlobalDefault(active));
    const parsedWindow = contextWindowOverride.trim() ? Number(contextWindowOverride.trim()) : null;
    const validWindow = parsedWindow !== null && Number.isInteger(parsedWindow) && parsedWindow >= 1024 ? parsedWindow : undefined;
    const nextTimeout = Math.max(5, Math.min(300, Number(timeoutSec) || 120));
    const res = await updateProviderPoolEntry(projectId, active.id, {
      ...(apiKey.trim() ? { api_key: apiKey.trim() } : {}),
      ...(baseUrl.trim() ? { base_url: baseUrl.trim() } : {}),
      ...(defaultModel.trim() ? { default_model: defaultModel.trim() } : {}),
      ...(reasoningEffort ? { reasoning_effort: reasoningEffort } : {}),
      timeout_seconds: nextTimeout,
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
        ...(validWindow !== undefined ? { contextWindow: validWindow } : contextWindowOverride.trim() === '' ? { contextWindow: null } : {}),
      });
      setBusy(false);
      finishProviderSave(outcome === 'ok');
      applyUpdated(res.value.providers);
      if (outcome === 'ok') {
        if (!controlledProviders) void loadPool();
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

  const handleSetGlobalDefault = async () => {
    if (!active) return;
    setBusy(true);
    const nextTimeout = Math.max(5, Math.min(300, Number(timeoutSec) || 120));
    const outcome = await useSettingsStore.getState().save({
      provider: active.id,
      ...(baseUrl.trim() ? { baseUrl: baseUrl.trim() } : {}),
      ...(defaultModel.trim() ? { model: defaultModel.trim() } : {}),
      ...(apiKey.trim() ? { apiKey: apiKey.trim() } : {}),
      timeoutSeconds: nextTimeout,
    });
    setBusy(false);
    if (outcome === 'ok') {
      setApiKey('');
      notifySimulationsChanged();
      if (!controlledProviders) void loadPool();
      reportNotice(`已将「${active.label}」设为默认模型服务。`);
    } else {
      const detail = useSettingsStore.getState().notice || useSettingsStore.getState().detail || '未能设为默认。';
      reportNotice(authorErrorDetail(detail));
    }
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
    const res = await fetchProviderPoolModels(projectId, active.id, {
      ...(baseUrl.trim() ? { base_url: baseUrl.trim() } : {}),
      ...(apiKey.trim() ? { api_key: apiKey.trim() } : {}),
    });
    setBusy(false);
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
    const res = await testProviderPoolEntry(projectId, active.id, {
      model: defaultModel.trim() || active.default_model,
      ...(baseUrl.trim() ? { base_url: baseUrl.trim() } : {}),
      ...(apiKey.trim() ? { api_key: apiKey.trim() } : {}),
    });
    setBusy(false);
    if (res.kind !== 'ok') {
      setTestVerdict({ kind: 'failed', message: `测试失败：${authorErrorDetail(res.detail)}` });
      return;
    }
    if (res.value.status === 'succeeded') {
      setVerifiedIds((cur) => ({ ...cur, [active.id]: true }));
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

  const configured = providers.filter((p) => p.configured || p.has_api_key || p.id === 'local-openai');
  const unconfigured = providers.filter((p) => !p.configured && !p.has_api_key && p.id !== 'local-openai');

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

      {!loading && !hasGlobalDefault && allowSetGlobalDefault ? (
        <p
          role="status"
          data-testid="no-global-default-banner"
          className="rounded-control border border-orange/30 bg-orange-tint px-3 py-2 text-meta text-orange"
        >
          还没有默认模型。选择已设置的服务，再点击「设为默认」。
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
        <div className="rounded-card border border-line bg-surface p-4">
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {configured.map((item) => (
              <button
                key={item.id}
                type="button"
                onClick={() => setSelectedId(item.id)}
                className={cn(
                  'flex flex-col gap-1 rounded-control border px-3 py-2 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
                  active?.id === item.id ? 'border-accent-ring bg-accent-tint' : 'border-line bg-page hover:border-line-strong hover:bg-hover',
                )}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate text-ui font-medium text-ink">{item.label}</span>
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
                          : item.id === 'local-openai' && !item.has_api_key && !verifiedIds[item.id] && !isGlobalDefault(item)
                            ? 'bg-inset text-ink-2'
                            : 'bg-green-tint text-green',
                      )}
                    >
                      {item.disabled
                        ? '已停用'
                        : item.id === 'local-openai' && !item.has_api_key && !verifiedIds[item.id] && !isGlobalDefault(item)
                          ? '本地服务（未检测）'
                          : '已配置'}
                    </span>
                  </span>
                </div>
                <span className="truncate font-mono text-meta text-ink-3">
                  {item.default_model || item.id}
                </span>
              </button>
            ))}
          </div>

          {unconfigured.length > 0 ? (
            <div className="mt-3 border-t border-line-soft pt-3">
              <Button size="sm" variant="secondary" onClick={() => setShowUnconfigured((v) => !v)}>
                {showUnconfigured ? '收起其他服务' : `添加模型服务（${unconfigured.length} 个）`}
              </Button>
              {showUnconfigured ? (
                <div className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-3">
                  {unconfigured.map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => setSelectedId(item.id)}
                      className={cn(
                        'flex flex-col rounded-control border px-3 py-2 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
                        active?.id === item.id ? 'border-accent-ring bg-accent-tint' : 'border-line bg-page hover:border-line-strong hover:bg-hover',
                      )}
                    >
                      <span className="truncate text-meta font-medium text-ink">{item.label}</span>
                      <span className="truncate font-mono text-meta text-ink-3">{item.default_model || item.id}</span>
                    </button>
                  ))}
                </div>
              ) : null}
            </div>
          ) : null}
        </div>
      )}

      {active ? (
        <div className="rounded-card border border-line bg-surface p-4">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-ui font-semibold text-ink">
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
                <Button size="sm" variant="secondary" disabled={busy} onClick={() => void handleSetGlobalDefault()}>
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

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <label className="flex flex-col gap-1 sm:col-span-2">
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
                step={1024}
                value={contextWindowOverride}
                onChange={(e) => edit('contextWindowOverride', e.target.value)}
                placeholder="留空则使用模型默认"
                className="h-9 rounded-control border border-line-strong bg-field px-3 font-mono text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
              />
            </label>
            {allowSetGlobalDefault && !isGlobalDefault(active) && !active.disabled ? (
              <label className="flex items-center gap-2 sm:col-span-2 text-meta text-ink-2">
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
            <Button size="sm" variant="accent" disabled={busy} onClick={() => void handleSave()}>
              {busy ? '保存中…' : '保存设置'}
            </Button>
          </div>
        </div>
      ) : null}
    </div>
  );
}
