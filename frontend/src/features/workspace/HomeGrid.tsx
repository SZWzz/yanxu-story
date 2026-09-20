import type { KeyboardEvent } from "react";
import type { FolderTree, NoteSummary } from "@app/domain/folder-tree";
import { Folder, HomeSimple, NavArrowRight, Page, Trash } from "@app/design/icons";
import { t } from "@app/i18n";
import { useUiStore } from "@app/state/ui-store";
import Breadcrumb from "./Breadcrumb";
import StatsBar from "./StatsBar";
import { HOMEPAGE_MAX_NOTES, homepageFolders, homepageNotes, isAppEmpty } from "./homepage";

/**
 * 首页网格的动作出口。与 `TreeHandlers` 同一条纪律：组件**不碰 service、不碰 localStorage**，
 * 只把「用户点了什么」报上去；确认框与请求由 `WorkspaceMain`（本表面的调用方）转发。
 */
export type HomepageHandlers = {
  /** 进目录 / 点面包屑（`''` = 回项目根）。 */
  onOpenFolder: (path: string) => void;
  /** 打开一张卡：`type` 原样上报（旧版 `openItem(path, type)`）。 */
  onOpenItem: (path: string, type: string) => void;
  /** 删除目录：两个参数都要（旧版 `deleteFolder(path, name)`，确认文案用的是**名字**）。 */
  onDeleteFolder: (path: string, name: string) => void;
  onDeleteNote: (path: string, name: string) => void;
  /** 媒体删除只带路径（旧版 `deleteMedia(path)`，文件名在确认文案那一侧现取）。 */
  onDeleteMedia: (path: string) => void;
  /** 点「新建」：把锚点交出去（下拉要贴着它定位）。 */
  onNewItem: (anchor: HTMLElement | null) => void;
};

type HomeGridProps = {
  /** 项目是否已就绪（`useProjectReady()`）。未就绪时首页只剩一个创建入口。 */
  projectReady: boolean;
  /** 首页数据源：与文件树**同一棵树**（`useFolderTree` 的 `selectFolderTree` 缓存）。 */
  tree: FolderTree;
  /** 整个项目的笔记与目录（只用于空态判定，计数用的是当前目录）。 */
  notes: NoteSummary[];
  folders: string[];
  /** 当前首页目录（`''` = 项目根），来自 `ui-store.selectedHomepageFolder`。 */
  selectedFolder: string;
  /** 项目数据仍在首次加载中（推迟欢迎态，避免「先闪空态再闪网格」）。 */
  loading: boolean;
  handlers: HomepageHandlers;
};

/** 空态图形与欢迎态图形的公共形态（旧版那两段内联 SVG 的尺寸与配色）。 */
const HERO_ICON_CLASS = "mx-auto mb-4 h-24 w-24 text-ink-3 opacity-50";

/** 卡片上的删除按钮：hover/聚焦才出现（旧版 `onmouseover` 把 opacity 拨到 1）。 */
const CARD_DELETE_CLASS =
  "card-delete-btn absolute right-2 top-2 rounded-chip bg-surface p-1 text-red opacity-0 pointer-events-none transition-opacity group-hover:opacity-100 group-hover:pointer-events-auto group-focus-within:opacity-100 group-focus-within:pointer-events-auto hidden sm:block";

/**
 * 首页网格（旧版 `index.html:8953-9168`，`BI-` 行按段落逐条对齐）。
 *
 * **四个状态互斥**，判定顺序就是旧版四个 `x-if` 的顺序：
 * 1. `!projectReady` → 闸门态：只剩「创建并打开项目」这一个入口；
 * 2. `projectReady && !loading && isAppEmpty(notes, folders)` → 欢迎态（整个项目为空）；
 * 3. `projectReady && !isAppEmpty` → 网格态：标题 + 面包屑 + 统计条 + 卡片；
 * 4. 网格态内、当前目录为空 → 目录空态（文案换成 `folder_empty`；**面包屑必须留着**）。
 *
 * **`loading` 只作用于欢迎态**（旧版 `x-if="storyProjectReady() && !notesLoading && isAppEmpty"`）：
 * 少了它，打开一个很慢的项目会先闪一次「尚无文档」再跳到网格。
 * 反过来，加载中的空项目**什么都不渲染**——这是旧版的形态（四个 `x-if` 都不成立），
 * 所以这里刻意返回 `null` 而不是一个转圈占位：占位会在数据到达时被替换掉，
 * 而旧版那一刻**没有任何东西**需要替换。
 *
 * **不渲染的东西（已登记为延迟项）**：品牌 wordmark 图与 `appName` 标题、demo 模式横幅。
 * 它们要一份应用配置（`app.js:1362` 的 `config.name`）与新版的静态资源，本切片都没有；
 * 而 `/static/wordmark.svg` 在新版 dev server 下不存在，挂上去就是一条 404 请求。
 * 卡片上的日期/大小元信息同理：`formatDate`/`formatSize` 是旧版的两个本地化格式化函数，
 * 本切片不搬（任务书的卡片口径里只有名称与计数）。
 */
