import { expect, test, type APIRequestContext, type Locator, type Page } from '@playwright/test';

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
  project = (await (await request.get('/api/config')).json()).story.projectId;
});

async function openWorkspace(page: Page): Promise<Locator> {
  await page.goto('/');
  await page.getByRole('button', { name: '打开文稿' }).click();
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
  test('窄屏下六个工作面的标签不许竖排，也不许把版面撑破', async ({ page }) => {
    // 加第 6 个面（历史）之后，700px 下这一行的说明文字会把分段控件挤窄：
    // 实测控件从 304px 掉到 283px、每格 46.5px，两字标签**在 28px 高的按钮里排成两行**。
    // 按钮高度没变，所以任何"高度 ≤ N"的断言都看不见这件事 —— 必须数文本的行盒。
    const lineCount = (node: Element) => {
      const out: { label: string; lines: number }[] = [];
      for (const button of Array.from(node.querySelectorAll('button'))) {
        const text = button.firstChild;
        if (!text) continue;
        const range = document.createRange();
        range.selectNodeContents(text);
        out.push({ label: button.textContent ?? '', lines: range.getClientRects().length });
      }
      return out;
    };
    for (const width of [1600, 700] as const) {
      await page.setViewportSize({ width, height: 900 });
      await page.goto('/');
      await page.getByRole('button', { name: '故事设定' }).click();
      const list = page.getByRole('tablist', { name: '故事工作面' });
      await expect(list).toBeVisible();
      // 三个面的说明文字长度不同（「历史」那句最长，正是它把行挤爆的），逐面量一遍。
      for (const face of ['历史', '事实', '伏笔'] as const) {
        await page.getByRole('tab', { name: face, exact: true }).click();
        if (face === '历史') await expect(page.getByTestId('history-panel')).toBeVisible();

        const measured = await list.evaluate((node) => ({
          listWidth: Math.round(node.getBoundingClientRect().width * 10) / 10,
          tabs: Array.from(node.querySelectorAll('button')).map((button) => {
            const text = button.firstChild as Text | null;
            const range = document.createRange();
            if (text) range.selectNode(text);
            return {
              label: button.textContent ?? '',
              lines: text ? range.getClientRects().length : 0,
            };
          }),
          overflow: (() => {
            const panel = node.closest('[data-testid="story-panel"]') as HTMLElement | null;
            return panel ? panel.scrollWidth - panel.clientWidth : -1;
          })(),
          hint: (() => {
            const span = node.nextElementSibling as HTMLElement | null;
            return span
              ? { height: Math.round(span.getBoundingClientRect().height * 10) / 10, text: span.textContent ?? '' }
              : null;
          })(),
        }));
        expect(
          measured.tabs.filter((tab) => tab.lines > 1).map((tab) => tab.label),
          `${width}px 的「${face}」面下有 ${measured.tabs.filter((tab) => tab.lines > 1).length} 个面标签竖排成多行`,
        ).toEqual([]);
        // 分段控件是导航，不许被说明文字挤：两档宽度下它必须是同一个宽度。
        expect(measured.listWidth, `${width}px 下面标签控件被挤窄了`).toBeGreaterThan(295);
        expect(measured.overflow, `${width}px 下故事面板横向溢出`).toBeLessThanOrEqual(1);
        // 说明文字可以被截断，但不许多占一行 —— 第一版 700px 的截图里正是它把这一行撑成两行，
        // 而分段控件被挤窄到 283px 之后，六个面标签在 28px 高的按钮里竖排了。
        expect(measured.hint, '这一行找不到说明文字').not.toBeNull();
        expect(
          measured.hint?.height,
          `${width}px 的「${face}」面说明文字高 ${measured.hint?.height}px，超过一行（≤20）`,
        ).toBeLessThanOrEqual(20);

        // 同一处改动影响的是所有使用者。F03 之后 composer 的任务类型与授权模式已经收成菜单，
        // 「选项竖排成多行」那一格对它们不再成立（选项不在页面上铺开），所以判据换成
        // 「控件自己只占一行、看得见」；分段控件的竖排检查留给还在用它的归档筛选。
        // 三个控件在两档宽度下都必须实测存在，`checked` 就是防"看不见就跳过"的空跑形状。
        const checked: string[] = [];
        for (const name of ['任务类型', '授权模式'] as const) {
          const menu = page.getByLabel(name);
          await expect(menu, `${width}px 下找不到「${name}」菜单`).toBeVisible();
          const box = await menu.boundingBox();
          expect(box, `「${name}」菜单没有几何尺寸`).not.toBeNull();
          expect(box!.height, `${width}px 下「${name}」菜单高 ${box!.height}px，不止一行`).toBeLessThanOrEqual(34);
          checked.push(name);
        }
        {
          const name = '任务归档筛选';
          const control = page.getByRole('tablist', { name });
          await expect(control, `${width}px 下找不到「${name}」控件`).toBeVisible();
          checked.push(name);
          const stacked = await control.evaluate(lineCount);
          expect(stacked.length, `「${name}」里没有可数的选项文本`).toBeGreaterThan(1);
          expect(
            stacked.filter((tab) => tab.lines > 1).map((tab) => tab.label),
            `${width}px 下「${name}」的选项竖排成多行`,
          ).toEqual([]);
        }
        expect(checked).toEqual(['任务类型', '授权模式', '任务归档筛选']);
      }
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
      const sample = await label.evaluate((node) => {
        // Tailwind v4 的颜色是 oklch()，getComputedStyle 原样返回；只有画进 canvas
        // 再取像素，才拿得到能算 WCAG 的 sRGB 三分量。
        const rgb = (value: string): [number, number, number, number] => {
          const canvas = document.createElement('canvas');
          canvas.width = 1;
          canvas.height = 1;
          const ctx = canvas.getContext('2d');
          if (!ctx) return [0, 0, 0, 0];
          ctx.clearRect(0, 0, 1, 1);
          ctx.fillStyle = value;
          ctx.fillRect(0, 0, 1, 1);
          const [r, g, b, a] = Array.from(ctx.getImageData(0, 0, 1, 1).data);
          return [r ?? 0, g ?? 0, b ?? 0, (a ?? 0) / 255];
        };
        const channel = (raw: number) => {
          const value = raw / 255;
          return value <= 0.03928 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
        };
        const luminance = (color: [number, number, number, number]) =>
          0.2126 * channel(color[0]) + 0.7152 * channel(color[1]) + 0.0722 * channel(color[2]);
        const styles = getComputedStyle(node as HTMLElement);
        let background = 'rgba(0, 0, 0, 0)';
        let current: HTMLElement | null = node as HTMLElement;
        while (current) {
          const candidate = getComputedStyle(current).backgroundColor;
          if (candidate && rgb(candidate)[3] > 0.96) {
            background = candidate;
            break;
          }
          current = current.parentElement;
        }
        const foreground = rgb(styles.color);
        const back = rgb(background);
        const high = Math.max(luminance(foreground), luminance(back));
        const low = Math.min(luminance(foreground), luminance(back));
        return {
          ratio: Number(((high + 0.05) / (low + 0.05)).toFixed(2)),
          background,
          fontSize: styles.fontSize,
        };
      });
      // 4.5:1 是正文尺寸的门槛；样张要是被量成大字（≥18.66px），这把尺子就得换 3:1。
      expect(parseFloat(sample.fontSize), `样张字号 ${sample.fontSize} 不是正文尺寸`).toBeLessThan(18);
      measured[theme] = { ratio: sample.ratio, background: sample.background };
    }

    // 主题没生效时两处背景会一样：那样这一条要先失败，免得对比度数字是同一张脸读了两遍。
    expect(measured['深色'].background).not.toBe(measured['浅色'].background);
    for (const theme of ['浅色', '深色'] as const) {
      expect(
        measured[theme].ratio,
        `${theme}主题下树标签正文对比度 ${measured[theme].ratio}:1 低于 4.5:1`,
      ).toBeGreaterThanOrEqual(4.5);
    }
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
      const tree = await openWorkspace(page);
      const box = await tree.boundingBox();
      const status = await page.getByTestId('workspace-status').isVisible();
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
    // 菜单项之间用 Tab 走得到（它们是原生按钮）；这一条记的是实际可达路径，
    // role=menu 的左右箭头漫游目前没有实现，别在断言里假装它有。
    const firstItem = await activeLabel();
    await page.keyboard.press('Tab');
    expect(await activeLabel(), '两个菜单项之间 Tab 走不过去').not.toBe(firstItem);
    await page.keyboard.press('Escape');
    await expect(menu).toBeHidden();
    expect(await activeRowPath(), '菜单关掉后焦点没留在原来那一行').toBe(startPath);

    // 确认对话框同理：它是 aria-modal 的，焦点必须进去、关掉必须回来。
    const folderTrigger = tree
      .getByRole('treeitem', { name: new RegExp(folderName) })
      .getByRole('button', { name: /的操作菜单$/ });
    await folderTrigger.click();
    await page.getByRole('menuitem', { name: /移入回收区/ }).first().click();
    const dialog = page.getByRole('dialog');
    await expect(dialog).toBeVisible();
    const inside = await dialog.evaluate((node) => node.contains(document.activeElement));
    expect(inside, '对话框弹出来了，焦点还在外面：读屏用户看不见它').toBe(true);
    await page.keyboard.press('Escape');
    await expect(dialog).toBeHidden();
    expect(
      await activeRowPath(),
      '对话框关掉后焦点没回到打开它的那一行',
    ).toContain(folderName);
  });
});
