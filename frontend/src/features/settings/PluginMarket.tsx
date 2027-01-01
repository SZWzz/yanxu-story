import { useEffect, useRef } from 'react';
import { Button } from '../../components/ui/Button';
import { authorErrorDetail } from '../../lib/authorLabels';
import {
  firstInstallableVersion, marketSummary, marketVersion, type MarketPlugin, type MarketReview,
} from '../../services/marketplace';
import { PluginPermissions } from './PluginDetails';

export type MarketState =
  | { kind: 'loading' }
  | { kind: 'ready'; plugins: MarketPlugin[]; cached?: boolean }
  | { kind: 'failed'; detail: string };

interface MarketActions {
  review: MarketReview | null;
  busy: boolean;
  locked: boolean;
  sandboxAvailable: boolean;
  onInstall: (id: string, version: string, confirmed?: MarketReview) => void;
  onCancel: () => void;
}

function MarketRow({
  plugin, review, busy, locked, sandboxAvailable, onInstall, onCancel,
}: MarketActions & { plugin: MarketPlugin }) {
  const panel = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const wasReviewing = useRef(false);
  const reviewing = review?.id === plugin.id;
  useEffect(() => {
    if (reviewing) panel.current?.focus();
    else if (wasReviewing.current) trigger.current?.focus();
    wasReviewing.current = reviewing;
  }, [reviewing]);

  if (reviewing) return (
    <li className="py-2">
      <div
        ref={panel}
        tabIndex={-1}
        role="region"
        onKeyDown={event => {
          if (event.key !== 'Escape' || busy) return;
          event.preventDefault();
          event.stopPropagation();
          onCancel();
        }}
        aria-label="安装市场插件确认"
        className="min-w-0 space-y-2 rounded-control border border-line bg-surface p-3 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
      >
        <p className="break-words text-ui font-medium text-ink">
          {review.trusted ? `确认安装 ${review.name}` : `首次安装 ${review.name} 需要信任发布者`}
        </p>
        <p className="break-words text-meta text-ink-2">
          {review.publisher || '未知发布者'} · v{review.version}
          {review.runtime === 'declarative' ? ' · 纯内容包' : ' · Python 插件'}
        </p>
        <PluginPermissions permissions={review.permissions} />
        <p className="break-all font-mono text-meta text-ink-2" aria-label="发布者指纹">
          {review.fingerprint}
        </p>
        <div className="flex flex-wrap gap-2">
          <Button
            size="sm"
            variant="accent"
            disabled={locked || busy || (!sandboxAvailable && review.runtime === 'python')}
            onClick={() => onInstall(review.id, review.version, review)}
          >
            {busy ? '正在安装…' : review.trusted ? '确认安装' : '信任并安装'}
          </Button>
          <Button size="sm" variant="quiet" disabled={busy} onClick={onCancel}>取消</Button>
        </div>
      </div>
    </li>
  );

  const version = marketVersion(plugin);
  const runtime = firstInstallableVersion(plugin)?.runtime ?? plugin.runtime;
  const blocked = !sandboxAvailable && runtime === 'python';
  const current = plugin.installed && plugin.installed_version === version;
  const summary = marketSummary(plugin);
  return (
    <li className="flex flex-wrap items-center gap-x-3 gap-y-2 py-2.5">
      <div className="min-w-0 basis-full break-words sm:flex-1">
        <p className="text-ui font-medium text-ink">{plugin.name}</p>
        {summary ? <p className="mt-1 text-meta text-ink-2">{summary}</p> : null}
        <p className="mt-1 text-meta text-ink-3">
          {plugin.publisher || '未知发布者'}
          {version && (!plugin.installed || current) ? ` · v${version}` : ''}
          {plugin.installed_version && !current ? ` · 当前 v${plugin.installed_version}` : ''}
        </p>
        {version && !sandboxAvailable ? (
          <p className="mt-1 text-meta text-ink-2">
            {blocked ? '需要 Python 隔离，当前不可用' : runtime === 'declarative'
              ? '纯内容包，可直接使用' : '安装前将核对插件包，只允许纯内容包'}
          </p>
        ) : null}
      </div>
      {!version ? <span className="text-meta text-ink-3">暂无可用版本</span>
        : current ? <span className="rounded-chip bg-green-tint px-2 text-meta text-green">已安装</span>
          : (
            <Button
              ref={trigger}
              size="sm"
              variant="accent"
              disabled={locked || busy || blocked || review !== null}
              onClick={() => onInstall(plugin.id, version)}
            >
              {plugin.installed ? `更新至 v${version}` : '安装'}
            </Button>
          )}
    </li>
  );
}

export function PluginMarket({ state, ...actions }: MarketActions & { state: MarketState }) {
  return (
    <section aria-label="插件市场" data-testid="plugin-market" className="space-y-3 rounded-card border border-line bg-surface px-4 py-3">
      <header className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-ui font-semibold text-ink">官方插件</h3>
        <span className="text-meta text-ink-3">
          {state.kind === 'ready' ? (state.cached ? '离线缓存' : '官方目录') : '未配置市场时可手动安装 .yxplugin'}
        </span>
      </header>
      {state.kind === 'loading' ? <p role="status" className="text-ui text-ink-2">正在读取插件市场…</p> : null}
      {state.kind === 'failed' ? <p role="alert" className="text-ui text-red">{authorErrorDetail(state.detail)}</p> : null}
      {state.kind === 'ready' && state.plugins.length === 0 ? (
        <p className="text-ui text-ink-2">市场里还没有插件。</p>
      ) : null}
      {state.kind === 'ready' ? (
        <ul className="divide-y divide-line-soft">
          {state.plugins.map(plugin => <MarketRow key={plugin.id} plugin={plugin} {...actions} />)}
        </ul>
      ) : null}
    </section>
  );
}
