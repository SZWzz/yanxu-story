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
    fireEvent.click(screen.getByRole('button', { name: '预览替换' }));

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
    fireEvent.click(screen.getByRole('button', { name: '预览替换' }));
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
    expect(screen.getByRole('button', { name: '预览替换' })).toHaveProperty('disabled', true);
  });

  it('不承诺可在回收区撤销，且修改查找/替换后重置预览禁用替换按钮', async () => {
    const onReplaced = vi.fn();
    vi.mocked(replaceInDocuments).mockResolvedValue({
      kind: 'ok',
      report: {
        dry_run: true, find: '林九', replace: '陈默', total_hits: 1,
        files: [{ path: '第一章.md', document_id: 'd1', hit_count: 1, hits: [{ offset: 0, line: 1, context: '林九' }] }],
        replaced_files: 0, failed_files: 0, status: 'preview',
      },
    });
    render(<ReplaceDialog projectId="alpha" onClose={vi.fn()} onReplaced={onReplaced} />);
    const dialog = screen.getByTestId('replace-dialog');
    expect(dialog.textContent).not.toContain('可在回收区撤销');
    expect(dialog.textContent).toContain('备份');

    fireEvent.change(screen.getByLabelText('查找'), { target: { value: '林九' } });
    fireEvent.change(screen.getByLabelText('替换为'), { target: { value: '陈默' } });
    fireEvent.click(screen.getByRole('button', { name: '预览替换' }));
    await screen.findByText(/第一章\.md · 1 处/);

    const applyButton = screen.getByRole('button', { name: '全部替换' });
    expect(applyButton).toHaveProperty('disabled', false);

    fireEvent.change(screen.getByLabelText('替换为'), { target: { value: '陈十' } });
    expect(applyButton).toHaveProperty('disabled', true);
  });

  it('支持区分大小写、正则模式、按文件勾选排除与展开全部命中 (W3B-T4)', async () => {
    vi.mocked(replaceInDocuments).mockResolvedValueOnce({
      kind: 'ok',
      report: {
        dry_run: true, find: '第(\\d+)章', replace: '卷$1', total_hits: 6,
        files: [
          {
            path: '第一章.md', document_id: 'd1', hit_count: 5,
            hits: [
              { offset: 0, line: 1, context: '命中 1' },
              { offset: 10, line: 2, context: '命中 2' },
              { offset: 20, line: 3, context: '命中 3' },
              { offset: 30, line: 4, context: '命中 4' },
              { offset: 40, line: 5, context: '命中 5' },
            ],
          },
          {
            path: '第二章.md', document_id: 'd2', hit_count: 1,
            hits: [{ offset: 0, line: 1, context: '第二章命中' }],
          },
        ],
        replaced_files: 0, failed_files: 0, status: 'preview',
      },
    });
    vi.mocked(replaceInDocuments).mockResolvedValueOnce({
      kind: 'ok',
      report: {
        dry_run: false, find: '第(\\d+)章', replace: '卷$1', total_hits: 5,
        files: [{ path: '第一章.md', document_id: 'd1', hit_count: 5, hits: [] }],
        replaced_files: 1, failed_files: 0, status: 'ok',
      },
    });

    render(<ReplaceDialog projectId="alpha" onClose={vi.fn()} />);
    fireEvent.change(screen.getByLabelText('查找'), { target: { value: '第(\\d+)章' } });
    fireEvent.change(screen.getByLabelText('替换为'), { target: { value: '卷$1' } });
    fireEvent.click(screen.getByRole('checkbox', { name: '区分大小写' }));
    fireEvent.click(screen.getByRole('checkbox', { name: '正则模式' }));
    fireEvent.click(screen.getByRole('button', { name: '预览替换' }));

    await waitFor(() => expect(replaceInDocuments).toHaveBeenCalledWith('alpha', {
      find: '第(\\d+)章',
      replace: '卷$1',
      dryRun: true,
      caseSensitive: true,
      useRegex: true,
    }));

    expect(await screen.findByText(/命中 3/)).toBeTruthy();
    expect(screen.queryByText(/命中 4/)).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /展开全部 5 处/ }));
    expect(screen.getByText(/命中 5/)).toBeTruthy();

    fireEvent.click(screen.getByRole('checkbox', { name: /第二章\.md/ }));
    fireEvent.click(screen.getByRole('button', { name: '全部替换' }));

    await waitFor(() => expect(replaceInDocuments).toHaveBeenLastCalledWith('alpha', {
      find: '第(\\d+)章',
      replace: '卷$1',
      dryRun: false,
      caseSensitive: true,
      useRegex: true,
      includePaths: ['第一章.md'],
    }));
  });
});
