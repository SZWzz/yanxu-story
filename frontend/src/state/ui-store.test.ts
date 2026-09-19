import { beforeEach, describe, expect, it } from "vitest";
import { useUiStore } from "@app/state/ui-store";

function reset() {
  localStorage.clear();
  useUiStore.getState().resetForTests();
}

describe("ui-store", () => {
  beforeEach(reset);

  it("同步读 localStorage：首屏不得为排序/下划线偏好闪一次默认值", () => {
    localStorage.setItem("sortMode", "newest");
    localStorage.setItem("hideUnderscoreFolders", "true");
    localStorage.setItem("sidebarWidth", "320");
    localStorage.setItem("sidebarPanelCollapsed", "true");
    useUiStore.getState().hydrateFromLocalStorage();
    const state = useUiStore.getState();
    expect(state.sortMode).toBe("newest");
    expect(state.hideUnderscoreFolders).toBe(true);
    expect(state.sidebarWidth).toBe(320);
    expect(state.sidebarPanelCollapsed).toBe(true);
  });

  it("sidebarWidth 夹取在 200–600", () => {
    useUiStore.getState().setSidebarWidth(120);
    expect(useUiStore.getState().sidebarWidth).toBe(200);
    useUiStore.getState().setSidebarWidth(9_999);
    expect(useUiStore.getState().sidebarWidth).toBe(600);
  });

  it("openSidebarPanel 的四条分支（含 settings 不折叠、移动端不动折叠态）", () => {
    const store = useUiStore.getState;

    // 初始态由 resetForTests 决定：活动面板是 files、侧栏展开（与旧版 app.js:429 的 activePanel: 'files' 一致）。
    expect(store().activePanel).toBe("files");
    expect(store().sidebarPanelCollapsed).toBe(false);

    // 展开态、点同面板 → 折叠
    store().openSidebarPanel("files", { isMobile: false });
    expect(store().sidebarPanelCollapsed).toBe(true);

    // 折叠态、点非 settings 面板 → 展开并切换（**这一条必须有**：settings 分支在这条之前返回，
    // 少了它，「折叠态 → 展开」这条分支在整个测试文件里就是死代码，删掉也能全绿）
    store().openSidebarPanel("files", { isMobile: false });
    expect(store().sidebarPanelCollapsed).toBe(false);
    expect(store().activePanel).toBe("files");

    // 展开态、点 settings → 切换且强制展开
    store().openSidebarPanel("settings", { isMobile: false });
    expect(store().sidebarPanelCollapsed).toBe(false);
    expect(store().activePanel).toBe("settings");

    // settings 展开态再点自己 → 不折叠（旧版 app.js:6898 的短路）
    store().openSidebarPanel("settings", { isMobile: false });
    expect(store().sidebarPanelCollapsed).toBe(false);

    // 展开态、点另一个面板 → 只切换
    store().openSidebarPanel("files", { isMobile: false });
    expect(store().activePanel).toBe("files");
    expect(store().sidebarPanelCollapsed).toBe(false);

    // 移动端不改折叠态
    store().openSidebarPanel("files", { isMobile: true });
    expect(store().sidebarPanelCollapsed).toBe(false);
    expect(store().mobileSidebarOpen).toBe(false);
  });

  it("settings 面板下折叠开关是 no-op（旧版 app.js:6898-6899 的守卫）", () => {
    const store = useUiStore.getState;
    store().openSidebarPanel("settings", { isMobile: false });
    store().toggleSidebarCollapsed();
    expect(store().sidebarPanelCollapsed).toBe(false);
    expect(localStorage.getItem("sidebarPanelCollapsed")).toBeNull();
    // 切回 files 后开关恢复生效
    store().openSidebarPanel("files", { isMobile: false });
    store().toggleSidebarCollapsed();
    expect(store().sidebarPanelCollapsed).toBe(true);
  });

  it("折叠态与宽度写回 localStorage，键名逐字不变", () => {
    useUiStore.getState().toggleSidebarCollapsed();
    expect(localStorage.getItem("sidebarPanelCollapsed")).toBe("true");
    useUiStore.getState().commitSidebarWidth(280);
    expect(localStorage.getItem("sidebarWidth")).toBe("280");
  });

  it("收藏只有一个事实源：数组即真相，Set 是派生选择器", () => {
    const store = useUiStore.getState;
    store().setFavorites(["a.md", "b.md"]);
    expect(store().favorites).toEqual(["a.md", "b.md"]);
    store().toggleFavorite("a.md");
    expect(store().favorites).toEqual(["b.md"]);
    expect(localStorage.getItem("noteFavorites")).toBe(JSON.stringify(["b.md"]));
    // 不存在第二个需要手工双写的 Set 字段
    expect("favoritesSet" in store()).toBe(false);
  });

  it("展开态用新 Set 引用通知订阅者（不再依赖框架的变更探测）", () => {
    const before = useUiStore.getState().expandedFolders;
    useUiStore.getState().toggleFolderExpanded("第一卷");
    const after = useUiStore.getState().expandedFolders;
    expect(after).not.toBe(before);
    expect(after.has("第一卷")).toBe(true);
    useUiStore.getState().expandAllFolders(["第一卷", "第一卷/第一幕"]);
    expect([...useUiStore.getState().expandedFolders].sort()).toEqual(["第一卷", "第一卷/第一幕"]);
    useUiStore.getState().collapseAllFolders();
    expect(useUiStore.getState().expandedFolders.size).toBe(0);
  });

  it("面板错误可设置也可清除（失败状态必须有文本，不允许静默）", () => {
    useUiStore.getState().setPanelError("移动失败：目标目录不存在");
    expect(useUiStore.getState().panelError).toBe("移动失败：目标目录不存在");
    useUiStore.getState().setPanelError("");
    expect(useUiStore.getState().panelError).toBe("");
  });
});
