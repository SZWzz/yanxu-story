# 实验性多 Agent 推演与工作台 UI 升级实施计划（基于 yanxu-harness 0.8.0a1）

> **分支**：`实验性多-agent`（由 `main` 切出；因 Git 分支命名不允许空格，将请求的 `实验性多 agent` 规范化为连字符形式）  
> **日期**：2026-12-22（已基于 `yanxu-harness 0.8.0a1` 接入更新）  
> **前置已完成**：`yanxu-harness 0.8.0a1` 已从 PyPI 核验落盘至 `vendor/harness/`、离线装入 `.venv` 并通过制品锁/安装证明/契约探针（记录见 [harness-0.8.0a1-adoption.md](../../implementation/harness-0.8.0a1-adoption.md)）。  
> **目标**：直接复用 `yanxu-harness 0.8.0a1` 提供的通用多 Agent 运行时原语，在不重造调度轮子、不破坏「作者可控、正典只读隔离、显式失败态」原则的前提下，落地**「多角色 Agent 受控推演 + 导演仲裁 + 主 Agent 文学化执笔」**闭环，并同步升级桌面/Web 工作台 UI 布局。

---

## 1. 职责分层：Harness 通用原语 vs. 宿主叙事语义

升级到 `0.8.0a1` 后，原本计划在宿主层手写的群组状态机、信箱、隔舱投影、因果事件与评测探针全部下沉给 `yanxu_harness`，`yanxu-story` 只保留极薄的叙事领域适配：

### 1.1 直接复用 `yanxu-harness 0.8.0a1`（零重复造轮子）

| 能力域 | 复用的 `yanxu_harness` 模块与原语 |
| --- | --- |
| 动态协作拓扑与群组驱动 | `yanxu_harness.groups`：`GroupDriver`、`GroupStepResult`、`RoundRobinTopology`、`RouterTopology`、`FanoutGatherTopology`、`HandoffTopology`、`TurnCircuitBreaker` |
| 持久化与人工介入 | `yanxu_harness.groups`：`SqliteGroupStore.attach`（组合持久化）、`GroupController`（`pause_actor` / `resume_actor` / `inject_moderator_message` / `rewind_to_turn`） |
| 共享黑板与私有隔舱 | `yanxu_harness.context.compartments`：`SqliteBlackboardStore`、`PrivateScratchpad`、`CompartmentScope`、`CompartmentVisibilityPolicy`、`ActorViewProjector`（`filter_blackboard` / `project_messages`）、`put_and_post_peer_message` |
| 常驻 Actor 与 Peer 信箱 | `yanxu_harness.tasks.peer_store`：`SqlitePeerMessagingMixin` / `MemoryPeerMessagingMixin`；`TaskStatus.WAITING_MESSAGE` / `PAUSED` |
| 分角色预算与多层治理 | `yanxu_harness.tasks.budgets`：`BudgetOwnerKind.ACTOR` / `actor_budget_owner`；`children.py` 祖先环检测、工具/预算单调收窄与父期限继承 |
| 因果事件信封与可见域 | `yanxu_harness.events`：`EVENT_SCHEMA_VERSION = 2`（兼容 v1）、`EventVisibility`（`public` / `private` / `host_only`）、`group_id` / `actor_id` / `causation_event_id` |
| 多 Agent 离线评测与防泄露 | `yanxu_harness.evals.multi_agent`（`run_scope_leak_probe`、`check_handoff_context_integrity`、`detect_deadlock_or_ping_pong`、`compare_multi_agent_replay`）；`yanxu_harness.testing.isolation`（`assert_no_scope_leak`、`check_blackboard_contract`） |

### 1.2 宿主 `yanxu-story` 既有底座（继续复用）

| 现有能力 | 当前位置 | 在新体系中的角色 |
| --- | --- | --- |
| 角色认知差与披露状态 | `backend/story_cognition_hints.py#compute_onstage_cognition_gaps` | 初始化每个角色 `ActorProfile` 对应的可见秘密与盲区 |
| 子任务视角与作用域门禁 | `backend/agent_child_scope.py#build_scope_fact` | 强制绑定 `scope="pov"` + `viewer_entity_id` + `story_position_id` |
| 资源账本快照 | `backend/story_resource_repository.py#project_entity_resources` | 校验角色动作提案是否违背已耗尽/受限资源 |
| 平行分支沙盒与上下文清单 | `backend/story_branch_sandbox.py#build_branch_context_manifest`、`backend/story_branch_sandbox.py#generate_read_only_branches` | 作为推演室开场上下文与分支对比入口 |
| 微节拍与文风编译器 | `backend/story_blueprint_rules.py#SCENE_BEAT_KINDS`、`backend/story_style_compiler.py#compile_style_rules` | 推演收敛输出载体与主 Agent 文学化执笔约束 |
| 三栏外壳与布局数学 | `frontend/src/shell/ProjectShell.tsx#ProjectShell`、`frontend/src/domain/layout.ts#LAYOUT` | 承载左轨、中工作面与可左右互换停靠的 `DocumentDock` |

