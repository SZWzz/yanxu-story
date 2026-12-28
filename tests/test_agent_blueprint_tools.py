"""AI 提案只能暂存：目标指纹 CAS、按工具调用幂等、current/正文零变化（B09）。"""

from __future__ import annotations

import asyncio

import pytest

from backend.agent_tool_contracts import AgentToolContext
from backend.agent_tool_outcomes import ToolArgsInvalid, ToolRejected
from backend.agent_tools import build_story_tool_registry
from backend.story_blueprint_rules import BlueprintValidationError
from backend.story_blueprint_service import BlueprintConflict, BlueprintNotFound
from backend.story_state import StoryStateStore

CHAPTER_CONTENT = {
    "kind": "chapter",
    "title": "第一章",
    "purpose": "让主角第一次看见灯塔",
    "goals": [{"id": "goal-1", "text": "灯塔必须出现"}],
}


def _env(tmp_path, project_id: str = "alpha"):
    store = StoryStateStore(tmp_path, project_id=project_id)
    store.create_project(project_id=project_id, name=project_id.title())
    (tmp_path / "章节").mkdir(exist_ok=True)
    chapter_file = tmp_path / "章节" / "1.md"
    chapter_file.write_text("章节正文原样。\n", encoding="utf-8")
    chapter = store.create_chapter(note_path="章节/1.md", title="第一章")
    return store, store.blueprint_service(), chapter, chapter_file


def _snapshot(service, scope_key: str, chapter_file):
    return {
        "current": service.current(scope_key),
        "markdown": chapter_file.read_bytes(),
        "drafts": [(item["id"], item["status"]) for item in service.drafts(scope_key)["items"]],
        "history": service.history(scope_key, limit=10)["items"],
    }


def test_staging_a_proposal_changes_nothing_but_adds_a_proposed_draft(tmp_path):
    store, service, chapter, chapter_file = _env(tmp_path)
    scope_key = f"chapter:{chapter['id']}"
    before = _snapshot(service, scope_key, chapter_file)
    target = service.current(scope_key)["target_ref"]

    result = service.stage_proposal(
        target_snapshot=target,
        content=CHAPTER_CONTENT,
        source={"kind": "agent_tool_call", "id": "call_1", "hash": "hash_call_1", "session_id": "s1"},
        operation_id="tool:call_1",
    )

    assert result["proposal"]["status"] == "proposed"
    assert result["proposal"]["origin"] == "ai"
    assert result["proposal"]["source"]["id"] == "call_1"

    after = _snapshot(service, scope_key, chapter_file)
    # current（采用版本/内容 hash/正文 revision）与正文、采用历史都没变。
    assert after["current"] == before["current"]
    assert after["markdown"] == before["markdown"]
    assert after["history"] == before["history"]
    assert [status for _id, status in after["drafts"]] == ["proposed"]

    # 提案只有作者能采用；这里不存在任何自动采用路径。
    assert service.operation("tool:call_1")["kind"] == "stage_proposal"


def test_one_tool_call_stages_exactly_one_proposal(tmp_path):
    store, service, chapter, _file = _env(tmp_path)
    scope_key = f"chapter:{chapter['id']}"
    target = service.current(scope_key)["target_ref"]
    source = {"kind": "agent_tool_call", "id": "call_1", "hash": "h", "session_id": "s1"}

    first = service.stage_proposal(
        target_snapshot=target, content=CHAPTER_CONTENT, source=source, operation_id="tool:call_1"
    )
    second = service.stage_proposal(
        target_snapshot=target, content=CHAPTER_CONTENT, source=source, operation_id="tool:call_1"
    )

    assert second == first
    assert len(service.drafts(scope_key, limit=10)["items"]) == 1


def test_the_same_tool_call_with_different_content_is_refused(tmp_path):
    store, service, chapter, _file = _env(tmp_path)
    scope_key = f"chapter:{chapter['id']}"
    target = service.current(scope_key)["target_ref"]
    source = {"kind": "agent_tool_call", "id": "call_1", "hash": "h", "session_id": "s1"}
    service.stage_proposal(
        target_snapshot=target, content=CHAPTER_CONTENT, source=source, operation_id="tool:call_1"
    )

    with pytest.raises(BlueprintConflict) as conflict:
        service.stage_proposal(
            target_snapshot=target,
            content={**CHAPTER_CONTENT, "purpose": "完全不同的目的"},
            source=source,
            operation_id="tool:call_1",
        )

    assert conflict.value.code == "operation_conflict"
    assert len(service.drafts(scope_key, limit=10)["items"]) == 1


