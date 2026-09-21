import { create } from 'zustand';

/**
 * Theme choice (T18 第 4 步).
 *
 * `design/globals.css` carries two token sets: `:root` is light and `.dark` is dark, and
 * the class is what selects between them. Until now nothing ever applied `.dark`, so only
 * one of the two shipped palettes was reachable — this store is the missing switch, and it
 * is deliberately its own preference rather than a new field in the layout record (that
 * record's persisted shape is one of the items still waiting on the author's list of the
 * 18 legacy preferences).
 */

export type Theme = 'light' | 'dark';

const STORAGE_KEY = 'storyide.theme.v1';

function apply(theme: Theme) {
  document.documentElement.classList.toggle('dark', theme === 'dark');
  document.documentElement.dataset.theme = theme === 'dark' ? 'storyide-dark' : 'storyide-light';
}

function readStored(): Theme {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    return raw === 'dark' || raw === 'light' ? raw : 'light';
  } catch {
    // A blocked storage must not stop the app from painting.
    return 'light';
  }
}

interface ThemeState {
  theme: Theme;
  hydrate: () => Theme;
  setTheme: (theme: Theme) => void;
}

export const useThemeStore = create<ThemeState>()((set) => ({
  theme: 'light',

  hydrate: () => {
    const theme = readStored();
    set({ theme });
    apply(theme);
    return theme;
  },

  setTheme: (theme) => {
    try {
      localStorage.setItem(STORAGE_KEY, theme);
    } catch {
      /* storage blocked: the choice still applies for this session */
    }
    set({ theme });
    apply(theme);
  },
}));
