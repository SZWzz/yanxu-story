"""Release-level contracts for project Agent memory."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

from backend.agent_core.messages import content_text

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))

import backend.agent_memory as agent_memory_module  # noqa: E402
from backend.agent_memory import AgentMemoryError, AgentMemoryStore  # noqa: E402
from backend.agent_harness import instructions_for  # noqa: E402
from backend.agent_runtime.runner import CoreHarness  # noqa: E402
from backend.agent_service import AgentContextPreviewConflict, AgentService, _author_preference_memory_prompt  # noqa: E402
from backend.agent_tools import AgentToolContext, build_story_tool_registry  # noqa: E402
from backend.context_builder import build_context  # noqa: E402
from backend.context_builder import estimate_context_tokens  # noqa: E402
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

    # 断的是"这条记忆落在本项目自己的 agent/memory 底下"，不是分隔符长什么样：
    # 生产端返回本机绝对路径（Windows 是反斜杠），比较前先归一成 POSIX 形状。
    assert Path(result["path"]).as_posix().endswith(".storyide/projects/alpha/agent/memory/working.md")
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
    with store._agent_connect() as connection:
        assert connection.execute(
            "SELECT 1 FROM agent_memory_events WHERE project_id = ? AND event_type = 'short_term_compacted'",
            ("alpha",),
        ).fetchone() is not None


def test_short_term_memory_compacts_at_the_headroom_threshold(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    memory = AgentMemoryStore(store, max_short_term_bytes=1_024)
    memory.working_path.parent.mkdir(parents=True, exist_ok=True)
    original = (
        "# Agent 工作记忆\n\n"
        "## 较早交互\n" + "较早内容。" * 31 + "\n\n"
        "## 当前目标\n" + "当前内容。" * 20
    )
    assert len(original.encode("utf-8")) <= memory.max_short_term_bytes
    assert len(original.encode("utf-8")) > int(
        memory.max_short_term_bytes * agent_memory_module.SHORT_TERM_MEMORY_COMPACTION_THRESHOLD
    )
    memory.working_path.write_text(original, encoding="utf-8")

    loaded = memory.read_short_term()

    assert loaded["status"] == "compacted"
    assert loaded["byte_size"] <= int(
        memory.max_short_term_bytes * agent_memory_module.SHORT_TERM_MEMORY_COMPACTION_THRESHOLD
    )
    assert "当前内容。" in loaded["content"]
    assert "较早内容。" not in loaded["content"]


def test_compaction_keeps_the_tail_of_a_note_with_no_headings(tmp_path):
    """整份替换会把作者写的东西全丢掉：没有标题的长笔记必须保留尾部。

    旧实现里 `_compact_markdown` 只保留"整段放得下"的 section；一个都放不下时
    返回一句占位符，于是读一次就把 13KB 的笔记变成 109 字节。这条钉住"读不再销毁"。
    """

    store = StoryStateStore(tmp_path, project_id="alpha")
    memory = AgentMemoryStore(store, max_short_term_bytes=1_024)
    memory.working_path.parent.mkdir(parents=True, exist_ok=True)
    memory.working_path.write_text("作者要求：每章结尾留钩子。" * 200, encoding="utf-8")

    loaded = memory.read_short_term()

    assert loaded["status"] == "compacted"
    assert "每章结尾留钩子" in loaded["content"], "没有标题的长笔记被整份换成了占位符"
    assert loaded["byte_size"] <= int(
        memory.max_short_term_bytes * agent_memory_module.SHORT_TERM_MEMORY_COMPACTION_THRESHOLD
    )


def test_compaction_keeps_the_tail_of_one_oversized_section(tmp_path):
    """单个 section 本身就超预算时，保留它的尾部，而不是整段丢掉。"""

    store = StoryStateStore(tmp_path, project_id="alpha")
    memory = AgentMemoryStore(store, max_short_term_bytes=1_024)
    memory.working_path.parent.mkdir(parents=True, exist_ok=True)
    memory.working_path.write_text(
        "## 设定\n\n" + "示例人物的师父十年前失踪。" * 200, encoding="utf-8"
    )

    loaded = memory.read_short_term()

    assert "示例人物的师父十年前失踪" in loaded["content"]


def test_compaction_records_how_much_it_dropped(tmp_path):
    """丢了东西就要报数：事件里没有 `dropped_chars`，事后没人分得清"压缩过"与"丢过"。"""

    store = StoryStateStore(tmp_path, project_id="alpha")
    memory = AgentMemoryStore(store, max_short_term_bytes=1_024)
    memory.working_path.parent.mkdir(parents=True, exist_ok=True)
    memory.working_path.write_text("旧内容。" * 400, encoding="utf-8")

    memory.read_short_term()

    with store._agent_connect() as connection:
        row = connection.execute(
            "SELECT payload_json FROM agent_memory_events "
            "WHERE project_id = ? AND event_type = 'short_term_compacted'",
            ("alpha",),
        ).fetchone()
    assert row is not None
    payload = json.loads(row["payload_json"])
    assert payload["dropped_chars"] > 0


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
    assert results[0]["retrieval_channel"] == "lexical"
    assert results[0]["retrieval_trace"]["lexical_score"] > 0
    assert "dense_score" not in results[0]["retrieval_trace"]
    assert results[0]["project_id"] == "alpha"


def test_empty_active_memory_search_does_not_touch_the_database(tmp_path, monkeypatch):
    store = StoryStateStore(tmp_path, project_id="alpha")
    memory = AgentMemoryStore(store)
    monkeypatch.setattr(memory, "list_long_term", lambda **_kwargs: [])

    def unexpected(*_args, **_kwargs):
        pytest.fail("empty active-memory search must not open the agent database")

    monkeypatch.setattr(store, "_connect", unexpected)

    assert memory.search("把这一段改紧一点") == []


def test_context_builder_keeps_agent_memory_out_of_story_context_by_default(tmp_path):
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

    assert "_agent_memory_sources" not in bundle
    memory_sources = [
        source for source in bundle["manifest"]
        if source["type"] in {"agent_short_term_memory", "agent_long_term_memory"}
    ]
    assert memory_sources == []
    assert bundle["fingerprint"]
    assert "保持叙事克制" not in bundle["model_input"]
    assert "正文保持克制" not in bundle["model_input"]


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


def test_successful_agent_turn_reuses_the_validated_agent_memory_sources(tmp_path, monkeypatch):
    store = StoryStateStore(tmp_path, project_id="alpha")
    source_calls = 0
    original_context_sources = AgentMemoryStore.context_sources

    def count_context_sources(self, *args, **kwargs):
        nonlocal source_calls
        source_calls += 1
        return original_context_sources(self, *args, **kwargs)

    monkeypatch.setattr(AgentMemoryStore, "context_sources", count_context_sources)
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
            context={"scope": "author"},
        )
        for _ in range(200):
            turn = service.timeline("alpha", session["id"])["turns"][0]
            if turn["status"] in {"succeeded", "failed"}:
                return submission, turn
            await asyncio.sleep(0.01)
        raise AssertionError("Agent turn did not finish")

    _submission, turn = asyncio.run(exercise())

    assert turn["status"] == "succeeded", turn
    # Submission captures active memory once. The worker reuses the persisted
    # snapshot, so it cannot observe a different revision after the turn queues.
    assert source_calls == 1
    content = AgentMemoryStore(store).read_short_term()["content"]
    assert content == "", "普通回合摘要应写入本会话 checkpoint，不应自动追加到共享 working.md"
    session_summary = service._store("alpha").get_session_summary(turn["session_id"])
    assert session_summary is not None
    assert "请检查本章设定" in session_summary["summary"]
    assert "已完成本章检查" in session_summary["summary"]


def test_pov_without_viewer_is_rejected_before_loading_agent_memory(tmp_path, monkeypatch):
    store = StoryStateStore(tmp_path, project_id="alpha")
    AgentMemoryStore(store).replace_short_term("# Agent 工作记忆\n\n- 作者偏好保留简短句子。")

    def unexpected_context_read(*_args, **_kwargs):
        pytest.fail("POV 缺少读者时不应读取不会进入模型上下文的记忆正文")

    monkeypatch.setattr(AgentMemoryStore, "context_sources", unexpected_context_read)
    service = AgentService(
        lambda _project_id: store,
        lambda _project_id: tmp_path,
        stream_fn_factory=lambda **_kw: core_script(output_text="已完成检查。"),
        heartbeat_interval=0.01,
    )

    async def exercise():
        session = service.create_session("alpha")
        with pytest.raises(AgentContextPreviewConflict) as error:
            await service.submit_message(
                "alpha",
                session["id"],
                request_id="missing-pov-memory-count",
                content="请检查当前故事。",
                context={"scope": "pov"},
            )
        return error.value

    error = asyncio.run(exercise())

    assert error.code == "viewer_required"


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
        assert "agent.sqlite3" in archive.namelist()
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
    from backend.http.routers import agent as agent_routes

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    main._project_contexts.clear()
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.get_project()
    service = AgentService(
        lambda _project_id: store,
        lambda _project_id: tmp_path,
    )
    monkeypatch.setattr(agent_routes, "get_story_agent_service", lambda: service)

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
def test_memory_search_offset_continues_where_limit_stopped(tmp_path):
    """记忆检索列按融合分数排（同分稳定）：`offset` 是"先判后切"能往后走的前提。"""
    store = StoryStateStore(tmp_path, project_id="alpha")
    memory = AgentMemoryStore(store)
    made = []
    for index in range(3):
        proposed = memory.propose_long_term(
            kind="lesson", content=f"记住灯座第{index}次", title=f"灯座记忆{index}"
        )
        made.append(
            memory.activate_long_term(proposed["id"], expected_revision=int(proposed["revision"]))["id"]
        )

    every = [row["id"] for row in memory.search("灯座", limit=20)]
    assert len(every) == 3, f"夹具：三条记忆没都被检索到（{every}）"
    assert [row["id"] for row in memory.search("灯座", limit=1, offset=0)] == every[:1]
    assert [row["id"] for row in memory.search("灯座", limit=2, offset=1)] == every[1:3]
    assert memory.search("灯座", limit=2, offset=len(every)) == []

    with pytest.raises(AgentMemoryError, match="offset"):
        memory.search("灯座", offset=-1)


def test_a_project_skill_description_no_longer_enters_the_pov_system_prompt_measured(tmp_path):
    """已处置登记（原为片 19 的"只钉读数不处置"）：项目技能不再进 POV 档的系统指令。

    原句（片 19 量到的读数，2026-09-27 之前为真）：`agent_harness` 把 `system_prompt_index()`
    （每行 `名字: 描述`）拼在指令尾部，这一路不经过任何工具、也不经过打包层的清单，
    所以两档指令里那一行**逐字相同** —— 这条通道从来就不问范围。
    当时留的问题（"整份不给 / 只给名字 / 照给但自报"，OPEN-022）已由作者 2026-09-27 裁成 DEC-005：
    项目技能的名字、描述、正文与系统指令里的索引都不进有范围过滤的那一趟，作者档原文照给。

    本条按原 docstring 的约定改成"已处置"，且保留片 19 那把**两档对比**的尺子：
    只断言"POV 没有"会被"哪里都没有技能索引"糊过去（我在片 19 就写过那句自我循环的教训）。
    工具结果那一面的同一条规则另有判据（`test_the_system_prompt_index_omits_project_skills_for_a_pov_run`），
    两条各测一个载体：这一条测系统指令，那一条测 `list_skills` / `view_skill` 与平台技能不受牵连。
    """
    store = StoryStateStore(tmp_path, project_id="alpha")
    shen = store.create_entity(kind="character", name="示例人物")["id"]
    workspace = tmp_path / "ws"
    skill_dir = workspace / "skills" / "reveal-pacing"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\n"
        "name: reveal-pacing\n"
        "description: 写示例人物丙时记住他是示例人物的父亲，第9幕才揭晓\n"
        "---\n\n"
        "# 揭法\n\n每一步都按那句来。\n",
        encoding="utf-8",
    )

    def _instructions(snapshot):
        return instructions_for(
            AgentToolContext(
                project_id="alpha",
                session_id="session-1",
                turn_id="turn-1",
                run_id="run-1",
                attempt_id="attempt-1",
                store=store,
                notes_root=workspace,
                workspace_root=workspace,
                context_snapshot=snapshot,
            )
        )

    author_instructions = _instructions({"scope": "author", "viewer_entity_id": shen})
    # 先钉夹具：这一份技能确实会被索引出来 —— 否则下面那句"POV 里搜不到"是空的
    author_lines = [line for line in author_instructions.splitlines() if "reveal-pacing" in line]
    assert author_lines == ["- reveal-pacing: 写示例人物丙时记住他是示例人物的父亲，第9幕才揭晓"], (
        f"夹具前提变了：作者档本来就没把这份技能写进索引，{author_instructions[:400]}"
    )

    pov_instructions = _instructions(
        {"scope": "pov", "viewer_entity_id": shen, "agent_memory_status": "available"}
    )
    assert "reveal-pacing" not in pov_instructions, "名字还留在 POV 的系统指令里"
    assert "写示例人物丙时记住他是示例人物的父亲" not in pov_instructions, "描述整条跟着索引进了 POV 的系统指令"
    assert [line for line in pov_instructions.splitlines() if "reveal-pacing" in line] == [], (
        "两档对比：这一行按视角变了才算处置，POV 一档必须整行没有"
    )


def test_routed_writing_injects_only_active_preference_memory(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    memory = AgentMemoryStore(store)
    preference = memory.propose_long_term(
        kind="preference",
        title="写作偏好",
        summary="偏好用短句写正文。",
        content="偏好用短句写正文。",
    )
    memory.activate_long_term(preference["id"], expected_revision=preference["revision"])
    lesson = memory.propose_long_term(
        kind="lesson",
        title="历史线索",
        summary="不应自动注入的历史线索。",
        content="不应自动注入的历史线索。",
    )
    memory.activate_long_term(lesson["id"], expected_revision=lesson["revision"])
    script = core_script(output_text="已按偏好起草。")
    service = AgentService(
        lambda _project_id: store,
        lambda _project_id: tmp_path,
        stream_fn_factory=lambda **_kw: script,
        heartbeat_interval=0.01,
        tool_routing_mode="routed",
    )

    async def exercise():
        from plot_support import reviewed_chapter

        (tmp_path / "3.md").write_text("渡船靠岸。", encoding="utf-8")
        chapter = store.create_chapter(note_path="3.md", title="第三章")
        session = service.create_session("alpha", chapter_id=chapter["id"], context={"scope": "author"})
        await reviewed_chapter(service, "alpha", session["id"], chapter["id"])
        for _ in range(200):
            turn = service.timeline("alpha", session["id"])["turns"][0]
            if turn["status"] in {"succeeded", "failed", "canceled", "outcome_unknown"}:
                return turn
            await asyncio.sleep(0.01)
        raise AssertionError("Agent turn did not finish")

    turn = asyncio.run(exercise())

    assert turn["status"] == "succeeded", turn
    sent = "\n".join(content_text(message.content) for message in script.calls[0].messages)
    assert "偏好用短句写正文" in sent
    assert "不应自动注入的历史线索" not in sent


@pytest.mark.asyncio
async def test_confirmed_preference_survives_question_resume_on_an_unclassified_turn(tmp_path):
    from tests.agent_runtime.test_core_service_flow import _settle

    story = StoryStateStore(tmp_path, project_id="alpha")
    story.create_project(project_id="alpha", name="暮潮")
    memory = AgentMemoryStore(story)
    preference = memory.propose_long_term(kind="preference", content="偏好保留对话间的沉默。")
    memory.activate_long_term(preference["id"], expected_revision=preference["revision"])
    memory.propose_long_term(kind="preference", content="未经确认的偏好。")
    scripts = [
        core_script(call_tools=["ask_user_question"], args_for={"ask_user_question": {"question": "具体是哪一点？"}}),
        core_script(call_tools=["ask_user_question"], output_text="了解了。"),
    ]
    streams = iter(scripts)
    service = AgentService(lambda _: story, lambda _: tmp_path, stream_fn_factory=lambda **_: next(streams),
                           tool_routing_mode="routed")
    try:
        session = service.create_session("alpha", context={"scope": "author"})["id"]
        submission = await service.submit_message("alpha", session, request_id="chat", content="这种感觉对了")
        turn = submission.turn["id"]
        pending = await _settle(service, session, {"waiting_user", "failed"}, turn)
        assert pending["status"] == "waiting_user", pending.get("error_message")
        item, = pending["pending_interaction"]["items"]
        await service.resolve_interaction("alpha", session, turn, answer="只是节奏",
                                          interaction_id=item["interaction_id"])
        done = await _settle(service, session, {"succeeded", "failed"}, turn)
        assert done["status"] == "succeeded", done.get("error_message")
        for script in scripts:
            sent = content_text(script.calls[0].messages[0].content)
            assert "偏好保留对话间的沉默" in sent
            assert "未经确认的偏好" not in sent
    finally:
        await service.shutdown()


def test_routed_preference_memory_is_subject_filtered_and_bounded():
    prompt = _author_preference_memory_prompt(
        [
            {"memory_kind": "preference", "status": "active", "summary": "偏好先写人物动机。"},
            {"memory_kind": "lesson", "status": "active", "text": "不能自动注入的历史事件。"},
            {"memory_kind": "preference", "status": "candidate", "text": "尚未确认的偏好。"},
            {"memory_kind": "preference", "status": "active", "text": "长" * 300},
        ]
    )

    assert "偏好先写人物动机" in prompt
    assert "不能自动注入" not in prompt
    assert "尚未确认" not in prompt
    assert estimate_context_tokens(prompt) <= 256


def test_unavailable_memory_does_not_reuse_unverified_prompt_fields(tmp_path):
    from backend.agent_service_instructions import prepare_memory
    from backend.agent_store import AgentStore

    snapshot = {"agent_preference_memory_prompt": "输入中的推测", "agent_author_profile": "未核实身份",
                "agent_project_notes": "未核实项目笔记"}
    snapshot.update(prepare_memory(
        store=AgentStore(StoryStateStore(tmp_path, project_id="alpha")), project_id="alpha", session_id="session",
        turn_id="turn", run_id="run", attempt_id="attempt", turn_context=snapshot,
        prepared_context_bundle={}, turn_scope={"scope": "author"}, tool_routing_mode="routed",
    ))
    assert snapshot["agent_memory_status"] == "unavailable"
    assert not snapshot["agent_preference_memory_prompt"]
    assert not snapshot["agent_author_profile"] and not snapshot["agent_project_notes"]


def test_the_plot_layer_is_not_filtered_by_the_prompt(tmp_path):
    """情节笔记不该因为和 prompt 没有字面重合就被丢掉。

    实测过的坏行为：两条已激活的笔记，查询"把这段改紧一点"返回 0 条 ——
    而作者正在改第三章的措辞、笔记说"那个反转先别写"。
    """

    store = StoryStateStore(tmp_path, project_id="alpha")
    memory = AgentMemoryStore(store)
    for text in ("第三章那个反转先别写。", "灯座的钥匙在夹层。"):
        item = memory.propose_long_term(
            kind="episode",
            content=text,
            source_refs=[{"type": "chapter", "id": "chapter_x"}],
        )
        memory.activate_long_term(item["id"], expected_revision=1)

    snapshot = AgentService._agent_memory_snapshot_for(
        "alpha", store, {"scope": "author"}, query="把这段改紧一点"
    )

    assert len(snapshot["sources"]) == 2


def test_a_note_about_the_current_chapter_comes_first(tmp_path):
    """引用了当前章节的笔记排在前面，其余按时间倒序 —— 结构信号比字面重合可靠。"""

    store = StoryStateStore(tmp_path, project_id="alpha")
    chapter = store.create_chapter(
        note_path="章节/0001.md", title="第1章", status="drafting"
    )
    memory = AgentMemoryStore(store)
    older = memory.propose_long_term(
        kind="episode",
        content="这一章的反转先别写。",
        source_refs=[{"type": "chapter", "id": chapter["id"]}],
    )
    memory.activate_long_term(older["id"], expected_revision=1)
    newer = memory.propose_long_term(
        kind="episode",
        content="另一条不相干的笔记。",
        source_refs=[{"type": "chapter", "id": "chapter_other"}],
    )
    memory.activate_long_term(newer["id"], expected_revision=1)

    snapshot = AgentService._agent_memory_snapshot_for(
        "alpha", store, {"scope": "author", "chapter_id": chapter["id"]}, query="继续写"
    )

    assert [source["memory_id"] for source in snapshot["sources"]] == [older["id"], newer["id"]]
