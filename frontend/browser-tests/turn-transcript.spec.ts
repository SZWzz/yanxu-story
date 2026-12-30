import { expect, test } from '@playwright/test';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';

// Only public Timeline/SSE fixtures are supplied to the real built workspace.
// The Playwright backend uses a throwaway vault; no model or author task is run.
for (const viewport of [{ width: 745, height: 836 }, { width: 1280, height: 900 }]) {
  test(`thinking, answers and tools remain chronological at ${viewport.width}px`, async ({ page, request }, testInfo) => {
    await ensureExistingStoryWorkspace(request);
    await page.setViewportSize(viewport);
    const project = (await (await request.get('/api/config')).json()).story.projectId;
    const title = `分段展示 ${viewport.width}`;
    const session = await (await request.post(`/api/agent/sessions?project_id=${project}`, { data: { title } })).json();
    const base = await (await request.get(`/api/agent/sessions/${session.id}?project_id=${project}`)).json();
    const recovery = await (await request.get(`/api/agent/sessions/${session.id}/events/recovery?project_id=${project}`)).json();
    let finished = false;
    const event = (sequence: number, type: string, payload: Record<string, unknown> = {}, status?: string) => ({
      sequence, type, status, turn_id: 'transcript-turn', attempt_id: 'transcript-attempt', run_id: 'transcript-run',
      created_at: new Date(Date.now() - 12_000 + sequence * 500).toISOString(), payload,
    });
    const initial = [
      event(1, 'run_started', { prompt: '核对两个人物的关系，再整理结论' }),
      event(2, 'context_dispatched'),
      event(3, 'assistant_thinking_delta', { thinking_delta: '先确认资料范围和人物身份。' }),
      event(4, 'assistant_message_delta', { text_delta: '我先读取关系资料。' }),
      event(5, 'tool_requested', { tool_name: 'read_chapter', tool_call_id: 'read-one', args: { chapter_id: 'chapter-5' } }),
      event(6, 'tool_finished', { tool_name: 'read_chapter', tool_call_id: 'read-one' }, 'succeeded'),
      event(7, 'context_dispatched'),
      event(8, 'assistant_thinking_delta', { thinking_delta: '资料已读到，继续核对两人的关系。' }),
    ];
    const finalEvents = [
      event(9, 'assistant_message_delta', { text_delta: '关系已经核对，接下来可以整理结论。' }),
      event(10, 'assistant_message_completed', { text: '我先读取关系资料。关系已经核对，接下来可以整理结论。' }),
      event(11, 'run_finished', {}, 'succeeded'),
    ];
    const events = () => finished ? [...initial, ...finalEvents] : initial;
    const timeline = () => ({
      ...base, events: events(), last_sequence: finished ? 11 : 8, has_more: false,
      turns: [{
        id: 'transcript-turn', session_id: session.id, status: finished ? 'succeeded' : 'running',
        prompt: '核对两个人物的关系，再整理结论', attempt_count: 1,
        assistant_text: finished ? '我先读取关系资料。关系已经核对，接下来可以整理结论。' : '我先读取关系资料。',
      }],
    });
    await page.route(`**/api/agent/sessions/${session.id}**`, async route => {
      const url = new URL(route.request().url());
      if (url.pathname.endsWith('/events/stream')) {
        const after = Number(url.searchParams.get('after') ?? 0);
        const body = events().filter(e => e.sequence > after).map(e => `data: ${JSON.stringify(e)}\n\n`).join('');
        await route.fulfill({ contentType: 'text/event-stream', body: body || ': heartbeat\n\n' });
      } else if (url.pathname.endsWith('/events/recovery')) {
        await route.fulfill({ json: { ...recovery, watermark: finished ? 11 : 8, timeline: timeline() } });
      } else if (url.pathname.endsWith('/events')) {
        const after = Number(url.searchParams.get('after') ?? 0);
        await route.fulfill({
          json: {
            events: events().filter(e => e.sequence > after),
            last_sequence: finished ? 11 : 8,
            has_more: false,
          },
        });
      } else if (url.pathname === `/api/agent/sessions/${session.id}`) {
        await route.fulfill({ json: timeline() });
      } else await route.continue();
    });
    const openSession = async () => {
      await expect(page.getByTestId('workspace-status')).toBeVisible();
      const expand = page.getByRole('button', { name: '展开任务侧栏', exact: true });
      if (await expand.isVisible()) await expand.click();
      await page.getByRole('button', { name: '搜索对话', exact: true }).click();
      await page.getByRole('searchbox', { name: '搜索对话' }).fill(title);
      await page.locator('#sidebar-task-list li').filter({ hasText: title }).getByTestId('sidebar-task-select').click();
      const collapse = page.getByRole('button', { name: '收起任务侧栏', exact: true });
      if (viewport.width < 900 && await collapse.isVisible()) await collapse.click();
    };
    await page.goto('/');
    await openSession();
    const row = page.locator('[data-turn="transcript-turn"]');
    await expect(row.getByTestId('execution-log')).toHaveCount(1);
    await expect(row.getByTestId('execution-process-group')).toHaveCount(1);
    await expect(row.getByTestId('answer-body')).toHaveCount(1);
    await expect(row.getByTestId('tool-call-chips')).toHaveCount(0);
    expect(await row.locator('[data-transcript-kind]').evaluateAll(nodes => nodes.map(n => n.getAttribute('data-transcript-kind'))))
      .toEqual(['thinking', 'answer', 'process']);
    const firstThought = row.getByTestId('execution-log');
    const processGroup = row.getByTestId('execution-process-group');
    await expect(firstThought.getByRole('button')).toHaveAttribute('aria-expanded', 'false');
    await expect(processGroup.getByRole('button')).toHaveAttribute('aria-expanded', 'false');
    await expect(processGroup.getByRole('button')).toContainText('正在思考 · 已调用 1 次工具');
    const firstThoughtPanelId = await firstThought.getByRole('button').getAttribute('aria-controls');
    expect(firstThoughtPanelId).toBeTruthy();
    await expect(page.locator(`#${firstThoughtPanelId}`)).toHaveCSS('display', 'none');

    // Expand the process group and confirm both the tool row and the live thinking text appear directly.
    await processGroup.getByRole('button').click();
    await expect(processGroup.getByRole('button').first()).toHaveAttribute('aria-expanded', 'true');
    await expect(processGroup.getByRole('list', { name: '工具步骤' }).getByRole('button', { name: /读取/ })).toBeVisible();
    await expect(processGroup.getByText('资料已读到，继续核对两人的关系。', { exact: true })).toBeVisible();
    const activity = await row.getByTestId('agent-activity').boundingBox();
    const firstThoughtBox = await firstThought.boundingBox();
    expect(activity!.y).toBeLessThan(firstThoughtBox!.y);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath('segments-running.png'), fullPage: true });

    finished = true;
    await expect(row.getByTestId('answer-body')).toHaveCount(2, { timeout: 15_000 });
    await expect(row.getByText('我先读取关系资料。', { exact: true })).toHaveCount(1);
    await expect(row.getByText('关系已经核对，接下来可以整理结论。', { exact: true })).toHaveCount(1);
    await expect(row.getByTestId('agent-activity')).toHaveCount(0);
    await expect(processGroup.getByRole('button').first()).toContainText('执行过程 · 1 次工具调用');
    expect(await row.textContent()).not.toContain('思考中…');

    await page.reload();
    await openSession();
    await expect(row.getByTestId('answer-body')).toHaveCount(2);
    await expect(row.getByTestId('execution-log')).toHaveCount(1);
    await expect(row.getByTestId('execution-process-group')).toHaveCount(1);
    await expect(row.getByTestId('tool-call-chips')).toHaveCount(0);
    await expect(row.getByTestId('execution-process-group').getByRole('button')).toHaveAttribute('aria-expanded', 'false');
    await expect(row.getByTestId('execution-process-group').getByRole('button')).toContainText('执行过程 · 1 次工具调用');
    expect(await row.textContent()).not.toContain('思考中…');
    await expect(row.getByText('关系已经核对，接下来可以整理结论。', { exact: true })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath('segments-restored.png'), fullPage: true });
  });
}
