import { useCallback, useEffect, useRef, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { storyEntityKindLabel } from '../story/storyLabels';
import { PluginSettingsForm } from './PluginSettingsForm';
import { SettingsDetails } from './SettingsDetails';
import { authorErrorDetail } from '../../lib/authorLabels';
import { fetchMarketplace, installMarketplacePlugin, marketSummary, marketVersion, type MarketPlugin } from '../../services/marketplace';
import {
  fetchPlugins,
  installPlugin,
  inspectPlugin,
  togglePlugin,
  uninstallPlugin,
  type PluginInspection,
  type PluginSummary,
} from '../../services/plugins';

type ListState =
  | { kind: 'loading' }
  | {
      kind: 'ready';
      plugins: PluginSummary[];
      sandboxAvailable: boolean;
      sandboxUnavailableReason: string | null;
    }
  | { kind: 'unauthorized' }
  | { kind: 'failed'; detail: string };

const PERMISSION_LABELS: Record<string, string> = {
  'notes:read': '读取正文',
  'notes:write': '改写正文',
  network: '联网',
  storage: '插件自己的数据',
  log: '记录运行日志',
  'provider:read': '读取模型服务密钥',
};

function notifyPluginsChanged(): void {
  window.dispatchEvent(new Event('storyide:plugins-changed'));
}

function permissionLabel(permission: string): string {
  return PERMISSION_LABELS[permission] ?? permission;
}

function materialBaseKindLabel(baseKind: string): string {
  if (baseKind === 'generic') return '通用资料';
  return storyEntityKindLabel(baseKind);
}

function failureText(detail: string): string {
  if (detail === 'network') return '本地服务没有响应，插件状态暂时读不到。';
  return `无法读取插件列表。${authorErrorDetail(detail)}`;
}

/**
 * 设置 → 插件（2026-12-14）。
 *
 * 安装的是签名 `.yxplugin` 包：先 inspect 让作者看清发布者指纹与权限，再决定是否
 * 信任并安装。插件在独立子进程里运行，停用/卸载立即生效，不需要重启应用。
 */
export function PluginsSettingsPanel() {
  const [state, setState] = useState<ListState>({ kind: 'loading' });
  const [reload, setReload] = useState(0);
  const [pendingId, setPendingId] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [review, setReview] = useState<{ file: File; inspection: PluginInspection } | null>(null);
  const [inspecting, setInspecting] = useState(false);
  const [installing, setInstalling] = useState(false);
  const [uninstallFor, setUninstallFor] = useState<string | null>(null);
  const [settingsFor, setSettingsFor] = useState<string | null>(null);
  const [marketOpen, setMarketOpen] = useState(false);
  const [marketState, setMarketState] = useState<{ kind: 'loading' } | { kind: 'ready'; plugins: MarketPlugin[]; cached?: boolean } | { kind: 'failed'; detail: string }>({ kind: 'loading' });
  const [marketReview, setMarketReview] = useState<MarketPlugin | null>(null);
  const [marketInstalling, setMarketInstalling] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const inspectRequestIdRef = useRef(0);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      inspectRequestIdRef.current += 1;
    };
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    let live = true;
    setState({ kind: 'loading' });
    void fetchPlugins(controller.signal)
      .then((result) => {
        if (!live) return;
        if (result.kind === 'ok') {
          setState({
            kind: 'ready',
            plugins: result.plugins,
            sandboxAvailable: result.sandboxAvailable !== false,
            sandboxUnavailableReason: result.sandboxUnavailableReason ?? null,
          });
        }
        else if (result.kind === 'unauthorized') setState({ kind: 'unauthorized' });
        else setState({ kind: 'failed', detail: result.detail });
      })
      .catch((error: unknown) => {
        if (!live || (error as Error)?.name === 'AbortError') return;
        setState({ kind: 'failed', detail: 'network' });
      });
    return () => {
      live = false;
      controller.abort();
    };
  }, [reload]);

  useEffect(() => {
    if (!marketOpen) return;
    const controller = new AbortController();
    let live = true;
    setMarketState({ kind: 'loading' });
    void fetchMarketplace(controller.signal)
      .then((result) => {
        if (!live) return;
        if (result.kind === 'ok') {
          setMarketState({ kind: 'ready', plugins: result.catalog.plugins, cached: result.catalog.cached });
        } else if (result.kind === 'unauthorized') {
          setMarketState({ kind: 'failed', detail: '需要登录后才能浏览插件市场。' });
        } else {
          setMarketState({ kind: 'failed', detail: result.detail });
        }
      })
      .catch(() => {
        if (!live) return;
        setMarketState({ kind: 'failed', detail: '插件市场读取失败。' });
      });
    return () => {
      live = false;
      controller.abort();
    };
  }, [marketOpen]);

  const installFromMarket = async (plugin: MarketPlugin, trust: boolean) => {
    const version = marketVersion(plugin);
    if (!version || marketInstalling) return;
    setMarketInstalling(true);
    setNotice(null);
    const result = await installMarketplacePlugin(plugin.id, version, trust);
    setMarketInstalling(false);
    if (result.kind === 'ok') {
      setMarketReview(null);
      setNotice(`已安装 ${plugin.name}。`);
      setMarketState((current) => current.kind === 'ready'
        ? {
            kind: 'ready',
            plugins: current.plugins.map((row) => row.id === plugin.id
              ? { ...row, installed: true, installed_version: result.installed.version }
              : row),
          }
        : current);
      notifyPluginsChanged();
      setReload((value) => value + 1);
      return;
    }
    if (result.kind === 'untrusted') {
      setMarketReview({
        ...plugin,
        publisher: result.publisher || plugin.publisher,
        publisher_fingerprint: result.fingerprint || plugin.publisher_fingerprint,
      } as MarketPlugin);
      return;
    }
    if (result.kind === 'unauthorized') {
      setState({ kind: 'unauthorized' });
      return;
    }
    setNotice(authorErrorDetail(result.detail));
  };

  const switchPlugin = useCallback(async (plugin: PluginSummary) => {
    if (pendingId !== null) return;
    setPendingId(plugin.id);
    setNotice(null);
    const result = await togglePlugin(plugin.id, !plugin.enabled);
    setPendingId(null);
    if (result.kind === 'ok') {
      setState((current) => current.kind === 'ready'
        ? {
            ...current,
            plugins: current.plugins.map((row) => row.id === plugin.id
              ? { ...row, enabled: result.enabled }
              : row),
          }
        : current);
      // Slots and pages disappear/appear immediately when a plugin is switched.
      notifyPluginsChanged();
      return;
    }
    if (result.kind === 'unauthorized') {
      setState({ kind: 'unauthorized' });
      return;
    }
    setNotice(`未能确认插件状态，请刷新列表。${authorErrorDetail(result.detail)}`);
  }, [pendingId]);

  const chooseFile = async (file: File | null) => {
    if (!file) return;
    const requestId = inspectRequestIdRef.current + 1;
    inspectRequestIdRef.current = requestId;
    setInspecting(true);
    setNotice(null);
    setReview(null);
    const result = await inspectPlugin(file);
    if (!mountedRef.current || inspectRequestIdRef.current !== requestId) return;
    setInspecting(false);
    if (result.kind === 'ok') {
      setReview({ file, inspection: result.inspection });
      return;
    }
    if (result.kind === 'unauthorized') {
      setState({ kind: 'unauthorized' });
      return;
    }
    setNotice(authorErrorDetail(result.detail));
  };

  const confirmInstall = async () => {
    if (!review || installing) return;
    setInstalling(true);
    setNotice(null);
    const result = await installPlugin(review.file, review.inspection.fingerprint, !review.inspection.trusted);
    setInstalling(false);
    if (result.kind === 'ok') {
      setState((current) => ({
        kind: 'ready',
        plugins: result.plugins,
        sandboxAvailable: current.kind === 'ready' ? current.sandboxAvailable : true,
        sandboxUnavailableReason: current.kind === 'ready' ? current.sandboxUnavailableReason : null,
      }));
      setNotice(`已安装 ${review.inspection.manifest.name}。`);
      setReview(null);
      notifyPluginsChanged();
      return;
    }
    if (result.kind === 'unauthorized') {
      setState({ kind: 'unauthorized' });
      return;
    }
    setNotice(authorErrorDetail(result.detail));
  };

  const confirmUninstall = async (plugin: PluginSummary) => {
    setPendingId(plugin.id);
    setNotice(null);
    const result = await uninstallPlugin(plugin.id);
    setPendingId(null);
    setUninstallFor(null);
    if (result.kind === 'ok') {
      setState((current) => ({
        kind: 'ready',
        plugins: result.plugins,
        sandboxAvailable: current.kind === 'ready' ? current.sandboxAvailable : true,
        sandboxUnavailableReason: current.kind === 'ready' ? current.sandboxUnavailableReason : null,
      }));
      setNotice(`已卸载 ${plugin.name}。`);
      notifyPluginsChanged();
      return;
    }
    if (result.kind === 'unauthorized') {
      setState({ kind: 'unauthorized' });
      return;
    }
    setNotice(authorErrorDetail(result.detail));
  };

  return (
    <section aria-label="插件" className="space-y-6" data-testid="plugins-settings">
      <header className="flex flex-wrap items-center gap-3">
        <div className="min-w-0">
          <h2 className="text-title font-semibold text-ink">插件</h2>
        </div>
        <div className="ml-auto flex items-center gap-2">
          <input
            ref={fileInput}
            type="file"
            accept=".yxplugin,application/zip"
            aria-label="选择插件包"
            className="hidden"
            onChange={(event) => {
              const file = event.target.files?.[0] ?? null;
              event.target.value = '';
              void chooseFile(file);
            }}
          />
          <Button size="sm" variant="secondary" onClick={() => setMarketOpen((open) => !open)}>
            {marketOpen ? '收起插件市场' : '发现插件'}
          </Button>
          <Button
            size="sm"
            variant="accent"
            disabled={inspecting}
            onClick={() => fileInput.current?.click()}
          >
            {inspecting ? '正在校验插件包…' : '安装插件'}
          </Button>
          <Button
            size="sm"
            variant="secondary"
            disabled={state.kind === 'loading'}
            onClick={() => setReload((value) => value + 1)}
          >
            刷新列表
          </Button>
        </div>
      </header>

      {state.kind === 'ready' && !state.sandboxAvailable ? (
        <div
          role="alert"
          data-testid="plugin-sandbox-unavailable-banner"
          className="rounded-card border border-orange/40 bg-orange-tint px-4 py-3 text-ui text-orange"
        >
          此设备暂时无法安全运行 Python 插件，其他插件仍可安装和使用。
          {state.sandboxUnavailableReason ? (
            <SettingsDetails title="查看限制原因">{state.sandboxUnavailableReason}</SettingsDetails>
          ) : null}
        </div>
      ) : null}

      {marketOpen ? (
        <section aria-label="插件市场" data-testid="plugin-market" className="space-y-3 rounded-card border border-line bg-surface px-4 py-3">
          <header className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-ui font-semibold text-ink">官方插件</h3>
            <span className="text-meta text-ink-3">
              {marketState.kind === 'ready' ? (marketState.cached ? '离线缓存' : '官方目录') : '未配置市场时可手动安装 .yxplugin'}
            </span>
          </header>
          {marketState.kind === 'loading' ? <p role="status" className="text-ui text-ink-2">正在读取插件市场…</p> : null}
          {marketState.kind === 'failed' ? <p role="alert" className="text-ui text-red">{authorErrorDetail(marketState.detail)}</p> : null}
          {marketState.kind === 'ready' && marketState.plugins.length === 0 ? (
            <p className="text-ui text-ink-2">市场里还没有插件。</p>
          ) : null}
          {marketState.kind === 'ready' ? (
            <ul className="divide-y divide-line-soft">
              {marketState.plugins.map((plugin) => (
                <li key={plugin.id} className="flex flex-wrap items-center gap-3 py-2.5">
                  <div className="min-w-0 flex-1">
                    <p className="text-ui font-medium text-ink">{plugin.name}</p>
                    <p className="mt-1 text-meta text-ink-2">{marketSummary(plugin)}</p>
                    <p className="mt-1 text-meta text-ink-3">
                      {plugin.publisher || '未知发布者'} · v{marketVersion(plugin) || '—'}
                      {plugin.installed ? ` · 已安装 ${plugin.installed_version || ''}` : ''}
                    </p>
                  </div>
                  {plugin.installed && plugin.installed_version === marketVersion(plugin) ? (
                    <span className="rounded-chip bg-green-tint px-2 text-meta text-green">已安装</span>
                  ) : (
                    <Button
                      size="sm"
                      variant="accent"
                      disabled={marketInstalling || (state.kind === 'ready' && !state.sandboxAvailable)}
                      onClick={() => void installFromMarket(plugin, false)}
                    >
                      {plugin.installed ? `更新至 v${marketVersion(plugin)}` : '安装'}
                    </Button>
                  )}
                </li>
              ))}
            </ul>
          ) : null}
          {marketReview ? (
            <div role="region" aria-label="安装市场插件确认" className="space-y-2 rounded-control bg-inset px-3 py-2.5">
              <p className="text-ui text-ink">首次安装 {marketReview.name} 需要信任发布者</p>
              <p className="break-all font-mono text-meta text-ink-2">{marketReview.publisher_fingerprint}</p>
              <div className="flex flex-wrap gap-2">
                <Button size="xs" variant="accent" disabled={marketInstalling} onClick={() => void installFromMarket(marketReview, true)}>
                  {marketInstalling ? '正在安装…' : '信任并安装'}
                </Button>
                <Button size="xs" variant="quiet" onClick={() => setMarketReview(null)}>取消</Button>
              </div>
            </div>
          ) : null}
        </section>
      ) : null}

      {notice ? <p role="status" className="text-ui text-ink-2">{notice}</p> : null}

      {inspecting ? (
        <p role="status" data-testid="plugin-inspecting" className="text-ui text-ink-2">
          正在读取并校验插件包…
        </p>
      ) : null}

      {review ? (() => {
        const isDeclarativeReview = review.inspection.manifest.runtime === 'declarative';
        const reviewBlockedBySandbox = state.kind === 'ready' && !state.sandboxAvailable && !isDeclarativeReview;
        return (
        <section
          role="region"
          aria-label="安装插件确认"
          data-testid="plugin-install-review"
          className="space-y-3 rounded-card border border-line bg-surface px-4 py-3"
        >
          <header className="flex flex-wrap items-start justify-between gap-2">
            <div className="min-w-0">
              <h3 className="text-ui font-semibold text-ink">
                {review.inspection.manifest.name}{' '}
                <span className="font-normal text-ink-3">v{review.inspection.manifest.version.replace(/^[vV]/, '')}</span>
              </h3>
              <p className="mt-1 text-ui text-ink-2">发布者：{review.inspection.manifest.publisher || '未注明'}</p>
            </div>
            <span
              className={
                review.inspection.trusted
                  ? 'rounded-chip bg-green-tint px-2 text-meta text-green'
                  : 'rounded-chip bg-orange-tint px-2 text-meta text-orange'
              }
            >
              {review.inspection.trusted ? '发布者已信任' : '新发布者'}
            </span>
          </header>
          <dl className="grid gap-2 text-ui">
            <div>
              <dt className="text-meta text-ink-3">公钥指纹</dt>
              <dd className="break-all font-mono text-meta text-ink-2" data-testid="plugin-fingerprint">
                {review.inspection.fingerprint}
              </dd>
            </div>
            <div>
              <dt className="text-meta text-ink-3">申请权限</dt>
              <dd className="mt-1 flex flex-wrap gap-2">
                {review.inspection.manifest.permissions.length === 0 ? (
                  <span className="text-meta text-ink-3">没有申请额外权限</span>
                ) : review.inspection.manifest.permissions.map((permission) => (
                  <span key={permission} className="rounded-chip bg-inset px-2 text-meta text-ink-2">
                    {permissionLabel(permission)}
                  </span>
                ))}
              </dd>
            </div>
          </dl>
          {isDeclarativeReview ? (
            <p className="text-meta text-ink-3">此插件无需运行 Python 代码，安装后即可使用。</p>
          ) : reviewBlockedBySandbox ? (
            <p
              role="alert"
              data-testid="plugin-python-sandbox-block"
              className="rounded-control border border-orange/40 bg-orange-tint px-3 py-2 text-meta text-orange"
            >
              此插件需要运行 Python 代码。当前系统的安全隔离功能不可用，暂时无法安装或启用。
            </p>
          ) : null}
          {review.inspection.manifest.mountedSkills?.length ? (
            <div>
              <p className="text-meta text-ink-3">随附技能（只读）</p>
              <ul className="mt-1 space-y-1 text-ui text-ink-2" data-testid="plugin-review-skills">
                {review.inspection.manifest.mountedSkills.map((item) => (
                  <li key={item.path}>{item.title || item.name} · <span className="font-mono text-meta">{item.path}</span></li>
                ))}
              </ul>
            </div>
          ) : null}
          {review.inspection.manifest.mountedKnowledge?.length ? (
            <div>
              <p className="text-meta text-ink-3">只读知识库</p>
              <ul className="mt-1 space-y-1 text-ui text-ink-2" data-testid="plugin-review-knowledge">
                {review.inspection.manifest.mountedKnowledge.map((item) => (
                  <li key={item.path}>{item.title || item.name} · <span className="font-mono text-meta">{item.path}</span></li>
                ))}
              </ul>
            </div>
          ) : null}
          {review.inspection.manifest.materialTypes?.length ? (
            <div>
              <p className="text-meta text-ink-3">资料类型模板</p>
              <ul className="mt-1 space-y-1 text-ui text-ink-2" data-testid="plugin-review-material-types">
                {review.inspection.manifest.materialTypes.map((item) => (
                  <li key={item.key}>{item.label}（{materialBaseKindLabel(item.base_kind)}，{item.fields.length} 个字段）</li>
                ))}
              </ul>
            </div>
          ) : null}
          {review.inspection.manifest.blueprintFields?.length ? (
            <div>
              <p className="text-meta text-ink-3">章节蓝图新增栏目</p>
              <ul className="mt-1 space-y-1 text-ui text-ink-2" data-testid="plugin-review-blueprint-fields">
                {review.inspection.manifest.blueprintFields.map((item) => (
                  <li key={item.key}>{item.label} · <span className="font-mono text-meta">{item.key}</span></li>
                ))}
              </ul>
            </div>
          ) : null}
          <div className="flex flex-wrap items-center gap-2">
            <Button
              size="sm"
              variant="accent"
              disabled={installing || reviewBlockedBySandbox}
              onClick={() => void confirmInstall()}
            >
              {installing ? '正在安装…' : review.inspection.trusted ? '安装' : '信任并安装'}
            </Button>
            <Button size="sm" variant="quiet" disabled={installing} onClick={() => setReview(null)}>
              取消
            </Button>
          </div>
        </section>
        );
      })() : null}

      {state.kind === 'loading' ? (
        <p role="status" className="text-ui text-ink-2">正在读取插件…</p>
      ) : state.kind === 'unauthorized' ? (
        <p role="alert" className="text-ui text-red">登录状态已失效，请重新登录后再管理插件。</p>
      ) : state.kind === 'failed' ? (
        <div className="flex flex-wrap items-center gap-3">
          <p role="alert" className="text-ui text-red">{failureText(state.detail)}</p>
          <Button size="sm" variant="quiet" onClick={() => setReload((value) => value + 1)}>
            重试
          </Button>
        </div>
      ) : state.plugins.length === 0 ? (
        <div className="rounded-card border border-dashed border-line bg-inset/40 px-5 py-8 text-center text-ui text-ink-2" data-testid="plugins-empty">
          <p className="font-medium text-ink">还没有安装插件</p>
          <p className="mt-1 text-meta text-ink-3">
            点击右上角「安装插件」导入本地 <code className="rounded-chip bg-surface px-1 font-mono text-meta text-ink-2">.yxplugin</code> 包，或先点击「发现插件」查看官方扩展。
          </p>
        </div>
      ) : (
        <ul className="divide-y divide-line-soft border-y border-line-soft" aria-label="已安装的插件">
          {state.plugins.map((plugin) => {
            const pending = pendingId === plugin.id;
            const failed = plugin.enabled && plugin.error;
            const isDeclarative = plugin.runtime === 'declarative';
            // A plugin with its own settings page keeps its settings there,
            // below the page content, instead of duplicating them here.
            const hasSettingsPage = plugin.pages?.some((page) => page.nav === 'settings') ?? false;
            return (
              <li
                key={plugin.id}
                data-testid="plugin-row"
                className="space-y-2 py-3"
              >
                <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
                  <div className="min-w-0 flex-1">
                    <p className="flex flex-wrap items-center gap-2 text-ui font-medium text-ink">
                      <span className="break-words">{plugin.name}</span>
                      <span
                        className={
                          failed
                            ? 'rounded-chip bg-orange-tint px-1.5 text-meta font-normal text-orange'
                            : plugin.enabled
                              ? 'rounded-chip bg-green-tint px-1.5 text-meta font-normal text-green'
                              : 'rounded-chip bg-inset px-1.5 text-meta font-normal text-ink-3'
                        }
                      >
                        {failed ? '启用失败' : plugin.enabled ? '已启用' : '已停用'}
                      </span>
                    </p>
                    <p className="mt-1 break-all font-mono text-meta text-ink-3">
                      {plugin.id}
                      {plugin.version ? ` · v${plugin.version.replace(/^[vV]/, '')}` : ''}
                      {plugin.publisher ? ` · ${plugin.publisher}` : ''}
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    <Button
                      size="sm"
                      variant={plugin.enabled ? 'secondary' : 'accent'}
                      disabled={pending || pendingId !== null || (!plugin.enabled && !state.sandboxAvailable && !isDeclarative)}
                      aria-label={`${plugin.enabled ? '停用' : '启用'} ${plugin.name}`}
                      onClick={() => void switchPlugin(plugin)}
                    >
                      {pending ? '正在保存…' : plugin.enabled ? '停用' : '启用'}
                    </Button>
                    {!hasSettingsPage && plugin.settingsSchema?.properties
                      && Object.keys(plugin.settingsSchema.properties).length > 0 ? (
                      <Button
                        size="sm"
                        variant="quiet"
                        disabled={pending || pendingId !== null}
                        aria-label={`${plugin.name} 设置`}
                        onClick={() => setSettingsFor(settingsFor === plugin.id ? null : plugin.id)}
                      >
                        设置
                      </Button>
                    ) : null}
                    <Button
                      size="sm"
                      variant="quiet"
                      disabled={pending || pendingId !== null}
                      aria-label={`卸载 ${plugin.name}`}
                      onClick={() => setUninstallFor(uninstallFor === plugin.id ? null : plugin.id)}
                    >
                      卸载
                    </Button>
                  </div>
                </div>
                {failed ? <p className="text-meta text-orange">{authorErrorDetail(plugin.error)}</p> : null}
                {!hasSettingsPage && settingsFor === plugin.id && plugin.settingsSchema ? (
                  <PluginSettingsForm
                    pluginId={plugin.id}
                    pluginName={plugin.name}
                    schema={plugin.settingsSchema}
                    onClose={() => setSettingsFor(null)}
                  />
                ) : null}
                {uninstallFor === plugin.id ? (
                  <div className="flex flex-wrap items-center gap-2 rounded-control bg-inset px-3 py-2 text-ui text-ink-2">
                    <span>卸载会删除插件包和插件保存的数据。确定卸载吗？</span>
                    <Button
                      size="xs"
                      variant="danger"
                      disabled={pending}
                      onClick={() => void confirmUninstall(plugin)}
                    >
                      确认卸载
                    </Button>
                    <Button size="xs" variant="quiet" onClick={() => setUninstallFor(null)}>
                      取消
                    </Button>
                  </div>
                ) : null}
              </li>
            );
          })}
        </ul>
      )}

    </section>
  );
}
