import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { ProjectSetupDialog } from './ProjectSetupDialog';
import { useProjectSetup } from './useProjectSetup';
import { fetchReadiness } from './service';
import { createProject, claimProject, fetchProjectCatalog, invalidateProjectCatalog } from '../../services/projects';
import type { DesktopBridge } from '../../services/desktop';
import { useSettingsStore } from '../../state/settings';

vi.mock('./service', () => ({ fetchReadiness: vi.fn() }));
vi.mock('../../services/projects', () => ({ createProject: vi.fn(), claimProject: vi.fn(), fetchProjectCatalog: vi.fn(), invalidateProjectCatalog: vi.fn() }));
vi.mock('../settings/SettingsPanel', () => ({ SettingsPanel: ({ onDirtyChange }: { onDirtyChange?: (value: boolean) => void }) => <section aria-label="模型与连接设置"><button onClick={() => onDirtyChange?.(true)}>填入未保存的 AI 配置</button></section> }));

beforeEach(() => {
  vi.clearAllMocks(); localStorage.clear(); delete window.yanxuDesktop;
  useSettingsStore.getState().reset();
  vi.mocked(fetchReadiness).mockResolvedValue({ project_id: 'default', scope: 'setup:default', exists: false, is_implicit: true, name: '', eligible: true, saved_chapter_path: null });
  vi.mocked(fetchProjectCatalog).mockResolvedValue({ kind: 'ok', catalog: { projects: [], unclaimed: [], workspaceRoot: '/real/workspace' } });
});

function mount(id = 'default') {
  const changed = vi.fn(); const switched = vi.fn();
  function Wrapper() {
    const setup = useProjectSetup(id, '/real/workspace');
    return <><button onClick={setup.open}>重新打开初始化</button><ProjectSetupDialog setup={setup} projectId={id} workspaceRoot="/real/workspace" onProjectsChanged={changed} onOpenProject={switched} /></>;
  }
  const view = render(<Wrapper />); return { ...view, changed, switched };
}

it('initializes a real project through a modal and can finish without AI', async () => {
  vi.mocked(createProject).mockResolvedValue({ kind: 'ok', project: { id: 'default', name: '雨夜来信', description: '', isImplicit: false, conversations: 0, documents: 0 } });
  const view = mount();
  await screen.findByRole('dialog', { name: '初始化砚叙' });
  expect(screen.getByText('/real/workspace')).toBeTruthy();
  expect(screen.queryByRole('button', { name: '更改位置…' })).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: '使用此位置' }));
  fireEvent.change(await screen.findByLabelText('作品名称'), { target: { value: '雨夜来信' } });
  expect(screen.queryByLabelText('项目 ID')).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: '创建作品并继续' }));
  await screen.findByRole('heading', { name: '需要 AI 协作吗？' });
  expect(createProject).toHaveBeenCalledWith({ projectId: 'default', name: '雨夜来信', description: '' });
  expect(view.changed).toHaveBeenCalledOnce();
  fireEvent.click(screen.getByRole('button', { name: '先自己写，进入创作' }));
  await waitFor(() => expect(screen.queryByRole('dialog', { name: '初始化砚叙' })).toBeNull());
  expect(JSON.parse(localStorage.getItem('yanxu:project-setup:v1:setup:default')!).status).toBe('completed');
});

it('欢迎页说明 AI 可选，切到作品信息即可输入书名', async () => {
  mount();
  const steps = await screen.findByRole('list', { name: '初始化进度' });
  expect(steps.textContent).toMatch(/AI 协作.*可选/);
  expect(steps.querySelector('[aria-current="step"]')?.textContent).toContain('存储位置');
  const root = screen.getByLabelText('工作区完整路径');
  expect(root.textContent).toBe('/real/workspace');
  expect(root.tabIndex).toBe(0);
  fireEvent.click(screen.getByRole('button', { name: '使用此位置' }));
  expect(document.activeElement).toBe(await screen.findByLabelText('作品名称'));
  expect(steps.querySelector('[aria-current="step"]')?.textContent).toContain('作品信息');
});

