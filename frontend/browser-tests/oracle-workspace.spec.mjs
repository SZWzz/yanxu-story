// oracle 对照：工作区与文件树。
//
// 只在 next project 下运行（playwright.config.mjs 的 legacy testIgnore 排除了 oracle-*）。
//
// 汇合机制：在**同一个 spec** 里开第二个 browser context 取旧版一侧。理由是结构性的——
// 单条断言同时看到两条 trace，「两条空 trace + 空 diff 读成对齐通过」这种最坏失败模式
// 不可能发生。（另一个候选取「两条 trace 落盘再比」，需要额外路径约定与两级缺失防护，
// 且比较与录制分离，读起来更容易自证。）
import { expect, test } from "@playwright/test";
// 两侧地址从**配置**取，不在这里硬编码：硬编码会在端口或外部实例（STORYIDE_BROWSER_URL）
// 变更时悄悄指向别处，那时两条 trace 会来自同一个应用——diff 依旧是空的，用例**假通过**。
import { LEGACY_BASE_URL, NEXT_BASE_URL } from "../playwright.config.mjs";
import {
  collapseStrictModeDuplicates,
  diffTracesOrdered,
  dropUnmigratedLegacyRequests,
  normalizeProjectId,
  recordRequestTrace,
  waitForNetworkQuiet,
} from "./helpers/request-trace.mjs";

/** 本用例的腿数：先切走、再切回 = 2 次项目切换。 */
const LEGS = 2;

// 两侧各建一个**自己的**测试项目：写操作互不污染（设计 §5.2）。因此两侧的 project_id
// 字面量必然不同，比对前各侧只归一**自己**那个字面量（见 normalizeProjectId）。
//
// ⚠️ 归一的**范围被刻意限定在这两个种子项目上**：`{PROJECT}` 只替换 `legacyProjectId` 或
// `nextProjectId`。除切换目标（下一条）以外，任何其它 project_id 字面量都不归一——
// 「新版取了别的项目的数据」必须直接产生 diff，不能被归一悄悄抹平。
const legacyProjectId = `oracle-workspace-legacy-${Date.now()}`;
const nextProjectId = `oracle-workspace-next-${Date.now()}`;

// 切换目标**两侧共用同一个项目**，而不是各建一个（刻意如此，所有者已认可）。
//
// 为什么共用：本用例要「先切走再切回」，于是两侧的 trace 里都会出现切换目标的 project_id。
// 若两侧各建一个，这个字面量必然不同，逐位比对会把「同一行为的两侧」报成两条差异，
// 而抹平它需要**第二条归一化规则**——那是 Global Constraints 的停止条件。
// 共用在语义上也是安全的：切换目标在录制窗口内**只被读、从不被写**，
// 「写操作不互相污染」的理由在这里不成立，因此不需要为它各建一份。
// 直接后果是：**这个 id 完全不需要归一化**（两侧字面量逐字相同），
// `normalizeProjectId` 因此仍然只作用于各侧自己的种子项目。
const switchTargetId = `oracle-switch-target-${Date.now()}`;

/** 两侧共用的种子数据。路径与名称必须逐字相同，否则两侧 trace 必然不同。 */
const SEED = {
  folders: ["第一卷", "第一卷/第一幕"],
  notes: [
    { path: "第一卷/第一幕/开篇.md", content: "# 开篇\n\n正文。" },
    { path: "草稿.md", content: "草稿正文。" },
  ],
};

async function seed(request, projectId) {
  expect((await request.post("/api/story/projects", {
    data: { project_id: projectId, name: `oracle ${projectId}` },
  })).ok()).toBeTruthy();
  for (const path of SEED.folders) {
    expect((await request.post(`/api/folders?project_id=${encodeURIComponent(projectId)}`, {
      data: { path },
    })).ok()).toBeTruthy();
  }
  for (const note of SEED.notes) {
    expect((await request.post(
      `/api/notes/${encodeURIComponent(note.path)}?project_id=${encodeURIComponent(projectId)}`,
      { data: { content: note.content } },
    )).ok()).toBeTruthy();
  }
}

