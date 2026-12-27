import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';

import {
  ComposerAutocomplete,
  cursorAfterComposerInput,
  filterComposerAutocompleteItems,
  matchComposerTrigger,
  type ComposerAutocompleteItem,
} from './ComposerAutocomplete';

const items: ComposerAutocompleteItem[] = [
  { id: 'answer', label: '普通回答', description: '直接讨论', group: '工作流' },
  { id: 'continue', label: '续写本章', description: '从绑定章节继续', group: '工作流' },
  { id: 'target', label: '本章', description: '选择产物目标', group: '目标' },
];

describe('ComposerAutocomplete', () => {
  it('detects slash and mention triggers only at token boundaries', () => {
    expect(matchComposerTrigger('/', 1)).toEqual({ trigger: '/', start: 0, end: 1, query: '' });
    expect(matchComposerTrigger('请 @角色', 5)).toEqual({ trigger: '@', start: 2, end: 5, query: '角色' });
    expect(matchComposerTrigger('C:/draft', 8)).toBeNull();
    expect(matchComposerTrigger('/tmp/draft.md', 13)).toBeNull();
    expect(matchComposerTrigger('/tmp', 4, false, items)).toBeNull();
    expect(matchComposerTrigger('name@example.com', 16)).toBeNull();
    expect(matchComposerTrigger('/续写', 3, true)).toBeNull();
  });

  it('derives the caret after input when the browser reports a stale selectionStart of 0', () => {
    expect(cursorAfterComposerInput('', '/', 0)).toBe(1);
    expect(cursorAfterComposerInput('abc', 'abc/', 0)).toBe(4);
    expect(cursorAfterComposerInput('abc', 'ab', 0)).toBe(2);
    expect(cursorAfterComposerInput('abc', 'abc', 0)).toBe(0);
    expect(cursorAfterComposerInput('abc', 'aXbc', 2)).toBe(2);
    expect(cursorAfterComposerInput('abc', 'abc', 3)).toBe(3);
  });

  it('keeps the slash trigger open for a searchable character POV query', () => {
    const slashItems = [
      ...items,
      {
        id: 'agent:pov:author',
        label: '知识范围 · 作者',
        description: '不继承上一条任务的人物 POV',
        group: '叙事视角',
      },
    ];

    expect(matchComposerTrigger('/视角示例人物', 7, false, slashItems)).toEqual({
      trigger: '/', start: 0, end: 7, query: '视角示例人物',
    });
    expect(matchComposerTrigger('/tmp', 4, false, slashItems)).toBeNull();
    const character = {
      id: 'agent:pov:shen',
      label: '知识范围 · 人物 · 示例人物',
      description: '本次请求以示例人物为叙述视角',
      group: '叙事视角',
    };
    expect(filterComposerAutocompleteItems([character], '视角示例人物', '/')).toEqual([character]);
  });

  it('filters options while preserving groups and exposes the active option accessibly', () => {
    const onSelect = vi.fn();
    render(
      <ComposerAutocomplete
        id="composer-options"
        trigger="/"
        query="续"
        items={items}
        activeIndex={0}
        onActiveIndexChange={vi.fn()}
        onSelect={onSelect}
      />,
    );

    expect(screen.getByRole('listbox', { name: '命令建议' })).toBeTruthy();
    expect(screen.getByRole('option', { name: /续写本章/ }).getAttribute('aria-selected')).toBe('true');
    expect(screen.queryByRole('option', { name: /普通回答/ })).toBeNull();
    expect(screen.getByText('工作流')).toBeTruthy();
    fireEvent.click(screen.getByRole('option', { name: /续写本章/ }));
    expect(onSelect).toHaveBeenCalledWith(items[1]);
  });

  it('states loading, empty, and failure without presenting stale options as current', () => {
    const { rerender } = render(
      <ComposerAutocomplete
        id="composer-options"
        trigger="@"
        query="人物"
        items={[]}
        activeIndex={-1}
        onActiveIndexChange={vi.fn()}
        onSelect={vi.fn()}
        loading
      />,
    );
    expect(screen.getByRole('status').textContent).toContain('搜索中');

    rerender(
      <ComposerAutocomplete
        id="composer-options"
        trigger="@"
        query="人物"
        items={[]}
        activeIndex={-1}
        onActiveIndexChange={vi.fn()}
        onSelect={vi.fn()}
      />,
    );
    expect(screen.getByText('没有匹配的项目资料')).toBeTruthy();

    rerender(
      <ComposerAutocomplete
        id="composer-options"
        trigger="@"
        query="人物"
        items={[]}
        activeIndex={-1}
        onActiveIndexChange={vi.fn()}
        onSelect={vi.fn()}
        error="读取失败"
      />,
    );
    expect(screen.getByRole('alert').textContent).toContain('读取失败');
  });

  it('recognizes triggers after Chinese punctuation boundaries', () => {
    expect(matchComposerTrigger('看下@张三', 5)).toEqual({ trigger: '@', start: 2, end: 5, query: '张三' });
    expect(matchComposerTrigger('（@人物', 4)).toEqual({ trigger: '@', start: 1, end: 4, query: '人物' });
    expect(matchComposerTrigger('「@蓝图', 4)).toEqual({ trigger: '@', start: 1, end: 4, query: '蓝图' });
    expect(matchComposerTrigger('请：/续', 4, false, items)).toEqual({ trigger: '/', start: 2, end: 4, query: '续' });
    expect(matchComposerTrigger('好了。/续', 5, false, items)).toEqual({ trigger: '/', start: 3, end: 5, query: '续' });
  });

  it('matches English keywords and keeps server-matched items without leaking keywords into label', () => {
    const slashItems: ComposerAutocompleteItem[] = [
      { id: 'agent:compress-context', label: '压缩上下文', description: '生成摘要', group: 'Agent', keywords: ['compact', 'compress', 'summarize'], commandHint: '/compact' },
      { id: 'agent:skill:helper', label: '技能 · helper', description: '辅助工具', group: 'Agent 技能', serverMatched: true },
    ];
    expect(matchComposerTrigger('/compact', 8, false, slashItems)).toEqual({ trigger: '/', start: 0, end: 8, query: 'compact' });
    expect(matchComposerTrigger('/compac', 7, false, slashItems)).toEqual({ trigger: '/', start: 0, end: 7, query: 'compac' });
    expect(filterComposerAutocompleteItems(slashItems, 'compac', '/').map((item) => item.id)).toEqual([
      'agent:compress-context',
      'agent:skill:helper',
    ]);
    expect(filterComposerAutocompleteItems(slashItems, 'compact', '/')[0].id).toBe('agent:compress-context');
  });

  it('supports a space after known slash namespace prefixes', () => {
    const slashItems: ComposerAutocompleteItem[] = [
      { id: 'agent:pov:author', label: '知识范围 · 作者', group: '叙事视角', keywords: ['pov', 'author'] },
      { id: 'agent:pov:ent_1', label: '知识范围 · 人物 · 张三', group: '叙事视角', keywords: ['pov', 'character'] },
      { id: 'agent:skill:story-review', label: '技能 · story-review', group: 'Agent 技能', keywords: ['skill'] },
      { id: 'target:chapter:1', label: '本章', group: '目标', keywords: ['target', 'chapter'] },
    ];
    expect(matchComposerTrigger('/视角 张三', 6, false, slashItems)).toEqual({ trigger: '/', start: 0, end: 6, query: '视角 张三' });
    expect(matchComposerTrigger('/skill story-review', 19, false, slashItems)).toEqual({ trigger: '/', start: 0, end: 19, query: 'skill story-review' });
    expect(matchComposerTrigger('/目标 本章', 6, false, slashItems)).toEqual({ trigger: '/', start: 0, end: 6, query: '目标 本章' });
    expect(filterComposerAutocompleteItems(slashItems, 'skill story', '/').map((item) => item.id)).toEqual([
      'agent:skill:story-review',
    ]);
    expect(filterComposerAutocompleteItems(slashItems, '视角 张三', '/').map((item) => item.id)).toEqual([
      'agent:pov:ent_1',
    ]);
  });

  it('suppresses slash trigger when slashItems is explicitly empty', () => {
    expect(matchComposerTrigger('/', 1, false, [])).toBeNull();
    expect(matchComposerTrigger('hi /', 4, false, [])).toBeNull();
  });
});
