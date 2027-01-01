import { expect, test } from '@playwright/test';
import { startIsolatedBackend } from './isolatedBackend';

test('设定版本断线后只核对记录，差异重读成功才允许恢复，正文和资料文档保持原样', async ({ page }) => {
  const backend = await startIsolatedBackend(49771);
  try {
    const { api } = backend;
    const project = (await (await api.get('/api/config')).json()).story.projectId;
    const scope = '?project_id=' + encodeURIComponent(project);
    const records = '/api/story/entities';
    const created = await api.post(records + scope, {
      data: { kind: 'character', name: '信使', summary: '在渡口等船' },
    });
    expect(created.ok(), await created.text()).toBe(true);
    const person = await created.json();
    const note = '/api/notes/' + encodeURIComponent('人物.md') + scope;
    const prose = '/api/notes/' + encodeURIComponent('第一章.md') + scope;
    const chapter = await api.post(prose, { data: { content: '风把信吹到了河里。', if_absent: true, operation_id: 'v1' } });
    expect(chapter.ok(), await chapter.text()).toBe(true);

    let saves = 0;
    let comparisons = 0;
    await page.route('**/api/story/commits?*', async route => {
      if (route.request().method() !== 'POST') return route.continue();
      saves++;
      const response = await route.fetch();
      expect(response.ok(), await response.text()).toBe(true);
      await route.fulfill({ status: 503, json: { detail: 'reply lost' } });
    });
    await page.route('**/api/story/commits/*/diff?*', async route => {
      if (++comparisons > 1) return route.continue();
      await route.fulfill({ status: 400, json: { detail: '暂时无法比较' } });
    });
    await page.goto(backend.origin);
    await page.getByTestId('app-nav-rail').getByRole('button', { name: /^版本管理/ }).click();
    const save = page.getByRole('button', { name: '存为新版本' });
    const message = '渡口初稿';
    await page.getByRole('textbox', { name: '本版说明' }).fill(message);
    await save.click();
    const recheck = page.getByRole('button', { name: '核对版本记录' });
    await expect(recheck).toBeVisible();
    await expect(save).toBeDisabled();
    const edited = await api.patch(records + '/' + person.id + scope, {
      data: { expected_revision_id: person.revision_id, summary: '随船出发' },
    });
    expect(edited.ok(), await edited.text()).toBe(true);
    const document = (await (await api.get(note)).json()).content;
    expect(document).toContain('随船出发');
    await recheck.click();
    await expect(page.getByTestId('version-commit-row')).toHaveCount(1);
    const restore = page.getByRole('button', { name: '确认恢复设定', exact: true });
    const retry = page.getByRole('button', { name: '重新比较' });
    await expect(retry).toBeVisible();
    await expect(restore).toBeDisabled();
    await retry.click();
    await expect(restore).toBeEnabled();
    expect(saves).toBe(1);
    await page.setViewportSize({ width: 320, height: 640 });
    const detail = page.getByTestId('version-diff');
    const people = page.getByTestId('version-collection-entities');
    await people.locator('summary').click();
    await expect(people).toContainText('在渡口等船');
    await expect(people).toContainText('随船出发');
    expect(await detail.evaluate(node => node.scrollWidth - node.clientWidth)).toBeLessThanOrEqual(1);
    const tag = page.getByRole('button', { name: '标记这一版' });
    await tag.click();
    const field = page.getByRole('textbox', { name: '标记名称' });
    await expect(field).toBeFocused();
    await field.fill('校样');
    await field.press('Escape');
    await expect(field).toHaveCount(0);
    await expect(tag).toBeFocused();
    await tag.click();
    await field.fill('一校 / 二校');
    await field.press('Enter');
    const remove = page.getByRole('button', { name: '删除标记 一校 / 二校' });
    await expect(remove).toBeVisible();
    await remove.click();
    await expect(remove).toHaveCount(0);
    const saved = await (await api.get('/api/story/commits' + scope)).json();
    expect(saved.tags).toEqual([]);
    expect(saved.commits).toHaveLength(1);
    await restore.click();
    const dialog = page.getByRole('dialog', { name: '确认恢复设定' });
    await expect(dialog).toContainText('正文不会改变');
    await dialog.getByRole('button', { name: '确认恢复', exact: true }).click();
    await expect(detail).toContainText('已恢复设定');
    expect((await (await api.get(records + scope)).json()).entities[0].summary).toBe('在渡口等船');
    expect((await (await api.get(note)).json()).content).toBe(document);
    expect((await (await api.get(prose)).json()).content).toBe('风把信吹到了河里。');
    expect(saves).toBe(1);
  } finally {
    await backend.stop();
  }
});
