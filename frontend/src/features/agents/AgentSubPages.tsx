import { authorErrorDetail } from '../../lib/authorLabels';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Plus, Refresh, Trash } from 'iconoir-react';
import { Button } from '../../components/ui/Button';
import { cn } from '../../lib/utils';
import {
  addAgentFact,
  clearAgentMemory,
  deleteAgentFact,
  fetchAgentEnvironment,
  fetchAgentMemory,
  fetchAgentPromptPreview,
  fetchProviderPoolModels,
  notifySimulationsChanged,
  previewAgentEnvironmentFile,
  resetAgentWorkspace,
  saveAgentWorkingMemory,
  testAgent,
  testProviderPoolEntry,
  updateProviderPoolEntry,
  type AgentContextPolicy,
  type AgentEnvironmentInfo,
  type AgentFallbackModel,
  type AgentGroupPolicy,
  type AgentMemoryResponse,
  type AgentModelProfile,
  type AgentPromptPreviewResponse,
  type AgentTestResponse,
  type ProviderPoolItem,
} from '../../services/simulations';
export { AgentPluginsSubPage, AgentSkillsSubPage } from './AgentExtensionsSubPages';

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

const REASONING_OPTIONS = [
  { value: '', label: '沿用模型服务的默认设置' },
  { value: 'none', label: '关闭 / 无' },
  { value: 'enabled', label: '开启思考模式' },
  { value: 'minimal', label: '极低 (minimal)' },
  { value: 'low', label: '低 (low)' },
  { value: 'medium', label: '中 (medium)' },
  { value: 'high', label: '高 (high)' },
  { value: 'xhigh', label: '极高 (xhigh)' },
  { value: 'max', label: '最大 (max)' },
];

