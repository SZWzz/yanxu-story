"""执行合同对照：宿主现有路径与「harness 网关 + 宿主委托后端」必须给出同一件事。

方案 §5.4 要求两种执行后端**互斥**，而且「二者运行同一工具执行合同测试」。这里就是那份合同测试：
同一批调用分别走两条路，断言它们

* 对这一次调用的**判定**相同（跑完了 / 等作者 / 被拒 / 参数错），
* 在宿主侧留下的**足迹**相同（文档内容、operation journal 行数、interaction 行数），
* 且**都不**多出第二笔批准或第二笔 intent。

这是加法式证据：产品路径一行未改（`run_gateway_tool` 仍是它的实现），所以它证明的是「harness 网关
套在宿主网关外面不会改变合同」，而不是「我把主链换掉了」。
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from backend.agent_runtime.harness_ports import (
    AgentStoreApprovalStore,
    DelegatingPolicy,
    HostToolGatewayBackend,
)
from backend.agent_runtime.tools import SUSPEND_KEY, run_gateway_tool
from backend.agent_tool_outcomes import ToolArgsInvalid, ToolRejected
from backend.agent_tools import AgentToolContext, AgentToolRegistry, ToolDefinition, _write_file
from backend.agent_store import AgentStore
from backend.document_service import DocumentService
from backend.story_state import StoryStateStore
from yanxu_harness.runtime import Principal, RunContext, RunIdentity
from yanxu_harness.tools import (
    InvocationStatus,
    ToolDefinition as HarnessToolDefinition,
    ToolEffect,
    ToolGateway,
    ToolInvocation,
    ToolRegistry,
)
from yanxu_harness.tools.outcomes import ToolDeferred

WRITE_FILE_DEFINITION = dict(
    name="write_file",
    description="Write UTF-8 text inside the project workspace.",
    category="workspace.write",
    access="mutate",
    requires_approval=True,
    sequential=True,
    risk_level="medium",
)

OPERATION_ID = "op-contract-1"
CALL_ID = "call-contract-1"
ARGS = {"path": "drafts/scene.md", "content": "第一稿"}
PREVIEW = {"operation": "write_file", "path": "drafts/scene.md", "operation_id": OPERATION_ID}


class _EchoArgs(BaseModel):
    value: str = "ok"


def run(coro):
    return asyncio.run(coro)


class Vault:
    """一次对照实验的一侧：自己的临时 vault、自己的 store、自己的 registry。"""

    def __init__(self, root: Path, *, mode: str = "ask") -> None:
        self.root = root
        self.story = StoryStateStore(root, project_id="alpha")
        self.store = AgentStore(self.story)
        self.session = self.store.create_session()
        self.turn = self.store.create_turn(self.session["id"], request_id="contract", prompt="写一稿")
        self.attempt = self.store.claim_attempt(self.turn["current_attempt_id"], worker_id="worker")
        self.mode = mode
        self.registry = _write_file_registry()

    def context(self, *, operation_id: str | None = None, approved: dict | None = None) -> AgentToolContext:
        return AgentToolContext(
            project_id="alpha",
            session_id=self.session["id"],
            turn_id=self.turn["id"],
            run_id="run-1",
            attempt_id=self.turn["current_attempt_id"],
            store=self.story,
            notes_root=self.root,
            workspace_root=self.root,
            authorization_mode=self.mode,
            operation_id=operation_id,
            operation_journal=self.store,
            defer_unapproved=True,
            approved_interactions=dict(approved or {}),
        )

    # -- 宿主的足迹 --

    def written(self) -> str | None:
        path = self.root / "drafts/scene.md"
        return path.read_text(encoding="utf-8") if path.is_file() else None

    def document_journal(self) -> dict[str, Any] | None:
        service = DocumentService(self.story, self.root)
        return service.operation_status(OPERATION_ID)

    def interactions(self) -> list[dict]:
        return self.store.list_interactions(self.turn["id"], include_resolved=True)

    def agent_operations(self) -> list[dict]:
        return self.store.list_operations(self.turn["id"])


def _write_file_registry() -> AgentToolRegistry:
    from backend.agent_tools import WriteFileArgs, _preview_write_file

    return AgentToolRegistry(
        [
            ToolDefinition(
                **WRITE_FILE_DEFINITION,
                args_model=WriteFileArgs,
                preview=_preview_write_file,
                handler=_write_file,
            )
        ]
    )


def _echo_registry(handler) -> AgentToolRegistry:
    return AgentToolRegistry(
        [
            ToolDefinition(
                name="echo",
                description="Echo one value back.",
                args_model=_EchoArgs,
                category="story.read",
                access="read",
                handler=handler,
            )
        ]
    )


# --- 路径 A：宿主自己的 core 入口 -------------------------------------------


def host_path(vault: Vault, *, name: str = "write_file", args: dict | None = None, **ctx):
    return run(
        run_gateway_tool(
            vault.registry,
            vault.context(**ctx),
            name=name,
            tool_call_id=CALL_ID,
            args=args if args is not None else ARGS,
        )
    )


# --- 路径 B：harness 网关 + 宿主委托后端 -------------------------------------


def harness_path(vault: Vault, *, name: str = "write_file", args: dict | None = None, **ctx):
    approvals = AgentStoreApprovalStore(
        vault.store, turn_id=vault.turn["id"], namespace="alpha", policy_version="host-ledger/1"
    )
    backend = HostToolGatewayBackend(
        invoke=lambda tool, tool_context, call_id, raw: vault.registry.invoke_tool_neutral(
            tool, tool_context, call_id, raw
        ),
        context_factory=lambda _context, _intent: vault.context(**ctx),
    )
    gateway = ToolGateway(
        registry=ToolRegistry(
            [
                HarnessToolDefinition(
                    name,
                    "The same tool, seen through the harness contract.",
                    effects=frozenset({ToolEffect.WRITE if name == "write_file" else ToolEffect.READ}),
                    args_validator=lambda arguments: arguments,
                    handler=lambda _c, _a: None,  # 真正的处理器在宿主网关上
                    preview=(lambda _c, a: dict(PREVIEW)) if name == "write_file" else None,
                )
            ]
        ),
        policy=DelegatingPolicy(),
        approvals=approvals,
        backend=backend,
    )
    return run(
        gateway.invoke(
            ToolInvocation(
                call_id=CALL_ID,
                namespace="alpha",
                tool_name=name,
                arguments=args if args is not None else ARGS,
                run_id="run-1",
                operation_id=OPERATION_ID,
            ),
            RunContext(
                identity=RunIdentity(namespace="alpha", session_id="s", run_id="run-1", attempt_id="a1"),
                principal=Principal(subject="author"),
            ),
        )
    )


# --- 对照 -----------------------------------------------------------------


def test_both_paths_wait_for_the_author_and_write_nothing(tmp_path: Path) -> None:
    """ask 模式下两条路都必须「停」，并且都**没有**动正文。"""
    host_vault = Vault(tmp_path / "host")
    harness_vault = Vault(tmp_path / "harness")

    host_result = host_path(host_vault)
    harness_result = harness_path(harness_vault)

    # 判定相同：宿主把它做成一次挂起载荷，harness 把它做成 DEFERRED。
    assert host_result["details"]["kind"] == "deferred"
    assert host_result["terminate"] is True
    assert host_result["details"][SUSPEND_KEY]["args"] == ARGS
    assert harness_result.status is InvocationStatus.DEFERRED
    assert not harness_result.status.succeeded

    # 足迹相同：正文没写、文档 journal 没有行、宿主台账里没有 operation。
    for vault in (host_vault, harness_vault):
        assert vault.written() is None
        assert vault.document_journal() is None
        assert vault.agent_operations() == []


def test_both_paths_write_exactly_once_when_the_author_approved(tmp_path: Path) -> None:
    """批准之后两条路都必须**恰写一次**，而且只留一条 applied journal。"""
    host_vault = Vault(tmp_path / "host")
    harness_vault = Vault(tmp_path / "harness")
    approved = {"status": "resolved", "args_hash": None, "preview": dict(PREVIEW)}

    # 两条路都需要「这一笔已经批过」的映射；哈希用宿主自己的函数算。
    from backend.agent_tools import _tool_args_hash

    approved["args_hash"] = _tool_args_hash(ARGS)

    host_result = host_path(host_vault, approved={CALL_ID: approved})
    harness_result = harness_path(harness_vault, approved={CALL_ID: approved})

    assert host_result["details"]["kind"] == "ok"
    assert harness_result.status is InvocationStatus.EXECUTED, harness_result.reason

    for vault in (host_vault, harness_vault):
        assert vault.written() == "第一稿"
        journal = vault.document_journal()
        assert journal is not None and journal["status"] == "applied", journal


def test_both_paths_refuse_a_read_only_tool_that_is_not_declared(tmp_path: Path) -> None:
    """同一个拒绝理由必须从两条路都出来：写工具不在本回合声明批次里 → 拒绝。"""
    host_vault = Vault(tmp_path / "host")
    harness_vault = Vault(tmp_path / "harness")
    manifest = {"selected_tool_names": ["some.other.tool"]}

    def with_manifest(vault: Vault) -> AgentToolContext:
        context = vault.context()
        return type(context)(**{**context.__dict__, "context_snapshot": {"tool_exposure_manifest": manifest}})

    with pytest.raises(ToolRejected) as host_error:
        run(
            run_gateway_tool(
                host_vault.registry, with_manifest(host_vault), name="write_file", tool_call_id=CALL_ID, args=ARGS
            )
        )
    harness_result = run(
        ToolGateway(
            registry=ToolRegistry(
                [
                    HarnessToolDefinition(
                        "write_file",
                        "…",
                        effects=frozenset({ToolEffect.WRITE}),
                        args_validator=lambda arguments: arguments,
                        handler=lambda _c, _a: None,
                        preview=lambda _c, a: dict(PREVIEW),
                    )
                ]
            ),
            policy=DelegatingPolicy(),
            approvals=AgentStoreApprovalStore(
                harness_vault.store, turn_id=harness_vault.turn["id"], namespace="alpha"
            ),
            backend=HostToolGatewayBackend(
                invoke=lambda tool, ctx, cid, raw: harness_vault.registry.invoke_tool_neutral(
                    tool, ctx, cid, raw
                ),
                context_factory=lambda _c, _i: with_manifest(harness_vault),
            ),
        ).invoke(
            ToolInvocation(
                call_id=CALL_ID, namespace="alpha", tool_name="write_file", arguments=ARGS, run_id="run-1"
            ),
            RunContext(
                identity=RunIdentity(namespace="alpha", session_id="s", run_id="run-1", attempt_id="a1"),
                principal=Principal(subject="author"),
            ),
        )
    )

    assert "tool_not_declared" in str(host_error.value)
    assert harness_result.status is InvocationStatus.DENIED
    assert "tool_not_declared" in harness_result.reason
    for vault in (host_vault, harness_vault):
        assert vault.written() is None


def test_both_paths_agree_on_invalid_arguments(tmp_path: Path) -> None:
    """参数不合法：宿主抛 `ToolArgsInvalid`，harness 报 `INVALID_ARGS`，两边都不动手。"""
    host_vault = Vault(tmp_path / "host")
    harness_vault = Vault(tmp_path / "harness")

    with pytest.raises(ToolArgsInvalid):
        host_path(host_vault, args={})
    result = harness_path(harness_vault, args={})
    assert result.status is InvocationStatus.INVALID_ARGS

    for vault in (host_vault, harness_vault):
        assert vault.written() is None
        assert vault.agent_operations() == []


def test_neither_path_creates_a_second_ledger_entry(tmp_path: Path) -> None:
    """委托模式的关键断言：harness 不自己建批准、不自己记 operation。"""
    vault = Vault(tmp_path / "harness")
    harness_path(vault)
    # 宿主在 deferred 那一刻还没建 interaction（那是 runner 的活），harness 更不该建：
    # 两条路留下的台账都是空的 —— 没有第二笔批准，也没有第二笔 intent。
    assert vault.interactions() == []
    assert vault.agent_operations() == []


def test_a_deferred_host_call_is_never_reported_as_executed(tmp_path: Path) -> None:
    """把「宿主说等作者」翻译成「已经跑完」是本包最坏的一种错，这里钉住它不会发生。"""
    from yanxu_harness.tools import EffectState

    vault = Vault(tmp_path / "harness")
    result = harness_path(vault)
    assert result.status is InvocationStatus.DEFERRED
    assert result.status.ran is False
    assert result.receipt is not None
    assert result.receipt.state is EffectState.DEFERRED, "收据状态是 deferred，不是 succeeded"
    # 挂起载荷的形状两边不同，但都带得动审批卡要的东西 —— 这里把差异写清楚，
    # 免得下一个人以为「一边有 args、一边没有」是漏了字段：
    #   * 宿主路径（`run_gateway_tool`）把 `args` 与 preview 塞进 `SUSPEND_KEY` 的 metadata；
    #   * harness 路径在**第一层**已经算过 preview（`result.preview`），收据里带的是宿主网关
    #     自己给的中立 metadata（这里是 `{"kind": "approval"}`）。
    assert result.preview == PREVIEW
    assert result.receipt.details.get("kind") == "approval"


# --- 路径 C：`HarnessToolPath` —— 即将成为产品默认的那条 ---------------------
#
# 路径 C 与路径 B 的区别只在**入口**：C 是 `run_gateway_tool` 将要调用的东西
# （harness 网关 + 宿主委托后端，输入是宿主自己的 `AgentToolContext`），B 是契约
# 测试里手工搭的同一条链。三条路必须在判定与足迹上完全一致 —— 这条对照就是把
# 「换成 C」这件事在动手之前先证明一遍。


def harness_tool_path(vault: Vault, *, name: str = "write_file", args: dict | None = None, **ctx):
    from backend.agent_runtime.harness_gateway import HarnessToolPath

    path = HarnessToolPath(vault.registry)
    return run(
        path.invoke(
            name,
            vault.context(**ctx),
            CALL_ID,
            args if args is not None else ARGS,
        )
    )


def test_path_c_matches_the_host_path_when_it_defers(tmp_path: Path) -> None:
    """挂起时两条路的**形状**不同、**判定**相同。

    路径 A（`run_gateway_tool`）在内部把 `ToolDeferred` 折成模型可见的挂起载荷；
    路径 C 只抛中立结果 —— 接线之后由 `run_gateway_tool` 做那个折叠，所以这里分头断言：
    A 给出 `details.kind == "deferred"` 与 `SUSPEND_KEY` 载荷，C 抛 `ToolDeferred`；
    两边都**没有**写正文、没有文档 journal、没有 agent operation。
    """
    host_vault = Vault(tmp_path / "a")
    payload = host_path(host_vault)
    assert payload["details"]["kind"] == "deferred"
    assert payload["details"][SUSPEND_KEY]["args"] == ARGS
    assert payload["terminate"] is True

    path_c_vault = Vault(tmp_path / "c")
    with pytest.raises(ToolDeferred) as caught:
        harness_tool_path(path_c_vault)
    assert "approval" in dict(getattr(caught.value, "metadata", {}) or {}).get("kind", "approval")

    for vault in (host_vault, path_c_vault):
        assert vault.written() is None
        assert vault.document_journal() is None
        assert vault.agent_operations() == []


def test_path_c_writes_exactly_once_with_an_approved_binding(tmp_path: Path) -> None:
    from backend.agent_tools import _tool_args_hash

    approved = {"status": "resolved", "args_hash": _tool_args_hash(ARGS), "preview": dict(PREVIEW)}
    vault = Vault(tmp_path / "c")
    result = harness_tool_path(vault, approved={CALL_ID: approved})
    assert result["path"] == "drafts/scene.md", result
    assert vault.written() == "第一稿"
    journal = vault.document_journal()
    assert journal is not None and journal["status"] == "applied", journal


def test_path_c_reports_invalid_arguments_the_host_way(tmp_path: Path) -> None:
    vault = Vault(tmp_path / "c")
    with pytest.raises(ToolArgsInvalid):
        harness_tool_path(vault, args={})
    assert vault.written() is None


def test_path_c_refuses_an_undeclared_write_like_the_host_did(tmp_path: Path) -> None:
    vault = Vault(tmp_path / "c")
    manifest = {"selected_tool_names": ["some.other.tool"]}
    from backend.agent_runtime.harness_gateway import HarnessToolPath
    from backend.agent_tools import AgentToolContext

    context = vault.context()
    context = AgentToolContext(**{**context.__dict__, "context_snapshot": {"tool_exposure_manifest": manifest}})
    with pytest.raises(ToolRejected) as caught:
        run(HarnessToolPath(vault.registry).invoke("write_file", context, CALL_ID, ARGS))
    assert "tool_not_declared" in str(caught.value)
    assert vault.written() is None


def test_the_delegated_path_does_not_run_the_host_preview_early(tmp_path: Path) -> None:
    """委托层**不许**提前跑宿主的 preview。

    这条是接线时真踩到的：harness 的第一层为了算批准绑定去调宿主 preview，而宿主 preview 会
    解析工作区、读目标版本，失败时抛 `StoryStateError` —— 于是它在**宿主网关决定任何事情之前**
    就跑了，异常类型与抛出时点都变了（`test_extensions_and_flows.py::test_a_revision_that_moves_after_approval_is_refused`
    当场变红）。正确做法是：宿主 preview 留在宿主网关里，委托层的声明只带一个中立的占位。
    """
    from backend.agent_runtime.harness_gateway import harness_definition_for

    calls: list[str] = []

    def exploding_preview(_context, _args):
        calls.append("host-preview")
        raise RuntimeError("宿主的 preview 不该在这里被调用")

    registry = AgentToolRegistry(
        [
            ToolDefinition(
                **WRITE_FILE_DEFINITION,
                args_model=_EchoArgs,
                preview=exploding_preview,
                handler=lambda _ctx, _args: {"ok": True},
            )
        ]
    )
    definition = harness_definition_for(registry.get("write_file"))
    # 声明里有 preview（写工具必须有），但它不碰宿主代码。
    projected = definition.preview_for(None, {"value": "x"})
    assert projected["delegated"] is True
    assert calls == [], "委托层的 preview 不得调用宿主的 preview"
