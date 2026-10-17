# 独立 Harness 0.2.0a1：本地安装与 DeepSeek 交接

日期：2026-10-17（Asia/Shanghai）。作者要求先安装本项目，后续接线交给 DeepSeek。本轮仅完成本地制品准备、现有开发环境安装和聚焦兼容检查；不代表 HA00–HA06 产品接入已完成。

## 已安装

- 环境：StoryIDE 的 `.venv`，Python 3.12。
- 分发版本：`yanxu-harness==0.2.0a1`。
- 实际导入：`.venv/lib/python3.12/site-packages/yanxu_harness/__init__.py`。
- 已替换此前指向 `packages/agent-harness` 的 `0.1.0a1` editable 安装；旧源码仍保留。
- 制品来源：独立仓库 `yanxu_harness` 的提交 `20731b1d0a5476588fc0a4662ec6d50a03b2b6db`，本地发行物，不从公共包索引获取。
- wheel：`yanxu_harness-0.2.0a1-py3-none-any.whl`。
- wheel SHA256：`e61c30191e1e335ca7199c4598b8b20b92a75d98e07d7b45e127d620b98ab61a`。
- 本地副本：`build/harness-0.2.0a1/artifacts/`，包含 wheel、源码包、安装说明、发行验收报告、完整性清单和来源许可证。`build/` 被 Git 忽略，不随仓库提交分发。

安装前后均验证发行目录的 SHA256。实际安装命令（StoryIDE 根目录）：

```bash
.venv/bin/python -m pip install --no-index --no-deps build/harness-0.2.0a1/artifacts/yanxu_harness-0.2.0a1-py3-none-any.whl
.venv/bin/python -c "import yanxu_harness; print(yanxu_harness.__version__); print(yanxu_harness.__file__)"
```

## 当次验证

先通过临时安装目录检查兼容性，再安装到真实 `.venv` 并重新检查，最终结果：

- Core 旧路径别名、宿主工具端口/网关、决策路由及 Runner 均可导入。
- `backend.agent_core.messages is yanxu_harness.core.messages` 为真，保持模块身份一致。
- 新版 `tasks` 和 `diagnostics` 可导入。
- `.venv/bin/python -m pip check`：`No broken requirements found.`
- 以下聚焦回归：**35 passed in 1.73s**，vaultguard 确认未访问真实 vault。

```bash
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime/test_dual_execution_contract.py tests/agent_runtime/test_host_harness_ports.py
```

未修改宿主运行代码、数据库、依赖声明、Docker 或 CI；未重启作者服务，未调用真实 Provider。没有执行产品全量回归、旧会话迁移或跨进程产品恢复验收，因此不据此宣称新版状态机、上下文工程、恢复、任务编排和诊断已经完成宿主接入。

## DeepSeek 后续

接续 [后置接入规划](../superpowers/plans/2026-10-16-yanxu-harness-release-adoption-plan.md)，先进行 HA00 契约盘点，再推进 HA01–HA06。

当前只是本机环境安装完成：`pyproject.toml` / `requirements.txt` 仍声明旧的宽范围依赖，`scripts/build_harness_wheel.py` / Docker 仍可能重新打包项目内旧源码，旧开发命令 `pip install -e packages/agent-harness` 也会覆盖本次安装。正式接入时须统一固定版本与制品来源、安装/构建入口和唯一运行时，并验收现有会话、操作账本、审批、上下文、事件及任务恢复；不要把本次 35 项聚焦测试当作 AC01–AC20 产品验收。