---

## 2. 核心设计约束（工程护栏）

1. **只读推演，显式采纳**：推演室持久化在独立库 `<vault>/.storyide/simulations.sqlite3`（与 `backend/agent_goals.py` 的 `goals.sqlite3` 同模式），**绝不直接写入正典、蓝图或正文文件**；必须由作者点击「生成章节蓝图草案 / 送交主 Agent 执笔」后进入既有审阅流程。
2. **严格 `project_id` 隔离与无秘密落盘**：每个项目以 `namespace=project_id` 传入 `yanxu_harness` 的 `SqliteGroupStore`、`SqliteBlackboardStore` 与 `actor_budget_owner`；不跨项目读取，不将凭据写入推演库或事件载荷。
3. **显式不可用/超时/取消/未知状态**：任一角色 Actor 遇到模型超时、预算耗尽、`TurnCircuitBreaker` 熔断、坏 JSON 或中断时，必须如实暴露终态与错误原因，**绝不伪造推演成功**。
4. **运行时守卫同步登记**：一旦 `backend/**` 开始 `import yanxu_harness.groups`、`yanxu_harness.context.compartments` 等新模块，必须同步把它们加进 `backend/agent_runtime/harness_runtime.py#HARNESS_IMPORT_MODULES`（由 `tests/agent_runtime/test_harness_runtime_guard.py` 强制校验）。
5. **测试先行与小步闭环**：每个切片先写失败测试 → 最小实现 → 跑通聚焦测试与回归门禁；先用 `yanxu_harness.evals.multi_agent` 与确定性 stub provider 证明无泄露、无死锁、可重放。

---

## 3. 分阶段实施路线

### Phase 0：宿主推演室薄绑定层与独立持久化（Host Binding & Storage）

**目标**：建立 `yanxu-story` 侧的极薄元数据表与 `yanxu_harness` 0.8.0a1 组合存储装配，不再自建群组/回合/信箱引擎。

- **新增模块**：
  - `backend/story_simulation_rules.py`：纯函数叙事规则（角色阵容上限、从 `chapter` / `BranchContextManifest` 映射到 `ActorProfile`、动作/资源变更提案校验、收敛结果到 `SCENE_BEATS_MAX` 的映射）。
  - `backend/agent_simulations.py`：参照 `backend/agent_goals.py` 在 `<vault>/.storyide/simulations.sqlite3` 上装配：
    - `SqliteGroupStore.attach`（群组快照、回合记录、Handoff、人工干预）
    - `SqliteBlackboardStore`（共享舞台黑板 + 可见性策略 + `PrivateScratchpad`）
    - 宿主薄绑定表 `story_simulation_bindings`（仅保存 `project_id`, `group_id`, `chapter_id`, `source_sandbox_id`, `scene_goal`, `director_rules`, `adopted_draft_id`, `updated_at`）
- **守卫同步**：
  - 在 `backend/agent_runtime/harness_runtime.py#HARNESS_IMPORT_MODULES` 登记本阶段实际 import 的 `yanxu_harness` 新模块。
- **验证门禁**：
  - 新增 `tests/test_simulation_rules.py`、`tests/test_simulation_storage.py`：覆盖 `project_id` 命名空间隔离、黑板契约（调用 `yanxu_harness.testing.isolation.check_blackboard_contract`）、备份/独立回退安全。

---

### Phase 1：叙事拓扑驱动器与 HTTP/SSE 接入（Driver + POV Isolation + API）

**目标**：基于 `GroupDriver` + `ActorViewProjector` + `GroupController` 跑通「导演控场 + 多角色 POV 隔离博弈 + 作者随时插话/回滚」。

