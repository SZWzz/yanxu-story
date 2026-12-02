import { useEffect, useState } from 'react';
import { Disclosure } from '@heroui/react';
import { NavArrowRight } from 'iconoir-react';

import { Button } from '../../components/ui/Button';
import { fetchBlueprintHistory, fetchBlueprintRevision, restoreBlueprintRevision } from './services';
import type { BlueprintCurrent, BlueprintRevisionSummary } from './types';

/**
 * 采用历史（B07）。
 *
 * 只读列表 + 一个明确动作：**恢复**。恢复不是「把历史行改回去」，而是按那一版的内容**新增**
 * 一个采用版本 —— 所以恢复之后列表会长出一条，旧的仍在。整份采用与手工调整都在编辑器里；
 * 这里不做第二套审阅。
 */

function newOperationId(): string {
  return globalThis.crypto?.randomUUID?.() ?? `op_${Date.now()}_${Math.random().toString(16).slice(2)}`;
}

export function BlueprintHistory({
  projectId,
  scopeKey,
  current,
  onRefresh,
}: {
  projectId: string;
  scopeKey: string;
  current: BlueprintCurrent;
  onRefresh: () => void;
}) {
  const [items, setItems] = useState<BlueprintRevisionSummary[] | null>(null);
  const [detailFor, setDetailFor] = useState<{ id: string; summary: BlueprintRevisionSummary } | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [expanded, setExpanded] = useState(false);

  const load = async () => {
    const result = await fetchBlueprintHistory(projectId, scopeKey, { limit: 20 });
    if (result.kind !== 'ok') {
      setItems([]);
      setMessage(result.kind === 'unauthorized' ? '需要登录才能读取采用历史。' : '采用历史读取失败。');
      return;
    }
    setItems(result.value.items);
    setMessage(null);
  };

  useEffect(() => {
    if (!expanded) return;
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId, scopeKey, current.adopted_revision_id, expanded]);

  const restore = async (revisionId: string) => {
    setBusy(true);
    setMessage(null);
    const result = await restoreBlueprintRevision(projectId, {
      revision_id: revisionId,
      expected_current_hash: current.content_hash,
      expected_adopted_revision_id: current.adopted_revision_id,
      operation_id: newOperationId(),
    });
    setBusy(false);
    if (result.kind === 'ok') {
      setMessage('已按这一版新增采用版本；历史记录未被修改。');
      onRefresh();
      await load();
      return;
    }
    if (result.kind === 'unknown') {
      setMessage(`恢复结果未知（${result.detail}）；请先核对当前采用版本，不要重复提交。`);
      return;
    }
    setMessage(result.kind === 'conflict'
      ? `恢复被拒绝：${result.message}`
      : result.kind === 'refused'
        ? `恢复被拒绝：${result.message}`
        : result.kind === 'unauthorized'
          ? '需要登录才能恢复版本。'
          : '蓝图版本不存在或不可见。');
  };

  const openDetail = async (summary: BlueprintRevisionSummary) => {
    const result = await fetchBlueprintRevision(projectId, summary.id);
    if (result.kind !== 'ok') {
      setMessage('版本内容读取失败；列表里的摘要仍可对照。');
      return;
    }
    setDetailFor({ id: summary.id, summary });
  };

  const revisionLabel = (id: string) => id.length > 28 ? `${id.slice(0, 10)}…${id.slice(-8)}` : id;
  const timestampLabel = (value: string) => {
    const timestamp = new Date(value);
    if (Number.isNaN(timestamp.getTime())) return value;
    return new Intl.DateTimeFormat('zh-CN', {
      year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
    }).format(timestamp);
  };

  return (
    <Disclosure
      className="group mt-2 rounded-control border border-line bg-surface"
      data-testid="blueprint-history"
      isExpanded={expanded}
      onExpandedChange={setExpanded}
    >
      <Disclosure.Heading>
        <Disclosure.Trigger className="flex w-full items-center gap-2 px-3 py-2.5 text-left text-ui focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">
          <NavArrowRight aria-hidden className="size-3 shrink-0 text-ink-3 transition-transform group-data-[expanded=true]:rotate-90" />
          <span className="font-medium text-ink">采用历史</span>
          <span className="min-w-0 flex-1 truncate text-ink-3">查看或恢复旧版本</span>
          <span className="hidden max-w-48 truncate font-mono text-meta text-ink-3 sm:block" title={current.adopted_revision_id ?? undefined}>
            当前：{current.adopted_revision_id ? revisionLabel(current.adopted_revision_id) : '无'}
          </span>
        </Disclosure.Trigger>
      </Disclosure.Heading>
      <Disclosure.Content>
      <Disclosure.Body className="border-t border-line-soft p-3">
        <div className="flex flex-wrap items-center gap-2">
          <p className="min-w-0 flex-1 text-meta text-ink-3">恢复会新增采用版本，原有历史记录保持不变。</p>
          <Button size="sm" variant="quiet" onClick={() => { void load(); }}>刷新</Button>
        </div>
        {items === null ? <p role="status" className="mt-2 text-ui text-ink-3">正在读取采用历史…</p> : null}
        {items?.length === 0 ? <p className="mt-2 text-ui text-ink-3">还没有采用过任何版本。</p> : null}
        {items?.length ? (
          <ul className="mt-2 flex flex-col gap-2">
            {items.map((item) => (
              <li key={item.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-control bg-page-v2 px-3 py-2 text-ui">
                <span className="min-w-0 flex-1 truncate font-mono text-ink" title={item.id}>{revisionLabel(item.id)}</span>
                <span className="text-ink-3" title={item.adopted_at}>{timestampLabel(item.adopted_at)}</span>
                <span className="font-mono text-meta text-ink-3" title={item.content_hash}>{item.content_hash.slice(0, 10)}</span>
                {item.id === current.adopted_revision_id ? <span className="text-green">当前采用</span> : null}
                <Button size="xs" variant="quiet" onClick={() => { void openDetail(item); }}>查看</Button>
                <Button
                  size="xs"
                  variant="quiet"
                  disabled={busy || item.id === current.adopted_revision_id}
                  onClick={() => { void restore(item.id); }}
                >
                  恢复
                </Button>
              </li>
            ))}
          </ul>
        ) : null}
        {detailFor ? (
          <div className="mt-2 rounded-control bg-inset p-2" data-testid="blueprint-history-detail">
            <p className="text-ui text-ink-3">版本 {detailFor.id} 的规划内容</p>
            <pre className="mt-1 max-h-64 overflow-auto whitespace-pre-wrap break-words text-ui text-ink">
              {JSON.stringify(detailFor.summary, null, 2)}
            </pre>
            <Button className="mt-1" size="xs" variant="quiet" onClick={() => setDetailFor(null)}>收起版本内容</Button>
          </div>
        ) : null}
        {message ? <p role="status" className="mt-2 text-ui text-ink-2">{message}</p> : null}
      </Disclosure.Body>
      </Disclosure.Content>
    </Disclosure>
  );
}
