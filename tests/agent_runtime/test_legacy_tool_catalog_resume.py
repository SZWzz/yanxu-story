"""Upgrading the capability catalog must preserve previously paused approvals."""

import pytest

from backend.agent_core.types import StopReason
from backend.agent_service import AgentService
from backend.agent_store import AgentStore
from backend.agent_tools import AgentToolRegistry, build_story_tool_registry
from backend.story_state import StoryStateStore
from tests.agent_runtime.test_core_service_flow import (
    _registry, _resolve_and_wait, _said, _submit_and_wait, _text, stepping, tool_call,
)


# A small deployment's exact catalog before compact provider declarations.
OLD_CATALOG = (
    "Deployable tool capabilities (server catalog; ask for a group with request_tool_capabilities). "
    "`declared` means those tools are already in this request; `available` means they are declared from "
    "the next batch; `capacity_limited` means this model's window could not hold them this turn, and a "
    "request for them will report the same capacity limit. The catalog grants no permission: every write "
    "still follows the current authorization mode, and asking for a group never approves an operation."
    "\n- routing.discovery [read, declared] 按当前任务申请额外工具声明，不执行工具或授予权限。 (touches: -)"
    "\n- workspace.read [read, declared] 列出、读取、提取或搜索当前项目工作区文件。 (touches: -)"
    "\n- workspace.write [write, declared] 写入或应用补丁到项目工作区。 (touches: workspace.files)"
)


@pytest.mark.parametrize("case", [
    "approved", "declined", "edited_catalog", "edited_instructions", "wrong_hash", "new_record", "policy_changed",
])
def test_only_an_exact_pre_upgrade_approval_resumes(tmp_path, monkeypatch, case, caplog):
    def registry():
        host = build_story_tool_registry()
        workspace = _registry(tmp_path)
        return AgentToolRegistry([
            workspace.get("read_file"), workspace.get("write_file"),
            *(host.get(name) for name in (
                "list_directory", "read_document", "search_files", "apply_patch", "request_tool_capabilities",
            )),
        ])

    target = tmp_path / "out.md"
    target.write_text("旧文", encoding="utf-8")
    stream = stepping(
        _said(tool_call("read", "read_file", {"path": "out.md"}), stop=StopReason.TOOL_USE),
        _said(tool_call("write", "write_file", {"path": "out.md", "content": "新文"}), stop=StopReason.TOOL_USE),
        _said(_text("已处理")),
    )
    store = StoryStateStore(tmp_path, project_id="alpha")
    service = AgentService(
        lambda _project: store, lambda _project: tmp_path, stream_fn_factory=lambda **_kwargs: stream,
        registry_factory=registry, tool_routing_mode="routed", heartbeat_interval=0.02,
    )
    journal = AgentStore(store)
    session = service.create_session("alpha", authorization_mode="ask")
    with monkeypatch.context() as old:
        old_text = OLD_CATALOG.replace("workspace.files", "other") if case == "edited_catalog" else OLD_CATALOG
        old.setattr("backend.agent_harness.capability_catalog_text", lambda **_kwargs: old_text)
        waiting = _submit_and_wait(
            service, session["id"], "upgrade", "修改文件 out.md", {"waiting_user", "failed", "succeeded"},
        )
    assert waiting["status"] == "waiting_user", waiting
    record = journal.load_checkpoint_record(waiting["id"])
    payload = record["payload"]
    if case != "new_record":
        payload["tool_exposure_manifest"].pop("declaration_order")
    assert payload["instructions_fingerprint"] and old_text in payload["messages"][0]["content"]
    if case == "edited_instructions":
        payload["messages"][0]["content"] += "\nUnexpected instruction"
    if case == "wrong_hash":
        payload["instructions_fingerprint"] = "0" * 64
    if case == "policy_changed":
        payload["policy_fingerprint"] = "0" * 64
    journal.save_checkpoint(
        record, session_id=session["id"], turn_id=waiting["id"],
        attempt_id=record["attempt_id"], run_id=record["run_id"],
    )
    done = _resolve_and_wait(
        service, session["id"], waiting["id"], {"succeeded", "failed"}, approved=case != "declined",
    )
    if case in {"approved", "declined"}:
        assert done["status"] == "succeeded", done
        assert len(stream.calls) == 3
        resumed_prompt = stream.calls[-1][1].messages[0].content
        assert "Deployable tool capabilities (request_tool_capabilities)" in resumed_prompt
        assert OLD_CATALOG not in resumed_prompt
    else:
        assert done["status"] == "failed", done
        label = "知识政策" if case == "policy_changed" else "指令"
        assert f"checkpoint 的{label}指纹为空或已变化" in caplog.text
        assert len(stream.calls) == 2
    assert target.read_text(encoding="utf-8") == ("新文" if case == "approved" else "旧文")
