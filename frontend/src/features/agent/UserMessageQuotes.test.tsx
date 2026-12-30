import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';

import { extractTurnQuotedPassages, UserMessageQuotes } from './UserMessageQuotes';
import { useDocumentsStore } from '../../state/documents';
import type { QuotedPassage } from '../../state/quotedPassages';

beforeEach(() => {
  useDocumentsStore.setState({ openRequest: null });
});

function makePassage(overrides: Partial<QuotedPassage> = {}): QuotedPassage {
  return {
    id: 'q-1',
    documentId: 'doc-1',
    path: '章节/第一章.md',
    fingerprint: 'fp-1',
    dirty: false,
    start: 11,
    end: 34,
    text: '夜色压下来，\n街角的灯一盏盏亮起。',
    characters: 17,
    ...overrides,
  };
}

describe('extractTurnQuotedPassages', () => {
  it('prefers optimistic passages over context metadata', () => {
    const result = extractTurnQuotedPassages(
      {
        quoted_passages: [{ path: '旧.md', start: 0, end: 2, text: '旧段' }],
      },
      [makePassage({ id: 'opt-1', path: '章节/第二章.md', start: 4, end: 10, text: '新段' })],
    );
    expect(result).toEqual([
      { key: 'opt-1', path: '章节/第二章.md', start: 4, end: 10, text: '新段' },
    ]);
  });

  it('extracts quoted_passages first and falls back to selection', () => {
    expect(
      extractTurnQuotedPassages({
        quoted_passages: [
          { document_id: 'd1', path: '章节/第一章.md', start: 0, end: 4, text: '第一段' },
          { document_id: 'd2', path: '章节/第二章.md', start: 5, end: 9, text: '   ' },
        ],
        selection: { document_id: 'd3', path: '章节/第三章.md', start: 0, end: 4, text: '选段' },
      }),
    ).toEqual([
      { key: 'ctx-0', path: '章节/第一章.md', start: 0, end: 4, text: '第一段' },
    ]);

    expect(
      extractTurnQuotedPassages({
        selection: { document_id: 'd3', path: '章节/第三章.md', start: 2, end: 8, text: 'rewrite 原文' },
      }),
    ).toEqual([
      { key: 'selection-0', path: '章节/第三章.md', start: 2, end: 8, text: 'rewrite 原文' },
    ]);
  });
});

describe('UserMessageQuotes', () => {
  it('renders a compact single-line quote strip that toggles verbatim inline expansion', () => {
    const quotes = extractTurnQuotedPassages(null, [makePassage()]);
    render(<UserMessageQuotes quotes={quotes} />);

    const strip = screen.getByTestId('user-message-quote');
    expect(strip.textContent).toContain('第一章 12–34');
    expect(strip.textContent).toContain('“夜色压下来， 街角的灯一盏盏亮起。”');

    const toggle = strip.querySelector('button[aria-expanded]') as HTMLButtonElement;
    expect(toggle.getAttribute('aria-expanded')).toBe('false');
    const bodyId = toggle.getAttribute('aria-controls');
    expect(bodyId).toBeTruthy();
    expect(screen.queryByTestId('user-message-quote-full')).toBeNull();

    fireEvent.click(toggle);
    expect(toggle.getAttribute('aria-expanded')).toBe('true');
    const full = screen.getByTestId('user-message-quote-full');
    expect(full.id).toBe(bodyId);
    expect(full.textContent).toBe('夜色压下来，\n街角的灯一盏盏亮起。');

    fireEvent.click(toggle);
    expect(screen.queryByTestId('user-message-quote-full')).toBeNull();
  });

  it('shows first 2 quotes and toggles remaining quotes for 3+ items', () => {
    const quotes = extractTurnQuotedPassages({
      quoted_passages: [
        { path: '章节/第一章.md', start: 0, end: 2, text: '第一段' },
        { path: '章节/第二章.md', start: 0, end: 2, text: '第二段' },
        { path: '章节/第三章.md', start: 0, end: 2, text: '第三段' },
        { path: '章节/第四章.md', start: 0, end: 2, text: '第四段' },
      ],
    });
    render(<UserMessageQuotes quotes={quotes} />);

    expect(screen.getAllByTestId('user-message-quote')).toHaveLength(2);
    const moreBtn = screen.getByRole('button', { name: '还有 2 段引用' });
    expect(moreBtn.getAttribute('aria-expanded')).toBe('false');
    const overflowId = moreBtn.getAttribute('aria-controls');
    expect(overflowId).toBeTruthy();

    fireEvent.click(moreBtn);
    expect(screen.getAllByTestId('user-message-quote')).toHaveLength(4);
    expect(document.getElementById(overflowId!)).toBeTruthy();
    expect(screen.getByRole('button', { name: '收起额外引用' }).getAttribute('aria-expanded')).toBe('true');

    fireEvent.click(screen.getByRole('button', { name: '收起额外引用' }));
    expect(screen.getAllByTestId('user-message-quote')).toHaveLength(2);
  });

  it('jumps to source range via documents store or falls back to onOpenDocument', () => {
    const onOpenDocument = vi.fn();
    const requestOpenPath = vi.spyOn(useDocumentsStore.getState(), 'requestOpenPath');

    const { rerender } = render(
      <UserMessageQuotes
        quotes={[{ key: 'k1', path: '章节/第一章.md', start: 10, end: 20, text: '有位置引用' }]}
        onOpenDocument={onOpenDocument}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: '定位原文' }));
    expect(requestOpenPath).toHaveBeenCalledWith('章节/第一章.md', {
      start: 10,
      end: 20,
      quote: '有位置引用',
    });
    expect(onOpenDocument).not.toHaveBeenCalled();

    requestOpenPath.mockClear();
    rerender(
      <UserMessageQuotes
        quotes={[{ key: 'k2', path: '设定/世界观.md', start: null, end: null, text: '无偏移引用' }]}
        onOpenDocument={onOpenDocument}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: '定位原文' }));
    expect(onOpenDocument).toHaveBeenCalledWith('设定/世界观.md');
    expect(requestOpenPath).not.toHaveBeenCalled();
  });
});
