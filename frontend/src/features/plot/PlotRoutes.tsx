import { useState } from 'react';
import { NavArrowDown } from 'iconoir-react';
import { ProjectSelect } from '../../components/forms/ProjectSelect';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import { Button } from '../../components/ui/Button';
import type { PlotBuffer } from './buffer';
import { forkRoute, removeRoute, routeEdges, routeOf, routeScenes, updateRoute } from './editor';
import type { PlotContent, PlotNode } from './types';

export function PlotRoutes({ buffer, content, scene, readOnly, onChangeRoute }: {
  buffer: PlotBuffer; content: PlotContent; scene?: PlotNode; readOnly: boolean; onChangeRoute: () => void;
}) {
  const route = routeOf(content);
  const [title, setTitle] = useState('');
  const [until, setUntil] = useState('');
  const [removing, setRemoving] = useState(false);
  const [open, setOpen] = useState(false);
  if (!route) return null;
  const scenes = routeScenes(content);
  const onward = scenes.slice(scenes.findIndex(n => n.id === scene?.id) + 1);
  const join = onward.some(n => n.id === until) ? until : '';
  const nextTitle = title.trim() || '备选 ' + content.routes.length;
  const change = (next: PlotContent) => {
    buffer.edit(next);
    setRemoving(false);
    setTitle('');
    setUntil('');
    setOpen(false);
    onChangeRoute();
  };
  const full = content.routes.length >= 8 || routeEdges(content).length + content.edges.length > 160;
  const forkCount = scenes.slice(scenes.findIndex(n => n.id === scene?.id),
    join ? scenes.findIndex(n => n.id === join) : undefined).filter(n => !n.locked).length;
  return <details className="min-w-16 flex-1 text-meta" open={open} onToggle={event => setOpen(event.currentTarget.open)}
    onKeyDown={event => { if (event.key === 'Escape') setOpen(false); }}>
    <summary className="flex h-7 cursor-pointer list-none items-center gap-1 rounded-control px-1 hover:bg-hover"
      title="路线对比与分叉" aria-label={'路线对比与分叉，当前选用' + route.title + '，共' + scenes.length + '场'}>
      <strong className="truncate">{route.title || '主线'}</strong>
      <span className="shrink-0 text-ink-3">· {scenes.length}场</span>
      <NavArrowDown aria-hidden className="size-3 shrink-0" />
    </summary>
    <div className="absolute inset-x-0 bottom-full z-30 grid max-h-[50dvh] gap-3 overflow-y-auto rounded-card border border-line bg-surface p-3 shadow-raised">
      <div className="flex items-center justify-between">
        <strong>路线对比与分叉</strong>
        <Button size="xs" variant="quiet" onClick={() => setOpen(false)}>收起</Button>
      </div>
      {content.routes.map(row => {
        const branch = { ...content, selected_route_id: row.id };
        return <div key={row.id} className="grid gap-1 border-b border-line pb-2">
          <div className="flex items-center gap-2">
            <strong className="min-w-0 flex-1 truncate">{row.title}</strong>
            <Button size="xs" disabled={readOnly || row.id === route.id} onClick={() => change(branch)}>
              {row.id === route.id ? '已选用' : '选用这条路线'}
            </Button>
          </div>
          <p className="text-ink-2">{routeScenes(branch).map(n => (n.title || '待定') + (n.locked ? '（锁）' : '')).join(' → ')}</p>
        </div>;
      })}
      <ProjectTextField label="选用路线名称" disabled={readOnly} value={route.title} maxLength={256}
        onChange={value => buffer.edit(updateRoute(content, { title: value }), route.id + ':title')} />
      <ProjectTextField label="备选名称" value={title} maxLength={256} placeholder={nextTitle} onChange={setTitle} />
      {scene && <ProjectSelect label="汇合点" value={join || ' 末尾 '} onChange={id => setUntil(id || '')}
        options={[{ id: ' 末尾 ', label: '不汇合，独立到章末' }, ...onward.map(n => ({ id: n.id, label: n.title || '待定' }))]} />}
      <p className="text-ink-3">共享路线沿用全部场景。分叉复制选中场景到汇合点前的内容，锁定场景保持共享。创建后仍沿用当前路线。</p>
      <div className="flex flex-wrap gap-2">
        <Button size="xs" disabled={readOnly || full} onClick={() => change(forkRoute(content, nextTitle))}>新建共享路线</Button>
        {scene && <Button size="xs" disabled={readOnly || full || !forkCount || content.nodes.length + forkCount > 64}
          onClick={() => change(forkRoute(content, nextTitle, scene.id, join))}>从此场分叉</Button>}
        {content.routes.length > 1 && <Button size="xs" variant={removing ? 'danger' : 'quiet'}
          disabled={readOnly || scenes.some(n => n.locked && !content.routes.some(r => r.id !== route.id && r.node_ids.includes(n.id)))}
          onClick={() => { if (removing) change(removeRoute(content)); else setRemoving(true); }}>
          {removing ? '确认删除本线和专属场景' : '删除选用路线'}
        </Button>}
      </div>
    </div>
  </details>;
}

