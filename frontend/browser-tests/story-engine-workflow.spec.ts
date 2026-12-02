import { expect, test, type APIRequestContext } from '@playwright/test';
import { openStoryPanel } from './story-navigation';

type Chapter = {
  id: string;
  note_path: string;
  current_revision_id: string;
  content_hash: string;
};

type Entity = { id: string; revision_id: string; summary: string };
type Workflow = { id: string; revision: number; batches: Array<{ id: string; status: string }> };
type Proposal = { id: string; status: string };

let project = '';
let suffix = '';

test.beforeEach(async ({ request }, testInfo) => {
  project = (await (await request.get('/api/config')).json()).story.projectId;
  suffix = `${testInfo.workerIndex}-${Date.now()}`;
});

async function responseJson<T>(response: Awaited<ReturnType<APIRequestContext['get']>>): Promise<T> {
  const body = await response.text();
  expect(response.status(), body).toBe(200);
  return JSON.parse(body) as T;
}

async function patchBatch(
  request: APIRequestContext,
  workflowId: string,
  batchId: string,
  revision: number,
  status: 'active' | 'completed',
  note: string,
): Promise<Workflow> {
  return responseJson<Workflow>(await request.patch(
    `/api/story/material-maintenance-workflows/${workflowId}/batches/${batchId}?project_id=${project}`,
    { data: { expected_revision: revision, status, note } },
  ));
}

async function seedChapterCandidate(
  request: APIRequestContext,
  options: { longPreview?: boolean } = {},
): Promise<{ chapter: Chapter; entity: Entity; workflow: Workflow; proposal: Proposal; nextSummary: string }> {
  const name = `同步资料-${suffix}`;
  const entity = await responseJson<Entity>(await request.post(`/api/story/entities?project_id=${project}`, {
    data: { kind: 'character', name, summary: `原始简介-${suffix}` },
  }));
  const quote = `示例人物在渡口确认密函仍在-${suffix}`;
  const chapterTitle = `章节同步验收-${suffix}`;
  const chapter = await responseJson<Chapter>(await request.post(`/api/story/chapters?project_id=${project}`, {
    data: {
      title: chapterTitle,
      note_path: `章节/${chapterTitle}.md`,
      content: `# ${chapterTitle}\n\n${quote}。\n`,
      status: 'planned',
    },
  }));
  let workflow = await responseJson<Workflow>(await request.post(
    `/api/story/material-maintenance-workflows?project_id=${project}`,
    { data: { kind: 'chapter_sync', chapter_id: chapter.id } },
  ));
  for (const batchId of ['b1', 'b2', 'b3']) {
    workflow = await patchBatch(request, workflow.id, batchId, workflow.revision, 'active', '开始核对冻结范围');
    workflow = await patchBatch(request, workflow.id, batchId, workflow.revision, 'completed', '已完成本阶段核对');
  }
  workflow = await patchBatch(request, workflow.id, 'b4', workflow.revision, 'active', '等待作者审阅章节候选');

  const nextSummary = options.longPreview
    ? `拟议的长简介-${suffix}。${'候选正文用于滚动预览与窄屏操作。'.repeat(180)}`
    : `密函已由示例人物妥善保管-${suffix}`;
  const staged = await request.post(`/api/story/changesets?project_id=${project}`, {
    headers: { 'Idempotency-Key': `story-engine-e2e-${suffix}` },
    data: {
      workflow_run_id: workflow.id,
      workflow_batch_id: 'b4',
      actions: [{
        action_id: 'update-summary',
        type: 'set_material_fields',
        entity_id: entity.id,
        core: { summary: nextSummary },
        evidence: [{
          source: chapter.note_path,
          chapter_id: chapter.id,
          revision_id: chapter.current_revision_id,
          content_hash: chapter.content_hash,
          locator: '章节正文',
          quote,
          start: chapterTitle.length + 4,
          end: chapterTitle.length + 4 + quote.length,
        }],
      }],
    },
  });
  const stagedBody = await staged.text();
  expect(staged.status(), stagedBody).toBe(200);
  const stagedResult = JSON.parse(stagedBody) as { proposal_id: string };
  return {
    chapter,
    entity,
    workflow,
    proposal: { id: stagedResult.proposal_id, status: 'pending' },
    nextSummary,
  };
}

async function showWorkflowPanel(page: import('@playwright/test').Page): Promise<void> {
  await openStoryPanel(page);
  await page.getByRole('button', { name: '切换资料面' }).click();
  await page.getByRole('menu', { name: '资料面' }).getByRole('menuitem', { name: '工作流', exact: true }).click();
  await expect(page.getByRole('region', { name: '资料维护工作流' })).toBeVisible();
}