export function AgentModelSubPage({
  projectId,
  providers,
  defaultModelLabel,
  selectedProvider,
  selectedModel,
  modelProfile,
  saving,
  allowDefaultOption = true,
  onSave,
  onNotice,
}: {
  projectId: string;
  providers: ProviderPoolItem[];
  defaultModelLabel: string;
  selectedProvider: string;
  selectedModel: string;
  modelProfile?: AgentModelProfile;
  saving: boolean;
  allowDefaultOption?: boolean;
  onSave: (providerRoute: string, model: string, profile: AgentModelProfile) => void;
  onNotice?: (text: string) => void;
}) {
  const [provider, setProvider] = useState(selectedProvider);
  const [model, setModel] = useState(selectedModel);
  const [reasoningEffort, setReasoningEffort] = useState(modelProfile?.reasoning_effort ?? '');
  const [contextWindow, setContextWindow] = useState(
    modelProfile?.context_window_override ? String(modelProfile.context_window_override) : '',
  );
  const [maxOutputTokens, setMaxOutputTokens] = useState(
    modelProfile?.max_output_tokens ? String(modelProfile.max_output_tokens) : '',
  );
  const [temperature, setTemperature] = useState(
    modelProfile?.temperature !== null && modelProfile?.temperature !== undefined ? String(modelProfile.temperature) : '',
  );
  const [topP, setTopP] = useState(
    modelProfile?.top_p !== null && modelProfile?.top_p !== undefined ? String(modelProfile.top_p) : '',
  );
  const [timeoutSec, setTimeoutSec] = useState(
    modelProfile?.timeout_seconds ? String(modelProfile.timeout_seconds) : '',
  );
  const [maxRetries, setMaxRetries] = useState(String(modelProfile?.max_retries ?? 0));
  const [fallbackPolicy, setFallbackPolicy] = useState<'strict' | 'chain'>(modelProfile?.fallback_policy ?? 'strict');
  const [fallbackModels, setFallbackModels] = useState<AgentFallbackModel[]>(modelProfile?.fallback_models ?? []);
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [showUnconfigured, setShowUnconfigured] = useState(false);
  const [catalogModels, setCatalogModels] = useState<string[]>([]);
  const [catalogBusy, setCatalogBusy] = useState(false);
  const [catalogMeta, setCatalogMeta] = useState<Record<string, { context_window?: number | null; max_output_tokens?: number | null; context_window_source?: string }>>({});
  const [apiKeyDraft, setApiKeyDraft] = useState('');
  const [baseUrlDraft, setBaseUrlDraft] = useState('');
  const [keyBusy, setKeyBusy] = useState(false);
  const [probeBusy, setProbeBusy] = useState(false);
  const [probeText, setProbeText] = useState<string | null>(null);

  useEffect(() => {
    setProvider(selectedProvider);
    setModel(selectedModel);
    setReasoningEffort(modelProfile?.reasoning_effort ?? '');
    setContextWindow(modelProfile?.context_window_override ? String(modelProfile.context_window_override) : '');
    setMaxOutputTokens(modelProfile?.max_output_tokens ? String(modelProfile.max_output_tokens) : '');
    setTemperature(modelProfile?.temperature !== null && modelProfile?.temperature !== undefined ? String(modelProfile.temperature) : '');
    setTopP(modelProfile?.top_p !== null && modelProfile?.top_p !== undefined ? String(modelProfile.top_p) : '');
    setTimeoutSec(modelProfile?.timeout_seconds ? String(modelProfile.timeout_seconds) : '');
    setMaxRetries(String(modelProfile?.max_retries ?? 0));
    setFallbackPolicy(modelProfile?.fallback_policy ?? 'strict');
    setFallbackModels(modelProfile?.fallback_models ?? []);
  }, [selectedProvider, selectedModel, modelProfile]);

  const configuredProviders = providers.filter((item) => item.configured);
  const unconfiguredProviders = providers.filter((item) => !item.configured);
  const activeItem = provider ? providers.find((item) => item.id === provider) ?? null : null;
  const needsKey = Boolean(activeItem && !activeItem.has_api_key && activeItem.id !== 'local-openai');
  const reasoningEnabled = Boolean(reasoningEffort && reasoningEffort !== 'none' && reasoningEffort !== 'disabled');
  const activeMeta = model ? catalogMeta[model] : undefined;

  const handleLoadModels = async (targetProviderId?: string) => {
    const pid = targetProviderId ?? provider;
    if (!pid) return;
    setCatalogBusy(true);
    const res = await fetchProviderPoolModels(projectId, pid);
    setCatalogBusy(false);
    if (res.kind === 'ok') {
      setCatalogModels(res.value.models ?? []);
      setCatalogMeta(res.value.model_metadata ?? {});
      if (!res.value.models?.length && res.value.message) {
        onNotice?.(res.value.message);
      }
    } else {
      onNotice?.(`获取模型清单失败：${authorErrorDetail(res.detail)}`);
    }
  };

  const handleSaveInlineKey = async () => {
    if (!activeItem || !apiKeyDraft.trim()) return;
    setKeyBusy(true);
    // Uses the isolated credential pool endpoint — NEVER overwrites global default provider!
    const res = await updateProviderPoolEntry(projectId, activeItem.id, {
      api_key: apiKeyDraft.trim(),
      ...(baseUrlDraft.trim() ? { base_url: baseUrlDraft.trim() } : {}),
    });
    setKeyBusy(false);
    if (res.kind === 'ok') {
      setApiKeyDraft('');
      setBaseUrlDraft('');
      notifySimulationsChanged();
      onNotice?.(`已保存 ${activeItem.label} 的 API 密钥，其他智能体也能使用。默认模型服务未变。`);
    } else {
      onNotice?.(`保存密钥失败：${authorErrorDetail(res.detail)}`);
    }
  };

  const handleProbeModel = async () => {
    if (!provider) {
      setProbeText('当前使用默认模型。请先选择要测试的模型服务。');
      return;
    }
    setProbeBusy(true);
    setProbeText('正在测试模型连接…');
    const res = await testProviderPoolEntry(projectId, provider, {
      model: model.trim() || activeItem?.default_model || '',
      ...(reasoningEffort ? { reasoning_effort: reasoningEffort } : {}),
      ...(timeoutSec.trim() ? { timeout_seconds: Number(timeoutSec) || 120 } : {}),
    });
    setProbeBusy(false);
    if (res.kind !== 'ok') {
      setProbeText(`连接测试失败：${authorErrorDetail(res.detail)}`);
      return;
    }
    setProbeText(
      res.value.status === 'succeeded'
        ? `连接正常：${res.value.provider}/${res.value.model}`
        : `不可用：${res.value.message || res.value.code || '请检查配置'}`,
    );
  };

  const buildProfile = (): AgentModelProfile => ({
    reasoning_effort: reasoningEffort,
    context_window_override: contextWindow.trim() ? Math.max(1024, Math.round(Number(contextWindow))) : null,
    max_output_tokens: maxOutputTokens.trim() ? Math.max(64, Math.min(32768, Math.round(Number(maxOutputTokens)))) : null,
    temperature: temperature.trim() ? Math.max(0, Math.min(2, Number(temperature))) : null,
    top_p: topP.trim() ? Math.max(0.05, Math.min(1, Number(topP))) : null,
    timeout_seconds: timeoutSec.trim() ? Math.max(5, Math.min(300, Number(timeoutSec))) : null,
    max_retries: Math.max(0, Math.min(3, Number(maxRetries) || 0)),
    fallback_policy: fallbackPolicy,
    fallback_models: fallbackPolicy === 'chain' ? fallbackModels.filter((f) => f.provider && f.model) : [],
  });

  const addFallbackSlot = () => {
    if (fallbackModels.length >= 2) return;
    const candidate = configuredProviders.find((p) => p.id !== provider) ?? configuredProviders[0];
    if (!candidate) return;
    setFallbackModels((prev) => [...prev, { provider: candidate.id, model: candidate.default_model || candidate.id }]);
  };

  return (
    <div className="flex flex-col gap-4">
      <div className="rounded-card border border-line bg-surface p-4">
        <div className="mb-3 flex flex-wrap items-start justify-between gap-2">
          <div>
            <h2 className="text-ui font-semibold text-ink">
              {allowDefaultOption ? '为该智能体选择模型' : '主执笔专用模型'}
            </h2>
            <p className="text-meta text-ink-3">
              只影响这个智能体。除非你指定了备用模型，连接失败时不会切换到其他服务。
            </p>
          </div>
          <span
            className={cn(
              'shrink-0 rounded-chip px-2 py-1 text-meta font-medium',
              provider || model.trim() ? 'bg-accent-tint text-accent-ink' : 'bg-inset text-ink-2',
            )}
          >
            {provider || model.trim() ? '单独设置' : '继承自全局默认'}
          </span>
        </div>

        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
          {allowDefaultOption ? (
            <button
              type="button"
              onClick={() => {
                setProvider('');
                setCatalogModels([]);
                setCatalogMeta({});
                setProbeText(null);
              }}
              className={cn(
                'flex flex-col rounded-control border px-3 py-2 text-left transition-colors',
                !provider ? 'border-accent-ring bg-accent-tint' : 'border-line bg-page hover:bg-hover',
              )}
            >
              <span className="text-ui font-medium text-ink">沿用全局默认</span>
              <span className="truncate font-mono text-meta text-ink-3">{defaultModelLabel}</span>
            </button>
          ) : null}
          {configuredProviders.map((item) => {
            const active = provider === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => {
                  setProvider(item.id);
                  setProbeText(null);
                  if (!model.trim() && item.default_model) setModel(item.default_model);
                  void handleLoadModels(item.id);
                }}
                className={cn(
                  'flex flex-col rounded-control border px-3 py-2 text-left transition-colors',
                  active ? 'border-accent-ring bg-accent-tint' : 'border-line bg-page hover:bg-hover',
                )}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate text-ui font-medium text-ink">{item.label}</span>
                  <span className="shrink-0 rounded-chip bg-green-tint px-1 text-meta text-green">
                    已配置
                  </span>
                </div>
                <span className="truncate font-mono text-meta text-ink-3">
                  {item.default_model || item.id}
                  {item.is_global_default || item.is_project_default ? ' · 全局默认' : ''}
                </span>
              </button>
            );
          })}
        </div>

        {unconfiguredProviders.length > 0 ? (
          <div className="mt-3 border-t border-line-soft pt-3">
            <button
              type="button"
              onClick={() => setShowUnconfigured((v) => !v)}
              className="text-meta font-medium text-ink-2 hover:text-ink"
            >
              {showUnconfigured
                ? '收起未配置或已停用的服务'
                : `选择其他模型服务（${unconfiguredProviders.length} 个未配置或已停用）`}
            </button>
            {showUnconfigured ? (
              <div className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-3">
                {unconfiguredProviders.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => {
                      setProvider(item.id);
                      if (!model.trim() && item.default_model) setModel(item.default_model);
                    }}
                    className={cn(
                      'flex flex-col rounded-control border px-3 py-2 text-left transition-colors',
                      provider === item.id
                        ? 'border-accent-ring bg-accent-tint'
                        : 'border-line bg-page hover:bg-hover',
                    )}
                  >
                    <span className="truncate text-meta font-medium text-ink">{item.label}</span>
                    <span className="truncate font-mono text-meta text-ink-3">
                      {item.disabled ? '已停用' : (item.default_model || item.id)}
                    </span>
                  </button>
                ))}
              </div>
            ) : null}
          </div>
        ) : null}
      </div>

      {needsKey && activeItem ? (
        <div className="rounded-card border border-line bg-surface p-4">
          <h3 className="text-ui font-semibold text-ink">
            为 {activeItem.label} 填写 API 密钥
          </h3>
          <p className="mt-1 text-meta text-ink-3">
            其他智能体可以使用这把密钥。保存后不再显示密钥，也不会更改默认模型服务。
          </p>
          <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-2">
            <input
              type="password"
              aria-label="模型服务 API 密钥"
              value={apiKeyDraft}
              onChange={(e) => setApiKeyDraft(e.target.value)}
              placeholder="输入 API 密钥"
              className="h-9 rounded-control border border-line bg-field px-3 font-mono text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
            />
            <input
              aria-label="自定义服务地址（Base URL）"
              value={baseUrlDraft}
              onChange={(e) => setBaseUrlDraft(e.target.value)}
              placeholder={activeItem.base_url || '服务地址（选填）'}
              className="h-9 rounded-control border border-line bg-field px-3 font-mono text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
            />
          </div>
          <div className="mt-3 flex justify-end">
            <Button
              size="sm"
              variant="accent"
              disabled={keyBusy || !apiKeyDraft.trim()}
              onClick={() => void handleSaveInlineKey()}
            >
              {keyBusy ? '保存中…' : '保存密钥'}
            </Button>
          </div>
        </div>
      ) : null}

      <div className="rounded-card border border-line bg-surface p-4">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <label className="flex flex-col gap-1">
            <span className="text-ui font-semibold text-ink">模型名称</span>
            <div className="flex gap-1">
              <input
                aria-label="指定模型名称"
                list="agent-model-catalog"
                value={model}
                onChange={(e) => setModel(e.target.value)}
                placeholder={`留空沿用默认模型（${defaultModelLabel}）`}
                className="h-9 min-w-0 flex-1 rounded-control border border-line bg-field px-3 font-mono text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
              />
              <datalist id="agent-model-catalog">
                {catalogModels.map((m) => <option key={m} value={m} />)}
              </datalist>
              {provider ? (
                <Button
                  size="sm"
                  variant="quiet"
                  disabled={catalogBusy}
                  aria-label="刷新模型列表"
                  onClick={() => void handleLoadModels()}
                >
                  <Refresh className={cn('size-4', catalogBusy && 'animate-spin')} aria-hidden />
                </Button>
              ) : null}
            </div>
            {activeMeta?.context_window || activeMeta?.max_output_tokens ? (
              <span className="font-mono text-meta text-ink-3">
                {activeMeta.context_window ? `上下文 ${activeMeta.context_window}` : ''}
                {activeMeta.context_window && activeMeta.max_output_tokens ? ' · ' : ''}
                {activeMeta.max_output_tokens ? `最大输出 ${activeMeta.max_output_tokens}` : ''}
              </span>
            ) : null}
          </label>

          <label className="flex flex-col gap-1">
            <span className="text-ui font-semibold text-ink">推理强度 / 思考模式</span>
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
        </div>

        <div className="mt-4 border-t border-line-soft pt-3">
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
                      const nextPid = e.target.value;
                      const found = providers.find((p) => p.id === nextPid);
                      setFallbackModels((prev) =>
                        prev.map((row, i) => (i === idx ? { provider: nextPid, model: found?.default_model || row.model } : row)),
                      );
                    }}
                    className="h-8 rounded-control border border-line bg-field px-2 text-meta text-ink"
                  >
                    {configuredProviders.map((p) => (
                      <option key={p.id} value={p.id}>{p.label}</option>
                    ))}
                  </select>
                  <input
                    aria-label={`备选模型 ${idx + 1}`}
                    value={fb.model}
                    onChange={(e) =>
                      setFallbackModels((prev) => prev.map((row, i) => (i === idx ? { ...row, model: e.target.value } : row)))
                    }
                    className="h-8 min-w-0 flex-1 rounded-control border border-line bg-field px-2 font-mono text-meta text-ink"
                  />
                  <Button
                    size="xs"
                    variant="quiet"
                    onClick={() => setFallbackModels((prev) => prev.filter((_, i) => i !== idx))}
                  >
                    移除
                  </Button>
                </div>
              ))}
              {fallbackModels.length < 2 ? (
                <Button size="xs" variant="quiet" className="self-start" onClick={addFallbackSlot}>
                  <Plus className="size-3" aria-hidden />
                  添加备选模型（最多 2 个）
                </Button>
              ) : null}
              <p className="text-meta text-ink-3">切换后，对话和任务记录都会显示实际使用的模型。</p>
            </div>
          ) : null}
        </div>

        <div className="mt-3 border-t border-line-soft pt-3">
          <button
            type="button"
            onClick={() => setShowAdvanced((v) => !v)}
            className="text-meta font-medium text-ink-2 hover:text-ink"
          >
            {showAdvanced ? '收起高级参数' : '更多设置（可读长度、生成方式、超时与重试）'}
          </button>
          {showAdvanced ? (
            <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-3">
              <label className="flex flex-col gap-1">
                <span className="text-meta text-ink-3">模型可读长度（Token）</span>
                <input
                  type="number"
                  min={1024}
                  max={2000000}
                  placeholder="自动读取"
                  value={contextWindow}
                  onChange={(e) => setContextWindow(e.target.value)}
                  className="h-8 rounded-control border border-line bg-field px-2 font-mono text-meta text-ink"
                />
              </label>
              <label className="flex flex-col gap-1">
                <span className="text-meta text-ink-3">单轮最大输出 Tokens</span>
                <input
                  type="number"
                  min={64}
                  max={32768}
                  placeholder="沿用默认"
                  value={maxOutputTokens}
                  onChange={(e) => setMaxOutputTokens(e.target.value)}
                  className="h-8 rounded-control border border-line bg-field px-2 font-mono text-meta text-ink"
                />
              </label>
              <label className="flex flex-col gap-1">
                <span className="text-meta text-ink-3">请求超时（秒）</span>
                <input
                  type="number"
                  min={5}
                  max={300}
                  placeholder="默认 120"
                  value={timeoutSec}
                  onChange={(e) => setTimeoutSec(e.target.value)}
                  className="h-8 rounded-control border border-line bg-field px-2 font-mono text-meta text-ink"
                />
              </label>
              <label className="flex flex-col gap-1">
                <span className="text-meta text-ink-3">
                  Temperature {reasoningEnabled ? '（思考模式开启时已忽略）' : ''}
                </span>
                <input
                  type="number"
                  step="0.1"
                  min={0}
                  max={2}
                  disabled={reasoningEnabled}
                  placeholder="模型默认"
                  value={temperature}
                  onChange={(e) => setTemperature(e.target.value)}
                  className="h-8 rounded-control border border-line bg-field px-2 font-mono text-meta text-ink disabled:opacity-50"
                />
              </label>
              <label className="flex flex-col gap-1">
                <span className="text-meta text-ink-3">
                  Top-p {reasoningEnabled ? '（思考模式开启时已忽略）' : ''}
                </span>
                <input
                  type="number"
                  step="0.05"
                  min={0.05}
                  max={1}
                  disabled={reasoningEnabled}
                  placeholder="模型默认"
                  value={topP}
                  onChange={(e) => setTopP(e.target.value)}
                  className="h-8 rounded-control border border-line bg-field px-2 font-mono text-meta text-ink disabled:opacity-50"
                />
              </label>
              <label className="flex flex-col gap-1">
                <span className="text-meta text-ink-3">连接暂时失败时的重试次数</span>
                <input
                  type="number"
                  min={0}
                  max={3}
                  value={maxRetries}
                  onChange={(e) => setMaxRetries(e.target.value)}
                  className="h-8 rounded-control border border-line bg-field px-2 font-mono text-meta text-ink"
                />
              </label>
            </div>
          ) : null}
        </div>

        <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-line-soft pt-3">
          <div className="flex flex-wrap items-center gap-2">
            <Button size="sm" variant="quiet" disabled={probeBusy} onClick={() => void handleProbeModel()}>
              测试连接
            </Button>
            {probeText ? <span className="text-meta text-ink-2">{probeText}</span> : null}
          </div>
          <div className="flex items-center gap-2">
            {allowDefaultOption ? (
              <Button
                size="sm"
                variant="quiet"
                disabled={saving}
                onClick={() => onSave('', '', { fallback_policy: 'strict', fallback_models: [] })}
              >
                恢复默认
              </Button>
            ) : null}
            <Button
              size="sm"
              variant="accent"
              disabled={saving}
              onClick={() => onSave(provider, model.trim(), buildProfile())}
            >
              保存模型设置
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}

