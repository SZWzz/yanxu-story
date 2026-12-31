import { StrictMode } from 'react';
import { act, render } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { useDocumentsStore } from '../state/documents';
import { useLayoutStore } from '../state/layout';
import { useTreeStore } from '../state/tree';
import { useOpenPathRequest } from './useOpenRequest';
import type { OpenPathRequest } from '../state/documents';

/**
 * T18 第 2 步下半：别的栏位（故事面）说"打开这一份文档"时，打开动作仍然只有一个所有者。
 *
 * 守的三件事：一次请求只开一次并立刻消费掉；列表是旧的就先刷一次列表再试（服务端刚建档时
 * 树里确实还没有它）；实在找不到要报告，而不是变成一次没有反应的点击。
 */

function Harness({
  projectId = 'alpha',
  resolve,
  onOpen,
  onMissing,
}: {
  projectId?: string;
  resolve: (path: string) => { documentId: string; path: string } | null;
  onOpen: (entry: { documentId: string; path: string }, request: OpenPathRequest) => void;
  onMissing: (path: string) => void;
}) {
  useOpenPathRequest({ projectId, resolve, onOpen, onMissing });
  return null;
}

beforeEach(() => {
  vi.restoreAllMocks();
  vi.clearAllMocks();
  useDocumentsStore.getState().reset();
  useLayoutStore.getState().reset();
  useTreeStore.setState({ projectId: null, tree: null, status: 'idle', selectedPath: null });
});

