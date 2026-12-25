import { expect, test } from '@playwright/test';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';
import { chooseComposerCommand } from './composerCommands';
import { fillSidebarSearch } from './sidebar';

let project = '';

test.beforeEach(async ({ request }) => {
  // 临时 vault 里项目还没被认领时，`ProjectShell` 会挂出初始化弹窗挡住整个界面。
  // 全量跑时字母序靠前的 spec 会顺手认领它 —— 那是顺序依赖，单独跑这条就红。
  await ensureExistingStoryWorkspace(request);
  project = (await (await request.get('/api/config')).json()).story.projectId;
});

function stamp(info: import('@playwright/test').TestInfo) {
  return info.testId.replace(/[^A-Za-z0-9]/g, '').slice(-8);
}

test('章节任务按需显示当前目标，模型未配置时仍可打开文稿，390px 下不横向溢出', async ({ page, request }) => {
  const suffix = stamp(test.info());
  const title = `章节任务验收-${suffix}`;
  const content = '# 灯塔初见\n\n她推开了门。\n';
  const chapterResponse = await request.post(`/api/story/chapters?project_id=${project}`, {
    data: {
      note_path: `章节/${suffix}.md`,
      title,
      content,
      status: 'drafting',
      contract: { goals: [{ id: `goal-${suffix}`, text: '她发现灯塔仍在运转。' }] },
    },
  });
  expect(chapterResponse.status()).toBe(200);
  const chapter = await chapterResponse.json() as { id: string };
  const sessionTitle = `章节任务-${suffix}`;
  const sessionResponse = await request.post(`/api/agent/sessions?project_id=${project}`, {
    data: { chapter_id: chapter.id, title: sessionTitle },
  });
  expect(sessionResponse.status()).toBe(200);

  await page.setViewportSize({ width: 1600, height: 900 });
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await fillSidebarSearch(page, sessionTitle);
  const sessionRow = page.locator('#sidebar-task-list li').filter({ hasText: sessionTitle });
  await expect(sessionRow).toHaveCount(1);
  await sessionRow.getByTestId('sidebar-task-select').click();

  // 本章任务详情从 slash 菜单的目标组打开；＋只负责文档导入。
  await expect(page.getByRole('region', { name: '本章任务详情' })).toHaveCount(0);
  await chooseComposerCommand(page, '本章任务详情');
  const panel = page.getByRole('region', { name: '本章任务详情' });
  await expect(panel.getByRole('heading', { name: title })).toBeVisible();
  await expect(panel).toContainText('她发现灯塔仍在运转。');
  await expect(panel).toContainText('模型：未配置模型');
  await expect(panel.getByRole('button', { name: '打开章节文稿' })).toBeEnabled();
  await page.screenshot({ path: test.info().outputPath('chapter-task-panel-desktop.png'), fullPage: true });

  await panel.getByRole('button', { name: '打开章节文稿' }).click();
  const editor = page.getByRole('textbox', { name: '文档正文' });
  await expect(editor).toBeVisible();
  await expect(editor).toHaveText(/# 灯塔初见[\s\S]*她推开了门。/);
  await expect(editor).toBeEnabled();
  await page.getByRole('button', { name: '收起文稿工作区' }).click();

  await page.setViewportSize({ width: 390, height: 844 });
  // 从全屏文稿返回会重新挂载 AgentWorkspace/Composer（本地 chapterOpen 复位），重新打开面板验证 390px 布局与键盘焦点。
  await chooseComposerCommand(page, '本章任务详情');
  await expect(panel).toBeVisible();
  const dimensions = await page.evaluate(() => ({
    viewport: window.innerWidth,
    document: document.documentElement.scrollWidth,
    panel: document.querySelector('[data-testid="chapter-task-panel"]')?.getBoundingClientRect().width ?? 0,
  }));
  expect(dimensions.document).toBeLessThanOrEqual(dimensions.viewport);
  expect(dimensions.panel).toBeLessThanOrEqual(dimensions.viewport);

  // 键盘够得着面板里的第一个控件：等章节清单就绪后再从面板自己开始 Tab，不写死步数。
  const chapterSelect = page.getByRole('combobox', { name: '选择章节' });
  await expect(chapterSelect).toBeEnabled();
  await panel.focus();
  let reached = false;
  for (let step = 0; step < 4 && !reached; step += 1) {
    await page.keyboard.press('Tab');
    reached = await chapterSelect.evaluate((node) => node === document.activeElement);
  }
  expect(reached, '本章任务面板里按 Tab 走不到「选择章节」').toBe(true);
  await page.screenshot({ path: test.info().outputPath('chapter-task-panel-390px.png'), fullPage: true });
});
