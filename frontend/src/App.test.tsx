import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { App } from './App';
import { useAgentStore } from './state/agent';
import { useLayoutStore } from './state/layout';
import type { AppConfig } from './services/config';
import { localDateTime } from './lib/time';

function config(overrides: Partial<AppConfig> = {}): AppConfig {
  return {
    name: 'StoryIDE',
    version: '0.4.0',
    workspaceRoot: '/tmp/yanxu-test-vault',
    searchEnabled: true,
    demoMode: false,
    alreadyDonated: false,
    autosaveDelayMs: 1000,
    defaultTheme: 'storyide-dark',
    uploadMaxNoteMb: 10,
    sharePublicOrigin: '',
    story: { projectId: 'alpha', proposalsRequireReview: true, schemaVersion: 1 },
    authentication: { enabled: false },
    ...overrides,
  };
}

const sessionRow = (id: string, overrides: Record<string, unknown> = {}) => ({
  id,
  project_id: 'alpha',
  agent_id: 'novelist',
  chapter_id: null,
  title: `续写${id}`,
  context: {},
  authorization_mode: 'ask',
  created_at: '2026-09-20T10:00:00Z',
  updated_at: '2026-09-20T11:00:00Z',
  archived: false,
  ...overrides,
});

const pageOf = (sessions: unknown[], extra: Record<string, unknown> = {}) =>
  ok({ project_id: 'alpha', sessions, next_cursor: null, has_more: false, ...extra });

/** The shell now reads several endpoints; route by URL so none is silently mocked. */
type Route = (url: string, init?: RequestInit) => Promise<Response>;

function stubRoutes(routes: Record<string, Route>) {
  const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    for (const [pattern, handler] of Object.entries(routes)) {
      if (url.includes(pattern)) return handler(url, init);
    }
    return Promise.resolve(new Response('unexpected request ' + url, { status: 500 }));
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

const ok = (body: unknown): Route => async () => Response.json(body);
const status = (code: number): Route => async () => new Response(null, { status: code });
const boom = (): Route => async () => {
  throw new TypeError('Failed to fetch');
};

/** A stream the test can feed frames into, so "one connection" is observable. */
function sseRoute() {
  let push = (_frame: string) => {};
  let end = () => {};
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      push = (frame) => controller.enqueue(new TextEncoder().encode(frame));
      end = () => controller.close();
    },
  });
  const calls: string[] = [];
  return {
    calls,
    push: (frame: string) => push(frame),
    end: () => end(),
    handler: async (url: string) => {
      calls.push(url);
      return new Response(body, {
        status: 200,
        headers: { 'content-type': 'text/event-stream' },
      });
    },
  };
}

const frame = (event: Record<string, unknown>) =>
  `id: ${event.sequence}\nevent: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`;

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  // The Agent store is a module singleton; a leftover open session would make the
  // next case's first render look like a reconnect.
  useAgentStore.getState().reset();
  useLayoutStore.getState().reset();
  localStorage.clear();
  sessionStorage.clear();
});

