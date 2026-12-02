import { expect, test } from '@playwright/test';
import { fillSidebarSearch } from './sidebar';

import { seedContextCompression, startIsolatedBackend, type IsolatedBackend } from './isolatedBackend';

const BACKEND_PORT = 4707;

type ContextStateFixture = {
  schema_version: 1;
  revision: number;
  checkpoint_version: number;
  model_request_id: string | null;
  provider: string | null;
  model: string | null;
  context_window: number | null;
  used_input_tokens: number | null;
  measurement_source: string;
  measurement_algorithm: string;
  state: 'dispatched' | 'projected' | 'unknown';
  before_compression_tokens: number | null;
  after_compression_tokens: number | null;
  output_reserve_tokens: number | null;
  compression_threshold_tokens: number | null;
  updated_at: string;
};

let backend: IsolatedBackend;
let project = '';

test.use({ viewport: { width: 1600, height: 900 } });

test.beforeAll(async () => {
  backend = await startIsolatedBackend(BACKEND_PORT);
  project = (await (await backend.api.get('/api/config')).json()).story.projectId;
});

test.beforeEach(async () => {
  const settings = await backend.api.put(`/api/story/model-settings?project_id=${project}`, {
    data: {
      provider: 'openai',
      base_url: 'http://127.0.0.1:9/v1',
      model: 'context-fixture',
      context_window: 4096,
      api_key: 'sk-context-fixture',
      timeout_seconds: 10,
    },
  });
  expect(settings.status()).toBe(200);
});

test.afterAll(async () => {
  await backend?.stop();
});

async function createSession(title: string) {
  const response = await backend.api.post(`/api/agent/sessions?project_id=${project}`, {
    data: { title },
  });
  expect(response.status()).toBe(200);
  return (await response.json()) as {
    id: string;
    updated_at: string;
    project_id: string;
    title: string;
  };
}

async function showSession(page: import('@playwright/test').Page, title: string) {
  await page.goto(`${backend.origin}/`);
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await page.getByRole('button', { name: '搜索对话', exact: true }).click();
  await page.getByRole('searchbox', { name: '搜索对话' }).fill(title);
  const row = page.locator('#sidebar-task-list li').filter({ hasText: title });
  await expect(row).toHaveCount(1);
  await row.getByTestId('sidebar-task-select').click();
}

async function injectContextState(
  page: import('@playwright/test').Page,
  sessionId: string,
  state: ContextStateFixture,
) {
  await page.route('**/events/recovery?**', async (route) => {
    const url = new URL(route.request().url());
    if (!url.pathname.endsWith(`/sessions/${sessionId}/events/recovery`)) {
      await route.continue();
      return;
    }
    const response = await route.fetch();
    const recovery = await response.json() as {
      timeline: { context_state?: ContextStateFixture | null };
    };
    recovery.timeline.context_state = state;
    await route.fulfill({ response, body: JSON.stringify(recovery) });
  });
}

function contextState(
  overrides: Partial<ContextStateFixture> = {},
): ContextStateFixture {
  return {
    schema_version: 1,
    revision: 1,
    checkpoint_version: 1,
    model_request_id: null,
    provider: 'openai',
    model: 'context-fixture',
    context_window: 4096,
    used_input_tokens: 1024,
    measurement_source: 'request_budget',
    measurement_algorithm: 'fixture',
    state: 'dispatched',
    before_compression_tokens: null,
    after_compression_tokens: null,
    output_reserve_tokens: 512,
    compression_threshold_tokens: 3500,
    updated_at: '2026-10-14T00:00:00+00:00',
    ...overrides,
  };
}

test('known context budget appears in the real Composer progressbar', async ({ page }) => {
  const title = `上下文占用 ${Date.now()}`;
  const session = await createSession(title);
  await injectContextState(page, session.id, contextState());
  await showSession(page, title);

  const ring = page.getByRole('progressbar', { name: '上下文使用' });
  await expect(ring).toHaveAttribute('aria-valuenow', '25');
  await expect(ring).toHaveAttribute('aria-valuetext', /25%.*1,024.*4,096/);
  await expect(ring).not.toHaveAttribute('aria-valuetext', /估算/);
});

