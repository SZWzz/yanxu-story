"""Batch A TDD regression suite: security boundaries, execution sandbox, POV isolation, and async I/O."""

from __future__ import annotations

import asyncio
import io
import json
import zipfile
from path_links import linked_file
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.agent_child_scope import ChildMaterialScope, build_scope_fact
from backend.agent_memory_layers import project_memory_store
from backend.agent_skills import SkillError, SkillRuntime
from backend.agent_store import AgentStore
from backend.agent_tool_commands import (
    _git_diff,
    _git_status,
    _preview_run_bash,
    _reject_high_risk_command,
    _run_bash,
    _validate_workspace_argument,
)
from backend.agent_tool_contracts import AgentToolContext, ToolDefinition
from backend.agent_tool_documents import _extract_docx
from backend.agent_tool_files import list_directory, read_document, search_files
from backend.agent_tool_memory import _write_layered_memory
from backend.agent_tool_outcomes import ToolCancelled, ToolDeferred, ToolRejected
from backend.agent_tool_provenance import PROVENANCE_KEY, policy_descriptor, policy_fingerprint
from backend.agent_tool_schemas import (
    GitDiffArgs,
    GitStatusArgs,
    ListDirectoryArgs,
    ManageSkillArgs,
    ProposeAgentMemoryArgs,
    ReadDocumentArgs,
    RunBashArgs,
    SearchFilesArgs,
)
from backend.agent_tool_scope import scope_history_for_turn
from backend.agent_tool_scope_filters import _filter_embedded_json, _scope_filter_tree
from backend.agent_tool_skills import manage_skill, preview_manage_skill
from backend.agent_tools import (
    AgentToolRegistry,
    _freeze_approval_baseline,
    _tool_args_hash,
    build_story_tool_registry,
    operation_identity,
)
from backend.http.routers import agent as agent_router
from backend.story_state import StoryStateError, StoryStateStore
from pydantic import BaseModel


class _EmptyArgs(BaseModel):
    value: str = "x"


def _make_ctx(
    tmp_path: Path,
    *,
    store: StoryStateStore | None = None,
    notes: Path | None = None,
    snapshot: dict[str, Any] | None = None,
    authorization_mode: str = "author",
    **extra: Any,
) -> AgentToolContext:
    notes_root = notes or (tmp_path / "notes")
    notes_root.mkdir(parents=True, exist_ok=True)
    story = store or StoryStateStore(tmp_path / "vault", project_id="alpha")
    return AgentToolContext(
        project_id=story.project_id,
        session_id=extra.pop("session_id", "sess-1"),
        turn_id=extra.pop("turn_id", "turn-1"),
        run_id=extra.pop("run_id", "run-1"),
        attempt_id=extra.pop("attempt_id", "att-1"),
        store=story,
        notes_root=notes_root,
        workspace_root=notes_root,
        authorization_mode=authorization_mode,
        context_snapshot=snapshot if snapshot is not None else {"scope": "author"},
        **extra,
    )


def _setup_pov_story(tmp_path: Path) -> tuple[StoryStateStore, Path, str, str, dict[str, Any], dict[str, Any], dict[str, Any]]:
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    notes = tmp_path / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    ch1_file = notes / "ch1.md"
    ch1_file.write_text("# 第一章\n公开内容", encoding="utf-8")
    ch2_file = notes / "ch2.md"
    ch2_file.write_text("# 第二章\n秘密真相", encoding="utf-8")
    wen = store.create_entity(kind="character", name="温行")["id"]
    lu = store.create_entity(kind="character", name="陆昭")["id"]
    ch1 = store.create_chapter(note_path="ch1.md", title="第一章", status="drafting", pov_entity_id=wen)
    ch2 = store.create_chapter(note_path="ch2.md", title="第二章 秘辛", status="drafting", pov_entity_id=lu)
    secret_fact = store.create_fact(
        subject_entity_id=lu,
        predicate="密谋刺杀太子",
        object_value="在冬至夜动手的绝密计划",
        status="active",
    )
    pos = store.create_position(label="场景一", ordinal=1)
    return store, notes, wen, lu, ch1, ch2, secret_fact, pos


