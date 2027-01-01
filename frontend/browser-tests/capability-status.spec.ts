import { expect, test, type APIResponse, type TestInfo } from '@playwright/test';
import { createServer } from 'node:net';
import type { ChildProcess } from 'node:child_process';
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';

import { expireAgentAttemptLease, startIsolatedBackend, startStubProvider, type IsolatedBackend } from './isolatedBackend';
import { fillSidebarSearch } from './sidebar';

const ANSWER = '故事资料已按批准内容更新，并记录了版本。';
const TITLE = '能力状态验收：批次生效与资料审批';
const ORIGINAL_CONTENT = '# 第一章\n\n旧正文。';
const UPDATED_SUMMARY = '作者批准后才写入的新简介。';
const repoRoot = join(process.cwd(), '..');

let backend: IsolatedBackend | undefined;
let stubs: ChildProcess[] = [];
let projectId = '';
let stubPort = 0;
let planFile = '';

test.use({ actionTimeout: 15_000, viewport: { width: 1600, height: 900 } });

async function freePort(): Promise<number> {
  const server = createServer();
  await new Promise<void>((resolve, reject) => {
    server.once('error', reject);
    server.listen(0, '127.0.0.1', resolve);
  });
  const address = server.address();
  if (!address || typeof address === 'string') throw new Error('could not reserve a local port');
  const port = address.port;
  await new Promise<void>((resolve, reject) => server.close((error) => error ? reject(error) : resolve()));
  return port;
}

async function waitForStub(): Promise<void> {
  const deadline = Date.now() + 30_000;
  for (;;) {
    try {
      if ((await backend!.api.get(`http://127.0.0.1:${stubPort}/v1/models`)).ok()) return;
    } catch {
      // The deterministic provider is still starting.
    }
    if (Date.now() > deadline) throw new Error(`stub provider never answered on ${stubPort}`);
    await new Promise((resolve) => setTimeout(resolve, 200));
  }
}

async function startProvider(toolPlan: unknown, info: TestInfo, delaySeconds = 0, replyText = ANSWER): Promise<void> {
  const planDir = mkdtempSync(join(tmpdir(), 'storyide-capability-plan-'));
  planFile = join(planDir, 'tool-plan.json');
  writeFileSync(planFile, JSON.stringify(toolPlan), 'utf-8');
  stubs.push(startStubProvider(repoRoot, stubPort, replyText, delaySeconds, planFile));
  await waitForStub();
  const configured = await backend!.api.put(`/api/story/model-settings?project_id=${projectId}`, {
    data: {
      provider: 'openai',
      base_url: `http://127.0.0.1:${stubPort}/v1`,
      model: 'stub-capability-status',
      api_key: 'sk-capability-status-isolated',
      timeout_seconds: 30,
    },
  });
  expect(configured.status(), 'isolated model settings were not accepted').toBe(200);
  await info.attach('provider-tool-plan.json', { path: planFile, contentType: 'application/json' });
}

async function replaceProvider(toolPlan: unknown, info: TestInfo, replyText = ANSWER): Promise<void> {
  const previousPlanFile = planFile;
  stubPort = await freePort();
  await startProvider(toolPlan, info, 0, replyText);
  // The old stub has already loaded its plan in memory; keep that process alive
  // until teardown so switching ports cannot interrupt an in-flight Provider read.
  if (previousPlanFile) rmSync(dirname(previousPlanFile), { recursive: true, force: true });
}

async function createChapter(title: string, content = ORIGINAL_CONTENT) {
  const response = await backend!.api.post(`/api/story/chapters?project_id=${projectId}`, {
    data: { note_path: `chapters/${title}.md`, title, content },
  });
  expect(response.status(), `could not seed an isolated chapter: ${await response.text()}`).toBe(200);
  return await response.json() as { id: string; current_revision_id: string; content?: string };
}

async function createSession(title: string, authorizationMode = 'ask') {
  const response = await backend!.api.post(`/api/agent/sessions?project_id=${projectId}`, {
    data: { title, authorization_mode: authorizationMode },
  });
  expect(response.status(), 'could not create an isolated Agent session').toBe(200);
  return await response.json() as { id: string };
}

async function json(response: APIResponse): Promise<unknown> {
  return await response.json();
}

type ProviderRequest = {
  tools?: Array<{
    function: {
      name: string;
      parameters?: { required?: string[]; properties?: { op?: { enum?: string[] } } };
    };
  }>;
};

async function captureProviderRequests() {
  const capture = await backend!.api.get(`http://127.0.0.1:${stubPort}/__test__/requests`);
  expect(capture.status(), 'could not inspect isolated Provider wire requests').toBe(200);
  return await capture.json() as { requests: ProviderRequest[] };
}

function expectDeclaredOperation(request: ProviderRequest | undefined, family: string, operation: string) {
  const parameters = request?.tools?.find((tool) => tool.function.name === family)?.function.parameters;
  expect(parameters?.required, `${family} 应要求指定 op`).toContain('op');
  expect(parameters?.properties?.op?.enum, `${family} 未声明 ${operation}`).toContain(operation);
}

function expectHistoryActivation([before, after]: ProviderRequest[]) {
  const declared = before?.tools?.flatMap(({ function: tool }) => [
    tool.name, ...(tool.parameters?.properties?.op?.enum ?? []),
  ]);
  expect(declared).toContain('request_tool_capabilities');
  expect(declared, '首批请求不应提前暴露历史读取工具').not.toContain('list_story_commits');
  expectDeclaredOperation(after, 'yx_story_read', 'list_story_commits');
}

test.beforeEach(async ({}, info) => {
  const backendPort = await freePort();
  stubPort = await freePort();
  const appTarget = info.title.includes('依赖缺失')
    ? 'capability_dependency_app:app'
    : 'backend.main:app';
  backend = await startIsolatedBackend(backendPort, {}, appTarget);
  projectId = String((await (await backend.api.get('/api/config')).json()).story.projectId);
});

