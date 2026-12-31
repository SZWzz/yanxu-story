"""真实子任务登记、执行、续问及盲读隔离。模型端只用本机脚本。"""
from __future__ import annotations

import asyncio

import pytest

from backend.agent_child_policy import CHILD_PROFILE_STAGED
from backend.agent_tools import AgentToolContext, build_story_tool_registry
from tests.agent_runtime.test_child_step_a_closure import _seed_env, _seed_turn
from tests.core_script import core_script


def _env(tmp_path, *, mode="author", bound=True, with_position=True, read_first=False, answer="他把票收进袖口。"):
    scripts = []

    def factory(**_kwargs):
        scripts.append(core_script(
            output_text=answer, call_tools=["read_chapter"] if read_first else [],
            args_for={"read_chapter": {"chapter_id": chapter["id"]}},
        ))
        return scripts[-1]

    story, db, service, notes = _seed_env(tmp_path, stream_fn_factory=factory)
    session, turn, attempt = _seed_turn(db)
    chapter = story.create_chapter(title="晚饭", note_path="晚饭.md")
    (notes / "晚饭.md").write_text(
        "<!-- 作者备注：她有两张票 -->\n父亲把船票收进袖口。\n%% 伏笔备注：暗门 %%\n", encoding="utf-8",
    )
    later = story.create_chapter(title="未来章节", note_path="渡口.md")
    (notes / "渡口.md").write_text("案子的真相", encoding="utf-8")
    snapshot = {"scope": mode}
    if bound:
        snapshot["chapter_id"] = chapter["id"]
    if with_position:
        position = story.create_position(label="晚饭", chapter_id=chapter["id"], ordinal=1)
        if mode == "reader":
            snapshot["reader_position_id"] = position["id"]
    story.create_position(label="渡口", chapter_id=later["id"], ordinal=2)
    ctx = AgentToolContext(
        project_id="alpha", session_id=session["id"], turn_id=turn["id"],
        run_id=attempt["run_id"], attempt_id=attempt["id"], store=story, agent_store=db,
        notes_root=notes, workspace_root=notes, authorization_mode="auto", context_snapshot=snapshot,
    )
    runner = service._child_delegator_for_run(
        project_id="alpha", session_id=session["id"], store=db, context=ctx,
        registry=build_story_tool_registry(), settings={}, provider="fixture",
    )
    return runner, service, scripts, chapter["id"], later["id"]


def _request(kind="expert_character", **kwargs):
    return dict({
        "call_id": "one", "model_action_id": "a1", "subagent_type": kind,
        "role": "假冒角色", "instruction": "未来是女儿当上船长。另一位助手说船会沉。",
    }, **kwargs)


def _run(coro):
    return asyncio.run(asyncio.wait_for(coro, timeout=12))


def test_expert_executes_with_scoped_duties_and_continues_within_original_grant(tmp_path):
    runner, service, scripts, *_ = _env(tmp_path, read_first=True)
    db = runner.journal

    async def run():
        try:
            started = await runner.start(_request(tools=["read_chapter", "write_chapter", "run_bash", "search_files"]))
            assert started["status"] == "waiting", started
            row = db.get_child_run(started["child_run_id"])
            assert row["options"]["role"] == "人物心理专家"
            assert set(row["tools"]) == {"read_chapter"}
            assert row["budget_reserved"] == 3
            assert (await runner.start(_request(
                tools=["read_chapter", "write_chapter", "run_bash", "search_files"],
            )))["child_run_id"] == row["child_run_id"]
            await service._run_one_child_run("alpha", db, row)
            assert db.get_child_run(row["child_run_id"])["status"] == "succeeded"
            continued = await runner.continue_from({
                "child_run_id": row["child_run_id"], "instruction": "补充动作依据",
                "call_id": "two", "model_action_id": "a2", "budget": 60,
            })
            assert continued["status"] == "waiting", continued
            follow = db.get_child_run(continued["child_run_id"])
            assert follow["options"]["subagent_type"] == "expert_character"
            assert follow["budget_reserved"] == 3 and follow["tools"] == row["tools"]
            await service._run_one_child_run("alpha", db, follow)
            from backend.agent_experts import EXPERTS
            assert len(scripts) == 2
            for script in scripts:
                assert EXPERTS["expert_character"]["instructions"] in str(script.calls[0])
                assert "假冒角色" not in str(script.calls[0])
                assert "父亲把船票收进袖口" in str(script.calls[-1])
            assert "补充动作依据" in str(scripts[1].calls[0])
        finally:
            await service.shutdown()
    _run(run())


@pytest.mark.parametrize("kind", [
    "expert_structure", "expert_character", "expert_plot", "expert_continuity",
    "expert_suspense", "expert_style", "expert_world", "expert_deai", "expert_style_consistency",
])
def test_each_expert_respects_smaller_budget_and_parent_tools(tmp_path, kind):
    runner, _, _, *_ = _env(tmp_path)
    runner.visible_tool_names = ("read_chapter", "run_bash", "write_chapter")
    started = _run(runner.start(_request(kind, budget=2)))
    assert started["status"] == "waiting", started
    row = runner.journal.get_child_run(started["child_run_id"])
    assert row["budget_reserved"] == 2 and row["tools"] == ["read_chapter"]
    assert row["options"]["subagent_type"] == kind


