import { expect, test } from '@playwright/test';
import type { ChildProcess } from 'node:child_process';
import { join } from 'node:path';

import { startIsolatedBackend, startStubProvider, type IsolatedBackend } from './isolatedBackend';
import { fillSidebarSearch } from './sidebar';

const REVIEW_STUB_PORT = 4631;
const DRAFT_STUB_PORT = 4633;
const BACKEND_PORT = 4634;
const GOAL_ID = 'handover-key';
const GOAL_TEXT = '本章结束时她把钥匙交给值班人。';
const SOURCE = '# 雾港\n\n她仍把钥匙握在手里。\n';
const REVISION = '# 雾港\n\n她把钥匙放到值班人掌心，终于松开了手。\n';
const REVIEW_REPLY = JSON.stringify({
  findings: [],
  goal_results: [{
    goal_id: GOAL_ID,
    status: 'unknown',
    reason: '当前正文没有足够证据判断她是否交出了钥匙。',
    evidence: [],
  }],
});

const repoRoot = join(process.cwd(), '..');
let reviewStub: ChildProcess;
let draftStub: ChildProcess;
let backend: IsolatedBackend;
let project = '';

async function configureModel(baseUrl: string): Promise<void> {
  const configured = await backend.api.put(`/api/story/model-settings?project_id=${project}`, {
    data: {
      provider: 'openai',
      base_url: baseUrl,
      model: 'stub-writer',
      api_key: 'sk-m04c-e2e',
      timeout_seconds: 30,
    },
  });
  expect(configured.status()).toBe(200);
}

async function waitForStub(port: number): Promise<void> {
  const deadline = Date.now() + 30_000;
  for (;;) {
    try {
      if ((await backend.api.get(`http://127.0.0.1:${port}/v1/models`)).ok()) return;
    } catch {
      // The test-owned provider is still starting.
    }
    if (Date.now() > deadline) throw new Error(`stub provider never answered on ${port}`);
    await new Promise((resolve) => setTimeout(resolve, 200));
  }
}

test.beforeAll(async () => {
  backend = await startIsolatedBackend(BACKEND_PORT);
  reviewStub = startStubProvider(repoRoot, REVIEW_STUB_PORT, REVIEW_REPLY, 0);
  draftStub = startStubProvider(repoRoot, DRAFT_STUB_PORT, REVISION, 0);
  await Promise.all([waitForStub(REVIEW_STUB_PORT), waitForStub(DRAFT_STUB_PORT)]);
  project = (await (await backend.api.get('/api/config')).json()).story.projectId;
  await configureModel(`http://127.0.0.1:${REVIEW_STUB_PORT}/v1`);
});

test.afterAll(async () => {
  reviewStub?.kill('SIGTERM');
  draftStub?.kill('SIGTERM');
  await backend?.stop();
});

