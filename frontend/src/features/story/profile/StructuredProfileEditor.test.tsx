import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type { StoryEntityRow } from '../../../services/story';
import { MATERIAL_READ_EXPAND_LIMIT } from '../material-library/materialPresentation';
import {
  __resetMaterialEditCoordinatorForTests,
  applyLeaveChoice,
  requestLeave,
  setLeavePrompt,
} from '../material-editing/materialEditCoordinator';
import { __resetMaterialDraftStorageForTests, loadDraft } from '../material-editing/materialDrafts';
import { StructuredProfileEditor } from './StructuredProfileEditor';

const FIELDS = [
  { id: 'environment', label: '环境', maxLength: 2000, placeholder: '描述气候、地貌与日常环境' },
  { id: 'access_limits', label: '进入限制', maxLength: 2000, placeholder: '说明进入条件' },
] as const;

const PLACE: StoryEntityRow = {
  id: 'ent_place', project_id: 'alpha', kind: 'place', name: '雾港', summary: '港口北侧的灯塔',
  aliases: [], status: 'active', metadata: {}, revision_id: 'rev_place_1', source_stamp: null,
  created_at: '', updated_at: '',
};

type Profile = { environment?: string; access_limits?: string };

function renderEditor(
  profile: Profile,
  patch: (p: Profile) => void = () => {},
  revisionId: string = PLACE.revision_id,
) {
  const fetchProfile = vi.fn(async (_projectId: string, entityId: string) => ({
    kind: 'ok' as const,
    profile: { entity_id: entityId, profile, revision_id: revisionId },
  }));
  const patchProfile = vi.fn(async (_projectId: string, _entityId: string, next: Profile) => {
    patch(next);
    return {
      kind: 'ok' as const,
      profile: { entity_id: PLACE.id, profile: next, revision_id: 'rev_place_2' },
    };
  });
  render(
    <StructuredProfileEditor<Profile>
      projectId="alpha"
      entity={PLACE}
      title="地点档案"
      description="描述环境、特征与进入限制。"
      saveLabel="保存地点档案"
      fields={FIELDS}
      fetchProfile={fetchProfile}
      patchProfile={patchProfile}
      onEntityReloaded={vi.fn()}
    />,
  );
  return { fetchProfile, patchProfile };
}

describe('StructuredProfileEditor 阅读态优先', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('同一资料刷新失败时继续显示可编辑草稿', async () => {
    const props = {
      projectId: 'alpha', title: '地点档案', description: '环境', saveLabel: '保存地点档案', fields: FIELDS,
      onEntityReloaded: vi.fn(), patchProfile: vi.fn(),
      fetchProfile: vi.fn().mockResolvedValueOnce({
        kind: 'ok', profile: { entity_id: PLACE.id, revision_id: PLACE.revision_id, profile: { environment: '海雾' } },
      }).mockResolvedValueOnce({ kind: 'failed', detail: '最新档案读取失败' }),
    };
    const { rerender } = render(<StructuredProfileEditor<Profile> {...props} entity={PLACE} />);
    fireEvent.click(await screen.findByRole('button', { name: '编辑' }));
    fireEvent.change(screen.getByRole('textbox', { name: '环境' }), { target: { value: '临海' } });
    rerender(<StructuredProfileEditor<Profile> {...props} entity={{ ...PLACE, revision_id: 'new' }} />);
    await screen.findByText(/最新档案读取失败/);
    expect(screen.queryByRole('textbox', { name: '环境' })).toHaveProperty('value', '临海');
    expect(screen.getByRole('textbox', { name: '环境' })).toHaveProperty('disabled', false);
    expect(props.fetchProfile).toHaveBeenCalledTimes(2);
  });

  it('阅读态把版面留给档案内容，填写说明在进入编辑后显示', async () => {
    renderEditor({ environment: '常年海雾' });
    expect(await screen.findByText('常年海雾')).toBeTruthy();
    expect(screen.queryByText('描述环境、特征与进入限制。')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '编辑' }));
    expect(screen.getByText('描述环境、特征与进入限制。')).toBeTruthy();
  });

  it('空档案只留一个「补充档案」入口，不摆空字段', async () => {
    renderEditor({});

    expect(await screen.findByRole('button', { name: '补充档案' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: '编辑' })).toBeNull();
    expect(screen.queryByRole('textbox')).toBeNull();
  });

  it('已填字段直接可读，空字段隐藏，且不显示填写率', async () => {
    renderEditor({ environment: '常年海雾' });

    expect(await screen.findByText('常年海雾')).toBeTruthy();
    expect(screen.getByText('环境')).toBeTruthy();
    expect(screen.queryByText('进入限制')).toBeNull();
    expect(screen.queryByRole('textbox')).toBeNull();
    // 阅读态不显示 0/2000 这类填写计数。
    expect(screen.queryByText(/\/2000$/)).toBeNull();
  });

  it('进入编辑态后仍然包含全部可选字段（含空字段）', async () => {
    renderEditor({ environment: '常年海雾' });

    fireEvent.click(await screen.findByRole('button', { name: '编辑' }));

    const environment = await screen.findByRole('textbox', { name: '环境' });
    expect(environment).toHaveProperty('value', '常年海雾');
    expect(environment.classList.contains('textarea')).toBe(true);
    expect(screen.getByRole('textbox', { name: '进入限制' })).toHaveProperty('value', '');
  });

  it('从空档案进入编辑态也能填任意字段并保存', async () => {
    const saved: Profile[] = [];
    const { patchProfile } = renderEditor({}, (next) => saved.push(next));

    fireEvent.click(await screen.findByRole('button', { name: '补充档案' }));
    fireEvent.change(await screen.findByRole('textbox', { name: '进入限制' }), {
      target: { value: '守塔人通行' },
    });
    fireEvent.click(screen.getByRole('button', { name: '保存地点档案' }));

    await waitFor(() => expect(patchProfile).toHaveBeenCalledTimes(1));
    expect(saved).toEqual([{ access_limits: '守塔人通行' }]);
  });

  it('超长中文文本阅读态默认折叠，展开后完整可读', async () => {
    const longText = '雾'.repeat(MATERIAL_READ_EXPAND_LIMIT + 40);
    renderEditor({ environment: longText });

    const collapsed = await screen.findByTestId('profile-read-environment');
    expect(collapsed.textContent).not.toBe(longText);

    fireEvent.click(screen.getByRole('button', { name: '展开环境' }));

    expect(screen.getByTestId('profile-read-environment').textContent).toBe(longText);
    expect(screen.getByRole('button', { name: '收起环境' })).toBeTruthy();
  });

  it('短文本不显示展开控件', async () => {
    renderEditor({ environment: '常年海雾' });

    expect(await screen.findByText('常年海雾')).toBeTruthy();
    expect(screen.queryByRole('button', { name: /展开/ })).toBeNull();
  });

  it('取消编辑回到阅读态，不把草稿写回服务器', async () => {
    const { patchProfile } = renderEditor({ environment: '常年海雾' });

    fireEvent.click(await screen.findByRole('button', { name: '编辑' }));
    fireEvent.change(screen.getByRole('textbox', { name: '环境' }), { target: { value: '改了' } });
    fireEvent.click(screen.getByRole('button', { name: '取消编辑' }));

    expect(await screen.findByText('常年海雾')).toBeTruthy();
    expect(screen.queryByRole('textbox')).toBeNull();
    expect(patchProfile).not.toHaveBeenCalled();
  });
});

