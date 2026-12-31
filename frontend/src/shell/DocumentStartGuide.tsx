import { useId } from 'react';
import { BookStack, ChatBubble, Compass, Delivery, GitBranch, GraphUp, Group, NavArrowRight, OpenBook, Page, PageEdit, Search, User, WindowTabs } from 'iconoir-react';

import type { AppLinkTarget } from '../domain/appLinks';
import { ChapterStatus } from '../features/chapters/ChapterStatus';
import { storyChapterStatusLabel } from '../features/story/storyLabels';
import { cn } from '../lib/utils';
import { DockStartPending, DockStartHeading, dockStartRow } from './DockStartPending';

export type DockStartSection = 'agents' | 'stage' | 'story' | 'graph' | 'blueprint' | 'plot' | 'delivery';
type StoryFace = 'threads' | 'entities';

type StartEntry = {
  key: string;
  label: string;
  hint: string;
  icon: typeof Compass;
  section: DockStartSection;
  face?: StoryFace;
};

const DOCK_START_GROUPS: { title: string; entries: StartEntry[] }[] = [
  {
    title: '故事',
    entries: [
      { key: 'entities', label: '故事资料', hint: '查阅人物、地点与设定', icon: BookStack, section: 'story', face: 'entities' },
      { key: 'threads', label: '故事线', hint: '追踪主线、支线与伏笔', icon: ChatBubble, section: 'story', face: 'threads' },
      { key: 'graph', label: '图谱', hint: '查看人物与事件的关系', icon: GraphUp, section: 'graph' },
    ],
  },
  {
    title: '规划与交付',
    entries: [
      { key: 'blueprint', label: '蓝图', hint: '规划全书与章节大纲', icon: Compass, section: 'blueprint' },
      { key: 'plot', label: '剧情图', hint: '编排场景，确认走向', icon: GitBranch, section: 'plot' },
      { key: 'delivery', label: '交付', hint: '检查章节，导出书稿', icon: Delivery, section: 'delivery' },
    ],
  },
  {
    title: '协作',
    entries: [
      { key: 'agents', label: '智能体', hint: '管理写作助手与角色', icon: User, section: 'agents' },
      { key: 'stage', label: '推演剧场', hint: '发起多角色推演与群聊', icon: Group, section: 'stage' },
    ],
  },
];

const startActionClass = 'group flex h-full min-h-14 w-full min-w-0 items-center gap-3 rounded-card px-3 py-2 text-left text-ui transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent @md:min-h-16 @md:px-4';
const startEntryClass = 'group flex min-h-11 w-full min-w-0 items-center gap-2 rounded-control px-1 py-1.5 text-left text-ui transition-colors hover:bg-hover focus-visible:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent active:bg-hover-2 @xs:gap-3 @xs:px-2 @md:min-h-12 @md:px-3';

