import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { EditorView } from '@codemirror/view';
import { ProjectShell } from './ProjectShell';
import { useLayoutStore } from '../state/layout';
import { useDocumentsStore } from '../state/documents';
import { useAgentStore } from '../state/agent';
import type { AppConfig } from '../services/config';

// The shell owns the Agent connection (T14). Without this the layout cases below
// would race real fetch attempts and reconnect timers.
vi.mock('../services/agent', async () => ({
  ...(await vi.importActual<typeof import('../services/agent')>('../services/agent')),
  fetchSessionPage: vi.fn(async () => ({ kind: 'ok', sessions: [], nextCursor: null, hasMore: false })),
  fetchTimeline: vi.fn(async () => ({
    kind: 'ok',
    timeline: { session: { id: 's1' }, turns: [], events: [], last_sequence: 0, has_more: false },
  })),
  fetchAgentTasks: vi.fn(async () => ({
    kind: 'ok',
    tasks: [
      { task_id: 'long-1', project_id: 'alpha', title: '追踪线索', status: 'planned', control_version: 1, items: [], sessions: [], created_at: '', updated_at: '' },
      { task_id: 'long-2', project_id: 'alpha', title: '核对人物关系', status: 'planned', control_version: 1, items: [], sessions: [], created_at: '', updated_at: '' },
    ],
  })),
  fetchAgentTaskSummaries: vi.fn(async () => ({ kind: 'ok', summaries: [] })),
  fetchAgentTaskDecisions: vi.fn(async () => ({ kind: 'ok', decisions: [] })),
  streamAgentEvents: vi.fn(() => new Promise<void>(() => {})),
}));

const config: AppConfig = {
  name: 'StoryIDE',
  version: '0.4.0',
  searchEnabled: true,
  demoMode: false,
  alreadyDonated: false,
  autosaveDelayMs: 1000,
  defaultTheme: 'storyide-dark',
  uploadMaxNoteMb: 10,
  sharePublicOrigin: '',
  story: { projectId: 'alpha', proposalsRequireReview: true, schemaVersion: 1 },
  authentication: { enabled: false },
};

/** The CodeMirror view behind the dock, reached through the public DOM lookup. */
function mountedEditor() {
  const host = screen.getByLabelText('文档正文').closest<HTMLElement>('.cm-editor');
  const view = host && EditorView.findFromDOM(host);
  if (!view) throw new Error('no CodeMirror view is mounted');
  return view;
}

function renderShell(overrides: Partial<Parameters<typeof ProjectShell>[0]> = {}) {
  render(
    <ProjectShell
      config={config}
      projectId="alpha"
      tasks={[]}
      selectedTaskId={null}
      searchValue=""
      onSearchChange={vi.fn()}
      onSelectTask={vi.fn()}
      onNewTask={vi.fn()}
      {...overrides}
    />,
  );
}

beforeEach(() => {
  localStorage.clear();
  useLayoutStore.getState().reset();
  useDocumentsStore.getState().reset();
  useAgentStore.getState().reset();
  useLayoutStore.getState().setProject('alpha');
  useLayoutStore.getState().setViewport(1600, 1000);
});

