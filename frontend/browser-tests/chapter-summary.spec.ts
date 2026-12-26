import { expect, test } from '@playwright/test';

import { ensureExistingStoryWorkspace } from './existing-story-workspace';

test('章节摘要可在写作面编辑保存并在刷新后保留，未配置模型时起草显式报错', async ({ page, request }) => {
  await ensureExistingStoryWorkspace(request);
  await page.setViewportSize({ width: 1280, height: 900 });
  const cfgResp = await request.get('/api/config');
  const config = await cfgResp.json();
  const projectId = String(config.story?.projectId || 'default');
  const stem = `summary-e2e-${Date.now()}`;
  const notePath = `${stem}.md`;
  const chapterResp = await request.post(`/api/story/chapters?project_id=${encodeURIComponent(projectId)}`, {
    data: {
      note_path: notePath,
      title: '摘要闭环验证章',
      content: '# 摘要闭环验证章\n\n雨夜旧站台，林砚拾到了半张发黄车票。',
      status: 'completed',
    },
  });
  expect(chapterResp.ok()).toBeTruthy();

  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await page.getByRole('button', { name: '文稿', exact: true }).click();
  await expect(page.getByText(stem).first()).toBeVisible();
  await page.getByText(stem).first().click();

  const summaryDrawer = page.getByTestId('chapter-summary-drawer');
  await expect(summaryDrawer).toBeVisible();
  await summaryDrawer.locator('summary').click();
  await expect(page.getByTestId('chapter-summary-missing-hint')).toBeVisible();

  const textarea = page.getByLabel('章节摘要内容');
  await textarea.fill('林砚在雨夜旧站台捡到半张车票，决定次日追查来源。');

  // 未配置模型时，AI 起草摘要必须显式报错且不覆盖已有输入。
  await page.getByRole('button', { name: /AI 起草摘要/ }).click();
  await expect(page.getByTestId('chapter-summary-card').getByRole('alert')).toBeVisible();
  await expect(textarea).toHaveValue('林砚在雨夜旧站台捡到半张车票，决定次日追查来源。');

  await page.getByRole('button', { name: '保存摘要' }).click();
  await expect(page.getByTestId('chapter-summary-card').getByRole('status')).toContainText('已保存章节摘要');

  await page.reload();
  await expect(page.getByText(stem).first()).toBeVisible();
  await page.getByText(stem).first().click();
  const contractDrawer = page.getByTestId('chapter-contract');
  await expect(contractDrawer).toBeVisible();
  await contractDrawer.locator('summary').click();
  await expect(page.getByLabel('章节摘要内容')).toHaveValue('林砚在雨夜旧站台捡到半张车票，决定次日追查来源。');
});
