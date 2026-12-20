# HUP-00 同源基线（2026-11-01）

状态：**已验证**（补充 AC01–02）。本目录只记录当次实测，不含历史通过数。

## 1. 工作树快照（未改用户 index）

| 项 | 值 |
| --- | --- |
| HEAD | `e048c9ea23ffa625a6d0272f69359bbc62190e14`（`main`，2026-10-20T07:20:12+08:00） |
| tracked 变更 | 294 modified / 3 deleted |
| untracked | 261 |
| 受跟踪差异规模 | 297 files, +27064 / −9910（`git diff --stat`） |
| 应用版本 | `VERSION` = `0.6.0a1` |
| Harness 安装 pin | `yanxu-harness==0.5.0a1`，wheel sha256 `7628bdf6…ad5ee`（`scripts/harness_artifact_pins.py`） |

同源快照方式：**内容寻址清单**，不复制、不 `git add`，因此没有触碰工作树/index。

- `git-status.txt`：`git status --porcelain` 原样 559 行。
- `sha256-manifest.txt`：2078 个 tracked + untracked 源文件的 sha256（排除 `node_modules/`、
  `frontend/dist/`、`.venv/`、`data/`、`build/`、`test-results/`、`docs/implementation/fixtures*/`、
  `docs/implementation/evidence/`）。
- `manifest.sha256`：清单自身的 sha256 = `da0ab87a24f0edc3d8cceeb7700ed74f37238f57959fab6bb07e06ba6abe62ce`。

复算：

```sh
git rev-parse HEAD        # 必须仍是 e048c9e…（本批不提交）
shasum -a 256 docs/implementation/evidence/hup/00-baseline/sha256-manifest.txt
```

## 2. 失败基线（本轮 RED 起点）

| 门 | 命令 | 当次结果 | 日志 |
| --- | --- | --- | --- |
| 原三份独立反例 | `PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard docs/implementation/reviews/2026-10-31-h50-*.py` | **8 passed / 2 failed**，0.80s，vaultguard clean | `probes.log` |
| H50 专项 35 文件 | `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard $(rg --files tests -g 'test*h50*.py')` | **137 passed**，20.49s，vaultguard clean | `h50-suite.log` |
| 前端单测 | `npm --prefix frontend test -- --reporter=json` | **1720 passed / 21 failed**（1741） | `vitest.log` |

两个仍红的原反例（原文件未改动）：

1. `test_explicit_max_bytes_cannot_be_increased_by_the_renderer`：caller `max_bytes=10`，实际渲染 12 字节，
   renderer 把自报 budget 抬成 12（`budget = min(ceiling, max(requested, required))`）。
2. `test_optional_material_cannot_consume_tokens_reserved_for_later_required_material`：
   `max_tokens=40`、optional 在 required 之前时最终文本估算 56；optional 只对"前缀候选"估 token，
   没有把后置 required 算进最终组合。

前端 21 个失败 node（`src/App.test.tsx` 3、`numeric-guard` 1、`scale-guard` 3、`token-guard` 1、
`ProjectShell.test.tsx` 1、`services/agent.test.ts` 1、`Composer.test.tsx` 5、`Timeline.test.tsx` 6）。
分类留到 HUP-18 逐 node 处置；本轮只登记原始 node。

## 3. 能力盘点（生产调用关系）

| 能力 | 定义位置 | 生产构造/调用者 | 缺口 |
| --- | --- | --- | --- |
| Plan 控制面 | `backend/agent_plan_service.py#AgentPlanService`、`backend/http/routers/agent_plans.py` | 路由 `main.py:include_router(agent_plans_api_router)`（`config.storage.agent_plans_enabled` 默认 false → 409） | 只有结构化候选 DTO；无候选生成、无前端、无执行 |
| Plan 调度 helper | `backend/agent_runtime/plan_dispatch.py` | **无生产调用者**（仅注释与测试） | 批准后没有 driver 把 ready 候选变成 binding/Task/claim |
| Step 执行 | `backend/agent_runtime/step_execution.py#execute_step` / `render_manifest_prompt` | **无生产调用者** | 渲染上限两个缺陷；无宿主装配 |
| Core 执行槽 | `backend/agent_service.py#CoreHarness`（`_task_host = AgentTaskHost()`） | `AgentService` 内部回合路径 | Plan 未接这条槽 |
| typed 计量 | `backend/agent_runtime/dispatch_metering.py#TypedDispatchMeter` | 仅测试注入 | 生产构造未创建 meter/guard |
| 控制存储 | `backend/agent_control_store.py#AgentControlStore` | `agent_plans.py` 每请求开关一次连接 | 生产原子准入/恢复未接 |

结论：M1（0.5.0a1 制品兼容）已有聚焦证据，不重做；M2（Plan 执行闭环/作者 UI）当前**未成立**，
缺口是"批准 → 原子准入 → 真实执行槽 → Provider/工具 → 产物/验收"整条链，与计划 §2 一致。

## 4. 过期判断纠正（保留历史日期）

- `docs/implementation/harness-0.5.0a1-progress.md` 顶部"当前仍采用 `0.3.0a1`"是 2026-10-30 编制时的事实，
  在 2026-11-01 已不成立：pin 与实际安装都是 `0.5.0a1`（`VERSION` 0.6.0a1 是应用版本）。已加日期化更正行，不改历史段落。
- 原 AC51 记录的"侧栏搜索面板未真正展开/搜索功能坏了"判据过时：`SidebarNav` 的搜索框是
  **点击触发器后展开**（`aria-expanded` / `aria-controls="sidebar-search-control"`），浏览器测试失败是"直接
  `getByRole('searchbox')` 不等展开"的定位问题，不是搜索能力损坏。最终以 HUP-18 的真实点击回归为准，此处不预填通过。