export default function HomeGrid({
  projectReady,
  tree,
  notes,
  folders,
  selectedFolder,
  loading,
  handlers,
}: HomeGridProps) {
  const openProjectCreator = useUiStore((state) => state.openProjectCreator);

  if (!projectReady) {
    // 闸门态。**刻意不复制 `ProjectGate` 的 id**（`#story-project-gate` 与它那个 select）：
    // 主内容区的未就绪分支由 `WorkspaceMain` 交给 `ProjectGate` 渲染，这一支只在
    // 「HomeGrid 被单独使用时」可达；两条路都带同一个 id 会让严格模式定位器直接抛错。
    return (
      <div className="flex flex-col items-center justify-center px-6 py-16 text-center">
        <div
          aria-hidden="true"
          className="mb-4 flex h-16 w-16 items-center justify-center rounded-2xl bg-accent-tint text-accent"
        >
          <HomeSimple className="h-8 w-8" />
        </div>
        <h1 className="mb-2 text-2xl font-bold text-ink">{t("story.project_required")}</h1>
        <p className="mb-6 max-w-md text-ink-2">{t("story.project_entry_description")}</p>
        <button
          type="button"
          onClick={() => openProjectCreator()}
          className="rounded-control bg-accent px-4 py-2 text-sm font-medium text-white"
        >
          {t("story.create_open_project")}
        </button>
      </div>
    );
  }

  const empty = isAppEmpty(notes, folders);

  if (empty && loading) return null;

  if (empty) {
    return (
      <div className="flex flex-col items-center justify-center py-16 text-center">
        <Page aria-hidden="true" className={HERO_ICON_CLASS} />
        <h2 className="mb-2 text-2xl font-bold text-ink">{t("homepage.no_notes_title")}</h2>
        <p className="mb-6 text-ink-2">{t("homepage.no_notes_desc")}</p>
        <button
          type="button"
          onClick={(event) => handlers.onNewItem(event.currentTarget)}
          className="rounded-control bg-accent px-4 py-2 text-sm font-medium text-white"
        >
          {t("sidebar.new_button")}
        </button>
      </div>
    );
  }

  const folderNotes = homepageNotes(tree, selectedFolder);
  const folderCards = homepageFolders(tree, selectedFolder);
  const visibleNotes = folderNotes.slice(0, HOMEPAGE_MAX_NOTES);
  const folderIsEmpty = folderNotes.length === 0 && folderCards.length === 0;

  const newButton = (className: string) => (
    <button
      type="button"
      onClick={(event) => handlers.onNewItem(event.currentTarget)}
      className={className}
    >
      {t("sidebar.new_button")}
    </button>
  );

  return (
    // 外层留白逐字来自旧版 `index.html:9001` 的 `max-w-7xl mx-auto p-6 md:p-8`
    // （它包住标题 + 面包屑 + 统计条 + 网格 + 目录空态；`#main-content-area` 的 `p-4` 是另一层）。
    <div className="mx-auto max-w-7xl p-6 md:p-8">
      <div className="mb-6">
        <p className="text-lg text-ink-2">{t("app.tagline")}</p>
      </div>

      <Breadcrumb folderPath={selectedFolder} onNavigate={handlers.onOpenFolder} />

      {folderIsEmpty ? (
        <div className="flex flex-col items-center justify-center py-16 text-center">
          <Page aria-hidden="true" className={HERO_ICON_CLASS} />
          {/* 旧版这里是同一个模板块里的三目：在目录里说「此文件夹为空」，在根上（例如笔记全被
              `hideUnderscoreFolders` 剪掉）说「尚无文档」。 */}
          <h2 className="mb-2 text-2xl font-bold text-ink">
            {selectedFolder ? t("homepage.folder_empty") : t("homepage.no_notes_title")}
          </h2>
          <p className="mb-6 text-ink-2">
            {selectedFolder ? t("homepage.get_started") : t("homepage.no_notes_desc")}
          </p>
          {newButton("rounded-control bg-accent px-4 py-2 text-sm font-medium text-white")}
        </div>
      ) : (
        <>
          <StatsBar
            noteCount={folderNotes.length}
            folderCount={folderCards.length}
            onNewItem={handlers.onNewItem}
          />

          <div className="grid grid-cols-2 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5 gap-2 sm:gap-4">
            {/* 目录在前、笔记在后（旧版两个 `template x-for` 的顺序）。 */}
            {folderCards.map((folder) => (
              <div
                key={folder.path}
                data-path={folder.path}
                role="button"
                tabIndex={0}
                aria-label={folder.name}
                onClick={() => handlers.onOpenFolder(folder.path)}
                onKeyDown={activateCard(() => handlers.onOpenFolder(folder.path))}
                className="homepage-card group relative flex cursor-pointer flex-col rounded-card border-2 border-accent bg-surface p-2 transition-all hover:shadow-lg sm:p-4"
              >
                <button
                  type="button"
                  className={CARD_DELETE_CLASS}
                  aria-label={t("common.delete")}
                  title={t("common.delete")}
                  onClick={(event) => {
                    // 旧版是 `@click.stop`：少了它，点删除会顺带进入这个目录。
                    event.stopPropagation();
                    handlers.onDeleteFolder(folder.path, folder.name);
                  }}
                >
                  <Trash aria-hidden="true" className="h-4 w-4" />
                </button>

                <div className="mb-1 flex items-center gap-1 sm:mb-2 sm:gap-2">
                  <Folder aria-hidden="true" className="h-5 w-5 shrink-0 text-accent sm:h-6 sm:w-6" />
                  <h3
                    title={folder.name}
                    className="truncate text-sm font-semibold text-ink sm:text-base"
                  >
                    {folder.name}
                  </h3>
                </div>

                <div className="mt-auto flex items-center justify-between pt-1 text-xs text-ink-3 sm:pt-2">
                  <span>{`${folder.noteCount} ${
                    folder.noteCount === 1 ? t("homepage.note_singular") : t("homepage.note_plural")
                  }`}</span>
                  <NavArrowRight aria-hidden="true" className="hidden h-4 w-4 text-accent sm:block" />
                </div>
              </div>
            ))}

            {visibleNotes.map((note) => (
              <div
                key={note.path}
                data-path={note.path}
                role="button"
                tabIndex={0}
                aria-label={note.name}
                onClick={() => handlers.onOpenItem(note.path, note.type)}
                onKeyDown={activateCard(() => handlers.onOpenItem(note.path, note.type))}
                className="homepage-card group relative flex cursor-pointer flex-col rounded-card border-2 border-line bg-surface p-2 transition-all hover:shadow-lg sm:p-4"
              >
                <button
                  type="button"
                  className={CARD_DELETE_CLASS}
                  aria-label={deleteLabel(note)}
                  title={deleteLabel(note)}
                  onClick={(event) => {
                    event.stopPropagation();
                    // 旧版 `index.html:9122` 的三目：不是笔记的一律走媒体删除。
                    if (note.type === "note") handlers.onDeleteNote(note.path, note.name);
                    else handlers.onDeleteMedia(note.path);
                  }}
                >
                  <Trash aria-hidden="true" className="h-4 w-4" />
                </button>

                <h3 title={note.name} className="mb-1 truncate text-sm font-semibold text-ink sm:mb-2 sm:text-base">
                  {note.name}
                </h3>
              </div>
            ))}
          </div>

          {/* 超过上限：不渲染余下的卡片，只报一行计数（旧版 `index.html:9159-9165`）。 */}
          {folderNotes.length > HOMEPAGE_MAX_NOTES && (
            <div className="mt-6 text-center">
              <p className="text-sm text-ink-2">
                {t("homepage.showing_notes", {
                  shown: Math.min(HOMEPAGE_MAX_NOTES, folderNotes.length),
                  total: folderNotes.length,
                })}
              </p>
            </div>
          )}
        </>
      )}
    </div>
  );
}