test.afterEach(async () => {
  for (const provider of stubs) provider.kill('SIGTERM');
  stubs = [];
  await backend?.stop();
  backend = undefined;
  if (planFile) {
    rmSync(join(planFile, '..'), { recursive: true, force: true });
    planFile = '';
  }
});

test('可选能力排队生效后，真实审批才提交故事资料和 Story Commit', async ({ page }, info) => {
  test.setTimeout(180_000);
  const entityResponse = await backend!.api.post(`/api/story/entities?project_id=${projectId}`, {
    data: { kind: 'place', name: 'CS06 能力审批地点', summary: '原始地点简介。' },
  });
  expect(entityResponse.status(), `could not seed an isolated entity: ${await entityResponse.text()}`).toBe(200);
  const entity = await entityResponse.json() as { id: string; revision_id: string; summary: string };
  const beforeEntity = (await json(await backend!.api.get(
    `/api/story/entities/${entity.id}?project_id=${projectId}`,
  ))) as { summary: string };
  const beforeCommits = (await json(await backend!.api.get(`/api/story/commits?project_id=${projectId}`))) as {
    commits: { id: string }[];
  };
  const session = await createSession(TITLE, 'ask');

  await startProvider([
    [{
      id: 'call_discover_story_history',
      function: {
        name: 'request_tool_capabilities',
        arguments: { groups: ['story.history'] },
      },
    }],
    [{
      id: 'call_list_story_commits_after_activation',
      function: {
        name: 'yx_story_read',
        arguments: { op: 'list_story_commits', limit: 5 },
      },
    }],
    [{
      id: 'call_write_approved_material',
      function: {
        name: 'yx_materials_write',
        arguments: {
          op: 'write_material_change',
          entity_id: entity.id,
          source_revision: entity.revision_id,
          changes: { summary: UPDATED_SUMMARY },
          reason: 'CS06 能力生效后的审批写入',
        },
      },
    }],
  ], info);

  await page.goto(`${backend!.origin}/`);
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await fillSidebarSearch(page, TITLE);
  const row = page.locator('#sidebar-task-list li').filter({ hasText: TITLE });
  await expect(row).toHaveCount(1);
  await row.getByTestId('sidebar-task-select').click();
  await expect(page.getByTestId('stream-status')).toContainText('已连接');

  const sent = page.waitForRequest(
    (request) => request.method() === 'POST' && /\/api\/agent\/sessions\/[^/]+\/messages$/.test(new URL(request.url()).pathname),
  );
  await page.getByLabel('创作要求').fill('先看一下项目和当前章节，总结本书进展，并更新已有地点档案“CS06 能力审批地点”的简介，直接写入设定。');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  expect(new URL((await sent).url()).pathname.split('/')[4]).toBe(session.id);

  const waiting = page.locator('[data-outcome="waiting"]');
  await expect(waiting, '模型完成能力申请和写工具调用后没有进入真实审批等待').toBeVisible({ timeout: 60_000 });
  const approval = page.getByTestId('interaction-detail');
  await expect(approval).toContainText('write_material_change');
  await approval.getByRole('button', { name: /展开完整预览/ }).click();
  await expect(page.getByTestId('approval-preview')).toContainText(UPDATED_SUMMARY);

  const eventsBeforeApproval = await backend!.api.get(`/api/agent/sessions/${session.id}/events?after=0`);
  expect(eventsBeforeApproval.status()).toBe(200);
  const durableBeforeApproval = await eventsBeforeApproval.json();
  const eventPayload = durableBeforeApproval as {
    events?: Array<{ type?: string; sequence?: number; payload?: Record<string, unknown> }>;
  };
  const durableEvents = eventPayload.events ?? [];
  const statusEvents = durableEvents.filter((event) => event.type === 'capability_status_changed');
  expect(statusEvents).toHaveLength(2);
  expect(statusEvents.map((event) => event.payload?.declaration_state)).toEqual(['queued', 'active']);
  expect(statusEvents.map((event) => event.payload?.reason_code)).toEqual([
    'awaiting_batch_boundary',
    'declarations_activated',
  ]);
  expect(statusEvents.map((event) => event.payload?.next_action)).toEqual(['wait_batch', 'continue']);
  expect(statusEvents.every((event) => event.payload?.capability === 'story.history')).toBe(true);
  expect(statusEvents[1]?.payload?.request_id).toBe(statusEvents[0]?.payload?.request_id);
  expect(statusEvents[1]?.payload?.source_tool_call_id).toBe(statusEvents[0]?.payload?.source_tool_call_id);
  expect(statusEvents[0]?.payload?.exposure_version).toEqual(expect.any(Number));
  expect(statusEvents[1]?.payload?.exposure_version).toBeGreaterThan(
    statusEvents[0]?.payload?.exposure_version as number,
  );
  const historyReadCall = durableEvents.find(
    (event) => event.type === 'tool_requested' && event.payload?.tool_name === 'list_story_commits',
  );
  const approvalRequiredEvents = durableEvents.filter((event) => event.type === 'approval_required');
  expect(statusEvents[1]?.sequence).toBeLessThan(historyReadCall?.sequence as number);
  expect(approvalRequiredEvents, '能力声明本身不应创建审批交互').toHaveLength(1);
  expect(approvalRequiredEvents[0]?.sequence, '真实故事写入审批应发生在能力激活和读取之后')
    .toBeGreaterThan(historyReadCall?.sequence as number);
  const serializedBeforeApproval = JSON.stringify(durableBeforeApproval);
  expect(serializedBeforeApproval).toContain('approval_required');
  expect(serializedBeforeApproval).toContain('write_material_change');

  const { requests } = await captureProviderRequests();
  expect(requests.length, '未捕获发现、能力激活与审批工具的 Provider 请求').toBeGreaterThanOrEqual(3);
  expectHistoryActivation(requests);
  expectDeclaredOperation(requests[2], 'yx_materials_write', 'write_material_change');

  await info.attach('approval-events-before-decision.json', {
    body: Buffer.from(JSON.stringify(durableBeforeApproval, null, 2)),
    contentType: 'application/json',
  });

  const currentBeforeApproval = (await json(await backend!.api.get(
    `/api/story/entities/${entity.id}?project_id=${projectId}`,
  ))) as { summary: string };
  const commitsBeforeApproval = (await json(await backend!.api.get(
    `/api/story/commits?project_id=${projectId}`,
  ))) as { commits: { id: string }[] };
  expect(currentBeforeApproval.summary).toBe(beforeEntity.summary);
  expect(commitsBeforeApproval.commits.map((commit) => commit.id)).toEqual(beforeCommits.commits.map((commit) => commit.id));
  await info.attach('entity-and-commits-before-approval.json', {
    body: Buffer.from(JSON.stringify({ chapter: currentBeforeApproval, commits: commitsBeforeApproval }, null, 2)),
    contentType: 'application/json',
  });
  await page.screenshot({ path: info.outputPath('waiting-for-real-approval.png'), fullPage: true });

  const turnId = (await waiting.getAttribute('data-turn')) ?? '';
  expect(turnId).not.toBe('');
  await page.getByTestId('interaction-detail').getByRole('button', { name: '批准', exact: true }).click();
  await expect(page.locator('[data-outcome="succeeded"]').first(), '批准后回合没有完成').toBeVisible({ timeout: 60_000 });

  const afterEntity = (await json(await backend!.api.get(
    `/api/story/entities/${entity.id}?project_id=${projectId}`,
  ))) as { summary: string; revision_id: string };
  const afterCommits = (await json(await backend!.api.get(
    `/api/story/commits?project_id=${projectId}`,
  ))) as { commits: { id: string; message: string; author: string }[] };
  expect(afterEntity.summary).toBe(UPDATED_SUMMARY);
  expect(afterEntity.revision_id).not.toBe(entity.revision_id);
  expect(afterCommits.commits).toHaveLength(beforeCommits.commits.length + 1);
  expect(afterCommits.commits[0]?.author).toBe('agent-authorized');
  expect(afterCommits.commits[0]?.message).toBe('Agent 已确认的故事变更');

  const eventsAfterApproval = await backend!.api.get(`/api/agent/sessions/${session.id}/events?after=0`);
  const durableAfterApproval = await eventsAfterApproval.json();
  await info.attach('durable-events-and-story-commit-after-approval.json', {
    body: Buffer.from(JSON.stringify({ events: durableAfterApproval, entity: afterEntity, commits: afterCommits }, null, 2)),
    contentType: 'application/json',
  });
  await page.screenshot({ path: info.outputPath('approved-story-commit.png'), fullPage: true });
});

