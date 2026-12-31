import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { SimulationStageWorkspace } from './SimulationStageWorkspace';
import { useCreativeHandoff } from '../../state/creativeHandoff';
import { CustomAgentDialog } from './CustomAgentDialog';

afterEach(() => {
  cleanup();
  useCreativeHandoff.setState({pending:null});
  vi.restoreAllMocks();
});

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status });
}

describe('SimulationStageWorkspace', () => {
  it('loads presets, creates a room, steps, converges, and hands prose prompt to writer', async () => {
    const onSendToWriter = vi.fn();
    let rooms: Record<string, unknown>[] = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes('/entities')) {
        return jsonResponse({ entities: [] });
      }
      if (url.endsWith('/simulations/agents')) {
        return jsonResponse({ project_id: 'proj-1', agents: [] });
      }
      if (url.endsWith('/presets')) {
        return jsonResponse({
          project_id: 'proj-1',
          presets: [
            {
              preset_id: 'duel',
              title: '双雄对峙推演',
              description: '两名角色认知隔离博弈',
              topology_kind: 'router',
              max_rounds: 4,
              is_builtin: true,
              recommended_roles: [
                { actor_id: 'director', role_kind: 'director', name: '导演裁判' },
                { actor_id: 'lead', role_kind: 'character', name: '林渊', entity_id: 'ent_lin' },
              ],
            },
          ],
        });
      }
      if (url.endsWith('/simulations') && (!init || init.method === undefined)) {
        return jsonResponse({ project_id: 'proj-1', rooms });
      }
      if (url.endsWith('/simulations') && init?.method === 'POST') {
        const room = {
          project_id: 'proj-1',
          group_id: 'sim_1',
          title: '双雄对峙推演',
          chapter_id: '',
          topology_kind: 'router',
          max_rounds: 4,
          scene_goal: '',
          director_rules: '',
          preset_id: 'duel',
          cast: [
            { actor_id: 'director', role_kind: 'director', name: '导演裁判' },
            { actor_id: 'lead', role_kind: 'character', name: '林渊', entity_id: 'ent_lin' },
          ],
          status: 'active',
          last_error: '',
          turn_seq: 0,
          group_status: 'active',
        };
        rooms = [room];
        return jsonResponse(room, 201);
      }
      if (url.includes('/sim_1/events')) {
        return jsonResponse({
          project_id: 'proj-1',
          group_id: 'sim_1',
          events: [
            {
              key: 'turn:0:lead',
              revision: 1,
              actor_id: 'lead',
              visibility: 'public',
              created_at: 1,
              value: { actor_id: 'lead', name: '林渊', role_kind: 'character', round_index: 0, public_text: '茶已凉了。' },
            },
          ],
        });
      }
      if (url.endsWith('/sim_1') && (!init || init.method === undefined)) {
        return jsonResponse({
          project_id: 'proj-1',
          group_id: 'sim_1',
          title: '双雄对峙推演',
          chapter_id: '',
          topology_kind: 'router',
          max_rounds: 4,
          scene_goal: '',
          director_rules: '',
          preset_id: 'duel',
          cast: [
            { actor_id: 'director', role_kind: 'director', name: '导演裁判' },
            { actor_id: 'lead', role_kind: 'character', name: '林渊', entity_id: 'ent_lin' },
          ],
          status: 'active',
          last_error: '',
          turn_seq: 1,
          group_status: 'active',
        });
      }
      if (url.endsWith('/sim_1/converge')) {
        return jsonResponse({
          draft: {
            status: 'staged_draft',
            group_id: 'sim_1',
            chapter_id: '',
            title: '双雄对峙推演',
            scene_goal: '',
            summary: 'summary',
            scene_beats: [
              { beat_id: 'b1', beat_kind: 'opening', title: '林渊：茶已凉了', active_entity_id: 'ent_lin', subtext: '试探' },
            ],
            resource_warnings: [],
            cognition_hints: [],
          },
          prose_prompt: '请文学化重构茶楼对峙',
        });
      }
      return jsonResponse({ status: 'completed', public_text: 'ok', turn_seq: 1, resource_warnings: [] });
    });
    vi.stubGlobal('fetch', fetchMock);

    render(<SimulationStageWorkspace projectId="proj-1" onSendToWriter={onSendToWriter} />);

    const presetCard = await screen.findByText('双雄对峙推演');
    fireEvent.click(presetCard);
    fireEvent.click(await screen.findByRole('button', { name: '创建并入场' }));

    await waitFor(() => expect(screen.getByText('茶已凉了。')).toBeTruthy());
    expect(screen.getByText(/第 1 回合 · 进行中/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '提炼节拍' }));
    await waitFor(() => expect(screen.getByText('【开篇切入】林渊：茶已凉了')).toBeTruthy());

    fireEvent.click(screen.getByRole('button', { name: '交给主执笔起草' }));
    expect(onSendToWriter).toHaveBeenCalledWith('请文学化重构茶楼对峙');
  });

  it('keeps the theatre simulation-only: hides group_chat/collaboration rooms and creates simulation rooms', async () => {
    let createdBody: Record<string, unknown> | null = null;
    const baseRoom = {
      project_id: 'proj-1', chapter_id: '', topology_kind: 'router', max_rounds: 4,
      scene_goal: '', director_rules: '', preset_id: '', status: 'active', last_error: '',
      turn_seq: 0, group_status: 'active',
      cast: [{ actor_id: 'director', role_kind: 'director', name: '导演裁判' }],
    };
    const simRoom = { ...baseRoom, group_id: 'sim_1', title: '剧情推演场', room_mode: 'simulation' };
    const chatRoom = { ...baseRoom, group_id: 'chat_1', title: '作者群聊', room_mode: 'group_chat' };
    const collabRoom = { ...baseRoom, group_id: 'collab_1', title: '协作群聊', room_mode: 'collaboration' };
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method ?? 'GET';
      if (url.includes('/entities')) return jsonResponse({ entities: [] });
      if (url.endsWith('/simulations/agents')) return jsonResponse({ project_id: 'proj-1', agents: [] });
      if (url.endsWith('/presets')) return jsonResponse({ project_id: 'proj-1', presets: [] });
      if (url.endsWith('/simulations') && method === 'GET') {
        return jsonResponse({ project_id: 'proj-1', rooms: [simRoom, chatRoom, collabRoom] });
      }
      if (url.endsWith('/simulations') && method === 'POST') {
        createdBody = JSON.parse(String(init?.body ?? '{}')) as Record<string, unknown>;
        return jsonResponse({ ...simRoom, group_id: 'sim_new', title: createdBody.title, room_mode: createdBody.room_mode }, 201);
      }
      if (url.endsWith('/sim_1/events')) return jsonResponse({ project_id: 'proj-1', group_id: 'sim_1', events: [] });
      if (url.endsWith('/sim_1')) return jsonResponse(simRoom);
      return jsonResponse({});
    });
    vi.stubGlobal('fetch', fetchMock);

    render(<SimulationStageWorkspace projectId="proj-1" />);
    const select = await screen.findByRole('combobox', { name: '选择推演室' }) as HTMLSelectElement;
    await waitFor(() => expect(select.querySelectorAll('option')).toHaveLength(1));
    const options = Array.from(select.querySelectorAll('option')).map((option) => option.textContent ?? '');
    expect(options[0]).toContain('剧情推演场');
    expect(options.join(' ')).not.toContain('作者群聊');
    expect(options.join(' ')).not.toContain('协作群聊');
    expect(screen.queryByText('作者群聊')).toBeNull();
    expect(screen.queryByText('多智能体协作')).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: '新建推演室' }));
    expect(screen.queryByRole('button', { name: '作者群聊' })).toBeNull();
    expect(screen.queryByRole('button', { name: '多智能体协作' })).toBeNull();
    fireEvent.change(screen.getByLabelText('推演标题'), { target: { value: '新剧情场' } });
    fireEvent.click(screen.getByRole('button', { name: '创建并入场' }));
    await waitFor(() => expect(createdBody).not.toBeNull());
    expect(createdBody).toMatchObject({ room_mode: 'simulation', title: '新剧情场' });
    expect(screen.queryByLabelText('发送群聊消息')).toBeNull();
    expect(screen.getByLabelText('导演干预指令')).toBeTruthy();
  });

  it('supports deleting presets, restoring defaults, saving custom presets, and deleting rooms', async () => {
    let presets = [
      {
        preset_id: 'duel',
        title: '双雄对峙推演',
        description: '两名角色认知隔离博弈',
        topology_kind: 'router',
        max_rounds: 4,
        is_builtin: true,
        recommended_roles: [
          { actor_id: 'director', role_kind: 'director', name: '导演裁判' },
        ],
      },
    ];
    let rooms = [
      {
        project_id: 'proj-1',
        group_id: 'sim_9',
        title: '旧推演室',
        chapter_id: '',
        topology_kind: 'router',
        max_rounds: 4,
        scene_goal: '',
        director_rules: '',
        preset_id: 'duel',
        cast: [{ actor_id: 'director', role_kind: 'director', name: '导演裁判' }],
        status: 'active',
        last_error: '',
        turn_seq: 0,
        group_status: 'active',
      },
    ];
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method ?? 'GET';
      if (url.includes('/entities')) return jsonResponse({ entities: [] });
      if (url.endsWith('/simulations/agents')) return jsonResponse({ project_id: 'proj-1', agents: [] });
      if (url.endsWith('/presets') && method === 'GET') {
        return jsonResponse({ project_id: 'proj-1', presets });
      }
      if (url.endsWith('/presets') && method === 'POST') {
        const body = JSON.parse(String(init?.body ?? '{}')) as Record<string, unknown>;
        const created = {
          preset_id: 'custom_1',
          title: String(body.title ?? ''),
          description: String(body.description ?? ''),
          topology_kind: String(body.topology_kind ?? 'router'),
          max_rounds: Number(body.max_rounds ?? 4),
          is_builtin: false,
          recommended_roles: Array.isArray(body.recommended_roles) ? body.recommended_roles : [],
        };
        presets = [...presets, created];
        return jsonResponse(created, 201);
      }
      if (url.endsWith('/presets/duel') && method === 'DELETE') {
        presets = presets.filter((p) => p.preset_id !== 'duel');
        return jsonResponse({ deleted: true, preset_id: 'duel' });
      }
      if (url.endsWith('/presets/reset') && method === 'POST') {
        presets = [
          {
            preset_id: 'duel',
            title: '双雄对峙推演',
            description: '两名角色认知隔离博弈',
            topology_kind: 'router',
            max_rounds: 4,
            is_builtin: true,
            recommended_roles: [{ actor_id: 'director', role_kind: 'director', name: '导演裁判' }],
          },
          ...presets.filter((p) => !p.is_builtin),
        ];
        return jsonResponse({ project_id: 'proj-1', presets });
      }
      if (url.endsWith('/simulations') && method === 'GET') {
        return jsonResponse({ project_id: 'proj-1', rooms });
      }
      if (url.endsWith('/sim_9') && method === 'GET') {
        return jsonResponse(rooms[0]);
      }
      if (url.endsWith('/sim_9') && method === 'DELETE') {
        rooms = [];
        return jsonResponse({ deleted: true, group_id: 'sim_9' });
      }
      if (url.includes('/sim_9/events')) {
        return jsonResponse({ project_id: 'proj-1', group_id: 'sim_9', events: [] });
      }
      return jsonResponse({});
    });
    vi.stubGlobal('fetch', fetchMock);

    render(<SimulationStageWorkspace projectId="proj-1" />);

    // Delete the active room first
    fireEvent.click(await screen.findByRole('button', { name: '删除当前推演室' }));
    fireEvent.click(screen.getByRole('button', { name: '确认删除' }));
    await waitFor(() => expect(screen.getByText('已删除推演室。')).toBeTruthy());

    // Delete starter preset from empty state and verify it disappears
    fireEvent.click(await screen.findByRole('button', { name: '删除预设 双雄对峙推演' }));
    fireEvent.click(screen.getByRole('button', { name: '删除' }));
    await waitFor(() => expect(screen.queryByText('双雄对峙推演')).toBeNull());

    // Restore default presets
    fireEvent.click(screen.getByRole('button', { name: '恢复默认预设' }));
    await waitFor(() => expect(screen.getByText('双雄对峙推演')).toBeTruthy());

    // Save a custom cast as a reusable preset
    fireEvent.click(screen.getByRole('button', { name: '新建推演室' }));
    fireEvent.change(screen.getByLabelText('推演标题'), { target: { value: '自定义三方密谈' } });
    fireEvent.click(screen.getByRole('button', { name: '保存为预设' }));
    await waitFor(() => expect(screen.getByText('已保存预设「自定义三方密谈」。')).toBeTruthy());
  });
});