def test_a_proposal_based_on_a_moved_target_is_voided(tmp_path):
    store, service, chapter, _file = _env(tmp_path)
    scope_key = f"chapter:{chapter['id']}"
    stale_target = service.current(scope_key)["target_ref"]

    # 生成期间作者自己改了规划（或另一个入口改了章节目标）。
    store.update_chapter(chapter["id"], contract={"goals": [{"id": "g9", "text": "作者改过"}]})

    with pytest.raises(BlueprintConflict) as conflict:
        service.stage_proposal(
            target_snapshot=stale_target,
            content=CHAPTER_CONTENT,
            source={"kind": "agent_tool_call", "id": "call_2", "hash": "h", "session_id": "s1"},
            operation_id="tool:call_2",
        )

    assert conflict.value.code == "blueprint_stale"
    assert service.drafts(scope_key, limit=10)["items"] == []


def test_a_changed_book_dependency_voids_a_chapter_proposal(tmp_path):
    store, service, chapter, _file = _env(tmp_path)
    scope_key = f"chapter:{chapter['id']}"
    target = service.current(scope_key)["target_ref"]

    # 全书蓝图先被采用一个新版本。
    book_current = service.current("book")
    saved = service.save_draft(
        scope_key="book",
        content={"kind": "book", "premise": "新的全书前提"},
        base_content_hash=book_current["content_hash"],
        base_adopted_revision_id=None,
        base_book_revision_id=None,
        operation_id="op_book_save",
    )
    service.adopt(
        draft_id=saved["draft_id"],
        expected_draft_revision=1,
        expected_current_hash=book_current["content_hash"],
        expected_adopted_revision_id=None,
        operation_id="op_book_adopt",
    )

    with pytest.raises(BlueprintConflict) as conflict:
        service.stage_proposal(
            target_snapshot=target,
            content=CHAPTER_CONTENT,
            source={"kind": "agent_tool_call", "id": "call_3", "hash": "h", "session_id": "s1"},
            operation_id="tool:call_3",
        )

    assert conflict.value.code == "blueprint_stale"
    assert service.drafts(scope_key, limit=10)["items"] == []


def _context(store: StoryStateStore, *, chapter_id: str | None, tool_call_id: str = "call_1") -> AgentToolContext:
    return AgentToolContext(
        project_id=store.project_id,
        session_id="s1",
        turn_id="turn_1",
        run_id="run_1",
        attempt_id="attempt_1",
        store=store,
        notes_root=store.vault_root,
        context_snapshot={"chapter_id": chapter_id} if chapter_id else {},
        tool_call_id=tool_call_id,
    )


def _invoke(name: str, context: AgentToolContext, args: dict, tool_call_id: str = "call_1"):
    registry = build_story_tool_registry()
    return asyncio.run(registry.invoke_tool_neutral(name, context, tool_call_id, args))


def test_read_blueprint_returns_the_server_target_and_no_adopt_tool_exists(tmp_path):
    store, service, chapter, _file = _env(tmp_path)
    context = _context(store, chapter_id=chapter["id"])

    result = _invoke("read_blueprint", context, {})

    assert result["scope_key"] == f"chapter:{chapter['id']}"
    assert result["link"] == f"yanxu://blueprint/chapter/{chapter['id']}"
    assert result["target"]["current_content_hash"] == service.current(f"chapter:{chapter['id']}")["content_hash"]
    assert result["target"]["scope_key"] == f"chapter:{chapter['id']}"
    # 采用只属于作者：模型可见目录里没有 adopt 工具。
    names = {definition.name for definition in build_story_tool_registry().visible_definitions()}
    assert "read_blueprint" in names
    assert "stage_blueprint_proposal" in names
    assert not [name for name in names if "adopt" in name]


