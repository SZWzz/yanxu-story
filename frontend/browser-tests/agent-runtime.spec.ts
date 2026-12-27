import { expect, test } from '@playwright/test';
import type { ChildProcess } from 'node:child_process';
import { join } from 'node:path';

import { startIsolatedBackend, startStubProvider, type IsolatedBackend } from './isolatedBackend';
import { chooseWorkflow } from './composerCommands';

/**
 * T20 §10.1「另跑」的两条：Agent 运行时人工改稿、断线重连。
 *
 * 两条都要"回合还没结束"这个时间窗，所以桩端点带 `--delay` 把请求按住（`tests/stub_openai_server.py`
 * 里唯一被伪装的量是时间，与 TTL 同类）。模型走生产路径：`agent_harness.py:432` 拒的是注入假模型，
 * 不是说真话的端点。**固定句子不构成真实创作质量证据。**
 */

const STUB_PORT = 4601;
const BACKEND_PORT = 4612;
const ANSWER = '她屏住呼吸，听见门轴响了一声。';
const ORIGINAL = '# 第二章\n\n窗外的雨从傍晚下到天亮。\n她把稿子推回去重写了一遍。\n';
const PASSAGE = '她把稿子推回去重写了一遍。';
const MANUAL = '门口多了一双湿透的鞋。';

const repoRoot = join(process.cwd(), '..');
let stub: ChildProcess;
let backend: IsolatedBackend;
let project = '';

// 与 novel-workflow 同一个理由：这两条都写安装级的模型设置，必须用自己的后端与空 vault，
// 否则后面的用例会以为存在一个可用的 provider。
test.use({ actionTimeout: 15_000 });

test.beforeAll(async () => {
  backend = await startIsolatedBackend(BACKEND_PORT);
  stub = startStubProvider(repoRoot, STUB_PORT, ANSWER, 6);
  const deadline = Date.now() + 30_000;
  for (;;) {
    try {
      if ((await backend.api.get(`http://127.0.0.1:${STUB_PORT}/v1/models`)).ok()) break;
    } catch {
      // still starting
    }
    if (Date.now() > deadline) throw new Error(`stub provider never answered on ${STUB_PORT}`);
    await new Promise((resolve) => setTimeout(resolve, 200));
  }
  project = (await (await backend.api.get('/api/config')).json()).story.projectId;
  const configured = await backend.api.put(`/api/story/model-settings?project_id=${project}`, {
    data: {
      provider: 'openai',
      base_url: `http://127.0.0.1:${STUB_PORT}/v1`,
      model: 'stub-writer',
      api_key: 'sk-runtime-canary',
      timeout_seconds: 30,
    },
  });
  expect(configured.status()).toBe(200);
});

test.afterAll(async () => {
  stub?.kill('SIGTERM');
  await backend?.stop();
});

