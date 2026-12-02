import { expect, test } from '@playwright/test';
import { selectAndSwitchProject } from './project-switcher';

for (const theme of ['light', 'dark'] as const) {
  for (const width of [1440, 390]) {
    test(`${theme} ${width}：连接设置按需分组、保留草稿，长资料名完整可读`, async ({ page, request }, info) => {
      const projectId = `detail-polish-${theme}-${width}-${Date.now()}`;
      const projectName = `详情精修-${theme}-${width}`;
      expect((await request.post('/api/story/projects', {
        data: { project_id: projectId, name: projectName },
      })).ok()).toBe(true);
      const name = '北境档案馆第七任守卷人兼远航船队历史见证者ArchiveKeeperOfTheNorthernExpedition';
      expect((await request.post(`/api/story/entities?project_id=${projectId}`, {
        data: { kind: 'character', name, summary: '保存北境迁徙记录的守卷人，正在核对远航船队留下的旧日手稿。' },
      })).ok()).toBe(true);
      await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 });
      await page.emulateMedia({ reducedMotion: 'reduce' });
      await page.addInitScript((value) => localStorage.setItem('storyide.theme.v1', value), theme);
      // Optional integrations use explicit empty fixtures; no author configuration is read or saved.
      const reads = { search: 0, tools: 0 };
      const writes: string[] = [];
      page.on('request', (event) => {
        if (event.method() !== 'GET' && /\/api\/(story\/(model-settings|web-search-settings)(?:\?|$)|mcp\/|projects\/.*\/mcp-bindings)/u.test(event.url())) writes.push(event.url());
      });
      await page.route('**/api/story/web-search-settings', async (route) => {
        reads.search += 1;
        await route.fulfill({ json: {
          provider: 'searxng', searxng_base_url: '', api_keys: {
            tavily: { saved: false, environment: false }, exa: { saved: false, environment: false }, brave: { saved: false, environment: false },
          },
        } });
      });
      await page.route('**/api/mcp/servers', async (route) => {
        reads.tools += 1;
        await route.fulfill({ json: { store_revision: 0, servers: [] } });
      });
      await page.route('**/mcp-bindings', (route) => route.fulfill({ json: { project_id: projectId, servers: [] } }));
      await page.route('**/api/story/model-settings/models?*', (route) => route.fulfill({ status: 503, json: { detail: '本轮未读取远程模型目录' } }));
      await page.goto('/');
      await page.getByRole('button', { name: '切换项目', exact: true }).click();
      await selectAndSwitchProject(page, projectName);
      await expect(page.getByTestId('workspace-status')).toContainText(projectId);
      async function openNavigation(name: string) {
        const expand = page.getByRole('button', { name: '展开任务侧栏' });
        if (width === 390 && await expand.isVisible()) await expand.click();
        await page.locator('aside[aria-label="项目与创作任务"]').getByRole('button', { name, exact: true }).click();
      }
      await openNavigation('设置');
      if (width === 390) await expect(page.getByRole('button', { name: '关闭任务侧栏' })).toHaveCount(0);
      const settings = page.getByTestId('settings-panel');
      const tabs = settings.getByRole('tablist', { name: '连接设置分类' });
      await expect(tabs).toBeVisible();
      expect(reads).toEqual({ search: 0, tools: 0 });
      await expect(settings.getByRole('button', { name: '关闭', exact: true })).toHaveCount(0);
      const model = settings.getByRole('textbox', { name: '模型', exact: true });
      await model.fill('draft-model-not-saved');
      await page.screenshot({ path: info.outputPath(`settings-model-${theme}-${width}.png`) });
      const modelTab = tabs.getByRole('tab', { name: '模型连接' });
      await modelTab.focus();
      await modelTab.press('ArrowRight');
      const searchTab = tabs.getByRole('tab', { name: '网页搜索' });
      await expect(searchTab).toBeFocused();
      await expect(settings.getByRole('tabpanel', { name: '网页搜索' })).toBeVisible();
      await expect.poll(() => reads.search).toBe(1);
      await expect(model).toBeHidden();
      const searchAddress = settings.getByRole('textbox', { name: 'SearXNG 地址', exact: true });
      await searchAddress.fill('https://search.example.test');
      const panelId = await searchTab.getAttribute('aria-controls');
      await expect(page.locator(`[id="${panelId}"]`)).toHaveAttribute('aria-labelledby', (await searchTab.getAttribute('id'))!);
      await page.screenshot({ path: info.outputPath(`settings-search-${theme}-${width}.png`) });
      await searchTab.press('ArrowRight');
      await expect(settings.getByRole('region', { name: '外部工具（MCP）' })).toBeVisible();
      await expect.poll(() => reads.tools).toBe(1);
      await page.screenshot({ path: info.outputPath(`settings-tools-${theme}-${width}.png`) });
      await settings.getByRole('button', { name: '添加服务', exact: true }).click();
      await settings.getByRole('textbox', { name: '显示名', exact: true }).fill('尚未保存的外部服务');
      await tabs.getByRole('tab', { name: '外部工具' }).press('Home');
      await expect(model).toHaveValue('draft-model-not-saved');
      await searchTab.click();
      await expect(searchAddress).toHaveValue('https://search.example.test');
      expect(reads.search).toBe(1);
      await tabs.getByRole('tab', { name: '外部工具' }).click();
      await expect(settings.getByRole('textbox', { name: '显示名', exact: true })).toHaveValue('尚未保存的外部服务');
      expect(reads.tools).toBe(1);
      if (width === 390) expect((await modelTab.boundingBox())!.height).toBeGreaterThanOrEqual(40);
      expect(writes).toEqual([]);

      await openNavigation('故事资料');
      await page.getByRole('treeitem', { name, exact: true }).click();
      const detail = page.getByTestId('story-entity-detail');
      const heading = detail.getByRole('heading', { name, exact: true });
      await expect(heading).toBeVisible();
      const geometry = await heading.evaluate((element) => {
        const style = getComputedStyle(element);
        const rect = element.getBoundingClientRect();
        return { whiteSpace: style.whiteSpace, textOverflow: style.textOverflow, scroll: element.scrollWidth, width: element.clientWidth, right: rect.right };
      });
      expect(geometry.whiteSpace).toBe('normal');
      expect(geometry.textOverflow).not.toBe('ellipsis');
      expect(geometry.scroll).toBeLessThanOrEqual(geometry.width + 1);
      expect(geometry.right).toBeLessThanOrEqual(width);
      const title = (await heading.boundingBox())!;
      const edit = (await detail.getByRole('button', { name: '编辑资料', exact: true }).boundingBox())!;
      expect(title.x + title.width <= edit.x || title.y + title.height <= edit.y || edit.y + edit.height <= title.y).toBe(true);
      await page.screenshot({ path: info.outputPath(`detail-long-name-${theme}-${width}.png`) });
    });
  }
}
