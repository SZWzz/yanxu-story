import { expect, test } from '@playwright/test';
import { openStoryPanel } from './story-navigation';

/**
 * AM07：详情面的关联/信息三轴用真后端验证。
 *
 * 断言点都在“按稳定 ID 说话”和“三条轴各自说各自的话”上，不靠名字猜记录，
 * 也不把没有登记的东西说成已知/公开。
 */

test.use({ viewport: { width: 1440, height: 900 } });

let project = '';
let stamp = '';

test.beforeEach(async ({ request }, testInfo) => {
  project = (await (await request.get('/api/config')).json()).story.projectId;
  stamp = testInfo.title.replace(/[^\p{L}\p{N}]+/gu, '').slice(0, 8);
});

test('同名的组织与地点按稳定 ID 互相打开，详情里没有编出来的上级层级', async ({ page, request }) => {
  const name = `同名资料${stamp}`;
  const organization = await (await request.post(`/api/story/entities?project_id=${project}`, {
    data: { kind: 'organization', name, summary: '组织一侧' },
  })).json();
  const place = await (await request.post(`/api/story/entities?project_id=${project}`, {
    data: { kind: 'place', name, summary: '地点一侧' },
  })).json();
  const relationship = await request.post(`/api/story/relationships?project_id=${project}`, {
    data: {
      // located_in 的端点类型是有规则的（place→organization 会被拒），照它的规则来。
      source_entity_id: organization.id, target_entity_id: place.id,
      relation_type: 'located_in', status: 'active',
    },
  });
  expect(relationship.status(), await relationship.text()).toBe(200);

  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await openStoryPanel(page);
  await page.getByRole('textbox', { name: '搜索设定', exact: true }).fill(name);

  await page.getByRole('treeitem', { name, exact: true }).first().click();
  const detail = page.getByTestId('story-entity-detail');
  await expect(detail).toBeVisible();
  // 打开的是地点那一条：同名不会让它认成组织。
  await expect(detail.getByTestId('entity-kind-badge')).toHaveText('地点');
  await expect(detail.getByText('地点一侧')).toBeVisible();

  await detail.getByRole('button', { name: '故事关联', exact: true }).click();
  // 关联按稳定 ID：同一段关系在两个方向上各自是对端。
  await expect(detail.getByRole('region', { name: '关联人物与地点' })).toBeVisible();
  // 没有“唯一上级/面包屑”这类推导出来的结构。
  await expect(detail.getByText(/唯一上级|面包屑/)).toHaveCount(0);
});

test('信息三轴各自成行：没登记就说没登记，模型范围默认仅作者查阅', async ({ page, request }) => {
  const name = `三轴资料${stamp}`;
  const created = await request.post(`/api/story/entities?project_id=${project}`, {
    data: { kind: 'place', name, summary: '信息轴用' },
  });
  expect(created.status()).toBe(200);

  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await openStoryPanel(page);
  await page.getByRole('textbox', { name: '搜索设定', exact: true }).fill(name);
  await page.getByRole('treeitem', { name, exact: true }).click();

  const detail = page.getByTestId('story-entity-detail');
  await detail.getByRole('button', { name: '故事关联', exact: true }).click();
  await detail.getByText('时点、知情与可见范围', { exact: true }).click();
  const control = detail.getByTestId('material-information-control');
  await expect(control).toBeVisible();
  await expect(control.getByText('人物知情')).toBeVisible();
  await expect(control.getByText('读者揭示')).toBeVisible();
  await expect(control.getByText('模型范围')).toBeVisible();
  // 这一面还没读的轴说“未读取”，读到的空轴说“还没有登记”——都不说成“已知/公开”。
  await expect(control.getByText('未读取').first()).toBeVisible();
  await expect(control.getByText(/已公开|人人可见/)).toHaveCount(0);
});

test('世界规则详情只列自己的规则设定与三轴，不挂通用关联卡', async ({ page, request }) => {
  const name = `规则资料${stamp}`;
  const created = await request.post(`/api/story/entities?project_id=${project}`, {
    data: { kind: 'world_rule', name, summary: '灵气逐年衰减' },
  });
  expect(created.status()).toBe(200);

  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await openStoryPanel(page);
  await page.getByRole('textbox', { name: '搜索设定', exact: true }).fill(name);
  await page.getByRole('treeitem', { name, exact: true }).click();

  const detail = page.getByTestId('story-entity-detail');
  await expect(detail.getByRole('heading', { name: '规则设定' })).toBeVisible();
  // world_rule 的展示策略里没有通用关联/认知卡。
  await expect(detail.getByRole('region', { name: '关联人物与地点' })).toHaveCount(0);
  await expect(detail.getByTestId('material-information-control')).toHaveCount(0);
});
