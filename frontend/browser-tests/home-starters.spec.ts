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
  await card.click();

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

test('「资料全量盘点」仍然进按批次续跑的工作流面板', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 940 });
  await page.goto('/');
  await page.getByRole('button', { name: '开始写作任务：核对全书资料' }).click();
  const versionPane = page.getByTestId('version-workspace');
  await expect(versionPane).toBeVisible({ timeout: 15_000 });
  await expect(versionPane.getByRole('region', { name: '资料核对与同步' })).toBeVisible({ timeout: 15_000 });
});
