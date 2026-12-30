"""已安装 Harness 发行物的**运行时**契约：版本对上、符号在，否则明确拒绝。

HA01 把发行物钉死（`vendor/harness/` + `scripts/harness_artifact_pins.py` + 依赖声明
`yanxu-harness==0.5.0a1`），测试也按摘要核对过 —— 但那些都是**构建期与测试期**的门。跑起来之后
没有任何东西检查"现在 import 到的这一个"是不是被验收过的那一个：有人把 wheel 换成别的版本
（回退旧版本、或装上别人的本地构建），宿主照样 import，坏起来是随机的 `TypeError`，而有些差异
**不会崩**（只是行为不同）—— 那正是 HA04 说的"只回退 wheel 不行，宿主已 import 0.2.0a1 的新词汇"
里**没有**被任何用例钉住的那一半：代码/制品回退与数据格式回退要分开证明。

这里做三件事，都是标准库：

1. 按分发元数据比对版本（`HARNESS_REQUIRED_VERSION`）；
2. 核对宿主真正依赖的那些**模块**还 import 得进来（旧发行物会缺模块）；
3. 核对那些模块里的**具体符号**还在（同名不同实现最容易在这一步露出来）。

失败是 `HarnessRuntimeMismatch` —— 一个**显式状态**，不是"跑着看看"。消息里必须给出装到了什么、
要求什么、缺哪一项、以及怎么修。
"""

from __future__ import annotations

import importlib
import importlib.metadata
from functools import lru_cache
from typing import Any

#: 分发名（与 `scripts/harness_artifact_pins.py` 同一份事实；两边不一致由用例抓）。
HARNESS_DISTRIBUTION = "yanxu-harness"

#: 已验收并锁定的版本。改这里必须同时改 `scripts/harness_artifact_pins.py`（用例会红）。
HARNESS_REQUIRED_VERSION = "0.8.0a1"

#: 宿主 import 过的 Harness 模块（`tests/agent_runtime/test_harness_runtime_guard.py` 会拿
#: `backend/**` 里的 `from yanxu_harness…` 与这张表逐项对齐，新增依赖不许悄悄绕过这道门）。
HARNESS_IMPORT_MODULES: tuple[str, ...] = (
    "yanxu_harness",
    "yanxu_harness.core.outcome",
    "yanxu_harness.core.types",
    "yanxu_harness.goals",
    "yanxu_harness.context",
    "yanxu_harness.context.artifacts",
    "yanxu_harness.decisions",
    "yanxu_harness.errors",
    # YMC02：MCP 客户端的唯一入口。导入它**不会**拉起 SDK（`load_sdk()` 才拉），
    # 所以它属于基础安装的可导入集，不需要 extra 才能通过这道门。
    "yanxu_harness.integrations.mcp",
    "yanxu_harness.integrations.mcp.errors",
    "yanxu_harness.runtime",
    "yanxu_harness.storage.ports",
    "yanxu_harness.tasks",
    "yanxu_harness.tools",
    "yanxu_harness.tools.artifact_read",
    "yanxu_harness.tools.execution",
    "yanxu_harness.tools.outcomes",
    "yanxu_harness.tools.policy",
    # H50-03/04/06/07/10：控制面与计划层（ADR 选定的公开 port/类型）。
    "yanxu_harness.extensions",
    "yanxu_harness.plans",
    "yanxu_harness.plans.acceptance",
    "yanxu_harness.plans.bindings",
    "yanxu_harness.plans.codec",
    "yanxu_harness.plans.ports",
    "yanxu_harness.plans.types",
    "yanxu_harness.tasks.budgets",
    "yanxu_harness.tasks.inbox",
    "yanxu_harness.tasks.typed_budget_store",
    "yanxu_harness.context.step_assembler",
    "yanxu_harness.context.step_context",
    "yanxu_harness.context.step_preparation",
    "yanxu_harness.tasks.types",
    # 0.8.0a1 实验性多 Agent 推演原语。
    "yanxu_harness.context.compartments",
    "yanxu_harness.events",
    "yanxu_harness.groups",
)

