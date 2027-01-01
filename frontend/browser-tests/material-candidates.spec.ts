import { expect, test } from '@playwright/test';
import { openStoryPanel } from './story-navigation';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';

/**
 * AM22 端到端：真后端 + 真构建产物 + 真 Story Commit。
 *
 * 断言的是**服务端读得回来的东西**（资料、候选状态、提交），不是“卡片看起来对”。
 * 候选由作者接口的真提案入口建立（`POST /api/story/proposals`，kind=`material_update`），
 * 与 Agent 工具落库的是同一张 pending 候选。
 */

test.use({ viewport: { width: 1280, height: 900 } });

let project = '';
let stamp = '';

test.beforeEach(async ({ request }, testInfo) => {
  await ensureExistingStoryWorkspace(request);
  project = (await (await request.get('/api/config')).json()).story.projectId;
  stamp = testInfo.title.replace(/[^\p{L}\p{N}]+/gu, '').slice(0, 8);
});

test('候选逐项采用：只改勾中的字段，并留下带候选号的一条 Story Commit', async ({ page, request }) => {
  const name = `候选资料${stamp}`;
  const created = await request.post(`/api/story/entities?project_id=${project}`, {
    data: { kind: 'character', name, summary: `原说明${stamp}` },
  });
  expect(created.status(), await created.text()).toBe(200);
  const entity = await created.json();

  const staged = await request.post(`/api/story/proposals?project_id=${project}`, {
    data: {
      kind: 'material_update',
      payload: {
        entity_id: entity.id,
        changes: { summary: `候选说明${stamp}`, name: `${name}改名` },
        reason: '整理',
        expected_revision_id: entity.revision_id,
      },
      source_revision: entity.revision_id,
    },
  });
  expect(staged.status(), await staged.text()).toBe(200);
  const proposal = await staged.json();

  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await openStoryPanel(page);
  const row = page.locator('[data-material-row]').filter({ hasText: name }).first();
  await expect(row).toBeVisible();
  await row.getByRole('treeitem', { name, exact: true }).click();
  await expect(page.getByTestId('story-entity-detail')).toBeVisible();

  const section = page.getByTestId('material-candidates');
  await expect(section).toBeVisible();
  await expect(section.getByText(`原说明${stamp}`)).toBeVisible();
  await expect(section.getByText(`候选说明${stamp}`)).toBeVisible();

  // 只勾“简介”：取消“名称”。
  await section.getByText('名称', { exact: true }).click();
  await section.getByRole('button', { name: '采用所选' }).click();

  // 服务端：勾中的写进去了，没勾的一个字没动。
  await expect
    .poll(async () => {
      const current = await (await request.get(`/api/story/entities/${entity.id}?project_id=${project}`)).json();
      return { summary: current.summary, name: current.name, revision: current.revision_id };
    })
    .toMatchObject({ summary: `候选说明${stamp}`, name });

  const candidates = await (await request.get(`/api/story/proposals?project_id=${project}&status=committed`)).json();
  const adopted = (candidates.proposals as Array<{ id: string; status: string }>).find(
    (row) => row.id === proposal.id,
  );
  expect(adopted?.status).toBe('committed');

  // 采用确实留下了一条 Story Commit，而且能认出是这张候选带来的。
  const commits = await (await request.get(`/api/story/commits?project_id=${project}&limit=200`)).json();
  expect(
    (commits.commits as Array<{ message: string }>).some((row) => row.message.includes(proposal.id)),
  ).toBe(true);

  // 采用之后这一条候选不再出现。
  await expect(page.getByTestId('material-candidates')).toHaveCount(0);
});

test('预设档案候选：采用后写入结构化 profile，而不是实体 metadata', async ({ page, request }) => {
  const name = `档案候选${stamp}`;
  const created = await request.post(`/api/story/entities?project_id=${project}`, {
    data: { kind: 'character', name, summary: '只检查结构化档案' },
  });
  expect(created.status(), await created.text()).toBe(200);
  const entity = (await created.json()) as { id: string; revision_id: string };

  const staged = await request.post(`/api/story/proposals?project_id=${project}`, {
    data: {
      kind: 'material_update',
      payload: {
        entity_id: entity.id,
        changes: { profile: { 'builtin:appearance': `候选外貌${stamp}` } },
        reason: '补全档案',
        expected_revision_id: entity.revision_id,
      },
      source_revision: entity.revision_id,
    },
  });
  expect(staged.status(), await staged.text()).toBe(200);

  const before = (await (
    await request.get(`/api/story/entities/${entity.id}/profile?project_id=${project}`)
  ).json()) as { profile: Record<string, unknown> };
  expect(before.profile.appearance).toBeUndefined();

  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await openStoryPanel(page);
  await page.getByRole('treeitem', { name, exact: true }).click();

  const section = page.getByTestId('material-candidates');
  await expect(section).toBeVisible();
  await expect(section.getByRole('checkbox', { name: '采用外貌' })).toBeChecked();
  await expect(section).toContainText(`候选外貌${stamp}`);
  await section.getByRole('button', { name: '采用所选' }).click();

  await expect
    .poll(async () => {
      const current = (await (
        await request.get(`/api/story/entities/${entity.id}/profile?project_id=${project}`)
      ).json()) as { profile: Record<string, unknown> };
      return current.profile.appearance;
    })
    .toBe(`候选外貌${stamp}`);

  const after = (await (
    await request.get(`/api/story/entities/${entity.id}?project_id=${project}`)
  ).json()) as { metadata: Record<string, unknown> };
  expect(after.metadata).not.toHaveProperty('profile');
});