test('作者确认章节报告后可逐段接受、保存恢复并显式写入候选', async ({ page }) => {
  test.setTimeout(120_000);
  const stamp = test.info().testId.replace(/[^A-Za-z0-9]/g, '').slice(-8);
  const title = `修稿快照验收 ${stamp}`;
  const chapterResponse = await backend.api.post(`/api/story/chapters?project_id=${project}`, {
    data: {
      note_path: `章节/${stamp}.md`,
      title,
      content: SOURCE,
      status: 'drafting',
      contract: { goals: [{ id: GOAL_ID, text: GOAL_TEXT }] },
    },
  });
  expect(chapterResponse.status()).toBe(200);
  const chapter = await chapterResponse.json() as { id: string };

  const reviewResponse = await backend.api.post(`/api/story/narrative-runs?project_id=${project}`, {
    data: { kind: 'review', chapter_id: chapter.id, idempotency_key: `pw-m04c-review-${stamp}`, run: true },
  });
  expect(reviewResponse.status()).toBe(200);
  const reviewRun = await reviewResponse.json() as { id: string; status: string };
  expect(reviewRun.status, JSON.stringify(reviewRun)).toBe('succeeded');

  await configureModel(`http://127.0.0.1:${DRAFT_STUB_PORT}/v1`);
  const sessionResponse = await backend.api.post(`/api/agent/sessions?project_id=${project}`, {
    data: { chapter_id: chapter.id, title },
  });
  expect(sessionResponse.status()).toBe(200);

  await page.setViewportSize({ width: 1600, height: 900 });
  await page.goto(`${backend.origin}/`);
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await fillSidebarSearch(page, title);
  const sessionRow = page.locator('#sidebar-task-list li').filter({ hasText: title });
  await expect(sessionRow).toHaveCount(1);
  await sessionRow.getByTestId('sidebar-task-select').click();

  const report = page.getByTestId('chapter-review-report');
  await expect(report).toContainText(GOAL_TEXT);
  const selection = report.getByRole('checkbox', { name: `纳入修稿：${GOAL_TEXT}` });
  await expect(selection).not.toBeChecked();
  await selection.click();
  await expect(selection).toBeChecked({ timeout: 15_000 });
  await report.getByRole('textbox', { name: '修稿时补充要求' }).fill('让她清楚地把钥匙交出去。');
  await report.getByRole('button', { name: '确认并生成修稿' }).click();

  await expect(report).toContainText('修稿候选已暂存', { timeout: 60_000 });
  await report.getByRole('button', { name: '打开修稿候选' }).click();
  let candidateReview = report.getByRole('region', { name: '修稿候选审阅' });
  await expect(candidateReview).toContainText('修稿候选（尚未应用）');
  await candidateReview.getByRole('tab', { name: '合并后全文预览与微调' }).click();
  let mixedEditor = candidateReview.getByRole('textbox', { name: '混合修订正文' });
  await expect(mixedEditor).toHaveValue(SOURCE);
  await candidateReview.getByRole('tab', { name: '逐段审阅' }).click();
  const paragraphChoice = candidateReview.getByRole('checkbox', { name: /接受修稿/ });
  await paragraphChoice.click();
  await expect(paragraphChoice).toBeChecked();
  await candidateReview.getByRole('tab', { name: '合并后全文预览与微调' }).click();
  await expect(mixedEditor).toHaveValue(REVISION);
  await candidateReview.getByRole('button', { name: '保存混合稿' }).click();
  await expect(candidateReview).toContainText(/修改(?:草)?稿已保存，可点击「确认并写入正文」。/);

  const revisionStateResponse = await backend.api.get(
    `/api/story/narrative-runs/${reviewRun.id}/revision?project_id=${project}`,
  );
  expect(revisionStateResponse.status()).toBe(200);
  const revisionState = await revisionStateResponse.json() as {
    revision_run: { status: string };
    candidate: { id: string; status: string; source_review: { run_id: string } };
  };
  expect(revisionState.revision_run.status).toBe('succeeded');
  expect(revisionState.candidate).toMatchObject({ status: 'staged', source_review: { run_id: reviewRun.id } });
  const savedCandidatePath = `/api/story/draft-candidates/${revisionState.candidate.id}?project_id=${project}`;
  const savedCandidateResponse = await backend.api.get(
    savedCandidatePath,
  );
  expect(savedCandidateResponse.status()).toBe(200);
  const savedCandidate = await savedCandidateResponse.json() as { content: string; has_working_copy: boolean };
  expect(savedCandidate).toMatchObject({ content: REVISION, has_working_copy: true });

  const unchangedChapter = await (await backend.api.get(
    `/api/story/chapters/${chapter.id}?project_id=${project}`,
  )).json() as { content: string };
  expect(unchangedChapter.content).toBe(SOURCE);

  await page.reload();
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await fillSidebarSearch(page, title);
  const resumedSessionRow = page.locator('#sidebar-task-list li').filter({ hasText: title });
  await expect(resumedSessionRow).toHaveCount(1);
  await resumedSessionRow.getByTestId('sidebar-task-select').click();
  const resumedReport = page.getByTestId('chapter-review-report');
  await expect(resumedReport).toContainText('修稿候选已暂存');
  await resumedReport.getByRole('button', { name: '打开修稿候选' }).click();
  candidateReview = resumedReport.getByRole('region', { name: '修稿候选审阅' });
  await candidateReview.getByRole('tab', { name: '合并后全文预览与微调' }).click();
  mixedEditor = candidateReview.getByRole('textbox', { name: '混合修订正文' });
  await expect(mixedEditor).toHaveValue(REVISION);
  await candidateReview.getByRole('tab', { name: '逐段审阅' }).click();
  await expect(candidateReview.getByRole('checkbox', { name: /接受修稿/ })).toBeChecked();
  await expect(candidateReview).toContainText(/修改(?:草)?稿已保存，可点击「确认并写入正文」。/);
  await candidateReview.getByRole('button', { name: '确认并写入正文' }).click();
  await expect(candidateReview).toContainText('修订已写入章节。');
  const appliedCandidate = await (await backend.api.get(savedCandidatePath)).json() as { status: string };
  expect(appliedCandidate.status).toBe('applied');
  const writtenChapter = await (await backend.api.get(
    `/api/story/chapters/${chapter.id}?project_id=${project}`,
  )).json() as { content: string };
  expect(writtenChapter.content).toBe(REVISION);
});
