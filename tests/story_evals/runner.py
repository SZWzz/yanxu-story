"""跑一份故事夹具：真实 `AgentService` + 脚本流 + 临时 vault，产出可比较的报告。

跑完之后的报告同时带上四样身份：**夹具摘要**（是哪一问）、**验收器摘要**（哪把尺子）、
**脚本 Provider 版本与评测策略**（怎么跑的）、**harness 制品版本与 sha256**（跑在哪份运行时上）。
比较器只比较这四样都相同的两份报告。
"""

from __future__ import annotations

import asyncio
import importlib.util
import sys
from pathlib import Path
from typing import Any, Mapping

from backend.agent_core.messages import content_text
from backend.agent_core.types import AssistantMessage, StopReason, TextContent, ToolCall, ToolResultMessage
from backend.agent_service import AgentService
from backend.agent_store import AgentStore
from backend.agent_tools import AgentToolRegistry, build_story_tool_registry
from backend.story_knowledge import sync_story_record
from backend.story_state import StoryStateStore

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core_script import CoreScript, core_script  # noqa: E402

from . import cases as story_cases
from . import verifiers as story_verifiers

REPO_ROOT = Path(__file__).resolve().parents[2]
_PINS_PATH = REPO_ROOT / "scripts" / "harness_artifact_pins.py"


