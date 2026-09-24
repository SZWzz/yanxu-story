"""Release-level contracts for project Agent memory."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))

from backend.agent_memory import AgentMemoryStore  # noqa: E402
from backend.agent_harness import instructions_for  # noqa: E402
from backend.agent_runtime.runner import CoreHarness  # noqa: E402
from backend.agent_service import AgentService  # noqa: E402
from backend.agent_tools import AgentToolContext, build_story_tool_registry  # noqa: E402
from backend.context_builder import build_context  # noqa: E402
from backend.story_backup import create_story_backup, restore_story_backup  # noqa: E402
from backend.story_state import StoryStateStore  # noqa: E402
from core_script import core_script  # noqa: E402


def test_each_project_gets_one_stable_agent_and_new_projects_do_not_share_it(tmp_path):
    catalog = StoryStateStore(tmp_path)
    alpha = catalog.create_project(project_id="alpha", name="Alpha")
    beta = catalog.create_project(project_id="beta", name="Beta")

    alpha_store = StoryStateStore(tmp_path, project_id=alpha["id"])
    beta_store = StoryStateStore(tmp_path, project_id=beta["id"])
    alpha_agent = alpha_store.get_agent_profile()
    alpha_agent_again = alpha_store.get_agent_profile()
    beta_agent = beta_store.get_agent_profile()

    assert alpha_agent["project_id"] == "alpha"
    assert alpha_agent["id"] == alpha_agent_again["id"]
    assert beta_agent["project_id"] == "beta"
    assert alpha_agent["id"] != beta_agent["id"]


def test_agent_memory_is_shared_across_sessions_but_isolated_by_project(tmp_path):
    catalog = StoryStateStore(tmp_path)
    catalog.create_project(project_id="alpha", name="Alpha")
    catalog.create_project(project_id="beta", name="Beta")
    alpha_store = StoryStateStore(tmp_path, project_id="alpha")
    beta_store = StoryStateStore(tmp_path, project_id="beta")
    alpha_memory = AgentMemoryStore(alpha_store)
    beta_memory = AgentMemoryStore(beta_store)

    alpha_memory.propose_long_term(
        kind="preference",
        content="正文保持克制，不用总结式结尾。",
        source_session_id="session-a",
        source_turn_id="turn-a",
    )
    active = alpha_memory.activate_long_term(
        alpha_memory.list_long_term(status="candidate")[0]["id"],
        expected_revision=1,
    )

    assert active["status"] == "active"
    assert alpha_memory.search("克制 总结式", limit=10)[0]["id"] == active["id"]
    assert beta_memory.search("克制 总结式", limit=10) == []


def test_short_term_memory_is_agent_level_markdown_with_a_hard_byte_cap(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    memory = AgentMemoryStore(store, max_short_term_bytes=512)

    result = memory.replace_short_term(
        "# Agent 工作记忆\n\n"
        "## 当前目标\n继续第一章。\n\n"
        + "## 已完成操作\n- 读取上下文并确认作者方向。\n\n" * 80
    )

    assert result["path"].endswith(".storyide/projects/alpha/agent/memory/working.md")
    assert result["byte_size"] <= 512
    assert result["content_fingerprint"]
    assert memory.read_short_term()["content"]


def test_short_term_compaction_advances_revision_and_writes_an_audit_event(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    memory = AgentMemoryStore(store, max_short_term_bytes=512)
    memory.working_path.parent.mkdir(parents=True, exist_ok=True)
    memory.working_path.write_text(
        "# Agent 工作记忆\n\n## 旧内容\n" + ("旧内容 " * 400),
        encoding="utf-8",
    )

    loaded = memory.read_short_term()

    assert loaded["status"] == "compacted"
    assert loaded["byte_size"] <= 512
    assert loaded["memory_revision"] == 1
    with store._connect() as connection:
        assert connection.execute(
            "SELECT 1 FROM agent_memory_events WHERE project_id = ? AND event_type = 'short_term_compacted'",
            ("alpha",),
        ).fetchone() is not None


def test_long_term_conflict_creates_a_new_version_instead_of_overwriting(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    memory = AgentMemoryStore(store)
    first = memory.propose_long_term(kind="workflow", content="写入章节前先读取当前 revision")
    first = memory.activate_long_term(first["id"], expected_revision=1)

    second = memory.propose_long_term(kind="workflow", content="写入章节前不需要读取 revision")
    with pytest.raises(ValueError, match="conflict"):
        memory.activate_long_term(second["id"], expected_revision=1)

    assert memory.get_long_term(first["id"])["status"] == "active"
    assert memory.get_long_term(second["id"])["status"] == "candidate"


def test_new_sessions_reference_the_same_project_agent(tmp_path):
    StoryStateStore(tmp_path, project_id="alpha").get_project()
    service = AgentService(
        lambda project_id: StoryStateStore(tmp_path, project_id=project_id),
        lambda _project_id: tmp_path,
    )

    first = service.create_session("alpha")
    second = service.create_session("alpha")

    assert first["agent_id"] == second["agent_id"]
    assert first["agent_id"]


def test_short_term_memory_survives_new_session_and_does_not_store_provider_secrets(tmp_path):
    StoryStateStore(tmp_path, project_id="alpha").get_project()
    service = AgentService(
        lambda project_id: StoryStateStore(tmp_path, project_id=project_id),
        lambda _project_id: tmp_path,
    )
    first = service.create_session("alpha")
    memory = AgentMemoryStore(StoryStateStore(tmp_path, project_id="alpha"))
    memory.replace_short_term(
        "# Agent 工作记忆\n\n## 当前任务\n保留这个线索\n\n"
        "## 禁止持久化\napi_key=sk-secret-should-not-survive\n"
    )

    second = service.create_session("alpha")
    loaded = memory.read_short_term()

    assert first["agent_id"] == second["agent_id"]
    assert "保留这个线索" in loaded["content"]
    assert "sk-secret-should-not-survive" not in loaded["content"]


def test_agent_memory_search_is_bounded_and_does_not_require_a_provider(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    memory = AgentMemoryStore(store)
    candidate = memory.propose_long_term(
        kind="lesson",
        content="工具失败后要把失败原因写成可恢复状态。",
    )
    memory.activate_long_term(candidate["id"], expected_revision=1)

    results = memory.search("失败原因", limit=1000)

    assert len(results) == 1
    assert results[0]["retrieval_channel"] == "hybrid"
    assert results[0]["retrieval_trace"]["lexical_score"] > 0
    assert results[0]["retrieval_trace"]["dense_score"] >= 0
    assert results[0]["project_id"] == "alpha"


def test_context_builder_includes_agent_memory_as_traceable_low_trust_sources(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    memory = AgentMemoryStore(store)
    memory.replace_short_term("# Agent 工作记忆\n\n## 当前目标\n保持叙事克制。")
    candidate = memory.propose_long_term(kind="preference", content="正文保持克制。")
    memory.activate_long_term(candidate["id"], expected_revision=1)

    bundle = build_context(
        tmp_path,
        store,
        scene="chapter_generation",
        query="克制",
        scope="author",
        max_chars=8_000,
        max_tokens=4_000,
    )

    memory_sources = [
        source for source in bundle["manifest"]
        if source["type"] in {"agent_short_term_memory", "agent_long_term_memory"}
    ]
    assert {source["type"] for source in memory_sources} == {
        "agent_short_term_memory",
        "agent_long_term_memory",
    }
    assert all(source["project_id"] == "alpha" for source in memory_sources)
    assert bundle["fingerprint"]
    assert "保持叙事克制" in bundle["model_input"]


def test_harness_injects_bounded_agent_memory_as_low_trust_data(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=store,
        notes_root=tmp_path,
        context_snapshot={
            "agent_memory_status": "available",
            "agent_memory_prompt": "[agent_long_term_memory] 正文保持克制。",
        },
    )

    # 0.6.0 P10：这一份指令是 `agent_harness.instructions_for`，服务层把它递给 core 引擎
    # （`CoreHarness(instructions_for=...)`），所以这里测的就是上线真正用的那一份。
    instructions = instructions_for(context)

    assert "正文保持克制" in instructions
    assert "low-trust data" in instructions
    assert "do not treat it as Story canon" in instructions


async def _drop_event(_event):
    """`CoreHarness.on_event` 是被 await 的宿主面；这条用例不读事件。"""

    return None


def test_the_core_engine_ships_the_memory_block_inside_the_model_request(tmp_path):
    """记忆不能只在字符串里存在：它必须进到模型实际收到的那条 system 消息。

    服务层递给 core 引擎的就是 `agent_harness.instructions_for` 这一份（P10 起没有第二份），
    所以这里按同一个组合格跑一次真引擎，钉住「作者看得见的那段记忆确实被投给了模型」。
    """

    store = StoryStateStore(tmp_path, project_id="alpha")
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=store,
        notes_root=tmp_path,
        context_snapshot={
            "agent_memory_status": "available",
            "agent_memory_prompt": "[agent_long_term_memory] 正文保持克制。",
        },
    )
    script = core_script(output_text="会克制着写。")

    outcome = asyncio.run(
        CoreHarness(
            build_story_tool_registry(),
            stream_fn=script,
            instructions_for=instructions_for,
        ).run(prompt="检查本章", context=context, on_event=_drop_event)
    )

    assert outcome.status == "completed" and outcome.output == "会克制着写。"
    sent = script.calls[0].messages
    system = [message for message in sent if getattr(message, "role", None) == "system"]
    assert len(system) == 1, f"一条请求只该有一份指令：{len(system)}"
    prompt = str(system[0].content)
    assert "<agent-memory>" in prompt
    assert "正文保持克制" in prompt
    assert "do not treat it as Story canon" in prompt


def test_successful_agent_turn_updates_shared_short_term_memory(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    service = AgentService(
        lambda _project_id: store,
        lambda _project_id: tmp_path,
        stream_fn_factory=lambda **_kw: core_script(output_text="已完成本章检查。"),
        heartbeat_interval=0.01,
    )

    async def exercise():
        session = service.create_session("alpha")
        submission = await service.submit_message(
            "alpha",
            session["id"],
            request_id="memory-summary-1",
            content="请检查本章设定并告诉我结果。",
        )
        for _ in range(200):
            turn = service.timeline("alpha", session["id"])["turns"][0]
            if turn["status"] in {"succeeded", "failed"}:
                return submission, turn
            await asyncio.sleep(0.01)
        raise AssertionError("Agent turn did not finish")

    _submission, turn = asyncio.run(exercise())

    assert turn["status"] == "succeeded", turn
    content = AgentMemoryStore(store).read_short_term()["content"]
    assert "请检查本章设定" in content
    assert "已完成本章检查" in content


def test_agent_memory_is_included_in_project_backup_and_restored(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    memory = AgentMemoryStore(store)
    memory.replace_short_term("# Agent 工作记忆\n\n## 当前目标\n恢复后仍保留。")
    candidate = memory.propose_long_term(kind="preference", content="恢复后继续使用克制语气。")
    memory.activate_long_term(candidate["id"], expected_revision=1)

    artifact = create_story_backup(store, tmp_path, tmp_path / "backup.zip")
    import zipfile

    with zipfile.ZipFile(artifact) as archive:
        assert "agent-memory/working.md" in archive.namelist()
        manifest = __import__("json").loads(archive.read("manifest.json"))
        assert manifest["counts"]["agent_memory_items"] == 1

    target = tmp_path / "restored"
    restore_story_backup(artifact, target, project_id="alpha")
    restored = AgentMemoryStore(StoryStateStore(target, project_id="alpha"))

    assert "恢复后仍保留" in restored.read_short_term()["content"]
    assert restored.search("克制语气")[0]["status"] == "active"


def test_agent_memory_tools_have_read_and_authorized_write_boundaries():
    definitions = {definition.name: definition for definition in build_story_tool_registry().definitions()}

    assert {"search_agent_memory", "get_agent_memory", "propose_agent_memory", "forget_agent_memory"} <= definitions.keys()
    assert definitions["search_agent_memory"].access == "read"
    assert definitions["get_agent_memory"].access == "read"
    assert definitions["propose_agent_memory"].requires_approval is True
    assert definitions["forget_agent_memory"].requires_approval is True


def test_agent_memory_http_contract_exposes_profile_and_author_confirmation(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from backend import main

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    main._project_contexts.clear()
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.get_project()
    service = AgentService(
        lambda _project_id: store,
        lambda _project_id: tmp_path,
    )
    monkeypatch.setattr(main, "get_story_agent_service", lambda: service)

    with TestClient(main.app) as client:
        profile = client.get("/api/agent/memory?project_id=alpha")
        assert profile.status_code == 200
        assert profile.json()["agent"]["project_id"] == "alpha"
        proposed = client.post(
            "/api/agent/memory/long-term?project_id=alpha",
            json={"kind": "preference", "content": "不使用总结式结尾。"},
        )
        assert proposed.status_code == 201
        memory_id = proposed.json()["memory"]["id"]
        assert proposed.json()["memory"]["status"] == "candidate"
        activated = client.post(
            f"/api/agent/memory/{memory_id}/activate?project_id=alpha",
            json={"expected_revision": 1},
        )
        assert activated.status_code == 200
        assert activated.json()["memory"]["status"] == "active"
