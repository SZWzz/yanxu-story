import { expect, test, type APIRequestContext, type Locator, type Page } from '@playwright/test';
import { expectAccessibleContrast, measureContrast } from './contrast';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';

/**
 * T20 §10.1：视觉与可访问性必须在真浏览器里量出来，不能靠"看起来没问题"。
 *
 * 四件事各自要一个可证伪的断言：
 * - 浅色/深色：切换要真的改变像素，正文与底色的对比度要按 WCAG 相对亮度算出来；
 * - 窄屏 + 长中文文件名：一行装不下的中文名不许把版面撑破，也不许多占一行；
 * - reduced-motion：所有可见元素的过渡时长归零，展开后的几何不许变；
 * - 键盘：方向键能走树，菜单项要能被焦点接到，关掉浮层后焦点要回到打开它的地方。
 */

let project = '';

test.beforeEach(async ({ request }) => {
  // 临时 vault 里项目未认领时，初始化弹窗会挡住所有点击；本规格单独跑也必须能起。
  await ensureExistingStoryWorkspace(request);
  project = (await (await request.get('/api/config')).json()).story.projectId;
});

async function openWorkspace(page: Page): Promise<Locator> {
  await page.goto('/');
  await page.getByTestId('app-nav-rail').getByRole('button', { name: '文稿', exact: true }).click();
  const tree = page.getByRole('tree', { name: '项目文件' });
  await expect(tree).toBeVisible();
  return tree;
}

async function importDocs(request: APIRequestContext, items: { path: string; content: string }[], batchId: string) {
  const response = await request.post(`/api/documents/import?project_id=${project}`, {
    data: { batch_id: batchId, items },
  });
  expect(response.status()).toBe(200);
  expect((await response.json()).imported).toBe(items.length);
}

