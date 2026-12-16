# vendor/harness：独立 Yanxu Harness 正式发行物

Yanxu 的构建与运行使用这里的固定 wheel；`packages/agent-harness/` 仍为历史冻结副本，不是构建来源。
分发名 `yanxu-harness`，导入名 `yanxu_harness`。`0.6.0a1` 是当前已公开发行的版本：
PyPI 正式索引与 GitHub prerelease 都能核对到同一份字节。

| 项 | 值 |
| --- | --- |
| 版本 | `0.6.0a1` |
| wheel | `yanxu_harness-0.6.0a1-py3-none-any.whl`（778802 bytes） |
| wheel SHA256 | `2e62d146c5c0e5033b169a86da2be5a3c3f01604cd06a0ed470ad21bbb978a25` |
| 来源仓库 | `https://github.com/SZWzz/yanxu-harness` |
| 发行标签 | `v0.6.0a1`（annotated tag `e92f2d5b`）→ 构建提交 `62ecf79500856156fb0dc6c119679e33ff14f48f`，构建时工作树干净 |
| PyPI | `https://pypi.org/simple/`，`0.6.0a1` 上传于 2026-12-14T15:49:30Z |
| GitHub Release | `https://github.com/SZWzz/yanxu-harness/releases/tag/v0.6.0a1`（prerelease） |
| sdist（未随宿主仓库提供） | `yanxu_harness-0.6.0a1.tar.gz`，1870836 bytes；SHA256 `d04904c0ca8a1dc6afdfe76404cd7a18cd3a221040cf0b8f0bb9bfc2d76e6617` |

版本、文件名、digest 与提交 pin 独立放在 `scripts/harness_artifact_pins.py`。
`requirements.txt`、`pyproject.toml`（基础与 `[mcp]` extra）、`requirements-mcp.txt`、
`requirements-mcp.lock` 和运行时守卫共同锁定 `0.6.0a1`；安装入口 `scripts/build_harness_wheel.py`
只校验和投放这份 wheel，不从旧源码重新构建，也不现场打包另一份同版本文件。

## 来源与核验（三个层次，不能互相代替）

1. **上游发行方**：本目录的 `verification-report.md` 来自发布工作流
   [49324901193](https://github.com/SZWzz/yanxu-harness/actions/runs/49324901193) 的
   `pypi-verification` artifact；报告声明 wheel/sdist 在无索引访问下构建，装进源码树外的临时
   环境后 import 解析到该环境的 site-packages，构建提交为 `62ecf795…`。`pypi-install-smoke.md`
   是宿主侧从正式 PyPI 安装同一版本的记录。
2. **索引一致性**：本轮实施从 `https://pypi.org/pypi/yanxu-harness/0.6.0a1/json` 取
   wheel/sdist 地址与 digest，与工作流 `SHA256SUMS` 和上面 pin 三方一致后，才替换本目录字节。
3. **宿主侧**：`tests/test_harness_artifact_lock.py`、`tests/test_harness_060_artifact.py`、
   `tests/agent_runtime/test_harness_runtime_guard.py` 与
   `scripts/ha01_harness_install_proof.py` 在**本仓库**的树上再验一遍：树外离线安装、
   模块身份、版本/符号守卫、依赖声明同版。这些门不代替上游发布矩阵，也不代表其他平台已通过。

## 与 0.5.0a1 的差别（本目录只保留当前发行物）

`0.5.0a1` 的 wheel 与当时的来源材料已移到（未跟踪的）
`build/harness-0.6.0a1/previous-vendor/`，历史数字仍留在
`docs/implementation/harness-0.5.0a1-*` 与其验收记录里，原版本与原归属不改。

0.6.0a1 新增可选的 `yanxu_harness.goals`（每会话一个持久目标与有界轮次）、goal 工具与
`GoalControlPolicy`。换 wheel **不会**自动把 goals 接进宿主的 Agent 产品流程：是否暴露目标、
如何存目标和如何展示轮次仍属于宿主产品决策。既有 Run/Task/Plan 持久格式未变，不导入
`yanxu_harness.goals` 的路径与 0.5.0a1 行为一致。

`LICENSE`、`LICENSES/` 与 `THIRD_PARTY_NOTICES.md` 保留 MIT 许可及 pi 来源声明（与 wheel 内
`dist-info/licenses/` 逐字节相同）；`SHA256SUMS` 覆盖本目录其余文件。
用 `shasum -a 256 -c SHA256SUMS` 校验。

更新时：先按 §1 核对新发行物的正式来源与 digest，再同步 wheel、pin、依赖、运行时版本守卫和来源材料，
重新生成完整性清单；最后运行固定制品、宿主合同、安装证明与恢复测试。
