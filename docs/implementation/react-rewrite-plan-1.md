# React 重写 · 计划 1 阶段记录：骨架、设计系统与行为清单

日期：2026-09-19
设计：[`../superpowers/specs/2026-09-19-react-rewrite-design.md`](../superpowers/specs/2026-09-19-react-rewrite-design.md)
计划：[`../superpowers/plans/2026-09-19-react-rewrite-plan-1-foundation.md`](../superpowers/plans/2026-09-19-react-rewrite-plan-1-foundation.md)
状态：**完成**

本文件是计划 1 的收口记录。后续计划开工前请至少读 §3（门禁结果）、**§5（纪律门禁的适用范围）**、
**§6（oracle 工具的当前边界）**——后两节记录的边界，只看一眼绿色的门禁输出是看不出来的。

---

## 1. 产出

- **新版应用骨架**：`frontend/src/`，独立 Vite 配置 `frontend/vite.app.config.mjs`，
  宿主页 `frontend/app.html`，dev server `127.0.0.1:5174`，产物 `frontend/dist-app/`。
  与旧版 `vite.config.mjs` + `frontend/build.mjs` 并存至切换阶段。
- **设计系统基础**：beautiful-ui 基础层（`src/design/globals.css`，由 `globals.test.ts` 保住
  `--font-*` / `@theme inline` 契约）、思源黑体自托管与 unicode-range 分包、
  免费图标策略（iconoir-react）、第一个 UI 原语 `src/components/StatusPill.tsx`。
- **行为清单**：`docs/implementation/behavior-inventory.md`（生成物）+`behavior-contracts.md`
  （人工维护）；提取脚本 `frontend/scripts/extract-alpine-inventory.mjs`、
  `extract-ui-test-inventory.mjs`。
- **对照脚手架**：Playwright `legacy` / `next` 双 project（`frontend/playwright.config.mjs`），
  请求序列记录与 diff 工具 `frontend/browser-tests/helpers/request-trace.mjs`。
- **硬纪律门禁**：`npm --prefix frontend run check:discipline`（`frontend/scripts/check-discipline.mjs`）。
- **聚合门禁**：`npm --prefix frontend run gate:app`（本任务新增）。

---

## 2. 实测数据

| 项 | 值 | 测法 |
| --- | --- | --- |
| 行为清单条数 | **2187 条 / 2255 次出现**（`index.html` 的 Alpine 指令） | `extract-alpine-inventory.mjs` 输出与 `behavior-inventory.md` 头部统计表一致 |
| 行为契约条数 | `BC-*` **118 条**（另有 §6 的 306 个 `app.js` 方法） | `behavior-contracts.md`，人工维护 |
| 思源黑体分片数 | **342 片**（400 / 500 / 700 各 114） | `ls frontend/public/fonts/*.woff2 \| wc -l` |
| 思源黑体载荷体积 | **33,061,284 B = 31.5 MiB**（`du -sh` 报 32M） | 逐片 `stat -f%z` 求和 |
| 新版首屏 bundle（生产构建） | `app.html` 2.09 kB（gzip 1.08）／`app-*.css` 119.05 kB（gzip 14.72）／`app-*.js` 187.90 kB（gzip 59.37） | `build:app` 输出；合计 309.04 kB / gzip 75.17 kB |
| 新版构建模块数 | 31 modules transformed | 同上 |

说明：

- 「行为清单条数」的口径是**可逐条执行的清单行数**；「出现次数」是设计 §9.1 用的口径，
  两者不同是因为同一行 HTML 上可能出现多次同一指令。
  本文件只覆盖 `index.html` 的 Alpine 指令；`tests/test_story_ui.py` 的 301 条断言与
  `app.js` 中被模板引用的 306 个方法**不在生成物里**，已由 Task 7 翻译进
  `behavior-contracts.md`。**在生成物里找不到某个行为，不等于它不存在。**
- 字体载荷体积与设计 §12.4 记录的值不一致，原因见 §4 第 2 条。
- 字体 342 片是**仓库外载荷总量**，不是运行时下载量：`unicode-range` 生效时浏览器只取用到的分片
  （Task 4 实测冷启动 31 片）。

---

## 3. 门禁结果

全部在 2026-09-19 的当前树上实测，命令与输出逐字如下。