test('取消后保留已生效能力事实，旧 Provider 响应不能再触发写入', async ({ page }, info) => {
  test.setTimeout(180_000);
  const title = '能力状态验收：取消与迟到响应';
  const chapter = await createChapter('CS06-取消迟到章');
  const original = (await json(await backend!.api.get(
    `/api/story/chapters/${chapter.id}?project_id=${projectId}`,
  ))) as { content: string };
  const initialCommits = (await json(await backend!.api.get(`/api/story/commits?project_id=${projectId}`))) as {
    commits: { id: string }[];
  };
  const session = await createSession(title, 'ask');
  await startProvider([
    [{ id: 'call_cancel_discovery', function: { name: 'request_tool_capabilities', arguments: { groups: ['story.semantics'] } } }],
    [{
      id: 'call_late_write',
      function: {
        name: 'yx_chapter_write',
        arguments: {
          op: 'write_chapter',
          chapter_id: chapter.id,
          content: '# 第一章\n\n迟到的 Provider 响应不应写入。',
          expected_revision_id: chapter.current_revision_id,
          author_message: 'CS06 取消后不得提交',
        },
      },
    }],
  ], info, 8);

  await page.goto(`${backend!.origin}/`);
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await fillSidebarSearch(page, title);
  const row = page.locator('#sidebar-task-list li').filter({ hasText: title });
  await expect(row).toHaveCount(1);
  await row.getByTestId('sidebar-task-select').click();
  await expect(page.getByTestId('stream-status')).toContainText('已连接');
  await page.getByLabel('创作要求').fill('请更新第一章正文，同时读取人物档案，并核对人物称谓。');
  await page.getByRole('button', { name: '发送', exact: true }).click();

  const activeStatusExists = async () => {
    const response = await backend!.api.get(`/api/agent/sessions/${session.id}/events?after=0`);
    const payload = await response.json();
    const serialized = JSON.stringify(payload);
    return serialized.includes('"declaration_state":"active"');
  };
  await expect.poll(activeStatusExists, { timeout: 60_000, message: '取消前没有看到能力排队并实际生效' }).toBe(true);

  const cancel = page.getByRole('button', { name: '中止当前请求', exact: true });
  await expect(cancel, '能力生效后的 Provider 请求没有保持为进行中').toBeVisible({ timeout: 15_000 });
  await cancel.click();
  await expect(page.locator('[data-outcome="canceled"]').first(), '回合没有进入持久取消状态').toBeVisible({ timeout: 30_000 });
  await page.screenshot({ path: info.outputPath('canceled-with-active-capability.png'), fullPage: true });

  // The stub is still sleeping on the second provider request. Let its planned write
  // arrive after cancellation, then prove the old run cannot create an interaction or commit.
  await page.waitForTimeout(9_000);
  const afterCancelEvents = await backend!.api.get(`/api/agent/sessions/${session.id}/events?after=0`);
  expect(afterCancelEvents.status()).toBe(200);
  const durableEvents = await afterCancelEvents.json();
  const eventText = JSON.stringify(durableEvents);
  expect(eventText).toContain('capability_status_changed');
  expect(eventText).toContain('"declaration_state":"active"');
  expect(eventText).toContain('cancel');
  expect(eventText).not.toContain('call_late_write');

  const afterChapter = (await json(await backend!.api.get(
    `/api/story/chapters/${chapter.id}?project_id=${projectId}`,
  ))) as { content: string };
  const afterCommits = (await json(await backend!.api.get(
    `/api/story/commits?project_id=${projectId}`,
  ))) as { commits: { id: string }[] };
  expect(afterChapter.content).toBe(original.content);
  expect(afterCommits.commits.map((commit) => commit.id)).toEqual(initialCommits.commits.map((commit) => commit.id));
  await info.attach('cancellation-durable-events-and-business-state.json', {
    body: Buffer.from(JSON.stringify({ events: durableEvents, chapter: afterChapter, commits: afterCommits }, null, 2)),
    contentType: 'application/json',
  });

  await page.reload();
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await fillSidebarSearch(page, title);
  const refreshedRow = page.locator('#sidebar-task-list li').filter({ hasText: title });
  await expect(refreshedRow).toHaveCount(1);
  await refreshedRow.getByTestId('sidebar-task-select').click();
  await expect(page.locator('[data-outcome="canceled"]').first(), '刷新后取消事实消失').toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId('capability-status-summary')).toHaveCount(0);
  await page.screenshot({ path: info.outputPath('canceled-after-refresh.png'), fullPage: true });
});