test('Agent 模型选择器在窄视口使用 Popover 列表并保留草稿、关闭后回焦', async ({ page }, info) => {
  const modelWrites: string[] = [];
  page.on('request', request => {
    if (request.method() === 'PUT' && new URL(request.url()).pathname.endsWith('/model-settings')) modelWrites.push(request.url());
  });
  await page.setViewportSize({ width: 1600, height: 900 });
  await page.goto(`${backend.origin}/`);
  const prompt = page.getByRole('textbox', { name: '创作要求' });
  await prompt.fill('保留中的输入草稿');

  const trigger = page.locator('[data-model-picker-fallback]');
  await trigger.click();
  const dialog = page.getByRole('dialog', { name: '选择模型' });
  await expect(dialog).toBeVisible();
  const pickerSurface = dialog.getByTestId('model-picker-dialog');
  await expect.poll(async () => (await pickerSurface.boundingBox())?.width ?? 0).toBeGreaterThanOrEqual(328);
  const compactBounds = await pickerSurface.boundingBox();
  expect(compactBounds).not.toBeNull();
  expect(compactBounds!.width).toBeGreaterThanOrEqual(328);
  expect(compactBounds!.width).toBeLessThanOrEqual(344);
  const list = dialog.getByRole('listbox', { name: '模型' });
  const currentModel = list.getByRole('option', { name: 'stub-writer' });
  const detailPane = dialog.getByRole('region', { name: 'stub-writer 的思考设置' });
  await expect(detailPane).toBeHidden();
  await currentModel.focus();
  await expect(detailPane).toBeHidden();
  await page.screenshot({ path: info.outputPath('model-list-initial.png'), animations: 'disabled' });
  const beforeHoverBounds = await pickerSurface.boundingBox();
  await currentModel.hover();
  await expect(detailPane).toBeVisible();
  const afterHoverBounds = await pickerSurface.boundingBox();
  expect(afterHoverBounds).not.toBeNull();
  expect(beforeHoverBounds).not.toBeNull();
  expect(afterHoverBounds!.y).toBeCloseTo(beforeHoverBounds!.y, 0);
  expect(afterHoverBounds!.height).toBeCloseTo(beforeHoverBounds!.height, 0);
  const currentModelBounds = await currentModel.boundingBox();
  const listBounds = await pickerSurface.boundingBox();
  const detailBounds = await detailPane.boundingBox();
  const triggerBounds = await trigger.boundingBox();
  expect(currentModelBounds).not.toBeNull();
  expect(listBounds).not.toBeNull();
  expect(detailBounds).not.toBeNull();
  expect(triggerBounds).not.toBeNull();
  expect(detailBounds!.x + detailBounds!.width).toBeLessThanOrEqual(listBounds!.x);
  expect(listBounds!.y + listBounds!.height).toBeGreaterThanOrEqual(detailBounds!.y + detailBounds!.height - 1);
  expect(detailBounds!.width).toBeGreaterThanOrEqual(256);
  expect(detailBounds!.width).toBeLessThanOrEqual(272);
  expect(Math.abs(detailBounds!.y - currentModelBounds!.y)).toBeLessThanOrEqual(8);
  const viewportHeight = await page.evaluate(() => window.innerHeight);
  const spaceAbove = triggerBounds!.y - 8;
  const spaceBelow = viewportHeight - triggerBounds!.y - triggerBounds!.height - 8;
  const opensAbove = spaceAbove >= listBounds!.height || spaceAbove >= spaceBelow;
  const expectedListTop = Math.max(
    8,
    Math.min(
      opensAbove ? triggerBounds!.y - listBounds!.height - 8 : triggerBounds!.y + triggerBounds!.height + 8,
      viewportHeight - listBounds!.height - 8,
    ),
  );
  expect(
    Math.abs(listBounds!.y - expectedListTop),
    `list=${JSON.stringify(listBounds)} trigger=${JSON.stringify(triggerBounds)} expectedTop=${expectedListTop} vh=${viewportHeight}`,
  ).toBeLessThanOrEqual(12);
  await detailPane.hover();
  // Cross the leave delay to verify the pointer can stay in the flyout itself.
  await page.waitForTimeout(240);
  await expect(detailPane).toBeVisible();
  await page.screenshot({ path: info.outputPath('model-options-hover.png'), animations: 'disabled' });
  const search = dialog.getByRole('searchbox', { name: '搜索模型' });
  await search.hover();
  await expect(detailPane).toBeHidden();
  await currentModel.hover();
  await expect(detailPane).toBeVisible();
  if (process.env.HU10_CAPTURE_MODEL_PICKER === '1') {
    await page.screenshot({
      path: join(repoRoot, 'docs/implementation/heroui-adoption-screenshots/model-picker-heroui-after.png'),
    });
  }

  await page.setViewportSize({ width: 390, height: 844 });
  await expect(currentModel).toBeVisible();
  await expect.poll(async () => {
    const bounds = await pickerSurface.boundingBox();
    return Boolean(bounds && bounds.x + bounds.width <= 390 && bounds.y >= 0 && bounds.y + bounds.height <= 844);
  }).toBe(true);
  const narrowBounds = await pickerSurface.boundingBox();
  const narrowDetailBounds = await detailPane.boundingBox();
  expect(narrowBounds).not.toBeNull();
  expect(narrowDetailBounds).not.toBeNull();
  expect(narrowBounds!.x).toBeGreaterThanOrEqual(8);
  expect(narrowBounds!.x + narrowBounds!.width).toBeLessThanOrEqual(390);
  expect(narrowBounds!.y).toBeGreaterThanOrEqual(0);
  expect(narrowBounds!.y + narrowBounds!.height).toBeLessThanOrEqual(844);
  expect(narrowDetailBounds!.x).toBeGreaterThanOrEqual(8);
  expect(narrowDetailBounds!.x + narrowDetailBounds!.width).toBeLessThanOrEqual(390);
  expect(narrowDetailBounds!.width).toBeGreaterThanOrEqual(256);
  expect(narrowDetailBounds!.width).toBeLessThanOrEqual(272);
  expect(narrowDetailBounds!.y).toBeGreaterThanOrEqual(8);
  expect(narrowDetailBounds!.y + narrowDetailBounds!.height).toBeLessThanOrEqual(844);
  if (process.env.HU10_CAPTURE_MODEL_PICKER === '1') {
    await page.screenshot({
      path: join(repoRoot, 'docs/implementation/heroui-adoption-screenshots/model-picker-heroui-narrow-after.png'),
    });
  }

  await search.hover();
  await expect(detailPane).toBeHidden();
  await currentModel.focus();
  await currentModel.press('ArrowRight');
  await expect(detailPane).toBeVisible();
  await expect.poll(() => detailPane.evaluate(element => element.contains(document.activeElement))).toBe(true);
  await search.fill('stub');
  await expect(currentModel).toBeVisible();
  await search.fill('no-such-model');
  await expect(dialog.getByText('没有匹配的模型。')).toBeVisible();
  await expect(prompt).toHaveValue('保留中的输入草稿');

  const bounds = await dialog.boundingBox();
  expect(bounds).not.toBeNull();
  expect(bounds!.x).toBeGreaterThanOrEqual(0);
  expect(bounds!.y).toBeGreaterThanOrEqual(0);
  expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(390);
  expect(bounds!.y + bounds!.height).toBeLessThanOrEqual(844);

  await page.keyboard.press('Escape');
  await expect(dialog).toBeHidden();
  await expect(trigger).toBeFocused();
  await expect(prompt).toHaveValue('保留中的输入草稿');
  expect(modelWrites).toEqual([]);
});