describe('open-path request', () => {
  it('forwards the source project and target exactly once when a lazy dock mounts under StrictMode', async () => {
    const onOpen = vi.fn();
    useDocumentsStore.getState().requestOpenPath('同名.md', { line: 8 }, 'alpha');
    await act(async () => {
      render(<StrictMode>
        <Harness resolve={path => ({ path, documentId: 'alpha-id' })} onOpen={onOpen} onMissing={vi.fn()} />
      </StrictMode>);
    });
    expect(onOpen).toHaveBeenCalledOnce();
    expect(onOpen).toHaveBeenCalledWith({ path: '同名.md', documentId: 'alpha-id' },
      { path: '同名.md', token: 1, line: 8, projectId: 'alpha' });
    expect(useDocumentsStore.getState().openRequest).toBeNull();
  });

  it('drops a queued path from a previous project before consulting the new project tree', async () => {
    const onOpen = vi.fn();
    const resolve = vi.fn((path: string) => ({ path, documentId: 'beta-id' }));
    const onMissing = vi.fn();
    useDocumentsStore.getState().requestOpenPath('同名.md', undefined, 'alpha');
    await act(async () => {
      render(<Harness projectId="beta" resolve={resolve} onOpen={onOpen} onMissing={onMissing} />);
    });
    expect(resolve).not.toHaveBeenCalled();
    expect(onOpen).not.toHaveBeenCalled();
    expect(onMissing).not.toHaveBeenCalled();
    expect(useDocumentsStore.getState().openRequest).toBeNull();
  });

  it('binds legacy requests to the active project at click time, before lazy loading a dock', async () => {
    useLayoutStore.getState().setProject('alpha');
    useDocumentsStore.getState().requestOpenPath('同名.md', { start: 1, end: 2, quote: '甲' });
    useLayoutStore.getState().setProject('beta');
    const onOpen = vi.fn();
    await act(async () => {
      render(<Harness projectId="beta" resolve={path => ({ path, documentId: 'beta-id' })} onOpen={onOpen} onMissing={vi.fn()} />);
    });
    expect(onOpen).not.toHaveBeenCalled();
    expect(useDocumentsStore.getState().openRequest).toBeNull();
  });

  it('opens the latest requested tab once the active read finishes', async () => {
    let finish!: () => void;
    const firstRead = new Promise<void>(resolve => { finish = resolve; });
    const onOpen = vi.fn().mockReturnValueOnce(firstRead);
    render(<Harness resolve={path => ({ path, documentId: path })} onOpen={onOpen} onMissing={vi.fn()} />);
    for (const path of ['一.md', '二.md', '三.md']) {
      await act(async () => { useDocumentsStore.getState().requestOpenPath(path, undefined, 'alpha'); });
    }
    expect(onOpen).toHaveBeenCalledOnce();
    await act(async () => finish());
    expect(onOpen.mock.calls.map(([entry]) => entry.path)).toEqual(['一.md', '三.md']);
    expect(useDocumentsStore.getState().openRequest).toBeNull();
  });

  it('ignores a late listing after a project switch and lets the new project open normally', async () => {
    let finish!: () => void;
    vi.spyOn(useTreeStore.getState(), 'load').mockReturnValue(new Promise(resolve => { finish = resolve; }));
    const onOpen = vi.fn();
    const onMissing = vi.fn();
    const { rerender } = render(<Harness resolve={() => null} onOpen={onOpen} onMissing={onMissing} />);
    await act(async () => { useDocumentsStore.getState().requestOpenPath('同名.md', undefined, 'alpha'); });
    rerender(<Harness projectId="beta" resolve={path => ({ path, documentId: 'beta-id' })} onOpen={onOpen} onMissing={onMissing} />);
    await act(async () => { useDocumentsStore.getState().requestOpenPath('同名.md', undefined, 'beta'); });
    await act(async () => finish());
    expect(onOpen).toHaveBeenCalledOnce();
    expect(onOpen.mock.calls[0][0].documentId).toBe('beta-id');
    expect(onMissing).not.toHaveBeenCalled();
  });

  it('refreshes a foreign listing before resolving a same-name path from the current project', async () => {
    useTreeStore.setState({ projectId: 'beta', status: 'ready' });
    const load = vi.spyOn(useTreeStore.getState(), 'load').mockImplementation(async projectId => {
      useTreeStore.setState({ projectId, status: 'ready' });
    });
    const onOpen = vi.fn();
    render(<Harness resolve={path => ({ path, documentId: useTreeStore.getState().projectId + '-id' })}
      onOpen={onOpen} onMissing={vi.fn()} />);
    await act(async () => { useDocumentsStore.getState().requestOpenPath('同名.md', undefined, 'alpha'); });
    expect(load).toHaveBeenCalledWith('alpha');
    expect(onOpen.mock.calls[0][0].documentId).toBe('alpha-id');
  });

  it('opens once and consumes the request', async () => {
    const onOpen = vi.fn();
    const onMissing = vi.fn();
    render(
      <Harness
        resolve={(path) => (path === '人物.md' ? { documentId: 'doc-1', path } : null)}
        onOpen={onOpen}
        onMissing={onMissing}
      />,
    );

    await act(async () => {
      useDocumentsStore.getState().requestOpenPath('人物.md');
    });

    expect(onOpen).toHaveBeenCalledTimes(1);
    expect(onOpen).toHaveBeenCalledWith(
      { documentId: 'doc-1', path: '人物.md' },
      { path: '人物.md', token: 1 },
    );
    expect(useDocumentsStore.getState().openRequest).toBeNull();
  });

  it('forwards the quote and request token to the existing document owner', async () => {
    const onOpen = vi.fn();
    render(
      <Harness
        resolve={(path) => ({ documentId: 'doc-1', path })}
        onOpen={onOpen}
        onMissing={vi.fn()}
      />,
    );
    const selection = { start: 3, end: 8, quote: '密信内容' };

    await act(async () => {
      useDocumentsStore.getState().requestOpenPath('章节/第一章.md', selection);
    });

    expect(onOpen).toHaveBeenCalledWith(
      { documentId: 'doc-1', path: '章节/第一章.md' },
      { path: '章节/第一章.md', token: 1, selection },
    );
  });

  it('refreshes a stale listing once and retries before giving up', async () => {
    const load = vi.spyOn(useTreeStore.getState(), 'load').mockResolvedValue(undefined);
    let seen = 0;
    const onOpen = vi.fn();
    const onMissing = vi.fn();
    render(
      <Harness
        resolve={(path) => {
          seen += 1;
          return seen > 1 ? { documentId: 'doc-9', path } : null;
        }}
        onOpen={onOpen}
        onMissing={onMissing}
      />,
    );

    await act(async () => {
      useDocumentsStore.getState().requestOpenPath('人物.md');
    });

    expect(load).toHaveBeenCalledTimes(1);
    expect(onOpen).toHaveBeenCalledWith(
      { documentId: 'doc-9', path: '人物.md' },
      { path: '人物.md', token: 1 },
    );
    expect(onMissing).not.toHaveBeenCalled();
  });

  it('reports a path that really is not in the project instead of dying quietly', async () => {
    vi.spyOn(useTreeStore.getState(), 'load').mockResolvedValue(undefined);
    const onOpen = vi.fn();
    const onMissing = vi.fn();
    render(<Harness resolve={() => null} onOpen={onOpen} onMissing={onMissing} />);

    await act(async () => {
      useDocumentsStore.getState().requestOpenPath('不存在.md');
    });

    expect(onOpen).not.toHaveBeenCalled();
    expect(onMissing).toHaveBeenCalledWith('不存在.md');
    // 报告过一次就不再重试：否则一次找不到的请求会变成刷新列表的循环。
    expect(useDocumentsStore.getState().openRequest).toBeNull();
  });
});
