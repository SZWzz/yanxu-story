"""公共 DTO 边界：作者可查看有界思考事件，但不能收到原始 Provider 内容。

成功回合通过生产适配器和 HTTP 桩运行（不注入 `stream_fn_factory`），扫描 timeline、事件和
台账投影，确认专用 thinking 文本经过 `assistant_thinking_delta` 可见，而 Provider 私有帧、
续传签名和凭据仍被隔离。可见回答作为正对照，防止「什么都不外发」造成假绿。
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from backend.agent_service import AgentService
from backend.agent_store import AgentStore
from backend.agent_contracts import public_event, public_pending, public_turn
from backend.agent_capability_status import stable_capability_request_id
from backend.ai import update_model_settings
from backend.story_state import StoryStateStore

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wire_fixture import WireFixture, delta, done_frame, frame, stream_plan  # noqa: E402

ANSWER = "潮水退到第三道石阶就停了。"
REASON_MARKER = "内部推理-绝不出现在浏览器-9F31"
VENDOR_RAW_KEY = "xVendorPrivateFrameBlob"
SENTINEL_KEY = "sk-DTO-leak-canary-never-echo"


def test_public_pending_exposes_only_the_fixed_approval_revalidation_code():
    pending = public_pending({
        "id": "batch-1",
        "kind": "approval",
        "items": [{
            "interaction_id": "int-1",
            "kind": "approval",
            "revalidation_code": "approval_revalidation_required",
            "internal_reason": "do not expose",
        }],
    })

    assert pending is not None
    assert pending["items"][0]["revalidation_code"] == "approval_revalidation_required"
    assert "internal_reason" not in pending["items"][0]


def test_public_event_exposes_thinking_text_but_not_provider_signatures():
    event = public_event({
        "id": "event-1",
        "session_id": "session-1",
        "project_id": "alpha",
        "turn_id": "turn-1",
        "sequence": 3,
        "type": "assistant_thinking_delta",
        "status": "running",
        "payload": {
            "activity": "thinking",
            "thinking_delta": REASON_MARKER,
            "thinking_signature": "provider-signature-must-stay-private",
            "signature": "provider-signature-must-stay-private",
        },
    })

    assert event is not None
    assert event["sequence"] == 3
    assert event["type"] == "assistant_thinking_delta"
    assert event["payload"] == {"activity": "thinking", "thinking_delta": REASON_MARKER}


def test_public_turn_maps_legacy_or_unknown_capability_enums_to_unknown_not_active():
    project_id = "alpha"
    session_id = "session-1"
    turn_id = "turn-1"
    request_id = stable_capability_request_id(
        project_id=project_id,
        session_id=session_id,
        turn_id=turn_id,
        tool_call_id="call-1",
        capability="materials.read",
    )
    assert request_id is not None

    turn = public_turn({
        "id": turn_id,
        "session_id": session_id,
        "project_id": project_id,
        "context": {
            "_agent_capability_status_v1": [{
                "status_schema_version": 1,
                "request_id": request_id,
                "source_tool_call_id": "call-1",
                "capability": "materials.read",
                "declaration_state": "future_active_state",
                "reason_code": "future_reason_code",
                "approval_requirement": "automatic",
                "next_action": "write_anyway",
                "exposure_version": 3,
            }],
        },
    })

    assert turn is not None
    row = turn["capability_statuses"][0]
    assert row["declaration_state"] == "unknown"
    assert row["reason_code"] == "legacy_status_unavailable"
    assert row["approval_requirement"] == "unknown"
    assert row["next_action"] == "inspect_status"
    assert row["exposure_version"] == 3
    assert "_agent_capability_status_v1" not in turn["context"]


def _run(coro: Any) -> Any:
    return asyncio.run(asyncio.wait_for(coro, timeout=25))


async def _one_turn(service: AgentService, store: AgentStore) -> tuple[str, dict[str, Any], list[dict[str, Any]]]:
    """提交与等待必须在同一个事件循环里：`submit_message` 的 worker 挂在当前 loop 上。"""
    session = service.create_session("alpha")
    session_id = session["id"]
    await service.submit_message("alpha", session_id, request_id="dto-1", content="写一句话")
    for _ in range(600):
        timeline = service.timeline("alpha", session_id)
        if timeline["turns"][0]["status"] in {"succeeded", "failed", "canceled", "outcome_unknown"}:
            return session_id, timeline, store.list_events(session_id)
        await asyncio.sleep(0.01)
    raise AssertionError("回合没有进入终态")


def test_a_successful_turn_exposes_author_thinking_but_no_raw_provider_content(tmp_path):
    raw_frame = {
        "id": "chatcmpl-private",
        "object": "chat.completion.chunk",
        "created": 1,
        "model": "leak-model",
        "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
        VENDOR_RAW_KEY: {"blob": "厂商私有帧"},
    }
    plan = stream_plan(
        delta(reasoning=REASON_MARKER),
        delta(content=ANSWER[:8]),
        delta(content=ANSWER[8:]),
        frame(f"data: {json.dumps(raw_frame, ensure_ascii=False)}\n\n"),
        done_frame(),
    )
    with WireFixture([plan]) as fixture:
        store = StoryStateStore(tmp_path, project_id="alpha")
        update_model_settings(store, provider="openai", base_url=fixture.base_url,
                              model="leak-model", api_key=SENTINEL_KEY)
        service = AgentService(lambda _pid: store, lambda _pid: tmp_path)
        journal = AgentStore(store)
        session_id, timeline, events = _run(_one_turn(service, journal))

    turn = timeline["turns"][0]
    assert turn["status"] == "succeeded", turn
    blob = json.dumps({"timeline": timeline, "events": events}, ensure_ascii=False, default=str)

    # 正对照：回答和专用 thinking 投影均对作者可见；这不等于原始 Provider 帧可见。
    assert ANSWER in blob, "对外载荷里连可见回答都没有 —— 这条扫描失去意义"
    assert REASON_MARKER in blob, "作者可见的 thinking 文本未进入时间线事件"
    assert turn.get("assistant_text") == ANSWER, turn
    for marker, why in (
        (VENDOR_RAW_KEY, "厂商私有帧的键名被顺带存了下来"),
        (SENTINEL_KEY, "凭据出现在给浏览器看的面上"),
        ("厂商私有帧", "厂商私有帧的值被顺带存了下来"),
        ("thinking_signature", "Provider 思考续传签名进入了对外载荷"),
    ):
        assert marker not in blob, f"{why}：{marker}"
