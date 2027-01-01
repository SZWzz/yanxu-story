import { readFile } from 'node:fs/promises';
import { expect, test } from '@playwright/test';

import { startIsolatedBackend } from './isolatedBackend';

test('从工作区连续备份、下载、恢复并切换副本，改动仅保存在副本内', async ({ page }) => {
  test.setTimeout(90_000);
  const backend = await startIsolatedBackend(49766);
  try {
    const { story } = await (await backend.api.get('/api/config')).json();
    const original = story.projectId;
    const prose = '渡口关了门，她把最后一张船票撕成两半。';
    const title = '第一章 渡口';
    const url = (project: string) => '/api/story/chapters?project_id=' + encodeURIComponent(project);
    const created = await backend.api.post(url(original), {
      data: { title, content: prose, note_path: '章节/' + title + '.md', status: 'drafting' },
    });
    expect(created.ok()).toBe(true);
    const chapter = async (project: string) => {
      const { chapters } = await (await backend.api.get(url(project))).json();
      expect(chapters).toHaveLength(1);
      const path = '/api/story/chapters/' + chapters[0].id + '?project_id=' + encodeURIComponent(project);
      return (await backend.api.get(path)).json();
    };
    const initial = await chapter(original);
    expect(initial.content).toContain(prose);
    await page.setViewportSize({ width: 320, height: 760 });
    await page.goto(backend.origin);
    const rail = page.getByTestId('app-nav-rail');
    await rail.getByRole('button', { name: '设置', exact: true }).click();
    await page.getByRole('button', { name: /设置分组/ }).click();
    await page.getByRole('option', { name: /项目与工作区$/ }).click();
    const backups = page.getByTestId('workspace-backups');
    const rows = backups.getByRole('listitem').filter({ hasNotText: /^auto-/ });
    for (const count of [1, 2]) {
      await backups.getByTestId('workspace-backup-now').click();
      await expect(rows).toHaveCount(count);
    }
    const names = await rows.getByRole('link').evaluateAll((links) => links.map((link) => link.getAttribute('download')));
    expect(new Set(names).size).toBe(2);
    const downloadRow = async (index: number) => {
      const downloading = page.waitForEvent('download');
      await rows.nth(index).getByRole('link', { name: '下载' }).click();
      const download = await downloading;
      expect(download.suggestedFilename()).toBe(names[index]);
      const bytes = await readFile(await download.path());
      expect(bytes.subarray(0, 2).toString()).toBe('PK');
      return { download, bytes };
    };
    await downloadRow(0);
    const { download, bytes } = await downloadRow(1);

    const copyName = '雾钟核对稿';
    await rows.first().getByRole('button', { name: /恢复为新副本/ }).click();
    const input = backups.getByRole('textbox', { name: '新副本名称' });
    await expect(input).toBeFocused();
    await input.fill(copyName);
    expect(await backups.evaluate((node) => node.scrollWidth - node.clientWidth)).toBeLessThanOrEqual(1);
    await backups.getByRole('button', { name: '确认恢复' }).click();
    await expect(backups.getByTestId('workspace-backup-notice')).toContainText(copyName);
    const projectRows = async () => (await (await backend.api.get('/api/story/projects')).json()).projects;
    const copy = (await projectRows()).find((row: { name: string }) => row.name === copyName);
    expect(copy?.id).toBeTruthy();
    expect(copy.id).not.toBe(original);
    expect((await chapter(copy.id)).content).toBe(initial.content);
    await backups.getByRole('button', { name: '立即切换到恢复的项目' }).click();
    await expect(page.getByTestId('workspace-status')).toContainText(copy.id);
    await expect(page).toHaveTitle(new RegExp(copyName));
    await rail.getByRole('button', { name: '文稿', exact: true }).click();
    await page.getByRole('button', { name: '浏览文稿目录' }).click();
    await page.getByRole('treeitem', { name: /^章节 / }).getByText('章节', { exact: true }).click();
    await page.getByRole('treeitem', { name: new RegExp(title) }).click({ timeout: 5000 });
    const editor = page.getByRole('textbox', { name: '文档正文' });
    await expect(editor).toContainText(prose);
    await editor.click();
    await page.keyboard.insertText('副本改写。');
    await expect.poll(async () => (await chapter(copy.id)).content, { timeout: 15000 }).toContain('副本改写。');
    expect((await chapter(original)).content).toBe(initial.content);

    await page.setViewportSize({ width: 1366, height: 850 });
    await rail.getByRole('button', { name: '设置', exact: true }).click();
    await page.getByRole('navigation', { name: '设置分组' }).getByRole('button', { name: '项目与工作区' }).click();
    await expect(rows.getByText('其他项目')).toHaveCount(2);
    const importing = page.waitForResponse((response) =>
      response.url().includes('/api/projects/backups/import?') && response.request().method() === 'POST');
    await backups.getByLabel('选择外部备份文件').setInputFiles({
      name: download.suggestedFilename(), mimeType: 'application/zip', buffer: bytes,
    });
    const imported = await (await importing).json();
    await expect(backups.getByRole('button', { name: '立即切换到恢复的项目' })).toBeVisible();
    await expect(rows).toHaveCount(3);
    expect(new Set([original, copy.id, imported.restored_project_id]).size).toBe(3);
    expect((await chapter(imported.restored_project_id)).content).toBe(initial.content);
    expect((await chapter(copy.id)).content).toContain('副本改写。');
  } finally {
    await backend.stop();
  }
});
