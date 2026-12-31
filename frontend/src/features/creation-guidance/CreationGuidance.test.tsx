import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { CreationGuidance } from './CreationGuidance';
import { readCreationGuide, updateCreationGuide, readGuideOperation, type CreationGuide } from './service';
import { useAgentStore } from '../../state/agent';

vi.mock('./service', async (importOriginal) => ({
  ...await importOriginal<typeof import('./service')>(),
  readCreationGuide: vi.fn(), updateCreationGuide: vi.fn(), readGuideOperation: vi.fn(),
}));
const initial: CreationGuide = {
  project_id: 'alpha', instance: 'instance1', eligible: true, phase: 'exploring', fingerprint: 'f1',
  control: { version: 0, status: 'idle', skipped: [], source_book_revision_id: null, target_chapter_id: null },
  facts: { manuscript: 'absent', materials: false, book_alignment: 'empty' },
  blueprint: { scope_key: 'book', draft_id: null, draft_revision: null, adopted_revision_id: null, content_hash: 'hash', source_changed: false },
  chapter: null,
};

beforeEach(() => {
  vi.resetAllMocks();
  useAgentStore.getState().reset();
  vi.mocked(readCreationGuide).mockResolvedValue({ kind: 'ok', value: initial });
});

describe('聊天中的新作品起步', () => {
  it('未启动的会话不提供常驻按钮，也不自动创建内容', async () => {
    const { container } = render(<CreationGuidance projectId="alpha" sessionId="s1" onOpenBlueprint={vi.fn()} />);
    await act(async () => {});
    expect(container.textContent).toBe('');
    expect(updateCreationGuide).not.toHaveBeenCalled();
    expect(useAgentStore.getState().composerRequest).toBeNull();
  });

  it('首页没有会话时不读取、不新增起步区', () => {
    const { container } = render(<CreationGuidance projectId="alpha" sessionId={null} onOpenBlueprint={vi.fn()} />);
    expect(container.textContent).toBe('');
    expect(readCreationGuide).not.toHaveBeenCalled();
  });

  it('未参与的聊天读取失败保持安静；已参与的流程可只读重试', async () => {
    vi.mocked(readCreationGuide).mockResolvedValueOnce({ kind: 'failed' });
    const quiet = render(<CreationGuidance projectId="alpha" sessionId="s1" />);
    await act(async () => {});
    expect(quiet.container.textContent).toBe('');
    quiet.unmount();
    const active: CreationGuide = { ...initial, control: { ...initial.control!, status: 'active', version: 1 } };
    vi.mocked(readCreationGuide).mockResolvedValueOnce({ kind: 'ok', value: active })
      .mockResolvedValueOnce({ kind: 'failed' }).mockResolvedValue({ kind: 'ok', value: active });
    const view = render(<CreationGuidance projectId="alpha" sessionId="s1" />);
    await screen.findByTestId('creation-guide-toggle');
    fireEvent.focus(window);
    await screen.findByText(/暂时无法确认作品已有内容/);
    fireEvent.click(screen.getByRole('button', { name: '重新核对起步状态' }));
    await screen.findByTestId('creation-guide-toggle');
    view.unmount();
    vi.mocked(readCreationGuide).mockResolvedValue({ kind: 'unsupported' });
    const { container } = render(<CreationGuidance projectId="alpha" sessionId="s1" />);
    await act(async () => {});
    expect(container.textContent).toBe('');
  });

  it('已存在旧稿且没有活跃引导时保持安静', async () => {
    vi.mocked(readCreationGuide).mockResolvedValue({ kind: 'ok', value: { ...initial, eligible: false, phase: 'existing_work' } });
    const { container } = render(<CreationGuidance projectId="alpha" sessionId="s1" onOpenBlueprint={vi.fn()} />);
    await act(async () => {});
    expect(container.textContent).toBe('');
  });

  it('草案入口绑定全书和具体提案，只有导航没有采用请求', async () => {
    vi.mocked(readCreationGuide).mockResolvedValue({ kind: 'ok', value: {
      ...initial, phase: 'blueprint_review', control: { ...initial.control!, status: 'active', version: 1 },
      blueprint: { ...initial.blueprint, draft_id: 'proposal1' },
    } });
    const open = vi.fn();
    render(<CreationGuidance projectId="alpha" sessionId="s1" onOpenBlueprint={open} />);
    fireEvent.click(await screen.findByTestId('creation-guide-toggle'));
    fireEvent.click(await screen.findByRole('button', { name: '查看蓝图草案' }));
    expect(open).toHaveBeenCalledWith({ scopeKey: 'book', draftId: 'proposal1' });
    expect(updateCreationGuide).not.toHaveBeenCalled();
  });

  it('整理资料绑定真实采用版本，但预填请求不包含保存授权', async () => {
    const value: CreationGuide = { ...initial, eligible: false, phase: 'materials_discussion',
      control: { ...initial.control!, status: 'active', version: 1 },
      blueprint: { ...initial.blueprint, adopted_revision_id: 'book-v1' } };
    vi.mocked(readCreationGuide).mockResolvedValue({ kind: 'ok', value });
    vi.mocked(updateCreationGuide).mockResolvedValue({ kind: 'ok' });
    render(<CreationGuidance projectId="alpha" sessionId="s1" onOpenBlueprint={vi.fn()} />);
    fireEvent.click(await screen.findByTestId('creation-guide-toggle'));
    fireEvent.click(await screen.findByRole('button', { name: '整理资料清单' }));
    await waitFor(() => expect(updateCreationGuide).toHaveBeenCalledWith('alpha', expect.objectContaining({
      session_id: 's1', action: 'use_current_blueprint', expected_version: 1, book_revision_id: 'book-v1',
    })));
    await waitFor(() => expect(useAgentStore.getState().composerRequest?.text).toContain('先别保存'));
    expect(useAgentStore.getState().composerRequest?.text).toContain('【拟新增】');
    expect(useAgentStore.getState().composerRequest?.text).toContain('【未定】');
  });

  it('暂停只改变提示控制状态，结果未知先核对原操作', async () => {
    vi.mocked(readCreationGuide).mockResolvedValue({ kind: 'ok', value: {
      ...initial, control: { ...initial.control!, version: 1, status: 'active' },
    } });
    vi.mocked(updateCreationGuide).mockResolvedValue({ kind: 'unknown' });
    vi.mocked(readGuideOperation).mockResolvedValue({ kind: 'ok', applied: true });
    render(<CreationGuidance projectId="alpha" sessionId="s1" onOpenBlueprint={vi.fn()} />);
    fireEvent.click(await screen.findByTestId('creation-guide-toggle'));
    fireEvent.click(await screen.findByRole('button', { name: '暂停起步引导' }));
    await screen.findByText(/暂时无法确认引导操作/);
    fireEvent.click(screen.getByRole('button', { name: '核对引导操作' }));
    await waitFor(() => expect(readGuideOperation).toHaveBeenCalled());
    expect(updateCreationGuide).toHaveBeenCalledTimes(1);
    expect(useAgentStore.getState().pending).toEqual({});
  });

  it('切项目后的迟到读取不出现，也不预填其他作品', async () => {
    let resolve!: (value: Awaited<ReturnType<typeof readCreationGuide>>) => void;
    vi.mocked(readCreationGuide).mockImplementationOnce(() => new Promise(r => { resolve = r; }));
    const view = render(<CreationGuidance projectId="alpha" sessionId="s1" onOpenBlueprint={vi.fn()} />);
    vi.mocked(readCreationGuide).mockResolvedValue({ kind: 'unsupported' });
    view.rerender(<CreationGuidance projectId="beta" sessionId="s2" onOpenBlueprint={vi.fn()} />);
    await act(async () => { resolve({ kind: 'ok', value: initial }); });
    expect(screen.queryByRole('button', { name: '梳理新作品' })).toBeNull();
    expect(useAgentStore.getState().composerRequest).toBeNull();
  });
});

