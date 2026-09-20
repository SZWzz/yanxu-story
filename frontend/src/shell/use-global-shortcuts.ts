import { useEffect, useRef } from "react";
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
 *
 * `projectReady` 由调用方注入（`AppShell` 传 `useProjectReady()`），**不在这里自己调那个
 * hook**：本 hook 因此不依赖 React Query，测试用 `renderHook` + 派发 `KeyboardEvent` 就能跑
 * （任务书 Step 4 的要求）。它是必填参数而非可选——漏传时 tsc 直接红，不会静默退回默认行为。
 */
export function useGlobalShortcuts({ projectReady }: { projectReady: boolean }): void {
  // 监听只注册一次（空依赖），因此回调里的就绪态必须走 ref：用闭包会永远看到首次渲染的值。
  // 赋值放在 `useEffect` 里而不是渲染期（渲染期写 ref 在并发渲染下会被丢弃的那次渲染覆盖）。
  const readyRef = useRef(projectReady);
  useEffect(() => {
    readyRef.current = projectReady;
  });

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
        // 「打开」这个动作每次都要**重置**：旧版 `openQuickSwitcher`（app.js:14433-14444）
        // 无条件清空 `quickSwitcherQuery`、把 `quickSwitcherIndex` 归 0。而浮层是条件渲染的，
        // `true → true` 不会重挂，所以 store 在每次打开时自增一个版本号
        // （`quickSwitcherSession`），外壳拿它当 `key` 用 → 重挂即归零。
        // 「关掉即卸载、重开自然归零」只对「先关再开」成立，不够。
        useUiStore.getState().setQuickSwitcherOpen(true);
        return;
      }

      // ── Ctrl/Cmd + Alt + N / F：新建笔记 / 新建文件夹 ────────────────────
      if (key === "n" || key === "f") {
        event.preventDefault();
        const ui = useUiStore.getState();
        // 未就绪：旧版这两条都先过 `requireProjectForDocumentAction`（`app.js:2839-2843`，
        // 由 `openCreateNameModal` 的第一句调用）——**打开项目创建器**、返回 false，
        // 因此**不打开命名模态**。少了这道守卫，命名模态的可提交性会让新版在「无项目」时
        // 发出旧版不存在的 `POST /api/notes/...`（oracle 的「无项目 → Ctrl+Alt+N → 输入 →
        // 回车」用例：旧版零 POST，新版却有）。
        // 旧版同时还弹一个 warning toast（`story.project_required`）——那属于计划 4，
        // 这里登记为延迟项：本切片只做「打开创建器」这一半。
        if (!readyRef.current) {
          ui.openProjectCreator();
          return;
        }
        const currentNote = useDocumentSessionStore.getState().getActive()?.path ?? "";
        // 旧版 `openCreateNameModal` 的头两句（`app.js:11121-11122`）：先关下拉、再关移动端
        // 抽屉——否则同名模态会开在一个还开着的抽屉下面（那个抽屉还盖着主内容区）。
        ui.setNewDropdownOpen(false);
        ui.setMobileSidebarOpen(false);
        ui.openNameModal(
          key === "n" ? "note" : "folder",
          // 落点口径与面板的新建入口**同一个函数**（旧版也是同一个 `openCreateNameModal`）。
          // `dropdownTargetFolder` 传 `null`（= 没有显式上下文）：下拉的目标目录是 `FilePanel`
          // 的本地 state，而全局快捷键不来自下拉。
          //
          // **与旧版的一处已知差异（窗口很窄，已登记）**：旧版是在 `closeDropdown()` **之前**
          // 算落点的（`app.js:11110-11112` 的 `inferredNewItemTargetFolder()` 先于 `:11113`
          // 的 `closeDropdown()`），因此「文件夹的 `+` 下拉还开着时按 Ctrl+Alt+N」在旧版落点是
          // **那个文件夹**，新版落点是 `currentNote`/首页。要复刻它就得把下拉的目标目录搬进
          // store（那是 `FilePanel` 的本地 state），代价大于收益；窗口只有「下拉开着且立刻用
          // 快捷键」这一种，且不发请求、不改文件，只影响新文档落在哪一层。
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