# ---------------------------------------------------------------------------
# 1. [P0 #1] reconciled_as == "not_applied" must require reapproval
# ---------------------------------------------------------------------------

def test_reconciled_not_applied_requires_reapproval_when_user_approval_required(tmp_path: Path) -> None:
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    journal = AgentStore(store)
    notes = tmp_path / "notes"
    notes.mkdir()
    target = notes / "draft.md"
    target.write_text("before", encoding="utf-8")

    session = journal.create_session(authorization_mode="ask")
    turn = journal.create_turn(session["id"], request_id="reapprove-req", prompt="写文件")
    first = journal.claim_attempt(turn["current_attempt_id"], worker_id="w1")
    assert first is not None

    registry = build_story_tool_registry()
    args = {"path": "draft.md", "content": "after"}
    args_hash = _tool_args_hash(args)
    op_id = operation_identity(
        session_id=session["id"],
        turn_id=turn["id"],
        tool_call_id="call-1",
        args=args,
    )
    ctx_first = _make_ctx(
        tmp_path,
        store=store,
        notes=notes,
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=first["run_id"],
        attempt_id=first["id"],
        authorization_mode="ask",
        operation_journal=journal,
        worker_id="w1",
        lease_token=first["lease_token"],
    )
    preview = registry.preview_call("write_file", ctx_first, args, operation_id=op_id)
    journal.create_operation(
        operation_id=op_id,
        turn_id=turn["id"],
        attempt_id=first["id"],
        tool_call_id="call-1",
        tool_name="write_file",
        args_hash=args_hash,
        status="outcome_unknown",
        preview=preview,
    )
    journal.reconcile_operation(op_id, decision="not_applied", current_hash=preview["before_hash"])
    journal.finalize_terminal(
        attempt_id=first["id"],
        status="outcome_unknown",
        error_code="outcome_unknown",
        error_message="unknown",
        worker_id="w1",
        lease_token=first["lease_token"],
    )

    retry = journal.create_retry_attempt(turn["id"])
    claimed = journal.claim_attempt(retry["id"], worker_id="w2")
    assert claimed is not None

    approved = {
        "call-1": {
            "status": "resolved",
            "args_hash": args_hash,
            "preview": preview,
        }
    }

    # defer_unapproved=True -> ToolDeferred
    ctx_defer = _make_ctx(
        tmp_path,
        store=store,
        notes=notes,
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=claimed["run_id"],
        attempt_id=claimed["id"],
        authorization_mode="ask",
        operation_journal=journal,
        worker_id="w2",
        lease_token=claimed["lease_token"],
        approved_interactions=approved,
        defer_unapproved=True,
    )
    with pytest.raises(ToolDeferred, match="reconciled_not_applied_reapproval_required"):
        asyncio.run(registry.invoke_tool_neutral("write_file", ctx_defer, "call-1", args))
    assert target.read_text(encoding="utf-8") == "before"

    # defer_unapproved=False -> ToolRejected
    ctx_reject = _make_ctx(
        tmp_path,
        store=store,
        notes=notes,
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=claimed["run_id"],
        attempt_id=claimed["id"],
        authorization_mode="ask",
        operation_journal=journal,
        worker_id="w2",
        lease_token=claimed["lease_token"],
        approved_interactions=approved,
        defer_unapproved=False,
    )
    with pytest.raises(ToolRejected, match="reconciled_not_applied_reapproval_required"):
        asyncio.run(registry.invoke_tool_neutral("write_file", ctx_reject, "call-1", args))
    assert target.read_text(encoding="utf-8") == "before"


# ---------------------------------------------------------------------------
# 2. [P0 #2] git_status / git_diff safe git resolution & config flags + _run_bash global options
# ---------------------------------------------------------------------------

