import { expect, test, type Page } from '@playwright/test';
import { startIsolatedBackend, type IsolatedBackend } from './isolatedBackend';

let backend: IsolatedBackend;
let chapters: Array<{ id: string; title: string; note_path: string }>;
test.use({ viewport: { width: 1440, height: 1000 }, actionTimeout: 6000 });
test.beforeAll(async () => {
  backend = await startIsolatedBackend(4788, { AGENT_PLANS_ENABLED: '1' });
  chapters = [];
  for (const title of ['第一章 雨夜', '第二章 旧港', '第三章 夜航', '第七章 雾散', '第十章 来信']) {
    const r = await backend.api.post('/api/story/chapters?project_id=default', { data: {
      title, note_path: `${title}.md`, status: 'planned', content: `# ${title}\n\n${'灯塔的光掠过湿润的石阶。\n\n'.repeat(20)}`,
    } });
    expect(r.status()).toBe(200); chapters.push(await r.json());
  }
  const entities = [];
  for (const name of ['丙示例', '林渡']) {
    const r = await backend.api.post('/api/story/entities?project_id=default', { data: { kind: 'character', name, summary: '临时 UI 优化验收资料' } });
    expect(r.status()).toBe(200); entities.push(await r.json());
  }
  const relation = await backend.api.post('/api/story/relationships?project_id=default', { data: {
    source_entity_id: entities[0].id, target_entity_id: entities[1].id, relation_type: 'friend',
  } });
  expect(relation.status()).toBe(200);
  expect((await backend.api.post('/api/agent/sessions?project_id=default', { data: { title: 'UI 优化验收' } })).status()).toBe(200);
});
test.afterAll(async () => { await backend?.stop(); });
async function open(page: Page) {
  await page.goto(backend.origin);
  await expect(page.getByTestId('workspace-status')).toBeVisible();
}
async function settingsGroup(page: Page, label: string) {
  const nav = page.getByRole('navigation', { name: '设置分组' });
  if (await nav.isVisible()) await nav.getByRole('button', { name: label, exact: true }).click();
  else {
    await page.getByRole('button', { name: /设置分组/ }).click();
    await page.getByRole('option', { name: new RegExp(`${label}$`) }).click();
    await page.getByRole('listbox').waitFor({ state: 'hidden' });
  }
}

test('390px 已注册章节的所有工具栏动作均可点击，正文仍保留阅读宽度', async ({ page }) => {
  await open(page); await page.getByRole('button', { name: '文稿', exact: true }).click();
  await page.locator(`[role=treeitem][data-path="${chapters[0].note_path}"]`).click();
  await expect(page.locator('.cm-content')).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  const more = page.getByRole('button', { name: '文稿更多选项', exact: true });
  if (await more.isVisible()) await more.click();
  for (const name of ['打开本章蓝图', '讨论本章', '收起文稿工作区']) {
    const button = page.getByRole('button', { name, exact: true });
    await expect(button).toBeVisible();
    await expect.poll(async () => button.evaluate((e) => {
      const r = e.getBoundingClientRect(), hit = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
      return r.x >= 0 && r.right <= innerWidth && !!hit && e.contains(hit);
    })).toBe(true);
  }
  // The rail animates from 240px to 36px after the viewport changes. Check the
  // responsive result after that transition, rather than sampling its middle frame.
  await expect.poll(async () => (await page.locator('.cm-content').boundingBox())!.width).toBeGreaterThan(240);
});

test('390px 交付问题章节有可读宽度，操作完整落在容器内', async ({ page }) => {
  await open(page); await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole('button', { name: '交付', exact: true }).click();
  const row = page.getByTestId('delivery-issues').locator('li').first();
  await expect(row).toBeVisible();
  await expect.poll(async () => row.locator('span').first().evaluate((e) => e.getBoundingClientRect().width)).toBeGreaterThan(180);
  for (const button of await row.getByRole('button').all()) {
    const r = await button.boundingBox(); expect(r!.x + r!.width).toBeLessThanOrEqual(390);
  }
});

test('390px 路由模式四项都在控件边界内，切分组保留项目草稿', async ({ page }) => {
  await open(page); await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole('button', { name: '设置', exact: true }).click();
  await settingsGroup(page, '项目与工作区');
  await page.getByLabel('项目名字', { exact: true }).fill('未保存书名');
  await settingsGroup(page, '知识检索与工具选择');
  await page.getByRole('button', { name: '高级检索设置', exact: true }).click();
  const group = page.getByRole('tablist', { name: '按任务选择工具' });
  await expect(group).toBeVisible();
  const rect = await group.boundingBox();
  for (const tab of await group.getByRole('tab').all()) {
    const r = await tab.boundingBox(); expect(r!.x).toBeGreaterThanOrEqual(rect!.x);
    expect(r!.x + r!.width).toBeLessThanOrEqual(rect!.x + rect!.width + 1);
  }
  await settingsGroup(page, '项目与工作区');
  await expect(page.getByLabel('项目名字', { exact: true })).toHaveValue('未保存书名');
});