export function AgentContextSubPage({
  policy,
  saving,
  onSave,
}: {
  policy: AgentContextPolicy;
  saving: boolean;
  onSave: (next: AgentContextPolicy) => void;
}) {
  const [draft, setDraft] = useState<AgentContextPolicy>({
    perspective: policy.perspective ?? 'author',
    chapter_scope: policy.chapter_scope ?? 'latest',
    inject_blueprint: policy.inject_blueprint ?? true,
    inject_world_rules: policy.inject_world_rules ?? true,
    inject_style_card: policy.inject_style_card ?? true,
    inject_resources: policy.inject_resources ?? true,
    history_window: policy.history_window ?? 24,
    memory_write_mode: policy.memory_write_mode ?? 'ask',
    memory_inject_limit: policy.memory_inject_limit ?? 30,
    inject_private_skills_body: policy.inject_private_skills_body ?? false,
  });

  useEffect(() => {
    setDraft((prev) => ({ ...prev, ...policy }));
  }, [policy]);

  return (
    <div className="flex flex-col gap-4 rounded-card border border-line bg-surface p-4">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <label className="flex flex-col gap-1">
          <span className="text-meta font-medium text-ink-2">默认视角</span>
          <select
            aria-label="默认视角"
            value={draft.perspective}
            onChange={(e) => setDraft({ ...draft, perspective: e.target.value as AgentContextPolicy['perspective'] })}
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
            value={draft.memory_write_mode}
            onChange={(e) => setDraft({ ...draft, memory_write_mode: e.target.value as AgentContextPolicy['memory_write_mode'] })}
            className="h-9 rounded-control border border-line bg-field px-2 text-ui text-ink"
          >
            <option value="read_only">仅读取（不自动改写记忆）</option>
            <option value="ask">提案待确认</option>
            <option value="auto">自动保存工作记忆</option>
          </select>
        </label>
        <label className="flex flex-col gap-1">
          <span className="text-meta font-medium text-ink-2">参考最近几条群聊或推演消息（4–80）</span>
          <input
            type="number"
            min={4}
            max={80}
            value={draft.history_window ?? 24}
            onChange={(e) => setDraft({ ...draft, history_window: Math.max(4, Math.min(80, Number(e.target.value) || 24)) })}
            className="h-9 rounded-control border border-line bg-field px-3 font-mono text-ui text-ink"
          />
        </label>
        <label className="flex flex-col gap-1">
          <span className="text-meta font-medium text-ink-2">最多参考几条长期记忆（0–100）</span>
          <input
            type="number"
            min={0}
            max={100}
            value={draft.memory_inject_limit ?? 30}
            onChange={(e) => setDraft({ ...draft, memory_inject_limit: Math.max(0, Math.min(100, Number(e.target.value) || 0)) })}
            className="h-9 rounded-control border border-line bg-field px-3 font-mono text-ui text-ink"
          />
        </label>
      </div>

      <div className="grid grid-cols-1 gap-2 border-t border-line-soft pt-3 sm:grid-cols-2">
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
              checked={Boolean(draft[key])}
              onChange={(e) => setDraft({ ...draft, [key]: e.target.checked })}
            />
            {label}
          </label>
        ))}
      </div>

      <div className="flex justify-end border-t border-line-soft pt-3">
        <Button size="sm" variant="accent" disabled={saving} onClick={() => onSave(draft)}>
          保存资料设置
        </Button>
      </div>
    </div>
  );
}

