# 蓝图 B14 浏览器门交接（交给下一位执行者）

本文记录 B14 浏览器门、失败修复与收口状态。其余 B00–B13 的生产改动已经实施并按范围保存在共享工作树中。
作者后来明确授权为蓝图验收修复产品代码，并把范围扩为修复全量浏览器门原有的 22 个失败；本轮按此后续授权执行。
作者随后明确要求推送到 GitHub；本次使用隔离分支 `codex/blueprint-browser-handoff-20261005`，只纳入蓝图 B00–B14 与浏览器失败修复，原 `main` 工作树、共享 index 及明确列出的作者同期 WIP 保持在原处。
执行记录在 `docs/DEVELOPMENT.md` DEV-20261004-042 … 044、DEV-20261004-046 … 082、DEV-20261005-001/002；方案在
`docs/superpowers/plans/2026-10-04-blueprint-workflow-integration-plan.md`（B14 节 + 第 3 节完成判据）。

---

## 0. 一句话目标

按方案 B14 跑完浏览器门，修复作者要求的全量浏览器失败，并按实况更新判据与交接记录。
只有全部退出判据满足时才创建 `docs/implementation/blueprint-acceptance.md`。

## 当前完成状态（DEV-20261005-002）

作者把范围扩为修复原 22 个全量浏览器失败；当前完整 Playwright 门 **136/136 通过**，原失败名均清零。六份 B14 专项 spec **21/21 通过**，包含本轮新增的 `blueprint-provider-recovery.spec.ts`。蓝图资料被删除时，作者可从本地待编辑副本移除缺失引用；保存不会改当前采用版，仍需作者明确采用。provider timeout 与 `invalid_model_output` 都显示服务端错误码，并可对原失败运行进行安全重试。旧 API 目标变化与全书蓝图改版的失效反馈、取消任务、provider unavailable 后重试也有真实浏览器证据。

B14 步骤 1–4、B02 marker/恢复条款及方案第 3 节完成判据均已满足。刷新、关闭、切项目/章节、迟到 ack、unknown 只读核对、IME/键盘路线、候选来源冻结与三视口截图证据见 DEV-20261005-001/002。模型请求捕获与 provider 故障恢复均使用本地测试桩，不代表真实 Provider 的创作质量。

本轮全量检查仍记录了非 B14 行为基线：前端 Vitest **1181 passed / 1 failed**，唯一失败是 `src/design/token-guard.test.ts` 报 `EntityTimelineSection.tsx:text-amber` 与 `RelationTypeManager.tsx:divide-y`；后端 vaultguard 全量 **12 failed / 2820 passed / 13 skipped**，其中 11 个名称与 DEV-20261005-001 所依据的既有失败集一致，另一个 COPY 守卫点名本轮新增且尚未入 Git 索引的 `frontend/browser-tests/blueprint-provider-recovery.spec.ts`。此前直接涉及蓝图的扩展归属与 mutation journal 两个失败已修复。完整失败名见 DEV-20261005-002。`docker compose config --quiet` 因 `docker: command not found` 不可用；锚点检查 exit 0，但 2899 条中 804 OK、419 无从判断、1676 上游不可核对，“无从判断”不视为通过。

构建与受影响回归：`npm --prefix frontend run build`、typecheck 通过；蓝图 freshness/proposal 聚焦后端 **32/32**，Agent 工具/扩展/journal 聚焦回归 **36/36**。浏览器测试由 Playwright 创建临时 vault；未写 live vault、未运行真实 Provider canary。没有 commit/push；保留既有 staged/unstaged WIP，并按交接约束不暂存、不清理。

---

## 1. 不要做的事（硬约束，来自方案与授权范围）

1. B14 验收阶段不在共享工作树执行 `git add` / `git commit` / `git push`；作者之后另行授权的 GitHub 发布使用上面的隔离分支，原 index 与 WIP 保持不变。
2. **不要动作者同期 WIP**：`AGENTS.md`、`RTK.md`、`PRODUCT.md`、`docs/FUTURE_WORK.md`、`docs/PROJECT_PLAN.md`、
   `docs/superpowers/plans/README.md`、sqlite-vec 相关文档与 `scripts/sqlite_vec_benefit_probe.py`（`??`）。
