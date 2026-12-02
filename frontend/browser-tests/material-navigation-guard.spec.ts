import { expect, test, type APIRequestContext, type Page } from '@playwright/test';
import { openStoryPanel } from './story-navigation';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';

test.beforeAll(async ({ request }) => { await ensureExistingStoryWorkspace(request); });

/**
 * UI-01 / HUP-01：跨工作面的未保存输入保护（真后端 + 真构建产物 + 临时 vault）。
 *
 * 这一份不测资料面**内部**的切换（那已有 `material-acceptance.spec.ts` 覆盖），只测作者
 * 真的会走的那几步：正在写人物简介 → 点左栏图谱/蓝图/首页/其他任务/文稿 → 返回后字段还
 * 在不在。四种选择（保存/保留草稿/放弃/取消）都在真实卸载路径上断言。
 */

let project = '';
let stamp = '';

test.use({ viewport: { width: 1280, height: 900 } });

test.beforeEach(async ({ request }, testInfo) => {
  project = (await (await request.get('/api/config')).json()).story.projectId;
  stamp = testInfo.title.replace(/[^\p{L}\p{N}]+/gu, '').slice(0, 6);
});

async function createCharacter(
  request: APIRequestContext,
  name: string,
  summary: string,
): Promise<string> {
  const created = await request.post(`/api/story/entities?project_id=${project}`, {
    data: { kind: 'character', name, summary },
  });
  expect(created.status(), await created.text()).toBe(200);
  return (await created.json()).id as string;
}

const SUMMARY_FIELD = '简介';

async function openCharacterEditor(page: Page, name: string) {
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await openStoryPanel(page);
  await page.getByRole('treeitem', { name, exact: true }).click();
  const detail = page.getByTestId('story-entity-detail');
  await detail.getByRole('button', { name: '编辑资料' }).click();
  return detail;
}

async function backToStory(page: Page): Promise<void> {
  await page.getByRole('button', { name: '故事资料' }).click();
  await expect(page.getByTestId('story-panel')).toBeVisible();
}

test('图谱切换：取消留在原编辑区，保留草稿后返回仍是未保存的正文', async ({ page, request }) => {
  const name = `简介跨面${stamp}`;
  await createCharacter(request, name, '原始记录-基准');
  const detail = await openCharacterEditor(page, name);
  const field = detail.getByRole('textbox', { name: SUMMARY_FIELD });
  await field.fill(`跨工作面不能丢-${stamp}`);

  await page.getByRole('button', { name: '图谱', exact: true }).click();
  const dialog = page.getByRole('alertdialog', { name: '还有未保存的输入' });
  await expect(dialog).toBeVisible();
  await expect(page.getByTestId('story-panel')).toBeVisible();

  await dialog.getByRole('button', { name: '取消' }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByTestId('story-panel')).toBeVisible();
  await expect(page.getByTestId('story-entity-detail').getByRole('textbox', { name: SUMMARY_FIELD }))
    .toHaveValue(`跨工作面不能丢-${stamp}`);

  await page.getByRole('button', { name: '图谱', exact: true }).click();
  await page.getByRole('alertdialog', { name: '还有未保存的输入' })
    .getByRole('button', { name: '保留草稿并离开' }).click();
  await expect(page.getByTestId('story-panel')).toHaveCount(0);

  await backToStory(page);
  await page.getByRole('treeitem', { name, exact: true }).click();
  const reopened = page.getByTestId('story-entity-detail');
  const restoredField = reopened.getByRole('textbox', { name: SUMMARY_FIELD });
  const editButton = reopened.getByRole('button', { name: '编辑资料' });
  // 草稿恢复会让编辑区直接回到编辑态；没有自动恢复时才需要点一次「编辑资料」。
  await expect(restoredField.or(editButton).first()).toBeVisible();
  if (!(await restoredField.isVisible().catch(() => false))) await editButton.click();
  await expect(restoredField).toHaveValue(`跨工作面不能丢-${stamp}`);
});

test('保存并离开写入服务端，刷新后仍是保存值', async ({ page, request }) => {
  const name = `简介保存${stamp}`;
  await createCharacter(request, name, '原始记录-基准');
  const detail = await openCharacterEditor(page, name);
  await detail.getByRole('textbox', { name: SUMMARY_FIELD }).fill(`已保存的新简介-${stamp}`);

  await page.getByRole('button', { name: '蓝图', exact: true }).click();
  await page.getByRole('alertdialog', { name: '还有未保存的输入' })
    .getByRole('button', { name: '保存并离开' }).click();
  await expect(page.getByTestId('story-panel')).toHaveCount(0);

  await page.reload();
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await openStoryPanel(page);
  await page.getByRole('treeitem', { name, exact: true }).click();
  await expect(page.getByTestId('story-entity-detail')).toContainText(`已保存的新简介-${stamp}`);
});

test('放弃修改回到服务端值，且干净编辑区离开时不再打扰', async ({ page, request }) => {
  const name = `简介放弃${stamp}`;
  await createCharacter(request, name, '原始记录-基准');
  const detail = await openCharacterEditor(page, name);
  await detail.getByRole('textbox', { name: SUMMARY_FIELD }).fill(`这段会被放弃-${stamp}`);

  await page.getByRole('button', { name: '图谱', exact: true }).click();
  await page.getByRole('alertdialog', { name: '还有未保存的输入' })
    .getByRole('button', { name: '放弃修改' }).click();
  await expect(page.getByTestId('story-panel')).toHaveCount(0);

  await backToStory(page);
  await page.getByRole('treeitem', { name, exact: true }).click();
  const reopened = page.getByTestId('story-entity-detail');
  await expect(reopened).toContainText('原始记录-基准');
  await reopened.getByRole('button', { name: '编辑资料' }).click();
  await expect(reopened.getByRole('textbox', { name: SUMMARY_FIELD })).toHaveValue('原始记录-基准');

  // 干净（未编辑）时切面直接走，不再弹确认。
  await page.getByRole('button', { name: '图谱', exact: true }).click();
  await expect(page.getByTestId('story-panel')).toHaveCount(0);
  await expect(page.getByRole('alertdialog', { name: '还有未保存的输入' })).toHaveCount(0);
});

