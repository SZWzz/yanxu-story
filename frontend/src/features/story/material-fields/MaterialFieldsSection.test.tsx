import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { fetchEntity, type StoryEntityRow } from '../../../services/story';
import {
  createMaterialField,
  fetchMaterialFields,
  fetchMaterialValues,
  writeMaterialValues,
} from '../../../services/storyMaterials';
import {
  __resetMaterialEditCoordinatorForTests,
  applyLeaveChoice,
  requestLeave,
  setLeavePrompt,
} from '../material-editing/materialEditCoordinator';
import { __resetMaterialDraftStorageForTests, loadDraft } from '../material-editing/materialDrafts';
import {
  fetchMaterialFieldPromotionPreview,
  promoteMaterialField,
} from '../../../services/storyMaterials';
import { MaterialFieldsSection } from './MaterialFieldsSection';

vi.mock('../../../services/story', async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  fetchEntity: vi.fn(async () => ({ kind: 'ok', entity: { ...PLACE, revision_id: 'rev_place_2' } })),
}));
vi.mock('../../../services/storyMaterials', () => ({
  fetchMaterialValues: vi.fn(),
  fetchMaterialFields: vi.fn(),
  writeMaterialValues: vi.fn(),
  createMaterialField: vi.fn(),
  fetchMaterialFieldPromotionPreview: vi.fn(),
  promoteMaterialField: vi.fn(),
  fetchMaterialTemplates: vi.fn(async () => ({ kind: 'ok', value: [] })),
  previewMaterialTemplate: vi.fn(),
  applyMaterialTemplate: vi.fn(),
}));

const PLACE: StoryEntityRow = {
  id: 'ent_place', project_id: 'alpha', kind: 'place', name: '雾港', summary: '港口',
  aliases: [], status: 'active', metadata: {}, revision_id: 'rev_place_1', source_stamp: null,
  created_at: '', updated_at: '',
};

function definition(over: Record<string, unknown> = {}) {
  return {
    id: 'mfield_1',
    type_key: 'builtin:place',
    owner_entity_id: null,
    label: '交通',
    value_type: 'text',
    config: {},
    active: true,
    sort_order: 1,
    revision_id: 'mfrev_1',
    is_private: false,
    ...over,
  };
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(fetchMaterialValues).mockResolvedValue({
    kind: 'ok',
    value: {
      entity_id: PLACE.id, revision_id: 'rev_place_1',
      definitions: [definition()], values: { mfield_1: '渡船' },
    },
  });
  vi.mocked(fetchMaterialFields).mockResolvedValue({
    kind: 'ok', value: [definition(), definition({ id: 'mfield_2', label: '层级', value_type: 'number', config: { unit: '层' } })],
  });
  vi.mocked(writeMaterialValues).mockResolvedValue({
    kind: 'ok',
    value: {
      entity_id: PLACE.id, revision_id: 'rev_place_2',
      definitions: [definition()], values: { mfield_1: '公路' },
      document_sync: { path: '自定义资料.md', changed: true, operation_id: 'op_1' },
    },
  });
});

function renderSection(onReloaded = vi.fn()) {
  render(<MaterialFieldsSection projectId="alpha" entity={PLACE} onEntityReloaded={onReloaded} />);
  return onReloaded;
}

async function chooseOption(label: string, option: string) {
  fireEvent.click(screen.getByRole('button', { name: new RegExp(label) }));
  fireEvent.click(await screen.findByRole('option', { name: option }));
}

