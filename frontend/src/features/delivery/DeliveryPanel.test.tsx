import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { createDelivery, previewDelivery } from '../../services/delivery';
import { useDeliveryStore } from '../../state/delivery';
import { DeliveryPanel } from './DeliveryPanel';

vi.mock('../../services/delivery', () => ({
  previewDelivery: vi.fn(),
  listDeliveries: vi.fn(async () => ({ kind: 'ok', artifacts: [] })),
  createDelivery: vi.fn(),
  deliveryDownloadHref: (projectId: string, id: string) => `/api/story/deliveries/${id}/download?project_id=${projectId}`,
}));

const preview = (over: Record<string, unknown> = {}) => ({
  kind: 'ok' as const,
  preview: {
    status: 'ready' as const,
    format: 'markdown',
    chapterCount: 2,
    chapterOrder: ['a.md', 'b.md'],
    issues: [],
    warnings: [],
    ...over,
  },
});

beforeEach(() => {
  useDeliveryStore.getState().reset();
  vi.clearAllMocks();
  vi.mocked(previewDelivery).mockResolvedValue(preview() as never);
});

describe('delivery panel', () => {
  it('chooses a delivery format from the accessible list and refreshes preflight for that format', async () => {
    render(<DeliveryPanel projectId="alpha" />);

    const format = await screen.findByRole('button', { name: /交付格式/ });
    expect(format.tagName).toBe('BUTTON');
    fireEvent.click(format);
    fireEvent.click(await screen.findByRole('option', { name: 'html' }));

    await waitFor(() => expect(previewDelivery).toHaveBeenLastCalledWith('alpha', 'html'));
    expect(screen.getByRole('button', { name: /交付格式/ }).textContent).toContain('html');
  });

  it('offers 生成 only after the server’s preflight says ready', async () => {
    render(<DeliveryPanel projectId="alpha" />);
    await waitFor(() => expect(screen.getByTestId('delivery-preflight').textContent).toContain('可以交付：2 章'));
    expect(screen.getByRole('button', { name: '生成交付文件' }).hasAttribute('disabled')).toBe(false);

    vi.mocked(previewDelivery).mockResolvedValueOnce(
      preview({ status: 'blocked', chapterCount: 0, issues: [{ code: 'no_chapters' }] }) as never,
    );
    useDeliveryStore.getState().setFormat('markdown');
    await useDeliveryStore.getState().load('alpha');

    expect(screen.getByTestId('delivery-preflight').textContent).toContain('预检未通过');
    expect(screen.getByTestId('delivery-issues').textContent).toContain('还没有任何章节');
    // 本仓库没有 jest-dom：直接看真实属性。
    expect(screen.getByRole('button', { name: '生成交付文件' }).hasAttribute('disabled')).toBe(true);
    expect(createDelivery).not.toHaveBeenCalled();
  });

  it('lists what the server already generated and links the download route', async () => {
    vi.mocked(previewDelivery).mockResolvedValueOnce(preview() as never);
    const { listDeliveries } = await import('../../services/delivery');
    vi.mocked(listDeliveries).mockResolvedValueOnce({
      kind: 'ok',
      artifacts: [
        {
          id: 'delivery_9',
          artifactId: 'delivery_9',
          projectId: 'alpha',
          format: 'markdown',
          status: 'generated',
          hasFile: true,
          chapterCount: 2,
          createdAt: '',
          fileName: '决裂之后.md',
          byteSize: 41 * 1024,
        },
      ],
    });
    render(<DeliveryPanel projectId="alpha" />);

    const row = await screen.findByTestId('delivery-artifact-row');
    expect(row.textContent).toContain('markdown');
    // Figma 205 的一行：文件名 · 格式 · 大小 · 时间。主键（delivery_9）不该出现在行上。
    expect(row.textContent).toContain('决裂之后.md');
    expect(row.textContent).toContain('41 KB');
    expect(row.textContent).not.toContain('delivery_9');
    expect(row.querySelector('a')?.getAttribute('href')).toBe(
      '/api/story/deliveries/delivery_9/download?project_id=alpha',
    );
  });

  it('names a create the server refused, and shows the notice from the store', async () => {
    render(<DeliveryPanel projectId="alpha" />);
    await waitFor(() => expect(screen.getByTestId('delivery-preflight')).toBeTruthy());
    vi.mocked(createDelivery).mockResolvedValueOnce({ kind: 'refused', message: 'delivery_blocked' });

    fireEvent.click(screen.getByRole('button', { name: '生成交付文件' }));

    const notice = await screen.findByTestId('delivery-notice');
    expect(notice.textContent).toContain('delivery_blocked');
    expect(screen.queryAllByTestId('delivery-artifact-row')).toHaveLength(0);
  });

  it('says it could not read the face instead of claiming nothing was ever delivered', async () => {
    vi.mocked(previewDelivery).mockResolvedValueOnce({ kind: 'failed', detail: 'network' } as never);
    render(<DeliveryPanel projectId="alpha" />);

    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain('读不到交付面：network');
    expect(screen.getByText('还没有生成过交付文件。')).toBeTruthy();
  });

  it('opens the manuscript behind a chapter-specific delivery issue', async () => {
    const onOpenDocument = vi.fn();
    vi.mocked(previewDelivery).mockResolvedValueOnce(preview({
      status: 'blocked',
      chapterCount: 1,
      chapters: [{ id: 'chapter_1', title: '第一章', note_path: '章节/第一章.md', status: 'drafting' }],
      issues: [{ code: 'chapter_not_completed', chapter_id: 'chapter_1', status: 'drafting' }],
    }) as never);
    render(<DeliveryPanel projectId="alpha" onOpenDocument={onOpenDocument} />);
    const issue = await screen.findByTestId('delivery-issues');
    expect(issue.textContent).toContain('有章节还没标成已完成');
    fireEvent.click(within(issue).getByRole('button', { name: '打开对应文稿 第一章' }));
    expect(onOpenDocument).toHaveBeenCalledWith('章节/第一章.md');
  });

  it('opens the blueprint of the chapter a preflight issue points at', async () => {
    const onOpenBlueprint = vi.fn();
    vi.mocked(previewDelivery).mockResolvedValueOnce(preview({
      status: 'blocked',
      chapterCount: 1,
      chapters: [{ id: 'chapter_1', title: '第一章', note_path: '章节/第一章.md', status: 'drafting' }],
      issues: [{ code: 'chapter_not_completed', chapter_id: 'chapter_1', status: 'drafting' }],
    }) as never);
    render(<DeliveryPanel projectId="alpha" onOpenBlueprint={onOpenBlueprint} />);

    const issue = await screen.findByTestId('delivery-issues');
    // 反向定位到问题章的蓝图：交付本身不多出任何阻断规则。
    fireEvent.click(within(issue).getByRole('button', { name: '打开问题章蓝图 第一章' }));

    expect(onOpenBlueprint).toHaveBeenCalledWith('chapter_1');
  });

  it('shows pending proposals as a non-blocking reminder and returns to the task conversation', async () => {
    const onOpenTask = vi.fn();
    vi.mocked(previewDelivery).mockResolvedValueOnce(preview({
      warnings: [{ code: 'pending_proposals', count: 4 }],
    }) as never);
    render(<DeliveryPanel projectId="alpha" onOpenTask={onOpenTask} />);

    const reminder = await screen.findByTestId('delivery-warnings');
    expect(reminder.textContent).toContain('还有 4 条故事提案待审阅');
    expect(reminder.textContent).not.toContain('pending_proposals');
    expect(screen.queryByTestId('delivery-issues')).toBeNull();
    expect(screen.getByTestId('delivery-preflight').textContent).toContain('可以交付：2 章');
    expect(screen.getByRole('button', { name: '生成交付文件' }).hasAttribute('disabled')).toBe(false);
    fireEvent.click(within(reminder).getByRole('button', { name: '回到任务对话处理提案' }));
    expect(onOpenTask).toHaveBeenCalledTimes(1);
  });

  it('explains where a delivery file will appear when preflight is blocked', async () => {
    vi.mocked(previewDelivery).mockResolvedValueOnce(preview({
      status: 'blocked',
      issues: [{ code: 'no_chapters' }],
    }) as never);
    render(<DeliveryPanel projectId="alpha" />);

    expect(await screen.findByText('处理上方问题后即可生成交付文件，生成的文件会显示在这里。')).toBeTruthy();
  });
});
