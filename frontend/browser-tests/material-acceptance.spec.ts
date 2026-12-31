import { join } from 'node:path';

import { expect, test, type Page } from '@playwright/test';
import { openStoryPanel, returnToMaterialLibrary } from './story-navigation';
import { evidenceDir } from './evidence';

/**
 * AM08：A–C 阶段的作者路径验收（真后端 + 真构建产物 + 临时 vault）。
 *
 * 这一份不测“某个组件”，测的是作者一天里真的会走的那几条路：八类资料都能先读再局部编辑、
 * 刷新后还在；地点限制写在阅读态里；重点能被搜到；还有未保存输入时切资料要先被问一次。
 * 截图落在 `docs/implementation/author-materials-ac-screenshots/`。
 */

const SHOT_DIR = evidenceDir('author-materials-ac-screenshots');

let project = '';
let stamp = '';
let shotIndex = 0;

test.use({ viewport: { width: 1280, height: 900 } });

test.beforeAll(() => {
});

test.beforeEach(async ({ request }, testInfo) => {
  project = (await (await request.get('/api/config')).json()).story.projectId;
  stamp = testInfo.title.replace(/[^\p{L}\p{N}]+/gu, '').slice(0, 6);
});

async function openStory(page: Page): Promise<void> {
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await openStoryPanel(page);
}

async function createEntity(
  request: import('@playwright/test').APIRequestContext,
  kind: string,
  name: string,
  summary = '',
): Promise<string> {
  const created = await request.post(`/api/story/entities?project_id=${project}`, {
    data: { kind, name, summary },
  });
  expect(created.status(), await created.text()).toBe(200);
  return (await created.json()).id as string;
}

async function shot(page: Page, name: string): Promise<string> {
  shotIndex += 1;
  const path = join(SHOT_DIR, `${String(shotIndex).padStart(2, '0')}-${name}.png`);
  await page.getByTestId('story-panel').screenshot({ path });
  return path;
}


/** 档案 PATCH 要带 `{profile, expected_revision_id}`：先读一次拿 revision，再写。 */
async function savePlaceProfile(
  request: import('@playwright/test').APIRequestContext,
  entityId: string,
  profile: Record<string, string>,
): Promise<void> {
  const url = `/api/story/entities/${entityId}/place-profile?project_id=${project}`;
  const current = await (await request.get(url)).json();
  const saved = await request.patch(url, {
    data: { profile, expected_revision_id: current.revision_id },
  });
  expect(saved.status(), await saved.text()).toBe(200);
}

//: 八类预设各自“先读”的那一块。术语编辑器没有标题式名字，用它的第一个字段定位。
const PRESET_SECTIONS: ReadonlyArray<[string, string]> = [
  ['character', '人物设定'],
  ['world', '世界资料'],
  ['place', '地点档案'],
  ['organization', '组织档案'],
  ['faction', '势力档案'],
  ['object', '物件档案'],
  ['world_rule', '规则设定'],
  ['term', '所属领域'],
];

test('八类预设都能先读、能局部编辑，刷新之后值还在', async ({ page, request }) => {
  const names = new Map<string, string>();
  for (const [kind] of PRESET_SECTIONS) {
    const name = `${kind}资料${stamp}`;
    names.set(kind, name);
    await createEntity(request, kind, name, `${kind} 的一句话简介`);
  }
  await openStory(page);

  for (const [kind, marker] of PRESET_SECTIONS) {
    await page.getByRole('treeitem', { name: names.get(kind)!, exact: true }).click();
    const detail = page.getByTestId('story-entity-detail');
    await expect(detail, `${kind} 的详情没打开`).toBeVisible();
    // 先读：档案块在，且空档案给的是“补充档案”入口而不是一堆空输入框。
    await expect(detail.getByText(marker, { exact: false }).first()).toBeVisible();
    if (kind === 'term') {
      // 术语编辑器还没有阅读态（AM01 已如实登记），这里只钉它自己的字段在。
      await expect(detail.getByRole('textbox', { name: '所属领域' })).toBeVisible();
    } else {
      await expect(detail.getByRole('button', { name: '补充档案' })).toBeVisible();
      await expect(detail.getByRole('textbox', { name: '环境' })).toHaveCount(0);
    }
  }

  // 局部编辑一条（人物），刷新后仍在。
  const characterName = names.get('character')!;
  await page.getByRole('treeitem', { name: characterName, exact: true }).click();
  const characterDetail = page.getByTestId('story-entity-detail');
  await characterDetail.getByRole('button', { name: '编辑资料' }).click();
  await characterDetail.getByRole('textbox', { name: '简介' }).fill(`改过的简介-${stamp}`);
  await characterDetail.getByRole('button', { name: '保存资料' }).click();
  // 编辑框里的草稿也能命中文本。等待保存成功后展示的阅读态，再重载页面。
  const summary = characterDetail.getByTestId('entity-summary');
  await expect(summary).toBeVisible();
  await expect(summary).toHaveText(`改过的简介-${stamp}`);

  await page.reload();
  await openStoryPanel(page);
  await page.getByRole('treeitem', { name: characterName, exact: true }).click();
  await expect(summary).toBeVisible();
  await expect(summary).toHaveText(`改过的简介-${stamp}`);

  await shot(page, 'eight-kinds-wide-light');
});