it('创建作品的回执未送达时可以直接核对目录，不重复创建', async () => {
  vi.mocked(createProject).mockResolvedValueOnce({ kind: 'failed', detail: 'offline' });
  const view = mount();
  fireEvent.click(await screen.findByRole('button', { name: '使用此位置' }));
  fireEvent.change(await screen.findByLabelText('作品名称'), { target: { value: '秋江' } });
  fireEvent.click(screen.getByRole('button', { name: '创建作品并继续' }));
  const check = await screen.findByRole('button', { name: '核对作品列表' });
  expect(view.changed).not.toHaveBeenCalled();
  expect(screen.queryByRole('button', { name: '创建作品并继续' })).toBeNull();
  vi.mocked(fetchProjectCatalog).mockResolvedValueOnce({
    kind: 'ok', catalog: { projects: [
      { id: 'default', name: '秋江', description: '', isImplicit: false, conversations: 0, documents: 0 },
    ], unclaimed: [], workspaceRoot: '/real/workspace' },
  });
  fireEvent.click(check);
  await screen.findByRole('heading', { name: '需要 AI 协作吗？' });
  expect(invalidateProjectCatalog).toHaveBeenCalled();
  expect(createProject).toHaveBeenCalledTimes(1);
  expect(view.changed).toHaveBeenCalledOnce();
});

it('其他书不能证明作品已保存，保留已填写的文字等待确认', async () => {
  vi.mocked(createProject).mockResolvedValueOnce({ kind: 'failed', detail: 'unconfirmed' });
  mount();
  fireEvent.click(await screen.findByRole('button', { name: '使用此位置' }));
  fireEvent.change(await screen.findByLabelText('作品名称'), { target: { value: '秋江' } });
  fireEvent.click(screen.getByRole('button', { name: '创建作品并继续' }));
  vi.mocked(fetchProjectCatalog).mockResolvedValueOnce({
    kind: 'ok', catalog: { projects: [
      { id: 'another', name: '秋江', description: '', isImplicit: false, conversations: 0, documents: 0 },
    ], unclaimed: [], workspaceRoot: '/real/workspace' },
  });
  fireEvent.click(await screen.findByRole('button', { name: '核对作品列表' }));
  await screen.findByText(/尚未找到/);
  expect((screen.getByLabelText('作品名称') as HTMLInputElement).value).toBe('秋江');
  expect(screen.queryByRole('heading', { name: '需要 AI 协作吗？' })).toBeNull();
  expect(createProject).toHaveBeenCalledTimes(1);
});

it('does not auto-open for configured projects, but allows an explicit reopen', async () => {
  vi.mocked(fetchReadiness).mockResolvedValue({ project_id: 'default', scope: 'setup:named', exists: true, is_implicit: false, name: '已有作品', eligible: true, saved_chapter_path: null });
  mount();
  await waitFor(() => expect(fetchReadiness).toHaveBeenCalled());
  expect(screen.queryByRole('dialog')).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: '重新打开初始化' }));
  await screen.findByRole('dialog', { name: '初始化砚叙' });
});

it('新工作区的空白占位项目用起名提示，不让作者误以为自己已有稿件', async () => {
  vi.mocked(fetchReadiness).mockResolvedValue({
    project_id: 'default', scope: 'setup:blank', exists: true, is_implicit: true,
    name: 'Untitled Story', eligible: true, saved_chapter_path: null,
  });
  mount();
  fireEvent.click(await screen.findByRole('button', { name: '使用此位置' }));
  expect(await screen.findByRole('heading', { name: '给作品起个名字' })).toBeTruthy();
  expect(screen.queryByText(/原有文稿/)).toBeNull();
});

it('names an existing implicit project rather than creating a replacement', async () => {
  vi.mocked(fetchReadiness).mockResolvedValue({ project_id: 'default', scope: 'setup:legacy', exists: true, is_implicit: true, name: 'Untitled Story', eligible: false, saved_chapter_path: null });
  vi.mocked(claimProject).mockResolvedValue({ kind: 'ok', project: { id: 'default', name: '旧稿', description: '', isImplicit: false, conversations: 3, documents: 5 } });
  mount();
  fireEvent.click(await screen.findByRole('button', { name: '使用此位置' }));
  fireEvent.change(await screen.findByLabelText('作品名称'), { target: { value: '旧稿' } });
  fireEvent.click(screen.getByRole('button', { name: '保存名称并继续' }));
  await screen.findByRole('heading', { name: '需要 AI 协作吗？' });
  expect(claimProject).toHaveBeenCalledWith('default', { name: '旧稿', description: '' });
  expect(createProject).not.toHaveBeenCalled();
});

