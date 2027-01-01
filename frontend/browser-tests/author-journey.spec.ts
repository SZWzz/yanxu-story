import { expect, test, type Locator, type Page } from '@playwright/test';

import { startIsolatedBackend } from './isolatedBackend';

const book = '最后一只信鸥';
const copyName = book + ' · 校样';
const person = '苏咏';
const summary = '岛上最后一名信使。';
const item = '银色脚环';
const version = '记录信鸥与银色脚环';
const title = '第一章 风停以前';
const prose = '渡船停航的第三天，苏咏摘下最后一只信鸥的脚环。\n\n里面塞着一封写给明天的信。';

function button(scope: Page | Locator, name: string) {
  return scope.getByRole('button', { name, exact: true });
}

// Make every change through the UI. Independent reads check the stored result,
// including the links between the restored manuscript, records and versions.
test('从第一本书写到校样，恢复后可以继续改稿并核对原始交付与人物版本', async ({ page }) => {
  test.setTimeout(100_000);
  const backend = await startIsolatedBackend(49769, {}, 'backend.main:app', { ensureWorkspace: false });
  try {
    const modelWrites: string[] = [];
    page.on('request', request => {
      const path = new URL(request.url()).pathname;
      if (request.method() === 'POST' && /\/agent\/sessions(?:\/[^/]+\/messages)?$/.test(path)) modelWrites.push(path);
    });
    const read = async (url: string) => {
      const response = await backend.api.get(url);
      expect(response.ok(), url).toBe(true);
      return response.json();
    };
    const idOf = async (name: string): Promise<string> => {
      const { projects } = await read('/api/story/projects');
      const rows = projects.filter((row: { name: string }) => row.name === name);
      expect(rows).toHaveLength(1);
      return rows[0].id;
    };
    const scope = (id: string) => '?project_id=' + encodeURIComponent(id);
    const chapter = async (id: string) => {
      const { chapters } = await read('/api/story/chapters' + scope(id));
      expect(chapters).toHaveLength(1);
      return read('/api/story/chapters/' + chapters[0].id + scope(id));
    };
    const materials = async (id: string) => {
      const { items } = await read('/api/story/materials/' + scope(id));
      expect(items).toHaveLength(2);
      return {
        person: items.find((row: { name: string }) => row.name === person),
        item: items.find((row: { name: string }) => row.name === item),
      };
    };
    const note = async (id: string): Promise<string> =>
      (await read('/api/notes/' + encodeURIComponent('人物.md') + scope(id))).content;
    const delivered = async (id: string) => {
      const link = page.getByTestId('delivery-artifact-row').locator('a');
      await expect(link).toBeVisible();
      const path = new URL((await link.getAttribute('href'))!, backend.origin);
      expect(path.searchParams.get('project_id')).toBe(id);
      const response = await backend.api.get(path.href);
      expect(response.ok()).toBe(true);
      return response.body();
    };
    const jump = (name: string) => button(page.getByTestId('app-nav-rail'), name).click();
    const mobile = { width: 390, height: 844 };
    const desktop = { width: 1366, height: 820 };
    const detail = page.getByTestId('story-entity-detail');
    const canon = page.getByTestId('version-canon');
    const editor = page.getByRole('textbox', { name: '文档正文' });

    const original = await test.step('首次进入后跳过模型，登记人物与自定义资料', async () => {
      await page.setViewportSize(mobile);
      await page.goto(backend.origin);
      const setup = page.getByRole('dialog', { name: '初始化砚叙' });
      await button(setup, '使用此位置').click();
      await setup.getByRole('textbox', { name: '作品名称' }).fill(book);
      await setup.getByRole('button', { name: /^(创建作品|保存名称)并继续$/ }).click();
      await button(setup, '先自己写，进入创作').click();
      await expect(setup).toBeHidden();
      const id = await idOf(book);
      await page.setViewportSize(desktop);
      await jump('故事资料');
      await button(page, '新建资料').click();
      await page.getByRole('textbox', { name: '名称', exact: true }).fill(person);
      await page.getByRole('textbox', { name: '简介' }).fill(summary);
      await button(page, '创建资料').click();
      await expect(detail).toContainText(person);
      await button(page, '返回资料库').click();
      await button(page, '管理').click();
      await button(page, '类型管理').click();
      const manager = page.getByTestId('material-type-manager');
      await button(manager, '新建类型').click();
      await manager.getByRole('textbox', { name: '类型名称' }).fill('旧物');
      await button(manager, '保存类型').click();
      await button(manager, '用旧物新建资料').click();
      await manager.getByRole('textbox', { name: '用「旧物」新建资料' }).fill(item);
      await button(manager, '新建资料').click();
      await expect(detail).toContainText(item);
      return id;
    });
    const source = await materials(original);
    const sourceNote = await note(original);
    expect(sourceNote).toContain('storyide:entity:' + source.person.id);

    const bytes = await test.step('存设定，写作，重开后明确允许下载草稿', async () => {
      await jump('版本管理');
      await canon.getByRole('textbox', { name: '本版说明' }).fill(version);
      await button(canon, '存为新版本').click();
      await expect(canon).toContainText(version);
      await jump('文稿');
      await button(page.getByTestId('manuscript-paper'), '新建章节').click();
      const dialog = page.getByRole('dialog', { name: '新建章节' });
      await dialog.getByRole('textbox', { name: '章节标题' }).fill(title);
      await button(dialog, '建立并开始写作').click();
      await editor.click();
      await page.keyboard.insertText(prose);
      await expect.poll(async () => (await chapter(original)).content, { timeout: 15_000 }).toContain(prose);
      await page.reload();
      await jump('文稿');
      // CodeMirror uses a block per line. textContent joins these without line breaks.
      await expect(editor).toContainText(prose, { useInnerText: true });
      await jump('交付');
      await expect(page.getByTestId('delivery-preflight')).toContainText('预检未通过');
      const generate = page.getByTestId('delivery-generate');
      await expect(generate).toBeDisabled();
      await page.getByText('包含未完结草稿', { exact: true }).click();
      await generate.click();
      return delivered(original);
    });
    expect(bytes.toString('utf8')).toContain(prose);
    const initial = await chapter(original);

    const copy = await test.step('用手机布局备份并打开校样', async () => {
      await page.setViewportSize(mobile);
      await jump('设置');
      await page.getByRole('button', { name: /设置分组/ }).click();
      await page.getByRole('option', { name: /项目与工作区$/ }).click();
      const backups = page.getByTestId('workspace-backups');
      await backups.getByTestId('workspace-backup-now').click();
      const saved = backups.getByRole('listitem').filter({ hasNotText: /^auto-/ });
      await saved.getByRole('button', { name: /恢复为新副本/ }).click();
      await backups.getByRole('textbox', { name: '新副本名称' }).fill(copyName);
      await button(backups, '确认恢复').click();
      await expect(backups.getByTestId('workspace-backup-notice')).toContainText(copyName, { timeout: 18_000 });
      const id = await idOf(copyName);
      expect(id).not.toBe(original);
      await button(backups, '立即切换到恢复的项目').click();
      await expect(page.getByTestId('workspace-status')).toContainText(id);
      return id;
    });
    const restored = await materials(copy);
    expect(restored.item.type_label).toBe('旧物');
    expect(restored.item.id).not.toBe(source.item.id);
    expect(restored.person.id).not.toBe(source.person.id);
    const copyNote = await note(copy);
    expect(copyNote).toContain('storyide:entity:' + restored.person.id);
    expect(copyNote).not.toContain('storyide:entity:' + source.person.id + ' ');
    const copyChapter = await chapter(copy);
    expect(copyChapter.id).not.toBe(initial.id);
    expect(copyChapter.content).toBe(initial.content);

    await test.step('编辑校样后仍可下载原交付，原作内容不变', async () => {
      await jump('文稿');
      await button(page, '浏览文稿目录').click();
      await page.getByRole('treeitem', { name: /^章节 / }).getByText('章节', { exact: true }).click();
      await page.getByRole('treeitem', { name: new RegExp(title) }).click();
      await expect(editor).toContainText(prose, { useInnerText: true });
      await editor.click();
      await page.keyboard.insertText('风又起了。');
      await expect.poll(async () => (await chapter(copy)).content, { timeout: 15_000 }).toContain('风又起了。');
      expect((await chapter(original)).content).toBe(initial.content);
      await page.setViewportSize(desktop);
      await jump('交付');
      expect(await delivered(copy)).toEqual(bytes);
    });

    await test.step('编辑人物后只改一处资料，比较版本时引用校样中的人物', async () => {
      await jump('故事资料');
      await page.getByRole('treeitem', { name: person }).first().click();
      await expect(detail).toContainText(summary);
      await button(detail, '编辑资料').click();
      const revised = '岛上唯一能读出潮汐的信使。';
      await detail.getByRole('textbox', { name: '简介' }).fill(revised);
      await button(detail, '保存资料').click();
      await expect(page.getByTestId('story-notice')).toContainText('人物.md');
      const edited = await note(copy);
      expect(edited).toContain(revised);
      expect(edited.split('### ' + person)).toHaveLength(2);
      expect(await note(original)).toBe(sourceNote);
      await jump('版本管理');
      await expect(canon).toContainText(version);
      const { commits } = await read('/api/story/commits' + scope(copy));
      expect(commits).toHaveLength(1);
      const { entities } = await read('/api/story/commits/' + commits[0].id + '/diff' + scope(copy));
      expect(entities.changed).toMatchObject([{
        before: { id: restored.person.id, summary },
        after: { id: restored.person.id, summary: revised },
      }]);
    });
    expect(modelWrites).toEqual([]);
  } finally {
    await backend.stop();
  }
});