test.describe('模型选择器触屏交互', () => {
  test.use({ hasTouch: true, viewport: { width: 390, height: 844 } });
  test('触屏点击当前模型打开二级设置，手指离开后保持可操作', async ({ page }, info) => {
    const writes: string[] = [];
    page.on('request', request => {
      if (request.method() === 'PUT' && new URL(request.url()).pathname.endsWith('/model-settings')) writes.push(request.url());
    });
    await page.goto(backend.origin);
    const trigger = page.locator('[data-model-picker-fallback]');
    await trigger.tap();
    const dialog = page.getByRole('dialog', { name: '选择模型' });
    const row = dialog.getByRole('option', { name: 'stub-writer' });
    const detail = dialog.getByRole('region', { name: 'stub-writer 的思考设置' });
    await expect(row).toBeVisible();
    await expect(detail).toBeHidden();
    await row.tap();
    await expect(detail).toBeVisible();
    // Explicitly cross the mouse-leave delay: touch release must not close it.
    await page.waitForTimeout(240);
    await expect(detail).toBeVisible();
    await page.screenshot({ path: info.outputPath('model-options-touch.png'), animations: 'disabled' });
    expect(writes).toEqual([]);
  });
});

test('模型选择器的推理强度单选有明确的选中指示', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 });
  await page.goto(`${backend.origin}/`);
  await page.locator('[data-model-picker-fallback]').click();
  const dialog = page.getByRole('dialog', { name: '选择模型' });
  await expect(dialog).toBeVisible();
  const row = dialog.getByRole('option', { name: 'stub-writer' });
  await expect(row).toBeVisible();
  await expect(dialog.getByRole('status')).not.toHaveText('正在读取…');
  await page.mouse.move(0, 0);
  await row.hover();
  const detail = dialog.getByRole('region', { name: 'stub-writer 的思考设置' });
  await expect(detail).toBeVisible();

  try {
    await expect(detail.getByRole('switch', { name: '思考开关' })).toBeVisible();
    await detail.locator('[data-slot="switch-control"]').click();
    const low = detail.getByRole('radio', { name: '低' });
    await expect(low).toBeChecked();
    const controlBackground = (radio: ReturnType<typeof detail.getByRole>) => radio.evaluate((el) => {
      const control = el.closest('[data-slot="radio"]')?.querySelector('[data-slot="radio-control"]');
      return control ? getComputedStyle(control).backgroundColor : '';
    });
    await expect.poll(async () => controlBackground(low))
      .not.toBe('rgba(0, 0, 0, 0)');
    await expect.poll(async () => low.evaluate((el) => {
      const indicator = el.closest('[data-slot="radio"]')?.querySelector('[data-slot="radio-indicator"]');
      return indicator ? Number.parseFloat(getComputedStyle(indicator, '::before').scale) : 1;
    })).toBeLessThan(1);

    const high = detail.getByRole('radio', { name: '高' });
    await detail.getByText('高', { exact: true }).click();
    await expect(high).toBeChecked();
    await expect(low).not.toBeChecked();
    await expect.poll(async () => controlBackground(high))
      .not.toBe('rgba(0, 0, 0, 0)');
    await expect.poll(async () => controlBackground(low))
      .not.toBe(await controlBackground(high));
  } finally {
    await backend.api.put(`/api/story/model-settings?project_id=${project}`, {
      data: { reasoning_effort: 'none' },
    });
  }
});

