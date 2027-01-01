"""Verify approval, model inputs and artifact application using temporary project stores."""

import asyncio

import pytest

from backend.agent_plot_flow import check_plot_tool, dispatch_plot
from backend.agent_plot_prose import extract_plot_prose
from backend.agent_service import AgentService
from backend.agent_tool_outcomes import ToolRejected
from backend.story_plot import PlotService
from backend.story_state import StoryStateStore
from core_script import core_script
from test_story_plot import blueprint, graph_content


@pytest.fixture
def task(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.create_project(project_id="alpha", name="甲")
    path = tmp_path / "1.md"
    path.write_text("渡船靠岸。", encoding="utf-8")
    chapter = store.create_chapter(note_path="1.md", title="第一章")["id"]
    blueprint(store, chapter)
    plots = PlotService(store, tmp_path)
    script = core_script(output_text="改走西岸，船夫递给她一本册子。")
    host = AgentService(lambda _: store, lambda _: tmp_path, stream_fn_factory=lambda **_: script)
    sid = host.create_session("alpha", chapter_id=chapter, context={"scope": "author"})["id"]
    content = graph_content()
    content["nodes"][0].update(action="改走西岸", locked=True)
    content["nodes"].append({"id": "other", "title": "弃用路线暗号青玉盒"})
    content["routes"].append({"id": "r2", "title": "侧线", "node_ids": ["n1", "other", "n3"]})
    graph = plots.create(chapter_id=chapter, operation_id="make", session_id=sid, content=content)
    return host, plots, graph, script, path


def approve(plots, graph, *, mode="rewrite"):
    return plots.confirm(
        graph["id"],
        expected_revision=graph["revision"],
        operation_id="yes",
        session_id=graph["session_id"],
        route_id="r1",
        mode=mode,
    )


async def wait_terminal(host, graph, expected="succeeded"):
    for _ in range(500):
        turns = host.timeline("alpha", graph["session_id"])["turns"]
        if turns and turns[-1]["status"] not in ("queued", "running"):
            await host.shutdown()
            assert turns[-1]["status"] == expected, turns[-1]
            return turns[-1]
        await asyncio.sleep(0.01)
    pytest.fail("draft did not settle")


STREAM_ERROR = (
    "stream error: stream disconnected before completion: "
    "error decoding response body: expected value at line 1 column 1"
)


@pytest.mark.parametrize(("mode", "reply"), [
    ("rewrite", STREAM_ERROR),
    ("continue", "\ufffd\ufffd: " + STREAM_ERROR + "; error decoding response body: expected value at line 1 column 1"),
], ids=["rewrite", "continue_with_corrupt_prefix"])
def test_plot_rejects_error_text_even_when_stream_ends_normally(task, mode, reply):
    host, plots, graph, script, path = task
    script.output_text = reply
    sid = graph["session_id"]

    async def run():
        await dispatch_plot(host, "alpha", approve(plots, graph, mode=mode))
        return await wait_terminal(host, graph, expected="failed")

    turn = asyncio.run(run())
    assert turn["error_code"] == "provider_invalid_output"
    assert "重新确认路线" in turn["error_message"]
    assert not turn["assistant_text"]
    assert len(script.calls) == 1
    assert not host.list_artifacts("alpha", sid)["artifacts"]
    # A failed drafting turn releases the confirmation, keeping the graph for review.
    after = plots.get(graph["id"])
    assert after["status"] == "review" and not after["confirmation_id"]
    assert after["revision"] == graph["revision"] and not after["artifact_id"]
    assert path.read_text(encoding="utf-8") == "渡船靠岸。"
    events = host._store("alpha").list_events(sid)
    assert not {"artifact_staged", "assistant_message_completed", "run_finished"} & {e["type"] for e in events}
    failure = next(e["payload"] for e in events if e["type"] == "run_failed")
    assert failure["retryable"] is False and not failure["partial_text"]


def test_plot_preserves_diagnostic_quoted_in_actual_prose(task):
    host, plots, graph, script, _ = task
    script.output_text = f"屏幕上亮起一行字：{STREAM_ERROR}。船夫合上电脑，推开舱门。"

    async def run():
        await dispatch_plot(host, "alpha", approve(plots, graph))
        return await wait_terminal(host, graph)

    assert asyncio.run(run())["assistant_text"] == script.output_text
    assert plots.get(graph["id"])["status"] == "draft_ready"


@pytest.mark.parametrize(
    "scope,first_line,full",
    [
        ("整章重起", "# 第二章 灯下无光", True),
        ("整章重写", "## 第2章 灯下无光", True),
        ("不整章重写", "# 第二章 灯下无光", False),
        ("从结尾续写", "# 第二章 灯下无光", False),
        ("整章重起", "她推开了门。", False),
    ],
)
def test_full_chapter_needs_explicit_scope_and_an_independent_title(scope, first_line, full):
    prose = f"{first_line}\r\n\r\n他看着那张纸。"
    reply = (
        f"以下是第二章按第 2 版剧情起的正文草稿（{scope}、不写入、不暂存）。\r\n\r\n"
        f"---\r\n\r\n{prose}\r\n\r\n---\r\n\r\n\\*\\*交付说明\\*\\*\r\n\r\n- 未写入。"
    )
    assert extract_plot_prose(reply) == (prose, full)


def test_plot_stages_only_the_chapter_inside_a_delivery_wrapper(task):
    host, plots, graph, script, path = task
    sid = graph["session_id"]
    prose = "# 第一章 渡口\n\n　　她翻开船册。\n\n---\n\n【警告】渡船即将离岸。"
    script.output_text = (
        "以下是第一章按第 2 版剧情起的正文草稿（整章重起、不写入、不暂存）。\n\n"
        f"---\n\n{prose}\n\n---\n\n**交付说明**\n\n- 保留了渡船。\n- 未写入正文。"
    )

    async def run():
        await dispatch_plot(host, "alpha", approve(plots, graph))
        return await wait_terminal(host, graph)

    turn = asyncio.run(run())
    assert turn["assistant_text"] == prose
    args = ("alpha", sid, plots.get(graph["id"])["artifact_id"])
    artifact = host.get_artifact(*args)
    assert artifact["title"] == "第一章 渡口"
    assert artifact["content"] == prose and artifact["content_chars"] == len(prose)
    assert artifact["source_manifest"]["plot_full_chapter"] is True
    store = host._store("alpha")
    history = store.get_attempt(artifact["attempt_id"])["result_history"]
    assert history[-1]["content"][-1]["text"] == prose
    events = store.list_events(sid)
    assert next(e["payload"]["text"] for e in events if e["type"] == "assistant_message_completed") == prose
    assert host.preview_artifact_apply(*args, artifact_version=1)["written_text"] == prose
    assert path.read_text(encoding="utf-8") == "渡船靠岸。"
    assert "不加前言" in str(script.calls[0]) and "交付说明" in str(script.calls[0])


@pytest.mark.parametrize("body", ["", STREAM_ERROR])
def test_plot_delivery_wrapper_cannot_hide_a_missing_or_invalid_draft(task, body):
    host, plots, graph, script, path = task
    script.output_text = f"以下是正文草稿。\n\n---\n\n{body}\n\n---\n\n**交付说明**\n\n- 已结束。"

    async def run():
        await dispatch_plot(host, "alpha", approve(plots, graph))
        return await wait_terminal(host, graph, expected="failed")

    assert asyncio.run(run())["error_code"] == "provider_invalid_output"
    assert not host.list_artifacts("alpha", graph["session_id"])["artifacts"]
    assert path.read_text(encoding="utf-8") == "渡船靠岸。"


def test_plot_preserves_scene_breaks_and_in_story_instructions(task):
    host, plots, graph, script, _ = task
    script.output_text = "# 第一章 交付\n\n---\n\n她展开纸。\n\n---\n\n**交付说明**\n\n- 还给船夫。"

    async def run():
        await dispatch_plot(host, "alpha", approve(plots, graph))
        return await wait_terminal(host, graph)

    assert asyncio.run(run())["assistant_text"] == script.output_text


def test_review_does_not_unwrap_the_manuscript_a_second_time(task):
    host, plots, graph, script, _ = task
    prose = "以下是正文草稿。\n\n---\n\n她展开纸。\n\n---\n\n**交付说明**\n\n- 还给船夫。"
    script.output_text = f"以下是正文草稿。\n\n---\n\n{prose}\n\n---\n\n**交付说明**\n\n- 未写入。"

    async def run():
        await dispatch_plot(host, "alpha", approve(plots, graph))
        return await wait_terminal(host, graph)

    assert asyncio.run(run())["assistant_text"] == prose
    args = ("alpha", graph["session_id"], plots.get(graph["id"])["artifact_id"])
    assert host.preview_artifact_apply(*args, artifact_version=1)["written_text"] == prose


def test_confirm_recovery_double_delivery_and_rewrite(task):
    host, plots, graph, script, path = task
    assert not script.calls
    row = approve(plots, graph)
    sid = row["session_id"]

    async def run():
        await host.start(["alpha"])
        await dispatch_plot(host, "alpha", row)
        await wait_terminal(host, graph)

    asyncio.run(run())
    assert len(script.calls) == 1
    request = str(script.calls[0])
    assert "改走西岸" in request and "弃用路线暗号青玉盒" not in request
    row = plots.get(graph["id"])
    assert row["status"] == "draft_ready", row
    assert path.read_text(encoding="utf-8") == "渡船靠岸。"
    args = ("alpha", sid, row["artifact_id"])
    result = host.apply_artifact(*args, artifact_version=1, request_id="apply")
    assert result["status"] == "applied", result
    assert host.apply_artifact(*args, artifact_version=1, request_id="apply")["replayed"]
    assert plots.get(graph["id"])["status"] == "applied"
    assert path.read_text(encoding="utf-8").strip() == "改走西岸，船夫递给她一本册子。"


def test_replaying_application_repairs_a_lost_plot_receipt_without_rewriting(task, monkeypatch):
    from backend import agent_plot_flow

    host, plots, graph, script, path = task
    row = approve(plots, graph)

    async def run():
        await dispatch_plot(host, "alpha", row)
        await wait_terminal(host, graph)

    asyncio.run(run())
    draft = plots.get(graph["id"])
    args = ("alpha", row["session_id"], draft["artifact_id"])

    # Simulate process exit after durably applying the artifact, before the plot acknowledgement.
    with monkeypatch.context() as patch:
        patch.setattr(agent_plot_flow, "mark_applied", lambda *_: None)
        host.apply_artifact(*args, artifact_version=1, request_id="commit")
    assert plots.get(graph["id"])["status"] != "applied"
    written = path.read_bytes()
    stamp = path.stat().st_mtime_ns
    assert host.apply_artifact(*args, artifact_version=1, request_id="commit")["replayed"]
    assert plots.get(graph["id"])["status"] == "applied"
    assert path.read_bytes() == written and path.stat().st_mtime_ns == stamp
    assert len(script.calls) == 1


def test_discarded_plot_draft_returns_to_review_without_rewriting_or_redispatching(task):
    from backend.story_plot import PlotError

    host, plots, graph, script, path = task
    sid = graph["session_id"]

    async def run():
        await dispatch_plot(host, "alpha", approve(plots, graph))
        await wait_terminal(host, graph)

    asyncio.run(run())
    row = plots.get(graph["id"])
    key = ("alpha", sid, row["artifact_id"])
    host.revise_artifact(*key, expected_artifact_version=1, patch={"title": "暂留"})
    assert plots.get(graph["id"])["status"] == "draft_ready"
    host.revise_artifact(*key, expected_artifact_version=2, patch={"status": "discarded"})
    restarted = PlotService(plots.store)
    for summary in (plots.get(graph["id"]), restarted.list_session(sid)[0], restarted.list_graphs(graph["chapter_id"])[0]):
        assert summary["status"] == "review"
        assert summary["revision"] == graph["revision"]
        assert not summary.get("artifact_id") and not summary.get("confirmation_id")
    assert plots.operation("yes")["confirmation_id"] == row["confirmation_id"]
    with pytest.raises(PlotError):
        plots.check_confirmation(graph["id"], row["confirmation_id"], sid)
    retried = plots.confirm(graph["id"], expected_revision=graph["revision"], operation_id="retry",
                            session_id=sid, route_id="r1", mode="rewrite")
    assert retried["status"] == "confirmed_pending" and retried["confirmation_id"] != row["confirmation_id"]
    assert host.get_artifact(*key)["status"] == "discarded"
    assert len(script.calls) == 1 and path.read_text(encoding="utf-8") == "渡船靠岸。"


def test_discard_cannot_release_a_different_confirmation_or_an_active_successor(task):
    host, plots, graph, _, _ = task
    sid = graph["session_id"]

    async def run():
        await dispatch_plot(host, "alpha", approve(plots, graph))
        await wait_terminal(host, graph)

    asyncio.run(run())
    row = plots.get(graph["id"])
    aid = row["artifact_id"]
    agent = host._store("alpha")
    agent.revise_artifact(aid, expected_artifact_version=1, patch={"status": "discarded"})
    with plots.store.transaction(immediate=True) as db:
        db.execute("UPDATE story_plot_workflows SET confirmation_id='other' WHERE project_id=? AND graph_id=?",
                   ("alpha", graph["id"]))
    assert plots.get(graph["id"])["status"] == "draft_ready"
    with plots.store.transaction(immediate=True) as db:
        db.execute("UPDATE story_plot_workflows SET confirmation_id=? WHERE project_id=? AND graph_id=?",
                   (row["confirmation_id"], "alpha", graph["id"]))
    turn = agent.create_turn(sid, request_id="another", prompt="修订")
    attempt = agent.claim_attempt(turn["current_attempt_id"], worker_id="test")
    successor = agent.finalize_success(
        attempt_id=attempt["id"], worker_id="test", lease_token=attempt["lease_token"],
        assistant_text="另一个版本。", result_history=[], artifact={
            "kind": "chapter_continuation", "target_chapter_id": graph["chapter_id"],
        },
    )
    agent.revise_artifact(successor["artifact"]["artifact_id"], expected_artifact_version=1, patch={"parent_artifact_id": aid})
    assert plots.get(graph["id"])["status"] == "draft_ready"


def test_changed_graph_cannot_apply_old_draft(task):
    host, plots, graph, script, path = task
    row = approve(plots, graph)

    async def run():
        await dispatch_plot(host, "alpha", row)
        await wait_terminal(host, graph)

    asyncio.run(run())
    aid = plots.get(graph["id"])["artifact_id"]
    from test_story_plot import content_of

    next_doc = content_of(graph)
    next_doc["nodes"][1]["title"] = "另谋出路"
    plots.save(graph["id"], expected_revision=graph["revision"], operation_id="edit", content=next_doc)
    result = host.apply_artifact("alpha", graph["session_id"], aid, artifact_version=1, request_id="old")
    assert result["status"] == "stale"
    assert path.read_text(encoding="utf-8") == "渡船靠岸。"


def test_pause_generation_keeps_manual_plot_and_does_not_dispatch_on_restart(task, monkeypatch):
    from backend.agent_plot_flow import bind_plot_request, recover_dispatches
    from backend.agent_store import AgentConflict
    from test_story_plot import content_of

    host, plots, graph, script, path = task
    monkeypatch.setenv("STORYIDE_PLOT_GENERATION_DISABLED", "1")
    with pytest.raises(AgentConflict, match="已暂停"):
        bind_plot_request(host, "alpha", graph["session_id"], graph["chapter_id"], "续写本章", {}, None)
    edited = content_of(graph)
    edited["nodes"][1]["title"] = "手工插入的决定"
    row = plots.save(graph["id"], expected_revision=1, operation_id="manual", content=edited)
    approve(plots, row)
    asyncio.run(recover_dispatches(host, "alpha"))
    assert not script.calls
    assert not host.timeline("alpha", row["session_id"])["turns"]
    assert plots.get(row["id"])["nodes"][1]["title"] == "手工插入的决定"
    assert path.read_text(encoding="utf-8") == "渡船靠岸。"


def test_two_turn_plot_preserves_transcript_but_discards_rejected_route(task):
    from backend.agent_runtime.history import core_history_objects
    from test_plot_agent_planning import PlotStream
    from test_story_plot import content_of
    from test_story_workflow_sources import _run

    host, plots, first, script, path = task
    chapter = first["chapter_id"]
    sid = first["session_id"]
    ref = {
        "kind": "outline_draft",
        "chapter_id": chapter,
        "run_id": "selected",
        "base_revision_id": plots.store.get_chapter(chapter)["current_revision_id"],
        "result_hash": _run(plots.store, chapter, "selected", outline="作者原提纲东渡"),
    }
    plan = PlotStream(chapter, plots, True)
    host.stream_fn_factory = lambda **_: plan

    async def run():
        await host.submit_message(
            "alpha",
            sid,
            request_id="author",
            content="续写本章，文风简洁。",
            context={"scope": "author", "author_workflow_source": ref},
        )
        for _ in range(600):
            turns = host.timeline("alpha", sid)["turns"]
            if turns and turns[-1]["status"] == "succeeded":
                break
            await asyncio.sleep(0.01)
        assert turns[-1]["status"] == "succeeded", turns[-1]
        assert "作者原提纲东渡" in str(plan.calls[0])
        assert "workflow_source" in str(plan.calls[0])
        row = plots.get(next(g["id"] for g in plots.list_session(sid) if g["id"] != first["id"]))
        content = content_of(row)
        content["nodes"][1]["title"] = "改走西岸"
        row = plots.save(row["id"], expected_revision=row["revision"], operation_id="revise", content=content)
        host.stream_fn_factory = lambda **_: script
        await dispatch_plot(host, "alpha", approve(plots, row))
        await wait_terminal(host, row)
        final = host.timeline("alpha", sid)["turns"][-1]
        journal = host._store("alpha")
        history = journal.get_attempt(journal.get_turn(final["id"])["current_attempt_id"])["result_history"]
        assert len(core_history_objects(history)) > 4
        assert "作者原提纲东渡" not in str(script.calls[0])
        artifact = host.list_artifacts("alpha", sid)["artifacts"][0]
        assert artifact["source_manifest"]["plot_workflow_source"] == {
            "kind": "outline_draft",
            "id": "selected",
            "hash": ref["result_hash"],
        }
        with plots.store.transaction(immediate=True) as db:
            db.execute("UPDATE narrative_runs SET status='failed' WHERE id='selected' AND project_id='alpha'")
        result = host.apply_artifact("alpha", sid, artifact["artifact_id"], artifact_version=1, request_id="stale")
        assert result["status"] == "stale"
        assert path.read_text(encoding="utf-8") == "渡船靠岸。"

    asyncio.run(run())
    assert len(script.calls) == 1
    request = str(script.calls[0])
    assert "改走西岸" in request and "文风简洁" in request
    assert "拦船" not in request and "禁止展示的模型草稿" not in request


def test_planning_rejects_stale_author_sources_and_binds_preview(task):
    from backend.agent_plot_flow import bind_plot_request
    from backend.agent_service import _context_preparation_input_fingerprint
    from backend.agent_store import AgentConflict

    host, plots, row, script, path = task
    ref = {
        "kind": "outline_draft",
        "chapter_id": row["chapter_id"],
        "run_id": "invalid",
        "base_revision_id": "previous",
        "result_hash": "a" * 64,
    }
    ctx = {"workflow": "continue_chapter", "author_workflow_source": ref}

    def fingerprint(context):
        return _context_preparation_input_fingerprint(
            "alpha", row["session_id"], context, context_window=1000, max_output_tokens=100
        )

    assert fingerprint(ctx) != fingerprint({"workflow": "continue_chapter"})
    with pytest.raises(AgentConflict):
        bind_plot_request(host, "alpha", row["session_id"], row["chapter_id"], "按指定提纲起草", ctx, None)
    assert not script.calls


def test_long_chapter_has_one_verified_artifact_and_workflow_link(task):
    from backend.story_chapter_workflow import for_store

    host, plots, graph, script, path = task
    script.output_text = "跨过渡口。\n" * 1300

    async def run():
        await dispatch_plot(host, "alpha", approve(plots, graph))
        await wait_terminal(host, graph)

    asyncio.run(run())
    rows = host.list_artifacts("alpha", graph["session_id"])["artifacts"]
    assert len(rows) == 1
    assert rows[0]["source_manifest"]["segment_count"] == 2
    items = for_store(plots.store).page(graph["chapter_id"])["items"]
    assert any(item["locator"].get("artifact_id") == rows[0]["artifact_id"] for item in items)
    assert path.read_text(encoding="utf-8") == "渡船靠岸。"


@pytest.mark.parametrize("prompt", ["不要重推剧情图", "能否重推", "假如重推这张剧情图", "她说『重推』，请翻译"])
def test_pending_review_not_reopened_by_questions_or_negation(task, prompt):
    from backend.agent_plot_flow import bind_plot_request

    host, _, row, script, _ = task
    context = {}
    bind_plot_request(host, "alpha", row["session_id"], row["chapter_id"], prompt, context, None)
    assert "_plot_phase" not in context and not script.calls


def test_implicit_edit_preparation_binds_the_exact_graph(task):
    host, _, row, script, _ = task
    context = {"chapter_id": row["chapter_id"], "query": "重新推演后续剧情", "knowledge_mode": "author"}
    preview = host.preview_context("alpha", row["session_id"], context=context)
    saved = host._store("alpha").get_context_preparation(row["session_id"], preview["preparation_id"])
    intent = saved["dependencies"]["intent"]
    assert intent["task"] == "edit"
    assert intent["graph"] == {"graph_id": row["id"], "revision": row["revision"]}
    assert not script.calls


def test_pending_review_prompt_cannot_bypass_via_a_new_turn(task):
    from backend.agent_plot_flow import bind_plot_request

    host, plots, row, script, path = task
    context = {}
    bind_plot_request(host, "alpha", row["session_id"], row["chapter_id"], "重新推演后续剧情", context, None)
    assert context["_plot_phase"] == "edit"
    assert context["_plot_revision"] == 1
    assert context["_plot_graph_id"] == row["id"]
    assert not script.calls


@pytest.mark.parametrize("prompt", ["继续", "可以。", "确认本版", "好，开始起草吧"])
def test_pending_review_needs_an_explicit_version_button_before_generation(task, prompt):
    from backend.agent_plot_flow import bind_plot_request
    from backend.agent_store import AgentConflict

    host, plots, row, script, path = task
    with pytest.raises(AgentConflict, match="剧情图"):
        bind_plot_request(host, "alpha", row["session_id"], row["chapter_id"], prompt, {}, None)
    assert plots.get(row["id"])["status"] == "review"
    assert not script.calls


def test_ready_plot_acknowledgement_returns_the_existing_draft_without_another_turn(task):
    from backend.agent_plot_flow import bind_plot_request
    from backend.agent_store import AgentConflict

    host, plots, graph, script, path = task
    sid, chapter = graph["session_id"], graph["chapter_id"]
    ref = {"graph_id": graph["id"], "revision": graph["revision"], "node_ids": ["n1"]}

    async def run():
        await dispatch_plot(host, "alpha", approve(plots, graph, mode="continue"))
        await wait_terminal(host, graph)
        request = "acknowledge-draft"
        try:
            await host.start_message_submission(
                "alpha", sid, request_id=request, content="这个版本可以", chapter_id=chapter,
                context={"plot_ref": ref, "scope": "author"},
            )
            await host._submission_tasks[("alpha", sid, request)]
            return host.get_message_submission("alpha", sid, request)
        finally:
            await host.shutdown()

    result = asyncio.run(run())
    assert result["status"] == "failed" and result["turn"] is None
    assert result["request_id"] == "acknowledge-draft"
    assert result["error_code"] == "plot_draft_ready"
    assert result["error_message"] == "草稿已生成，请在草稿卡上确认写入。"
    assert len(host.timeline("alpha", sid)["turns"]) == len(script.calls) == 1
    ready = plots.get(graph["id"])
    assert ready["status"] == "draft_ready"
    assert host.get_artifact("alpha", sid, ready["artifact_id"])["status"] == "staged"
    assert path.read_text(encoding="utf-8") == "渡船靠岸。"

    for prompt in ("确认写入正文", "直接应用这版", "好，确认这版。", "这版可以！"):
        with pytest.raises(AgentConflict, match="草稿卡"):
            bind_plot_request(host, "alpha", sid, chapter, prompt, {"plot_ref": ref}, None)
    for prompt in ("这版可以吗？", "这个版本可以，再改一下结尾", "不写入正文", "确认这个节点的动机"):
        context = {"plot_ref": ref}
        bind_plot_request(host, "alpha", sid, chapter, prompt, context, None)
        assert context["_plot_phase"] == "edit"
    with pytest.raises(AgentConflict, match="已变更"):
        bind_plot_request(host, "alpha", sid, chapter, "这版可以", {"plot_ref": dict(ref, revision=9)}, None)
    host.revise_artifact("alpha", sid, ready["artifact_id"], expected_artifact_version=1, patch={"status": "discarded"})
    context = {"plot_ref": ref}
    bind_plot_request(host, "alpha", sid, chapter, "这版可以", context, None)
    assert context["_plot_phase"] == "edit"


def test_refuses_inactive_branch_and_duplicate_node_refs(task):
    from backend.agent_plot_flow import bind_plot_request

    host, plots, row, script, path = task
    for ids in (["other"], ["n1", "n1"]):
        context = {"plot_ref": {"graph_id": row["id"], "revision": 1, "node_ids": ids}}
        with pytest.raises(ValueError):
            bind_plot_request(host, "alpha", row["session_id"], row["chapter_id"], "重推", context, None)


def test_resolved_turn_does_not_grant_unconfirmed_regeneration(task):
    host, plots, row, script, path = task

    async def run():
        await dispatch_plot(host, "alpha", approve(plots, row))
        await wait_terminal(host, row)
        await host.start(["alpha"])
        await host.shutdown()

    asyncio.run(run())
    assert len(script.calls) == 1
    assert len(host.list_artifacts("alpha", row["session_id"])["artifacts"]) == 1


@pytest.mark.parametrize(
    "phase,tool,access",
    [
        ("plan", "write_chapter", "mutate"),
        ("plan", "manage_chapter", "propose"),
        ("plan", "run_bash", "read"),
        ("plan", "delegate_staged_task", "read"),
        ("plan", "create_story_narrative_run", "propose"),
        ("plan", "finalize_chapter_draft", "propose"),
        ("edit", "write_file", "mutate"),
        ("draft", "search_agent_history", "read"),
        ("rewrite", "read_blueprint", "read"),
        ("draft", "get_story_narrative_run", "read"),
    ],
)
def test_gate_execution_not_just_tool_discovery(phase, tool, access):
    from types import SimpleNamespace

    context = SimpleNamespace(context_snapshot={"_plot_phase": phase})
    definition = SimpleNamespace(name=tool, access=access, bound_external=False)
    with pytest.raises(ToolRejected):
        check_plot_tool(context, definition, SimpleNamespace(action="create", content="正文"))
