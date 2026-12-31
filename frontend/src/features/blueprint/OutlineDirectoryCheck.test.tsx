import { fireEvent, render, screen, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { BookOutlineView } from './BookOutlineView';
import { fetchBlueprintChapters } from './services';
import type { BlueprintChapterSummary } from './types';

vi.mock('./services', () => ({
  fetchBlueprintChapters: vi.fn(),
  fetchBlueprintOutline: vi.fn(async () => ({ kind: 'ok', value: { items: [], next_cursor: null } })),
}));

function page(titles: string[], next: string | null = null, offset = 0) {
  return {
    kind: 'ok' as const,
    value: {
      items: titles.map((title, i) => ({
        chapter_id: String(i + offset), title, scope_key: 'chapter:' + (i + offset), note_path: (i + offset) + '.md',
      } as BlueprintChapterSummary)),
      has_more: !!next, next_cursor: next,
    },
  };
}

beforeEach(() => { vi.mocked(fetchBlueprintChapters).mockReset(); });

function open(value: string) {
  const props = { projectId: 'alpha', value, onChange: vi.fn(), onPrepareChapter: vi.fn(), onOpenChapter: vi.fn() };
  render(<BookOutlineView {...props} />);
  expect(fetchBlueprintChapters).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', { name: '核对卷纲与目录' }));
  return props;
}

it('compares across volumes using manuscript order and prepares only the requested chapter with its scenes', async () => {
  vi.mocked(fetchBlueprintChapters).mockResolvedValueOnce(page(['初雨', '番外'], 'next'))
    .mockResolvedValueOnce(page(['渡船'], null, 2));
  const pending = '## 夜航\r\n转向东岸。\r\n### 敲门\r\n船工没有回答。';
  const props = open('# 第一卷 归来\r\n## 渡船\r\n' + pending + '\r\n# 第二卷 东岸\r\n## 初雨');
  const check = within(screen.getByRole('region', { name: '卷纲与目录' }));
  expect(await check.findByText(/已关联 2 章.*待建 1 章/)).toBeTruthy();
  expect(check.getByText('第一卷 归来')).toBeTruthy();
  expect(check.getByText('第二卷 东岸')).toBeTruthy();
  expect(check.getAllByText(/顺序不同/)).toHaveLength(2);
  expect(check.getByText(/仅在目录.*番外/)).toBeTruthy();
  fireEvent.click(check.getByRole('button', { name: '打开《渡船》的章纲' }));
  expect(props.onOpenChapter).toHaveBeenCalledWith('chapter:2');
  fireEvent.click(check.getByRole('button', { name: '准备新建《夜航》' }));
  expect(props.onPrepareChapter).toHaveBeenCalledWith(pending);
  expect(props.onChange).not.toHaveBeenCalled();
});

it('does not silently link or duplicate chapters with ambiguous names', async () => {
  vi.mocked(fetchBlueprintChapters).mockResolvedValueOnce(page(['渡船', '渡船', '初雨']));
  const props = open('# 一卷\n## 渡船\n## 初雨\n# 二卷\n## 初雨');
  const check = within(screen.getByRole('region', { name: '卷纲与目录' }));
  expect(await check.findByText(/需核对 3 章/)).toBeTruthy();
  expect(check.queryByRole('button', { name: /准备新建|打开《/ })).toBeNull();
  expect(props.onChange).not.toHaveBeenCalled();
});

it('expires a partial listing instead of classifying unread chapters as missing, then retries from the start', async () => {
  vi.mocked(fetchBlueprintChapters).mockResolvedValueOnce(page(['初雨'], 'next'))
    .mockResolvedValueOnce({ kind: 'stale' }).mockResolvedValueOnce(page(['初雨', '夜航']));
  open('第一卷\n## 夜航');
  const check = within(screen.getByRole('region', { name: '卷纲与目录' }));
  expect(await check.findByText(/目录已变化/)).toBeTruthy();
  expect(check.queryByRole('button', { name: /准备新建/ })).toBeNull();
  fireEvent.click(check.getByRole('button', { name: '重新核对' }));
  expect(await check.findByRole('button', { name: '打开《夜航》的章纲' })).toBeTruthy();
});