/** 卡片删除按钮的可访问名与提示：按类型分档（旧版 `index.html:9124` 的三目）。 */
function deleteLabel(note: NoteSummary): string {
  if (note.type === "note") return t("toolbar.delete_note");
  if (note.type === "drawing") return t("toolbar.delete_drawing");
  return t("toolbar.delete_image");
}

/**
 * 卡片是 `role="button"` 的 `<div>`（旧版就是 `<div @click>` 套 `<button @click.stop>`），
 * 而不是 `<button>`：`<button>` 套 `<button>` 会触发 React 的嵌套校验告警，
 * 而 `next-shell.spec.mjs` 有一条「页面无控制台错误」的用例（TreeRow 的注释里已记过一次）。
 * 因此键盘激活要手写——不给它，「可聚焦但按回车没反应」是一个比不可聚焦更差的形态。
 */
function activateCard(action: () => void) {
  return (event: KeyboardEvent<HTMLDivElement>) => {
    // **冒泡守卫（Task 8 评审逐字判定）**：删除按钮是卡片的**后代**，在它上面按 Enter/Space
    // 会冒泡到这里。少了这一行，键盘用户按删除按钮时执行的是**打开目录/打开文档**
    // （`preventDefault` 还会顺手取消按钮自身的 Enter 激活），删除确认框永远不出现。
    // 鼠标路径有 `stopPropagation` 与断言，键盘路径原先一条断言都没有——
    // 这一行是那条路径的等价物。
    if (event.target !== event.currentTarget) return;
    if (event.key !== "Enter" && event.key !== " ") return;
    event.preventDefault();
    action();
  };
}
