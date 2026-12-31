import { useState, type ReactNode } from 'react';
import { Xmark } from 'iconoir-react';
import { ProjectSelect } from '../../components/forms/ProjectSelect';
import { ProjectTextAreaField } from '../../components/forms/ProjectTextAreaField';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import { Button } from '../../components/ui/Button';
import { fetchEntities, fetchThreads } from '../../services/story';
import type { PlotBuffer } from './buffer';
import { connect as addEdge, duplicateScene, makePrivate, moveScene, removeScene, routeEdges, routeScenes } from './editor';
import { fieldLabels, edgeLabels } from './projection';
import type { PlotContent, PlotEdge, PlotNode } from './types';

interface Props {
  buffer: PlotBuffer;
  content: PlotContent;
  readOnly: boolean;
}

export function PlotInspector({ buffer, content, scene, insert, inspect, connect, readOnly, expanded, actions, panel, close }: Props & {
  expanded: boolean; actions: ReactNode; panel: string;
  scene: PlotNode;
  close: () => void;
  insert: (index: number) => void;
  inspect: (id: string) => void;
  connect: (from: string, to: string, edge?: PlotEdge) => void;
}) {
  const [deleting, setDeleting] = useState(false);
  const scenes = routeScenes(content);
  const index = scenes.findIndex(n => n.id === scene.id);
  const routes = content.routes.filter(r => r.node_ids.includes(scene.id));
  const links = routeEdges(content).filter(e => e.from === scene.id || e.to === scene.id);
  const savedLock = buffer.snapshot().graph.nodes.find(n => n.id === scene.id)?.locked;
  const [editShared, setEditShared] = useState(false);
  const disabled = readOnly || scene.locked || (routes.length > 1 && !editShared);
  const update = (fields: Partial<PlotNode>) => {
    const nodes = content.nodes.map(n => n.id === scene.id ? { ...n, ...fields, modified_by: 'author' as const } : n);
    buffer.edit({ ...content, nodes }, scene.id + ':' + Object.keys(fields)[0]);
  };
  const copy = (privateCopy: boolean) => {
    const next = privateCopy ? makePrivate(content, scene.id) : duplicateScene(content, scene.id);
    buffer.edit(next);
    inspect(routeScenes(next)[privateCopy ? index : index + 1].id);
  };
  const atLimit = content.nodes.length >= 64;
  return (
    <section aria-label="场景详情" className="grid min-w-0 gap-1 @2xl:grid-cols-[minmax(0,1fr)_auto]">
      <div className="flex min-w-0 items-center gap-2">
        <span className="numeric shrink-0 text-meta font-medium text-ink-2">第 {index + 1} 场</span>
        <ProjectTextField label="场景标题" labelClassName="sr-only" className="flex-1" inputClassName="h-8"
          value={scene.title} disabled={disabled} placeholder="这一场发生什么？"
          maxLength={4096} onChange={title => update({ title })} />
        {scene.locked && <span className="shrink-0 text-meta text-ink-3">已锁定</span>}
      </div>
      <div className="flex flex-wrap items-center gap-1">{actions}
        <Button size="xs" variant="quiet" title="收起场景编辑" aria-label="收起场景编辑" onClick={close}>
          <Xmark aria-hidden className="size-4" />
        </Button>
      </div>
      {routes.length > 1 && <div className="col-span-full grid gap-2 text-meta text-orange">
        <p>此处的修改将影响 {routes.map(r => '「' + r.title + '」').join('、')}。</p>
        <Button size="xs" disabled={readOnly || scene.locked || atLimit} onClick={() => copy(true)}>复制为当前路线专属场景</Button>
        <Button size="sm" variant="quiet" disabled={readOnly || scene.locked} aria-pressed={editShared}
          onClick={() => setEditShared(!editShared)}>{editShared ? '停止共同编辑' : '同时修改这些路线'}</Button>
      </div>}
      {expanded && <div id={panel + '-details'} className="col-span-full grid min-w-0 gap-3 border-t border-line bg-surface p-2">
      <div className="flex flex-wrap gap-2">
        <Button size="xs" disabled={readOnly || atLimit} onClick={() => insert(index)}>前插</Button>
        <Button size="xs" disabled={readOnly || atLimit} onClick={() => insert(index + 1)}>后插</Button>
        <Button size="xs" disabled={disabled || !index} onClick={() => buffer.edit(moveScene(content, scene.id, -1))}>上移</Button>
        <Button size="xs" disabled={disabled || index === scenes.length - 1} onClick={() => buffer.edit(moveScene(content, scene.id, 1))}>下移</Button>
        <Button size="xs" disabled={readOnly || atLimit} onClick={() => copy(false)}>复制场景</Button>
        <Button size="xs" disabled={readOnly || scenes.length < 2}
          onClick={() => connect(scene.id, scenes.find(n => n.id !== scene.id)!.id)}>添加连线</Button>
        <Button size="xs" variant="quiet" disabled={readOnly || scene.locked || savedLock} onClick={() => setDeleting(value => !value)}>移出本线</Button>
      </div>
      {deleting && <div className="grid gap-2 text-meta text-orange">
        <p>移出会同时移除本路线中的 {links.length} 条相关连线。{routes.length > 1 ? '其他路线保留此场景。' : '场景将从图中删除。'}</p>
        <Button size="xs" variant="danger" disabled={readOnly || scene.locked || savedLock} onClick={() => {
          buffer.edit(removeScene(content, scene.id));
          close();
        }}>确认移出</Button>
      </div>}
      {(['action', 'outcome'] as const).map(key => <ProjectTextAreaField key={key} label={fieldLabels[key]}
        maxLength={4096} rows={2} disabled={disabled} value={scene[key] ?? ''} onChange={value => update({ [key]: value })} />)}
      <details className="text-meta">
        <summary className="cursor-pointer font-medium">目标、阻力与角色认知</summary>
        <div className="mt-2 grid gap-2">
          {(['goal', 'obstacle', 'knowledge_delta', 'emotion', 'subtext', 'notes'] as const).map(key =>
            <ProjectTextAreaField key={key} label={fieldLabels[key]} rows={2} maxLength={4096}
              value={scene[key] ?? ''} disabled={disabled} onChange={value => update({ [key]: value })} />)}
        </div>
      </details>
      <details className="text-meta">
        <summary className="cursor-pointer font-medium">时空、人物与故事线</summary>
        <div className="mt-2 grid gap-2">
          {(['kind', 'time_anchor', 'location'] as const).map(key =>
            <ProjectTextField key={key} label={fieldLabels[key]} maxLength={4096}
              value={scene[key] ?? ''} disabled={disabled} onChange={value => update({ [key]: value })} />)}
          <Cast projectId={buffer.snapshot().graph.project_id} scene={scene} update={update} disabled={!!disabled} />
        </div>
      </details>
      {!!links.length && <div className="grid gap-1 text-meta">
        <strong>关联场景</strong>
        {links.map(edge => <button key={edge.id} type="button" className="rounded-control bg-inset px-2 py-1 text-left hover:bg-hover"
          disabled={readOnly} onClick={() => connect(edge.from, edge.to, edge)}>
          {scenes.find(n => n.id === edge.from)?.title} → {scenes.find(n => n.id === edge.to)?.title} · {edgeLabels[edge.kind]}
          <span className="block text-ink-2">{edge.reason}</span>
        </button>)}
      </div>}
      </div>}
    </section>
  );
}

