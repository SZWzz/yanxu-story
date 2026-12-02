# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: authoring-approval.spec.ts >> 真实文件审批：先核对服务端diff、技术详情折叠，拒绝前后原稿不变
- Location: browser-tests/authoring-approval.spec.ts:31:1

# Error details

```
Error: expect(locator).toBeVisible() failed

Locator: getByTestId('interaction-detail')
Expected: visible
Timeout: 60000ms
Error: element(s) not found

Call log:
  - Expect "toBeVisible" getByTestId('interaction-detail') with timeout 60000ms
  - waiting for getByTestId('interaction-detail')

```

```yaml
- complementary "项目与创作任务":
  - button "切换项目": 未命名项目
  - button "折叠任务侧栏" [expanded]
  - button "搜索与跳转"
  - button "首页"
  - region "对话":
    - button "折叠对话列表" [expanded]: 对话 1
    - button "新建对话"
    - text: 搜索对话
    - searchbox "搜索对话": 核对文稿差异
    - button "清除搜索"
    - button "收起搜索"
    - text: 状态
    - combobox "任务归档筛选":
      - option "进行中" [selected]
      - option "已归档"
      - option "全部"
    - navigation "当前项目的创作任务":
      - list:
        - listitem:
          - button "核对文稿差异 刚刚"
          - button "更多对话操作"
  - navigation "项目内容":
    - button "文稿"
    - button "故事资料"
    - button "图谱"
    - button "蓝图"
    - button "交付"
  - button "设置"
- region "当前任务对话":
  - text: 项目 default
  - heading "核对文稿差异" [level=1]
  - button "打开文稿"
  - button "更多"
  - text: 已连接
  - list "任务记录":
    - listitem:
      - paragraph: 替换这份测试文稿，先让我核对差异。
      - text: 思考完成耗时 0 秒
      - region "工具调用":
        - button "工具调用 · 1"
      - paragraph: 已结束这次修改请求。
      - paragraph: 已处理时间 168 毫秒用量：40 token
      - button "复制回答"
      - button "喜欢这个回答"
      - button "不喜欢这个回答"
  - textbox "创作要求":
    - /placeholder: 说明这一章你想要什么
  - button "添加附件"
  - button "授权模式：请求批准"
  - button "管理自动参考范围"
  - button "本次知识范围：作者": 作者 本次知识范围：作者
  - text: 模型
  - progressbar "上下文使用"
  - tooltip "上下文使用 22 tokens · 上下文容量未知"
  - button "选择模型，当前模型 stub-writer":
    - status "模型": stub-writer
  - button "发送" [disabled]
```

# Test source