test('missing matching request budget omits percentage instead of showing zero', async ({ page }) => {
  const title = `上下文缺事件 ${Date.now()}`;
  const session = await createSession(title);
  await injectContextState(page, session.id, contextState({ model_request_id: 'request-without-budget' }));
  await showSession(page, title);

  const ring = page.getByRole('progressbar', { name: '上下文使用' });
  await expect(ring).not.toHaveAttribute('aria-valuenow');
  await expect(ring).toHaveAttribute('aria-valuetext', /当前上下文用量暂不可用.*4,096 tokens/);
  await expect(ring).not.toHaveAttribute('aria-valuetext', /0%|估算/);
});

test('unknown model window keeps the token count and reports unknown capacity', async ({ page }) => {
  const title = `上下文未知窗口 ${Date.now()}`;
  const session = await createSession(title);
  await injectContextState(page, session.id, contextState({ context_window: null }));
  await showSession(page, title);

  const ring = page.getByRole('progressbar', { name: '上下文使用' });
  await expect(ring).not.toHaveAttribute('aria-valuenow');
  await expect(ring).toHaveAttribute('aria-valuetext', /1,024 tokens.*上下文容量未知/);
  await expect(ring).not.toHaveAttribute('aria-valuetext', /%|估算/);
});

test('changing the selected model hides the previous model request percentage', async ({ page }) => {
  const title = `切换模型上下文 ${Date.now()}`;
  const session = await createSession(title);
  const settings = await backend.api.put(`/api/story/model-settings?project_id=${project}`, {
    data: {
      provider: 'openai',
      base_url: 'http://127.0.0.1:9/v1',
      model: 'context-fixture-old',
      context_window: 4096,
      api_key: 'sk-context-fixture',
      timeout_seconds: 10,
    },
  });
  expect(settings.status()).toBe(200);
  await page.route('**/model-settings/models?**', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        status: 'ok',
        provider: 'openai',
        models: ['context-fixture-old', 'context-fixture-new'],
        source: 'browser-fixture',
        metadata_source: 'browser-fixture',
        model_metadata: {
          'context-fixture-old': { context_window: 4096, context_window_source: 'fixture' },
          'context-fixture-new': { context_window: 8192, context_window_source: 'fixture' },
        },
      }),
    });
  });
  await injectContextState(page, session.id, contextState({
    model: 'context-fixture-old',
    context_window: 4096,
    used_input_tokens: 1024,
  }));
  await showSession(page, title);

  const ring = page.getByRole('progressbar', { name: '上下文使用' });
  await expect(ring).toHaveAttribute('aria-valuenow', '25');
  await page.getByRole('button', { name: /context-fixture-old/ }).click();
  const newModel = page.getByRole('option', { name: 'context-fixture-new', exact: true });
  await expect(newModel).toBeVisible();
  await newModel.click();
  await expect(page.getByText('已保存', { exact: true })).toBeVisible();

  await expect(ring).not.toHaveAttribute('aria-valuenow');
  await expect(ring).toHaveAttribute('aria-valuetext', '上下文容量未知');
  await expect(ring).not.toHaveAttribute('aria-valuetext', /25%|估算/);
});

test('switching the active session scope refreshes context usage from that session', async ({ page }) => {
  const firstTitle = `范围上下文一 ${Date.now()}`;
  const secondTitle = `范围上下文二 ${Date.now()}`;
  const first = await createSession(firstTitle);
  const second = await createSession(secondTitle);
  const settings = await backend.api.put(`/api/story/model-settings?project_id=${project}`, {
    data: {
      provider: 'openai',
      base_url: 'http://127.0.0.1:9/v1',
      model: 'context-fixture-scope',
      api_key: 'sk-context-fixture',
      timeout_seconds: 10,
    },
  });
  expect(settings.status()).toBe(200);
  const states = new Map([
    [first.id, contextState({ model: 'context-fixture-scope', used_input_tokens: 1024 })],
    [second.id, contextState({ model: 'context-fixture-scope', used_input_tokens: 2048 })],
  ]);
  await page.route('**/events/recovery?**', async (route) => {
    const url = new URL(route.request().url());
    const sessionId = [...states.keys()].find((id) => url.pathname.endsWith(`/sessions/${id}/events/recovery`));
    if (!sessionId) {
      await route.continue();
      return;
    }
    const response = await route.fetch();
    const recovery = await response.json() as { timeline: { context_state?: ContextStateFixture | null } };
    recovery.timeline.context_state = states.get(sessionId) ?? null;
    await route.fulfill({ response, body: JSON.stringify(recovery) });
  });

  await showSession(page, firstTitle);
  const ring = page.getByRole('progressbar', { name: '上下文使用' });
  await expect(ring).toHaveAttribute('aria-valuenow', '25');
  await showSession(page, secondTitle);
  await expect(ring).toHaveAttribute('aria-valuenow', '50');
  await expect(ring).toHaveAttribute('aria-valuetext', /2,048.*4,096/);
});