3. **不要手改 `frontend/dist/`**：它是构建产物；改了就等于伪造门。要更新就跑 `npm --prefix frontend run build`。
4. **不要跑真实 Provider canary、不要写 live vault**：浏览器门用临时 vault + 既有测试 provider；
   模型侧证据是**桩证据**，不得写成「真实模型创作质量」。
5. **不要把失败用例改成 skip/删掉换绿**；失败要记名字与原因。
6. 方案第 3 节末尾列的「本轮不纳入」项（卷册结构、拖拽重排、批量章生成、多 Agent 流水线、自动定稿/下一章、
   自动提炼事实、SkillRuntime 绑定、独立蓝图 Markdown 双向同步、新交付格式）**不是验收条件，不要顺手加**。

---

## 2. 环境准备（逐条照抄）

在仓库根 `/Volumes/shenzy/vibe_coding/StoryIDE`：

```bash
# 0) 先确认工作树状态；只读查看，不要为满足守卫而暂存或清理
git status --short

# 1) Python 解释器：浏览器门用哪个解释器由 STORYIDE_PYTHON 决定
#    没设就默认 <repo>/.venv/bin/python；Windows/CI 上请显式给绝对路径
ls .venv/bin/python || echo "没有 .venv —— 请设 STORYIDE_PYTHON"

# 2) 前端依赖（若 node_modules 不在）
npm --prefix frontend ci

# 3) 离线浏览器库（分享页/打印预览 spec 需要）
# 本工作树已含 7 个离线库；只有缺失时才尝试供应脚本，外网 403 是历史环境阻塞。

# 4) 生产构建：浏览器门服务的是 frontend/dist，**必须先 build**
npm --prefix frontend run build            # 内含 typecheck，并写下 dist/.src-digest.json
```

要点：

* `frontend/playwright.config.ts` 已把 webServer 配好：`uvicorn backend.main:app --host 127.0.0.1 --port 4173`，
  `cwd` 是**仓库根**，并自建临时 vault（`NOTES_DIR=<$TMPDIR>/storyide-e2e-*`），
  `AUTHENTICATION_ENABLED=false`。**不要覆盖掉这些 env**，否则会看到「需要登录」。
* `globalSetup` 是 `browser-tests/dist-staleness.setup.ts`：它比 `src` 内容摘要与 `dist/.src-digest.json`。
  报错就说明你**没 build**或 build 之后又改了 `src`。
* 端口固定 **4173**，`reuseExistingServer: false`：跑之前确认没有别的进程占着它。
* Playwright 浏览器要自己装：`npx playwright install chromium`（或 `npx playwright install --with-deps`）。

---

## 3. 跑门（方案 B14 的原始命令 + 逐条判读）

```bash
# 3.1 静态与单测
npm --prefix frontend run typecheck
NODE_OPTIONS=--no-experimental-webstorage npm --prefix frontend test

# 3.2 蓝图浏览器门（新 3 份 + 关联 3 份）
STORYIDE_PYTHON="$PWD/.venv/bin/python" \
  env PATH="/Users/shenzhiwei/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin:$PATH" \
  npm --prefix frontend run test:browser -- \
    blueprint-workflow.spec.ts blueprint-recovery.spec.ts blueprint-provider-recovery.spec.ts \
    chapter-task-panel.spec.ts chapter-review-revision.spec.ts novel-workflow.spec.ts

# 3.3 全量浏览器门
STORYIDE_PYTHON="$PWD/.venv/bin/python" \
  env PATH="/Users/shenzhiwei/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin:$PATH" \
  npm --prefix frontend run test:browser

# 3.4 后端全量 + 其余门
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard
docker compose config --quiet
.venv/bin/python scripts/docs_anchor_check.py
git diff --check
```

2026-10-05 本轮结果（旧基线数字留在下方 DEV 历史，当前以 DEV-20261005-002 为准）：