function Cast({ projectId, scene, update, disabled }: {
  projectId: string; scene: PlotNode; update: (fields: Partial<PlotNode>) => void; disabled: boolean;
}) {
  const [query, setQuery] = useState('');
  const [actors, setActors] = useState<{ id: string; name: string }[]>([]);
  const [threads, setThreads] = useState<{ id: string; title: string }[]>([]);
  const [message, setMessage] = useState('');
  const selected = scene.actor_ids ?? [];
  const lookup = async () => {
    setMessage('正在检索…');
    const [people, lines] = await Promise.all([
      fetchEntities(projectId, { kind: 'character', q: query.trim() || undefined, limit: 60 }),
      fetchThreads(projectId, { limit: 100 }),
    ]);
    if (people.kind === 'ok') setActors(people.entities);
    if (lines.kind === 'ok') setThreads(lines.threads);
    setMessage(people.kind === 'ok' && lines.kind === 'ok' ? '' : '部分资料未能读取，请重试。');
  };
  return <>
    <ProjectTextField label="搜索人物" value={query} onChange={setQuery} />
    <Button size="xs" onClick={() => void lookup().catch(() => setMessage('资料读取失败。'))}>检索人物与故事线</Button>
    {message && <p role="status">{message}</p>}
    <div className="flex max-h-36 flex-wrap gap-2 overflow-auto">
      {Array.from(new Set([...selected, ...actors.map(a => a.id)])).map(id => <Button key={id}
        size="xs" aria-pressed={selected.includes(id)} variant={selected.includes(id) ? 'primary' : 'ghost'}
        disabled={disabled} onClick={() => update({ actor_ids: selected.includes(id) ? selected.filter(x => x !== id) : [...selected, id] })}>
        {actors.find(a => a.id === id)?.name || id}
      </Button>)}
    </div>
    <ProjectSelect label="故事线" value={scene.thread_id || null} disabled={disabled}
      options={threads.map(t => ({ id: t.id, label: t.title }))} onChange={value => update({ thread_id: value || '' })} />
    {scene.thread_id && <Button size="xs" disabled={disabled} onClick={() => update({ thread_id: '' })}>移除故事线</Button>}
  </>;
}

