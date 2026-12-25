import { fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { BlueprintContentView } from './BlueprintContentView';
import type { BookBlueprintContent } from './types';

const content: BookBlueprintContent = {
  kind: 'book', premise: '守灯人在潮线闭合前整理一份未完成的远航手稿。\n'.repeat(30),
  themes: '记忆与代价', synopsis: '一次归航改变了港口的规矩。', structure: '三卷结构',
  style_requirements: '克制叙述', author_notes: '保留人物的沉默。', references: [], thread_plans: [], chapter_notes: [],
};

// jsdom has no layout engine. Browser coverage checks actual four-line geometry.
beforeEach(() => {
  vi.spyOn(HTMLElement.prototype, 'scrollHeight', 'get').mockImplementation(function (this: HTMLElement) {
    return this.tagName === 'DD' && (this.textContent?.length ?? 0) > 100 ? 200 : 20;
  });
  vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockReturnValue(80);
});
afterEach(() => vi.restoreAllMocks());

describe('BlueprintContentView reading', () => {
  it('expands long fields locally and can show the whole blueprint without changing its content', () => {
    render(<BlueprintContentView content={content} />);
    const expand = screen.getByRole('button', { name: '展开创作前提' });
    const valueId = expand.getAttribute('aria-controls')!;
    expect(expand.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(expand);
    expect(screen.getByRole('button', { name: '收起创作前提' }).getAttribute('aria-expanded')).toBe('true');
    fireEvent.click(screen.getByRole('tab', { name: '全文' }));
    expect(screen.queryByRole('button', { name: '收起创作前提' })).toBeNull();
    expect(document.getElementById(valueId)?.textContent).toBe(content.premise);
  });

  it('jumps to a named group and moves keyboard focus there', () => {
    const scroll = vi.fn();
    const previous = HTMLElement.prototype.scrollIntoView;
    HTMLElement.prototype.scrollIntoView = scroll;
    try {
      render(<BlueprintContentView content={content} />);
      const navigation = screen.getByRole('navigation', { name: '蓝图阅读导航' });
      fireEvent.click(within(navigation).getByRole('button', { name: '定位执行' }));
      const group = screen.getByRole('region', { name: '执行' });
      expect(document.activeElement).toBe(group);
      expect(scroll).toHaveBeenCalledOnce();
    } finally {
      if (previous) HTMLElement.prototype.scrollIntoView = previous;
      else delete (HTMLElement.prototype as { scrollIntoView?: unknown }).scrollIntoView;
    }
  });
});

it('概览把长字段限制为四行，单项展开和全文保留完整内容', () => {
  render(<BlueprintContentView content={content} />);
  const button = screen.getByRole('button', { name: '展开创作前提' });
  const text = document.getElementById(button.getAttribute('aria-controls')!)!;
  expect(text.classList.contains('line-clamp-4')).toBe(true);
  fireEvent.click(button);
  expect(text.className).not.toMatch(/line-clamp/);
  expect(text.textContent).toBe(content.premise);
  fireEvent.click(screen.getByRole('tab', { name: '全文' }));
  expect(text.className).not.toMatch(/line-clamp/);
});

it('较短但在窄列实际溢出的字段也能展开，不依赖固定字数', () => {
  const scroll = vi.spyOn(HTMLElement.prototype, 'scrollHeight', 'get').mockReturnValue(160);
  const client = vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockReturnValue(80);
  try {
    render(<BlueprintContentView content={{ ...content, premise: '一句有边界的前提。'.repeat(12) }} />);
    expect(screen.getByRole('button', { name: '展开创作前提' })).toBeTruthy();
  } finally { scroll.mockRestore(); client.mockRestore(); }
});

it('蓝图字段是文档式分隔，不再是一张张嵌套卡片', () => {
  render(<BlueprintContentView content={content} />);
  const field = screen.getByRole('region', { name: '立意' }).querySelector('dl > div')!;
  expect(field.className).not.toMatch(/rounded-card|bg-field/);
  expect(field.className).toMatch(/border-b/);
  const label = field.querySelector('dt')!;
  expect(label.className).toMatch(/text-meta/);
});
