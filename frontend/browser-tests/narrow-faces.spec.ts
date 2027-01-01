/**
 * F06 第 3 片：窄屏的长名字与"危险操作不许只靠颜色"。
 *
 * 计划给 F06 的验收里这两句最难含混过去：
 *  ─ 390px + 长任务名 / 长文件名：不遮挡主要操作 —— 量的是输入区与发送键还点得到，
 *    以及名字再长也不把版面撑破（横向溢出与遮挡是两件事，各量各的）；
 *  ─ 危险操作不依赖颜色提示：红字不算说明，作者要知道"这一笔会把什么移走"。
 */

import { expect, test } from '@playwright/test';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';

let project = '';
// 名字一律带时间戳：`shell.spec.ts` 会把服务端列出的每个会话标题当正则去点侧栏，
// 短而通用的名字（`…-1`）会撞上别人的匹配，让别的规格红在我留下的行上。
const stamp = Date.now();

test.beforeEach(async ({ request }) => {
  await ensureExistingStoryWorkspace(request);
  project = (await (await request.get('/api/config')).json()).story.projectId;
});

const LONG_TASK =
  '很长的一章：她终于在深夜里明白，这一路要写的从来不是案子，而是那些没能一起回来的人的名字与未说完的话';
const LONG_FILE = '第三十九章-那些没能一起回来的人的名字与未说完的话-修订版第二十七稿';

async function openTask(page: import('@playwright/test').Page, title: string) {
  await page.goto('/');
  await page.waitForSelector('[data-testid="app-nav-rail"]');
  const expand = page.getByRole('button', { name: '展开任务侧栏' });
  if (await expand.isVisible().catch(() => false)) {
    await expand.click();
    await page.waitForTimeout(400);
  }
  await page.waitForSelector('aside[aria-label="项目与创作任务"]');
  await page.getByRole('button', { name: new RegExp(title.slice(0, 12)) }).first().click();
  await page.waitForTimeout(500);
  const collapse = page.getByRole('button', { name: '折叠任务侧栏' });
  if (await collapse.isVisible().catch(() => false)) {
    await collapse.click();
    await page.waitForTimeout(400);
  }
}

test('390px 的长任务名：名字收着，输入区与发送键仍然点得到', async ({ page, request }) => {
  const created = await request.post(`/api/agent/sessions?project_id=${project}`, {
    data: { title: `${LONG_TASK}-${stamp}` },
  });
  expect(created.ok()).toBe(true);
  const title = (await created.json()).title as string;

  await page.setViewportSize({ width: 390, height: 844 });
  await openTask(page, title);

  // 版面没被撑破：页面级横溢仍然是 0。
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(overflow, `页面级横溢 ${overflow}px`).toBeLessThanOrEqual(0);

  // 主要操作没被挡住：输入框与发送键都在视口内。发送在空稿时是禁用的（那是对的），
  // 所以先打字再量 —— 量的是"作者够得着它"，不是"这一笔能不能跑完"（门里没有可用 provider）。
  const box = page.getByRole('textbox', { name: '创作要求' });
  await expect(box).toBeVisible();
  await box.fill('长名字不该把我挡在外面。');
  const send = page.getByRole('button', { name: /发送/ });
  const geometry = await send.evaluate((node) => {
    const rect = node.getBoundingClientRect();
    return { left: Math.round(rect.left), right: Math.round(rect.right), top: Math.round(rect.top) };
  });
  expect(geometry.left).toBeGreaterThanOrEqual(0);
  expect(geometry.right).toBeLessThanOrEqual(390);
  expect(geometry.top).toBeGreaterThanOrEqual(0);
  await expect(send).toBeEnabled();

  // 名字本身收着而不是撑破：标题那一行不许把视口撑宽（上面那条横溢判据已证），
  // 也不许把发送键顶出视野 —— 量的就是上面那三行几何数字。
  // 390px 下轨道已折成图标条，长名字这一屏出现在**中栏当前标签**上，
  // 所以量的是它；轨道里的截断由桌面宽度的用例覆盖。
  const heading = page.getByRole('tab', { name: new RegExp(title.slice(0, 12)), selected: true });
  const headingWidth = await heading.evaluate((node) => Math.round(node.getBoundingClientRect().width));
  expect(headingWidth).toBeLessThanOrEqual(390);
});