| 门 | 本机结果 |
| --- | --- |
| B14 六份指定 browser spec | **21 passed / 0 failed** |
| 全量 Playwright browser | **136 passed / 0 failed**；DEV-080 原列 22 项全部通过 |
| 全量前端 `vitest` | **1181 passed / 1 failed**：仅 `src/design/token-guard.test.ts`，报 `EntityTimelineSection.tsx:text-amber` 与 `RelationTypeManager.tsx:divide-y` |
| typecheck + production build | 均 exit 0；build 仅有既有大 chunk 提示 |
| 蓝图/Agent 聚焦后端 | **32 passed**；Agent 工具、扩展归属与 journal 回归 **36 passed** |
| 全量后端 `pytest -q -p vaultguard` | **12 failed / 2820 passed / 13 skipped**；vaultguard clean。11 项同名既有失败，另一个是新 provider spec 尚未入 Git index，触发 COPY 守卫 |
| `docker compose config --quiet` | exit 127：`zsh: command not found: docker` |
| `scripts/docs_anchor_check.py` | exit 0，但有“无从判断”及上游不可核对项；不代表所有锚点都验证通过 |
| `git diff --check` / `--cached --check` | exit 0 |

本轮之前 full Python suite 中直接点名蓝图的两条失败已修复：`test_every_registered_tool_is_claimed_by_one_extension`（把 `blueprint.*` 归到 novel 扩展）与 `test_every_mutating_tool_is_journaled`（提案工具进入审批/journal 网关）。剩余 11 个行为失败名及根因见 DEV-20261005-002；不要为换绿删除/skip 它们。COPY 守卫所指文件保留未暂存状态，按共享工作树约束不运行 `git add`。

---

## 4. 新 spec 的逐场景清单（这才是你要盯的东西）

### 4.1 `frontend/browser-tests/blueprint-workflow.spec.ts`（无模型路径）

测试 1：`无模型：全书蓝图手工编辑→保存→采用，正文与正典都不动`

* 前置：用 API 建一章（`POST /api/story/chapters`），记下 `content_hash / current_revision_id / status / contract`
  快照，并取一次 `GET /api/story/entities`。
* 界面：`page.goto('/')` → `workspace-status` 可见 → 左栏点「蓝图」→ `blueprint-workspace` 可见。
* 断言：heading `全书蓝图`；空态文案 `这个项目还没有写过全书蓝图；下面是空态，不是错误。`；
  `尚未采用任何版本`；截图 `blueprint-book-empty-1280.png`。
* 操作：`编辑蓝图` → 填 `创作前提` → `保存工作副本` →
  消息 `工作副本已保存；采用版本尚未改变，需要点「采用此版本」。` → `采用此版本` →
  消息 `已采用。当前蓝图版本已更新；正文与章节状态未被改动。`；`尚未采用任何版本` 消失；
  截图 `blueprint-book-adopted-1280.png`。
* 服务端事实：`GET /api/story/blueprints/current?scope_key=book` 的 `adopted_revision_id` 是字符串、
  `content.premise` 含本轮后缀；章快照四个字段**逐字段未变**；`entities` 列表与前置相等。
* 响应式与可达：768/390 无横向溢出 + 各一张截图；`保存工作副本` 能拿到焦点。

测试 2：`本章蓝图：从真实目录建章→编辑→保存→采用，正文 revision/status 不变`

* 用蓝图里的真实目录入口建章：填 `新建章节标题` → 点 `新建章节并打开蓝图`。
* 断言：heading 变 `章节蓝图`；目录里出现该章行（button 名＝章节标题）。
* 建章后从 `GET /api/story/chapters` 里按标题找到 `chapter_id`，**此时**取正文快照。
* 操作：`编辑蓝图` → 填 `本章目的` → `保存工作副本` → `采用此版本`（两条消息同测试 1）。
* 服务端事实：`current?scope_key=chapter:<id>` 的 `adopted_revision_id` 非空、`content.purpose` 含后缀；
  正文快照未变。截图 `blueprint-chapter-1280.png`。

### 4.2 `frontend/browser-tests/blueprint-recovery.spec.ts`（作者字保全）

测试 1：`刷新后未保存的蓝图文字还在，且服务端没有任何写入`

* 编辑全书蓝图 → 填 `创作前提` → **等 1.2s**（本地镜像防抖 600ms 是产品实现，不是可省的 sleep）→ `page.reload()`。
* 断言：`已恢复你上次未保存的蓝图工作副本。`；`创作前提` 的值等于原文；
  `current` 的 `content_hash` / `adopted_revision_id` 与刷新前一致（恢复是**本地**行为，不落服务端）。

测试 2：`切到另一章再切回来，本章未保存稿仍在，且不串到别的章`

