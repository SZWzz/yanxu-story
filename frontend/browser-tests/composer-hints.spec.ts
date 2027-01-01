import { expect, test } from '@playwright/test';
import { chooseWorkflow } from './composerCommands';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';
import { fillSidebarSearch } from './sidebar';

test.beforeAll(async ({ request }) => {
  await ensureExistingStoryWorkspace(request);
});

test('多章剧情待审时，新出现的错误和输入框都可见', async ({ page, request }, info) => {
  const project = (await (await request.get('/api/config')).json()).story.projectId;
  const title = '剧情提示排版';
  const session = await (await request.post(`/api/agent/sessions?project_id=${project}`, { data: { title } })).json();
  await page.route(`**/plot-graphs/session/${session.id}?*`, route => route.fulfill({ json: {
    items: Array.from({ length: 10 }, (_, i) => ({
      project_id: project, session_id: session.id, chapter_id: 'c' + i, id: 'g' + i,
      title: `第${i + 1}章 旧城来信`, revision: 3, status: 'review',
    })),
  } }));
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await fillSidebarSearch(page, title);
  await page.locator('#sidebar-task-list li').filter({ hasText: title }).getByTestId('sidebar-task-select').click();
  const hints = page.getByRole('group', { name: '对话提示' });
  const cards = hints.getByTestId('plot-review-card');
  await expect(cards.first()).toBeVisible();
  await expect(cards.last()).toBeHidden();
  await page.setViewportSize({ width: 390, height: 640 });
  await page.getByTestId('composer-document-import').setInputFiles([
    { name: '旧信.md', mimeType: 'text/markdown', buffer: Buffer.from('旧信') },
    { name: '工具.zip', mimeType: 'application/zip', buffer: Buffer.alloc(0) },
  ]);
  await expect(hints.getByRole('alert')).toBeInViewport({ ratio: 1, timeout: 2000 });
  await expect(page.getByRole('textbox', { name: '创作要求' })).toBeInViewport();
  await page.screenshot({ path: info.outputPath('composer-hints-plot.png'), animations: 'disabled' });
  await hints.getByText('其他剧情图（9）').click();
  await expect(cards).toHaveCount(10);
  await expect(cards.last()).toBeVisible();
  await expect(page.getByRole('textbox', { name: '创作要求' })).toBeInViewport();
});

for (const [width, theme] of [[1440, 'light'], [390, 'dark']] as const) {
  test.describe(`${width}px ${theme}`, () => {
    test.use({ viewport: { width, height: 844 }, hasTouch: width === 390, reducedMotion: 'reduce' });

    test('写作模式与导入错误共用提示区，关闭按钮对齐，逐项关闭后保留输入', async ({ page }, info) => {
      await page.addInitScript(value => localStorage.setItem('storyide.theme.v1', value), theme);
      await page.goto('/');
      await expect(page.getByRole('heading', { name: '可以从这里开始' })).toBeAttached();
      await chooseWorkflow(page, '审校并修订章节');
      const input = page.getByRole('textbox', { name: '创作要求' });
      const draft = '核对旧信出现的时间，先列出矛盾之处。';
      await input.fill(draft);
      await page.getByTestId('composer-document-import').setInputFiles([
        { name: '旧信.md', mimeType: 'text/markdown', buffer: Buffer.from('旧信') },
        { name: '工具.zip', mimeType: 'application/zip', buffer: Buffer.alloc(0) },
      ]);

      const hints = page.getByRole('group', { name: '对话提示' });
      await expect(hints.getByTestId('workflow-hint')).toBeVisible();
      await expect(hints.getByRole('alert')).toContainText('技能包');
      const exit = hints.getByRole('button', { name: '退出当前写作模式' });
      const dismiss = hints.getByRole('button', { name: '关闭导入错误' });
      await expect(input).toBeInViewport();
      expect(await hints.evaluate(el => el.scrollWidth <= el.clientWidth && document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      const center = (el: HTMLElement | SVGElement) => {
        const rect = el.getBoundingClientRect();
        return rect.x + rect.width / 2;
      };
      expect(Math.abs(await exit.evaluate(center) - await dismiss.evaluate(center))).toBeLessThanOrEqual(1);
      await page.screenshot({ path: info.outputPath(`composer-hints-${width}.png`), animations: 'disabled' });

      await dismiss.click();
      await expect(hints.getByRole('alert')).toHaveCount(0);
      await exit.press('Enter');
      await expect(hints).toBeHidden();
      await expect(input).toHaveValue(draft);
    });
  });
}