test('running compression recovers as unknown after isolated server restart and browser reload', async ({ page }) => {
  const title = `未知压缩恢复 ${Date.now()}`;
  const session = await createSession(title);
  const operationId = `compression-restart-${Date.now()}`;
  seedContextCompression(backend.vault, project, session.id, operationId);
  await showSession(page, title);

  await backend.restart();
  const latest = await backend.api.get(`/api/agent/sessions/${session.id}/context-compressions/latest?project_id=${project}`);
  expect(latest.status()).toBe(200);
  const recovered = await latest.json() as { operation_id: string; status: string };
  expect(recovered).toMatchObject({ operation_id: operationId, status: 'outcome_unknown' });

  await page.reload();
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await expect(page.getByTestId('sidebar-task-select').filter({ hasText: title })).toHaveAttribute('aria-current', 'true');

  await expect(page.getByRole('button', { name: '使用原始来源重试' })).toBeVisible();
  await expect(page.getByRole('button', { name: '检查压缩状态' })).toBeVisible();
  await expect(page.getByText(/原操作仍保留为未知结果/)).toBeVisible();
  const dialog = page.getByRole('dialog');
  await expect(dialog).not.toContainText(/Traceback|Error:|TypeError:|估算/);
});

test('preview-ready and failed compression states remain actionable after isolated server restart', async ({ page }) => {
  const previewTitle = `恢复摘要预览 ${Date.now()}`;
  const failedTitle = `恢复摘要失败 ${Date.now()}`;
  const previewSession = await createSession(previewTitle);
  const failedSession = await createSession(failedTitle);
  const previewOperationId = `compression-preview-${Date.now()}`;
  const failedOperationId = `compression-failed-${Date.now()}`;
  seedContextCompression(backend.vault, project, previewSession.id, previewOperationId, 'preview_ready');
  seedContextCompression(backend.vault, project, failedSession.id, failedOperationId, 'failed');

  await backend.restart();
  for (const [sessionId, operationId, status] of [
    [previewSession.id, previewOperationId, 'preview_ready'],
    [failedSession.id, failedOperationId, 'failed'],
  ]) {
    const latest = await backend.api.get(`/api/agent/sessions/${sessionId}/context-compressions/latest?project_id=${project}`);
    expect(latest.status()).toBe(200);
    expect(await latest.json()).toMatchObject({ operation_id: operationId, status });
  }

  await showSession(page, previewTitle);
  await expect(page.getByText('重启后保留的摘要')).toBeVisible();
  await expect(page.getByRole('button', { name: '确认压缩后续上下文' })).toBeVisible();

  await page.getByRole('button', { name: '关闭压缩预览', exact: true }).click();
  await fillSidebarSearch(page, failedTitle);
  await page.getByTestId('sidebar-task-select').filter({ hasText: failedTitle }).click();
  await expect(page.getByRole('alert')).toContainText('模拟 Provider 摘要失败');
  await expect(page.getByRole('button', { name: '重新生成预览' })).toBeVisible();
});

