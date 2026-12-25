import { expect, test } from '@playwright/test';
import { selectAndSwitchProject } from './project-switcher';
import { expectAccessibleContrast, measureContrast } from './contrast';

for (const theme of ['light', 'dark'] as const) {
  for (const width of [1440, 390]) {
    test(`${theme} ${width}：空状态可以起步和清除筛选，导航反映可见工作面`, async ({ page, request }, info) => {
      const projectId = `polish-${theme}-${width}-${Date.now()}`;
      const name = `精修验证-${theme}-${width}`;
      expect((await request.post('/api/story/projects', {
        data: { project_id: projectId, name, description: 'isolated workspace polish test' },
      })).ok()).toBe(true);
      await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 });
      await page.emulateMedia({ reducedMotion: 'reduce' });
      await page.addInitScript((value) => localStorage.setItem('storyide.theme.v1', value), theme);
      await page.goto('/');
      await page.getByRole('button', { name: '切换项目', exact: true }).click();
      await selectAndSwitchProject(page, name);
      await expect(page.getByTestId('workspace-status')).toContainText(projectId);
      const writes: string[] = [];
      page.on('request', (event) => {
        if (event.method() !== 'GET' && /\/api\/story\/(entities|chapters)/u.test(event.url())) writes.push(event.url());
      });
      const nav = page.getByTestId('app-nav-rail');
      await nav.getByRole('button', { name: '故事资料', exact: true }).click();
      const empty = page.getByRole('region', { name: '资料库空状态' });
      await expect(empty.getByRole('heading', { name: '从一条故事资料开始' })).toBeVisible();
      expectAccessibleContrast(await measureContrast(empty.locator('p')), `${theme} 空资料说明`);
      await page.screenshot({ path: info.outputPath(`materials-empty-${theme}-${width}.png`) });
      await empty.getByRole('button', { name: '建立第一条资料' }).click();
      const create = page.getByTestId('story-entity-create');
      await expect(create.getByRole('textbox', { name: '名称', exact: true })).toBeVisible();
      await create.getByRole('button', { name: '取消', exact: true }).click();
      await expect(empty).toBeVisible();

      const search = page.getByRole('textbox', { name: '搜索设定', exact: true });
      await search.fill('未命中的人物');
      await expect(empty.getByRole('heading', { name: '没有找到匹配的资料' })).toBeVisible();
      await empty.getByRole('button', { name: '清除资料筛选' }).click();
      await expect(search).toHaveValue('');
      await expect(empty.getByRole('heading', { name: '从一条故事资料开始' })).toBeVisible();

      await nav.getByRole('button', { name: '文稿', exact: true }).click();
      const dock = page.getByRole('region', { name: '文稿工作区' });
      // 左侧导航「文稿」打开原本文稿工作区，不是右侧顶部按钮的「开始」页。
      await expect(dock.getByTestId('document-start-guide')).toHaveCount(0);
      await expect(dock.getByRole('tab', { name: '开始' })).toHaveCount(0);
      await expect(dock.getByRole('heading', { name: '文稿', exact: true })).toHaveCount(0);
      await expect(dock.getByTestId('manuscript-paper')).toBeVisible();
      if (width === 390) {
        const browse = dock.getByRole('button', { name: '浏览文稿目录' });
        if (await browse.isVisible()) await browse.click();
      }
      await expect(dock.getByTestId('dock-tree')).toBeVisible();
      await expect(dock.getByRole('heading', { name: '从一份文稿开始' })).toBeVisible();
      await page.screenshot({ path: info.outputPath(`documents-empty-${theme}-${width}.png`) });

      await nav.getByRole('button', { name: '交付', exact: true }).click();
      await expect(page.getByTestId('delivery-panel')).toBeVisible();
      await nav.getByRole('button', { name: '设置', exact: true }).click();
      await expect(page.getByTestId('settings-page')).toBeVisible();
      await expect(nav.getByRole('button', { name: '设置', exact: true })).toHaveAttribute('aria-pressed', 'true');
      await expect(nav.getByRole('button', { name: '交付', exact: true })).toHaveAttribute('aria-pressed', 'false');
      expect(writes).toEqual([]);
    });
  }
}