test('slash 命令弹窗在窄视口内可达，输入区控件不横向溢出', async ({ page, request }) => {
  const created = await request.post(`/api/agent/sessions?project_id=${project}`, {
    data: { title: `控制行验收-${stamp}` },
  });
  const title = (await created.json()).title as string;

  const geometry = () =>
    page.evaluate(() => {
      const box = (selector: string) => {
        const node = document.querySelector(selector) as HTMLElement | null;
        if (!node) return null;
        const rect = node.getBoundingClientRect();
        return { width: Math.round(rect.width), top: Math.round(rect.top) };
      };
      return {
        authorization: box('[data-testid="authorization-mode-trigger"]'),
        send: box('[data-testid="composer"] button[aria-busy]'),
        scroll: document.documentElement.scrollWidth,
        viewport: window.innerWidth,
      };
    });

  // 1024：折叠轨道 + 仍分栏；slash 弹窗应在输入位置上方展开。
  await page.setViewportSize({ width: 1024, height: 768 });
  await openTask(page, title);
  const prompt = page.getByRole('textbox', { name: '创作要求' });
  await prompt.fill('/');
  const wideMenu = page.getByRole('listbox', { name: '命令建议' });
  await expect(wideMenu).toBeVisible();
  const wide = await geometry();
  expect(wide.authorization, '1024 下找不到授权模式').not.toBeNull();
  expect(wide.send, '1024 下找不到发送键').not.toBeNull();
  expect(wide.send!.top, '1024 下控制行意外折行').toBe(wide.authorization!.top);
  const wideMenuBox = await wideMenu.boundingBox();
  expect(wideMenuBox).not.toBeNull();
  expect(wideMenuBox!.x + wideMenuBox!.width).toBeLessThanOrEqual(1024);

  // 390：窄屏仍能到达 slash 菜单，浮层不把页面撑宽或挡住控制行。
  await page.setViewportSize({ width: 390, height: 844 });
  await prompt.fill('');
  await prompt.fill('/');
  await expect(page.getByRole('listbox', { name: '命令建议' })).toBeVisible();
  const narrow = await geometry();
  expect(narrow.authorization, '390 下找不到授权模式').not.toBeNull();
  expect(narrow.send, '390 下找不到发送键').not.toBeNull();
  expect(narrow.scroll, `390 下页面级横溢 ${narrow.scroll - narrow.viewport}px`).toBeLessThanOrEqual(narrow.viewport);
  const narrowMenuBox = await page.getByRole('listbox', { name: '命令建议' }).boundingBox();
  expect(narrowMenuBox).not.toBeNull();
  expect(narrowMenuBox!.x).toBeGreaterThanOrEqual(0);
  expect(narrowMenuBox!.x + narrowMenuBox!.width).toBeLessThanOrEqual(390);
});

test('群聊和智能体列表延迟到达时，已显示的主执笔对话不会从点击位置移开', async ({ page, request }) => {
  const title = `定位对话-${stamp}`;
  expect((await request.post(`/api/agent/sessions?project_id=${project}`, { data: { title } })).ok()).toBe(true);
  let release!: () => void;
  const wait = new Promise<void>(resolve => { release = resolve; });
  await page.route('**/simulations', async route => {
    const response = await route.fetch();
    await wait;
    await route.fulfill({ response });
  });
  await page.setViewportSize({ width: 1366, height: 768 });
  await page.goto('/');
  const row = page.getByTestId('sidebar-task-select').filter({ hasText: title });
  await expect(row).toBeVisible();
  const first = (await row.boundingBox())!;
  release();
  await expect(page.getByText('正在读取群聊…')).toHaveCount(0);
  await expect(page.getByRole('button', { name: '新建作者群聊' })).toBeVisible();
  expect(Math.abs((await row.boundingBox())!.y - first.y)).toBeLessThanOrEqual(1);
  await page.mouse.click(first.x + first.width / 2, first.y + first.height / 2);
  await expect(page.getByRole('tab', { name: new RegExp(title), selected: true })).toBeVisible();
});

