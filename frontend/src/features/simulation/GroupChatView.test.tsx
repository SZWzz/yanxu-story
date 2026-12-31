import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { GroupChatView } from './GroupChatView';
import type { SimulationRoom, SimulationStageEvent } from '../../services/simulations';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status });
}

function room(overrides: Partial<SimulationRoom> = {}): SimulationRoom {
  return {
    project_id: 'proj-1', group_id: 'g1', title: '第三章会诊', room_mode: 'group_chat',
    chapter_id: '', topology_kind: 'router', max_rounds: 3, scene_goal: '收紧第三章的节奏',
    director_rules: '', preset_id: '', status: 'active', last_error: '', updated_at: 1_795_000_000,
    turn_seq: 0, group_status: 'active',
    cast: [
      { actor_id: 'ag_continuity', role_kind: 'analyst', name: '连续性审校', persona_prompt: '核对事实。' },
      { actor_id: 'ag_pacing', role_kind: 'critic', name: '节奏编辑', persona_prompt: '检查钩子。' },
    ],
    ...overrides,
  };
}

function authorEvent(text: string): SimulationStageEvent {
  return {
    key: 'chat:r1:author:m1', revision: 1, actor_id: 'author', visibility: 'public', created_at: 1,
    value: { event_type: 'author_message', run_id: 'r1', round_index: 0, actor_id: 'author', name: '作者', public_text: text },
  } as SimulationStageEvent;
}

function memberEvent(text: string, actorId = 'ag_pacing', name = '节奏编辑'): SimulationStageEvent {
  return {
    key: `turn:chat:r1:0:${actorId}`, revision: 1, actor_id: actorId, visibility: 'public', created_at: 2,
    value: { event_type: 'actor_message', run_id: 'r1', round_index: 0, actor_id: actorId, name, public_text: text, role_kind: 'critic' },
  } as SimulationStageEvent;
}