* 用 API 建两章（甲、乙）→ 蓝图面点甲章行 → 编辑 → 填 `走向说明` → 等 1.2s
  → 点乙章行：乙的 `走向说明` **为空**（作用域各自保管，不串）
  → 再点回甲章：甲的值仍在。

> 恢复 spec 现有七条浏览器用例：刷新恢复、关页重开、切章隔离、切项目隔离、旧基线冲突保留/比较、迟到 ack 隔离、unknown 回执核对。切项目与冲突用例使用具名临时项目；unknown 用例让 POST 在服务端落地后丢弃响应，实测只有一次 POST 和一次原 operation 的只读 GET 核对。迟到 ack 用例验证章节作用域不串稿。

`blueprint-workflow.spec.ts` 另有深色键盘验收：设置打开/关闭后检查焦点返回与 pane inert；键盘走目录、编辑、保存、采用、打开资料引用并返回蓝图。真实 Chromium 在 1280×720、768×844、390×844 捕获深色截图并测量横向宽度；全书浅色用例同时在 1280×720、768×844、390×844 捕获截图。逐项结果见 DEV-20261004-082。

截图落在 `frontend/test-results/<test-name>/`（`test.info().outputPath(...)`）。方案要求截图**标测试条件**
（视口、主题、场景），请把条件写进 DEV 记录的文字里。

### 4.3 `frontend/browser-tests/blueprint-provider-recovery.spec.ts`（provider 失败恢复）

两个浏览器场景分别触发 `provider_timeout` 与 `invalid_model_output`。测试先在隔离临时项目中确认服务端返回的确切失败码，再把本地测试 stub 修复为有效响应，保持相同 provider/model 配置，点击「重试最近一次」重跑原运行。断言只发起一次 `/retry` 与一次 `/run`，并从 server run 读取成功结果；未知或不完整的回执只做只读状态核对，不盲目重发。此处只证明错误状态与重试协议，不能证明真实模型质量。

---

## 5. 另外几份相关 spec 要看什么

| spec | 关注点 |
| --- | --- |
| `chapter-task-panel.spec.ts` | 本章任务面板的「打开章节文稿」（B13 后又多了「打开本章蓝图」），390px 不溢出、键盘可达 |
| `chapter-review-revision.spec.ts` | 审稿报告 → 修稿候选那条链（B11/B12 改了候选来源与底稿语义） |
| `novel-workflow.spec.ts` | 小说工作流的既有端到端（B10 的来源冻结必须没把它跑坏） |
| `delivery-face.spec.ts` | 交付面（B13 加了「打开问题章蓝图」，且**不得**新增阻断规则） |
| `shell.spec.ts` / `editor.spec.ts` / `autosave.spec.ts` | 全量门里的既有壳与写作面 |

**B14 步骤 2 的完整链已实跑并通过**：跨会话来源工作流在真实浏览器捕获本地测试 Provider 输入，断言 `workflow_source`、`plan_layers` 和审稿候选 hash/body；详见 DEV-20261004-082。该输入捕获是桩证据，不表示真实 Provider 的创作质量。

---

## 6. 收口（跑完之后必须做的三件事）

1. **勾复选框**：B14 步骤 1–4、第 3 节完成判据、B02 IME/undo 条款均已按证据勾选。步骤 3 包含旧 API 目标变化、book 改版、缺失资料恢复、任务取消及 provider 错误恢复。
2. **写 DEV 记录**：136 项全量、21 项专项、provider 恢复、全量失败名与环境限制见 `docs/DEVELOPMENT.md` DEV-20261005-002；原 22 个失败及修复前观察见 DEV-080/081。
3. **验收材料**：第 3 节完成判据已全部满足（含浏览器门），因此创建
   `docs/implementation/blueprint-acceptance.md`（方案要求它列 B00–B14 结果、出口码、生产接口与类型、
   截图、来源 prompt 证据、失败名集合、未闭合项、WIP/提交状态；保留旧 F/I 映射供追溯）。
   全量前端/后端套件的既有失败、COPY 守卫和 Docker 缺失会在验收材料中明示，不写成通过。

---

## 7. 历史环境阻塞（DEV-078–080；后续已解除）