export function PlotAssist({ content, buffer, selected, selectRange, disabled, prompt }: {
  content: PlotContent; buffer: PlotBuffer; selected: string[]; selectRange: (ids: string[]) => void;
  disabled: boolean; prompt: (message: string, ids: string[]) => Promise<void>;
}) {
  const scenes = routeScenes(content);
  const [until, setUntil] = useState('');
  const [instruction, setInstruction] = useState('');
  const index = scenes.findIndex(n => n.id === selected[0]);
  const onward = scenes.slice(index);
  const interval = onward.slice(0, until ? onward.findIndex(n => n.id === until) + 1 : undefined);
  const nodes = scenes.filter(n => selected.includes(n.id));
  const editable = nodes.filter(n => !n.locked);
  const related = routeEdges(content).filter(e => selected.includes(e.from) || selected.includes(e.to));
  const affected = related.filter(e => selected.includes(e.from) && !selected.includes(e.to));
  const fork = async () => {
    const next = forkRoute(content, '备选 ' + content.routes.length, selected[0], until || undefined, true);
    const replacements = routeScenes(next).filter(n => !content.nodes.some(prev => prev.id === n.id));
    if (!replacements.length) return;
    buffer.edit(next);
    const ids = replacements.map(n => n.id);
    selectRange(ids);
    await prompt('请只重推新备选路线中引用的场景，保留其他路线和汇合点。' + instruction, ids);
  };
  return <section className="grid min-w-0 gap-2 rounded-card border border-line p-3 text-meta">
      <strong>局部推演 · 已选 {selected.length} 场</strong>
      <ProjectSelect label="从当前场景推演到" value={until || ' 末尾 '} onChange={id => setUntil(id === ' 末尾 ' ? '' : id || '')}
        options={[{ id: ' 末尾 ', label: '章末' }, ...onward.map(n => ({ id: n.id, label: n.title || '待定' }))]} />
      <Button size="xs" onClick={() => selectRange(interval.map(n => n.id))}>选中此区间</Button>
      <p>{nodes.map(n => (n.title || '未定') + (n.locked ? '（已锁定）' : '')).join(' → ')}</p>
      <p className="text-ink-3">涉及 {related.length} 条关系，{affected.length} 条指向范围外。只重推选中的未锁定场景。</p>
      <ProjectTextField label="调整要求" value={instruction} onChange={setInstruction} placeholder="例如：保留结局，让转折更自然" />
      <Button size="sm" disabled={disabled || !editable.length} onClick={() => void prompt(
        '请只重推引用的场景，保留锁定场景与范围外的内容，说明后续哪些情节会受影响。' + instruction, editable.map(n => n.id),
      )}>重推所选，带到对话</Button>
      <p className="text-ink-3">也可新建并选用备选，从当前场景分叉到终点前，在终点汇合。选择章末则独立推演到最后。</p>
      <Button size="xs" disabled={disabled || content.routes.length >= 8 || content.edges.length + routeEdges(content).length > 160
        || until === selected[0] || !interval.some(n => !n.locked) || content.nodes.length + interval.filter(n => !n.locked).length > 64}
        onClick={() => void fork()}>新建并选用备选，带到对话</Button>
  </section>;
}