/**
 * 每次操作之后的静默窗口，刻意给到 1.2 秒（helper 默认 400ms）。
 *
 * 旧版一侧的一次项目切换不是「一次爆发」，而是**多段带空档的爆发**：故事域 Promise.all
 * 一批 → 实体选择器随 Alpine 重渲染再发一条 → `refreshProjectWorkspace` 的
 * notes/templates/shared-notes 一批 → `loadNotes` 完成后又续一条 tags。
 * 窗口短于段间空档时，录制会在级联中途收口，尾部被记进**下一次**操作，两次「同一动作」
 * 的 trace 就不再可比。实测 400ms 下同一份代码两次运行得到 48 / 51 条不等。
 * 那个不稳定的主要来源（`frontend/react/` 迁移层的 160ms 轮询）现已按附录 C 第 4 条排除，
 * 但窗口仍刻意留宽：它防的是「录制边界依赖机器快慢」这一类问题，成本只是一次操作的 1.2 秒。
 */
const QUIET = { idleMs: 1_200 };

/** 把「方法 + 路径（不含项目作用域）」补上 project_id，两种占位都支持。 */
function withProject(methodAndPath, token) {
  return `${methodAndPath}${methodAndPath.includes("?") ? "&" : "?"}project_id=${token}`;
}

// ---------------------------------------------------------------------------
// 未迁移清单。
//
// 规则（Global Constraints 的 oracle 四条硬要求 + 本任务书 §4）：旧版已存在、新版按计划
// **尚未迁移**的请求，在比对**之前**从旧版一侧删掉。每条都必须具名、必须至少命中一次
// （命中 0 次 = 清单过期，用例失败），并且写明归属计划与关闭判据。
//
// `project_id` 取两种形态：`{PROJECT}` 是各侧自己的项目（normalizeProjectId 归一后的形态），
// 另一形态是共用的切换目标——「切走」时旧版打的正是切换目标的数据。两种都真实出现。
// ---------------------------------------------------------------------------
const PROJECT_TOKENS = ["{PROJECT}", switchTargetId];

/**
 * 故事域（计划 3 故事工作台）：`loadStoryState` 在每次 `openStoryProject` 里
 * 用 Promise.all 一次性拉取的 10 条（app.js:2557-2600）。
 *
 * 关闭判据：计划 3 交付故事状态/章节/实体后，这些请求由新版的 story 查询发出，
 * 本清单条目随之删除。
 *
 * ⚠️ 清单里**不得**出现只由 `frontend/react/` 迁移层发出的路径
 * （`/api/story/facts`、`/api/story/threads`、`/api/story/graph` 就是这一类）：
 * 那一层已在 beforeAll 里被排除，写进来只会命中 0 次、把用例变成「清单过期」的失败。
 * 同理，为让用例变绿而**缩短清单**也是禁止的——清单只允许随对应计划落地而变短。
 */
const STORY_DOMAIN = [
  "GET /api/story/project",
  "GET /api/story/chapters",
  "GET /api/story/entities",
  "GET /api/story/relation-types",
  "GET /api/story/relationships",
  "GET /api/story/proposals?status=pending",
  "GET /api/story/proposals?status=accepted",
  "GET /api/story/diagnostics",
  "GET /api/story/commits",
  "GET /api/story/rules",
];

/**
 * `<story-entity-picker>`（冻结的 `frontend/story-entity-picker.js`）在项目切换后
 * 由 Alpine 重渲染触发 `_loadOptions`。它把 `project_id` 放在查询串**最前**
 * （story-entity-picker.js:99-103 先 `set('project_id')`，再 `status`/`limit`），
 * 与 `withProject` 拼出来的顺序相反，因此这里逐字写出两种形态。
 */
const ENTITY_PICKER = [
  `GET /api/story/entities?project_id={PROJECT}&status=active&limit=50`,
  `GET /api/story/entities?project_id=${switchTargetId}&status=active&limit=50`,
];

