import { t } from "@app/i18n";

type StatsBarProps = {
  /** **当前目录下**的笔记数（不是整个项目）——旧版 `homepageNotes().length`。 */
  noteCount: number;
  /** 当前目录下的子目录数。 */
  folderCount: number;
  /** 点「新建」：把触发它的按钮交给调用方（下拉要贴着它定位，旧版从 `event.target` 取矩形）。 */
  onNewItem: (anchor: HTMLElement | null) => void;
};

/**
 * 首页统计条（旧版 `index.html:9051-9072`）。
 *
 * 逐条对齐：
 * - 笔记数与目录数各自按**单复数 key** 取词（`note_singular`/`note_plural`、
 *   `folder_singular`/`folder_plural`）；计数与词是**两个**节点（旧版是两个 `<span x-text>`），
 *   合成一个字符串会让「计数是数字、词来自词表」这件事在 DOM 上分不开；
 * - 目录那一段只在 `folderCount > 0` 时渲染（旧版 `x-show="homepageFolders().length > 0"`）；
 * - 右侧「新建」按钮的文案取 `sidebar.new_button`，**只有文本、没有 `aria-label`**：
 *   旧版按钮的可访问名就是它自己的文本节点（`+ 新建`），加一个 `aria-label` 会改变可访问名
 *   （而它不是本表面的既有契约）；
 * - 按钮不自己决定新建什么：它把锚点交给调用方，由 `WorkspaceMain` 走与侧栏同一个下拉
 *   （旧版这次点击是 `dropdownTargetFolder = selectedHomepageFolder; toggleNewDropdown($event)`）。
 *
 * 统计条本身的**渲染条件**（当前目录有内容）由 `HomeGrid` 决定，不在这里判：
 * 它与目录空态是互斥的两个分支，把条件写两处就会出现「空目录上也显示 0 文档」。
 */
export default function StatsBar({ noteCount, folderCount, onNewItem }: StatsBarProps) {
  return (
    <div className="mb-6 rounded-card border border-line bg-surface p-4">
      <div className="flex flex-wrap items-center gap-4 text-sm text-ink-2">
        <span className="font-semibold text-ink">
          <span>{noteCount}</span>{" "}
          <span>{noteCount === 1 ? t("homepage.note_singular") : t("homepage.note_plural")}</span>
        </span>
        {folderCount > 0 && (
          <span>
            <span>{folderCount}</span>{" "}
            <span>{folderCount === 1 ? t("homepage.folder_singular") : t("homepage.folder_plural")}</span>
          </span>
        )}
        <button
          type="button"
          onClick={(event) => onNewItem(event.currentTarget)}
          className="ml-auto rounded-control bg-accent px-3 py-1.5 text-sm font-medium text-white"
        >
          {t("sidebar.new_button")}
        </button>
      </div>
    </div>
  );
}
