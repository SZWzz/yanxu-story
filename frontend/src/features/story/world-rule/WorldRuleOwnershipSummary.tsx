import { authorErrorDetail } from '../../../lib/authorLabels';
import { useEffect, useRef, useState } from 'react';

import { Button } from '../../../components/ui/Button';
import type { StoryEntityRow } from '../../../services/story';
import { fetchWorldRules, type StoryWorldRuleSummaryRow } from '../../../services/storyWorldRules';

type LoadState =
  | { kind: 'loading' }
  | { kind: 'failed'; detail: string }
  | { kind: 'ok'; rules: StoryWorldRuleSummaryRow[]; hasMore: boolean };

const PAGE_SIZE = 20;

function resultMessage(result: { kind: string; detail?: string }): string {
  if (result.kind === 'not-found') return '世界已不存在，请重新读取。';
  if (result.kind === 'unauthorized') return '当前无法读取所属世界规则。';
  return authorErrorDetail(result.detail ?? '所属世界规则读取失败。');
}

export function WorldRuleOwnershipSummary({
  projectId,
  world,
  onOpenEntity,
}: {
  projectId: string;
  world: StoryEntityRow;
  onOpenEntity: (entityId: string) => void;
}) {
  const requestId = useRef(0);
  const [state, setState] = useState<LoadState>({ kind: 'loading' });
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const request = ++requestId.current;
    setState({ kind: 'loading' });
    setError(null);
    void fetchWorldRules(projectId, world.id, { limit: PAGE_SIZE, offset: 0 }).then((result) => {
      if (requestId.current !== request) return;
      if (result.kind === 'ok') setState({ kind: 'ok', rules: result.rules, hasMore: result.hasMore });
      else setState({ kind: 'failed', detail: resultMessage(result) });
    }).catch((reason: unknown) => {
      if (requestId.current === request) {
        setState({ kind: 'failed', detail: reason instanceof Error ? reason.message : '请求失败。' });
      }
    });
    return () => { requestId.current += 1; };
  }, [projectId, world.id, world.revision_id]);

  const loadMore = async () => {
    if (state.kind !== 'ok' || !state.hasMore || loadingMore) return;
    const request = requestId.current;
    setLoadingMore(true);
    setError(null);
    const result = await fetchWorldRules(projectId, world.id, { limit: PAGE_SIZE, offset: state.rules.length });
    if (requestId.current !== request) return;
    setLoadingMore(false);
    if (result.kind !== 'ok') {
      setError(resultMessage(result));
      return;
    }
    setState((current) => current.kind === 'ok'
      ? { kind: 'ok', rules: [...current.rules, ...result.rules], hasMore: result.hasMore }
      : current);
  };

  return (
    <section aria-label="所属世界规则" className="border-b border-line px-4 py-3">
      <div className="flex items-center gap-2">
        <h3 className="min-w-0 flex-1 text-ui font-medium text-ink">所属世界规则</h3>
        {state.kind === 'ok' ? <span className="text-meta text-ink-3">{state.rules.length}{state.hasMore ? '+' : ''} 条</span> : null}
      </div>
      {state.kind === 'loading' ? <p role="status" className="mt-1 text-ui text-ink-3">正在读取世界规则…</p> : null}
      {state.kind === 'failed' ? <p role="alert" className="mt-1 text-ui text-red">世界规则读不到：{authorErrorDetail(state.detail)}</p> : null}
      {state.kind === 'ok' && state.rules.length === 0 ? (
        <p className="mt-1 text-ui text-ink-3">还没有绑定世界规则。打开某条世界规则，在“所属世界”中选择当前世界。</p>
      ) : null}
      {state.kind === 'ok' && state.rules.length > 0 ? (
        <ul className="mt-2 grid gap-2 sm:grid-cols-2">
          {state.rules.map((rule) => (
            <li key={rule.id} className="min-w-0 rounded-chip border border-line bg-surface p-2">
              <Button size="xs" variant="quiet" className="max-w-full truncate px-0" onClick={() => onOpenEntity(rule.id)}>
                {rule.name}
              </Button>
              {rule.summary ? <p className="mt-1 break-words text-meta text-ink-3">{rule.summary}</p> : null}
            </li>
          ))}
        </ul>
      ) : null}
      {state.kind === 'ok' && state.hasMore ? (
        <Button size="xs" variant="quiet" className="mt-2" disabled={loadingMore} onClick={() => void loadMore()}>
          {loadingMore ? '正在读取…' : '加载更多世界规则'}
        </Button>
      ) : null}
      {error ? <p role="alert" className="mt-1 text-meta text-red">后续世界规则读不到：{error}</p> : null}
    </section>
  );
}
