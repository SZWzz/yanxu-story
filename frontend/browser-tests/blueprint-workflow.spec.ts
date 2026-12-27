import type { ChildProcess } from 'node:child_process';
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { createServer, type AddressInfo } from 'node:net';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

import { expect, test, type Locator, type Page } from '@playwright/test';
import { startIsolatedBackend, startStubProvider, type IsolatedBackend } from './isolatedBackend';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';

/**
 * 蓝图工作区：无模型也能手工走完的那条链（B14）。
 *
 * 这一支**不假装有模型**：全程只有作者打字、保存工作副本、采用版本，没有任何 Provider 调用。
 * 断言分两层：界面上的真实状态，和服务端上的真实事实（正文/正典一个字节都没动）。
 */

let project = '';

/**
 * 这个文件里既有「自带隔离后端」的用例，也有直接用共享工作区的用例。后者不能在
 * 一次性 vault 还停在首屏初始化时开跑——初始化弹窗会拦住所有点击。
 */
test.beforeAll(async ({ request }) => {
  await ensureExistingStoryWorkspace(request);
});

test.beforeEach(async ({ request }) => {
  project = (await (await request.get('/api/config')).json()).story.projectId;
});

function stamp(info: import('@playwright/test').TestInfo) {
  return info.testId.replace(/[^A-Za-z0-9]/g, '').slice(-8);
}

/** 左栏「蓝图」在收起/展开两种摆法下各有一个同名入口：点可见的那一个。 */
/**
 * 2026-12-11：提案审阅与版本历史搬到版本管理页。蓝图工作区那条「版本与提案」折叠条
 * 已经拆掉——AI 动作、起草来源、工作流、审稿直接留在内容面，提案去版本页确认。
 */