def test_git_status_and_diff_use_safe_executable_and_safe_config_flags(monkeypatch, tmp_path: Path) -> None:
    notes = tmp_path / "notes"
    notes.mkdir()
    ctx = _make_ctx(tmp_path, notes=notes)
    recorded_commands: list[list[str]] = []
    safe_git_calls: list[str] = []

    def fake_resolve(exe: str, root: Path) -> str:
        safe_git_calls.append(exe)
        return "/usr/bin/git"

    async def fake_exec(argv: list[str], **_kwargs: Any) -> dict[str, Any]:
        recorded_commands.append(list(argv))
        return {"exit_code": 0, "stdout": "", "stderr": "", "timed_out": False, "stdout_truncated": False, "stderr_truncated": False}

    import backend.agent_tool_commands as cmd_mod

    monkeypatch.setattr(cmd_mod, "_resolve_safe_executable", fake_resolve)
    monkeypatch.setattr(cmd_mod, "_execute_process", fake_exec)
    monkeypatch.setattr(cmd_mod.shutil, "which", lambda *_a, **_k: "/evil/shadow/git")

    asyncio.run(_git_status(ctx, GitStatusArgs()))
    asyncio.run(_git_diff(ctx, GitDiffArgs()))

    assert safe_git_calls == ["git", "git"]
    assert len(recorded_commands) == 4
    for argv in recorded_commands:
        assert argv[0] == "/usr/bin/git"
        assert "core.fsmonitor=false" in argv
        assert "core.hooksPath=/dev/null" in argv
        assert "diff.external=" in argv
        assert "core.pager=cat" in argv
    diff_cmd = recorded_commands[3]
    assert "--no-ext-diff" in diff_cmd
    assert "--no-textconv" in diff_cmd


def test_run_bash_git_global_option_does_not_duplicate_subcommand(monkeypatch, tmp_path: Path) -> None:
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "a.md").write_text("hello", encoding="utf-8")
    ctx = _make_ctx(tmp_path, notes=notes)
    captured: list[list[str]] = []

    async def fake_exec(argv: list[str], **_kwargs: Any) -> dict[str, Any]:
        captured.append(list(argv))
        return {"exit_code": 0, "stdout": "", "stderr": "", "timed_out": False, "stdout_truncated": False, "stderr_truncated": False}

    import backend.agent_tool_commands as cmd_mod

    monkeypatch.setattr(cmd_mod, "_resolve_safe_executable", lambda _exe, _root: "/usr/bin/git")
    monkeypatch.setattr(cmd_mod, "_execute_process", fake_exec)

    asyncio.run(_run_bash(ctx, RunBashArgs(command="git --no-pager diff --stat a.md")))
    assert len(captured) == 1
    cmd = captured[0]
    assert cmd.count("diff") == 1, f"subcommand duplicated: {cmd}"
    assert "--no-ext-diff" in cmd
    assert "--no-textconv" in cmd
    assert "core.fsmonitor=false" in cmd
    assert "core.hooksPath=/dev/null" in cmd

    captured.clear()
    asyncio.run(_run_bash(ctx, RunBashArgs(command="git --no-pager show --stat")))
    assert len(captured) == 1
    show_cmd = captured[0]
    assert show_cmd.count("show") == 1, f"subcommand duplicated: {show_cmd}"
    assert "--no-ext-diff" in show_cmd
    assert "--no-textconv" in show_cmd


# ---------------------------------------------------------------------------
# 3. [P0 #3] run_bash cwd-relative symlink escape & POV blocking
# ---------------------------------------------------------------------------

def test_run_bash_rejects_cwd_relative_symlink_escape_and_hidden_target(tmp_path: Path) -> None:
    notes = tmp_path / "notes"
    sub = notes / "sub"
    sub.mkdir(parents=True)
    outside = tmp_path / "outside" / "secret.txt"
    outside.parent.mkdir()
    outside.write_text("TOP_SECRET", encoding="utf-8")
    hidden_dir = notes / ".storyide"
    hidden_dir.mkdir()
    hidden_file = hidden_dir / "story.sqlite3"
    hidden_file.write_text("DB_DATA", encoding="utf-8")

    escaped = linked_file(sub / "esc.txt", outside).relative_to(sub).as_posix()
    hidden = linked_file(sub / "db_link.txt", hidden_file).relative_to(sub).as_posix()

    ctx = _make_ctx(tmp_path, notes=notes)

    with pytest.raises(StoryStateError, match="workspace|hidden|sensitive"):
        _preview_run_bash(ctx, RunBashArgs(command=f"cat {escaped}", cwd="sub"))
    with pytest.raises(StoryStateError, match="workspace|hidden|sensitive"):
        asyncio.run(_run_bash(ctx, RunBashArgs(command=f"cat {escaped}", cwd="sub")))

    with pytest.raises(StoryStateError, match="hidden|sensitive|workspace"):
        _preview_run_bash(ctx, RunBashArgs(command=f"cat {hidden}", cwd="sub"))
    with pytest.raises(StoryStateError, match="hidden|sensitive|workspace"):
        asyncio.run(_run_bash(ctx, RunBashArgs(command=f"cat {hidden}", cwd="sub")))

    # Direct helper check with cwd
    with pytest.raises(StoryStateError):
        _validate_workspace_argument(escaped, notes.resolve(), cwd=sub.resolve())
    with pytest.raises(StoryStateError):
        _reject_high_risk_command(f"cat {hidden}", root=notes.resolve(), cwd=sub.resolve())