it('作者可以选定当前目标章，首章草案入口绑定该章而不是列表第一章', async () => {
  vi.mocked(readCreationGuide).mockResolvedValue({ kind: 'ok', value: {
    ...initial, eligible: false, phase: 'chapter_planning',
    control: { ...initial.control!, status: 'active', version: 3 },
    chapter: { id: 'chosen', adopted_revision_id: null, alignment: 'empty', draft_id: 'chapter-proposal' },
  } });
  const open = vi.fn();
  render(<CreationGuidance projectId="alpha" sessionId="s1" currentChapterId="other"
    onOpenBlueprint={open} />);
  fireEvent.click(await screen.findByTestId('creation-guide-toggle'));
    fireEvent.click(await screen.findByRole('button', { name: '查看首章蓝图草案' }));
  expect(open).toHaveBeenCalledWith({ scopeKey: 'chapter:chosen', draftId: 'chapter-proposal' });
  expect(screen.getByRole('button', { name: '选用当前目标章' })).toBeTruthy();
});

it('开篇准备就绪后交给原正文工作流，不直接发送或保存', async () => {
  vi.mocked(readCreationGuide).mockResolvedValue({ kind: 'ok', value: {
    ...initial, eligible: false, phase: 'ready_to_write',
    control: { ...initial.control!, status: 'active', version: 3 },
    chapter: { id: 'chosen', adopted_revision_id: 'chapter-v1', alignment: 'adopted' },
  } });
  const draft = vi.fn();
  render(<CreationGuidance projectId="alpha" sessionId="s1" onRequestDraft={draft} />);
  fireEvent.click(await screen.findByTestId('creation-guide-toggle'));
    fireEvent.click(await screen.findByRole('button', { name: '起草正文草稿' }));
  expect(draft).toHaveBeenCalledWith('chosen');
  expect(updateCreationGuide).not.toHaveBeenCalled();
});

