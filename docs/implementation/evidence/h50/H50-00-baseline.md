# H50-00 基线（2026-10-30，Asia/Shanghai）

本文件记录**换包之前**的事实，供后续失败逐 node 同源对照。所有命令都用项目 venv
`.venv/bin/python`（3.12.13），未读取真实 vault、未触碰作者用户级配置、未使用真实 Provider/MCP。

## 工作树

| 项 | 值 |
| --- | --- |
| HEAD | `d36fc833accc59bcdcd7f234e6f7118b4e862c7e` |
| `git status --porcelain` 条目 | 471（既有修改 + 未跟踪，全部保留；本轮未 reset/stash/checkout） |
| 既有 stash | 1（作者原有，未触碰） |
| `git diff --stat` | 282 files changed, 26490 insertions(+), 9689 deletions(-) |
| 项目版本文件 | `VERSION` = `0.6.0a1`（本专项不改产品版本号） |
| 工作树路径 | `<REPO>`（`pwd -P` 同一路径；pytest 收集时偶见同一 inode 的另一挂载名，不影响字节） |

## 换包前的发行物与依赖

| 项 | 值 |
| --- | --- |
| `importlib.metadata.version('yanxu-harness')` | `0.3.0a1` |
| 运行时导入来源 | `.venv/lib/python3.12/site-packages/yanxu_harness/__init__.py` |
| `vendor/harness/` wheel | `yanxu_harness-0.3.0a1-py3-none-any.whl`，558839 bytes，sha256 `cc7865176ada237f6a414d657c386e5e14397bddb8c549c252cd21d7823b84e5` |
| pin | `scripts/harness_artifact_pins.py`（同上版本/digest，来源提交 `6f16551`） |
| 基础依赖 | `requirements.txt`、`pyproject.toml` 均 `yanxu-harness==0.3.0a1` |
| MCP extra | `pyproject.toml [project.optional-dependencies].mcp`、`requirements-mcp.txt`、`requirements-mcp.lock`（`mcp==2.3.0` + hash） |
| 运行时守卫 | `backend/agent_runtime/harness_runtime.py`：15 个模块 / 20 个符号 / 版本 `0.3.0a1` |
| 宿主 schema | `backend/schema_versions.py`（本次换包不改宿主 DB 版本；新能力表在 H50-04 增量引入） |

## 换包前的门禁（可重现基线）

```sh
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/test_harness_artifact_lock.py tests/test_agent_core_boundaries.py \
  tests/agent_runtime/test_harness_runtime_guard.py tests/agent_runtime/test_host_harness_ports.py \
  tests/agent_runtime/test_dual_execution_contract.py \
  tests/test_harness_adoption_migration_rehearsal.py tests/test_backend_bootstrap.py
.venv/bin/python -m pytest -q tests/agent_core
.venv/bin/python scripts/build_harness_wheel.py --verify
.venv/bin/python scripts/ha00_harness_contract_probe.py
.venv/bin/python scripts/ha01_harness_install_proof.py
```

| 门 | 结果 |
| --- | --- |
| 聚焦制品/端口/宿主合同/迁移/启动 | **105 passed**（13.71s） |
| `tests/agent_core` | **188 passed** |
| `build_harness_wheel.py --verify` | exit 0，`sha256=cc7865… (version 0.3.0a1)` |
| `ha00_harness_contract_probe.py` | exit 0，`version=0.3.0a1`，`missing=[]`；`shim_identity` 返回 `ModuleNotFoundError: No module named 'backend'`（**换包前已存在**：探针子进程没带仓库根到 `sys.path`，不是本轮引入） |
| `ha01_harness_install_proof.py` | exit 0，`failed=0`（树外离线安装、模块身份、守卫 `0.3.0a1 / 模块 15 / 符号 20`） |

隔离评估里那两组历史数字（宿主端口 35 passed、Core 187/188）**不**作为本轮基线：
本轮用当前工作树重跑，得到上面这一组。

## 与换包后的对照方式

后续任何失败都按「同一 node、同一当前源码快照」和本文件的数字比，不拿干净 HEAD 比。
换包后 0.3.0a1 → 0.5.0a1 的第一个已知差异（启动前取消的可见行为）记录在
[H50-02](H50-02-cancellation.md)；它不是本轮新引入的回归，而是上游收紧后的合同变化。