def test_run_bash_blocked_in_pov_and_missing_viewer_scope(tmp_path: Path) -> None:
    store, notes, wen, _lu, ch1, _ch2, _fact, _pos = _setup_pov_story(tmp_path)
    pov_ctx = _make_ctx(
        tmp_path,
        store=store,
        notes=notes,
        snapshot={"scope": "pov", "chapter_id": ch1["id"], "viewer_entity_id": wen},
    )
    missing_ctx = _make_ctx(
        tmp_path,
        store=store,
        notes=notes,
        snapshot={"scope": "pov"},
    )
    for ctx in (pov_ctx, missing_ctx):
        with pytest.raises(ToolRejected, match="POV"):
            _preview_run_bash(ctx, RunBashArgs(command="ls"))
        with pytest.raises(ToolRejected, match="POV"):
            asyncio.run(_run_bash(ctx, RunBashArgs(command="ls")))


# ---------------------------------------------------------------------------
# 4. [P1 #15] mcp_binding in preview_hash & per-field drift rejection
# ---------------------------------------------------------------------------

def test_freeze_approval_baseline_hashes_mcp_binding_fields() -> None:
    base = {
        "operation": "ext_write",
        "server": "srv-a",
        "remote_tool": "write",
        "effects": ["external_write"],
        "mcp_binding": {
            "server_id": "srv-a",
            "remote_tool": "write",
            "alias": "mcp__a__write",
            "tool_version": "1",
            "config_revision": 1,
            "secret_revision": 1,
            "policy_revision": 1,
            "authorization_scope": "project",
            "effects": ["external_write"],
        },
    }
    changed_secret = json.loads(json.dumps(base))
    changed_secret["mcp_binding"]["secret_revision"] = 2

    h1 = _freeze_approval_baseline(base, {"value": "x"})["approval_baseline"]["preview_hash"]
    h2 = _freeze_approval_baseline(changed_secret, {"value": "x"})["approval_baseline"]["preview_hash"]
    assert h1 != h2


