// 主题引导：在 CSS 落地之前就把 `dark` 类与 `data-theme` 写到 <html> 上。
//
// 为什么需要它（2026-11-22 审计 P1-3）：主题原本要等 React 的 `hydrate()` 在
// `useEffect` 里跑完才落到 DOM 上。慢网络下实测 t=891ms 还是浅色、t=1468ms 才变深，
// 约 500ms 的白闪；`color-scheme` 在那之前是 `normal`，滚动条和表单控件也跟着闪。
//
// 这个文件是**同步**脚本，放在 <head> 里、CSS 之前，所以它跑完的那一帧就已经是
// 正确颜色。它只读一个 localStorage 键，不碰工作区、凭据或任何原生动作。
//
// 三档与 `src/state/theme.ts` 一致：
//   作者存过的选择 > 桌面壳的快照 > 浅。
// `system` 存的是"跟随系统"这个选择本身，这里按当下系统解析，不写回存储。
(() => {
  const STORAGE_KEY = 'storyide.theme.v1';
  const DARK_QUERY = '(prefers-color-scheme: dark)';

  const systemPrefersDark = () => {
    try {
      return typeof window.matchMedia === 'function' && window.matchMedia(DARK_QUERY).matches;
    } catch {
      return false;
    }
  };

  const readStored = () => {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      return raw === 'dark' || raw === 'light' || raw === 'system' ? raw : null;
    } catch {
      // 存储被禁用时不能因此不画：退回浅色，与 store 的兜底一致。
      return null;
    }
  };

  const shell = window.yanxuDesktop;
  const shellTheme = shell && shell.isDesktop && ['light', 'dark', 'system'].includes(shell.initialTheme)
    ? shell.initialTheme
    : null;

  const theme = shellTheme ?? readStored() ?? 'light';
  const dark = theme === 'dark' || (theme === 'system' && systemPrefersDark());

  const root = document.documentElement;
  root.classList.toggle('dark', dark);
  root.dataset.theme = dark ? 'storyide-dark' : 'storyide-light';
  // `color-scheme` 让浏览器原生控件（滚动条、表单、默认背景）也跟上，
  // 否则深色页面上会出现一条浅色滚动条。
  root.style.colorScheme = dark ? 'dark' : 'light';

  // 首个模块或它的依赖下载失败时，React 错误边界尚未挂载。
  // 提示独立于 React 根节点，慢加载恢复后根节点会接管显示。
  window.setTimeout(() => {
    const recovery = document.getElementById('startup-recovery');
    if (recovery && document.getElementById('root')?.childElementCount === 0) recovery.hidden = false;
  }, 4000);
})();
