import { authorErrorDetail } from '../../lib/authorLabels';
import { useEffect, useRef, useState } from 'react';

import { fetchPlugins, type PluginPageSummary } from '../../services/plugins';
import type { WorkspaceSection } from '../../domain/workspace';
import { useThemeStore } from '../../state/theme';

interface Props {
  section: WorkspaceSection;
  projectId: string;
}

type PageState =
  | { kind: 'loading' }
  | { kind: 'ready'; page: PluginPageSummary; pluginName: string; data: PageData }
  | { kind: 'missing' }
  | { kind: 'failed'; detail: string };

interface PageData {
  markdown?: unknown;
  items?: unknown;
  cards?: unknown;
}

interface ListItem { title?: unknown; subtitle?: unknown; meta?: unknown }
interface Card { label?: unknown; value?: unknown; hint?: unknown }

export type PluginBridgeResult =
  | { ok: true; result: Record<string, unknown> }
  | { ok: false; error: string };

/** The only actions an iframe page may request from the host. */
export function pluginBridgeResponse(action: unknown, projectId: string): PluginBridgeResult {
  if (action === 'get_theme') {
    return { ok: true, result: { theme: useThemeStore.getState().resolved } };
  }
  if (action === 'get_context') {
    return {
      ok: true,
      result: { projectId, theme: useThemeStore.getState().resolved },
    };
  }
  return { ok: false, error: 'unsupported_action' };
}

function splitSection(section: WorkspaceSection): { pluginId: string; pageId: string } | null {
  if (!section.startsWith('plugin:')) return null;
  const [, pluginId, pageId] = section.split(':');
  if (!pluginId || !pageId) return null;
  return { pluginId, pageId };
}

/**
 * Host for a declarative plugin page.
 *
 * The plugin supplies data only; the host owns layout, theme, focus and the error
 * boundary. Arbitrary plugin HTML/JS belongs to the iframe phase, not here.
 */
