import { expect, test, type Page } from '@playwright/test';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';
import { selectAndSwitchProject } from './project-switcher';

/**
 * 蓝图工作副本的恢复链（B14）：作者打的字不许在刷新/切范围/来回导航里丢，
 * 也不许因为「恢复」在外壳上留下任何服务端写入。
 *
 * 本地稿是**本地**的：这里断言的重点一半在界面上（文字还在、提示如实），
 * 一半在服务端（规划 hash 与采用版本一个字节没动）。
 */

let project = '';

test.beforeEach(async ({ request }) => {
  await ensureExistingStoryWorkspace(request);
  project = (await (await request.get('/api/config')).json()).story.projectId;
});

function stamp(info: import('@playwright/test').TestInfo) {
  return info.testId.replace(/[^A-Za-z0-9]/g, '').slice(-8);
}

async function openBlueprintSection(page: Page) {
  if (await page.getByTestId('blueprint-workspace').isVisible().catch(() => false)) return;
  const buttons = page.getByRole('button', { name: '蓝图', exact: true });
  const count = await buttons.count();
  for (let index = 0; index < count; index += 1) {
    const button = buttons.nth(index);
    if (await button.isVisible()) {
      await button.click();
      break;
    }
  }
  await expect(page.getByTestId('blueprint-workspace')).toBeVisible();
}

async function currentBlueprint(
  request: import('@playwright/test').APIRequestContext,
  scopeKey: string,
  projectId = project,
) {
  const response = await request.get(`/api/story/blueprints/current?scope_key=${scopeKey}&project_id=${projectId}`);
  expect(response.status()).toBe(200);
  return (await response.json()) as Record<string, unknown>;
}

test('刷新后未保存的蓝图文字还在，且服务端没有任何写入', async ({ page, request }) => {
  const suffix = stamp(test.info());
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await openBlueprintSection(page);

  const before = await currentBlueprint(request, 'book');

  await page.getByRole('button', { name: '全书设定', exact: true }).click();
  const typed = `刷新前写了一半的全书蓝图-${suffix}`;
  await page.getByRole('textbox', { name: '创作前提' }).fill(typed);
  // 本地镜像有 600ms 防抖：等它落盘再刷新，否则测的是「手比防抖快」。
  await expect(page.getByText('本机已记下', { exact:true })).toBeVisible();

  await page.reload();
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await openBlueprintSection(page);

  await expect(page.getByText('已恢复你上次未保存的蓝图草稿。')).toBeVisible();
  await page.getByRole('button', { name: '全书设定', exact: true }).click();
  await expect(page.getByRole('textbox', { name: '创作前提' })).toHaveValue(typed);

  // 恢复是本地行为：服务端规划版本与采用版本都没变。
  const after = await currentBlueprint(request, 'book');
  expect(after.content_hash).toBe(before.content_hash);
  expect(after.adopted_revision_id).toBe(before.adopted_revision_id);
});

test('关闭页面后重新打开仍恢复未保存的蓝图文字', async ({ page, request }) => {
  const suffix = stamp(test.info());
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await openBlueprintSection(page);

  const before = await currentBlueprint(request, 'book');
  const typed = `关页前留下的全书蓝图-${suffix}`;
  await page.getByRole('button', { name: '全书设定', exact: true }).click();
  await page.getByRole('textbox', { name: '创作前提' }).fill(typed);
  await expect(page.getByText('本机已记下', { exact:true })).toBeVisible();

  const context = page.context();
  await page.close();
  const reopened = await context.newPage();
  await reopened.setViewportSize({ width: 1280, height: 720 });
  await reopened.goto('/');
  await expect(reopened.getByTestId('workspace-status')).toBeVisible();
  await openBlueprintSection(reopened);

  await expect(reopened.getByText('已恢复你上次未保存的蓝图草稿。')).toBeVisible();
  await reopened.getByRole('button', { name: '全书设定', exact: true }).click();
  await expect(reopened.getByRole('textbox', { name: '创作前提' })).toHaveValue(typed);
  const after = await currentBlueprint(request, 'book');
  expect(after.content_hash).toBe(before.content_hash);
  expect(after.adopted_revision_id).toBe(before.adopted_revision_id);
});