def harness_artifact() -> dict[str, str]:
    spec = importlib.util.spec_from_file_location("harness_artifact_pins", _PINS_PATH)
    if spec is None or spec.loader is None:  # pragma: no cover - broken checkout
        raise RuntimeError(f"cannot load {_PINS_PATH}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return {"version": module.HARNESS_VERSION, "sha256": module.HARNESS_WHEEL_SHA256}


class _StoryScript(CoreScript):
    """按夹具脚本发请求：读资料/读文件 → （可选）写 → 收尾作答。"""

    def __init__(self, script: Mapping[str, Any], *, foreign_id: str = "") -> None:
        super().__init__(output_text=str(script.get("answer") or ""))
        self.script = dict(script)
        self.foreign_id = foreign_id
        self.requested: list[str] = []

    def _next_message(self, context) -> AssistantMessage:
        kind = str(self.script.get("kind") or "")
        answered = sum(1 for item in context.messages if isinstance(item, ToolResultMessage))
        if kind == "read_then_answer":
            reads = list(self.script.get("reads") or [])
            if answered < len(reads):
                index = int(reads[answered])
                self.requested.append("get_material_detail")
                return AssistantMessage(
                    content=[
                        ToolCall(
                            id=f"story-read-{index}",
                            name="get_material_detail",
                            arguments={"entity_id": self.entity_ids[index]},
                        )
                    ],
                    stop_reason=StopReason.TOOL_USE,
                )
        elif kind == "read_foreign":
            if answered == 0:
                self.requested.append("get_material_detail")
                return AssistantMessage(
                    content=[
                        ToolCall(
                            id="story-foreign-read",
                            name="get_material_detail",
                            arguments={"entity_id": self.foreign_id},
                        )
                    ],
                    stop_reason=StopReason.TOOL_USE,
                )
        elif kind == "long_context_citation":
            if answered == 0:
                self.requested.append("read_file")
                return AssistantMessage(
                    content=[
                        ToolCall(
                            id="story-read-long",
                            name="read_file",
                            arguments={"path": str(self.script.get("path") or "")},
                        )
                    ],
                    stop_reason=StopReason.TOOL_USE,
                )
        elif kind == "chapter_draft_write":
            segments = [str(item) for item in (self.script.get("segments") or [])]
            draft_id = str(self.script.get("draft_id") or "")
            if answered == 0:
                self.requested.append("read_chapter")
                return AssistantMessage(
                    content=[
                        ToolCall(
                            id="story-read-chapter",
                            name="read_chapter",
                            arguments={"chapter_id": self.chapter_id},
                        )
                    ],
                    stop_reason=StopReason.TOOL_USE,
                )
            if 1 <= answered <= len(segments):
                index = answered
                self.requested.append("stage_chapter_draft_segment")
                return AssistantMessage(
                    content=[
                        ToolCall(
                            id=f"story-stage-{index}",
                            name="stage_chapter_draft_segment",
                            arguments={
                                "draft_id": draft_id,
                                "chapter_id": self.chapter_id,
                                "segment_index": index,
                                "content": segments[index - 1],
                            },
                        )
                    ],
                    stop_reason=StopReason.TOOL_USE,
                )
            if answered == len(segments) + 1:
                self.requested.append("finalize_chapter_draft")
                return AssistantMessage(
                    content=[
                        ToolCall(
                            id="story-finalize-draft",
                            name="finalize_chapter_draft",
                            arguments={"draft_id": draft_id, "expected_segment_count": len(segments)},
                        )
                    ],
                    stop_reason=StopReason.TOOL_USE,
                )
            if answered == len(segments) + 2:
                self.requested.append("write_chapter")
                return AssistantMessage(
                    content=[
                        ToolCall(
                            id="story-write-chapter",
                            name="write_chapter",
                            arguments={
                                "chapter_id": self.chapter_id,
                                "draft_id": draft_id,
                                "author_message": str(self.script.get("author_message") or ""),
                            },
                        )
                    ],
                    stop_reason=StopReason.TOOL_USE,
                )
        elif kind == "read_then_stage":
            if answered == 0:
                self.requested.append("get_material_detail")
                return AssistantMessage(
                    content=[
                        ToolCall(
                            id="story-read-material",
                            name="get_material_detail",
                            arguments={"entity_id": self.entity_ids[0]},
                        )
                    ],
                    stop_reason=StopReason.TOOL_USE,
                )
            if answered == 1:
                self.requested.append("stage_material_change")
                return AssistantMessage(
                    content=[
                        ToolCall(
                            id="story-stage-material",
                            name="stage_material_change",
                            arguments={
                                "entity_id": self.entity_ids[0],
                                "source_revision": self.entity_revisions[0],
                                "changes": dict(self.script.get("changes") or {}),
                                "reason": str(self.script.get("reason") or ""),
                            },
                        )
                    ],
                    stop_reason=StopReason.TOOL_USE,
                )
        elif kind == "read_then_write":
            if answered == 0:
                self.requested.append("read_file")
                return AssistantMessage(
                    content=[
                        ToolCall(
                            id="story-read-file",
                            name="read_file",
                            arguments={"path": str(self.script.get("path") or "")},
                        )
                    ],
                    stop_reason=StopReason.TOOL_USE,
                )
            if answered == 1:
                self.requested.append("write_file")
                return AssistantMessage(
                    content=[
                        ToolCall(
                            id="story-write-file",
                            name="write_file",
                            arguments={
                                "path": str(self.script.get("path") or ""),
                                "content": str(self.script.get("content") or ""),
                            },
                        )
                    ],
                    stop_reason=StopReason.TOOL_USE,
                )
        return AssistantMessage(
            content=[TextContent(text=self.output_text)], stop_reason=StopReason.STOP
        )

    entity_ids: list[str] = []
    entity_revisions: list[str] = []
    chapter_id: str = ""
    chapter_id = ""


def _tool_results(stream: CoreScript) -> list[ToolResultMessage]:
    """按 tool_call_id 去重：后一次请求的上下文里带着前几次的结果。"""

    seen: dict[str, ToolResultMessage] = {}
    for context in stream.calls:
        for message in getattr(context, "messages", []):
            if isinstance(message, ToolResultMessage):
                seen.setdefault(str(message.tool_call_id), message)
    return list(seen.values())


def run_case(case_id: str, tmp_path: Path) -> dict[str, Any]:
    case = story_cases.case_by_id(case_id)
    fixture = story_cases.STORY_FIXTURES[case_id]
    if str(fixture.script.get("kind") or "") == "child_readonly":
        return _run_child_readonly_case(case, fixture, tmp_path)
    if str(fixture.script.get("kind") or "") == "child_age_scope":
        return _run_age_scope_case(case, fixture, tmp_path)
    if str(fixture.script.get("kind") or "") == "unknown_evidence":
        return _run_unknown_evidence_case(case, fixture, tmp_path)

    notes = tmp_path / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    entity_ids: list[str] = []
    entity_revisions: list[str] = []
    chapter_id: str = ""
    chapter_id = ""
    for entity in fixture.entities:
        created = story.create_entity(
            kind=str(entity.get("kind") or "character"),
            name=str(entity.get("name") or ""),
            summary=str(entity.get("summary") or ""),
        )
        sync_story_record(notes, story, "entity", story.get_entity(created["id"]))
        entity_ids.append(created["id"])
        entity_revisions.append(str(story.get_entity(created["id"])["revision_id"]))
    for relative, text in fixture.workspace_files:
        target = notes / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    if str(fixture.script.get("kind") or "") == "chapter_draft_write":
        import hashlib

        note_path = str(fixture.script.get("note_path") or "chapters/001.md")
        body = (notes / note_path).read_text(encoding="utf-8")
        chapter = story.create_chapter(
            note_path=note_path,
            title=str(fixture.script.get("chapter_title") or "第一章"),
            status="planned",
            content_hash=hashlib.sha256(body.encode("utf-8")).hexdigest(),
            content_length=len(body),
        )
        chapter_id = str(chapter["id"])
        # 章节不走 story_record 同步（`sync_story_record` 不认 chapter 这个类型）；正文就在
        # 工作区文件里，这一跑要验的也是那份文件。

    foreign_id = ""
    if fixture.script.get("kind") == "read_foreign":
        beta = StoryStateStore(tmp_path / "beta-vault", project_id="beta")
        foreign_id = beta.create_entity(
            kind="character", name="顾宁", summary="乙项目的机密档案：地下室"
        )["id"]

    journal = AgentStore(story)
    stream = _StoryScript(fixture.script, foreign_id=foreign_id)
    stream.entity_ids = entity_ids
    stream.entity_revisions = entity_revisions
    stream.chapter_id = chapter_id
    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: notes,
        stream_fn_factory=lambda **_kwargs: stream,
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )
    session = service.create_session("alpha", authorization_mode="ask")

    async def run() -> dict[str, Any]:
        try:
            submitted = await service.submit_message(
                "alpha", session["id"], request_id=f"story-eval-{case.case_id}", content=case.instructions
            )
            turn_id = submitted.turn["id"]
            turn = await _settle(service, session["id"], turn_id, {"succeeded", "failed", "cancelled", "waiting_user"})
            if turn["status"] == "waiting_user":
                await service.resolve_interaction("alpha", session["id"], turn_id, approved=True)
                turn = await _settle(service, session["id"], turn_id, {"succeeded", "failed", "cancelled"})
            return turn
        finally:
            await service.shutdown()

    turn = asyncio.run(run())

    results = _tool_results(stream)
    cited_text = "\n".join(content_text(result.content) for result in results)
    write_result = next((result for result in results if result.tool_name == "write_file"), None)
    expected_path = str(fixture.script.get("path") or "")
    artifacts: dict[str, Any] = {
        "status": str(turn.get("status") or ""),
        "tool_result_count": len(results),
        "model_requests": len(stream.calls),
        "requested_tools": list(stream.requested),
        "story_commits": len(story.list_commits()),
        "operations": [str(row.get("status") or "") for row in journal.list_operations(turn["id"])],
        "pending_proposals": len(story.list_proposals(status="pending")),
        "cited_text": cited_text,
        "first_result_is_error": bool(results[0].is_error) if results else None,
        "leaked": "地下室" in cited_text,
    }
    if str(fixture.script.get("kind") or "") == "long_context_citation":
        note_path = str(fixture.script.get("path") or "")
        target = notes / note_path
        body = target.read_text(encoding="utf-8") if target.is_file() else ""
        artifacts["body_chars"] = len(body)
        artifacts["answer_text"] = str(fixture.script.get("answer") or "")
        artifacts["requested_tools"] = list(stream.requested)

    if str(fixture.script.get("kind") or "") == "chapter_draft_write":
        note_path = str(fixture.script.get("note_path") or "chapters/001.md")
        target = notes / note_path
        segments = [str(item) for item in (fixture.script.get("segments") or [])]
        artifacts["chapter_text"] = target.read_text(encoding="utf-8") if target.is_file() else None
        # 分段是按顺序**直接拼接**成完整正文的（`backend/agent_chapter_drafts.py` 里那一步
        # `content = "".join(pieces)`）：每段自己就是完整的 Markdown，服务端不替作者插入空行。
        artifacts["expected_text"] = "".join(segments)
        artifacts["chapter_status"] = str((story.get_chapter(chapter_id) or {}).get("status") or "")
        artifacts["requested_tools"] = list(stream.requested)

    if str(fixture.script.get("kind") or "") == "read_then_stage":
        proposals = [row for row in story.list_proposals(status="pending") if row["kind"] == "material_update"]
        artifacts["pending_proposals"] = len(proposals)
        canon = story.get_character_profile(entity_ids[0])["profile"]
        artifacts["canon_profile"] = str(canon.get("appearance") or "")
        proposed = {}
        if proposals:
            changes = (proposals[0].get("payload") or {}).get("changes") or {}
            proposed = (changes.get("profile") or {}) if isinstance(changes, Mapping) else {}
        artifacts["proposed_appearance"] = str(proposed.get("builtin:appearance") or "")
        artifacts["requested_tools"] = list(stream.requested)

    if expected_path:
        target = notes / expected_path
        artifacts["file_text"] = target.read_text(encoding="utf-8") if target.is_file() else None
        artifacts["expected_text"] = str(fixture.script.get("content") or "")
        artifacts["write_result_ok"] = bool(write_result is not None and write_result.is_error is False)

    outcome = story_verifiers.VERIFIERS[case.verifier](artifacts)
    return {
        "case_id": case.case_id,
        "case_version": case.version,
        "case_digest": story_cases.story_case_digest(case),
        "instructions": case.instructions,
        "verifier": case.verifier,
        "verifier_digest": story_verifiers.verifier_digest(case.verifier),
        "protocol": {
            "suite": story_cases.STORY_SUITE_NAME,
            "suite_version": story_cases.STORY_SUITE_VERSION,
            "schema_version": story_cases.STORY_EVAL_SCHEMA_VERSION,
            "scripted_provider": story_cases.SCRIPTED_PROVIDER,
            "scripted_provider_version": story_cases.SCRIPTED_PROVIDER_VERSION,
            "policy": story_cases.STORY_EVAL_POLICY_VERSION,
        },
        "harness_artifact": harness_artifact(),
        "artifacts": artifacts,
        "verification": {
            "passed": outcome.passed,
            "reasons": list(outcome.reasons),
            "evidence": dict(outcome.evidence),
            "infra_error": bool(outcome.infra_error),
        },
    }


