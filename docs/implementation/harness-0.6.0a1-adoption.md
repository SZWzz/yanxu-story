# Harness 0.6.0a1 接入记录（M1：发行物、pin 与运行时守卫）

日期：2026-12-15。范围：把宿主消费的 `yanxu-harness` 从 `0.5.0a1` 升到已发布的
`0.6.0a1`，并保持既有 Agent 路径不变。**本轮不把新的 `goals` 能力接进产品流程**；
它已随发行物可用，但目标存储、工具暴露、API/UI 与产品语义仍属于后续 M2 决策。

## 1. 发行物

| 项 | 值 |
| --- | --- |
| 版本 | `0.6.0a1` |
| wheel | `yanxu_harness-0.6.0a1-py3-none-any.whl`（778802 bytes） |
| wheel SHA256 | `2e62d146c5c0e5033b169a86da2be5a3c3f01604cd06a0ed470ad21bbb978a25` |
| 来源 | PyPI `0.6.0a1`，tag `v0.6.0a1`（annotated tag `e92f2d5b`）→ 提交 `62ecf79500856156fb0dc6c119679e33ff14f48f`，构建时工作树干净 |
| sdist（不随宿主仓库提供） | `yanxu_harness-0.6.0a1.tar.gz`，1870836 bytes；SHA256 `d04904c0ca8a1dc6afdfe76404cd7a18cd3a221040cf0b8f0bb9bfc2d76e6617` |
| 上游验证 | 发布工作流 [49324901193](https://github.com/SZWzz/yanxu-harness/actions/runs/49324901193)；跨平台矩阵 [49324738381](https://github.com/SZWzz/yanxu-harness/actions/runs/49324738381) |

`vendor/harness/` 只保留这一份 wheel；`0.5.0a1` 的 wheel 与来源材料移到未跟踪的
`build/harness-0.6.0a1/previous-vendor/`。`source.json`、`PROVENANCE.md`、`SHA256SUMS`、
`verification-report.md` 与 `pypi-install-smoke.md` 同版更新。

## 2. 变更

- `scripts/harness_artifact_pins.py`：版本、文件名、wheel digest、来源提交。
- `backend/agent_runtime/harness_runtime.py`：`HARNESS_REQUIRED_VERSION` 与修法提示。
- `pyproject.toml`（基础与 `[mcp]` extra）、`requirements.txt`、`requirements-mcp.txt`、
  `requirements-mcp.lock`：同版同 digest。
- `tests/test_harness_050_artifact.py` → `tests/test_harness_060_artifact.py`：断言写死 0.6.0a1
  的正式发行事实，并额外拒绝声明里残留 `==0.5.0a1`。
- `tests/agent_runtime/test_harness_runtime_guard.py`、`tests/test_harness_startup_readiness.py`、
  `tests/test_harness_runtime_http_error.py`：版本期望与诊断样例同步。
- 宿主 `.venv` 从 vendored wheel 离线重装为 `0.6.0a1`；`yanxu_harness.goals` 可导入，但宿主
  代码尚未 import 它，因此 `HARNESS_IMPORT_MODULES` 本轮不新增条目。

## 3. 验证

| 检查 | 实际结果 |
| --- | --- |
| `scripts/build_harness_wheel.py --verify` | verified `yanxu_harness-0.6.0a1-py3-none-any.whl` sha256 `2e62d146…978a25` |
| `tests/test_harness_artifact_lock.py`、`tests/test_harness_060_artifact.py`、运行时守卫与启动/HTTP 诊断 | **33 passed** |
| `tests/agent_runtime` + `tests/test_agent_core_boundaries.py` | **1323 passed, 1 skipped** |
| `tests/agent_core`、`tests/test_h50_*.py`、`tests/test_harness_*.py`、`tests/test_agent_tool_*.py`、`tests/test_agent_core_contract_map.py` | **483 passed** |
| `scripts/ha01_harness_install_proof.py` | `failed: 0`；版本 `0.6.0a1`、模块 29、符号 20 |
| `scripts/ha00_harness_contract_probe.py` | exit 0，`version: 0.6.0a1` |
| `ruff check`（本轮改动文件） | All checks passed |
| 全量 `pytest -q` | **5907 passed, 21 skipped, 1 xfailed**；唯一失败是 `test_dockerfile_only_copies_files_a_clean_checkout_has`，因为新 wheel 尚未加入 git 索引；`git add vendor/harness/yanxu_harness-0.6.0a1-py3-none-any.whl` 后该单测复跑 **1 passed** |

未调用真实付费模型；脚本化 provider 与宿主测试只证明宿主契约，不证明真实模型任务质量。
桌面安装器里的 sidecar 是既有构建产物，不因换 wheel 自动更新；需要时按桌面发布流程重建。

提交前必须把 `vendor/harness/yanxu_harness-0.6.0a1-py3-none-any.whl`、新的
`tests/test_harness_060_artifact.py` 与 0.6 pin/依赖改动一起入库；只提交 pin 而不提交 wheel
会让“清洁检出”守卫和离线安装同时失败。本轮为不干扰作者已暂存的工作，未把适配改动加入索引。

## 4. 回退

把 `scripts/harness_artifact_pins.py`、依赖声明、运行时守卫与 `vendor/harness/` 回到
`0.5.0a1`，再离线重装该 wheel。Goal 表（如果未来启用）是独立文件/端口，不参与本轮迁移；
回退旧 wheel 时旧运行时不会读取它。

## 5. 后续（M2，未做）

- 目标存储：在宿主既有 SQLite 控制库上实现 `GoalStore`，或使用参考 `SqliteGoalStore` 并纳入备份。
- 目标工具：在宿主 `agent_tool_registry` / exposure manifest 内新增 `create_goal` /
  `get_goal` / `update_goal`，handler 调 `GoalService`；不要把参考定义绕过宿主目录直接塞给模型。
- 策略：`GoalControlPolicy` 只放行目标控制写，业务写仍走宿主审批；严格部署可用
  `allow_writes=False` 验收“update_goal → suspended → 批准 → resume”。
- 驱动：会话级 `GoalDriver` + `HarnessRoundLauncher`，显式调用，不启动后台守护进程；
  每轮预算与 `max_rounds` 进入现有计量。
- API/UI：目标创建/读取/暂停/恢复/取消/驱动端点与面板；跨进程恢复、轮数上限、取消与
  备份恢复验收。

## 6. M2 产品接入进度（2026-12-15）

已完成第一刀，行为仍由作者显式控制：

- **存储**：`backend/agent_goals.py` 在 `<vault>/.storyide/goals.sqlite3` 打开参考
  `SqliteGoalStore`；每个 runtime 缓存一个 `GoalService`。没有改 Story SQLite schema，
  goal 文件独立备份/回退。
- **工具**：`agent_tool_registry` 暴露 `get_goal` / `create_goal` / `update_goal`，
  handler 在 `backend/agent_tool_goals.py`，身份来自 `AgentToolContext`
  （project_id / session_id），不接受模型传入的 namespace/session。`create_goal` 与
  `update_goal` 是 `write`、不要求故事审批；`get_goal` 是 read。
- **API**：
  - `GET /api/agent/sessions/{id}/goal`
  - `POST /api/agent/sessions/{id}/goal`（objective, max_rounds）
  - `POST /api/agent/sessions/{id}/goal/action`（edit/pause/resume/complete/blocked/cancel）
- **UI**：Agent 页“更多 → 目标模式”打开 `GoalPanel`，可创建、查看轮次、暂停/继续/完成/取消；
  默认不建 goal，单轮问答不经过它。
- **策略**：goal 写工具不复用故事审批，但仍是显式工具调用；目标完成目前不自动等于证据通过，
  UI 文案保留“完成”是作者声明。

第二轮（driver）：

- `backend/agent_goal_launcher.py` 实现宿主 `RoundLauncher`：一轮 goal 走一次正常的
  `AgentService.start_message_submission`，复用现有 turn、工具、审批、预算与持久化；
  不启动后台守护。
- `POST /api/agent/sessions/{id}/goal/drive` 显式调用 `GoalDriver.drive`，默认一轮、
  最多 8 轮；返回 stop、rounds_started 与最新 goal。
- UI 的“推进一轮”按钮调用同一端点；暂停/恢复后不会自动续跑，必须再点推进。
- `tests/test_agent_goal_driver.py` 用真实 GoalService + fake app turn 验证
  begin_round / settle_round / 轮次提示。

证据门槛（第三轮）：

- `backend/agent_goal_evidence.py`：`<vault>/.storyide/goal_evidence.sqlite3`，
  kinds=`test|command|file|author_confirmation|note`，与 goal 文件分开备份。
- `POST /api/agent/sessions/{id}/goal/evidence` 记录证据；
  `GET /goal` 返回 `evidence`；GoalPanel 展示证据列表。
- `complete` 必须至少有一条证据，或作者在面板确认（`confirm=true`，写入
  `author_confirmation`）；没有就返回 409 `goal_evidence_required`。
- 模型的 `update_goal` 不能执行 `complete`/`cancel`，返回
  `goal_completion_requires_author`；完成/取消只由作者端点执行。

仍未完成：

- `GoalControlPolicy` 与宿主写审批的严格对齐：宿主目前用工具目录 `requires_approval=True`
  拦住 `create_goal`/`update_goal`，没有直接挂 harness 的 policy wrapper；
- 真实模型/provider 的 goal 轮次 E2E（脚本化测试只证明宿主契约）；
- 跨进程恢复、取消、`max_rounds` 验收；
- 真实 provider 的 goal 轮次尚未跑；`tests/test_agent_goal_e2e.py` 用真实
  `AgentService` + 脚本化 provider 跑通一轮，只证明宿主契约；
- 备份已完成：`create_story_backup` 把 `.storyide/goals.sqlite3` 与
  `goal_evidence.sqlite3` 按 `project_id` 裁剪后写入 `goals/`，恢复时写回
  `.storyide/`；`tests/test_goal_backup.py` 验证其他项目的目标不会进入备份。

验证：`tests/test_agent_goals.py`、`tests/test_agent_goals_api.py`、tool registry/scope、
`GoalPanel.test.tsx`、shell 测试通过；前端 typecheck/build 通过。

## 7. DSH GoalBar 的 UI 移植（2026-12-15）

调研对象：当前 DSH 的 `@deepseek-ai/dsh-client-ui-goal`。

DSH 的形态是**输入框上方的固定条带**（`conversation.input.dock`），不是独立面板：

- 左侧 goal glyph + 阶段标签；
- 中间截断的 objective；
- 右侧动作按 `edit → clear → pause/resume` 排列；
- active 且 armed 显示暂停，active-but-disarmed / paused / blocked 显示恢复；
- 目标创建不在条带上，走 `/goal` 命令；完成由模型/goal 工具声明；
- 没有轮次、证据、作者确认的概念。

砚叙移植后（`frontend/src/features/agent/GoalBar.tsx`）：

- 同样位于 composer 上方，仅在 `active/paused/blocked` 时显示；
- 保留 DSH 的动作顺序：编辑（行内多行）、清除（映射为 `cancel`）、暂停/恢复；
- 阶段文案沿用：“进行中的目标 / 已暂停的目标 / 受阻的目标”；
- 新增“目标详情”入口，打开砚叙自己的 `GoalPanel`，因为砚叙比 DSH 多：
  - 一轮一次显式“推进一轮”；
  - 完成必须证据或作者确认；
  - 模型不能 complete/cancel。
- Composer 的 `/` 菜单新增 `/goal · 开启目标模式`；因为砚叙没有 DSH 的命令解析器，它打开
  目标面板，而不是直接把 `/goal <text>` 当命令执行。
- DSH 的 `active-but-disarmed` 在砚叙对应“暂停后再由作者显式推进”；不自动续跑，因此没有
  单独的 disarmed 标签。

未移植：DSH 的 `/goal` 命令输入气泡（`Command input`）、`/goal` 命令解析本身、以及
DSH 的 armed 激活 RPC。砚叙用独立 `/goal` 菜单入口 + 作者点击驱动等价替代。