test('租约过期恢复后显式重试生成新 run，旧 Provider 正文不能覆盖新结果', async ({ page }, info) => {
  test.setTimeout(180_000);
  const title = '能力状态验收：恢复后重试与迟到 run';
  const session = await createSession(title, 'ask');
  const oldReply = '旧 run 迟到正文不能覆盖新 run。';
  await startProvider([], info, 8, oldReply);

  await page.goto(`${backend!.origin}/`);
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await fillSidebarSearch(page, title);
  const row = page.locator('#sidebar-task-list li').filter({ hasText: title });
  await expect(row).toHaveCount(1);
  await row.getByTestId('sidebar-task-select').click();
  await expect(page.getByTestId('stream-status')).toContainText('已连接');

  const submitted = page.waitForResponse((response) => {
    const request = response.request();
    return request.method() === 'POST'
      && /\/api\/agent\/sessions\/[^/]+\/messages$/.test(new URL(request.url()).pathname);
  });
  await page.getByLabel('创作要求').fill('请完成一次简短的状态恢复验收。');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  const accepted = await submitted;
  expect(accepted.status()).toBe(202);
  const submission = await accepted.json() as { turn?: { id?: string } };
  const requestId = String(accepted.request().postDataJSON().request_id);
  let turnId = String(submission.turn?.id || '');
  // 接受请求时可能仍在准备上下文，按原 request_id 读取持久化准备状态。
  await expect.poll(async () => {
    const response = await backend!.api.get(`/api/agent/sessions/${session.id}/submissions/${encodeURIComponent(requestId)}?project_id=${projectId}`);
    const state = await response.json() as { turn?: { id?: string } };
    turnId = String(state.turn?.id || '');
    return turnId;
  }, { timeout: 30_000 }).not.toBe('');

  const providerHasRequest = async () => {
    const response = await backend!.api.get(`http://127.0.0.1:${stubPort}/__test__/requests`);
    const payload = await response.json() as { requests?: unknown[] };
    return (payload.requests?.length ?? 0) > 0;
  };
  await expect.poll(providerHasRequest, { timeout: 30_000, message: '旧 run 没有进入延迟 Provider 请求' }).toBe(true);

  const timelineResponse = await backend!.api.get(`/api/agent/sessions/${session.id}`);
  expect(timelineResponse.status()).toBe(200);
  const initialTimeline = await timelineResponse.json() as {
    turns?: Array<{ id?: string; attempts?: Array<{ id?: string; run_id?: string; status?: string }> }>;
  };
  const initialTurn = initialTimeline.turns?.find((turn) => turn.id === turnId);
  const oldAttempt = initialTurn?.attempts?.at(-1);
  expect(oldAttempt?.id).toBeTruthy();
  expect(oldAttempt?.run_id).toBeTruthy();
  expect(oldAttempt?.status).toBe('running');

  expireAgentAttemptLease(backend!.vault, String(oldAttempt!.id));
  await replaceProvider([], info);
  const retryResponse = await backend!.api.post(
    `/api/agent/sessions/${session.id}/turns/${turnId}/retry?project_id=${projectId}`,
  );
  expect(retryResponse.status(), `recovered turn was not retryable: ${await retryResponse.text()}`).toBe(200);

  await expect(
    page.locator('[data-outcome="succeeded"]').filter({ hasText: ANSWER }).first(),
    '新 run 没有完成或旧 Provider 正文覆盖了新结果',
  ).toBeVisible({ timeout: 60_000 });
  const finalResponse = await backend!.api.get(`/api/agent/sessions/${session.id}`);
  expect(finalResponse.status()).toBe(200);
  const finalTimeline = await finalResponse.json() as {
    turns?: Array<{
      id?: string;
      status?: string;
      assistant_text?: string;
      attempts?: Array<{ id?: string; run_id?: string; status?: string; retry_of_attempt_id?: string | null }>;
    }>;
  };
  const finalTurn = finalTimeline.turns?.find((turn) => turn.id === turnId);
  const attempts = finalTurn?.attempts ?? [];
  const recoveredAttempt = attempts.find((attempt) => attempt.id === oldAttempt?.id);
  const retriedAttempt = attempts.at(-1);
  expect(finalTurn?.status).toBe('succeeded');
  expect(finalTurn?.assistant_text).toBe(ANSWER);
  expect(recoveredAttempt?.status).toBe('outcome_unknown');
  expect(retriedAttempt?.id).not.toBe(oldAttempt?.id);
  expect(retriedAttempt?.run_id).not.toBe(oldAttempt?.run_id);
  expect(retriedAttempt?.retry_of_attempt_id).toBe(oldAttempt?.id);
  expect(retriedAttempt?.status).toBe('succeeded');

  const eventsResponse = await backend!.api.get(`/api/agent/sessions/${session.id}/events?after=0`);
  expect(eventsResponse.status()).toBe(200);
  const eventsPayload = await eventsResponse.json() as {
    events?: Array<{
      type?: string;
      status?: string;
      sequence?: number;
      turn_id?: string;
      payload?: { retry_of_attempt_id?: string | null };
    }>;
  };
  const events = eventsPayload.events ?? [];
  const recoveredEvent = events.find(
    (event) => event.type === 'run_unknown' && event.turn_id === turnId && event.status === 'outcome_unknown',
  );
  const retryEvent = events.find(
    (event) => event.type === 'run_retry' && event.turn_id === turnId
      && event.payload?.retry_of_attempt_id === oldAttempt?.id,
  );
  expect(recoveredEvent?.sequence).toEqual(expect.any(Number));
  expect(retryEvent?.sequence).toBeGreaterThan(recoveredEvent?.sequence ?? Number.MAX_SAFE_INTEGER);
  await info.attach('recovered-retry-timeline-and-events.json', {
    body: Buffer.from(JSON.stringify({ turn: finalTurn, events }, null, 2)),
    contentType: 'application/json',
  });
  await page.screenshot({ path: info.outputPath('recovered-retry-succeeded.png'), fullPage: true });
});

