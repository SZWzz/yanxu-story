import { describe, it, expect } from 'vitest';
import { dockStorageKey, forgetTabs, readDockMemory, syncTabs, writeDockMemory, type TabHistory } from './dockMemory';

describe('右栏标签地址与导航', () => {
  it('removes the empty document landing page from history once it points at the active file', () => {
    const empty: TabHistory = { ...readDockMemory(undefined), trail: [], live: [], cursor: -1 };
    const home = syncTabs(empty, ['start'], 'start');
    const tree = syncTabs(home, ['start', 'documents'], 'documents');
    const file = syncTabs(tree, ['start', 'documents', 'file:初.md'], 'file:初.md');
    expect(file.trail).toEqual(['start', 'file:初.md']);
    const returned = syncTabs(syncTabs(file, [...file.live,'context'], 'context'), [...file.live,'context'], 'file:初.md');
    const closed = forgetTabs(returned, ['context']);
    expect(closed.trail).toEqual(file.trail);
    expect(closed.cursor).toBe(1);
  });

  it('ignores corrupted state and filters unsafe paths, plugins and live session addresses', () => {
    const key = dockStorageKey('local', 'p');
    localStorage.setItem(key, 'oops');
    expect(readDockMemory(key).open).toEqual([]);
    const open = ['draft', 'child', 'plugin:x:y', 'file:../另一作品.md', 'file:/正文.md', 'file:.storyide/配置.md', 'file:章节/初.md', 'context'] as const;
    writeDockMemory(key, { open: [...open], pinned: ['child', 'context'], active: 'draft', closed: ['context'], recent: [...open] });
    expect(readDockMemory(key)).toEqual({ open: ['file:章节/初.md','context'], pinned: ['context'], active: null, closed: [], recent: ['file:章节/初.md','context'] });
    localStorage.removeItem(key);
  });
});