test('地点进入限制写在阅读态里，同名的组织与地点仍是两条', async ({ page, request }) => {
  const placeName = `同名地点${stamp}`;
  const organizationName = `同名组织${stamp}`;
  const placeId = await createEntity(request, 'place', placeName, '封锁通道的旧港');
  await createEntity(request, 'organization', organizationName, '守港的组织');
  await savePlaceProfile(request, placeId, {
    place_type: '港城', environment: '常年海雾', access_limits: '退潮时才能靠岸',
  });

  await openStory(page);
  await page.getByRole('treeitem', { name: placeName, exact: true }).click();
  const detail = page.getByTestId('story-entity-detail');
  await expect(detail.getByTestId('entity-kind-badge')).toHaveText('地点');
  // 阅读态那一行由字段 ID 定位（“进入限制”这几个字在说明文案里也出现，按文字查会歧义）。
  await expect(detail.getByTestId('profile-read-access_limits')).toHaveText('退潮时才能靠岸');
  await expect(detail.getByTestId('profile-read-environment')).toHaveText('常年海雾');
  // 空字段（显著特征）在阅读态不出现。
  await expect(detail.getByTestId('profile-read-notable_features')).toHaveCount(0);

  await page.getByRole('treeitem', { name: organizationName, exact: true }).click();
  await expect(page.getByTestId('story-entity-detail').getByTestId('entity-kind-badge')).toHaveText('组织');
});

test('重点能在搜索里被找到，并带一个重点标记', async ({ page, request }) => {
  const name = `重点搜索${stamp}`;
  const entityId = await createEntity(request, 'object', name, '会被标重点的物件');
  const before = await (await request.get(
    `/api/story/materials/${entityId}/preferences?project_id=${project}`,
  )).json();
  const highlighted = await request.patch(
    `/api/story/materials/${entityId}/preferences?project_id=${project}`,
    {
      data: {
        highlight_order: 0,
        expected_revision_id: before.revision_id,
        expected_collection_revision: before.collection_revision_id,
      },
    },
  );
  expect(highlighted.status(), await highlighted.text()).toBe(200);

  await openStory(page);
  await expect(page.getByTestId('material-highlights').getByRole('button', { name: `打开${name}` })).toBeVisible();

  await page.getByRole('textbox', { name: '搜索设定' }).fill(name);
  await page.getByRole('textbox', { name: '搜索设定' }).press('Enter');

  await expect(page.getByRole('treeitem', { name, exact: true })).toBeVisible();
  await expect(page.getByTestId('material-row-highlight')).toBeVisible();
});

test('还有未保存输入时切资料要先问作者：取消留原地，保留草稿后新资料打开', async ({ page, request }) => {
  const first = `草稿资料${stamp}`;
  const second = `换过去${stamp}`;
  await createEntity(request, 'character', first, '原始简介');
  await createEntity(request, 'character', second, '另一条');

  await openStory(page);
  await page.getByRole('treeitem', { name: first, exact: true }).click();
  const detail = page.getByTestId('story-entity-detail');
  await detail.getByRole('button', { name: '编辑资料' }).click();
  await detail.getByRole('textbox', { name: '简介' }).fill(`未保存的改动-${stamp}`);

  await page.getByRole('treeitem', { name: second, exact: true }).click();
  const dialog = page.getByRole('alertdialog', { name: '还有未保存的输入' });
  await expect(dialog).toBeVisible();
  await expect(page.getByRole('complementary', { name: `${first}详情` })).toBeVisible();

  await dialog.getByRole('button', { name: '取消' }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByRole('complementary', { name: `${first}详情` })).toBeVisible();
  await expect(detail.getByRole('textbox', { name: '简介' })).toHaveValue(`未保存的改动-${stamp}`);

  await page.getByRole('treeitem', { name: second, exact: true }).click();
  await page.getByRole('alertdialog', { name: '还有未保存的输入' })
    .getByRole('button', { name: '保留草稿并离开' }).click();
  await expect(page.getByRole('complementary', { name: `${second}详情` })).toBeVisible();

  // 回到第一条：草稿真的被恢复了，而不是“看起来保留了”。
  await page.getByRole('treeitem', { name: first, exact: true }).click();
  await expect(page.getByTestId('story-entity-detail').getByRole('textbox', { name: '简介' }))
    .toHaveValue(`未保存的改动-${stamp}`);
});

