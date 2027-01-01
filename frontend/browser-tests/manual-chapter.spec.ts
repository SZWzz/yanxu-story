import { expect, test } from '@playwright/test';
import { startIsolatedBackend } from './isolatedBackend';

for (const entry of ['交付', '剧情图']) {
  test(`空书可以从${entry}直接建章，取消后不创建，确认后打开正文`, async ({ page }) => {
    const backend = await startIsolatedBackend(49764);
    try {
      await page.setViewportSize({ width: 390, height: 844 });
      await page.goto(backend.origin);
      await page.getByTestId('app-nav-rail').getByRole('button', { name: entry, exact: true }).click();
      const start = page.getByRole('button', { name: '新建章节', exact: true });
      await expect(start).toBeVisible();
      if (entry === '交付') await expect(page.getByTestId('delivery-generate')).toBeDisabled();
      await start.click();
      const dialog = page.getByRole('dialog', { name: '新建章节' });
      await dialog.getByRole('textbox', { name: '章节标题' }).fill('没有写入的章节');
      await page.keyboard.press('Escape');
      await expect(dialog).toBeHidden();
      const { story } = await (await backend.api.get('/api/config')).json();
      const url = '/api/story/chapters?project_id=' + encodeURIComponent(story.projectId);
      expect((await (await backend.api.get(url)).json()).chapters).toHaveLength(0);
      await start.click();
      await dialog.getByRole('textbox', { name: '章节标题' }).fill('渡口');
      await dialog.getByRole('button', { name: '建立并开始写作' }).click();
      await expect(page.getByRole('textbox', { name: '文档正文' })).toBeVisible();
      expect((await (await backend.api.get(url)).json()).chapters).toMatchObject([{ title: '渡口' }]);
    } finally {
      await backend.stop();
    }
  });
}

for (const width of [1440, 390]) {
  test(`${width} 无模型手写：建章、保存、重开、确认草稿交付，下载内容一致`, async ({ page }) => {
    const backend = await startIsolatedBackend(49764);
    try {
      await page.setViewportSize({ width, height: 820 });
      const { story } = await (await backend.api.get('/api/config')).json();
      const chapters = async () => (await (await backend.api.get(
        `/api/story/chapters?project_id=${encodeURIComponent(story.projectId)}`,
      )).json()).chapters;
      const title = '第一章 雨停以后';
      const prose = '雨点停了，只有一把伞还在缓慢地转。';
      const modelCalls: string[] = [];
      page.on('request', request => {
        if (request.method() === 'POST' && /\/agent\/sessions(?:\/[^/]+\/messages)?\?/.test(request.url())) {
          modelCalls.push(request.url());
        }
      });
      await page.goto(backend.origin);
      await page.getByTestId('app-nav-rail').getByRole('button', { name: '文稿', exact: true }).click();
      const paper = page.getByTestId('manuscript-paper');
      await paper.getByRole('button', { name: '新建章节', exact: true }).click({ timeout: 6000 });
      const dialog = page.getByRole('dialog', { name: '新建章节' });
      await dialog.getByRole('textbox', { name: '章节标题' }).fill(title);
      expect(await chapters()).toHaveLength(0);
      await dialog.getByRole('button', { name: '建立并开始写作' }).click();
      const editor = page.getByRole('textbox', { name: '文档正文' });
      await expect(editor).toBeVisible();
      expect(await chapters()).toMatchObject([{ title, note_path: '章节/' + title + '.md' }]);
      await editor.click();
      await page.keyboard.insertText(prose);
      await expect.poll(async () => {
        const row = (await chapters())[0];
        const response = await backend.api.get(`/api/story/chapters/${row.id}?project_id=${story.projectId}`);
        return (await response.json()).content;
      }, { timeout: 15000 }).toContain(prose);
      await page.reload();
      const nav = page.getByTestId('app-nav-rail');
      await nav.getByRole('button', { name: '文稿', exact: true }).click();
      await expect(editor).toContainText(prose);
      await nav.getByRole('button', { name: '交付', exact: true }).click();
      await expect(page.getByTestId('delivery-preflight')).toContainText('预检未通过');
      const generate = page.getByTestId('delivery-generate');
      await expect(generate).toBeDisabled();
      await page.getByText('包含未完结草稿', { exact: true }).click();
      await expect(generate).toBeEnabled();
      await generate.click();
      const link = page.getByTestId('delivery-artifact-row').first().locator('a');
      await expect(link).toBeVisible();
      const file = await backend.api.get((await link.getAttribute('href'))!);
      expect(file.status()).toBe(200);
      expect(await file.text()).toContain(prose);
      expect(modelCalls).toEqual([]);
      expect(await chapters()).toHaveLength(1);
    } finally {
      await backend.stop();
    }
  });
}
