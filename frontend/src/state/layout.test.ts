import { beforeEach, describe, expect, it } from 'vitest';
import { useLayoutStore } from '../state/layout';
import { LAYOUT, mainWidth } from '../domain/layout';

const KEY = 'storyide.layout.v1';

beforeEach(() => {
  localStorage.clear();
  useLayoutStore.getState().reset();
});

describe('layout store', () => {
  it('starts a project with the document dock collapsed', () => {
    useLayoutStore.getState().setProject('alpha');
    const state = useLayoutStore.getState();
    expect(state.dockOpen).toBe(false);
    expect(state.dockMaximized).toBe(false);
  });

  it('keeps the task rail open until it is actually measured, and reopens it with room', () => {
    // Boot: the shell has not measured itself yet.
    useLayoutStore.getState().setProject('alpha');
    expect(useLayoutStore.getState().sidebarCollapsed).toBe(false);

    useLayoutStore.getState().setViewport(LAYOUT.narrowBreakpointPx - 1, 900);
    expect(useLayoutStore.getState().sidebarCollapsed).toBe(true);

    // An auto-collapse is a response to the window, so a wider window has to undo it.
    useLayoutStore.getState().setViewport(1600, 900);
    expect(useLayoutStore.getState().sidebarCollapsed).toBe(false);

    // A deliberate collapse is the author's, and survives the same widening.
    useLayoutStore.getState().setViewport(LAYOUT.narrowBreakpointPx - 1, 900);
    useLayoutStore.getState().setSidebarCollapsed(true);
    useLayoutStore.getState().setViewport(1600, 900);
    expect(useLayoutStore.getState().sidebarCollapsed).toBe(true);
  });

  it('keeps layout per project instead of sharing one global preference', () => {
    useLayoutStore.getState().setProject('alpha');
    useLayoutStore.getState().openDock();
    useLayoutStore.getState().setDockWidth(900);

    useLayoutStore.getState().setProject('beta');
    expect(useLayoutStore.getState().dockOpen).toBe(false);
    expect(useLayoutStore.getState().dockWidthPx).not.toBe(900);

    useLayoutStore.getState().setProject('alpha');
    expect(useLayoutStore.getState().dockOpen).toBe(true);
    expect(useLayoutStore.getState().dockWidthPx).toBe(900);
  });

  it('clamps a dragged dock so the conversation keeps its minimum', () => {
    useLayoutStore.getState().setProject('alpha');
    useLayoutStore.getState().openDock();
    useLayoutStore.getState().setViewport(1400, 1000);
    useLayoutStore.getState().setDockWidth(9999);
    // The panes divide what is left of the 240px rail, not the whole window.
    expect(useLayoutStore.getState().dockWidthPx).toBe(mainWidth(1400, false) - LAYOUT.conversationMinPx);
  });

  it('steps the dock width from the keyboard', () => {
    useLayoutStore.getState().setProject('alpha');
    useLayoutStore.getState().openDock();
    useLayoutStore.getState().setViewport(1600, 1000);
    useLayoutStore.getState().setDockWidth(700);
    useLayoutStore.getState().resizeDockBy(40);
    expect(useLayoutStore.getState().dockWidthPx).toBe(740);
    useLayoutStore.getState().resizeDockBy(-40);
    expect(useLayoutStore.getState().dockWidthPx).toBe(700);
  });

  it('maximizes and returns without losing the previous width', () => {
    const store = useLayoutStore.getState();
    store.setProject('alpha');
    store.openDock();
    store.setViewport(1600, 1000);
    store.setDockWidth(700);

    store.toggleDockMaximized();
    expect(useLayoutStore.getState().dockMaximized).toBe(true);

    useLayoutStore.getState().toggleDockMaximized();
    expect(useLayoutStore.getState().dockMaximized).toBe(false);
    expect(useLayoutStore.getState().dockWidthPx).toBe(700);
  });

  it('switches to a single pane when there is no room to split', () => {
    const store = useLayoutStore.getState();
    store.setProject('narrow');
    store.openDock();
    store.setViewport(700, 900);
    expect(useLayoutStore.getState().mode).toBe('single-pane');

    useLayoutStore.getState().showTaskPane();
    expect(useLayoutStore.getState().pane).toBe('task');
    useLayoutStore.getState().showDocumentPane();
    expect(useLayoutStore.getState().pane).toBe('document');
  });

  it('keeps a width chosen before the window was measured', () => {
    const store = useLayoutStore.getState();
    store.setProject('alpha');
    store.openDock();
    // No setViewport yet: clamping against an unknown width would discard this.
    store.setDockWidth(900);
    expect(useLayoutStore.getState().dockWidthPx).toBe(900);

    useLayoutStore.getState().setViewport(1600, 1000);
    expect(useLayoutStore.getState().dockWidthPx).toBe(900);

    // A later resize into a too-narrow window does clamp, and keeps the dock usable.
    useLayoutStore.getState().setViewport(1000, 1000);
    // 1000 is below the breakpoint, so the rail has folded to 36px first.
    expect(useLayoutStore.getState().dockWidthPx).toBe(
      mainWidth(1000, true) - LAYOUT.conversationMinPx,
    );
  });

  it('persists preferences so a reload restores the same project layout', () => {
    const store = useLayoutStore.getState();
    store.setProject('alpha');
    store.openDock();
    store.setViewport(1600, 1000);
    store.setDockWidth(820);
    expect(localStorage.getItem(KEY)).toContain('alpha');

    useLayoutStore.getState().reset();
    useLayoutStore.getState().hydrate();
    useLayoutStore.getState().setProject('alpha');
    expect(useLayoutStore.getState().dockWidthPx).toBe(820);
    expect(useLayoutStore.getState().dockOpen).toBe(true);
  });

  it('survives corrupt stored preferences instead of throwing on boot', () => {
    localStorage.setItem(KEY, '{not json');
    expect(() => useLayoutStore.getState().hydrate()).not.toThrow();
    useLayoutStore.getState().setProject('alpha');
    expect(useLayoutStore.getState().dockOpen).toBe(false);
  });
});