async function openProposalInbox(page: Page) {
  await page.getByRole('button', { name: '版本管理', exact: true }).first().click();
  const pane = page.getByTestId('version-workspace');
  await expect(pane).toBeVisible();
  await pane.getByTestId('version-tab-proposals').click();
  return pane;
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

async function tabTo(page: Page, target: Locator) {
  await expect(target).toBeVisible();
  for (let index = 0; index < 500; index += 1) {
    if (await target.evaluate((element) => element === document.activeElement).catch(() => false)) return;
    await page.keyboard.press('Tab');
  }
  throw new Error('Tab 序列没有到达预期控件');
}

async function keyboardActivate(page: Page, candidates: Locator) {
  const count = await candidates.count();
  for (let index = 0; index < count; index += 1) {
    const candidate = candidates.nth(index);
    if (!await candidate.isVisible()) continue;
    await tabTo(page, candidate);
    await page.keyboard.press('Enter');
    return;
  }
  throw new Error('找不到可见的键盘目标');
}

async function freePort(): Promise<number> {
  const server = createServer();
  await new Promise<void>((resolve, reject) => {
    server.once('error', reject);
    server.listen(0, '127.0.0.1', resolve);
  });
  const address = server.address() as AddressInfo;
  await new Promise<void>((resolve, reject) => server.close((error) => error ? reject(error) : resolve()));
  return address.port;
}

async function selectAgentSession(page: Page, title: string) {
  const sidebar = page.locator('aside[aria-label="项目与创作任务"]');
  if (!await sidebar.isVisible().catch(() => false)) {
    await page.getByTestId('app-nav-rail').getByRole('button', { name: '对话', exact: true }).click();
  }
  const expand = page.getByRole('button', { name: '展开任务侧栏', exact: true });
  if (await expand.isVisible().catch(() => false)) await expand.click();
  const search = sidebar.getByRole('searchbox');
  if (!await search.isVisible().catch(() => false)) {
    await sidebar.getByRole('button', { name: '搜索对话', exact: true }).click();
  }
  await search.fill(title);
  const row = page.locator('#sidebar-task-list li').filter({ hasText: title });
  await expect(row).toHaveCount(1);
  await row.getByTestId('sidebar-task-select').click();
}

/** 「正文没被动过」只跟这几个字段有关：状态、当前版本、正文 hash、章约束。 */
function manuscriptSnapshot(chapter: Record<string, unknown>) {
  return {
    content_hash: chapter.content_hash ?? null,
    current_revision_id: chapter.current_revision_id ?? null,
    status: chapter.status ?? null,
    contract: chapter.contract ?? null,
  };
}

function manuscriptBodySnapshot(chapter: Record<string, unknown>) {
  return {
    content_hash: chapter.content_hash ?? null,
    current_revision_id: chapter.current_revision_id ?? null,
    status: chapter.status ?? null,
  };
}

function providerTextValues(value: unknown, depth = 0): string[] {
  if (typeof value === 'string') {
    if (depth >= 8) return [value];
    try {
      const nested: unknown = JSON.parse(value);
      if (typeof nested !== 'string') return [value, ...providerTextValues(nested, depth + 1)];
    } catch {
      // Provider messages often contain ordinary prose rather than nested JSON.
    }
    return [value];
  }
  if (Array.isArray(value)) return value.flatMap((item) => providerTextValues(item, depth));
  if (value && typeof value === 'object') {
    return Object.values(value).flatMap((item) => providerTextValues(item, depth));
  }
  return [];
}

test('无模型：全书蓝图手工编辑→保存→采用，正文与正典都不动', async ({ page, request }) => {
  const suffix = stamp(test.info());
  const title = `蓝图验收-${suffix}`;
  const created = await request.post(`/api/story/chapters?project_id=${project}`, {
    data: {
      note_path: `章节/${suffix}.md`,
      title,
      content: `# ${title}\n\n她推开了门。\n`,
      status: 'drafting',
    },
  });
  expect(created.status()).toBe(200);
  const chapter = (await created.json()) as { id: string };
  const readChapter = async () =>
    (await (await request.get(`/api/story/chapters/${chapter.id}?project_id=${project}`)).json()) as Record<
      string,
      unknown
    >;
  const before = manuscriptSnapshot(await readChapter());
  const entitiesBefore = await (await request.get(`/api/story/entities?project_id=${project}`)).json();

  await page.setViewportSize({ width: 1280, height: 720 });
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await openBlueprintSection(page);

  // 空态用真实填写计数与字段占位表达，不补造规划内容。
  await expect(page.getByRole('heading', { name: '全书蓝图', exact: true })).toBeVisible();
  await expect(page.getByText('0 / 6 已填写', { exact: true })).toBeVisible();
  // 2026-12-11：版本事实从底部的折叠条挪到了标题旁的状态胶囊。
  const contentCard = page.getByTestId('blueprint-content-card');
  await expect(contentCard.getByText('尚未开始', { exact: true }).first()).toBeVisible();
  await page.screenshot({ path: test.info().outputPath('blueprint-book-empty-1280.png'), fullPage: true });

  await page.getByRole('button', { name: '编辑蓝图' }).click();
  await page.getByRole('textbox', { name: '创作前提' }).fill(`她在灯塔里等一个人回来。-${suffix}`);
  await page.getByRole('button', { name: '保存工作副本' }).click();
  await expect(
    page.getByText('工作副本已保存；采用版本尚未改变，需要点「采用此版本」。'),
  ).toBeVisible();

  await page.getByRole('button', { name: '采用此版本' }).click();
  await expect(page.getByText('已采用。当前蓝图版本已更新；正文与章节状态未被改动。')).toBeVisible();
  await expect(contentCard.getByText('尚未开始', { exact: true })).toHaveCount(0);
  await page.screenshot({ path: test.info().outputPath('blueprint-book-adopted-1280.png'), fullPage: true });

  // 服务端事实：这一版真的被采用了……
  const blueprint = (await (
    await request.get(`/api/story/blueprints/current?scope_key=book&project_id=${project}`)
  ).json()) as Record<string, unknown>;
  expect(typeof blueprint.adopted_revision_id).toBe('string');
  expect(String((blueprint.content as { premise?: string }).premise ?? '')).toContain(suffix);
  // ……而正文、章状态与正典一个字节没动。
  expect(manuscriptSnapshot(await readChapter())).toEqual(before);
  expect(await (await request.get(`/api/story/entities?project_id=${project}`)).json()).toEqual(entitiesBefore);

  // 窄屏不横向溢出；键盘够得到编辑动作（焦点真的落在它上面）。
  for (const width of [768, 390]) {
    await page.setViewportSize({ width, height: 844 });
    const dimensions = await page.evaluate(() => ({
      viewport: window.innerWidth,
      document: document.documentElement.scrollWidth,
    }));
    expect(dimensions.document, `${width}px 下蓝图工作区横向溢出`).toBeLessThanOrEqual(dimensions.viewport);
    await page.screenshot({ path: test.info().outputPath(`blueprint-book-${width}.png`), fullPage: true });
  }
  await page.setViewportSize({ width: 1280, height: 720 });
  const saveButton = page.getByRole('button', { name: '保存工作副本' });
  await saveButton.focus();
  expect(await saveButton.evaluate((node) => node === document.activeElement)).toBe(true);
});

test('本章蓝图：从真实目录建章→编辑→保存→采用，正文 revision/status 不变', async ({ page, request }) => {
  const suffix = stamp(test.info());
  const title = `本章蓝图-${suffix}`;

  await page.setViewportSize({ width: 1280, height: 720 });
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await openBlueprintSection(page);

  // 建章走蓝图里的真实目录入口（不是拿文件名/标题猜一章出来）。
  await page.getByRole('textbox', { name: '新建章节标题' }).fill(title);
  await page.getByRole('button', { name: '新建章节并打开蓝图' }).click();
  await expect(page.getByRole('heading', { name: '章节蓝图' })).toBeVisible();
  // 新章在真实目录里有一行（点它就能切到那一章的作用域）。
  await expect(page.getByRole('button', { name: title, exact: true })).toBeVisible();

  // 建章之后正文才存在，快照以那一刻为准：采用蓝图不许再动它。
  const list = (await (await request.get(`/api/story/chapters?project_id=${project}`)).json()) as {
    chapters: { id: string; title: string }[];
  };
  const row = list.chapters.find((item) => item.title === title);
  expect(row, `章节目录里应该有刚建的 ${title}`).toBeTruthy();
  const chapterId = (row as { id: string }).id;
  const readChapter = async () =>
    (await (await request.get(`/api/story/chapters/${chapterId}?project_id=${project}`)).json()) as Record<
      string,
      unknown
    >;
  const before = manuscriptBodySnapshot(await readChapter());

  await page.getByRole('button', { name: '编辑蓝图' }).click();
  await page.getByRole('textbox', { name: '本章目的' }).fill(`把关口挪到灯塔顶层。-${suffix}`);
  await page.getByRole('button', { name: '保存工作副本' }).click();
  await expect(
    page.getByText('工作副本已保存；采用版本尚未改变，需要点「采用此版本」。'),
  ).toBeVisible();
  await page.getByRole('button', { name: '采用此版本' }).click();
  await expect(page.getByText('已采用。当前蓝图版本已更新；正文与章节状态未被改动。')).toBeVisible();
  await page.screenshot({ path: test.info().outputPath('blueprint-chapter-1280.png'), fullPage: true });

  const blueprint = (await (
    await request.get(`/api/story/blueprints/current?scope_key=chapter:${chapterId}&project_id=${project}`)
  ).json()) as Record<string, unknown>;
  expect(typeof blueprint.adopted_revision_id).toBe('string');
  expect(String((blueprint.content as { purpose?: string }).purpose ?? '')).toContain(suffix);
  // 采用只改规划：正文 hash、当前 revision、章状态不变；章 contract 记录新采用的规划元数据。
  const after = await readChapter();
  expect(manuscriptBodySnapshot(after)).toEqual(before);
  expect(after.contract).toMatchObject({
    goals: [],
    blueprint: {
      purpose: (blueprint.content as { purpose?: string }).purpose,
      adopted_revision_id: blueprint.adopted_revision_id,
    },
  });
});

test('深色键盘路径：进目录、编辑采用、打开引用并返回；断点均无横溢', async ({ page, request }) => {
  const suffix = stamp(test.info());
  const title = `键盘蓝图章-${suffix}`;
  const entityName = `键盘引用资料-${suffix}`;
  const entityResponse = await request.post(`/api/story/entities?project_id=${project}`, {
    data: { kind: 'character', name: entityName, summary: '用于蓝图引用键盘验收。' },
  });
  expect(entityResponse.status()).toBe(200);
  const entity = await entityResponse.json() as { id: string };
  const chapterResponse = await request.post(`/api/story/chapters?project_id=${project}`, {
    data: {
      title,
      note_path: `章节/${title}.md`,
      content: `# ${title}\n\n正文由验收夹具预置。\n`,
      status: 'planned',
    },
  });
  expect(chapterResponse.status()).toBe(200);
  const chapter = await chapterResponse.json() as { id: string };

  const scopeKey = `chapter:${chapter.id}`;
  const currentResponse = await request.get(
    `/api/story/blueprints/current?scope_key=${encodeURIComponent(scopeKey)}&project_id=${project}`,
  );
  expect(currentResponse.status()).toBe(200);
  const current = await currentResponse.json() as {
    content: Record<string, unknown>;
    content_hash: string;
    adopted_revision_id: string | null;
    target_ref: { book_revision_id: string | null };
  };
  const initialContent = { ...current.content, references: [{ kind: 'entity', id: entity.id }] };
  const saveResponse = await request.post(`/api/story/blueprints/drafts?project_id=${project}`, {
    data: {
      scope_key: scopeKey,
      content: initialContent,
      base_content_hash: current.content_hash,
      base_adopted_revision_id: current.adopted_revision_id,
      base_book_revision_id: current.target_ref.book_revision_id,
      operation_id: `pw-keyboard-save-${suffix}`,
    },
  });
  expect(saveResponse.status()).toBe(200);
  const draft = await saveResponse.json() as { draft_id: string; revision: number };
  const adoptResponse = await request.post(`/api/story/blueprints/adopt?project_id=${project}`, {
    data: {
      draft_id: draft.draft_id,
      expected_draft_revision: draft.revision,
      expected_current_hash: current.content_hash,
      expected_adopted_revision_id: current.adopted_revision_id,
      operation_id: `pw-keyboard-adopt-${suffix}`,
    },
  });
  expect(adoptResponse.status()).toBe(200);

  // Real Chromium at desktop size; the dark preference is applied before the app boots.
  await page.addInitScript(() => localStorage.setItem('storyide.theme.v1', 'dark'));
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await expect(page.locator('html')).toHaveClass(/dark/);

  // Open settings from the keyboard, then Escape returns focus and inerts the hidden pane.
  const settingsButton = page.getByRole('button', { name: '设置', exact: true });
  await keyboardActivate(page, settingsButton);
  const settingsPanel = page.getByTestId('settings-panel');
  const settingsPane = page.getByTestId('settings-pane');
  await expect(settingsPanel).toBeVisible();
  expect(await settingsPane.evaluate((element) => element.hasAttribute('inert'))).toBe(false);
  await page.keyboard.press('Escape');
  await expect(settingsPanel).toBeHidden();
  expect(await settingsPane.evaluate((element) => element.hasAttribute('inert'))).toBe(true);
  await expect(settingsButton).toBeFocused();

  await keyboardActivate(page, page.getByRole('button', { name: '蓝图', exact: true }));
  // `name` 默认按子串匹配，而 `全书蓝图工作副本`（BlueprintEditor 里的 h3）也含这四个字，
  // 于是这句命中两个标题、strict 模式直接报错。意图是工作区那个 h2，所以收紧成 exact。
  await expect(page.getByRole('heading', { name: '全书蓝图', exact: true })).toBeVisible();
  const chapterRow = page.getByTestId('blueprint-workspace').getByRole('button', { name: title, exact: true });
  await expect(chapterRow).toBeVisible();
  await keyboardActivate(page, chapterRow);
  await expect(page.getByRole('heading', { name: '章节蓝图' })).toBeVisible();

  const editButton = page.getByRole('button', { name: '编辑蓝图', exact: true });
  await expect(editButton).toBeVisible();
  await keyboardActivate(page, editButton);
  const purpose = page.getByRole('textbox', { name: '本章目的' });
  await tabTo(page, purpose);
  const typedPurpose = `键盘录入并确认采用-${suffix}`;
  await page.keyboard.insertText(typedPurpose);
  const saveButton = page.getByRole('button', { name: '保存工作副本', exact: true });
  await tabTo(page, saveButton);
  await page.keyboard.press('Enter');
  await expect(page.getByText('工作副本已保存；采用版本尚未改变，需要点「采用此版本」。')).toBeVisible();
  const adoptButton = page.getByRole('button', { name: '采用此版本', exact: true });
  await tabTo(page, adoptButton);
  await page.keyboard.press('Enter');
  await expect(page.getByText('已采用。当前蓝图版本已更新；正文与章节状态未被改动。')).toBeVisible();
  await expect(page.locator('html')).toHaveClass(/dark/);
  await page.screenshot({ path: test.info().outputPath('blueprint-keyboard-dark-1280x720.png') });

  const referenceButton = page.getByRole('button', { name: `到故事资料 ${entity.id}`, exact: true });
  await expect(referenceButton).toBeVisible();
  await keyboardActivate(page, referenceButton);
  await expect(page.getByTestId('story-panel')).toBeVisible();
  await keyboardActivate(page, page.getByRole('button', { name: '蓝图', exact: true }));
  await expect(page.getByTestId('blueprint-workspace')).toBeVisible();
  await expect(page.getByRole('heading', { name: '章节蓝图' })).toBeVisible();
  await expect(page.getByText(entityName)).toBeVisible();

  const assertAndCapture = async (width: number, height: number, filename: string) => {
    await page.setViewportSize({ width, height });
    const geometry = await page.evaluate(() => {
      const root = document.documentElement;
      const workspace = document.querySelector<HTMLElement>('[data-testid="blueprint-workspace"]');
      const rect = workspace?.getBoundingClientRect();
      return {
        clientWidth: root.clientWidth,
        scrollWidth: root.scrollWidth,
        left: rect?.left ?? -1,
        right: rect?.right ?? Number.POSITIVE_INFINITY,
      };
    });
    expect(geometry.scrollWidth).toBeLessThanOrEqual(geometry.clientWidth);
    expect(geometry.left).toBeGreaterThanOrEqual(0);
    expect(geometry.right).toBeLessThanOrEqual(geometry.clientWidth + 1);
    await page.screenshot({ path: test.info().outputPath(filename) });
  };
  await assertAndCapture(768, 844, 'blueprint-keyboard-dark-768x844.png');
  await assertAndCapture(390, 844, 'blueprint-keyboard-dark-390x844.png');
});

type AiProposalScope = 'book' | 'chapter';

async function exerciseAiProposalFlow(
  browser: import('@playwright/test').Browser,
  scope: AiProposalScope,
  testInfo: import('@playwright/test').TestInfo,
  changeBookAfterProposal = false,
) {
  const backendPort = await freePort();
  const stubPort = await freePort();
  const repoRoot = join(process.cwd(), '..');
  const planDir = mkdtempSync(join(tmpdir(), 'storyide-blueprint-proposal-'));
  const planFile = join(planDir, 'tool-plan.json');
  let backend: IsolatedBackend | undefined;
  let stub: ChildProcess | undefined;
  let context: import('@playwright/test').BrowserContext | undefined;

  try {
    backend = await startIsolatedBackend(backendPort);
    const projectId = String((await (await backend.api.get('/api/config')).json()).story.projectId);
    const suffix = stamp(testInfo);
    const title = `蓝图提案章-${suffix}`;
    const createdChapter = await backend.api.post(`/api/story/chapters?project_id=${projectId}`, {
      data: {
        note_path: `章节/${suffix}.md`,
        title,
        content: `# ${title}\n\n她在灯塔里等候。\n`,
        status: 'drafting',
      },
    });
    expect(createdChapter.status()).toBe(200);
    const chapter = (await createdChapter.json()) as { id: string };
    const readChapter = async () =>
      await (await backend!.api.get(`/api/story/chapters/${chapter.id}?project_id=${projectId}`)).json();
    const chapterBefore = await readChapter();
    const entitiesBefore = await (await backend.api.get(`/api/story/entities?project_id=${projectId}`)).json();
    const scopeKey = scope === 'book' ? 'book' : `chapter:${chapter.id}`;
    const adoptBookVersion = async (premise: string, label: string) => {
      const bookCurrentResponse = await backend!.api.get(
        `/api/story/blueprints/current?scope_key=book&project_id=${projectId}`,
      );
      expect(bookCurrentResponse.status()).toBe(200);
      const bookCurrent = await bookCurrentResponse.json() as {
        content: Record<string, unknown>;
        content_hash: string;
        adopted_revision_id: string | null;
        target_ref: { book_revision_id: string | null };
      };
      const saved = await backend!.api.post(`/api/story/blueprints/drafts?project_id=${projectId}`, {
        data: {
          scope_key: 'book',
          content: { ...bookCurrent.content, premise },
          base_content_hash: bookCurrent.content_hash,
          base_adopted_revision_id: bookCurrent.adopted_revision_id,
          base_book_revision_id: bookCurrent.target_ref.book_revision_id,
          operation_id: `pw-book-${label}-save-${suffix}`,
        },
      });
      expect(saved.status(), await saved.text()).toBe(200);
      const draft = await saved.json() as { draft_id: string; revision: number };
      const adopted = await backend!.api.post(`/api/story/blueprints/adopt?project_id=${projectId}`, {
        data: {
          draft_id: draft.draft_id,
          expected_draft_revision: draft.revision,
          expected_current_hash: bookCurrent.content_hash,
          expected_adopted_revision_id: bookCurrent.adopted_revision_id,
          operation_id: `pw-book-${label}-adopt-${suffix}`,
        },
      });
      expect(adopted.status(), await adopted.text()).toBe(200);
    };
    if (changeBookAfterProposal) {
      expect(scope).toBe('chapter');
      await adoptBookVersion(`全书 V1-${suffix}`, 'v1');
    }
    const currentUrl = `/api/story/blueprints/current?scope_key=${encodeURIComponent(scopeKey)}&project_id=${projectId}`;

    const currentResponse = await backend.api.get(
      currentUrl,
    );
    expect(currentResponse.status()).toBe(200);
    const current = (await currentResponse.json()) as {
      target_ref: {
        current_content_hash: string;
        adopted_revision_id: string | null;
        book_revision_id: string | null;
      };
      adopted_revision_id: string | null;
    };
    const proposal = scope === 'book'
      ? {
        kind: 'book',
        premise: '模型提案：灯塔守夜人等待失踪的姐姐。',
        themes: '等待与和解',
        synopsis: '守夜人通过灯光找到姐姐留下的航路。',
        structure: '发现信号；追查航路；在风暴后重逢。',
        style_requirements: '短句，克制。',
        author_notes: '',
        references: [],
        thread_plans: [],
        chapter_notes: [],
      }
      : {
        kind: 'chapter',
        title,
        purpose: '模型提案：守夜人确认信号来自姐姐。',
        goals: [{ id: 'goal-model', text: '确认灯塔信号与姐姐有关。' }],
        direction: '先核对灯光节奏，再寻找航路记录。',
        outline: [{ id: 'beat-model', text: '守夜人发现信号间隔被人为改变。' }],
        conflict_and_emotion: '守夜人担心姐姐已经遇险。',
        author_notes: '',
        pov_entity_id: null,
        participant_entity_ids: [],
        references: [],
        thread_plans: [],
      };
    const scopeLabel = scope === 'book' ? '全书' : '本章';
    writeFileSync(
      planFile,
      JSON.stringify([
        [{ id: `read-${scope}`, function: { name: 'read_blueprint', arguments: { scope_key: scopeKey } } }],
        [{
          id: `stage-${scope}`,
          function: {
            name: 'stage_blueprint_proposal',
            arguments: {
              scope_key: scopeKey,
              expected_current_hash: current.target_ref.current_content_hash,
              expected_adopted_revision_id: current.target_ref.adopted_revision_id,
              expected_book_revision_id: current.target_ref.book_revision_id,
              content: proposal,
            },
          },
        }],
      ]),
      'utf8',
    );
    stub = startStubProvider(repoRoot, stubPort, `${scopeLabel}提案已暂存，等待作者审阅。`, 0, planFile);
    const stubDeadline = Date.now() + 30_000;
    for (;;) {
      try {
        if ((await backend.api.get(`http://127.0.0.1:${stubPort}/v1/models`)).ok()) break;
      } catch {
        // still starting
      }
      if (Date.now() > stubDeadline) throw new Error(`stub provider never answered on ${stubPort}`);
      await new Promise((resolve) => setTimeout(resolve, 200));
    }

    const configured = await backend.api.put(`/api/story/model-settings?project_id=${projectId}`, {
      data: {
        provider: 'openai',
        base_url: `http://127.0.0.1:${stubPort}/v1`,
        model: 'stub-writer',
        api_key: 'sk-blueprint-browser-test',
        timeout_seconds: 30,
      },
    });
    expect(configured.status()).toBe(200);
    const sessionTitle = `${scopeLabel}蓝图提案-${suffix}`;
    const createdSession = await backend.api.post(`/api/agent/sessions?project_id=${projectId}`, {
      data: { title: sessionTitle, authorization_mode: 'auto' },
    });
    expect(createdSession.status()).toBe(200);
    context = await browser.newContext({ viewport: { width: 1600, height: 900 } });
    const page = await context.newPage();
    await page.goto(`http://127.0.0.1:${backendPort}/`);
    await expect(page.getByTestId('workspace-status')).toBeVisible();
    await selectAgentSession(page, sessionTitle);
    await openBlueprintSection(page);
    const workspace = page.getByTestId('blueprint-workspace');
    if (scope === 'chapter') {
      await workspace.getByRole('button', { name: title, exact: true }).click();
      await expect(workspace.getByRole('heading', { name: '章节蓝图' })).toBeVisible();
    }
    await workspace.getByRole('button', {
      name: scope === 'book' ? '拟定全书蓝图提案' : '拟定章节蓝图提案',
    }).click();
    await selectAgentSession(page, sessionTitle);
    const composer = page.getByRole('textbox', { name: '创作要求' });
    await expect(composer).toHaveValue(scope === 'book' ? /请阅读当前全书蓝图/ : /请阅读当前章节蓝图/);

    await page.getByRole('button', { name: '发送', exact: true }).click();
    await expect(page.getByTestId('answer-body').getByText(`${scopeLabel}提案已暂存，等待作者审阅。`))
      .toBeVisible({ timeout: 30_000 });
    const providerCaptureResponse = await backend.api.get(
      `http://127.0.0.1:${stubPort}/v1/__test__/requests`,
    );
    expect(providerCaptureResponse.status()).toBe(200);
    const providerCapture = (await providerCaptureResponse.json()) as {
      requests: {
        messages?: {
          role?: string;
          content?: string;
          tool_calls?: { function?: { name?: string } }[];
        }[];
      }[];
    };
    expect(providerCapture.requests.length).toBeGreaterThanOrEqual(3);
    expect(JSON.stringify(providerCapture.requests[0].messages)).toContain(
      scope === 'book' ? '请阅读当前全书蓝图' : '请阅读当前章节蓝图',
    );
    const capturedTools = providerCapture.requests.flatMap((request) =>
      (request.messages ?? []).flatMap((message) =>
        (message.tool_calls ?? []).map((call) => call.function?.name ?? ''),
      ),
    );
    expect(capturedTools).toContain('read_blueprint');
    expect(capturedTools).toContain('stage_blueprint_proposal');

    // 提案已暂存，但尚未被采用，也没有动章节正文或正典。
    const afterProposal = (await (
      await backend.api.get(currentUrl)
    ).json()) as { adopted_revision_id: string | null };
    expect(afterProposal.adopted_revision_id).toBe(current.adopted_revision_id);
    expect(await readChapter()).toEqual(chapterBefore);
    expect(await (await backend.api.get(`/api/story/entities?project_id=${projectId}`)).json()).toEqual(entitiesBefore);

    if (changeBookAfterProposal) {
      // 章节提案冻结了 V1；采用 V2 后它必须显示过期，不能悄悄当成新来源。
      await adoptBookVersion(`作者明确采用的全书 V2-${suffix}`, 'v2');
    }

    // 提案收件箱在版本管理页：跨 scope 列出，选中一条即可采用 / 驳回 / 以此提案编辑。
    const inbox = await openProposalInbox(page);
    const rows = inbox.getByTestId('version-proposal-row');
    await expect(rows.first()).toBeVisible();
    const row = rows.filter({ hasText: scope === 'book' ? '全书蓝图' : title }).first();
    await expect(row).toBeVisible();
    if (changeBookAfterProposal) {
      // 章节提案冻结了 V1；全书采用 V2 之后它必须显示过期，不能悄悄当成新来源。
      await expect(row).toContainText('已过期');
    }
    await row.click();
    await inbox.getByRole('button', { name: '以此提案编辑' }).click();
    // 复制成工作副本并跳到蓝图工作区，作者接着改。
    const reviewWorkspace = page.getByTestId('blueprint-workspace');
    await expect(reviewWorkspace).toBeVisible();
    await reviewWorkspace.getByRole('button', { name: '编辑蓝图' }).click();
    const editedField = scope === 'book' ? '创作前提' : '本章目的';
    const sourceText = scope === 'book' ? proposal.premise : proposal.purpose;
    const manualText = scope === 'book'
      ? '作者手改：她等待的不是姐姐，而是一封迟到的回信。'
      : '作者手改：她等待一封迟到的回信。';
    const editorField = reviewWorkspace.getByRole('textbox', { name: editedField });
    expect(sourceText).toBeDefined();
    await expect(editorField).toHaveValue(sourceText ?? '');
    await editorField.fill(manualText);
    await page.getByRole('button', { name: '保存工作副本' }).click();
    await expect(page.getByText('工作副本已保存；采用版本尚未改变，需要点「采用此版本」。')).toBeVisible();
    await page.getByRole('button', { name: '采用此版本' }).click();
    await expect(page.getByText('已采用。当前蓝图版本已更新；正文与章节状态未被改动。')).toBeVisible();
    await page.screenshot({
      path: testInfo.outputPath(`blueprint-${scope}-proposal-adopted-1600.png`),
      fullPage: true,
    });

    const adopted = (await (
      await backend.api.get(currentUrl)
    ).json()) as { adopted_revision_id: string | null; content: Record<string, unknown> };
    expect(adopted.adopted_revision_id).not.toBeNull();
    expect(adopted.content[scope === 'book' ? 'premise' : 'purpose']).toBe(manualText);
    const chapterAfterAdoption = await readChapter();
    expect(manuscriptBodySnapshot(chapterAfterAdoption)).toEqual(manuscriptBodySnapshot(chapterBefore));
    if (scope === 'book') {
      expect(chapterAfterAdoption).toEqual(chapterBefore);
    } else {
      expect(chapterAfterAdoption).toMatchObject({ contract: { blueprint: { purpose: manualText } } });
    }
    expect(await (await backend.api.get(`/api/story/entities?project_id=${projectId}`)).json()).toEqual(entitiesBefore);
  } finally {
    await context?.close();
    stub?.kill('SIGTERM');
    await backend?.stop();
    rmSync(planDir, { recursive: true, force: true });
  }
}

test('AI 全书提案：浏览器发送→提案可比较→手工修改保存并采用，正文与正典不动', async ({ browser }) => {
  test.setTimeout(180_000);
  await exerciseAiProposalFlow(browser, 'book', test.info());
});

test('AI 本章提案：浏览器发送→提案可比较→手工修改保存并采用，正文与正典不动', async ({ browser }) => {
  test.setTimeout(180_000);
  await exerciseAiProposalFlow(browser, 'chapter', test.info());
});

test('全书采用版本变化后旧章节提案明确过期并可重新审阅', async ({ browser }) => {
  test.setTimeout(180_000);
  await exerciseAiProposalFlow(browser, 'chapter', test.info(), true);
});

test('来源工作流：按采用 V1 与指定 O1 起草，跨会话核对实际 Provider 输入', async ({ browser }) => {
  test.setTimeout(360_000);
  const backendPort = await freePort();
  const repoRoot = join(process.cwd(), '..');
  const planDir = mkdtempSync(join(tmpdir(), 'storyide-blueprint-source-'));
  let backend: IsolatedBackend | undefined;
  let stub: ChildProcess | undefined;
  let context: import('@playwright/test').BrowserContext | undefined;

  try {
    backend = await startIsolatedBackend(backendPort);
    const projectId = String((await (await backend.api.get('/api/config')).json()).story.projectId);
    const waitRunSucceeded = async (runId: string) => {
      await expect
        .poll(
          async () => {
            // `/run` advances a queued job once; the worker may need another pass
            // after the execution slot frees. Polling with a fresh run request keeps
            // the assertion on the real terminal state instead of one HTTP snapshot.
            await backend!.api.post(
              `/api/story/narrative-runs/${runId}/run?project_id=${projectId}`,
              { data: {} },
            );
            const detail = await backend!.api.get(
              `/api/story/narrative-runs/${runId}?project_id=${projectId}`,
            );
            return ((await detail.json()) as { status: string }).status;
          },
          { timeout: 180_000, intervals: [500, 1000, 2000] },
        )
        .toBe('succeeded');
    };
    const suffix = stamp(test.info());
    const title = `来源验收章-${suffix}`;
    const chapterResponse = await backend.api.post(`/api/story/chapters?project_id=${projectId}`, {
      data: {
        note_path: `章节/${suffix}.md`,
        title,
        content: `# ${title}\n\n灯塔在雾里亮起。\n`,
        status: 'drafting',
        contract: { goals: [{ id: 'goal-v1', text: `V1 目标-${suffix}` }] },
      },
    });
    expect(chapterResponse.status()).toBe(200);
    const chapter = (await chapterResponse.json()) as { id: string };
    const scopeKey = `chapter:${chapter.id}`;
    const currentUrl = `/api/story/blueprints/current?scope_key=${encodeURIComponent(scopeKey)}&project_id=${projectId}`;
    const current = (await (await backend.api.get(currentUrl)).json()) as {
      content_hash: string;
      adopted_revision_id: string | null;
      target_ref: { book_revision_id: string | null };
    };
    const blueprintContent = {
      kind: 'chapter',
      title,
      purpose: `V1 采用目的-${suffix}`,
      goals: [{ id: 'goal-v1', text: `V1 目标-${suffix}` }],
      direction: `V1 方向-${suffix}`,
      outline: [{ id: 'beat-v1', text: `V1 情节点-${suffix}` }],
      conflict_and_emotion: '',
      author_notes: '',
      pov_entity_id: null,
      participant_entity_ids: [],
      references: [],
      thread_plans: [],
    };
    const savedBlueprintResponse = await backend.api.post(`/api/story/blueprints/drafts?project_id=${projectId}`, {
      data: {
        scope_key: scopeKey,
        content: blueprintContent,
        base_content_hash: current.content_hash,
        base_adopted_revision_id: current.adopted_revision_id,
        base_book_revision_id: current.target_ref.book_revision_id,
        operation_id: `source-blueprint-save-${suffix}`,
      },
    });
    expect(savedBlueprintResponse.status()).toBe(200);
    const savedBlueprint = (await savedBlueprintResponse.json()) as { draft_id: string; revision: number };
    const adoptedResponse = await backend.api.post(`/api/story/blueprints/adopt?project_id=${projectId}`, {
      data: {
        draft_id: savedBlueprint.draft_id,
        expected_draft_revision: savedBlueprint.revision,
        expected_current_hash: current.content_hash,
        expected_adopted_revision_id: current.adopted_revision_id,
        operation_id: `source-blueprint-adopt-${suffix}`,
      },
    });
    expect(adoptedResponse.status()).toBe(200);
    const adopted = (await (await backend.api.get(currentUrl)).json()) as {
      adopted_revision_id: string;
      content_hash: string;
      target_ref: { book_revision_id: string | null; book_hash: string | null };
    };
    expect(adopted.adopted_revision_id).toBeTruthy();

    // O1 is produced through the isolated worker/provider boundary and an explicit output contract.
    const outlinePort = await freePort();
    stub = startStubProvider(
      repoRoot,
      outlinePort,
      JSON.stringify({ outline: `O1 指定提纲-${suffix}` }),
      0,
    );
    const waitForStub = async (port: number) => {
      const deadline = Date.now() + 30_000;
      for (;;) {
        try {
          if ((await backend!.api.get(`http://127.0.0.1:${port}/v1/models`)).ok()) return;
        } catch {
          // The isolated test provider is still starting.
        }
        if (Date.now() > deadline) throw new Error(`stub provider never answered on ${port}`);
        await new Promise((resolve) => setTimeout(resolve, 200));
      }
    };
    const configureModel = async (port: number) => {
      const response = await backend!.api.put(`/api/story/model-settings?project_id=${projectId}`, {
        data: {
          provider: 'openai',
          base_url: `http://127.0.0.1:${port}/v1`,
          model: 'stub-writer',
          api_key: 'sk-blueprint-source-test',
          timeout_seconds: 30,
        },
      });
      expect(response.status()).toBe(200);
    };
    await waitForStub(outlinePort);
    await configureModel(outlinePort);
    const outlineResponse = await backend.api.post(`/api/story/narrative-runs?project_id=${projectId}`, {
      data: {
        kind: 'outline',
        chapter_id: chapter.id,
        idempotency_key: `source-outline-${suffix}`,
        run: true,
      },
    });
    expect(outlineResponse.status()).toBe(200);
    const outlineRun = (await outlineResponse.json()) as { id: string; status: string };
    expect(outlineRun.status).toBe('succeeded');
    const outlineDetail = await (await backend.api.get(
      `/api/story/narrative-runs/${outlineRun.id}?project_id=${projectId}`,
    )).json() as { result?: { output?: { outline?: unknown } } };
    expect(outlineDetail.result?.output?.outline).toBe(`O1 指定提纲-${suffix}`);
    stub.kill('SIGTERM');
    stub = undefined;

    const v1SessionTitle = `按 V1 起草-${suffix}`;
    const o1SessionTitle = `按 O1 起草-${suffix}`;
    const sessions = await Promise.all([v1SessionTitle, o1SessionTitle].map((sessionTitle) =>
      backend!.api.post(`/api/agent/sessions?project_id=${projectId}`, {
        data: { chapter_id: chapter.id, title: sessionTitle, authorization_mode: 'auto' },
      }),
    ));
    expect(sessions.map((response) => response.status())).toEqual([200, 200]);
    const sessionIds = await Promise.all(sessions.map(async (response) => String((await response.json()).id)));

    context = await browser.newContext({ viewport: { width: 1280, height: 720 } });
    const page = await context.newPage();
    page.setDefaultTimeout(15_000);
    await page.goto(`http://127.0.0.1:${backendPort}/`);
    await expect(page.getByTestId('workspace-status')).toBeVisible();

    const runList = async () => (await (await backend!.api.get(
      `/api/story/narrative-runs?project_id=${projectId}&limit=50`,
    )).json()).runs as { id: string; kind: string; chapter_id: string }[];
    const runForSource = async (beforeIds: Set<string>, sourceKind: string) => {
      let selected: { id: string; kind: string; chapter_id: string } | undefined;
      await expect(async () => {
        selected = (await runList()).find((run) => run.kind === 'draft' && run.chapter_id === chapter.id && !beforeIds.has(run.id));
        expect(selected, `没有创建新的 ${sourceKind} 来源草稿运行`).toBeTruthy();
      }).toPass({ timeout: 20_000 });
      const detailResponse = await backend!.api.get(`/api/story/narrative-runs/${selected!.id}?project_id=${projectId}`);
      expect(detailResponse.status()).toBe(200);
      const detail = (await detailResponse.json()) as {
        input: { workflow_source?: { source_kind?: string; source_outline?: string; source_blueprint?: Record<string, unknown> } };
      };
      expect(detail.input.workflow_source?.source_kind).toBe(sourceKind);
      return { id: selected!.id, detail };
    };
    const executeSource = async (
      sessionTitle: string,
      sourceKind: 'blueprint_draft' | 'outline_draft',
      providerReply: string,
    ) => {
      const port = await freePort();
      const planFile = join(planDir, `${sourceKind}.json`);
      writeFileSync(planFile, JSON.stringify([[
        {
          id: `create-${sourceKind}`,
          function: {
            name: 'create_story_narrative_run',
            arguments: { chapter_id: chapter.id, kind: 'draft', author_instruction: providerReply },
          },
        },
      ]]), 'utf8');
      stub = startStubProvider(repoRoot, port, '来源草稿运行已排队。', 0, planFile);
      await waitForStub(port);
      await configureModel(port);
      const beforeIds = new Set((await runList()).map((run) => run.id));

      await selectAgentSession(page, sessionTitle);
      await openBlueprintSection(page);
      const workspace = page.getByTestId('blueprint-workspace');
      await workspace.getByRole('button', { name: title, exact: true }).click();
      await workspace.getByRole('tab', { name: '工作流与审稿', exact: true }).click();
      const selection = workspace.getByRole('region', { name: '起草来源' });
      if (sourceKind === 'blueprint_draft') {
        await selection.getByRole('button', { name: '按采用蓝图起草', exact: true }).click();
      } else {
        const outlineChoice = selection.getByRole('button', { name: /^按这份提纲起草/ });
        await expect(outlineChoice).toBeVisible();
        await outlineChoice.click();
      }

      // Returning to the selected task renders Composer; selecting the source only prefills.
      await selectAgentSession(page, sessionTitle);
      const composer = page.getByRole('textbox', { name: '创作要求' });
      await expect(composer).toHaveValue(sourceKind === 'blueprint_draft' ? /采用的本章蓝图/ : /选定的这份提纲/);
      await page.getByRole('button', { name: '发送', exact: true }).click();
      await expect(page.locator('ol[aria-label="任务记录"]').getByText('来源草稿运行已排队。').first()).toBeVisible({
        timeout: 60_000,
      });

      const createdRun = await runForSource(beforeIds, sourceKind);
      const execution = await backend!.api.post(
        `/api/story/narrative-runs/${createdRun.id}/run?project_id=${projectId}`,
        { data: {} },
      );
      expect(execution.status()).toBe(200);
      // `/run` returns the current run state; the job worker may still be draining it.
      // The contract that matters is that it reaches succeeded, not that it is already.
      await expect
        .poll(
          async () => {
            const detail = await backend!.api.get(
              `/api/story/narrative-runs/${createdRun.id}?project_id=${projectId}`,
            );
            return ((await detail.json()) as { status: string }).status;
          },
          { timeout: 180_000, intervals: [500, 1000, 2000] },
        )
        .toBe('succeeded');

      const captured = await backend!.api.get(`http://127.0.0.1:${port}/v1/__test__/requests`);
      expect(captured.status()).toBe(200);
      const requestBodies = (await captured.json()).requests as Record<string, unknown>[];
      const requestText = JSON.stringify(requestBodies);
      expect(requestText).toContain('workflow_source');
      expect(requestText).toContain('plan_layers');
      if (sourceKind === 'blueprint_draft') {
        expect(createdRun.detail.input.workflow_source?.source_blueprint).toMatchObject({
          purpose: `V1 采用目的-${suffix}`,
          goals: [{ id: 'goal-v1', text: `V1 目标-${suffix}` }],
        });
        expect(requestText).toContain(`V1 目标-${suffix}`);
        expect(requestText).toContain(`V1 情节点-${suffix}`);
      } else {
        expect(createdRun.detail.input.workflow_source?.source_outline).toBe(`O1 指定提纲-${suffix}`);
        expect(requestText).toContain(`O1 指定提纲-${suffix}`);
      }
      stub.kill('SIGTERM');
      stub = undefined;
      return createdRun.id;
    };

    const v1DraftRunId = await executeSource(v1SessionTitle, 'blueprint_draft', '按 V1 写一版可审阅的草稿。');
    const o1DraftRunId = await executeSource(o1SessionTitle, 'outline_draft', '按 O1 写一版可审阅的草稿。');

    // A draft from V1 becomes visible as a chapter candidate to a different session.
    const candidateTitle = `V1 工作候选-${suffix}`;
    const candidateBody = `# ${title}\n\n灯塔的信号被改写。\n她认出了木栏上的旧名字。\n`;
    const stagedCandidateResponse = await backend.api.post(
      `/api/story/narrative-runs/${v1DraftRunId}/stage-draft?project_id=${projectId}`,
      { data: { title: candidateTitle, content: candidateBody } },
    );
    expect(stagedCandidateResponse.status()).toBe(200);
    const stagedCandidate = await stagedCandidateResponse.json() as {
      id: string;
      content_hash: string;
      base_revision_id: string;
    };
    const chapterBeforeCandidateReview = await (await backend.api.get(
      `/api/story/chapters/${chapter.id}?project_id=${projectId}`,
    )).json() as Record<string, unknown>;
    const candidateReviewSessionTitle = `跨会话候选审阅-${suffix}`;
    const candidateSession = await backend.api.post(`/api/agent/sessions?project_id=${projectId}`, {
      data: { chapter_id: chapter.id, title: candidateReviewSessionTitle },
    });
    expect(candidateSession.status()).toBe(200);

    const candidateReviewPort = await freePort();
    const candidateQuote = '她认出了木栏上的旧名字。';
    const candidateChapter = await (await backend.api.get(
      `/api/story/chapters/${chapter.id}?project_id=${projectId}`,
    )).json() as { current_revision_id: string };
    const reviewReplyForCandidate = (body: string) => JSON.stringify({
      findings: [],
      goal_results: [{
        goal_id: 'goal-v1',
        status: 'unmet',
        reason: '作者选定的候选仍缺少明确的交接动作。',
        evidence: [{
          quote: candidateQuote,
          start: body.indexOf(candidateQuote),
          end: body.indexOf(candidateQuote) + candidateQuote.length,
          revision_id: candidateChapter.current_revision_id,
        }],
      }],
    });
    const candidatePlanFile = join(planDir, 'candidate-review.json');
    writeFileSync(candidatePlanFile, JSON.stringify([[
      {
        id: 'create-candidate-review',
        function: {
          name: 'create_story_narrative_run',
          arguments: { chapter_id: chapter.id, kind: 'review', author_instruction: '只审阅跨会话选定的候选。' },
        },
      },
    ]]), 'utf8');
    stub = startStubProvider(repoRoot, candidateReviewPort, reviewReplyForCandidate(candidateBody), 0, candidatePlanFile);
    await waitForStub(candidateReviewPort);
    await configureModel(candidateReviewPort);
    const beforeReviewIds = new Set((await runList()).map((run) => run.id));

    await selectAgentSession(page, candidateReviewSessionTitle);
    await openBlueprintSection(page);
    const candidateWorkspace = page.getByTestId('blueprint-workspace');
    await candidateWorkspace.getByRole('button', { name: title, exact: true }).click();
    await candidateWorkspace.getByRole('tab', { name: '工作流与审稿', exact: true }).click();
    const candidateSourcePicker = candidateWorkspace.getByRole('region', { name: '起草来源' });
    const reviewCandidateButton = candidateSourcePicker.getByRole('button', {
      name: `审阅这个候选：${candidateTitle}`,
      exact: true,
    });
    await expect(reviewCandidateButton).toBeVisible();
    await reviewCandidateButton.click();
    await selectAgentSession(page, candidateReviewSessionTitle);
    const candidateComposer = page.getByRole('textbox', { name: '创作要求' });
    await expect(candidateComposer).toHaveValue(/审阅我选定的这份修稿候选/);
    await page.getByRole('button', { name: '发送', exact: true }).click();

    let candidateReviewRun: { id: string } | undefined;
    await expect(async () => {
      candidateReviewRun = (await runList()).find(
        (run) => run.kind === 'review' && run.chapter_id === chapter.id && !beforeReviewIds.has(run.id),
      );
      expect(candidateReviewRun, 'Agent 应从另一会话选定的候选创建审稿运行').toBeTruthy();
    }).toPass({ timeout: 30_000 });
    const candidateReviewDetailResponse = await backend.api.get(
      `/api/story/narrative-runs/${candidateReviewRun!.id}?project_id=${projectId}`,
    );
    expect(candidateReviewDetailResponse.status()).toBe(200);
    const candidateReviewDetail = await candidateReviewDetailResponse.json() as {
      input: {
        workflow_source?: { source_kind?: string; source_id?: string; source_hash?: string; source_body?: string };
        review_source?: { source_kind?: string; source_id?: string; source_hash?: string; source_body?: string };
      };
    };
    expect(candidateReviewDetail.input.workflow_source).toMatchObject({
      source_kind: 'candidate_review',
      source_id: stagedCandidate.id,
      source_hash: stagedCandidate.content_hash,
      source_body: candidateBody,
    });
    expect(candidateReviewDetail.input.review_source).toMatchObject({
      source_kind: 'candidate_review',
      source_id: stagedCandidate.id,
      source_hash: stagedCandidate.content_hash,
      source_body: candidateBody,
    });

    const candidateReviewExecution = await backend.api.post(
      `/api/story/narrative-runs/${candidateReviewRun!.id}/run?project_id=${projectId}`,
      { data: {} },
    );
    expect(candidateReviewExecution.status()).toBe(200);
    await waitRunSucceeded(candidateReviewRun!.id);
    const candidateProviderCapture = await backend.api.get(
      `http://127.0.0.1:${candidateReviewPort}/v1/__test__/requests`,
    );
    expect(candidateProviderCapture.status()).toBe(200);
    const candidateProviderText = providerTextValues((await candidateProviderCapture.json()).requests).join('\n');
    expect(candidateProviderText).toContain('review_source');
    expect(candidateProviderText).toContain(candidateBody);
    expect(candidateProviderText).toContain(stagedCandidate.content_hash);
    const chapterAfterCandidateReview = await (await backend.api.get(
      `/api/story/chapters/${chapter.id}?project_id=${projectId}`,
    )).json() as Record<string, unknown>;
    expect(manuscriptBodySnapshot(chapterAfterCandidateReview)).toEqual(
      manuscriptBodySnapshot(chapterBeforeCandidateReview),
    );
    await page.reload();
    await selectAgentSession(page, candidateReviewSessionTitle);
    const candidateReviewReport = page.getByTestId('chapter-review-report');
    await expect(candidateReviewReport).toContainText(candidateQuote, { timeout: 30_000 });
    await candidateReviewReport.getByRole('button', { name: '查看原文', exact: true }).click();
    const evidenceCandidate = candidateReviewReport.getByRole('region', { name: '修稿候选审阅' });
    await expect(evidenceCandidate).toBeVisible();
    await evidenceCandidate.getByRole('tab', { name: '合并后全文预览与微调' }).click();
    const sourceCandidateEditor = evidenceCandidate.getByRole('textbox', { name: '混合修订正文' });
    await expect(sourceCandidateEditor).toBeVisible();
    await expect.poll(async () => sourceCandidateEditor.inputValue()).toContain(candidateQuote);

    // 作者先在候选审阅里保存工作副本，再从另一会话按新 hash 发起审稿。
    const authorWorkingCopy = candidateBody.replace(
      candidateQuote,
      `${candidateQuote}\n她把钥匙交给值班人。`,
    );
    await sourceCandidateEditor.fill(authorWorkingCopy);
    await evidenceCandidate.getByRole('button', { name: '保存混合稿' }).click();
    await expect(evidenceCandidate).toContainText('修改稿已保存，可点击「确认并写入正文」。');
    const savedWorkingCopyResponse = await backend.api.get(
      `/api/story/draft-candidates/${stagedCandidate.id}?project_id=${projectId}`,
    );
    expect(savedWorkingCopyResponse.status()).toBe(200);
    const savedWorkingCopy = await savedWorkingCopyResponse.json() as {
      content: string;
      content_hash: string;
      has_working_copy: boolean;
    };
    expect(savedWorkingCopy).toMatchObject({ content: authorWorkingCopy, has_working_copy: true });
    expect(savedWorkingCopy.content_hash).not.toBe(stagedCandidate.content_hash);

    const confirmedSessionTitle = `复核候选工作副本-${suffix}`;
    const confirmedSession = await backend.api.post(`/api/agent/sessions?project_id=${projectId}`, {
      data: { chapter_id: chapter.id, title: confirmedSessionTitle },
    });
    expect(confirmedSession.status()).toBe(200);
    const confirmedReviewPort = await freePort();
    const confirmedPlanFile = join(planDir, 'confirmed-candidate-review.json');
    writeFileSync(confirmedPlanFile, JSON.stringify([[
      {
        id: 'create-confirmed-candidate-review',
        function: {
          name: 'create_story_narrative_run',
          arguments: { chapter_id: chapter.id, kind: 'review', author_instruction: '审阅作者保存后的候选工作副本。' },
        },
      },
    ]]), 'utf8');
    stub.kill('SIGTERM');
    stub = startStubProvider(
      repoRoot,
      confirmedReviewPort,
      reviewReplyForCandidate(authorWorkingCopy),
      0,
      confirmedPlanFile,
    );
    await waitForStub(confirmedReviewPort);
    await configureModel(confirmedReviewPort);
    const beforeConfirmedReviewIds = new Set((await runList()).map((run) => run.id));

    await selectAgentSession(page, confirmedSessionTitle);
    await openBlueprintSection(page);
    const confirmedWorkspace = page.getByTestId('blueprint-workspace');
    await confirmedWorkspace.getByRole('button', { name: title, exact: true }).click();
    await confirmedWorkspace.getByRole('tab', { name: '工作流与审稿', exact: true }).click();
    const confirmedSourcePicker = confirmedWorkspace.getByRole('region', { name: '起草来源' });
    await confirmedSourcePicker.getByRole('button', {
      name: `审阅这个候选：${candidateTitle}`,
      exact: true,
    }).click();
    await selectAgentSession(page, confirmedSessionTitle);
    await expect(page.getByRole('textbox', { name: '创作要求' })).toHaveValue(/审阅我选定的这份修稿候选/);
    await page.getByRole('button', { name: '发送', exact: true }).click();

    let confirmedReviewRun: { id: string } | undefined;
    await expect(async () => {
      confirmedReviewRun = (await runList()).find(
        (run) => run.kind === 'review' && run.chapter_id === chapter.id && !beforeConfirmedReviewIds.has(run.id),
      );
      expect(confirmedReviewRun, '新会话应读取作者已保存的候选工作副本').toBeTruthy();
    }).toPass({ timeout: 30_000 });
    const confirmedReviewDetailResponse = await backend.api.get(
      `/api/story/narrative-runs/${confirmedReviewRun!.id}?project_id=${projectId}`,
    );
    expect(confirmedReviewDetailResponse.status()).toBe(200);
    const confirmedReviewDetail = await confirmedReviewDetailResponse.json() as {
      input: { workflow_source?: Record<string, unknown>; review_source?: Record<string, unknown> };
    };
    expect(confirmedReviewDetail.input.workflow_source).toMatchObject({
      source_kind: 'candidate_review',
      source_id: stagedCandidate.id,
      source_hash: savedWorkingCopy.content_hash,
      source_body: authorWorkingCopy,
    });
    expect(confirmedReviewDetail.input.review_source).toMatchObject({
      source_kind: 'candidate_review',
      source_id: stagedCandidate.id,
      source_hash: savedWorkingCopy.content_hash,
      source_body: authorWorkingCopy,
    });
    const confirmedReviewExecution = await backend.api.post(
      `/api/story/narrative-runs/${confirmedReviewRun!.id}/run?project_id=${projectId}`,
      { data: {} },
    );
    expect(confirmedReviewExecution.status()).toBe(200);
    await waitRunSucceeded(confirmedReviewRun!.id);
    const confirmedProviderCapture = await backend.api.get(
      `http://127.0.0.1:${confirmedReviewPort}/v1/__test__/requests`,
    );
    expect(confirmedProviderCapture.status()).toBe(200);
    const confirmedProviderText = providerTextValues((await confirmedProviderCapture.json()).requests).join('\n');
    expect(confirmedProviderText).toContain('review_source');
    expect(confirmedProviderText).toContain(savedWorkingCopy.content_hash);
    expect(confirmedProviderText).toContain(authorWorkingCopy);
    const chapterAfterConfirmedReview = await (await backend.api.get(
      `/api/story/chapters/${chapter.id}?project_id=${projectId}`,
    )).json() as Record<string, unknown>;
    expect(manuscriptBodySnapshot(chapterAfterConfirmedReview)).toEqual(
      manuscriptBodySnapshot(chapterBeforeCandidateReview),
    );

    await page.reload();
    await selectAgentSession(page, confirmedSessionTitle);
    const confirmedReport = page.getByTestId('chapter-review-report');
    await expect(confirmedReport).toContainText(candidateQuote, { timeout: 30_000 });
    await confirmedReport.getByRole('button', { name: '查看原文', exact: true }).click();
    const confirmedEvidenceCandidate = confirmedReport.getByRole('region', { name: '修稿候选审阅' });
    await expect(confirmedEvidenceCandidate).toBeVisible();
    await confirmedEvidenceCandidate.getByRole('tab', { name: '合并后全文预览与微调' }).click();
    await expect.poll(async () => (
      confirmedEvidenceCandidate.getByRole('textbox', { name: '混合修订正文' }).inputValue()
    )).toContain(candidateQuote);
    const issueChoice = confirmedReport.getByRole('checkbox', { name: `纳入修稿：V1 目标-${suffix}` });
    await issueChoice.click();
    await expect(issueChoice).toBeChecked();
    await confirmedReport.getByRole('textbox', { name: '修稿时补充要求' }).fill('把钥匙交给值班人的动作写清楚。');

    const revisionBody = `# ${title}\n\n她认出了木栏上的旧名字，并把钥匙交给值班人。\n`;
    const latestReviewUrl = `/api/story/narrative-runs/latest-review?project_id=${projectId}&chapter_id=${chapter.id}`;
    const beforeWriterSwitch = await (await backend.api.get(latestReviewUrl)).json() as {
      run?: { id?: string } | null;
      goal_report?: { freshness?: { state?: string; reason?: string } } | null;
    };
    expect(beforeWriterSwitch.run?.id).toBe(confirmedReviewRun!.id);
    expect(beforeWriterSwitch.goal_report?.freshness?.state).toBe('fresh');
    const revisionPort = await freePort();
    stub.kill('SIGTERM');
    stub = startStubProvider(repoRoot, revisionPort, revisionBody, 0);
    await waitForStub(revisionPort);
    await configureModel(revisionPort);
    const afterWriterSwitch = await (await backend.api.get(latestReviewUrl)).json() as {
      run?: { id?: string } | null;
      goal_report?: { freshness?: { state?: string; reason?: string } } | null;
    };
    expect(afterWriterSwitch.run?.id).toBe(confirmedReviewRun!.id);
    expect(afterWriterSwitch.goal_report?.freshness?.state).toBe('fresh');
    const confirmationResponse = page.waitForResponse((response) => (
      response.url().includes(`/api/story/narrative-runs/${confirmedReviewRun!.id}/revise`)
    ));
    await confirmedReport.getByRole('button', { name: '确认并生成修稿' }).click();
    const confirmation = await confirmationResponse;
    expect(confirmation.status()).toBe(200);
    expect((await confirmation.json() as { status: string }).status).toBe('queued');
    await expect(confirmedReport).toContainText('修稿候选已暂存', { timeout: 60_000 });

    const revisionStateResponse = await backend.api.get(
      `/api/story/narrative-runs/${confirmedReviewRun!.id}/revision?project_id=${projectId}`,
    );
    expect(revisionStateResponse.status()).toBe(200);
    const revisionState = await revisionStateResponse.json() as {
      revision_run: { status: string };
      candidate: { id: string; status: string; source_review: { run_id: string } } | null;
    };
    expect(revisionState.revision_run.status).toBe('succeeded');
    expect(revisionState.candidate).toMatchObject({
      status: 'staged',
      source_review: { run_id: confirmedReviewRun!.id },
    });
    const revisionCandidateId = revisionState.candidate!.id;
    const revisionCandidateResponse = await backend.api.get(
      `/api/story/draft-candidates/${revisionCandidateId}?project_id=${projectId}`,
    );
    expect(revisionCandidateResponse.status()).toBe(200);
    const revisionCandidate = await revisionCandidateResponse.json() as {
      content: string;
      content_hash: string;
      status: string;
    };
    expect(revisionCandidate).toMatchObject({ content: revisionBody, status: 'staged' });
    const chapterBeforeApply = await (await backend.api.get(
      `/api/story/chapters/${chapter.id}?project_id=${projectId}`,
    )).json() as Record<string, unknown>;
    expect(manuscriptBodySnapshot(chapterBeforeApply)).toEqual(
      manuscriptBodySnapshot(chapterBeforeCandidateReview),
    );

    await confirmedReport.getByRole('button', { name: '打开修稿候选' }).click();
    const revisionCandidateReview = confirmedReport.getByRole('region', { name: '修稿候选审阅' });
    await expect(revisionCandidateReview).toContainText('修稿候选（尚未应用）');
    await revisionCandidateReview.getByRole('tab', { name: '合并后全文预览与微调' }).click();
    const revisionMixedEditor = revisionCandidateReview.getByRole('textbox', { name: '混合修订正文' });
    await expect(revisionMixedEditor).toHaveValue(chapterBeforeCandidateReview.content as string);
    await revisionCandidateReview.getByRole('tab', { name: '逐段审阅' }).click();
    const revisionParagraphChoice = revisionCandidateReview.getByRole('checkbox', { name: /接受修稿/ }).first();
    await revisionParagraphChoice.click();
    await expect(revisionParagraphChoice).toBeChecked();
    await revisionCandidateReview.getByRole('tab', { name: '合并后全文预览与微调' }).click();
    await expect(revisionMixedEditor).toHaveValue(revisionBody);
    await revisionCandidateReview.getByRole('button', { name: '保存混合稿' }).click();
    await expect(revisionCandidateReview).toContainText('修改稿已保存，可点击「确认并写入正文」。');
    const savedRevisionCandidateResponse = await backend.api.get(
      `/api/story/draft-candidates/${revisionCandidateId}?project_id=${projectId}`,
    );
    expect(savedRevisionCandidateResponse.status()).toBe(200);
    expect(await savedRevisionCandidateResponse.json()).toMatchObject({
      content: revisionBody,
      has_working_copy: true,
    });
    await revisionCandidateReview.getByRole('button', { name: '确认并写入正文' }).click();
    await expect(revisionCandidateReview).toContainText('修订已写入章节。');
    const appliedCandidateResponse = await backend.api.get(
      `/api/story/draft-candidates/${revisionCandidateId}?project_id=${projectId}`,
    );
    expect(appliedCandidateResponse.status()).toBe(200);
    expect(await appliedCandidateResponse.json()).toMatchObject({ status: 'applied' });
    const appliedChapter = await (await backend.api.get(
      `/api/story/chapters/${chapter.id}?project_id=${projectId}`,
    )).json() as Record<string, unknown>;
    expect(appliedChapter.content).toBe(revisionBody);
    expect(appliedChapter.current_revision_id).not.toBe(chapterBeforeCandidateReview.current_revision_id);

    await page.getByRole('button', { name: '交付', exact: true }).click();
    await expect(page.getByTestId('delivery-panel')).toBeVisible();
    await expect(page.getByTestId('delivery-preflight')).toContainText('预检未通过');
    await expect(page.getByTestId('delivery-issues')).toContainText(title);
    const incompleteChapterIssue = page.getByTestId('delivery-issues')
      .getByRole('heading', { name: '有章节还没标成已完成' })
      .locator('..');
    await incompleteChapterIssue.getByRole('button', { name: `打开问题章蓝图 ${title}`, exact: true }).click();
    const returnedBlueprint = page.getByTestId('blueprint-workspace');
    await expect(returnedBlueprint.getByRole('heading', { name: '章节蓝图' })).toBeVisible();
    await expect(returnedBlueprint).toContainText(title);
    await page.screenshot({
      path: test.info().outputPath('blueprint-source-full-chain-1280x720-light.png'),
      fullPage: true,
    });

    stub.kill('SIGTERM');
    stub = undefined;
    expect(v1DraftRunId).not.toBe(o1DraftRunId);
    expect(sessionIds).toHaveLength(2);
  } finally {
    await context?.close();
    stub?.kill('SIGTERM');
    await backend?.stop();
    rmSync(planDir, { recursive: true, force: true });
  }
});