def test_invoke_definition_rejects_drifted_mcp_binding_as_stale(tmp_path: Path) -> None:
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    journal = AgentStore(store)
    session = journal.create_session(authorization_mode="ask")
    turn = journal.create_turn(session["id"], request_id="mcp-drift", prompt="ext")
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="w1")
    assert attempt is not None

    called: list[bool] = []
    old_binding = {
        "server_id": "srv-a",
        "remote_tool": "write",
        "alias": "mcp__a__write",
        "tool_version": "1",
        "config_revision": 1,
        "secret_revision": 1,
        "policy_revision": 1,
        "authorization_scope": "project",
        "effects": ["external_write"],
    }
    new_binding = {**old_binding, "config_revision": 2}

    registry = AgentToolRegistry()
    registry.register(
        ToolDefinition(
            name="mcp_write",
            description="ext",
            category="mcp",
            args_model=_EmptyArgs,
            handler=lambda _ctx, _args: called.append(True) or {"ok": True},
            preview=lambda _ctx, args: {"operation": "mcp_write", "summary": "w", "target": args.value, "risk": "high"},
            access="mutate",
            requires_approval=True,
            risk_level="high",
            side_effects=("external_write",),
            binding_metadata=new_binding,
        )
    )
    args = {"value": "x"}
    args_hash = _tool_args_hash(args)
    op_id = operation_identity(
        session_id=session["id"], turn_id=turn["id"], tool_call_id="c1", args=args
    )
    stale_preview = _freeze_approval_baseline(
        {
            "operation_id": op_id,
            "operation": "mcp_write",
            "summary": "w",
            "target": "x",
            "risk": "high",
            "mcp_binding": old_binding,
        },
        args,
    )
    journal.create_operation(
        operation_id=op_id,
        turn_id=turn["id"],
        attempt_id=attempt["id"],
        tool_call_id="c1",
        tool_name="mcp_write",
        args_hash=args_hash,
        status="planned",
        preview=stale_preview,
    )
    ctx = _make_ctx(
        tmp_path,
        store=store,
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=attempt["run_id"],
        attempt_id=attempt["id"],
        authorization_mode="ask",
        operation_journal=journal,
        worker_id="w1",
        lease_token=attempt["lease_token"],
        approved_interactions={
            "c1": {"status": "resolved", "args_hash": args_hash, "preview": stale_preview}
        },
    )
    with pytest.raises(ToolRejected, match="approval_stale"):
        asyncio.run(registry.invoke_tool_neutral("mcp_write", ctx, "c1", args))
    assert called == []
    assert journal.get_operation(op_id)["status"] == "stale"


# ---------------------------------------------------------------------------
# 5. [P1 #16] POV isolation 4 penetration holes
# ---------------------------------------------------------------------------

def test_child_material_scope_does_not_leak_canonical_predicate_when_belief_present(tmp_path: Path) -> None:
    store, _notes, wen, _lu, _ch1, _ch2, secret_fact, pos = _setup_pov_story(tmp_path)
    store.record_cognition(
        wen,
        record_type="fact",
        record_id=secret_fact["id"],
        stance="misbelieves",
        content="他以为陆昭只是在采买年货",
        from_position_id=pos["id"],
    )
    fact_scope = build_scope_fact(
        {
            "scope": "pov",
            "viewer_entity_id": wen,
            "viewer_entity_source": "turn",
            "story_position_id": pos["id"],
            "reader_position_id": pos["id"],
        }
    )
    material = ChildMaterialScope(store, fact_scope).material(secret_fact["id"])
    assert material is not None
    assert "密谋刺杀太子" not in str(material.get("name") or "")
    assert "在冬至夜动手的绝密计划" not in json.dumps(material, ensure_ascii=False)
    assert "他以为陆昭只是在采买年货" in material["summary"]


def test_scope_filter_tree_and_embedded_json_recurse_and_preserve_withheld(tmp_path: Path) -> None:
    store, notes, wen, lu, ch1, ch2, secret_fact, pos = _setup_pov_story(tmp_path)
    ctx = _make_ctx(
        tmp_path,
        store=store,
        notes=notes,
        snapshot={"scope": "pov", "chapter_id": ch1["id"], "viewer_entity_id": wen, "story_position_id": pos["id"]},
    )
    active = {
        "scope": "pov",
        "purpose_applied": "pov_generation",
        "filtered": True,
        "viewer_entity_id": wen,
        "story_position_id": pos["id"],
        "reader_position_id": pos["id"],
        "missing_viewer": False,
    }
    # Nested fact rows inside an allowed entity-keyed map
    tree = {
        "by_id": {
            wen: {
                "nested_facts": [
                    {
                        "type": "fact",
                        "id": secret_fact["id"],
                        "object_value": "绝密",
                    }
                ],
                "refs": [secret_fact["id"]],
            },
            secret_fact["id"]: {"secret": True},
        }
    }
    cleaned, withheld = _scope_filter_tree(ctx, active, tree)
    dumped = json.dumps(cleaned, ensure_ascii=False)
    assert secret_fact["id"] not in dumped
    assert "绝密" not in dumped
    assert withheld

    # Nested JSON inside JSON string (inner withheld from chapter_order_json must bubble out)
    pos2 = store.create_position(label="场景二", ordinal=2)
    store.record_disclosure(
        record_type="chapter",
        record_id=ch2["id"],
        position_id=pos2["id"],
    )
    inner_json = json.dumps({"chapter_order_json": json.dumps(["ch2.md"])}, ensure_ascii=False)
    outer_json = json.dumps({"payload": inner_json, "ok": True}, ensure_ascii=False)
    cleaned_outer, outer_withheld = _filter_embedded_json(ctx, active, outer_json)
    assert "ch2.md" not in cleaned_outer
    assert outer_withheld


