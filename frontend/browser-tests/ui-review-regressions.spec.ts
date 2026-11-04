import { expect, test, type APIRequestContext } from '@playwright/test';
import { mkdirSync } from 'node:fs';
import { join } from 'node:path';

const EVIDENCE = join(process.cwd(), '..', 'docs', 'implementation', 'evidence', 'hup', 'visual');

/**
 * HUP-12/13：2026-11-01 全面 UI 评审的十项问题回归（真后端 + 真构建产物）。
 *
 * 每一条都断言**内部控件的矩形**在可见容器里，而不是只看 document.scrollWidth ——
 * 首页那次的教训正是"根页面 390 看着没横溢，输入框右沿已经在 676"。
 */

let project = '';
let stamp = '';

test.beforeEach(async ({ request }, testInfo) => {
  project = (await (await request.get('/api/config')).json()).story.projectId;
  stamp = testInfo.title.replace(/[^\p{L}\p{N}]+/gu, '').slice(0, 6);
  mkdirSync(EVIDENCE, { recursive: true });
});

async function importDocs(request: APIRequestContext, items: { path: string; content: string }[]) {
  const response = await request.post(`/api/documents/import?project_id=${project}`, {
    data: { batch_id: `ui-${Date.now()}`, items },
  });
  expect(response.status(), await response.text()).toBe(200);
}

async function inside(container: { x: number; width: number }, box: { x: number; width: number }, label: string) {
  expect(box.x, `${label} 左沿越界`).toBeGreaterThanOrEqual(container.x - 1);
  expect(box.x + box.width, `${label} 右沿越界`).toBeLessThanOrEqual(container.x + container.width + 1);
}

test.describe('390px 首页（UI-02）', () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test('输入、发送与模型入口都在容器内，热力图只在自己区域横滚', async ({ page }) => {
    await page.goto('/');
    await expect(page.getByTestId('workspace-status')).toBeVisible();

    // 390 视口本身就是容器：内部控件不得越过它（根节点 scrollWidth 会漏掉隐式 grid 列）。
    const rootBox = { x: 0, width: 390 };

    const composer = page.getByRole('textbox', { name: '创作要求' });
    await expect(composer).toBeVisible();
    await inside(rootBox!, (await composer.boundingBox())!, '输入框');

    const send = page.getByRole('button', { name: '发送', exact: true });
    await expect(send).toBeVisible();
    await inside(rootBox!, (await send.boundingBox())!, '发送按钮');

    const model = page.getByRole('button', { name: /模型|设置模型/ }).first();
    if (await model.isVisible().catch(() => false)) {
      await inside(rootBox!, (await model.boundingBox())!, '模型入口');
    }

    await page.screenshot({ path: join(EVIDENCE, 'home-390-light.png') });

    // 活动热力图：整页不能横溢；它自己的滚动区可以。
    const scroll = await page.evaluate(() => {
      const section = document.querySelector('[aria-label="写作活动"]') as HTMLElement | null;
      const scroller = section?.querySelector('.overflow-x-auto') as HTMLElement | null;
      return {
        body: document.documentElement.scrollWidth - document.documentElement.clientWidth,
        scroller: scroller ? scroller.scrollWidth - scroller.clientWidth : 0,
      };
    });
    expect(scroll.body).toBeLessThanOrEqual(1);
  });
});

test.describe('窄屏外观设置（UI-07）', () => {
  test.use({ viewport: { width: 390, height: 900 } });

  test('主题三项与文稿位置都可点，刷新后保持', async ({ page }) => {
    await page.goto('/');
    await page.getByRole('button', { name: '设置', exact: true }).click();
    // 窄容器把分组导航换成了下拉选择（设置页自己的容器查询），两种形态都要能到外观。
    const nav = page.getByRole('navigation', { name: '设置分组' });
    if (await nav.isVisible().catch(() => false)) {
      await nav.getByRole('button', { name: '外观', exact: true }).click();
    } else {
      await page.getByRole('button', { name: /设置分组/ }).click();
      await page.getByRole('option', { name: '外观', exact: true }).click();
    }

    const themeRow = page.getByTestId('theme-row');
    await expect(themeRow).toBeVisible();
    const rowBox = await themeRow.boundingBox();
    for (const label of ['浅色', '深色', '跟随系统']) {
      const option = themeRow.getByRole('tab', { name: label });
      await expect(option, `${label} 选项不可见`).toBeVisible();
      await inside(rowBox!, (await option.boundingBox())!, `${label} 选项`);
    }
    await themeRow.getByRole('tab', { name: '深色' }).click();
    await page.screenshot({ path: join(EVIDENCE, 'settings-390-dark.png') });
    await expect(page.locator('html')).toHaveAttribute('data-theme', /dark/);

    const dockRow = page.getByTestId('dock-side-row');
    await expect(dockRow).toBeVisible();
    await expect(dockRow).not.toContainText('state/layout.ts');
    const dockBox = await dockRow.boundingBox();
    await inside(
      dockBox!,
      (await dockRow.getByRole('tab', { name: '写作区在左' }).boundingBox())!,
      '写作区在左',
    );
  });
});

