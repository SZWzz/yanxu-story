import { useEffect, useId, useMemo, useState, type ReactNode } from 'react';
import {
  Archery, ArrowUpRight, BookStack, CheckCircle, ClockRotateRight, GitBranch, Group,
  NavArrowDown, NavArrowRight, OpenBook, Pin, PinSlash, Puzzle, Quote, Refresh,
} from 'iconoir-react';

import { ProjectSelect } from '../components/forms/ProjectSelect';
import { Button } from '../components/ui/Button';
import type { AppLinkTarget } from '../domain/appLinks';
import { storyChapterStatusLabel } from '../features/story/storyLabels';
import { cn } from '../lib/utils';
import { fetchChapters, invalidateChapters, type StoryChapterRow } from '../services/story';
import { useAgentStore } from '../state/agent';
import { useChapterReadVersions } from '../state/chapterReadVersions';
import { useChapterWorkflowChanges } from '../state/chapterWorkflowChanges';
import { usePlotNavigation } from '../state/plotNavigation';
import { useTreeStore } from '../state/tree';
import {
  handoffGroup, readCast, readChapterContext, readChecks, readThreads, readWorld,
  type ChapterContext, type ContextGroup, type ContextRow,
} from './ChapterContextData';

export interface ChapterContextPanelProps {
  projectId: string;
  activePath: string | null;
  onOpenDocument: (path: string) => void;
  onOpenAppLink: (target: AppLinkTarget) => void;
  onOpenChat: () => void;
  onOpenEntity?: (entityId: string) => void;
  visible?: boolean;
  sessionId?: string | null;
  groupChatActive?: boolean;
}

const iconButton = 'size-9 shrink-0 p-0 text-ink-2 pointer-coarse:size-11';
const icon = { width: 17, height: 17, 'aria-hidden': true } as const;
type Expansion = { expanded: Record<string, boolean>; toggle: (name: string) => void };

function Notice({ children, error }: { children: ReactNode; error?: boolean }) {
  return <p role="status" className={cn('px-4 py-3 text-ui leading-6', error ? 'text-red' : 'text-ink-2')}>{children}</p>;
}

export function ChapterContextPanel(props: ChapterContextPanelProps) {
  return <ChapterScope key={props.projectId} {...props} />;
}

function ChapterScope(props: ChapterContextPanelProps) {
  const [pinned, pin] = useState<string | null>(null);
  const [expanded, change] = useState<Record<string, boolean>>({ 本章目标: true, 场景进度: true });
  const [refresh, reload] = useState(0);
  const project = props.projectId;
  const epoch = useTreeStore(state => state.projectId === project ? state.mutationEpoch : 0);
  const plotRevision = usePlotNavigation(state => state.refresh);
  const [workflow] = useChapterWorkflowChanges(project, 'plot');
  const [audit] = useChapterWorkflowChanges(project, 'digest');
  if (props.visible === false) return null;
  if (!project) return <Notice>请先打开作品。</Notice>;
  return (
    <section aria-label="本章资料" className="@container flex h-full min-h-0 min-w-0 flex-col overflow-hidden bg-surface text-ink">
      <ChapterDirectory key={[epoch, plotRevision, workflow, audit, refresh].join('-')}
        expanded={expanded} toggle={name => change(prev => ({ ...prev, [name]: !prev[name] }))}
        {...props} pinned={pinned} pin={pin} reload={() => { invalidateChapters(); reload(n => n + 1); }} />
    </section>
  );
}

