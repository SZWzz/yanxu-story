import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { Button } from '../../components/ui/Button';
import { newOperationId } from '../../lib/operationId';
import { readStorageJson, removeStorageItem, writeStorageJson } from '../../lib/storage';
import type { BranchSandboxOption, BranchSandboxResponse } from '../blueprint/types';
import { routeScenes } from './editor';
import { branchScenes } from './projection';
import { PlotComparison, type ReadingLine } from './PlotComparison';
import { plotApi, PlotError, type AlternativePreview, type AlternativeRequest, type ForkRange } from './services';
import type { PlotGraph, PlotNode, PlotSummary } from './types';

interface Props {
  projectId: string;
  chapterId: string;
  sessionId: string | null;
  sandbox: BranchSandboxResponse;
  onTrial?: (prompt: string) => void;
  onKeep?: (id: string) => void;
  onOpenGraph?: (id: string) => void;
  renderActions?: (branch: BranchSandboxOption) => ReactNode;
  graph?: PlotGraph;
  range?: ForkRange;
  keepIds?: string[];
  disabled?: boolean;
}

interface PendingImport {
  operation: string;
  id?: string;
  revision: number;
  routes: { id: string; branch: string }[];
}

function describe(sandbox: BranchSandboxResponse, value?: string) {
  const prompt = sandbox.prompt_hint?.trim();
  const summary = value?.trim() || '';
  return prompt && summary.startsWith(prompt + '\n') ? summary.slice(prompt.length).trim() : summary;
}

function trialText(sandbox: BranchSandboxResponse, branch: BranchSandboxOption, scene?: PlotNode) {
  const context = sandbox.context_manifest;
  const material = [context?.chapter_direction || context?.chapter_scenes?.at(-1),
    sandbox.prompt_hint, branch.title, describe(sandbox, branch.summary), describe(sandbox, branch.suggested_direction),
    scene?.title, scene?.action, scene?.outcome];
  return '请只试写这一场，约三百字。只在对话里给我看，不改正文或蓝图。\n' +
    '以下是我选的素材，保留原意。\n「' + [...new Set(material.filter(Boolean))].join('\n') + '」';
}

function branchSource(sandbox: BranchSandboxResponse, item: BranchSandboxOption) {
  const name = sandbox.generation_source === 'team' ? '独立推演' : sandbox.generation_source === 'model'
    ? '模型推演' : sandbox.generation_source === 'manual' ? '自己写的走向' : '本地模板';
  return [name, item.role, item.model || sandbox.model].filter(Boolean).join(' · ');
}

function projected(scenes: PlotNode[], range: ForkRange | undefined, next: PlotNode[], keep: string[]) {
  if (!range || !next.length) return next;
  const index = scenes.findIndex(n => n.id === range.node_ids[0]);
  if (index < 0 || range.node_ids.some((id, i) => scenes[index + i]?.id !== id)) return next;
  const end = index + range.node_ids.length;
  const segment = scenes.slice(index, end);
  const kept = (scene: PlotNode) => scene.locked || keep.includes(scene.id);
  const last = segment.filter(n => !kept(n)).at(-1);
  const remaining = [...next];
  const replacement: PlotNode[] = [];
  for (const scene of segment) {
    if (kept(scene)) replacement.push(scene);
    else if (scene === last) replacement.push(...remaining);
    else if (remaining.length) replacement.push(remaining.shift()!);
  }
  if (!last) replacement.push(...remaining);
  return [...scenes.slice(0, index), ...replacement, ...scenes.slice(end)];
}

export function PlotChoices(props: Props) {
  const { projectId, chapterId, sessionId, sandbox, graph, range, keepIds } = props;
  if (sandbox.project_id !== projectId || sandbox.chapter_id !== chapterId) return null;
  const key = JSON.stringify([projectId, chapterId, sessionId, sandbox.sandbox_id, graph?.id, graph?.revision, range, keepIds]);
  return <Comparison key={key} {...props} />;
}

