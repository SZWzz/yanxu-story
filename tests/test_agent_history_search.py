from __future__ import annotations

import json
import asyncio
from pathlib import Path

from backend.agent_memory import AgentMemoryStore
from backend.agent_harness import instructions_for
from backend.agent_store import AgentStore
from backend.agent_tool_contracts import AgentToolContext
from backend.agent_tools import build_story_tool_registry
from backend.story_state import StoryStateStore


def _complete_turn(
    store: AgentStore,
    session_id: str,
    *,
    request_id: str,
    prompt: str,
    answer: str,
    result_history: list[dict] | None = None,
) -> dict:
    turn = store.create_turn(session_id, request_id=request_id, prompt=prompt)
    attempt = store.claim_attempt(turn["current_attempt_id"], worker_id="history-index-test")
    assert attempt is not None
    finalized = store.finalize_success(
        attempt_id=attempt["id"],
        assistant_text=answer,
        result_history=result_history or [
            {"role": "user", "content": prompt},
            {"role": "assistant", "content": answer},
            {"role": "tool", "content": "PRIVATE_PROVIDER_PAYLOAD_SHOULD_NOT_BE_INDEXED"},
        ],
        worker_id="history-index-test",
        lease_token=attempt["lease_token"],
        assistant_event_payload={"text": answer},
    )
    return finalized["turn"]


def test_history_search_handles_unsegmented_chinese_mixed_text_and_project_scope(tmp_path):
    alpha = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    beta = AgentStore(StoryStateStore(tmp_path, project_id="beta"))
    alpha_session = alpha.create_session()
    beta_session = beta.create_session()
    turn = _complete_turn(
        alpha,
        alpha_session["id"],
        request_id="history-alpha-1",
        prompt="张三在北京站等候，计划下午继续修改 StoryDraft42。",
        answer="示例人物把车票收好，准备回到灯塔。",
    )
    _complete_turn(
        beta,
        beta_session["id"],
        request_id="history-beta-1",
        prompt="张三在北京站等候。",
        answer="PRIVATE_PROJECT_ANSWER",
    )

    two_character = alpha.search_history("张三")
    longer_phrase = alpha.search_history("北京站")
    mixed_english = alpha.search_history("storydraft42")
    short_query = alpha.search_history("张")

    assert two_character["status"] == "ok"
    assert [item["turn_id"] for item in two_character["results"]] == [turn["id"]]
    assert [item["turn_id"] for item in longer_phrase["results"]] == [turn["id"]]
    assert [item["turn_id"] for item in mixed_english["results"]] == [turn["id"]]
    assert short_query == {"status": "query_too_short", "results": []}
    assert beta.search_history("张三")["results"][0]["project_id"] == "beta"
    assert "PRIVATE_PROVIDER_PAYLOAD_SHOULD_NOT_BE_INDEXED" not in json.dumps(
        alpha.search_history("PRIVATE_PROVIDER_PAYLOAD_SHOULD_NOT_BE_INDEXED"), ensure_ascii=False
    )
    assert alpha.search_history("PRIVATE_PROJECT_ANSWER")["results"] == []

    opened = alpha.open_history(alpha_session["id"], turn["id"], speaker="assistant", max_chars=7)
    assert opened["status"] == "ok"
    assert opened["content"] == "示例人物把车票"
    assert opened["truncated"] is True


def test_agent_history_tools_search_and_open_project_scoped_messages(tmp_path):
    alpha_story = StoryStateStore(tmp_path, project_id="alpha")
    alpha = AgentStore(alpha_story)
    beta = AgentStore(StoryStateStore(tmp_path, project_id="beta"))
    alpha_session = alpha.create_session()
    beta_session = beta.create_session()
    turn = _complete_turn(
        alpha,
        alpha_session["id"],
        request_id="tool-history-alpha",
        prompt="作者输入的灯塔线索",
        answer="Agent 回答的灯塔方向",
    )
    _complete_turn(
        beta,
        beta_session["id"],
        request_id="tool-history-beta",
        prompt="作者输入的灯塔线索",
        answer="BETA_PRIVATE_HISTORY",
    )
    context = AgentToolContext(
        project_id="alpha",
        session_id=alpha_session["id"],
        turn_id=turn["id"],
        run_id="tool-history-run",
        attempt_id="tool-history-attempt",
        store=alpha_story,
        notes_root=tmp_path,
        context_snapshot={"scope": "author"},
    )
    registry = build_story_tool_registry()

    search_definition = registry.get("search_agent_history")
    search = asyncio.run(
        search_definition.handler(
            context,
            search_definition.args_model.model_validate({"query": "灯塔线索", "limit": 5}),
        )
    )
    assert search["project_id"] == "alpha"
    assert all(item["project_id"] == "alpha" for item in search["results"])
    assert any(item["turn_id"] == turn["id"] for item in search["results"])
    assert "BETA_PRIVATE_HISTORY" not in json.dumps(search, ensure_ascii=False)

    open_definition = registry.get("open_agent_history")
    opened = asyncio.run(
        open_definition.handler(
            context,
            open_definition.args_model.model_validate(
                {"session_id": alpha_session["id"], "turn_id": turn["id"], "speaker": "assistant"}
            ),
        )
    )
    assert opened["status"] == "ok"
    assert opened["content"] == "Agent 回答的灯塔方向"


