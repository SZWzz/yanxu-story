import { expect, test } from '@playwright/test';
import { startIsolatedBackend, type IsolatedBackend } from './isolatedBackend';

let backend: IsolatedBackend;
let project = '';
let firstId = '';
let secondId = '';
const originalTitles = ['第一章 旧信', '第二章 夜潮', '第三章 灯塔'];
const laterTitles = ['第一章 归航', '第二章 雾港', '第三章 新约'];
const premise = '守灯人在潮线闭合前整理一份未完成的远航手稿，旧信的来源仍未确定。'.repeat(24);

test.use({ actionTimeout: 15000 });
test.beforeAll(async () => {
  backend = await startIsolatedBackend(4278);
  project = (await (await backend.api.get('/api/config')).json()).story.projectId;
  const current = await (await backend.api.get('/api/story/blueprints/current?scope_key=book&project_id=' + project)).json();
  const saved = await backend.api.post('/api/story/blueprints/drafts?project_id=' + project, { data: {
    scope_key: 'book', content: { ...current.content, premise,
      themes: '记忆与代价。'.repeat(30), synopsis: '一次归航改变了港口的规矩。'.repeat(40),
      structure: '先抵达，再识别，最后作出选择。', style_requirements: '克制叙述', author_notes: '保留人物沉默。',
    }, base_content_hash: current.content_hash, base_adopted_revision_id: current.adopted_revision_id,
    base_book_revision_id: current.target_ref.book_revision_id, operation_id: 'polish-book',
  } });
  expect(saved.ok()).toBe(true);
  const draft = await saved.json();
  expect((await backend.api.post('/api/story/blueprints/adopt?project_id=' + project, { data: {
    draft_id: draft.draft_id, expected_draft_revision: draft.revision,
    expected_current_hash: current.content_hash, expected_adopted_revision_id: current.adopted_revision_id, operation_id: 'polish-adopt',
  } })).ok()).toBe(true);
  const chapterIds: string[] = [];
  for (const [index, title] of originalTitles.entries()) {
    const created = await backend.api.post('/api/story/chapters?project_id=' + project, { data: {
      title, note_path: '章节/' + (index + 1) + '.md', content: '# ' + title + '\n\n这段合成正文用于界面验收。\n', status: 'completed',
    } });
    expect(created.ok()).toBe(true);
    chapterIds.push((await created.json()).id);
  }
  const first = await backend.api.post('/api/story/deliveries?project_id=' + project, { data: { format: 'markdown' } });
  expect(first.ok()).toBe(true);
  firstId = (await first.json()).id;
  for (const [index, id] of chapterIds.entries()) {
    const currentChapter = await (await backend.api.get('/api/story/chapters/' + id + '?project_id=' + project)).json();
    expect((await backend.api.patch('/api/story/chapters/' + id + '?project_id=' + project, { data: {
      title: laterTitles[index], expected_revision_id: currentChapter.current_revision_id,
    } })).ok()).toBe(true);
  }
  const second = await backend.api.post('/api/story/deliveries?project_id=' + project, { data: { format: 'markdown' } });
  expect(second.ok()).toBe(true);
  secondId = (await second.json()).id;
});
test.afterAll(async () => { await backend?.stop(); });