test('依赖缺失时明确阻塞能力并保留实际原因', async ({ page }, info) => {
  test.setTimeout(180_000);
  const title = '能力状态验收：依赖阻塞';
  await createChapter('CS06-依赖阻塞章');
  const session = await createSession(title, 'ask');
  await startProvider([
    [{ id: 'call_discover_semantics', function: { name: 'request_tool_capabilities', arguments: { groups: ['story.semantics'] } } }],
  ], info);

  await page.goto(`${backend!.origin}/`);
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await fillSidebarSearch(page, title);
  const row = page.locator('#sidebar-task-list li').filter({ hasText: title });
  await expect(row).toHaveCount(1);
  await row.getByTestId('sidebar-task-select').click();
  await expect(page.getByTestId('stream-status')).toContainText('已连接');
  await page.getByLabel('创作要求').fill('读取第一章正文');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await expect(
    page.locator('[data-outcome="succeeded"], [data-outcome="failed"]').first(),
    '依赖检查回合没有进入终态',
  ).toBeVisible({ timeout: 60_000 });

  const response = await backend!.api.get(`/api/agent/sessions/${session.id}/events?after=0`);
  expect(response.status()).toBe(200);
  const durableEvents = await response.json() as {
    events: Array<{ type: string; payload?: { capability?: string; declaration_state?: string; reason_code?: string } }>;
  };
  const statuses = durableEvents.events
    .filter((event) => event.type === 'capability_status_changed' && event.payload?.capability === 'story.semantics')
    .map((event) => event.payload);
  expect(statuses).toContainEqual(expect.objectContaining({
    declaration_state: 'blocked',
    reason_code: 'dependency_unavailable',
  }));
  expect(statuses).not.toContainEqual(expect.objectContaining({ declaration_state: 'active' }));
  await info.attach('dependency-blocked-durable-events.json', {
    body: Buffer.from(JSON.stringify(durableEvents, null, 2)),
    contentType: 'application/json',
  });
  await expect(page.getByTestId('capability-status-summary')).toHaveCount(0);
  await page.screenshot({ path: info.outputPath('dependency-blocked.png'), fullPage: true });
});

test('混合能力申请保留可用读取并阻塞未请求的资料采用', async ({ page }, info) => {
  test.setTimeout(120_000);
  const title = '能力状态验收：混合可用读取与未开放采用';
  const chapter = await createChapter('CS06-混合能力读取');
  const session = await createSession(title, 'ask');
  await startProvider([
    [{
      id: 'call_request_mixed_read_and_apply',
      function: {
        name: 'request_tool_capabilities',
        arguments: { groups: ['chapter.read', 'materials.apply'] },
      },
    }],
    [{
      id: 'call_read_chapter_after_mixed_request',
      function: {
        name: 'yx_chapter_read',
        arguments: { op: 'read_chapter', chapter_id: chapter.id },
      },
    }],
  ], info);

  await page.goto(`${backend!.origin}/`);
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await fillSidebarSearch(page, title);
  const row = page.locator('#sidebar-task-list li').filter({ hasText: title });
  await expect(row).toHaveCount(1);
  await row.getByTestId('sidebar-task-select').click();
  await expect(page.getByTestId('stream-status')).toContainText('已连接');
  await page.getByLabel('创作要求').fill('读取第一章正文，并总结两句。');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await expect(page.locator('[data-outcome="succeeded"]'), '混合能力读取回合没有完成').toHaveCount(1, { timeout: 60_000 });

  const response = await backend!.api.get(`/api/agent/sessions/${session.id}/events?after=0`);
  expect(response.status()).toBe(200);
  const payload = await response.json() as {
    events?: Array<{ type?: string; payload?: { tool_name?: string; outcome?: string; result?: { groups?: Array<Record<string, unknown>> } } }>;
  };
  const requestResult = payload.events?.find((event) => event.type === 'tool_finished'
    && event.payload?.tool_name === 'request_tool_capabilities')?.payload?.result;
  expect(requestResult?.groups).toEqual(expect.arrayContaining([
    expect.objectContaining({
      capability: 'chapter.read',
      declaration_state: 'active',
      reason_code: 'already_declared',
    }),
    // TA02：发现只看部署政策，未声明的资料采用组会被受理（queued），而不是
    // 因 profile 不匹配被 blocked。
    expect.objectContaining({
      capability: 'materials.apply',
      declaration_state: 'queued',
      reason_code: 'awaiting_batch_boundary',
    }),
  ]));
  expect(payload.events?.some((event) => event.type === 'tool_finished'
    && event.payload?.tool_name === 'read_chapter'
    && event.payload.outcome === 'success')).toBe(true);
  expect(await page.locator('[data-outcome="waiting"]').count()).toBe(0);
  await expect(page.getByTestId('capability-status-summary')).toHaveCount(0);
  await expect(page.getByText('本轮未开放采用资料提案。')).toHaveCount(0);
  await expect(page.getByText('阅读章节已就绪')).toHaveCount(0);
  await info.attach('mixed-read-and-blocked-apply-events.json', {
    body: Buffer.from(JSON.stringify(payload, null, 2)),
    contentType: 'application/json',
  });
});

