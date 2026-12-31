import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  createMaterialEntry,
  createMaterialType,
  fetchMaterialTypes,
  patchMaterialType,
} from '../../../services/storyMaterials';
import { MaterialTypeManager } from './MaterialTypeManager';

async function chooseOption(field: string, option: string) {
  fireEvent.click(screen.getByRole('button', { name: new RegExp(field) }));
  fireEvent.click(await screen.findByRole('option', { name: option }));
}

vi.mock('../../../services/storyMaterials', () => ({
  fetchMaterialTypes: vi.fn(),
  createMaterialType: vi.fn(),
  patchMaterialType: vi.fn(),
  createMaterialEntry: vi.fn(),
}));

function type(over: Record<string, unknown> = {}) {
  return {
    id: 'mtype_1',
    label: '种族',
    base_kind: 'generic',
    active: true,
    revision_id: 'mtreev_1',
    sort_order: 1,
    icon: null,
    color_token: null,
    is_builtin: false,
    ...over,
  };
}

const BUILTIN = type({ id: 'builtin:place', label: '地点', base_kind: 'place', is_builtin: true, revision_id: '' });

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(fetchMaterialTypes).mockResolvedValue({ kind: 'ok', value: [BUILTIN, type()] });
  vi.mocked(createMaterialType).mockResolvedValue({ kind: 'ok', value: type({ id: 'mtype_2', label: '门派' }) });
  vi.mocked(patchMaterialType).mockResolvedValue({ kind: 'ok', value: type({ label: '族群', icon: null, color_token: null }) });
  vi.mocked(createMaterialEntry).mockResolvedValue({
    kind: 'ok',
    value: { id: 'ent_new', kind: 'generic', type_id: 'mtype_1', model_policy: 'author_only' },
  });
});

