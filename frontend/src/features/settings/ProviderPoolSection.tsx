import { useCallback, useEffect, useState } from 'react';
import { Button } from '../../components/ui/Button';
import { cn } from '../../lib/utils';
import {
  SIMULATIONS_CHANGED_EVENT,
  fetchProvidersPool,
  type ProviderPoolItem,
} from '../../services/simulations';

/**
 * Multi-provider pool overview rendered at the top of `设置 › 模型供应商`.
 * Shows every known provider's non-secret configured state (never exposes API keys)
 * and lets authors jump straight into configuring/editing any provider below.
 */
export function ProviderPoolSection({
  projectId,
  activeProviderId,
  onSelectProvider,
  onOpenAgents,
}: {
  projectId: string;
  activeProviderId?: string | null;
  onSelectProvider: (providerId: string) => void;
  onOpenAgents?: () => void;
}) {
  const [providers, setProviders] = useState<ProviderPoolItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [showAll, setShowAll] = useState(false);

  const load = useCallback(async () => {
    const res = await fetchProvidersPool(projectId);
    if (res.kind === 'ok') setProviders(res.value.providers);
    setLoading(false);
  }, [projectId]);

  useEffect(() => {
    setLoading(true);
    void load();
  }, [load]);

  useEffect(() => {
    const onChanged = () => { void load(); };
    window.addEventListener(SIMULATIONS_CHANGED_EVENT, onChanged);
    return () => window.removeEventListener(SIMULATIONS_CHANGED_EVENT, onChanged);
  }, [load]);

  const configured = providers.filter((p) => p.configured);
  const unconfigured = providers.filter((p) => !p.configured);
  const visibleUnconfigured = showAll ? unconfigured : unconfigured.slice(0, 6);

  return (
    <section aria-label="共享供应商池" className="mb-6 flex flex-col gap-3 border-b border-line-soft pb-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 className="text-ui font-semibold text-ink">
            共享供应商池（<span className="font-mono">{configured.length}</span> 已配置）
          </h2>
          <p className="text-meta text-ink-3">
            API Key 按供应商加密保存在全局凭据池中；各智能体可在{' '}
            {onOpenAgents ? (
              <button
                type="button"
                onClick={onOpenAgents}
                className="font-medium text-accent-ink underline underline-offset-2 hover:opacity-80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                智能体 › AI 模型
              </button>
            ) : '「智能体 › AI 模型」'}
            {' '}独立选择供应商与模型。
          </p>
        </div>
      </div>

      {loading ? (
        <p className="text-meta text-ink-3">正在读取供应商状态…</p>
      ) : (
        <>
          {configured.length > 0 ? (
            <div className="flex flex-col">
              {configured.map((item) => {
                const selected = activeProviderId === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => onSelectProvider(item.id)}
                    className={cn(
                      'flex items-center gap-3 border-b border-line-soft px-1 py-2 text-left transition-colors last:border-b-0 hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
                      selected && 'bg-accent-tint',
                    )}
                  >
                    <span aria-hidden className="size-2 shrink-0 rounded-full bg-green" />
                    <span className="min-w-0 flex-1">
                      <span className="flex items-center gap-2">
                        <span className="truncate text-ui font-medium text-ink">{item.label}</span>
                        <span className="shrink-0 rounded-chip bg-green-tint px-1.5 text-meta font-medium text-green">
                          已配置
                        </span>
                        {item.is_project_default ? (
                          <span className="shrink-0 rounded-chip bg-accent-tint px-1.5 text-meta font-medium text-accent-ink">
                            默认
                          </span>
                        ) : null}
                      </span>
                      <span className="block truncate font-mono text-meta text-ink-3">
                        {item.default_model || item.id}
                      </span>
                    </span>
                    <span className="shrink-0 text-meta font-medium text-accent-ink">编辑</span>
                  </button>
                );
              })}
            </div>
          ) : (
            <p className="rounded-control bg-inset px-3 py-2 text-meta text-ink-3">
              尚未配置需要密钥的供应商；可点击下方任意供应商卡片填入 API Key。
            </p>
          )}

          {unconfigured.length > 0 ? (
            <div className="flex flex-col gap-2 border-t border-line-soft pt-3">
              <div className="flex items-center justify-between">
                <span className="text-meta font-medium text-ink-2">添加或配置更多供应商</span>
                {unconfigured.length > 6 ? (
                  <Button size="sm" variant="secondary" onClick={() => setShowAll((v) => !v)}>
                    {showAll ? '收起' : `显示全部（${unconfigured.length}）`}
                  </Button>
                ) : null}
              </div>
              <div className="flex flex-col">
                {visibleUnconfigured.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => onSelectProvider(item.id)}
                    className={cn(
                      'flex items-center gap-3 border-b border-line-soft px-2 py-2 text-left transition-colors last:border-b-0 hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
                      activeProviderId === item.id && 'bg-accent-tint',
                    )}
                  >
                    <span className="min-w-0 flex-1 truncate text-ui font-medium text-ink">{item.label}</span>
                    <span className="min-w-0 flex-1 truncate font-mono text-meta text-ink-3">{item.default_model || item.id}</span>
                    <span className="shrink-0 text-meta font-medium text-ink-3">配置</span>
                  </button>
                ))}
              </div>
            </div>
          ) : null}
        </>
      )}
    </section>
  );
}
