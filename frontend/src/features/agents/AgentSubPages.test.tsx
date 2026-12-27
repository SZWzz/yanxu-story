import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AgentEnvironmentSubPage, AgentMemorySubPage } from './AgentSubPages';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status });
}

describe('AgentSubPages error and race guards', () => {
  it('shows a retryable error instead of hanging when environment load fails', async () => {
    let calls = 0;
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        if (String(input).endsWith('/environment')) {
          calls += 1;
          if (calls === 1) return json({ detail: 'boom' }, 500);
          return json({
            project_id: 'proj-1',
            agent_id: 'ag_1',
            is_default: false,
            relative_path: '.storyide/agents/ag_1',
            absolute_path: '/vault/.storyide/agents/ag_1',
            soul_bytes: 12,
            memory_files: 1,
            memory_bytes: 32,
            facts_count: 0,
            private_skills_count: 0,
            skills_files: 0,
            skills_bytes: 0,
            workspace_files: 0,
            workspace_bytes: 0,
          });
        }
        return json({});
      }),
    );

    render(<AgentEnvironmentSubPage projectId="proj-1" agentId="ag_1" onNotice={vi.fn()} />);

    expect(await screen.findByRole('alert')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '重试' }));
    expect(await screen.findByText('/vault/.storyide/agents/ag_1')).toBeTruthy();
  });

  it('reports clear-memory failure and ignores stale memory responses across agent switches', async () => {
    const deferred: { resolve: ((res: Response) => void) | null } = { resolve: null };
    const onNotice = vi.fn();

    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = init?.method ?? 'GET';
        if (url.includes('/agents/ag_1/memory') && method === 'GET') {
          return new Promise<Response>((resolve) => { deferred.resolve = resolve; });
        }
        if (url.includes('/agents/ag_2/memory/clear') && method === 'POST') {
          return json({ detail: 'disk locked' }, 500);
        }
        if (url.includes('/agents/ag_2/memory') && method === 'GET') {
          return json({ project_id: 'proj-1', agent_id: 'ag_2', working_md: '第二个智能体', facts: [] });
        }
        return json({});
      }),
    );

    const { rerender } = render(<AgentMemorySubPage projectId="proj-1" agentId="ag_1" onNotice={onNotice} />);
    rerender(<AgentMemorySubPage projectId="proj-1" agentId="ag_2" onNotice={onNotice} />);

    await waitFor(() => {
      expect((screen.getByLabelText('独立工作记忆') as HTMLTextAreaElement).value).toBe('第二个智能体');
    });

    deferred.resolve?.(json({ project_id: 'proj-1', agent_id: 'ag_1', working_md: '过期数据', facts: [] }));
    await Promise.resolve();
    expect((screen.getByLabelText('独立工作记忆') as HTMLTextAreaElement).value).toBe('第二个智能体');

    fireEvent.click(screen.getByRole('button', { name: '清空记忆' }));
    fireEvent.click(screen.getByRole('button', { name: '确认清空' }));
    await waitFor(() => {
      expect(onNotice).toHaveBeenCalledWith(expect.stringContaining('清空失败'));
    });
  });

  it('hides the no-op working.md editor for the default writer agent and explains project story memory (W2D-T6)', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => json({ project_id: 'proj-1', agent_id: 'default', working_md: '', facts: [] })),
    );
    render(<AgentMemorySubPage projectId="proj-1" agentId="default" isDefault onNotice={vi.fn()} />);

    expect(await screen.findByRole('heading', { name: '使用项目故事记忆' })).toBeTruthy();
    expect(screen.queryByLabelText('独立工作记忆')).toBeNull();
  });
});