test('模型同批申请并调用新工具时按批次边界拒绝提前执行', async ({ page }, info) => {
  test.setTimeout(120_000);
  const title = '能力状态验收：同批申请不能提前写入';
  const session = await createSession(title, 'ask');
  await startProvider([[
    {
      id: 'call_discover_story_history_same_batch',
      function: {
        name: 'request_tool_capabilities',
        arguments: { groups: ['story.history'] },
      },
    },
    {
      id: 'call_history_read_before_batch_boundary',
      function: {
        // Deliberately call an undeclared tool directly to exercise the runtime batch boundary.
        name: 'list_story_commits',
        arguments: {
          limit: 5,
        },
      },
    },
  ]], info);

  await page.goto(`${backend!.origin}/`);
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await fillSidebarSearch(page, title);
  const row = page.locator('#sidebar-task-list li').filter({ hasText: title });
  await expect(row).toHaveCount(1);
  await row.getByTestId('sidebar-task-select').click();
  await expect(page.getByTestId('stream-status')).toContainText('已连接');
  await page.getByLabel('创作要求').fill('先看一下项目和当前章节，总结本书进展。');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await expect(page.locator('[data-outcome="succeeded"], [data-outcome="failed"]').first())
    .toBeVisible({ timeout: 60_000 });

  const eventsResponse = await backend!.api.get(`/api/agent/sessions/${session.id}/events?after=0`);
  expect(eventsResponse.status()).toBe(200);
  const eventsPayload = await eventsResponse.json() as {
    events?: Array<{ type?: string; sequence?: number; payload?: { tool_name?: string; outcome?: string } }>;
  };
  const providerRequests = await captureProviderRequests();
  await info.attach('same-batch-events-and-provider-requests.json', {
    body: Buffer.from(JSON.stringify({ events: eventsPayload, providerRequests }, null, 2)),
    contentType: 'application/json',
  });
  const attemptedRead = eventsPayload.events?.find((event) => event.type === 'tool_finished'
    && event.payload?.tool_name === 'list_story_commits');
  expect(attemptedRead, 'provider 同批读取调用应被记录为工具结果').toBeDefined();
  expect(attemptedRead?.payload?.outcome, '同批声明不能提前执行尚未安装的工具').not.toBe('success');
  expect(eventsPayload.events?.some((event) => event.type === 'approval_required'), '能力声明或未安装的只读工具不应产生审批卡')
    .toBe(false);
  expect(await page.locator('[data-outcome="waiting"]').count()).toBe(0);

  expectHistoryActivation(providerRequests.requests);
  await info.attach('same-batch-capability-request-and-denied-tool.json', {
    body: Buffer.from(JSON.stringify({ events: eventsPayload, providerRequests }, null, 2)),
    contentType: 'application/json',
  });
});