describe('<App>', () => {
  it('renders the project from a real config round trip', async () => {
    stubRoutes({
      '/api/config': ok(config()),
      '/api/agent/sessions?': pageOf([]),
    });

    render(<App />);

    expect(await screen.findByText('项目 alpha')).toBeTruthy();
  });

  // 首屏 101 / 附录 A 007：左栏顶部那一格是**项目名**，不是应用名；项目还没有名字时
  // 就说「未命名项目」，而不是拿 config.name 顶上。
  it('puts the project’s own name in the rail’s switcher, not the app name', async () => {
    stubRoutes({
      '/api/config': ok(config()),
      '/api/agent/sessions?': pageOf([]),
      '/api/story/projects': ok({
        projects: [{ id: 'alpha', name: '长夜与灯火', conversations: 2, documents: 3 }],
        unclaimed_projects: [],
      }),
    });
    render(<App />);

    const switcher = await screen.findByRole('button', { name: '切换项目' });
    expect(switcher.textContent).toContain('长夜与灯火');
    expect(switcher.textContent).not.toContain('StoryIDE');
  });

  it('calls a project with no catalog row 未命名项目 instead of showing the app name', async () => {
    stubRoutes({
      '/api/config': ok(config()),
      '/api/agent/sessions?': pageOf([]),
      '/api/story/projects': ok({ projects: [], unclaimed_projects: [] }),
    });
    render(<App />);

    const switcher = await screen.findByRole('button', { name: '切换项目' });
    expect(switcher.textContent).toContain('未命名项目');
  });

  it('lists real sessions as tasks', async () => {
    stubRoutes({
      '/api/config': ok(config()),
      '/api/agent/sessions?': pageOf([sessionRow('s1', { title: '续写第八章' })]),
    });

    render(<App />);

    expect(await screen.findByRole('button', { name: /续写第八章/ })).toBeTruthy();
  });

  // F05 / G1：侧栏那一格说的是"这一笔真的在等什么"，判据来自服务端的 `attention`，
  // 不是前端拿授权模式猜的。ask 模式的一个空闲任务与 full 模式的一个空闲任务必须长得一样。
  it('ask 模式但没有服务端待办时，不挂"待处理"', async () => {
    stubRoutes({
      '/api/config': ok(config()),
      '/api/agent/sessions?': pageOf([
        sessionRow('s1', { title: '闲着的 ask 任务', authorization_mode: 'ask' }),
        sessionRow('s2', { title: '闲着的 full 任务', authorization_mode: 'full' }),
      ]),
    });

    render(<App />);
    await screen.findByRole('button', { name: /闲着的 ask 任务/ });

    expect(screen.queryByText('待处理')).toBeNull();
    expect(screen.queryByText(/等你的确认|正在执行|失败了|结果未确认/)).toBeNull();
  });

  it('四种真状态各说各的话', async () => {
    const recent = new Date(Date.now() - 5 * 60_000).toISOString();
    stubRoutes({
      '/api/config': ok(config()),
      '/api/agent/sessions?': pageOf([
        sessionRow('w', { title: '甲等待', attention: 'waiting', updated_at: recent }),
        sessionRow('r', { title: '乙执行', attention: 'running', updated_at: recent }),
        sessionRow('u', { title: '丙未知', attention: 'unknown', updated_at: recent }),
        sessionRow('f', { title: '丁失败', attention: 'failed', updated_at: recent }),
      ]),
    });

    render(<App />);
    await screen.findByRole('button', { name: /甲等待/ });

    expect(screen.getByText('等你的确认')).toBeTruthy();
    expect(screen.getByText('正在执行')).toBeTruthy();
    expect(screen.getByText('结果未确认')).toBeTruthy();
    expect(screen.getByText('失败了')).toBeTruthy();
    // 时间是相对读数：作者扫一眼知道哪一格是刚动过的。
    expect(screen.getAllByText('5 分钟前').length).toBe(4);
  });

  it('相对话说到三十天以内，再旧给本地日期，绝不直出原始 ISO', async () => {
    const longAgo = new Date(Date.now() - 40 * 24 * 60 * 60_000).toISOString();
    stubRoutes({
      '/api/config': ok(config()),
      '/api/agent/sessions?': pageOf([
        sessionRow('s1', { title: '上周的一格', updated_at: new Date(Date.now() - 5 * 24 * 60 * 60_000).toISOString() }),
        sessionRow('s2', { title: '六月的一格', updated_at: longAgo }),
      ]),
    });

    render(<App />);
    const recent = await screen.findByRole('button', { name: /上周的一格/ });
    expect(recent.textContent).toContain('5 天前');

    const old = await screen.findByRole('button', { name: /六月的一格/ });
    const label = (old.textContent ?? '').replace('六月的一格', '');
    expect(label).not.toContain(longAgo);
    // 日期外观属于运行作者机器的 locale，不在这里把 CI 锁成某一种日期顺序或 12/24 小时制。
    expect(label).toBe(localDateTime(longAgo));
    expect(label).not.toMatch(/^\d{4}-\d{2}-\d{2}T.*Z$/);
  });

  it('asks for login rather than rendering a fake workspace when unauthenticated', async () => {
    stubRoutes({ '/api/config': status(401) });

    render(<App />);

    expect(await screen.findByRole('heading', { name: '需要登录' })).toBeTruthy();
    // 光是说一句"要登录"没有出路：这一页是通往 /login 的唯一入口。
    expect(screen.getByRole('link', { name: '前往登录' }).getAttribute('href')).toBe('/login');
  });

  it('treats a 403 as not signed in, not as a read failure', async () => {
    stubRoutes({ '/api/config': status(403) });

    render(<App />);

    expect(await screen.findByRole('heading', { name: '需要登录' })).toBeTruthy();
  });

  it('says the backend is unreachable instead of showing defaults', async () => {
    stubRoutes({ '/api/config': boom() });

    render(<App />);

    expect(await screen.findByRole('heading', { name: '无法连接后端' })).toBeTruthy();
  });

  it('retries the bootstrap for real instead of leaving the author on a dead notice', async () => {
    let attempts = 0;
    stubRoutes({
      '/api/config': async () => {
        attempts += 1;
        if (attempts === 1) throw new TypeError('Failed to fetch');
        return Response.json(config());
      },
    });

    render(<App />);
    expect(await screen.findByRole('heading', { name: '无法连接后端' })).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '重新连接' }));

    await waitFor(() => expect(attempts).toBe(2));
    await waitFor(() => expect(screen.queryByRole('heading', { name: '无法连接后端' })).toBeNull());
  });

  it('rejects a malformed payload instead of inventing a project id', async () => {
    stubRoutes({ '/api/config': ok({ name: 'StoryIDE' }) });

    render(<App />);

    expect(await screen.findByRole('heading', { name: '无法连接后端' })).toBeTruthy();
    expect(screen.getByText(/malformed config payload/)).toBeTruthy();
  });

  it('reports a failed task list as failed, not as an empty project', async () => {
    stubRoutes({
      '/api/config': ok(config()),
      '/api/agent/sessions?': status(500),
    });

    render(<App />);

    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain('任务列表读取失败');
  });

  it('searches on the server through the T13 parameter instead of filtering what loaded', async () => {
    const fetchMock = stubRoutes({
      '/api/config': ok(config()),
      '/api/agent/sessions?': pageOf([sessionRow('s1', { title: '续写第八章' })]),
    });
    render(<App />);
    await screen.findByRole('button', { name: /续写第八章/ });
    fetchMock.mockClear();

    fireEvent.click(screen.getByRole('button', { name: '搜索对话' }));
    fireEvent.change(screen.getByRole('searchbox', { name: '搜索对话' }), { target: { value: '第八章' } });

    await vi.waitFor(() => {
      const url = String(
        fetchMock.mock.calls.find(([input]) => String(input).includes('/api/agent/sessions?'))?.[0] ?? '',
      );
      expect(url).toContain('search=%E7%AC%AC%E5%85%AB%E7%AB%A0');
    });
  });

  it('appends the next cursor page rather than replacing the list', async () => {
    let listCalls = 0;
    stubRoutes({
      '/api/config': ok(config()),
      '/api/agent/sessions?': async () => {
        listCalls += 1;
        return Response.json(
          listCalls === 1
            ? { project_id: 'alpha', sessions: [sessionRow('s1')], next_cursor: 'cur-1', has_more: true }
            : { project_id: 'alpha', sessions: [sessionRow('s2')], next_cursor: null, has_more: false },
        );
      },
    });
    render(<App />);
    await screen.findByRole('button', { name: /续写s1/ });

    fireEvent.click(screen.getByRole('button', { name: /加载更多/ }));

    expect(await screen.findByRole('button', { name: /续写s2/ })).toBeTruthy();
    expect(screen.getByRole('button', { name: /续写s1/ })).toBeTruthy();
  });

  it('opening a task reads its timeline and holds exactly one event stream', async () => {
    const stream = sseRoute();
    stubRoutes({
      '/api/config': ok(config()),
      '/events/stream': stream.handler,
      '/api/agent/sessions/s1?': ok({
        session: sessionRow('s1'),
        turns: [],
        events: [],
        last_sequence: 0,
        has_more: false,
      }),
      '/api/agent/sessions?': pageOf([sessionRow('s1', { title: '续写第八章' })]),
    });
    render(<App />);

    fireEvent.click(await screen.findByRole('button', { name: /续写第八章/ }));

    await vi.waitFor(() => expect(stream.calls).toHaveLength(1));
    expect(stream.calls[0]).toContain('/api/agent/sessions/s1/events/stream');
    expect(stream.calls[0]).toContain('after=0');
    // Still one after the frames arrive: a second stream would double-paint the screen.
    stream.push(frame({ sequence: 1, type: 'run_started', turn_id: 't1' }));
    await vi.waitFor(() => expect(screen.getByTestId('agent-activity')).toBeTruthy());
    expect(useAgentStore.getState().streams.s1.projection.turns.t1.outcome).toBe('running');
    expect(stream.calls).toHaveLength(1);
  });

  it('renders a provider failure as the server reported it, not as an empty answer', async () => {
    const stream = sseRoute();
    stubRoutes({
      '/api/config': ok(config()),
      '/events/stream': stream.handler,
      '/api/agent/sessions/s1/events/recovery?': ok({
        project_id: 'alpha',
        session_id: 's1',
        protocol_version: 1,
        epoch: 'epoch-1',
        cursor: 'cursor-3',
        watermark: 3,
        earliest_replayable_sequence: 1,
        timeline: {
          session: sessionRow('s1'),
          turns: [{ id: 't1', session_id: 's1', status: 'running' }],
          events: [
            { sequence: 1, type: 'run_queued', turn_id: 't1' },
            { sequence: 2, type: 'run_started', turn_id: 't1' },
            { sequence: 3, type: 'model_started', turn_id: 't1' },
          ],
          last_sequence: 3,
          has_more: false,
        },
      }),
      '/api/agent/sessions?': pageOf([sessionRow('s1', { title: '续写第八章' })]),
    });
    render(<App />);
    fireEvent.click(await screen.findByRole('button', { name: /续写第八章/ }));
    await vi.waitFor(() => expect(stream.calls).toHaveLength(1));

    stream.push(
      frame({
        sequence: 4,
        type: 'run_failed',
        turn_id: 't1',
        payload: { code: 'provider_unavailable', message: '模型服务不可用', retryable: true },
      }),
    );

    expect(await screen.findByText('失败')).toBeTruthy();
    expect(screen.getByText(/provider_unavailable/)).toBeTruthy();
    expect(screen.getByText('模型服务不可用')).toBeTruthy();
    // The connection is still up; only this turn failed. The two must not collapse.
    expect(screen.getByTestId('stream-status').textContent).toBe('已连接');
    // Nothing may claim the author's request produced text.
    expect(screen.queryByText(/^Agent$/)).toBeNull();
  });

  it('sends the composer text to the real message endpoint with a request id', async () => {
    const sent: Array<{ url: string; body: Record<string, unknown> }> = [];
    stubRoutes({
      '/api/config': ok(config()),
      '/context-preview': ok({
        project_id: 'alpha',
        session_id: 's1',
        chapter_id: '',
        scene: 'chapter_generation',
        scope: 'pov',
        fingerprint: 'context-fingerprint',
        preparation_id: 'preparation-1',
        viewer_filter_applied: true,
        purpose_applied: 'pov_missing',
        manifest: [],
        coverage_gaps: [],
        budget: { selected_count: 0, used_chars: 0, max_chars: 12000 },
        pins: { resolved: [], refused: [] },
      }),
      '/messages': async (url, init) => {
        sent.push({ url, body: JSON.parse(String(init?.body)) as Record<string, unknown> });
        return Response.json({
          created: true,
          session: sessionRow('s1'),
          turn: { id: 't9', session_id: 's1', status: 'queued' },
        });
      },
      '/api/agent/sessions/s1?': ok({
        session: sessionRow('s1'),
        turns: [],
        events: [],
        last_sequence: 0,
        has_more: false,
      }),
      '/api/agent/sessions?': pageOf([sessionRow('s1', { title: '续写第八章' })]),
      '/events/stream': async () => new Response(null, { status: 200 }),
    });
    render(<App />);
    fireEvent.click(await screen.findByRole('button', { name: /续写第八章/ }));

    const box = await screen.findByLabelText('创作要求');
    fireEvent.change(box, { target: { value: '把结尾改得更冷一点' } });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));

    await vi.waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0].url).toContain('/api/agent/sessions/s1/messages?project_id=alpha');
    expect(sent[0].body.content).toBe('把结尾改得更冷一点');
    expect(String(sent[0].body.request_id)).toMatch(/[0-9a-f-]{8,}/);
    // The draft clears only because the server accepted the turn.
    await vi.waitFor(() => expect(screen.getByLabelText('创作要求')).toHaveProperty('value', ''));
  });

  it('首页没有输入时禁发，作者可以直接输入开始新对话', async () => {
    stubRoutes({
      '/api/config': ok(config()),
      '/api/agent/sessions?': pageOf([]),
    });
    render(<App />);
    await screen.findByText('项目 alpha');

    const send = screen.getByRole('button', { name: '发送' });
    expect((send as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByRole('textbox', { name: '创作要求' }), { target: { value: '开始讨论这本书' } });
    expect((send as HTMLButtonElement).disabled).toBe(false);
  });
});
