import { useEffect, useId, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore, type ReactNode } from 'react';
import { Lock, MoreHoriz, Plus, Redo, Undo } from 'iconoir-react';
import { ProjectSelect } from '../../components/forms/ProjectSelect';
import { Button } from '../../components/ui/Button';
import { newOperationId } from '../../lib/operationId';
import { cn } from '../../lib/utils';
import type { PlotBuffer } from './buffer';
import { addScene, moveScene, routeEdges, routeOf, routeScenes, setLock } from './editor';
import { registerPlotFlush } from './flush';
import { PlotDraftLink } from './PlotDraftLink';
import { PlotAuditControl } from './PlotAudit';
import { PlotCanvas } from './PlotCanvas';
import { PlotReading } from './PlotReading';
import { PlotExplore } from './PlotExplore';
import { ContinuityPanel, NeighborCard, usePlotContinuity, type Boundaries, type BoundarySelection, type Side } from './PlotContinuity';
import { PlotInspector, PlotLink } from './PlotInspector';
import { PlotRoutes, PlotAssist } from './PlotRoutes';
import { PlotSources } from './PlotSources';
import { PlotDiff, PlotVersions, ProposalReview } from './PlotVersions';
import { hasUnknownOutcome, plotStatusLabels as statuses, type PlotContent, type PlotEdge, type PlotGraph, type PlotMode, type PlotWorkspaceProps } from './types';
import { usePlotAudit } from './usePlotAudit';
import { usePlotBuildStatus } from '../plotNavigation';

interface Props extends PlotWorkspaceProps {
  buffer: PlotBuffer;
  graphTitle: ReactNode;
  graphActions: ReactNode;
  reload: () => void;
  onImported: (graphId: string) => void;
  copy?: (content: PlotContent, graph: PlotGraph) => void;
}