describe('ProjectShell', () => {
  it('starts with the document dock collapsed', () => {
    renderShell();
    expect(screen.queryByRole('region', { name: '文稿工作区' })).toBeNull();
    expect(useLayoutStore.getState().dockOpen).toBe(false);
  });

  it('opens the dock from the conversation header', () => {
    renderShell();
    fireEvent.click(screen.getByRole('button', { name: '打开文稿' }));
    expect(screen.getByRole('region', { name: '文稿工作区' })).toBeTruthy();
  });

  it('keeps the draft when the dock collapses and reopens (collapse is not close)', () => {
    useDocumentsStore.getState().openDocument({
      documentId: 'd1',
      path: '章节/第一章.md',
      content: '原文',
      fingerprint: 'f1',
    });
    renderShell();

    fireEvent.click(screen.getByRole('button', { name: '打开文稿' }));
    const view = mountedEditor();
    view.dispatch({ changes: { from: 0, to: view.state.doc.length, insert: '写到一半的正文' } });

    fireEvent.click(screen.getByRole('button', { name: '收起文稿工作区' }));
    expect(screen.queryByRole('region', { name: '文稿工作区' })).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: '打开文稿' }));
    expect(mountedEditor().state.doc.toString()).toBe('写到一半的正文');
    expect(useDocumentsStore.getDraft('d1')?.dirty).toBe(true);
  });

  it('resizes the dock from the keyboard on the separator', () => {
    useLayoutStore.getState().openDock();
    useLayoutStore.getState().setDockWidth(700);
    renderShell();

    const separator = screen.getByRole('separator', { name: '调整文稿工作区宽度' });
    expect(separator.getAttribute('tabindex')).toBe('0');
    expect(separator.getAttribute('aria-valuenow')).toBe('700');

    fireEvent.keyDown(separator, { key: 'ArrowLeft' });
    expect(useLayoutStore.getState().dockWidthPx).toBe(740);
    fireEvent.keyDown(separator, { key: 'ArrowRight' });
    expect(useLayoutStore.getState().dockWidthPx).toBe(700);
    fireEvent.keyDown(separator, { key: 'End' });
    // The widest dock is what the panes have left after the rail and the conversation
    // minimum — not the window minus the conversation.
    expect(useLayoutStore.getState().dockWidthPx).toBe(1600 - 240 - 24 - 360);
  });

  it('maximizes and returns without losing the chosen width', () => {
    useLayoutStore.getState().openDock();
    useLayoutStore.getState().setDockWidth(700);
    renderShell();

    fireEvent.click(screen.getByRole('button', { name: '放大' }));
    expect(useLayoutStore.getState().mode).toBe('maximized');
    expect(screen.getByRole('button', { name: '返回任务' })).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '返回任务' }));
    expect(useLayoutStore.getState().mode).toBe('split');
    expect(useLayoutStore.getState().dockWidthPx).toBe(700);
  });

  it('switches to a single pane instead of squeezing four columns', () => {
    useLayoutStore.getState().openDock();
    useLayoutStore.getState().setViewport(700, 900);
    renderShell();

    expect(useLayoutStore.getState().mode).toBe('single-pane');
    const switcher = screen.getByRole('navigation', { name: '工作面切换' });
    expect(switcher).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '任务' }));
    expect(useLayoutStore.getState().pane).toBe('task');
    expect(screen.queryByRole('region', { name: '文稿工作区' })).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: '文稿' }));
    expect(screen.getByRole('region', { name: '文稿工作区' })).toBeTruthy();
  });

  it('does not steal focus or auto-open when agent activity arrives', async () => {
    renderShell({
      tasks: [{ id: 's1', title: '续写第八章', updatedAtLabel: '2026-09-20 11:00' }],
      selectedTaskId: 's1',
    });
    const composer = await screen.findByLabelText('创作要求');
    act(() => composer.focus());
    expect(document.activeElement).toBe(composer);

    act(() => {
      useAgentStore.getState().ingestEvent('s1', {
        sequence: 1,
        type: 'assistant_message_delta',
        turn_id: 't1',
        // 真契约的键（后端发 text_delta）：这条用例本来就是「文本要真的在屏幕上」，
        // 键写错时它替界面的 bug 作保。
        payload: { text_delta: '我读到第三章有一个伏笔没有回收。' },
      });
    });

    // §3.2: the arriving text is on screen, and it moved neither the caret nor the
    // layout. Asserting the render too keeps this from passing on an empty timeline.
    expect(screen.getByText(/伏笔没有回收/)).toBeTruthy();
    expect(document.activeElement).toBe(composer);
    expect(useLayoutStore.getState().dockOpen).toBe(false);
  });

  it('keeps the unsent composer text while switching the active multi-target task', async () => {
    renderShell({
      tasks: [{ id: 's1', title: '继续写作', updatedAtLabel: '刚刚' }],
      selectedTaskId: 's1',
    });

    const composer = await screen.findByLabelText('创作要求');
    fireEvent.change(composer, { target: { value: '还没提交的段落线索' } });
    fireEvent.click(screen.getByRole('button', { name: '多目标任务' }));
    const selector = await screen.findByRole('combobox', { name: '选择多目标任务' });
    await waitFor(() => expect(selector.querySelectorAll('option')).toHaveLength(2));
    fireEvent.change(selector, { target: { value: 'long-2' } });

    expect((composer as HTMLTextAreaElement).value).toBe('还没提交的段落线索');
    expect(useAgentStore.getState().drafts.s1).toBe('还没提交的段落线索');
  });

  it('shows exactly one face in single-pane mode', () => {
    useLayoutStore.getState().openDock();
    useLayoutStore.getState().setViewport(700, 900);
    renderShell();

    expect(useLayoutStore.getState().mode).toBe('single-pane');
    // Rendering both let the dock's fixed width push the conversation off screen.
    const dockVisible = Boolean(screen.queryByRole('region', { name: '文稿工作区' }));
    const taskVisible = Boolean(screen.queryByRole('region', { name: '当前任务对话' }));
    expect(dockVisible && taskVisible).toBe(false);
    expect(dockVisible || taskVisible).toBe(true);
  });

  it('shows both faces side by side when there is room to split', () => {
    useLayoutStore.getState().openDock();
    renderShell();

    expect(useLayoutStore.getState().mode).toBe('split');
    expect(screen.getByRole('region', { name: '文稿工作区' })).toBeTruthy();
    expect(screen.getByRole('region', { name: '当前任务对话' })).toBeTruthy();
    expect(screen.getByRole('separator', { name: '调整文稿工作区宽度' })).toBeTruthy();
  });

  it('shows only the dock when maximized', () => {
    useLayoutStore.getState().openDock();
    useLayoutStore.getState().toggleDockMaximized();
    renderShell();

    expect(useLayoutStore.getState().mode).toBe('maximized');
    expect(screen.getByRole('region', { name: '文稿工作区' })).toBeTruthy();
    expect(screen.queryByRole('region', { name: '当前任务对话' })).toBeNull();
    expect(screen.queryByRole('separator')).toBeNull();
  });

  it('lets the conversation shrink instead of forcing the page wider', () => {
    // §3.2 的 360px 对话下限由 store 保证：split 时 `clampDockWidth` 把文稿最宽压到「余量 − 360」
    // （state/layout.test.ts 里那条 dock 判据守着）。section 上再挂一道硬 `min-w-[360px]` 是第二份真相，
    // 而单面模式下窗口可能只有 390px —— 那道硬下限正是 F01 量到的 6px 页面级横溢的来源。
    useLayoutStore.getState().openDock();
    useLayoutStore.getState().setDockWidth(1240);
    renderShell();
    const workspace = screen.getByRole('region', { name: '当前任务对话' });
    expect(workspace.className).toContain('min-w-0');
    expect(workspace.className).not.toContain('min-w-[360px]');
  });
});