test('长文件名收在树里，不遮挡工具栏的主要动作', async ({ page, request }) => {
  const name = `${LONG_FILE}-${stamp}`;
  const seeded = await request.post(`/api/notes/${encodeURIComponent(`${name}.md`)}?project_id=${project}`, {
    data: { content: '# 长文件名\n\n正文一句。\n', if_absent: true, operation_id: `f06-long-${stamp}` },
  });
  expect(seeded.ok()).toBe(true);

  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/');
  await page.getByTestId('app-nav-rail').getByRole('button', { name: '文稿', exact: true }).click();
  // UI-05：390px 默认正文优先，文件树改按需覆盖；仍然可达，只是不再并排挤占正文。
  const dock = page.getByRole('region', { name: '文稿工作区' });
  await dock.getByRole('button', { name: '展开草稿树' }).click();
  const tree = page.getByRole('tree', { name: '项目文件' });
  await expect(tree).toBeVisible();
  await page.getByRole('button', { name: '刷新', exact: true }).click();
  const row = page.getByRole('treeitem', { name: new RegExp(name.slice(0, 10)) });
  await expect(row).toBeVisible();

  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(overflow, `页面级横溢 ${overflow}px`).toBeLessThanOrEqual(0);
  // 收起/展开侧栏与保存这些动作仍然点得到：工具栏不被一行长名字挤下线。
  const toolbar = page.getByRole('region', { name: '文稿工作区' });
  await expect(toolbar.getByRole('button', { name: '刷新', exact: true })).toBeVisible();
  await row.click();
  await expect(tree).toBeHidden();
  await expect(toolbar.getByRole('button', { name: '保存', exact: true })).toBeVisible();
  const saveBox = await toolbar.getByRole('button', { name: '保存', exact: true }).boundingBox();
  expect(saveBox?.x ?? 9999).toBeGreaterThanOrEqual(0);
  expect((saveBox?.x ?? 0) + (saveBox?.width ?? 0)).toBeLessThanOrEqual(391);
});

test('危险操作说出的是话而不是颜色，目录那一笔还要先算影响再问', async ({ page, request }) => {
  // 单个文件的「移入回收区」由服务端判成"可恢复、直接做"（不需要确认框），目录那一笔才是
  // `needs-confirmation` + 影响清单 —— 这两种都是契约里的显式状态，界面不许自己决定。
  const folder = `深度-${stamp}`;
  for (const leaf of ['甲', '乙']) {
    const seeded = await request.post(
      `/api/notes/${encodeURIComponent(`${folder}/${leaf}.md`)}?project_id=${project}`,
      { data: { content: `# ${leaf}

正文。
`, if_absent: true, operation_id: `f06-danger-${folder}-${leaf}` } },
    );
    expect(seeded.ok()).toBe(true);
  }

  await page.goto('/');
  await page.getByTestId('app-nav-rail').getByRole('button', { name: '文稿', exact: true }).click();
  await expect(page.getByRole('tree', { name: '项目文件' })).toBeVisible();
  await page.getByRole('button', { name: '刷新', exact: true }).click();

  const folderRow = page.getByRole('treeitem', { name: new RegExp(folder) });
  await expect(folderRow).toBeVisible();
  await folderRow.getByRole('button', { name: `${folder} 的操作菜单` }).click();

  const item = page.getByRole('menuitem', { name: '移入回收区' });
  await expect(item).toBeVisible();
  // 颜色的线索必须能被"看不见颜色"的人拿到：文案自己说清了这个动作。
  const described = await item.evaluate((node) => ({
    text: node.textContent?.trim() ?? '',
    hasIconOnly: node.querySelector('svg') !== null && (node.textContent ?? '').trim() === '',
  }));
  expect(described.text).toContain('回收');
  expect(described.hasIconOnly).toBe(false);

  await item.click();
  const dialog = page.getByRole('alertdialog');
  await expect(dialog).toBeVisible();
  const copy = (await dialog.textContent()) ?? '';
  // 确认框里是服务端算出来的影响，不是一句"确定吗"。
  expect(copy).toContain(folder);
  expect(copy).toMatch(/2/);
  expect(copy).not.toMatch(/^\s*确定吗/);

  await page.getByRole('button', { name: '取消' }).click();
  await expect(dialog).toHaveCount(0);
  // 取消之后什么都没被移走：目录还在树上（子项默认是收起的，所以量目录本身，不假装有行名可匹配）。
  await expect(page.getByRole('treeitem', { name: new RegExp(folder) })).toBeVisible();
});
