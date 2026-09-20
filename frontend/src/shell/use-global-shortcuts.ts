import { useEffect } from "react";
import { inferredNewItemTargetFolder } from "@app/domain/path-utils";
import { useDocumentSessionStore } from "@app/state/document-session";
import { useUiStore } from "@app/state/ui-store";

/**
 * 全局快捷键：**唯一**一处 `keydown` 监听（旧版同样是 window 上的一处，
 * `app.js:1141-1294` 的 `window.__noteapp_shortcuts_initialized` 防重入块）。
 *
 * 本切片只实现这四条，其余（`Ctrl+Z/Y`、`F3`、视图模式、Zen、编辑器内的
 * `Ctrl+B/I/K/T`）分属计划 3/6，不在这里「顺手」接上：
 *
 * | 组合 | 行为 | 旧版位置 |
 * | --- | --- | --- |
 * | `Ctrl/Cmd + S` | 保存当前文档 | `app.js:1143-1153` |
 * | `Ctrl/Cmd + Alt + P` | 打开 Quick Switcher | `app.js:1156-1160` |
 * | `Ctrl/Cmd + Alt + N` | 新建笔记（命名模态） | `app.js:1163-1166` |
 * | `Ctrl/Cmd + Alt + F` | 新建文件夹（命名模态） | `app.js:1169-1172` |
 *
 * **`Ctrl/Cmd + K` 不是 Quick Switcher**（偏离清单 D5）：`index.html:10542` 的注释写
 * 「Ctrl+K」，但实际绑定是 `Cmd/Ctrl+Alt+P`（`app.js:1156`）；`Ctrl/Cmd+K` 是**编辑器内**
 * 的插入链接（`app.js:1277`，且只在编辑器聚焦时生效）。以代码为准，因此这里不绑 `Ctrl+K`。
 *
 * 事件源用 `event.key.toLowerCase()` 而不是 `event.code`：旧版注释写明了理由
 * ——字母键要照顾非 QWERTY 布局（`app.js:1142`）；数字键（视图模式）才用 `e.code`。
 * 副作用是 macOS 的 Option+N 会变成死键（`event.key` 为 `Dead`），同样是旧版行为。
 *
 * 挂载点在 `AppShell`：外壳在整个应用生命周期内只渲染一次，因此「一处监听」是结构性的
 * ——不是靠每个组件自觉。**监听必须用 `useEffect` 的 cleanup 摘掉**：StrictMode 下
 * 挂载/卸载/重挂会产生两个监听，一次按键就是两次保存。
 */
export function useGlobalShortcuts(): void {
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      const modifier = event.ctrlKey || event.metaKey;
      const key = event.key.toLowerCase();

      // ── Ctrl/Cmd + S：保存当前文档 ───────────────────────────────────────
      // 旧版**只**在 window 上绑这一处（编辑器自己并不绑，`app.js:1141-1145`），
      // 因此焦点在编辑器里、在树行上、在工具栏上，按下去都会保存。
      // `Task 9` 起编辑面（`DocumentSurface`）不再自带绑定，本处是**唯一**绑定：
      // 两处并存时一次按键会走两条路，各发一条 `POST` —— 旧版没有这个请求序列。
      if (modifier && key === "s") {
        // 兜底：更近的处理器已经处理过这次按键时不重复保存（计划 6 的编辑器若自己绑
        // Ctrl+S 并 `preventDefault()`，这里自动让位，不会变成两次 POST）。
        // 当前没有任何代码会提前 preventDefault，因此这条守卫不改变任何可观察行为。
        if (event.defaultPrevented) return;
        event.preventDefault();
        useDocumentSessionStore.getState().saveNow();
        return;
      }

      // 其余三条都要求 Alt（旧版每条都带 `e.altKey`）。
      if (!modifier || !event.altKey) return;

      // ── Ctrl/Cmd + Alt + P：Quick Switcher ──────────────────────────────
      if (key === "p") {
        event.preventDefault();
        // 只翻开关：查询词与选中项是浮层的**本地** state，关掉即卸载，重开自然归零
        // （旧版 `openQuickSwitcher` 手工重置 `quickSwitcherQuery/index` 的等价物）。
        useUiStore.getState().setQuickSwitcherOpen(true);
        return;
      }

      // ── Ctrl/Cmd + Alt + N / F：新建笔记 / 新建文件夹 ────────────────────
      if (key === "n" || key === "f") {
        event.preventDefault();
        const ui = useUiStore.getState();
        const currentNote = useDocumentSessionStore.getState().getActive()?.path ?? "";
        // 旧版 `openCreateNameModal` 的头两句（`app.js:11121-11122`）：先关下拉、再关移动端
        // 抽屉——否则同名模态会开在一个还开着的抽屉下面（那个抽屉还盖着主内容区）。
        ui.setNewDropdownOpen(false);
        ui.setMobileSidebarOpen(false);
        ui.openNameModal(
          key === "n" ? "note" : "folder",
          // 落点口径与面板的新建入口**同一个函数**（旧版也是同一个 `openCreateNameModal`）。
          // `dropdownTargetFolder` 传 `null`（= 没有显式上下文）：下拉的目标目录是 `FilePanel`
          // 的本地 state，而全局快捷键不来自下拉——旧版这条路径上它同样是 null。
          inferredNewItemTargetFolder({
            dropdownTargetFolder: null,
            currentNote,
            selectedHomepageFolder: ui.selectedHomepageFolder,
          }),
          // 初始值为空串：`autoFillNoteTitle`（旧版 `app.js:11118` 的时间戳预填）不在本切片，
          // 面板的「新建文档」入口同样传空串。
          "",
        );
      }
    };

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);
}
