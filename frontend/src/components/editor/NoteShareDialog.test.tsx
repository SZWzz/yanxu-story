import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { NoteShareDialog } from './NoteShareDialog';

describe('NoteShareDialog', () => {
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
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

    expect(await screen.findByText(/本机\/局域网服务可达/)).toBeTruthy();
    fireEvent.click(await screen.findByRole('button', { name: '生成分享链接' }));

    const urlInput = await screen.findByLabelText('分享链接地址') as HTMLInputElement;
    expect(urlInput.value).toContain('/share/tok-abc');

    fireEvent.click(screen.getByRole('button', { name: '复制链接' }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(urlInput.value));

    fireEvent.click(screen.getByRole('button', { name: '撤销分享' }));
    expect(await screen.findByText(/已撤销分享链接/)).toBeTruthy();
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });
});