function ChapterDirectory(props: ChapterContextPanelProps & Expansion & {
  pinned: string | null; pin: (id: string | null) => void; reload: () => void;
}) {
  const { projectId, activePath, pinned, pin } = props;
  const [directory, setDirectory] = useState<StoryChapterRow[] | null>();
  const agentSession = useAgentStore(state => state.activeSessionId);
  const sessionId = props.sessionId === undefined ? agentSession : props.sessionId;
  const target = usePlotNavigation(state => state.target);
  useEffect(() => {
    let current = true;
    void fetchChapters(projectId).then(result => {
      if (!current) return;
      const rows = result.kind === 'ok' ? result.chapters.filter(row => row.project_id === projectId) : null;
      if (rows) useChapterReadVersions.getState().registerChapterPaths(
        projectId, rows.map(row => ({ chapterId: row.id, path: row.note_path })),
      );
      setDirectory(rows);
    }).catch(() => { if (current) setDirectory(null); });
    return () => { current = false; };
  }, [projectId]);
  const chapter = directory?.find(row => pinned ? row.id === pinned : row.note_path === activePath);
  const focus = target && target.projectId === projectId && target.chapterId === chapter?.id && target.sessionId === sessionId
    ? target : undefined;
  const options = useMemo(() => {
    const counts = new Map<string, number>();
    for (const row of directory ?? []) counts.set(row.title, (counts.get(row.title) ?? 0) + 1);
    return (directory ?? []).map(row => ({
      id: row.id, label: counts.get(row.title) === 1 ? row.title || row.note_path : row.title + ' · ' + row.note_path,
    }));
  }, [directory]);
  const pinLabel = pinned ? '跟随文稿' : '固定本章';
  const PinIcon = pinned ? PinSlash : Pin;
  return (
    <>
      <div className="flex shrink-0 items-center gap-1 px-3 pt-3">
        <ProjectSelect label="选择章节" ariaLabel="选择章节" labelClassName="sr-only" className="mr-1 flex-1"
          triggerClassName="overflow-hidden px-2 font-medium [&>span]:truncate pointer-coarse:min-h-11"
          placeholder="选择章节" value={chapter?.id ?? null} options={options} onChange={pin} disabled={!options.length} />
        <Button variant="quiet" className={cn(iconButton, pinned && 'bg-accent-tint text-accent-ink')}
          disabled={!pinned && !chapter} title={pinLabel} aria-label={pinLabel} aria-pressed={!!pinned}
          onClick={() => pin(pinned ? null : chapter?.id ?? null)}><PinIcon {...icon} /></Button>
        <Button variant="quiet" className={iconButton} title="刷新本章" aria-label="刷新本章"
          onClick={props.reload}><Refresh {...icon} /></Button>
      </div>
      {directory === undefined ? <Notice>正在读取章节…</Notice>
        : directory === null ? <Notice error>章节目录读取失败，请刷新重试。</Notice>
        : !directory.length ? <Notice>还没有章节。新建章节后，这里会跟随文稿显示本章资料。</Notice>
        : !chapter ? <Notice>{pinned ? '固定的章节已移除，请重新选择或跟随文稿。' : '当前文稿未关联章节。打开章节正文，或在上方选择一章固定查看。'}</Notice>
        : <ChapterBody key={JSON.stringify([chapter.id, sessionId, focus?.graphId])}
          {...props} chapter={chapter} directory={directory} sessionId={sessionId} graphId={focus?.graphId} nodeId={focus?.nodeId} />}
    </>
  );
}

type BodyProps = ChapterContextPanelProps & Expansion & {
  chapter: StoryChapterRow; directory: StoryChapterRow[]; pinned: string | null;
  sessionId: string | null; graphId?: string; nodeId?: string;
};

function ChapterBody(props: BodyProps) {
  const { projectId, chapter, directory, sessionId, graphId, pinned, onOpenDocument, onOpenChat } = props;
  const [context, update] = useState<ChapterContext | null>();
  const canQuote = useAgentStore(state => state.projectId === projectId && state.activeSessionId === sessionId) && !props.groupChatActive;
  useEffect(() => {
    const request = new AbortController();
    void readChapterContext(chapter, directory, sessionId, graphId, request.signal).then(data => {
      if (!request.signal.aborted) update(data);
    }).catch(() => { if (!request.signal.aborted) update(null); });
    return () => request.abort();
  }, [chapter, directory, sessionId, graphId]);

  function quote(title: string, rows: ContextRow[]) {
    const agent = useAgentStore.getState();
    if (!canQuote || agent.projectId !== projectId || agent.activeSessionId !== sessionId) return;
    const withScenes = title === '本章安排' || title === '场景进度';
    const body = [
      withScenes && context?.scenes.caption,
      ...rows.map(row => [row.label, row.detail].filter(Boolean).join(' · ')),
      withScenes && context?.plan?.direction && '走向 · ' + context.plan.direction,
    ].filter(Boolean).join('\n');
    const excerpt = body.length > 1800 ? body.slice(0, 1800) + '…（已节选）' : body;
    const text = ['《' + chapter.title + '》' + title, chapter.note_path, excerpt].filter(Boolean).join('\n');
    agent.prefillComposer(text, { targetSessionId: sessionId, preserveDraft: true });
    onOpenChat();
  }
  const quoteLabel = props.groupChatActive ? '切换到单人对话后可引用' : '将本章安排填入对话草稿';
  return (
    <>
      <div className="flex shrink-0 flex-wrap items-center gap-1 border-b border-line px-3 py-2 text-meta">
        <span className={cn('mr-auto pl-1', pinned ? 'text-accent-ink' : 'text-ink-2')}>
          {pinned ? '已固定' : '跟随文稿'} · {storyChapterStatusLabel(chapter.status)}
        </span>
        <Button size="xs" variant="quiet" className="min-h-8 text-ink-2 pointer-coarse:min-h-11"
          title={chapter.note_path} onClick={() => onOpenDocument(chapter.note_path)} disabled={!chapter.note_path}>
          <OpenBook {...icon} />返回原文
        </Button>
        <Button size="xs" variant="quiet" className="min-h-8 text-accent-ink pointer-coarse:min-h-11"
          disabled={!canQuote || !context} title={quoteLabel}
          onClick={() => context && quote('本章安排', [...context.goals.rows, ...context.scenes.rows])}>
          <Quote {...icon} />引用到对话
        </Button>
      </div>
      {context ? <ChapterSections {...props} context={context} quote={canQuote ? quote : undefined} />
        : context === null ? <Notice error>本章资料读取失败，请刷新重试。</Notice> : <Notice>正在读取本章资料…</Notice>}
    </>
  );
}