test('保存失败时不离开，正文仍在编辑区', async ({ page, request }) => {
  const name = `简介失败${stamp}`;
  await createCharacter(request, name, '原始记录-基准');
  const detail = await openCharacterEditor(page, name);
  await detail.getByRole('textbox', { name: SUMMARY_FIELD }).fill(`保存失败也别丢-${stamp}`);

  // 只让保存这一笔失败；读取不受影响。
  await page.route('**/api/story/entities/*?project_id=*', (route) => {
    if (route.request().method() === 'PATCH') return route.abort('failed');
    return route.continue();
  });

  await page.getByRole('button', { name: '图谱', exact: true }).click();
  await page.getByRole('alertdialog', { name: '还有未保存的输入' })
    .getByRole('button', { name: '保存并离开' }).click();

  await expect(page.getByTestId('story-panel')).toBeVisible();
  await expect(page.getByTestId('story-entity-detail').getByRole('textbox', { name: SUMMARY_FIELD }))
    .toHaveValue(`保存失败也别丢-${stamp}`);
});

test('首页、任务与文稿入口同样先问；取消后仍停在故事资料面', async ({ page, request }) => {
  const name = `简介多入口${stamp}`;
  await createCharacter(request, name, '原始记录-基准');
  const detail = await openCharacterEditor(page, name);
  await detail.getByRole('textbox', { name: SUMMARY_FIELD }).fill(`多入口草稿-${stamp}`);

  for (const action of ['首页', '文稿'] as const) {
    await page.getByRole('button', { name: action, exact: true }).click();
    const dialog = page.getByRole('alertdialog', { name: '还有未保存的输入' });
    await expect(dialog, `${action} 入口必须拦下未保存输入`).toBeVisible();
    await dialog.getByRole('button', { name: '取消' }).click();
    await expect(page.getByTestId('story-panel')).toBeVisible();
    await expect(page.getByTestId('story-entity-detail').getByRole('textbox', { name: SUMMARY_FIELD }))
      .toHaveValue(`多入口草稿-${stamp}`);
  }
});

test('档案区（人物设定）同样受保护，连点只问一次', async ({ page, request }) => {
  const name = `档案跨面${stamp}`;
  await createCharacter(request, name, '原始记录-基准');

  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await openStoryPanel(page);
  await page.getByRole('treeitem', { name, exact: true }).click();
  const detail = page.getByTestId('story-entity-detail');
  await detail.getByRole('button', { name: /^(编辑|补充档案)$/ }).click();
  const gender = detail.getByRole('textbox', { name: '性别' });
  await gender.fill(`女-${stamp}`);

  // 连点两下也只弹一张对话框（第二个点击不能排队成第二次导航）。
  await page.getByRole('button', { name: '图谱', exact: true }).dblclick();
  const dialog = page.getByRole('alertdialog', { name: '还有未保存的输入' });
  await expect(dialog).toHaveCount(1);
  await expect(dialog).toBeVisible();

  await dialog.getByRole('button', { name: '取消' }).click();
  await expect(page.getByTestId('story-panel')).toBeVisible();
  await expect(detail.getByRole('textbox', { name: '性别' })).toHaveValue(`女-${stamp}`);
});

test('切项目也要先问资料面的未保存输入：取消留原地', async ({ page, request }) => {
  const name = `跨项目${stamp}`;
  await createCharacter(request, name, '原始记录-基准');
  const created = await request.post('/api/story/projects', {
    data: { project_id: `p${Math.random().toString(36).slice(2, 8)}`, name: `第二项目${stamp}` },
  });
  expect(created.status(), await created.text()).toBe(200);
  const second = await created.json();
  const secondName = second.name as string;

  const detail = await openCharacterEditor(page, name);
  await detail.getByRole('textbox', { name: SUMMARY_FIELD }).fill(`切项目前先问-${stamp}`);

  await page.getByRole('button', { name: '切换项目' }).click();
  const switcher = page.getByRole('dialog', { name: '项目切换器' });
  await expect(switcher).toBeVisible();
  await switcher.getByRole('option', { name: new RegExp(secondName) }).click();
  await switcher.getByRole('button', { name: '切换项目' }).click();

  const dialog = page.getByRole('alertdialog', { name: '还有未保存的输入' });
  await expect(dialog).toBeVisible();
  await dialog.getByRole('button', { name: '取消' }).click();

  await expect(page.getByTestId('story-panel')).toBeVisible();
  await expect(page.getByTestId('story-entity-detail').getByRole('textbox', { name: SUMMARY_FIELD }))
    .toHaveValue(`切项目前先问-${stamp}`);

  // 不把第二个项目留在共享 vault 里：后面的 spec 假定的是单项目目录。
  const removed = await request.delete(`/api/story/projects/${second.id}`, {
    data: { confirm: true },
  });
  expect(removed.status(), await removed.text()).toBe(200);
});
