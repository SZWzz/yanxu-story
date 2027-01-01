import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { DefaultAgentQuickCard } from './DefaultAgentQuickCard';
import * as simulations from '../../services/simulations';
import { getDefaultNewChatAgent, setDefaultNewChatAgent } from '../../state/chatDefaults';

function roster(id = 'alpha') {
  return {
    project_id: id,
    default_agent: { name: '主执笔', agent_id: 'default', soul_md: '保留对白的停顿' } as simulations.CustomAgent,
    agents: [
      { project_id: id, agent_id: 'editor', name: '潮汐编辑', enabled: true },
      { project_id: id, agent_id: 'retired', name: '已停用的编辑', enabled: false },
      { project_id: 'elsewhere', agent_id: 'wrong', name: '其他项目的编辑', enabled: true },
    ] as simulations.CustomAgent[],
  };
}

beforeEach(() => {
  vi.spyOn(simulations, 'fetchCustomAgents').mockImplementation(async id => ({ kind: 'ok', value: roster(id) }));
  vi.spyOn(simulations, 'fetchAgent').mockResolvedValue({ kind: 'failed', detail: 'offline' });
});
afterEach(() => {
  cleanup();
  window.localStorage.clear();
  vi.restoreAllMocks();
});

const select = () => screen.getByRole('combobox', { name: '新建对话默认智能体' }) as HTMLSelectElement;
const mode = (name: string) => screen.getByRole('tab', { name });

it('只使用同一作品的可用智能体，切换作品时独立保留授权和选择', async () => {
  const { rerender } = render(<DefaultAgentQuickCard projectId="alpha" />);
  await screen.findByText('保留对白的停顿');
  expect(simulations.fetchAgent).not.toHaveBeenCalled();
  const options = within(select());
  expect(options.queryByRole('option', { name: '其他项目的编辑' })).toBeNull();
  expect(options.queryByRole('option', { name: '已停用的编辑' })).toBeNull();
  fireEvent.change(select(), { target: { value: 'editor' } });
  fireEvent.click(mode('完全访问权限'));
  expect(getDefaultNewChatAgent('alpha')).toBe('editor');
  expect(mode('完全访问权限').getAttribute('aria-selected')).toBe('true');
  rerender(<DefaultAgentQuickCard projectId="beta" />);
  await screen.findByText('保留对白的停顿');
  expect(mode('帮我批准').getAttribute('aria-selected')).toBe('true');
  expect(select().value).toBe('');
  fireEvent.click(mode('请求批准'));
  rerender(<DefaultAgentQuickCard projectId="alpha" />);
  await screen.findByText('保留对白的停顿');
  expect(mode('完全访问权限').getAttribute('aria-selected')).toBe('true');
  expect(select().value).toBe('editor');
});

it('名单不属于当前作品时保留原选择，重试成功后再显示本项目详情', async () => {
  setDefaultNewChatAgent('alpha', 'editor');
  vi.mocked(simulations.fetchCustomAgents).mockResolvedValueOnce({ kind: 'ok', value: roster('beta') });
  render(<DefaultAgentQuickCard projectId="alpha" />);
  expect((await screen.findByRole('alert')).textContent).toMatch(/智能体/);
  expect(select().disabled).toBe(true);
  expect(screen.queryByText('保留对白的停顿')).toBeNull();
  expect(getDefaultNewChatAgent('alpha')).toBe('editor');
  fireEvent.click(screen.getByRole('button', { name: '重新读取' }));
  await screen.findByText('保留对白的停顿');
  expect(select().value).toBe('editor');
  expect(select().disabled).toBe(false);
});

it('失效的选择有明确提示，作者可改回主执笔', async () => {
  setDefaultNewChatAgent('alpha', 'retired');
  render(<DefaultAgentQuickCard projectId="alpha" />);
  await waitFor(() => expect(select().selectedOptions[0]?.textContent).toContain('不可用'));
  expect(select().value).toBe('retired');
  fireEvent.change(select(), { target: { value: '' } });
  expect(getDefaultNewChatAgent('alpha')).toBeNull();
});

it('重新读取只刷新本卡，读取失败时下拉菜单不再展示旧名单', async () => {
  setDefaultNewChatAgent('alpha', 'editor');
  render(<DefaultAgentQuickCard projectId="alpha" />);
  await screen.findByText('保留对白的停顿');
  vi.mocked(simulations.fetchCustomAgents).mockResolvedValueOnce({ kind: 'failed', detail: 'offline' });
  fireEvent(window, new Event(simulations.SIMULATIONS_CHANGED_EVENT));
  await screen.findByRole('alert');
  expect(select().value).toBe('editor');
  expect(within(select()).queryByRole('option', { name: '潮汐编辑' })).toBeNull();
  expect(select().selectedOptions[0]?.textContent).toMatch(/未能核对/);
  const broadcast = vi.fn();
  window.addEventListener(simulations.SIMULATIONS_CHANGED_EVENT, broadcast);
  try {
    fireEvent.click(screen.getByRole('button', { name: '重新读取' }));
    await screen.findByText('保留对白的停顿');
    expect(select().selectedOptions[0]?.textContent).toBe('潮汐编辑');
    expect(broadcast).not.toHaveBeenCalled();
  } finally {
    window.removeEventListener(simulations.SIMULATIONS_CHANGED_EVENT, broadcast);
  }
});

it('没有编号、没有名字和重复编号的记录不能设为对话默认值', async () => {
  const list = roster();
  const agent = list.agents[0]!;
  list.agents.push(
    { ...agent, agent_id: ' ', name: '无编号' },
    { ...agent, agent_id: 'blank', name: '' },
    { ...agent, name: '重复编号' },
  );
  vi.mocked(simulations.fetchCustomAgents).mockResolvedValueOnce({ kind: 'ok', value: list });
  render(<DefaultAgentQuickCard projectId="alpha" />);
  await screen.findByText('保留对白的停顿');
  expect(Array.from(select().options, option => option.value)).toEqual(['', 'editor']);
});

it('旧版完全访问不跨项目生效，并在设置中解释如何重新选用', async () => {
  window.localStorage.setItem('storyide.defaultAuthorizationMode.v1', 'full');
  render(<DefaultAgentQuickCard projectId="alpha" />);
  expect(await screen.findByText(/旧版.*完全访问权限/)).toBeTruthy();
  expect(mode('请求批准').getAttribute('aria-selected')).toBe('true');
  fireEvent.click(mode('完全访问权限'));
  expect(screen.queryByText(/旧版.*完全访问权限/)).toBeNull();
  expect(window.localStorage.getItem('storyide.defaultAuthorizationMode.v2.alpha')).toBe('full');
});
