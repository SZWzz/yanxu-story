import type { NoteSummary } from "@app/domain/folder-tree";
import { NavArrowRight, Trash } from "@app/design/icons";
import { t } from "@app/i18n";
import { useUiStore } from "@app/state/ui-store";
import { cn } from "@app/utils/cn";

type FavoritesSectionProps = {
  /** 当前项目的笔记列表：收藏只存**路径**，行数据要靠它 join 回来。 */
  notes: NoteSummary[];
  /** 打开中的文档路径，用于 `active` 态；Task 7 的文档会话接管后传入真实值。 */
  currentNote?: string;
  onOpenNote: (path: string) => void;
};

/**
 * 收藏区（旧版 `index.html:7256-7310`，BI-0781 / BI-0782）。
 *
 * 两条与旧版逐条对齐的语义：
 * - **无收藏不渲染**（`x-show="favoriteNotes.length > 0"`）——空标题栏比缺席更糟；
 * - 收藏列表是 `favorites`（**路径数组**，唯一权威在 ui-store）与树里的笔记对象 join 的
 *   结果，**路径在树里找不到就跳过**：旧版 `favoriteNotes` 就是过滤掉已被删除的笔记，
 *   渲染一条指向不存在文件的收藏行会让点击静默失败。
 *
 * 行图标：本切片的图标词汇表（`@app/design/icons`）里没有星形导出，而「图标一律从这里取、
 * 不新增导出」是 Global Constraints 的硬要求，因此收藏行**不带行首图标**（旧版是 emoji 星形，
 * 按图标策略必须换掉，换不了就省略）。移除按钮用 `Trash`。
 */
export default function FavoritesSection({ notes, currentNote = "", onOpenNote }: FavoritesSectionProps) {
  const favorites = useUiStore((state) => state.favorites);
  const favoritesExpanded = useUiStore((state) => state.favoritesExpanded);
  const setFavoritesExpanded = useUiStore((state) => state.setFavoritesExpanded);
  const toggleFavorite = useUiStore((state) => state.toggleFavorite);

  const byPath = new Map(notes.map((note) => [note.path, note]));
  const favoriteNotes = favorites
    .map((path) => byPath.get(path))
    .filter((note): note is NoteSummary => Boolean(note));

  if (favoriteNotes.length === 0) return null;

  return (
    <div className="favorites-section mb-3">
      <button
        type="button"
        aria-expanded={favoritesExpanded}
        onClick={() => setFavoritesExpanded(!favoritesExpanded)}
        className="flex w-full items-center justify-between rounded-chip px-2 py-1 text-left text-ink-3 hover:bg-hover"
      >
        <span className="text-xs font-semibold uppercase tracking-wide">
          {t("sidebar.favorites_title")}
        </span>
        <NavArrowRight
          aria-hidden="true"
          className={cn("h-3 w-3 transition-transform", favoritesExpanded && "rotate-90")}
        />
      </button>

      {favoritesExpanded && (
        <div className="mt-1">
          {favoriteNotes.map((note) => {
            const active = currentNote === note.path;
            // 收藏行是**普通 `div` + `:title`**（旧版 `index.html:7277-7283`），刻意**不给**
            // `role="button"` 与 `aria-label`：凭空加按钮角色，会让同一篇笔记在「树里的行」
            // 「收藏区的行」「行内删除按钮」三处都命中 `getByRole("button", { name: … })`，
            // 严格模式定位器随即违规。行内只有移除按钮是真按钮（旧版也是 `<div @click>` 套 `<button>`）。
            return (
              <div
                key={note.path}
                data-path={note.path}
                title={note.path}
                onClick={() => onOpenNote(note.path)}
                className={cn(
                  "hover-accent group flex cursor-pointer items-center justify-between rounded-chip px-2 py-1.5 text-xs",
                  active ? "active bg-accent-tint text-accent-ink" : "text-ink-2",
                )}
              >
                <span className="min-w-0 flex-1 truncate">{note.name}</span>
                <button
                  type="button"
                  aria-label={t("toolbar.remove_favorite")}
                  title={t("toolbar.remove_favorite")}
                  className="favorite-remove-btn rounded-chip px-1 py-0.5 opacity-0 transition-opacity group-hover:opacity-100 group-focus-within:opacity-100"
                  onClick={(event) => {
                    // 旧版 `@click.stop="toggleFavorite(fav.path)"`：移除不打开文档。
                    event.stopPropagation();
                    toggleFavorite(note.path);
                  }}
                >
                  <Trash aria-hidden="true" className="h-3 w-3" />
                </button>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