describe('GroupChatView existing Agent conversation body', () => {
  it('uses the shared PromptBar, @ roster completion, sends the mentioned member and renders replies in the conversation', async () => {
    const sentBody: { body: Record<string, unknown> | null } = { body: null };
    let events: SimulationStageEvent[] = [];
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith('/simulations/g1/messages') && init?.method === 'POST') {
        sentBody.body = JSON.parse(String(init.body ?? '{}')) as Record<string, unknown>;
        events = [authorEvent(String(sentBody.body.text)), memberEvent('第二幕的信息重复，第三次解释可以删掉。')];
        return json({ status: 'completed', group_id: 'g1', run_id: 'r1', rounds: 1, calls: 1, quiet: false });
      }
      return json({});
    }));
    const onRoomChange = vi.fn();
    const { rerender } = render(
      <GroupChatView projectId="proj-1" room={room()} events={events} onRefresh={vi.fn()} onRoomChange={onRoomChange} />,
    );
    expect(screen.getByTestId('composer')).toBeTruthy();
    expect(screen.getByRole('heading', { name: '第三章会诊' })).toBeTruthy();
    expect(screen.getByText('2 个智能体')).toBeTruthy();

    const input = screen.getByLabelText('创作要求');
    fireEvent.change(input, { target: { value: '@节' } });
    expect(screen.getByRole('listbox', { name: '项目资料建议' })).toBeTruthy();
    fireEvent.click(screen.getByRole('option', { name: /节奏编辑/ }));
    expect((input as HTMLTextAreaElement).value).toBe('@节奏编辑 ');
    fireEvent.change(input, { target: { value: '@节奏编辑 帮我看钩子' } });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));

    await waitFor(() => expect(sentBody.body).not.toBeNull());
    expect(sentBody.body).toMatchObject({ text: '@节奏编辑 帮我看钩子', mention_actor_ids: ['ag_pacing'] });
    expect(typeof sentBody.body?.client_message_id).toBe('string');
    expect(events).toHaveLength(2);
    expect((screen.getByLabelText('创作要求') as HTMLTextAreaElement).value).toBe('');

    rerender(
      <GroupChatView projectId="proj-1" room={room()} events={[authorEvent('追问'), memberEvent('第二条答复')]} onRefresh={vi.fn()} />,
    );
    expect(screen.getByText('第二条答复')).toBeTruthy();
  });

  it('renders explicit failures in the conversation, retries only unfinished members, and keeps author text', async () => {
    const retry = vi.fn(async () => json({ status: 'completed', group_id: 'g1', run_id: 'r1', rounds: 1, calls: 1, quiet: false }));
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input).endsWith('/messages/retry') && init?.method === 'POST') return retry();
      return json({});
    }));
    const onRefresh = vi.fn();
    const failed = room({ status: 'failed', last_error: 'provider_timeout' });
    const events = [
      authorEvent('检查第三章。'),
      {
        key: 'failed', revision: 1, actor_id: 'ag_continuity', visibility: 'public', created_at: 2,
        value: { event_type: 'run_failed', run_id: 'r1', round_index: 0, actor_id: 'ag_continuity', name: '连续性审校', error: 'provider_timeout', public_text: '' },
      } as SimulationStageEvent,
    ];
    const { rerender } = render(<GroupChatView projectId="proj-1" room={failed} events={events} onRefresh={onRefresh} />);

    expect(screen.getByText('检查第三章。')).toBeTruthy();
    expect(screen.getAllByText(/provider_timeout/).length).toBeGreaterThanOrEqual(1);
    fireEvent.click(screen.getByRole('button', { name: '重试未完成成员' }));
    expect(retry).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(onRefresh).toHaveBeenCalled());
    rerender(<GroupChatView projectId="proj-1" room={room()} events={[...events, memberEvent('第二章已经交代过这枚镜子。', 'ag_continuity', '连续性审校')]} onRefresh={onRefresh} />);
    expect(screen.getByText('第二章已经交代过这枚镜子。')).toBeTruthy();
    expect(screen.queryByRole('button', { name: '重试未完成成员' })).toBeNull();
  });

  it('renders the shared stop control while the server request is in flight and shows cancellation without losing author text', async () => {
    let finishSend: ((response: Response) => void) | null = null;
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input).endsWith('/messages') && init?.method === 'POST') {
        return new Promise<Response>((resolve) => { finishSend = resolve; });
      }
      if (String(input).endsWith('/stop') && init?.method === 'POST') return json({ cancelled: 1, group_id: 'g1', run_id: 'r1' });
      return json({});
    }));
    render(<GroupChatView projectId="proj-1" room={room()} events={[]} onRefresh={vi.fn()} />);
    fireEvent.change(screen.getByLabelText('创作要求'), { target: { value: '慢一点讨论' } });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    const stop = await screen.findByRole('button', { name: '中止当前请求' });
    fireEvent.click(stop);
    await waitFor(() => expect(finishSend).not.toBeNull());
    finishSend!(json({ status: 'cancelled', group_id: 'g1', run_id: 'r1', rounds: 1, calls: 1, quiet: false }));
    expect(await screen.findByText('本轮已停止，已完成的发言仍保留在记录中。')).toBeTruthy();
  });

  it('shows loading/failed room read states honestly instead of fabricating a transcript', async () => {
    const refresh = vi.fn();
    const { rerender } = render(<GroupChatView projectId="proj-1" room={null} events={[]} readState="loading" onRefresh={refresh} />);
    expect(screen.getByText('正在读取群聊记录…')).toBeTruthy();
    rerender(<GroupChatView projectId="proj-1" room={null} events={[]} readState="failed" onRefresh={refresh} />);
    fireEvent.click(screen.getByRole('button', { name: '重新读取' }));
    expect(refresh).toHaveBeenCalledTimes(1);
    expect(screen.getByText('无法读取这个群聊。')).toBeTruthy();
  });

  it('edits room identity through the existing header action and confirms disband', async () => {
    let current = room();
    const requests: Array<{ url: string; method: string; body: unknown }> = [];
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method ?? 'GET';
      const body = init?.body ? JSON.parse(String(init.body)) : null;
      requests.push({ url, method, body });
      if (url.endsWith('/simulations/g1') && method === 'PATCH') {
        current = { ...current, title: (body as { title: string }).title };
        return json(current);
      }
      if (url.endsWith('/simulations/g1') && method === 'DELETE') return json({ deleted: true, group_id: 'g1' });
      return json({});
    }));
    const onRoomChange = vi.fn();
    const onDeleted = vi.fn();
    render(<GroupChatView projectId="proj-1" room={current} events={[]} onRoomChange={onRoomChange} onDeleted={onDeleted} />);
    fireEvent.click(screen.getByRole('button', { name: '群聊设置' }));
    const dialog = screen.getByRole('dialog', { name: '群聊设置' });
    fireEvent.change(within(dialog).getByLabelText('群聊名称'), { target: { value: '第三章会诊 · 修订' } });
    fireEvent.click(within(dialog).getByRole('button', { name: '保存设置' }));
    await waitFor(() => expect(onRoomChange).toHaveBeenCalledWith(expect.objectContaining({ title: '第三章会诊 · 修订' })));
    expect(screen.queryByRole('dialog', { name: '群聊设置' })).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: '群聊设置' }));
    const again = screen.getByRole('dialog', { name: '群聊设置' });
    fireEvent.click(within(again).getByRole('button', { name: '解散群聊' }));
    fireEvent.click(within(again).getByRole('button', { name: '确认解散' }));
    await waitFor(() => expect(onDeleted).toHaveBeenCalledWith('g1'));
    expect(requests.find(request => request.method === 'PATCH')?.body).toMatchObject({ title: '第三章会诊 · 修订' });
  });

  it('shows handoff source and target task on relayed group chat messages', () => {
    const events: SimulationStageEvent[] = [
      {
        key: 'turn:chat:r1:0:ag_continuity',
        revision: 1,
        actor_id: 'ag_continuity',
        visibility: 'public',
        created_at: 2,
        value: {
          event_type: 'actor_message',
          run_id: 'r1',
          round_index: 0,
          actor_id: 'ag_continuity',
          name: '连续性审校',
          role_kind: 'analyst',
          public_text: '发现第2章「残灯」未建档。',
          handoff_to: ['ag_pacing'],
          handoff_task: '复核代价条款与约束',
        },
      },
      {
        key: 'turn:chat:r1:1:ag_pacing',
        revision: 1,
        actor_id: 'ag_pacing',
        visibility: 'public',
        created_at: 3,
        value: {
          event_type: 'actor_message',
          run_id: 'r1',
          round_index: 1,
          actor_id: 'ag_pacing',
          name: '节奏编辑',
          role_kind: 'critic',
          public_text: '已核对，建议补写获取成本。',
          handoff_from: '连续性审校',
        },
      },
    ];
    render(<GroupChatView projectId="proj-1" room={room()} events={events} />);
    expect(screen.getByText(/接力给 @节奏编辑：复核代价条款与约束/)).toBeTruthy();
    expect(screen.getByText(/由 连续性审校 接力/)).toBeTruthy();
  });

  it('deduplicates optimistic author bubble when server events arrive before POST settles and blocks double submit', async () => {
    const deferred: { resolve: ((response: Response) => void) | null } = { resolve: null };
    let postCalls = 0;
    let sentClientId = '';
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input).endsWith('/simulations/g1/messages') && init?.method === 'POST') {
        postCalls += 1;
        const body = JSON.parse(String(init.body ?? '{}')) as { client_message_id?: string };
        sentClientId = body.client_message_id ?? '';
        return await new Promise<Response>((resolve) => {
          deferred.resolve = resolve;
        });
      }
      return json({});
    }));

    const { rerender } = render(<GroupChatView projectId="proj-1" room={room()} events={[]} />);
    const input = screen.getByLabelText('创作要求');
    fireEvent.change(input, { target: { value: '@连续性审校 核对章节资源' } });
    const sendButton = screen.getByRole('button', { name: '发送' });
    // Trigger two rapid submits before React flushes sending state.
    fireEvent.click(sendButton);
    fireEvent.click(sendButton);

    expect(postCalls).toBe(1);
    expect(sentClientId).toBeTruthy();
    expect(screen.getAllByText('@连续性审校 核对章节资源')).toHaveLength(1);

    // Server persists the author row and a refresh arrives BEFORE POST settles.
    const persisted: SimulationStageEvent[] = [
      {
        key: 'chat:r1:author:m1',
        revision: 1,
        actor_id: 'author',
        visibility: 'public',
        created_at: 2,
        value: {
          event_type: 'author_message',
          author_kind: 'author',
          run_id: 'r1',
          actor_id: 'author',
          name: '作者',
          client_message_id: sentClientId,
          public_text: '@连续性审校 核对章节资源',
        },
      },
    ];
    rerender(<GroupChatView projectId="proj-1" room={room()} events={persisted} />);
    expect(screen.getAllByText('@连续性审校 核对章节资源')).toHaveLength(1);

    deferred.resolve?.(json({ status: 'completed', group_id: 'g1', run_id: 'r1', rounds: 1, calls: 1, quiet: false }));
    await waitFor(() => expect(screen.getAllByText('@连续性审校 核对章节资源')).toHaveLength(1));
  });

  it('deduplicates repeated failed actor names in the error banner', () => {
    const failedRoom = room({ status: 'failed', last_error: 'model provider timed out' });
    const events: SimulationStageEvent[] = [
      {
        key: 'chat:r1:failed:0:ag_continuity:1',
        revision: 1,
        actor_id: 'ag_continuity',
        visibility: 'public',
        created_at: 2,
        value: {
          event_type: 'run_failed',
          run_id: 'r1',
          round_index: 0,
          actor_id: 'ag_continuity',
          name: '连续性审校',
          error: 'model provider timed out',
          pending_actor_ids: ['ag_continuity'],
        },
      },
      {
        key: 'chat:r1:failed:0:ag_continuity:2',
        revision: 1,
        actor_id: 'ag_continuity',
        visibility: 'public',
        created_at: 3,
        value: {
          event_type: 'run_failed',
          run_id: 'r1',
          round_index: 0,
          actor_id: 'ag_continuity',
          name: '连续性审校',
          error: 'model provider timed out',
          pending_actor_ids: ['ag_continuity'],
        },
      },
    ];
    render(<GroupChatView projectId="proj-1" room={failedRoom} events={events} />);
    expect(screen.getByText(/model provider timed out：连续性审校。/)).toBeTruthy();
    expect(screen.queryByText(/连续性审校、连续性审校/)).toBeNull();
  });

  it('renders live thinking/writing progress bubble and extracts public_text from partial JSON', () => {
    const activeRoom = room({
      live_progress: {
        actor_id: 'ag_continuity',
        name: '连续性审校',
        role_kind: 'analyst',
        round_index: 0,
        stage: 'writing',
        started_at: Date.now() / 1000 - 12,
        updated_at: Date.now() / 1000,
        partial_text: '{"public_text": "已核对 47 条实体，发现 2 处规则待补',
      },
    });
    render(<GroupChatView projectId="proj-1" room={activeRoom} events={[]} />);
    const live = screen.getByTestId('group-chat-live-progress');
    expect(live.textContent).toContain('连续性审校');
    expect(live.textContent).toContain('正在输出');
    expect(live.textContent).toContain('已核对 47 条实体，发现 2 处规则待补');
    expect(live.textContent).not.toContain('"public_text"');
  });

  it('renders staged proposal receipts with a direct jump to Version Management', () => {
    const onOpenVersion = vi.fn();
    const events: SimulationStageEvent[] = [
      {
        key: 'turn:chat:r1:0:ag_continuity',
        revision: 1,
        actor_id: 'ag_continuity',
        visibility: 'public',
        created_at: 2,
        value: {
          event_type: 'actor_message',
          run_id: 'r1',
          round_index: 0,
          actor_id: 'ag_continuity',
          name: '连续性审校',
          role_kind: 'analyst',
          public_text: '已生成待审提案。',
          staged_proposals: [
            { type: 'entity_create', target: 'proposals', status: 'staged', proposal_id: 'p1', label: '新增 world_rule「因果代价结算规则」' },
            { type: 'blueprint_proposal', target: 'blueprint', status: 'denied', label: 'book', reason: '未授权「提交蓝图待审提案」权限' },
          ],
        },
      },
    ];
    render(<GroupChatView projectId="proj-1" room={room()} events={events} onOpenVersion={onOpenVersion} />);
    const box = screen.getByTestId('group-chat-proposals');
    expect(box.textContent).toContain('[已暂存]');
    expect(box.textContent).toContain('因果代价结算规则');
    expect(box.textContent).toContain('[未授权]');
    fireEvent.click(screen.getByRole('button', { name: '前往版本管理采用' }));
    expect(onOpenVersion).toHaveBeenCalledWith('proposals');
  });

  it('renders member replies with Markdown tables and CJK bold while keeping author text plain', () => {
    const events: SimulationStageEvent[] = [
      authorEvent('**作者原话** | 不转表格 |'),
      memberEvent('**结论已核对。**详情如下：\n\n| 章 | 指标 |\n| --- | --- |\n| 八 | 0 条 |'),
    ];
    render(<GroupChatView projectId="proj-1" room={room()} events={events} />);
    const authorBubble = screen.getByText('**作者原话** | 不转表格 |');
    expect(authorBubble.querySelector('strong')).toBeNull();
    const memberBody = screen.getByTestId('answer-body');
    expect(memberBody.querySelector('strong')?.textContent).toBe('结论已核对。');
    expect(memberBody.querySelector('.preview-table-wrap table tbody tr td')?.textContent).toBe('八');
  });

  it('does not overwrite newer draft text with a failed older send', async () => {
    let rejectSend: ((response: Response) => void) | null = null;
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input).endsWith('/messages') && init?.method === 'POST') {
        return new Promise<Response>((resolve) => { rejectSend = resolve; });
      }
      return json({});
    }));
    render(<GroupChatView projectId="proj-1" room={room()} events={[]} />);
    const input = screen.getByLabelText('创作要求');
    fireEvent.change(input, { target: { value: 'first' } });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    await waitFor(() => expect(rejectSend).not.toBeNull());
    fireEvent.change(input, { target: { value: 'second draft' } });
    rejectSend!(json({ detail: 'provider down' }, 500));
    expect(await screen.findByText(/发送失败：.*provider down/)).toBeTruthy();
    expect((input as HTMLTextAreaElement).value).toBe('second draft');
    // The failed identity is only reused for the exact original text.
    fireEvent.change(input, { target: { value: 'first' } });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    await waitFor(() => expect(vi.mocked(fetch).mock.calls.filter(([, init]) => init?.method === 'POST').length).toBe(2));
  });

  it('does not let a previous room send failure write the new room draft or notice', async () => {
    let rejectSend: ((response: Response) => void) | null = null;
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input).endsWith('/simulations/g1/messages') && init?.method === 'POST') {
        return new Promise<Response>((resolve) => { rejectSend = resolve; });
      }
      return json({});
    }));
    const { rerender } = render(<GroupChatView projectId="proj-1" room={room()} events={[]} />);
    fireEvent.change(screen.getByLabelText('创作要求'), { target: { value: 'first for old room' } });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    await waitFor(() => expect(rejectSend).not.toBeNull());
    rerender(<GroupChatView projectId="proj-1" room={room({ group_id: 'g2', title: '第二间群聊' })} events={[]} />);
    const secondInput = screen.getByLabelText('创作要求');
    fireEvent.change(secondInput, { target: { value: 'draft for new room' } });
    rejectSend!(json({ detail: 'boom' }, 500));
    await waitFor(() => expect(screen.queryByText(/发送失败：.*boom/)).toBeNull());
    expect((secondInput as HTMLTextAreaElement).value).toBe('draft for new room');
  });

  it('reuses the same client_message_id when retrying a failed message with trimmed whitespace', async () => {
    const sentIds: string[] = [];
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input).endsWith('/simulations/g1/messages') && init?.method === 'POST') {
        const body = JSON.parse(String(init.body ?? '{}')) as { client_message_id: string };
        sentIds.push(body.client_message_id);
        return json({ detail: 'network glitch' }, 500);
      }
      return json({});
    }));
    render(<GroupChatView projectId="proj-1" room={room()} events={[]} />);
    const input = screen.getByLabelText('创作要求');
    fireEvent.change(input, { target: { value: '  检查节奏  ' } });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    await waitFor(() => expect(screen.getByText(/发送失败：.*network glitch/)).toBeTruthy());
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    await waitFor(() => expect(sentIds).toHaveLength(2));
    expect(sentIds[1]).toBe(sentIds[0]);
  });

  it('cancels the delayed refresh timer on unmount', async () => {
    vi.useFakeTimers();
    const onRefresh = vi.fn();
    let resolveSend: ((response: Response) => void) | null = null;
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input).endsWith('/simulations/g1/messages') && init?.method === 'POST') {
        return new Promise<Response>((resolve) => { resolveSend = resolve; });
      }
      return json({});
    }));
    const { unmount } = render(<GroupChatView projectId="proj-1" room={room()} events={[]} onRefresh={onRefresh} />);
    fireEvent.change(screen.getByLabelText('创作要求'), { target: { value: '你好' } });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    expect(resolveSend).not.toBeNull();
    unmount();
    vi.advanceTimersByTime(1000);
    expect(onRefresh).not.toHaveBeenCalled();
    vi.useRealTimers();
  });
});


