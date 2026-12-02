/**
 * F05 的侧栏实测：那一格说的状态要与服务端一致，折叠之后键盘走不进看不见的控件。
 *
 * 两条都在真浏览器里量，理由不同：
 *  ─ 状态标记：jsdom 能验组件怎么渲染，但"新建一个 ask 任务屏幕上有没有多出一个待处理"
 *    要看真列表真取到的 DTO —— 那个字段是 G1 刚补的，前端拿不到就等于没有。
 *  ─ Tab 走位：`inert` 退出焦点序列是浏览器行为，Playwright 的 Tab 才算数。
 *
 * 用自己的后端与桩（会写安装级 model-settings），与 `agent-runtime.spec.ts` 同一个理由。
 */

import { expect, test } from '@playwright/test';
import { mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import type { ChildProcess } from 'node:child_process';

import { startIsolatedBackend, startStubProvider, type IsolatedBackend } from './isolatedBackend';
import { measureContrast } from './contrast';

const STUB_PORT = 4605;
const BACKEND_PORT = 4614;

const repoRoot = join(process.cwd(), '..');
let stub: ChildProcess;
let backend: IsolatedBackend;
let project = '';

test.use({ actionTimeout: 15_000, viewport: { width: 1440, height: 900 } });

test.beforeAll(async () => {
  const planDir = mkdtempSync(join(tmpdir(), 'storyide-f05-plan-'));
  const planFile = join(planDir, 'plan.json');
  writeFileSync(
    planFile,
    JSON.stringify([
      [
        {
          id: 'call_mem_wait',
          function: {
            name: 'propose_agent_memory',
            arguments: { kind: 'preference', content: '这一笔要等作者批准，所以它会挂在侧栏那一格上。' },
          },
        },
      ],
    ]),
    'utf8',
  );
  backend = await startIsolatedBackend(BACKEND_PORT);
  stub = startStubProvider(repoRoot, STUB_PORT, '先记一条偏好。', 0.2, planFile);
  const deadline = Date.now() + 30_000;
  for (;;) {
    try {
      if ((await backend.api.get(`http://127.0.0.1:${STUB_PORT}/v1/models`)).ok()) break;
    } catch {
      // still starting
    }
    if (Date.now() > deadline) throw new Error(`桩 provider 没起来：${STUB_PORT}`);
    await new Promise((resolve) => setTimeout(resolve, 200));
  }
  project = (await (await backend.api.get('/api/config')).json()).story.projectId;
  expect(
    (
      await backend.api.put(`/api/story/model-settings?project_id=${project}`, {
        data: {
          provider: 'openai',
          base_url: `http://127.0.0.1:${STUB_PORT}/v1`,
          model: 'stub-writer',
          api_key: 'sk-f05-sidebar',
          timeout_seconds: 30,
        },
      })
    ).status(),
  ).toBe(200);
});

test.afterAll(async () => {
  stub?.kill('SIGTERM');
  await backend?.stop();
});

let stamp = 0;
async function newTask(title: string, mode: 'ask' | 'full' = 'ask') {
  const created = await backend.api.post(`/api/agent/sessions?project_id=${project}`, {
    data: { title, authorization_mode: mode },
  });
  expect(created.ok()).toBe(true);
  return (await created.json()).id as string;
}

test('侧栏那一格说的是服务端的真状态：新建的 ask 任务不挂任何标记', async ({ page }) => {
  await newTask('F05-闲着的ask任务');
  await page.goto(`${backend.origin}/`);
  await page.waitForSelector('aside[aria-label="项目与创作任务"]');
  const row = page.locator('aside[aria-label="项目与创作任务"]').getByRole('button', { name: /F05-闲着的ask任务/ });
  await expect(row).toBeVisible();

  // 这一格修的就是"ask 被当成待办"：一个刚从没有审批请求的服务端回来的任务，屏幕上
  // 不许出现任何状态药丸。
  const text = (await row.textContent()) ?? '';
  expect(text).not.toContain('待处理');
  expect(text).not.toContain('等你的确认');
  expect(text).not.toContain('正在执行');
  // 时间读数本地化：原始 ISO 不许再出现在这一行上。
  expect(text).not.toMatch(/\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/);
  expect(text).toContain('刚刚');

  // 首屏 101（附录 A 007）之后，顶部那一格是**真**的项目切换入口：点得开，
  // 打开的是服务端目录，不是一个自己编出来的多项目列表。
  const switcher = page.getByRole('button', { name: '切换项目' });
  await expect(switcher).toHaveCount(1);
  await switcher.click();
  const dialog = page.getByRole('dialog', { name: '项目切换器' });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByText('新建项目')).toBeVisible();
  await dialog.getByRole('button', { name: '关闭' }).click();
  await expect(dialog).toBeHidden();
});