describe('MaterialFieldsSection', () => {
  it('保存成功后忽略保存前发出的目录刷新', async () => {
    const props = { projectId: 'alpha', entity: PLACE, onEntityReloaded: vi.fn(), defaultExpanded: true };
    const { rerender } = render(<MaterialFieldsSection {...props} />);
    await screen.findByText('渡船');
    fireEvent.click(screen.getByRole('button', { name: '编辑扩展属性' }));
    fireEvent.change(screen.getByRole('textbox', { name: '交通' }), { target: { value: '公路' } });
    let finish!: () => void;
    vi.mocked(fetchMaterialValues).mockImplementationOnce(() => new Promise((resolve) => {
      finish = () => resolve({
        kind: 'ok', value: {
          entity_id: PLACE.id, revision_id: PLACE.revision_id,
          definitions: [definition()], values: { mfield_1: '渡船' },
        },
      });
    }));
    rerender(<MaterialFieldsSection {...props} refreshToken={1} />);
    fireEvent.click(screen.getByRole('button', { name: '保存扩展属性' }));
    await screen.findByText('公路');
    await act(async () => finish());
    expect(screen.queryByText('公路')).toBeTruthy();
    expect(screen.queryByText('正在读取扩展属性…')).toBeNull();
  });

  it('刷新目录时保留同一条资料的未保存输入和原始版本', async () => {
    const props = { projectId: 'alpha', entity: PLACE, onEntityReloaded: vi.fn(), defaultExpanded: true };
    const { rerender } = render(<MaterialFieldsSection {...props} />);
    await screen.findByText('渡船');
    fireEvent.click(screen.getByRole('button', { name: '编辑扩展属性' }));
    fireEvent.change(screen.getByRole('textbox', { name: '交通' }), { target: { value: '公路' } });
    vi.mocked(fetchMaterialValues).mockResolvedValueOnce({
      kind: 'ok', value: {
        entity_id: PLACE.id, revision_id: 'remote_revision',
        definitions: [definition()], values: { mfield_1: '铁路' },
      },
    });
    rerender(<MaterialFieldsSection {...props} refreshToken={1} />);
    await waitFor(() => expect(screen.queryByText('正在读取扩展属性…')).toBeNull());
    expect(fetchMaterialValues).toHaveBeenCalledTimes(2);
    expect(screen.getByRole('textbox', { name: '交通' })).toHaveProperty('value', '公路');
    fireEvent.click(screen.getByRole('button', { name: '保存扩展属性' }));
    expect(writeMaterialValues).toHaveBeenCalledWith('alpha', PLACE.id, { mfield_1: '公路' }, PLACE.revision_id);
  });

  it('切换项目后不沿用同名资料的编辑状态', async () => {
    const props = { projectId: 'alpha', entity: PLACE, onEntityReloaded: vi.fn(), defaultExpanded: true };
    const { rerender } = render(<MaterialFieldsSection {...props} />);
    await screen.findByText('渡船');
    fireEvent.click(screen.getByRole('button', { name: '编辑扩展属性' }));
    fireEvent.change(screen.getByRole('textbox', { name: '交通' }), { target: { value: '未保存' } });
    rerender(<MaterialFieldsSection {...props} projectId="beta" entity={{ ...PLACE, project_id: 'beta' }} />);
    expect(screen.queryByRole('textbox', { name: '交通' })).toBeNull();
    await screen.findByText('渡船');
    expect(fetchMaterialValues).toHaveBeenLastCalledWith('beta', PLACE.id);
  });

  it('刷新后忽略迟到的属性读取', async () => {
    let finish!: () => void;
    vi.mocked(fetchMaterialValues).mockImplementationOnce(() => new Promise((resolve) => {
      finish = () => resolve({ kind: 'failed', detail: '旧读取失败' });
    }));
    const props = { projectId: 'alpha', entity: PLACE, onEntityReloaded: vi.fn(), defaultExpanded: true };
    const { rerender } = render(<MaterialFieldsSection {...props} />);
    rerender(<MaterialFieldsSection {...props} refreshToken={1} />);
    await screen.findByText('渡船');
    await act(async () => finish());
    expect(screen.queryByText('旧读取失败')).toBeNull();
  });

  it('写作阅读先显示已填的简短属性和数字零，长属性按需展开，编辑时保留全部字段', async () => {
    vi.mocked(fetchMaterialValues).mockResolvedValueOnce({ kind: 'ok', value: {
      entity_id: PLACE.id, revision_id: PLACE.revision_id,
      definitions: [
        definition({ id: 'long', label: '往事', value_type: 'long_text' }),
        definition({ id: 'rank', label: '修为' }),
        definition({ id: 'money', label: '灵石', value_type: 'number' }),
        definition({ id: 'empty', label: '尚未决定' }),
      ],
      values: { long: '一段很长的过去。'.repeat(40), rank: '炼气三层', money: 0 },
    } });
    render(<MaterialFieldsSection projectId="alpha" entity={PLACE} onEntityReloaded={vi.fn()} defaultExpanded {...{ compactRead: true }} />);
    expect(await screen.findByText('炼气三层')).toBeTruthy();
    expect(screen.getByTestId('material-field-value-money').textContent).toBe('0');
    expect(screen.queryByTestId('material-field-value-long')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /查看全部属性/ }));
    expect(screen.getByTestId('material-field-value-long').textContent).toContain('一段很长的过去');
    fireEvent.click(screen.getByRole('button', { name: '编辑扩展属性' }));
    expect(screen.getByRole('textbox', { name: '尚未决定' })).toBeTruthy();
    expect(screen.getByRole('textbox', { name: '往事' })).toHaveProperty('value', '一段很长的过去。'.repeat(40));
    expect(writeMaterialValues).not.toHaveBeenCalled();
  });

  it('引用属性显示同项目资料名称，普通文本保留原值且不写回引用', async () => {
    const target = 'ent_reference';
    vi.mocked(fetchEntity).mockResolvedValueOnce({ kind: 'ok', entity: { ...PLACE, id: target, name: '丹药铺' } });
    vi.mocked(fetchMaterialValues).mockResolvedValueOnce({ kind: 'ok', value: {
      entity_id: PLACE.id, revision_id: PLACE.revision_id,
      definitions: [definition({ value_type: 'reference', label: '所属势力' }), definition({ id: 'mfield_text', label: '原文' })],
      values: { mfield_1: target, mfield_text: target },
    } });
    render(<MaterialFieldsSection projectId="alpha" entity={PLACE} onEntityReloaded={vi.fn()} defaultExpanded />);
    await waitFor(() => expect(screen.getByTestId('material-field-value-mfield_1').textContent).toBe('丹药铺'));
    expect(fetchEntity).toHaveBeenCalledWith('alpha', target);
    expect(screen.getByTestId('material-field-value-mfield_text').textContent).toBe(target);
    expect(writeMaterialValues).not.toHaveBeenCalled();
  });

  it('引用资料读取失败可重试，不把内部编号当名称展示', async () => {
    vi.mocked(fetchEntity).mockResolvedValueOnce({ kind: 'failed', detail: 'network' });
    vi.mocked(fetchMaterialValues).mockResolvedValueOnce({ kind: 'ok', value: {
      entity_id: PLACE.id, revision_id: PLACE.revision_id,
      definitions: [definition({ value_type: 'reference', label: '所属势力' })],
      values: { mfield_1: 'ent_reference' },
    } });
    render(<MaterialFieldsSection projectId="alpha" entity={PLACE} onEntityReloaded={vi.fn()} defaultExpanded />);
    expect(await screen.findByText('关联资料读取失败')).toBeTruthy();
    expect(screen.getByTestId('material-field-value-mfield_1').textContent).not.toContain('ent_reference');
    vi.mocked(fetchEntity).mockResolvedValueOnce({ kind: 'ok', entity: { ...PLACE, id: 'ent_reference', name: '丹药铺' } });
    fireEvent.click(screen.getByRole('button', { name: '重新读取关联资料' }));
    expect(await screen.findByText('丹药铺')).toBeTruthy();
  });

  it('资料阅读页可默认展开，直接读取值并允许手动收起', async () => {
    render(<MaterialFieldsSection projectId="alpha" entity={PLACE} onEntityReloaded={vi.fn()} defaultExpanded />);
    expect(await screen.findByText('渡船')).toBeTruthy();
    const collapse = screen.getByRole('button', { name: '收起扩展属性' });
    expect(collapse.getAttribute('aria-expanded')).toBe('true');
    fireEvent.click(collapse);
    expect(screen.queryByTestId('material-field-values')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '展开扩展属性' }));
    expect(await screen.findByText('渡船')).toBeTruthy();
  });

  it('默认收起，不读值；展开才读一次', async () => {
    renderSection();

    expect(fetchMaterialValues).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: '展开扩展属性' }));

    await waitFor(() => expect(fetchMaterialValues).toHaveBeenCalledWith('alpha', PLACE.id));
    expect(fetchMaterialFields).toHaveBeenCalledWith('alpha', 'builtin:place');
    expect(screen.getByTestId('material-field-values').textContent).toContain('渡船');
  });

  it('编辑后只提交改过的字段，并把 document_sync 说出来', async () => {
    renderSection();
    fireEvent.click(screen.getByRole('button', { name: '展开扩展属性' }));
    await screen.findByText('渡船');

    fireEvent.click(screen.getByRole('button', { name: '编辑扩展属性' }));
    fireEvent.change(screen.getByLabelText('交通'), { target: { value: '公路' } });
    fireEvent.click(screen.getByRole('button', { name: '保存扩展属性' }));

    await waitFor(() => expect(writeMaterialValues).toHaveBeenCalledWith(
      'alpha', PLACE.id, { mfield_1: '公路' }, 'rev_place_1',
    ));
    expect((await screen.findByRole('status')).textContent).toContain('已保存');
    expect(screen.getByTestId('material-field-value-mfield_1').textContent).toBe('公路');
  });

  it('空文本保存成清除值（不是空串）', async () => {
    renderSection();
    fireEvent.click(screen.getByRole('button', { name: '展开扩展属性' }));
    await screen.findByText('渡船');

    fireEvent.click(screen.getByRole('button', { name: '编辑扩展属性' }));
    fireEvent.change(screen.getByLabelText('交通'), { target: { value: '   ' } });
    fireEvent.click(screen.getByRole('button', { name: '保存扩展属性' }));

    await waitFor(() => expect(writeMaterialValues).toHaveBeenCalledWith(
      'alpha', PLACE.id, { mfield_1: null }, 'rev_place_1',
    ));
  });

  it('数字写法非法时先在本地拦下，不发请求', async () => {
    vi.mocked(fetchMaterialValues).mockResolvedValue({
      kind: 'ok',
      value: {
        entity_id: PLACE.id, revision_id: 'rev_place_1',
        definitions: [definition({ id: 'mfield_2', label: '层级', value_type: 'number' })],
        values: {},
      },
    });
    renderSection();
    fireEvent.click(screen.getByRole('button', { name: '展开扩展属性' }));
    await screen.findByTestId('material-field-value-mfield_2');
    fireEvent.click(screen.getByRole('button', { name: '编辑扩展属性' }));
    const numberDraft = screen.getByLabelText('层级') as HTMLInputElement;
    expect(numberDraft.type).toBe('text');
    expect(numberDraft.inputMode).toBe('decimal');
    fireEvent.change(numberDraft, { target: { value: '1e3' } });
    fireEvent.click(screen.getByRole('button', { name: '保存扩展属性' }));

    expect(await screen.findByRole('alert')).toBeTruthy();
    expect(writeMaterialValues).not.toHaveBeenCalled();
  });

  it('可以把类型里已有的字段加到这条资料上', async () => {
    renderSection();
    fireEvent.click(screen.getByRole('button', { name: '展开扩展属性' }));
    await screen.findByText('渡船');
    fireEvent.click(screen.getByRole('button', { name: '编辑扩展属性' }));

    await chooseOption('添加已有属性', '层级');
    fireEvent.change(screen.getByLabelText('层级'), { target: { value: '0' } });
    fireEvent.click(screen.getByRole('button', { name: '保存扩展属性' }));

    await waitFor(() => expect(writeMaterialValues).toHaveBeenCalledWith(
      'alpha', PLACE.id, { mfield_2: '0' }, 'rev_place_1',
    ));
  });

  it('就地新建一个数字字段（带单位）并加入类型', async () => {
    vi.mocked(createMaterialField).mockResolvedValue({
      kind: 'ok',
      value: definition({ id: 'mfield_9', label: '储量', value_type: 'number', config: { unit: '石' } }),
    });
    renderSection();
    fireEvent.click(screen.getByRole('button', { name: '展开扩展属性' }));
    await screen.findByText('渡船');
    fireEvent.click(screen.getByRole('button', { name: '编辑扩展属性' }));
    fireEvent.click(screen.getByRole('button', { name: '新建属性' }));
    fireEvent.change(screen.getByLabelText('属性名'), { target: { value: '储量' } });
    await chooseOption('属性类型', '数字');
    fireEvent.change(screen.getByLabelText('单位'), { target: { value: '石' } });
    fireEvent.click(screen.getByRole('button', { name: '加入类型' }));

    await waitFor(() => expect(createMaterialField).toHaveBeenCalledWith('alpha', {
      typeKey: 'builtin:place', label: '储量', valueType: 'number', config: { unit: '石' },
    }));
    expect(screen.getByLabelText('储量')).toBeTruthy();
  });

  it('冲突时重新读取并说清楚，不假装保存成功', async () => {
    vi.mocked(writeMaterialValues).mockResolvedValue({
      kind: 'refused', message: 'revision conflict', code: 'revision_conflict',
    });
    renderSection();
    fireEvent.click(screen.getByRole('button', { name: '展开扩展属性' }));
    await screen.findByText('渡船');
    fireEvent.click(screen.getByRole('button', { name: '编辑扩展属性' }));
    fireEvent.change(screen.getByLabelText('交通'), { target: { value: '公路' } });
    fireEvent.click(screen.getByRole('button', { name: '保存扩展属性' }));

    expect((await screen.findByRole('alert')).textContent).toContain('在你编辑期间变了');
    await waitFor(() => expect(fetchMaterialValues).toHaveBeenCalledTimes(2));
  });
});