test('切到另一章再切回来，本章未保存稿仍在，且不串到别的章', async ({ page, request }) => {
  const suffix = stamp(test.info());
  const first = `恢复甲-${suffix}`;
  const second = `恢复乙-${suffix}`;
  for (const title of [first, second]) {
    const created = await request.post(`/api/story/chapters?project_id=${project}`, {
      data: { note_path: `章节/${title}.md`, title, content: `# ${title}\n\n雾从河面升起。\n`, status: 'drafting' },
    });
    expect(created.status()).toBe(200);
  }

  await page.setViewportSize({ width: 1280, height: 720 });
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await openBlueprintSection(page);

  // 甲章：写一半，不保存。
  await page.getByRole('region',{ name:'章节目录' }).getByRole('button', { name: first, exact: true }).click();
  await expect(page.getByRole('heading', { name: '章节蓝图' })).toBeVisible();
  const typed = `甲章未保存的走向-${suffix}`;
  await page.getByRole('textbox', { name: '这一章会发生什么' }).fill(typed);
  await expect(page.getByText('本机已记下', { exact:true })).toBeVisible();

  // 乙章：自己那一格是干净的，甲的字不许串进来。
  await page.getByRole('region',{ name:'章节目录' }).getByRole('button', { name: second, exact: true }).click();
  await expect(page.getByRole('heading', { name: '章节蓝图' })).toBeVisible();
  await expect(page.getByRole('textbox', { name: '这一章会发生什么' })).toHaveValue('');

  // 回甲章：文字还在（本地草稿按作用域各自保管）。
  await page.getByRole('region',{ name:'章节目录' }).getByRole('button', { name: first, exact: true }).click();
  await expect(page.getByRole('heading', { name: '章节蓝图' })).toBeVisible();
  await expect(page.getByRole('textbox', { name: '这一章会发生什么' })).toHaveValue(typed);
});

test('切项目时蓝图未保存字仍留在原项目，另一项目保持独立', async ({ page, request }) => {
  const suffix = stamp(test.info());
  const originalName = `蓝图恢复原项目-${suffix}`;
  const otherName = `蓝图恢复另一项目-${suffix}`;
  const originalProjectId = `pw-original-${suffix.toLowerCase()}-${Date.now().toString(36)}`;
  const otherProjectId = `pw-${suffix.toLowerCase()}-${Date.now().toString(36)}`;

  const original = await request.post('/api/story/projects', {
    data: { project_id: originalProjectId, name: originalName },
  });
  expect(original.status()).toBe(200);
  const created = await request.post('/api/story/projects', {
    data: { project_id: otherProjectId, name: otherName },
  });
  expect(created.status()).toBe(200);

  await page.setViewportSize({ width: 1280, height: 720 });
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await page.getByRole('button', { name: '切换项目' }).click();
  const initialSwitcher = page.getByTestId('project-switcher');
  await expect(initialSwitcher).toBeVisible();
  await selectAndSwitchProject(page, originalName);
  await expect(page.getByTestId('workspace-status')).toContainText(originalProjectId);
  await openBlueprintSection(page);
  await page.getByRole('button', { name: '全书设定', exact: true }).click();

  const typed = `切项目之前写下的全书蓝图-${suffix}`;
  await page.getByRole('textbox', { name: '创作前提' }).fill(typed);
  // 等本地恢复镜像落下，切项目验证的是保存路径，不是碰巧还在内存中的输入事件。
  await expect(page.getByText('本机已记下', { exact:true })).toBeVisible();

  await page.getByRole('button', { name: '切换项目' }).click();
  const switcher = page.getByTestId('project-switcher');
  await expect(switcher).toBeVisible();
  await selectAndSwitchProject(page, otherName);
  await expect(page.getByTestId('workspace-status')).toContainText(otherProjectId);
  await openBlueprintSection(page);
  await page.getByRole('button', { name: '全书设定', exact: true }).click();
  await expect(page.getByRole('textbox', { name: '创作前提' })).toHaveValue('');

  await page.getByRole('button', { name: '切换项目' }).click();
  const returnSwitcher = page.getByTestId('project-switcher');
  await expect(returnSwitcher).toBeVisible();
  await selectAndSwitchProject(page, originalName);
  await expect(page.getByTestId('workspace-status')).toContainText(originalProjectId);
  await openBlueprintSection(page);
  await page.getByRole('button', { name: '全书设定', exact: true }).click();
  await expect(page.getByRole('textbox', { name: '创作前提' })).toHaveValue(typed);

  // 清掉本用例创建的具名项目；测试过程始终只使用 Playwright 的临时 vault。
  const removed = await request.delete(`/api/story/projects/${encodeURIComponent(otherProjectId)}`, {
    data: { confirm: true },
  });
  expect(removed.status()).toBe(200);
  const removedOriginal = await request.delete(`/api/story/projects/${encodeURIComponent(originalProjectId)}`, {
    data: { confirm: true },
  });
  expect(removedOriginal.status()).toBe(200);
});