test('图谱普通关系边可辨认，缩小容器后仍能看到选中节点', async ({ page }) => {
  await open(page); await page.getByRole('button', { name: '图谱', exact: true }).click();
  const node = page.getByRole('region', { name: '图谱工作面' }).getByRole('button', { name: '丙示例', exact: true });
  await expect(node).toBeVisible();
  const ratio = await page.locator('.react-flow__edge-path').first().evaluate((e) => {
    // CSS can return oklch as well as rgb. Let Chromium resolve both to sRGB pixels.
    const canvas = document.createElement('canvas'); canvas.width = canvas.height = 1;
    const context = canvas.getContext('2d')!;
    const colors = [getComputedStyle(e).stroke, getComputedStyle(document.querySelector('[data-testid=graph-canvas]')!).backgroundColor];
    const light = colors.map((color) => {
      context.clearRect(0, 0, 1, 1); context.fillStyle = color; context.fillRect(0, 0, 1, 1);
      const rgb = [...context.getImageData(0, 0, 1, 1).data].slice(0, 3);
      const v = rgb.map((c) => c / 255).map((c) => c <= .04045 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4);
      return v[0] * .2126 + v[1] * .7152 + v[2] * .0722;
    });
    return (Math.max(...light) + .05) / (Math.min(...light) + .05);
  });
  expect(ratio).toBeGreaterThanOrEqual(3);
});

test('尺寸变化后图谱选中节点仍在画布内', async ({ page }) => {
  await open(page); await page.getByRole('button', { name: '图谱', exact: true }).click();
  const node = page.getByRole('region', { name: '图谱工作面' }).getByRole('button', { name: '丙示例', exact: true });
  await expect(node).toBeVisible();
  await node.click(); await page.setViewportSize({ width: 390, height: 844 });
  await expect.poll(async () => node.evaluate((e) => {
    const r = e.getBoundingClientRect(), c = document.querySelector('[data-testid=graph-canvas]')!.getBoundingClientRect();
    return r.left >= c.left && r.right <= c.right && r.top >= c.top && r.bottom <= c.bottom;
  })).toBe(true);
});

test('已有普通会话的项目可从 UI 启用计划并审阅具体步骤', async ({ page }) => {
  await open(page); await page.getByRole('button', { name: /^UI 优化验收/ }).click();
  const panel = page.getByTestId('plan-panel');
  await expect(panel).toHaveCount(0);
  await page.getByRole('textbox', { name: '创作要求' }).fill('/plan');
  await page.getByRole('option').filter({ hasText: '拟定执行计划' }).click();
  await panel.getByRole('button', { name: '启用执行计划', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: '拟定执行计划' });
  await dialog.getByLabel('计划标题').fill('只读资料'); await dialog.getByLabel('计划目标').fill('整理待审摘要');
  await dialog.getByLabel('第 1 步标题').fill('读取灯塔');
  await dialog.getByLabel('第 1 步说明').fill('仅阅读灯塔资料，不写入任何正文。');
  await dialog.getByRole('button', { name: '提交计划草案', exact: true }).click();
  await page.getByText('步骤说明与完成标准', { exact: true }).click();
  await expect(page.getByText('仅阅读灯塔资料，不写入任何正文。', { exact: true })).toBeVisible();
});

test('/plan 从首页进入时只建会话并打开表单，取消后没有计划或模型回合', async ({ page }) => {
  await open(page);
  await expect(page.getByTestId('plan-panel')).toHaveCount(0);
  const before = (await (await backend.api.get('/api/agent/sessions?project_id=default')).json()).sessions;
  await page.getByRole('textbox', { name: '创作要求' }).fill('/plan');
  await page.getByRole('option').filter({ hasText: '拟定执行计划' }).click();
  const dialog = page.getByRole('dialog', { name: '拟定执行计划' });
  await expect(dialog).toBeVisible();
  await dialog.getByRole('button', { name: '取消', exact: true }).click();
  await expect(page.getByTestId('plan-panel')).toHaveCount(0);
  const after = (await (await backend.api.get('/api/agent/sessions?project_id=default')).json()).sessions;
  const created = after.filter((s: {id:string}) => !before.some((old: {id:string}) => old.id === s.id));
  expect(created).toHaveLength(1);
  const timeline = await (await backend.api.get(`/api/agent/sessions/${created[0].id}?project_id=default`)).json();
  expect(timeline.turns).toEqual([]);
  expect(await (await backend.api.get(`/api/projects/default/agent/plans?session_id=${created[0].id}`)).json()).toMatchObject({ plans: [] });
});

test('纯手工章节可明确确认完成后生成交付文件，刷新仍保留', async ({ page }) => {
  await open(page); await page.getByRole('button', { name: '交付', exact: true }).click();
  for (let i = 0; i < chapters.length; i += 1) {
    await page.getByTestId('delivery-issues').getByRole('button', { name: '确认本章完成', exact: true }).first().click();
    const dialog = page.getByRole('alertdialog', { name: '确认章节完成' });
    await expect(dialog.getByText(chapters[i].title, { exact: true })).toBeVisible();
    await dialog.getByRole('button', { name: '确认完成', exact: true }).click();
    await expect(dialog).toBeHidden();
    await expect(page.getByTestId('delivery-panel').getByRole('button', { name: '生成交付文件', exact: true }).first()).toHaveJSProperty('disabled', i + 1 !== chapters.length);
  }
  await page.getByTestId('delivery-panel').getByRole('button', { name: '生成交付文件', exact: true }).first().click();
  await expect(page.getByTestId('delivery-artifact-row')).toHaveCount(1);
  await page.reload(); await expect(page.getByTestId('delivery-artifact-row')).toHaveCount(1);
});
