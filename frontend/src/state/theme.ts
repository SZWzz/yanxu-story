import { create } from 'zustand';
import { desktopBridge } from '../services/desktop';

/**
 * Theme choice (T18 第 4 步；F02 补上「跟随系统」)。
 *
 * `design/globals.css` carries two token sets: `:root` is light and `.dark` is dark, and
 * the class is what selects between them. Until now nothing ever applied `.dark`, so only
 * one of the two shipped palettes was reachable — this store is the missing switch, and it
 * is deliberately its own preference rather than a new field in the layout record (that
 * record's persisted shape is one of the items still waiting on the author's list of the
 * 18 legacy preferences).
 *
 * Three states, and the order between them is not arbitrary:
 *   作者存过的选择 > 服务端 `config.defaultTheme` > 浅。
 * 「跟随系统」是作者**主动选**的一档，存下来的就是这个选择本身而不是它当下解析出的颜色 ——
 * 否则一次深色解析会被写成一条永久偏好，第二天系统切回浅色也拧不回来。
 */

export type Theme = 'light' | 'dark' | 'system';
export type ResolvedTheme = 'light' | 'dark';

const STORAGE_KEY = 'storyide.theme.v1';
const DARK_QUERY = '(prefers-color-scheme: dark)';

function systemPrefersDark(): boolean {
  // 老浏览器与测试环境可以根本没有 matchMedia：那一档就退回浅，而不是抛。
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return false;
  return window.matchMedia(DARK_QUERY).matches;
}

function resolve(theme: Theme): ResolvedTheme {
  if (theme !== 'system') return theme;
  return systemPrefersDark() ? 'dark' : 'light';
}

function apply(theme: ResolvedTheme) {
  document.documentElement.classList.toggle('dark', theme === 'dark');
  document.documentElement.dataset.theme = theme === 'dark' ? 'storyide-dark' : 'storyide-light';
}

function updateDesktopAppearanceHint(theme: Theme) {
  if (!desktopBridge()) return;
  try {
    const url = new URL(window.location.href);
    url.searchParams.set('desktopTheme', theme);
    window.history.replaceState(window.history.state, '', url);
  } catch { /* A visual preference must not depend on history/storage access. */ }
}

/** `null` 意味着作者还没选过 —— 那是服务端 defaultTheme 唯一能说话的时刻。 */
function readStored(): Theme | null {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    return raw === 'dark' || raw === 'light' || raw === 'system' ? raw : null;
  } catch {
    // A blocked storage must not stop the app from painting.
    return null;
  }
}

/**
 * 服务端 `config.defaultTheme` 的取值有两种合法写法：`config.yaml` 的注释让运维填
 * 主题目录里的 id（如 `storyide-dark`），而后端自己的兜底是裸的 `'light'`
 * （`backend/main.py` 里 DEFAULT_THEME 那一行）。两种都得认，所以只看有没有 dark 这个词。
 */
function fromServerDefault(value: string | undefined): ResolvedTheme {
  return typeof value === 'string' && value.toLowerCase().includes('dark') ? 'dark' : 'light';
}

interface ThemeState {
  theme: Theme;
  resolved: ResolvedTheme;
  hydrate: () => Theme;
  setTheme: (theme: Theme) => void;
  applyServerDefault: (defaultTheme: string | undefined) => void;
}

export const useThemeStore = create<ThemeState>()((set, get) => {
  let appearanceRevision = 0;
  let desktopThemeAdopted = false;
  function commit(theme: Theme, persist: boolean) {
    const next = resolve(theme);
    if (persist) {
      updateDesktopAppearanceHint(theme);
      try {
        localStorage.setItem(STORAGE_KEY, theme);
      } catch {
        /* storage blocked: the choice still applies for this session */
      }
      try { void desktopBridge()?.setTheme?.(theme).catch(() => {}); }
      catch { /* An older or disconnected shell must not block writing. */ }
    }
    set({ theme, resolved: next });
    apply(next);
  }

  /**
   * 「跟随系统」要跟着**变**，不是开机读一次就完：系统设置里改深浅，界面当场跟上。
   * 监听器只在需要的时候挂着，离开这一档就摘掉。
   */
  let unwatch: (() => void) | null = null;
  function watchSystem(wanted: boolean) {
    if (wanted && !unwatch && typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
      const media = window.matchMedia(DARK_QUERY);
      const onChange = () => {
        if (get().theme === 'system') commit('system', false);
      };
      media.addEventListener('change', onChange);
      unwatch = () => media.removeEventListener('change', onChange);
    } else if (!wanted && unwatch) {
      unwatch();
      unwatch = null;
    }
  }

  return {
    theme: 'light',
    resolved: 'light',

    hydrate: () => {
      const revision = ++appearanceRevision;
      const bridge = desktopBridge();
      const initial = bridge?.initialTheme;
      desktopThemeAdopted = initial === 'light' || initial === 'dark' || initial === 'system';
      const theme = desktopThemeAdopted ? initial as Theme : readStored() ?? 'light';
      if (desktopThemeAdopted) {
        try { localStorage.setItem(STORAGE_KEY, theme); } catch { /* The synchronous shell snapshot still applies. */ }
      }
      const next = resolve(theme);
      set({ theme, resolved: next });
      apply(next);
      watchSystem(theme === 'system');
      if (bridge) {
        try {
          void bridge.getStatus().then(status => {
            if (revision !== appearanceRevision) return;
            const saved = status.theme;
            if (saved === 'light' || saved === 'dark' || saved === 'system') {
              desktopThemeAdopted = true;
              updateDesktopAppearanceHint(saved);
              try { localStorage.setItem(STORAGE_KEY, saved); } catch { /* Session preference still applies. */ }
              commit(saved, false);
              watchSystem(saved === 'system');
            } else {
              const stored = readStored();
              if (stored) void bridge.setTheme?.(stored).catch(() => {});
            }
          }).catch(() => {});
        } catch { /* Web behavior remains available if the shell is disconnected. */ }
      }
      return theme;
    },

    setTheme: (theme) => {
      appearanceRevision++;
      commit(theme, true);
      watchSystem(theme === 'system');
    },

    /**
     * 服务端的 `defaultTheme` 此前是一个死字段：`services/config.ts` 声明了它，
     * 生产代码一处都没读（F01 记为缺口 G3）。它现在只在作者没存过偏好时预置一次，
     * 并且**不写存储** —— 预置不是一条替作者做的决定。
     */
    applyServerDefault: (defaultTheme) => {
      if (desktopThemeAdopted || readStored() !== null) return;
      commit(fromServerDefault(defaultTheme), false);
    },
  };
});