test('作者可恢复冻结章节预览、键盘采用，并核实 Story Commit 实际回读', async ({ page, request }) => {
  const seeded = await seedChapterCandidate(request, { longPreview: true });
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await showWorkflowPanel(page);

  let review = page.getByRole('region', { name: '章节变更候选' });
  await expect(review).toBeVisible();
  await expect(review).toContainText(seeded.chapter.note_path);
  await expect(review).toContainText('示例人物在渡口确认密函仍在');
  await expect(review).toContainText('变化前');
  await expect(review).toContainText('变化后');
  const previewList = review.locator('ol').first();
  await expect.poll(() => previewList.evaluate((element) => element.scrollHeight > element.clientHeight)).toBe(true);

  // Candidate and its frozen source remain recoverable after a full page refresh.
  await page.reload();
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await showWorkflowPanel(page);
  review = page.getByRole('region', { name: '章节变更候选' });
  await expect(review).toContainText('等待作者决定');
  await expect(review).toContainText(seeded.chapter.note_path);

  const refreshButton = review.getByRole('button', { name: '重新核验候选' });
  await refreshButton.focus();
  await page.keyboard.press('Tab');
  const adoptButton = review.getByRole('button', { name: '采用候选' });
  await expect(adoptButton).toBeFocused();
  await page.keyboard.press('Enter');

  await expect.poll(async () => {
    const proposal = await responseJson<{ status: string }>(await request.get(
      `/api/story/proposals/${seeded.proposal.id}?project_id=${project}`,
    ));
    return proposal.status;
  }).toBe('committed');
  await expect(review).toContainText('已采用并提交');
  const entity = await responseJson<Entity>(await request.get(
    `/api/story/entities/${seeded.entity.id}?project_id=${project}`,
  ));
  expect(entity.summary).toBe(seeded.nextSummary);

  await page.reload();
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await showWorkflowPanel(page);
  review = page.getByRole('region', { name: '章节变更候选' });
  await expect(review).toContainText('已采用并提交');

  const current = await responseJson<Workflow>(await request.get(
    `/api/story/material-maintenance-workflows/${seeded.workflow.id}?project_id=${project}`,
  ));
  const stageCompleted = await patchBatch(
    request, current.id, 'b4', current.revision, 'completed', '作者已采用候选并核对提交回执',
  );
  const verifyActive = await patchBatch(
    request, current.id, 'b5', stageCompleted.revision, 'active', '开始回读核验',
  );
  const verified = await patchBatch(
    request, current.id, 'b5', verifyActive.revision, 'completed', '已核对实际资料与提交记录',
  );
  const verify = await responseJson<{ readback?: { status: string; action_count: number; commit_ids: string[] } }>(
    await request.get(`/api/story/material-maintenance-workflows/${verified.id}/batches/b5?project_id=${project}`),
  );
  expect(verify.readback).toMatchObject({ status: 'verified', action_count: 1 });
  expect(verify.readback?.commit_ids.length).toBeGreaterThan(0);
});

test('拒绝在窄屏可操作、刷新后保留，且正典不变', async ({ page, request }) => {
  const seeded = await seedChapterCandidate(request);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await showWorkflowPanel(page);

  const review = page.getByRole('region', { name: '章节变更候选' });
  await expect(review).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  await review.getByRole('button', { name: '拒绝候选' }).click();
  await expect(review).toContainText('已由作者拒绝');

  const proposal = await responseJson<{ status: string }>(await request.get(
    `/api/story/proposals/${seeded.proposal.id}?project_id=${project}`,
  ));
  expect(proposal.status).toBe('rejected');
  const entity = await responseJson<Entity>(await request.get(
    `/api/story/entities/${seeded.entity.id}?project_id=${project}`,
  ));
  expect(entity.summary).toBe(`原始简介-${suffix}`);

  await page.reload();
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await showWorkflowPanel(page);
  await expect(page.getByRole('region', { name: '章节变更候选' })).toContainText('已由作者拒绝');

  const current = await responseJson<Workflow>(await request.get(
    `/api/story/material-maintenance-workflows/${seeded.workflow.id}?project_id=${project}`,
  ));
  const stageCompleted = await patchBatch(
    request, current.id, 'b4', current.revision, 'completed', '作者拒绝候选，正典未变化',
  );
  const verifyActive = await patchBatch(
    request, current.id, 'b5', stageCompleted.revision, 'active', '核对拒绝结果没有写入正典',
  );
  const verified = await patchBatch(
    request, current.id, 'b5', verifyActive.revision, 'completed', '实际回读确认没有正典变化',
  );
  const verify = await responseJson<{ readback?: { status: string; proposal_count: number; action_count: number; commit_ids: string[] } }>(
    await request.get(`/api/story/material-maintenance-workflows/${verified.id}/batches/b5?project_id=${project}`),
  );
  expect(verify.readback).toEqual({ status: 'verified', proposal_count: 1, action_count: 0, commit_ids: [] });
});

test('章节正文变化后候选重验过期并禁止采用', async ({ page, request }) => {
  const seeded = await seedChapterCandidate(request);
  const changed = await request.patch(`/api/story/chapters/${seeded.chapter.id}?project_id=${project}`, {
    data: {
      expected_revision_id: seeded.chapter.current_revision_id,
      content: '# 作者更新\n\n章节来源已由作者更新。\n',
    },
  });
  expect(changed.status(), await changed.text()).toBe(200);

  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await showWorkflowPanel(page);
  const review = page.getByRole('region', { name: '章节变更候选' });
  await expect(review).toContainText('候选已过期');
  await expect(review.getByRole('button', { name: '采用候选' })).toBeDisabled();

  const proposal = await responseJson<{ status: string }>(await request.get(
    `/api/story/proposals/${seeded.proposal.id}?project_id=${project}`,
  ));
  expect(proposal.status).toBe('pending');
  const entity = await responseJson<Entity>(await request.get(
    `/api/story/entities/${seeded.entity.id}?project_id=${project}`,
  ));
  expect(entity.summary).toBe(`原始简介-${suffix}`);
});
