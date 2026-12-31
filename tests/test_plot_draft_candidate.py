"""A confirmed plot can enter the existing review workflow without a second generation."""

import asyncio
import hashlib
from unittest.mock import patch

import pytest

from backend.agent_plot_flow import dispatch_plot
from backend.agent_plot_prose import plot_artifact_prose
from backend.agent_service import AgentService
from backend.agent_store import AgentConflict
from backend.story_documents import ChapterDocumentAdapter
from backend.story_narrative import NarrativeError, NarrativeStore
from backend.story_plot import PlotService
from backend.story_state import StoryStateStore
from backend.story_workflow_sources import WorkflowSourceStale, freeze_workflow_source
from core_script import core_script
from test_plot_dispatch import STREAM_ERROR, wait_terminal
from test_story_plot import content_of, graph_content
from test_story_workflow_sources import _adopt_chapter_blueprint


@pytest.fixture
def plotted(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.create_project(project_id="alpha", name="甲")
    docs = ChapterDocumentAdapter(tmp_path, store)
    chapter = docs.create(note_path="1.md", title="第一章", content="渡船靠岸。")["id"]
    _adopt_chapter_blueprint(store, chapter)
    plots = PlotService(store, tmp_path)
    script = core_script(output_text="她看到了船册。")
    host = AgentService(lambda _: store, lambda _: tmp_path, stream_fn_factory=lambda **_: script)
    sid = host.create_session("alpha", chapter_id=chapter)["id"]
    graph = plots.create(chapter_id=chapter, operation_id="make", session_id=sid, content=graph_content())
    accepted = plots.confirm(
        graph["id"], expected_revision=1, operation_id="yes", session_id=sid, route_id="r1", mode="continue"
    )

    async def run():
        await dispatch_plot(host, "alpha", accepted)
        await wait_terminal(host, graph)

    asyncio.run(run())
    draft = plots.get(graph["id"])
    assert draft["status"] == "draft_ready"
    return host, plots, draft, script, docs, NarrativeStore(store)


def test_candidate_reuses_verified_preview_and_cannot_be_applied_twice(plotted):
    host, plots, graph, script, docs, narrative = plotted
    args = ("alpha", graph["session_id"], graph["artifact_id"])
    with pytest.raises(AgentConflict):
        host.stage_artifact_draft(*args, artifact_version=2)
    other = host.create_session("alpha")["id"]
    with pytest.raises(KeyError):
        host.stage_artifact_draft("alpha", other, graph["artifact_id"], artifact_version=1)
    assert narrative.list_runs() == []
    candidate = host.stage_artifact_draft(*args, artifact_version=1)
    assert candidate["content"] == "渡船靠岸。\n\n她看到了船册。"
    assert candidate["freshness"]["state"] == "fresh"
    assert candidate["status"] == "staged"
    assert docs.get(graph["chapter_id"])["content"] == "渡船靠岸。"
    assert host.stage_artifact_draft(*args, artifact_version=1)["id"] == candidate["id"]
    assert len(script.calls) == len(narrative.list_runs()) == 1
    run = narrative.get_run(candidate["narrative_run_id"])
    assert run["kind"] == "artifact_draft" and run["status"] == "imported"
    assert run["job_id"] is None and run["result"]["output"] == candidate["content"]
    assert run["input"]["plot_artifact"]["artifact_id"] == graph["artifact_id"]
    assert run["input"]["plot_artifact"]["plot_confirmation_id"] == graph["confirmation_id"]
    assert run["input"]["plot_artifact"]["plot_route_id"] == graph["selected_route_id"]
    assert run["input"]["plot_artifact"]["plot_revision"] == graph["revision"]
    with pytest.raises(NarrativeError):
        narrative.stage_draft_candidate(run["id"], content="未经审阅的替换。")
    narrative.apply_draft(candidate["id"], adapter=docs, expected_candidate_hash=candidate["content_hash"])
    assert plots.get(graph["id"])["status"] == "applied"
    assert host.apply_artifact(*args, artifact_version=1, request_id="late")["status"] == "stale"
    assert docs.get(graph["chapter_id"])["content"] == candidate["content"]


def _legacy_prose(host, args, wrapped):
    # Simulate a first version staged by a release that kept the whole reply.
    digest = hashlib.sha256(wrapped.encode("utf-8")).hexdigest()
    with host._store("alpha")._connect() as db:
        db.execute(
            "UPDATE agent_v2_artifacts SET content_text = ?, content_sha256 = ?, content_chars = ?, title = ? "
            "WHERE project_id = ? AND session_id = ? AND artifact_id = ?",
            (wrapped, digest, len(wrapped), wrapped.splitlines()[0][:60], *args),
        )
    return digest


def test_legacy_plot_wrapper_uses_one_clean_plan_without_mutating_original(plotted):
    host, _, graph, _, docs, _ = plotted
    args = ("alpha", graph["session_id"], graph["artifact_id"])
    prose = "她接过船册。\n\n---\n\n船已靠岸。"
    wrapped = (
        "以下是第一章按第 2 版剧情起的正文草稿（从原稿结尾续写）。\n\n"
        f"---\n\n{prose}\n\n---\n\n**交付说明**\n\n- 未写入正文。"
    )
    digest = _legacy_prose(host, args, wrapped)
    with patch.object(host, "_plan_artifact_write", wraps=host._plan_artifact_write) as planner:
        preview = host.preview_artifact_apply(*args, artifact_version=1)
    assert planner.call_count == 1
    assert preview["placement"] == "append"
    assert preview["written_text"] == "渡船靠岸。\n\n" + prose
    original = host.get_artifact(*args)
    assert original["content"] == wrapped and original["content_sha256"] == digest
    candidate = host.stage_artifact_draft(*args, artifact_version=1)
    assert candidate["content"] == preview["written_text"]
    assert candidate["title"] == "她接过船册。"
    assert docs.get(graph["chapter_id"])["content"] == "渡船靠岸。"
    assert host.apply_artifact(*args, artifact_version=1, request_id="direct")["status"] == "applied"
    assert docs.get(graph["chapter_id"])["content"] == preview["written_text"]


def test_legacy_title_edit_keeps_clean_preview_and_full_chapter_evidence(plotted):
    host, _, graph, _, _, _ = plotted
    args = ("alpha", graph["session_id"], graph["artifact_id"])
    prose = "# 第一章 渡口\n\n她接过船册。"
    wrapped = f"以下是正文草稿（整章重起）。\n\n---\n\n{prose}\n\n---\n\n**交付说明**\n\n- 未写入。"
    _legacy_prose(host, args, wrapped)
    revised = host.revise_artifact(*args, expected_artifact_version=1, patch={"title": "新标题"})
    assert revised["source_manifest"]["plot_full_chapter"] is True
    assert revised["content"] == wrapped
    assert plot_artifact_prose(revised) == (prose, True)
    assert host.stage_artifact_draft(*args, artifact_version=2)["title"] == "新标题"
    edited = host.revise_artifact(*args, expected_artifact_version=2, patch={"content": prose + "新的结尾。"})
    assert plot_artifact_prose(edited) == (prose + "新的结尾。", True)


def test_legacy_restart_uses_the_reviewed_chapter_instead_of_appending_or_saving_notes(plotted):
    host, _, graph, _, docs, _ = plotted
    args = ("alpha", graph["session_id"], graph["artifact_id"])
    prose = "# 第一章 渡口\n\n她接过船册。"
    wrapped = (
        "以下是第一章按第 2 版剧情起的正文草稿（整章重起、不写入、不暂存；未在原结尾后续写）。\n\n"
        f"---\n\n{prose}\n\n---\n\n**交付说明**\n\n- 未写入。"
    )
    _legacy_prose(host, args, wrapped)
    preview = host.preview_artifact_apply(*args, artifact_version=1)
    assert preview["placement"] == "replace"
    assert preview["review_content"] == preview["written_text"] == prose
    assert host.apply_artifact(*args, artifact_version=1, request_id="unreviewed")["status"] == "bad_placement"
    assert docs.get(graph["chapter_id"])["content"] == "渡船靠岸。"
    result = host.apply_artifact(
        *args,
        artifact_version=1,
        request_id="reviewed",
        target_version=preview["target_version"],
        replacement_hash=preview["replacement_hash"],
    )
    assert result["status"] == "applied"
    assert docs.get(graph["chapter_id"])["content"] == prose
    assert host.get_artifact(*args)["content"] == wrapped


def test_legacy_cleanup_never_trims_an_author_revision(plotted):
    host, _, graph, _, _, _ = plotted
    args = ("alpha", graph["session_id"], graph["artifact_id"])
    text = "以下是正文草稿。\n\n---\n\n她指着那页纸。\n\n---\n\n**交付说明**\n\n- 还给船夫。"
    host.revise_artifact(*args, expected_artifact_version=1, patch={"content": text})
    assert host.preview_artifact_apply(*args, artifact_version=2)["written_text"] == "渡船靠岸。\n\n" + text


def test_editing_legacy_prose_keeps_the_scope_and_refreshes_the_generated_title(plotted):
    host, _, graph, _, _, _ = plotted
    args = ("alpha", graph["session_id"], graph["artifact_id"])
    prose = "# 第一章 渡口\n\n她接过船册。"
    wrapped = f"以下是正文草稿（整章重起）。\n\n---\n\n{prose}\n\n---\n\n**交付说明**\n\n- 未写入。"
    _legacy_prose(host, args, wrapped)
    edited = host.revise_artifact(*args, expected_artifact_version=1, patch={"content": prose + "新的结尾。"})
    assert plot_artifact_prose(edited) == (prose + "新的结尾。", True)
    assert edited["title"] == "第一章 渡口"


@pytest.mark.parametrize("body", ["", STREAM_ERROR])
def test_legacy_wrapper_cannot_turn_missing_prose_into_an_applicable_draft(plotted, body):
    host, _, graph, _, docs, _ = plotted
    args = ("alpha", graph["session_id"], graph["artifact_id"])
    wrapped = f"以下是正文草稿。\n\n---\n\n{body}\n\n---\n\n**交付说明**\n\n- 未写入。"
    _legacy_prose(host, args, wrapped)
    assert host.preview_artifact_apply(*args, artifact_version=1)["status"] == "incomplete"
    assert host.apply_artifact(*args, artifact_version=1, request_id="invalid")["status"] == "incomplete"
    assert docs.get(graph["chapter_id"])["content"] == "渡船靠岸。"


def test_revising_source_requires_a_new_candidate_and_review(plotted):
    host, _, graph, _, _, narrative = plotted
    args = ("alpha", graph["session_id"], graph["artifact_id"])
    candidate = host.stage_artifact_draft(*args, artifact_version=1)
    ref = {
        "kind": "candidate_review",
        "chapter_id": graph["chapter_id"],
        "candidate_id": candidate["id"],
        "candidate_hash": candidate["content_hash"],
        "base_revision_id": candidate["base_revision_id"],
    }
    assert freeze_workflow_source(narrative.store, narrative.notes_root, ref)["source_body"] == candidate["content"]
    host.revise_artifact(*args, expected_artifact_version=1, patch={"content": "她把船册递给船夫。"})
    with pytest.raises(WorkflowSourceStale):
        freeze_workflow_source(narrative.store, narrative.notes_root, ref)
    revised = host.stage_artifact_draft(*args, artifact_version=2)
    assert revised["id"] != candidate["id"]
    assert revised["content"] == "渡船靠岸。\n\n她把船册递给船夫。"


def test_discarding_original_cannot_reopen_plot_over_successor_review(plotted):
    host, plots, graph, _, docs, narrative = plotted
    args = ("alpha", graph["session_id"], graph["artifact_id"])
    candidate = host.stage_artifact_draft(*args, artifact_version=1)
    host.revise_artifact(*args, expected_artifact_version=1, patch={"status": "discarded"})
    assert plots.get(graph["id"])["status"] != "review"
    assert narrative.get_candidate(candidate["id"])["status"] == "staged"
    narrative.reject_candidate(candidate["id"])
    assert plots.get(graph["id"])["status"] == "review"
    assert docs.get(graph["chapter_id"])["content"] == "渡船靠岸。"


def test_changed_plot_revokes_candidate_and_prevents_late_import(plotted):
    host, plots, graph, _, docs, narrative = plotted
    args = ("alpha", graph["session_id"], graph["artifact_id"])
    candidate = host.stage_artifact_draft(*args, artifact_version=1)
    changed = content_of(graph)
    changed["nodes"][0]["title"] = "临时改道"
    plots.save(graph["id"], operation_id="change", expected_revision=1, content=changed)
    assert narrative.get_candidate(candidate["id"])["freshness"]["state"] == "stale"
    with pytest.raises(NarrativeError):
        narrative.apply_draft(candidate["id"], adapter=docs)
    with pytest.raises(WorkflowSourceStale):
        freeze_workflow_source(
            narrative.store,
            narrative.notes_root,
            {
                "kind": "candidate_review",
                "chapter_id": graph["chapter_id"],
                "candidate_id": candidate["id"],
                "candidate_hash": candidate["content_hash"],
                "base_revision_id": candidate["base_revision_id"],
            },
        )
    with pytest.raises(AgentConflict):
        host.stage_artifact_draft(*args, artifact_version=1)
    assert docs.get(graph["chapter_id"])["content"] == "渡船靠岸。"


def test_direct_application_invalidates_unapplied_candidate(plotted):
    host, plots, graph, _, docs, narrative = plotted
    args = ("alpha", graph["session_id"], graph["artifact_id"])
    candidate = host.stage_artifact_draft(*args, artifact_version=1)
    assert host.apply_artifact(*args, artifact_version=1, request_id="direct")["status"] == "applied"
    with pytest.raises(NarrativeError):
        narrative.apply_draft(candidate["id"], adapter=docs)
    assert docs.get(graph["chapter_id"])["content"] == candidate["content"]


def test_revision_after_review_preserves_the_original_author_approval(plotted, monkeypatch):
    import test_candidate_review_revision as review

    host, _, graph, _, docs, narrative = plotted
    args = ("alpha", graph["session_id"], graph["artifact_id"])
    candidate = host.stage_artifact_draft(*args, artifact_version=1)
    working = narrative.update_candidate_content(
        candidate["id"],
        content=review.CANDIDATE_TEXT,
        expected_content_hash=candidate["content_hash"],
        expected_revision_id=candidate["base_revision_id"],
    )
    assert host.stage_artifact_draft(*args, artifact_version=1)["content"] == working["content"]
    chapter = docs.get(graph["chapter_id"])
    # Reuse the existing report fixture with the id of the real imported candidate.
    ref = review._candidate_ref(chapter, candidate["id"])
    monkeypatch.setattr(review, "_candidate_ref", lambda *_: ref)
    report_id, report = review._review_run_with_candidate_source(narrative.store, chapter, narrative.notes_root)
    revision = review._confirm(narrative.store, report_id, report)
    inputs = narrative.get_run(revision["id"], sync_job=False)["input"]
    assert inputs["plot_artifact"]["plot_confirmation_id"] == graph["confirmation_id"]
