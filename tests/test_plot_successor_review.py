"""The existing plot review may compare a saved opening, never a draft or another route."""

import asyncio
from dataclasses import replace
import json

import pytest

from backend import agent_plot_audit as audit, story_documents
from backend.story_backup import create_story_backup, restore_story_backup
from backend.story_plot import PlotService
from backend.story_plot_audit_rules import review_prompt
from backend.story_plot_batch import PlotBatchService
from backend.story_state import StoryStateStore
from test_agent_plot_audit import high, setup
from test_story_plot import graph_content


def following(plots, body="天亮时她回到了渡口。", number=2, **continuity):
    name = f"{number}.md"
    (plots.documents.notes_root / name).write_text(body, encoding="utf-8")
    return plots.store.create_chapter(
        note_path=name, title=f"第{number}章", contract={"blueprint": {"continuity": continuity}}
    )["id"]


def run(host, plots, graph, monkeypatch, callback=None):
    calls = []

    async def child(*args):
        calls.append((args[-2], json.loads(args[-1].splitlines()[-1])["evidence"]))
        return callback() if callback else {"status": "completed", "text": '{"issues":[]}'}

    monkeypatch.setattr(audit, "_run_reviewer", child)
    asyncio.run(audit.run_audit(host, "alpha", graph["audit_id"]))
    return dict(calls), plots.audits.report(graph["id"])


def test_review_uses_saved_opening_once_and_rechecks_after_reopen_and_restore(tmp_path, monkeypatch):
    host, plots, graph = setup(tmp_path, "auto", complex_route=True)
    cid = following(plots, "潮落了。" + "雨" * 1000 + "下章私密结尾")
    data = graph_content()
    data["nodes"][0]["title"] = "另一版本尚未采用"
    plots.create(chapter_id=cid, session_id=graph["session_id"], operation_id="new", content=data)
    calls, report = run(host, plots, graph, monkeypatch)
    assert report["status"] == "completed" and report["total"] == 2
    assert calls["logic"]["successor_opening"].startswith("潮落了。")
    assert "successor_opening" not in calls["continuity"]
    assert "下章私密结尾" not in str(calls) and "另一版本尚未采用" not in str(calls)
    saved = plots.audits.get(graph["audit_id"])
    assert saved["scope"] == ["n1", "n2", "n3"]
    assert "潮落了" not in str(saved) and "潮落了" not in str(report)
    summary = plots.list_graphs(graph["chapter_id"])[0]
    assert summary["audit_status"] == "completed" and "source" not in summary
    archive = create_story_backup(plots.store, tmp_path, tmp_path / "alpha.zip")
    target = tmp_path / "restore"
    restore_story_backup(archive, target, project_id="alpha")
    restored = PlotService(StoryStateStore(target, project_id="alpha"), target)
    assert restored.audits.report(graph["id"])["status"] == "completed"
    (target / "2.md").write_text("换了一个开头。", encoding="utf-8")
    assert restored.audits.report(graph["id"])["status"] == "stale"
    original = restored.get(graph["id"])
    assert original["status"] == graph["status"] and original["source"] == graph["source"]
    session = restored.list_session(graph["session_id"])
    assert next(item for item in session if item["id"] == graph["id"])["audit_status"] == "stale"


def test_unreadable_downstream_plan_cannot_break_the_current_graph(tmp_path, monkeypatch):
    host, plots, graph = setup(tmp_path)
    cid = following(plots)
    _, report = run(host, plots, graph, monkeypatch)
    assert report["status"] == "completed"
    other = plots.create(chapter_id=cid, session_id="other", operation_id="invalid", content=graph_content())
    with plots.store._connect() as db:
        db.execute(
            "UPDATE story_plot_revisions SET content_json='{}' WHERE graph_id=? AND project_id=?",
            (other["id"], plots.pid),
        )
    assert plots.get(graph["id"])["status"] == "review"
    assert plots.audits.report(graph["id"])["status"] == "stale"


@pytest.mark.parametrize("body", ["", "# 第2章"])
def test_empty_file_does_not_bind_the_next_chapter(tmp_path, monkeypatch, body):
    host, plots, graph = setup(tmp_path)
    following(plots, body)
    calls, report = run(host, plots, graph, monkeypatch)
    assert report["status"] == "completed" and "successor_opening" not in calls["logic"]
    assert "successor" not in plots.audits.get(graph["audit_id"])


def test_late_successor_change_blocks_dispatch_and_findings_without_invalidating_graph(tmp_path, monkeypatch):
    host, plots, graph = setup(tmp_path)
    following(plots)
    allowed = []

    def late():
        (tmp_path / "2.md").write_text("外部改稿。", encoding="utf-8")
        allowed.append(audit.reviewer_allowed(host, "alpha", graph["audit_id"]))
        return high(1)

    _, result = run(host, plots, graph, monkeypatch, late)
    assert allowed == [False]
    assert result["status"] == "stale" and not result["issues"]
    assert plots.get(graph["id"])["revision"] == graph["revision"]