it('preserves read failures as errors, not a blank-project create form', async () => {
  vi.mocked(fetchReadiness).mockRejectedValue(new Error('作品状态暂时无法读取，请重试。'));
  mount();
  await act(async () => {});
  expect(screen.queryByRole('dialog')).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: '重新打开初始化' }));
  await screen.findByText('作品状态暂时无法读取，请重试。');
  expect(screen.queryByLabelText('作品名称')).toBeNull();
  expect(createProject).not.toHaveBeenCalled();
});

it('opens an existing project only after the explicit selection action', async () => {
  vi.mocked(fetchProjectCatalog).mockResolvedValue({ kind: 'ok', catalog: { projects: [{ id: 'existing', name: '已有故事', description: '', isImplicit: false, conversations: 1, documents: 2 }], unclaimed: [] } });
  const view = mount();
  fireEvent.click(await screen.findByRole('button', { name: '使用此位置' }));
  await screen.findByText('已有故事');
  expect(view.switched).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', { name: '打开这本作品' }));
  expect(view.switched).toHaveBeenCalledWith('existing');
  expect(createProject).not.toHaveBeenCalled();
});

it('does not show a create form when the catalog is unavailable', async () => {
  vi.mocked(fetchProjectCatalog).mockResolvedValue({ kind: 'failed', detail: 'offline' });
  mount();
  fireEvent.click(await screen.findByRole('button', { name: '使用此位置' }));
  await screen.findByText('作品列表暂时无法读取，请重试。');
  expect(screen.queryByLabelText('作品名称')).toBeNull();
  expect(screen.getByRole('button', { name: '创建作品并继续' })).toHaveProperty('disabled', true);
  expect(createProject).not.toHaveBeenCalled();
});

it('桌面工作区切换回执丢失时提示核对位置，避免把旧路径当成确认结果', async () => {
  window.yanxuDesktop = { isDesktop: true, switchWorkspace: vi.fn().mockRejectedValue(new Error('IPC closed')) } as unknown as DesktopBridge;
  mount();
  fireEvent.click(await screen.findByRole('button', { name: '更改位置…' }));
  await screen.findByText(/无法确认.*切换.*核对/);
  expect(screen.queryByText(/工作区保持不变/)).toBeNull();
  expect(createProject).not.toHaveBeenCalled();
});

it('reuses the desktop folder picker and preserves the original path on cancellation', async () => {
  const picker = vi.fn(async () => ({ kind: 'canceled', status: {} }));
  window.yanxuDesktop = { isDesktop: true, switchWorkspace: picker } as unknown as DesktopBridge;
  mount();
  fireEvent.click(await screen.findByRole('button', { name: '更改位置…' }));
  await screen.findByText('已取消，存储位置没有改变。');
  expect(picker).toHaveBeenCalledOnce();
  expect(screen.getByText('/real/workspace')).toBeTruthy();
  expect(createProject).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', { name: '使用此位置' }));
  expect(screen.queryByText('已取消，存储位置没有改变。')).toBeNull();
});

it('requires an explicit discard before leaving a dirty AI form and blocks closing during save', async () => {
  vi.mocked(fetchReadiness).mockResolvedValue({ project_id: 'default', scope: 'setup:configured', exists: true, is_implicit: false, name: '作品', eligible: false, saved_chapter_path: null });
  mount();
  fireEvent.click(screen.getByRole('button', { name: '重新打开初始化' }));
  fireEvent.click(await screen.findByRole('button', { name: '使用此位置' }));
  fireEvent.click(screen.getByRole('button', { name: '继续' }));
  fireEvent.click(screen.getByRole('button', { name: '现在配置 AI' }));
  fireEvent.click(await screen.findByRole('button', { name: '填入未保存的 AI 配置' }));
  act(() => useSettingsStore.setState({ projectId: 'default', saving: true }));
  expect(screen.getByRole('button', { name: '关闭初始化' })).toHaveProperty('disabled', true);
  act(() => useSettingsStore.setState({ saving: false }));
  fireEvent.click(screen.getByRole('button', { name: '关闭初始化' }));
  await screen.findByRole('alertdialog', { name: '未保存的 AI 配置' });
  expect(screen.getByRole('dialog', { name: '初始化砚叙' })).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: '放弃未保存配置并关闭' }));
  await waitFor(() => expect(screen.queryByRole('dialog', { name: '初始化砚叙' })).toBeNull());
});
