import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { parseSlashNamespace } from '../../../components/ui/ComposerAutocomplete';
import {
  fetchAgentContextSuggestions, fetchAgentSkills,
  type AgentContextSuggestion, type AgentSkillDescriptor, type AgentSkillsResult,
} from '../../../services/agent';
import { fetchBlueprintChapters } from '../../blueprint/services';
import type { BlueprintChapterSummary } from '../../blueprint/types';
import { NON_POV_SLASH_PREFIX, NON_SKILL_SLASH_PREFIX } from '../composerSupport';

type Scope = { projectId: string; sessionId: string | null };
type SuggestionResult<T> =
  | { kind: 'ok'; items: T[]; hasMore: boolean }
  | Exclude<AgentSkillsResult, { kind: 'ok' }>;

interface Suggestions<T> {
  scope: Scope;
  query: string | null;
  status: 'idle' | 'loading' | 'ready' | 'failed' | 'unauthorized';
  items: T[];
  hasMore: boolean;
  error?: string;
}

/** Each channel owns its debounce and cancellation. Some providers can still
 * resolve after abort, so check the signal before publishing even a success. */
function useSuggestionSearch<T>(scope: Scope, failure: string, unauthorized: string) {
  const idle = useMemo<Suggestions<T>>(() => ({
    scope, query: null, status: 'idle', items: [], hasMore: false,
  }), [scope]);
  const [result, setResult] = useState(idle);
  const active = useRef<AbortController | null>(null);
  useEffect(() => () => active.current?.abort(), [scope]);

  const search = useCallback((
    query: string | null,
    load: (query: string, signal: AbortSignal) => Promise<SuggestionResult<T>>,
  ) => {
    active.current?.abort();
    active.current = null;
    if (query === null) {
      setResult(previous => previous.status === 'loading' ? idle : previous);
      return;
    }
    const controller = new AbortController();
    const { signal } = controller;
    active.current = controller;
    const request = { ...idle, query };
    setResult({ ...request, status: 'loading' });
    const timer = setTimeout(async () => {
      try {
        const response = await load(query, signal);
        if (signal.aborted) return;
        if (response.kind === 'ok') {
          setResult({ ...request, status: 'ready', items: response.items, hasMore: response.hasMore });
        } else if (response.kind === 'unauthorized') {
          setResult({ ...request, status: 'unauthorized', error: unauthorized });
        } else {
          const error = response.kind === 'failed' ? `${failure}：${response.detail}` : '当前任务不存在。';
          setResult({ ...request, status: 'failed', error });
        }
      } catch (error) {
        if (!signal.aborted) setResult({ ...request, status: 'failed', error: error instanceof Error ? error.message : failure });
      } finally {
        if (active.current === controller) active.current = null;
      }
    }, 120);
    signal.addEventListener('abort', () => clearTimeout(timer), { once: true });
  }, [idle, failure, unauthorized]);

  return [result.scope === scope ? result : idle, search] as const;
}

function useTargetChapters(scope: Scope) {
  const idle = useMemo(() => ({ scope, items: [] as BlueprintChapterSummary[], loading: false, hasMore: false }), [scope]);
  const [page, setPage] = useState(idle);
  const requested = useRef<Scope | null>(null);
  useEffect(() => () => { requested.current = null; }, [scope]);

  const load = useCallback(async () => {
    if (requested.current === scope) return;
    requested.current = scope;
    setPage({ ...idle, loading: true });
    const result = await fetchBlueprintChapters(scope.projectId, { limit: 50 });
    if (requested.current !== scope) return;
    if (result.kind === 'ok') {
      setPage({ scope, items: result.value.items, loading: false, hasMore: result.value.has_more });
    } else {
      requested.current = null;
      setPage(idle);
    }
  }, [scope, idle]);

  return [page.scope === scope ? page : idle, load] as const;
}

export function useComposerSuggestions(projectId: string, sessionId: string | null, contextFor: () => Record<string, unknown>) {
  const scope = useMemo(() => ({ projectId, sessionId }), [projectId, sessionId]);
  const [paletteTrigger, setPaletteTrigger] = useState<'/' | '@' | null>(null);
  const [slashQuery, setSlashQuery] = useState('');
  const [chapters, loadTargetChapters] = useTargetChapters(scope);
  const [mentions, searchMentions] = useSuggestionSearch<AgentContextSuggestion>(scope, '项目资料搜索失败', '需要登录才能搜索项目资料。');
  const [pov, searchPov] = useSuggestionSearch<AgentContextSuggestion>(scope, '叙事视角搜索失败', '需要登录才能搜索叙事视角。');
  const [skills, searchSkills] = useSuggestionSearch<AgentSkillDescriptor>(scope, '项目技能读取失败', '需要登录才能读取项目技能。');

  const onAutocompleteQueryChange = useCallback((trigger: '/' | '@' | null, query: string) => {
    setPaletteTrigger(trigger);
    setSlashQuery(trigger === '/' ? query : '');
    const { namespace, arg } = trigger === '/' ? parseSlashNamespace(query) : { namespace: null, arg: '' };
    const trimmed = query.trim();
    const searchAll = trigger === '/' && !trimmed;
    const freeText = trigger === '/' && namespace === null;
    if (searchAll || namespace === 'target' || freeText) void loadTargetChapters();

    const skillQuery = namespace === 'skill' ? arg
      : searchAll || (freeText && !NON_SKILL_SLASH_PREFIX.test(trimmed)) ? trimmed : null;
    searchSkills(skillQuery, (text, signal) => fetchAgentSkills(projectId, sessionId, contextFor(), text, { signal }));

    const povQuery = namespace === 'pov' ? arg
      : searchAll || (freeText && !NON_POV_SLASH_PREFIX.test(trimmed)) ? trimmed : null;
    searchPov(povQuery, (text, signal) => fetchAgentContextSuggestions(projectId, text, { limit: 50, kinds: ['character'], signal }));
    searchMentions(trigger === '@' ? query : null, (text, signal) => fetchAgentContextSuggestions(projectId, text, { limit: 50, signal }));
  }, [loadTargetChapters, projectId, sessionId, searchSkills, searchPov, searchMentions, contextFor]);

  return { chapters, mentions, pov, skills, paletteTrigger, slashQuery, onAutocompleteQueryChange };
}
