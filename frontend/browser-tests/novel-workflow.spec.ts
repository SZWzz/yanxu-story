import { expect, test } from '@playwright/test';
import type { ChildProcess } from 'node:child_process';
import { join } from 'node:path';

import { DIFF_COLLECTIONS } from '../src/services/history';
import { startIsolatedBackend, startStubProvider, type IsolatedBackend } from './isolatedBackend';
import { chooseWorkflow } from './composerCommands';

/**
 * T20 §10.1 必跑链路：一条写完的创作流程，全程真后端 + 真生产产物。
 *
 * 计划要求的顺序是：新建 → 建目录/MD → 手改保存 → 引用选段 → 成果 → 对比 → 精修 →
 * 授权提交 → 刷新恢复 → 回收恢复。这里逐步都走产品路径，只有"模型答复"这一格由
 * `tests/stub_openai_server.py` 提供一个**协议形状正确的本地 OpenAI 端点**：
 * `agent_harness.py:432` 拒绝 fake/test provider 进入生产服务，而这条边界不为测试拆掉，
 * 所以能拆开的只有"谁生成文本"。回合的提交、流式解析、成果暂存、预览、修订、写盘、
 * 版本链与刷新恢复全部是真的（`tests/test_agent_stub_provider.py` 在 Python 层证明了
 * 同一件事，这条证明的是界面那一半）。**桩答的是固定句子，因此本文件不构成任何
 * 真实创作质量的证据**，真实 provider 记录是另一条（见 coverage §5）。
 *
 * 一处按作者裁定不承接，因此不在这条链路里：项目间 UI 切换器（旧版有，本版裁决保留未承接，
 * 这里改成用 API 建第二个项目并证明界面看不到它）。
 *
 * §10.1 的「Story Commit」那一步原先是**记名缺口**（前端 0 处引用 `/api/story/commits`）；
 * 现在由 ⑫ 走产品路径补上：存版、服务端算差异、刷新后仍读得回来。恢复那半段（含「恢复不动
 * 正文」的反面证据）在 `story-face.spec.ts` 的历史面用例里，不在这一条长链路里重复。
 */

const STUB_PORT = 4599;
const BACKEND_PORT = 4611;
// 走错的定位器不该把整条链路拖到超时：15s 拿不到就是拿不到。
test.use({ actionTimeout: 15_000 });
const STUB_TEXT = '脚步声停在门外，她没有抬头。';
const ORIGINAL = '# 第一章\n\n灯塔的光每六秒扫过一次。\n她数到第三下就听见了脚步声。\n';
const PASSAGE = '她数到第三下就听见了脚步声。';

const repoRoot = join(process.cwd(), '..');
let stub: ChildProcess;
let backend: IsolatedBackend;
let project = '';

/**
 * 这条链路会写**安装级**的模型设置（`story_model_settings` 存在 vault 的 `__global__` 行里），
 * 所以它不能借用 playwright.config 那个共享 webServer：写完之后，后面每个用例都会以为
 * "有一个能用的 provider"，`agent-workspace.spec.ts` 那条"连不上就老实说 provider_unavailable"
 * 就从断言失败开始变得无法解释。自己的后端、自己的空 vault、端口 4611，跑完一起丢。
 */
test.beforeAll(async () => {
  backend = await startIsolatedBackend(BACKEND_PORT);
  stub = startStubProvider(repoRoot, STUB_PORT, STUB_TEXT, 0);
  const deadline = Date.now() + 30_000;
  for (;;) {
    try {
      if ((await backend.api.get(`http://127.0.0.1:${STUB_PORT}/v1/models`)).ok()) break;
    } catch {
      // still starting
    }
    if (Date.now() > deadline) throw new Error(`stub provider never answered on ${STUB_PORT}`);
    await new Promise((resolve) => setTimeout(resolve, 200));
  }
  project = (await (await backend.api.get('/api/config')).json()).story.projectId;

  // 模型配置走产品自己的写入口（设置面板背后那条 PUT），不是往库里塞行。
  const configured = await backend.api.put(`/api/story/model-settings?project_id=${project}`, {
    data: {
      provider: 'openai',
      base_url: `http://127.0.0.1:${STUB_PORT}/v1`,
      model: 'stub-writer',
      api_key: 'sk-novel-workflow-canary',
      timeout_seconds: 20,
    },
  });
  expect(configured.status()).toBe(200);
});

