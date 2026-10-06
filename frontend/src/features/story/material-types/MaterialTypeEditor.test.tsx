import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { MaterialTypeEditor } from './MaterialTypeEditor';

const BASE_KINDS = [
  { value: 'generic', label: '普通资料' },
  { value: 'character', label: '人物档案' },
];

describe('MaterialTypeEditor 的图标与颜色（AM15 收尾）', () => {
  it('默认只改名字：不摆图标/颜色', () => {
    render(
      <MaterialTypeEditor
        baseKindOptions={BASE_KINDS}
        initialLabel="种族"
        initialBaseKind="generic"
        onSave={vi.fn()}
        onCancel={vi.fn()}
      />,
    );

    expect(screen.queryByLabelText('类型图标')).toBeNull();
    expect(screen.queryByLabelText('类型颜色')).toBeNull();
  });

  it('编辑已有类型时能挑图标与颜色，保存时一起交出去', async () => {
    const onSave = vi.fn(
      async (
        _label: string,
        _baseKind: string,
        _visuals: { icon: string | null; color_token: string | null },
      ) => null,
    );
    render(
      <MaterialTypeEditor
        baseKindOptions={BASE_KINDS}
        initialLabel="种族"
        initialBaseKind="organization"
        lockBaseKind
        showVisuals
        initialIcon="star"
        initialColorToken="accent"
        onSave={onSave}
        onCancel={vi.fn()}
      />,
    );

    fireEvent.change(screen.getByLabelText('类型图标'), { target: { value: 'globe' } });
    fireEvent.change(screen.getByLabelText('类型颜色'), { target: { value: 'green' } });
    fireEvent.click(screen.getByRole('button', { name: '保存类型' }));

    await waitFor(() => expect(onSave).toHaveBeenCalledTimes(1));
    expect(onSave.mock.calls[0]).toEqual(['种族', 'organization', { icon: 'globe', color_token: 'green' }]);
  });

  it('不设图标/颜色时交 null（不是空字符串）', async () => {
    const onSave = vi.fn(
      async (
        _label: string,
        _baseKind: string,
        _visuals: { icon: string | null; color_token: string | null },
      ) => null,
    );
    render(
      <MaterialTypeEditor
        baseKindOptions={BASE_KINDS}
        initialLabel="种族"
        initialBaseKind="generic"
        lockBaseKind
        showVisuals
        onSave={onSave}
        onCancel={vi.fn()}
      />,
    );

    fireEvent.change(screen.getByLabelText('类型图标'), { target: { value: 'cube' } });
    fireEvent.change(screen.getByLabelText('类型图标'), { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: '保存类型' }));

    await waitFor(() => expect(onSave).toHaveBeenCalledTimes(1));
    expect(onSave.mock.calls[0][2]).toEqual({ icon: null, color_token: null });
  });
});