export function AgentGroupPolicySubPage({
  policy,
  saving,
  onSave,
}: {
  policy: AgentGroupPolicy;
  saving: boolean;
  onSave: (next: AgentGroupPolicy) => void;
}) {
  const [mode, setMode] = useState<'free' | 'mention_only'>(policy.participation_mode ?? 'free');
  const [skipBias, setSkipBias] = useState<'balanced' | 'selective' | 'active'>(policy.skip_bias ?? 'balanced');
  useEffect(() => {
    setMode(policy.participation_mode ?? 'free');
    setSkipBias(policy.skip_bias ?? 'balanced');
  }, [policy]);

  return (
    <div className="flex flex-col gap-4 rounded-card border border-line bg-surface p-4">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <label className="flex flex-col gap-1">
          <span className="text-meta font-medium text-ink-2">何时在群聊中发言</span>
          <select
            aria-label="何时在群聊中发言"
            value={mode}
            onChange={(e) => setMode(e.target.value as 'free' | 'mention_only')}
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
            value={skipBias}
            onChange={(e) => setSkipBias(e.target.value as 'balanced' | 'selective' | 'active')}
            className="h-9 rounded-control border border-line bg-field px-2 text-ui text-ink"
          >
            <option value="balanced">均衡（有新观点时发言）</option>
            <option value="selective">克制（仅关键漏洞时打断）</option>
            <option value="active">积极（主动补充与推动）</option>
          </select>
        </label>
      </div>
      <div className="flex justify-end border-t border-line-soft pt-3">
        <Button size="sm" variant="accent" disabled={saving} onClick={() => onSave({ participation_mode: mode, skip_bias: skipBias })}>
          保存群聊协作策略
        </Button>
      </div>
    </div>
  );
}