const sections = [
  { name: '本章目标', Icon: Archery, empty: '还没有目标。在本章蓝图里补充写作目的或大纲。' },
  { name: '场景进度', Icon: GitBranch, empty: '暂无场景。可在蓝图编排场景，或打开剧情图。' },
  { name: '出场人物', Icon: Group, empty: '蓝图与剧情图中暂无出场人物。', load: readCast },
  { name: '相关设定', Icon: BookStack, empty: '暂无关联的地点、物品或世界规则。', load: readWorld },
  { name: '伏笔追踪', Icon: Puzzle, empty: '暂无本章伏笔或临近回收的线索。', load: readThreads },
  { name: '前文衔接', Icon: ClockRotateRight, empty: '暂无前章交接记录。' },
  { name: '一致性检查', Icon: CheckCircle, empty: '暂无检查记录。', load: readChecks },
] as const;
type Section = typeof sections[number];
type QuoteGroup = (title: string, rows: ContextRow[]) => void;

function ChapterSections(props: BodyProps & { context: ChapterContext; quote?: QuoteGroup }) {
  const { chapter, context, onOpenAppLink, onOpenEntity, onOpenDocument } = props;
  const chapterId = chapter.id;
  const source = (name: Section['name']) => {
    if (name === '本章目标') return { label: '打开本章蓝图', go: () => onOpenAppLink({ kind: 'blueprint-chapter', chapterId, tab: 'plan' }) };
    if (name === '场景进度') return { label: '打开剧情图', go: () => onOpenAppLink({ kind: 'plot', chapterId, graphId: context.graph?.id }) };
    if (name === '前文衔接' || name === '一致性检查') return {
      label: name === '前文衔接' ? '查看衔接' : '打开审阅',
      go: () => onOpenAppLink({ kind: 'blueprint-chapter', chapterId, tab: 'workflow', stage: name === '前文衔接' ? 'continuity' : 'review' }),
    };
  };
  function link(row: ContextRow) {
    const { entityId, path, nodeId } = row;
    if (entityId && onOpenEntity) return () => onOpenEntity(entityId);
    if (path) return () => onOpenDocument(path);
    if (nodeId) return () => onOpenAppLink({ kind: 'plot', chapterId, graphId: context.graph?.id, nodeId });
  }
  return (
    <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-4 pb-4">
      {sections.map(section => <Disclosure key={section.name} section={section} context={context}
        open={!!props.expanded[section.name]} toggle={props.toggle}
        quote={props.quote} source={source(section.name)} link={link} nodeId={props.nodeId} />)}
    </div>
  );
}

