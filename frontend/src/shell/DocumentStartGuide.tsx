import { BookStack, ChatBubble, Compass, Delivery, GraphUp, Group, LayoutRight, Page, Search, User } from 'iconoir-react';

export type DockStartSection = 'agents' | 'stage' | 'story' | 'graph' | 'blueprint' | 'delivery';
type StoryFace = 'threads' | 'entities';

type StartEntry = {
  key: string;
  label: string;
  hint: string;
  icon: typeof Compass;
  section: DockStartSection;
  face?: StoryFace;
};

/** 「开始」页上的查阅入口：每一项都在右侧坞里打开，中栏的对话保持不动。 */
const DOCK_START_GROUPS: { title: string; entries: StartEntry[] }[] = [
  {
    title: '故事',
    entries: [
      { key: 'entities', label: '故事资料', hint: '人物、设定与世界规则', icon: BookStack, section: 'story', face: 'entities' },
      { key: 'threads', label: '故事线', hint: '主线、支线与伏笔进度', icon: ChatBubble, section: 'story', face: 'threads' },
      { key: 'graph', label: '图谱', hint: '人物与事件的关系网', icon: GraphUp, section: 'graph' },
    ],
  },
  {
    title: '规划与产出',
    entries: [
      { key: 'blueprint', label: '蓝图', hint: '全书与章节的规划', icon: Compass, section: 'blueprint' },
      { key: 'delivery', label: '交付', hint: '预检、导出与历史', icon: Delivery, section: 'delivery' },
    ],
  },
  {
    title: '协作',
    entries: [
      { key: 'agents', label: '智能体', hint: '管理写作伙伴与角色', icon: User, section: 'agents' },
      { key: 'stage', label: '推演剧场', hint: '多角色推演与群聊', icon: Group, section: 'stage' },
    ],
  },
];

const startActionClass = 'group flex h-9 w-full min-w-0 items-center gap-2 rounded-control px-2.5 text-left text-ui text-ink-2 transition-colors hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent';
const startEntryClass = 'group flex w-full min-w-0 items-center gap-3 rounded-card border border-line-soft bg-page px-3 py-2.5 text-left transition-colors hover:border-line hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent';

/** The right-side "开始" dock page used before any document is open.
 * Top: the 文稿 entry (opens the original document workspace) and search.
 * Below: a navigation hub whose entries dock an existing workspace into this
 * same right column. Without a dock host (`onOpenDockSection`), the story
 * entries fall back to the centre. */
export function DocumentStartGuide({
  onOpenDocumentsWorkspace,
  onSearch,
  onOpenStoryTarget,
  onOpenDockSection,
}: {
  onOpenDocumentsWorkspace?: () => void;
  onSearch?: () => void;
  onOpenStoryTarget?: (target: StoryFace) => void;
  onOpenDockSection?: (section: DockStartSection, face?: StoryFace) => void;
}) {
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
      className="@container flex min-h-0 flex-1 flex-col overflow-y-auto bg-surface text-ink"
    >
      <div className="mx-auto flex w-full max-w-2xl flex-col gap-6 px-4 py-6 @md:px-6 @md:py-8">
        <header className="flex items-center gap-3">
          <span aria-hidden="true" className="grid size-10 shrink-0 place-items-center rounded-card bg-accent-tint text-accent-ink">
            <Compass className="size-5" strokeWidth={1.5} />
          </span>
          <div className="min-w-0">
            <h3 className="text-title font-semibold tracking-tight text-ink">从这里开始写作</h3>
            <p className="text-meta text-ink-3">写文稿，或把资料、图谱、蓝图停靠在右侧，边聊边查。</p>
          </div>
        </header>

        <section aria-label="写作" className="flex flex-col gap-2">
          <h4 className="px-1 text-meta font-medium text-ink-3">写作</h4>
          <ul aria-label="写作者入口" className="grid grid-cols-1 gap-1 rounded-card border border-line-soft bg-page p-1 @md:grid-cols-2">
            <li>
              <button type="button" className={startActionClass} onClick={onOpenDocumentsWorkspace}>
                <Page className="size-4 shrink-0 text-ink-3 group-hover:text-accent-ink" aria-hidden />
                <span className="truncate">文稿</span>
              </button>
            </li>
            {onSearch ? (
              <li>
                <button type="button" className={startActionClass} onClick={onSearch}>
                  <Search className="size-4 shrink-0 text-ink-3 group-hover:text-accent-ink" aria-hidden />
                  <span className="truncate">搜索与跳转</span>
                  <kbd className="ml-auto hidden shrink-0 font-mono text-meta text-ink-3 @md:inline">⌘K</kbd>
                </button>
              </li>
            ) : null}
          </ul>
        </section>

        {groups.length > 0 ? (
          <nav aria-label="在右侧打开" className="flex flex-col gap-4">
            <div className="flex items-baseline justify-between gap-2 px-1">
              <h4 className="text-meta font-medium text-ink-3">{onOpenDockSection ? '在右侧打开' : '查阅'}</h4>
              {onOpenDockSection ? <span className="text-meta text-ink-3">对话留在中栏</span> : null}
            </div>
            {groups.map((group) => (
              <div key={group.title} className="flex flex-col gap-2">
                <p className="px-1 text-meta text-ink-3">{group.title}</p>
                <ul aria-label={group.title} className="grid grid-cols-1 gap-2 @sm:grid-cols-2">
                  {group.entries.map((entry) => {
                    const Icon = entry.icon;
                    return (
                      <li key={entry.key}>
                        <button
                          type="button"
                          aria-label={entry.label}
                          title={onOpenDockSection ? `在右侧打开${entry.label}` : entry.label}
                          className={startEntryClass}
                          onClick={() => openEntry(entry)}
                        >
                          <span aria-hidden="true" className="grid size-8 shrink-0 place-items-center rounded-control bg-surface text-ink-3 shadow-hairline transition-colors group-hover:text-accent-ink">
                            <Icon className="size-4" />
                          </span>
                          <span className="min-w-0 flex-1">
                            <span className="block truncate text-ui font-medium text-ink">{entry.label}</span>
                            <span className="block truncate text-meta text-ink-3">{entry.hint}</span>
                          </span>
                          {onOpenDockSection ? <LayoutRight className="size-4 shrink-0 text-ink-3 opacity-0 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100" aria-hidden /> : null}
                        </button>
                      </li>
                    );
                  })}
                </ul>
              </div>
            ))}
          </nav>
        ) : null}

        <p className="text-center text-meta leading-relaxed text-ink-3">不要担心写错，只有保存下来的文稿才会进入版本记录。</p>
      </div>
    </div>
  );
}