const notYetMigrated = [
  ...STORY_DOMAIN.flatMap((entry) => PROJECT_TOKENS.map((token) => withProject(entry, token))),
  ...ENTITY_PICKER,
  // 模板列表：计划 2 的 Task 6（TemplateModal）才会消费 `GET /api/templates`。
  // 关闭判据：Task 6 的模板查询落地后删除。
  ...PROJECT_TOKENS.map((token) => withProject("GET /api/templates", token)),
  // 标签：标签面板属计划 4。关闭判据：计划 4 交付标签面板后删除。
  ...PROJECT_TOKENS.map((token) => withProject("GET /api/tags", token)),
  // 共享笔记：共享面板属计划 4。关闭判据：计划 4 交付共享面板后删除。
  ...PROJECT_TOKENS.map((token) => withProject("GET /api/shared-notes", token)),
];

test.describe("oracle：工作区与文件树", () => {
  /** @type {import('@playwright/test').BrowserContext} */
  let legacyContext;
  let nextContext;
  /** @type {import('@playwright/test').Page} */
  let legacyPage;
  let nextPage;

  test.beforeAll(async ({ browser, request }) => {
    await seed(request, legacyProjectId);
    await seed(request, nextProjectId);
    // 切换目标只要存在即可（空项目，不种笔记）。
    expect((await request.post("/api/story/projects", {
      data: { project_id: switchTargetId, name: `oracle switch ${switchTargetId}` },
    })).ok()).toBeTruthy();

    // 同一份后端：next 的 dev server 把 /api 代理到 4173，因此两侧数据同源。
    legacyContext = await browser.newContext({ baseURL: LEGACY_BASE_URL, locale: "zh-CN" });
    nextContext = await browser.newContext({ baseURL: NEXT_BASE_URL, locale: "zh-CN" });

    // 两侧给**同一份**配置。三点都必须在两侧一致，否则对照测的是配置差异而不是行为差异：
    // - storyProjectId：指向各侧的种子项目（因此字面量不同，靠 normalizeProjectId 归一）；
    // - storyContextOpen=true：旧版的项目切换下拉在上下文抽屉里，不展开就点不到；
    // - 关掉语义高亮与语法蒙层：它们属计划 6，开着会让旧版多打一批 /api/story/semantics 请求
    //   （那属于「未迁移」清单要处理的东西，不如从配置源头去掉噪声）。
    const initScript = (id) => {
      localStorage.setItem("storyProjectId", id);
      localStorage.setItem("storyContextOpen", "true");
      localStorage.setItem("storyEntityHighlightEnabled", "false");
      localStorage.setItem("syntaxHighlightEnabled", "false");
    };
    await legacyContext.addInitScript(initScript, legacyProjectId);
    await nextContext.addInitScript(initScript, nextProjectId);

    // 认证：.env 默认 AUTHENTICATION_ENABLED=false（backend/main.py:186），本地无需 cookie。
    // 若跑在开着认证的变体上（`/login` 会先出现），把 legacy 侧拿到的 cookie 复制给 next 侧，
    // 避免 next 侧静默 401 而 legacy 侧正常——那会表现成「两侧请求不同」的假差异。
    // ── 排除冻结的 `frontend/react/` 迁移层（只对 legacy 一侧）──────────────────────
    // 三条依据（所有者裁定，已作为附录 C 第 4 条写进计划）：
    //   1. `frontend/react/` 是设计 §5.1/§5.3 判定为「归档删除」的**上一轮**迁移层，
    //      不是产品行为——切换阶段它随 index.html 一起消失。把它算进对照基准，
    //      等于要求新版去复刻一个已被否决的实现的请求。
    //   2. 它由 **160ms 全量快照轮询**驱动取数：`react/app/workspace-bridge.ts:187`
    //      每 160ms 广播一次 workspace 快照，`react/app/WorkspaceFilePanel.tsx:251-258`
    //      在 projectId 变化**或** documentTreeRevision 变化时都会触发 `listNotes`。
    //      于是它会在**任何**录制窗口里随机注入请求——这正是「每条模式至少命中一次」
    //      这类数量敏感断言会间歇失败的原因（实测同一份代码两次运行的 trace 长度 48 / 51）。
    //   3. 它同时是 legacy 基线抖动的已记录根因（两套运行时并存 → `#note-editor` 重复 id）。
    //
    // ⚠️ 这**不是**归一化规则：它不删 trace 里的任何条目，而是让旧版一侧在**另一个合法
    // 产品形态**下运行（不装载被归档的迁移层）。Global Constraints 的归一化规则仍然只有
    // 两条（`{PROJECT}` 占位符替换、StrictMode 相邻重复折叠）。
    // 本 spec 操作的选择器全部是 Alpine 侧的选择器（`#story-context-rail select`），
    // 不落在被排除的这一层上，因此动作本身不受影响。
    await legacyContext.route("**/agent-react.js*", (route) => route.abort());

    legacyPage = await legacyContext.newPage();
    nextPage = await nextContext.newPage();
    await legacyPage.goto("/");
    const cookies = await legacyContext.cookies();
    if (cookies.length > 0) await nextContext.addCookies(cookies);
    await nextPage.goto("/app.html");
    // 旧版的就绪信号取**本用例要操作的那个元素**本身（切换下拉的容器），
    // 而不是 `#sidebar-file-panel`：后者在装载了 `react/` 迁移层的形态下由该层接管并隐藏
    // （见 react-workspace-migration.spec.mjs）。原生形态下它是可见的，但「操作对象就绪」
    // 才是本用例真正需要的前置条件，两种形态下都成立。
    await expect(legacyPage.locator("#story-context-rail")).toBeVisible();
    await expect(nextPage.locator("[data-react-app='true']")).toBeVisible();
    // 首屏取数必须在录制窗口**之外**落定：否则还在飞的启动请求会被录进来，
    // 两侧的启动时机不同就会产生与本用例无关的位置错配。
    // 用 `waitForNetworkQuiet` 而不是 `waitForLoadState("networkidle")`——后者是
    // 生命周期状态，一旦达到就永远是「已到达」，后续调用会立即返回（见 helper 的说明）。
    await waitForNetworkQuiet(legacyPage, QUIET);
    await waitForNetworkQuiet(nextPage, QUIET);
  });

  test.afterAll(async () => {
    await legacyContext?.close();
    await nextContext?.close();
  });

  /**
   * 两侧同时执行同一动作，返回归一化后的两条 trace 与 diff。
   *
   * @param {(page: import("@playwright/test").Page) => Promise<void>} action
   *   **必须在返回前等网络落定**（recordRequestTrace 的契约）：action resolve 的那一刻
   *   监听器就被摘掉，之后由 debounce/effect 触发的请求会被静默漏掉。
   * @param {string[]} notYetMigrated 旧版已存在、新版尚未迁移的请求（逐条具名）。
   */
  async function bothSides(action, notYetMigratedPatterns) {
    const [legacyTrace, nextTrace] = await Promise.all([
      recordRequestTrace(legacyPage, () => action(legacyPage)),
      recordRequestTrace(nextPage, () => action(nextPage)),
    ]);

    // 硬要求 ①：两侧都必须真的录到请求。空对空的假通过是本工具最坏的失败模式。
    expect(legacyTrace.length, "legacy 侧没有录到任何 /api 请求").toBeGreaterThan(0);
    expect(nextTrace.length, "next 侧没有录到任何 /api 请求").toBeGreaterThan(0);

    // 「排除生效」必须是**断言**，不能只是约定。附录 C 第 4 条排除了 legacy 一侧的
    // `frontend/react/` 迁移层，而那层的文件面板每切一次会多打两条 `/api/notes`。
    // 一旦排除失效（脚本改名、路径漂移、`route` 被误删），失败点会直接指到这里；
    // 否则它只会呈现成一片「20 条 onlyInLegacy」，让人以为是清单写少了。
    //
    // 同时这条断言也钉住了**新版**：每条腿只取一次笔记。切换发生在已挂载的查询上，
    // 没有重新挂载，所以不存在「多取一次也还行」的余地。
    const notesOn = (trace) => trace.filter((entry) => entry.path.startsWith("/api/notes"));
    expect(notesOn(legacyTrace).length, "legacy 侧 /api/notes 条数与腿数不符：react/ 迁移层是否没被排掉？").toBe(LEGS);
    expect(notesOn(nextTrace).length, "next 侧 /api/notes 条数与腿数不符：每条腿应当只按新 project_id 取一次").toBe(LEGS);

    const legacyNormalized = normalizeProjectId(legacyTrace, legacyProjectId);
    const nextNormalized = normalizeProjectId(nextTrace, nextProjectId);

    const { trace: legacyComparable, matched } = dropUnmigratedLegacyRequests(
      legacyNormalized,
      notYetMigratedPatterns,
    );
    // 清单必须仍然命中：命中 0 次说明那条行为已经迁移完，清单该删了。
    for (const [pattern, count] of Object.entries(matched)) {
      expect(count, `未迁移清单里的「${pattern}」一次都没命中——清单已过期，请删除该条`).toBeGreaterThan(0);
    }

    // StrictMode 折叠必须**计数并断言**：本用例的切换发生在**已挂载**的查询上，
    // 不涉及「mount 时 effect 双调用」，所以期望是 0 次。宽容规则不计数，就会把
    // 「新版多发了一次请求」静默吞掉——那正是它最容易被误用的地方。
    const folded = collapseStrictModeDuplicates(nextNormalized);
    expect(folded.collapsed, `新版 trace 出现了 ${folded.collapsed} 次相邻重复 GET：本用例不该有 StrictMode 双调用`).toBe(0);

    const diff = diffTracesOrdered(legacyComparable, folded.trace);
    expect(diff.onlyInNext, "新版发出了旧版没有的请求").toEqual([]);
    expect(diff.onlyInLegacy, "旧版有、新版没有的请求（不在未迁移清单内）").toEqual([]);
  }

  test("切换项目：门禁选择另一项目后按新 project_id 重新取数", async () => {
    await bothSides(async (page) => {
      const isLegacy = page === legacyPage;
      const ownId = isLegacy ? legacyProjectId : nextProjectId;
      const openSelect = isLegacy ? "#story-context-rail select" : "#project-panel select";

      // 先切到**另一个**项目再切回来，这样两侧都真的发生一次项目切换（而不是「已经是它了」
      // 的幂等短路——旧版 `openStoryProject` 对同一 id 有短路，新版也应该有）。
      await page.selectOption(openSelect, switchTargetId);
      // 每次操作之后都必须**重新**等静默：`waitForLoadState("networkidle")` 第二次会立即
      // 返回（生命周期状态不会重置），第二次切换的整段尾部会被静默漏掉。
      await waitForNetworkQuiet(page, QUIET);

      // 旧版 `openStoryProject` 的最后一句会把上下文抽屉收起来
      // （`this.storyContextOpen = false`）——那是它自己的交互结果，于是第二次切换时
      // 下拉仍在 DOM 里但已隐藏。**只对 legacy 这一条腿**用 `force` 跳过可见性等待，
      // 而不是绕开应用去改 DOM：事件仍然真实派发到同一个下拉上，走的是同一条
      // `@change="openStoryProject(...)"`。若为了「看得见」去点开旧版的项目概览，
      // 那一动作本身就会打出一串 /api/story 请求，把噪声混进正在比对的这条序列。
      //
      // 新版那侧**不加** `force`：它的 `#project-panel select` 本来就是可见可操作的，
      // 加 `force` 等于顺手关掉可操作性检查——一个被隐藏、被遮挡或被禁用的下拉也会
      // 「通过」，而那种新版恰恰是最该失败的新版。
      await page.selectOption(openSelect, ownId, isLegacy ? { force: true } : {});
      // action 结束前等网络落定：recordRequestTrace 在 action resolve 的那一刻就摘监听器，
      // 之后由 debounce/effect 触发的请求会被静默漏掉（两侧都漏 = 「行为一致」的假阴性）。
      await waitForNetworkQuiet(page, QUIET);
    }, notYetMigrated);
  });
});