export function AgentTestSandboxSubPage({
  projectId,
  agentId,
  agentLabel,
}: {
  projectId: string;
  agentId: string;
  agentLabel: string;
}) {
  const [prompt, setPrompt] = useState('请用一句话说明你的职责、风格和硬性禁忌。');
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<AgentTestResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  const handleRun = async () => {
    if (!prompt.trim()) return;
    setBusy(true);
    setError(null);
    const res = await testAgent(projectId, agentId, prompt.trim());
    setBusy(false);
    if (res.kind !== 'ok') {
      setError(`测试失败：${authorErrorDetail(res.detail)}`);
      return;
    }
    setResult(res.value);
  };

  return (
    <div className="flex flex-col gap-4 rounded-card border border-line bg-surface p-4">
      <div>
        <h2 className="text-ui font-semibold text-ink">试聊</h2>
        <p className="text-meta text-ink-3">
          使用「{agentLabel}」已保存的指令、模型和回复检查设置发送测试消息。试聊不会加入对话记录。
        </p>
      </div>
      <textarea
        aria-label="测试消息"
        rows={3}
        value={prompt}
        onChange={(e) => setPrompt(e.target.value)}
        className="resize-y rounded-control border border-line bg-field px-3 py-2 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
      />
      <div className="flex justify-end">
        <Button size="sm" variant="accent" disabled={busy || !prompt.trim()} onClick={() => void handleRun()}>
          {busy ? '发送测试中…' : '发送测试'}
        </Button>
      </div>
      {error ? <p role="alert" className="rounded-control bg-red-tint px-3 py-2 text-meta text-red">{error}</p> : null}
      {result ? (
        <div className="flex flex-col gap-2 rounded-control border border-line bg-page p-3">
          <div className="flex flex-wrap items-center gap-2 text-meta">
            <span className={cn('rounded-chip px-1 font-medium', result.status === 'succeeded' ? 'bg-green-tint text-green' : 'bg-red-tint text-red')}>
              {result.status === 'succeeded' ? '成功' : '失败'}
            </span>
            {result.provider && result.model ? (
              <span className="font-mono text-ink-2">{result.provider}/{result.model}</span>
            ) : null}
            {typeof result.latency_ms === 'number' ? (
              <span className="font-mono text-ink-3">{result.latency_ms} ms</span>
            ) : null}
            {result.fallback_used ? (
              <span className="rounded-chip bg-orange-tint px-1 text-orange">
                已改用备用模型（原定 {result.fallback_from}）
              </span>
            ) : null}
          </div>
          {result.status === 'failed' ? (
            <p className="text-meta text-red">{result.message || result.code}</p>
          ) : (
            <pre className="whitespace-pre-wrap font-sans text-ui text-ink">{result.output_text || '（空回复）'}</pre>
          )}
          {result.verifier_results.length > 0 ? (
            <div className="flex flex-wrap gap-1 border-t border-line-soft pt-2">
              {result.verifier_results.map((vr) => (
                <span
                  key={vr.id}
                  title={authorErrorDetail(vr.detail)}
                  className={cn(
                    'rounded-chip px-2 py-1 text-meta',
                    vr.passed ? 'bg-green-tint text-green' : 'bg-orange-tint text-orange',
                  )}
                >
                  {vr.label}：{vr.passed ? '通过' : authorErrorDetail(vr.detail)}
                </span>
              ))}
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

export function AgentMemorySubPage({
  projectId,
  agentId,
  isDefault = false,
  onNotice,
}: {
  projectId: string;
  agentId: string;
  isDefault?: boolean;
  onNotice: (text: string) => void;
}) {
  const [memory, setMemory] = useState<AgentMemoryResponse | null>(null);
  const [workingText, setWorkingText] = useState('');
  const [newFact, setNewFact] = useState('');
  const [busy, setBusy] = useState(false);
  const [confirmClear, setConfirmClear] = useState(false);
  const loadSeqRef = useRef(0);
  const onNoticeRef = useRef(onNotice);
  onNoticeRef.current = onNotice;

  const load = useCallback(async () => {
    const seq = ++loadSeqRef.current;
    const res = await fetchAgentMemory(projectId, agentId);
    if (seq !== loadSeqRef.current) return;
    if (res.kind === 'ok') {
      setMemory(res.value);
      setWorkingText(res.value.working_md);
    } else {
      onNoticeRef.current(`读取记忆失败：${authorErrorDetail(res.detail)}`);
    }
  }, [agentId, projectId]);

  useEffect(() => {
    void load();
    return () => { loadSeqRef.current += 1; };
  }, [load]);

  const handleSaveWorking = async () => {
    setBusy(true);
    const res = await saveAgentWorkingMemory(projectId, agentId, workingText);
    setBusy(false);
    if (res.kind === 'ok') {
      setMemory(res.value);
      onNotice('已保存该智能体的独立工作记忆。');
    } else {
      onNotice(`保存失败：${authorErrorDetail(res.detail)}`);
    }
  };

  const handleAddFact = async () => {
    if (!newFact.trim()) return;
    setBusy(true);
    const res = await addAgentFact(projectId, agentId, newFact.trim());
    setBusy(false);
    if (res.kind === 'ok') {
      setNewFact('');
      await load();
      onNotice('已添加长期记忆条目。');
    } else {
      onNotice(`添加失败：${authorErrorDetail(res.detail)}`);
    }
  };

  const handleDeleteFact = async (factId: string) => {
    setBusy(true);
    const res = await deleteAgentFact(projectId, agentId, factId);
    setBusy(false);
    if (res.kind === 'ok') await load();
    else onNotice(`删除失败：${authorErrorDetail(res.detail)}`);
  };

  const handleClear = async () => {
    setBusy(true);
    const res = await clearAgentMemory(projectId, agentId);
    setBusy(false);
    setConfirmClear(false);
    if (res.kind === 'ok') {
      setMemory(res.value);
      setWorkingText('');
      onNotice('已清空该智能体的记忆。');
    } else {
      onNotice(`清空失败：${authorErrorDetail(res.detail)}`);
    }
  };

  return (
    <div className="flex flex-col gap-4">
      {isDefault ? (
        <div className="rounded-card border border-line bg-surface p-4">
          <h2 className="text-ui font-semibold text-ink">使用项目故事记忆</h2>
          <p className="mt-1 text-meta text-ink-3">
            主执笔参考整本书的写作偏好和约定。请在对话右上角打开「项目故事记忆」查看或修改。
          </p>
        </div>
      ) : (
      <div className="rounded-card border border-line bg-surface p-4">
        <div className="mb-2 flex items-center justify-between gap-2">
          <div>
            <h2 className="text-ui font-semibold text-ink">独立工作记忆（working.md）</h2>
            <p className="text-meta text-ink-3">仅属于当前智能体，不会与其他智能体串味。</p>
          </div>
          {confirmClear ? (
            <div className="flex items-center gap-1">
              <Button size="xs" variant="danger" disabled={busy} onClick={() => void handleClear()}>确认清空</Button>
              <Button size="xs" variant="quiet" onClick={() => setConfirmClear(false)}>取消</Button>
            </div>
          ) : (
            <Button size="xs" variant="quiet" className="text-red" onClick={() => setConfirmClear(true)}>
              清空记忆
            </Button>
          )}
        </div>
        <textarea
          aria-label="独立工作记忆"
          rows={6}
          value={workingText}
          onChange={(e) => setWorkingText(e.target.value)}
          placeholder="记录希望它长期记住的写作要求、笔记和偏好…"
          className="w-full resize-y rounded-control border border-line bg-field px-3 py-2 font-mono text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
        />
        <div className="mt-2 flex justify-end">
          <Button size="sm" variant="accent" disabled={busy} onClick={() => void handleSaveWorking()}>
            保存工作记忆
          </Button>
        </div>
      </div>
      )}

      <div className="rounded-card border border-line bg-surface p-4">
        <h2 className="mb-2 text-ui font-semibold text-ink">
          独立长期事实（{memory?.facts?.length ?? 0}）
        </h2>
        <div className="mb-3 flex gap-2">
          <input
            aria-label="新增长期记忆"
            value={newFact}
            onChange={(e) => setNewFact(e.target.value)}
            placeholder="例如：优先检查时间线与官职称谓是否前后矛盾"
            onKeyDown={(e) => {
              if (e.key === 'Enter') {
                e.preventDefault();
                void handleAddFact();
              }
            }}
            className="h-9 min-w-0 flex-1 rounded-control border border-line bg-field px-3 text-ui text-ink"
          />
          <Button size="sm" variant="accent" disabled={busy || !newFact.trim()} onClick={() => void handleAddFact()}>
            <Plus className="size-4" aria-hidden />
            添加
          </Button>
        </div>
        {(memory?.facts ?? []).length === 0 ? (
          <p className="text-meta text-ink-3">暂无独立长期记忆条目。</p>
        ) : (
          <ul className="divide-y divide-line-soft rounded-control border border-line">
            {(memory?.facts ?? []).map((fact) => (
              <li key={fact.id} className="flex items-center gap-2 px-3 py-2 text-ui">
                <span className="min-w-0 flex-1 text-ink">{fact.text}</span>
                <button
                  type="button"
                  aria-label="删除记忆条目"
                  disabled={busy}
                  onClick={() => void handleDeleteFact(fact.id)}
                  className="grid size-7 shrink-0 place-items-center rounded-control text-ink-3 hover:bg-red-tint hover:text-red disabled:opacity-50"
                >
                  <Trash className="size-3" aria-hidden />
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

export function AgentPromptPreviewPanel({
  projectId,
  agentId,
  refreshKey,
}: {
  projectId: string;
  agentId: string;
  refreshKey?: number | string;
}) {
  const [open, setOpen] = useState(false);
  const [data, setData] = useState<AgentPromptPreviewResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const loadSeqRef = useRef(0);

  const load = useCallback(async () => {
    const seq = ++loadSeqRef.current;
    setLoading(true);
    setError(null);
    const res = await fetchAgentPromptPreview(projectId, agentId);
    if (seq !== loadSeqRef.current) return;
    setLoading(false);
    if (res.kind === 'ok') setData(res.value);
    else setError(`无法读取预览：${authorErrorDetail(res.detail)}`);
  }, [agentId, projectId]);

  useEffect(() => {
    if (open) void load();
    return () => { loadSeqRef.current += 1; };
  }, [open, load, refreshKey]);

  return (
    <div className="rounded-card border border-line bg-surface p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-ui font-semibold text-ink">生效系统提示词预览</h2>
          <p className="text-meta text-ink-3">
            助手依次遵循任务要求、授权设置、基本规则和个人偏好。
          </p>
        </div>
        <div className="flex items-center gap-2">
          {open ? (
            <Button size="xs" variant="quiet" disabled={loading} onClick={() => void load()}>
              <Refresh className={cn('size-3', loading && 'animate-spin')} aria-hidden />
              刷新
            </Button>
          ) : null}
          <Button size="xs" variant="quiet" onClick={() => setOpen((v) => !v)}>
            {open ? '收起预览' : '查看生效提示词'}
          </Button>
        </div>
      </div>

      {open ? (
        <div className="mt-3 flex flex-col gap-3 border-t border-line-soft pt-3">
          {loading ? (
            <p className="text-meta text-ink-3">正在拼装当前提示词…</p>
          ) : error ? (
            <p role="alert" className="text-meta text-red">{error}</p>
          ) : data ? (
            <>
              <div className="flex flex-wrap items-center gap-2 text-meta text-ink-2">
                <span className="rounded-chip bg-inset px-2 py-1 font-mono">总字符 {data.char_count}</span>
                <span className="rounded-chip bg-inset px-2 py-1 font-mono">估算 ~{data.estimated_tokens} tokens</span>
              </div>
              {data.sections.map((sec) => (
                <div key={sec.id} className="rounded-control border border-line bg-page">
                  <div className="flex items-center justify-between gap-2 border-b border-line-soft px-3 py-2 text-meta">
                    <span className="font-medium text-ink">{sec.label}</span>
                    <span className="font-mono text-ink-3">
                      {sec.chars} 字符 · ~{sec.tokens} tokens
                    </span>
                  </div>
                  <pre className="max-h-56 overflow-auto px-3 py-2 font-mono text-meta whitespace-pre-wrap text-ink-2">
                    {sec.content || '（当前为空）'}
                  </pre>
                </div>
              ))}
            </>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

export function AgentEnvironmentSubPage({
  projectId,
  agentId,
  onNotice,
}: {
  projectId: string;
  agentId: string;
  onNotice: (text: string) => void;
}) {
  const [info, setInfo] = useState<AgentEnvironmentInfo | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [preview, setPreview] = useState<{ path: string; content: string } | null>(null);
  const loadSeqRef = useRef(0);

  const load = useCallback(async () => {
    const seq = ++loadSeqRef.current;
    setLoadError(null);
    const res = await fetchAgentEnvironment(projectId, agentId);
    if (seq !== loadSeqRef.current) return;
    if (res.kind === 'ok') setInfo(res.value);
    else setLoadError(`读取独立环境信息失败：${authorErrorDetail(res.detail)}`);
  }, [agentId, projectId]);

  useEffect(() => {
    setInfo(null);
    setPreview(null);
    void load();
    return () => { loadSeqRef.current += 1; };
  }, [load]);

  const handleResetWorkspace = async () => {
    setBusy(true);
    const res = await resetAgentWorkspace(projectId, agentId);
    setBusy(false);
    if (res.kind === 'ok') {
      setInfo(res.value);
      setPreview(null);
      onNotice('已清空该智能体的临时工作区。');
    } else {
      onNotice(`清空失败：${authorErrorDetail(res.detail)}`);
    }
  };

  const handlePreview = async (relPath: string) => {
    const res = await previewAgentEnvironmentFile(projectId, agentId, relPath);
    if (res.kind === 'ok') {
      setPreview({ path: res.value.path, content: res.value.content });
    } else {
      onNotice(`无法预览 ${relPath}：文件尚未生成或不可读`);
    }
  };

  if (loadError && !info) {
    return (
      <div role="alert" className="flex items-center justify-between gap-2 rounded-control bg-orange-tint px-3 py-2 text-meta text-orange">
        <span>{loadError}</span>
        <Button size="xs" variant="quiet" onClick={() => void load()}>重试</Button>
      </div>
    );
  }

  if (!info) {
    return <p className="text-meta text-ink-3">正在读取独立环境信息…</p>;
  }

  const quickFiles = ['SOUL.md', 'profile.json', 'extensions.json', 'memory/working.md', 'memory/facts.json'];

  return (
    <div className="flex flex-col gap-4">
      <div className="rounded-card border border-line bg-surface p-4">
        <div className="mb-3 flex items-center justify-between gap-2">
          <div>
            <h2 className="text-ui font-semibold text-ink">独立运行目录</h2>
            <p className="text-meta text-ink-3">仅供这个智能体使用，不会改动故事设定或其他智能体的资料。</p>
          </div>
          <Button size="xs" variant="quiet" disabled={busy} onClick={() => void handleResetWorkspace()}>
            <Refresh className="size-3" aria-hidden />
            清空临时工作区
          </Button>
        </div>
        <div className="rounded-control border border-line bg-inset px-3 py-2 font-mono text-meta text-ink-2 break-all">
          {info.absolute_path}
        </div>
        <dl className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
          <div className="rounded-control border border-line bg-page p-3">
            <dt className="text-meta text-ink-3">SOUL.md</dt>
            <dd className="mt-1 font-mono text-ui font-semibold text-ink">{formatBytes(info.soul_bytes)}</dd>
          </div>
          <div className="rounded-control border border-line bg-page p-3">
            <dt className="text-meta text-ink-3">记忆目录</dt>
            <dd className="mt-1 font-mono text-ui font-semibold text-ink">
              {info.facts_count} 条 · {formatBytes(info.memory_bytes)}
            </dd>
          </div>
          <div className="rounded-control border border-line bg-page p-3">
            <dt className="text-meta text-ink-3">私有技能</dt>
            <dd className="mt-1 font-mono text-ui font-semibold text-ink">
              {info.private_skills_count} 项 · {formatBytes(info.skills_bytes)}
            </dd>
          </div>
          <div className="rounded-control border border-line bg-page p-3">
            <dt className="text-meta text-ink-3">临时工作区</dt>
            <dd className="mt-1 font-mono text-ui font-semibold text-ink">
              {info.workspace_files} 文件 · {formatBytes(info.workspace_bytes)}
            </dd>
          </div>
        </dl>

        <div className="mt-4 border-t border-line-soft pt-3">
          <span className="text-meta font-medium text-ink-2">在线预览配置文件</span>
          <div className="mt-2 flex flex-wrap gap-1">
            {quickFiles.map((file) => (
              <button
                key={file}
                type="button"
                onClick={() => void handlePreview(file)}
                className={cn(
                  'rounded-chip border px-2 py-1 font-mono text-meta transition-colors',
                  preview?.path === file ? 'border-accent-ring bg-accent-tint text-accent-ink' : 'border-line bg-page text-ink-2 hover:bg-hover',
                )}
              >
                {file}
              </button>
            ))}
            {(info.workspace_file_list ?? []).map((item) => (
              <button
                key={item.path}
                type="button"
                onClick={() => void handlePreview(item.path)}
                className="rounded-chip border border-line bg-page px-2 py-1 font-mono text-meta text-ink-2 hover:bg-hover"
              >
                {item.path}
              </button>
            ))}
          </div>
          {preview ? (
            <pre className="mt-3 max-h-72 overflow-auto rounded-control border border-line bg-inset p-3 font-mono text-meta whitespace-pre-wrap text-ink-2">
              {preview.content || '（空文件）'}
            </pre>
          ) : null}
        </div>
      </div>
    </div>
  );
}
