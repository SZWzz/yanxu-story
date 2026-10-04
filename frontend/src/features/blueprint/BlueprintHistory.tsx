import { useEffect, useState } from 'react';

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
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId, scopeKey, current.adopted_revision_id]);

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

  return (
    <section aria-label="采用历史" className="mt-2 rounded-control border border-line p-2" data-testid="blueprint-history">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-[13px] font-semibold text-ink">采用历史</h3>
        <span className="text-[12px] text-ink-3">
          当前采用 {current.adopted_revision_id ?? '（无）'}；恢复会新增一条，不改旧记录。
        </span>
        <Button className="ml-auto" size="sm" variant="quiet" onClick={() => { void load(); }}>刷新历史</Button>
      </div>
      {items === null ? <p role="status" className="mt-1 text-[12px] text-ink-3">正在读取采用历史…</p> : null}
      {items?.length === 0 ? <p className="mt-1 text-[12px] text-ink-3">还没有采用过任何版本。</p> : null}
      {items?.length ? (
        <ul className="mt-1">
          {items.map((item) => (
            <li key={item.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-line py-1.5 text-[12px] first:border-t-0">
              <span className="min-w-0 flex-1 truncate text-ink">{item.id}</span>
              <span className="text-ink-3">{item.adopted_at}</span>
              <span className="text-ink-3">{item.content_hash.slice(0, 12)}</span>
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
          <p className="text-[12px] text-ink-3">版本 {detailFor.id} 的规划内容</p>
          <pre className="mt-1 max-h-64 overflow-auto whitespace-pre-wrap break-words text-[12px] text-ink">
            {JSON.stringify(detailFor.summary, null, 2)}
          </pre>
          <Button className="mt-1" size="xs" variant="quiet" onClick={() => setDetailFor(null)}>收起版本内容</Button>
        </div>
      ) : null}
      {message ? <p role="status" className="mt-2 text-[12px] text-ink-2">{message}</p> : null}
    </section>
  );
}
