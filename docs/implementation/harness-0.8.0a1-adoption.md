# Harness 0.8.0a1 接入记录（发行物、pin 与运行时守卫）

日期：2026-12-22。分支：`实验性多-agent`。  
范围：将宿主消费的 `yanxu-harness` 从 `0.6.0a1` 升级到已发布的 `0.8.0a1`，完成 pin、依赖声明、运行时守卫、制品测试与离线重装适配；**本轮不改动原有单 Agent 产品流程，也不篡改工作区既有的未提交业务改动**。

## 1. 发行物

| 项 | 值 |
| --- | --- |
| 版本 | `0.8.0a1` |
| wheel | `yanxu_harness-0.8.0a1-py3-none-any.whl`（828148 bytes，162 entries） |
| wheel SHA256 | `56d4f266f1a826b7873c1849fae3c1b5bb643d30385a6afeb63f0e4a1fe4ceac` |
| 来源 | PyPI `0.8.0a1`（`2026-12-22T08:31:20Z`），tag `v0.8.0a1`（`9a5ba03781a5f15ec9b3e2a979df81dfc65b59ca`）→ 提交 `792ac0d31ba9fa15e6cfd903fcbde5a3f986ea17` |
| sdist（仅核对元数据，不随宿主仓库提供） | `yanxu_harness-0.8.0a1.tar.gz`，1952099 bytes；SHA256 `2063170c9cf40c3565e905ca73aec4ca0d6dc88639c0a48eb001d78385748802` |
| GitHub Release | `https://github.com/SZWzz/yanxu-harness/releases/tag/v0.8.0a1`（prerelease） |

`0.6.0a1` 的 wheel 与来源材料已备份到未跟踪的 `build/harness-0.8.0a1/previous-vendor/`。

## 2. 兼容性与适配变更

`0.8.0a1` 相对 `0.6.0a1` **保持向后兼容**（`SUPPORTED_EVENT_VERSIONS = (1, 2)`，因果字段为可选元数据，新增 `groups` / `compartments` / `peer_store` 均采用独立组合存储，基础安装仍零第三方无条件依赖）。因此宿主既有运行时代码无需做破坏性改写。

本轮变更清单：
- `vendor/harness/`：替换为 `yanxu_harness-0.8.0a1-py3-none-any.whl`，同步更新 `source.json`、`PROVENANCE.md`、`verification-report.md`、`pypi-install-smoke.md` 与 `SHA256SUMS`。
- `scripts/harness_artifact_pins.py`：版本、文件名、wheel SHA-256、来源提交更新为 `0.8.0a1`。
- `backend/agent_runtime/harness_runtime.py`：`HARNESS_REQUIRED_VERSION` 与 `HARNESS_REPAIR_HINT` 抬升到 `0.8.0a1`。
- `pyproject.toml`（基础与 `[mcp]` extra）、`requirements.txt`、`requirements-mcp.txt`、`requirements-mcp.lock`：同步锁定 `0.8.0a1` 与新 wheel digest（`mcp==2.3.0` 未变）。
- `tests/test_harness_060_artifact.py` → `tests/test_harness_080_artifact.py`：锁定 `0.8.0a1` 正式发行事实，并验证 `yanxu_harness.groups`、`context.compartments`、`tasks.peer_store`、`evals.multi_agent`、`testing.isolation` 可从 `site-packages` 正常导入。
- `tests/agent_runtime/test_harness_runtime_guard.py`：版本断言同步为 `0.8.0a1`。
- 项目 `.venv` 通过 `pip install --no-index --no-deps --force-reinstall vendor/harness/yanxu_harness-0.8.0a1-py3-none-any.whl` 离线完成升级。

> 注：按 `tests/agent_runtime/test_harness_runtime_guard.py` 规则，`HARNESS_IMPORT_MODULES` 仅登记 `backend/**` 实际 import 的模块；后续在多 Agent 推演适配中实际接入 `yanxu_harness.groups` 等新模块时同步登记。

## 3. 验证结果

| 检查 | 结果 |
| --- | --- |
| `cd vendor/harness && shasum -a 256 -c SHA256SUMS` | 8 项全部 `OK` |
| `.venv/bin/python scripts/build_harness_wheel.py --verify` | `verified yanxu_harness-0.8.0a1-py3-none-any.whl sha256=56d4f266…e4ceac (version 0.8.0a1)` |
| `.venv/bin/python -m pytest -q tests/test_harness_artifact_lock.py tests/test_harness_080_artifact.py tests/agent_runtime/test_harness_runtime_guard.py tests/test_harness_startup_readiness.py tests/test_harness_runtime_http_error.py tests/test_harness_adoption_migration_rehearsal.py` | **40 passed** |
| `.venv/bin/python scripts/ha01_harness_install_proof.py` | **`failed: 0`**（`0.8.0a1 / 模块 31 / 符号 20`） |
| `.venv/bin/python scripts/ha00_harness_contract_probe.py` | exit 0，`version: 0.8.0a1`，`missing: []` |
| `.venv/bin/python -m pytest -q tests/agent_runtime tests/agent_core tests/test_agent_core_boundaries.py tests/test_h50_*.py tests/test_agent_tool_*.py tests/test_agent_core_contract_map.py tests/test_release_paths.py` | **1886 passed, 1 skipped, 8 failed**（均与 0.8.0a1 升级无关，见下方说明） |

8 项非 Harness 升级导致的失败说明：
- `tests/agent_runtime/test_skill_goal_routing.py::test_goal_profiles_and_capabilities_preserve_catalog_invariants` 与 `tests/agent_runtime/test_tool_routing_catalog.py::test_routing_catalog_has_unique_ids_and_acyclic_dependencies`：工作区既有未跟踪文件 `backend/agent_tool_style.py` 中 `stage_style_profile` 未声明 `side_effects`（`non-read tool stage_style_profile must declare side effects`）。
- `tests/agent_runtime/test_read_first_batch_readiness.py`（5 项）：工作区既有 `agent_tool_routing.py` / `agent_tool_style.py` 改动导致 `12_000` 小窗口下 `list_story_relationships` 被挤出曝光集合。
- `tests/test_release_paths.py::test_dockerfile_only_copies_files_a_clean_checkout_has`：包含 7 个工作区原有未跟踪文件及本次尚未 `git add` 的 `vendor/harness/yanxu_harness-0.8.0a1-py3-none-any.whl`。

## 4. 后续

`yanxu-harness 0.8.0a1` 已就绪，下一步可基于 [2026-12-22-experimental-multi-agent-simulation-and-ui-plan.md](../superpowers/plans/2026-12-22-experimental-multi-agent-simulation-and-ui-plan.md) 直接使用 `yanxu_harness.groups`、`yanxu_harness.context.compartments`、`yanxu_harness.tasks.peer_store`、`BudgetOwnerKind.ACTOR` 和 `EventVisibility` 推进多角色推演引擎实现。提交前请将新 wheel 与 `tests/test_harness_080_artifact.py` 等改动一并加入 Git 索引。