test('服务端先采用新蓝图时拒收旧基线保存，但本地作者稿保留并可比较', async ({ page, request }) => {
  const suffix = stamp(test.info());
  const conflictProjectId = `pw-conflict-${suffix.toLowerCase()}-${Date.now().toString(36)}`;
  const conflictProjectName = `蓝图冲突隔离-${suffix}`;
  const createdProject = await request.post('/api/story/projects', {
    data: { project_id: conflictProjectId, name: conflictProjectName },
  });
  expect(createdProject.status()).toBe(200);
  const currentResponse = await request.get(
    `/api/story/blueprints/current?scope_key=book&project_id=${conflictProjectId}`,
  );
  expect(currentResponse.status()).toBe(200);
  const before = await currentResponse.json() as {
    content: Record<string, unknown>;
    content_hash: string;
    adopted_revision_id: string | null;
    target_ref: { book_revision_id: string | null };
  };
  const localText = `冲突后仍留在本地的内容-${suffix}`;
  const serverText = `另一入口已采用的内容-${suffix}`;

  try {
    await page.setViewportSize({ width: 1280, height: 720 });
    await page.goto('/');
    await expect(page.getByTestId('workspace-status')).toBeVisible();
    await page.getByRole('button', { name: '切换项目' }).click();
    await selectAndSwitchProject(page, conflictProjectName);
    await expect(page.getByTestId('workspace-status')).toContainText(conflictProjectId);
    await openBlueprintSection(page);
    await page.getByRole('button', { name: '全书设定', exact: true }).click();
    await page.getByRole('textbox', { name: '创作前提' }).fill(localText);
    await expect(page.getByText('本机已记下', { exact:true })).toBeVisible();

    const competing = await request.post(`/api/story/blueprints/drafts?project_id=${conflictProjectId}`, {
      data: {
        scope_key: 'book',
        content: { ...before.content, premise: serverText },
        base_content_hash: before.content_hash,
        base_adopted_revision_id: before.adopted_revision_id,
        base_book_revision_id: before.target_ref.book_revision_id,
        operation_id: `pw-conflict-save-${suffix}`,
      },
    });
    expect(competing.status()).toBe(200);
    const draft = await competing.json() as { draft_id: string; revision: number };
    const adopted = await request.post(`/api/story/blueprints/adopt?project_id=${conflictProjectId}`, {
      data: {
        draft_id: draft.draft_id,
        expected_draft_revision: draft.revision,
        expected_current_hash: before.content_hash,
        expected_adopted_revision_id: before.adopted_revision_id,
        operation_id: `pw-conflict-adopt-${suffix}`,
      },
    });
    expect(adopted.status()).toBe(200);

    await page.getByRole('button', { name: '保存草稿' }).click();
    await expect(page.getByRole('status').filter({ hasText: /未能保存.*蓝图已更新.*你的修改还在本机/ })).toBeVisible();
    await expect(page.getByRole('textbox', { name: '创作前提' })).toHaveValue(localText);

    await page.reload();
    await expect(page.getByTestId('workspace-status')).toBeVisible();
    if (!(await page.getByTestId('workspace-status').innerText()).includes(conflictProjectId)) {
      await page.getByRole('button', { name: '切换项目' }).click();
      await selectAndSwitchProject(page, conflictProjectName);
      await expect(page.getByTestId('workspace-status')).toContainText(conflictProjectId);
    }
    await openBlueprintSection(page);
    await expect(page.getByTestId('blueprint-base-moved')).toBeVisible();
    await page.getByRole('button', { name: '全书设定', exact: true }).click();
    await expect(page.getByRole('textbox', { name: '创作前提' })).toHaveValue(localText);
    await page.getByRole('button', { name: '比较当前版本' }).click();
    await expect(page.getByTestId('blueprint-base-compare')).toContainText(serverText);
    await expect(page.getByTestId('blueprint-base-compare')).toContainText(localText);
  } finally {
    const removed = await request.delete(`/api/story/projects/${encodeURIComponent(conflictProjectId)}`, {
      data: { confirm: true },
    });
    expect(removed.status()).toBe(200);
  }
});

