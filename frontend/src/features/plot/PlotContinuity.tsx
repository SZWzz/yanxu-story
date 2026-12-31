import { type ReactNode, useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { ArrowUpRight, NavArrowDown, NavArrowRight, Plus, Xmark } from 'iconoir-react';
import { Button } from '../../components/ui/Button';
import { SegmentedControl } from '../../components/ui/SegmentedControl';
import { cn } from '../../lib/utils';
import { useAgentStore } from '../../state/agent';
import { AnswerBody } from '../agent/timeline/AnswerCard';
import { ChapterSeamReviewPanel } from '../blueprint/ChapterSeamReviewPanel';
import { ChapterSettlementPanel } from '../blueprint/ChapterSettlementPanel';
import type { PlotBuffer } from './buffer';
import type { PlotAutoCheck, PlotContinuity, PlotDestination, PlotGraph, PlotNeighbor, PlotNode } from './types';

export type Side = 'previous' | 'next';
type View = 'compare' | 'chat' | 'check' | 'recap';
export type BoundarySelection = { side: Side; view: View };
export interface Boundaries {
  previous: PlotNeighbor | null;
  next: PlotNeighbor | null;
  dirty: boolean;
  open: (side: Side, view?: View) => void;
  navigate?: (destination: PlotDestination) => void;
  allowPlan: boolean;
  openDocuments?: () => void;
}

const sourceLabels = {
  settlement: '章末回顾', document: '正文', blueprint: '蓝图计划', candidate: '临时待审稿', plot: '剧情图', none: '尚无来源',
};
const statuses = {
  aligned: { title: '承接正常', color: 'var(--green)' },
  review: { title: '待核对', color: 'var(--orange)' },
  stale: { title: '承接已过期', color: 'var(--red)' },
  intentional: { title: '有意跳跃', color: 'var(--accent-ink)' },
  unknown: { title: '待衔接', color: 'var(--ink-3)' },
};
const checkLabels = { time: '时间', location: '地点', repetition: '相似句' };

function automaticLabel({ checked, flagged }: PlotAutoCheck, detail = false) {
  if (!detail && flagged.length > 1) return '自动核对 · ' + flagged.length + ' 项提醒';
  const fields = (flagged.length ? flagged : checked).filter(key => key !== 'repetition');
  const anchors = fields.map(key => checkLabels[key]).join('、');
  const summary = [
    anchors && anchors + (flagged.length ? '有变化' : '一致'),
    flagged.includes('repetition') ? '两句相似' : !flagged.length && (!anchors || (detail && checked.includes('repetition'))) && '未见重句',
  ].filter(Boolean).join('，');
  return '自动核对 · ' + summary;
}

function seamResult(review: PlotNeighbor['seam_review']) {
  switch (review?.status) {
    case 'issues': return { title: review.count + ' 条衔接提醒', color: 'var(--orange)' };
    case 'passed': return { title: '衔接检查通过', color: 'var(--green)' };
    case 'waived': return { title: '提醒已忽略', color: 'var(--ink-2)' };
  }
}

export function boundaryLabel(item: PlotNeighbor, dirty: boolean): { title: string; color: string; view?: View } {
  if (dirty) return { title: '保存后核对', color: 'var(--ink-3)' };
  if (item.state === 'stale' || item.state === 'intentional') return statuses[item.state];
  const review = item.seam_review;
  if (item.plan_issue_count && review?.status !== 'issues') return { title: '剧情过渡待确认', color: 'var(--orange)' };
  const result = seamResult(review);
  if (result) return { ...result, view: 'check' };
  if (item.chat_review?.status === 'current') return { title: '对话已核对', view: 'chat', color: 'var(--accent-ink)' };
  if (review?.status === 'stale' || item.chat_review?.status === 'stale') {
    return { title: '需重新核对', view: review?.available ? 'check' : undefined, color: 'var(--orange)' };
  }
  if (item.auto_check) return { title: automaticLabel(item.auto_check), view: 'compare',
    color: item.auto_check.flagged.length ? 'var(--orange)' : 'var(--ink-2)' };
  if (review?.available && item.state !== 'aligned') return { title: '检查衔接', view: 'check', color: 'var(--accent-ink)' };
  if (item.settlement_stale) return statuses.unknown;
  return statuses[item.state];
}

/** 交接只读，绝不进入本章的节点、路线和撤销栈。来源变化时即使图版本相同也重新核对。 */
export function usePlotContinuity(buffer: PlotBuffer, graph: PlotGraph, sessionId: string | null) {
  const [result, setResult] = useState<PlotContinuity>();
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!graph.nodes.length) return;
    const abort = new AbortController();
    void buffer.api.continuity(graph.id, graph.revision, sessionId, abort.signal).then(data => {
      if (abort.signal.aborted) return;
      setResult(data);
      setFailed(false);
    }).catch(() => {
      if (abort.signal.aborted) return;
      setResult(undefined);
      setFailed(true);
    });
    return () => abort.abort();
  }, [buffer, graph, sessionId]);
  return {
    data: result?.revision === graph.revision && result.graph_id === graph.id ? result : undefined,
    failed,
  };
}