describe('MaterialFieldsSection 与编辑区协调器（AM03 移交项）', () => {
  it('有未保存输入时切条目要先问作者（协调器看得见这一区是脏的）', async () => {
    __resetMaterialEditCoordinatorForTests();
    __resetMaterialDraftStorageForTests();
    window.localStorage.clear();
    renderSection();
    fireEvent.click(screen.getByRole('button', { name: '展开扩展属性' }));
    await screen.findByText('渡船');
    fireEvent.click(screen.getByRole('button', { name: '编辑扩展属性' }));
    fireEvent.change(screen.getByLabelText('交通'), { target: { value: '公路' } });

    const prompt = vi.fn(async () => 'cancel' as const);
    setLeavePrompt(prompt);
    const choice = await requestLeave('switch-entity');

    expect(prompt).toHaveBeenCalled();
    expect(choice).toBe('cancel');
  });

  it('选「保留草稿」后真落盘，再打开这条资料会恢复', async () => {
    __resetMaterialEditCoordinatorForTests();
    __resetMaterialDraftStorageForTests();
    window.localStorage.clear();
    renderSection();
    fireEvent.click(screen.getByRole('button', { name: '展开扩展属性' }));
    await screen.findByText('渡船');
    fireEvent.click(screen.getByRole('button', { name: '编辑扩展属性' }));
    fireEvent.change(screen.getByLabelText('交通'), { target: { value: '公路' } });

    setLeavePrompt(async () => 'keep' as const);
    expect(await applyLeaveChoice(await requestLeave('switch-entity'))).toBe(true);

    const draft = loadDraft('alpha', PLACE.id, 'material-values');
    expect(draft?.payload.mfield_1).toBe('公路');
    // 值没被写走（保留 ≠ 保存）。
    expect(writeMaterialValues).not.toHaveBeenCalled();

    // 重开这一区：草稿恢复成编辑态并可继续保存。
    cleanup();
    __resetMaterialEditCoordinatorForTests();
    renderSection();
    fireEvent.click(screen.getByRole('button', { name: '展开扩展属性' }));
    expect(await screen.findByLabelText('交通')).toHaveProperty('value', '公路');
    expect(screen.getByText(/已恢复上次保留的扩展属性草稿/)).toBeTruthy();
  });

  it('保存成功后草稿被清掉，不会下次又冒出来', async () => {
    __resetMaterialEditCoordinatorForTests();
    __resetMaterialDraftStorageForTests();
    window.localStorage.clear();
    renderSection();
    fireEvent.click(screen.getByRole('button', { name: '展开扩展属性' }));
    await screen.findByText('渡船');
    fireEvent.click(screen.getByRole('button', { name: '编辑扩展属性' }));
    fireEvent.change(screen.getByLabelText('交通'), { target: { value: '公路' } });
    setLeavePrompt(async () => 'keep' as const);
    await applyLeaveChoice(await requestLeave('switch-entity'));
    expect(loadDraft('alpha', PLACE.id, 'material-values')).not.toBeNull();

    cleanup();
    __resetMaterialEditCoordinatorForTests();
    renderSection();
    fireEvent.click(screen.getByRole('button', { name: '展开扩展属性' }));
    await screen.findByLabelText('交通');
    fireEvent.click(screen.getByRole('button', { name: '保存扩展属性' }));

    await waitFor(() => expect(writeMaterialValues).toHaveBeenCalled());
    await waitFor(() => expect(loadDraft('alpha', PLACE.id, 'material-values')).toBeNull());
  });
});