- **新增模块 `backend/agent_simulation_runner.py`**：
  - **视角隔离装配**：为每位角色型 Actor 绑定 `build_scope_fact`（`scope="pov"`, `viewer_entity_id=entity_id`, `story_position_id`）及 `CompartmentVisibilityPolicy`；每次请求 Provider 前强制经过 `ActorViewProjector.project_messages` 与 `filter_blackboard`。
  - **拓扑选择**：
    - `RouterTopology`（默认）：由导演 Agent 根据每轮结果动态决定下一位发言角色或提前收敛；
    - `RoundRobinTopology`：有序轮流对峙；
    - `FanoutGatherTopology`：并行暗骰（同时收集多位角色第一反应，再统一写入共享黑板）；
    - `HandoffTopology`：用于“推演组 → 执笔主 Agent”控制权移交。
  - **预算与熔断**：使用 `actor_budget_owner(project_id, group_id, actor_id)` 给每位角色配置局部请求额度，配合 `TurnCircuitBreaker` 防止话痨死循环。
  - **作者实时干预**：直接桥接 `GroupController` 的 `pause_actor`、`resume_actor`、`inject_moderator_message` 与 `rewind_to_turn`。
  - **资源与认知校验**：每轮角色发言通过 `project_entity_resources` 检查是否违规使用已耗尽资源；若越界则写入 `EventVisibility.HOST_ONLY` 告警供导演裁决。
- **HTTP & SSE 路由（`backend/http/routers/simulations.py`）**：
  - `POST /api/projects/{project_id}/simulations`（创建推演室，支持从章节或 `BranchSandboxPanel` 一键导入）
  - `POST /api/projects/{project_id}/simulations/{group_id}/step` / `run` / `pause` / `resume` / `interject` / `rewind` / `cancel`
  - `GET /api/projects/{project_id}/simulations/{group_id}/events`（投影 `EVENT_SCHEMA_VERSION = 2` 的 `public` 事件及按需授权的 `private` / `host_only` 诊断；严格过滤敏感载荷）
- **验证门禁**：
  - 新增 `tests/test_simulation_runner.py`：接入 `run_scope_leak_probe`（证明角色 A 绝不泄露角色 B 独占秘密）、`detect_deadlock_or_ping_pong`、`check_handoff_context_integrity` 与 `compare_multi_agent_replay`；覆盖取消传播、超时、坏输出显式失败态。

---

### Phase 2：推演收敛 → 蓝图节拍 → 主 Agent 执笔闭环

**目标**：把多轮博弈提炼成可审阅事件骨架，再由主 Agent 文学化重构为小说正文。

- **新增模块 `backend/story_simulation_convergence.py`**：
  - 导演 Agent 基于共享黑板与 `GroupTurnRecord` 输出结构化草案：
    - `scene_beats` 草案（含 `beat_kind`、`title`、`active_entity_id`、`subtext`、因果转折）
    - 建议披露的认知变化提案与资源增减提示（全部保持待审阅态，不直接改正典）
  - 通过 `HandoffTopology` / 蓝图工作副本接口对接既有流程（参考 `adoptBranchSandbox`），或预填至主 Agent `Composer`。
- **主 Agent 执笔桥接**：
  - 结合 `compile_style_rules` 注入统一叙事视角与文风约束，显式要求主 Agent **做文学化重构**（将博弈暗流与潜台词转化为小说散文，而非逐句照抄剧本对白）。
- **验证门禁**：
  - 新增 `tests/test_simulation_convergence.py`：验证收敛草案满足 `story_blueprint_rules` 预算校验、不直接改写正典表、Handoff 摘要 digest 完整。

---

### Phase 3：工作台 UI 布局升级（融合 Hermes Desktop 多 Agent 范式与长篇写作心流）

**目标**：解决当前 4 处结构性拥挤，同时为多 Agent 推演提供一等舞台。

1. **工作区模型扩展与左栏收纳（`frontend/src/domain/workspace.ts`、`frontend/src/components/ui/SidebarNav.tsx`）**：
   - `WorkspaceSection` 新增 `'stage'`（「推演剧场」），作为与 `task / story / graph / blueprint / delivery` 并列的一等工作面。
   - 保持单列 `240px` 主侧栏（避免双左栏在 `1280px` 下压垮分屏），将底部 `项目内容` 改为可折叠紧凑分区，为「对话 / 推演室」列表腾出可视高度；列表项区分单 Agent 对话与多 Agent 推演徽标及成员状态。
2. **消除「双侧栏嵌套」（`frontend/src/shell/ProjectShell.tsx`、`frontend/src/features/settings/SettingsPage.tsx`）**：
   - 进入 `设置` 或 `版本管理` 整页工作面时，自动临时折叠左侧 `SidebarNav`（退出时还原作者原本的折叠选择），把被双侧栏占掉的横向空间还给表单与 Diff 视图。