it('引导操作未知后，即使状态读取失败也保留核对入口', async () => {
  vi.mocked(readCreationGuide).mockResolvedValueOnce({ kind: 'ok', value: {
    ...initial, control: { ...initial.control!, version: 1, status: 'active' },
  } }).mockResolvedValue({ kind: 'failed' });
  vi.mocked(updateCreationGuide).mockResolvedValue({ kind: 'unknown' });
  render(<CreationGuidance projectId="alpha" sessionId="s1" />);
  fireEvent.click(await screen.findByTestId('creation-guide-toggle'));
    fireEvent.click(await screen.findByRole('button', { name: '暂停起步引导' }));
  await screen.findByRole('button', { name: '核对引导操作' });
  fireEvent.focus(window);
  await screen.findByText(/暂时无法确认作品已有内容/);
  expect(screen.getByRole('button', { name: '核对引导操作' })).toBeTruthy();
});

it('未启动引导的新作品和普通聊天不常驻起步广告', async () => {
  const { container } = render(<CreationGuidance projectId="alpha" sessionId="s1" />);
  await act(async () => {});
  expect(container.textContent).toBe('');
  expect(screen.queryByText(/有一个故事想法/)).toBeNull();
  expect(updateCreationGuide).not.toHaveBeenCalled();
});

it('主动进入起步后默认收起动作，只有作者展开才展示', async () => {
  vi.mocked(readCreationGuide).mockResolvedValue({ kind: 'ok', value: {
    ...initial, control: { ...initial.control!, version: 1, status: 'active' },
  } });
  render(<CreationGuidance projectId="alpha" sessionId="s1" onOpenBlueprint={vi.fn()} />);
  const details = await screen.findByTestId('creation-guide-details');
  expect(details.hasAttribute('open')).toBe(false);
  expect(updateCreationGuide).not.toHaveBeenCalled();
  fireEvent.click(screen.getByTestId('creation-guide-toggle'));
  expect(details.hasAttribute('open')).toBe(true);
  expect(screen.getByRole('button', { name: '保存为蓝图草案' })).toBeTruthy();
  expect(screen.getByRole('button', { name: '写全书大纲' })).toBeTruthy();
});

it('暂停引导后退出常驻区域，恢复入口留在显式命令里', async () => {
  vi.mocked(readCreationGuide).mockResolvedValue({ kind: 'ok', value: {
    ...initial, control: { ...initial.control!, version: 2, status: 'paused' },
  } });
  const { container } = render(<CreationGuidance projectId="alpha" sessionId="s1" />);
  await act(async () => {});
  expect(container.textContent).toBe('');
});