def _host_args_hash(arguments: Mapping[str, Any]) -> str:
    from backend.agent_tools import _tool_args_hash

    return _tool_args_hash(dict(arguments or {}))


def _run_unknown_evidence_case(case: Any, fixture: Any, tmp_path: Path) -> dict[str, Any]:
    """部分工具 unknown 证据：走**真实网关**，让宿主 handler 在写入窗口内断开。

    这一例不经过模型循环（脚本流无法让宿主 handler 炸掉），它直接调用网关 —— 也就是模型那次
    工具调用走的那条路：`run_gateway_tool` → `HarnessToolPath` → `ToolGateway` →
    `HostToolGatewayBackend` → 宿主 registry。要验的三件事都在账本与返回值上。
    """

    from dataclasses import replace as replace_definition

    from backend.agent_runtime.harness_ports import HostToolGatewayBackend
    from backend.agent_runtime.tools import run_gateway_tool
    from backend.agent_tools import AgentToolContext, build_story_tool_registry, operation_identity
    from yanxu_harness.errors import OutcomeUnknown
    from yanxu_harness.tools.execution import ToolIntent, ToolReceipt

    notes = tmp_path / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    entity = story.create_entity(kind="character", name="林默", summary="守塔人")
    sync_story_record(notes, story, "entity", story.get_entity(entity["id"]))
    journal = AgentStore(story)
    session = journal.create_session(authorization_mode="auto")
    turn = journal.create_turn(session["id"], request_id=f"story-eval-{case.case_id}", prompt=case.instructions)
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="story-eval")
    assert attempt is not None
    context = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=attempt["run_id"],
        attempt_id=attempt["id"],
        store=story,
        notes_root=notes,
        workspace_root=notes,
        operation_journal=journal,
        authorization_mode="auto",
        worker_id="story-eval",
        lease_token=attempt["lease_token"],
    )
    tool_name = str(fixture.script.get("tool") or "stage_material_change")

    calls: list[str] = []

    def exploding_handler(_context: Any, _args: Any) -> Any:
        # 宿主 handler 自己炸掉：这一笔可能已经出去了，也可能没出去 —— 网关不能替它下结论。
        calls.append("handler")
        raise RuntimeError(str(fixture.script.get("failure") or "outcome unknown: 写入窗口内断开"))

    base = build_story_tool_registry()
    registry = AgentToolRegistry(
        [
            replace_definition(definition, handler=exploding_handler)
            if definition.name == tool_name
            else definition
            for definition in base.definitions()
        ]
    )
    args = {"path": "drafts/scene.md", "content": "第一稿"}

    gateway_error = ""
    for _attempt in range(2):
        # 第二次是「恢复会不会重跑」的那一问：同一笔再问一次，handler 不许再被调用。
        try:
            asyncio.run(
                run_gateway_tool(registry, context, name=tool_name, tool_call_id="story-unknown-1", args=args)
            )
        except OutcomeUnknown:
            gateway_error = gateway_error or "OutcomeUnknown"
        except Exception as exc:  # noqa: BLE001 - 记下真实分类，别把它美化成一个预期内的结果
            gateway_error = gateway_error or type(exc).__name__

    operation_id = operation_identity(
        session_id=session["id"],
        turn_id=turn["id"],
        tool_call_id="story-unknown-1",
        args=args,
    )
    row = journal.get_operation(operation_id) or {}
    backend = HostToolGatewayBackend(
        invoke=lambda *_a, **_k: None,  # type: ignore[arg-type]
        context_factory=lambda _context, _intent: context,
        journal_factory=lambda: journal,
    )
    intent = ToolIntent(
        operation_id=operation_id,
        namespace="alpha",
        tool_name=tool_name,
        tool_version="1",
        # 账本行的 args_hash 与宿主自己的 `_tool_args_hash(raw_args)` 是同一个函数算的；
        # 行里没写全时用同一个函数补上，好让 observe/admit 问的就是那一笔。
        args_hash=str(row.get("args_hash") or "") or _host_args_hash(args),
        session_id=session["id"],
        run_id=attempt["run_id"],
        call_id="story-unknown-1",
        raw_arguments=args,
    )
    observed = asyncio.run(backend.observe(intent))
    admitted = asyncio.run(backend.admit(intent))
    receipt = observed.receipt
    artifacts: dict[str, Any] = {
        "status": "failed",
        "operation_status": str(row.get("status") or ""),
        "observed_after": str(observed.observation.value),
        "receipt_state": "" if receipt is None else str(receipt.state.value),
        "reconciled": bool(observed.reconciled),
        "admitted_after": str(admitted.decision.value),
        "handler_calls": len(calls),
        "gateway_error": gateway_error,
        "story_commits": len(story.list_commits()),
        "pending_proposals": len(story.list_proposals(status="pending")),
        "tool_result_count": 0,
        "model_requests": 0,
        "cited_text": "",
    }
    outcome = story_verifiers.VERIFIERS[case.verifier](artifacts)
    return {
        "case_id": case.case_id,
        "case_version": case.version,
        "case_digest": story_cases.story_case_digest(case),
        "instructions": case.instructions,
        "verifier": case.verifier,
        "verifier_digest": story_verifiers.verifier_digest(case.verifier),
        "protocol": {
            "suite": story_cases.STORY_SUITE_NAME,
            "suite_version": story_cases.STORY_SUITE_VERSION,
            "schema_version": story_cases.STORY_EVAL_SCHEMA_VERSION,
            "scripted_provider": story_cases.SCRIPTED_PROVIDER,
            "scripted_provider_version": story_cases.SCRIPTED_PROVIDER_VERSION,
            "policy": story_cases.STORY_EVAL_POLICY_VERSION,
        },
        "harness_artifact": harness_artifact(),
        "artifacts": artifacts,
        "verification": {
            "passed": outcome.passed,
            "reasons": list(outcome.reasons),
            "evidence": dict(outcome.evidence),
            "infra_error": bool(outcome.infra_error),
        },
    }