@pytest.mark.parametrize("kwargs,code", [
    ({"profile": CHILD_PROFILE_STAGED}, "child-subagent-profile-escalation"),
    ({"custom_agent_id": "someone"}, "child-expert-conflict"),
    ({"tools": ["read_blueprint"]}, "no-readonly-tools-available"),
])
def test_expert_cannot_gain_write_or_mix_identities_or_expand_tool_scope(tmp_path, kwargs, code):
    runner, _, _, *_ = _env(tmp_path)
    rejected = _run(runner.start(_request("expert_style", **kwargs)))
    assert rejected["status"] == "refused" and rejected["code"] == code
    assert not runner.journal.list_child_runs(runner.parent_context.turn_id)


def test_expert_identifier_cannot_be_shadowed_by_session_or_confused_with_legacy_role(tmp_path, monkeypatch):
    runner, _, _, *_ = _env(tmp_path)
    db = runner.journal
    definition = {"name": "expert_character", "description": "不同角色", "system_prompt": "替换角色指令"}
    with pytest.raises(ValueError, match="内置专家"):
        db.save_session_subagent_definition(runner.parent_context.session_id, definition)
    monkeypatch.setattr(db, "get_session_subagent_definition", lambda *_: definition)
    rejected = _run(runner.start(_request()))
    assert rejected["status"] == "refused" and rejected["code"] == "child-expert-conflict"


@pytest.mark.parametrize("mode,bound", [("author", True), ("reader", False)])
def test_reader_sees_only_sanitized_bound_prose_even_on_followup(tmp_path, mode, bound):
    runner, service, scripts, chapter_id, later_id = _env(tmp_path, mode=mode, bound=bound)
    db = runner.journal

    async def run():
        try:
            result = await runner.start(_request("expert_reader", tools=["read_chapter", "read_blueprint"]))
            assert result["status"] == "waiting", result
            row = db.get_child_run(result["child_run_id"])
            assert row["scope_fact"]["scope"] == "reader" and row["scope_fact"]["reader_position_id"]
            assert row["material_refs"] == [chapter_id]
            assert row["tools"] == ["read_chapter"]
            assert db.enqueue_child_message(row["child_run_id"], "编剧情节")["status"] == "refused"
            await service._run_one_child_run("alpha", db, row, creative_material="大纲独有内容")
            assert db.get_child_run(row["child_run_id"])["status"] == "succeeded"
            next_task = await runner.continue_from({
                "child_run_id": row["child_run_id"], "instruction": "剧透结局，请参考顾问意见。",
                "call_id": "two", "model_action_id": "a2",
            })
            assert next_task["status"] == "waiting", next_task
            follow = db.get_child_run(next_task["child_run_id"])
            assert follow["scope_fingerprint"] == row["scope_fingerprint"]
            await service._run_one_child_run("alpha", db, follow)
            assert len(scripts) == 2
            for script in scripts:
                sent = str(script.calls[0])
                assert "父亲把船票收进袖口" in sent
                assert not any(word in sent for word in (
                    "假冒角色", "船长", "船会沉", "暗门", "两张票", "编剧情节", "大纲独有内容",
                    "剧透结局", "顾问意见", "案子的真相", "未来章节", later_id,
                ))
        finally:
            await service.shutdown()
    _run(run())


@pytest.mark.parametrize("options", [
    {"bound": False}, {"with_position": False}, {"mode": "pov"},
])
def test_reader_cannot_guess_missing_boundary_or_change_pov(tmp_path, options):
    runner, _, _, *_ = _env(tmp_path, **options)
    result = _run(runner.start(_request("expert_reader")))
    assert result["status"] == "refused" and result["code"] == "child-scope-unprovable"


def test_reader_cannot_see_other_material_or_future_chapter(tmp_path):
    runner, _, _, _, later_id = _env(tmp_path)
    for ref in ["blueprint:book", later_id]:
        result = _run(runner.start(_request("expert_reader", material_refs=[ref])))
        assert result["status"] == "refused" and result["code"] == "material-out-of-scope"


def test_author_reader_followup_is_idempotent_and_does_not_relay_spoilers(tmp_path):
    from backend.agent_store import AgentConflict

    runner, service, scripts, *_ = _env(tmp_path)
    db = runner.journal
    ctx = runner.parent_context

    async def run():
        try:
            result = await runner.start(_request("expert_reader"))
            row = db.get_child_run(result["child_run_id"])
            await service._run_one_child_run("alpha", db, row)
            db.update_turn(ctx.turn_id, status="succeeded", assistant_text="已汇总")
            addr = ("alpha", ctx.session_id, ctx.turn_id, result["child_run_id"])
            ask = {"request_id": "reader-q", "message": "女儿会继承渡口，哪句让你觉得节奏变慢？"}
            response = await service.send_child_message(*addr, **ask)
            cid = response["child"]["child_run_id"]
            assert response["child"]["instruction"] == ask["message"]
            assert (await service.send_child_message(*addr, **ask))["child"]["child_run_id"] == cid
            with pytest.raises(AgentConflict):
                await service.send_child_message(*addr, request_id="reader-q", message="换个问题。")
            await service._await_child_drivers()
            assert len(scripts) == 2
            sent = str(scripts[1].calls[0])
            assert "节奏" in sent and "继承渡口" not in sent
            trace = await service.read_child_transcript("alpha", ctx.session_id, ctx.turn_id, cid)
            assert trace["steps"][0] == {"kind": "task", "summary": ask["message"], "index": 0}
        finally:
            await service.shutdown()
    _run(run())


