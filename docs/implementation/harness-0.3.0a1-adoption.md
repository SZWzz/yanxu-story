# Harness 0.3.0a1 固定 wheel 升级与宿主验证

日期：2026-10-20（Asia/Shanghai）。作者授权完成独立包升版、安装产物验证、合并 main 和
Yanxu 固定 wheel 接入验证。此轮在现有 Yanxu 工作树上执行，保留已有未提交工作。

## 升级边界

独立包新增 MCP 可选客户端，Yanxu 此轮固定基础 wheel，延续唯一已安装 Harness 运行时。
不改变当前项目的模型、Provider 凭据、MCP 服务配置或数据 schema，不迁移真实 vault。
MCP 产品入口、远端服务配置和真实模型调用不属于这次依赖升级验证。

## 来源与验证记录

独立仓库：`https://github.com/SZWzz/yanxu-harness`。
版本：`0.3.0a1`。构建来源：`6f16551502a87179dc3e69f77a97fbd8a00daaff`（干净工作树）。
独立包发行记录：`docs/release-0.3.0a1.zh-CN.md`。

升级前聚焦基线：`tests/test_harness_artifact_lock.py`、`tests/test_agent_core_boundaries.py`、
`tests/agent_runtime/test_harness_runtime_guard.py`、`tests/agent_runtime/test_dual_execution_contract.py`、
`tests/agent_runtime/test_host_harness_ports.py`、`tests/test_harness_adoption_migration_rehearsal.py`
合计 **77 passed**（6.62s）。将版本验收断言改为新版本后，先记录 **1 failed**：
当前仍安装 `0.2.0a1`，与期望 `0.3.0a1` 不同。

## 本次采用与验证结果

固定制品：`vendor/harness/yanxu_harness-0.3.0a1-py3-none-any.whl`（558839 bytes），
SHA256 `cc7865176ada237f6a414d657c386e5e14397bddb8c549c252cd21d7823b84e5`。
同步了 `scripts/harness_artifact_pins.py`、依赖声明、运行时版本守卫、版本断言和来源材料。
使用 `--no-index --no-deps --force-reinstall` 将同一份基础 wheel 安装进宿主 `.venv`，
没有更改其他依赖或启用 MCP extra。

| 检查 | 结果 |
| --- | --- |
| 版本断言 RED → GREEN | 原 `0.2.0a1` 先 **1 failed**；换包与同步守卫后 **1 passed** |
| `scripts/build_harness_wheel.py --verify` | 新文件名、版本与 SHA256 一致 |
| 实际运行时 | 模块版本与分发元数据均 `0.3.0a1`；导入位于 `.venv/lib/python3.12/site-packages/yanxu_harness/` |
| `verify_harness_runtime()` | 13 个模块、14 个具体符号全部满足 |
| `scripts/ha00_harness_contract_probe.py` | exit 0，`missing=[]`，旧路径 shim 与权威模块身份一致 |
| `scripts/ha01_harness_install_proof.py` | exit 0，仓库外离线安装证明 **11 passed / 0 failed** |
| Agent + 固定制品 + 迁移 + 启动 + HTTP + transcript 回归 | **1383 passed / 1 skipped / 0 failed**（171.78s），启用真实 vault 访问守卫 |

回归命令：

```bash
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/agent_runtime tests/test_agent_core_boundaries.py \
  tests/test_harness_artifact_lock.py tests/test_harness_adoption_migration_rehearsal.py \
  tests/test_backend_bootstrap.py tests/test_http_agent_router.py \
  tests/test_agent_transcript_archive.py
```

测试数据均由测试夹具构造，未迁移真实 vault；跳过项保留为跳过，
未替换为真实 Provider 通过结论。该次有一条 Starlette/AnyIO 的废弃 API 警告。本轮在 `bcec821` 加既有未提交工作的宿主工作树上验证，
不声明这是一次干净宿主源码树构建。升级前已有的无关文件逐文件哈希一致；
`pyproject.toml` 的技能打包改动和既有进度记录采用局部暂存，未混入本次升级提交。

同次构建的独立包门禁与来源保存在 `vendor/harness/`，各文件由该目录 `SHA256SUMS` 校验。

## 保留项

Python 3.10、远程 CI、Linux/Windows 和真实付费 Provider 没有本轮验证结果。
升级前已有的 Yanxu 真实 Provider 证据继续作为其原版本记录，未改记到本版本。