test('预览过期：拒绝写入、保留作者的手改，候选仍待处理', async ({ page, request }) => {
  const name = `过期候选${stamp}`;
  const created = await request.post(`/api/story/entities?project_id=${project}`, {
    data: { kind: 'character', name, summary: `原说明${stamp}` },
  });
  expect(created.status(), await created.text()).toBe(200);
  const entity = await created.json();

  const staged = await request.post(`/api/story/proposals?project_id=${project}`, {
    data: {
      kind: 'material_update',
      payload: {
        entity_id: entity.id,
        changes: { summary: `候选说明${stamp}` },
        reason: '整理',
        expected_revision_id: entity.revision_id,
      },
      source_revision: entity.revision_id,
    },
  });
  expect(staged.status(), await staged.text()).toBe(200);

  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await openStoryPanel(page);
  await page.getByRole('treeitem', { name, exact: true }).click();
  await expect(page.getByTestId('material-candidates')).toBeVisible();

  // 作者在预览之后手改了这一条：版本推进，候选这一版就过期了。
  // 候选区可见时预览仍可能在请求中；先确认旧值已呈现，才能制造“预览后”的修改。
  await expect(page.getByTestId('material-candidates')).toContainText(`原说明${stamp}`);
  await expect(page.getByTestId('material-candidates').getByRole('button', { name: '采用所选' })).toBeEnabled();
  const patched = await request.patch(`/api/story/entities/${entity.id}?project_id=${project}`, {
    data: { summary: '作者后改的', expected_revision_id: entity.revision_id },
  });
  expect(patched.status(), await patched.text()).toBe(200);

  await page.getByTestId('material-candidates').getByRole('button', { name: '采用所选' }).click();

  await expect(page.getByTestId('material-candidates').getByRole('alert')).toContainText('已过期');
  const after = await (await request.get(`/api/story/entities/${entity.id}?project_id=${project}`)).json();
  expect(after.summary).toBe('作者后改的');
});


test('拒绝候选与按建议建字段：拒绝只改状态，建字段只是定义', async ({ page, request }) => {
  const name = `候选决定${stamp}`;
  const type = (await (
    await request.post(`/api/story/materials/types?project_id=${project}`, {
      data: { label: `决定类型${stamp}`, base_kind: 'organization' },
    })
  ).json()) as { id: string };
  const entry = (await (
    await request.post(`/api/story/materials/?project_id=${project}`, {
      data: { type_id: type.id, name, summary: '原简介' },
    })
  ).json()) as { id: string; revision_id: string };

  const staged = await request.post(`/api/story/proposals?project_id=${project}`, {
    data: {
      kind: 'material_update',
      payload: {
        entity_id: entry.id,
        changes: {
          summary: `候选简介${stamp}`,
          new_attribute_suggestions: [{ name: `出身${stamp}`, kind: 'text', note: '建议' }],
        },
        reason: '整理',
        expected_revision_id: entry.revision_id,
      },
      source_revision: entry.revision_id,
    },
  });
  expect(staged.status(), await staged.text()).toBe(200);
  const proposal = await staged.json();

  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await openStoryPanel(page);
  await page.getByRole('treeitem', { name, exact: true }).click();

  const section = page.getByTestId('material-candidates');
  await expect(section).toBeVisible();

  // 建议逐条建字段：建到**这个作者类型**上，只是定义。
  await section.getByLabel(`把建议出身${stamp}建成字段`).click();
  await expect
    .poll(async () => {
      const fields = (await (
        await request.get(
          `/api/story/materials/fields?project_id=${project}&type_key=${type.id}`,
        )
      ).json()) as { fields: Array<{ label: string }> };
      return fields.fields.some((row) => row.label === `出身${stamp}`);
    })
    .toBe(true);

  // 拒绝这条候选：只改状态，资料一字不动。
  await section.getByRole('button', { name: '拒绝这条候选' }).click();
  await expect(section).toContainText('已拒绝这条候选');
  await expect
    .poll(async () => {
      const rows = (await (
        await request.get(`/api/story/proposals?project_id=${project}`)
      ).json()) as { proposals: Array<{ id: string; status: string }> };
      return rows.proposals.find((row) => row.id === proposal.id)?.status;
    })
    .toBe('rejected');
  const after = await (
    await request.get(`/api/story/entities/${entry.id}?project_id=${project}`)
  ).json();
  expect((after as { summary: string }).summary).toBe('原简介');
});