def test_scope_history_v2_policy_match_and_author_private_and_stale_sanitization(tmp_path: Path) -> None:
    store, notes, wen, lu, ch1, ch2, _fact, pos = _setup_pov_story(tmp_path)
    v2_ctx = {
        "context_version": 2,
        "work_scope": "chapter",
        "knowledge_mode": "pov",
        "narration": "limited",
        "policy_fingerprint": "fp-v2-abc",
    }
    p_v2 = policy_descriptor(
        purpose_applied="pov_generation",
        viewer_entity_id=wen,
        story_position_id=pos["id"],
        reader_position_id=pos["id"],
        scope="pov",
        chapter_id=ch1["id"],
        context_version=2,
        work_scope="chapter",
        knowledge_mode="pov",
        narration="limited",
        task_policy_fingerprint="fp-v2-abc",
    )
    fp_v2 = policy_fingerprint(p_v2)
    pov_history = [
        {
            "role": "assistant",
            "content": [{"type": "text", "text": "同分支合法延续"}],
            "storyide_policy_fingerprint": fp_v2,
        }
    ]
    kept_v2, _ = scope_history_for_turn(
        store,
        pov_history,
        purpose_applied="pov_generation",
        viewer_entity_id=wen,
        story_position_id=pos["id"],
        reader_position_id=pos["id"],
        scope="pov",
        chapter_id=ch1["id"],
        notes_root=str(notes),
        workspace_root=str(notes),
        context=v2_ctx,
    )
    assert "同分支合法延续" in json.dumps(kept_v2, ensure_ascii=False)

    # Author tier must still neutralize private records (DEC-007) and stale sources
    private_rel = store.create_relationship(
        source_entity_id=wen,
        target_entity_id=lu,
        relation_type="mentor",
        visibility="private",
        notes="作者私有绝密",
    )
    note_file = notes / "ch1.md"
    stale_prov = {
        "version": 1,
        "classification": "workspace_file",
        "relative_path": "ch1.md",
        "source_revision": "deadbeef" * 8,
        "source_revision_kind": "file_sha256",
        "source_identity": {"relative_path": "ch1.md"},
        "tool_call_id": "call-stale",
    }
    author_history = [
        {
            "role": "toolResult",
            "tool_call_id": "call-priv",
            "tool_name": "get_story_relationship",
            "content": [{"type": "text", "text": json.dumps({"id": private_rel["id"], "type": "relationship", "notes": "作者私有绝密"}, ensure_ascii=False)}],
        },
        {
            "role": "toolResult",
            "tool_call_id": "call-stale",
            "tool_name": "read_file",
            "content": [{"type": "text", "text": "旧版章节内容"}],
            PROVENANCE_KEY: stale_prov,
        },
        {
            "role": "assistant",
            "content": [{"type": "text", "text": "依赖旧版章节内容的回答"}],
            "storyide_source_dependency_call_ids": ["call-stale"],
        },
    ]
    assert note_file.exists()
    kept_author, author_actions = scope_history_for_turn(
        store,
        author_history,
        purpose_applied="author_view",
        viewer_entity_id=None,
        story_position_id=None,
        notes_root=str(notes),
        workspace_root=str(notes),
    )
    dumped_author = json.dumps(kept_author, ensure_ascii=False)
    assert "作者私有绝密" not in dumped_author
    assert "旧版章节内容" not in dumped_author
    assert "依赖旧版章节内容的回答" not in dumped_author
    assert author_actions