test('summary failure keeps the composer draft and attached archive', async ({ page }) => {
  const title = `摘要失败保留草稿 ${Date.now()}`;
  const session = await createSession(title);
  const archiveHash = 'f'.repeat(64);
  await page.route('**/api/agent/sessions/*/skill-archives?**', async (route) => {
    const url = new URL(route.request().url());
    if (route.request().method() !== 'POST' || !url.pathname.endsWith(`/sessions/${session.id}/skill-archives`)) {
      await route.continue();
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        project_id: project,
        session_id: session.id,
        archive_id: '2'.repeat(32),
        filename: 'context-failure.zip',
        size_bytes: 11,
        sha256: archiveHash,
      }),
    });
  });
  await page.route('**/api/agent/sessions/*/context-compressions?**', async (route) => {
    if (route.request().method() !== 'POST') {
      await route.continue();
      return;
    }
    await route.fulfill({
      status: 400,
      contentType: 'application/json',
      body: JSON.stringify({ detail: '摘要服务暂不可用' }),
    });
  });
  const submittedBodies: Record<string, unknown>[] = [];
  await page.route('**/api/agent/sessions/*/messages?**', async (route) => {
    const url = new URL(route.request().url());
    if (route.request().method() !== 'POST' || !url.pathname.endsWith(`/sessions/${session.id}/messages`)) {
      await route.continue();
      return;
    }
    submittedBodies.push(route.request().postDataJSON() as Record<string, unknown>);
    await route.fulfill({
      status: 202,
      contentType: 'application/json',
      body: JSON.stringify({
        created: false,
        session,
        turn: null,
        submission: {
          submission_id: 'submission-summary-failure-fixture',
          session_id: session.id,
          request_id: 'request-summary-failure-fixture',
          status: 'compacting',
          turn_id: null,
          preparation_attempt: 1,
          error_code: '',
          error_message: '',
          created_at: '2026-10-14T00:00:00+00:00',
          updated_at: '2026-10-14T00:00:01+00:00',
        },
      }),
    });
  });

  await showSession(page, title);
  const input = page.getByLabel('创作要求');
  await page.locator('[data-testid="composer-document-import"]').setInputFiles({
    name: 'context-failure.zip',
    mimeType: 'application/zip',
    buffer: Buffer.from('zip fixture'),
  });
  await input.fill('这段草稿必须保留 /');
  const compactContext = page.getByRole('option', { name: /压缩上下文/ });
  await expect(compactContext).toBeVisible();
  await compactContext.click();

  const dialog = page.getByRole('dialog');
  await expect(dialog.getByRole('alert')).toContainText('上下文压缩失败');
  await expect(input).toHaveValue('这段草稿必须保留 ');
  await expect(dialog).not.toContainText(/Traceback|Error:|TypeError:/);
  await page.getByRole('button', { name: '关闭压缩预览' }).click();

  const submitted = page.waitForRequest((request) =>
    request.method() === 'POST' && new URL(request.url()).pathname.endsWith(`/sessions/${session.id}/messages`),
  );
  await input.fill('这段草稿必须保留');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await submitted;
  expect(submittedBodies[0]?.skill_archives).toMatchObject([
    { filename: 'context-failure.zip', sha256: archiveHash },
  ]);
  expect(String(submittedBodies[0]?.content)).toContain('这段草稿必须保留');
});