test('Agent 授权方式使用非模态单选 Popover，保留说明、草稿并关闭后回焦', async ({ page }) => {
  test.setTimeout(120_000);
  await page.setViewportSize({ width: 1600, height: 900 });
  await page.goto(`${backend.origin}/`);
  const prompt = page.getByRole('textbox', { name: '创作要求' });
  await page.getByRole('complementary', { name: '项目与创作任务' })
    .getByRole('button', { name: /新建(对话|创作任务|任务)/ }).click();
  await expect(page.getByTestId('authorization-mode-trigger')).toBeEnabled({ timeout: 30_000 });
  await prompt.fill('创建授权方式控件验证用的临时会话。');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await expect(page.locator('ol[aria-label="任务记录"]').getByText(ANSWER).first()).toBeVisible({
    timeout: 60_000,
  });
  await expect(prompt).toBeEditable({ timeout: 60_000 });
  await page.setViewportSize({ width: 390, height: 844 });
  await prompt.fill('授权选择期间保留的草稿');

  const trigger = page.getByTestId('authorization-mode-trigger');
  await trigger.click();
  const dialog = page.getByRole('dialog', { name: '授权模式' });
  await expect(dialog).toBeVisible();
  const group = dialog.getByRole('radiogroup', { name: '授权模式' });
  await expect(group.getByRole('radio')).toHaveCount(3);
  await expect(group.getByRole('radio', { name: '帮我批准' })).toBeChecked();
  await expect(group).toContainText('普通写入前先请求你批准；高风险操作始终单独确认。');
  await expect(group).toContainText('允许直接使用全部已注册工具，仍受 Yanxu Story 安全边界约束。');

  const bounds = await dialog.boundingBox();
  expect(bounds).not.toBeNull();
  expect(bounds!.x).toBeGreaterThanOrEqual(0);
  expect(bounds!.y).toBeGreaterThanOrEqual(0);
  expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(390);
  expect(bounds!.y + bounds!.height).toBeLessThanOrEqual(844);

  await page.keyboard.press('Escape');
  await expect(dialog).toBeHidden();
  await expect(trigger).toBeFocused();
  await expect(prompt).toHaveValue('授权选择期间保留的草稿');
});