test('旧 API 更新章节目标后拒收旧蓝图基线，并保留本地文字供比较和重建', async ({ page, request }) => {
  const suffix = stamp(test.info());
  const projectId = `pw-legacy-target-${suffix.toLowerCase()}-${Date.now().toString(36)}`;
  const projectName = `旧目标更新隔离-${suffix}`;
  const projectResponse = await request.post('/api/story/projects', {
    data: { project_id: projectId, name: projectName },
  });
  expect(projectResponse.status()).toBe(200);

  try {
    const title = `旧接口目标更新章-${suffix}`;
    const createdResponse = await request.post(`/api/story/chapters?project_id=${projectId}`, {
      data: {
        note_path: `章节/${title}.md`,
        title,
        content: `# ${title}\n\n目标冲突验收。\n`,
        status: 'drafting',
      },
    });
    expect(createdResponse.status()).toBe(200);
    const chapter = await createdResponse.json() as { id: string; updated_at: string };
    const scopeKey = `chapter:${chapter.id}`;
    const initial = await currentBlueprint(request, scopeKey, projectId);
    const initialHash = initial.content_hash;

    await page.setViewportSize({ width: 1280, height: 720 });
    await page.goto('/');
    await expect(page.getByTestId('workspace-status')).toBeVisible();
    if (!(await page.getByTestId('workspace-status').innerText()).includes(projectId)) {
      await page.getByRole('button', { name: '切换项目' }).click();
      await selectAndSwitchProject(page, projectName);
      await expect(page.getByTestId('workspace-status')).toContainText(projectId);
    }
    await openBlueprintSection(page);
    const chapterButton = page.getByRole('region',{ name:'章节目录' }).getByRole('button', { name: title, exact: true });
    await expect(chapterButton).toBeVisible();
    await chapterButton.click();
    await expect(page.getByRole('heading', { name: '章节蓝图' })).toBeVisible();
    await page.getByText('展开章纲', { exact: true }).click();

    const localText = `旧目标更新期间留下的作者稿-${suffix}`;
    const serverText = `旧 API 已更新的章节目标-${suffix}`;
    await page.getByRole('textbox', { name: '本章目的' }).fill(localText);
    await expect(page.getByText('本机已记下', { exact:true })).toBeVisible();

    // 走旧章节 API 更新 chapter.contract；蓝图页持有的目标 hash 仍是更新前快照。
    const changedTarget = await request.patch(`/api/story/chapters/${chapter.id}?project_id=${projectId}`, {
      data: {
        expected_updated_at: chapter.updated_at,
        contract: {
          goals: [{ id: 'legacy-goal', text: serverText }],
          blueprint: {
            purpose: serverText,
            direction: '从旧 API 更新章节目标',
          },
        },
      },
    });
    expect(changedTarget.status(), await changedTarget.text()).toBe(200);
    const moved = await currentBlueprint(request, scopeKey, projectId);
    expect(moved.content_hash).not.toBe(initialHash);
    expect((moved.content as Record<string, unknown>).purpose).toBe(serverText);

    await page.getByRole('button', { name: '保存草稿' }).click();
    await expect(page.getByRole('status').filter({ hasText: /未能保存.*蓝图已更新.*你的修改还在本机/ })).toBeVisible();
    await expect(page.getByRole('textbox', { name: '本章目的' })).toHaveValue(localText);

    await page.reload();
    await expect(page.getByTestId('workspace-status')).toBeVisible();
    if (!(await page.getByTestId('workspace-status').innerText()).includes(projectId)) {
      await page.getByRole('button', { name: '切换项目' }).click();
      await selectAndSwitchProject(page, projectName);
      await expect(page.getByTestId('workspace-status')).toContainText(projectId);
    }
    await openBlueprintSection(page);
    await page.getByRole('region',{ name:'章节目录' }).getByRole('button', { name: title, exact: true }).click();
    await expect(page.getByTestId('blueprint-base-moved')).toBeVisible();
    await page.getByText('展开章纲', { exact: true }).click();
    await expect(page.getByRole('textbox', { name: '本章目的' })).toHaveValue(localText);
    await page.getByRole('button', { name: '比较当前版本' }).click();
    await expect(page.getByTestId('blueprint-base-compare')).toContainText(serverText);
    await expect(page.getByTestId('blueprint-base-compare')).toContainText(localText);
  } finally {
    const deleted = await request.delete(`/api/story/projects/${encodeURIComponent(projectId)}`, {
      data: { confirm: true },
    });
    expect(deleted.status()).toBe(200);
  }
});

