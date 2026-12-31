import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import type { StoryEntityRow } from '../../../services/story';
import {
  applyMaterialTemplate,
  fetchMaterialFields,
  fetchMaterialTemplates,
  previewMaterialTemplate,
} from '../../../services/storyMaterials';
import { MaterialTemplatePreview } from './MaterialTemplatePreview';

async function chooseOption(field: string, option: string) {
  fireEvent.click(await screen.findByRole('button', { name: new RegExp(field) }));
  fireEvent.click(await screen.findByRole('option', { name: option }));
}

vi.mock('../../../services/storyMaterials', () => ({
  fetchMaterialTemplates: vi.fn(),
  fetchMaterialFields: vi.fn(),
  previewMaterialTemplate: vi.fn(),
  applyMaterialTemplate: vi.fn(),
}));

const ENTITY: StoryEntityRow = {
  id: 'ent_place', project_id: 'alpha', kind: 'place', name: '雾港', summary: '港口',
  aliases: [], status: 'active', metadata: {}, revision_id: 'rev_place_1', source_stamp: null,
  created_at: '', updated_at: '',
};

const TEMPLATE = {
  id: 'mtpl_1', label: '港口模板', type_key: 'builtin:place',
  field_ids: ['mfield_1', 'mfield_2'], active: true, revision_id: 'mtplrev_1',
};

const PREVIEW = {
  preview_hash: 'sha256:template',
  entity_id: 'ent_place',
  entity_revision: 'rev_place_1',
  template_id: 'mtpl_1',
  template_revision: 'mtplrev_1',
  type_key: 'builtin:place',
  selected_field_ids: ['mfield_1', 'mfield_2'],
  add_fields: ['mfield_2'],
  existing_fields: ['mfield_1'],
  values_written: 0,
};

function stubHappyPath() {
  vi.mocked(fetchMaterialTemplates).mockResolvedValue({ kind: 'ok', value: [TEMPLATE] });
  vi.mocked(fetchMaterialFields).mockResolvedValue({
    kind: 'ok',
    value: [
      { id: 'mfield_1', type_key: 'builtin:place', owner_entity_id: null, label: '交通', value_type: 'text', config: {}, active: true, sort_order: 1, revision_id: 'r1', is_private: false } as never,
      { id: 'mfield_2', type_key: 'builtin:place', owner_entity_id: null, label: '气候', value_type: 'text', config: {}, active: true, sort_order: 2, revision_id: 'r2', is_private: false } as never,
    ],
  });
  vi.mocked(previewMaterialTemplate).mockResolvedValue({ kind: 'ok', value: PREVIEW });
}

function renderSection() {
  const onApplied = vi.fn(async () => undefined);
  const view = render(
    <MaterialTemplatePreview
      projectId="alpha"
      entity={ENTITY}
      typeKey="builtin:place"
      onApplied={onApplied}
    />,
  );
  return { ...view, onApplied };
}

afterEach(() => {
  vi.clearAllMocks();
});

describe('MaterialTemplatePreview（AM18）', () => {
  it('刷新令牌触发重读，迟到的空目录不能清掉新模板', async () => {
    stubHappyPath();
    let finish!: () => void;
    vi.mocked(fetchMaterialTemplates).mockImplementationOnce(() => new Promise((resolve) => {
      finish = () => resolve({ kind: 'ok', value: [] });
    }));
    const { rerender, onApplied } = renderSection();
    rerender(<MaterialTemplatePreview
      projectId="alpha" entity={ENTITY} typeKey="builtin:place" onApplied={onApplied} refreshToken={1}
    />);
    await screen.findByTestId('material-template-preview');
    await act(async () => finish());
    expect(fetchMaterialTemplates).toHaveBeenCalledTimes(2);
    expect(screen.queryByTestId('material-template-preview')).toBeTruthy();
  });

  it('没有模板就整块不画', async () => {
    vi.mocked(fetchMaterialTemplates).mockResolvedValue({ kind: 'ok', value: [] });
    vi.mocked(fetchMaterialFields).mockResolvedValue({ kind: 'ok', value: [] });
    renderSection();

    await waitFor(() => expect(screen.queryByTestId('material-template-preview')).toBeNull());
  });

  it('选中模板后说清会补几个字段，并列出来（已有的标注出来）', async () => {
    stubHappyPath();
    renderSection();

    await chooseOption('模板', '港口模板');

    expect(await screen.findByText(/会补上 1 个字段绑定（已有 1 个不动）/)).toBeTruthy();
    expect(screen.getByRole('checkbox', { name: /^交通/ })).toBeTruthy();
    expect(screen.getByText('交通（已有）')).toBeTruthy();
    expect(screen.getByRole('checkbox', { name: '气候' })).toBeTruthy();
  });

  it('逐项取消会重新取预览，应用时带上那一次的选择', async () => {
    stubHappyPath();
    const { onApplied } = renderSection();
    await chooseOption('模板', '港口模板');
    await screen.findByText(/会补上 1 个字段绑定/);

    fireEvent.click(screen.getByRole('checkbox', { name: '气候' }));
    await waitFor(() => {
      const last = vi.mocked(previewMaterialTemplate).mock.calls.at(-1);
      expect(last?.[2]?.selectedFieldIds).toEqual(['mfield_1']);
    });

    vi.mocked(applyMaterialTemplate).mockResolvedValue({
      kind: 'ok',
      value: {
        entity_id: 'ent_place', revision_id: 'rev_place_2', template_id: 'mtpl_1',
        added_field_ids: [], existing_field_ids: ['mfield_1'], values_written: 0,
        selected_field_ids: ['mfield_1'],
      } as never,
    });
    fireEvent.click(screen.getByRole('button', { name: '应用模板' }));

    await waitFor(() => expect(applyMaterialTemplate).toHaveBeenCalledTimes(1));
    expect(vi.mocked(applyMaterialTemplate).mock.calls[0]?.[2]).toMatchObject({
      templateId: 'mtpl_1',
      entityRevisionId: 'rev_place_1',
      templateRevisionId: 'mtplrev_1',
      previewHash: 'sha256:template',
      selectedFieldIds: ['mfield_1'],
    });
    expect(await screen.findByText(/没有写任何值/)).toBeTruthy();
    expect(onApplied).toHaveBeenCalled();
  });

  it('预览过期时先重读再说，不谎报成功', async () => {
    stubHappyPath();
    vi.mocked(applyMaterialTemplate).mockResolvedValue({
      kind: 'refused',
      message: 'preview_stale',
      code: 'preview_stale',
    });
    const { onApplied } = renderSection();
    await chooseOption('模板', '港口模板');
    await screen.findByText(/会补上 1 个字段绑定/);

    fireEvent.click(screen.getByRole('button', { name: '应用模板' }));

    expect((await screen.findByRole('alert')).textContent).toContain('已重新读取');
    expect(onApplied).toHaveBeenCalled();
  });

  it('一个字段都不勾时应用按钮不可点', async () => {
    stubHappyPath();
    renderSection();
    await chooseOption('模板', '港口模板');
    await screen.findByText(/会补上 1 个字段绑定/);

    fireEvent.click(screen.getByRole('checkbox', { name: /^交通/ }));
    fireEvent.click(screen.getByRole('checkbox', { name: '气候' }));

    await waitFor(() =>
      expect((screen.getByRole('button', { name: '应用模板' }) as HTMLButtonElement).disabled).toBe(true),
    );
  });
});
