import type { DockSection } from './DockedSectionPanel';

export const restorableSections = ['context', 'story', 'graph', 'blueprint', 'plot', 'delivery', 'agents', 'stage', 'version'] as const;
export type TabKey = 'start' | 'documents' | `file:${string}` | DockSection;
export const fileKey = (path: string): TabKey => `file:${path}`;
export const isFile = (key: TabKey): key is `file:${string}` => key.startsWith('file:');
export const canRemember = (key: unknown): key is TabKey => {
  if (typeof key !== 'string') return false;
  if (key === 'start' || key === 'documents' || restorableSections.some(section => key === section)) return true;
  if (!key.startsWith('file:') || key.length > 1024) return false;
  const path = key.slice(5);
  return /\.md$/i.test(path) && !/[\\\x00-\x1f]/.test(path) && path.split('/').every(part => part && !part.startsWith('.'));
};

export interface DockMemory {
  open: TabKey[];
  pinned: TabKey[];
  recent: TabKey[];
  closed: TabKey[];
  active: TabKey | null;
}

export function dockStorageKey(root: string, project: string) {
  return `storyide.dock.v1:${JSON.stringify([root, project])}`;
}

// Keep addresses only. Never serialize editor contents, assistant results, plugin or session tabs.
function safeMemory(value: Partial<DockMemory>): DockMemory {
  const keys = (input: unknown, limit = 48) =>
    Array.isArray(input) ? [...new Set(input.filter(canRemember))].slice(0, limit) : [];
  const open = keys(value.open);
  return {
    open,
    pinned: keys(value.pinned).filter(key => open.includes(key)),
    recent: keys(value.recent, 10),
    closed: keys(value.closed, 12).filter(key => !open.includes(key)),
    active: value.active && open.includes(value.active) ? value.active : null,
  };
}

export function readDockMemory(storage: string | undefined): DockMemory {
  try {
    if (storage) return safeMemory(JSON.parse(localStorage.getItem(storage) ?? '{}'));
  } catch { /* Ignore a damaged or inaccessible preference. */ }
  return safeMemory({});
}

export function writeDockMemory(storage: string | undefined, value: DockMemory) {
  try {
    if (storage) localStorage.setItem(storage, JSON.stringify(safeMemory(value)));
  } catch { /* Keep navigation available in memory if storage is blocked. */ }
}

export interface TabHistory extends DockMemory {
  live: TabKey[];
  trail: TabKey[];
  cursor: number;
}

function pruneHistory(state: TabHistory, keep: (key: TabKey) => boolean) {
  const trail: TabKey[] = [];
  let cursor = -1;
  state.trail.forEach((key, i) => {
    if (keep(key) && trail.at(-1) !== key) trail.push(key);
    if (i === state.cursor) cursor = trail.length - 1;
  });
  return { trail, cursor };
}

export function forgetTabs(state: TabHistory, removed: TabKey[]): TabHistory {
  if (!removed.length) return state;
  const keep = (key: TabKey) => !removed.includes(key);
  return {
    ...state,
    open: state.open.filter(keep),
    pinned: state.pinned.filter(keep),
    closed: [...removed.filter(canRemember).reverse(), ...state.closed.filter(keep)].slice(0, 12),
    ...pruneHistory(state, keep),
  };
}

/** Live tabs own their lifetime. Restored tabs load on demand through the normal project reader. */
export function syncTabs(previous: TabHistory, live: TabKey[], active: TabKey | null): TabHistory {
  let state = forgetTabs(previous, previous.live.filter(key => !live.includes(key)));
  // 文稿页在文件打开后就指向该文件，后退时跳过重复的落点。
  if (active && isFile(active) && state.trail.includes('documents')) {
    state = { ...state, ...pruneHistory(state, key => key !== 'documents') };
  }
  const open = [...new Set([...state.open, ...live])];
  const trail = active && state.trail[state.cursor] !== active
    ? [...state.trail.slice(0, state.cursor + 1), active].slice(-64)
    : state.trail;
  const recent = active && active !== 'start' && active !== 'documents' && canRemember(active)
    ? [active, ...state.recent.filter(key => key !== active)].slice(0, 10)
    : state.recent;
  return {
    ...state, open, live, active, trail, recent, closed: state.closed.filter(key => !open.includes(key)),
    cursor: trail === state.trail ? state.cursor : trail.length - 1,
  };
}

export function moveTab(state: TabHistory, source: TabKey, target: TabKey): TabHistory {
  if (source === target || state.pinned.includes(source) !== state.pinned.includes(target)) return state;
  const open = state.open.slice();
  const from = open.indexOf(source);
  const to = open.indexOf(target);
  if (from < 0 || to < 0) return state;
  open.splice(from, 1);
  open.splice(to, 0, source);
  return { ...state, open };
}