def test_stage_blueprint_proposal_never_changes_current_or_the_manuscript(tmp_path):
    store, service, chapter, chapter_file = _env(tmp_path)
    scope_key = f"chapter:{chapter['id']}"
    context = _context(store, chapter_id=chapter["id"])
    before = service.current(scope_key)
    markdown = chapter_file.read_bytes()
    target = _invoke("read_blueprint", context, {})["target"]

    result = _invoke(
        "stage_blueprint_proposal",
        context,
        {
            "content": CHAPTER_CONTENT,
            "expected_current_hash": target["current_content_hash"],
            "expected_adopted_revision_id": target["adopted_revision_id"],
            "expected_book_revision_id": target["book_revision_id"],
        },
    )

    assert result["proposal"]["status"] == "proposed"
    assert result["proposal"]["origin"] == "ai"
    assert result["proposal"]["source"]["kind"] == "agent_tool_call"
    assert result["link"] == (
        f"yanxu://version/proposals?proposal={result['proposal']['id']}"
    )
    assert service.current(scope_key) == before
    assert chapter_file.read_bytes() == markdown
    assert service.history(scope_key, limit=5)["items"] == []


def test_one_tool_call_stages_one_proposal_even_if_the_model_calls_twice(tmp_path):
    store, service, chapter, _file = _env(tmp_path)
    scope_key = f"chapter:{chapter['id']}"
    context = _context(store, chapter_id=chapter["id"])
    target = _invoke("read_blueprint", context, {})["target"]
    args = {
        "content": CHAPTER_CONTENT,
        "expected_current_hash": target["current_content_hash"],
        "expected_adopted_revision_id": target["adopted_revision_id"],
        "expected_book_revision_id": target["book_revision_id"],
    }

    first = _invoke("stage_blueprint_proposal", context, args)
    second = _invoke("stage_blueprint_proposal", context, args)

    assert second == first
    assert len(service.drafts(scope_key, limit=10)["items"]) == 1


def test_the_model_cannot_smuggle_a_source_or_an_authority_field(tmp_path):
    store, _service, chapter, _file = _env(tmp_path)
    context = _context(store, chapter_id=chapter["id"])
    target = _invoke("read_blueprint", context, {})["target"]

    for forbidden in ("source", "operation_id", "authorization_mode", "adopted_revision_id"):
        with pytest.raises(ToolArgsInvalid):
            _invoke(
                "stage_blueprint_proposal",
                context,
                {
                    "content": CHAPTER_CONTENT,
                    "expected_current_hash": target["current_content_hash"],
                    forbidden: "anything",
                },
            )


def test_a_cross_chapter_or_stale_proposal_is_refused(tmp_path):
    store, service, chapter, _file = _env(tmp_path)
    other = store.create_chapter(note_path="章节/2.md", title="第二章")
    context = _context(store, chapter_id=chapter["id"])
    target = _invoke("read_blueprint", context, {})["target"]

    # 跨章：绑定了第一章的会话不能写第二章。
    with pytest.raises(ToolRejected):
        _invoke(
            "stage_blueprint_proposal",
            context,
            {
                "scope_key": f"chapter:{other['id']}",
                "content": CHAPTER_CONTENT,
                "expected_current_hash": target["current_content_hash"],
            },
        )

    # 过期：作者在生成期间改了本章规划。
    store.update_chapter(chapter["id"], contract={"goals": [{"id": "g9", "text": "作者改过"}]})
    with pytest.raises(ToolRejected) as rejected:
        _invoke(
            "stage_blueprint_proposal",
            context,
            {
                "content": CHAPTER_CONTENT,
                "expected_current_hash": target["current_content_hash"],
            },
        )
    assert "blueprint_stale" in str(rejected.value)
    assert service.drafts(f"chapter:{chapter['id']}", limit=10)["items"] == []


def test_a_project_level_session_can_still_read_and_stage_the_book_blueprint(tmp_path):
    store, service, _chapter, _file = _env(tmp_path)
    context = _context(store, chapter_id=None)

    read = _invoke("read_blueprint", context, {})
    assert read["scope_key"] == "book"

    result = _invoke(
        "stage_blueprint_proposal",
        context,
        {
            "content": {"kind": "book", "premise": "全书前提"},
            "expected_current_hash": read["content_hash"],
        },
    )

    assert result["proposal"]["status"] == "proposed"
    assert service.current("book")["alignment"] == "empty"