export function PluginPageHost({ section, projectId }: Props) {
  const [state, setState] = useState<PageState>({ kind: 'loading' });
  const iframeRef = useRef<HTMLIFrameElement | null>(null);

  useEffect(() => {
    const target = splitSection(section);
    if (!target) {
      setState({ kind: 'missing' });
      return;
    }
    let live = true;
    setState({ kind: 'loading' });
    void fetchPlugins().then(async (result) => {
      if (!live) return;
      if (result.kind !== 'ok') {
        setState({ kind: 'failed', detail: '插件列表读取失败。' });
        return;
      }
      const plugin = result.plugins.find((row) => row.id === target.pluginId);
      const page = plugin?.pages?.find((row) => row.id === target.pageId);
      if (!plugin || !page) {
        setState({ kind: 'missing' });
        return;
      }
      if (page.layout.kind === 'iframe') {
        setState({ kind: 'ready', page, pluginName: plugin.name, data: {} });
        return;
      }
      let response: Response;
      try {
        response = await fetch(
          `/api/plugins/${encodeURIComponent(target.pluginId)}/page/${encodeURIComponent(target.pageId)}?project_id=${encodeURIComponent(projectId)}`,
          { credentials: 'same-origin', headers: { accept: 'application/json' } },
        );
      } catch {
        if (!live) return;
        setState({ kind: 'failed', detail: '本地服务没有响应。' });
        return;
      }
      if (!live) return;
      if (!response.ok) {
        setState({ kind: 'failed', detail: `无法打开插件页面。${authorErrorDetail(`http_${response.status}`)}。` });
        return;
      }
      const data = (await response.json().catch(() => null)) as PageData | null;
      if (!live) return;
      if (!data || typeof data !== 'object') {
        setState({ kind: 'failed', detail: '页面数据格式无法识别。' });
        return;
      }
      setState({ kind: 'ready', page, pluginName: plugin.name, data });
    });
    return () => {
      live = false;
    };
  }, [projectId, section]);

  useEffect(() => {
    if (state.kind !== 'ready' || state.page.layout.kind !== 'iframe') return;
    const onMessage = (event: MessageEvent) => {
      const frame = iframeRef.current;
      if (!frame || event.source !== frame.contentWindow) return;
      const data = event.data as Record<string, unknown> | null;
      if (!data || data.type !== 'plugin:request' || typeof data.id !== 'string') return;
      const response = pluginBridgeResponse(data.action, projectId);
      (event.source as WindowProxy).postMessage(
        { type: 'plugin:response', id: data.id, ...response },
        '*',
      );
    };
    window.addEventListener('message', onMessage);
    return () => window.removeEventListener('message', onMessage);
  }, [projectId, state]);

  if (state.kind === 'loading') {
    return <p role="status" className="p-6 text-ui text-ink-2">正在读取插件页面…</p>;
  }
  if (state.kind === 'missing') {
    return (
      <section aria-label="插件页面" className="p-6 text-ui text-ink-2">
        <p>这个插件页面已不存在。</p>
        <p className="mt-1 text-meta text-ink-3">插件可能被停用或卸载；入口已移除。</p>
      </section>
    );
  }
  if (state.kind === 'failed') {
    return <p role="alert" className="p-6 text-ui text-red">{authorErrorDetail(state.detail)}</p>;
  }

  const { page, pluginName, data } = state;
  if (page.layout.kind === 'iframe') {
    const target = splitSection(section);
    const entry = typeof page.layout.entry === 'string'
      ? page.layout.entry
      : `pages/${page.id}/index.html`;
    const source = `/api/plugins/${encodeURIComponent(target?.pluginId ?? '')}/${entry}?project_id=${encodeURIComponent(projectId)}`;
    return (
      <section aria-label={`${pluginName} · ${page.title}`} className="flex h-full min-h-0 flex-col">
        {/* An iframe page ships its own document and header, so the host adds
            no title bar of its own; the section/iframe labels keep the page
            identifiable to assistive tech. */}
        <iframe
          ref={iframeRef}
          title={`${pluginName} · ${page.title}`}
          src={source}
          // No allow-same-origin: the page gets an opaque origin and cannot read the
          // host DOM, cookies or storage. It can only post whitelisted requests.
          sandbox="allow-scripts"
          className="min-h-0 w-full flex-1 border-0 bg-surface"
        />
      </section>
    );
  }
  return (
    <section aria-label={`${pluginName} · ${page.title}`} className="h-full overflow-auto p-6">
      <header className="mb-4">
        <h1 className="text-title font-semibold text-ink">{page.title}</h1>
        <p className="mt-1 text-meta text-ink-3">{pluginName}</p>
      </header>
      {page.layout.kind === 'markdown' ? (
        <pre className="whitespace-pre-wrap font-sans text-ui leading-relaxed text-ink-2">
          {typeof data.markdown === 'string' ? data.markdown : '没有内容。'}
        </pre>
      ) : page.layout.kind === 'dashboard' ? (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {(Array.isArray(data.cards) ? data.cards : []).map((raw, index) => {
            const card = raw as Card;
            return (
              <article key={index} className="rounded-card bg-field px-4 py-3">
                <p className="text-meta text-ink-3">{String(card.label ?? '')}</p>
                <p className="mt-1 text-title font-semibold text-ink">{String(card.value ?? '')}</p>
                {card.hint ? <p className="mt-1 text-meta text-ink-3">{String(card.hint)}</p> : null}
              </article>
            );
          })}
          {!(Array.isArray(data.cards) && data.cards.length) ? (
            <p className="text-ui text-ink-2">还没有数据。</p>
          ) : null}
        </div>
      ) : (
        <ul className="divide-y divide-line-soft border-y border-line-soft">
          {(Array.isArray(data.items) ? data.items : []).map((raw, index) => {
            const item = raw as ListItem;
            return (
              <li key={index} className="flex flex-wrap items-baseline gap-x-3 gap-y-1 py-2.5">
                <span className="min-w-0 flex-1 text-ui text-ink">{String(item.title ?? '')}</span>
                {item.subtitle ? (
                  <span className="min-w-0 flex-[2] text-ui text-ink-2">{String(item.subtitle)}</span>
                ) : null}
                {item.meta ? <span className="text-meta text-ink-3">{String(item.meta)}</span> : null}
              </li>
            );
          })}
          {!(Array.isArray(data.items) && data.items.length) ? (
            <li className="py-3 text-ui text-ink-2">还没有数据。</li>
          ) : null}
        </ul>
      )}
    </section>
  );
}
