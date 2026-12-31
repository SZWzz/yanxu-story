import { expect, test } from '@playwright/test';
import { chooseComposerCommand } from './composerCommands';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';
import { fillSidebarSearch } from './sidebar';

test('讨论指向当前章，保留别章草稿，从本章回顾确定设定并返回', async ({ page, request }) => {
  test.setTimeout(60000);
  await ensureExistingStoryWorkspace(request);
  const project = (await (await request.get('/api/config')).json()).story.projectId;
  const suffix = test.info().testId.slice(-6);
  const person = '渡口林夜' + suffix;
  const title = '第二章船票' + suffix;
  async function write(path: string, data: object, method = 'POST') {
    const res = await request.fetch('/api/' + path + '?project_id=' + encodeURIComponent(project), { data, method });
    expect(res.ok(), (await res.text()).slice(0, 125)).toBeTruthy();
    return res.json();
  }
  const a = await write('story/chapters', { note_path: '第一章渡口' + suffix + '.md',
    title: '第一章渡口' + suffix, content: '江上起了雾。', status: 'drafting' });
  const b = await write('story/chapters', { note_path: title + '.md', title,
    content: person + '看见船底刻着半枚印信。', status: 'drafting' });
  await write('story/entities', { kind: 'character', name: person });
  const session = await write('agent/sessions', { title: '未发指令' + suffix, chapter_id: a.id });
  await write('story/chapters/' + b.id + '/settlement', {
    actual_exit_state: { location: '渡口' }, new_facts: [person + '看见船底刻着半枚印信'],
  }, 'PUT');
  await page.setViewportSize({ width: 1600, height: 980 });
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  const openFirstTask = async () => {
    await fillSidebarSearch(page, session.title);
    await page.locator('#sidebar-task-list li').filter({ hasText: session.title }).getByTestId('sidebar-task-select').click();
  };
  await openFirstTask();
  const editor = page.getByRole('textbox', { name: '创作要求' });
  const original = '这句未发的指令请一定保留';
  await editor.fill(original);
  await page.getByRole('button', { name: '文稿', exact: true }).first().click();
  await page.getByText(title, { exact: true }).first().click();
  await page.getByRole('button', { name: '文稿更多选项' }).click();
  await page.getByRole('button', { name: '讨论本章' }).click();
  await expect(editor).toHaveValue('讨论《' + title + '》：');
  await chooseComposerCommand(page, '本章任务详情');
  const panel = page.getByRole('region', { name: '本章任务详情' });
  await expect(panel.getByRole('heading', { name: title })).toBeVisible();
  await panel.getByRole('button', { name: '本章回顾' }).click();
  const review = page.getByTestId('chapter-settlement-panel');
  await expect(review).toContainText('半枚印信');
  await review.getByRole('button', { name: '生成设定提案' }).click();
  await review.getByTestId('canon-sync-proposal-link').click();
  const detail = page.getByTestId('version-canon-proposal-detail');
  await expect(detail).toContainText('半枚印信');
  await detail.getByRole('button', { name: '采用并写入设定' }).click();
  await expect(page.getByText(/已采用设定提案，设定已更新/).first()).toBeVisible();
  await page.getByRole('button', { name: '返回本章', exact: true }).click();
  await expect(review).toContainText('半枚印信');
  await page.getByRole('button', { name: '对话', exact: true }).first().click();
  await openFirstTask();
  await expect(editor).toHaveValue(original);
});

test('从第二章继续第三章时，同步图和对话，保留原章未发送的要求', async ({ request, page }, info) => {
  test.setTimeout(60000);
  await ensureExistingStoryWorkspace(request);
  const project = (await (await request.get('/api/config')).json()).story.projectId;
  const suffix = info.testId.slice(-6);
  const post = async (url: string, data: object) => {
    const res = await request.post('/api/' + url + '?project_id=' + encodeURIComponent(project), { data });
    expect(res.ok(), (await res.text()).slice(0, 160)).toBeTruthy();
    return res.json();
  };
  const volume = '山中' + suffix;
  const second = '第二章 风声' + suffix;
  const third = '第三章 出谷' + suffix;
  const add = (title: string) => post('story/chapters', {
    title, note_path: volume + '/' + title + '.md', content: '她推开了窗。', status: 'completed',
  });
  // Reopening the second chapter most recently must not move it after the third.
  const c3 = await add(third);
  const c2 = await add(second);
  const s2 = await post('agent/sessions', { title: '风声未发' + suffix, chapter_id: c2.id });
  await page.setViewportSize({ width: 1500, height: 960 });
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  const first = page.locator('#sidebar-task-list li').filter({hasText:s2.title}).getByTestId('sidebar-task-select');
  await fillSidebarSearch(page, s2.title);
  await first.click();
  await chooseComposerCommand(page, '本章任务详情');
  const panel = page.getByTestId('chapter-task-panel');
  await expect(panel.getByLabel('章节状态')).toHaveText('已完成');
  const options = await panel.locator('option').allInnerTexts();
  expect(options.indexOf(second)).toBeGreaterThan(-1);
  expect(options.indexOf(second)).toBeLessThan(options.indexOf(third));
  const box = page.getByRole('textbox', { name: '创作要求' });
  const draft = '风声的来处再想一想。';
  await box.fill(draft);
  await panel.getByRole('button', { name: '继续《' + third + '》' }).click();
  const graph = page.getByTestId('plot-module');
  await expect(graph.getByRole('button', { name: third })).toBeVisible();
  await expect(page.getByText('目标：' + third, {exact:true})).toBeVisible();
  await expect(box).toHaveValue('');
  await graph.getByRole('button', { name:'请助手编排' }).click();
  await expect(box).toHaveValue('请根据《' + third + '》的章节蓝图编排剧情图，等我确认后再起草正文。');
  const sessions = (await (await request.get('/api/agent/sessions?project_id=' + project)).json()).sessions;
  expect(sessions.filter((s: {chapter_id: string}) => s.chapter_id === c3.id)).toHaveLength(1);
  await page.screenshot({path:info.outputPath('continue-third.png')});
  await first.click();
  await expect(box).toHaveValue(draft);
});