describe('MaterialTypeManager', () => {
  it('列出预设与自定义；预设只能看', async () => {
    render(<MaterialTypeManager projectId="alpha" />);

    expect(await screen.findByText('种族')).toBeTruthy();
    expect(screen.getByRole('button', { name: '改名种族' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: '改名地点' })).toBeNull();
    expect(screen.getByText(/预设类型（1 类）/)).toBeTruthy();
  });

  it('只填一个类型名就能建（默认普通资料），不要求先配字段', async () => {
    render(<MaterialTypeManager projectId="alpha" />);
    await screen.findByText('种族');

    fireEvent.click(screen.getByRole('button', { name: '新建类型' }));
    fireEvent.change(screen.getByLabelText('类型名称'), { target: { value: '门派' } });
    fireEvent.click(screen.getByRole('button', { name: '保存类型' }));

    await waitFor(() => expect(createMaterialType).toHaveBeenCalledWith('alpha', '门派', 'generic'));
  });

  it('同名被拒时在表单里就地说明', async () => {
    vi.mocked(createMaterialType).mockResolvedValue({
      kind: 'refused', message: 'type label is taken: 种族', code: 'type_name_taken',
    });
    render(<MaterialTypeManager projectId="alpha" />);
    await screen.findByText('种族');

    fireEvent.click(screen.getByRole('button', { name: '新建类型' }));
    fireEvent.change(screen.getByLabelText('类型名称'), { target: { value: '种族' } });
    fireEvent.click(screen.getByRole('button', { name: '保存类型' }));

    expect(await screen.findByRole('alert')).toHaveProperty('textContent', '这个名字已经用过了。');
    // 表单还开着，作者可以直接改名重试。
    expect(screen.getByTestId('material-type-editor')).toBeTruthy();
  });

  it('高级选项里显式选预设才会派生', async () => {
    render(<MaterialTypeManager projectId="alpha" />);
    await screen.findByText('种族');

    fireEvent.click(screen.getByRole('button', { name: '新建类型' }));
    fireEvent.click(screen.getByRole('button', { name: '高级：基于某个预设' }));
    await chooseOption('基础类型', '人物');
    fireEvent.change(screen.getByLabelText('类型名称'), { target: { value: '反派头目' } });
    fireEvent.click(screen.getByRole('button', { name: '保存类型' }));

    await waitFor(() => expect(createMaterialType).toHaveBeenCalledWith('alpha', '反派头目', 'character'));
  });

  it('改名用这一行的 revision，并在成功后重新读一遍目录', async () => {
    const onChanged = vi.fn();
    render(<MaterialTypeManager projectId="alpha" onChanged={onChanged} />);
    await screen.findByText('种族');

    fireEvent.click(screen.getByRole('button', { name: '改名种族' }));
    fireEvent.change(screen.getByLabelText('类型名称'), { target: { value: '族群' } });
    fireEvent.click(screen.getByRole('button', { name: '保存类型' }));

    await waitFor(() => expect(patchMaterialType).toHaveBeenCalledWith(
      'alpha', 'mtype_1', { label: '族群', icon: null, color_token: null }, 'mtreev_1',
    ));
    await waitFor(() => expect(fetchMaterialTypes).toHaveBeenCalledTimes(2));
    expect(onChanged).toHaveBeenCalled();
  });

  it('停用与「显示停用的」开关', async () => {
    render(<MaterialTypeManager projectId="alpha" />);
    await screen.findByText('种族');

    fireEvent.click(screen.getByRole('button', { name: '停用种族' }));
    await waitFor(() => expect(patchMaterialType).toHaveBeenCalledWith(
      'alpha', 'mtype_1', { active: false }, 'mtreev_1',
    ));

    vi.mocked(fetchMaterialTypes).mockClear();
    fireEvent.click(screen.getByRole('checkbox', { name: '显示停用的' }));
    await waitFor(() => expect(fetchMaterialTypes).toHaveBeenCalledWith(
      'alpha', { includeInactive: true },
    ));
  });

  it('目录读不到时如实说，不摆一个空目录', async () => {
    vi.mocked(fetchMaterialTypes).mockResolvedValue({ kind: 'failed', detail: 'network' });
    render(<MaterialTypeManager projectId="alpha" />);

    expect(await screen.findByRole('alert')).toHaveProperty('textContent', '连接中断，请检查网络或写作服务是否已启动');
  });

  it('用自定义类型直接建条目：只填名字，建好后交给容器打开', async () => {
    const onCreated = vi.fn();
    render(<MaterialTypeManager projectId="alpha" onCreated={onCreated} />);
    await screen.findByText('种族');

    fireEvent.click(screen.getByRole('button', { name: '用种族新建资料' }));
    fireEvent.change(screen.getByLabelText('资料名称'), { target: { value: '龙族' } });
    fireEvent.click(screen.getByRole('button', { name: '新建资料' }));

    await waitFor(() => expect(createMaterialEntry).toHaveBeenCalledWith('alpha', 'mtype_1', '龙族'));
    expect(onCreated).toHaveBeenCalledWith('ent_new');
    expect(screen.queryByTestId('material-entry-creator')).toBeNull();
    expect((await screen.findByRole('status')).textContent).toContain('已新建「龙族」');
  });

  it('停用的类型不摆“新建资料”入口', async () => {
    vi.mocked(fetchMaterialTypes).mockResolvedValue({
      kind: 'ok', value: [BUILTIN, type({ active: false })],
    });
    render(<MaterialTypeManager projectId="alpha" />);
    await screen.findByText('种族');

    expect(screen.queryByRole('button', { name: '用种族新建资料' })).toBeNull();
    expect(screen.getByRole('button', { name: '启用种族' })).toBeTruthy();
  });

  it('类型已停用（服务端拒绝）时就地说明，不假装建成', async () => {
    vi.mocked(createMaterialEntry).mockResolvedValue({
      kind: 'refused', message: 'material type is inactive', code: 'type_inactive',
    });
    render(<MaterialTypeManager projectId="alpha" />);
    await screen.findByText('种族');

    fireEvent.click(screen.getByRole('button', { name: '用种族新建资料' }));
    fireEvent.change(screen.getByLabelText('资料名称'), { target: { value: '龙族' } });
    fireEvent.click(screen.getByRole('button', { name: '新建资料' }));

    expect((await screen.findByRole('status')).textContent).toContain('已停用');
  });
});


describe('MaterialTypeManager 的图标与颜色（AM15 收尾）', () => {
  it('改名时把挑好的图标/颜色一起 patch，并带类型自己的 revision', async () => {
    vi.mocked(fetchMaterialTypes).mockResolvedValue({
      kind: 'ok',
      value: [
        {
          id: 'mtype_x', label: '种族', base_kind: 'generic', active: true,
          revision_id: 'treev_1', sort_order: 1, icon: null, color_token: null, is_builtin: false,
        },
      ],
    });
    vi.mocked(patchMaterialType).mockResolvedValue({
      kind: 'ok',
      value: {
        id: 'mtype_x', label: '种族', base_kind: 'generic', active: true,
        revision_id: 'treev_2', sort_order: 1, icon: 'star', color_token: 'green', is_builtin: false,
      },
    });
    render(<MaterialTypeManager projectId="alpha" />);
    await screen.findByText('种族');

    fireEvent.click(screen.getByRole('button', { name: '改名种族' }));
    await chooseOption('类型图标', '重点');
    await chooseOption('类型颜色', '绿');
    fireEvent.click(screen.getByRole('button', { name: '保存类型' }));

    await waitFor(() => expect(patchMaterialType).toHaveBeenCalledTimes(1));
    expect(vi.mocked(patchMaterialType).mock.calls[0]?.slice(0, 3)).toEqual([
      'alpha',
      'mtype_x',
      { label: '种族', icon: 'star', color_token: 'green' },
    ]);
    expect(vi.mocked(patchMaterialType).mock.calls[0]?.[3]).toBe('treev_1');
  });
});
