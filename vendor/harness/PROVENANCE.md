# vendor/harness：独立 Yanxu Harness 正式发行物

Yanxu 的构建与运行使用这里的固定 wheel；`packages/agent-harness/` 仍为历史冻结副本，不是构建来源。
分发名 `yanxu-harness`，导入名 `yanxu_harness`。`0.8.0a1` 是当前已公开发行的版本：
PyPI 正式索引与 GitHub prerelease 可核对到同一版本。

| 项 | 值 |
| --- | --- |
| 版本 | `0.8.0a1` |
| wheel | `yanxu_harness-0.8.0a1-py3-none-any.whl`（828148 bytes） |
| wheel SHA256 | `56d4f266f1a826b7873c1849fae3c1b5bb643d30385a6afeb63f0e4a1fe4ceac` |
| 来源仓库 | `https://github.com/SZWzz/yanxu-harness` |
| 发行标签 | `v0.8.0a1`（annotated tag `9a5ba037`）→ 构建提交 `792ac0d31ba9fa15e6cfd903fcbde5a3f986ea17` |
| PyPI | `https://pypi.org/simple/`，`0.8.0a1` 上传于 2026-12-22T08:31:20Z |
| GitHub Release | `https://github.com/SZWzz/yanxu-harness/releases/tag/v0.8.0a1`（prerelease） |
| sdist（未随宿主仓库提供） | `yanxu_harness-0.8.0a1.tar.gz`，1952099 bytes；SHA256 `2063170c9cf40c3565e905ca73aec4ca0d6dc88639c0a48eb001d78385748802` |

版本、文件名、digest 与提交 pin 独立放在 `scripts/harness_artifact_pins.py`。
`requirements.txt`、`pyproject.toml`（基础与 `[mcp]` extra）、`requirements-mcp.txt`、
`requirements-mcp.lock` 和运行时守卫共同锁定 `0.8.0a1`；安装入口 `scripts/build_harness_wheel.py`
只校验和投放这份 wheel，不从旧源码重新构建，也不现场打包另一份同版本文件。

## 来源与核验

1. **PyPI 正式索引**：本轮从 `https://pypi.org/pypi/yanxu-harness/0.8.0a1/json` 获取官方 wheel
   地址、字节数与 SHA-256，下载后本地校验通过（`828148` bytes，SHA-256 一致）。
2. **源码标签核对**：本地独立仓库 `/Volumes/etx/coding/yanxu_harness` 的 annotated tag
   `v0.8.0a1`（`9a5ba03781a5f15ec9b3e2a979df81dfc65b59ca`）指向提交
   `792ac0d31ba9fa15e6cfd903fcbde5a3f986ea17`。
3. **宿主侧门禁**：`tests/test_harness_artifact_lock.py`、`tests/test_harness_080_artifact.py`、
   `tests/agent_runtime/test_harness_runtime_guard.py`、`scripts/build_harness_wheel.py --verify`
   与 `scripts/ha01_harness_install_proof.py` 在本仓库上核对离线安装、模块身份、版本/符号守卫和依赖声明同版。

## 与 0.6.0a1 的差别（本目录只保留当前发行物）

`0.6.0a1` 的 wheel 与来源材料已备份至（未跟踪的）`build/harness-0.8.0a1/previous-vendor/`。

`0.8.0a1` 相对 `0.6.0a1` 新增：
- 因果事件信封 `EVENT_SCHEMA_VERSION = 2`（`SUPPORTED_EVENT_VERSIONS = (1, 2)`），含 `EventVisibility`、`group_id`、`actor_id`、`causation_event_id`；
- 通用隔舱/黑板与视图投影 `yanxu_harness.context.compartments`；
- 对等信箱与常驻 Actor 调度 `yanxu_harness.tasks.peer_store`、`TaskStatus.WAITING_MESSAGE` / `PAUSED`、`BudgetOwnerKind.ACTOR`；
- 受控多层子任务治理（`children.py` 祖先环检测、工具/预算单调收窄、父期限继承）；
- 动态协作拓扑子包 `yanxu_harness.groups`（`RoundRobin` / `Router` / `FanoutGather` / `Handoff`、群组级干预与持久化）；
- 多 Agent 评测 `yanxu_harness.evals.multi_agent` 与隔离泄露探针 `yanxu_harness.testing.isolation`。

`LICENSE`、`LICENSES/` 与 `THIRD_PARTY_NOTICES.md` 保留 MIT 许可及 pi 来源声明（与 wheel 内
`dist-info/licenses/` 逐字节相同）；`SHA256SUMS` 覆盖本目录其余文件。
用 `shasum -a 256 -c SHA256SUMS` 校验。
