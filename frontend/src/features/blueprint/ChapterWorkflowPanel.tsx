import { useEffect, useRef, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { authorErrorDetail, errorCodeLabel, runStatusLabel } from '../../lib/authorLabels';
import { retryAndRunNarrativeRun } from '../../services/story';
import { useChapterActions } from '../chapters/ChapterActions';
import { ChapterResult } from './ChapterResult';
import { proposalFromSource } from './services';
import { fetchChapterWorkflow, isFailedAttempt, locatorLabel } from './workflowService';
import type { AuthorBlueprintTarget, ChapterWorkflowItem, WorkflowLocator } from './types';

/**
 * 本章成果面板（B08）。
 *
 * 它回答的是「这一章现在有什么」，所以：
 *
 * * **最新一次尝试单独显示**。失败的那一次不会被藏起来，也不会把更早的成功顶掉。
 * * **freshness 由服务端比**。面板只把 fresh/stale/unverifiable 如实说出来，不自行猜。
 * * **打开动作走调用方的 locator 回调**。候选/审稿/会话成果各有自己的 owner；这里不打开
 *   第二套审阅组件，也不按标题找章。
 * * **不假装知道总数**：写「已加载 N 项」。
 */

const KIND_WORDS: Record<string, string> = {
  direction: '方向',
  outline: '提纲',
  draft: '草稿',
  review: '审稿',
  revision: '修稿候选',
  recovery: '失败恢复片段',
};

const FRESHNESS_WORDS: Record<string, string> = {
  fresh: '基于当前正文',
  stale: '基础正文已变化',
  unverifiable: '来源无法核验',
};

function StatusLine({ item }: { item: ChapterWorkflowItem }) {
  const state = item.freshness?.state ?? 'unverifiable';
  return (
    <span className={`shrink-0 text-meta ${state === 'fresh' ? 'text-green' : 'text-orange'}`}>
      {FRESHNESS_WORDS[state] ?? state}
    </span>
  );
}

export function ChapterWorkflowPanel({
  projectId,
  chapterId,
  targetRef,
  refreshToken,
  inspectResults,
  onOpenLocator,
}: {
  projectId: string;
  chapterId: string;
  /** 当前章节蓝图的冻结目标；有它才允许把 AI 提纲成果转成本章大纲提案。 */
  targetRef?: AuthorBlueprintTarget | null;
  refreshToken?: number;
  inspectResults?: boolean;
  /** 由调用方接真实 owner（候选/审稿/会话成果）；不传就只显示，不画假按钮。 */
  onOpenLocator?: (locator: WorkflowLocator) => void;
}) {
  const actions = useChapterActions();
  const [proposalId, setProposalId] = useState<string>();
  const [opened, setOpened] = useState<string | null>(null);
  const [items, setItems] = useState<ChapterWorkflowItem[] | null>(null);
  const [latest, setLatest] = useState<ChapterWorkflowItem | null>(null);
  const [cursor, setCursor] = useState<string | null>(null);
  const [status, setStatus] = useState<'loading' | 'ready' | 'empty' | 'failed' | 'unauthorized' | 'not-found'>('loading');
  const [message, setMessage] = useState<string | null>(null);
  const [retrying, setRetrying] = useState(false);
  const [convertingKey, setConvertingKey] = useState<string | null>(null);
  const [convertMessage, setConvertMessage] = useState<string | null>(null);
  const [convertError, setConvertError] = useState<string | null>(null);
  const retryInFlight = useRef(false);
  const loadGenRef = useRef(0);
  const scopeKeyRef = useRef(`${projectId}:${chapterId}`);

  useEffect(() => {
    scopeKeyRef.current = `${projectId}:${chapterId}`;
    loadGenRef.current += 1;
  }, [projectId, chapterId]);

  const load = async (nextCursor: string | null) => {
    const mine = ++loadGenRef.current;
    const scope = `${projectId}:${chapterId}`;
    if (!nextCursor) setStatus('loading');
    setMessage(null);
    const result = await fetchChapterWorkflow(projectId, chapterId, { limit: 20, cursor: nextCursor });
    if (loadGenRef.current !== mine || scopeKeyRef.current !== scope) return;
    if (result.kind === 'ok') {
      const combined = nextCursor ? [...(items ?? []), ...result.page.items] : result.page.items;
      setItems(combined);
      setLatest(result.page.latest_attempt);
      setCursor(result.page.next_cursor);
      setStatus(combined.length ? 'ready' : 'empty');
      return;
    }
    if (result.kind === 'stale') {
      // 游标在服务端失效：显式重读第一页，不拼接两页。
      await load(null);
      if (scopeKeyRef.current !== scope) return;
      setMessage('成果列表已变化，已重新读取。');
      return;
    }
    setItems([]);
    setStatus(result.kind === 'not-found' ? 'not-found' : result.kind === 'unauthorized' ? 'unauthorized' : 'failed');
    setMessage(result.kind === 'refused'
      ? result.message
      : result.kind === 'failed'
        ? `成果读取失败：${authorErrorDetail(result.detail)}`
        : '本章不存在或不可见。');
  };

  const retryLatest = async () => {
    if (
      retryInFlight.current || latest?.status !== 'failed' ||
      latest.locator.kind !== 'narrative_run'
    ) return;
    retryInFlight.current = true;
    setRetrying(true);
    setMessage(null);
    const idempotencyKey = globalThis.crypto?.randomUUID?.()
      ?? `retry_${Date.now()}_${Math.random().toString(16).slice(2)}`;
    const result = await retryAndRunNarrativeRun(projectId, latest.locator.run_id, idempotencyKey);
    if (result.kind === 'ok') {
      await load(null);
      if (result.run.status === 'succeeded') {
        setMessage('重试已完成，已刷新本章成果。');
      } else if (result.run.status === 'queued' || result.run.status === 'running') {
        setMessage('重试已开始，运行仍在处理中；可刷新成果核对状态。');
      } else {
        setMessage(`重试仍未成功（${result.run.error_code ? errorCodeLabel(result.run.error_code) : runStatusLabel(result.run.status)}）。`);
      }
    } else if (result.kind === 'unknown-outcome') {
      await load(null);
      setMessage('暂时无法确认重试结果，未重复提交。请刷新成果后再决定是否重试。');
    } else {
      setMessage(result.kind === 'refused'
        ? `重试被拒绝：${result.message}`
        : result.kind === 'unauthorized'
          ? '登录状态已失效，无法重试本次运行。'
          : result.kind === 'not-found'
            ? '本次运行已不存在；请刷新成果。'
            : `重试失败：${authorErrorDetail(result.detail)}`);
    }
    retryInFlight.current = false;
    setRetrying(false);
  };

  const convertOutline = async (item: ChapterWorkflowItem) => {
    if (!targetRef || !item.source_id || !item.source_hash || convertingKey) return;
    setProposalId(undefined);
    setConvertingKey(item.key);
    setConvertMessage(null);
    setConvertError(null);
    const operationId = globalThis.crypto?.randomUUID?.()
      ?? `outline_${Date.now()}_${Math.random().toString(16).slice(2)}`;
    const result = await proposalFromSource(projectId, {
      target_ref: { ...targetRef },
      source_kind: 'outline_result',
      source_id: item.source_id,
      source_hash: item.source_hash,
      operation_id: operationId,
    });
    if (scopeKeyRef.current !== projectId + ':' + chapterId) return;
    setConvertingKey(null);
    if (result.kind === 'ok') {
      if (actions?.projectId === projectId && result.value.project_id === projectId && result.value.scope_key === 'chapter:' + chapterId) {
        setProposalId(result.value.proposal.id);
        setConvertMessage('已生成待审提案。');
        return;
      }
      setConvertMessage('已生成待审提案；请到「版本管理 → 提案与盘点 → 待审提案」中采用为本章大纲。');
      return;
    }
    if (result.kind === 'conflict') {
      setConvertError(`目标蓝图已变化：${result.message} 请刷新本章蓝图后再试。`);
      return;
    }
    if (result.kind === 'unknown') {
      setConvertError('结果未知；请到「版本管理 → 提案与盘点 → 待审提案」核对是否已生成，不要重复提交。');
      return;
    }
    if (result.kind === 'unauthorized') {
      setConvertError('需要登录才能生成提案。');
      return;
    }
    if (result.kind === 'not-found') {
      setConvertError('本章或这份成果已不存在。');
      return;
    }
    setConvertError(`无法转换：${result.message}`);
  };

  useEffect(() => {
    void load(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId, chapterId, refreshToken]);

  return (
    <section aria-label="本章成果" className="mt-2 rounded-control border border-line p-2" data-testid="chapter-workflow">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-ui font-semibold text-ink">本章成果</h3>
        <span className="text-ui text-ink-3">
          {items === null ? '正在读取…' : `已加载 ${items.length} 项`}
        </span>
        <Button className="ml-auto" size="sm" variant="quiet" onClick={() => { void load(null); }}>刷新成果</Button>
      </div>

      {latest ? (
        <div
          className={`mt-1 rounded-control p-2 text-ui ${isFailedAttempt(latest) ? 'bg-inset text-orange' : 'text-ink-2'}`}
          data-testid="chapter-workflow-latest"
          role={isFailedAttempt(latest) ? 'alert' : 'status'}
        >
          最近一次尝试：{KIND_WORDS[latest.kind] ?? latest.kind} · {runStatusLabel(latest.status)}
          {latest.error_code ? `（${errorCodeLabel(latest.error_code)}）` : ''} · {latest.updated_at}
        </div>
      ) : null}

      {latest?.status === 'failed' && latest.locator.kind === 'narrative_run' ? (
        <div className="mt-1 flex flex-wrap items-center gap-2">
          <Button size="xs" variant="quiet" disabled={retrying} onClick={() => { void retryLatest(); }}>
            {retrying ? '正在重试…' : '重试最近一次'}
          </Button>
          {retrying ? <span role="status" className="text-ui text-ink-3">正在用原来的材料重试，请等待结果。</span> : null}
        </div>
      ) : null}

      {status === 'loading' ? <p role="status" className="mt-1 text-ui text-ink-3">正在读取本章成果…</p> : null}
      {status === 'failed' ? (
        <div role="alert" className="mt-1 text-ui text-red">
          <p>{message}</p>
          <Button className="mt-1" size="xs" variant="quiet" onClick={() => { void load(null); }}>重新读取成果</Button>
        </div>
      ) : null}
      {status === 'unauthorized' || status === 'not-found' ? (
        <p role="alert" className="mt-1 text-ui text-ink-2">{message}</p>
      ) : null}
      {status === 'empty' ? (
        <p className="mt-1 text-ui text-ink-3">这一章还没有任何方向/提纲/候选/审稿成果。</p>
      ) : null}

      {items?.length ? (
        <ul className="mt-1">
          {items.map((item) => (
            <li
              key={item.key}
              className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-line py-1.5 text-ui first:border-t-0"
            >
              <span className="shrink-0 text-ink-3">{KIND_WORDS[item.kind] ?? item.kind}</span>
              <span className="min-w-0 flex-1 truncate text-ink">{item.title || locatorLabel(item.locator)}</span>
              <span className="shrink-0 text-ink-2">{runStatusLabel(item.status)}</span>
              <StatusLine item={item} />
              <span className="text-ink-3">{item.updated_at}</span>
              {item.kind === 'outline' && item.status === 'succeeded'
                && item.source_kind === 'outline_result' && item.source_id && item.source_hash && targetRef ? (
                  <Button
                    size="xs"
                    variant="quiet"
                    disabled={convertingKey === item.key}
                    onClick={() => void convertOutline(item)}
                  >
                    {convertingKey === item.key ? '正在生成…' : '转为本章大纲提案'}
                  </Button>
                ) : null}
              {(onOpenLocator || inspectResults) && (item.locator.kind !== 'narrative_run' || item.status === 'succeeded') ? (
                <Button size="xs" variant="quiet" onClick={() => onOpenLocator ? onOpenLocator(item.locator) : setOpened(item.key)}>
                  打开
                </Button>
              ) : null}
              {inspectResults && opened === item.key ? (
                <div className="min-w-0 basis-full">
                  <ChapterResult key={JSON.stringify([projectId, chapterId, item.locator, item.source_hash])}
                    projectId={projectId} chapterId={chapterId} item={item} onClose={() => setOpened(null)} />
                </div>
              ) : null}
            </li>
          ))}
        </ul>
      ) : null}

      {cursor ? (
        <Button className="mt-2" size="sm" variant="quiet" onClick={() => { void load(cursor); }}>加载更多成果</Button>
      ) : null}
      {convertMessage ? <p role="status" className="mt-1 text-ui text-green">{convertMessage}</p> : null}
      {proposalId && actions?.projectId === projectId && (
        <Button size="sm" variant="secondary" onClick={() => actions.open({
          kind: 'blueprint-chapter', chapterId, tab: 'plan', reviewId: proposalId,
        })}>审阅本章大纲提案</Button>
      )}
      {convertError ? <p role="alert" className="mt-1 text-ui text-red">{convertError}</p> : null}
      {message && status === 'ready' ? <p role="status" className="mt-1 text-ui text-orange">{message}</p> : null}
      <p className="mt-1 text-meta text-ink-3">
        采用或写入正文仍要你在编辑器里确认。
      </p>
    </section>
  );
}
