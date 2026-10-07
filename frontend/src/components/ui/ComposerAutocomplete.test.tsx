import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';

import {
  ComposerAutocomplete,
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

    expect(matchComposerTrigger('/视角示例人物', 5, false, slashItems)).toEqual({
      trigger: '/', start: 0, end: 5, query: '视角示例人物',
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
});