test('Agent 知识范围在窄视口使用非模态单选 Popover，保留草稿并关闭后回焦', async ({ page }) => {
  test.setTimeout(120_000);
  await page.setViewportSize({ width: 1600, height: 900 });
  await page.goto(`${backend.origin}/`);
  const prompt = page.getByRole('textbox', { name: '创作要求' });
  await page.getByRole('complementary', { name: '项目与创作任务' })
    .getByRole('button', { name: /新建(对话|创作任务|任务)/ }).click();
  await expect(page.getByTestId('authorization-mode-trigger')).toBeEnabled({ timeout: 30_000 });
  await prompt.fill('创建知识范围控件验证用的临时会话。');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await expect(page.locator('ol[aria-label="任务记录"]').getByText(ANSWER).first()).toBeVisible({
    timeout: 60_000,
  });
  await expect(prompt).toBeEditable({ timeout: 60_000 });

  await page.setViewportSize({ width: 390, height: 844 });
  await prompt.fill('知识范围选择期间保留的草稿');
  const trigger = page.getByTestId('pov-status');
  await expect(trigger).toBeVisible();
  await trigger.click();

  const dialog = page.getByRole('dialog', { name: '选择本次知识范围' });
  await expect(dialog).toBeVisible();
  const group = dialog.getByRole('radiogroup', { name: '人物视角' });
  await expect(group.getByRole('radio')).toHaveCount(2);
  await expect(group.getByRole('radio', { checked: true })).toHaveCount(1);
  await expect(group).toContainText('跟随任务默认');
  await expect(group).toContainText('按作者可用资料回答');
  await expect(dialog.getByRole('searchbox', { name: '搜索人物视角' })).toBeVisible();

  const bounds = await dialog.boundingBox();
  expect(bounds).not.toBeNull();
  expect(bounds!.x).toBeGreaterThanOrEqual(0);
  expect(bounds!.y).toBeGreaterThanOrEqual(0);
  expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(390);
  expect(bounds!.y + bounds!.height).toBeLessThanOrEqual(844);

  await page.keyboard.press('Escape');
  await expect(dialog).toBeHidden();
  await expect(trigger).toBeFocused();
  await expect(prompt).toHaveValue('知识范围选择期间保留的草稿');
});

