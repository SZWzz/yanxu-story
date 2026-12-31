import { createServer } from 'node:http';
import { expect, test } from '@playwright/test';
import { startIsolatedBackend } from './isolatedBackend';
import { listen } from './plotWriter';

test('自定义智能体固定专家技能，可刷新核对提示词，关闭后不再带入', async ({ page }, info) => {
  const socket = createServer();
  const port = await listen(socket);
  await new Promise<void>(resolve => socket.close(() => resolve()));
  const { api, origin, stop } = await startIsolatedBackend(port);
  try {
    const project = (await (await api.get('/api/config')).json()).story.projectId;
    const agents = '/api/projects/' + encodeURIComponent(project) + '/simulations/agents';
    const create = await api.post(agents, { data: { name: '晚风', role_kind: 'analyst' } });
    expect(create.status()).toBe(201);
    const id = (await create.json()).agent_id;
    const policy = async () => (await api.get(agents + '/' + id + '/extensions')).json();
    const workspace = page.getByTestId('agents-workspace');
    const button = (name: string) => workspace.getByRole('button', { name, exact: true });
    const pin = button('固定 人物心理专家');
    const unpin = button('取消固定 人物心理专家');
    const openSkills = async () => {
      await expect(page.getByTestId('workspace-status')).toBeVisible({ timeout: 30_000 });
      await page.getByRole('navigation', { name: '项目内容' }).getByRole('button', { name: '智能体', exact: true }).click();
      await workspace.getByRole('button', { name: /^晚风/ }).click();
      await workspace.getByRole('button', { name: /^技能/ }).click();
      await workspace.getByRole('searchbox', { name: '搜索技能' }).fill('人物心理');
    };
    const method = workspace.locator('pre').filter({ hasText: '<expert-skill name="expert-character">' });
    const showPreview = async () => {
      await button('晚风').click();
      await workspace.getByRole('button', { name: /^写作指令/ }).click();
      await button('查看生效提示词').click();
      await expect(workspace.getByText(/^总字符 /)).toBeVisible();
    };
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto(origin);
    await openSkills();
    await expect(pin).toHaveAttribute('aria-pressed', 'false');
    await pin.click();
    await expect(unpin).toHaveAttribute('aria-pressed', 'true');
    expect((await policy()).expert_skills).toEqual(['expert-character']);
    await page.screenshot({ path: info.outputPath('expert-skill-fixed-1440.png') });
    await page.reload();
    await openSkills();
    await expect(unpin).toHaveAttribute('aria-pressed', 'true');
    await showPreview();
    await expect(method).toContainText('# 人物心理专家');
    await expect(workspace.locator('pre').filter({ hasText: '<expert-skill name="expert-world">' })).toHaveCount(0);

    await button('晚风').click();
    await workspace.getByRole('button', { name: /^技能/ }).click();
    await workspace.getByRole('searchbox', { name: '搜索技能' }).fill('expert-character');
    await page.setViewportSize({ width: 390, height: 844 });
    await expect(unpin).toBeVisible();
    await unpin.scrollIntoViewIfNeeded();
    expect(await workspace.evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBeTruthy();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBeTruthy();
    await page.screenshot({ path: info.outputPath('expert-skill-fixed-390.png') });
    const enabled = workspace.getByRole('checkbox', { name: '启用技能 人物心理专家' });
    await enabled.click();
    await expect(enabled).not.toBeChecked();
    await expect(pin).toBeDisabled();
    expect((await policy()).expert_skills).toEqual([]);
    await showPreview();
    await expect(method).toHaveCount(0);
  } finally {
    await stop();
  }
});
