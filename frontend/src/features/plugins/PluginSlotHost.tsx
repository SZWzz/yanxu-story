import { useEffect, useRef, useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';

import {
  fetchPlugins,
  type PluginPageSummary,
  type PluginSlotSummary,
  type PluginSummary,
} from '../../services/plugins';
import { PluginPageHost } from './PluginPageHost';

export interface PluginSlotContribution {
  plugin: PluginSummary;
  slot: PluginSlotSummary;
}

/**
 * Find enabled plugins' contributions for one host slot.
 *
 * The manifest controls where a plugin may inject content; the host decides what a
 * slot looks like. Disabled plugins never reach this list, so turning a plugin off
 * removes its contribution without touching the host component.
 */
export async function fetchPluginSlots(slot: string): Promise<PluginSlotContribution[]> {
  const result = await fetchPlugins();
  if (result.kind !== 'ok') return [];
  return result.plugins
    .filter((plugin) => plugin.enabled)
    .flatMap((plugin) => (plugin.slots ?? [])
      .filter((contribution) => contribution.slot === slot)
      .map((contribution) => ({ plugin, slot: contribution })));
}

interface ReadoutPayload {
  text?: unknown;
  tone?: unknown;
  icon?: unknown;
  enabled?: unknown;
  parts?: unknown;
}

interface ReadoutPart {
  label: string;
  percent: number;
  tone: string;
}

function parseReadoutParts(value: unknown): ReadoutPart[] {
  if (!Array.isArray(value)) return [];
  return value.flatMap((item) => {
    if (!item || typeof item !== 'object') return [];
    const part = item as Record<string, unknown>;
    if (typeof part.label !== 'string' || typeof part.percent !== 'number' || !Number.isFinite(part.percent)) {
      return [];
    }
    const tone = part.tone === 'warn' || part.tone === 'error' || part.tone === 'ok' ? part.tone : 'ok';
    return [{ label: part.label, percent: part.percent, tone }];
  });
}

export interface PluginSlotProps {
  /** Host slot name, e.g. `composer.dock` or `settings.section`. */
  slot: 'composer.dock' | 'settings.section';
  projectId: string;
  /** Only render contributions from this plugin (used on the plugin's own page). */
  pluginId?: string;
  /** Hide contributions from these plugins (their settings live on their own page). */
  excludePluginIds?: string[];
  /** The plugin-owned settings form (only settings.section uses it). */
  renderSettings?: (contribution: PluginSlotContribution) => ReactNode;
  /** Refresh the server-side readout when this token changes. */
  refreshToken?: string | number;
  className?: string;
}

/**
 * Host for plugin contributions injected into an existing page.
 *
 * A `readout` slot renders plain text the plugin route returns; the text is never
 * interpreted as HTML and the route path comes from the signed manifest, not from
 * the browser. A `settings` slot delegates rendering to the host form component.
 * Nothing is rendered when no enabled plugin contributes to the slot.
 */
export function PluginSlotHost({
  slot,
  projectId,
  pluginId,
  excludePluginIds,
  renderSettings,
  refreshToken,
  className,
}: PluginSlotProps) {
  const [contributions, setContributions] = useState<PluginSlotContribution[]>([]);
  const [revision, setRevision] = useState(0);

  useEffect(() => {
    let live = true;
    const load = () => {
      void fetchPluginSlots(slot).then((next) => {
        if (live) setContributions(next);
      });
    };
    const reload = () => {
      load();
      setRevision((current) => current + 1);
    };
    load();
    window.addEventListener('storyide:plugins-changed', reload);
    return () => {
      live = false;
      window.removeEventListener('storyide:plugins-changed', load);
    };
  }, [slot]);

  const visible = contributions.filter((contribution) => (
    (!pluginId || contribution.plugin.id === pluginId)
    && !(excludePluginIds ?? []).includes(contribution.plugin.id)
  ));
  if (visible.length === 0) return null;

  const items = visible.map((contribution) => (
    <PluginSlotItem
      key={`${contribution.plugin.id}:${contribution.slot.id}`}
      contribution={contribution}
      projectId={projectId}
      renderSettings={renderSettings}
      refreshToken={`${refreshToken ?? ''}:${revision}`}
    />
  ));
  // A readout can hide itself (plugin setting off); render it without a wrapper
  // so the composer footer becomes empty and collapses via `empty:hidden`.
  if (slot === 'composer.dock') return <>{items}</>;
  return (
    <div className={className} data-plugin-slot={slot}>
      {items}
    </div>
  );
}

function PluginSlotItem({
  contribution,
  projectId,
  renderSettings,
  refreshToken,
}: {
  contribution: PluginSlotContribution;
  projectId: string;
  renderSettings?: (contribution: PluginSlotContribution) => ReactNode;
  refreshToken?: string | number;
}) {
  const { plugin, slot } = contribution;
  if (slot.layout.kind === 'settings') {
    return (
      <div data-plugin-slot-item={slot.id} aria-label={`${plugin.name} · ${slot.title}`}>
        {renderSettings ? renderSettings(contribution) : null}
      </div>
    );
  }
  if (slot.layout.kind === 'readout' && typeof slot.layout.route === 'string') {
    return (
      <PluginReadout
        plugin={plugin}
        slot={slot}
        route={slot.layout.route}
        projectId={projectId}
        refreshToken={refreshToken}
      />
    );
  }
  return null;
}

function popupPage(plugin: PluginSummary): PluginPageSummary | null {
  const pages = plugin.pages ?? [];
  return pages.find((page) => page.layout.kind === 'iframe' && page.nav === 'settings')
    ?? pages.find((page) => page.layout.kind === 'iframe')
    ?? null;
}

function IconBolt() {
  return (
    <svg
      width="14"
      height="14"
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth="1"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className="shrink-0 text-ink-3"
    >
      <path d="M8.9 1.5 3.2 9.2h4.1l-.9 5.3 6.4-8h-4.2l.3-5z" />
    </svg>
  );
}

function PluginReadout({
  plugin,
  slot,
  route,
  projectId,
  refreshToken,
}: {
  plugin: PluginSummary;
  slot: PluginSlotSummary;
  route: string;
  projectId: string;
  refreshToken?: string | number;
}) {
  const [state, setState] = useState<
    | { kind: 'loading' }
    | { kind: 'hidden' }
    | { kind: 'ready'; text: string; tone: string; icon: string | null; parts: ReadoutPart[] }
    | { kind: 'failed' }
  >({ kind: 'loading' });
  const [open, setOpen] = useState(false);
  const [popupStyle, setPopupStyle] = useState<{ left: number; bottom: number; height: number } | null>(null);
  const rootRef = useRef<HTMLSpanElement | null>(null);
  const popupRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    let live = true;
    let retryTimer: number | undefined;
    let retryDelay = 1000;
    function clearRetry() {
      if (retryTimer !== undefined) {
        window.clearTimeout(retryTimer);
        retryTimer = undefined;
      }
    }
    function scheduleRetry() {
      if (!live) return;
      clearRetry();
      retryTimer = window.setTimeout(load, retryDelay);
      retryDelay = Math.min(retryDelay * 2, 10_000);
    }
    function load() {
      const query = `?project_id=${encodeURIComponent(projectId)}${refreshToken === undefined ? '' : `&_=${encodeURIComponent(String(refreshToken))}`}`;
      void fetch(`/api/plugins/${encodeURIComponent(plugin.id)}${route}${query}`, {
        credentials: 'same-origin',
        headers: { accept: 'application/json' },
      }).then(async (response) => {
        if (!response.ok) {
          if (live) {
            setState({ kind: 'failed' });
            scheduleRetry();
          }
          return;
        }
        const payload = (await response.json().catch(() => null)) as ReadoutPayload | null;
        if (!live) return;
        if (payload?.enabled === false) {
          clearRetry();
          setState({ kind: 'hidden' });
          return;
        }
        const text = typeof payload?.text === 'string' ? payload.text.trim() : '';
        const tone = payload?.tone === 'warn' || payload?.tone === 'error' || payload?.tone === 'ok'
          ? payload.tone
          : 'neutral';
        if (!text) {
          setState({ kind: 'failed' });
          scheduleRetry();
          return;
        }
        clearRetry();
        retryDelay = 1000;
        setState({
          kind: 'ready',
          text,
          tone,
          icon: payload?.icon === 'bolt' ? 'bolt' : null,
          parts: parseReadoutParts(payload?.parts),
        });
      }).catch(() => {
        if (live) {
          setState({ kind: 'failed' });
          scheduleRetry();
        }
      });
    }
    setState({ kind: 'loading' });
    load();
    // The plugin refreshes its own snapshot in the background; one minute keeps
    // the dock close to current without making every composer keystroke a request.
    const timer = window.setInterval(load, 60_000);
    return () => {
      live = false;
      window.clearInterval(timer);
      clearRetry();
    };
  }, [plugin.id, route, projectId, refreshToken]);

  useEffect(() => {
    if (!open) return undefined;
    const onPointerDown = (event: PointerEvent) => {
      const root = rootRef.current;
      const popup = popupRef.current;
      if (!root) return;
      if (event.target instanceof Node && (root.contains(event.target) || popup?.contains(event.target))) return;
      setOpen(false);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setOpen(false);
    };
    document.addEventListener('pointerdown', onPointerDown, true);
    document.addEventListener('keydown', onKeyDown);
    const onResize = () => setOpen(false);
    window.addEventListener('resize', onResize);
    return () => {
      document.removeEventListener('pointerdown', onPointerDown, true);
      document.removeEventListener('keydown', onKeyDown);
      window.removeEventListener('resize', onResize);
    };
  }, [open]);

  if (state.kind === 'hidden') return null;
  if (state.kind === 'loading') {
    return (
      <span data-plugin-slot={slot.slot} data-plugin-slot-item={slot.id} className="text-meta text-ink-3">
        {slot.title}：读取中…
      </span>
    );
  }
  if (state.kind === 'failed') {
    return (
      <span data-plugin-slot={slot.slot} data-plugin-slot-item={slot.id} className="text-meta text-ink-3">
        {slot.title}：暂时不可用
      </span>
    );
  }
  const toneClass = state.tone === 'error' ? 'text-red' : state.tone === 'warn' ? 'text-orange' : 'text-ink-2';
  const partToneClass = (tone: string) => (
    tone === 'error' ? 'text-red' : tone === 'warn' ? 'text-orange' : 'text-ink-2'
  );
  const page = popupPage(plugin);
  const content = (
    <>
      {state.icon === 'bolt' ? <IconBolt /> : null}
      {state.parts.length > 0 ? (
        <span className="inline-flex min-w-0 items-center gap-1">
          {state.parts.map((part, index) => (
            <span key={`${part.label}:${index}`} className="inline-flex items-center gap-1">
              {index > 0 ? <span className="text-ink-3/40">·</span> : null}
              <span className="text-ink-3">{part.label}</span>
              <span className={`font-medium tabular-nums ${partToneClass(part.tone)}`}>{part.percent}%</span>
            </span>
          ))}
        </span>
      ) : (
        <span className="min-w-0 truncate">{state.text}</span>
      )}
    </>
  );
  if (!page) {
    return (
      <span
        data-plugin-slot={slot.slot}
        data-plugin-slot-item={slot.id}
        data-plugin={plugin.id}
        title={`${plugin.name} · ${slot.title}`}
        className={`min-w-0 truncate text-meta ${toneClass}`}
      >
        {content}
      </span>
    );
  }
  return (
    <span
      ref={rootRef}
      data-plugin-slot={slot.slot}
      data-plugin-slot-item={slot.id}
      data-plugin={plugin.id}
      className="relative inline-flex min-w-0"
    >
      <button
        type="button"
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-label={`${plugin.name} · ${slot.title}：${state.text}`}
        title={`${plugin.name} · ${slot.title}：${state.text}`}
        onClick={() => {
          if (!open) {
            // Keep the popup inside the viewport: it opens above the dock, so
            // its height is capped by the space between the dock and the top.
            const rect = rootRef.current?.getBoundingClientRect();
            if (rect) {
              const height = Math.max(120, Math.min(640, rect.top - 57));
              const width = Math.min(380, window.innerWidth - 32);
              setPopupStyle({
                left: Math.max(8, Math.min(rect.left, window.innerWidth - width - 8)),
                bottom: window.innerHeight - rect.top + 8,
                height,
              });
            }
          }
          setOpen((value) => !value);
        }}
        className={`inline-flex min-w-0 items-center gap-1 rounded-full px-2 py-0.5 text-meta transition-colors hover:bg-hover ${toneClass}`}
      >
        {content}
      </button>
      {open && popupStyle && typeof document !== 'undefined' ? createPortal(
        <div
          ref={popupRef}
          role="dialog"
          aria-label={`${plugin.name} · ${slot.title}`}
          style={{
            position: 'fixed',
            left: popupStyle.left,
            bottom: popupStyle.bottom,
            width: 'min(380px, calc(100vw - 32px))',
            zIndex: 1000,
          }}
          className="overflow-hidden rounded-window border border-line bg-surface shadow-overlay"
        >
          <div className="flex items-center justify-between border-b border-line-soft px-3 py-1.5">
            <span className="text-meta font-medium text-ink">{plugin.name}</span>
            <button
              type="button"
              aria-label="关闭弹窗"
              onClick={() => setOpen(false)}
              className="flex size-6 items-center justify-center rounded-full text-ink-3 transition-colors hover:bg-hover hover:text-ink"
            >
              ×
            </button>
          </div>
          <div style={{ height: popupStyle.height }}>
            <PluginPageHost section={`plugin:${plugin.id}:${page.id}`} projectId={projectId} />
          </div>
        </div>,
        document.body,
      ) : null}
    </span>
  );
}