test('真挂在批准上的那一格，侧栏认得出来', async ({ page }) => {
  const session = await newTask('F05-等批准的任务');
  const sent = await backend.api.post(`/api/agent/sessions/${session}/messages?project_id=${project}`, {
    data: { request_id: `f05-wait-${(stamp += 1)}`, content: '记一条偏好。' },
  });
  expect(sent.status() === 202 || sent.ok()).toBe(true);

  // 等服务端真的把这一回合挂起来（耐久行上的 pending_interaction），再刷新界面：
  // 量的顺序反过来就会读到"还没挂上"的空态，那是一次假绿。
  await expect
    .poll(
      async () => {
        const body = await (
          await backend.api.get(`/api/agent/sessions/${session}?project_id=${project}`)
        ).json();
        return (body.turns ?? []).some((turn: Record<string, unknown>) => turn.pending_interaction != null);
      },
      { timeout: 40_000, intervals: [400] },
    )
    .toBe(true);

  await page.goto(`${backend.origin}/`);
  await page.waitForSelector('aside[aria-label="项目与创作任务"]');
  // 列表是服务端算的：重新读一遍，那一格该写着"等你的确认"。
  const row = page.locator('aside[aria-label="项目与创作任务"]').getByRole('button', { name: /F05-等批准的任务/ });
  await expect(row).toContainText('等你的确认', { timeout: 30_000 });

  // F07 顺手把橙档也量一遍：F05 新加的状态药丸用的就是 `--orange` on `--orange-tint`，
  // 而这一路的浅色橙/红/绿三档都被实测判过 4.5:1 不达（改完要有一处能证明改动生效）。
  for (const theme of ['light', 'dark'] as const) {
    await page.evaluate((value) => localStorage.setItem('storyide.theme.v1', value), theme);
    await page.reload();
    const pill = page.getByRole('button', { name: /F05-等批准的任务/ }).getByText('等你的确认');
    await expect(pill).toBeVisible();
    const sample = await measureContrast(pill);
    expect(
      sample.ratio,
      `${theme}｜等你的确认药丸 ${sample.fontSize} ${sample.foreground} on ${sample.background} = ${sample.ratio}:1`,
    ).toBeGreaterThanOrEqual(4.5);
  }
});

test('折叠侧栏之后，Tab 走不进那些看不见的任务行与搜索框', async ({ page }) => {
  for (const title of ['F05-折叠走位甲', 'F05-折叠走位乙', 'F05-折叠走位丙']) await newTask(title);

  await page.goto(`${backend.origin}/`);
  await page.waitForSelector('aside[aria-label="项目与创作任务"]');
  const expand = page.getByRole('button', { name: '展开任务侧栏' });
  if (await expand.count()) {
    await expand.click();
    await page.waitForTimeout(400);
  }
  const collapse = page.getByRole('button', { name: '折叠任务侧栏' });
  await expect(collapse).toBeVisible();
  await collapse.click();
  await page.waitForTimeout(500);

  const stops: { id: string; label: string; inTaskList: boolean; inSearchRow: boolean; moved: boolean }[] = [];
  for (let step = 0; step < 14; step += 1) {
    await page.keyboard.press('Tab');
    stops.push(
      await page.evaluate(() => {
        const node = document.activeElement as HTMLElement | null;
        const nav = document.getElementById('sidebar-task-list');
        const search = document.getElementById('sidebar-search');
        return {
          id: node?.id ?? '',
          label: node?.getAttribute('aria-label') ?? '',
          inTaskList: !!nav?.contains(node),
          inSearchRow: !!search?.contains(node),
          moved: !!node && node !== document.body,
        };
      }),
    );
  }

  // 至少要真的走过几步，否则"一步都没进"可能只是键盘根本没动。
  expect(stops.filter((stop) => stop.moved).length).toBeGreaterThan(3);
  expect(stops.filter((stop) => stop.inTaskList), '折叠后 Tab 还进得去任务行').toHaveLength(0);
  expect(stops.filter((stop) => stop.inSearchRow), '折叠后 Tab 还进得去搜索框').toHaveLength(0);
});