test('本章保存回执迟到时，另一章的未保存文字仍按作用域保留', async ({ page, request }) => {
  const suffix = stamp(test.info());
  const first = `迟到回执甲章-${suffix}`;
  const second = `迟到回执乙章-${suffix}`;
  for (const title of [first, second]) {
    const created = await request.post(`/api/story/chapters?project_id=${project}`, {
      data: { note_path: `章节/${title}.md`, title, content: `# ${title}\n\n回执测试。\n`, status: 'drafting' },
    });
    expect(created.status()).toBe(200);
  }

  await page.setViewportSize({ width: 1280, height: 720 });
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await openBlueprintSection(page);
  await expect(page.getByRole('region',{ name:'章节目录' }).getByRole('button', { name: first, exact: true })).toBeVisible();
  await page.getByRole('region',{ name:'章节目录' }).getByRole('button', { name: first, exact: true }).click();
  await expect(page.getByRole('heading', { name: '章节蓝图' })).toBeVisible();

  const firstText = `甲章已送存的文字-${suffix}`;
  const secondText = `乙章正在写的文字-${suffix}`;
  await page.getByRole('textbox', { name: '这一章会发生什么' }).fill(firstText);
  await expect(page.getByText('本机已记下', { exact:true })).toBeVisible();

  let markServerWrite!: () => void;
  let releaseAck!: () => void;
  const serverWrite = new Promise<void>((resolve) => { markServerWrite = resolve; });
  const ackGate = new Promise<void>((resolve) => { releaseAck = resolve; });
  let postCount = 0;
  await page.route((url) => url.pathname === '/api/story/blueprints/drafts', async (route) => {
    if (route.request().method() !== 'POST') {
      await route.continue();
      return;
    }
    postCount += 1;
    const response = await route.fetch();
    markServerWrite();
    await ackGate;
    await route.fulfill({ response });
  });

  try {
    await page.getByRole('button', { name: '保存草稿' }).click();
    await serverWrite;

    // 第一章的输入在保存中禁用；作者离开该范围，继续写另一章。
    await page.getByRole('region',{ name:'章节目录' }).getByRole('button', { name: second, exact: true }).click();
    await expect(page.getByRole('heading', { name: '章节蓝图' })).toBeVisible();
    await page.getByRole('textbox', { name: '这一章会发生什么' }).fill(secondText);
    await expect(page.getByText('本机已记下', { exact:true })).toBeVisible();

    releaseAck();
    await expect(page.getByRole('textbox', { name: '这一章会发生什么' })).toHaveValue(secondText);
    expect(postCount).toBe(1);

    await page.getByRole('region',{ name:'章节目录' }).getByRole('button', { name: first, exact: true }).click();
    await expect(page.getByRole('heading', { name: '章节蓝图' })).toBeVisible();
    await expect(page.getByRole('textbox', { name: '这一章会发生什么' })).toHaveValue(firstText);
  } finally {
    releaseAck();
  }
});

