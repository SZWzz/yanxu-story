/**
 * 移动端底部 Files 标签的语义（旧版 app.js:15049 `mobileFilesTabClick`）。
 *
 * 抽成纯函数是为了能测：它是移动端唯一的「退出正文」入口，落点必须是当前内容的父目录，
 * 而不是项目根——那是评审确认过的「用户丢失位置」形态。
 */
export function resolveMobileFilesTabAction(state: {
  currentNote: string;
  currentMedia: string;
  selectedHomepageFolder: string;
  mobileSidebarOpen: boolean;
}): { kind: "openHomepageFolder"; folder: string } | { kind: "toggleDrawer" } {
  const openPath = state.currentNote || state.currentMedia;
  if (openPath) {
    const parts = openPath.split("/");
    parts.pop();
    return { kind: "openHomepageFolder", folder: parts.join("/") };
  }
  return { kind: "toggleDrawer" };
}
