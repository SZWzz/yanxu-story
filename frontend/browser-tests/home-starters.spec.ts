import { expect, test } from '@playwright/test';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';

/**
 * 「可以从这里开始」的卡片点一下就要开跑。
 *
 * 原来只是把提示词塞进输入区，作者还得自己按发送。改成一键开跑之后，先后撞到两个
 * 真问题，都由这条用例守：①在家页（sessionId 仍是 null）就提交，会让未绑定的输入区
 * 来回触发更新；②`Timeline` 的 pending 消息 selector 每次返回新对象，React 认为
 * store 每渲染一次都变了，直接 "Maximum update depth exceeded"。现象都是整块工作面
 * 掉进错误边界。
 */
test.beforeAll(async ({ request }) => {
  await ensureExistingStoryWorkspace(request);
});

test('点「按蓝图写章节」直接建对话并开出第一轮，不回落错误边界', async ({ page, request }) => {
  await page.setViewportSize({ width: 1440, height: 940 });
  const project = String((await (await request.get('/api/config')).json()).story.projectId);
  const sessionsBefore = (await (await request.get(`/api/agent/sessions?project_id=${project}`)).json()).sessions ?? [];

  await page.goto('/');
  const card = page.getByRole('button', { name: '开始写作任务：按蓝图写章节' });
  await expect(card).toBeVisible();
  const submitted = page.waitForRequest(request =>
    request.method() === 'POST' && /\/api\/agent\/sessions\/[^/]+\/messages\?/.test(request.url()),
  );
  await card.click();
  expect((await submitted).postDataJSON().context.context_preparation_id).toBeTruthy();

  // 会话真的建出来了。
  await expect.poll(async () => {
    const body = await (await request.get(`/api/agent/sessions?project_id=${project}`)).json();
    return (body.sessions ?? []).length;
  }, { timeout: 15_000 }).toBe(sessionsBefore.length + 1);

  // 工作面切到那条会话，而不是错误边界。
  await expect(page.getByRole('tab', { name: '按蓝图写章节', selected: true })).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText('工作区遇到了一个错误')).toHaveCount(0);
  // 关键是否定断言：**不能**是"准备未完成"——那说明上下文预览那一步被跳过了
  // （服务端报 waiting_user）。隔离 vault 没配模型，回合会在模型那一步失败，
  // 提示词可能只留在输入区，所以这里不强制要求它出现在回合里。
  await expect(page.getByText(/准备未完成/)).toHaveCount(0);
  await expect(page.getByText('工作区遇到了一个错误')).toHaveCount(0);
});

test('首页保留原版的五个平级创作入口和章节活动', async ({ page }) => {
  await page.setViewportSize({ width: 1366, height: 820 });
  await page.goto('/');
  const starts = page.getByRole('region', { name: '创作起步提示' });
  const buttons = starts.getByRole('button').filter({ hasText: /从这个点子开始|按蓝图写章节|审校并修订章节|核对全书资料|发起多角色推演/ });
  await expect(buttons).toHaveCount(5);
  const positions = await buttons.evaluateAll(list => list.map(node => {
    const rect = node.getBoundingClientRect();
    return [rect.y, rect.height];
  }));
  expect(positions.every(([y, h]) => y === positions[0][0] && h === positions[0][1])).toBe(true);
  await expect(page.getByRole('region', { name: '章节活动' })).toBeVisible();
});

test('「资料全量盘点」仍然进按批次续跑的工作流面板', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 940 });
  await page.goto('/');
  await page.getByRole('button', { name: '开始写作任务：核对全书资料' }).click();
  const versionPane = page.getByTestId('version-workspace');
  await expect(versionPane).toBeVisible({ timeout: 15_000 });
  await expect(versionPane.getByRole('region', { name: '资料核对与同步' })).toBeVisible({ timeout: 15_000 });
});

test('准备失败留在起步对话，可以重试，返回首页不显示上次错误', async ({ page }) => {
  let attempts = 0;
  await page.route('**/api/agent/sessions/*/context-preview?*', async route => {
    attempts += 1;
    await route.fulfill({ status: 503, json: { detail: '资料暂时不可用' } });
  });
  await page.goto('/');
  await page.getByRole('button', { name: '开始写作任务：按蓝图写章节' }).click();
  await expect(page.getByRole('tab', { name: '按蓝图写章节', selected: true })).toBeVisible();
  const alert = page.getByRole('alert').filter({ hasText: '暂时无法准备写作资料' });
  await expect(alert).toBeVisible();
  const count = attempts;
  await alert.getByRole('button', { name: '重新准备' }).click();
  await expect.poll(() => attempts).toBe(count + 1);
  await expect(alert).toBeVisible();
  await page.getByTestId('app-nav-rail').getByRole('button', { name: '首页', exact: true }).click();
  await expect(page.getByRole('button', { name: '开始写作任务：按蓝图写章节' })).toBeVisible();
  await expect(page.getByText(/暂时无法准备写作资料/)).toHaveCount(0);
});

test('手机上手写入口无需配置模型，矮屏仍能打开辅助工具与设置', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 700 });
  await page.goto('/');
  await page.getByTestId('app-nav-rail').getByRole('button', { name: '文稿', exact: true }).click();
  await expect(page.getByRole('region', { name: '文稿工作区' })).toBeVisible();
  await page.setViewportSize({ width: 560, height: 320 });
  const rail = page.getByTestId('app-nav-rail');
  await expect(rail.getByRole('button', { name: '更多工具' })).toHaveCount(0);
  const graph = rail.getByRole('button', { name: '图谱', exact: true });
  await graph.scrollIntoViewIfNeeded();
  await expect(graph).toBeInViewport({ ratio: 0.99 });
  await graph.click();
  await expect(page.getByRole('region', { name: '图谱工作面' })).toBeVisible();
  await rail.getByRole('button', { name: '设置', exact: true }).click();
  await expect(page.getByTestId('settings-page')).toBeVisible();
});