function Disclosure({ section, context, source, quote, link, nodeId, open, toggle }: {
  section: Section; context: ChapterContext; source?: { label: string; go: () => void };
  quote?: QuoteGroup; link: (row: ContextRow) => (() => void) | undefined; nodeId?: string;
  open: boolean; toggle: (name: string) => void;
}) {
  const { name, Icon } = section;
  const id = useId();
  const [selection, select] = useState<number>();
  const [data, store] = useState<ContextGroup>();
  const loader = 'load' in section ? section.load : undefined;
  useEffect(() => {
    if (!open || !loader || data) return;
    const request = new AbortController();
    void loader(context, request.signal).then(sectionData => {
      if (!request.signal.aborted) store(sectionData);
    }).catch(() => {
      if (!request.signal.aborted) store({ rows: [], notices: [name + '读取失败，请刷新重试。'] });
    });
    return () => request.abort();
  }, [context, data, loader, name, open]);
  const content = name === '本章目标' ? context.goals : name === '场景进度' ? context.scenes
    : name === '前文衔接' ? handoffGroup(context) : data;
  const scene = name === '场景进度';
  const current = selection ?? (scene && nodeId ? context.scenes.rows.findIndex(row => row.nodeId === nodeId) : -1);
  const Chevron = open ? NavArrowDown : NavArrowRight;
  return (
    <section className="border-b border-line-soft last:border-0">
      <div className="flex min-h-11 items-center gap-1">
        <h3 className="min-w-0 flex-1">
          <button type="button" className="-ml-1 flex min-h-11 w-full items-center gap-2 rounded-control px-1 text-left text-ui font-medium hover:bg-hover"
            aria-label={name} aria-expanded={open} aria-controls={id} onClick={() => toggle(name)}>
            <Icon {...icon} className={open ? 'text-accent-ink' : 'text-ink-2'} />{name}
            {!!content?.rows.length && name !== '本章目标' && <span className="font-mono text-meta font-normal tabular-nums text-ink-3">
              {current >= 0 ? current + 1 + ' / ' : ''}{content.rows.length}
            </span>}
            <Chevron {...icon} className="ml-auto text-ink-3" />
          </button>
        </h3>
        {open && quote && !!content?.rows.length && <Button variant="quiet" className={iconButton}
          aria-label={'引用' + name} title={'引用' + name} onClick={() => quote(name, content.rows)}><Quote {...icon} /></Button>}
        {source && open && <Button variant="quiet" className={iconButton} aria-label={source.label}
          title={source.label} onClick={source.go}><ArrowUpRight {...icon} /></Button>}
      </div>
      <div id={id} hidden={!open} className="pb-3 text-ui leading-6 break-words [overflow-wrap:anywhere]">
        {!content ? open && <p role="status" className="text-ink-2">正在读取…</p> : <>
          {content.caption && <p className="mb-2 text-meta text-ink-2">{content.caption}</p>}
          {content.notices.map((message, i) => <p key={i} role="status" className="mb-1 text-orange">{message}</p>)}
          {!content.rows.length && !content.notices.length && <p className="text-ink-2">{section.empty}</p>}
          <ol className="space-y-2">
            {content.rows.map((row, i) => <Detail key={i} row={row} go={link(row)} goal={name === '本章目标'}
              here={i === current} marker={scene && <button type="button" aria-label={'定位到第 ' + (i + 1) + ' 场'}
                title={i === current ? '取消定位' : '标为当前场景'} aria-pressed={i === current}
                onClick={() => select(i === current ? -1 : i)}
                className={cn('min-h-8 w-11 shrink-0 rounded-chip font-mono text-meta tabular-nums hover:bg-hover pointer-coarse:min-h-11',
                  i === current ? 'bg-accent-tint font-medium text-accent-ink' : 'bg-inset text-ink-2')}>
                {i === current ? '当前' : current >= 0 && i === current + 1 ? '下一场' : String(i + 1).padStart(2, '0')}
              </button>} />)}
          </ol>
          {scene && context.plan?.direction && <p className="mt-2 rounded-chip bg-inset px-2 py-1 text-ink-2">
            <span className="mr-2 text-meta">走向</span>{context.plan.direction}
          </p>}
        </>}
      </div>
    </section>
  );
}

function Detail({ row, go, goal, marker, here }: {
  row: ContextRow; go?: () => void; goal: boolean; marker?: ReactNode; here: boolean;
}) {
  const detailId = useId();
  const [expanded, expand] = useState(false);
  const long = row.detail && row.detail.length > 96;
  const label = go ? <button type="button" onClick={go} className="min-h-8 rounded-chip text-left font-medium text-accent-ink hover:underline pointer-coarse:min-h-11">
    {row.label} <ArrowUpRight aria-hidden className="inline size-3" />
  </button> : <span className={goal ? 'text-meta text-ink-2' : 'font-medium'}>{row.label}</span>;
  return (
    <li className="flex items-baseline gap-2" aria-current={here ? 'step' : undefined}>
      {marker}
      {goal && label}
      <div className="min-w-0 flex-1">
        {!goal && label}
        {row.detail && <p id={detailId} className={cn('whitespace-pre-line', !goal && 'text-ink-2')}>{long && !expanded ? row.detail.slice(0, 96) + '…' : row.detail}</p>}
        {long && <Button size="xs" variant="quiet" aria-expanded={expanded} aria-controls={detailId} className="min-h-8 px-1 text-accent-ink pointer-coarse:min-h-11"
          onClick={() => expand(!expanded)}>{expanded ? '收起' : '展开全文'}</Button>}
      </div>
    </li>
  );
}