test('建章 POST 已落地但回执丢失时只读核对原 operation，不盲重发', async ({ page, request }) => {
  const suffix = stamp(test.info());
  const title = `回执丢失建章-${suffix}`;
  let chapterPosts = 0;
  let operationReads = 0;

  page.on('request', (browserRequest) => {
    const url = new URL(browserRequest.url());
    if (browserRequest.method() === 'POST' && url.pathname === '/api/story/chapters') chapterPosts += 1;
    if (browserRequest.method() === 'GET' && url.pathname.startsWith('/api/documents/operations/')) {
      operationReads += 1;
    }
  });
  await page.route((url) => url.pathname === '/api/story/chapters', async (route) => {
    const landed = await route.fetch();
    expect(landed.status()).toBe(200);
    // 后端完成创建，但浏览器没有收到 POST 回包，模拟真实的 unknown outcome。
    await route.abort('failed');
  });

  await page.setViewportSize({ width: 1280, height: 720 });
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await openBlueprintSection(page);
  await page.getByTestId('blueprint-workspace').getByRole('button', { name: '新建章节', exact: true }).click();
  await page.getByRole('textbox', { name: '新建章节标题' }).fill(title);
  await page.getByRole('button', { name: '新建章节并打开蓝图' }).click();

  await expect(page.getByRole('status').filter({ hasText: '已确认章节创建成功' })).toBeVisible();
  await expect(page.getByRole('heading', { name: '章节蓝图' })).toBeVisible();
  expect(chapterPosts).toBe(1);
  expect(operationReads).toBe(1);

  const chaptersResponse = await request.get(`/api/story/chapters?project_id=${project}`);
  expect(chaptersResponse.status()).toBe(200);
  const chapters = (await chaptersResponse.json()).chapters as { title: string }[];
  expect(chapters.filter((chapter) => chapter.title === title)).toHaveLength(1);
});

