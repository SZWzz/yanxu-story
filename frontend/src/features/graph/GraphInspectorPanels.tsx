import { useState } from 'react';
import { Button } from '../../components/ui/Button';
import { ProjectSelect } from '../../components/forms/ProjectSelect';
import type { StoryGraphNode, StoryGraphProjection, StoryGraphWithheld } from '../../services/story';
import { edgeLabel } from './graphVisuals';
import { REASON_LABEL, kindLabel, nodeKey, recordTypeLabel, statusLabel } from './graphCanvasParts';

export type GraphSortKey = 'name' | 'kind' | 'status' | 'degree';
export type GraphSort = { key: GraphSortKey; dir: 'asc' | 'desc' } | null;

export function GraphListView({
  nodes,
  edges,
  withheld,
  relationLabels,
  sort,
  onSortChange,
  onSelect,
  entityOptions = [],
  relationTypeOptions = [],
  creatingRelationship = false,
  onCreateRelationship,
}: {
  nodes: StoryGraphNode[];
  edges: StoryGraphProjection['edges'];
  withheld: StoryGraphWithheld[];
  relationLabels: Record<string, string>;
  sort: GraphSort;
  onSortChange: (next: GraphSort) => void;
  onSelect: (key: string) => void;
  entityOptions?: readonly { id: string; label: string }[];
  relationTypeOptions?: readonly { id: string; label: string }[];
  creatingRelationship?: boolean;
  onCreateRelationship?: (args: { source_entity_id: string; target_entity_id: string; relation_type: string }) => Promise<void>;
}) {
  const [pair, setPair] = useState({ source: '', type: '', target: '' });
  const labelOf = (type: string, id: string) => {
    const node = nodes.find((row) => row.type === type && row.id === id);
    if (node) return node.label;
    const hidden = withheld.find((row) => row.graph_kind !== 'edge' && row.record_type === type && row.record_id === id);
    return hidden ? '身份未披露' : id;
  };
  const degree = new Map<string, number>();
  for (const edge of edges) {
    degree.set(`${edge.source_type}:${edge.source}`, (degree.get(`${edge.source_type}:${edge.source}`) ?? 0) + 1);
    degree.set(`${edge.target_type}:${edge.target}`, (degree.get(`${edge.target_type}:${edge.target}`) ?? 0) + 1);
  }

  /** 点同一列表头切换方向；换列时从升序开始（度数从高到低更常用，所以它反过来）。 */
  const toggleSort = (key: GraphSortKey) => {
    if (sort?.key === key) {
      onSortChange({ key, dir: sort.dir === 'asc' ? 'desc' : 'asc' });
      return;
    }
    onSortChange({ key, dir: key === 'degree' ? 'desc' : 'asc' });
  };
  const ariaSort = (key: GraphSortKey) =>
    sort?.key === key ? (sort.dir === 'asc' ? 'ascending' : 'descending') : 'none';

  const sortedNodes = (() => {
    if (!sort) return nodes;
    const factor = sort.dir === 'asc' ? 1 : -1;
    const value = (node: StoryGraphNode) => {
      if (sort.key === 'name') return node.label;
      if (sort.key === 'kind') return kindLabel(node);
      if (sort.key === 'status') return statusLabel(node.status);
      return degree.get(nodeKey(node)) ?? 0;
    };
    return [...nodes].sort((left, right) => {
      const a = value(left);
      const b = value(right);
      if (typeof a === 'number' && typeof b === 'number') return (a - b) * factor;
      return String(a).localeCompare(String(b), 'zh-CN') * factor;
    });
  })();

  const sortHeader = (label: string, sortKey: GraphSortKey, align?: 'right') => (
    <th scope="col" aria-sort={ariaSort(sortKey)} className={`pb-1 font-normal ${align === 'right' ? 'text-right' : ''}`}>
      <button
        type="button"
        onClick={() => toggleSort(sortKey)}
        className="inline-flex min-h-8 items-center gap-1 rounded-chip px-1 hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
      >
        {label}
        <span aria-hidden className="text-meta">{sort?.key === sortKey ? (sort.dir === 'asc' ? '↑' : '↓') : '↕'}</span>
      </button>
    </th>
  );

  return (
    <div
      data-testid="graph-list"
      className="flex min-h-0 min-w-0 flex-1 flex-col gap-4 overflow-y-auto rounded-card bg-surface p-4 shadow-card"
    >
      <section aria-label="节点清单">
        <h2 className="text-ui font-semibold text-ink">节点 · <span className="font-mono numeric">{nodes.length}</span></h2>
        <table className="mt-2 w-full table-fixed border-collapse text-ui">
          <thead>
            <tr className="text-left text-meta text-ink-3">
              {sortHeader('名称', 'name')}
              {sortHeader('类型', 'kind')}
              {sortHeader('状态', 'status')}
              {sortHeader('关系', 'degree', 'right')}
            </tr>
          </thead>
          <tbody>
            {sortedNodes.map((node) => {
              const key = nodeKey(node);
              return (
                <tr key={key} data-testid="graph-list-node" className="border-t border-line-soft">
                  <td className="min-w-0 py-1 pr-2">
                    <button
                      type="button"
                      onClick={() => onSelect(key)}
                      className="min-h-11 w-full min-w-0 break-words text-left text-ink hover:text-accent-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent sm:min-h-8 [overflow-wrap:anywhere]"
                    >
                      {node.label}
                    </button>
                  </td>
                  <td className="py-1 pr-2 text-ink-2">{kindLabel(node)}</td>
                  <td className="py-1 pr-2 text-ink-3">{statusLabel(node.status)}</td>
                  <td className="py-1 text-right font-mono text-meta text-ink-3">{degree.get(key) ?? 0}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </section>

      <section aria-label="关系清单">
        <h2 className="text-ui font-semibold text-ink">关系 · <span className="font-mono numeric">{edges.length}</span></h2>
        <table className="mt-2 w-full table-fixed border-collapse text-ui">
          <thead>
            <tr className="text-left text-meta text-ink-3">
              <th scope="col" className="w-[38%] pb-1 font-normal">起点</th>
              <th scope="col" className="w-[24%] pb-1 font-normal">关系</th>
              <th scope="col" className="w-[38%] pb-1 font-normal">终点</th>
            </tr>
          </thead>
          <tbody>
            {edges.map((edge) => (
              <tr key={edge.id} data-testid="graph-list-edge" className="border-t border-line-soft">
                <td className="min-w-0 py-1 pr-2 break-words text-ink [overflow-wrap:anywhere]">
                  {labelOf(edge.source_type, edge.source)}
                </td>
                <td className="py-1 pr-2 text-ink-2">{edgeLabel(edge, relationLabels)}</td>
                <td className="min-w-0 py-1 break-words text-ink [overflow-wrap:anywhere]">
                  {labelOf(edge.target_type, edge.target)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {onCreateRelationship && entityOptions.length >= 2 && relationTypeOptions.length > 0 ? (
          <div className="mt-3 flex flex-wrap items-end gap-2 border-t border-line-soft pt-3 text-ui">
            <ProjectSelect
              label="起点"
              ariaLabel="起点"
              labelClassName="sr-only"
              className="min-w-36 flex-1"
              value={pair.source}
              placeholder="选择起点"
              options={entityOptions.map((item) => ({ id: item.id, label: item.label }))}
              onChange={(source) => setPair((current) => ({ ...current, source: source ?? '' }))}
            />
            <ProjectSelect
              label="连线类型"
              ariaLabel="连线类型"
              labelClassName="sr-only"
              className="min-w-32 flex-1"
              value={pair.type}
              placeholder="选择类型"
              options={relationTypeOptions.map((item) => ({ id: item.id, label: item.label }))}
              onChange={(type) => setPair((current) => ({ ...current, type: type ?? '' }))}
            />
            <ProjectSelect
              label="终点"
              ariaLabel="终点"
              labelClassName="sr-only"
              className="min-w-36 flex-1"
              value={pair.target}
              placeholder="选择终点"
              options={entityOptions.map((item) => ({ id: item.id, label: item.label }))}
              onChange={(target) => setPair((current) => ({ ...current, target: target ?? '' }))}
            />
            <Button
              size="sm"
              disabled={!pair.source || !pair.target || !pair.type || pair.source === pair.target || creatingRelationship}
              onClick={() => {
                void onCreateRelationship({
                  source_entity_id: pair.source,
                  target_entity_id: pair.target,
                  relation_type: pair.type,
                }).then(() => setPair({ source: '', type: '', target: '' }));
              }}
            >
              建立连接
            </Button>
          </div>
        ) : null}
      </section>
    </div>
  );
}

function LinkList({
  title,
  rows,
  direction,
  selectedKey,
  byKey,
  relationLabels,
  onSelect,
}: {
  title: string;
  rows: StoryGraphProjection['edges'];
  direction: 'out' | 'in';
  selectedKey: string;
  byKey: Map<string, StoryGraphNode>;
  relationLabels: Record<string, string>;
  onSelect: (key: string) => void;
}) {
  return (
    <section>
      <h3 className="text-ui font-medium text-ink">{title}</h3>
      {rows.length === 0 ? (
        <p className="mt-2 text-meta text-ink-3">没有。</p>
      ) : (
        <ul className="mt-2 flex flex-col gap-2">
          {rows.map((edge) => {
            const key = direction === 'out'
              ? `${edge.target_type}:${edge.target}`
              : `${edge.source_type}:${edge.source}`;
            const node = key === selectedKey ? null : byKey.get(key) ?? null;
            return (
              <li key={edge.id} className="flex min-h-11 min-w-0 items-start gap-2 rounded-control bg-inset px-2.5 py-2 text-ui sm:min-h-8">
                <button
                  type="button"
                  className="min-w-0 flex-1 break-words text-left text-ink [overflow-wrap:anywhere] hover:text-accent-ink"
                  onClick={() => onSelect(key)}
                >
                  {node?.label ?? '身份未披露'}
                </button>
                <span className="shrink-0 text-meta text-ink-3">{edgeLabel(edge, relationLabels)}</span>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

export function NodeDetail({
  node,
  graph,
  outgoing,
  incoming,
  byKey,
  relationLabels,
  onSelect,
  onFocus,
  onOpenEntity,
  onOpenChapter,
}: {
  node: StoryGraphNode;
  graph: StoryGraphProjection;
  outgoing: StoryGraphProjection['edges'];
  incoming: StoryGraphProjection['edges'];
  byKey: Map<string, StoryGraphNode>;
  relationLabels: Record<string, string>;
  onSelect: (key: string) => void;
  onFocus: (node: StoryGraphNode) => void;
  onOpenEntity: (entityId: string) => void;
  onOpenChapter?: (chapterId: string) => void;
}) {
  const degree = new Set([...outgoing, ...incoming].map((edge) => edge.id)).size;
  return (
    <div className="flex flex-col">
      <div className="flex h-6 items-center gap-2 text-meta text-ink-3">
        <span aria-hidden className="size-2 shrink-0 rounded-full bg-accent" />
        <span>选中节点</span>
      </div>
      <header className="mt-2 flex min-h-7 flex-wrap items-start gap-2">
        <h2 className="min-w-0 max-w-full break-words [overflow-wrap:anywhere] text-display font-semibold">{node.label}</h2>
        <span className="shrink-0 rounded-chip bg-accent-tint px-2 py-0.5 text-meta text-accent-ink">{kindLabel(node)}</span>
      </header>
      <p className="mt-2 min-h-5 text-ui text-ink-2">{statusLabel(node.status)}</p>
      <dl className="mt-4 grid grid-cols-[96px_minmax(0,1fr)] gap-x-4">
        {[
          ['关联总数', degree],
          ['它指向', outgoing.length],
          ['谁指向它', incoming.length],
        ].map(([label, value]) => (
          <div key={label} className="col-span-2 grid h-8 grid-cols-[96px_minmax(0,1fr)] items-center gap-4">
            <dt className="text-meta text-ink-3">{label}</dt>
            <dd className="font-mono text-meta text-ink">{value}</dd>
          </div>
        ))}
      </dl>
      <div className="mt-4 border-t border-line-soft pt-4">
        <LinkList title="它指向" rows={outgoing} direction="out" selectedKey={nodeKey(node)} byKey={byKey} relationLabels={relationLabels} onSelect={onSelect} />
      </div>
      <div className="mt-3 border-t border-line-soft pt-3">
        <LinkList title="谁指向它" rows={incoming} direction="in" selectedKey={nodeKey(node)} byKey={byKey} relationLabels={relationLabels} onSelect={onSelect} />
      </div>
      {graph.scope.limited ? (
        <p className="mt-3 border-t border-line-soft pt-3 text-meta text-orange">
          这一屏有 {graph.withheld.filter((row) => row.graph_kind !== 'edge').length} 条记录受当前范围限制，只显示形态。
        </p>
      ) : null}
      <div className="mt-4 flex flex-col gap-2 border-t border-line-soft pt-4">
        <Button className="h-8 w-full rounded-control!" size="sm" variant="accent" onClick={() => onFocus(node)}>以它为焦点看邻域</Button>
        {node.type === 'entity' ? (
          <Button className="h-8 w-full rounded-control! bg-field shadow-none hover:bg-hover" size="sm" variant="quiet" onClick={() => onOpenEntity(node.id)}>打开资料</Button>
        ) : null}
        {node.type === 'chapter' && onOpenChapter ? (
          <Button className="h-8 w-full rounded-control! bg-field shadow-none hover:bg-hover" size="sm" variant="quiet" onClick={() => onOpenChapter(node.id)}>打开正文</Button>
        ) : null}
      </div>
    </div>
  );
}

export function WithheldDetail({ row, onBackToFull }: { row: StoryGraphWithheld; onBackToFull: () => void }) {
  const reason = REASON_LABEL[row.reason ?? ''] ?? '这一条在当前范围里不下发名字与简介。';
  return (
    <div className="flex flex-col">
      <div className="flex h-6 items-center gap-2 text-meta text-ink-3">
        <span aria-hidden className="size-2 shrink-0 rounded-full border border-dashed border-line-strong" />
        <span>选中节点</span>
      </div>
      <header className="mt-2 flex min-h-7 items-center gap-2">
        <h2 className="truncate text-title font-semibold text-ink">身份未披露</h2>
        <span className="shrink-0 rounded-chip bg-inset px-2 py-0.5 text-meta text-ink-2">{recordTypeLabel(row.record_type)}</span>
      </header>
      <p className="mt-3 text-ui text-ink-2">
        能看到的只有形态：节点在图上、边在图上，但名字与简介不下发。
      </p>
      <section className="mt-4 border-t border-line-soft pt-4">
        <h3 className="text-ui font-medium text-ink">为什么看不到</h3>
        <p className="mt-1 text-ui text-ink-2">{reason}</p>
      </section>
      <div className="mt-4 border-t border-line-soft pt-4">
        <Button className="h-8 w-full rounded-control!" size="sm" variant="accent" onClick={onBackToFull}>切回全项目</Button>
      </div>
    </div>
  );
}