test('蓝图四行概览按实际溢出展开，全文不截断，浅深色三宽度', async ({ page }, info) => {
  test.setTimeout(90000);
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto(backend.origin);
  for (const theme of ['light', 'dark']) for (const width of [1440, 749, 390]) {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 });
    await page.evaluate(value => localStorage.setItem('storyide.theme.v1', value), theme);
    await page.reload();
    await expect(page.getByTestId('workspace-status')).toBeVisible();
    await page.getByRole('button', { name: '蓝图', exact: true }).first().click();
    const card = page.getByTestId('blueprint-content-card');
    const field = card.getByRole('region', { name: '立意', exact: true }).locator('dd').first();
    const expand = card.getByRole('button', { name: '展开创作前提', exact: true });
    await expect(expand).toBeVisible();
    const geometry = await field.evaluate(element => ({ height: element.clientHeight, line: Number.parseFloat(getComputedStyle(element).lineHeight) }));
    expect(geometry.height / geometry.line).toBeLessThanOrEqual(4.1);
    expect(geometry.height / geometry.line).toBeGreaterThanOrEqual(3.8);
    await page.screenshot({ path: info.outputPath('blueprint-overview-' + theme + '-' + width + '.png'), animations: 'disabled' });
    await expand.click();
    expect(await field.textContent()).toBe(premise);
    expect((await field.boundingBox())!.height).toBeGreaterThan(geometry.height);
    await card.getByRole('button', { name: '收起创作前提', exact: true }).click();
    await card.getByRole('tab', { name: '全文', exact: true }).click();
    expect(await field.evaluate(element => element.scrollHeight <= element.clientHeight + 1)).toBe(true);
    await card.getByRole('tab', { name: '概览', exact: true }).click();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  }
  const current = await (await backend.api.get('/api/story/blueprints/current?scope_key=book&project_id=' + project)).json();
  expect(current.content.premise).toBe(premise);
});

test('交付列表按各自历史标题识别，详情和下载保留原文件；旧范围缺失不借用新目录', async ({ page }, info) => {
  test.setTimeout(90000);
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto(backend.origin);
  for (const theme of ['light', 'dark']) for (const width of [1440, 749, 390]) {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 });
    await page.evaluate(value => localStorage.setItem('storyide.theme.v1', value), theme);
    await page.reload();
    await expect(page.getByTestId('workspace-status')).toBeVisible();
    await page.getByRole('button', { name: '交付', exact: true }).click();
    const rows = page.getByTestId('delivery-artifact-row');
    await expect(rows).toHaveCount(2);
    const old = rows.filter({ has: page.locator('a[href*="' + firstId + '/download"]') });
    const recent = rows.filter({ has: page.locator('a[href*="' + secondId + '/download"]') });
    await expect(old).toContainText('第一章 旧信 … 第三章 灯塔');
    await expect(recent).toContainText('第一章 归航 … 第三章 新约');
    await expect(old.getByText(firstId + '.md', { exact: true })).toHaveCount(0);
    await page.screenshot({ path: info.outputPath('delivery-history-' + theme + '-' + width + '.png'), animations: 'disabled' });
    await old.locator('summary').click();
    await expect(old.getByRole('list', { name: '本次交付包含的章节' })).toContainText('第二章 夜潮');
    const detailFilename = old.locator('dd[title="' + firstId + '.md"]');
    await expect(detailFilename).toBeVisible();
    await expect(detailFilename).toContainText(/\.md$/);
    const href = await old.getByRole('link').getAttribute('href');
    const download = await backend.api.get(href!);
    expect(download.ok()).toBe(true);
    expect(await download.text()).toContain('第一章 旧信');
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.screenshot({ path: info.outputPath('delivery-detail-' + theme + '-' + width + '.png'), animations: 'disabled' });
  }
  // A protocol compatibility fixture: omit only historical titles from one real row.
  await page.route('**/api/story/deliveries?*', async route => {
    const response = await route.fetch();
    const body = await response.json() as { deliveries: { id: string; manifest: Record<string, unknown> }[] };
    for (const artifact of body.deliveries) if (artifact.id === firstId) delete artifact.manifest.chapter_metadata;
    await route.fulfill({ response, json: body });
  });
  await page.reload();
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await page.getByRole('button', { name: '交付', exact: true }).click();
  const legacy = page.getByTestId('delivery-artifact-row').filter({ has: page.locator('a[href*="' + firstId + '/download"]') });
  await expect(legacy).toContainText('章节范围未记录');
  await expect(legacy).not.toContainText('第一章 归航');
  const saved = (await (await backend.api.get('/api/story/deliveries?project_id=' + project)).json()).deliveries.find((row: { id: string }) => row.id === firstId);
  expect(saved.manifest.chapter_metadata[saved.manifest.chapters[0]].title).toBe('第一章 旧信');
});