| Gate | 命令 | 结果 |
| --- | --- | --- |
| 新版聚合 | `npm --prefix frontend run gate:app` | **退出码 0** |
| ├ 类型检查 | `npm run typecheck:app` | 退出码 0（无输出） |
| ├ 新版单元 | `npm run test:unit:app` | **7 passed**（3 个测试文件） |
| ├ 脚本单元 | `npm run test:scripts` | **22 passed / 0 failed** |
| ├ 纪律门禁 | `npm run check:discipline` | `三条硬纪律检查通过（已扫描 8 个文件）` |
| └ 新版构建 | `npm run build:app` | 构建成功（见 §2 bundle 数据） |
| 旧版单元 | `npm --prefix frontend test` | **44 passed / 0 failed** |
| 旧版类型检查 | `npm --prefix frontend run typecheck` | 退出码 0 |
| next 项目浏览器 | `npm --prefix frontend run test:browser:app -- --project=next` | **13 passed** |
| 旧版浏览器 | `npm --prefix frontend run build` 后 `… test:browser:app -- --project=legacy` | **74 passed / 0 failed**（见下方脚注） |

聚合门禁的实际定义（`frontend/package.json`）：

```json
"gate:app": "npm run typecheck:app && npm run test:unit:app && npm run test:scripts && npm run check:discipline && npm run build:app"
```

注意它**不包含**任何浏览器测试。浏览器门禁要起 uvicorn 与 Vite dev server，
不适合塞进这条命令；两版浏览器基线各自独立运行，命令见上表。

**脚注：旧版浏览器基线存在偶发失败（本任务实测，与计划 1 的改动无关）。**
按上表命令连续跑三次：第一次 73 passed / 1 failed，第二次 73 passed / 1 failed，
第三次 **74 passed / 0 failed**。三次失败项**各不相同**，都在
`browser-tests/agent-harness-rebuild.spec.mjs`（该文件共 20 个用例），形态一致——
都是「点击后 5 秒内某个 agent DOM 元素没出现」：

1. `:583` `[data-agent-role='user']` 未出现（乐观用户轮）
2. `:1085` `[data-agent-turn-error]` 未出现（写入结果未知的错误轮）
3. `:117`（单独跑该 spec 时）授权下拉宽度 34，期望 ≥ 180

这些用例全部用 `page.route` 打桩，不依赖后端与模型；失败时页面快照显示应用正常渲染、
只是那一处状态没跟上。机器当时负载均值 6.07 / 10 核（外部 IDE 占约 190% CPU），
最可能是 5 秒默认超时在负载下的竞态。**判据 3 按第三次的 74 / 0 记录，但这条基线不是
严格可复现的**：后续计划拿它作对照时，单次 1 例失败应先重跑一次再当回归。

---

## 4. 与设计的偏差

逐条记录实施中发现的设计问题或偏离。

### 1. `npm test` 的作用域必须显式限定（计划自身的回归，Task 3 引入 / Task 6 修复）

`node --test` 不带路径参数会递归发现 `frontend/` 下**所有** `*.test.*`，于是把
`src/` 下的 Vitest 测试（用了 `?raw` 这类 Vite 专有导入）也卷进 Node 的 runner，直接崩溃；
`browser-tests/` 下的 Playwright 测试同理。现在固定为：

```bash
node --experimental-strip-types --test "*.test.js" "react/**/*.test.mjs" "scripts/**/*.test.mjs"
```

两个坑：Node 把 `--test` 的**目录参数当文件处理**（`node --test react scripts` 会报
`not ok - react`）；glob 必须加引号，否则被 shell 提前展开。

**影响后续计划**：这是白名单，不是黑名单——**新增测试目录时必须同步扩这个 glob**，
否则新测试不会被 `npm test` 跑到，而门禁照样是绿的。

### 2. 思源黑体载荷体积与设计 §12.4 不一致

设计 §12.4 记 **20.43 MB**（Task 4 实测），当前树实测 **33,061,284 B ≈ 31.5 MiB**。
差值是 Task 6 的 `--layout-features=` 修复带来的：修复前该参数**静默丢掉 `locl` 特性**，
本地化字形被裁掉，分片因此偏小；保留 `locl` 后分片变大。

后果需要后续计划注意：§12.4 那句「低于 36 MB 硬上限，故维持 400/500/700 三档字重，不削减」
是按旧值写的，**实际余量已从 43% 缩到约 8%**。任何加字重、扩字符集或换更大源字体的决定，
都要先重测这个上限。设计 §12.4 尚未同步本次实测值，需要一处一行修订；本记录只提供数据，
不代设计文档下结论。

### 3. 设计 §12.3「新版 bundle 体积基线尚未测量」可以关闭

见 §2。基线为 gzip 后 **75.17 kB**（HTML+CSS+JS 合计），未含按需加载的字体分片。

### 4. 行为清单必须拆成两份文件（实施中发现）