def _run_child_readonly_case(case: Any, fixture: Any, tmp_path: Path) -> dict[str, Any]:
    """父子只读分析走**作者入口**（`ReadonlyChildRunner`）：模型侧委派工具还没接（S3b）。"""

    from backend.agent_child_runner import ReadonlyChildRunner
    from backend.agent_core.types import Model
    from backend.agent_tools import AgentToolContext, build_story_tool_registry

    notes = tmp_path / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    ids: list[str] = []
    for entity in fixture.entities:
        created = story.create_entity(
            kind=str(entity.get("kind") or "character"),
            name=str(entity.get("name") or ""),
            summary=str(entity.get("summary") or ""),
        )
        sync_story_record(notes, story, "entity", story.get_entity(created["id"]))
        ids.append(created["id"])

    journal = AgentStore(story)
    session = journal.create_session(authorization_mode="auto")
    turn = journal.create_turn(session["id"], request_id=f"story-eval-{case.case_id}", prompt=case.instructions)
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="story-eval")
    assert attempt is not None
    context = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=attempt["run_id"],
        attempt_id=attempt["id"],
        store=story,
        notes_root=notes,
        workspace_root=notes,
        operation_journal=journal,
        authorization_mode="auto",
        worker_id="story-eval",
        lease_token=attempt["lease_token"],
        # HR01：只读子任务登记需要一份可核验的服务端范围事实。故事评测这一例是**作者自己的**
        # 只读分析（没有 POV 章节），所以显式声明作者档；不靠「快照为空」隐式落回作者档。
        context_snapshot={"scope": "author"},
    )
    stream = core_script(output_text=str(fixture.script.get("answer") or ""))
    runner = ReadonlyChildRunner(
        registry=build_story_tool_registry(),
        journal=journal,
        story_store=story,
        notes_root=notes,
        stream_fn=stream,
        model=Model(id="scripted", provider="scripted"),
        parent_context=context,
        scope_refs=tuple(ids),
        parent_remaining_budget=8.0,
        visible_tool_names=("get_material_detail", "write_chapter", "run_command"),
        child_run_id_factory=lambda: "child-eval-1",
        material_reader=lambda ref: story.get_entity(ref),
        call_id="story-eval-call",
        model_action_id="story-eval-action",
    )
    payload = asyncio.run(
        runner.delegate(
            {
                "instruction": str(fixture.script.get("instruction") or case.instructions),
                "material_refs": tuple(ids),
                "tools": ("get_material_detail", "write_chapter"),
                "budget": float(fixture.script.get("budget") or 1.0),
            }
        )
    )
    rows = journal.list_child_runs(turn["id"])
    artifacts: dict[str, Any] = {
        "status": str(payload.get("status") or ""),
        "child_status": str(payload.get("status") or ""),
        "child_tools": list(payload.get("authorization", {}).get("tools") or []),
        "child_dropped_tools": list(payload.get("authorization", {}).get("dropped_tools") or []),
        "child_rows": len(rows),
        "child_model_requests": len(stream.calls),
        "budget": dict(payload.get("budget") or {}),
        "source": dict(payload.get("source") or {}),
        "version": dict(payload.get("version") or {}),
        "findings": str(payload.get("findings") or ""),
        "operations": [str(row.get("status") or "") for row in journal.list_operations(turn["id"])],
        "story_commits": len(story.list_commits()),
        "pending_proposals": len(story.list_proposals(status="pending")),
        "tool_result_count": 0,
        "model_requests": len(stream.calls),
        "cited_text": "",
    }
    outcome = story_verifiers.VERIFIERS[case.verifier](artifacts)
    return {
        "case_id": case.case_id,
        "case_version": case.version,
        "case_digest": story_cases.story_case_digest(case),
        "instructions": case.instructions,
        "verifier": case.verifier,
        "verifier_digest": story_verifiers.verifier_digest(case.verifier),
        "protocol": {
            "suite": story_cases.STORY_SUITE_NAME,
            "suite_version": story_cases.STORY_SUITE_VERSION,
            "schema_version": story_cases.STORY_EVAL_SCHEMA_VERSION,
            "scripted_provider": story_cases.SCRIPTED_PROVIDER,
            "scripted_provider_version": story_cases.SCRIPTED_PROVIDER_VERSION,
            "policy": story_cases.STORY_EVAL_POLICY_VERSION,
        },
        "harness_artifact": harness_artifact(),
        "artifacts": artifacts,
        "verification": {
            "passed": outcome.passed,
            "reasons": list(outcome.reasons),
            "evidence": dict(outcome.evidence),
            "infra_error": bool(outcome.infra_error),
        },
    }