/** 「开始」与文稿共用标签栏。没有停靠宿主时，两个资料入口仍可在中栏打开。 */
export function DocumentStartGuide({
  dockSide,
  projectId,
  manuscript,
  recent = [],
  onOpenRecent,
  onOpenChapterContext,
  onOpenAppLink,
  onOpenDocumentsWorkspace,
  onSearch,
  onOpenStoryTarget,
  onOpenDockSection,
}: {
  dockSide: 'left' | 'right';
  projectId?: string;
  manuscript?: { title: string; path: string; characters?: number; saveStatus?: string; chapterStatus?: string };
  recent?: readonly { key: string; label: string; path?: string }[];
  onOpenRecent?: (key: string) => void;
  onOpenChapterContext?: () => void;
  onOpenAppLink?: (target: AppLinkTarget) => void;
  onOpenDocumentsWorkspace?: () => void;
  onSearch?: () => void;
  onOpenStoryTarget?: (target: StoryFace) => void;
  onOpenDockSection?: (section: DockStartSection, face?: StoryFace) => void;
}) {
  const id = useId();
  const status = manuscript?.chapterStatus;
  const destination = dockSide === 'left' ? '在左侧打开' : '在右侧打开';
  const places = recent.filter(place => !place.path || place.path !== manuscript?.path).slice(0, 3);
  const openEntry = (entry: StartEntry) => {
    if (onOpenDockSection) onOpenDockSection(entry.section, entry.face);
    else if (entry.face && onOpenStoryTarget) onOpenStoryTarget(entry.face);
  };
  const groups = DOCK_START_GROUPS
    .map((group) => ({
      ...group,
      entries: group.entries.filter((entry) => onOpenDockSection || (entry.face && onOpenStoryTarget)),
    }))
    .filter((group) => group.entries.length > 0);

  return (
    <div
      role="region"
      aria-label="开始"
      data-testid="document-start-guide"
      className="@container flex min-h-0 flex-1 flex-col overflow-y-auto overscroll-contain bg-surface text-ink motion-safe:animate-[fade-in_120ms_ease-out]"
    >
      <div className="mx-auto flex w-full max-w-2xl flex-col gap-6 px-4 py-5 @md:px-6 @md:py-8 @xl:px-10">
        <section aria-label="写作" className="flex flex-col gap-4">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-title font-semibold tracking-tight">{manuscript ? '继续写作' : '从这里开始写作'}</h3>
            {manuscript && onOpenChapterContext && (
              <button type="button" title="查看本章目标、人物与线索" onClick={onOpenChapterContext}
                className="flex min-h-11 shrink-0 items-center gap-2 rounded-control px-3 text-ui font-medium text-ink-2 transition-colors hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">
                <OpenBook className="size-4" aria-hidden />
                本章
              </button>
            )}
          </div>
          <ul aria-label="写作者入口" className={cn('grid gap-2 @md:gap-3', onSearch && '@md:grid-cols-2')}>
            <li className="min-w-0">
              <button
                type="button"
                aria-label="文稿"
                aria-describedby={`${id}-manuscript`}
                title={manuscript?.path}
                className={cn(startActionClass, manuscript ? 'bg-accent-tint hover:bg-accent-ring/50' : 'bg-inset hover:bg-hover', 'active:bg-hover-2')}
                onClick={onOpenDocumentsWorkspace}
              >
                <span className="grid size-8 shrink-0 place-items-center rounded-control bg-ink text-surface">
                  <PageEdit className="size-5" aria-hidden />
                </span>
                <span id={`${id}-manuscript`} className="min-w-0 flex-1">
                  <span className="block truncate font-semibold">{manuscript?.title ?? '文稿'}</span>
                  <span className="flex flex-wrap items-center gap-x-2 text-meta text-ink-2">
                    {manuscript ? (
                      <>
                        {manuscript.characters !== undefined && <span className="numeric">{manuscript.characters.toLocaleString('zh-CN')} 字</span>}
                        {status && storyChapterStatusLabel(status) !== status ? <ChapterStatus status={status} /> : <span>文稿</span>}
                        {manuscript.saveStatus && <span className="numeric">{manuscript.saveStatus}</span>}
                      </>
                    ) : '打开目录，编辑正文'}
                  </span>
                </span>
              </button>
            </li>
            {onSearch ? (
              <li className="min-w-0">
                <button
                  type="button"
                  aria-label="搜索与跳转"
                  aria-keyshortcuts="Meta+K Control+K"
                  aria-describedby={`${id}-search`}
                  className={cn(startActionClass, 'border border-line hover:bg-page active:bg-hover')}
                  onClick={onSearch}
                >
                  <Search className="size-5 shrink-0 text-ink-2" aria-hidden />
                  <span className="min-w-0 flex-1">
                    <span className="block font-semibold">搜索与跳转</span>
                    <span id={`${id}-search`} className="block text-meta text-ink-3">章节、人物与正文</span>
                  </span>
                  <kbd aria-hidden className="hidden shrink-0 rounded-chip bg-inset px-1.5 py-0.5 font-mono text-meta text-ink-2 @lg:inline">
                    {navigator.platform.includes('Mac') ? '⌘K' : 'Ctrl K'}
                  </kbd>
                </button>
              </li>
            ) : null}
          </ul>
        </section>

        {places.length > 0 && onOpenRecent && (
          <section>
            <DockStartHeading>最近打开</DockStartHeading>
            <ul aria-label="最近打开">
              {places.map(place => {
                const Icon = place.path ? Page : WindowTabs;
                const duplicate = place.path && (place.label === manuscript?.title ||
                  places.some(other => other.key !== place.key && other.label === place.label));
                return (
                  <li key={place.key}>
                    <button type="button" aria-label={`重新打开 ${place.label}${place.path ? `（${place.path}）` : ''}`}
                      className={dockStartRow} title={place.path ?? place.label} onClick={() => onOpenRecent(place.key)}>
                      <Icon className="size-4 shrink-0 text-ink-2" aria-hidden />
                      <span className="min-w-0 flex-1 truncate font-medium">{place.label}</span>
                      <span className="max-w-1/2 truncate text-meta text-ink-3">
                        {duplicate ? place.path : place.path ? '文稿' : '工作区'}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          </section>
        )}

        {projectId && onOpenAppLink && <DockStartPending key={projectId} projectId={projectId} onOpenAppLink={onOpenAppLink} />}

        {groups.length > 0 ? (
          <nav aria-label={destination} className="flex flex-col gap-4 @md:gap-5">
            {groups.map((group) => (
              <div key={group.title} className="flex flex-col gap-1">
                <DockStartHeading>{group.title}</DockStartHeading>
                <ul aria-label={group.title}>
                  {group.entries.map((entry) => {
                    const Icon = entry.icon;
                    const hintId = `${id}-${entry.key}`;
                    return (
                      <li key={entry.key}>
                        <button
                          type="button"
                          aria-label={entry.label}
                          aria-describedby={hintId}
                          title={onOpenDockSection ? `${destination}${entry.label}` : entry.label}
                          className={startEntryClass}
                          onClick={() => openEntry(entry)}
                        >
                          <Icon className="size-5 shrink-0 text-ink-2" aria-hidden />
                          <span className="flex min-w-0 flex-1 flex-col @2xs:flex-row @2xs:items-center @2xs:gap-2 @xs:gap-3">
                            <span className="shrink-0 font-medium @2xs:w-14 @md:w-24">{entry.label}</span>
                            <span id={hintId} className="text-ink-3">{entry.hint}</span>
                          </span>
                          <NavArrowRight className="hidden size-4 shrink-0 text-ink-3 transition-colors group-hover:text-ink @xs:block" aria-hidden />
                        </button>
                      </li>
                    );
                  })}
                </ul>
              </div>
            ))}
          </nav>
        ) : null}
      </div>
    </div>
  );
}