it('opens the exact staged blueprint by trusted project scope and keeps story suggestions in version management', async () => {
  const open=vi.fn();
  const event=memberEvent('待审阅');
  event.value.staged_proposals=[
    { type:'blueprint_proposal',target:'blueprint',status:'staged',proposal_id:'bp3',label:'全书蓝图提案' },
    { type:'entity_create',target:'proposals',status:'staged',proposal_id:'e3',label:'人物' },
    { type:'blueprint_proposal',target:'blueprint',status:'denied',label:'未授权' },
  ];
  const fetch=vi.spyOn(globalThis,'fetch').mockResolvedValueOnce(json({project_id:'proj-1',items:[{
    id:'bp3',scope_key:'chapter:ch1',scope_kind:'chapter',chapter_id:'ch1',status:'proposed',
  }]}));
  render(<GroupChatView projectId="proj-1" room={room()} events={[event]} onOpenAppLink={open}/>);
  fireEvent.click(screen.getByRole('button',{name:'查看蓝图提案'}));
  await waitFor(()=>expect(open).toHaveBeenCalledWith({
    kind:'blueprint-chapter',chapterId:'ch1',tab:'plan',reviewId:'bp3',
  }));
  expect(fetch.mock.calls.some(call=>String(call[0]).includes('draft_id=bp3'))).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'前往版本管理采用'}));
  expect(open).toHaveBeenCalledWith({kind:'version-proposals',proposalId:'e3'});
});

it('keeps a stale blueprint lookup in its original room after switching projects',async()=>{
  const open=vi.fn();
  const event=memberEvent('旧作建议');
  event.value.staged_proposals=[{type:'blueprint_proposal',target:'blueprint',status:'staged',proposal_id:'bp3'}];
  let finish!:()=>void;
  vi.spyOn(globalThis,'fetch').mockImplementationOnce(()=>new Promise(resolve=>{
    finish=()=>resolve(json({project_id:'proj-1',items:[{id:'bp3',scope_key:'book',scope_kind:'book',status:'proposed'}]}));
  }));
  const view=render(<GroupChatView projectId="proj-1" room={room()} events={[event]} onOpenAppLink={open}/>);
  fireEvent.click(screen.getByRole('button',{name:'查看蓝图提案'}));
  view.rerender(<GroupChatView projectId="proj-2" room={room({project_id:'proj-2'})} events={[]} onOpenAppLink={open}/>);
  finish();
  await new Promise(resolve=>setTimeout(resolve, 0));
  expect(open).not.toHaveBeenCalled();
});