早期续接环境里浏览器门三轮遇到同一限制；随后环境恢复端口绑定与 Playwright 浏览器后，全量门已实跑通过，见 DEV-081/082。以下只保留历史错误供追溯：

```
[WebServer] ERROR:    [Errno 1] error while attempting to bind on address ('127.0.0.1', 4173): operation not permitted
Error: Process from config.webServer was not able to start. Exit code: 1
```

配套的独立探针（不经过 Playwright）：

```
BIND_FAIL [Errno 1] Operation not permitted        # 直接用 socket.bind(('127.0.0.1', 4199))
```

另外这些前置也不可用（都是环境，不是产品缺陷）：

```
npx playwright install chromium
  → Failed to download Chrome for Testing 153.0.8010.12 (playwright chromium v1243), code=1
python scripts/vendor_assets.py
  → ERROR: Could not download https://cdn.jsdelivr.net/npm/marked@12.0.2/marked.min.js: <urlopen error Tunnel connection failed: 403 Forbidden>
docker compose config --quiet          → docker: command not found
python scripts/p10_install_start_proof.py → [1/6] 构建 wheel 失败（无 .venv、构建隔离装不了依赖）
```

**替代尝试**（也都不行，记录在此以免你重走）：临时 `playwright.chrome.config.ts` 只加 `channel: 'chrome'`
用系统 Chrome，绕开了浏览器下载，但 webServer 仍然死在端口绑定上；历史章节用例
（`chapter-review-revision.spec.ts`、`chapter-task-panel.spec.ts`）同样死在这一步。

---

## 8. 失败时怎么判断是「产品缺陷」还是「夹具过期」

1. 元素找不到 → 先看该可访问名在源码里是否真这么写（DEV-078 审计过的清单：
   `blueprint-workspace`、`蓝图`、`全书蓝图`/`章节蓝图`、`尚未采用任何版本`、`新建章节标题`/`新建章节并打开蓝图`、
   `编辑蓝图`/`保存工作副本`/`采用此版本`、`创作前提`/`本章目的`/`走向说明`、以及三条消息文案）。
   源码在 `frontend/src/features/blueprint/{BlueprintWorkspace,BlueprintEditor,BookBlueprintFields,ChapterBlueprintFields}.tsx`。
2. 消息文案对不上 → 同上，文案都在 `BlueprintEditor.tsx` 的 `setMessage(...)` 里。
3. 服务端断言（`content_hash`/`adopted_revision_id`/正文快照）失败 → 这多半是**真缺陷**：
   采用只允许改规划与明确选择的 chapter metadata，不许动正文 revision/status。
   相关守卫：`tests/test_story_blueprint_adoption.py`、`test_story_blueprint_lifecycle.py`、`test_release_paths.py`。
4. 端口/权限/下载/`dist` 摘要类失败 → 环境或流程问题，**不算行为 GREEN**，按第 7 节记精确 error。

---

## 9. 已经做完的部分（不要重做）

* B00 基线：`docs/implementation/blueprint-baseline.md`（HEAD `e7ac8e8`、全部 WIP 路径、聚焦 68/54 passed、tsc 0）。
* B01–B13 全部实施并在 DEV-041…077 有 RED→GREEN 记录；B14 非浏览器部分与 `DEV-078/079` 的收尾也在。
* 生产接口：`/api/story/blueprints/*`（current/chapters/drafts/adopt/restore/history/operations，预算 320 KiB、
  目录 64 KiB、共享 512 KiB）、`/api/story/chapters/{id}/workflow`（64 KiB）、
  Agent 工具 `read_blueprint`/`stage_blueprint_proposal`（**没有 adopt 工具**）。
* 关键语义：AI 只能暂存提案；采用不改正文/正典；来源必须显式冻结（无「最新成功」回退）；
  修稿以被审候选为底稿；建章未知结果先查 operation 回执；引用按 id 核对、删掉显示缺失；
  蓝图面与旧对话共用同一份审稿 body。
* 共享工作树保留既有 staged/unstaged WIP；本轮变更不暂存、不 commit、不 push。`frontend/browser-tests/blueprint-provider-recovery.spec.ts` 与作者的 `scripts/sqlite_vec_benefit_probe.py` 保持 untracked。

`docs/implementation/blueprint-acceptance.md` 在 B14 退出判据通过后创建，逐项注明全量回归中的未闭合基线与环境限制。