#: 宿主**行为正确性**依赖的具体符号。挑的标准不是"能 import"，而是"少了它要么静默改语义、
#: 要么随机崩"，并且每一项都对应这个仓库里已经写下的某条契约。
HARNESS_REQUIRED_SYMBOLS: tuple[tuple[str, str], ...] = (
    # HA03 C3：请求前的投影钩子（宿主把投影搬到这里）。
    ("yanxu_harness.core.loop_config", "AgentLoopConfig"),
    ("yanxu_harness.core.types", "Model"),
    # HA02：宿主账本要实现的协议（observe/admit）与工具网关入口。
    ("yanxu_harness.tools.execution", "RecoverableLedger"),
    ("yanxu_harness.tools.gateway", "ToolGateway"),
    # HA03 C1/C3/C5：投影、计量与摘要等待期限所用到的形状。
    ("yanxu_harness.context", "FragmentProjector"),
    ("yanxu_harness.context", "ToolOutputPolicy"),
    ("yanxu_harness.context", "bounded_tool_output"),
    # C4 读取侧：视图指向的那张工具与它的名字。
    ("yanxu_harness.tools.artifact_read", "artifact_read_definition"),
    ("yanxu_harness.tools.artifact_read", "ARTIFACT_READ_TOOL"),
    # 网关之上只见中立结果类型：这四个是宿主判"这次成了/被拒/要问/已取消"的全部词汇。
    ("yanxu_harness.tools.outcomes", "ToolArgsInvalid"),
    ("yanxu_harness.tools.outcomes", "ToolRejected"),
    ("yanxu_harness.tools.outcomes", "ToolDeferred"),
    ("yanxu_harness.tools.outcomes", "ToolCancelled"),
    # HA05：子任务的预算单位与授权形状。
    ("yanxu_harness.tasks", "BudgetUnit"),
    ("yanxu_harness.tasks", "ChildAuthorization"),
    # YMC02–YMC05：MCP 宿主链依赖的具体符号。缺了任何一个，要么静默降级成“没有外部工具”，
    # 要么丢掉一次准入的冻结/漂移判定；单适配器函数名写错也会在这里暴露。
    ("yanxu_harness.integrations.mcp", "McpClientManager"),
    ("yanxu_harness.integrations.mcp", "McpToolAdapter"),
    ("yanxu_harness.integrations.mcp", "McpServerConfig"),
    ("yanxu_harness.integrations.mcp", "discover_catalog"),
    ("yanxu_harness.integrations.mcp", "check_binding"),
    ("yanxu_harness.integrations.mcp", "codec_result"),
)

#: 怎么修。写在一处，报错与文档共用同一句话。
HARNESS_REPAIR_HINT = (
    "装被验收过的那一个发行物（依赖声明 `yanxu-harness==0.8.0a1`，制品与摘要见 "
    "`vendor/harness/`，pin 见 `scripts/harness_artifact_pins.py`）；"
    "不要用另一个版本的 wheel 跑这个构建"
)


class HarnessRuntimeMismatch(RuntimeError):
    """装进来的 Harness 发行物不是这个构建写对的那一个。"""


def installed_version(distribution: str = HARNESS_DISTRIBUTION) -> str | None:
    """已安装版本；没装返回 `None`（"没装"与"装错了"都要能分辨）。"""

    try:
        return importlib.metadata.version(distribution)
    except importlib.metadata.PackageNotFoundError:
        return None


def _missing_modules() -> list[str]:
    missing: list[str] = []
    for name in HARNESS_IMPORT_MODULES:
        try:
            importlib.import_module(name)
        except Exception:  # noqa: BLE001 - 缺模块/模块自身报错都算"这一项不可用"
            missing.append(name)
    return missing


def _missing_symbols() -> list[str]:
    missing: list[str] = []
    for module_name, attribute in HARNESS_REQUIRED_SYMBOLS:
        try:
            module = importlib.import_module(module_name)
        except Exception:  # noqa: BLE001
            missing.append(f"{module_name}:{attribute}")
            continue
        if not hasattr(module, attribute):
            missing.append(f"{module_name}:{attribute}")
    return missing


@lru_cache(maxsize=1)
def verify_harness_runtime() -> dict[str, Any]:
    """核对已安装发行物与这个构建的契约；不符合就抛 `HarnessRuntimeMismatch`。

    返回事实字典（版本、模块数、符号数）供诊断与安装证明打印 —— 成功也不许"无声无息"。
    进程内只算一次（`lru_cache`）：这是启动期的事实，不是每次调用都要重读 dist-info。
    """

    found = installed_version()
    missing_modules = _missing_modules()
    missing_symbols = _missing_symbols()
    if found != HARNESS_REQUIRED_VERSION or missing_modules or missing_symbols:
        details: list[str] = []
        if found is None:
            details.append(f"{HARNESS_DISTRIBUTION} 没有安装")
        elif found != HARNESS_REQUIRED_VERSION:
            details.append(f"装的是 {found}，这个构建写对的是 {HARNESS_REQUIRED_VERSION}")
        if missing_modules:
            details.append("缺模块：" + ", ".join(missing_modules))
        if missing_symbols:
            details.append("缺符号：" + ", ".join(missing_symbols))
        raise HarnessRuntimeMismatch(
            f"{HARNESS_DISTRIBUTION} 发行物与这个构建的契约不一致 —— " + "；".join(details)
            + f"。{HARNESS_REPAIR_HINT}"
        )
    return {
        "distribution": HARNESS_DISTRIBUTION,
        "installed_version": found,
        "required_version": HARNESS_REQUIRED_VERSION,
        "modules_checked": len(HARNESS_IMPORT_MODULES),
        "symbols_checked": len(HARNESS_REQUIRED_SYMBOLS),
    }