test('同回合正文写入完成时仍记录未开放申请，但 Agent 对话不展示能力状态卡', async ({ page }, info) => {
  test.setTimeout(180_000);
  const title = '能力状态验收：正文写入与未开放申请';
  const chapter = await createChapter('CS06-同回合正文写入');
  const session = await createSession(title, 'ask');
  const updatedContent = '# 第一章\n\n正文写入已按作者批准完成。\n';
  const initialCommits = (await json(await backend!.api.get(`/api/story/commits?project_id=${projectId}`))) as {
    commits: { id: string }[];
  };

  await startProvider([
    [{
      id: 'call_request_unopened_material_apply',
      function: {
        name: 'request_tool_capabilities',
        arguments: { groups: ['materials.apply'] },
      },
    }],
    [{
      id: 'call_write_chapter_while_material_apply_is_blocked',
      function: {
        name: 'yx_chapter_write',
        arguments: {
          op: 'write_chapter',
          chapter_id: chapter.id,
          content: updatedContent,
          expected_revision_id: chapter.current_revision_id,
          author_message: 'CS06 同回合正文写入与能力受阻验收',
        },
      },
    }],
  ], info);

  await page.goto(`${backend!.origin}/`);
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await fillSidebarSearch(page, title);
  const row = page.locator('#sidebar-task-list li').filter({ hasText: title });
  await expect(row).toHaveCount(1);
  await row.getByTestId('sidebar-task-select').click();
  await expect(page.getByTestId('stream-status')).toContainText('已连接');
  const prompt = '请将第一章正文替换为“正文写入已按作者批准完成。”并写入设定。';
  await page.getByLabel('创作要求').fill(prompt);
  await page.getByRole('button', { name: '发送', exact: true }).click();

  const waiting = page.locator('[data-outcome="waiting"]');
  await expect(waiting, '真实正文写入没有进入作者审批').toBeVisible({ timeout: 60_000 });
  const eventResponse = await backend!.api.get(`/api/agent/sessions/${session.id}/events?after=0`);
  expect(eventResponse.status()).toBe(200);
  const eventPayload = await eventResponse.json() as {
    events?: Array<{ type?: string; payload?: Record<string, unknown> }>;
  };
  const events = eventPayload.events ?? [];
  // TA02：资料采用组此时只是排队（queued/awaiting_batch_boundary），不是被资格门 blocked。
  expect(events.some((event) => event.type === 'capability_status_changed'
    && event.payload?.capability === 'materials.apply'
    && event.payload?.declaration_state === 'queued'
    && event.payload?.reason_code === 'awaiting_batch_boundary')).toBe(true);
  expect(events.some((event) => event.type === 'tool_requested'
    && event.payload?.tool_name === 'write_chapter')).toBe(true);
  await expect(page.getByTestId('capability-status-summary')).toHaveCount(0);
  await expect(page.getByText('本轮未开放采用资料提案。')).toHaveCount(0);

  await page.getByTestId('interaction-detail').getByRole('button', { name: '批准', exact: true }).click();
  await expect(page.locator('[data-outcome="succeeded"]').first(), '批准后章节正文写入没有完成').toBeVisible({ timeout: 60_000 });

  const afterChapter = (await json(await backend!.api.get(
    `/api/story/chapters/${chapter.id}?project_id=${projectId}`,
  ))) as { content: string };
  expect(afterChapter.content).toBe(updatedContent);
  const afterCommits = (await json(await backend!.api.get(`/api/story/commits?project_id=${projectId}`))) as {
    commits: { id: string }[];
  };
  expect(afterCommits.commits).toHaveLength(initialCommits.commits.length + 1);
  await info.attach('unopened-apply-and-successful-chapter-write.json', {
    body: Buffer.from(JSON.stringify({ events, chapter: afterChapter, commits: afterCommits }, null, 2)),
    contentType: 'application/json',
  });
});