def test_agent_history_search_rechecks_assistant_prose_for_the_active_pov(tmp_path):
    story = StoryStateStore(tmp_path, project_id="alpha")
    viewer = story.create_entity(kind="character", name="示例人物")["id"]
    chapter = story.create_chapter(note_path="chapter.md", title="灯塔", pov_entity_id=viewer)
    agent = AgentStore(story)
    session = agent.create_session()
    hidden_answer = "POV_PRIVATE_SECRET_西岸密道"
    turn = _complete_turn(
        agent,
        session["id"],
        request_id="tool-history-pov",
        prompt="记住这个词，寻找西岸线索",
        answer=hidden_answer,
        result_history=[
            {"role": "user", "content": "记住这个词，寻找西岸线索"},
            {"role": "assistant", "content": hidden_answer},
        ],
    )
    context = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id="tool-history-pov-run",
        attempt_id="tool-history-pov-attempt",
        store=story,
        notes_root=tmp_path,
        context_snapshot={"scope": "pov", "chapter_id": chapter["id"], "viewer_entity_id": viewer},
    )
    registry = build_story_tool_registry()
    definition = registry.get("search_agent_history")

    result = asyncio.run(
        definition.handler(
            context,
            definition.args_model.model_validate({"query": "POV_PRIVATE_SECRET", "limit": 5}),
        )
    )

    assert hidden_answer not in json.dumps(result, ensure_ascii=False)
    assert all(item["speaker"] != "assistant" for item in result["results"])
    assert result["withheld_count"] >= 1


def test_history_search_rebuild_removes_stale_terms_and_session_delete_removes_index(tmp_path):
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    session = store.create_session()
    turn = _complete_turn(
        store,
        session["id"],
        request_id="history-refresh",
        prompt="旧词条：白鹭洲。",
        answer="更新前的内容。",
    )
    assert store.search_history("白鹭洲")["results"]

    with store._connect() as connection:
        connection.execute(
            "UPDATE agent_v2_turns SET prompt = ? WHERE project_id = ? AND id = ?",
            ("新词条：青石巷。", store.project_id, turn["id"]),
        )
    store.rebuild_history_search_index()
    assert store.search_history("白鹭洲")["results"] == []
    assert store.search_history("青石巷")["results"]

    with store._connect() as connection:
        connection.execute(
            "UPDATE agent_v2_sessions SET archived = 1 WHERE project_id = ? AND id = ?",
            (store.project_id, session["id"]),
        )
    current = store.get_session(session["id"])
    store.delete_session(session["id"], expected_updated_at=current["updated_at"])
    assert store.search_history("青石巷")["results"] == []
    assert store.open_history(session["id"], turn["id"])["status"] == "not_found"


def test_session_summary_is_private_idempotent_and_bound_to_its_policy(tmp_path):
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    first = store.create_session()
    second = store.create_session()
    source_turn = store.create_turn(first["id"], request_id="summary-source", prompt="摘要来源")

    recorded = store.record_session_summary(
        first["id"],
        summary="本会话正在修改灯塔场景，保持示例人物视角。",
        source_turn_id=source_turn["id"],
        scope_fingerprint="scope-a",
    )
    replayed = store.record_session_summary(
        first["id"],
        summary="本会话正在修改灯塔场景，保持示例人物视角。",
        source_turn_id=source_turn["id"],
        scope_fingerprint="scope-a",
    )

    assert recorded == replayed
    assert store.get_session_summary(first["id"], scope_fingerprint="scope-a")["summary"] == recorded["summary"]
    assert store.get_session_summary(first["id"], scope_fingerprint="scope-b") is None
    assert store.get_session_summary(second["id"]) is None


def test_legacy_working_memory_is_reviewable_but_excluded_from_context_sources(tmp_path):
    state = StoryStateStore(tmp_path, project_id="alpha")
    memory = AgentMemoryStore(state)
    memory.replace_short_term("# 旧工作记忆\n\n继续检查灯塔场景。")

    assert "继续检查灯塔场景。" in memory.read_short_term()["content"]
    assert all(source["type"] != "agent_short_term_memory" for source in memory.context_sources())


