import { expect, test } from '@playwright/test';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';
import { fillSidebarSearch } from './sidebar';

let project = '';

test.beforeEach(async ({ request }) => {
  // 临时 vault 里项目还没被认领时，`ProjectShell` 会挂出初始化弹窗挡住整个界面。
  // 全量跑时字母序靠前的 spec 会顺手认领它 —— 那是顺序依赖，单独跑这条就红。
  await ensureExistingStoryWorkspace(request);
  project = (await (await request.get('/api/config')).json()).story.projectId;
});

test('the conversation creates a three-document task, links its session, and reviews a manual summary', async ({
  page,
  request,
}) => {
  const tag = `zz-n02-${Date.now().toString(36)}`;
  const title = `线索核查 ${tag}`;
  const targetNames = [1, 2, 3].map((index) => `${tag}-${index}-章`);

  for (const name of targetNames) {
    const seeded = await request.post(`/api/notes/${encodeURIComponent(`${name}.md`)}?project_id=${project}`, {
      data: { content: `# ${name}\n需要在后文核实。\n`, if_absent: true, operation_id: `pw-n02-${name}` },
    });
    expect(seeded.status()).toBe(200);
  }

  const createdSession = await request.post(`/api/agent/sessions?project_id=${project}`, {
    data: { title },
  });
  expect(createdSession.status()).toBe(200);
  const session = await createdSession.json() as { id: string };

  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await fillSidebarSearch(page, title);
  const sessionRow = page.locator('#sidebar-task-list li').filter({ hasText: title });
  await expect(sessionRow).toHaveCount(1);
  await sessionRow.getByTestId('sidebar-task-select').click();
  await expect(page.getByTestId('stream-status')).toContainText('已连接');

  // 「多目标任务」收进了页头的「更多」菜单（Figma 101/102 页头只有 文稿 与 ⋯）。
  await page.getByRole('button', { name: '更多', exact: true }).click();
  await page.getByRole('menuitem', { name: '多目标任务' }).click();
  await page.getByRole('button', { name: '新建多目标任务' }).click();
  await page.getByLabel('多目标任务名称').fill(title);
  await page.getByLabel('搜索文稿目标').fill(tag);
  for (const name of targetNames) {
    await page.getByRole('checkbox', { name: new RegExp(name) }).check();
  }
  await page.getByRole('button', { name: '创建任务' }).click();
  await expect(page.getByRole('region', { name: '多目标任务' })).toContainText('任务已创建，并已关联当前会话');

  const targetRegion = page.getByRole('region', { name: '目标文稿' });
  for (const name of targetNames) await expect(targetRegion).toContainText(name);
  await expect(targetRegion).toContainText(title);

  const summary = '三份目标文稿都留下了待核实的线索，后续需要逐章回收。';
  await page.getByRole('textbox', { name: '任务摘要' }).fill(summary);
  await page.getByRole('button', { name: '保存待审摘要' }).click();
  const summaries = page.getByRole('region', { name: '任务摘要与决定' });
  await expect(summaries).toContainText('待审');
  await expect(summaries).toContainText(summary);
  await summaries.getByRole('button', { name: '接受为决定' }).click();
  await expect(summaries).toContainText('已接受');
  await expect(summaries).toContainText('作者决定');

  const taskPage = await (await request.get(`/api/agent/tasks?project_id=${project}&limit=50`)).json() as {
    tasks: Array<{ task_id: string; title: string; items: Array<{ target_id: string }>; sessions: Array<{ session_id: string }> }>;
  };
  const task = taskPage.tasks.find((row) => row.title === title);
  expect(task?.items).toHaveLength(3);
  expect(task?.sessions.map((link) => link.session_id)).toContain(session.id);

  const savedSummaries = await (await request.get(
    `/api/agent/tasks/${task?.task_id}/summaries?project_id=${project}`,
  )).json() as { summaries: Array<{ content_text: string; status: string }> };
  expect(savedSummaries.summaries[0]).toMatchObject({ content_text: summary, status: 'accepted' });
  const savedDecisions = await (await request.get(
    `/api/agent/tasks/${task?.task_id}/decisions?project_id=${project}`,
  )).json() as { decisions: Array<{ content_text: string; status: string }> };
  expect(savedDecisions.decisions[0]).toMatchObject({ content_text: summary, status: 'accepted' });

  for (const name of targetNames) {
    await page.getByRole('checkbox', { name: `加入批次：${name}` }).check();
  }
  await page.getByRole('button', { name: '创建批次' }).click();
  await expect(page.getByRole('region', { name: '执行批次' })).toContainText('待开始 · 0/3');
  const batchPage = await (await request.get(
    `/api/agent/tasks/${task?.task_id}/batches?project_id=${project}`,
  )).json() as { batches: Array<{ batch_id: string; control_version: number }> };
  const batch = batchPage.batches[0];
  expect(batch).toBeTruthy();
  const paused = await request.post(
    `/api/agent/tasks/${task?.task_id}/batches/${batch.batch_id}/pause?project_id=${project}`,
    { data: { request_id: `pw-pause-${tag}`, expected_control_version: batch.control_version } },
  );
  expect(paused.status()).toBe(200);

  await page.reload();
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await fillSidebarSearch(page, title);
  const resumedSessionRow = page.locator('#sidebar-task-list li').filter({ hasText: title });
  await expect(resumedSessionRow).toHaveCount(1);
  await resumedSessionRow.getByTestId('sidebar-task-select').click();
  await expect(page.getByTestId('stream-status')).toContainText('已连接');
  // 「多目标任务」收进了页头的「更多」菜单（Figma 101/102 页头只有 文稿 与 ⋯）。
  await page.getByRole('button', { name: '更多', exact: true }).click();
  await page.getByRole('menuitem', { name: '多目标任务' }).click();
  const batches = page.getByRole('region', { name: '执行批次' });
  await expect(batches).toContainText('已暂停 · 0/3');
  await batches.getByRole('button', { name: '继续批次' }).click();
  await expect(batches).toContainText('排队中 · 0/3');
});
