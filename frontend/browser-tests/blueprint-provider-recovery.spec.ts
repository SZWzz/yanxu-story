import { createServer } from 'node:net';
import type { ChildProcess } from 'node:child_process';
import { join } from 'node:path';

import { expect, test, type Page } from '@playwright/test';

import { startIsolatedBackend, startStubProvider } from './isolatedBackend';

const repoRoot = join(process.cwd(), '..');

async function freePort(): Promise<number> {
  const server = createServer();
  await new Promise<void>((resolve, reject) => {
    server.once('error', reject);
    server.listen(0, '127.0.0.1', resolve);
  });
  const address = server.address();
  if (!address || typeof address === 'string') throw new Error('failed to acquire a free port');
  const port = address.port;
  await new Promise<void>((resolve, reject) => server.close((error) => error ? reject(error) : resolve()));
  return port;
}

async function stopProcess(child: ChildProcess): Promise<void> {
  if (child.exitCode !== null || child.signalCode !== null) return;
  await new Promise<void>((resolve) => {
    child.once('exit', () => resolve());
    child.kill('SIGTERM');
  });
}

async function waitForStub(origin: string): Promise<void> {
  const deadline = Date.now() + 15_000;
  while (Date.now() < deadline) {
    try {
      const response = await fetch(`${origin}/v1/models`);
      if (response.ok) return;
    } catch {
      // The test-owned provider has not bound its port yet.
    }
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  throw new Error(`test provider did not start at ${origin}`);
}

async function openBlueprintChapter(page: Page, title: string) {
  if (!(await page.getByTestId('blueprint-workspace').isVisible().catch(() => false))) {
    const entries = page.getByRole('button', { name: '蓝图', exact: true });
    for (let index = 0; index < await entries.count(); index += 1) {
      if (await entries.nth(index).isVisible()) {
        await entries.nth(index).click();
        break;
      }
    }
  }
  await expect(page.getByTestId('blueprint-workspace')).toBeVisible();
  await page.getByRole('button', { name: title, exact: true }).click();
  await expect(page.getByRole('heading', { name: title, exact: true })).toBeVisible();
  // 工作流面板现位于「更多」菜单内。
  await page.getByTestId('blueprint-workspace').getByRole('button', { name: '更多', exact: true }).click();
  await page.getByTestId('blueprint-workspace').getByRole('button', { name: '起草与审稿', exact: true }).click();
  await expect(page.getByTestId('chapter-workflow-latest')).toBeVisible();
}

type FailureCode = 'provider_timeout' | 'invalid_model_output';

async function verifyFailureCanBeRetried(
  page: Page,
  testInfo: import('@playwright/test').TestInfo,
  options: {
    code: FailureCode;
    initialText: string;
    initialDelaySeconds: number;
    retryText: string;
  },
) {
  const backendPort = await freePort();
  const providerPort = await freePort();
  let backend: Awaited<ReturnType<typeof startIsolatedBackend>> | undefined;
  let provider: ChildProcess | undefined;

  try {
    backend = await startIsolatedBackend(backendPort);
    const config = await (await backend.api.get('/api/config')).json() as { story: { projectId: string } };
    const projectId = config.story.projectId;
    const title = `恢复验收-${testInfo.workerIndex}-${testInfo.retry}-${options.code}`;
    const suffix = `${Date.now()}-${testInfo.workerIndex}`;
    const chapterResponse = await backend.api.post(`/api/story/chapters?project_id=${projectId}`, {
      data: {
        note_path: `章节/${suffix}.md`,
        title,
        content: `# ${title}\n\n她把写了一半的信放回抽屉。\n`,
        status: 'drafting',
      },
    });
    expect(chapterResponse.status(), await chapterResponse.text()).toBe(200);
    const chapter = await chapterResponse.json() as { id: string };

    provider = startStubProvider(repoRoot, providerPort, options.initialText, options.initialDelaySeconds);
    await waitForStub(`http://127.0.0.1:${providerPort}`);
    const settings = await backend.api.put(`/api/story/model-settings?project_id=${projectId}`, {
      data: {
        provider: 'openai',
        base_url: `http://127.0.0.1:${providerPort}/v1`,
        model: 'stub-writer',
        api_key: 'sk-blueprint-recovery-test',
        timeout_seconds: options.code === 'provider_timeout' ? 1 : 10,
      },
    });
    expect(settings.status(), await settings.text()).toBe(200);

    const firstRunResponse = await backend.api.post(`/api/story/narrative-runs?project_id=${projectId}`, {
      data: { chapter_id: chapter.id, kind: 'outline', author_instruction: '请给本章提纲。', run: true },
    });
    expect(firstRunResponse.status(), await firstRunResponse.text()).toBe(200);
    const firstRun = await firstRunResponse.json() as {
      id: string;
      status: string;
      error?: { code?: string } | null;
    };
    expect(firstRun.status).toBe('failed');
    expect(firstRun.error?.code).toBe(options.code);

    await page.goto(`${backend.origin}/`, { waitUntil: 'domcontentloaded' });
    await expect(page.getByTestId('workspace-status')).toBeVisible();
    await openBlueprintChapter(page, title);
    const expectedErrorLabel = options.code === 'provider_timeout' ? '等待模型回复超时，请稍后重试' : '模型的回复无法使用，请重新生成';
    const latest = page.getByTestId('chapter-workflow-latest');
    await expect(latest).toContainText('失败');
    await expect(latest).toContainText(expectedErrorLabel);

    // Repair the local test provider without changing settings captured by this run.
    await stopProcess(provider);
    provider = startStubProvider(repoRoot, providerPort, options.retryText, 0);
    await waitForStub(`http://127.0.0.1:${providerPort}`);

    const retryRequests: string[] = [];
    page.on('request', (request) => {
      if (request.url().includes(`/story/narrative-runs/${firstRun.id}/retry`)) retryRequests.push('retry');
      if (request.url().includes(`/story/narrative-runs/${firstRun.id}/run`)) retryRequests.push('run');
    });
    await page.getByRole('button', { name: '重试最近一次' }).click();
    await expect(latest).toContainText('已完成', { timeout: 20_000 });
    await expect(latest).not.toContainText(expectedErrorLabel);
    expect(retryRequests).toEqual(['retry', 'run']);

    const finalResponse = await backend.api.get(`/api/story/narrative-runs/${firstRun.id}?project_id=${projectId}`);
    expect(finalResponse.status(), await finalResponse.text()).toBe(200);
    const finalRun = await finalResponse.json() as { status: string; result?: { output?: Record<string, unknown> } };
    expect(finalRun.status).toBe('succeeded');
    expect(finalRun.result?.output?.outline).toBe('本地测试桩恢复后的提纲。');
  } finally {
    if (provider) await stopProcess(provider);
    if (backend) await backend.stop();
  }
}

test.use({ actionTimeout: 20_000, viewport: { width: 1440, height: 900 } });

test('本章成果显示 provider_timeout，并可在作者修复 Provider 后重试原运行', async ({ page }, testInfo) => {
  await verifyFailureCanBeRetried(page, testInfo, {
    code: 'provider_timeout',
    initialText: '{"outline":"慢速桩结果"}',
    initialDelaySeconds: 3,
    retryText: '{"outline":"本地测试桩恢复后的提纲。"}',
  });
});

test('本章成果显示 invalid_model_output，并可在作者修复输出后重试原运行', async ({ page }, testInfo) => {
  await verifyFailureCanBeRetried(page, testInfo, {
    code: 'invalid_model_output',
    initialText: '不是 JSON',
    initialDelaySeconds: 0,
    retryText: '{"outline":"本地测试桩恢复后的提纲。"}',
  });
});