def test_active_memory_snapshot_is_bounded_and_unchanged_after_memory_changes(tmp_path):
    memory = AgentMemoryStore(StoryStateStore(tmp_path, project_id="alpha"))
    candidate = memory.propose_long_term(
        kind="preference",
        title="叙事偏好",
        content="正文保持克制，避免总结式结尾。" * 24,
        source_session_id="session-a",
        source_turn_id="turn-a",
    )
    active = memory.activate_long_term(candidate["id"], expected_revision=1)
    memory.propose_long_term(kind="lesson", content="尚未审核的候选记忆。")

    snapshot = memory.snapshot_for_turn(
        query="叙事",
        scope_fingerprint="scope-a",
        token_budget=1500,
        max_bytes=8192,
    )
    frozen = json.dumps(snapshot, ensure_ascii=False, sort_keys=True)
    assert snapshot["project_id"] == "alpha"
    assert snapshot["scope_fingerprint"] == "scope-a"
    assert snapshot["budget"]["token_limit"] <= 1500
    assert snapshot["budget"]["included_tokens"] <= 1500
    assert snapshot["memory_revision"] == memory.profile()["memory_revision"]
    assert len(frozen.encode("utf-8")) <= 8192
    assert all(source["status"] == "active" for source in snapshot["sources"])
    assert all(
        source["memory_id"] != candidate["id"]
        or source["revision"] == active["revision"]
        for source in snapshot["sources"]
    )
    assert snapshot["sources"]
    assert snapshot["sources"][0]["memory_id"] == active["id"]
    assert snapshot["sources"][0]["revision"] == active["revision"]

    memory.delete_long_term(active["id"], expected_revision=active["revision"])
    assert json.dumps(snapshot, ensure_ascii=False, sort_keys=True) == frozen


def test_session_summary_enters_harness_only_under_its_matching_scope(tmp_path):
    story = StoryStateStore(tmp_path, project_id="alpha")
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-a",
        turn_id="turn-b",
        run_id="run-c",
        attempt_id="attempt-d",
        store=story,
        notes_root=Path(tmp_path),
        context_snapshot={
            "policy_fingerprint": "scope-a",
            "agent_session_summary_scope_fingerprint": "scope-a",
            "agent_session_summary": "本会话正在修改灯塔场景，保持示例人物视角。",
        },
    )

    prompt = instructions_for(context, base="base instructions")

    assert "<agent-session-summary>" in prompt
    assert "保持示例人物视角" in prompt
    mismatched = AgentToolContext(
        project_id="alpha",
        session_id="session-a",
        turn_id="turn-b",
        run_id="run-c",
        attempt_id="attempt-d",
        store=story,
        notes_root=Path(tmp_path),
        context_snapshot={
            "policy_fingerprint": "scope-b",
            "agent_session_summary_scope_fingerprint": "scope-a",
            "agent_session_summary": "PRIVATE_SUMMARY_FROM_ANOTHER_POLICY",
        },
    )
    assert "PRIVATE_SUMMARY_FROM_ANOTHER_POLICY" not in instructions_for(
        mismatched, base="base instructions"
    )


def test_project_backup_removes_other_projects_from_history_fts(tmp_path):
    import sqlite3
    import zipfile

    from backend.story_backup import create_story_backup

    alpha_story = StoryStateStore(tmp_path, project_id="alpha")
    beta_story = StoryStateStore(tmp_path, project_id="beta")
    alpha = AgentStore(alpha_story)
    beta = AgentStore(beta_story)
    alpha_session = alpha.create_session()
    beta_session = beta.create_session()
    _complete_turn(
        alpha,
        alpha_session["id"],
        request_id="backup-alpha-history",
        prompt="ALPHAPRIVATEKEEP",
        answer="Alpha history stays in its project backup.",
    )
    _complete_turn(
        beta,
        beta_session["id"],
        request_id="backup-beta-history",
        prompt="BETAPRIVATEMARKER",
        answer="Beta history must not survive in Alpha's backup.",
    )
    alpha.search_history("ALPHAPRIVATEKEEP")
    beta.search_history("BETAPRIVATEMARKER")

    artifact = create_story_backup(alpha_story, tmp_path, tmp_path / "alpha-history.zip")
    snapshot = tmp_path / "agent-snapshot.sqlite3"
    with zipfile.ZipFile(artifact) as archive:
        snapshot.write_bytes(archive.read("agent.sqlite3"))

    connection = sqlite3.connect(snapshot)
    try:
        messages = connection.execute(
            "SELECT project_id, content FROM agent_v2_history_messages"
        ).fetchall()
        leaked_fts = connection.execute(
            "SELECT project_id FROM agent_v2_history_search_fts WHERE terms MATCH ?",
            ("betaprivatemarker",),
        ).fetchall()
    finally:
        connection.close()

    assert messages
    assert {str(row[0]) for row in messages} == {"alpha"}
    assert "BETAPRIVATEMARKER" not in " ".join(str(row[1]) for row in messages)
    assert leaked_fts == []