describe('StructuredProfileEditor 草稿（AM03）', () => {
  beforeEach(() => {
    __resetMaterialEditCoordinatorForTests();
    __resetMaterialDraftStorageForTests();
    window.localStorage.clear();
  });

  it('作者选「保留草稿」后真落盘，再打开这条资料时恢复并可继续保存', async () => {
    const { patchProfile } = renderEditor({ environment: '常年海雾' });
    fireEvent.click(await screen.findByRole('button', { name: '编辑' }));
    fireEvent.change(await screen.findByRole('textbox', { name: '环境' }), {
      target: { value: '季节性海雾' },
    });

    setLeavePrompt(async () => 'keep');
    expect(await requestLeave('switch-entity')).toBe('keep');
    expect(await applyLeaveChoice('keep')).toBe(true);

    expect(loadDraft('alpha', PLACE.id, 'profile')?.payload).toEqual({ environment: '季节性海雾' });
    expect(patchProfile).not.toHaveBeenCalled();

    cleanup();
    renderEditor({ environment: '常年海雾' });

    expect(await screen.findByRole('textbox', { name: '环境' })).toHaveProperty('value', '季节性海雾');
    expect(screen.getByText(/已恢复上次保留的地点档案草稿/)).toBeTruthy();
  });

  it('草稿的基线和服务器对不上时要求显式重基线，不悄悄覆盖', async () => {
    renderEditor({ environment: '常年海雾' });
    fireEvent.click(await screen.findByRole('button', { name: '编辑' }));
    fireEvent.change(await screen.findByRole('textbox', { name: '环境' }), {
      target: { value: '季节性海雾' },
    });
    setLeavePrompt(async () => 'keep');
    await applyLeaveChoice(await requestLeave('switch-entity'));

    cleanup();
    // 服务器那边已经往前走了一版：草稿必须显式重基线，不能被当成当前版本直接保存。
    renderEditor({ environment: '常年海雾' }, () => {}, 'rev_place_2');

    expect(await screen.findByRole('textbox', { name: '环境' })).toHaveProperty('value', '季节性海雾');
    expect(screen.getByText(/资料版本已变化；保留的草稿仍可编辑/)).toBeTruthy();
    expect(await screen.findByRole('button', { name: '使用最新版本并保留草稿' })).toBeTruthy();
  });
});