test('部分采用后刷新重放仍保留已提交、失败与未尝试回执', async ({ page }, info) => {
  test.setTimeout(240_000);
  const title = '能力状态验收：部分采用与刷新回放';
  const entityResponse = await backend!.api.post(`/api/story/entities?project_id=${projectId}`, {
    data: { kind: 'character', name: 'CS06 回放人物', summary: '原始人物简介。' },
  });
  expect(entityResponse.status(), `could not seed an isolated entity: ${await entityResponse.text()}`).toBe(200);
  const entity = await entityResponse.json() as { id: string; revision_id: string; summary: string };
  const initialCommits = (await json(await backend!.api.get(`/api/story/commits?project_id=${projectId}`))) as {
    commits: { id: string }[];
  };
  const session = await createSession(title, 'ask');

  await startProvider([[
    ...['第一条候选简介。', '第二条冲突简介。', '第三条待处理简介。'].map((summary, index) => ({
      id: `call_stage_candidate_${index + 1}`,
      function: {
        name: 'yx_materials_stage',
        arguments: {
          op: 'stage_material_change',
          entity_id: entity.id,
          source_revision: entity.revision_id,
          changes: { summary },
          reason: 'CS06 同来源版本的部分提交回放验收',
        },
      },
    })),
  ]], info);

  await page.goto(`${backend!.origin}/`);
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await fillSidebarSearch(page, title);
  let row = page.locator('#sidebar-task-list li').filter({ hasText: title });
  await expect(row).toHaveCount(1);
  await row.getByTestId('sidebar-task-select').click();
  await expect(page.getByTestId('stream-status')).toContainText('已连接');
  await page.getByLabel('创作要求').fill('给人物“CS06 回放人物”补三个资料候选，先暂存并等待作者审阅。');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await expect(page.locator('[data-outcome="succeeded"]').first(), '三条候选没有全部暂存').toBeVisible({ timeout: 60_000 });

  const proposalResponse = await backend!.api.get(`/api/story/proposals?project_id=${projectId}`);
  expect(proposalResponse.status()).toBe(200);
  const proposalPayload = await proposalResponse.json() as {
    proposals: { id: string; operation_id: string; status: string; payload: Record<string, unknown> }[];
  };
  const stagedEventResponse = await backend!.api.get(`/api/agent/sessions/${session.id}/events?after=0`);
  const stagedEvents = await stagedEventResponse.json() as {
    events: { type: string; payload: { tool_name?: string; outcome?: string; result?: { proposal_id?: string } } }[];
  };
  await info.attach('staging-events-before-apply.json', {
    body: Buffer.from(JSON.stringify(stagedEvents, null, 2)),
    contentType: 'application/json',
  });
  const stagedProposalIds = stagedEvents.events
    .filter((event) => event.type === 'tool_finished'
      && event.payload.tool_name === 'stage_material_change'
      && event.payload.outcome === 'success')
    .map((event) => event.payload.result?.proposal_id ?? '')
    .filter(Boolean);
  const proposals = proposalPayload.proposals.filter((proposal) =>
    stagedProposalIds.includes(proposal.id)
      && proposal.operation_id.startsWith(`${session.id}:`)
      && proposal.status === 'pending',
  );
  expect(stagedProposalIds, `三个提案工具调用必须都成功：${JSON.stringify(stagedEvents)}`).toHaveLength(3);
  expect(proposals, '候选必须属于本对话且尚未写入设定').toHaveLength(3);
  const proposalIds = stagedProposalIds;
  const beforeApplyEntity = (await json(await backend!.api.get(
    `/api/story/entities/${entity.id}?project_id=${projectId}`,
  ))) as { summary: string; revision_id: string };
  const commitsBeforeApply = (await json(await backend!.api.get(`/api/story/commits?project_id=${projectId}`))) as {
    commits: { id: string }[];
  };
  expect(beforeApplyEntity.summary).toBe('原始人物简介。');
  expect(beforeApplyEntity.revision_id).toBe(entity.revision_id);
  expect(commitsBeforeApply.commits.map((commit) => commit.id)).toEqual(initialCommits.commits.map((commit) => commit.id));
  await info.attach('three-pending-proposals-before-author-approval.json', {
    body: Buffer.from(JSON.stringify({ proposals, entity: beforeApplyEntity, commits: commitsBeforeApply }, null, 2)),
    contentType: 'application/json',
  });

  await replaceProvider([
    [{ id: 'call_discover_material_apply', function: { name: 'request_tool_capabilities', arguments: { groups: ['materials.apply'] } } }],
    [{
      id: 'call_apply_three_candidates',
      function: { name: 'apply_story_proposals', arguments: { proposal_ids: proposalIds } },
    }],
  ], info);
  await page.getByLabel('创作要求').fill('确认采用这三项资料提案。');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  // Only staging succeeded. The runner explicitly refuses to mark the
  // partially committed second turn as a success, even after replay.
  const expectPartialReceipt = async () => {
    const card = page.locator('[data-outcome="failed"]').getByTestId('turn-outcome-card');
    await expect(card).toContainText('部分采用', { timeout: 60_000 });
    await expect(card).toContainText('新写入 1 项');
    await expect(card).toContainText('1 项失败');
    await expect(card).toContainText('1 项未尝试');
    await expect(card.getByRole('button', { name: '重试' })).toHaveCount(0);
    await expect(card.getByRole('button', { name: '核对剩余提案' })).toBeVisible();
    await expect(page.locator('[data-outcome="succeeded"]')).toHaveCount(1);
  };
  await expectPartialReceipt();
  await expect(page.locator('[data-outcome="waiting"]'), '当前消息已明确批准采用，不应再出现第二张审批卡').toHaveCount(0);

  const afterEntity = (await json(await backend!.api.get(
    `/api/story/entities/${entity.id}?project_id=${projectId}`,
  ))) as { summary: string; revision_id: string };
  const afterCommits = (await json(await backend!.api.get(`/api/story/commits?project_id=${projectId}`))) as {
    commits: { id: string; message: string; author: string }[];
  };
  expect(afterEntity.summary).toBe('第一条候选简介。');
  expect(afterEntity.revision_id).not.toBe(entity.revision_id);
  expect(afterCommits.commits).toHaveLength(initialCommits.commits.length + 1);
  expect(afterCommits.commits[0]?.author).toBe('agent-authorized');

  const appliedProposals = (await (await backend!.api.get(`/api/story/proposals?project_id=${projectId}`)).json()) as {
    proposals: { id: string; status: string }[];
  };
  const statuses = proposalIds.map((proposalId) => appliedProposals.proposals.find((proposal) => proposal.id === proposalId)?.status);
  expect(statuses).toEqual(['committed', 'pending', 'pending']);

  const eventResponse = await backend!.api.get(`/api/agent/sessions/${session.id}/events?after=0`);
  expect(eventResponse.status()).toBe(200);
  type SessionEvents = { events: Array<{ type: string; payload?: { tool_name?: string; result?: { business_result?: unknown } } }> };
  const applyReceipt = (data: SessionEvents) => data.events.find((event) => event.type === 'tool_finished'
    && event.payload?.tool_name === 'apply_story_proposals')?.payload?.result?.business_result;
  const durableEvents = await eventResponse.json() as SessionEvents;
  expect(durableEvents.events).toContainEqual(expect.objectContaining({
    type: 'capability_status_changed',
    payload: expect.objectContaining({ capability: 'materials.apply' }),
  }));
  const receipt = applyReceipt(durableEvents);
  expect(receipt).toMatchObject({
    state: 'partial',
    requested_count: 3,
    committed_count: 1,
    failed_count: 1,
    applied: [{ proposal_id: proposalIds[0], commit_id: afterCommits.commits[0]?.id }],
    failed: [{ proposal_id: proposalIds[1] }],
    not_attempted_proposal_ids: [proposalIds[2]],
  });
  await info.attach('partial-apply-events-and-business-state.json', {
    body: Buffer.from(JSON.stringify({ events: durableEvents, proposals: appliedProposals, entity: afterEntity, commits: afterCommits }, null, 2)),
    contentType: 'application/json',
  });
  await page.screenshot({ path: info.outputPath('partial-apply-before-refresh.png'), fullPage: true });

  await page.reload();
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await fillSidebarSearch(page, title);
  row = page.locator('#sidebar-task-list li').filter({ hasText: title });
  await expect(row).toHaveCount(1);
  await row.getByTestId('sidebar-task-select').click();
  await expectPartialReceipt();
  const afterRefreshEvents = await backend!.api.get(`/api/agent/sessions/${session.id}/events?after=0`);
  expect(afterRefreshEvents.status()).toBe(200);
  expect(applyReceipt(await afterRefreshEvents.json())).toEqual(receipt);
  const afterRefreshCommits = (await json(await backend!.api.get(`/api/story/commits?project_id=${projectId}`))) as {
    commits: { id: string }[];
  };
  expect(afterRefreshCommits.commits.map((commit) => commit.id)).toEqual(afterCommits.commits.map((commit) => commit.id));
  await page.screenshot({ path: info.outputPath('partial-apply-after-refresh.png'), fullPage: true });
});
