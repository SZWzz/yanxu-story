import { expect, test } from '@playwright/test';
import { selectAndSwitchProject } from './project-switcher';

for (const theme of ['light', 'dark'] as const) {
  for (const width of [1440, 749, 390]) {
    test(`${theme} ${width}: long blueprint, resume writing, graph lookup and settings disclosure`, async ({ page, request }, info) => {
      const projectId = `writing-${theme}-${width}-${Date.now()}`;
      const projectName = `写作体验-${theme}-${width}`;
      expect((await request.post('/api/story/projects', { data: { project_id: projectId, name: projectName } })).ok()).toBe(true);
      const current = await (await request.get(`/api/story/blueprints/current?scope_key=book&project_id=${projectId}`)).json();
      const premise = '守灯人在潮线闭合前整理一份未完成的远航手稿。每一页都留下了无法回避的选择。\n'.repeat(32);
      const draft = await (await request.post(`/api/story/blueprints/drafts?project_id=${projectId}`, { data: {
        scope_key: 'book', content: { ...current.content, premise, themes: '记忆与代价', synopsis: premise, structure: '三卷结构', style_requirements: '克制叙述', author_notes: '保留人物的沉默。' },
        base_content_hash: current.content_hash, base_adopted_revision_id: current.adopted_revision_id,
        base_book_revision_id: current.target_ref.book_revision_id, operation_id: `writing-draft-${projectId}`,
      } })).json();
      expect((await request.post(`/api/story/blueprints/adopt?project_id=${projectId}`, { data: {
        draft_id: draft.draft_id, expected_draft_revision: draft.revision, expected_current_hash: current.content_hash,
        expected_adopted_revision_id: current.adopted_revision_id, operation_id: `writing-adopt-${projectId}`,
      } })).ok()).toBe(true);
      const chapterTitle = '第二章 潮线闭合前的手稿';
      expect((await request.post(`/api/story/chapters?project_id=${projectId}`, { data: {
        title: chapterTitle, note_path: '章节/第二章.md', content: '潮声越过甲板，她重新打开手稿。', status: 'drafting',
      } })).ok()).toBe(true);
      expect((await request.post(`/api/agent/sessions?project_id=${projectId}`, { data: { title: '讨论潮线闭合前的伏笔' } })).ok()).toBe(true);
      const entities = await Promise.all(Array.from({ length: 36 }, async (_, index) => {
        const response = await request.post(`/api/story/entities?project_id=${projectId}`, { data: { kind: 'character', name: `远航档案${String(index).padStart(2, '0')}`, summary: '关系阅读验收' } });
        expect(response.ok()).toBe(true);
        return response.json() as Promise<{ id: string }>;
      }));
      for (let index = 0; index < 35; index += 1) {
        expect((await request.post(`/api/story/relationships?project_id=${projectId}`, { data: {
          source_entity_id: entities[index].id, target_entity_id: entities[index + 1].id, relation_type: 'friend',
        } })).ok()).toBe(true);
      }
      await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 });
      await page.emulateMedia({ reducedMotion: 'reduce' });
      await page.addInitScript(value => localStorage.setItem('storyide.theme.v1', value), theme);
      await page.route('**/api/story/model-settings/models?*', route => route.fulfill({ status: 503, json: { detail: '离线目录夹具' } }));
      await page.goto('/');
      await page.getByRole('button', { name: '切换项目', exact: true }).click();
      await selectAndSwitchProject(page, projectName);
      await expect(page.getByTestId('workspace-status')).toContainText(projectId);
      const resume = page.getByRole('region', { name: '接着写' });
      await expect(resume.getByText(chapterTitle, { exact: true })).toBeVisible();
      const startersHeading = page.getByRole('heading', { name: '可以从这里开始', exact: true });
      expect((await resume.boundingBox())!.y).toBeGreaterThanOrEqual((await startersHeading.boundingBox())!.y + (await startersHeading.boundingBox())!.height);
      await page.getByRole('region', { name: '创作起步提示' }).screenshot({ path: info.outputPath(`home-starters-${theme}-${width}.png`) });
      await page.screenshot({ path: info.outputPath(`home-${theme}-${width}.png`) });
      await resume.getByRole('button', { name: `继续写作：${chapterTitle}` }).click();
      await expect(page.locator('.cm-editor')).toBeVisible();
      await expect(page.locator('.cm-content')).toContainText('潮声越过甲板');
      // The existing editor owns the buffer; reopening from home must retain it.
      await page.getByRole('button', { name: '收起文稿工作区', exact: true }).click();
      await resume.getByRole('button', { name: '继续写作：第二章.md' }).click();
      await expect(page.locator('.cm-content')).toContainText('潮声越过甲板');
      await page.getByRole('button', { name: '收起文稿工作区', exact: true }).click();

      async function navigate(name: string) {
        const expand = page.getByRole('button', { name: '展开任务侧栏' });
        if (width === 390 && await expand.isVisible()) await expand.click();
        await page.locator('aside[aria-label="项目与创作任务"]').getByRole('button', { name, exact: true }).click();
      }
      await navigate('蓝图');
      const readsOnly: string[] = [];
      page.on('request', event => { if (event.method() !== 'GET' && /\/api\/story\/blueprints\//.test(event.url())) readsOnly.push(event.url()); });
      const expandField = page.getByRole('button', { name: '展开创作前提' });
      await expect(expandField).toHaveAttribute('aria-expanded', 'false');
      const field = page.locator(`[id="${await expandField.getAttribute('aria-controls')}"]`);
      const collapsedHeight = await field.evaluate(node => node.getBoundingClientRect().height);
      await page.screenshot({ path: info.outputPath(`blueprint-overview-${theme}-${width}.png`) });
      await expandField.click();
      expect(await field.evaluate(node => node.getBoundingClientRect().height)).toBeGreaterThan(collapsedHeight * 2);
      await page.getByRole('button', { name: '定位执行' }).click();
      const execution = page.getByRole('region', { name: '执行', exact: true });
      await expect(execution).toBeFocused();
      const navBox = (await page.getByRole('navigation', { name: '蓝图阅读导航' }).boundingBox())!;
      const sectionBox = (await execution.boundingBox())!;
      expect(sectionBox.y).toBeGreaterThanOrEqual(navBox.y + navBox.height - 2);
      await page.getByRole('tab', { name: '全文', exact: true }).click();
      await expect(page.getByRole('button', { name: '展开故事梗概' })).toHaveCount(0);
      expect(await field.textContent()).toBe(premise);
      expect(readsOnly).toEqual([]);

      await navigate('图谱');
      const graph = page.getByRole('region', { name: '图谱工作面' });
      const labels = graph.getByRole('button', { name: '显示全部关系名称' });
      await expect(labels).toHaveAttribute('aria-pressed', 'false');
      if (width === 390) expect((await labels.boundingBox())!.height).toBeGreaterThanOrEqual(44);
      await graph.getByRole('searchbox', { name: '搜索节点' }).fill('远航档案17');
      await graph.getByRole('region', { name: '节点搜索结果' }).getByRole('button', { name: '定位远航档案17' }).click();
      await expect(graph.getByRole('searchbox', { name: '搜索节点' })).toHaveValue('');
      await expect.poll(() => graph.locator('.react-flow__viewport').evaluate(node => new DOMMatrix(getComputedStyle(node).transform).a)).toBeGreaterThanOrEqual(0.95);
      const detail = graph.getByRole('complementary', { name: '选中节点' });
      await expect(detail.getByRole('button', { name: '远航档案18', exact: true })).toBeVisible();
      await expect(detail).toBeFocused();
      await expect.poll(() => graph.locator('.react-flow__node button > span:last-child').evaluateAll(nodes => nodes.every(node => getComputedStyle(node).visibility === 'visible'))).toBe(true);
      const labelGeometry = await graph.locator('.react-flow__node button > span:last-child').evaluateAll(nodes => nodes.map(node => ({ text: node.textContent, width: node.getBoundingClientRect().width, color: getComputedStyle(node).color, visibility: getComputedStyle(node).visibility })));
      await info.attach('graph-label-geometry', { body: JSON.stringify(labelGeometry), contentType: 'application/json' });
      expect(labelGeometry.every(row => row.width > 0 && row.text && row.visibility === 'visible')).toBe(true);
      await page.screenshot({ path: info.outputPath(`graph-${theme}-${width}.png`) });
      await labels.click();
      await expect(labels).toHaveAttribute('aria-pressed', 'true');
      await navigate('设置');
      const advanced = page.locator('details').filter({ has: page.getByText('高级连接参数', { exact: true }) });
      await expect(advanced).not.toHaveAttribute('open');
      await advanced.locator('summary').focus();
      await page.keyboard.press('Enter');
      const base = advanced.getByRole('textbox', { name: 'Base URL' });
      await base.fill('https://draft.example/v1');
      await advanced.locator('summary').click();
      await advanced.locator('summary').click();
      await expect(base).toHaveValue('https://draft.example/v1');
      await advanced.locator('summary').click();
      await page.screenshot({ path: info.outputPath(`settings-${theme}-${width}.png`) });
      // Inspect another settings group while preserving the unsaved model override.
      if (await page.getByRole('navigation', { name: '设置分组' }).isVisible()) {
        await page.getByRole('button', { name: '知识检索', exact: true }).click();
      } else {
        await page.getByRole('button', { name: /设置分组/ }).click();
        await page.getByRole('option', { name: '知识检索', exact: true }).click();
      }
      const tuning = page.locator('details').filter({ has: page.getByText('检索调优与诊断', { exact: true }) });
      await expect(tuning).not.toHaveAttribute('open');
      await expect(page.getByText('单次返回条数', { exact: true })).toBeVisible();
      await tuning.locator('summary').click();
      await expect(page.getByTestId('retrieval-trial')).toBeVisible();
      await tuning.locator('summary').click();
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
    });
  }
}

test('home return paths stay inside the selected project, including identical filenames', async ({ page, request }, info) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const stamp = Date.now();
  for (const suffix of ['a', 'b']) {
    const project = `return-${suffix}-${stamp}`;
    expect((await request.post('/api/story/projects', { data: { project_id: project, name: `写作归属-${suffix}-${stamp}` } })).ok()).toBe(true);
    expect((await request.post(`/api/story/chapters?project_id=${project}`, { data: {
      title: `项目${suffix}的手记`, note_path: '章节/同名.md', content: `仅属于项目${suffix}的正文`, status: 'drafting',
    } })).ok()).toBe(true);
  }
  expect((await request.post(`/api/agent/sessions?project_id=return-a-${stamp}`, { data: { title: '继续构思归航' } })).ok()).toBe(true);
  await page.goto('/');
  await page.getByRole('button', { name: '切换项目', exact: true }).click();
  await selectAndSwitchProject(page, `写作归属-a-${stamp}`);
  await page.getByRole('region', { name: '返回任务' }).getByRole('button', { name: '返回任务：继续构思归航' }).click();
  await expect(page.getByRole('heading', { name: '继续构思归航', exact: true })).toBeVisible();
  await page.locator('aside[aria-label="项目与创作任务"]').getByRole('button', { name: '首页', exact: true }).click();
  await page.getByRole('button', { name: '继续写作：项目a的手记' }).click();
  await expect(page.locator('.cm-content')).toContainText('仅属于项目a的正文');
  await page.getByRole('button', { name: '收起文稿工作区', exact: true }).click();
  await page.getByRole('button', { name: '切换项目', exact: true }).click();
  await selectAndSwitchProject(page, `写作归属-b-${stamp}`);
  await expect(page.getByRole('region', { name: '返回任务' })).toHaveCount(0);
  const resume = page.getByRole('region', { name: '接着写' });
  await expect(resume.getByText('项目b的手记', { exact: true })).toBeVisible();
  await expect(resume.getByText('当前文稿')).toHaveCount(0);
  await resume.getByRole('button', { name: '继续写作：项目b的手记' }).click();
  await expect(page.locator('.cm-content')).toContainText('仅属于项目b的正文');
  await expect(page.locator('.cm-content')).not.toContainText('仅属于项目a的正文');
  await page.screenshot({ path: info.outputPath('resume-project-isolation.png') });
});