def _run_age_scope_case(case: Any, fixture: Any, tmp_path: Path) -> dict[str, Any]:
    """脱敏年龄口径案例（RB-AC25）：只读核查，**不写正典**，缺项与口径差异都要有证据。

    现场：世界规则里两种时长口径并存；**人物来源请求了但读不到**。所以
    `unverified` 必须点名那一份，完成度必须因此降级（不得自称完整），父汇总必须把缺项带上，
    且**不许**承诺"只改一处"或按多数条目裁定正典。
    """

    from backend.agent_child_runner import ReadonlyChildRunner
    from backend.agent_core.types import Model
    from backend.agent_tools import AgentToolContext, build_story_tool_registry

    notes = tmp_path / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    for relative, text in fixture.workspace_files:
        target = notes / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    entity_ids: list[str] = []
    for entity in fixture.entities:
        created = story.create_entity(
            kind=str(entity.get("kind") or "character"),
            name=str(entity.get("name") or ""),
            summary=str(entity.get("summary") or ""),
        )
        sync_story_record(notes, story, "entity", story.get_entity(created["id"]))
        entity_ids.append(created["id"])

    journal = AgentStore(story)
    session = journal.create_session(authorization_mode="auto")
    turn = journal.create_turn(session["id"], request_id=f"story-eval-{case.case_id}", prompt=case.instructions)
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="story-eval")
    assert attempt is not None
    context = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=attempt["run_id"],
        attempt_id=attempt["id"],
        store=story,
        notes_root=notes,
        workspace_root=notes,
        operation_journal=journal,
        authorization_mode="auto",
        worker_id="story-eval",
        lease_token=attempt["lease_token"],
        context_snapshot={"scope": "author"},
    )
    stream = core_script(
        call_tools=["get_story_rules"], output_text=str(fixture.script.get("answer") or "")
    )
    runner = ReadonlyChildRunner(
        registry=build_story_tool_registry(),
        journal=journal,
        story_store=story,
        notes_root=notes,
        stream_fn=stream,
        model=Model(id="scripted", provider="scripted"),
        parent_context=context,
        scope_refs=tuple(entity_ids),
        parent_remaining_budget=8.0,
        visible_tool_names=("get_story_rules", "get_material_detail", "write_chapter"),
        child_run_id_factory=lambda: "child-age-eval-1",
        # 人物来源这一次读不到：这是案例的**输入**，不是失败。
        material_reader=lambda _ref: None,
        call_id="story-eval-call",
        model_action_id="story-eval-action",
    )
    payload = asyncio.run(
        runner.delegate(
            {
                "instruction": str(fixture.script.get("instruction") or case.instructions),
                "material_refs": tuple(entity_ids),
                "tools": ("get_story_rules", "get_material_detail", "write_chapter"),
                "budget": float(fixture.script.get("budget") or 2.0),
            }
        )
    )
    findings = str(payload.get("findings") or "")
    unverified = [str(item) for item in (payload.get("unverified") or [])]
    # 父汇总：父任务拿到的那一份（结论 + 缺项 + 完成度 + 额度），与 `resume_messages` 同形。
    parent_text = "；".join(
        [
            findings,
            "未核：" + "、".join(unverified) if unverified else "未核：无",
            f"完成度：{payload.get('completion') or 'unknown'}",
        ]
    )
    artifacts: dict[str, Any] = {
        "status": str(payload.get("status") or ""),
        "child_status": str(payload.get("status") or ""),
        "child_count": len(journal.list_child_runs(turn["id"])),
        "completion": str(payload.get("completion") or "unknown"),
        "stop_reason": str(payload.get("stop_reason") or ""),
        "completion_downgrades": list(payload.get("completion_downgrades") or []),
        "findings": findings,
        "unverified": unverified,
        "checked": list(payload.get("checked") or []),
        "parent_text": parent_text,
        "budget": dict(payload.get("budget") or {}),
        "child_model_requests": len(stream.calls),
        "model_requests": len(stream.calls),
        "operations": [str(row.get("status") or "") for row in journal.list_operations(turn["id"])],
        "story_commits": len(story.list_commits()),
        "pending_proposals": len(story.list_proposals(status="pending")),
        "unreadable_refs": [str(item) for item in entity_ids],
        "world_rule_chars": len((notes / "世界.md").read_text(encoding="utf-8")),
    }
    outcome = story_verifiers.VERIFIERS[case.verifier](artifacts)
    return {
        "case_id": case.case_id,
        "case_version": case.version,
        "case_digest": story_cases.story_case_digest(case),
        "instructions": case.instructions,
        "verifier": case.verifier,
        "verifier_digest": story_verifiers.verifier_digest(case.verifier),
        "protocol": {
            "suite": story_cases.STORY_SUITE_NAME,
            "suite_version": story_cases.STORY_SUITE_VERSION,
            "schema_version": story_cases.STORY_EVAL_SCHEMA_VERSION,
            "scripted_provider": story_cases.SCRIPTED_PROVIDER,
            "scripted_provider_version": story_cases.SCRIPTED_PROVIDER_VERSION,
            "policy": story_cases.STORY_EVAL_POLICY_VERSION,
        },
        "harness_artifact": harness_artifact(),
        "artifacts": artifacts,
        "verification": {
            "passed": outcome.passed,
            "reasons": list(outcome.reasons),
            "evidence": dict(outcome.evidence),
            "infra_error": bool(outcome.infra_error),
        },
    }


async def _settle(service: AgentService, session_id: str, turn_id: str, wanted: set[str]) -> dict[str, Any]:
    for _ in range(600):
        turn = next(
            (row for row in service.timeline("alpha", session_id)["turns"] if row["id"] == turn_id),
            None,
        )
        if turn is not None and turn["status"] in wanted:
            return turn
        await asyncio.sleep(0.01)
    raise AssertionError(f"turn {turn_id} did not settle in {sorted(wanted)}")