test.describe('T20 §10.1 视觉与可访问性', () => {
  test('窄屏下故事资料用菜单换面，六个面都不撑破版面', async ({ page }) => {
    for (const width of [1600, 700] as const) {
      await page.setViewportSize({ width, height: 900 });
      await page.goto('/');
      await page.getByRole('button', { name: '故事资料' }).click();
      const panel = page.getByTestId('story-panel');
      // 设计 204 的页头只有「故事资料」这一行：没有标签条。
      await expect(panel.getByRole('tablist')).toHaveCount(0);

      for (const face of ['资料库', '故事线', '事实'] as const) {
        await page.getByRole('button', { name: '切换资料面' }).click();
        const menu = page.getByRole('menu', { name: '资料面' });
        const item = menu.getByRole('menuitem', { name: face, exact: true });
        await expect(item).toBeVisible();
        // 菜单项是"一行一个"：被挤成两行（高度涨上去）就算竖排。
        const itemBox = await item.boundingBox();
        expect(itemBox, `「${face}」菜单项没有几何尺寸`).not.toBeNull();
        expect(itemBox!.height, `${width}px 下「${face}」菜单项高 ${itemBox!.height}px，不止一行`).toBeLessThanOrEqual(34);
        await item.click();
        const overflow = await panel.evaluate((node) => node.scrollWidth - node.clientWidth);
        expect(overflow, `${width}px 下「${face}」面横向溢出`).toBeLessThanOrEqual(1);
      }

      // 回到资料面：标题旁不显示类别/条数，统计仍留在列表分组与分页。
      await page.getByRole('button', { name: '切换资料面' }).click();
      await page.getByRole('menu', { name: '资料面' }).getByRole('menuitem', { name: '资料库' }).click();
      await expect(panel.getByRole('heading', { name: '故事资料', exact: true })).toBeVisible();
      await expect(page.getByTestId('story-entity-tally')).toHaveCount(0);
    }
  });

  test('桌面与窄屏下输入卡片的控件和 slash 菜单都看得见', async ({ page }) => {
    for (const width of [1600, 700] as const) {
      await page.setViewportSize({ width, height: 900 });
      await page.goto('/');
      const prompt = page.getByRole('textbox', { name: '创作要求' });
      await expect(prompt).toBeVisible();
      const authorization = page.getByLabel('授权模式');
      await expect(authorization, `${width}px 下找不到授权模式`).toBeVisible();
      const authorizationBox = await authorization.boundingBox();
      expect(authorizationBox, '授权模式没有几何尺寸').not.toBeNull();
      expect(authorizationBox!.height, '授权模式控件应占单行').toBeLessThanOrEqual(34);
      expect(authorizationBox!.height, '授权模式点击区域不足 24px').toBeGreaterThanOrEqual(24);
      // 入口在 0.6.0 收进了输入卡片的加号（「添加附件」），点击仍打开导入选择器；
      // 断言的是这条真实行为，不是旧按钮名。
      const upload = page.getByRole('button', { name: '添加附件' });
      await expect(upload).toBeVisible();
      await expect(page.getByTestId('composer-document-import')).toHaveCount(1);

      await prompt.fill('/');
      const commands = page.getByRole('listbox', { name: '命令建议' });
      await expect(commands, `${width}px 下找不到 slash 命令菜单`).toBeVisible();
      await expect(page.getByRole('option', { name: /普通回答/ })).toBeVisible();
      const menuBox = await commands.boundingBox();
      expect(menuBox, '命令菜单没有几何尺寸').not.toBeNull();
      expect(menuBox!.x, `${width}px 下命令菜单溢出左边`).toBeGreaterThanOrEqual(0);
      expect(menuBox!.x + menuBox!.width, `${width}px 下命令菜单溢出右边`).toBeLessThanOrEqual(width);
      await prompt.press('Escape');

      const checked = ['slash 命令菜单', '授权模式', '添加附件'];
      if (width === 1600) {
        // 归档筛选默认收在「筛选对话状态」按钮后面，展开后再量控件可见性与行高。
        await page.getByRole('button', { name: '筛选对话状态' }).click();
        const name = '任务归档筛选';
        const control = page.getByRole('combobox', { name });
        await expect(control, `${width}px 下找不到「${name}」控件`).toBeVisible();
        const box = await control.boundingBox();
        expect(box, `「${name}」控件没有几何尺寸`).not.toBeNull();
        expect(box!.height, `${width}px 下「${name}」高 ${box!.height}px，不止一行`).toBeLessThanOrEqual(34);
        expect(box!.height, `${width}px 下「${name}」点击区域不足 24px`).toBeGreaterThanOrEqual(24);
        checked.push(name);
      }
      // 700px 那一档轨道已经折成 36px 的图标条（Figma 201/202），搜索与归档筛选
      // 不在这一档提供 —— 折叠轨道有没有可竖排的文案由 layout.spec.ts 量。
      expect(checked).toEqual(
        width === 1600 ? ['slash 命令菜单', '授权模式', '添加附件', '任务归档筛选'] : [
          'slash 命令菜单', '授权模式', '添加附件',
        ],
      );
    }
  });

test('浅色与深色都达到正文对比度，且切换真的换了像素', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 });
  await importDocs(
    page.request,
    [{ path: '对比度样张.md', content: '# 对比度样张\n\n正文若干。\n' }],
    'a11y-contrast',
  );
  await openWorkspace(page);

  const measured: Record<string, { ratio: number; background: string }> = {};
  for (const theme of ['浅色', '深色'] as const) {
    await page.evaluate((value) => localStorage.setItem('storyide.theme.v1', value), theme === '深色' ? 'dark' : 'light');
    await page.reload();
    const tree = await openWorkspace(page);
    const label = tree.getByRole('treeitem', { name: /对比度样张/ }).locator('span[title]').first();
    await expect(label).toBeVisible();
    // 算法与门槛都在 `contrast.ts` 里（F07 起多处共用），这一格只负责挑样张与字号判断据。
    const sample = await measureContrast(label);
    // 4.5:1 是正文尺寸的门槛；样张要是被量成大字（≥18.66px），这把尺子就得换 3:1。
    expect(parseFloat(sample.fontSize), `样张字号 ${sample.fontSize} 不是正文尺寸`).toBeLessThan(18);
    expectAccessibleContrast(sample, `${theme}主题下树标签正文`);
    measured[theme] = { ratio: sample.ratio, background: sample.background };
  }

  // 主题没生效时两处背景会一样：那样这一条要先失败，免得对比度数字是同一张脸读了两遍。
  expect(measured['深色'].background).not.toBe(measured['浅色'].background);
  console.log(`[a11y-theme] ${JSON.stringify(measured)}`);
});

