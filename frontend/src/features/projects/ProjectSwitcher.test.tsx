import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  claimProject,
  createProject,
  deleteProject,
  fetchProjectCatalog,
  type ProjectCatalog,
} from '../../services/projects';
import { ProjectSwitcher } from './ProjectSwitcher';

vi.mock('../../services/projects', () => ({
  fetchProjectCatalog: vi.fn(),
  // 2026-11-23 第三轮审计 P3：写之后要作废短时去重窗口，mock 也得有它。
  invalidateProjectCatalog: vi.fn(),
  createProject: vi.fn(),
  claimProject: vi.fn(),
  deleteProject: vi.fn(),
}));

/**
 * 附录 A 三帧的合同：
 * 1. 两个数字来自服务端目录 —— 不是“当前分页有几条”；
 * 2. 「未命名项目」只能认领/命名，**不能删**；
 * 3. 删除要作者把项目名打一遍，服务端那一步还要求 `confirm=true`。
 */
const catalog: ProjectCatalog = {
  projects: [
    { id: 'default', name: '决裂之后的小说', description: '', isImplicit: false, conversations: 4, documents: 4 },
    { id: 'rainy-letters', name: '雨夜的三封信', description: '', isImplicit: false, conversations: 12, documents: 31 },
  ],
  unclaimed: [{ id: 'legacy', hasStoryData: true, conversations: 4, documents: 0 }],
  workspaceRoot: '/Users/author/Documents/Yanxu Story',
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(fetchProjectCatalog).mockResolvedValue({ kind: 'ok', catalog });
});

function mount(over = {}) {
  const props = { currentProjectId: 'default', onClose: vi.fn(), onSwitched: vi.fn(), onChanged: vi.fn(), ...over };
  render(<ProjectSwitcher {...props} />);
  return props;
}

