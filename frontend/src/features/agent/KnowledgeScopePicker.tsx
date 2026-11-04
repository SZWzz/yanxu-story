import { lazy, Suspense, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Book } from 'iconoir-react';

import { fetchAgentContextSuggestions } from '../../services/agent';
import type { AgentContextSuggestion } from '../../services/agent';

type KnowledgeMode = 'author' | 'character' | 'inherit';
type KnowledgeScopeChoice = 'author' | AgentContextSuggestion;

interface KnowledgeScopePickerProps {
  projectId: string;
  mode: KnowledgeMode;
  compactLabel: string;
  fullLabel: string;
  selectedViewer: AgentContextSuggestion | null;
  onSelect: (choice: KnowledgeScopeChoice) => void;
}

type SuggestionStatus = 'idle' | 'loading' | 'ready' | 'failed' | 'unauthorized';

const LazyKnowledgeScopePopover = lazy(() => import('./KnowledgeScopePopover'));

export function KnowledgeScopePicker({
  projectId,
  mode,
  compactLabel,
  fullLabel,
  selectedViewer,
  onSelect,
}: KnowledgeScopePickerProps) {
  const triggerRef = useRef<HTMLButtonElement>(null);
  const wasOpen = useRef(false);
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [characters, setCharacters] = useState<AgentContextSuggestion[]>([]);
  const [hasMore, setHasMore] = useState(false);
  const [status, setStatus] = useState<SuggestionStatus>('idle');
  const [retryVersion, setRetryVersion] = useState(0);

  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      setStatus('loading');
      void fetchAgentContextSuggestions(projectId, query.trim(), {
        limit: 50,
        kinds: ['character'],
        signal: controller.signal,
      }).then((result) => {
        if (controller.signal.aborted) return;
        if (result.kind === 'ok') {
          setCharacters(result.items.filter((item) => item.kind === 'character'));
          setHasMore(result.hasMore);
          setStatus('ready');
        } else {
          setCharacters([]);
          setHasMore(false);
          setStatus(result.kind === 'unauthorized' ? 'unauthorized' : 'failed');
        }
      }).catch(() => {
        if (controller.signal.aborted) return;
        setCharacters([]);
        setHasMore(false);
        setStatus('failed');
      });
    }, query.trim() ? 140 : 0);
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [open, projectId, query, retryVersion]);

  useLayoutEffect(() => {
    if (wasOpen.current && !open) {
      window.requestAnimationFrame(() => triggerRef.current?.focus({ preventScroll: true }));
    }
    wasOpen.current = open;
  }, [open]);

  function close() {
    setOpen(false);
  }

  function choose(choice: KnowledgeScopeChoice) {
    onSelect(choice);
    setQuery('');
    close();
  }

  return (
    <span className="relative inline-flex size-8 shrink-0">
      <button
        ref={triggerRef}
        type="button"
        aria-label={`本次知识范围：${fullLabel}`}
        title={`目前知识范围：${fullLabel}`}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-hidden={open || undefined}
        tabIndex={open ? -1 : undefined}
        data-testid="pov-status"
        onClick={() => setOpen(true)}
        className="inline-flex h-8 min-w-0 max-w-36 shrink-0 items-center gap-1 rounded-full px-1 text-meta text-ink-3 transition-colors hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
      >
        <Book aria-hidden className="size-4 shrink-0 text-ink-2" />
        <span className="truncate">{compactLabel}</span>
        <span className="sr-only">本次知识范围：{fullLabel}</span>
      </button>
      {open ? (
        <Suspense fallback={<span role="status" className="sr-only">正在打开知识范围菜单…</span>}>
          <LazyKnowledgeScopePopover
            characters={characters}
            fullLabel={fullLabel}
            hasMore={hasMore}
            mode={mode}
            onClose={close}
            onQueryChange={setQuery}
            onRetry={() => setRetryVersion((version) => version + 1)}
            onSelect={choose}
            query={query}
            selectedViewer={selectedViewer}
            status={status}
          />
        </Suspense>
      ) : null}
    </span>
  );
}