test('202 preparation keeps text, selected skill and attached archive; later edit survives queue acceptance', async ({ page }) => {
  const title = `准备时保留草稿 ${Date.now()}`;
  const session = await createSession(title);
  const model = await backend.api.put(`/api/story/model-settings?project_id=${project}`, {
    data: {
      provider: 'openai',
      base_url: 'http://127.0.0.1:9/v1',
      model: 'context-fixture',
      api_key: 'sk-context-fixture',
      timeout_seconds: 10,
    },
  });
  expect(model.status()).toBe(200);

  const skillName = '验收检视';
  const skillFingerprint = 'd'.repeat(64);
  const archiveBytes = Buffer.from('zip fixture');
  const archiveId = '1'.repeat(32);
  const archiveHash = 'e'.repeat(64);
  await page.route('**/api/agent/sessions/*/skills?**', async (route) => {
    const url = new URL(route.request().url());
    if (route.request().method() !== 'POST' || !url.pathname.endsWith(`/sessions/${session.id}/skills`)) {
      await route.continue();
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        project_id: project,
        session_id: session.id,
        items: [{ name: skillName, description: '浏览器验收用技能。', fingerprint: skillFingerprint }],
        has_more: false,
      }),
    });
  });
  await page.route('**/api/agent/sessions/*/skill-archives?**', async (route) => {
    const url = new URL(route.request().url());
    if (route.request().method() !== 'POST' || !url.pathname.endsWith(`/sessions/${session.id}/skill-archives`)) {
      await route.continue();
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        project_id: project,
        session_id: session.id,
        archive_id: archiveId,
        filename: 'context-fixture.zip',
        size_bytes: archiveBytes.byteLength,
        sha256: archiveHash,
      }),
    });
  });

  const submittedBodies: Record<string, unknown>[] = [];
  let queued = false;
  const requestIdFor = (value: unknown) => String((value as Record<string, unknown> | null)?.request_id ?? '');
  const preparation = (requestId: string, status: 'compacting' | 'queued') => ({
    submission_id: 'submission-context-fixture',
    session_id: session.id,
    request_id: requestId,
    status,
    turn_id: status === 'queued' ? 'turn-context-fixture' : null,
    preparation_attempt: 1,
    error_code: '',
    error_message: '',
    created_at: '2026-10-14T00:00:00+00:00',
    updated_at: '2026-10-14T00:00:01+00:00',
  });
  await page.route('**/api/agent/sessions/*/messages?**', async (route) => {
    const url = new URL(route.request().url());
    if (route.request().method() !== 'POST' || !url.pathname.endsWith(`/sessions/${session.id}/messages`)) {
      await route.continue();
      return;
    }
    const submitted = route.request().postDataJSON() as Record<string, unknown>;
    submittedBodies.push(submitted);
    await route.fulfill({
      status: 202,
      contentType: 'application/json',
      body: JSON.stringify({
        created: false,
        session,
        turn: null,
        submission: preparation(requestIdFor(submitted), 'compacting'),
      }),
    });
  });
  await page.route('**/api/agent/sessions/*/submissions/*?**', async (route) => {
    const url = new URL(route.request().url());
    if (route.request().method() !== 'GET' || !url.pathname.includes(`/sessions/${session.id}/submissions/`)) {
      await route.continue();
      return;
    }
    const requestId = decodeURIComponent(url.pathname.split('/').at(-1) ?? '');
    const status = queued ? 'queued' : 'compacting';
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        ...preparation(requestId, status),
        turn: queued
          ? { id: 'turn-context-fixture', session_id: session.id, status: 'queued', prompt: '本次提交文本' }
          : null,
      }),
    });
  });

  await showSession(page, title);
  const input = page.getByLabel('创作要求');
  await input.fill('/');
  const skillOption = page.getByRole('option', { name: new RegExp(`技能 · ${skillName}`) });
  await expect(skillOption).toBeVisible();
  await skillOption.click();
  await input.fill('本次提交文本');
  await page.locator('[data-testid="composer-document-import"]').setInputFiles({
    name: 'context-fixture.zip',
    mimeType: 'application/zip',
    buffer: archiveBytes,
  });

  const sent = page.waitForRequest((request) =>
    request.method() === 'POST' && new URL(request.url()).pathname.endsWith(`/sessions/${session.id}/messages`),
  );
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await sent;
  const pendingMessage = page.getByTestId('pending-message');
  await expect(pendingMessage).toContainText('本次提交文本');
  await expect(pendingMessage).not.toContainText('正在运行');
  await expect(pendingMessage).not.toContainText('正在核对请求');
  await expect(page.getByRole('button', { name: '取消上下文准备' })).toHaveCount(0);
  await expect(page.getByRole('button', { name: '中止当前请求' })).toBeVisible();
  const submitted = submittedBodies[0];
  expect(submitted).toMatchObject({
    skills: [{ name: skillName, fingerprint: skillFingerprint }],
    skill_archives: [{ archive_id: archiveId, filename: 'context-fixture.zip', sha256: archiveHash }],
  });
  expect(String(submitted.content)).toContain('本次提交文本');
  expect(String(submitted.content)).toContain('附件：context-fixture.zip');
  await expect(input).toHaveValue('');

  await input.fill('准备期间后来补写的草稿');
  queued = true;
  await expect(pendingMessage).toHaveCount(0, { timeout: 8_000 });
  await expect(input).toHaveValue('准备期间后来补写的草稿');
});