test('Agent 参考进度在窄视口保留空值语义、草稿并关闭后回焦', async ({ page }) => {
  test.setTimeout(120_000);
  await page.setViewportSize({ width: 1600, height: 900 });
  await page.goto(`${backend.origin}/`);
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  const prompt = page.getByRole('textbox', { name: '创作要求' });
  await page.getByRole('complementary', { name: '项目与创作任务' })
    .getByRole('button', { name: /新建(对话|创作任务|任务)/ }).click();
  await expect(page.getByTestId('authorization-mode-trigger')).toBeEnabled({ timeout: 30_000 });
  await prompt.fill('创建参考进度控件验证用的临时会话。');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await expect(page.locator('ol[aria-label="任务记录"]').getByText(ANSWER).first()).toBeVisible({
    timeout: 60_000,
  });
  await expect(prompt).toBeEditable({ timeout: 60_000 });

  await page.setViewportSize({ width: 390, height: 844 });
  await prompt.fill('参考进度选择期间保留的草稿');
  const trigger = page.getByTestId('reference-panel-toggle');
  await expect(trigger).toBeEnabled();
  await trigger.click();

  const panel = page.getByRole('dialog', { name: '本次参考资料详情' });
  await expect(panel).toBeVisible();
  await expect(panel).toHaveAttribute('aria-modal', 'false');
  await expect(panel.getByRole('button', { name: '更新资料' })).toBeVisible();
  const storyProgress = panel.getByTestId('reference-progress-story');
  await expect(storyProgress).toBeVisible();
  await storyProgress.click();
  const storyOptions = page.getByRole('listbox');
  await expect(storyOptions.getByRole('option', { name: '不限定故事进度' })).toBeVisible();
  await storyOptions.getByRole('option', { name: '不限定故事进度' }).click();

  const readerProgress = panel.getByTestId('reference-progress-reader');
  await expect(readerProgress).toBeVisible();
  await readerProgress.click();
  const readerOptions = page.getByRole('listbox');
  await expect(readerOptions.getByRole('option', { name: '与故事进度相同' })).toBeVisible();
  await readerOptions.getByRole('option', { name: '与故事进度相同' }).click();

  const bounds = await panel.boundingBox();
  expect(bounds).not.toBeNull();
  expect(bounds!.x).toBeGreaterThanOrEqual(0);
  expect(bounds!.y).toBeGreaterThanOrEqual(0);
  expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(390);
  expect(bounds!.y + bounds!.height).toBeLessThanOrEqual(844);

  await readerProgress.click();
  await expect(readerOptions.getByRole('option', { name: '与故事进度相同' })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(readerOptions).toBeHidden();
  await expect(panel).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(panel).toBeHidden();
  await expect(trigger).toBeFocused();
  await expect(prompt).toHaveValue('参考进度选择期间保留的草稿');
});

async function noteText(path: string): Promise<string> {
  const response = await backend.api.get(`/api/notes/${encodeURIComponent(path)}?project_id=${project}`);
  expect(response.status()).toBe(200);
  return String((await response.json()).content ?? '');
}

async function startRewrite(page: import('@playwright/test').Page, stamp: string) {
  const path = `运行时${stamp}.md`;
  const seeded = await backend.api.post(`/api/notes/${encodeURIComponent(path)}?project_id=${project}`, {
    data: { content: ORIGINAL, if_absent: true, operation_id: `rt-seed-${stamp}` },
  });
  expect(seeded.status()).toBe(200);

  await page.setViewportSize({ width: 1600, height: 900 });
  await page.goto(`${backend.origin}/`);
  await page.getByTestId('app-nav-rail').getByRole('button', { name: '文稿', exact: true }).click();
  const row = page.locator(`[role="treeitem"][data-path=${JSON.stringify(path)}]`);
  await page.getByRole('button', { name: '刷新', exact: true }).click();
  await expect(row).toBeVisible();
  await row.click();
  const returnToTask = page.getByRole('button', { name: '返回任务', exact: true });
  if (await returnToTask.isVisible().catch(() => false)) {
    await returnToTask.click();
  }
  const editor = page.getByRole('textbox', { name: '文档正文' });
  await expect(editor).toBeVisible();

  await page.locator('.cm-line', { hasText: PASSAGE }).click();
  await page.keyboard.press('Home');
  await page.keyboard.down('Shift');
  await page.keyboard.press('End');
  await page.keyboard.up('Shift');
  const start = ORIGINAL.indexOf(PASSAGE);
  await expect(
    page.getByText(`选段：${path} 第 ${start + 1}–${start + PASSAGE.length} 字`, { exact: false }),
  ).toBeVisible();

  await page.getByRole('complementary', { name: '项目与创作任务' }).getByRole('button', { name: /新建(对话|创作任务|任务)/ }).click();
  // Wait for the new conversation to become the active session before typing the
  // slash command; filling the unbound composer while creation is still pending
  // lets the session switch replace the draft with an empty one.
  await expect(page.getByRole('button', { name: '正在创建对话' })).toHaveCount(0);
  await expect(page.getByRole('textbox', { name: '创作要求' })).toBeEditable({ timeout: 30_000 });
  await chooseWorkflow(page, '局部重写');
  await page.getByLabel('创作要求').fill('把这一句收紧。');
  const sent = page.waitForRequest(
    (req) => req.method() === 'POST' && /\/api\/agent\/sessions\/[^/]+\/messages$/.test(new URL(req.url()).pathname),
  );
  await page.getByRole('button', { name: '发送', exact: true }).click();
  const session = new URL((await sent).url()).pathname.split('/')[4];
  return { path, editor, session };
}

test.describe('T20 §10.1 运行时形状', () => {
  test('Agent 还在跑的时候作者改稿：改动保住，成果不许覆盖他', async ({ page }) => {
    test.setTimeout(180_000);
    // testId 以文件名开头，取前缀会让同文件的两个用例撞名（撞过一次：第二个用例的播种
    // 变成了同一 operation_id 的重放），所以取尾巴。
    const stamp = test.info().testId.replace(/[^A-Za-z0-9]/g, '').slice(-8);
    const { path, editor, session } = await startRewrite(page, stamp);

    // 回合在跑（桩按住 6 秒）。这期间作者敲字并让自动保存落地。
    await editor.click();
    await page.keyboard.press('Control+End');
    await page.keyboard.type(`\n${MANUAL}`);
    await expect(page.getByText(/已保存|已同步/).first()).toBeVisible({ timeout: 20_000 });
    const midRun = await noteText(path);
    expect(midRun).toContain(MANUAL);

    const card = page.locator('[data-artifact]').first();
    await expect(card, '回合没有产出成果卡片').toBeVisible({ timeout: 60_000 });

    // 对比：作者已经写过一版，成果的 base_fingerprint 已经过期 —— 服务端必须这么说。
    await card.getByRole('button', { name: /对比目标/ }).click();
    const refused = page.getByTestId('artifact-refused');
    await expect(refused).toBeVisible({ timeout: 20_000 });
    // 界面说的是人话，机器码在服务的回答里：两边都要对上同一个原因。
    await expect(refused).toContainText('目标已经不是引用时的那一版');
    const preview = await backend.api.get(
      `/api/agent/sessions/${session}/artifacts/${(await card.getAttribute('data-artifact')) ?? ''}/apply-preview?project_id=${project}&artifact_version=${encodeURIComponent((await card.getAttribute('data-version')) ?? '1')}`,
    );
    // 预览这一侧的机器码是 `stale`（引用时的那一段已经不是现在的内容）；
    // `stale_version` 是 apply 那一侧的 CAS 不匹配。两个都在这条上量到才算对上。
    expect(((await preview.json()) as { status?: string }).status).toBe('stale');
    await expect(card.getByRole('button', { name: /应用到目标文档/ })).toHaveCount(0);

    // 零容忍那两条：没批准的写入一次都没发生，作者的改动一个字都没丢。
    const after = await noteText(path);
    expect(after).toContain(MANUAL);
    expect(after).not.toContain(ANSWER);
    const applied = await backend.api.post(
      `/api/agent/sessions/${session}/artifacts/${(await card.getAttribute('data-artifact')) ?? ''}/apply?project_id=${project}`,
      { data: { artifact_version: 1, request_id: `force-${stamp}` } },
    );
    expect(applied.status()).toBeLessThan(500);
    const appliedBody = (await applied.json()) as { status?: string; detail?: { code?: string } };
    expect(appliedBody.status ?? appliedBody.detail?.code).not.toBe('applied');
    expect(['stale', 'stale_version']).toContain(appliedBody.status);
    expect(await noteText(path)).toContain(MANUAL);
  });

  test('断线之后重连：同一条流补上缺的，回合不翻倍', async ({ page }) => {
    test.setTimeout(180_000);
    // testId 以文件名开头，取前缀会让同文件的两个用例撞名（撞过一次：第二个用例的播种
    // 变成了同一 operation_id 的重放），所以取尾巴。
    const stamp = test.info().testId.replace(/[^A-Za-z0-9]/g, '').slice(-8);
    const { session } = await startRewrite(page, stamp);

    // 掐掉浏览器网络：正在跑的 SSE 一定会断，恢复之后必须从游标续上而不是重开一份。
    await page.context().setOffline(true);
    await page.waitForTimeout(2_000);
    await page.context().setOffline(false);

    await expect(page.locator('ol[aria-label="任务记录"]').getByText(ANSWER).first()).toBeVisible({
      timeout: 90_000,
    });
    const turnRows = await page.locator('ol[aria-label="任务记录"] li[data-turn]').count();
    expect(turnRows).toBe(1);

    // 续传是从游标接着读，不是把整个会话再拉一遍：服务端只发过一次这一回合。
    const timeline = await (await backend.api.get(`/api/agent/sessions/${session}?project_id=${project}`)).json();
    expect(timeline.turns.length).toBe(1);
    expect(timeline.turns[0].assistant_text).toBe(ANSWER);
    await expect(page.getByText(/事件流读取失败|需要登录/)).toHaveCount(0);
  });
});