test('移除已删除资料引用先改本地副本，保存后仍需作者明确采用', async ({ page, request }) => {
  const suffix = stamp(test.info());
  const projectId = `pw-missing-ref-${suffix.toLowerCase()}-${Date.now().toString(36)}`;
  const projectName = `缺失引用隔离-${suffix}`;
  const createdProject = await request.post('/api/story/projects', {
    data: { project_id: projectId, name: projectName },
  });
  expect(createdProject.status()).toBe(200);

  try {
    const entityResponse = await request.post(`/api/story/entities?project_id=${projectId}`, {
      data: { kind: 'character', name: `待删除资料-${suffix}`, summary: '', aliases: [] },
    });
    expect(entityResponse.status()).toBe(200);
    const entity = await entityResponse.json() as { id: string; revision_id: string; updated_at: string };

    const initial = await currentBlueprint(request, 'book', projectId) as {
      content: Record<string, unknown>;
      content_hash: string;
      adopted_revision_id: string | null;
      target_ref: { book_revision_id: string | null };
    };
    const saved = await request.post(`/api/story/blueprints/drafts?project_id=${projectId}`, {
      data: {
        scope_key: 'book',
        content: { ...initial.content, references: [{ kind: 'entity', id: entity.id }] },
        base_content_hash: initial.content_hash,
        base_adopted_revision_id: initial.adopted_revision_id,
        base_book_revision_id: initial.target_ref.book_revision_id,
        operation_id: `pw-missing-ref-seed-${suffix}`,
      },
    });
    expect(saved.status()).toBe(200);
    const savedDraft = await saved.json() as { draft_id: string; revision: number };
    const adopted = await request.post(`/api/story/blueprints/adopt?project_id=${projectId}`, {
      data: {
        draft_id: savedDraft.draft_id,
        expected_draft_revision: savedDraft.revision,
        expected_current_hash: initial.content_hash,
        expected_adopted_revision_id: initial.adopted_revision_id,
        operation_id: `pw-missing-ref-seed-adopt-${suffix}`,
      },
    });
    expect(adopted.status()).toBe(200);
    const adoptedReceipt = await adopted.json() as { revision_id: string };
    const before = await currentBlueprint(request, 'book', projectId) as {
      content_hash: string;
      adopted_revision_id: string | null;
    };
    expect(before.adopted_revision_id).toBe(adoptedReceipt.revision_id);

    const deleted = await request.delete(`/api/story/entities/${entity.id}?project_id=${projectId}`, {
      data: {
        confirm: true,
        expected_revision_id: entity.revision_id,
        expected_updated_at: entity.updated_at,
      },
    });
    expect(deleted.status()).toBe(200);

    await page.setViewportSize({ width: 1280, height: 720 });
    await page.goto('/');
    await expect(page.getByTestId('workspace-status')).toBeVisible();
    await page.getByRole('button', { name: '切换项目' }).click();
    await selectAndSwitchProject(page, projectName);
    await expect(page.getByTestId('workspace-status')).toContainText(projectId);
    await openBlueprintSection(page);
    const missingReference = `已删除（缺失）：${entity.id}`;
    await page.getByRole('button', { name: '全书设定', exact: true }).click();
    await expect(page.getByText(missingReference)).toBeVisible();
    const removeMissingReference = page.getByRole('button', { name: '移除缺失引用' });
    await expect(removeMissingReference).toBeVisible({ timeout: 4_000 });
    await removeMissingReference.click();
    await expect(page.getByText(missingReference)).toHaveCount(0);
    await expect(page.getByTestId('blueprint-editor').getByText(/未保存修改|本机已记下/)).toBeVisible();

    // 移除按钮只更新工作副本；尚未保存时服务端当前版本逐字不变。
    const afterLocalRemoval = await currentBlueprint(request, 'book', projectId);
    expect(afterLocalRemoval.content_hash).toBe(before.content_hash);
    expect(afterLocalRemoval.adopted_revision_id).toBe(adoptedReceipt.revision_id);

    await page.getByRole('button', { name: '保存草稿' }).click();
    await expect(page.getByText('草稿已保存', { exact: true })).toBeVisible();
    const afterSave = await currentBlueprint(request, 'book', projectId) as {
      content: { references: { kind: string; id: string }[] };
      content_hash: string;
    };
    expect(afterSave.content_hash).toBe(before.content_hash);
    expect(afterSave.content.references).toEqual([{ kind: 'entity', id: entity.id }]);

    await page.getByRole('button', { name: '核对并采用' }).click();
    await page.getByRole('button', { name: '采用这版' }).click();
    await expect(page.getByRole('status').filter({ hasText: '已采用' })).toBeVisible();
    const afterAdoption = await currentBlueprint(request, 'book', projectId) as {
      content: { references: { kind: string; id: string }[] };
      content_hash: string;
    };
    expect(afterAdoption.content_hash).not.toBe(before.content_hash);
    expect(afterAdoption.content.references).toEqual([]);
  } finally {
    const removed = await request.delete(`/api/story/projects/${encodeURIComponent(projectId)}`, {
      data: { confirm: true },
    });
    expect(removed.status()).toBe(200);
  }
});