Alpine 指令的**机械提取结果**与从 `test_story_ui.py` 断言 / `app.js` 方法**翻译来的语义契约**
性质不同：前者重跑整份覆盖，往里面写人工内容会被静默抹掉——同一类坑在 beautiful-ui 原语
台账上已经出现过一次。设计 §9.1 已按此修订为 `behavior-inventory.md`（生成物）
+`behavior-contracts.md`（人工维护，按 `BI-` ID 回指）。**生成物永远不要手改。**

### 5. 提取器第一版是「手挑清单」而不是「发现」，整类指令无信号

第一版提取器用五个手挑正则（`@[a-z]+="` 等），只认可字面形式；带点修饰符链
（`@click.stop`）、冒号参数链（`x-transition:enter`）以及 `x-show=` / `x-text=` / `:prop=`
整类失效——**清单少了一整类行为而统计表看不出来**。Task 6 与 Task 7 各重复了一次这个缺陷，
现改为一条锚定正则**发现**出全部 `@事件` / `x-*` / `:prop` 属性。

**影响后续计划**：清单里「45 种绑定 / 691 处」是发现式结果，不是先验清单；据此认为
「指令种类就这些」之前请先读提取器的锚定规则。片段截断也曾把自己的命中指令截到窗口外
（`slice(0, 160)` 前缀），现已改为围绕首次命中开窗。

### 6. 计划文本自身的其它缺陷（执行中发现并已修正）

| 计划中错误 | 后果 | 处置 |
| --- | --- | --- |
| Task 1 让 `build:app` 输出到 `frontend/dist/app` | 旧版 `build.mjs` 的 `rm -rf dist` 会清掉新版产物 | 改为 `frontend/dist-app` |
| Vite 默认只监听 `[::1]` | Playwright 与 uvicorn 都用 `127.0.0.1`，连不上 | `vite.app.config.mjs` 显式 `host: "127.0.0.1"` |
| `fetch-cjk-font.py` 的 `--unicodes` 右端带 `U+` | 直接 `ValueError` 崩溃（阻断性） | 右端去掉 `U+` |
| `unicode-range` 右端带 `U+` | 342 张 face 全部退回 `U+0-10FFFF`，即每张都声称覆盖全码位，**分包彻底失效且无报错** | 右端去掉 `U+` |
| 字体守卫只查分片「存在」 | 0 字节 / 截断的分片被放行，对应码位静默回落系统字体 | 守卫逐片核对存在性与体积 |
| 字体守卫只对契约里的分片名核对 | 契约与产物漂移时漏检 | 需求从 `fonts.css` 派生（清单会漂移，契约不会） |
| 计划记 `app.js` 被模板引用的方法为 349 个 | 数字已不成立 | 实测 **306**，设计 §9.1 已同步 |
| 计划 Task 6 的代码块比 shipped 版本落后一次修复 | 照抄计划会重新引入已修缺陷 | 计划内代码块被逐字节替换为 shipped 原文 |

---

## 5. 纪律门禁的适用范围（**必读**）

`npm --prefix frontend run check:discipline` 的通过**只覆盖 `frontend/src/`**——
`check-discipline.mjs` 的扫描根是 `const SRC = resolve(frontendRoot, "src")`，仅此一处。

被冻结的旧版树 `frontend/react/` 仍含大量规则违规（本节数字为当前树实测，用的是
`check-discipline.mjs` 里的**同一条正则**）：

| 规则 | `frontend/react/` 中的命中 |
| --- | --- |
| 规则 1：`new (window./globalThis.)?MutationObserver` | **13 处，分布在 12 个文件** |
| 规则 2：`setInterval(` | **3 处，3 个文件** |

规则 2 的三处：

- `frontend/react/app/workspace-bridge.ts:187` — `const timer = window.setInterval(emit, 160)`
  （**这正是规则被写出来的那个缺陷**：160ms 全量快照广播，设计 §8.5 与 §8 开篇点名批评）
- `frontend/react/agent/agent-bridge.ts:295` — `window.setInterval(emit, 120)`
- `frontend/react/app/StorySidebarPanels.tsx:262` — `window.setInterval(() => void poll(false), 900)`

规则 1 的命中包括 `EditorSurface.tsx:45`、`StoryDeliveryPanel.tsx:55`、
`StorySidebarPanels.tsx:198`、`StoryToolsPanel.tsx:83`、`SettingsPage.tsx:119`、
`TaskDock.tsx:52`、`StoryChaptersPanel.tsx:45`、`StoryWorkspaceContent.tsx:132`、
`SettingsChrome.tsx:46`、`StoryWorkspaceChrome.tsx:30`、`DocumentEditor.tsx:75`，
以及 `agent/agent-bridge.ts:281` 与 `:334`（后者是 `new MutationObserver(emit)`）。
`agent-bridge.ts:343` 另有一处 `MutationObserverInit` 类型标注——它是类型不是构造，
不命中规则（把 `MutationObserver` 当**词元**数会得到 14，按规则 1 的模式数得到 13）。

