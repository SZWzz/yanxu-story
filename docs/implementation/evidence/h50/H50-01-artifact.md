# H50-01 正式制品与依赖升级（0.3.0a1 → 0.5.0a1）

所有命令在 `<REPO>` 下执行，使用 `.venv/bin/python`（3.12.13）。
没有修改 `packages/agent-harness/`（冻结参考），没有现场重建 wheel，没有改 `site-packages` 源码。

## 来源核对（三方一致后才换字节）

| 来源 | 事实 |
| --- | --- |
| PyPI JSON `https://pypi.org/pypi/yanxu-harness/json` | `info.version = 0.5.0a1`；wheel 749530 bytes / sha256 `7628bdf6…ad5ee`，上传 `2026-10-30T02:39:48Z`；sdist 1810527 bytes / sha256 `6ccf0a92…1826cb` |
| GitHub Release `v0.5.0a1`（prerelease）资产 `SHA256SUMS` | 同一对 digest（wheel/sdist） |
| annotated tag `v0.5.0a1`（`ed0d1a49…`）→ commit | `c6f8dca24b435c3ee7bab5802c3b1a02b7b0f712`，与方案 §1 一致 |
| Release 附件 `verification-report.md` | 声明 Python 3.12.15 / Linux x86_64 构建，构建时工作树干净；未声明其他平台 |

下载后本地复核：

```sh
shasum -a 256 -b /tmp/h50/artifacts/*
# 7628bdf6d6133855289d616f1b07ed4e2257a0b80d24248b5536fe5a2efad5ee  yanxu_harness-0.5.0a1-py3-none-any.whl
# 6ccf0a924de1a918045691f0323c2677a224fc12aace35a9bdbc3fd2451826cb  yanxu_harness-0.5.0a1.tar.gz
```

## RED（换包之前先让新事实红）

新增 `tests/test_harness_050_artifact.py`（固定正式发行事实，而非"pin 与别处相等"）：

```sh
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_harness_050_artifact.py
# 8 failed in 0.09s
```

失败点覆盖：pin 版本/digest/来源提交、vendor 字节、source.json/SHA256SUMS/PROVENANCE、
基础与 MCP 依赖、wheel METADATA（基础安装无无条件依赖 + `mcp==2.3.0` extra）、
已安装发行物与导入来源、运行时守卫、旧版本残留。

## 变更

| 位置 | 变化 |
| --- | --- |
| `vendor/harness/` | 换成 `yanxu_harness-0.5.0a1-py3-none-any.whl`；旧 0.3.0a1 制品与材料移到未跟踪的 `build/harness-0.5.0a1/previous-vendor/`；`source.json` 记录 PyPI URL/字节/digest/上传时间/tag；`verification-report.md`、`pypi-install-smoke.md` 是 Release 页附件原字节；`mcp-gate-report.json`、`r5-installed-wheel.json`（0.3.0a1 专属）移出，避免冒充新版本证据；`SHA256SUMS` 重新生成（8 项全 OK） |
| `scripts/harness_artifact_pins.py` | 版本 `0.5.0a1`、wheel digest、来源提交 `c6f8dca` |
| `requirements.txt` / `pyproject.toml`（基础与 `[mcp]` extra）/ `requirements-mcp.txt` / `requirements-mcp.lock` | 同版 `0.5.0a1`；lock 的 `yanxu-harness` 行 hash 换新 digest；`mcp==2.3.0` 不变 |
| `backend/agent_runtime/harness_runtime.py` | `HARNESS_REQUIRED_VERSION = "0.5.0a1"`、修法提示同步 |
| `tests/agent_runtime/test_harness_runtime_guard.py` | 版本断言改为 0.5.0a1 |

项目 venv 只从仓库内 wheelhouse 安装这一份（`--no-index --no-deps`），没有顺带升级其他依赖：

```sh
.venv/bin/python scripts/build_harness_wheel.py --dest build/harness-wheelhouse
# verified yanxu_harness-0.5.0a1-py3-none-any.whl sha256=7628bdf6…ad5ee (version 0.5.0a1)
.venv/bin/python -m pip install --no-index --find-links build/harness-wheelhouse --no-deps "yanxu-harness==0.5.0a1"
# Successfully installed yanxu-harness-0.5.0a1
.venv/bin/python -c "import importlib.metadata as m, yanxu_harness; print(m.version('yanxu-harness'), yanxu_harness.__version__, yanxu_harness.__file__)"
# 0.5.0a1 0.5.0a1 <REPO>/.venv/lib/python3.12/site-packages/yanxu_harness/__init__.py
```

## GREEN

```sh
.venv/bin/python -m pytest -q -p no:cacheprovider \
  tests/test_harness_050_artifact.py tests/test_harness_artifact_lock.py \
  tests/agent_runtime/test_harness_runtime_guard.py
# 23 passed

PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard -p no:cacheprovider \
  tests/test_harness_artifact_lock.py tests/test_agent_core_boundaries.py \
  tests/agent_runtime/test_harness_runtime_guard.py tests/agent_runtime/test_host_harness_ports.py \
  tests/agent_runtime/test_dual_execution_contract.py tests/test_harness_adoption_migration_rehearsal.py \
  tests/test_backend_bootstrap.py tests/test_harness_050_artifact.py
# 113 passed

.venv/bin/python scripts/ha00_harness_contract_probe.py     # exit 0, version=0.5.0a1, missing=[]
.venv/bin/python scripts/ha01_harness_install_proof.py      # exit 0, failed=0（树外离线安装）
```

`tests/agent_core` 换包后为 **187 passed / 1 failed**，唯一失败就是方案 §2.7 预告的
启动前取消用例（H50-02 修）；`tests/agent_runtime` + `tests/mcp_host` 换包后
**1443 passed / 1 skipped / 1 failed**（同一格时序用例在大批量满载下偶发，单独与整文件复跑均通过，
记录在 H50-02）。

## 未验证 / 限制

- 上游 `verification-report.md` 只声明 Python 3.12 / Linux x86_64 实跑；本机是 macOS arm64，
  其他解释器/平台**没有**证据，不得据本文件推断通过。
- `pypi-install-smoke.md` 是上游的公开索引安装冒烟，不是本仓库的安装证明；本仓库的安装证明是
  `ha01_harness_install_proof.py`（离线、树外、无索引）。
- 基础安装不装 SDK 这一条由 wheel `METADATA` 断言（无无条件 `Requires-Dist`），
  extra 的真实安装闭包由 `scripts/ymc_packaging_proof.py` 在 H50-14 重跑。
