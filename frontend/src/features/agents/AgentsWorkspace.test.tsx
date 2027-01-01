import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AgentsWorkspace } from './AgentsWorkspace';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status });
}

describe('AgentsWorkspace L1/L2/L3 drill-down', () => {
  it('模型目录在等待时仍能读取本书智能体，切换作品立即清除旧身份', async () => {
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith('/simulations/providers')) return new Promise<Response>(() => {});
      if (url.endsWith('/simulations/agents')) {
        const first = url.includes('/projects/alpha/');
        return jsonResponse({
          project_id: first ? 'alpha' : 'beta',
          agents: [{ agent_id: 'consultant', name: first ? '渡口顾问' : '长安顾问', role_kind: 'analyst' }],
        });
      }
      if (url.includes('/entities')) return jsonResponse({ entities: [] });
      return jsonResponse({});
    }));
    const props = { onChatWithAgent: vi.fn() };
    const { rerender } = render(<AgentsWorkspace projectId="alpha" {...props} />);
    expect(await screen.findByRole('button', { name: /渡口顾问/ })).toBeTruthy();
    rerender(<AgentsWorkspace projectId="beta" {...props} />);
    expect(screen.queryByText('渡口顾问')).toBeNull();
    expect(await screen.findByRole('button', { name: /长安顾问/ })).toBeTruthy();
  });

  it('lets an existing project expert opt out of automatic invitations while keeping their specialties', async () => {
    let agent = { agent_id: 'team', name: '顾问', role_kind: 'analyst' };
    const patches: unknown[] = [];
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith('/simulations/agents')) return jsonResponse({ project_id: 'p', agents: [agent] });
      if (url.endsWith('/simulations/agents/team') && init?.method === 'PATCH') {
        const patch = JSON.parse(String(init.body));
        patches.push(patch);
        agent = { ...agent, ...patch };
        return jsonResponse(agent);
      }
      if (url.endsWith('/simulations/capabilities')) {
        return jsonResponse({ tools: [], styles: [], approval_modes: [], avatar_colors: [] });
      }
      if (url.endsWith('/simulations/providers')) return jsonResponse({ providers: [] });
      if (url.includes('/entities')) return jsonResponse({ entities: [] });
      return jsonResponse({});
    }));
    render(<AgentsWorkspace projectId="p" projectName="灯塔" onChatWithAgent={vi.fn()} />);
    fireEvent.click(await screen.findByRole('button', { name: /顾问/ }));
    fireEvent.click(await screen.findByRole('button', { name: /角色定位/ }));
    const auto = screen.getByRole('checkbox', { name: '允许自动参与' }) as HTMLInputElement;
    expect(auto.checked).toBe(true);
    fireEvent.click(auto);
    fireEvent.change(screen.getByRole('textbox', { name: '擅长领域' }), { target: { value: '人物， 悬疑、人物' } });
    fireEvent.click(screen.getByRole('button', { name: '保存协作偏好' }));
    await waitFor(() => expect(patches).toEqual([{ specialties: ['人物', '悬疑'], auto_participate: false }]));
    expect((screen.getByRole('checkbox', { name: '允许自动参与' }) as HTMLInputElement).checked).toBe(false);
    expect(screen.getByText(/仍可点名/)).toBeTruthy();
  });

  it('drills L1 -> L2 -> L3 for model provider selection, isolated memory, skills, environment, and chat', async () => {
    const onChatWithAgent = vi.fn();
    const onOpenSettings = vi.fn();
    let agent = {
      project_id: 'proj-1',
      agent_id: 'ag_1',
      name: '连续性审校员',
      role_kind: 'analyst',
      avatar_color: 'green',
      response_style: 'default',
      entity_id: '',
      persona_prompt: '核查时间线漏洞。',
      model: '',
      provider_route: '',
      approval_mode: 'inherit',
      allowed_tools: ['read_chapters'],
      enabled_skills: [],
      enabled_plugins: [],
      max_requests: 8,
      max_output_tokens: null,
      max_consecutive_turns: 3,
      verifier_id: '',
      created_at: 1,
      updated_at: 1,
    };
    let facts: Array<{ id: string; text: string; kind: string; created_at: number }> = [];

    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = init?.method ?? 'GET';
        if (url.endsWith('/simulations/agents') && method === 'GET') {
          return jsonResponse({ project_id: 'proj-1', agents: [agent] });
        }
        if (url.endsWith('/simulations/agents/ag_1') && method === 'PATCH') {
          const patch = JSON.parse(String(init?.body ?? '{}')) as Record<string, unknown>;
          agent = { ...agent, ...patch, updated_at: 2 };
          return jsonResponse(agent);
        }
        if (url.endsWith('/simulations/providers')) {
          return jsonResponse({
            project_id: 'proj-1',
            default_provider: 'deepseek',
            default_model: 'deepseek-chat',
            providers: [
              {
                id: 'deepseek',
                label: 'DeepSeek',
                base_url: 'https://api.deepseek.com/v1',
                default_model: 'deepseek-chat',
                configured: true,
                has_api_key: true,
                disabled: false,
                is_project_default: true,
              },
              {
                id: 'openai',
                label: 'OpenAI',
                base_url: 'https://api.openai.com/v1',
                default_model: 'gpt-4.1',
                configured: true,
                has_api_key: true,
                disabled: false,
                is_project_default: false,
              },
            ],
          });
        }
        if (url.endsWith('/simulations/capabilities')) {
          return jsonResponse({
            project_id: 'proj-1',
            tools: [{ id: 'read_chapters', label: '读取章节正文', description: '只读' }],
            styles: [{ id: 'default', label: '默认' }, { id: 'critical', label: '批判审校' }],
            approval_modes: [{ id: 'inherit', label: '沿用默认', description: '跟随项目' }],
            avatar_colors: ['accent', 'green'],
          });
        }
        if (url.endsWith('/simulations/agents/ag_1/memory') && method === 'GET') {
          return jsonResponse({ project_id: 'proj-1', agent_id: 'ag_1', working_md: '私有笔记', facts });
        }
        if (url.endsWith('/simulations/agents/ag_1/memory/facts') && method === 'POST') {
          const body = JSON.parse(String(init?.body ?? '{}')) as { text: string; kind?: string };
          const row = { id: 'f1', text: body.text, kind: body.kind ?? 'constraint', created_at: 1 };
          facts = [row];
          return jsonResponse(row, 201);
        }
        if (url.endsWith('/simulations/agents/ag_1/skills') && method === 'GET') {
          return jsonResponse({ project_id: 'proj-1', agent_id: 'ag_1', skills: [] });
        }
        if (url.endsWith('/simulations/agents/ag_1/environment')) {
          return jsonResponse({
            project_id: 'proj-1',
            agent_id: 'ag_1',
            is_default: false,
            relative_path: '.storyide/agents/ag_1',
            absolute_path: '/vault/.storyide/agents/ag_1',
            soul_bytes: 24,
            memory_files: 2,
            memory_bytes: 120,
            facts_count: facts.length,
            private_skills_count: 0,
            skills_files: 0,
            skills_bytes: 0,
            workspace_files: 0,
            workspace_bytes: 0,
            total_bytes: 144,
          });
        }
        if (url.includes('/entities')) return jsonResponse({ entities: [] });
        if (url.includes('/settings/skills')) return jsonResponse({ catalog: { skills: [] } });
        if (url.endsWith('/plugins')) return jsonResponse({ plugins: [] });
        if (url.includes('/model-settings')) {
          return jsonResponse({ settings: { provider: 'deepseek', model: 'deepseek-chat' } });
        }
        return jsonResponse({});
      }),
    );

    render(
      <AgentsWorkspace
        projectId="proj-1"
        projectName="长安夜雪"
        onChatWithAgent={onChatWithAgent}
        onOpenSettings={onOpenSettings}
      />,
    );

    // L1 -> L2
    expect(await screen.findByText('主执笔')).toBeTruthy();
    fireEvent.click(await screen.findByRole('button', { name: /连续性审校员/ }));
    expect(await screen.findByRole('heading', { name: '连续性审校员' })).toBeTruthy();
    expect(screen.getByText('运行环境')).toBeTruthy();

    // L2 -> L3 AI 模型 (clean agent-scoped picker, never embeds SettingsPanel or calls onOpenSettings!)
    fireEvent.click(screen.getByRole('button', { name: /AI 模型/ }));
    expect(await screen.findByText('为该智能体选择模型')).toBeTruthy();
    expect(screen.queryByTestId('settings-panel')).toBeNull();
    expect(onOpenSettings).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: /OpenAI/ }));
    fireEvent.click(screen.getByRole('button', { name: '保存模型设置' }));
    await waitFor(() => expect(screen.getByText('已更新模型服务和所用模型。')).toBeTruthy());

    // Back to L2 -> L3 智能体私人笔记
    fireEvent.click(screen.getByRole('button', { name: '连续性审校员' }));
    fireEvent.click(screen.getByRole('button', { name: /智能体私人笔记/ }));
    expect(await screen.findByDisplayValue('私有笔记')).toBeTruthy();
    fireEvent.change(screen.getByLabelText('新增长期记忆'), { target: { value: '时间线必须按时辰核对' } });
    fireEvent.click(screen.getByRole('button', { name: '添加' }));
    await waitFor(() => expect(screen.getByText('时间线必须按时辰核对')).toBeTruthy());

    // Back to L2 -> L3 独立环境
    fireEvent.click(screen.getByRole('button', { name: '连续性审校员' }));
    fireEvent.click(screen.getByRole('button', { name: /独立环境/ }));
    expect(await screen.findByText('/vault/.storyide/agents/ag_1')).toBeTruthy();

    // Back to L2 -> chat
    fireEvent.click(screen.getByRole('button', { name: '连续性审校员' }));
    fireEvent.click(screen.getByRole('button', { name: '与智能体聊天' }));
    expect(onChatWithAgent).toHaveBeenCalledWith({
      agentId: 'ag_1',
      name: '连续性审校员',
      roleKind: 'analyst',
    });
  });

  it('supports independent per-agent skill switches, private copy install, and global vs agent plugin separation', async () => {
    let extState = {
      project_id: 'proj-1',
      agent_id: 'ag_1',
      is_default: false,
      skills_mode: 'all' as 'all' | 'selected',
      enabled_skills: [] as string[],
      disabled_skills: [] as string[],
      plugins_mode: 'global' as 'global' | 'selected',
      enabled_plugins: [] as string[],
      disabled_plugins: [] as string[],
      skills: [
        {
          name: 'story-review',
          description: '审阅剧情连贯性',
          source: 'builtin',
          category: 'story-review',
          enabled: true,
          installed_private: false,
        },
      ],
      private_skills: [] as Array<{ name: string; description: string; source: 'agent'; content: string; bytes: number }>,
      plugins: [
        {
          id: 'plot-helper',
          name: '剧情助手工具',
          version: '1.0.0',
          publisher: 'Official',
          permissions: ['agent:tools'],
          scope: 'agent',
          has_agent_tools: true,
          global_enabled: true,
          agent_enabled: true,
          effective_enabled: true,
        },
        {
          id: 'ui-theme',
          name: '编辑器增强',
          version: '1.2.0',
          publisher: 'Official',
          permissions: ['notes:read'],
          scope: 'global',
          has_agent_tools: false,
          global_enabled: true,
          agent_enabled: true,
          effective_enabled: true,
        },
      ],
    };

    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = init?.method ?? 'GET';
        if (url.endsWith('/simulations/agents') && method === 'GET') {
          return jsonResponse({
            project_id: 'proj-1',
            agents: [{
              project_id: 'proj-1',
              agent_id: 'ag_1',
              name: '连续性审校员',
              role_kind: 'analyst',
              avatar_color: 'green',
              response_style: 'default',
              entity_id: '',
              persona_prompt: '',
              model: '',
              provider_route: '',
              approval_mode: 'inherit',
              allowed_tools: [],
              enabled_skills: [],
              enabled_plugins: [],
              max_requests: 8,
              max_output_tokens: null,
              max_consecutive_turns: 3,
              verifier_id: '',
              created_at: 1,
              updated_at: 1,
            }],
          });
        }
        if (url.endsWith('/simulations/agents/ag_1/extensions') && method === 'GET') {
          return jsonResponse(extState);
        }
        if (url.endsWith('/simulations/agents/ag_1/extensions') && method === 'PUT') {
          const patch = JSON.parse(String(init?.body ?? '{}')) as Record<string, unknown>;
          const disabledSkills = (patch.disabled_skills as string[] | undefined) ?? extState.disabled_skills;
          const disabledPlugins = (patch.disabled_plugins as string[] | undefined) ?? extState.disabled_plugins;
          extState = {
            ...extState,
            ...patch,
            skills: extState.skills.map((s) => ({ ...s, enabled: !disabledSkills.includes(s.name) })),
            plugins: extState.plugins.map((p) => ({
              ...p,
              agent_enabled: p.has_agent_tools ? !disabledPlugins.includes(p.id) : p.global_enabled,
              effective_enabled: p.has_agent_tools ? p.global_enabled && !disabledPlugins.includes(p.id) : p.global_enabled,
            })),
          };
          return jsonResponse(extState);
        }
        if (url.endsWith('/simulations/agents/ag_1/skills/story-review/install-private') && method === 'POST') {
          extState = {
            ...extState,
            skills: extState.skills.map((s) => ({ ...s, installed_private: true })),
            private_skills: [{ name: 'story-review', description: '审阅剧情连贯性', source: 'agent', content: '# copy', bytes: 6 }],
          };
          return jsonResponse({ project_id: 'proj-1', agent_id: 'ag_1', skill: extState.private_skills[0] }, 201);
        }
        if (url.endsWith('/simulations/providers')) return jsonResponse({ project_id: 'proj-1', default_provider: '', default_model: '', providers: [] });
        if (url.endsWith('/simulations/capabilities')) return jsonResponse({ project_id: 'proj-1', tools: [], styles: [], approval_modes: [], avatar_colors: [] });
        if (url.includes('/entities')) return jsonResponse({ entities: [] });
        if (url.includes('/agent/skills')) return jsonResponse({ project_id: 'proj-1', skills: [], skipped: [], count: 0, audit: { stale: [], stale_after_days: 30, count: 0 }, fingerprint: 'a'.repeat(64) });
        if (url.endsWith('/plugins')) return jsonResponse({ plugins: [] });
        if (url.includes('/model-settings')) return jsonResponse({ settings: { provider: '', model: '' } });
        return jsonResponse({});
      }),
    );

    render(<AgentsWorkspace projectId="proj-1" projectName="长安夜雪" onChatWithAgent={vi.fn()} />);
    fireEvent.click(await screen.findByRole('button', { name: /连续性审校员/ }));

    // L3 Skills
    fireEvent.click(screen.getByRole('button', { name: /技能/ }));
    expect(await screen.findByText('story-review')).toBeTruthy();
    expect(screen.getByText('内置')).toBeTruthy();
    fireEvent.click(screen.getByLabelText('启用技能 story-review'));
    await waitFor(() => expect((screen.getByLabelText('启用技能 story-review') as HTMLInputElement).checked).toBe(false));
    fireEvent.click(screen.getByRole('button', { name: '另存为专属技能' }));
    await waitFor(() => expect(screen.getByText('已安装专属副本')).toBeTruthy());

    // L3 Plugins: agent tool plugin vs global-only plugin clearly separated
    fireEvent.click(screen.getByRole('button', { name: '连续性审校员' }));
    fireEvent.click(screen.getByRole('button', { name: /插件/ }));
    expect(await screen.findByText('为这个智能体选择工具插件')).toBeTruthy();
    expect(screen.getByText('全局插件（全应用生效）')).toBeTruthy();
    expect(screen.getByText('剧情助手工具')).toBeTruthy();
    expect(screen.getByText('编辑器增强')).toBeTruthy();
    expect(screen.getByText('仅全局')).toBeTruthy();
    fireEvent.click(screen.getByLabelText('为智能体启用插件 剧情助手工具'));
    await waitFor(() => expect((screen.getByLabelText('为智能体启用插件 剧情助手工具') as HTMLInputElement).checked).toBe(false));
  });

  it('edits default agent name and SOUL.md in both structured form and Markdown modes', async () => {
    let defaultAgent = {
      agent_id: 'default',
      is_default: true,
      name: '主执笔',
      role_kind: 'director',
      avatar_color: 'accent',
      response_style: 'default',
      entity_id: '',
      persona_prompt: '',
      soul_md: '',
      soul_sections: { mission: '', constraints: '', tone: '', output_format: '', examples: '' },
      model: '',
      provider_route: '',
      model_profile: { fallback_policy: 'strict', fallback_models: [] },
      context_policy: { history_window: 24 },
      approval_mode: 'inherit',
      allowed_tools: [],
      max_requests: 24,
      max_output_tokens: null,
      max_consecutive_turns: 3,
      verifier_id: '',
      enabled: true,
      created_at: 1,
      updated_at: 1,
    };

    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = init?.method ?? 'GET';
        if (url.endsWith('/simulations/agents') && method === 'GET') {
          return jsonResponse({ project_id: 'proj-1', default_agent: defaultAgent, agents: [] });
        }
        if (url.endsWith('/simulations/agents/default') && method === 'PATCH') {
          const patch = JSON.parse(String(init?.body ?? '{}')) as Record<string, unknown>;
          defaultAgent = { ...defaultAgent, ...patch, updated_at: 2 };
          return jsonResponse(defaultAgent);
        }
        if (url.endsWith('/simulations/providers')) {
          return jsonResponse({ project_id: 'proj-1', default_provider: 'openai', default_model: 'gpt-5-mini', providers: [] });
        }
        if (url.endsWith('/simulations/capabilities')) {
          return jsonResponse({
            project_id: 'proj-1',
            tools: [],
            styles: [],
            approval_modes: [],
            avatar_colors: ['accent', 'orange'],
            soul_templates: [
              {
                id: 'writer',
                label: '长篇主执笔',
                description: '默认模板',
                sections: { mission: '写好长篇正文', constraints: '尊重设定', tone: '克制', output_format: '直出', examples: '' },
              },
            ],
            verifiers: [{ id: 'non_empty', label: '检查空白回复', description: '非空' }],
          });
        }
        if (url.includes('/entities')) return jsonResponse({ entities: [] });
        if (url.includes('/settings/skills')) return jsonResponse({ catalog: { skills: [] } });
        if (url.endsWith('/plugins')) return jsonResponse({ plugins: [] });
        if (url.includes('/model-settings')) return jsonResponse({ settings: { provider: 'openai', model: 'gpt-5-mini' } });
        return jsonResponse({});
      }),
    );

    render(<AgentsWorkspace projectId="proj-1" projectName="长安夜雪" onChatWithAgent={vi.fn()} />);
    fireEvent.click(await screen.findByRole('button', { name: /主执笔/ }));

    // Rename default agent
    fireEvent.click(screen.getByRole('button', { name: /名称和颜色/ }));
    const nameInput = await screen.findByLabelText('编辑智能体名称');
    fireEvent.change(nameInput, { target: { value: '陆执笔' } });
    fireEvent.blur(nameInput);
    await waitFor(() => expect(screen.getByText('已保存设置。')).toBeTruthy());

    // Edit SOUL.md via form template + switch to Markdown mode to verify sync
    fireEvent.click(screen.getByRole('button', { name: '陆执笔' }));
    fireEvent.click(screen.getByRole('button', { name: /写作指令/ }));
    fireEvent.click(await screen.findByRole('button', { name: '长篇主执笔' }));
    fireEvent.click(screen.getByRole('tab', { name: 'Markdown 源码' }));
    const mdBox = screen.getByLabelText('写作指令（Markdown）') as HTMLTextAreaElement;
    expect(mdBox.value).toContain('## 职责目标');
    expect(mdBox.value).toContain('写好长篇正文');
    fireEvent.click(screen.getByRole('button', { name: '保存写作指令' }));
    await waitFor(() => expect(screen.getByText('已保存写作指令。')).toBeTruthy());
  });

  it('aligns approval mode labels and copy with AuthorizationModeControl and states narrowing ceiling', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith('/simulations/agents')) {
          return jsonResponse({
            project_id: 'proj-1',
            agents: [{
              project_id: 'proj-1',
              agent_id: 'ag_1',
              name: '保守审校员',
              role_kind: 'analyst',
              avatar_color: 'green',
              response_style: 'default',
              entity_id: '',
              persona_prompt: '',
              model: '',
              provider_route: '',
              approval_mode: 'ask',
              allowed_tools: [],
              max_requests: 8,
              max_output_tokens: null,
              max_consecutive_turns: 3,
              verifier_id: '',
              created_at: 1,
              updated_at: 1,
            }],
          });
        }
        if (url.endsWith('/simulations/providers')) {
          return jsonResponse({ project_id: 'proj-1', default_provider: '', default_model: '', providers: [] });
        }
        if (url.endsWith('/simulations/capabilities')) {
          return jsonResponse({ project_id: 'proj-1', tools: [], styles: [], approval_modes: [], avatar_colors: [] });
        }
        if (url.includes('/entities')) return jsonResponse({ entities: [] });
        if (url.includes('/settings/skills')) return jsonResponse({ catalog: { skills: [] } });
        if (url.endsWith('/plugins')) return jsonResponse({ plugins: [] });
        if (url.includes('/model-settings')) return jsonResponse({ settings: { provider: '', model: '' } });
        return jsonResponse({});
      }),
    );

    render(<AgentsWorkspace projectId="proj-1" projectName="长安夜雪" onChatWithAgent={vi.fn()} />);
    fireEvent.click(await screen.findByRole('button', { name: /保守审校员/ }));
    expect(screen.getAllByText('请求批准').length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole('button', { name: /行动前询问|授权模式/ }));

    expect(await screen.findByText('智能体的权限不能超过当前对话允许的范围。')).toBeTruthy();
    expect(screen.getByText('修改前先问你。涉及删除等高风险操作时，会单独请你确认。')).toBeTruthy();
    expect(screen.getByText('帮我批准')).toBeTruthy();
    expect(screen.getByText('新任务默认使用。可直接修改普通故事资料，改正文或进行高风险操作前仍会请你确认。')).toBeTruthy();
    expect(screen.getByText('完全访问权限')).toBeTruthy();
    expect(screen.getByText('助手可以直接使用所有可用工具，包括改稿和删除内容。Yanxu Story 的安全限制仍然有效。')).toBeTruthy();
  });
});
