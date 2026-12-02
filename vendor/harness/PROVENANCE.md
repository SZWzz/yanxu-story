# vendor/harness：独立 Yanxu Harness 正式发行物

Yanxu 的构建与运行使用这里的固定 wheel；`packages/agent-harness/` 仍为历史冻结副本，不是构建来源。
分发名 `yanxu-harness`，导入名 `yanxu_harness`。`0.5.0a1` 是本项目接的第一个**已公开发行**的版本：
PyPI 正式索引与 GitHub prerelease 都能核对到同一份字节。

| 项 | 值 |
| --- | --- |
| 版本 | `0.5.0a1` |
| wheel | `yanxu_harness-0.5.0a1-py3-none-any.whl`（749530 bytes） |
| wheel SHA256 | `7628bdf6d6133855289d616f1b07ed4e2257a0b80d24248b5536fe5a2efad5ee` |
| 来源仓库 | `https://github.com/SZWzz/yanxu-harness` |
| 发行标签 | `v0.5.0a1`（annotated tag `ed0d1a49`）→ 构建提交 `c6f8dca24b435c3ee7bab5802c3b1a02b7b0f712`，构建时工作树干净 |
| PyPI | `https://pypi.org/simple/`，`0.5.0a1` 上传于 2026-10-30T02:39:48Z |
| GitHub Release | `https://github.com/SZWzz/yanxu-harness/releases/tag/v0.5.0a1`（prerelease） |
| sdist（未随宿主仓库提供） | `yanxu_harness-0.5.0a1.tar.gz`，1810527 bytes；SHA256 `6ccf0a924de1a918045691f0323c2677a224fc12aace35a9bdbc3fd2451826cb` |

版本、文件名、digest 与提交 pin 独立放在 `scripts/harness_artifact_pins.py`。
`requirements.txt`、`pyproject.toml`（基础与 `[mcp]` extra）、`requirements-mcp.txt`、
`requirements-mcp.lock` 和运行时守卫共同锁定 `0.5.0a1`；安装入口 `scripts/build_harness_wheel.py`
只校验和投放这份 wheel，不从旧源码重新构建，也不现场打包另一份同版本文件。

## 来源与核验（三个层次，不能互相代替）

1. **上游发行方**：本目录的 `verification-report.md` 与 `pypi-install-smoke.md` 是 GitHub Release
   `v0.5.0a1` 页面的原始附件（逐字节下载，摘要记录在 `source.json`）。报告声明：wheel/sdist 在
   无索引访问下构建，装进源码树外的临时环境后 import 解析到该环境的 site-packages；发行说明里
   Python 3.12 / Linux x86_64 实跑，其他解释器与平台按其 `docs/verification.md` 另行记录。
2. **索引一致性**：本轮实施从 `https://pypi.org/pypi/yanxu-harness/json` 取 `0.5.0a1` 的
   wheel/sdist 地址与 digest，与 Release 页 `SHA256SUMS` 和上面 pin 三方一致后，才替换本目录字节。
3. **宿主侧**：`scripts/ha00_harness_contract_probe.py`、`scripts/ha01_harness_install_proof.py`、
   `tests/test_harness_artifact_lock.py`、`tests/test_harness_050_artifact.py` 与
   `tests/agent_runtime/test_harness_runtime_guard.py` 在**本仓库**的树上再验一遍：树外离线安装、
   模块身份、版本/符号守卫、依赖声明同版。这些门不代替上游发布矩阵，也不代表其他平台已通过。

## 与 0.3.0a1 的差别（本目录只保留当前发行物）

`0.3.0a1` 的 wheel 与当时的来源材料已移到（未跟踪的）`build/harness-0.5.0a1/previous-vendor/`，
历史数字仍留在 `docs/implementation/harness-0.3.0a1-adoption.md` 与其验收记录里，原版本与原归属不改。
0.4 起新增的扩展装配、0.5 新增的 Plan/执行绑定/typed 预算/Step context/关联诊断**不会**因为换了
wheel 就自动生效：宿主需要 H50-03 起的接入（见 `docs/implementation/harness-0.5.0a1-progress.md`）。

`LICENSE`、`LICENSES/` 与 `THIRD_PARTY_NOTICES.md` 保留 MIT 许可及 pi 来源声明（与 wheel 内
`dist-info/licenses/` 逐字节相同）；`SHA256SUMS` 覆盖本目录其余文件。
用 `shasum -a 256 -c SHA256SUMS` 校验。

更新时：先按 §1 核对新发行物的正式来源与 digest，再同步 wheel、pin、依赖、运行时版本守卫和来源材料，
重新生成完整性清单；最后运行固定制品、宿主合同、安装证明与恢复测试。