describe('MaterialFieldsSection 私有字段提升为共享（AM16 收尾）', () => {
  const privateField = () =>
    definition({ id: 'mfield_priv', label: '灵根', owner_entity_id: PLACE.id, is_private: true });

  it('只给“本条目自己的私有字段”摆提升入口', async () => {
    vi.mocked(fetchMaterialValues).mockResolvedValue({
      kind: 'ok',
      value: {
        entity_id: PLACE.id, revision_id: 'rev_place_1',
        definitions: [privateField()], values: { mfield_priv: '天风雷' },
      },
    });
    vi.mocked(fetchMaterialFields).mockResolvedValue({ kind: 'ok', value: [] });
    renderSection();

    fireEvent.click(screen.getByRole('button', { name: '展开扩展属性' }));
    expect(await screen.findByRole('button', { name: '提升灵根为共享字段' })).toBeTruthy();
  });

  it('点提升先看影响面：多少条、样例是谁、不会复制值', async () => {
    vi.mocked(fetchMaterialValues).mockResolvedValue({
      kind: 'ok',
      value: {
        entity_id: PLACE.id, revision_id: 'rev_place_1',
        definitions: [privateField()], values: { mfield_priv: '天风雷' },
      },
    });
    vi.mocked(fetchMaterialFields).mockResolvedValue({ kind: 'ok', value: [] });
    vi.mocked(fetchMaterialFieldPromotionPreview).mockResolvedValue({
      kind: 'ok',
      value: {
        field_id: 'mfield_priv', label: '灵根', type_key: 'builtin:place', status: 'private',
        owner_entity_id: PLACE.id, affected_entry_count: 2, sample_entry_names: ['旧灯塔', '雾港北'],
        keeps_values: true, copies_values: false, field_revision_id: 'mfrev_1',
        preview_hash: 'sha256:promo',
      },
    });
    renderSection();

    fireEvent.click(screen.getByRole('button', { name: '展开扩展属性' }));
    fireEvent.click(await screen.findByRole('button', { name: '提升灵根为共享字段' }));

    const block = await screen.findByTestId('material-field-promotion');
    expect(block.textContent).toContain('另外 2 条资料会看到这个字段');
    expect(block.textContent).toContain('已填的值不会被复制');
    expect(block.textContent).toContain('旧灯塔、雾港北');
    // 只是预览，还没动字段。
    expect(promoteMaterialField).not.toHaveBeenCalled();
  });

  it('确认提升带上字段 revision 与预览指纹，成功后重读并如实说明', async () => {
    vi.mocked(fetchMaterialValues).mockResolvedValue({
      kind: 'ok',
      value: {
        entity_id: PLACE.id, revision_id: 'rev_place_1',
        definitions: [privateField()], values: { mfield_priv: '天风雷' },
      },
    });
    vi.mocked(fetchMaterialFields).mockResolvedValue({ kind: 'ok', value: [] });
    vi.mocked(fetchMaterialFieldPromotionPreview).mockResolvedValue({
      kind: 'ok',
      value: {
        field_id: 'mfield_priv', label: '灵根', type_key: 'builtin:place', status: 'private',
        owner_entity_id: PLACE.id, affected_entry_count: 0, sample_entry_names: [],
        keeps_values: true, copies_values: false, field_revision_id: 'mfrev_1',
        preview_hash: 'sha256:promo',
      },
    });
    vi.mocked(promoteMaterialField).mockResolvedValue({
      kind: 'ok',
      value: definition({ id: 'mfield_priv', is_private: false, owner_entity_id: null }),
    });
    renderSection();

    fireEvent.click(screen.getByRole('button', { name: '展开扩展属性' }));
    fireEvent.click(await screen.findByRole('button', { name: '提升灵根为共享字段' }));
    fireEvent.click(await screen.findByRole('button', { name: '确认提升' }));

    await waitFor(() => expect(promoteMaterialField).toHaveBeenCalledTimes(1));
    expect(vi.mocked(promoteMaterialField).mock.calls[0]?.slice(0, 2)).toEqual(['alpha', 'mfield_priv']);
    expect(vi.mocked(promoteMaterialField).mock.calls[0]?.[2]).toEqual({
      expectedRevisionId: 'mfrev_1',
      previewHash: 'sha256:promo',
    });
    expect(await screen.findByText(/已提升为本类型的共享字段/)).toBeTruthy();
    expect(screen.queryByTestId('material-field-promotion')).toBeNull();
  });
});