describe('CustomAgentDialog', () => {
  it('creates, updates, and deletes custom agents', async () => {
    const onClose = vi.fn();
    const onSaved = vi.fn();
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method ?? 'GET';
      if (url.includes('/entities')) {
        return jsonResponse({ entities: [{ id: 'ent_shen', name: '沈砚' }] });
      }
      if (url.endsWith('/simulations/agents') && method === 'POST') {
        const body = JSON.parse(String(init?.body ?? '{}')) as Record<string, unknown>;
        return jsonResponse({ agent_id: 'ag_1', project_id: 'proj-1', ...body, created_at: 1, updated_at: 1 }, 201);
      }
      if (url.endsWith('/simulations/agents/ag_1') && method === 'PATCH') {
        const body = JSON.parse(String(init?.body ?? '{}')) as Record<string, unknown>;
        return jsonResponse({ agent_id: 'ag_1', project_id: 'proj-1', ...body, created_at: 1, updated_at: 2 });
      }
      if (url.endsWith('/simulations/agents/ag_1') && method === 'DELETE') {
        return jsonResponse({ deleted: true, agent_id: 'ag_1' });
      }
      return jsonResponse({});
    });
    vi.stubGlobal('fetch', fetchMock);

    const { rerender } = render(<CustomAgentDialog projectId="proj-1" onClose={onClose} onSaved={onSaved} />);
    fireEvent.change(screen.getByLabelText('智能体名称'), { target: { value: '考据员' } });
    fireEvent.click(screen.getByRole('button', { name: '创建智能体' }));

    await waitFor(() => expect(onSaved).toHaveBeenCalledWith(expect.objectContaining({ agent_id: 'ag_1', name: '考据员' })));
    expect(onClose).toHaveBeenCalledTimes(1);

    rerender(
      <CustomAgentDialog
        projectId="proj-1"
        agent={{
          agent_id: 'ag_1',
          project_id: 'proj-1',
          name: '考据员',
          role_kind: 'analyst',
          entity_id: '',
          persona_prompt: '',
          model: '',
          provider_route: '',
          max_requests: 8,
          created_at: 1,
          updated_at: 1,
        }}
        onClose={onClose}
        onSaved={onSaved}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: '删除' }));
    fireEvent.click(screen.getByRole('button', { name: '确认删除' }));
    await waitFor(() => expect(onSaved).toHaveBeenLastCalledWith(null));
  });

  it('supports tabbed full configuration for SOUL.md, model fallback, capabilities, context, and budget', async () => {
    const onSaved = vi.fn();
    let capturedBody: Record<string, unknown> | null = null;
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = init?.method ?? 'GET';
        if (url.includes('/entities')) return jsonResponse({ entities: [] });
        if (url.endsWith('/simulations/providers')) {
          return jsonResponse({
            project_id: 'proj-1',
            default_provider: 'openai',
            default_model: 'gpt-5-mini',
            providers: [
              { id: 'openai', label: 'OpenAI', base_url: 'https://api.openai.com/v1', default_model: 'gpt-5-mini', configured: true, has_api_key: true, disabled: false, is_project_default: true },
              { id: 'deepseek', label: 'DeepSeek', base_url: 'https://api.deepseek.com', default_model: 'deepseek-v4-pro', configured: true, has_api_key: true, disabled: false, is_project_default: false },
            ],
          });
        }
        if (url.endsWith('/simulations/capabilities')) {
          return jsonResponse({
            project_id: 'proj-1',
            tools: [{ id: 'read_chapters', label: '读取章节正文', description: '只读' }],
            styles: [],
            approval_modes: [{ id: 'ask', label: '行动前询问', description: '写入前确认' }],
            avatar_colors: ['accent', 'green'],
            verifiers: [{ id: 'json_valid', label: '检查 JSON 格式', description: '要求合法 JSON' }],
            soul_templates: [{ id: 'continuity', label: '连续性审校', description: '审校', sections: { mission: '检查时间线', constraints: '不臆造' } }],
            agent_templates: [{ id: 'continuity_auditor', name: '连续性审校员', role_kind: 'analyst', avatar_color: 'green', response_style: 'critical', soul_template_id: 'continuity', allowed_tools: ['read_chapters'] }],
          });
        }
        if (url.endsWith('/simulations/agents') && method === 'POST') {
          capturedBody = JSON.parse(String(init?.body ?? '{}')) as Record<string, unknown>;
          return jsonResponse({ agent_id: 'ag_2', project_id: 'proj-1', ...capturedBody, created_at: 1, updated_at: 1 }, 201);
        }
        return jsonResponse({});
      }),
    );

    render(<CustomAgentDialog projectId="proj-1" onClose={vi.fn()} onSaved={onSaved} />);

    // Apply role template on Tab 1 and verify SOUL.md form synced
    fireEvent.click(await screen.findByRole('button', { name: /连续性审校员/ }));
    expect((screen.getByLabelText('智能体名称') as HTMLInputElement).value).toBe('连续性审校员');
    expect((screen.getByLabelText('职责目标') as HTMLTextAreaElement).value).toBe('检查时间线');

    // Tab 2: Model & explicit fallback chain
    fireEvent.click(screen.getByRole('tab', { name: '模型与参数' }));
    fireEvent.change(screen.getByLabelText('选择模型服务'), { target: { value: 'deepseek' } });
    fireEvent.click(screen.getByRole('button', { name: '备用模型顺序' }));
    fireEvent.click(screen.getByRole('button', { name: '添加备选模型' }));

    // Tab 3: Capabilities & verifier
    fireEvent.click(screen.getByRole('tab', { name: '能力与权限' }));
    fireEvent.click(screen.getByRole('button', { name: /行动前询问/ }));
    fireEvent.click(screen.getByRole('checkbox', { name: /检查 JSON 格式/ }));

    // Tab 4: Context & group collaboration
    fireEvent.click(screen.getByRole('tab', { name: '资料与协作' }));
    fireEvent.change(screen.getByLabelText('何时在群聊中发言'), { target: { value: 'mention_only' } });

    // Tab 5: Budget & save
    fireEvent.click(screen.getByRole('tab', { name: '用量与发言限制' }));
    fireEvent.change(screen.getByLabelText('单轮最大输出 Tokens'), { target: { value: '2048' } });
    fireEvent.click(screen.getByRole('button', { name: '创建智能体' }));

    await waitFor(() => expect(onSaved).toHaveBeenCalledTimes(1));
    expect(capturedBody).not.toBeNull();
    expect(capturedBody!['provider_route']).toBe('deepseek');
    expect(capturedBody!['approval_mode']).toBe('ask');
    expect(capturedBody!['verifier_id']).toBe('json_valid');
    expect(capturedBody!['max_output_tokens']).toBe(2048);
    expect((capturedBody!['group_policy'] as Record<string, unknown>)['participation_mode']).toBe('mention_only');
    expect((capturedBody!['model_profile'] as Record<string, unknown>)['fallback_policy']).toBe('chain');
  });

  it('binds chapter_id on creation, hydrates paused_actors from server, never fabricates ent_* IDs, and proposes chapter blueprint (W2C-T5)', async () => {
    let createdPayload: Record<string, unknown> | null = null;
    let proposedBlueprint = false;
    const room = {
      project_id: 'proj-1',
      group_id: 'sim_ch',
      title: '绑章推演',
      room_mode: 'simulation',
      chapter_id: 'ch_2',
      topology_kind: 'router',
      max_rounds: 4,
      scene_goal: '试探底牌',
      director_rules: '',
      preset_id: '',
      cast: [
        { actor_id: 'director', role_kind: 'director', name: '导演裁判' },
        { actor_id: 'lead', role_kind: 'character', name: '林渊', entity_id: '' },
      ],
      status: 'active',
      last_error: '',
      turn_seq: 1,
      group_status: 'active',
      paused_actors: ['lead'],
    };
    let rooms: Record<string, unknown>[] = [];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url.includes('/story/chapters')) {
          return jsonResponse({ chapters: [{ id: 'ch_2', title: '第二章 暗潮', note_path: 'chapters/02.md', status: 'draft' }] });
        }
        if (url.includes('/entities')) {
          return jsonResponse({ entities: [{ id: 'ent_real', kind: 'character', name: '林渊', status: 'active' }] });
        }
        if (url.endsWith('/simulations/agents')) return jsonResponse({ project_id: 'proj-1', agents: [] });
        if (url.endsWith('/presets')) return jsonResponse({ project_id: 'proj-1', presets: [] });
        if (url.endsWith('/simulations') && (!init || !init.method)) {
          return jsonResponse({ project_id: 'proj-1', rooms });
        }
        if (url.endsWith('/simulations') && init?.method === 'POST') {
          createdPayload = JSON.parse(String(init.body ?? '{}')) as Record<string, unknown>;
          rooms = [room];
          return jsonResponse(room, 201);
        }
        if (url.includes('/sim_ch/events')) {
          return jsonResponse({
            project_id: 'proj-1',
            group_id: 'sim_ch',
            events: [
              {
                key: 'turn:0:lead',
                revision: 1,
                actor_id: 'lead',
                visibility: 'public',
                created_at: 1,
                value: { actor_id: 'lead', name: '林渊', role_kind: 'character', round_index: 0,
                  public_text: '我已看穿此局。', monologue:'没说出口的秘密' },
              },
              {
                key:'turn:1:lead', revision:1, actor_id:'lead', visibility:'public', created_at:2,
                value:{name:'林渊',public_text:'未勾选的下一句。'},
              },
              {
                key:'secret:1', revision:1, actor_id:'director', visibility:'coordinator_only', created_at:3,
                value:{name:'导演',public_text:'只给导演看的话。'},
              },
            ],
          });
        }
        if (url.endsWith('/sim_ch/converge/propose-blueprint')) {
          proposedBlueprint = true;
          return jsonResponse({ group_id: 'sim_ch', chapter_id: 'ch_2', scene_beats_added: 1, proposal: { id: 'prop_1', scope_key: 'chapter:ch_2', status: 'proposed' } });
        }
        if (url.endsWith('/sim_ch/converge')) {
          return jsonResponse({
            draft: {
              status: 'staged_draft',
              group_id: 'sim_ch',
              chapter_id: 'ch_2',
              title: '绑章推演',
              scene_goal: '试探底牌',
              summary: 'summary',
              scene_beats: [{ beat_id: 'b1', beat_kind: 'opening', title: '林渊：我已看穿此局。', active_entity_id: '', subtext: '' }],
              resource_warnings: [],
              cognition_hints: [],
            },
            prose_prompt: 'prompt',
          });
        }
        if (url.endsWith('/sim_ch')) return jsonResponse(room);
        return jsonResponse({});
      }),
    );

    const navigate = vi.fn();
    render(<SimulationStageWorkspace projectId="proj-1" onOpenAppLink={navigate}/>);
    fireEvent.click(await screen.findByRole('button', { name: '新建推演室' }));
    const chapterSelect = await screen.findByLabelText('关联章节');
    fireEvent.change(chapterSelect, { target: { value: 'ch_2' } });
    fireEvent.click(screen.getByRole('button', { name: '添加成员' }));
    fireEvent.change(screen.getByLabelText('成员 2 角色'), { target: { value: 'character' } });
    // Unbound character refuses submission instead of fabricating a fake ent_* ID
    fireEvent.click(screen.getByRole('button', { name: '创建并入场' }));
    expect(await screen.findByText(/必须绑定真实人物设定/)).toBeTruthy();
    expect(createdPayload).toBeNull();
    // Bind real character entity and submit
    fireEvent.change(screen.getByLabelText('成员 2 人物'), { target: { value: 'ent_real' } });
    fireEvent.click(screen.getByRole('button', { name: '创建并入场' }));

    await waitFor(() => expect(createdPayload).not.toBeNull());
    expect(createdPayload!['chapter_id']).toBe('ch_2');
    const sentCast = createdPayload!['cast'] as Array<{ entity_id?: string }>;
    expect(sentCast[1].entity_id).toBe('ent_real');
    expect(await screen.findByText('已暂停')).toBeTruthy();
    const bring = screen.getByRole('button',{name:'作为备选带回'}) as HTMLButtonElement;
    expect(bring.disabled).toBe(true);
    const checks=screen.getAllByRole('checkbox',{name:/选入备选/});
    expect(checks).toHaveLength(2);
    fireEvent.click(checks[0]);
    expect(navigate).not.toHaveBeenCalled();
    fireEvent.click(bring);
    expect(navigate).toHaveBeenCalledWith({kind:'blueprint-chapter',chapterId:'ch_2',tab:'plan'});
    expect(useCreativeHandoff.getState().pending).toMatchObject({
      kind:'stage',projectId:'proj-1',chapterId:'ch_2',text:'林渊：我已看穿此局。',source:expect.stringContaining('绑章推演'),
    });
    expect(proposedBlueprint).toBe(false);

    fireEvent.click(screen.getByRole('button', { name: '提炼节拍' }));
    fireEvent.click(await screen.findByRole('button', { name: '保存为本章蓝图提案' }));
    await waitFor(() => expect(proposedBlueprint).toBe(true));
    fireEvent.click(await screen.findByRole('button',{name:'核对本章建议'}));
    expect(navigate).toHaveBeenCalledWith({kind:'blueprint-chapter',chapterId:'ch_2',tab:'plan',reviewId:'prop_1'});
  });
});
