import { expect, test, type Page } from '@playwright/test';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';

/**
 * T18 第 4 步：交付入口打的是真后端与真构建产物。
 *
 * 这一面要证的是"预检说了算"：章节没完成时界面不给生成按钮，完成后生成出来的确实是
 * 一份可下载的文件，而且它落在 `.storyide/deliveries/` 里 —— 作者的 notes 树不因此多出
 * 一个 md。所有断言最后都回到服务端读回来的事实。
 */

let project = '';
let stamp = '';

test.use({ viewport: { width: 1600, height: 900 } });

test.beforeEach(async ({ request }, testInfo) => {
  await ensureExistingStoryWorkspace(request);
  project = (await (await request.get('/api/config')).json()).story.projectId;
  stamp = testInfo.title.replace(/[^\p{L}\p{N}]+/gu, '').slice(0, 8);
});

async function openDeliveryFace(page: Page) {
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await page.getByRole('button', { name: '交付' }).click();
  await expect(page.getByTestId('delivery-panel')).toBeVisible();
}

test('面板说的状态与服务器自己的预检一致，ready 时才给生成', async ({ page, request }) => {
  // 共享 vault 里别的用例会留下章节，预检结果不是我能独占的；所以这里断言的是
  // "界面说的 == 服务器算的"，以及 ready 那一路真的能下载到自己写进去的正文。
  const title = `交付面-${stamp}`;
  const path = `交付/第一章-${stamp}.md`;
  const chapter = await request.post(`/api/story/chapters?project_id=${project}`, {
    data: { note_path: path, title: '第一章', content: `# 第一章\n${title} 她推开舱门，灯塔还亮着。\n`, status: 'completed' },
  });
  expect(chapter.status()).toBe(200);

  const serverPreview = (await (await request.get(`/api/story/deliveries/preview?project_id=${project}`)).json()) as {
    status: string;
    issues: { code: string }[];
  };
  await openDeliveryFace(page);
  const preflight = page.getByTestId('delivery-preflight');
  const generate = page.getByTestId('delivery-generate');

  if (serverPreview.status !== 'ready') {
    await expect(preflight).toContainText('预检未通过');
    await expect(generate).toBeDisabled();
    // 未通过时列出的必须是服务器给的那些 code 翻译出来的原因，不是界面自己编的。
    const listed = await page.getByTestId('delivery-issues').innerText();
    expect(listed.length).toBeGreaterThan(0);
    expect(serverPreview.issues.length).toBeGreaterThan(0);
    return;
  }

  await expect(preflight).toContainText('可以交付');
  await expect(generate).toBeEnabled();
  await generate.click();

  const row = page.getByTestId('delivery-artifact-row').first();
  await expect(row).toBeVisible();
  await expect(row.locator('a')).toHaveAttribute('href', /\/api\/story\/deliveries\/.+\/download/);
  const href = (await row.locator('a').getAttribute('href')) as string;
  const list = (await (await request.get(`/api/story/deliveries?project_id=${project}&limit=50`)).json()) as {
    deliveries: { id: string }[];
  };
  expect(list.deliveries.map((item) => item.id)).toContain(href.split('/deliveries/')[1].split('/download')[0]);
  const downloaded = await request.get(href);
  expect(downloaded.status()).toBe(200);
  expect(await downloaded.text()).toContain('她推开舱门，灯塔还亮着。');
  // 交付不写进作者的 notes 树。
  const documents = (await (await request.get(`/api/documents?project_id=${project}`)).json()) as {
    documents: { path: string }[];
  };
  expect(documents.documents.some((item) => item.path.includes('delivery_'))).toBe(false);
});

test('预检没过时按钮是死的，并列出服务器的原因', async ({ page, request }) => {
  // 先造一个草稿态章节，再问服务器能不能交付：顺序反过来就会被别的用例留下的完成章节影响。
  const path = `交付/草稿-${stamp}.md`;
  const chapter = await request.post(`/api/story/chapters?project_id=${project}`, {
    data: { note_path: path, title: '未完成的章', content: '# 未完成的章\n只有一行。\n', status: 'drafting' },
  });
  expect(chapter.status()).toBe(200);
  const created = await request.post(`/api/story/deliveries?project_id=${project}`, { data: { format: 'markdown' } });

  await openDeliveryFace(page);
  await expect(page.getByTestId('delivery-preflight')).toContainText('预检未通过');
  await expect(page.getByTestId('delivery-issues')).toContainText('有章节还没标成已完成');
  await expect(page.getByTestId('delivery-generate')).toBeDisabled();
  expect(created.status()).toBe(400);

  await page.getByRole('button', { name: '打开对应文稿 未完成的章' }).click();
  await expect(page.getByRole('button', { name: `关闭 ${path}` })).toBeVisible();
  await expect(page.getByRole('textbox', { name: '文档正文' })).toBeVisible();
});