describe('F06 第 1 片：弹层要像弹层，抽屉选中后要let作者看正文', () => {
  const aTask = [{ id: 's1', title: '续写第八章', updatedAtLabel: '刚刚' }];

  it('设置弹层是 aria-modal，打开时焦点进去、Esc 关掉并回到打开它的控件', () => {
    renderShell({ tasks: aTask });
    const opener = screen.getByRole('button', { name: '设置' });
    opener.focus();
    fireEvent.click(opener);

    const dialog = screen.getByRole('dialog', { name: '模型与连接设置' });
    expect(dialog.getAttribute('aria-modal')).toBe('true');
    // 焦点进去了才算"作者知道弹层出现了"；读屏用户靠这一条知道该往哪儿听。
    expect(dialog.contains(document.activeElement)).toBe(true);

    fireEvent.keyDown(window, { key: 'Escape' });
    expect(screen.queryByRole('dialog', { name: '模型与连接设置' })).toBeNull();
    // 关掉之后焦点回到原处，而不是掉回 body —— 否则键盘作者要从头 Tab 一遍。
    expect(document.activeElement).toBe(opener);
  });

  it('点遮罩关掉，点面板里面不误关', () => {
    renderShell({ tasks: aTask });
    fireEvent.click(screen.getByRole('button', { name: '设置' }));
    const dialog = screen.getByRole('dialog', { name: '模型与连接设置' });

    fireEvent.click(dialog);
    expect(screen.getByRole('dialog', { name: '模型与连接设置' })).toBeTruthy();

    fireEvent.click(screen.getByTestId('settings-backdrop'));
    expect(screen.queryByRole('dialog', { name: '模型与连接设置' })).toBeNull();
  });

  it('抽屉里选中一格之后抽屉收起，正文不被自己的列表盖住', () => {
    // F02 第 3 片把这条推给 F06，量具当时就记着："选中之后抽屉仍然盖在正文上"。
    // 窄屏上作者点任务是为了看这一格的回答，列表还压在回答上等于白点。
    act(() => {
      useLayoutStore.getState().hydrate();
      useLayoutStore.getState().setViewport(390, 844);
      useLayoutStore.getState().setSidebarCollapsed(true);
    });
    const onSelectTask = vi.fn();
    renderShell({ tasks: aTask, onSelectTask });

    fireEvent.click(screen.getByRole('button', { name: '展开任务侧栏' }));
    expect(useLayoutStore.getState().sidebarIsDrawer).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: /续写第八章/ }));

    expect(onSelectTask).toHaveBeenCalledWith('s1');
    expect(useLayoutStore.getState().sidebarCollapsed).toBe(true);
  });

  it('宽屏（侧栏是常驻栏）选任务不该把侧栏收起来', () => {
    // 对照：这条不许被上一刀顺手做坏 —— 常驻栏收起是作者自己的决定，不是选任务的副作用。
    act(() => {
      useLayoutStore.getState().hydrate();
      useLayoutStore.getState().setViewport(1440, 900);
      useLayoutStore.getState().setSidebarCollapsed(false);
    });
    const onSelectTask = vi.fn();
    renderShell({ tasks: aTask, onSelectTask });
    fireEvent.click(screen.getByRole('button', { name: /续写第八章/ }));
    expect(onSelectTask).toHaveBeenCalledWith('s1');
    expect(useLayoutStore.getState().sidebarCollapsed).toBe(false);
  });
});
