import { ROOT_KEY, type FolderTree, type NoteSummary } from "@app/domain/folder-tree";
import { getFolderSortComparator } from "@app/domain/sort";
import { isStorySystemNote } from "@app/domain/system-notes";
import { t } from "@app/i18n";
import { useUiStore } from "@app/state/ui-store";
import TreeRow, { type TreeHandlers } from "./TreeRow";

type FileTreeProps = {
  /** Task 4 的 `buildFolderTree` 产物：**渲染只按既有顺序遍历**，此处不再重建树。 */
  tree: FolderTree;
  handlers: TreeHandlers;
};

/**
 * 树本体。**不含任何取数逻辑**：数据来自 `useFolderTree`，动作通过 `handlers` 上报。
 *
 * 三处与旧版逐条对齐的形态：
 * - 根 `role="tree"`（`app.js` 侧的树没有 role，这是迁移层 `WorkspaceFilePanel.tsx:566`
 *   已锁的形态，`react-workspace-migration.spec.mjs:22` 依赖它）；
 * - 顶层目录过滤掉 `__root__` 哨兵键再渲染（`index.html:7366`）；
 * - 根层笔记按故事资料/用户文件分组，分组属性 `data-story-files-group`
 *   （`ui-repair.spec.mjs:389-394`），**空组不渲染**。
 *
 * 目录的排序在**这里**做，而不是放进 domain：`buildFolderTree` 只排笔记，目录保持
 * 后端给的顺序；旧版把目录排序放在渲染期（`index.html:7366` 的模板表达式 +
 * `app.js:8572-8574` 两处），本实现按设计 §8 第 9 条合并为「渲染期用同一个比较器」。
 * 排序作用在 `Object.values` 新数组上，**不会改动缓存里的树对象**。
 */
export default function FileTree({ tree, handlers }: FileTreeProps) {
  const sortMode = useUiStore((state) => state.sortMode);

  const root = tree[ROOT_KEY];
  const rootNotes: NoteSummary[] = root?.notes ?? [];
  const systemNotes = rootNotes.filter((note) => isStorySystemNote(note));
  const userNotes = rootNotes.filter((note) => !isStorySystemNote(note));
  const topLevelFolders = Object.entries(tree)
    .filter(([key]) => key !== ROOT_KEY)
    .map(([, node]) => node)
    .sort(getFolderSortComparator(sortMode));

  return (
    // 树的可访问名取 `sidebar.folders_and_notes`（「项目文档」/「Project documents」），
    // **不是** `sidebar.folder_name`：后者在两个词表里都不存在（存在的是 `folders.folder_name`），
    // 而 `t()` 缺 key 时返回 key 本身——生产环境里树的名字会是字符串 `sidebar.folder_name`。
    // 单测看不见这个错误（哨兵字典会把列出的 key 装成哨兵值，而「名字等于哨兵」正是断言本身），
    // 所以由 FileTree.test.tsx 的 `getByRole("tree", { name: sentinel("sidebar.folders_and_notes") })` 钉住。
    <div role="tree" aria-label={t("sidebar.folders_and_notes")}>
      {topLevelFolders.map((folder) => (
        <TreeRow key={folder.path} folder={folder} handlers={handlers} />
      ))}

      {systemNotes.length > 0 && (
        <section
          data-story-files-group="system"
          aria-label={t("sidebar.story_files")}
          className="story-files-group mb-2"
        >
          <div className="px-2 pt-2 pb-1 text-xs font-semibold text-ink-3">
            {t("sidebar.story_files")}
          </div>
          <div>
            {systemNotes.map((note) => (
              <TreeRow key={note.path} note={note} handlers={handlers} />
            ))}
          </div>
        </section>
      )}

      {userNotes.length > 0 && (
        <section
          data-story-files-group="user"
          aria-label={t("sidebar.user_files")}
          className="story-files-group mb-2"
        >
          <div className="px-2 pt-2 pb-1 text-xs font-semibold text-ink-3">
            {t("sidebar.user_files")}
          </div>
          <div>
            {userNotes.map((note) => (
              <TreeRow key={note.path} note={note} handlers={handlers} />
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