export function PlotEditor({ buffer, graphTitle, graphActions, chapterControls, chapterTitle, sessionId, target, reload,
  copy, onPrompt, onNavigate, onOpenDocuments, onConfirmed, onImported, onTrial, onPrefillTeam }: Props) {
  const { graph, content, dirty, busy, pending, recovery, error, warning, canUndo, canRedo, latest, retryable } =
    useSyncExternalStore(buffer.subscribe, buffer.snapshot);
  const panel = useId();
  const [more, setMore] = useState(false);
  const [explore, setExplore] = useState<'compare' | 'scene' | 'chapter' | null>(null);
  const returnFocus = useRef<HTMLButtonElement | null>(null);
  useLayoutEffect(() => {
    if (!explore && returnFocus.current) {
      returnFocus.current.focus({ preventScroll: true });
      returnFocus.current = null;
    }
  }, [explore]);
  const [auditFocus, setAuditFocus] = useState<string | null>(null);
  const [details, setDetails] = useState(false);
  const [assist, setAssist] = useState(false);
  const [view, setView] = useState<'顺读' | '全章' | '关系图'>('顺读');
  const [seam, setSeam] = useState<BoundarySelection | null>(null);
  const [expandedList, setExpandedList] = useState<Side | null>(null);
  const [mode, setMode] = useState<PlotMode>(graph.mode);
  const [focus, setFocus] = useState<string[]>(() => target?.nodeId ? [target.nodeId] : []);
  const [locate, setLocate] = useState<{ id: string; token: number } | null>(null);
  const [link, setLink] = useState<{ from: string; to: string; edge?: PlotEdge } | null>(null);
  const [notice, setNotice] = useState('');
  const [composing, setComposing] = useState(false);
  const [cancel, setCancel] = useState(false);
  const [discard, setDiscard] = useState(false);
  const [verifiedRevision, setVerifiedRevision] = useState<number | null>(null);
  const inspector = useRef<HTMLDivElement>(null);
  const linkBox = useRef<HTMLDivElement>(null);
  const mounted = useRef(false);
  const route = routeOf(content);
  const scenes = useMemo(() => routeScenes(content), [content]);
  const edges = useMemo(() => routeEdges(content), [content]);
  const shared = useMemo(() => new Set(content.routes.filter(r => r.id !== content.selected_route_id)
    .flatMap(r => r.node_ids)), [content.routes, content.selected_route_id]);
  const scope = JSON.stringify([graph.project_id, graph.chapter_id, graph.id, content.selected_route_id]);
  const chosen = focus.filter(id => scenes.some(n => n.id === id));
  const selected = chosen.length || !focus.length || !scenes.length ? chosen : [scenes[0].id];
  const scene = scenes.find(n => n.id === selected[0]);
  const other = !!graph.session_id && graph.session_id !== sessionId;
  const historical = other || graph.status === 'applied' || graph.status === 'canceled';
  const unknown = hasUnknownOutcome(graph);
  const buildStatus = usePlotBuildStatus(graph);
  const conflict = error?.kind === 'conflict';
  const frozen = !!recovery || (!!pending && !busy) || !!conflict;
  const editedAfterConfirmation = ['confirmed_pending', 'drafting', 'draft_ready'].includes(graph.status);
  const readOnly = historical || frozen || unknown || editedAfterConfirmation || (!!busy && busy !== 'save') || graph.status === 'building';
  const disabled = readOnly || dirty || !!busy || composing;
  // A confirmed graph stays immutable while the author checks a failed audit.
  const audit = usePlotAudit(buffer, graph, sessionId, graph.status === 'draft_ready' || graph.status === 'applied'
    ? frozen || dirty || !!busy || composing : disabled);
  const continuity = usePlotContinuity(buffer, graph, sessionId);
  const previousStale = continuity.data?.previous?.state === 'stale';
  const flush = () => { void buffer.flush().catch(() => {}); };

  useEffect(() => {
    mounted.current = true;
    const unregister = registerPlotFlush(graph.project_id, sessionId ?? '', graph.id, async ids => {
      const revision = await buffer.flush();
      const current = routeOf(buffer.snapshot().content);
      if (!ids.every(id => current?.node_ids.includes(id))) throw new Error('所选节点已不在当前路线，请重新引用。');
      return revision;
    });
    return () => {
      mounted.current = false;
      const close = () => {
        const state = buffer.snapshot();
        unregister({
          revision: state.graph.revision, ids: routeOf(state.content)?.node_ids ?? [],
          blocked: state.dirty || !!state.pending || !!state.recovery || state.error?.kind === 'conflict' || hasUnknownOutcome(state.graph),
        });
      };
      if (buffer.snapshot().dirty && !buffer.composing) {
        void buffer.flush().catch(() => {}).finally(close);
      } else close();
    };
  }, [buffer, graph.id, graph.project_id, sessionId]);

  useEffect(() => {
    if (!dirty || busy || pending || composing || error || recovery) return;
    const timer = setTimeout(() => { void buffer.flush().catch(() => {}); }, 750);
    return () => clearTimeout(timer);
  }, [buffer, content, busy, dirty, pending, composing, error, recovery]);

  useEffect(() => {
    if (!target?.nodeId) return;
    setFocus([target.nodeId]);
    setLocate({ id: target.nodeId, token: target.token });
  }, [target?.token, target?.nodeId]);

  const select = (id: string, multiple = false) => {
    setSeam(null);
    setLocate(null);
    setFocus(!multiple ? [id] : selected.includes(id) ? selected.filter(value => value !== id) : [...selected, id]);
    setAuditFocus(null);
    setNotice('');
    setLink(null);
  };
  const reviewScene = (id: string) => {
    select(id);
    setMore(false);
    setAuditFocus(id);
  };
  const jumpToScene = (id: string) => {
    select(id);
    setView('顺读');
    setLocate({ id, token: Date.now() });
  };
  const clearSelection = () => {
    setSeam(null);
    setFocus([]);
    setDetails(false);
    setAssist(false);
    setLink(null);
    setAuditFocus(null);
    setLocate(null);
  };
  const inspect = (id: string) => {
    select(id);
    setLocate({ id, token: Date.now() });
    setDetails(true);
    setAssist(false);
    requestAnimationFrame(() => {
      inspector.current?.scrollIntoView?.({ block: 'nearest' });
      inspector.current?.querySelector('input')?.focus();
    });
  };
  const insert = (index: number) => {
    if (readOnly) return;
    const id = newOperationId();
    buffer.edit(addScene(content, index, { id, title: '' }));
    inspect(id);
  };
  const connect = (from: string, to: string, edge?: PlotEdge) => {
    if (readOnly) return;
    if (!scene) select(from);
    setAuditFocus(null);
    setLink({ from, to, edge });
    requestAnimationFrame(() => linkBox.current?.scrollIntoView?.({ block: 'nearest' }));
  };
  const prompt = async (message: string, ids: string[]) => {
    setNotice('');
    try {
      const revision = await buffer.flush();
      if (!mounted.current) return;
      const latest = buffer.snapshot().content;
      if (!ids.every(id => routeOf(latest)?.node_ids.includes(id))) throw new Error();
      onPrompt(message, { graph_id: graph.id, revision, node_ids: ids });
    } catch {
      if (mounted.current) setNotice('请先核对已保存版本和选中场景。');
    }
  };
  const confirm = async () => {
    if (!sessionId || disabled || audit.blocked || previousStale || !route) return;
    try {
      await buffer.command({ kind: 'confirm', route_id: route.id, mode, session_id: sessionId });
      if (mounted.current) onConfirmed?.();
    } catch { /* 错误与待核对操作由缓冲区展示。 */ }
  };
  const allLocked = selected.every(id => scenes.find(n => n.id === id)?.locked);
  const comparisonDisabled = dirty || !!busy || composing || frozen || unknown || other
    || graph.status === 'building' || graph.status === 'stale';
  const boundaries: Boundaries | undefined = continuity.data && {
    ...continuity.data, dirty,
    open: (side, view = 'compare') => {
      clearSelection();
      setMore(false);
      setSeam({ side, view });
    },
    allowPlan: !!sessionId && !dirty && !busy && !unknown && !frozen && !other,
    openDocuments: graph.status === 'applied' && !frozen && !dirty ? onOpenDocuments : undefined,
    navigate: !onNavigate || frozen || unknown || composing ? undefined : destination => {
      void buffer.flush().then(() => {
        if (mounted.current) onNavigate(destination);
      }).catch(() => setNotice('请先保存并核对本章修改，再切换章节。'));
    },
  };
  const listBoundary = (side: Side) => boundaries && <NeighborCard side={side} boundaries={boundaries} list reading={view === '顺读'}
    expanded={expandedList === side} toggle={() => setExpandedList(expandedList === side ? null : side)} />;
  const first = scenes[0];
  function markJump() {
    if (!first || first.locked || disabled) return;
    const start = { ...first, modified_by: 'author' as const };
    if (first.intentional_jump) delete start.intentional_jump;
    else start.intentional_jump = true;
    buffer.edit({ ...content, nodes: content.nodes.map(n => n.id === first.id ? start : n) });
    setSeam(null);
    flush();
  }

  return (
    <div className="relative flex min-w-0 flex-1 flex-col">
    {explore && <PlotExplore key={graph.revision} graph={graph} buffer={buffer} sessionId={sessionId}
      onTrial={onTrial} onPrefillTeam={onPrefillTeam} startId={explore === 'scene' ? scene?.id : undefined}
      compare={explore === 'compare'} close={() => setExplore(null)} disabled={comparisonDisabled}
      select={readOnly || graph.proposals.length ? undefined : id => {
        buffer.edit({ ...content, selected_route_id: id });
        clearSelection();
        setExplore(null);
      }}
      imported={id => { setExplore(null); onImported(id); }} />}
    <div className={cn('@container flex min-w-0 flex-1 flex-col gap-2', explore && 'invisible')} inert={!!explore}
      onKeyDown={event => {
        if (event.key !== 'Escape' || event.defaultPrevented || composing) return;
        if (seam) setSeam(null);
        else if (auditFocus !== null) setAuditFocus(null);
        else if (more) setMore(false);
        else if (link) setLink(null);
        else if (details || assist) { setDetails(false); setAssist(false); }
        else clearSelection();
      }}
      onCompositionStartCapture={() => { buffer.composing = true; setComposing(true); }}
      onCompositionEndCapture={() => { buffer.endInput(); setComposing(false); }}
      onBlurCapture={event => {
        if (!event.currentTarget.contains(event.relatedTarget as Node | null) && dirty && !error && !composing) flush();
      }}>
      <header className="relative z-30 flex min-w-0 flex-wrap items-start justify-between gap-2 text-meta">
        {chapterControls}
        <div role="group" aria-label="剧情图视图" className="flex items-center rounded-control bg-surface p-1 shadow-card">
          {(['顺读', '全章', '关系图'] as const).map(name => <Button key={name} size="xs" variant="quiet"
            aria-pressed={view === name} className="shrink-0 aria-pressed:bg-accent-tint aria-pressed:font-medium aria-pressed:text-accent-ink"
            onClick={() => {
              if (view === name) return;
              setView(name);
              setSeam(null);
              setMore(false);
              setAuditFocus(null);
              setLocate(scene ? { id: scene.id, token: Date.now() } : null);
            }}>{name}</Button>)}
        </div>
        <Button size="xs" className="min-h-11" disabled={!scenes.length || comparisonDisabled}
          aria-label="本章其他走向" onClick={event => { returnFocus.current = event.currentTarget; setExplore('chapter'); }}>
          本章其他走向
        </Button>
        {content.routes.length > 1 && <Button size="xs" className="min-h-11" disabled={dirty || !!busy}
          onClick={event => { returnFocus.current = event.currentTarget; setExplore('compare'); }}>对照走向</Button>}
        <div className="flex items-center gap-1 rounded-control bg-surface p-1 shadow-card">
          <Button size="xs" variant="quiet" title="撤销" className="px-1.5" disabled={readOnly || !canUndo} onClick={() => buffer.undo()}>
            <Undo aria-hidden className="size-4" /><span className="sr-only">撤销</span>
          </Button>
          <Button size="xs" variant="quiet" title="重做" className="px-1.5" disabled={readOnly || !canRedo} onClick={() => buffer.redo()}>
            <Redo aria-hidden className="size-4" /><span className="sr-only">重做</span>
          </Button>
          <Button size="xs" variant="quiet" title="添加场景" className="text-accent-ink" disabled={readOnly || content.nodes.length >= 64}
            onClick={() => insert(scenes.length)}><Plus aria-hidden className="size-4" />场景</Button>
        </div>
        <div className="ml-auto flex max-w-full flex-wrap items-center gap-1 rounded-control bg-surface p-1 shadow-card">
          <span role="status" className="flex shrink-0 items-center gap-1 pl-1">
            <strong className="numeric text-ink-2">V{graph.revision}</strong>
            {(!audit.enabled || graph.status !== 'review') &&
              <span className="text-accent-ink">{unknown ? statuses.outcome_unknown : buildStatus ?? statuses[graph.status]}</span>}
            <span className={cn('text-ink-3', !busy && !pending && !conflict && !dirty && 'sr-only')}>
              {busy ? '处理中…' : pending ? '待核对' : conflict ? '有冲突' : dirty ? '编辑中' : '已保存'}
            </span>
          </span>
          {!dirty && !unknown && (graph.status === 'draft_ready' || graph.status === 'applied') &&
            <PlotDraftLink key={graph.id + ':' + graph.revision} graph={graph} />}
          {dirty && !frozen && <Button size="xs" disabled={!!busy || composing} onClick={flush}>保存修改</Button>}
          {!dirty && <PlotAuditControl audit={audit} buffer={buffer} scenes={scenes} focus={auditFocus}
            setFocus={id => { setAuditFocus(id); setMore(false); setSeam(null); }}
            locate={id => { select(id); setLocate({ id, token: Date.now() }); setAuditFocus(null); }} />}
          <Button size="xs" title="更多" variant={more ? 'ghost' : 'quiet'} aria-controls={panel + '-more'} aria-expanded={more}
            className="shrink-0 px-1" onClick={() => { setMore(open => !open); setAuditFocus(null); setSeam(null); }}>
            <MoreHoriz aria-hidden className="size-4" /><span className="sr-only">更多</span>
          </Button>
        </div>
      </header>
      {more && <div id={panel + '-more'} className="ml-auto grid max-h-[50dvh] w-full max-w-lg gap-2 overflow-auto rounded-card bg-surface p-3 shadow-raised">
        {graphTitle}
        <div className="flex flex-wrap items-center justify-between gap-2">
          {graphActions}
          {!historical && !unknown && <Button size="xs" variant={cancel ? 'danger' : 'quiet'} disabled={!!busy || frozen || dirty} onClick={() => {
            if (!cancel) { setCancel(true); return; }
            void buffer.command({ kind: 'cancel' }).catch(() => {});
          }}>{cancel ? '确认取消本任务并保留历史' : '取消本次任务'}</Button>}
        </div>
        <PlotSources key={graph.revision} buffer={buffer} graph={graph} content={content} disabled={disabled}
          rebindDisabled={unknown ? historical || frozen || !!busy || dirty || verifiedRevision !== graph.revision : disabled} />
        <PlotVersions key={'v' + graph.revision} buffer={buffer} graph={graph} content={content} disabled={disabled} />
        <p className="text-meta text-ink-2">在全章点场次号多选，用上下箭头调整讲述顺序。关系图中拖动只改变位置，实线表示先后，虚线表示场景之间的联系。</p>
      </div>}
      {notice && <p role="alert" className="text-meta text-orange">{notice}</p>}
      {warning && <p role="alert" className="text-meta text-orange">{warning}</p>}
      {unknown && !historical && <div className="grid gap-2 rounded-control border border-line p-3 text-meta">
        <p className="text-orange">请先检查原对话和成果，避免重复起草。核对后从「更多」重新绑定蓝图来源。</p>
        <Button size="sm" disabled={verifiedRevision === graph.revision} onClick={() => setVerifiedRevision(graph.revision)}>
          已核对原回合和成果
        </Button>
      </div>}
      {locate && !scenes.some(n => n.id === locate.id) && <p className="text-meta text-orange">要找的场景已不在这条路线上。</p>}
      {error && <p role="alert" className="text-meta text-red">{error.message}</p>}
      {pending && !busy && <Button size="sm" onClick={() => void buffer.reconcile().then(() => {
        if (pending.kind === 'confirm' && !buffer.snapshot().pending && mounted.current) onConfirmed?.();
      })}>核对原操作</Button>}
      {pending && retryable && !busy && !historical && <Button size="sm" onClick={() => void buffer.retry().then(() => {
        if (pending.kind === 'confirm' && mounted.current) onConfirmed?.();
      }).catch(() => {})}>
        {pending.kind === 'confirm' ? '重试确认版本 V' + pending.revision + ' 并起草' : '重试上次操作'}
      </Button>}
      {(historical || conflict || recovery) && (
        <div className="grid gap-2 rounded-card border border-line p-3 text-meta">
          {historical && <p>{other ? '此图属于另一个会话。' : '这项任务已结束。'}可查看历史或另存副本继续编排。</p>}
          {recovery && <>
            <p>发现基于 V{recovery.revision} 的本地修改。</p>
            <PlotDiff current={content} proposed={recovery.content} />
            {recovery.revision === graph.revision && recovery.fingerprint === graph.content_hash && !historical && !unknown &&
              <Button size="sm" onClick={() => buffer.restore()}>恢复本地修改</Button>}
          </>}
          {conflict && <Button size="xs" onClick={() => void buffer.compareLatest()}>查看已保存版本差异</Button>}
          {latest && <>
            <p>正在比较本地修改和已保存的版本 V{latest.revision}。</p>
            <PlotDiff current={content} proposed={latest} />
          </>}
          <div className="flex flex-wrap gap-2">
            <Button size="sm" disabled={!copy || !!busy} onClick={() => copy?.(recovery?.content ?? content, graph)}>另存为草稿</Button>
            {(recovery || conflict) && <Button size="sm" variant={discard ? 'danger' : 'ghost'} onClick={() => {
              if (!discard) { setDiscard(true); return; }
              buffer.discard(); setDiscard(false); reload();
            }}>{discard ? '确认丢弃本地修改' : '放弃修改并打开已保存版本'}</Button>}
          </div>
        </div>
      )}
      {graph.status === 'building' && !historical && <div className="flex flex-wrap items-center gap-2 text-meta text-ink-2">
        <span>已保存 {content.nodes.length} 场</span>
        <span>接管后不再接收新场景</span>
        <Button size="xs" disabled={!!busy || frozen} onClick={() => void buffer.command({ kind: 'save', content }).catch(() => {})}>接管编辑</Button>
      </div>}
      {editedAfterConfirmation && !historical && <div className="flex flex-wrap items-center gap-2 text-meta text-ink-2">
        <span>保留已确认的版本。可在副本中继续改戏。</span>
        <Button size="sm" disabled={!copy || !!busy || frozen} onClick={() => copy?.(content, graph)}>另存副本</Button>
      </div>}
      <div className="relative flex min-h-52 flex-1 flex-col overflow-hidden">
      {continuity.failed && !!first && <Button size="xs" className="absolute right-1 top-1 z-10 text-orange"
        onClick={reload}>承接读取失败 · 刷新</Button>}
      {seam && boundaries && first && <ContinuityPanel key={seam.side + boundaries[seam.side]?.chapter_id}
        {...seam} boundaries={boundaries} first={first}
        projectId={graph.project_id} chapterId={graph.chapter_id} chapterTitle={chapterTitle}
        shared={shared.has(first.id)} editable={!disabled && !graph.proposals.length}
        stale={graph.status === 'stale' || previousStale}
        rebind={() => void buffer.command({ kind: 'save', rebind: true, content,
          blueprint_draft_id: graph.source.blueprint_draft_id ?? '' }).catch(() => {})}
        markJump={markJump} close={() => setSeam(null)}
        rethink={!sessionId || historical ? undefined : () => {
          setSeam(null);
          void prompt('请核对上章结尾与本章开场的承接，仅重推首场。保留其他场景和作者标记，提交改动供我审阅。', [first.id]);
        }} />}
      {!scenes.length ? (
        <div className="grid min-h-40 flex-1 place-content-center gap-2 p-4 text-center text-meta text-ink-3">
          <p>{buildStatus === '正在推演' ? '助手正在准备首个场景…' : '这条路线还没有场景。'}</p>
          {!readOnly && <Button size="sm" onClick={() => insert(0)}>添加第一个场景</Button>}
        </div>
      ) : view !== '关系图' ? (
        <PlotReading key={scope} overview={view === '全章'} scenes={scenes} edges={edges}
          selected={selected} shared={shared} counts={audit.counts} readOnly={readOnly}
          previous={listBoundary('previous')} next={listBoundary('next')} locateToken={locate?.token}
          select={select} jump={jumpToScene} clear={clearSelection} review={reviewScene}
          move={(id, offset) => buffer.edit(moveScene(content, id, offset))} />
      ) : (
        <PlotCanvas key={scope} scope={scope} scenes={scenes} edges={edges} selected={selected} shared={shared}
          issueCounts={audit.counts} onReview={reviewScene} clearSelection={clearSelection} boundaries={boundaries}
          locate={locate} readOnly={readOnly} select={select} inspect={inspect} insert={insert} connect={connect} />
      )}
      </div>
      {scene && <div className="mx-auto grid max-h-[46dvh] w-full max-w-2xl gap-2 overflow-auto overscroll-contain rounded-card bg-surface p-2 shadow-raised">
        {link && <div ref={linkBox}>
          <PlotLink key={[link.from, link.to, link.edge?.id].join(':')} {...link} buffer={buffer} content={content}
            readOnly={readOnly} close={() => setLink(null)} />
        </div>}
        <div ref={inspector} className="scroll-mb-16">
          <PlotInspector key={scene.id} scene={scene} buffer={buffer} content={content} panel={panel}
            expanded={details} insert={insert} inspect={inspect} readOnly={readOnly} connect={connect} close={clearSelection}
            actions={<>
              <Button size="xs" variant="secondary" className="min-h-11 text-accent-ink" disabled={comparisonDisabled}
                onClick={event => { returnFocus.current = event.currentTarget; setExplore('scene'); }}>换个走向</Button>
              <Button size="xs" variant={details ? 'ghost' : 'quiet'} aria-controls={panel + '-details'} aria-expanded={details}
                onClick={() => { setDetails(!details); setAssist(false); }}>详情</Button>
              <Button size="xs" variant="quiet" disabled={readOnly || !selected.length}
                onClick={() => buffer.edit(setLock(content, selected, !allLocked))}>
                <Lock aria-hidden className="size-3" />{allLocked ? '解锁' : '锁定'}{selected.length > 1 && ' · ' + selected.length}
              </Button>
              {!historical && <>
                <Button size="xs" variant="quiet" disabled={readOnly || !sessionId || composing || !!busy}
                  onClick={() => void prompt('', selected)}>引用到对话</Button>
                <Button size="xs" variant={assist ? 'ghost' : 'secondary'} className="ml-auto text-accent-ink"
                  aria-controls={panel + '-assist'} aria-expanded={assist}
                  onClick={() => { setAssist(!assist); setDetails(false); }}>局部推演</Button>
              </>}
            </>} />
        </div>
        {!historical && assist && <div id={panel + '-assist'}>
          <PlotAssist key={scope + scene.id} content={content} buffer={buffer} selected={selected} selectRange={setFocus}
            disabled={readOnly || !sessionId || composing || !!busy || !!graph.proposals.length} prompt={prompt} />
        </div>}
      </div>}
      {!dirty && graph.issues.length > 0 && <div className="grid max-h-24 gap-1 overflow-auto text-meta">
        {graph.issues.map((issue, i) => {
          const index = scenes.findIndex(n => n.id === issue.node_id);
          if (issue.code === 'unresolved_scene' && index >= 0) {
            return <button key={i} type="button" className="w-fit rounded-control px-1 py-0.5 text-left text-orange hover:underline"
              onClick={() => inspect(scenes[index].id)}>第 {index + 1} 场{scenes[index].title.trim() ? '还没定' : '还没写'}，补全或移出后再起草 · 去看看</button>;
          }
          return <div key={i} className={cn('flex flex-wrap items-center gap-2', issue.blocking ? 'text-orange' : 'text-ink-2')}>
            <span>{issue.blocking ? '需处理' : '提醒'} · {issue.message}</span>
            {['missing_blueprint', 'source_stale'].includes(issue.code) && !more &&
              <Button size="xs" onClick={() => setMore(true)}>查看来源</Button>}
            {issue.node_id && <Button size="xs" onClick={() => {
              select(issue.node_id!);
              setLocate({ id: issue.node_id!, token: Date.now() });
            }}>定位</Button>}
          </div>;
        })}
      </div>}
      {graph.proposals.map(p => <ProposalReview key={p.id} buffer={buffer} graph={graph} content={content} disabled={disabled} proposal={p} />)}
      <footer className="sticky bottom-0 z-20 mx-auto flex min-w-0 max-w-full flex-wrap items-center gap-2 rounded-card bg-surface p-1.5 shadow-raised">
        <PlotRoutes buffer={buffer} content={content} scene={scene} readOnly={readOnly}
          onChangeRoute={clearSelection} />
        {!historical && !unknown && !editedAfterConfirmation && <>
          <ProjectSelect label="写作模式" labelClassName="sr-only" className="w-24 shrink-0" triggerClassName="h-7 min-h-7 gap-1 px-2"
            value={mode} disabled={disabled} onChange={value => { if (value) setMode(value as PlotMode); }}
            options={[{ id: 'new', label: '新写空章' }, { id: 'continue', label: '续写本章' }, { id: 'rewrite', label: '重写整章' }]} />
          {sessionId ? <Button size="sm" variant="accent" className="ml-auto shrink-0"
            title={audit.blocked ? '审查结束或取消后可确认' : '按选用路线生成候选，审核后再应用到正文'}
            disabled={disabled || audit.blocked || previousStale || graph.status !== 'review' || !route || !scenes.length ||
              !!graph.proposals.length || graph.issues.some(issue => issue.blocking)} onClick={() => void confirm()}>
            确认 V{graph.revision} 并起草
          </Button> : <span className="ml-auto text-meta text-orange">请先打开作者会话</span>}
        </>}
      </footer>
    </div>
    </div>
  );
}