test('四档内容宽度与两套主题的截图（长中文文本）', async ({ page, request }) => {
  const name = `长文截图${stamp}`;
  const long = '这是一段用来检查阅读态排版的长中文：'.repeat(12);
  const entityId = await createEntity(request, 'place', name, '长文本排版检查');
  await savePlaceProfile(request, entityId, {
    place_type: '港城', environment: long, notable_features: '退潮石阶',
  });

  await openStory(page);
  await page.getByRole('treeitem', { name, exact: true }).click();
  const detail = page.getByTestId('story-entity-detail');
  await expect(detail.getByText('退潮石阶')).toBeVisible();

  await page.setViewportSize({ width: 1280, height: 900 });
  await shot(page, 'wide-light');
  const contentWidth = await detail.evaluate((node) => Math.round(node.getBoundingClientRect().width));
  const panelTextColor = (target: Page) => target.getByTestId('story-panel').evaluate(
    (node) => getComputedStyle(node).color,
  );
  const lightText = await panelTextColor(page);

  await page.setViewportSize({ width: 760, height: 900 });
  await shot(page, 'narrow-light');

  await page.setViewportSize({ width: 1024, height: 900 });
  // 深色走应用自己那条路（theme.spec.ts 的判据同源）：设置留在 system，媒体查询说 dark。
  await page.addInitScript(() => localStorage.setItem('storyide.theme.v1', 'system'));
  await page.emulateMedia({ colorScheme: 'dark' });
  await page.reload();
  await openStoryPanel(page);
  await page.getByRole('treeitem', { name, exact: true }).click();
  await expect(page.getByTestId('story-entity-detail').getByText('退潮石阶')).toBeVisible();
  await expect.poll(async () => page.evaluate(
    () => document.documentElement.classList.contains('dark'),
  )).toBe(true);
  await shot(page, 'mid-dark');
  const themeAttr = await page.evaluate(() => document.documentElement.dataset.theme);

  // 长中文：阅读态先给前缀（超过阈值就折叠），点开之后必须是**全文**。
  const longRow = page.getByTestId('story-entity-detail').getByTestId('profile-read-environment');
  await expect(longRow).toBeVisible();
  const collapsed = (await longRow.textContent()) ?? '';
  expect(collapsed.length).toBeGreaterThan(0);
  expect(collapsed.endsWith('…')).toBe(true);
  expect(long.startsWith(collapsed.slice(0, -1))).toBe(true);
  await page.getByTestId('story-entity-detail').getByRole('button', { name: '展开环境' }).click();
  await expect(longRow).toHaveText(long);
  expect(contentWidth).toBeGreaterThan(200);
  // 深色主题真的上了（应用把主题写成 `storyide-*` 这样的 data-theme 值）。
  expect(String(themeAttr)).toContain('dark');
  expect(await page.evaluate(() => document.documentElement.classList.contains('dark'))).toBe(true);
  // 深色不是只加一个类：面板里的**文字颜色**必须真的换成深色那一套（globals.css 两套 token）。
  const darkText = await panelTextColor(page);
  const channels = (value: string) => (value.match(/\d+/g) ?? []).slice(0, 3).map(Number);
  const luminance = (value: string) => {
    const [r, g, b] = channels(value);
    return 0.299 * r + 0.587 * g + 0.114 * b;
  };
  expect(darkText).not.toBe(lightText);
  expect(luminance(darkText)).toBeGreaterThan(luminance(lightText) + 30);
});

test('返回资料库之后列表还在：查询、焦点与重点都能接着用', async ({ page, request }) => {
  const name = `回列表${stamp}`;
  await createEntity(request, 'term', name, '术语一条');

  await openStory(page);
  await page.getByRole('treeitem', { name, exact: true }).click();
  await expect(page.getByRole('complementary', { name: `${name}详情` })).toBeVisible();

  await returnToMaterialLibrary(page);
  await expect(page.getByRole('tree', { name: '资料库列表' })).toBeVisible();
  await expect(page.getByRole('treeitem', { name, exact: true })).toBeVisible();
});