describe('MaterialFieldsSection 长文本（AM16 收尾）', () => {
  const LONG = '一'.repeat(80);

  it('读态先给一行预览，点展开看全文，再点收起', async () => {
    vi.mocked(fetchMaterialValues).mockResolvedValue({
      kind: 'ok',
      value: {
        entity_id: PLACE.id, revision_id: 'rev_place_1',
        definitions: [definition({ id: 'mfield_long', label: '小传', value_type: 'long_text' })],
        values: { mfield_long: LONG },
      },
    });
    vi.mocked(fetchMaterialFields).mockResolvedValue({ kind: 'ok', value: [] });
    renderSection();

    fireEvent.click(screen.getByRole('button', { name: '展开扩展属性' }));
    const value = await screen.findByTestId('material-field-value-mfield_long');
    expect(value.textContent).toBe(`${'一'.repeat(60)}…`);

    fireEvent.click(screen.getByRole('button', { name: '展开小传' }));
    expect(screen.getByTestId('material-field-value-mfield_long').textContent).toBe(LONG);

    fireEvent.click(screen.getByRole('button', { name: '收起小传' }));
    expect(screen.getByTestId('material-field-value-mfield_long').textContent).toBe(
      `${'一'.repeat(60)}…`,
    );
  });

  it('短值不摆展开按钮；编辑态用多行输入', async () => {
    vi.mocked(fetchMaterialValues).mockResolvedValue({
      kind: 'ok',
      value: {
        entity_id: PLACE.id, revision_id: 'rev_place_1',
        definitions: [definition({ id: 'mfield_long', label: '小传', value_type: 'long_text' })],
        values: { mfield_long: '很短' },
      },
    });
    vi.mocked(fetchMaterialFields).mockResolvedValue({ kind: 'ok', value: [] });
    renderSection();

    fireEvent.click(screen.getByRole('button', { name: '展开扩展属性' }));
    expect(await screen.findByTestId('material-field-value-mfield_long')).toBeTruthy();
    expect(screen.queryByRole('button', { name: '展开小传' })).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: '编辑扩展属性' }));
    expect((screen.getByLabelText('小传') as HTMLElement).tagName).toBe('TEXTAREA');
  });
});


