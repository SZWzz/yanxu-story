import { afterEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';

import { AccountDialog } from './AccountDialog';

const SNAPSHOT = {
  state: 'synced',
  account: 'usr_alice',
  revision: 2,
  pending: false,
  detail: '',
  settings: { 'model.provider': 'typesafe' },
};

function stubFetch(payload: unknown, status = 200) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    if (String(input).includes('/vault')) {
      return {
        ok: true,
        status: 200,
        json: async () => ({
          bound: true,
          user_id: 'usr_alice',
          bound_at: '2026-12-01T00:00:00+00:00',
          source: 'first_sign_in',
        }),
      };
    }
    return { ok: status < 300, status, json: async () => payload };
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

const ACCOUNT = {
  mode: 'identity' as const,
  displayName: 'Alice',
  email: 'alice@example.com',
  status: 'online' as const,
};

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('account dialog', () => {
  it('is a modal dialog with the account facts and the sync state', async () => {
    stubFetch(SNAPSHOT);
    render(<AccountDialog open onClose={() => {}} account={ACCOUNT} />);

    // HeroUI 的 Modal 负责焦点陷阱与模态语义（react-aria），这里只校验它确实是一个有名字的对话框。
    expect(screen.getByRole('dialog', { name: '账号信息' })).toBeTruthy();
    expect(screen.getByTestId('account-dialog')).toBeTruthy();
    expect(screen.getByText('Alice')).toBeTruthy();
    expect(screen.getByText('alice@example.com')).toBeTruthy();
    await waitFor(() => expect(screen.getByTestId('account-settings-state').textContent).toBe('已同步到账号'));
    expect(screen.getByText('属于当前账号')).toBeTruthy();
  });

  it('holds no API or connection settings', async () => {
    stubFetch(SNAPSHOT);
    render(<AccountDialog open onClose={() => {}} account={ACCOUNT} />);

    for (const label of ['服务商', '接口地址', '模型', '超时（秒）', '上下文窗口', '最大输出', '推理强度']) {
      expect(screen.queryByLabelText(label)).toBeNull();
    }
    expect(screen.queryByRole('button', { name: '保存设置' })).toBeNull();
    // 只留下指向「设置 → 连接」的一句说明
    expect(screen.getByText(/「设置 → 连接」/)).toBeTruthy();
  });

  it('shows an unsynced state without offering to edit it here', async () => {
    stubFetch({ ...SNAPSHOT, state: 'pending', pending: true });
    render(<AccountDialog open onClose={() => {}} account={ACCOUNT} />);

    await waitFor(() => expect(screen.getByText('未同步 · 本机已保存')).toBeTruthy());
    expect(screen.queryByRole('button', { name: '重试同步' })).toBeNull();
    expect(screen.queryByText('保留本机')).toBeNull();
  });

  it('closes on Escape, the close icon and the footer button', async () => {
    stubFetch(SNAPSHOT);
    const onClose = vi.fn();
    const { rerender } = render(<AccountDialog open onClose={onClose} account={ACCOUNT} />);

    fireEvent.keyDown(screen.getByRole('dialog', { name: '账号信息' }), { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(1);

    rerender(<AccountDialog open onClose={onClose} account={ACCOUNT} />);
    fireEvent.click(screen.getByRole('button', { name: '关闭账号信息' }));
    expect(onClose).toHaveBeenCalledTimes(2);

    rerender(<AccountDialog open onClose={onClose} account={ACCOUNT} />);
    fireEvent.click(screen.getByRole('button', { name: '关闭' }));
    expect(onClose).toHaveBeenCalledTimes(3);
  });

  it('offers a sign-out action only when the parent provides one', () => {
    stubFetch(SNAPSHOT);
    const onLogout = vi.fn();
    const { rerender } = render(
      <AccountDialog open onClose={() => {}} account={ACCOUNT} onLogout={onLogout} />,
    );
    fireEvent.click(screen.getByRole('button', { name: '退出登录' }));
    expect(onLogout).toHaveBeenCalledTimes(1);

    rerender(<AccountDialog open onClose={() => {}} account={ACCOUNT} />);
    expect(screen.queryByRole('button', { name: '退出登录' })).toBeNull();
  });
});