**这不是疏漏，是刻意的范围划分。** 门禁的职责是「新树从第一天起干净」，
不是「整个仓库干净」；旧版树已冻结、切换时整体删除，此刻去清它既无收益又会制造
与冻结基线的差异。**但绿色的门禁不能读成「这些 `setInterval` / `MutationObserver`
是被认可的写法」。** 后续计划往 `src/` 搬运逻辑时，`frontend/react/` 里这些桥接写法
是**反面教材**，不是可参考的实现；设计 §8.5 的三条硬纪律仍然全部有效。

---

## 6. oracle 工具的当前边界（**必读**）

对照工具（`frontend/browser-tests/helpers/request-trace.mjs` + 双 project）在本计划只是
**脚手架**：它被建起来、被单测覆盖，但**还没有任何一条真实的行为对照跑过**。
第一个功能切片必须先把下面三件事钉死，否则 oracle 会退化成两次各自独立的自证。
完整论证见设计 [`§9.2`](../superpowers/specs/2026-09-19-react-rewrite-design.md)，此处只列结论：

1. **每个 oracle spec 必须断言 `trace.length > 0`。** 过滤器收紧后，baseURL 或代理配置
   不一致会产出**两条空 trace 与一个空 diff**，读起来就是「对齐通过」。对一个已成为唯一
   客观验收手段的工具而言，空对空的假通过是最坏的失败模式。
2. **汇合机制尚未决定。** `recordRequestTrace` 是页面作用域的，而 Playwright 的 project
   机制让同一个 `oracle-*.spec.mjs` 在两个独立进程里各跑一次——**没有任何东西把两条
   trace 合到一起**。必须在同一 spec 内开第二个 `browser.newContext({ baseURL })` 取另一版，
   或把两条 trace 落盘后再比，二选一。
3. **比较用 `diffTracesOrdered`，不是 `diffTraces`。** 新版跑在 Vite dev server 上，
   即开发模式 React——StrictMode 会双调用 effect，**重复请求是预期内最可能出现的真实差异**，
   而集合语义的 `diffTraces` 对此返回空 diff。
4. （已定，理由是设计 §9.2 第 1 条）**比对必须包含查询串**：本项目几乎每个列表接口都把
   作用域放在 query 里（`?project_id=…`），只比 pathname 会让「请求了错误项目」与
   「请求了正确项目」产生**完全相同**的 trace——而项目隔离是本设计的首要不变量。

单测里已经有一条 `diffTracesOrdered` 检出重复请求的用例，可在写第一个 oracle spec 前先跑
`npm --prefix frontend run test:browser:app -- --project=next` 确认工具本身是好的。

---

## 7. 未决事项（交给后续计划）

这些是计划 1 有意留在原地、但**必须在第一个功能切片前有答案**的事项：

1. §6 的汇合机制（二选一）。
2. §4 第 2 条：设计 §12.4 的字体体积口径需要同步为实测的 31.5 MiB。
3. 设计 §12 其余未关闭缺口：`calculateStats` 口径（6.5）、编辑器行为差异清单（6.4）、
   beautiful-ui 组件的具体引入方式（7.2）、Service Worker 与 `__APP_VERSION__` 的缓存契约、
   PWA manifest 的归属——后两项是计划 1 实施中发现的新缺口，已有明确关闭判据。
4. 冻结基线的完整性：`frontend/app.js`、`frontend/index.html`、`frontend/react/`
   在本计划期间**零改动**（见 §8）。

---

## 8. 冻结基线核对

计划 1 的硬约束是「不改旧版」。收口时核对：

- `frontend/app.js`、`frontend/index.html`、`frontend/react/` 的 git 状态与本计划开始时一致，
  无任何修改。可复核（`d1d5d14` 是冻结提交，也是本计划全部提交的父线）：

  ```bash
  git log --oneline d1d5d14..HEAD -- frontend/app.js frontend/index.html frontend/react/
  # 空输出 = 冻结三路径在计划 1 期间零提交
  ```

  收口时 `git status --short` 为空，工作区亦无未提交改动。
- 未进版本库的构建产物（`frontend/agent-react.js`、`frontend/dist/`、`frontend/dist-app/`、
  `frontend/public/fonts/`、`.playwright-data/`）在跑门禁时会被重新生成，这是预期行为，
  不构成对冻结基线的修改。
