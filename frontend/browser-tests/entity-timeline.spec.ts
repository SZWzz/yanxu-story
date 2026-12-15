import { expect, test, type Locator, type Page } from '@playwright/test';
import { openAdvancedMaterialDetails, openStoryPanel } from './story-navigation';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';

let project = '';
let stamp = '';

test.use({ viewport: { width: 1600, height: 900 } });

// 一次性 vault 的首屏初始化弹窗会拦住所有点击；先认领默认项目，单独跑这个文件也能过。
test.beforeAll(async ({ request }) => {
  await ensureExistingStoryWorkspace(request);
});

test.beforeEach(async ({ request }, testInfo) => {
  project = (await (await request.get('/api/config')).json()).story.projectId;
  stamp = testInfo.title.replace(/[^\p{L}\p{N}]+/gu, '').slice(0, 12);
});

async function chooseProjectOption(
  page: Page,
  label: string,
  optionName: string | RegExp,
  scope: Page | Locator = page,
) {
  const candidates = scope.getByRole('button', { name: new RegExp(label) });
  let trigger: Locator | null = null;
  for (let index = 0; index < await candidates.count(); index += 1) {
    const candidate = candidates.nth(index);
    if (await candidate.getAttribute('aria-haspopup') === 'listbox') {
      trigger = candidate;
      break;
    }
  }
  if (!trigger) throw new Error(`找不到「${label}」的 HeroUI Select`);
  await expect(trigger).toBeEnabled();
  await trigger.click();
  await page.getByRole('option', { name: optionName }).click();
  await expect(trigger).toHaveAttribute('aria-expanded', 'false');
  await expect(page.locator('.select__popover')).toHaveCount(0);
}

test('author timeline waits for a chosen position and stays within narrow and wide layouts', async ({ page, request }) => {
  const createdEntity = await request.post(`/api/story/entities?project_id=${project}`, {
    data: { kind: 'character', name: `时点人物-${stamp}`, summary: '浏览器隔离验收资料' },
  });
  expect(createdEntity.status()).toBe(200);
  const entity = await createdEntity.json() as { id: string };

  const createdPosition = await request.post(`/api/story/positions?project_id=${project}`, {
    data: { label: `顺序待定-${stamp}`, ordinal: null },
  });
  expect(createdPosition.status()).toBe(200);
  const position = await createdPosition.json() as { id: string };

  await page.goto('/');
  await openStoryPanel(page);
  await page.getByRole('treeitem', { name: new RegExp(`时点人物-${stamp}`) }).click();

  const detail = page.getByTestId('story-entity-detail');
  await detail.getByRole('button', { name: '故事关联', exact: true }).click();
  await openAdvancedMaterialDetails(page);
  const timeline = detail.getByRole('region', { name: '故事时点与资料依据' });
  const chooser = timeline.getByRole('button', { name: /查看时点/ });
  await expect(chooser).toContainText('选择故事位置');
  await expect(timeline).toContainText('选择故事位置查看此时点的关系、事件与依据');

  const timelineResponsePromise = page.waitForResponse((response) =>
    response.url().includes(`/api/story/entities/${entity.id}/timeline`) &&
    response.url().includes(`position_id=${position.id}`),
  );
  await chooseProjectOption(page, '查看时点', new RegExp(`顺序待定-${stamp}`), timeline);
  const timelineResponse = await timelineResponsePromise;
  expect(timelineResponse.status()).toBe(200);
  await expect(chooser).toContainText(`顺序待定-${stamp} · 顺序待定`);
  await expect(timeline).toContainText(`故事位置：顺序待定-${stamp}`);
  await expect(timeline).toContainText('故事顺序尚未登记');
  await expect(timeline).toContainText('此位置还没有关联事件');
  await expect(timeline).toContainText('暂无已登记关系');

  for (const width of [560, 1600]) {
    await page.setViewportSize({ width, height: 900 });
    await expect(timeline).toBeVisible();
    const fits = await timeline.evaluate((element) => element.scrollWidth <= element.clientWidth + 1);
    expect(fits, `timeline content should fit at ${width}px`).toBe(true);
  }
  const widthDiagnostics = await page.evaluate(() => ({
    innerWidth: window.innerWidth,
    documentWidth: document.documentElement.scrollWidth,
    bodyWidth: document.body.scrollWidth,
    overflowing: Array.from(document.querySelectorAll<HTMLElement>('*'))
      .map((element) => {
        const rect = element.getBoundingClientRect();
        return {
          tag: element.tagName.toLowerCase(),
          role: element.getAttribute('role'),
          testId: element.dataset.testid,
          className: typeof element.className === 'string' ? element.className : '',
          left: Math.round(rect.left),
          right: Math.round(rect.right),
          width: Math.round(rect.width),
        };
      })
      .filter((element) => element.right > window.innerWidth + 1)
      .sort((left, right) => right.right - left.right)
      .slice(0, 8),
  }));
  expect(widthDiagnostics.documentWidth <= widthDiagnostics.innerWidth + 1, JSON.stringify(widthDiagnostics)).toBe(true);
});