test.afterAll(async () => {
  stub?.kill('SIGTERM');
  await backend?.stop();
});

async function noteText(path: string): Promise<string> {
  const response = await backend.api.get(`/api/notes/${encodeURIComponent(path)}?project_id=${project}`);
  expect(response.status()).toBe(200);
  return String((await response.json()).content ?? '');
}

test.describe('T20 §10.1 必跑链路', () => {
  test('建目录与文稿 → 手改保存 → 引用选段 → 成果 → 对比 → 精修 → 授权提交 → 刷新恢复 → 回收恢复 → Story Commit → 刷新', async ({ page }) => {
    test.setTimeout(180_000);
    const stamp = test.info().testId.replace(/[^A-Za-z0-9]/g, '').slice(-8);
    const fileName = `第一章-${stamp}`;
    let path = '';

    await page.setViewportSize({ width: 1600, height: 900 });
    await page.goto(`${backend.origin}/`);
    await page.getByTestId('app-nav-rail').getByRole('button', { name: '文稿', exact: true }).click();
    const tree = page.getByRole('tree', { name: '项目文件' });
    await expect(tree).toBeVisible();

    // ① 建目录：目录名由服务端决定（`新文件夹`、重名带序号）。差集要对着**服务端**的目录
    // 列表算，不能对着树的可见行算 —— 整条链路共用一个 vault，别的文件早就留下过
    // `新文件夹 2/3`，按可见行 diff 一次量出三个"新增"。
    const folderList = async () =>
      new Set<string>((await (await backend.api.get(`/api/notes?project_id=${project}`)).json()).folders ?? []);
    const beforeFolders = await folderList();
    await page.getByRole('button', { name: '新建文稿或目录' }).click();
    await page.getByRole('menuitem', { name: '新建目录' }).click();
    let createdFolder = '';
    await expect(async () => {
      const added = [...(await folderList())].filter((item) => !beforeFolders.has(item));
      expect(added.length).toBe(1);
      createdFolder = added[0];
    }).toPass({ timeout: 10_000 });
    await page.getByRole('button', { name: '刷新', exact: true }).click();
    const rowByPath = (target: string) =>
      page.locator(`[role="treeitem"][data-path=${JSON.stringify(target)}]`);
    // 点目录是"切换"而不是"展开"，所以按 aria-expanded 决定要不要点。
    const ensureFolderOpen = async () => {
      const expandTree = page.getByRole('button', { name: '展开草稿树', exact: true });
      if (await expandTree.isVisible()) await expandTree.click();
      const folder = rowByPath(createdFolder);
      await expect(folder).toBeVisible();
      if ((await folder.getAttribute('aria-expanded')) !== 'true') await folder.click();
      await expect(folder).toHaveAttribute('aria-expanded', 'true');
    };
    await expect(rowByPath(createdFolder)).toBeVisible();
    path = `${createdFolder}/${fileName}.md`;

    // ② 建 MD：磁盘上有文件、身份表里有这一行，树才许出现它（T10 定的口径）。
    const seeded = await backend.api.post(`/api/notes/${encodeURIComponent(path)}?project_id=${project}`, {
      data: { content: ORIGINAL, if_absent: true, operation_id: `canary-seed-${stamp}` },
    });
    expect(seeded.status()).toBe(200);
    await page.getByRole('button', { name: '刷新', exact: true }).click();
    // 新文件在刚建的目录里，目录默认折叠：先展开，才谈得上"树上看得见"。
    // 行的可及名里带着"… 的操作菜单"，按名字 exact 匹配会永远等不到；一律按 data-path 定位。
    await ensureFolderOpen();
    const row = rowByPath(path);
    await expect(row).toBeVisible();
    await row.click();
    const editor = page.getByRole('textbox', { name: '文档正文' });
    await expect(editor).toBeVisible();

    // ③ 手改保存：在末尾敲一句，自动保存写回服务端。
    await editor.click();
    await page.keyboard.press('End');
    await page.keyboard.type('门外的风把沙粒推到了门槛。');
    await expect(page.getByText(/已保存|已同步/).first()).toBeVisible({ timeout: 15_000 });
    const afterManual = await noteText(path);
    expect(afterManual).toContain('门外的风把沙粒推到了门槛。');

    // ④ 引用选段：直接点到那一行再整行选中，并且**断言界面报出来的字符区间**就是我以为
    // 的那一段 —— 上一版用 Control+Home + ArrowDown 走位，选到的其实不是那一段，于是
    // "局部重写"看起来像替换了整篇，缺陷其实是夹具。
    const start = ORIGINAL.indexOf(PASSAGE);
    const end = start + PASSAGE.length;
    const returnToTask = page.getByRole('button', { name: '返回任务', exact: true });
    if (await returnToTask.isVisible().catch(() => false)) {
      await returnToTask.click();
    }
    await editor.click();
    const passageLine = page.locator('.cm-line', { hasText: PASSAGE });
    await passageLine.click();
    await page.keyboard.press('Home');
    await page.keyboard.down('Shift');
    await page.keyboard.press('End');
    await page.keyboard.up('Shift');
    await page.getByTestId('bubble-quote-selection').click();
    await expect(page.getByTestId('composer-quoted-passage')).toContainText(`${fileName} 第 ${start + 1}–${end} 字`, {
      timeout: 10_000,
    });

    // ⑤ 新建任务 + 选「局部重写」+ 发送。会话 id 从这一笔请求上取，不靠"侧栏最新一条"猜。
    await page.getByRole('complementary', { name: '项目与创作任务' }).getByRole('button', { name: /新建(对话|创作任务|任务)/ }).click();
    await expect(page.getByRole('button', { name: '正在创建对话' })).toHaveCount(0);
    await expect(page.getByRole('textbox', { name: '创作要求' })).toBeEditable({ timeout: 30_000 });
    await expect(page.getByTestId('composer-quoted-passage')).toContainText(fileName);
    await chooseWorkflow(page, '局部重写');
    await page.getByLabel('创作要求').fill('把这一段改紧一点，只留动作和声音。');
    const sent = page.waitForRequest(
      (req) => req.method() === 'POST' && /\/api\/agent\/sessions\/[^/]+\/messages$/.test(new URL(req.url()).pathname),
    );
    await page.getByRole('button', { name: '发送', exact: true }).click();
    const session = new URL((await sent).url()).pathname.split('/')[4];
    expect(session).toMatch(/^agent_session_/);

    // ⑥ 回合落到服务端，主对话保留原答复和草稿入口。
    const trigger = page.getByTestId('draft-review-trigger');
    await expect(trigger).toBeVisible({ timeout: 60_000 });
    await expect(
      page.locator('ol[aria-label="任务记录"]').getByText(STUB_TEXT),
      '回合没有把流式答复落到时间线上',
    ).toBeVisible({ timeout: 30_000 });
    await trigger.click();
    const card = page.getByTestId('docked-draft').locator('[data-artifact]');
    await expect(card).toBeVisible();
    const artifactId = (await card.getAttribute('data-artifact')) ?? '';
    expect(artifactId).toMatch(/^agent_artifact_/);
    const listed = await (await backend.api.get(`/api/agent/sessions/${session}/artifacts?project_id=${project}`)).json();
    const staged = listed.artifacts.find((item: { artifact_id: string }) => item.artifact_id === artifactId);
    expect(staged, '界面有卡片，服务端却没有这条成果').toBeTruthy();
    expect(staged.applicable).toBe(true);

    // ⑦ 对比：diff 的"后来"那一半由服务端算（apply-preview），界面不自己拼。
    await expect(card.getByTestId('artifact-diff')).toContainText(PASSAGE, { timeout: 20_000 });
    await expect(card.getByRole('button', { name: /应用到目标文档/ })).toBeVisible();

    // ⑧ 精修：保存修订要产生新版本，旧版本仍是作者看过的那一份。
    await card.getByRole('button', { name: /^修订$/ }).click();
    const body = card.getByLabel('成果正文');
    await body.fill(`${STUB_TEXT}门外的人停了两秒，才又敲下去。`);
    const saved = page.waitForResponse(response => response.request().method() === 'PATCH'
      && new URL(response.url()).pathname === '/api/agent/sessions/' + session + '/artifacts/' + artifactId);
    await card.getByRole('button', { name: '保存修订', exact: true }).click();
    expect((await saved).ok()).toBe(true);
    const revised = await (
      await backend.api.get(`/api/agent/sessions/${session}/artifacts?project_id=${project}`)
    ).json();
    const after = revised.artifacts.find((item: { artifact_id: string }) => item.artifact_id === artifactId);
    expect(after.artifact_version).toBeGreaterThan(staged.artifact_version);

    // ⑨ 授权提交：作者点下去的那一次写入，落点必须是被引用的那一段。
    await expect(card.getByTestId('artifact-diff')).toContainText('门外的人停了两秒，才又敲下去。');
    await card.getByRole('button', { name: /应用到目标文档/ }).click();
    await expect(card.getByTestId('artifact-applied-result')).toBeVisible({ timeout: 20_000 });
    const appliedText = await noteText(path);
    expect(appliedText).toContain(`${STUB_TEXT}门外的人停了两秒，才又敲下去。`);
    expect(appliedText, '局部重写替换了整篇，而不只是被引用的那一段').toContain('门外的风把沙粒推到了门槛。');
    expect(appliedText).not.toContain(PASSAGE);

    // ⑩ 刷新恢复：重载之后，服务端的记录仍然说这一回合成功、这份成果已应用、磁盘仍是应用后的版本。
    await page.reload();
    await page.getByTestId('app-nav-rail').getByRole('button', { name: '文稿', exact: true }).click();
    await expect(tree).toBeVisible();
    const reopened = await (
      await backend.api.get(`/api/agent/sessions/${session}?project_id=${project}`)
    ).json();
    expect(reopened.turns.at(-1).status).toBe('succeeded');
    expect(reopened.turns.at(-1).prompt).toContain('把这一段改紧一点');
    const reread = await (
      await backend.api.get(`/api/agent/sessions/${session}/artifacts?project_id=${project}`)
    ).json();
    const remembered = reread.artifacts.find((item: { artifact_id: string }) => item.artifact_id === artifactId);
    expect(remembered.status).toBe('applied');
    expect(remembered.applied_operation_id).toBeTruthy();
    expect(await noteText(path)).toContain(STUB_TEXT);

    // ⑪ 回收恢复：进回收区再回来，字节与身份都得原样。
    // 重载之后目录又回到折叠态，先展开才点得到里面那一份。
    await ensureFolderOpen();
    const target = rowByPath(path);
    await expect(target).toBeVisible();
    await target.click();
    await page.getByRole('button', { name: '收起文稿工作区', exact: true }).click();
    await page.getByTestId('app-nav-rail').getByRole('button', { name: '文稿', exact: true }).click();
    await ensureFolderOpen();
    await expect(target).toBeVisible();
    // 走行菜单而不是 Delete 键：点过一行也会把文档打开，Delete 落在编辑器焦点上就变成
    // 删字符，而不是删文件 —— 上一版正是这样把"没删掉"读成了缺陷。
    await target.getByRole('button', { name: /的操作菜单$/ }).click();
    await page.getByRole('menu').getByRole('menuitem', { name: '移入回收区', exact: true }).click();
    await expect(target).toBeHidden({ timeout: 20_000 });
    const gone = await backend.api.get(`/api/notes/${encodeURIComponent(path)}?project_id=${project}`);
    expect(gone.status(), '文件进了回收区却还能按原路径读到').toBe(404);
    await page.getByRole('button', { name: /^回收区/ }).click();
    // 面板里第一条不一定是我这一份：整条链路共用一个 vault，别的文件也进过回收区。
    // 按条目自己显示的 `title=path` 定位，再点它那一行的恢复。
    const trashEntry = page.locator('li')
      .filter({ has: page.getByRole('button', { name: '恢复', exact: true }) })
      .filter({ has: page.locator(`span[title="${path}"]`) });
    await expect(trashEntry).toHaveCount(1);
    await trashEntry.getByRole('button', { name: /^恢复$/ }).click();
    await page.getByRole('button', { name: '刷新', exact: true }).click();
    await expect(target).toBeVisible({ timeout: 20_000 }).catch(async () => {
      await ensureFolderOpen();
      await expect(target).toBeVisible({ timeout: 20_000 });
    });
    expect(await noteText(path)).toContain(STUB_TEXT);

    // ⑫ Story Commit：作者把此刻的结构化状态存成一版，再**刷新**证明它活在服务端而不是内存里。
    await page.getByRole('button', { name: '版本管理', exact: true }).click();
    await expect(page.getByTestId('version-canon')).toBeVisible();
    const commitMessage = `定稿-${stamp}`;
    await page.getByLabel('本版说明').fill(commitMessage);
    await page.getByRole('button', { name: '存为新版本' }).click();
    const commitRow = page.getByTestId('version-commit-row').filter({ hasText: commitMessage });
    await expect(commitRow).toBeVisible();
    const listedCommits = (
      await (await backend.api.get(`/api/story/commits?project_id=${project}`)).json()
    ).commits;
    const committed = listedCommits.find((item: { message: string }) => item.message === commitMessage);
    expect(committed, '界面有这一行，服务端却没有这条提交').toBeTruthy();
    expect(committed.project_id).toBe(project);
    const commitDiff = await (
      await backend.api.get(`/api/story/commits/${committed.id}/diff?project_id=${project}`)
    ).json();
    expect(commitDiff.base_commit_id).toBe(committed.id);
    // 差异的**形状**从运行时核一遍：服务端少答一组，作者看到的"没有差异"就是假的
    // （源码级的那道门禁在 `tests/test_story_history_gates.py`，它管的是清单本身）。
    const envelope = new Set(['project_id', 'base_commit_id', 'target_commit_id', 'project_changed']);
    const groups = Object.keys(commitDiff).filter((key) => !envelope.has(key));
    expect(new Set(groups)).toEqual(new Set<string>(DIFF_COLLECTIONS));
    expect(
      groups.every(
        (key) =>
          Array.isArray(commitDiff[key].added) &&
          Array.isArray(commitDiff[key].removed) &&
          Array.isArray(commitDiff[key].changed),
      ),
      '有一组差异不是 {added, removed, changed} 的形状',
    ).toBe(true);
    // 这一版存的就是此刻，所以它该被诚实地报成"没有差异"—— 界面上也不许多造出变化来。
    expect(commitDiff.project_changed).toBe(false);
    await commitRow.click();
    await expect(page.getByTestId('version-diff')).toContainText('没有差异');

    await page.reload();
    await page.getByRole('button', { name: '版本管理', exact: true }).click();
    await expect(
      page.getByTestId('version-commit-row').filter({ hasText: commitMessage }),
      '刷新之后这一版读不回来了',
    ).toBeVisible();
    // 正文仍是被应用后的那一份：存版不改文件，恢复面也就没有理由动过它。
    expect(await noteText(path)).toContain(STUB_TEXT);

    // ⑬ 项目隔离：本版没有 UI 切换器（作者裁定未承接），那就证明第二个项目的数据不会漏进这一面。
    const other = `canary-${stamp}`;
    const created = await backend.api.post('/api/story/projects', { data: { project_id: other, name: '另一个项目' } });
    expect(created.status()).toBe(200);
    await backend.api.post(`/api/notes/${encodeURIComponent('别的项目的文件.md')}?project_id=${other}`, {
      data: { content: '# 别的\n\n不属于这个项目。\n', if_absent: true, operation_id: `canary-other-${stamp}` },
    });
    await page.getByRole('navigation', { name: '项目内容' })
      .getByRole('button', { name: /^文稿/ })
      .click();
    await page.getByRole('button', { name: '刷新', exact: true }).click();
    await expect(tree.getByRole('treeitem', { name: /别的项目的文件/ })).toHaveCount(0);
    const inOther = await backend.api.get(`/api/notes/${encodeURIComponent('别的项目的文件.md')}?project_id=${other}`);
    expect(inOther.status()).toBe(200);
  });
});