function withoutChapterHeading(excerpt: string, heading = '') {
  const title = heading.trim().replace(/\s+/g, ' ');
  const text = excerpt.trim().replace(/\s+/g, ' ').replace(/^#{1,6} +/, '');
  if (text === title) return '';
  return title && text.startsWith(title + ' ') ? text.slice(title.length + 1) : text;
}

/** The server has already selected and scoped the source. Only a plot preview
 * may borrow a scene's text; a settlement hook or draft must keep its own words. */
function readingExcerpt(item: PlotNeighbor, previous: boolean) {
  if (item.source === 'none') return '';
  const scene = item.source === 'plot' ? item.scenes.at(previous ? -1 : 0) : undefined;
  const text = withoutChapterHeading(scene?.summary || item.summary || scene?.title || '', item.title);
  const chars = Array.from(text);
  if (chars.length <= 60) return text;
  return previous ? '…' + chars.slice(-60).join('') : chars.slice(0, 60).join('') + '…';
}

export function NeighborCard({ side, boundaries, expanded, toggle, list, reading }: {
  side: Side; boundaries: Boundaries; expanded: boolean; toggle: () => void; list?: boolean; reading?: boolean;
}) {
  const id = useId();
  const item = boundaries[side];
  if (!item) return side === 'next' && boundaries.openDocuments ? (
    <div className={cn('nodrag nopan flex justify-center', !list && !reading && 'w-56')}>
      <Button size="sm" variant="secondary" title="打开文稿，新建下一章" onClick={boundaries.openDocuments}>
        <Plus aria-hidden className="size-3.5" />新建下一章
      </Button>
    </div>
  ) : null;
  const prev = side === 'previous';
  const name = prev ? '上章' : '下章';
  const heading = reading ? name + (prev ? '结尾' : '开头') : name;
  const { title, color, view } = boundaryLabel(item, boundaries.dirty);
  const action = (reading || list) && view;
  const auto = item.state !== 'intentional' && view !== 'compare' && item.auto_check;
  // The graph binding, chat answer and manuscript check have independent lifetimes.
  const formal = view !== 'check' && item.seam_review?.available && (item.seam_review.status === 'stale'
    ? { title: '衔接报告已过期', color: 'var(--orange)' } : seamResult(item.seam_review));
  const links = !boundaries.dirty && <>
    {auto && <Button size="xs" variant="quiet"
      className={cn('gap-1 px-1', auto.flagged.length ? 'text-orange' : 'text-ink-2')}
      onClick={() => boundaries.open(side, 'compare')}>
      {automaticLabel(auto)}<NavArrowRight aria-hidden className="size-3" />
    </Button>}
    {item.chat_review && action !== 'chat' && <Button size="xs" variant="quiet" className="gap-1 px-1 text-accent-ink"
      aria-label={item.chat_review.status === 'current' ? '查看核对意见' : '查看旧意见'}
      onClick={() => boundaries.open(side, 'chat')}>
      {item.chat_review.status === 'stale' ? '查看旧意见' : view === 'chat' ? '查看核对意见' : '对话已核对'}
      <NavArrowRight aria-hidden className="size-3" />
    </Button>}
    {formal && <Button size="xs" variant="quiet" style={{ color: formal.color }} className="gap-1 px-1"
      onClick={() => boundaries.open(side, 'check')}>
      {formal.title}<NavArrowRight aria-hidden className="size-3" />
    </Button>}
    {item.settlement_stale && <Button size="xs" variant="quiet" className="gap-1 px-1 text-orange"
      onClick={() => boundaries.open(side, 'recap')}>
      {prev ? '上章' : '本章'}回顾待更新<NavArrowRight aria-hidden className="size-3" />
    </Button>}
  </>;
  const { navigate } = boundaries;
  const plan = !prev && !item.graph_id && item.can_plan && boundaries.allowPlan && navigate;
  const summary = readingExcerpt(item, prev);
  return <section data-testid={'plot-boundary-' + side} aria-label={name + ' · ' + item.title}
    className={cn('nodrag nopan min-w-0 text-meta text-ink-2',
      reading ? 'w-full px-1 py-2' : 'rounded-card border border-dashed border-line-strong bg-surface/95 p-2',
      !reading && (list ? 'w-full' : 'w-56'))}>
    <div className={cn('flex items-center gap-1', reading && 'flex-wrap')}>
      <div className={cn('grid min-w-0 grid-cols-[minmax(0,1fr)_auto]', reading ? 'w-full' : 'flex-1')}>
        <button type="button" className="col-span-full row-start-1 grid min-w-0 grid-cols-subgrid items-center rounded-control px-1 text-left hover:bg-hover"
          aria-describedby={reading ? id + '-source ' + id + '-description' : undefined}
          title={item.title} aria-label={'查看' + name + '承接'} onClick={() => boundaries.open(side)}>
          <span id={id + '-description'} className="col-span-full grid grid-cols-subgrid items-center gap-y-1">
            <span className={cn('flex min-w-0 items-center gap-1', reading && 'min-h-6')}>
              <span className={cn('shrink-0', !reading && 'text-ink-3')}>{heading}</span>
              <strong className={cn('truncate font-medium', reading && 'text-ui text-ink')}>{item.title}</strong>
            </span>
            {(list || reading) && !action && <span className="pl-1" style={{ color }}>{title}</span>}
            {summary && <span title={reading ? undefined : summary} className={cn('col-span-full min-w-0',
              reading ? 'text-ui leading-relaxed [overflow-wrap:anywhere]' : 'truncate text-ink-3')}>{summary}</span>}
          </span>
        </button>
        {action && <Button size="xs" variant="quiet" className="relative col-start-2 row-start-1 gap-1 self-start px-1"
          style={{ color }} aria-label={action === 'chat' ? '查看核对意见' : title}
          title={action === 'chat' ? '查看核对意见' : action === 'compare' ? '查看自动核对依据' : '查看衔接检查'}
          onClick={() => boundaries.open(side, action)}>
          {title}<NavArrowRight aria-hidden className="size-3" />
        </Button>}
      </div>
      {reading && <>
        <span id={id + '-source'} className={cn('px-1', item.source === 'candidate' && 'text-orange')}>
          {sourceLabels[item.source]}
        </span>
        {links}
        <span className="mr-auto" />
      </>}
      {item.scenes.length > 0 && <Button size="xs" variant="quiet" aria-expanded={expanded}
        aria-controls={expanded ? id + '-scenes' : undefined}
        aria-label={(expanded ? '收起' : '展开') + name + '场景'} className="shrink-0 px-1.5" onClick={toggle}>
        {reading && (expanded ? '收起场景' : '查看场景')}
        <NavArrowDown aria-hidden className={cn('size-4', expanded && 'rotate-180')} />
      </Button>}
      {plan && <Button size="xs" variant="quiet" className="shrink-0 px-1.5 text-accent-ink"
        onClick={() => navigate({ chapterId: item.chapter_id, graphId: '', plan: true, title: item.title })}>
        <Plus aria-hidden className="size-3" />编排下一章
      </Button>}
      {reading && !prev && item.graph_id && navigate && <Button size="xs" variant="quiet"
        className="shrink-0 px-1.5 text-accent-ink" onClick={() => navigate({ chapterId: item.chapter_id, graphId: item.graph_id! })}>
        打开下章<ArrowUpRight aria-hidden className="size-3" />
      </Button>}
    </div>
    {!reading && (auto || item.chat_review || formal || item.settlement_stale) && <div className="flex flex-wrap gap-x-2">{links}</div>}
    {!reading && item.source === 'candidate' && <p className="px-1 text-orange">临时待审稿</p>}
    {expanded && item.scenes.length > 0 && <ol id={id + '-scenes'} aria-label={name + '场景'}
      className="nowheel mt-2 max-h-48 space-y-1 overflow-y-auto overscroll-contain border-t border-line pt-1">
      {item.scenes.map((scene, i) => <li key={scene.id}>
        <button type="button" className="flex w-full items-start gap-1 rounded-control px-1 py-1 text-left enabled:hover:bg-hover"
          disabled={!item.graph_id || !navigate} onClick={() => {
            if (item.graph_id) navigate?.({ chapterId: item.chapter_id, graphId: item.graph_id, nodeId: scene.id });
          }}>
          <span className="numeric text-ink-3">{String(i + 1).padStart(2, '0')}</span>
          <span className="min-w-0 flex-1">
            <span className="block truncate">{scene.title || '待定场景'}</span>
            {scene.summary && <span className="block truncate text-ink-3" title={scene.summary}>{scene.summary}</span>}
          </span>
          {item.graph_id && navigate && <ArrowUpRight aria-hidden className="size-3.5 shrink-0 text-ink-3" />}
        </button>
      </li>)}
    </ol>}
  </section>;
}

function ChatOpinion({ projectId, link, before, after }: {
  projectId: string; link: NonNullable<PlotNeighbor['chat_review']>; before: string; after: string;
}) {
  const turn = useAgentStore(state => state.projectId === projectId
    ? state.streams[link.session_id]?.projection.turns[link.turn_id] : undefined);
  const body = useRef<HTMLDivElement>(null);
  // A single answer can cover both transitions. Scroll only this panel, and only
  // when one heading explicitly names the two chapters in the correct order.
  useLayoutEffect(() => {
    const scroller = body.current?.parentElement;
    if (!body.current || !scroller || link.status !== 'current' || !turn?.assistantText) return;
    const chapter = (title: string) => title.trim().match(/^第[〇零一二三四五六七八九十百千两0-9]+章/)?.[0];
    const left = chapter(before);
    const right = chapter(after);
    if (!left || !right || left === right) return;
    const headings = [...body.current.querySelectorAll<HTMLElement>('h1,h2,h3,h4')];
    const matches = headings.filter(h => {
      const text = h.textContent ?? '';
      return text.includes(left) && text.indexOf(right) > text.indexOf(left);
    });
    if (matches.length === 1 && matches[0] !== headings[0]) {
      scroller.scrollTop += matches[0].getBoundingClientRect().top - scroller.getBoundingClientRect().top;
    }
  }, [before, after, link.status, turn?.assistantText]);
  return <div ref={body} className="grid min-w-0 gap-2">
    {link.status === 'stale' && <p className="text-orange">核对后正文有改动，以下是旧版意见。</p>}
    {turn?.outcome === 'succeeded' && turn.assistantText ? <>
      <p className="border-l-2 border-line-strong pl-2 text-ink-2">{turn.prompt}</p>
      <AnswerBody projectId={projectId} text={turn.assistantText} />
    </> : <p role="status" className="text-ink-2">暂未载入这轮核对意见，请在原对话中查看。</p>}
  </div>;
}

// Defer the first read until the author opens the tab. Keep edits when switching back to the comparison.
function DetailPage({ id, name, active, children }: { id: string; name: View; active: View; children: ReactNode }) {
  const [visited, setVisited] = useState(false);
  const selected = active === name;
  useEffect(() => { if (selected) setVisited(true); }, [selected]);
  return <div id={id + '-panel-' + name} aria-labelledby={id + '-tab-' + name} role="tabpanel"
    hidden={!selected} className="min-h-0 min-w-0 overflow-y-auto overscroll-contain">
    {(visited || selected) && children}
  </div>;
}

export function ContinuityPanel({ side, view, projectId, chapterId, chapterTitle, boundaries,
  first, editable, shared, stale, rebind, markJump, rethink, close }: {
  projectId: string; chapterId: string; chapterTitle?: string;
  side: Side; view: View; boundaries: Boundaries; first: PlotNode; editable: boolean; shared: boolean; stale: boolean;
  rebind: () => void; markJump: () => void; rethink?: () => void; close: () => void;
}) {
  const id = useId();
  const panel = useRef<HTMLElement>(null);
  useEffect(() => {
    const trigger = document.activeElement;
    panel.current?.focus({ preventScroll: true });
    return () => { if (trigger instanceof HTMLElement && trigger.isConnected) trigger.focus({ preventScroll: true }); };
  }, []);
  const item = boundaries[side];
  if (!item) return null;
  const prev = side === 'previous';
  const { navigate, dirty } = boundaries;
  const { title, color } = boundaryLabel(item, dirty);
  const disabled = !editable || first.locked || stale || item.state === 'stale';
  const beforeId = prev ? item.chapter_id : chapterId;
  const afterId = prev ? chapterId : item.chapter_id;
  const recap = prev ? '上章回顾' : '本章回顾';
  const options: View[] = ['compare'];
  if (!dirty && item.chat_review) options.push('chat');
  if (!dirty && item.seam_review?.available) options.push('check');
  if (!dirty && (item.settlement_stale || item.seam_review?.available || item.source === 'settlement')) options.push('recap');
  const active = options.includes(view) ? view : 'compare';
  const tabs = options.length > 1;
  const auto = dirty ? null : item.auto_check;
  const changes = auto?.flagged.map(key => checkLabels[key]);
  const rows = dirty ? [] : item.rows.map(row => row.label !== '衔接' ? row : {
    ...row,
    before: row.before.startsWith('#') ? withoutChapterHeading(row.before, prev ? item.title : chapterTitle) : row.before,
    after: row.after.startsWith('#') ? withoutChapterHeading(row.after, prev ? chapterTitle : item.title) : row.after,
  });
  const context = auto?.flagged.includes('repetition') && rows.find(row => row.label === '衔接');
  const beforeHeading = prev ? '上章结尾' : '本章结尾';
  const afterHeading = prev ? '本章开头' : '下章开头';
  const comparison = <div className="grid min-w-0 gap-2">
    {auto && <>
      <p className="text-ink-2">
        {prev ? '上章' : '本章'}{auto.before === 'settlement' && '的'}{sourceLabels[auto.before]} → {prev ? '本章' : '下章'}{sourceLabels[auto.after]}
        <span className="text-ink-3"> · 已保存内容</span>
      </p>
      <p className={changes?.length ? 'text-orange' : 'text-ink-2'}>
        {automaticLabel(auto, true)}
        {auto.flagged.includes('repetition') && <span className="text-ink-2">，可保留有意的呼应。</span>}
      </p>
    </>}
    {!auto && <p className="text-ink-3">{sourceLabels[item.source]}{item.revision != null && ' · 剧情图 V' + item.revision}</p>}
    {!auto && item.summary && !item.rows.some(row => (prev ? row.before : row.after).includes(item.summary)) &&
      <p className="max-h-28 overflow-auto whitespace-pre-wrap text-ink-2">{item.summary}</p>}
    {rows.length > 0 && <table className="w-full table-fixed border-collapse text-left text-ink-2">
      <thead className="text-ink-3">
        <tr><th scope="col" className="w-14"><span className="sr-only">承接项</span></th>
          <th className="pb-1 font-medium">{beforeHeading}</th>
          <th className="pb-1 font-medium">{afterHeading}</th></tr>
      </thead>
      <tbody>{rows.filter(row => row !== context).map((row, index) => <tr key={index}
        className={cn('border-t border-line align-top', changes?.includes(row.label) && 'bg-orange-tint/40 text-ink [&_td]:py-2 [&_th]:py-2')}>
        <th scope="row" className={cn('py-1 pr-2 font-normal', changes?.includes(row.label) ? 'text-orange' : 'text-ink-3')}>{row.label}</th>
        <td className="whitespace-pre-wrap py-1 pr-2">{row.before || '—'}</td>
        <td className="whitespace-pre-wrap py-1">{row.after || '—'}</td>
      </tr>)}</tbody>
    </table>}
    {context && <details key={afterId} className="text-ink-2">
      <summary className="cursor-pointer text-accent-ink">查看前后文</summary>
      <dl className="mt-2 grid gap-1 leading-relaxed">
        <dt className="font-medium text-ink">{beforeHeading}</dt><dd>{context.before || '—'}</dd>
        <dt className="mt-1 font-medium text-ink">{afterHeading}</dt><dd>{context.after || '—'}</dd>
      </dl>
    </details>}
    {item.settlement_stale && !dirty && <div className="flex flex-wrap items-center justify-between gap-x-1 border-t border-line pt-1">
      <span className="text-ink-2">{recap}待更新，旧版回顾未参与对照。</span>
      <Button size="xs" variant="quiet" className="text-accent-ink" onClick={() => boundaries.open(side, 'recap')}>更新回顾</Button>
    </div>}
    {!dirty && item.warnings.map((warning, i) => <p key={i} className="text-orange">{warning}</p>)}
    {item.blocked_reason && <p className="text-ink-2">{item.blocked_reason}</p>}
    {prev && shared && <p className="text-orange">首场由多条路线共享，修改标记会影响共享路线。</p>}
    <div className="flex flex-wrap justify-end gap-1">
      {item.graph_id && navigate && <Button size="xs" variant="quiet" onClick={() => navigate({
        chapterId: item.chapter_id, graphId: item.graph_id!,
      })}>{prev ? '打开上章' : '打开下章'}<ArrowUpRight aria-hidden className="size-3" /></Button>}
      {prev && <>
        {stale && <Button size="xs" disabled={!editable} onClick={rebind}>重新绑定来源</Button>}
        <Button size="xs" variant="quiet" disabled={disabled} onClick={markJump}>
          {first.intentional_jump ? '撤销有意跳跃' : '标记有意跳跃'}
        </Button>
        {rethink && <Button size="xs" disabled={disabled} onClick={rethink}>重推首场</Button>}
      </>}
    </div>
  </div>;
  return <section aria-label="跨章承接" ref={panel} tabIndex={-1}
    className="absolute inset-x-0 top-1 z-20 ml-auto flex max-h-[calc(100%-0.5rem)] w-full max-w-lg flex-col gap-2 overflow-auto overscroll-contain rounded-card border border-line bg-surface p-3 text-meta shadow-raised outline-none [overflow-wrap:anywhere]">
    <div className="flex min-w-0 items-center gap-2">
      <strong className="mr-auto min-w-0 truncate text-ui font-medium">{prev ? '上章' : '下章'} · {item.title}</strong>
      <span className="shrink-0" style={{ color }}>{title}</span>
      <Button size="xs" variant="quiet" aria-label="收起跨章承接" onClick={close}><Xmark aria-hidden className="size-4" /></Button>
    </div>
    {tabs ? <>
      <SegmentedControl<View> idPrefix={id} options={options} value={active} ariaLabel="查看承接详情"
        labels={{ compare: '承接对照', chat: '对话意见', check: '衔接检查', recap }}
        onChange={tab => boundaries.open(side, tab)} className="w-full shrink-0 [&_button]:px-0.5 [&_button]:text-meta" />
      <DetailPage id={id} name="compare" active={active}>{comparison}</DetailPage>
      {options.includes('chat') && item.chat_review && <DetailPage id={id} name="chat" active={active}>
        <ChatOpinion projectId={projectId} link={item.chat_review}
          before={prev ? item.title : chapterTitle ?? ''} after={prev ? chapterTitle ?? '' : item.title} />
      </DetailPage>}
      {options.includes('check') && <DetailPage id={id} name="check" active={active}>
        <p className="pb-2 text-ink-2">{prev ? '上章结尾 → 本章开头' : '本章结尾 → 下章开头'} · 当前正文</p>
        <ChapterSeamReviewPanel projectId={projectId} chapterId={afterId} prevChapterId={beforeId} />
      </DetailPage>}
      {options.includes('recap') && <DetailPage id={id} name="recap" active={active}>
        <p className="pb-2 text-ink-2">{prev ? item.title : chapterTitle || '本章'}</p>
        <ChapterSettlementPanel projectId={projectId} chapterId={beforeId} />
      </DetailPage>}
    </> : comparison}
  </section>;
}