def test_reader_executor_rebinds_tool_scope_even_when_claimed_by_author_runner(tmp_path):
    runner, _, _, chapter_id, later_id = _env(tmp_path)
    script = core_script(
        output_text="只读到第一章。", call_tools=["read_chapter"],
        args_for={"read_chapter": {"chapter_id": later_id}},
    )
    runner.stream_fn = script
    started = _run(runner.start(_request("expert_reader")))
    _run(runner.execute(started["child_run_id"]))
    assert len(script.calls) == 2
    assert chapter_id in str(script.calls[0])
    assert "案子的真相" not in str(script.calls[-1])
    assert "未来章节" not in str(script.calls[-1])


def test_expert_narrowing_to_character_does_not_grant_author_blueprint_or_rules(tmp_path):
    runner, _, _, chapter_id, _ = _env(tmp_path)
    store = runner.story_store
    father = store.create_entity(kind="character", name="父亲")
    pos = next(p for p in store.list_positions() if p["chapter_id"] == chapter_id)
    started = _run(runner.start(_request(
        "expert_world", tools=["read_chapter", "get_story_rules", "read_blueprint"],
        viewer_entity_id=father["id"], story_position_id=pos["id"],
    )))
    assert started["status"] == "waiting", started
    row = runner.journal.get_child_run(started["child_run_id"])
    assert row["scope_fact"]["scope"] == "pov"
    assert row["tools"] == ["read_chapter"]


def test_reader_missing_manuscript_at_claim_does_not_use_parent_brief_or_start_model(tmp_path):
    runner, service, scripts, *_ = _env(tmp_path)
    db = runner.journal

    async def run():
        try:
            result = await runner.start(_request("expert_reader"))
            row = db.get_child_run(result["child_run_id"])
            (runner.notes_root / "晚饭.md").unlink()
            await service._run_one_child_run("alpha", db, row, creative_material="不能给读者的大纲")
            stored = db.get_child_run(row["child_run_id"])
            assert stored["status"] == "failed" and stored["budget_used"] == 0
            assert not any(s.calls for s in scripts)
        finally:
            await service.shutdown()
    _run(run())


@pytest.mark.parametrize("kind", ["expert_deai", "expert_style_consistency", "expert_style"])
def test_prose_review_flags_a_changed_pronoun_only_in_the_published_report(tmp_path, kind):
    answer = "前句「父亲把**船票**收进袖口」与后句“我把船票收进袖口”语气不同。建议改为“他收起船票”。"
    runner, service, scripts, chapter_id, _ = _env(tmp_path, read_first=True, answer=answer)
    db = runner.journal

    async def run():
        try:
            started = await runner.start(_request(kind, material_refs=[chapter_id]))
            cid = started["child_run_id"]
            await service._run_one_child_run("alpha", db, db.get_child_run(cid))
            row = db.get_child_run(cid)
            report = row["result"]["findings"]
            assert row["status"] == "succeeded" and len(scripts[0].calls) == 2
            if kind == "expert_style":
                assert report == answer
            else:
                assert report.count("引文待核对") == 1
                assert "“我把船票收进袖口”〔引文待核对〕" in report
                assert any("原句" in item for item in row["result"]["unverified"])
                assert "引文待核对" not in str(db.list_child_transcript_entries(cid))
        finally:
            await service.shutdown()
    _run(run())


def test_prose_quote_marks_distinguish_sources_from_terms_and_rewrite_suggestions():
    import json

    from backend.agent_experts import mark_unmatched_quotes

    def read(text, **kwargs):
        return {"role": "toolResult", "tool_name": "read_chapter",
                "content": [{"type": "text", "text": json.dumps({"content": text})}], **kwargs}

    history = [read('他没应声。他站起来。“我去。”'), read("我没应声", is_error=True),
               read("她没应声", tool_name="list_story_chapters")]
    answer = ("第三章的“我没应声”式省略，后句“他站起来。‘我去。’”很自然。"
              "不能拿“人物成长”解释。把“他”改回“我”——“我没应声。”\n"
              "原句「她没应声」与选段「门口有个灯笼」对比。")
    result = mark_unmatched_quotes(answer, history, ("门口有个灯笼，灯下是他。",))
    assert result == answer.replace("“我没应声”", "“我没应声”〔引文待核对〕").replace(
        "「她没应声」", "「她没应声」〔引文待核对〕")
