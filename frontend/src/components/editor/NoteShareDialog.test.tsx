import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { NoteShareDialog } from './NoteShareDialog';

describe('NoteShareDialog', () => {
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('creates, copies, and revokes a note share link with access boundary warning', async () => {
    const fetchMock = vi.fn()
      // initial GET status
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => ({ shared: false }),
      })
      // POST create
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => ({
          success: true,
          token: 'tok-abc',
          url: 'http://127.0.0.1:8000/share/tok-abc?project_id=proj-1',
        }),
      })
      // DELETE revoke
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => ({ success: true }),
      });
    vi.stubGlobal('fetch', fetchMock);
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText },
      configurable: true,
    });

    render(
      <NoteShareDialog
        projectId="proj-1"
        notePath="chapters/ch1.md"
        title="第一章"
        onClose={vi.fn()}
      />,
    );

    expect(await screen.findByText(/本机或局域网/)).toBeTruthy();
    fireEvent.click(await screen.findByRole('button', { name: '生成分享链接' }));

    const urlInput = await screen.findByLabelText('分享链接地址') as HTMLInputElement;
    expect(urlInput.value).toContain('/share/tok-abc');

    fireEvent.click(screen.getByRole('button', { name: '复制链接' }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(urlInput.value));

    fireEvent.click(screen.getByRole('button', { name: '撤销分享' }));
    expect(await screen.findByText(/已撤销分享链接/)).toBeTruthy();
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  const shared = { shared: true, token: 't', url: 'http://localhost/share/t?project_id=alpha' };
  const props = { projectId: 'alpha', notePath: 'chapter.md', title: '第一章', onClose: vi.fn() };

  it('keeps focus in the dialog while a link is being created and restores Escape when confirmed', async () => {
    let confirm!: (response: Response) => void;
    const sent = new Promise<Response>(resolve => { confirm = resolve; });
    vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(Response.json({ shared: false })).mockReturnValueOnce(sent));
    const onClose = vi.fn();
    render(<NoteShareDialog {...props} onClose={onClose} />);
    const create = await screen.findByRole('button', { name: '生成分享链接' });
    create.focus();
    fireEvent.click(create);
    const dialog = screen.getByRole('dialog');
    expect(document.activeElement).toBe(dialog);
    fireEvent.keyDown(dialog, { key: 'Escape' });
    expect(onClose).not.toHaveBeenCalled();
    confirm(Response.json({ ...shared, success: true }));
    await screen.findByLabelText('分享链接地址');
    const close = screen.getByRole('button', { name: '关闭' });
    expect(document.activeElement).toBe(close);
    fireEvent.keyDown(close, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledOnce();
  });

  it('asks the server again after an unreadable status instead of offering to create a second link', async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(null, { status: 502 }))
      .mockResolvedValueOnce(Response.json(shared));
    vi.stubGlobal('fetch', fetchMock);
    render(<NoteShareDialog {...props} />);
    expect(await screen.findByRole('alert')).toBeTruthy();
    expect(screen.queryByRole('button', { name: '生成分享链接' })).toBeNull();
    const reload = screen.getByRole('button', { name: '重新读取' });
    reload.focus();
    fireEvent.click(reload);
    expect((await screen.findByLabelText('分享链接地址') as HTMLInputElement).value).toBe(shared.url);
    expect(document.activeElement).toBe(screen.getByRole('button', { name: '关闭' }));
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it.each([false, true])('a missing receipt leaves the share state unconfirmed (shared=%s)', async (active) => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(Response.json(active ? shared : { shared: false }))
      .mockResolvedValueOnce(Response.json({ success: false }))
      .mockResolvedValueOnce(Response.json(shared));
    vi.stubGlobal('fetch', fetchMock);
    render(<NoteShareDialog {...props} />);
    fireEvent.click(await screen.findByRole('button', { name: active ? '撤销分享' : '生成分享链接' }));
    expect((await screen.findByRole('alert')).textContent).toMatch(/未确认/);
    expect(screen.queryByText(/已撤销|已生成/)).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '重新读取' }));
    expect((await screen.findByLabelText('分享链接地址') as HTMLInputElement).value).toBe(shared.url);
    expect(fetchMock.mock.calls[2][1]?.method ?? 'GET').toBe('GET');
  });

  it('never displays the previous document link if the next project load fails', async () => {
    vi.stubGlobal('fetch', vi.fn()
      .mockResolvedValueOnce(Response.json(shared))
      .mockResolvedValueOnce(Response.json({ shared: true })));
    const { rerender } = render(<NoteShareDialog {...props} />);
    expect(await screen.findByLabelText('分享链接地址')).toBeTruthy();
    rerender(<NoteShareDialog {...props} projectId="beta" />);
    expect(await screen.findByRole('alert')).toBeTruthy();
    expect(screen.queryByLabelText('分享链接地址')).toBeNull();
  });

  it('warns while a draft is dirty and keeps revoke available for an existing link', async () => {
    vi.stubGlobal('fetch', vi.fn()
      .mockResolvedValueOnce(Response.json({ shared: false }))
      .mockResolvedValueOnce(Response.json(shared)));
    const { rerender } = render(<NoteShareDialog {...props} pendingSave />);
    const action = (await screen.findByRole('button', { name: '生成分享链接' })) as HTMLButtonElement;
    expect(action.disabled).toBe(true);
    expect(screen.getByText(/未保存/)).toBeTruthy();
    rerender(<NoteShareDialog {...props} pendingSave notePath="chapter2.md" />);
    const revoke = (await screen.findByRole('button', { name: '撤销分享' })) as HTMLButtonElement;
    expect(revoke.disabled).toBe(false);
  });
});