test.describe('全屏文稿打开设置（UI-03）', () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test('设置成为可见主面，返回后文稿草稿还在', async ({ page, request }) => {
    await importDocs(request, [
      { path: '设置切面.md', content: `# 设置切面\n\n${stamp} 的草稿。` },
    ]);
    await page.goto('/');
    await page.getByRole('button', { name: '打开文稿' }).click();
    const dock = page.getByRole('region', { name: '文稿工作区' });
    await expect(dock).toBeVisible();
    await page.getByRole('button', { name: '放大', exact: true }).click();
    await page.getByRole('treeitem', { name: /设置切面/ }).click();
    const editor = dock.locator('.cm-content').first();
    await expect(editor).toBeVisible();
    await editor.click();
    await page.keyboard.type('未保存的设置前草稿');

    await page.getByRole('button', { name: '设置', exact: true }).click();
    const settings = page.getByTestId('settings-page');
    await expect(settings).toBeVisible();
    const box = await settings.boundingBox();
    expect(box!.width, '设置区被文稿挤成一条缝').toBeGreaterThan(320);
    // 容器够宽时是侧边分组导航，窄时是同一个分组的可操作下拉 —— 两者都算可达。
    await expect(
      settings
        .getByRole('navigation', { name: '设置分组' })
        .or(settings.getByRole('button', { name: /设置分组/ })),
    ).toBeVisible();

    // 返回后文稿与草稿仍在。
    await page.getByRole('button', { name: '返回工作区', exact: true }).click();
    await expect(dock).toBeVisible();
    await expect(dock.locator('.cm-content').first()).toContainText('未保存的设置前草稿');
  });
});

test.describe('窄屏文稿（UI-05 + UI-06 冷启动样式）', () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test('正文优先，文件树按需覆盖，保存/预览按钮不是裸文字', async ({ page, request }) => {
    await importDocs(request, [
      { path: '窄屏正文.md', content: `# 窄屏正文\n\n${'这是一段用来检查正文宽度的长中文。'.repeat(20)}` },
    ]);
    await page.goto('/');
    await page.getByRole('button', { name: '打开文稿' }).click();
    const dock = page.getByRole('region', { name: '文稿工作区' });
    await expect(dock).toBeVisible();

    // 冷启动直达：HeroUI 按钮样式必须随公共入口加载，而不是靠先访问资料模块。
    const save = dock.getByRole('button', { name: /保存/ }).first();
    if (await save.isVisible().catch(() => false)) {
      const box = await save.boundingBox();
      expect(box!.height, '冷启动的保存按钮仍是 24px 裸文字').toBeGreaterThanOrEqual(26);
    }

    // 文件树默认不并排挤占正文。
    await expect(dock.getByTestId('dock-tree')).toHaveCount(0);
    const treeToggle = dock.getByRole('button', { name: '展开草稿树' });
    await treeToggle.click();
    await expect(dock.getByTestId('dock-tree')).toBeVisible();
    await dock.getByRole('treeitem', { name: /窄屏正文/ }).click();
    // 选中文档后自动收起，正文拿回宽度。
    await expect(dock.getByTestId('dock-tree')).toHaveCount(0);
    const editor = dock.locator('.cm-content').first();
    await expect(editor).toBeVisible();
    const box = (await editor.boundingBox())!;
    expect(box.width, `正文只有 ${box.width}px`).toBeGreaterThan(200);
  });
});

