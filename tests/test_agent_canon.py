from __future__ import annotations

import pytest

from backend.agent_canon import AgentCanonService, CanonProposalError, register_canon_proposal_tool
from backend.agent_policy import AgentPolicy, normalized_arguments_hash
from backend.agent_runtime_store import AgentRuntimeStore
from backend.story_state import StoryStateStore


def _canon(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    runtime_store = AgentRuntimeStore(store)
    canon = AgentCanonService(store=store, runtime_store=runtime_store, notes_root=tmp_path)
    return store, runtime_store, canon


def test_entity_proposal_is_rich_and_does_not_mutate_canon_until_apply(tmp_path) -> None:
    store, runtime_store, canon = _canon(tmp_path)

    proposal = canon.preview(
        kind="entity_create",
        payload={"kind": "character", "name": "顾宁", "summary": "守灯人"},
        idempotency_key="proposal-1",
        commit_message="加入顾宁",
    )

    assert proposal["status"] == "pending"
    assert proposal["payload_hash"]
    assert proposal["after"]["name"] == "顾宁"
    assert proposal["affected"]["resource_type"] == "entity"
    assert store.list_entities() == []
    assert runtime_store.list_operations(project_id="alpha") == []


def test_apply_proposal_is_operation_journaled_committed_and_idempotent(tmp_path) -> None:
    store, runtime_store, canon = _canon(tmp_path)
    proposal = canon.preview(
        kind="entity_create",
        payload={"kind": "character", "name": "顾宁"},
        idempotency_key="proposal-2",
    )

    applied = canon.apply(proposal["id"], idempotency_key="apply-2")
    replay = canon.apply(proposal["id"], idempotency_key="apply-2")

    assert applied["proposal"]["status"] == "accepted"
    assert applied["operation"]["status"] == "committed"
    assert applied["commit"]["project_id"] == "alpha"
    assert replay["replayed"] is True
    assert len(store.list_entities()) == 1
    assert len(store.list_commits()) == 1
    assert len(runtime_store.list_operations(project_id="alpha")) == 1


def test_agent_domain_apply_syncs_created_records_to_author_markdown(tmp_path) -> None:
    store, _runtime_store, canon = _canon(tmp_path)
    source = store.create_entity(kind="character", name="主体")
    target = store.create_entity(kind="character", name="对象")

    entity_proposal = canon.preview(
        kind="entity_create",
        payload={"kind": "character", "name": "提案人物", "summary": "由运行时提出"},
        idempotency_key="markdown-entity-preview",
    )
    canon.apply(entity_proposal["id"], idempotency_key="markdown-entity-apply")

    relationship_proposal = canon.preview(
        kind="relationship_batch",
        payload={
            "items": [{
                "source_entity_id": source["id"],
                "target_entity_id": target["id"],
                "relation_type": "friend",
            }]
        },
        idempotency_key="markdown-relationship-preview",
    )
    canon.apply(relationship_proposal["id"], idempotency_key="markdown-relationship-apply")

    fact_proposal = canon.preview(
        kind="fact_create",
        payload={
            "subject_entity_id": source["id"],
            "predicate": "守护",
            "object_value": "灯塔",
        },
        idempotency_key="markdown-fact-preview",
    )
    canon.apply(fact_proposal["id"], idempotency_key="markdown-fact-apply")

    thread_proposal = canon.preview(
        kind="thread_create",
        payload={"title": "灯塔线索", "summary": "等待回收", "entity_ids": [source["id"]]},
        idempotency_key="markdown-thread-preview",
    )
    canon.apply(thread_proposal["id"], idempotency_key="markdown-thread-apply")

    proposed_entity = next(item for item in store.list_entities() if item["name"] == "提案人物")
    assert f"<!-- storyide:entity:{proposed_entity['id']} -->" in (tmp_path / "人物.md").read_text(encoding="utf-8")
    assert "主体与对象" in (tmp_path / "关系.md").read_text(encoding="utf-8")
    assert "守护灯塔" in (tmp_path / "关系.md").read_text(encoding="utf-8")
    assert "灯塔线索" in (tmp_path / "故事线.md").read_text(encoding="utf-8")


def test_relationship_batch_prevalidates_all_items_before_any_write(tmp_path) -> None:
    store, _runtime_store, canon = _canon(tmp_path)
    source = store.create_entity(kind="character", name="顾宁")
    target = store.create_entity(kind="character", name="示例人物")

    with pytest.raises(CanonProposalError, match="preflight"):
        canon.preview(
            kind="relationship_batch",
            payload={
                "items": [
                    {
                        "source_entity_id": source["id"],
                        "target_entity_id": target["id"],
                        "relation_type": "friend",
                    },
                    {
                        "source_entity_id": "not-in-project",
                        "target_entity_id": target["id"],
                        "relation_type": "friend",
                    },
                ]
            },
            idempotency_key="proposal-3",
        )

    assert store.list_relationships() == []


def test_chapter_update_proposal_creates_revision_and_preserves_expected_revision_guard(tmp_path) -> None:
    store, _runtime_store, canon = _canon(tmp_path)
    chapter = store.create_chapter(
        note_path="chapters/one.md",
        title="第一章",
        content_hash="hash-v1",
        content_length=5,
        contract={"goal": "建立冲突"},
    )
    old_revision = chapter["current_revision_id"]

    proposal = canon.preview(
        kind="chapter_update",
        payload={
            "chapter_id": chapter["id"],
            "expected_revision_id": old_revision,
            "title": "第一章·修订",
            "status": "review",
            "content_hash": "hash-v2",
            "content_length": 9,
            "contract": {"goal": "升级冲突"},
        },
        idempotency_key="chapter-proposal-1",
    )

    applied = canon.apply(proposal["id"], idempotency_key="chapter-apply-1")
    updated = store.get_chapter(chapter["id"])

    assert applied["operation"]["status"] == "committed"
    assert updated["title"] == "第一章·修订"
    assert updated["status"] == "review"
    assert updated["contract"] == {"goal": "升级冲突"}
    assert updated["current_revision_id"] != old_revision
    assert updated["content_hash"] == "hash-v2"
    assert len(store.list_chapter_revisions(chapter["id"])) == 2


def test_stale_chapter_proposal_is_not_applied_after_revision_changes(tmp_path) -> None:
    store, _runtime_store, canon = _canon(tmp_path)
    chapter = store.create_chapter(note_path="chapters/two.md", title="第二章", content_hash="hash-v1", content_length=5)
    proposal = canon.preview(
        kind="chapter_update",
        payload={
            "chapter_id": chapter["id"],
            "expected_revision_id": chapter["current_revision_id"],
            "title": "AI 版本",
            "content_hash": "hash-ai",
            "content_length": 7,
        },
        idempotency_key="chapter-proposal-stale",
    )
    store.update_chapter(
        chapter["id"],
        expected_revision_id=chapter["current_revision_id"],
        content_hash="hash-author",
        content_length=8,
        title="作者版本",
    )

    with pytest.raises(CanonProposalError, match="source changed"):
        canon.apply(proposal["id"], idempotency_key="chapter-apply-stale")

    assert store.get_proposal(proposal["id"])["status"] == "stale"


def test_relationship_batch_treats_reverse_symmetric_edges_as_duplicates(tmp_path) -> None:
    store, _runtime_store, canon = _canon(tmp_path)
    first = store.create_entity(kind="character", name="甲")
    second = store.create_entity(kind="character", name="乙")
    store.create_relationship(
        source_entity_id=first["id"],
        target_entity_id=second["id"],
        relation_type="friend",
    )

    with pytest.raises(CanonProposalError, match="already exists"):
        canon.preview(
            kind="relationship_batch",
            payload={
                "items": [
                    {
                        "source_entity_id": second["id"],
                        "target_entity_id": first["id"],
                        "relation_type": "friend",
                    }
                ]
            },
            idempotency_key="relationship-reverse-duplicate",
        )


def test_entity_merge_migrates_aliases_references_and_markdown_links(tmp_path) -> None:
    store, runtime_store, canon = _canon(tmp_path)
    source = store.create_entity(kind="character", name="源角色", aliases=["旧称"])
    target = store.create_entity(kind="character", name="目标角色", aliases=["目标别名"])
    witness = store.create_entity(kind="character", name="见证者")
    relationship = store.create_relationship(
        source_entity_id=source["id"],
        target_entity_id=witness["id"],
        relation_type="friend",
    )
    fact = store.create_fact(
        subject_entity_id=source["id"],
        predicate="守护",
        object_entity_id=witness["id"],
    )
    thread = store.create_thread(title="旧线索", entity_ids=[source["id"], witness["id"]])
    chapter = store.create_chapter(
        note_path="chapters/merge.md",
        title="合并章节",
        pov_entity_id=source["id"],
        participant_entity_ids=[source["id"], witness["id"]],
    )
    markdown = tmp_path / "人物.md"
    markdown.write_text(
        f"# 人物\n\n[[源角色]] 与 entity:{source['id']} 有待处理引用。\n"
        f"<!-- storyide:entity:{source['id']} -->\n",
        encoding="utf-8",
    )

    proposal = canon.preview(
        kind="entity_merge",
        payload={"source_entity_id": source["id"], "target_entity_id": target["id"]},
        idempotency_key="merge-proposal-1",
    )
    applied = canon.apply(proposal["id"], idempotency_key="merge-apply-1")

    assert applied["operation"]["status"] == "committed"
    merged_target = store.get_entity(target["id"])
    assert "源角色" in merged_target["aliases"]
    assert "旧称" in merged_target["aliases"]
    assert store.get_entity(source["id"])["status"] == "archived"
    assert store.get_relationship(relationship["id"])["source_entity_id"] == target["id"]
    assert store.get_fact(fact["id"])["subject_entity_id"] == target["id"]
    assert target["id"] in store.get_thread(thread["id"])["entity_ids"]
    merged_chapter = store.get_chapter(chapter["id"])
    assert merged_chapter["pov_entity_id"] == target["id"]
    assert merged_chapter["participant_entity_ids"] == [target["id"], witness["id"]]
    content = markdown.read_text(encoding="utf-8")
    assert "[[目标角色]]" in content
    assert f"entity:{target['id']}" in content


def test_rule_document_patch_is_path_safe_and_marks_stale_fingerprint(tmp_path) -> None:
    store, _runtime_store, canon = _canon(tmp_path)
    document = tmp_path / "世界.md"
    document.write_text("旧规则\n", encoding="utf-8")

    proposal = canon.preview(
        kind="rule_document_patch",
        payload={"path": "世界.md", "content": "新规则\n"},
        idempotency_key="rule-proposal-1",
    )
    document.write_text("作者刚刚改过\n", encoding="utf-8")

    with pytest.raises(CanonProposalError, match="changed"):
        canon.apply(proposal["id"], idempotency_key="rule-apply-1")

    assert store.get_proposal(proposal["id"])["status"] == "stale"
    with pytest.raises(CanonProposalError, match="not allowed"):
        canon.preview(
            kind="rule_document_patch",
            payload={"path": "../秘密.md", "content": "不应写入"},
            idempotency_key="rule-path-unsafe",
        )


def test_reconcile_finishes_db_applied_proposal_after_commit_failure(tmp_path, monkeypatch) -> None:
    store, runtime_store, canon = _canon(tmp_path)
    proposal = canon.preview(
        kind="entity_create",
        payload={"kind": "character", "name": "提交失败后仍存在"},
        idempotency_key="reconcile-commit-failure-preview",
    )
    original_create_commit = store.create_commit

    def fail_commit(*_args, **_kwargs):
        raise RuntimeError("commit write failed")

    monkeypatch.setattr(store, "create_commit", fail_commit)
    with pytest.raises(CanonProposalError, match="unknown"):
        canon.apply(proposal["id"], idempotency_key="reconcile-commit-failure-apply")

    operation = runtime_store.list_operations(project_id="alpha")[0]
    assert operation["status"] == "outcome_unknown"
    assert len(store.list_entities()) == 1

    monkeypatch.setattr(store, "create_commit", original_create_commit)
    reconciled = canon.reconcile(proposal["id"])

    assert reconciled["operation"]["status"] == "committed"
    assert reconciled["proposal"]["status"] == "accepted"
    assert len(store.list_entities()) == 1
    assert len(store.list_commits()) == 1


def test_unknown_canon_operation_cannot_be_replayed_with_a_new_apply_key(tmp_path, monkeypatch) -> None:
    store, runtime_store, canon = _canon(tmp_path)
    proposal = canon.preview(
        kind="entity_create",
        payload={"kind": "character", "name": "未知结果不重放"},
        idempotency_key="unknown-replay-preview",
    )
    original_create_commit = store.create_commit

    def fail_commit(*_args, **_kwargs):
        raise RuntimeError("commit write failed")

    monkeypatch.setattr(store, "create_commit", fail_commit)
    with pytest.raises(CanonProposalError, match="unknown"):
        canon.apply(proposal["id"], idempotency_key="unknown-replay-apply")

    monkeypatch.setattr(store, "create_commit", original_create_commit)
    with pytest.raises(CanonProposalError, match="unknown"):
        canon.apply(proposal["id"], idempotency_key="different-apply-key")

    assert runtime_store.list_operations(project_id="alpha")[0]["status"] == "outcome_unknown"


def test_unknown_candidate_operation_cannot_be_replayed_automatically(tmp_path, monkeypatch) -> None:
    from types import SimpleNamespace

    from pydantic_ai import Agent, RunContext
    from pydantic_ai.models.test import TestModel
    from pydantic_ai.usage import RunUsage

    store, runtime_store, _canon_service = _canon(tmp_path)
    policy = AgentPolicy(
        project_id="alpha",
        session_id="session",
        run_id="candidate-run",
        attempt_id="candidate-attempt",
    )
    arguments = {"candidate_id": "candidate-1"}
    operation_key = policy.derive_idempotency_key(
        tool_name="apply_setting_candidate",
        tool_call_id="candidate-call",
        arguments=arguments,
    )
    operation = runtime_store.create_operation(
        project_id="alpha",
        run_id=policy.run_id,
        tool_call_id="candidate-call",
        approval_id="approval-1",
        kind="apply_setting_candidate",
        args_hash=normalized_arguments_hash(arguments),
        idempotency_key=operation_key,
        before={"candidate_id": "candidate-1"},
    )
    runtime_store.update_operation(
        operation["id"],
        project_id="alpha",
        status="outcome_unknown",
        error={"code": "outcome_unknown", "message": "candidate apply interrupted"},
    )

    agent = Agent("test")
    register_canon_proposal_tool(
        agent,
        service=SimpleNamespace(project_store=store, notes_root=tmp_path),
        runtime_store=runtime_store,
    )
    monkeypatch.setattr(
        runtime_store,
        "find_approval_for_tool",
        lambda **_kwargs: {
            "id": "approval-1",
            "status": "approved",
            "args_hash": normalized_arguments_hash(arguments),
        },
    )
    monkeypatch.setattr(
        AgentCanonService,
        "candidate_preview",
        lambda self, _tool_name, _candidate_id: {"candidate": {"status": "staged"}},
    )
    replayed = {"called": False}

    def fail_if_replayed(self, **_kwargs):
        replayed["called"] = True
        raise AssertionError("unknown candidate operation must not be replayed")

    monkeypatch.setattr(AgentCanonService, "apply_candidate", fail_if_replayed)
    context = RunContext(
        deps=SimpleNamespace(policy=policy),
        model=TestModel(),
        usage=RunUsage(),
        tool_call_id="candidate-call",
        tool_call_approved=True,
    )

    with pytest.raises(CanonProposalError, match="unknown"):
        agent._function_toolset.tools["apply_setting_candidate"].function(context, "candidate-1")

    assert replayed["called"] is False
    assert runtime_store.get_operation(operation["id"], project_id="alpha")["status"] == "outcome_unknown"


def test_reconcile_repairs_pending_proposal_after_operation_commit(tmp_path) -> None:
    store, runtime_store, canon = _canon(tmp_path)
    proposal = canon.preview(
        kind="entity_create",
        payload={"kind": "character", "name": "提交后待确认"},
        idempotency_key="committed-pending-preview",
    )
    operation = runtime_store.create_operation(
        project_id="alpha",
        kind="entity_create",
        args_hash=proposal["payload_hash"],
        idempotency_key="committed-pending-apply",
        proposal_id=proposal["id"],
        before=proposal["before"],
    )
    canon._set_operation_id(proposal["id"], operation["id"])
    runtime_store.update_operation(
        operation["id"],
        project_id="alpha",
        status="committed",
        progress={"completed": True},
        after={"entity_id": "entity-recovered", "commit_id": "commit-recovered"},
    )

    reconciled = canon.reconcile(proposal["id"])

    assert reconciled["replayed"] is True
    assert reconciled["proposal"]["status"] == "accepted"
    assert store.get_proposal(proposal["id"])["status"] == "accepted"


def test_canon_tools_expose_explicit_previews_and_approval_bound_apply_tools(tmp_path) -> None:
    from types import SimpleNamespace
    from pydantic_ai import Agent

    store, runtime_store, _canon_service = _canon(tmp_path)
    agent = Agent("test")
    register_canon_proposal_tool(
        agent,
        service=SimpleNamespace(project_store=store, notes_root=tmp_path),
        runtime_store=runtime_store,
    )

    tools = agent._function_toolset.tools
    expected = {
        "preview_entity_merge",
        "preview_relationship_batch",
        "preview_chapter_update",
        "preview_rule_document_patch",
        "preview_canon_reconciliation",
        "apply_canon_proposal",
        "apply_setting_candidate",
        "apply_draft",
        "promote_draft_to_chapter",
    }
    assert expected.issubset(tools)
    assert all(tools[name].sequential for name in expected)
    assert all(tools[name].requires_approval for name in expected if name.startswith("apply_") or name.startswith("promote_"))
    assert all(not tools[name].requires_approval for name in expected if name.startswith("preview_"))
    for name in expected:
        properties = set(tools[name].function_schema.json_schema.get("properties", {}))
        assert properties.isdisjoint({"project_id", "approval_id", "idempotency_key", "confirm", "override_args"})
