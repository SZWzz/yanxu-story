import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import {
  createMaterialTemplate,
  fetchMaterialFields,
  fetchMaterialTemplates,
  fetchMaterialTypes,
  patchMaterialTemplate,
} from '../../../services/storyMaterials';
import { MaterialTemplateManager } from './MaterialTemplateManager';

async function chooseOption(field: string, option: string) {
  fireEvent.click(screen.getByRole('button', { name: new RegExp(field) }));
  fireEvent.click(await screen.findByRole('option', { name: option }));
}

vi.mock('../../../services/storyMaterials', () => ({
  fetchMaterialTemplates: vi.fn(),
  fetchMaterialFields: vi.fn(),
  fetchMaterialTypes: vi.fn(),
  createMaterialTemplate: vi.fn(),
  patchMaterialTemplate: vi.fn(),
}));

const TEMPLATE = {
  id: 'mtpl_1', label: '据点模板', type_key: 'mtype_x',
  field_ids: ['mfield_1', 'mfield_2'], active: true, revision_id: 'mtplrev_1',
};

function stub(over: Record<string, unknown> = {}) {
  vi.mocked(fetchMaterialTemplates).mockResolvedValue({ kind: 'ok', value: [TEMPLATE] });
  vi.mocked(fetchMaterialTypes).mockResolvedValue({
    kind: 'ok',
    value: [
      { id: 'mtype_x', label: '据点', base_kind: 'organization', active: true, revision_id: 'tr1', sort_order: 1, icon: null, color_token: null, is_builtin: false },
      { id: 'mtype_old', label: '旧类型', base_kind: 'generic', active: false, revision_id: 'tr2', sort_order: 2, icon: null, color_token: null, is_builtin: false },
    ],
  });
  vi.mocked(fetchMaterialFields).mockResolvedValue({
    kind: 'ok',
    value: [
      { id: 'mfield_1', type_key: 'mtype_x', owner_entity_id: null, label: '粮草', value_type: 'text', config: {}, active: true, sort_order: 1, revision_id: 'f1', is_private: false },
      { id: 'mfield_2', type_key: 'mtype_x', owner_entity_id: null, label: '水源', value_type: 'text', config: {}, active: true, sort_order: 2, revision_id: 'f2', is_private: false },
    ] as never,
  });
  if (over.noFields) vi.mocked(fetchMaterialFields).mockResolvedValue({ kind: 'ok', value: [] });
}

afterEach(() => {
  vi.clearAllMocks();
});

describe('MaterialTemplateManager（AM18）', () => {
  it('列出模板：类型名、字段数、停用标注', async () => {
    stub();
    render(<MaterialTemplateManager projectId="alpha" />);

    const list = await screen.findByTestId('material-template-list');
    expect(list.textContent).toContain('据点模板');
    expect(list.textContent).toContain('据点 · 2 个字段');
  });

  it('新建模板：选类型→勾字段→建，带确切的选择', async () => {
    stub();
    vi.mocked(createMaterialTemplate).mockResolvedValue({
      kind: 'ok',
      value: { ...TEMPLATE, id: 'mtpl_2', label: '新模板' },
    });
    render(<MaterialTemplateManager projectId="alpha" />);
    await screen.findByTestId('material-template-list');

    await chooseOption('模板类型', '据点');
    fireEvent.change(screen.getByLabelText('模板名称'), { target: { value: '新模板' } });
    fireEvent.click(await screen.findByRole('checkbox', { name: '粮草' }));
    fireEvent.click(screen.getByRole('checkbox', { name: '水源' }));
    fireEvent.click(screen.getByRole('checkbox', { name: '水源' }));
    fireEvent.click(screen.getByRole('button', { name: '新建模板' }));

    await waitFor(() => expect(createMaterialTemplate).toHaveBeenCalledTimes(1));
    expect(vi.mocked(createMaterialTemplate).mock.calls[0]?.[1]).toEqual({
      typeKey: 'mtype_x',
      label: '新模板',
      fieldIds: ['mfield_1'],
    });
    expect(await screen.findByTestId('material-template-notice')).toBeTruthy();
  });

  it('缺类型/名字/字段就地报错，不调接口', async () => {
    stub();
    render(<MaterialTemplateManager projectId="alpha" />);
    await screen.findByTestId('material-template-list');

    fireEvent.click(screen.getByRole('button', { name: '新建模板' }));

    expect((await screen.findByRole('alert')).textContent).toContain('类型、名字和至少一个字段');
    expect(createMaterialTemplate).not.toHaveBeenCalled();
  });

  it('停用与改名都带模板自己的 revision', async () => {
    stub();
    vi.mocked(patchMaterialTemplate).mockResolvedValue({
      kind: 'ok',
      value: { ...TEMPLATE, active: false, revision_id: 'mtplrev_2' },
    });
    render(<MaterialTemplateManager projectId="alpha" />);
    await screen.findByTestId('material-template-list');

    fireEvent.click(screen.getByLabelText('停用模板据点模板'));
    await waitFor(() => expect(patchMaterialTemplate).toHaveBeenCalledTimes(1));
    expect(vi.mocked(patchMaterialTemplate).mock.calls[0]?.slice(0, 3)).toEqual([
      'alpha',
      'mtpl_1',
      { active: false },
    ]);
    expect(vi.mocked(patchMaterialTemplate).mock.calls[0]?.[3]).toBe('mtplrev_1');

    fireEvent.click(screen.getByLabelText('改模板名据点模板'));
    fireEvent.change(screen.getByLabelText('改名据点模板'), { target: { value: '据点模板二' } });
    fireEvent.click(screen.getByRole('button', { name: '保存名字' }));

    await waitFor(() => expect(patchMaterialTemplate).toHaveBeenCalledTimes(2));
    expect(vi.mocked(patchMaterialTemplate).mock.calls[1]?.[2]).toEqual({ label: '据点模板二' });
  });

  it('这个类型还没有字段时说清先去加字段', async () => {
    stub({ noFields: true });
    render(<MaterialTemplateManager projectId="alpha" />);
    await screen.findByTestId('material-template-list');

    await chooseOption('模板类型', '据点');

    expect(await screen.findByText('这个类型还没有字段，先去详情里加字段。')).toBeTruthy();
  });
});