describe('MaterialFieldsSection 编辑期间定义/值变化（AM16 收尾）', () => {
  it('保存冲突时保留作者输入，并把“变了什么”摆出来', async () => {
    vi.mocked(fetchMaterialValues).mockResolvedValueOnce({
      kind: 'ok',
      value: {
        entity_id: PLACE.id, revision_id: 'rev_place_1',
        definitions: [definition({ id: 'mfield_1', label: '交通' })],
        values: { mfield_1: '渡船' },
      },
    });
    vi.mocked(fetchMaterialFields).mockResolvedValue({ kind: 'ok', value: [] });
    vi.mocked(writeMaterialValues).mockResolvedValue({
      kind: 'refused', message: 'revision_conflict', code: 'revision_conflict',
    });
    // 冲突后重读：服务器那边值变成“渡口”，字段还改了名。
    vi.mocked(fetchMaterialValues).mockResolvedValueOnce({
      kind: 'ok',
      value: {
        entity_id: PLACE.id, revision_id: 'rev_place_2',
        definitions: [definition({ id: 'mfield_1', label: '交通（新）' })],
        values: { mfield_1: '渡口' },
      },
    });
    renderSection();

    fireEvent.click(screen.getByRole('button', { name: '展开扩展属性' }));
    fireEvent.click(await screen.findByRole('button', { name: '编辑扩展属性' }));
    fireEvent.change(screen.getByLabelText('交通'), { target: { value: '渡口（我的）' } });
    fireEvent.click(screen.getByRole('button', { name: '保存扩展属性' }));

    const block = await screen.findByTestId('material-field-conflict');
    expect(block.textContent).toContain('值：交通（新） — 渡船 → 渡口');
    expect(block.textContent).toContain('定义：交通（新） — 改名：交通 → 交通（新）');
    // 作者输入没有被冲掉。
    expect((screen.getByLabelText('交通（新）') as HTMLInputElement).value).toBe('渡口（我的）');
  });

  it('未编辑的字段跟随服务器新值；核对后再保存只发作者改过的那一个', async () => {
    const twoFields = [
      definition({ id: 'mfield_1', label: '交通' }),
      definition({ id: 'mfield_2', label: '气候', sort_order: 2 }),
    ];
    vi.mocked(fetchMaterialValues).mockResolvedValueOnce({
      kind: 'ok',
      value: {
        entity_id: PLACE.id, revision_id: 'rev_place_1',
        definitions: twoFields, values: { mfield_1: '渡船', mfield_2: '旧' },
      },
    });
    vi.mocked(fetchMaterialFields).mockResolvedValue({ kind: 'ok', value: [] });
    vi.mocked(writeMaterialValues)
      .mockResolvedValueOnce({ kind: 'refused', message: 'revision_conflict', code: 'revision_conflict' })
      .mockResolvedValue({
        kind: 'ok',
        value: { entity_id: PLACE.id, revision_id: 'rev_place_3', definitions: twoFields, values: { mfield_1: '作者的值', mfield_2: '新' } },
      });
    vi.mocked(fetchMaterialValues).mockResolvedValueOnce({
      kind: 'ok',
      value: {
        entity_id: PLACE.id, revision_id: 'rev_place_2',
        definitions: twoFields, values: { mfield_1: '渡口', mfield_2: '新' },
      },
    });
    renderSection();

    fireEvent.click(screen.getByRole('button', { name: '展开扩展属性' }));
    fireEvent.click(await screen.findByRole('button', { name: '编辑扩展属性' }));
    fireEvent.change(screen.getByLabelText('交通'), { target: { value: '作者的值' } });
    fireEvent.click(screen.getByRole('button', { name: '保存扩展属性' }));

    await screen.findByTestId('material-field-conflict');
    // 没编辑的那个跟随服务器新值；作者改过的还是作者的。
    expect((screen.getByLabelText('气候') as HTMLInputElement).value).toBe('新');
    expect((screen.getByLabelText('交通') as HTMLInputElement).value).toBe('作者的值');

    fireEvent.click(screen.getByRole('button', { name: '保存扩展属性' }));

    await waitFor(() => expect(writeMaterialValues).toHaveBeenCalledTimes(2));
    const payload = vi.mocked(writeMaterialValues).mock.calls[1]?.[2];
    expect(payload).toEqual({ mfield_1: '作者的值' });
    expect(vi.mocked(writeMaterialValues).mock.calls[1]?.[3]).toBe('rev_place_2');
  });
});


