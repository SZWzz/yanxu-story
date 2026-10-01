import { act, render } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { useDocumentsStore } from '../state/documents';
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
  resolve,
  onOpen,
  onMissing,
}: {
  resolve: (path: string) => { documentId: string; path: string } | null;
  onOpen: (entry: { documentId: string; path: string }, request: OpenPathRequest) => void;
  onMissing: (path: string) => void;
}) {
  useOpenPathRequest({ projectId: 'alpha', resolve, onOpen, onMissing });
  return null;
}

beforeEach(() => {
  vi.clearAllMocks();
  useDocumentsStore.getState().reset();
  useTreeStore.setState({ projectId: null, tree: null, status: 'idle', selectedPath: null });
});

describe('open-path request', () => {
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