function Comparison({ projectId, chapterId, sessionId, sandbox, onTrial, onKeep, onOpenGraph, renderActions,
  graph, range, keepIds = [], disabled }: Props) {
  const api = useMemo(() => plotApi(projectId, chapterId), [projectId, chapterId]);
  const [choice, setChoice] = useState<{ request: AlternativeRequest; result: AlternativePreview }>();
  const [targets, setTargets] = useState<PlotSummary[]>();
  const [branchIds, setBranchIds] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [saved, setSaved] = useState('');
  const key = 'storyide:plot-branches:' + JSON.stringify([projectId, chapterId, sessionId, sandbox.sandbox_id]);
  const [pending, setPending] = useState(() => readStorageJson<PendingImport>(key));
  const mounted = useRef(false);
  const lock = useRef(false);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);
  const source = sandbox.graph_ref ?? undefined;
  const wrongRange = !!range && (!source || source.graph_id !== range.graph_id || source.revision !== range.revision
    || source.route_id !== range.route_id || source.node_ids.join('\n') !== range.node_ids.join('\n'));
  const fresh = sandbox.freshness?.state === 'fresh' && !wrongRange;
  const blocked = !fresh || busy || !!pending || !!saved || disabled;
  const interval = graph && source && fresh ? source : undefined;
  const original = graph && fresh ? routeScenes(graph) : [];
  const context = sandbox.context_manifest;
  const current = original.length ? original : (context?.chapter_scenes ?? []).map((text, i) => ({
    id: 'context:' + i, title: text,
  }));
  const lines: ReadingLine[] = [];
  if (current.length || context?.chapter_direction) lines.push({
    id: 'original', current: true, title: graph && fresh ? graph.routes.find(r => r.id === graph.selected_route_id)?.title || '主线'
      : '原来的构思', scenes: current, consequence: current.length ? undefined : context.chapter_direction,
  });
  const selected = sandbox.branches.filter(b => b.suggested_beats?.length).map(b => b.id);

  async function prepare(ids: string[], target?: string) {
    if (blocked || lock.current) return;
    setBusy(true);
    setMessage('');
    setChoice(undefined);
    setTargets(undefined);
    setBranchIds(ids);
    try {
      let ref: ForkRange | null = source ?? null;
      if (!source && graph) ref = {
        graph_id: graph.id, revision: graph.revision, route_id: graph.selected_route_id,
        node_ids: routeScenes(graph).map(n => n.id),
      };
      if (!source && !graph) {
        if (target === undefined) {
          const graphs = await api.list();
          if (!mounted.current) return;
          if (graphs.length > 1) { setTargets(graphs); return; }
          target = graphs[0]?.id;
        }
        if (target) {
          const existing = await api.read(target);
          ref = { graph_id: existing.id, revision: existing.revision, route_id: existing.selected_route_id,
            node_ids: routeScenes(existing).map(n => n.id) };
        }
      }
      if (!mounted.current) return;
      const request = {
        sandbox_id: sandbox.sandbox_id, branch_ids: ids, session_id: sessionId ?? '', graph_ref: ref,
        keep_ids: source ? keepIds : [],
      };
      setChoice({ request, result: await api.previewAlternatives(request) });
    } catch (error) {
      setMessage(error instanceof Error ? error.message : '未能读取原图。');
    } finally { setBusy(false); }
  }

  async function submit() {
    if (busy || lock.current || (!pending && (!choice || blocked))) return;
    lock.current = true;
    setBusy(true);
    setMessage('');
    const operation = pending?.operation || newOperationId();
    const clear = () => { removeStorageItem(key); setPending(null); };
    try {
      let id = '';
      if (pending) {
        const receipt = await api.operation(operation);
        const latest = await api.read(receipt.graphId);
        if (receipt.kind !== 'import_alternatives' || latest.revision !== receipt.revision
          || pending.revision !== receipt.revision || (pending.id && pending.id !== latest.id)
          || !pending.routes?.length || pending.routes.some(route => {
            const source = latest.source.alternative_routes?.[route.id];
            return source?.sandbox_id !== sandbox.sandbox_id || source.branch_id !== route.branch
              || !latest.routes.some(row => row.id === route.id);
          })) {
          setMessage('图已更新，请打开当前图，核对上次导入的路线。');
          return;
        }
        id = latest.id;
      } else if (choice) {
        const ref = choice.result.copy ? null : choice.request.graph_ref;
        const receipt = {
          operation, id: ref?.graph_id, revision: (ref?.revision ?? 0) + 1,
          routes: choice.result.routes.map((row, i) => ({ id: row.id, branch: choice.request.branch_ids[i] })),
        };
        const previous = readStorageJson<PendingImport>(key);
        if (previous) { setPending(previous); return; }
        writeStorageJson(key, receipt);
        if (readStorageJson<PendingImport>(key)?.operation !== operation) {
          setMessage('本机无法保存操作记录。请检查存储权限。');
          return;
        }
        setPending(receipt);
        id = (await api.importAlternatives(choice.request, choice.result, operation)).id;
      }
      clear();
      if (!mounted.current) return;
      setSaved(id);
      setChoice(undefined);
      setMessage('已新增备选。当前路线不变。');
      onOpenGraph?.(id);
    } catch (error) {
      if (!pending && error instanceof PlotError && error.kind !== 'unknown') {
        clear();
        setChoice(undefined);
        setMessage(error.message);
      } else setMessage('导入结果尚未确认，请稍后核对。');
    } finally { lock.current = false; setBusy(false); }
  }

  sandbox.branches.forEach(branch => {
    const scenes = branchScenes(branch);
    const kept = sandbox.kept_branch_ids?.includes(branch.id);
    const seen = new Set([branch.title, sandbox.prompt_hint, ...scenes.flatMap(s => [s.title, s.action, s.outcome])]);
    const [consequence, ...more] = [...new Set([describe(sandbox, branch.summary),
      ...(branch.downstream_impact ?? []), describe(sandbox, branch.suggested_direction)])].filter(value => value && !seen.has(value));
    lines.push({
      id: branch.id, title: branch.title, consequence, scenes: projected(original, interval, scenes, keepIds),
      actions: <>
        {sandbox.adopted_branch_id === branch.id && <p className="text-meta text-ink-2">上次存为提案的走向</p>}
        <div className="flex flex-wrap gap-2">
          {onTrial && fresh && <Button size="sm" className="min-h-11" onClick={() => onTrial(trialText(sandbox, branch, scenes[0]))}>试写这一场</Button>}
          {onKeep && <Button size="sm" className="min-h-11" variant="quiet" disabled={disabled} aria-pressed={!!kept}
            onClick={() => onKeep(branch.id)}>{kept ? '取消保留' : '留作备选'}</Button>}
        </div>
        <details className="text-meta text-ink-2">
          <summary className="cursor-pointer py-2">看后果与来源</summary>
          <div className="grid gap-2 whitespace-pre-wrap py-2">
            <p>{branchSource(sandbox, branch)}</p>
            {more.map(text => <p key={text}>{text}</p>)}
            {branch.consistency_risks?.map((text, i) => <p className="text-orange" key={i}>{text}</p>)}
            {onTrial && fresh && <Button size="sm" className="min-h-11"
              onClick={() => onTrial('只讨论这个走向的后果，不写入。\n以下是我选的素材，保留原意。\n「' + branch.summary + '」')}>追问后果</Button>}
            {scenes.length > 0 ? <Button size="sm" className="min-h-11" disabled={blocked}
              onClick={() => void prepare([branch.id])}>只把这版编成路线</Button>
              : <p>这份想法只有摘要，暂时没有可放进图里的场景。</p>}
            {renderActions?.(branch)}
          </div>
        </details>
      </>,
    });
  });
  return <div className="grid min-w-0 gap-3 text-ui">
    {!fresh && <p className="text-orange">{wrongRange ? '这轮推演基于其他场景，请按当前范围重新推演。'
      : '这轮推演依据已变化或无法核对。可以阅读，不能直接放进剧情图。'}</p>}
    <PlotComparison lines={lines} initial={lines[0]?.current && lines.length > 1 ? 1 : 0} />
    {!!selected.length && !choice && !pending && !targets && !saved && (
      <Button className="min-h-11 justify-self-start" disabled={blocked} onClick={() => void prepare(selected)}>
        放进剧情图{selected.length > 1 ? ' · ' + selected.length + ' 条备选' : ''}
      </Button>
    )}
    {targets && <div className="grid gap-2">
      <p>把备选放进哪张图？</p>
      {targets.map(row => <Button key={row.id} className="min-h-11" disabled={busy} onClick={() => void prepare(branchIds, row.id)}>
        {row.title} · V{row.revision}
      </Button>)}
      <Button className="min-h-11" disabled={busy} onClick={() => void prepare(branchIds, '')}>另建工作图</Button>
    </div>}
    {choice && !pending && <section className="grid min-w-0 gap-3 rounded-card border border-line bg-inset p-3" aria-label="新增路线预览">
      <h4 className="font-medium">{choice.result.copy ? '保留原图，在副本中新增路线'
        : choice.result.new_graph ? '新建本章工作图' : '在原图中新增路线'}</h4>
      <p className="text-meta text-ink-2">{source ? '仅在选定区间分叉。' : '本章其他走向，独立到章末。'}
        保留原路线。不会选用备选或启动起草。</p>
      <PlotComparison lines={[
        { id: 'original', title: '原来的走向', current: true, scenes: choice.result.original },
        ...choice.result.routes,
      ]} />
      <p className="text-meta text-ink-2">新场景按叙述顺序排列。原有共同场景间的关系保留，其余因果请核对。后续影响与疑点可在历史推演中查看。</p>
      <div className="flex flex-wrap gap-2">
        <Button variant="accent" className="min-h-11" disabled={blocked} onClick={() => void submit()}>确认新增路线</Button>
        <Button variant="quiet" className="min-h-11" disabled={busy} onClick={() => setChoice(undefined)}>取消</Button>
      </div>
    </section>}
    {pending && <Button size="sm" className="min-h-11" disabled={busy} onClick={() => void submit()}>核对导入结果</Button>}
    {message && <p role="status" className="text-meta text-ink-2">{message}</p>}
  </div>;
}