describe('MaterialFieldsSection 的作者类型来源（AM19 全链路）', () => {
  it('投影没给类型时，用价值观照带回的 type_key 去取字段目录', async () => {
    vi.mocked(fetchMaterialValues).mockResolvedValue({
      kind: 'ok',
      value: {
        entity_id: PLACE.id, revision_id: 'rev_place_1',
        type_key: 'mtype_race',
        definitions: [definition({ id: 'mfield_1', label: '交通' })],
        values: { mfield_1: '渡船' },
      },
    });
    vi.mocked(fetchMaterialFields).mockResolvedValue({ kind: 'ok', value: [] });
    renderSection();
    // 这一块默认收起：展开才会读值（也是第一次拿到服务端给作者类型的时机）。
    fireEvent.click(screen.getByRole('button', { name: '展开扩展属性' }));

    await screen.findByTestId('material-field-values');
    await waitFor(() =>
      expect(
        vi.mocked(fetchMaterialFields).mock.calls.some((call) => call[1] === 'mtype_race'),
      ).toBe(true),
    );
  });
});

/**
 * 2026-11-22 审计 P2-7：展开态曾同时出现「编辑扩展属性」与「收起扩展属性」，
 * 两个按钮一个说"改"一个说"收"，作者得先读一遍才知道点哪个。
 */
