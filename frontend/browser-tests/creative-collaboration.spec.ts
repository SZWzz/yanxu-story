import { expect, test } from '@playwright/test';
import { createServer } from 'node:http';
import { join } from 'node:path';
import { listen } from './plotWriter';
import { startIsolatedBackend, startStubProvider } from './isolatedBackend';

async function freePort() {
  const socket = createServer();
  const port = await listen(socket);
  await new Promise<void>(resolve => socket.close(() => resolve()));
  return port;
}

test('对话首页聊方向，选一句记作灵感或拟大纲。预填零调用，未采用不动当前版', async ({ page }, info) => {
  test.setTimeout(75000);
  const backend = await startIsolatedBackend(await freePort());
  const port = await freePort();
  const sentence = '她没再看表，父亲也没催。';
  const stub = startStubProvider(join(process.cwd(), '..'), port, sentence + '另一个方向是让父亲先开口。', 0);
  try {
    const { api } = backend;
    const projectId = (await (await api.get('/api/config')).json()).story.projectId;
    const base = 'http://127.0.0.1:' + port + '/v1';
    const calls = async () => (await (await api.get(base + '/__test__/requests')).json()).requests.length;
    await expect.poll(async () => (await api.get(base + '/models').catch(() => null))?.ok()).toBe(true);
    const path = (resource: string) => '/api/story/' + resource + '?project_id=' + projectId;
    expect((await api.put(path('model-settings'), {
      data: { provider: 'openai', base_url: base, model: 'stub-writer', api_key: 'stub-dialog', timeout_seconds: 25 },
    })).ok()).toBeTruthy();
    await page.setViewportSize({ width: 1440, height: 920 });
    await page.goto(backend.origin);
    await expect(page.getByTestId('workspace-status')).toBeVisible();
    const composer = page.getByRole('textbox', { name: '创作要求' });
    await composer.fill('我有个故事想法，父女坐在同一张桌上。先聊聊为什么女儿想留下，别保存。');
    // 首次对话有独立的异步取标题请求，待它完成后测量交接增量。
    const titled = page.waitForResponse(res => new URL(res.url()).pathname.endsWith('/auto-title'));
    await page.getByRole('button', { name: '发送', exact: true }).click();
    const answer = page.getByTestId('answer-body').filter({hasText:sentence}).last();
    await expect(answer).toBeVisible({ timeout: 30000 });
    const bridge = page.getByRole('button', { name: '带到蓝图', exact: true }).last();
    await expect(bridge).toBeVisible();
    await titled;
    const count = await calls();
    expect(count).toBeGreaterThan(0);
    const select = async () => {
      await answer.evaluate((el, length) => {
        const first = document.createTreeWalker(el, NodeFilter.SHOW_TEXT).nextNode()!;
        const range = document.createRange();
        range.setStart(first, 0);
        range.setEnd(first, length);
        const selection = window.getSelection()!;
        selection.removeAllRanges();
        selection.addRange(range);
      }, sentence.length);
      await bridge.click();
      await expect(page.getByLabel('带入的原句')).toHaveValue(sentence);
    };
    await select();
    await page.screenshot({ path: info.outputPath('dialog.png') });
    await page.getByRole('button', { name: '拟定全书大纲', exact: true }).click();
    await expect(composer).toHaveValue(/只拟定全书大纲/);
    await expect(composer).toHaveValue(/她没再看表/);
    await expect(composer).not.toHaveValue(/另一个方向/);
    const draft = await composer.inputValue();
    await select();
    await page.getByRole('button', { name: '记作灵感' }).click();
    const workspace = page.getByTestId('blueprint-workspace');
    await expect(workspace.getByLabel('随手记')).toHaveValue(sentence);
    await expect(workspace.getByRole('button', {name:'保存草稿'})).toHaveCount(0);
    await workspace.getByRole('button', { name: '记下灵感' }).click();
    await expect(workspace.getByText(sentence, { exact:true })).toBeVisible();
    await expect(composer).toHaveValue(draft);
    await expect(workspace.getByText('本机已记下')).toBeVisible();
    await expect(workspace.getByText('正在读取蓝图…')).toHaveCount(0);
    await page.screenshot({ path: info.outputPath('inspiration.png') });
    await workspace.getByText(sentence, { exact:true }).click();
    await expect(workspace.getByLabel('大纲原文')).toHaveValue('> ' + sentence);
    await workspace.getByRole('button', {name:'撤销上次整理'}).click();
    await expect(workspace.getByLabel('大纲原文')).toHaveValue('');
    expect(await calls()).toBe(count);
    expect((await (await api.get(path('chapters'))).json()).chapters).toEqual([]);
    expect((await (await api.get(path('blueprints/current') + '&scope_key=book')).json()).adopted_revision_id).toBeNull();
    expect((await (await api.get(path('blueprints/drafts') + '&scope_key=book')).json()).items).toEqual([]);
  } finally {
    stub.kill('SIGTERM');
    await backend.stop();
  }
});