def test_a_book_blueprint_proposal_cannot_carry_chapter_outlines(tmp_path):
    store, service, _chapter, _file = _env(tmp_path)
    context = _context(store, chapter_id=None)
    read = _invoke("read_blueprint", context, {})

    with pytest.raises(ToolArgsInvalid) as invalid:
        _invoke(
            "stage_blueprint_proposal",
            context,
            {
                "content": {
                    "kind": "book",
                    "premise": "全书前提",
                    "structure": "第11章《赊账》\n细纲：①新牌头一趟差事。",
                },
                "expected_current_hash": read["content_hash"],
            },
        )

    assert "blueprint_scope_mismatch" in str(invalid.value)
    assert service.drafts("book", limit=10)["items"] == []


def test_a_proposal_for_a_foreign_or_missing_chapter_is_not_found(tmp_path):
    store, service, _chapter, _file = _env(tmp_path)
    beta = StoryStateStore(tmp_path, project_id="beta")
    beta_service = beta.blueprint_service()

    missing_target = {
        "scope_key": "chapter:chapter_missing",
        "current_content_hash": "h",
        "adopted_revision_id": None,
        "book_revision_id": None,
        "book_hash": None,
    }
    with pytest.raises(BlueprintNotFound):
        beta_service.stage_proposal(
            target_snapshot=missing_target,
            content=CHAPTER_CONTENT,
            source={"kind": "agent_tool_call", "id": "call_4", "hash": "h", "session_id": "s1"},
            operation_id="tool:call_4",
        )


def test_a_proposal_over_the_tool_budget_is_refused_whole(tmp_path):
    store, service, chapter, _file = _env(tmp_path)
    scope_key = f"chapter:{chapter['id']}"
    target = service.current(scope_key)["target_ref"]

    # 单项都合规定（≤20,000 字符），但总计超过工具的 30,000 字节预算。
    with pytest.raises(BlueprintValidationError) as refused:
        service.stage_proposal(
            target_snapshot=target,
            content={**CHAPTER_CONTENT, "purpose": "𝔘" * 10_000},
            source={"kind": "agent_tool_call", "id": "call_5", "hash": "h", "session_id": "s1"},
            operation_id="tool:call_5",
        )

    assert refused.value.code == "proposal_too_large"
    assert service.drafts(scope_key, limit=10)["items"] == []


def test_omitting_required_revision_pointers_reports_the_missing_field_name(tmp_path):
    store, service, chapter, _file = _env(tmp_path)
    context = _context(store, chapter_id=None)
    book_read = _invoke("read_blueprint", context, {})
    saved = service.save_draft(
        scope_key="book",
        content={"kind": "book", "premise": "已采用全书前提"},
        base_content_hash=book_read["content_hash"],
        base_adopted_revision_id=None,
        base_book_revision_id=None,
        operation_id="op_adopt_book_save",
    )
    service.adopt(
        draft_id=saved["draft_id"],
        expected_draft_revision=1,
        expected_current_hash=book_read["content_hash"],
        expected_adopted_revision_id=None,
        operation_id="op_adopt_book",
    )
    fresh_book = _invoke("read_blueprint", context, {})

    with pytest.raises(ToolRejected) as missing_adopted:
        _invoke(
            "stage_blueprint_proposal",
            context,
            {
                "scope_key": "book",
                "content": {"kind": "book", "premise": "修改前提"},
                "expected_current_hash": fresh_book["target"]["current_content_hash"],
            },
        )
    assert "blueprint_stale" in str(missing_adopted.value)
    assert "expected_adopted_revision_id" in str(missing_adopted.value)

    with pytest.raises(ToolRejected) as missing_book_dep:
        _invoke(
            "stage_blueprint_proposal",
            context,
            {
                "scope_key": "book",
                "content": {"kind": "book", "premise": "修改前提"},
                "expected_current_hash": fresh_book["target"]["current_content_hash"],
                "expected_adopted_revision_id": fresh_book["target"]["adopted_revision_id"],
            },
        )
    assert "blueprint_stale" in str(missing_book_dep.value)
    assert "expected_book_revision_id" in str(missing_book_dep.value)

    from backend.agent_tool_schemas import StageBlueprintProposalArgs

    fields = StageBlueprintProposalArgs.model_fields
    assert "read_blueprint" in (fields["expected_adopted_revision_id"].description or "")
    assert "read_blueprint" in (fields["expected_book_revision_id"].description or "")