3. **右侧动态 Inspector 统一停靠（`frontend/src/shell/AgentWorkspace.tsx`、`frontend/src/shell/DocumentDock.tsx`）**：
   - 把当前堆叠在 `AgentWorkspace` 阅读列正上方的 `Agent 记忆`、`多目标任务`、`技术诊断` 改为**右侧检查抽屉**；
   - 已打开 `DocumentDock` 时在顶栏提供 `文稿 | 记忆与检查` 切换，同时把 `本章契约` 与预检清单折叠为单行胶囊，把首屏垂直空间还给正文。
4. **「推演剧场」一等 UI（新增 `frontend/src/features/simulation/`）**：
   - **顶部演员表（Cast Bar）**：展示各 Actor 状态（`idle | working | waiting_message | paused`）、分角色预算余量与认知视角标识；点击角色打开其 **Actor Overview**（被隔离的认知切片 + 私有笔记 `PrivateScratchpad` 预览）。
   - **中间剧场流（Stage Feed）**：基于 v2 因果事件渲染 `causation_event_id` 回复关系与 `visibility` 徽标（区分公共发言、私有内心独白、宿主告警与导演场记）；底部支持导演干预输入（注入突发事件、暂停/恢复单角色、回退到指定回合 `rewind_to_turn`）。
   - **右侧实时结算栏**：展示共享黑板 `BlackboardEntry` 快照、认知/资源变化建议与一键「提炼为章节蓝图节拍」「送交主 Agent 执笔」。
5. **蓝图页签化与桌面壳打磨（`frontend/src/features/blueprint/BlueprintWorkspace.tsx`、`desktop/src/main.js`）**：
   - 将 `BlueprintWorkspace` 当前纵向堆叠的 6 个大块拆成页内 Tab：`规划编辑 | 平行推演与沙盒 | 工作流与审稿`（风格对齐 `VersionWorkspace`），其中「平行推演与沙盒」可一键跳入「推演剧场」。
   - 桌面端（`desktop/src/main.js#createWindow`）默认窗口调整为 `1360×880`（避开 `1280px` 自动折叠临界线），macOS 评估启用 `titleBarStyle: 'hiddenInset'`。
- **验证门禁**：
  - `npm --prefix frontend run typecheck && npm --prefix frontend test && npm --prefix frontend run build`
  - 扩展 `frontend/browser-tests/` 验证 `1360px` / `1280px` / `390px` 无横向溢出、对比度达标、键盘无障碍可达。

---

### Phase 4：通用多 Agent 扩展（角色 Agent + 功能型专业 Agent 混排）

**目标**：充分发挥 `yanxu-harness 0.8.0a1` 通用能力，在推演室中支持与非角色型专业 Actor 混排：

- 混入 `analyst` / `critic` 类型 `ActorProfile`（如「逻辑/连续性审校员」「节奏/商业编辑」「世界观考据员」），各绑定独立模型档、只读/提案工具白名单与 `actor_budget_owner` 配额。
- 支持保存与复用团队预设模板（如「双雄对峙推演」「群像鸿门宴」「悬疑推理审校组」）。
- 将 `yanxu_harness.evals.multi_agent` 探针接入 CI / 回归脚本，持续监控泄露率、死锁率与回放一致性。

---

## 4. 推荐里程碑

1. **M1（后端最小闭环）**：完成 Phase 0 + Phase 1 + Phase 2 后端模块 + `HARNESS_IMPORT_MODULES` 登记，跑通 **2 角色 + 1 导演 → 收敛微节拍 → 主 Agent 执笔**，且 `run_scope_leak_probe` 为 `leak_rate == 0`。
2. **M2（工作台升级）**：完成 Phase 3 布局重构（双侧栏消解、右侧检查栏、蓝图 Tab 化）与独立「推演剧场」视图，通过前端全量单测与浏览器门禁。
3. **M3（通用协作与桌面端打磨）**：完成 Phase 4 专业 Agent 混排预设 + 桌面端 `1360×880` / macOS 顶栏融合。

---

## 5. 标准验证命令

```bash
# Harness 制品与运行时门禁
.venv/bin/python scripts/build_harness_wheel.py --verify
.venv/bin/python -m pytest -q tests/test_harness_artifact_lock.py tests/test_harness_080_artifact.py tests/agent_runtime/test_harness_runtime_guard.py

# 后端回归
.venv/bin/python -m pytest -q tests/test_story_state.py tests/test_story_api.py
.venv/bin/python -m pytest -q

# 前端类型、单测、构建与浏览器门禁
npm --prefix frontend run typecheck && npm --prefix frontend test && npm --prefix frontend run build
npm --prefix frontend run test:browser

# 文档锚点检查
.venv/bin/python scripts/docs_anchor_check.py docs/superpowers/plans/2026-12-22-experimental-multi-agent-simulation-and-ui-plan.md
```