export function PlotLink({ from, to, edge, content, buffer, close, readOnly }: Props & {
  from: string; to: string; edge?: PlotEdge; close: () => void;
}) {
  const [start, setStart] = useState(from);
  const [end, setEnd] = useState(to);
  const [kind, setKind] = useState<PlotEdge['kind']>(edge?.kind ?? 'cause');
  const [reason, setReason] = useState(edge?.reason ?? '');
  const options = routeScenes(content).map((n, i) => ({ id: n.id, label: (i + 1) + ' · ' + (n.title || '待定') }));
  const invalid = start === end || !options.some(o => o.id === start) || !options.some(o => o.id === end);
  return <div className="grid gap-2 rounded-card border border-line p-3">
    <ProjectSelect label="连线起点" value={start} options={options} onChange={id => { if (id) setStart(id); }} />
    <ProjectSelect label="连线终点" value={end} options={options} onChange={id => { if (id) setEnd(id); }} />
    <ProjectSelect label="关系" value={kind} options={Object.entries(edgeLabels).map(([id, label]) => ({ id, label }))}
      onChange={id => { if (id) setKind(id as PlotEdge['kind']); }} />
    <ProjectTextField label="关系说明" value={reason} maxLength={4096} onChange={setReason} />
    <div className="flex flex-wrap gap-2">
      <Button size="sm" variant="primary" disabled={invalid || readOnly || (!edge && content.edges.length >= 160)} onClick={() => {
        buffer.edit(edge ? { ...content, edges: content.edges.map(e => e.id !== edge.id ? e : {
          ...e, from: start, to: end, kind, reason,
        }) } : addEdge(content, start, end, kind, reason));
        close();
      }}>保存连线</Button>
      {edge && <Button size="sm" disabled={readOnly} onClick={() => {
        buffer.edit({ ...content, edges: content.edges.filter(e => e.id !== edge.id) }); close();
      }}>删除连线</Button>}
      <Button size="sm" variant="quiet" onClick={close}>取消</Button>
    </div>
  </div>;
}
