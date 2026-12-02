import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { replaceInDocuments } from '../../services/documents';
import { ReplaceDialog } from './ReplaceDialog';

vi.mock('../../services/documents', () => ({
  replaceInDocuments: vi.fn(),
}));

/**
 * 2026-11-24 创作者缺失功能 3：跨全书替换。
 *
 * 判据钉的是**中断语义**：写到第 2 篇失败时，第 1 篇已落盘 ——
 * 界面必须说「已替换 1 篇，第 2 篇失败」，不能报「全部成功」。
 */
describe('跨全书替换', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('先预览命中，不写盘', async () => {
    vi.mocked(replaceInDocuments).mockResolvedValue({
      kind: 'ok',
      report: {
        dry_run: true, find: '林九', replace: '示例人物', total_hits: 2,
        files: [{ path: '第一章.md', document_id: 'd1', hit_count: 2, hits: [
          { offset: 0, line: 1, context: '林九把竹篙横在船头。' },
          { offset: 10, line: 2, context: '林九听见水底有东西。' },
        ] }],
        replaced_files: 0, failed_files: 0, status: 'preview',
      },
    });
    render(<ReplaceDialog projectId="alpha" onClose={vi.fn()} />);

    fireEvent.change(screen.getByLabelText('查找'), { target: { value: '林九' } });
    fireEvent.change(screen.getByLabelText('替换为'), { target: { value: '示例人物' } });
    fireEvent.click(screen.getByRole('button', { name: '预览命中' }));

    await waitFor(() => expect(replaceInDocuments).toHaveBeenCalledWith('alpha', {
      find: '林九', replace: '示例人物', dryRun: true,
    }));
    expect(await screen.findByText(/第一章\.md · 2 处/)).toBeTruthy();
  });

  it('中断时如实说「已替换 N 篇，下一篇失败」', async () => {
    vi.mocked(replaceInDocuments).mockResolvedValue({
      kind: 'ok',
      report: {
        dry_run: false, find: '林九', replace: '示例人物', total_hits: 2,
        files: [
          { path: '第一章.md', document_id: 'd1', hit_count: 1, hits: [] },
          { path: '第二章.md', document_id: 'd2', hit_count: 1, hits: [] },
        ],
        replaced_files: 1, failed_files: 1,
        failure: { path: '第二章.md', detail: 'disk full' },
        status: 'partial',
      },
    });
    render(<ReplaceDialog projectId="alpha" onClose={vi.fn()} />);

    fireEvent.change(screen.getByLabelText('查找'), { target: { value: '林九' } });
    fireEvent.change(screen.getByLabelText('替换为'), { target: { value: '示例人物' } });
    // 先预览让「全部替换」可用
    fireEvent.click(screen.getByRole('button', { name: '预览命中' }));
    await screen.findByText(/第一章\.md/);
    fireEvent.click(screen.getByRole('button', { name: '全部替换' }));

    const status = await screen.findByRole('status');
    expect(status.textContent).toContain('已替换 1 篇');
    expect(status.textContent).toContain('第二章.md');
    expect(status.textContent).toContain('disk full');
    expect(status.textContent).not.toContain('已替换 2 篇');
  });

  it('查找与替换相同时不给预览（避免空操作）', () => {
    render(<ReplaceDialog projectId="alpha" onClose={vi.fn()} />);
    fireEvent.change(screen.getByLabelText('查找'), { target: { value: '林九' } });
    fireEvent.change(screen.getByLabelText('替换为'), { target: { value: '林九' } });
    expect(screen.getByRole('button', { name: '预览命中' })).toHaveProperty('disabled', true);
  });
});