describe('ProjectSwitcher', () => {
  it('retries a failed catalog without closing or writing projects', async () => {
    vi.mocked(fetchProjectCatalog).mockResolvedValueOnce({ kind: 'failed', detail: '离线' });
    mount();
    await screen.findByRole('alert');
    fireEvent.click(screen.getByRole('button', { name: '重新读取项目' }));
    await screen.findByText('雨夜的三封信');
    expect(fetchProjectCatalog).toHaveBeenCalledTimes(2);
    expect(createProject).not.toHaveBeenCalled();
    expect(deleteProject).not.toHaveBeenCalled();
  });

  it('lists projects with the server’s own counts and marks the current one', async () => {
    mount();
    await screen.findByText('雨夜的三封信');
    expect(screen.getByText('4 个对话 · 4 份文稿')).toBeTruthy();
    expect(screen.getByText('12 个对话 · 31 份文稿')).toBeTruthy();
    expect(screen.getByText('（当前）')).toBeTruthy();
  });

  it('switches by handing the chosen project id outward', async () => {
    const props = mount();
    await screen.findByText('雨夜的三封信');

    const list = screen.getByRole('listbox', { name: '已有项目' });
    const option = within(list).getByRole('option', { name: /雨夜的三封信/ });
    fireEvent.click(option);
    expect(props.onSwitched).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: '切换项目' }));
    expect(props.onSwitched).toHaveBeenCalledWith('rainy-letters');
  });

  it('associates project ID guidance with its field', async () => {
    mount();
    await screen.findByText('雨夜的三封信');
    fireEvent.click(screen.getByRole('button', { name: '新建项目' }));

    const field = screen.getByLabelText('项目编号');
    const descriptionId = field.getAttribute('aria-describedby');
    expect(descriptionId).toBeTruthy();
    expect(document.getElementById(descriptionId ?? '')?.textContent).toContain('最多 64 个字符');
  });

  it('shows which workspace a new project will be created in', async () => {
    mount();
    await screen.findByText('雨夜的三封信');
    fireEvent.click(screen.getByRole('button', { name: '新建项目' }));

    const line = await screen.findByTestId('new-project-workspace');
    expect(line.textContent).toContain('/Users/author/Documents/Yanxu Story');
    // 项目隔离的保证说在上面那句正文里，不再在小字里重复一遍。
    expect(screen.getByText(/和当前项目完全分开/)).toBeTruthy();
  });

  it('closes the project modal on Escape and returns through its owner callback', async () => {
    const props = mount();
    await screen.findByText('雨夜的三封信');

    fireEvent.keyDown(screen.getByRole('dialog', { name: '项目切换器' }), { key: 'Escape' });
    expect(props.onClose).toHaveBeenCalledTimes(1);
  });

  it('offers the unclaimed project as a claim, not as a deletable project', async () => {
    vi.mocked(claimProject).mockResolvedValue({
      kind: 'ok',
      project: { id: 'legacy', name: '老稿子', description: '', isImplicit: false, conversations: 4, documents: 0 },
    });
    mount();
    const unclaimed = await screen.findByTestId('unclaimed-projects');

    // 未命名项目那一栏里没有「删除」；只有认领。
    expect(within(unclaimed).queryByRole('button', { name: /删除/ })).toBeNull();
    fireEvent.change(within(unclaimed).getByLabelText('认领 legacy：项目名称'), { target: { value: '老稿子' } });
    fireEvent.click(within(unclaimed).getByRole('button', { name: '认领' }));

    await waitFor(() => expect(claimProject).toHaveBeenCalledWith('legacy', { name: '老稿子' }));
    expect((await screen.findByTestId('project-notice')).textContent).toContain('已认领');
  });

  it('tells the three id states apart when creating a project', async () => {
    vi.mocked(createProject).mockResolvedValue({
      kind: 'ok',
      project: { id: 'third', name: '第三本', description: '', isImplicit: false, conversations: 0, documents: 0 },
    });
    mount();
    await screen.findByText('雨夜的三封信');
    fireEvent.click(screen.getByRole('button', { name: '新建项目' }));

    const idInput = screen.getByLabelText('项目编号');
    fireEvent.change(screen.getByLabelText('项目名称'), { target: { value: '第三本' } });

    fireEvent.change(idInput, { target: { value: 'not ok!' } });
    expect(screen.getByTestId('project-id-state').textContent).toContain('请以英文字母或数字开头');

    fireEvent.change(idInput, { target: { value: 'rainy-letters' } });
    expect(screen.getByTestId('project-id-state').textContent).toContain('已有项目使用编号');
    expect((screen.getByRole('button', { name: '创建项目' }) as HTMLButtonElement).disabled).toBe(true);

    fireEvent.change(idInput, { target: { value: 'legacy' } });
    expect(screen.getByTestId('project-id-state').textContent).toContain('会接手未命名项目');

    fireEvent.change(idInput, { target: { value: 'third' } });
    expect(screen.getByTestId('project-id-state').textContent).toContain('可用');
    fireEvent.click(screen.getByRole('button', { name: '创建项目' }));
    await waitFor(() => expect(createProject).toHaveBeenCalledWith({
      projectId: 'third', name: '第三本', description: '',
    }));
  });

  it('requires the project name to be typed before deleting, and asks the server with confirm', async () => {
    vi.mocked(deleteProject).mockResolvedValue({ kind: 'ok' });
    mount();
    await screen.findByText('雨夜的三封信');
    fireEvent.click(within(screen.getByRole('listbox', { name: '已有项目' })).getByRole('option', { name: /雨夜的三封信/ }));
    fireEvent.click(screen.getByRole('button', { name: '删除项目 雨夜的三封信' }));

    const dialog = screen.getByTestId('delete-project');
    expect(dialog.textContent).toContain('不能撤销，也没有回收站');
    const confirm = within(dialog).getByRole('button', { name: '删除项目' }) as HTMLButtonElement;
    expect(confirm.disabled).toBe(true);

    fireEvent.change(within(dialog).getByLabelText('输入项目名称以确认'), { target: { value: '雨夜的三封信' } });
    expect(confirm.disabled).toBe(false);
    fireEvent.click(confirm);

    await waitFor(() => expect(deleteProject).toHaveBeenCalledWith('rainy-letters'));
    expect((await screen.findByTestId('project-notice')).textContent).toContain('已删除');
  });

  it('replaces the project list with the delete confirmation so the prompt stays visible', async () => {
    mount();
    await screen.findByText('雨夜的三封信');
    fireEvent.click(within(screen.getByRole('listbox', { name: '已有项目' })).getByRole('option', { name: /雨夜的三封信/ }));
    fireEvent.click(screen.getByRole('button', { name: '删除项目 雨夜的三封信' }));

    expect(await screen.findByRole('alertdialog', { name: '删除项目确认' })).toBeTruthy();
    expect(screen.queryByRole('listbox', { name: '已有项目' })).toBeNull();
  });

  it('repeats the server’s refusal instead of pretending the delete happened', async () => {
    vi.mocked(deleteProject).mockResolvedValue({
      kind: 'refused', message: 'default project cannot be deleted',
    });
    mount();
    await screen.findByText('雨夜的三封信');
    fireEvent.click(within(screen.getByRole('listbox', { name: '已有项目' })).getByRole('option', { name: /雨夜的三封信/ }));
    fireEvent.click(screen.getByRole('button', { name: '删除项目 雨夜的三封信' }));
    const dialog = screen.getByTestId('delete-project');
    fireEvent.change(within(dialog).getByLabelText('输入项目名称以确认'), { target: { value: '雨夜的三封信' } });
    fireEvent.click(within(dialog).getByRole('button', { name: '删除项目' }));

    await waitFor(() => expect(within(dialog).getByRole('alert').textContent).toContain('cannot be deleted'));
  });

  it('auto-generates a valid ASCII project_id when creating with only a Chinese name', async () => {
    vi.mocked(createProject).mockResolvedValue({
      kind: 'ok',
      project: {
        id: 'proj-auto-1',
        name: '雾夜长河',
        description: '',
        isImplicit: false,
        conversations: 0,
        documents: 0,
      },
    });
    mount();
    await screen.findByText('雨夜的三封信');
    fireEvent.click(screen.getByRole('button', { name: '新建项目' }));
    const form = await screen.findByTestId('new-project');
    fireEvent.change(within(form).getByLabelText('项目名称'), { target: { value: '雾夜长河' } });
    fireEvent.click(within(form).getByRole('button', { name: '创建项目' }));

    await waitFor(() => expect(createProject).toHaveBeenCalled());
    const arg = vi.mocked(createProject).mock.calls[0][0];
    expect(arg.name).toBe('雾夜长河');
    expect(arg.projectId).toMatch(/^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/);
  });
});