test.describe('模型不可用的就近恢复（UI-08）', () => {
  test.use({ viewport: { width: 1600, height: 900 } });

  test('失败卡提供「配置模型」，不伪造成功', async ({ page, request }) => {
    const created = await request.post(`/api/agent/sessions?project_id=${project}`, {
      data: { title: `模型恢复${stamp}` },
    });
    expect(created.status()).toBe(200);
    const title = (await created.json()).title as string;

    await page.goto('/');
    await page.getByRole('button', { name: '搜索对话' }).click();
    await page.getByRole('searchbox', { name: '搜索对话' }).fill(title);
    const row = page.locator('#sidebar-task-list li').filter({ hasText: title });
    await expect(row).toHaveCount(1);
    await row.getByTestId('sidebar-task-select').click();

    await page.getByRole('textbox', { name: '创作要求' }).fill('随便写一句');
    await page.getByRole('button', { name: '发送', exact: true }).click();

    const failed = page.locator('[data-outcome="failed"]').last();
    await expect(failed).toBeVisible({ timeout: 60_000 });
    await expect(failed).toContainText(/模型服务.*不可用|没有配置可用/);
    await expect(failed.getByText('provider_unavailable', { exact: true })).toBeHidden();
    await failed.getByText('错误诊断', { exact: true }).click();
    await expect(failed.getByText('provider_unavailable', { exact: true })).toBeVisible();
    await expect(page.getByRole('button', { name: '配置模型' }).first()).toBeVisible();
    await page.screenshot({ path: join(EVIDENCE, 'provider-error-1600.png') });
    // 失败不等于回答：回合不得是 succeeded。
    await expect(page.locator('[data-turn]').last()).not.toHaveAttribute('data-outcome', 'succeeded');
  });
});

test.describe('事实登记（UI-04）', () => {
  test('宽窄屏都能填完并提交，字段在容器内', async ({ page, request }) => {
    const created = await request.post(`/api/story/entities?project_id=${project}`, {
      data: { kind: 'character', name: `事实主体${stamp}`, summary: '' },
    });
    expect(created.status(), await created.text()).toBe(200);

    await page.goto('/');
    await page.getByRole('button', { name: '故事资料' }).click();
    const panel = page.getByTestId('story-panel');
    await expect(panel).toBeVisible();
    await panel.getByRole('button', { name: '切换资料面' }).click();
    await panel.getByRole('menuitem', { name: '事实', exact: true }).click();

    for (const width of [1440, 390] as const) {
      await page.setViewportSize({ width, height: 900 });
      const form = panel.locator('[data-testid="story-fact-list"]').locator('xpath=following-sibling::div[1]');
      const subject = panel.getByRole('button', { name: '事实主体' });
      const predicate = panel.getByRole('textbox', { name: '事实谓语' });
      const object = panel.getByRole('textbox', { name: '事实对象' });
      const submit = panel.getByRole('button', { name: '登记事实' });
      await expect(submit).toBeVisible();
      const panelBox = (await panel.boundingBox())!;
      const containerBox = width === 390 ? { x: 0, width: 390 } : panelBox;
      for (const [label, locator] of [
        ['主体', subject],
        ['谓语', predicate],
        ['对象', object],
        ['登记按钮', submit],
      ] as const) {
        const box = (await locator.boundingBox())!;
        expect(box.x, `${width}px ${label} 左沿越界`).toBeGreaterThanOrEqual(containerBox.x - 1);
        expect(box.x + box.width, `${width}px ${label} 右沿越界`).toBeLessThanOrEqual(
          containerBox.x + containerBox.width + 1,
        );
      }
      void form;
    }

    // 真实提交一笔（390px 下）：结果出现在事实列表里。
    await panel.getByRole('button', { name: '事实主体' }).click();
    await page.getByRole('option', { name: `事实主体${stamp}` }).click();
    await panel.getByRole('textbox', { name: '事实谓语' }).fill('守着');
    await panel.getByRole('textbox', { name: '事实对象' }).fill('旧站台');
    await panel.getByRole('button', { name: '登记事实' }).click();
    await expect(panel.getByTestId('story-fact-list')).toContainText('守着');
  });
});

test.describe('粗指针触控目标（UI-09）', () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });

  test('侧栏常用入口的实际点击区不小于 44px', async ({ page }) => {
    await page.goto('/');
    await expect(page.getByTestId('workspace-status')).toBeVisible();
    const rail = page.getByRole('navigation', { name: '项目内容' }).first();
    const button = rail.getByRole('button', { name: '故事资料' });
    await expect(button).toBeVisible();
    const box = (await button.boundingBox())!;
    expect(box.height, `触控高度只有 ${box.height}px`).toBeGreaterThanOrEqual(43);
    expect(box.width, `触控宽度只有 ${box.width}px`).toBeGreaterThanOrEqual(43);
  });
});

