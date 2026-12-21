import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';

import { ErrorBoundary } from './ErrorBoundary';

function Boom({ message = '渲染炸了' }: { message?: string }): never {
  throw new Error(message);
}

describe('ErrorBoundary', () => {
  it('子树抛错时画可读说明与出口，而不是白屏', () => {
    const onReturn = vi.fn();
    // React 会把错误打到 console.error；这条用例故意制造错误，静音它。
    const spy = vi.spyOn(console, 'error').mockImplementation(() => {});
    try {
      render(
        <ErrorBoundary area="文稿" onReturn={onReturn}>
          <Boom />
        </ErrorBoundary>,
      );
      expect(screen.getByRole('region', { name: '文稿加载失败' })).toBeTruthy();
      expect(screen.getByRole('alert').textContent).toContain('文稿加载失败');
      // 原始错误信息要露出来，方便作者回报。
      expect(screen.getByText('渲染炸了')).toBeTruthy();
      fireEvent.click(screen.getByRole('button', { name: '返回工作区' }));
      expect(onReturn).toHaveBeenCalledOnce();
    } finally {
      spy.mockRestore();
    }
  });

  it('资源过期（旧 chunk 被删）说"刷新就好"，不说"加载失败"', () => {
    const spy = vi.spyOn(console, 'error').mockImplementation(() => {});
    try {
      render(
        <ErrorBoundary area="图谱" onReturn={vi.fn()}>
          <Boom message="Failed to fetch dynamically imported module: /static/assets/x.js" />
        </ErrorBoundary>,
      );
      expect(screen.getByRole('alert').textContent).toContain('资源可能已更新');
    } finally {
      spy.mockRestore();
    }
  });

  it('没有错误时原样渲染子树', () => {
    render(
      <ErrorBoundary area="文稿" onReturn={vi.fn()}>
        <p>正文</p>
      </ErrorBoundary>,
    );
    expect(screen.getByText('正文')).toBeTruthy();
    expect(screen.queryByRole('region', { name: '文稿加载失败' })).toBeNull();
  });

  it('点击返回按钮会重置错误状态，恢复正常的子节点可重新渲染', () => {
    let shouldThrow = true;
    function Recoverable() {
      if (shouldThrow) throw new Error('临时错误');
      return <p>已恢复</p>;
    }
    const spy = vi.spyOn(console, 'error').mockImplementation(() => {});
    try {
      const onReturn = vi.fn(() => { shouldThrow = false; });
      render(
        <ErrorBoundary area="设置" onReturn={onReturn}>
          <Recoverable />
        </ErrorBoundary>,
      );
      expect(screen.getByRole('region', { name: '设置加载失败' })).toBeTruthy();
      fireEvent.click(screen.getByRole('button', { name: '返回工作区' }));
      expect(onReturn).toHaveBeenCalledOnce();
      expect(screen.getByText('已恢复')).toBeTruthy();
    } finally {
      spy.mockRestore();
    }
  });
});