```ts
  1  | import { expect, test } from '@playwright/test';
  2  | import type { ChildProcess } from 'node:child_process';
  3  | import { writeFileSync } from 'node:fs';
  4  | import { tmpdir } from 'node:os';
  5  | import { join } from 'node:path';
  6  | import { startIsolatedBackend, startStubProvider, type IsolatedBackend } from './isolatedBackend';
  7  | import { fillSidebarSearch } from './sidebar';
  8  | 
  9  | const PORT = 4679;
  10 | const STUB_PORT = 4680;
  11 | const title = '核对文稿差异';
  12 | const path = '章节/差异验收.md';
  13 | const original = '旧正文：她还没有决定。\n';
  14 | const proposed = '新正文：她决定留在灯塔。\n';
  15 | let backend: IsolatedBackend;
  16 | let stub: ChildProcess;
  17 | let project = '';
  18 | 
  19 | test.beforeAll(async () => {
  20 |   backend = await startIsolatedBackend(PORT);
  21 |   const plan = join(tmpdir(), `authoring-approval-${process.pid}.json`);
  22 |   writeFileSync(plan, JSON.stringify([[{ id: 'preview-write-1', function: { name: 'write_file', arguments: { path, content: proposed, mode: 'replace' } } }]]), 'utf-8');
  23 |   stub = startStubProvider(join(process.cwd(), '..'), STUB_PORT, '已结束这次修改请求。', 0, plan);
  24 |   await expect.poll(async () => { try { return (await backend.api.get(`http://127.0.0.1:${STUB_PORT}/v1/models`)).status(); } catch { return 0; } }, { timeout: 30000 }).toBe(200);
  25 |   project = (await (await backend.api.get('/api/config')).json()).story.projectId;
  26 |   expect((await backend.api.post(`/api/notes/${encodeURIComponent(path)}?project_id=${project}`, { data: { content: original, if_absent: true, operation_id: 'seed-review-source' } })).ok()).toBe(true);
  27 |   expect((await backend.api.put(`/api/story/model-settings?project_id=${project}`, { data: { provider: 'openai', base_url: `http://127.0.0.1:${STUB_PORT}/v1`, model: 'stub-writer', api_key: 'sk-local-test', timeout_seconds: 30 } })).ok()).toBe(true);
  28 | });
  29 | test.afterAll(async () => { stub?.kill('SIGTERM'); await backend?.stop(); });
  30 | 
  31 | test('真实文件审批：先核对服务端diff、技术详情折叠，拒绝前后原稿不变', async ({ page }, info) => {
  32 |   test.setTimeout(120000);
  33 |   expect((await backend.api.post(`/api/agent/sessions?project_id=${project}`, { data: { title, authorization_mode: 'ask' } })).ok()).toBe(true);
  34 |   await page.setViewportSize({ width: 1440, height: 1000 });
  35 |   await page.goto(backend.origin);
  36 |   await fillSidebarSearch(page, title);
  37 |   await page.locator('#sidebar-task-list li').filter({ hasText: title }).getByTestId('sidebar-task-select').click();
  38 |   await page.getByRole('textbox', { name: '创作要求' }).fill('替换这份测试文稿，先让我核对差异。');
  39 |   await page.getByRole('button', { name: '发送', exact: true }).click();
> 40 |   await expect(page.getByTestId('interaction-detail')).toBeVisible({ timeout: 60000 });
     |                                                        ^ Error: expect(locator).toBeVisible() failed
  41 |   for (const theme of ['light', 'dark']) for (const width of [1440, 749, 390]) {
  42 |     await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 });
  43 |     await page.emulateMedia({ reducedMotion: 'reduce' });
  44 |     await page.evaluate(value => localStorage.setItem('storyide.theme.v1', value), theme);
  45 |     await page.reload();
  46 |     await fillSidebarSearch(page, title);
  47 |     await page.locator('#sidebar-task-list li').filter({ hasText: title }).getByTestId('sidebar-task-select').click();
  48 |     const detail = page.getByTestId('interaction-detail');
  49 |     await expect(detail.getByRole('region', { name: '变更摘要' })).toBeVisible();
  50 |     const technical = detail.getByText('技术详情').locator('..');
  51 |     await expect(technical).not.toHaveAttribute('open', '');
  52 |     await expect(detail.getByText('write_file', { exact: true })).not.toBeVisible();
  53 |     await detail.getByText('查看正文差异', { exact: true }).click();
  54 |     const diff = detail.getByRole('list', { name: '正文差异预览' });
  55 |     await expect(diff).toContainText(original.trim());
  56 |     await expect(diff).toContainText(proposed.trim());
  57 |     await expect(detail.getByRole('button', { name: '批准', exact: true })).toBeInViewport();
  58 |     await page.mouse.move(2, 2);
  59 |     await page.screenshot({ path: info.outputPath(`approval-review-${theme}-${width}.png`), animations: 'disabled' });
  60 |     expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
  61 |   }
  62 |   const read = async () => (await (await backend.api.get(`/api/notes/${encodeURIComponent(path)}?project_id=${project}`)).json()).content;
  63 |   expect(await read()).toBe(original);
  64 |   await page.getByTestId('interaction-detail').getByRole('button', { name: '拒绝', exact: true }).click();
  65 |   await expect(page.locator('[data-outcome="succeeded"]').first()).toBeVisible({ timeout: 60000 });
  66 |   expect(await read()).toBe(original);
  67 | });
  68 | 
```