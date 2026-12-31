import { expect, test } from '@playwright/test';
import { selectAndSwitchProject } from './project-switcher';

test('蓝图按 Figma 两栏分组，窄屏选择器切换保留作者稿，浅深色无横向溢出', async ({ page, request }, info) => {
  const project = `blueprint-layout-${info.testId.replace(/[^a-zA-Z0-9]/g, '').slice(-12).toLowerCase()}`;
  const projectName = '蓝图 Figma 布局验证';
  expect((await request.post('/api/story/projects', { data: { project_id: project, name: projectName } })).status()).toBe(200);
  const current = await (await request.get(`/api/story/blueprints/current?scope_key=book&project_id=${project}`)).json();
  const draftResponse = await request.post(`/api/story/blueprints/drafts?project_id=${project}`, { data: {
    scope_key: 'book', content: { ...current.content,
      premise: '一条走不出去的潮线，一条不许开灯的规矩。船上的人换过三代，规矩没换过。',
      themes: '守住规矩的人，最后要自己破一次规矩。',
      synopsis: '示例人物接手的第九年，灯灭了一夜。他必须在潮线闭合前把船带出去。',
      structure: '三卷六十章：行道、礁石、灯灭之后。每卷结尾落一次真实的断电。',
      style_requirements: '', author_notes: '第四十一章之后不再写灯的亮；盐帮的船第四十三章才靠上。',
      references: [], thread_plans: [], chapter_notes: [],
    },
    base_content_hash: current.content_hash, base_adopted_revision_id: current.adopted_revision_id,
    base_book_revision_id: current.target_ref.book_revision_id, operation_id: `layout-save-${info.testId}`,
  } });
  expect(draftResponse.status()).toBe(200);
  const draft = await draftResponse.json();
  const adopted = await request.post(`/api/story/blueprints/adopt?project_id=${project}`, { data: {
    draft_id: draft.draft_id, expected_draft_revision: draft.revision,
    expected_current_hash: current.content_hash, expected_adopted_revision_id: current.adopted_revision_id,
    operation_id: `layout-adopt-${info.testId}`,
  } });
  expect(adopted.status()).toBe(200);
  const title = '第41章 灯灭之后的甲板与一条很长很长的潮线';
  const created = await request.post(`/api/story/chapters?project_id=${project}`, { data: {
    title, note_path: `章节/蓝图布局-${info.testId.slice(-8)}.md`, content: '摸黑，点人，承认。', status: 'drafting',
  } });
  expect(created.status()).toBe(200);

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await page.getByRole('button', { name: '切换项目' }).click();
  await selectAndSwitchProject(page, projectName);
  await expect(page.getByTestId('workspace-status')).toContainText(project);
  await page.getByRole('button', { name: '蓝图', exact: true }).first().click();
  const workspace = page.getByTestId('blueprint-workspace');
  const directory = workspace.getByRole('region', { name: '章节目录' });
  const card = page.getByTestId('blueprint-content-card');
  await expect(workspace.getByLabel('大纲原文')).toHaveValue('三卷六十章：行道、礁石、灯灭之后。每卷结尾落一次真实的断电。');
  await expect(workspace.getByText(/\d+ \/ 6 已填写/)).toHaveCount(0);
  const navRect = (await directory.boundingBox())!;
  const cardRect = (await card.boundingBox())!;
  expect(navRect.width).toBe(280);
  expect(cardRect.x - navRect.x - navRect.width).toBe(16);
  const more = workspace.getByRole('button', { name: '更多', exact: true });
  await more.click();
  await workspace.getByRole('button', { name: '返回阅读' }).click();
  const field = workspace.getByRole('region', { name: '立意' }).locator('dl > div').first();
  expect(await field.evaluate((node) => ({
    background: getComputedStyle(node).backgroundColor,
    borderBottom: getComputedStyle(node).borderBottomWidth,
    paddingLeft: getComputedStyle(node).paddingLeft,
    radius: getComputedStyle(node).borderRadius,
  }))).toEqual({ background: 'rgba(0, 0, 0, 0)', borderBottom: '1px', paddingLeft: '0px', radius: '0px' });
  await expect(page.getByRole('button', { name: '保存草稿' })).not.toBeVisible();
  await workspace.getByRole('button', { name: '继续写', exact: true }).click();
  await expect(workspace.getByRole('region', { name: '蓝图 AI 动作' })).toBeVisible();
  await page.screenshot({ path: info.outputPath('blueprint-desktop-light.png') });
  const search = directory.getByRole('searchbox', { name: '搜索章节' });
  await search.fill(title);
  await directory.getByRole('button', { name: title, exact: true }).click();
  await expect(page.getByRole('heading', { name: title, exact: true })).toBeVisible();
  await expect(workspace.getByRole('region', { name: '核心走向' })).toBeVisible();
  await page.screenshot({ path: info.outputPath('blueprint-chapter-desktop.png') });
  await directory.getByRole('button', { name: `${title}的更多操作` }).click();
  const chapterMenu = page.getByRole('menu', { name: `${title}的更多操作` });
  await chapterMenu.getByRole('menuitem', { name: '删除章节' }).click();
  const deleteDialog = page.getByRole('alertdialog');
  await expect(chapterMenu).not.toBeVisible();
  await expect(deleteDialog.getByRole('heading', { name: '删除章节？' })).toBeVisible();
  await expect(deleteDialog.getByRole('button', { name: '确认删除章节' })).toBeEnabled();
  await page.evaluate(async () => {
    await Promise.all(document.documentElement.getAnimations({ subtree: true }).map((animation) => animation.finished.catch(() => undefined)));
  });
  await page.screenshot({ path: info.outputPath('blueprint-delete-alertdialog.png') });
  await deleteDialog.getByRole('button', { name: '取消' }).click();
  await expect(deleteDialog).not.toBeVisible();
  await expect(directory.getByRole('button', { name: title, exact: true })).toBeVisible();

  await page.setViewportSize({ width: 390, height: 844 });
  const selector = workspace.getByRole('button', { name: '选择蓝图' });
  await expect(selector).toBeVisible();
  await expect(directory).not.toBeVisible();
  await selector.click();
  await page.getByRole('option', { name: '全书大纲', exact: true }).click();
  await page.getByRole('button', { name: '全书设定', exact: true }).click();
  const local = '在窄屏切章前保留的作者文字';
  await page.getByRole('textbox', { name: '创作前提' }).fill(local);
  await selector.click();
  await page.getByRole('option', { name: title, exact: true }).click();
  await expect(workspace.getByRole('region', { name: '核心走向' })).toBeVisible();
  await selector.click();
  await page.getByRole('option', { name: '全书大纲', exact: true }).click();
  await page.getByRole('button', { name: '全书设定', exact: true }).click();
  await expect(page.getByRole('textbox', { name: '创作前提' })).toHaveValue(local);
  await more.click();
  await workspace.getByRole('button', { name: '放弃这次修改' }).click();
  await workspace.getByRole('button', { name: '确认放弃' }).click();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  await page.screenshot({ path: info.outputPath('blueprint-mobile-light.png') });
  await page.evaluate(() => localStorage.setItem('storyide.theme.v1', 'dark'));
  await page.reload();
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await page.getByRole('button', { name: '切换项目' }).click();
  await selectAndSwitchProject(page, projectName);
  await expect(page.getByTestId('workspace-status')).toContainText(project);
  await page.getByRole('button', { name: '蓝图', exact: true }).first().click();
  await expect(workspace.getByLabel('大纲原文')).toHaveValue('三卷六十章：行道、礁石、灯灭之后。每卷结尾落一次真实的断电。');
  await expect(workspace.getByText(/\d+ \/ 6 已填写/)).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  await page.screenshot({ path: info.outputPath('blueprint-mobile-dark.png') });
  await page.setViewportSize({ width: 1440, height: 900 });
  await expect(directory).toBeVisible();
  await page.screenshot({ path: info.outputPath('blueprint-desktop-dark.png') });
});
