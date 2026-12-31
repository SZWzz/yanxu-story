import { useEffect, useState } from 'react';
import { Button } from '../../components/ui/Button';
import { contentOf } from './editor';
import { edgeLabels, fieldLabels } from './projection';
import type { PlotBuffer } from './buffer';
import type { PlotContent, PlotGraph, PlotProposal, PlotRevision } from './types';

function text(value: unknown) {
  if (typeof value === 'boolean') return value ? '是' : '否';
  if (Array.isArray(value)) return value.join('、') || '无';
  return String(value || '无');
}

function fields(doc: PlotContent) {
  const entries = new Map<string, { label: string; value: string }>();
  const title = (id: string) => doc.nodes.find(n => n.id === id)?.title || '待定';
  for (const node of doc.nodes) {
    for (const [key, label] of Object.entries(fieldLabels)) {
      const value = node[key as keyof typeof fieldLabels];
      if (value === undefined && key !== 'title') continue;
      entries.set('node:' + node.id + ':' + key, { label: title(node.id) + ' · ' + label, value: text(value) });
    }
  }
  for (const route of doc.routes) {
    entries.set('route:' + route.id, { label: '路线', value: route.title + ' · ' + route.node_ids.map(title).join(' → ') });
  }
  for (const edge of doc.edges) {
    const route = doc.routes.find(r => r.id === edge.route_id);
    entries.set('edge:' + edge.id, {
      label: (route?.title || '') + ' · 连线',
      value: [title(edge.from), edgeLabels[edge.kind], title(edge.to), edge.reason].join(' '),
    });
  }
  entries.set('selected', { label: '选用路线', value: doc.routes.find(r => r.id === doc.selected_route_id)?.title || '无' });
  return entries;
}

export function PlotDiff({ base, current, proposed }: {
  base?: PlotContent; current: PlotContent; proposed: PlotContent;
}) {
  const before = base && fields(base);
  const actual = fields(current);
  const after = fields(proposed);
  const rows = Array.from(new Set([...(before ?? actual).keys(), ...after.keys()]))
    .filter(key => (before ?? actual).get(key)?.value !== after.get(key)?.value);
  return <div className="max-h-64 overflow-y-auto text-meta [overflow-wrap:anywhere]">
    {!rows.length && <p>没有可见的场景或路线变化。</p>}
    {rows.map(key => (
      <div key={key} className="border-b border-line py-2">
        <strong>{actual.get(key)?.label ?? after.get(key)?.label ?? before?.get(key)?.label}</strong>
        {before && <div className="text-ink-3">原版 · {before.get(key)?.value ?? '未添加'}</div>}
        <div className="text-ink-2">当前 · {actual.get(key)?.value ?? '未添加'}</div>
        <div className="text-accent-ink">对比版 · {after.get(key)?.value ?? '删除'}</div>
      </div>
    ))}
  </div>;
}

interface Props {
  buffer: PlotBuffer;
  graph: PlotGraph;
  content: PlotContent;
  disabled: boolean;
}

export function ProposalReview({ graph, content, buffer, disabled, proposal }: Props & { proposal: PlotProposal }) {
  const [ids, setIds] = useState<string[]>([]);
  const [base, setBase] = useState<PlotContent | null>(null);
  const [failed, setFailed] = useState(false);
  const stale = proposal.base_revision !== graph.revision;
  useEffect(() => {
    if (!stale) return;
    const controller = new AbortController();
    void buffer.api.revision(graph.id, proposal.base_revision, controller.signal)
      .then(doc => { if (!controller.signal.aborted) setBase(doc); })
      .catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [buffer, graph.id, proposal.base_revision, stale]);

  const eligible = proposal.changed_node_ids.filter(id =>
    content.nodes.some(n => n.id === id) && proposal.content.nodes.some(n => n.id === id));
  const resolve = (accept: boolean, node_ids?: string[]) => {
    void buffer.command({ kind: 'resolve', proposal_id: proposal.id, accept, node_ids }).catch(() => {});
  };
  return (
    <section className="grid gap-2 rounded-card border border-line bg-surface p-3 text-meta">
      <strong>助手建议 · 基于 V{proposal.base_revision}</strong>
      <p>{proposal.reason}</p>
      {stale && <p className="text-orange">你已改过这版图。可对照差异，放弃旧建议后重新推演。</p>}
      {failed && <p role="alert">原版暂时无法读取，以下只对比当前版本。</p>}
      <PlotDiff base={base ?? undefined} current={content} proposed={proposal.content} />
      {eligible.length > 1 && !stale && (
        <div className="flex flex-wrap gap-2">
          <p className="w-full text-ink-3">只采用勾选场景的修改，其他改动将被放弃。</p>
          {eligible.map(id => <Button key={id} size="xs" aria-pressed={ids.includes(id)}
            variant={ids.includes(id) ? 'primary' : 'ghost'}
            onClick={() => setIds(old => old.includes(id) ? old.filter(x => x !== id) : [...old, id])}>
            {content.nodes.find(n => n.id === id)?.title || '待定场景'}
          </Button>)}
        </div>
      )}
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="primary" disabled={disabled || stale} onClick={() => resolve(true)}>采用整组</Button>
        {!!ids.length && <Button size="sm" disabled={disabled || stale} onClick={() => resolve(true, ids)}>仅采用所选</Button>}
        <Button size="sm" disabled={disabled} onClick={() => resolve(false)}>放弃建议</Button>
      </div>
    </section>
  );
}

export function PlotVersions({ buffer, graph, content, disabled }: Props) {
  const [items, setItems] = useState<PlotRevision[]>([]);
  const [message, setMessage] = useState('');
  const [preview, setPreview] = useState<{ revision: number; doc: PlotContent } | null>(null);
  const [loading, setLoading] = useState(false);
  const history = async (revision?: number) => {
    setLoading(true);
    setMessage('');
    try {
      if (revision) {
        const doc = await buffer.api.revision(graph.id, revision);
        setPreview({ revision, doc: contentOf(doc) });
      } else {
        setItems(await buffer.api.history(graph.id));
      }
    } catch {
      setMessage('版本读取失败，请稍后再试。');
    } finally {
      setLoading(false);
    }
  };
  const locked = graph.nodes.some(n => n.locked && !preview?.doc.nodes.some(old => old.id === n.id &&
    old.locked && JSON.stringify(old) === JSON.stringify(n)));
  return (
    <details className="rounded-control border border-line px-3 py-2 text-meta"
      onToggle={event => { if (event.currentTarget.open) void history(); }}>
      <summary className="cursor-pointer">版本历史</summary>
      {message && <p role="alert">{message}</p>}
      {loading && <p role="status">正在读取版本…</p>}
      <div className="my-2 flex max-h-32 flex-wrap gap-2 overflow-y-auto">
        {items.map(item => <Button key={item.revision} size="xs" disabled={loading || item.revision === graph.revision}
          aria-pressed={preview?.revision === item.revision} title={item.created_at} onClick={() => void history(item.revision)}>
          V{item.revision} · {item.modified_by === 'agent' ? '助手' : '作者'}
        </Button>)}
      </div>
      {preview && <>
        <PlotDiff current={content} proposed={preview.doc} />
        <p className="my-2 text-ink-3">{locked ? '涉及锁定场景，请先解锁并保存。' : '保留当前蓝图来源和版本历史，恢复后需重新确认。'}</p>
        <Button size="sm" disabled={disabled || locked || loading} onClick={() => buffer.edit(preview.doc)}>
          将 V{preview.revision} 恢复为新版本
        </Button>
      </>}
    </details>
  );
}