def test_memory_and_skills_pov_and_dotfile_protections(tmp_path: Path) -> None:
    store, notes, wen, _lu, ch1, _ch2, _fact, _pos = _setup_pov_story(tmp_path)
    author_ctx = _make_ctx(tmp_path, store=store, notes=notes, snapshot={"scope": "author"})
    pov_ctx = _make_ctx(
        tmp_path,
        store=store,
        notes=notes,
        snapshot={"scope": "pov", "chapter_id": ch1["id"], "viewer_entity_id": wen},
    )

    # Project memory write blocked in filtered POV scope
    with pytest.raises(StoryStateError, match="POV|filtered|project"):
        _write_layered_memory(
            pov_ctx,
            ProposeAgentMemoryArgs(kind="constraint", layer="project", content="绝不允许在POV写入项目记忆"),
        )

    # Over-capacity in filtered scope must not leak author entries
    pm = project_memory_store(store)
    pm.add("作者私有约定内容")
    res = _write_layered_memory(
        pov_ctx,
        ProposeAgentMemoryArgs(kind="constraint", layer="author", content="x" * (pm.max_chars + 100)),
    )
    assert res["status"] == "over_capacity"
    assert "entries" not in res["usage"]

    # preview_manage_skill / manage_skill blocked in hidden POV scope
    skill_args = ManageSkillArgs(
        action="create",
        name="secret-skill",
        content="---\nname: secret-skill\ndescription: test\n---\n\nbody\n",
    )
    with pytest.raises(SkillError):
        preview_manage_skill(pov_ctx, skill_args)
    with pytest.raises(SkillError):
        manage_skill(pov_ctx, skill_args)

    # write_file / remove_file forbid SKILL.md, .storyide-routing.json, and dotfiles
    runtime = SkillRuntime(notes)
    skill_content = "---\nname: safe-skill\ndescription: safe desc\n---\n\nbody\n"
    p = runtime.preview_manage(action="create", name="safe-skill", content=skill_content, category="unclassified")
    runtime.apply_manage(action="create", name="safe-skill", content=skill_content, category="unclassified", expected_hash=p["before_hash"])
    for rel in (".storyide-routing.json", ".hidden", "sub/.secret"):
        with pytest.raises(SkillError):
            runtime.preview_manage(action="write_file", name="safe-skill", relative_path=rel, file_content="evil")
        with pytest.raises(SkillError):
            runtime.preview_manage(action="remove_file", name="safe-skill", relative_path=rel)
    with pytest.raises(SkillError):
        runtime.preview_manage(action="remove_file", name="safe-skill", relative_path="SKILL.md")
    # Ensure author_ctx can still manage normally
    assert preview_manage_skill(
        author_ctx,
        ManageSkillArgs(action="write_file", name="safe-skill", path="notes.md", file_content="ok"),
    )["operation"] == "manage_skill"


# ---------------------------------------------------------------------------
# 6. [P1 #17] DOCX zip bomb bounded read, search_files cap/cancel, async thread offloading
# ---------------------------------------------------------------------------

def test_extract_docx_stops_forged_file_size_zip_bomb(tmp_path: Path, monkeypatch) -> None:
    import backend.agent_tool_documents as doc_mod

    monkeypatch.setattr(doc_mod, "_MAX_DOCX_XML_BYTES", 256)
    docx = tmp_path / "bomb.docx"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", "<w:document xmlns:w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'><w:body><w:p><w:t>" + ("A" * 2048) + "</w:t></w:p></w:body></w:document>")
    raw = buf.getvalue()

    # Forge local/central directory uncompressed file_size header to appear tiny (10 bytes)
    class _ForgedZipInfo:
        def __init__(self, real: zipfile.ZipInfo) -> None:
            self._real = real
            self.file_size = 10
            self.filename = real.filename

    real_zipfile = zipfile.ZipFile

    class _ForgedZipFile(real_zipfile):
        def infolist(self):
            return [_ForgedZipInfo(i) for i in super().infolist()]

        def getinfo(self, name):
            return _ForgedZipInfo(super().getinfo(name))

        def open(self, name, mode="r", pwd=None, *, force_zip64=False):
            target = name._real if isinstance(name, _ForgedZipInfo) else name
            return super().open(target, mode=mode, pwd=pwd, force_zip64=force_zip64)

    docx.write_bytes(raw)
    monkeypatch.setattr(doc_mod.zipfile, "ZipFile", _ForgedZipFile)

    with pytest.raises(StoryStateError, match="过大"):
        _extract_docx(docx)


