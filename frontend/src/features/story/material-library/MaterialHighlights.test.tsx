import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import type { MaterialLibraryItem } from '../../../services/storyMaterials';
import { MATERIAL_HIGHLIGHT_TAG_LIMIT, MaterialHighlights } from './MaterialHighlights';

function item(over: Partial<MaterialLibraryItem> = {}): MaterialLibraryItem {
  return {
    id: 'ent_1',
    kind: 'character',
    type_id: 'builtin:character',
    type_label: '人物',
    base_kind: 'character',
    name: '顾宁',
    summary: '灯塔守望者',
    aliases: [],
    status: 'active',
    revision_id: 'rev_1',
    tags: [],
    highlight_order: 0,
    display_fields: [],
    preference_revision_id: 'mpref_1',
    updated_at: '',
    ...over,
  };
}

function renderCards(items: MaterialLibraryItem[], over: Record<string, unknown> = {}) {
  const onOpen = vi.fn();
  const onLoadMore = vi.fn();
  const props = { items, hasMore: false, loading: false, error: null, onOpen, onLoadMore, ...over };
  const view = render(<MaterialHighlights {...props} />);
  return { ...view, onOpen, onLoadMore };
}

describe('MaterialHighlights', () => {
  it('没有重点就整块不画', () => {
    renderCards([]);

    expect(screen.queryByTestId('material-highlights')).toBeNull();
    expect(screen.queryByText('重点资料')).toBeNull();
  });

  it('几张重点就几张卡，点名字打开那一条', () => {
    const { onOpen } = renderCards([
      item({ id: 'a', name: '顾宁' }),
      item({ id: 'b', name: '雾港', type_label: '地点' }),
      item({ id: 'c', name: '铜钥匙' }),
      item({ id: 'd', name: '旧灯塔' }),
    ]);

    expect(screen.getAllByTestId('material-highlight-card')).toHaveLength(4);
    fireEvent.click(screen.getByRole('button', { name: '打开雾港' }));
    expect(onOpen).toHaveBeenCalledWith('b');
  });

  it('没有头像位，简介为空也不占一行', () => {
    renderCards([item({ summary: '' })]);

    expect(screen.queryByRole('img')).toBeNull();
    expect(screen.queryByTestId('material-highlight-summary')).toBeNull();
    expect(screen.queryByTestId('material-highlight-tags')).toBeNull();
    expect(screen.getByText('人物')).toBeTruthy();
  });

  it('标签最多三个，多出来的用 +N 收口', () => {
    renderCards([item({ tags: ['主线', '支线'] })]);
    expect(screen.getAllByText('主线')).toHaveLength(1);
    expect(screen.queryByText(/^\+\d/)).toBeNull();

    renderCards([item({ id: 'x', tags: ['一', '二', '三', '四', '五'] })]);
    expect(screen.getByText('三')).toBeTruthy();
    expect(screen.queryByText('四')).toBeNull();
    expect(screen.getByText('+2')).toBeTruthy();
    expect(MATERIAL_HIGHLIGHT_TAG_LIMIT).toBe(3);
  });

  it('还有更多时给一个「更多重点」动作', () => {
    const { onLoadMore } = renderCards([item()], { hasMore: true });

    fireEvent.click(screen.getByRole('button', { name: '更多重点' }));

    expect(onLoadMore).toHaveBeenCalledTimes(1);
  });

  it('加载中不摆骨架、也不显示更多', () => {
    renderCards([item()], { hasMore: true, loading: true });

    expect(screen.queryByRole('button', { name: '更多重点' })).toBeNull();
  });

  it('可以就地取消重点', () => {
    const onUnset = vi.fn();
    renderCards([item({ name: '顾宁' })], { onUnset });

    fireEvent.click(screen.getByRole('button', { name: '取消顾宁的重点' }));

    expect(onUnset).toHaveBeenCalledWith('ent_1');
  });

  it('读取失败时说出原因，不假装没有重点', () => {
    renderCards([], { error: 'boom' });

    expect(screen.getByRole('alert').textContent).toContain('boom');
  });
});