def test_new_session_exclusion_stops_retry_before_reopening_the_manuscript(tmp_path, monkeypatch):
    host, plots, graph = setup(tmp_path)
    cid = following(plots)
    store = host._store("alpha")
    session = store.get_session(graph["session_id"])
    read = story_documents.get_note_content

    def guarded(root, path):
        if path == "2.md":
            pytest.fail("reopened after the author excluded the next chapter")
        return read(root, path)

    def revoke():
        session["context"]["excluded_source_ids"] = ["chapter:" + cid]
        monkeypatch.setattr(store, "get_session", lambda _: session)
        monkeypatch.setattr(story_documents, "get_note_content", guarded)
        assert not audit.reviewer_allowed(host, "alpha", graph["audit_id"])
        return high(1)

    calls, report = run(host, plots, graph, monkeypatch, revoke)
    assert "successor_opening" in calls["logic"]
    assert report["status"] == "stale" and not report["issues"]


def test_full_review_leaves_final_scene_patch_for_author_only(tmp_path, monkeypatch):
    host, plots, graph = setup(tmp_path)
    following(plots)
    issues = json.loads(high(1)["text"])["issues"]
    final = {**issues[0], "node_id": "n3", "patch": {"action": "另补一次上船"}}

    def changes():
        return {"status": "completed", "text": json.dumps({"issues": [*issues, final]})}

    _, report = run(host, plots, graph, monkeypatch, changes)
    current = plots.get(graph["id"])
    assert current["nodes"][1]["action"] == issues[0]["patch"]["action"]
    assert "action" not in current["nodes"][2]
    assert report["issues"][-1]["patch"] == final["patch"]
    assert report["round"] == 1


@pytest.mark.parametrize("case", ["chapter", "note", "restricted", "no_read", "jump", "other", "scene_jump", "batch"])
def test_out_of_scope_successor_is_not_opened(tmp_path, monkeypatch, case):
    host, plots, graph = setup(tmp_path)
    continuity = {}
    if case == "jump":
        continuity["transition_mode"] = "flashback"
    if case == "other":
        continuity["inherits_from"] = {"chapter_id": following(plots, number=3)}
    cid = following(plots, **continuity)
    if case == "scene_jump":
        content = graph_content()
        content["nodes"][0]["intentional_jump"] = True
        plots.create(chapter_id=cid, session_id=graph["session_id"], operation_id="new", content=content)
    if case == "batch":
        third = following(plots, number=3)
        PlotBatchService(plots).create(
            session_id=graph["session_id"], operation_id="skip", chapter_ids=[graph["chapter_id"], third]
        )
        graph = plots.create(
            chapter_id=graph["chapter_id"], session_id=graph["session_id"], operation_id="batch",
            content=graph_content(), origin_turn_id=graph["origin_turn_id"],
        )
    original = audit._context

    def context(*args):
        ctx = original(*args)
        if case == "no_read":
            return replace(ctx, available_tool_names=ctx.available_tool_names - {"read_chapter"})
        if case == "restricted":
            return replace(ctx, context_snapshot={**ctx.context_snapshot, "scope": "pov"})
        excluded = {"chapter": "chapter:" + cid, "note": "note:2.md#heading"}.get(case)
        return replace(ctx, context_snapshot={**ctx.context_snapshot, "excluded_source_ids": [excluded]})

    monkeypatch.setattr(audit, "_context", context)
    read = story_documents.get_note_content

    def guarded(root, path):
        if path in ("2.md", "3.md"):
            pytest.fail("opened an unauthorized or unrelated manuscript")
        return read(root, path)

    monkeypatch.setattr(story_documents, "get_note_content", guarded)
    calls, report = run(host, plots, graph, monkeypatch)
    if case == "restricted":
        assert report["status"] == "unavailable" and not calls
    else:
        assert report["status"] == "completed" and "successor_opening" not in calls["logic"]


def test_successor_prompt_requires_last_selected_scene_and_preserves_both_boundaries():
    graph = {**graph_content(), "revision": 1}
    graph["routes"][0]["node_ids"] = ["n3", "n1", "n2"]
    evidence = {
        "predecessor_handoff": {"source_kind": "document", "excerpt": "雨" * 1200 + "上章末尾"},
        "blueprint": "蓝图" * 4000,
        "successor_opening": "下章开头" + "潮" * 1000,
    }
    for scope in (["n3"], ["n1"], ["n2"], ["n3", "n1", "n2"]):
        prompt = review_prompt(graph, scope, "logic", ["logic"], evidence)
        assert ("上章末尾" in prompt) == ("n3" in scope)
        assert ("下章开头" in prompt.splitlines()[-1]) == ("n2" in scope)
        assert len(prompt) <= 16000
        if "n2" in scope:
            assert "末场" in prompt and "下章" in prompt.splitlines()[0]