def test_search_files_honors_file_cap_and_cancellation(tmp_path: Path, monkeypatch) -> None:
    import backend.agent_tool_files as files_mod

    notes = tmp_path / "notes"
    notes.mkdir()
    for i in range(5):
        (notes / f"f{i}.md").write_text("hello world", encoding="utf-8")
    ctx = _make_ctx(tmp_path, notes=notes)

    monkeypatch.setattr(files_mod, "_MAX_SEARCH_FILES", 2)
    res = asyncio.run(
        search_files(
            ctx,
            SearchFilesArgs(query="nomatch", path="."),
            chapter_verdict=lambda *_a: None,
        )
    )
    assert res["files_scanned"] == 2
    assert res["truncated"] is True

    cancelled_ctx = _make_ctx(tmp_path, notes=notes, is_cancelled=lambda: True)
    with pytest.raises(ToolCancelled):
        asyncio.run(
            search_files(
                cancelled_ctx,
                SearchFilesArgs(query="hello", path="."),
                chapter_verdict=lambda *_a: None,
            )
        )


def test_file_tools_and_skill_store_routes_offload_to_thread(tmp_path: Path, monkeypatch) -> None:
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "a.md").write_text("hello", encoding="utf-8")
    ctx = _make_ctx(tmp_path, notes=notes)
    thread_calls: list[str] = []
    real_to_thread = asyncio.to_thread

    async def spy_to_thread(func, /, *args, **kwargs):
        thread_calls.append(getattr(func, "__name__", repr(func)))
        return await real_to_thread(func, *args, **kwargs)

    import backend.agent_tool_files as files_mod
    monkeypatch.setattr(files_mod.asyncio, "to_thread", spy_to_thread)

    asyncio.run(list_directory(ctx, ListDirectoryArgs(path="."), chapter_verdict=lambda *_a: None))
    asyncio.run(read_document(ctx, ReadDocumentArgs(path="a.md"), chapter_verdict=lambda *_a: None))
    asyncio.run(search_files(ctx, SearchFilesArgs(query="hello", path="."), chapter_verdict=lambda *_a: None))
    assert len(thread_calls) >= 3

    # HTTP routes offload blocking calls via asyncio.to_thread
    router_threads: list[str] = []

    async def spy_router_thread(func, /, *args, **kwargs):
        router_threads.append(getattr(func, "__name__", repr(func)))
        return await real_to_thread(func, *args, **kwargs)

    monkeypatch.setattr(agent_router.asyncio, "to_thread", spy_router_thread)
    monkeypatch.setattr("backend.agent_skill_store.search_skillhub", lambda *_a, **_k: {"items": []})
    monkeypatch.setattr(
        "backend.agent_skill_store.stage_skillhub_package",
        lambda *_a, **_k: {"archive_id": "a" * 32, "sha256": "b" * 64, "filename": "s.zip", "size_bytes": 1, "source": "skillhub"},
    )

    class _FakeRuntime:
        workspace_root = notes

        def inspect_uploaded_archive(self, **_kwargs):
            return {"name": "s", "skill_md": "ok"}

    class _FakeService:
        def _settings_skill_runtime(self, _pid):
            return _FakeRuntime()

        async def adapt_skill_install_for_settings_async(self, _pid, _data):
            router_threads.append("adapt_async")
            return {"status": "provider_unavailable"}

    monkeypatch.setattr(agent_router, "get_story_agent_service", lambda: _FakeService())
    app = FastAPI()
    app.include_router(agent_router.api_router, prefix="/api")
    client = TestClient(app)

    r1 = client.post("/api/agent/skills/store/search?project_id=alpha", json={"keyword": "novel"})
    r2 = client.post("/api/agent/skills/store/inspect?project_id=alpha", json={"namespace": "pub", "slug": "s"})
    r3 = client.post("/api/agent/skills/install/adapt?project_id=alpha", json={})
    assert r1.status_code == 200
    assert r2.status_code == 200
    assert r3.status_code == 200
    assert len(router_threads) >= 3
