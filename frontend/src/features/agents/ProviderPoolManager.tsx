import { useState } from 'react';
import { Refresh } from 'iconoir-react';
import { Button } from '../../components/ui/Button';
import { cn } from '../../lib/utils';
import {
  clearProviderPoolKey,
  fetchProviderPoolModels,
  notifySimulationsChanged,
  testProviderPoolEntry,
  updateProviderPoolEntry,
  type ProviderPoolItem,
} from '../../services/simulations';

/**
 * Standalone Shared Provider Credential Pool Manager.
 * Every mutation targets `/simulations/providers/{id}` and NEVER alters the global default provider.
 */
export function ProviderPoolManager({
  projectId,
  providers,
  onProvidersUpdated,
  onNotice,
}: {
  projectId: string;
  providers: ProviderPoolItem[];
  onProvidersUpdated?: (items: ProviderPoolItem[]) => void;
  onNotice?: (text: string) => void;
}) {
  const [selectedId, setSelectedId] = useState<string>(providers[0]?.id ?? '');
  const [apiKey, setApiKey] = useState('');
  const [baseUrl, setBaseUrl] = useState('');
  const [defaultModel, setDefaultModel] = useState('');
  const [timeoutSec, setTimeoutSec] = useState('30');
  const [models, setModels] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [testVerdict, setTestVerdict] = useState<string | null>(null);
  const [showUnconfigured, setShowUnconfigured] = useState(false);

  const active = providers.find((p) => p.id === selectedId) ?? providers[0] ?? null;

  const pickProvider = (item: ProviderPoolItem) => {
    setSelectedId(item.id);
    setApiKey('');
    setBaseUrl(item.base_url || '');
    setDefaultModel(item.default_model || '');
    setTimeoutSec(String(item.timeout_seconds ?? 30));
    setModels([]);
    setTestVerdict(null);
  };

  const handleSave = async () => {
    if (!active) return;
    setBusy(true);
    setTestVerdict(null);
    const res = await updateProviderPoolEntry(projectId, active.id, {
      ...(apiKey.trim() ? { api_key: apiKey.trim() } : {}),
      ...(baseUrl.trim() ? { base_url: baseUrl.trim() } : {}),
      ...(defaultModel.trim() ? { default_model: defaultModel.trim() } : {}),
      timeout_seconds: Math.max(5, Math.min(120, Number(timeoutSec) || 30)),
    });
    setBusy(false);
    if (res.kind !== 'ok') {
      onNotice?.(`保存失败：${res.detail}`);
      return;
    }
    setApiKey('');
    onProvidersUpdated?.(res.value.providers);
    notifySimulationsChanged();
    onNotice?.(`已更新「${active.label}」凭据池配置（未改变全局默认供应商）。`);
  };

  const handleToggleDisabled = async () => {
    if (!active) return;
    setBusy(true);
    const res = await updateProviderPoolEntry(projectId, active.id, { disabled: !active.disabled });
    setBusy(false);
    if (res.kind === 'ok') {
      onProvidersUpdated?.(res.value.providers);
      notifySimulationsChanged();
      onNotice?.(active.disabled ? `已启用「${active.label}」。` : `已停用「${active.label}」。`);
    } else {
      onNotice?.(`操作失败：${res.detail}`);
    }
  };

  const handleClearKey = async () => {
    if (!active) return;
    setBusy(true);
    const res = await clearProviderPoolKey(projectId, active.id);
    setBusy(false);
    if (res.kind === 'ok') {
      onProvidersUpdated?.(res.value.providers);
      notifySimulationsChanged();
      onNotice?.(`已清除「${active.label}」的 API 密钥（全局默认未受影响）。`);
    } else {
      onNotice?.(`清除失败：${res.detail}`);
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
      onNotice?.(res.value.models?.length ? `已拉取 ${res.value.models.length} 个模型。` : (res.value.message || '未返回模型清单。'));
    } else {
      onNotice?.(`拉取模型失败：${res.detail}`);
    }
  };

  const handleTest = async () => {
    if (!active) return;
    setBusy(true);
    setTestVerdict('正在测试连接…');
    const res = await testProviderPoolEntry(projectId, active.id, {
      model: defaultModel.trim() || active.default_model,
      ...(baseUrl.trim() ? { base_url: baseUrl.trim() } : {}),
      ...(apiKey.trim() ? { api_key: apiKey.trim() } : {}),
    });
    setBusy(false);
    if (res.kind !== 'ok') {
      setTestVerdict(`测试失败：${res.detail}`);
      return;
    }
    if (res.value.status === 'succeeded') {
      setTestVerdict(`连接正常：${res.value.provider}/${res.value.model}`);
    } else {
      setTestVerdict(`不可用：${res.value.message || res.value.code || '请检查密钥与地址'}`);
    }
  };

  const configured = providers.filter((p) => p.has_api_key || p.id === 'local-openai');
  const unconfigured = providers.filter((p) => !p.has_api_key && p.id !== 'local-openai');

  return (
    <div className="flex flex-col gap-4">
      <div className="rounded-card border border-line bg-surface p-4">
        <div className="mb-3">
          <h2 className="text-ui font-semibold text-ink">共享供应商凭据池</h2>
          <p className="text-meta text-ink-3">
            在这里增改密钥、Base URL 或停用任意供应商，不会改变全局默认模型或任何智能体的现有绑定。
          </p>
        </div>

        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
          {configured.map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => pickProvider(item)}
              className={cn(
                'flex flex-col rounded-control border px-3 py-2 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
                active?.id === item.id ? 'border-accent-ring bg-accent-tint' : 'border-line bg-page hover:border-line-strong hover:bg-hover',
              )}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="truncate text-ui font-medium text-ink">{item.label}</span>
                <span
                  className={cn(
                    'shrink-0 rounded-chip px-1 text-meta',
                    item.disabled ? 'bg-orange-tint text-orange' : 'bg-green-tint text-green',
                  )}
                >
                  {item.disabled ? '已停用' : '已配置'}
                </span>
              </div>
              <span className="truncate font-mono text-meta text-ink-3">
                {item.default_model || item.id}
                {item.is_global_default || item.is_project_default ? ' · 全局默认' : ''}
              </span>
            </button>
          ))}
        </div>

        {unconfigured.length > 0 ? (
          <div className="mt-3 border-t border-line-soft pt-3">
            <button
              type="button"
              onClick={() => setShowUnconfigured((v) => !v)}
              className="rounded-chip px-1 py-0.5 text-meta font-medium text-ink-2 transition-colors hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              {showUnconfigured ? '收起未配置供应商' : `配置更多供应商（${unconfigured.length} 家）`}
            </button>
            {showUnconfigured ? (
              <div className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-3">
                {unconfigured.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => pickProvider(item)}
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

      {active ? (
        <div className="rounded-card border border-line bg-surface p-4">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-ui font-semibold text-ink">
                编辑供应商：{active.label}
              </h3>
              <p className="font-mono text-meta text-ink-3">{active.id}</p>
            </div>
            <div className="flex items-center gap-2">
              <Button size="xs" variant="quiet" disabled={busy} onClick={() => void handleToggleDisabled()}>
                {active.disabled ? '启用该供应商' : '停用该供应商'}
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
                aria-label="供应商 API 密钥"
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
                placeholder={active.has_api_key ? '输入新密钥以替换' : '输入 API Key'}
                className="h-9 rounded-control border border-line bg-field px-3 font-mono text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
              />
            </label>
            <label className="flex flex-col gap-1">
              <span className="text-meta font-medium text-ink-2">服务地址（Base URL）</span>
              <input
                aria-label="供应商 Base URL"
                value={baseUrl || active.base_url}
                onChange={(e) => setBaseUrl(e.target.value)}
                className="h-9 rounded-control border border-line bg-field px-3 font-mono text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
              />
            </label>
            <label className="flex flex-col gap-1">
              <span className="text-meta font-medium text-ink-2">默认模型</span>
              <div className="flex gap-1">
                <input
                  aria-label="供应商默认模型"
                  list={`pool-models-${active.id}`}
                  value={defaultModel || active.default_model}
                  onChange={(e) => setDefaultModel(e.target.value)}
                  className="h-9 min-w-0 flex-1 rounded-control border border-line bg-field px-3 font-mono text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
                />
                <datalist id={`pool-models-${active.id}`}>
                  {models.map((m) => <option key={m} value={m} />)}
                </datalist>
                <Button size="sm" variant="quiet" disabled={busy} onClick={() => void handleLoadModels()} aria-label="拉取模型清单">
                  <Refresh className="size-4" aria-hidden />
                </Button>
              </div>
            </label>
            <label className="flex flex-col gap-1">
              <span className="text-meta font-medium text-ink-2">默认超时（秒）</span>
              <input
                type="number"
                min={5}
                max={120}
                value={timeoutSec}
                onChange={(e) => setTimeoutSec(e.target.value)}
                className="h-9 rounded-control border border-line bg-field px-3 font-mono text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
              />
            </label>
          </div>

          <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-line-soft pt-3">
            <div className="flex items-center gap-2">
              <Button size="sm" variant="quiet" disabled={busy} onClick={() => void handleTest()}>
                测试连接
              </Button>
              {testVerdict ? (
                <span
                  role="status"
                  className={cn(
                    'rounded-chip px-2 py-0.5 text-meta font-medium',
                    testVerdict.startsWith('连接正常')
                      ? 'bg-green-tint text-green'
                      : testVerdict.startsWith('正在测试')
                        ? 'bg-inset text-ink-2'
                        : 'bg-orange-tint text-orange',
                  )}
                >
                  {testVerdict}
                </span>
              ) : null}
            </div>
            <Button size="sm" variant="accent" disabled={busy} onClick={() => void handleSave()}>
              {busy ? '保存中…' : '保存供应商配置'}
            </Button>
          </div>
        </div>
      ) : null}
    </div>
  );
}