describe('扩展属性 · 按钮不打架', () => {
  it('展开态只有「收起」，编辑入口在展开后的内容里', async () => {
    render(<MaterialFieldsSection projectId="alpha" entity={PLACE} onEntityReloaded={vi.fn()} defaultExpanded />);
    await screen.findByTestId('material-fields-section');
    const collapse = screen.getByRole('button', { name: '收起扩展属性' });
    expect(collapse.getAttribute('aria-expanded')).toBe('true');
    expect(collapse.getAttribute('aria-controls')).toBe('material-fields-body');
    // 编辑按钮在 body 里，不在页头那一排。
    const edit = screen.getByRole('button', { name: '编辑扩展属性' });
    expect(document.getElementById('material-fields-body')!.contains(edit)).toBe(true);
    expect(collapse.parentElement!.contains(edit)).toBe(false);
  });

  it('没有扩展属性时不显示收起/展开按钮，直接说明为空', async () => {
    vi.mocked(fetchMaterialValues).mockResolvedValue({
      kind: 'ok',
      value: { entity_id: PLACE.id, revision_id: PLACE.revision_id, definitions: [], values: {} },
    });
    vi.mocked(fetchMaterialFields).mockResolvedValue({ kind: 'ok', value: [] });
    render(<MaterialFieldsSection projectId="alpha" entity={PLACE} onEntityReloaded={vi.fn()} defaultExpanded />);
    await screen.findByTestId('material-fields-section');
    expect(screen.queryByRole('button', { name: '收起扩展属性' })).toBeNull();
    expect(screen.queryByRole('button', { name: '展开扩展属性' })).toBeNull();
    expect(await screen.findByText('这条资料还没有扩展属性。')).toBeTruthy();
  });
});