test('窄屏 700 + 三十字中文文件名：不许撑破版面，也不许多占一行', async ({ page }) => {
  await page.setViewportSize({ width: 700, height: 900 });
  const longName = '第十二章·夜色压下来时灯塔还在转，主角在原地停了三秒，又想起那句没有说完的话';
  await importDocs(
    page.request,
    [
      { path: `${longName}/正文.md`, content: '# 正文\n\n很长名字的样章。\n' },
      { path: '普通章节.md', content: '# 普通\n\n对照行。\n' },
    ],
    'a11y-longname',
  );
  const tree = await openWorkspace(page);
  const folder = tree.getByRole('treeitem', { name: longName.slice(0, 8) });
  await expect(folder).toBeVisible();

  const geometry = await folder.evaluate((row) => {
    const label = row.querySelector('span[title]') ?? row.querySelector('span');
    const list = row.closest('[role="tree"]') as HTMLElement;
    return {
      labelHeight: Math.round((label as HTMLElement).getBoundingClientRect().height),
      wrapped: (label as HTMLElement).scrollHeight > (label as HTMLElement).clientHeight + 1,
      clipped: (label as HTMLElement).scrollWidth > (label as HTMLElement).clientWidth + 1,
      title: label?.getAttribute('title') ?? '',
      listOverflowX: list.scrollWidth - list.clientWidth,
      documentOverflowX: document.documentElement.scrollWidth - document.documentElement.clientWidth,
      treeWidth: Math.round(list.getBoundingClientRect().width),
    };
  });
  // 编辑区还剩多宽：树的容器不在 role=region 里，所以两个盒子各自量。
  const dockBox = await page.getByRole('region', { name: '文稿工作区' }).boundingBox();
  const editorWidth = Math.round((dockBox?.width ?? 0) - geometry.treeWidth);
  console.log(
    `[a11y-longname] ${JSON.stringify({ chars: [...longName].length, editorWidth, ...geometry })}`,
  );

  expect(geometry.labelHeight, `长中文名把行撑成了 ${geometry.labelHeight}px 高`).toBeLessThanOrEqual(28);
  expect(geometry.wrapped, '长中文名换行了：窄栏里一行一个字不算"显示得下"').toBe(false);
  expect(geometry.clipped, '这一行根本没被裁切：长名断言测了个短名').toBe(true);
  expect(geometry.title, '截断后 title 没带全名，作者无从得知这一行到底是什么').toContain(longName);
  expect(geometry.listOverflowX, `文件树横向溢出 ${geometry.listOverflowX}px`).toBeLessThanOrEqual(0);
  expect(geometry.documentOverflowX, '整份文档出现横向滚动').toBeLessThanOrEqual(0);
  // 树在窄屏不能再靠 `hidden md:flex` 消失：它消失了这一屏就没有别的路径能打开文件。
  // 但把树留下也不许把编辑区挤到不能用，所以两个宽度都要量。
  expect(editorWidth, `编辑区只剩 ${editorWidth}px`).toBeGreaterThanOrEqual(240);
});

test('reduced-motion：动效时长归零，展开后的几何与不减弱时一致', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 });
  await importDocs(page.request, [{ path: '动效样张.md', content: '# 动效\n\n正文。\n' }], 'a11y-motion');

  const openDockGeometry = async () => {
    await page.goto('/');
    await page.evaluate(() => localStorage.clear());
    await page.goto('/');
    await expect(page.getByTestId('workspace-status')).toBeVisible();
    const status = await page.getByTestId('workspace-status').isVisible();
    await page.getByTestId('app-nav-rail').getByRole('button', { name: '文稿', exact: true }).click();
    const tree = page.getByRole('tree', { name: '项目文件' });
    await expect(tree).toBeVisible();
    const box = await tree.boundingBox();
    return { ...(box ?? { x: 0, y: 0, width: 0, height: 0 }), status };
  };

  await page.emulateMedia({ reducedMotion: 'reduce' });
  const reduced = await openDockGeometry();
  const durations = await page.evaluate(() => {
    const worst: { selector: string; transition: string; animation: string }[] = [];
    for (const node of Array.from(document.querySelectorAll('body *'))) {
      const styles = getComputedStyle(node as HTMLElement);
      const transition = styles.transitionDuration ?? '0s';
      const animation = styles.animationDuration ?? '0s';
      const over = (value: string) =>
        value.split(',').some((part) => Number.parseFloat(part.trim()) * 1000 > 20);
      if (over(transition) || over(animation)) {
        worst.push({
          selector: `${node.tagName.toLowerCase()}.${(node.getAttribute('class') ?? '').split(' ')[0]}`,
          transition,
          animation,
        });
      }
    }
    return worst.slice(0, 8);
  });

  await page.emulateMedia({ reducedMotion: 'no-preference' });
  await page.reload();
  const normal = await openDockGeometry();

  console.log(
    `[a11y-motion] ${JSON.stringify({
      offenders: durations.length,
      first: durations[0] ?? null,
      reducedWidth: Math.round(reduced.width),
      normalWidth: Math.round(normal.width),
    })}`,
  );

  // 不是"关掉了动效就完了"：减弱动效之后这一屏必须和不减弱时一样能用。
  expect(durations, `${durations.length} 个元素在 reduce 下仍有动效：${JSON.stringify(durations)}`).toEqual([]);
  expect(Math.round(reduced.width)).toBe(Math.round(normal.width));
  expect(reduced.status).toBe(true);
});

