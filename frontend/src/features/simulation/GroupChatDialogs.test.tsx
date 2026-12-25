import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { GroupChatCreateDialog } from './GroupChatDialogs';
import type { CustomAgent } from '../../services/simulations';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status });
}

function makeAgent(overrides: Partial<CustomAgent> = {}): CustomAgent {
  return {
    agent_id: 'ag_1',
    name: '连续性审校',
    role_kind: 'analyst',
    entity_id: '',
    persona_prompt: '核对时间线。',
    model: '',
    provider_route: '',
    max_requests: 8,
    enabled: true,
    created_at: 1,
    updated_at: 1,
    ...overrides,
  };
}

describe('GroupChatCreateDialog agent selection', () => {
  it('includes default_agent so 1 custom agent + 主执笔 Agent can create a group chat', async () => {
    let createdBody: Record<string, unknown> | null = null;
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith('/simulations/agents')) {
        return json({
          project_id: 'proj-1',
          default_agent: makeAgent({
            agent_id: 'default',
            is_default: true,
            name: '主执笔 Agent',
            role_kind: 'director',
            max_requests: 24,
          }),
          agents: [makeAgent({ agent_id: 'ag_review', name: '连续性审校', role_kind: 'analyst' })],
        });
      }
      if (url.endsWith('/simulations') && init?.method === 'POST') {
        createdBody = JSON.parse(String(init.body ?? '{}')) as Record<string, unknown>;
        return json({ group_id: 'g_new' }, 201);
      }
      return json({});
    }));

    const onCreated = vi.fn();
    render(<GroupChatCreateDialog projectId="proj-1" onClose={vi.fn()} onCreated={onCreated} />);

    const defaultCheckbox = await screen.findByRole('checkbox', { name: '选择 主执笔 Agent' });
    const reviewCheckbox = screen.getByRole('checkbox', { name: '选择 连续性审校' });
    expect(screen.getByText(/主执笔 · 主持/)).toBeTruthy();

    fireEvent.change(screen.getByLabelText('群聊名称'), { target: { value: '二人会诊' } });
    fireEvent.click(defaultCheckbox);
    expect(screen.getByRole('button', { name: '创建群聊' }).hasAttribute('disabled')).toBe(true);
    fireEvent.click(reviewCheckbox);
    fireEvent.click(screen.getByRole('button', { name: '创建群聊' }));

    await waitFor(() => expect(onCreated).toHaveBeenCalledWith('g_new'));
    expect(createdBody).toMatchObject({
      title: '二人会诊',
      room_mode: 'group_chat',
      cast: [
        expect.objectContaining({ actor_id: 'default', name: '主执笔 Agent', role_kind: 'director', max_requests: 24 }),
        expect.objectContaining({ actor_id: 'ag_review', name: '连续性审校', role_kind: 'analyst', max_requests: 8 }),
      ],
    });
  });

  it('filters out disabled custom agents from the candidate list', async () => {
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      if (String(input).endsWith('/simulations/agents')) {
        return json({
          project_id: 'proj-1',
          default_agent: makeAgent({ agent_id: 'default', is_default: true, name: '主执笔 Agent', role_kind: 'director' }),
          agents: [
            makeAgent({ agent_id: 'ag_on', name: '在线审校', enabled: true }),
            makeAgent({ agent_id: 'ag_off', name: '停用编辑', enabled: false }),
          ],
        });
      }
      return json({});
    }));

    render(<GroupChatCreateDialog projectId="proj-1" onClose={vi.fn()} onCreated={vi.fn()} />);
    expect(await screen.findByRole('checkbox', { name: '选择 在线审校' })).toBeTruthy();
    expect(screen.queryByRole('checkbox', { name: '选择 停用编辑' })).toBeNull();
  });

  it('still shows the sole available agent and explains only 1 more is needed', async () => {
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      if (String(input).endsWith('/simulations/agents')) {
        return json({
          project_id: 'proj-1',
          default_agent: makeAgent({ agent_id: 'default', is_default: true, name: '主执笔 Agent', role_kind: 'director' }),
          agents: [],
        });
      }
      return json({});
    }));

    render(<GroupChatCreateDialog projectId="proj-1" onClose={vi.fn()} onCreated={vi.fn()} />);
    expect(await screen.findByRole('checkbox', { name: '选择 主执笔 Agent' })).toBeTruthy();
    expect(screen.getByRole('status').textContent).toContain('再创建');
  });

  it('supplies a fallback entity_id for character agents without a bound entity', async () => {
    let createdBody: Record<string, unknown> | null = null;
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith('/simulations/agents')) {
        return json({
          project_id: 'proj-1',
          agents: [
            makeAgent({ agent_id: 'ag_char', name: '林渡', role_kind: 'character', entity_id: '' }),
            makeAgent({ agent_id: 'ag_critic', name: '节奏编辑', role_kind: 'critic', entity_id: '' }),
          ],
        });
      }
      if (url.endsWith('/simulations') && init?.method === 'POST') {
        createdBody = JSON.parse(String(init.body ?? '{}')) as Record<string, unknown>;
        return json({ group_id: 'g_char' }, 201);
      }
      return json({});
    }));

    render(<GroupChatCreateDialog projectId="proj-1" onClose={vi.fn()} onCreated={vi.fn()} />);
    fireEvent.change(await screen.findByLabelText('群聊名称'), { target: { value: '角色会诊' } });
    fireEvent.click(await screen.findByRole('checkbox', { name: '选择 林渡' }));
    fireEvent.click(screen.getByRole('checkbox', { name: '选择 节奏编辑' }));
    fireEvent.click(screen.getByRole('button', { name: '创建群聊' }));

    await waitFor(() => expect(createdBody).not.toBeNull());
    expect(createdBody).toMatchObject({
      cast: [
        expect.objectContaining({ actor_id: 'ag_char', entity_id: 'ent_ag_char' }),
        expect.objectContaining({ actor_id: 'ag_critic' }),
      ],
    });
  });

  it('shows specialty summary and readable scope tag on candidate cards and forwards allowed_tools', async () => {
    let createdBody: Record<string, unknown> | null = null;
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith('/simulations/agents')) {
        return json({
          project_id: 'proj-1',
          default_agent: makeAgent({
            agent_id: 'default',
            is_default: true,
            name: '小砚',
            role_kind: 'director',
            persona_prompt: '负责核对章节资源与故事资料',
            allowed_tools: [],
          }),
          agents: [
            makeAgent({
              agent_id: 'ag_yi',
              name: '小艺',
              role_kind: 'analyst',
              persona_prompt: '专查代价条款与设定冲突',
              allowed_tools: ['check_continuity'],
            }),
          ],
        });
      }
      if (url.endsWith('/simulations') && init?.method === 'POST') {
        createdBody = JSON.parse(String(init.body ?? '{}')) as Record<string, unknown>;
        return json({ group_id: 'g_relay' }, 201);
      }
      return json({});
    }));

    render(<GroupChatCreateDialog projectId="proj-1" onClose={vi.fn()} onCreated={vi.fn()} />);
    expect(await screen.findByText(/负责核对章节资源与故事资料/)).toBeTruthy();
    expect(screen.getByText(/可读：章节、故事资料、蓝图、连续性/)).toBeTruthy();
    expect(screen.getByText(/专查代价条款与设定冲突/)).toBeTruthy();
    expect(screen.getByText(/可读：连续性/)).toBeTruthy();

    fireEvent.change(screen.getByLabelText('群聊名称'), { target: { value: '核对群' } });
    fireEvent.click(screen.getByRole('checkbox', { name: '选择 小砚' }));
    fireEvent.click(screen.getByRole('checkbox', { name: '选择 小艺' }));
    fireEvent.click(screen.getByRole('button', { name: '创建群聊' }));

    await waitFor(() => expect(createdBody).not.toBeNull());
    expect(createdBody).toMatchObject({
      cast: [
        expect.objectContaining({ actor_id: 'default', allowed_tools: [] }),
        expect.objectContaining({ actor_id: 'ag_yi', allowed_tools: ['check_continuity'] }),
      ],
    });
  });
});