test('M02-A 左侧故事/交付入口在折叠轨道和窄屏抽屉中可达且点击区域不裁切', async ({ page }) => {
  await page.goto(`${backend.origin}/`);
  await page.waitForSelector('aside[aria-label="项目与创作任务"]');

  const workspaceNav = page.getByRole('navigation', { name: '项目内容' });
  const story = workspaceNav.getByRole('button', { name: '故事资料' });
  const graph = workspaceNav.getByRole('button', { name: '图谱' });
  const delivery = workspaceNav.getByRole('button', { name: '交付' });
  const rail = page.locator('[data-rail-mode="inline"]');
  const wideRail = await rail.boundingBox();
  const storyTarget = await story.boundingBox();
  expect(wideRail).not.toBeNull();
  expect(storyTarget).not.toBeNull();
  expect(storyTarget!.width).toBeGreaterThanOrEqual(24);
  expect(storyTarget!.height).toBeGreaterThanOrEqual(24);

  await page.getByRole('button', { name: '折叠任务侧栏' }).click();
  await page.waitForTimeout(250);
  const collapsedRail = await rail.boundingBox();
  const collapsedStory = await story.boundingBox();
  expect(collapsedRail).not.toBeNull();
  expect(collapsedStory).not.toBeNull();
  expect(collapsedStory!.width).toBeGreaterThanOrEqual(24);
  expect(collapsedStory!.height).toBeGreaterThanOrEqual(24);
  expect(collapsedRail!.width).toBe(36);
  // Figma 201：折叠轨道里每一格是 28×28（图标 18），不再是被拉满 36px 的行。
  expect(collapsedStory!.width).toBe(28);
  expect(collapsedStory!.height).toBe(28);
  expect(collapsedStory!.x).toBeGreaterThanOrEqual(collapsedRail!.x);
  expect(collapsedStory!.x + collapsedStory!.width).toBeLessThanOrEqual(
    collapsedRail!.x + collapsedRail!.width,
  );

  // Figma 201：折叠轨道里是标记 / 展开 / 新建对话 / 四个目的地 / 设置。
  // 全部限定在折叠轨道自己身上：中栏还有一个「打开文稿」，裸名字会同时命中两个。
  const collapsedRailNav = page.locator('aside[aria-label="项目与创作任务"]');
  const collapsedActions = [
    collapsedRailNav.getByRole('button', { name: '切换项目', exact: true }),
    collapsedRailNav.getByRole('button', { name: '展开任务侧栏', exact: true }),
    collapsedRailNav.getByRole('button', { name: '新建对话', exact: true }),
    collapsedRailNav.getByRole('button', { name: '文稿', exact: true }),
    story,
    graph,
    delivery,
    collapsedRailNav.getByRole('button', { name: '设置', exact: true }),
  ];
  const collapsedActionProblems: string[] = [];
  for (const action of collapsedActions) {
    await expect(action).toBeVisible();
    const box = await action.boundingBox();
    expect(box).not.toBeNull();
    const label = (await action.getAttribute('aria-label')) ?? (await action.innerText()).trim();
    if (
      box!.width < 24 ||
      box!.height < 24 ||
      box!.x < collapsedRail!.x ||
      box!.x + box!.width > collapsedRail!.x + collapsedRail!.width
    ) {
      collapsedActionProblems.push(`${label}: ${JSON.stringify(box)}`);
    }
  }
  expect(collapsedActionProblems, `折叠轨道有目标尺寸不足或超出边界的动作`).toEqual([]);

  // 折叠轨道里按 Tab 必须**走得到**第一个固定工作区入口。这里不写死步数：
  // 轨道上还有项目切换/展开/新建对话，数步子会把这条量具变成“顺序没变”而不是“够得着”。
  let reachedByKeyboard = false;
  for (let step = 0; step < 8 && !reachedByKeyboard; step += 1) {
    await page.keyboard.press('Tab');
    reachedByKeyboard = await story.evaluate((node) => node === document.activeElement);
  }
  expect(reachedByKeyboard, '折叠轨道里按 Tab 走不到「故事资料」').toBe(true);
  expect(await story.evaluate((node) => getComputedStyle(node).boxShadow)).not.toBe('none');
  await page.keyboard.press('Enter');
  await expect(page.getByRole('region', { name: '故事资料' })).toBeVisible();

  await page.setViewportSize({ width: 1024, height: 768 });
  const tabletRail = page.locator('[data-rail-mode="inline"]');
  const tabletBox = await tabletRail.boundingBox();
  const tabletStory = await story.boundingBox();
  expect(tabletBox).not.toBeNull();
  expect(tabletStory).not.toBeNull();
  expect(tabletStory!.width).toBeGreaterThanOrEqual(24);
  expect(tabletStory!.height).toBeGreaterThanOrEqual(24);
  expect(tabletStory!.x + tabletStory!.width).toBeLessThanOrEqual(tabletBox!.x + tabletBox!.width);

  await page.setViewportSize({ width: 390, height: 844 });
  const expand = page.getByRole('button', { name: '展开任务侧栏' });
  if (await expand.isVisible()) await expand.click();
  const drawer = page.locator('[data-rail-mode="drawer"]');
  await expect(drawer).toBeVisible();
  const drawerBox = await drawer.boundingBox();
  const drawerDelivery = await delivery.boundingBox();
  expect(drawerBox).not.toBeNull();
  expect(drawerDelivery).not.toBeNull();
  expect(drawerDelivery!.width).toBeGreaterThanOrEqual(24);
  expect(drawerDelivery!.height).toBeGreaterThanOrEqual(24);
  expect(drawerDelivery!.x + drawerDelivery!.width).toBeLessThanOrEqual(390);

  await delivery.click();
  await expect(page.getByRole('region', { name: '已生成的交付文件' })).toBeVisible();
  await expect(page.locator('[data-rail-mode="drawer"]')).toHaveCount(0);
});