test('键盘：方向键走树，菜单可接焦点，关掉之后焦点回到原处', async ({ page, request }) => {
  await page.setViewportSize({ width: 1600, height: 900 });
  const folderName = '键盘可达目录';
  await importDocs(
    request,
    [
      { path: `${folderName}/第一.md`, content: '# 一\n' },
      { path: '键盘对照.md', content: '# 二\n' },
    ],
    'a11y-keyboard',
  );
  const tree = await openWorkspace(page);
  const activePath = () =>
    page.evaluate(() => (document.activeElement as HTMLElement | null)?.dataset?.path ?? '');
  const activeRole = () =>
    page.evaluate(() => document.activeElement?.getAttribute('role') ?? document.activeElement?.tagName ?? '');
  const activeLabel = () => page.evaluate(() => document.activeElement?.textContent?.trim() ?? '');
  // 焦点回到"哪一行"要看最近的带 data-path 的祖先：菜单按钮在行里，但自己没有 data-path。
  const activeRowPath = () =>
    page.evaluate(() => {
      const node = document.activeElement as HTMLElement | null;
      return node?.closest?.('[data-path]')?.getAttribute('data-path') ?? '';
    });

  const first = tree.getByRole('treeitem').first();
  await first.click();
  const startPath = await activePath();
  await page.keyboard.press('ArrowDown');
  await expect.poll(activePath, { timeout: 5_000 }).not.toBe(startPath);
  expect(await activePath()).not.toBe('');

  // 操作菜单：键盘打开后要能直接 Tab/方向键进到菜单项，关掉要回到那个触发按钮，
  // 否则键盘作者每开一次菜单就被扔回文档开头。
  const trigger = tree.getByRole('treeitem').first().getByRole('button', { name: /的操作菜单$/ });
  await trigger.focus();
  await page.keyboard.press('Enter');
  const menu = page.getByRole('menu');
  await expect(menu).toBeVisible();
  expect(
    await activeRole(),
    `打开菜单后焦点在 ${await activeRole()} 上，键盘作者进不去这个菜单`,
  ).toBe('menuitem');
  // 这是 ARIA menu：用方向键在菜单项间移动，Tab 留给菜单外的页面导航。
  const firstItem = await activeLabel();
  await page.keyboard.press('ArrowDown');
  expect(await activeLabel(), '方向键无法在两个菜单项之间移动焦点').not.toBe(firstItem);
  await page.keyboard.press('Escape');
  await expect(menu).toBeHidden();
  expect(await activeRowPath(), '菜单关掉后焦点没留在原来那一行').toBe(startPath);

  // 确认对话框同理：它是 aria-modal 的，焦点必须进去、关掉必须回来。
  const folderTrigger = tree
    .getByRole('treeitem', { name: new RegExp(folderName) })
    .getByRole('button', { name: /的操作菜单$/ });
  await folderTrigger.click();
  await page.getByRole('menuitem', { name: /移入回收区/ }).first().click();
  const dialog = page.getByRole('alertdialog');
  await expect(dialog).toBeVisible();
  const inside = await dialog.evaluate((node) => node.contains(document.activeElement));
  expect(inside, '对话框弹出来了，焦点还在外面：读屏用户看不见它').toBe(true);
  await page.keyboard.press('Escape');
  await expect(dialog).toBeHidden();
  await expect.poll(activeRowPath, { timeout: 1_000 }).toContain(folderName);
});
});
