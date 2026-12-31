"""Batch review has no authority to start the next chapter by itself."""

import pytest
from backend.story_plot import PlotService, PlotError
from backend.story_plot_batch import PlotBatchService
from backend.story_state import StoryStateStore
from test_story_plot import blueprint, graph_content, content_of, confirm


@pytest.fixture()
def batch_env(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.create_project(project_id="alpha", name="Alpha")
    chapters = []
    for n in ("1", "2", "3"):
        (tmp_path / f"{n}.md").write_text(n, encoding="utf-8")
        chapter = store.create_chapter(note_path=f"{n}.md", title=f"第{n}章")
        chapters.append(chapter["id"])
        blueprint(store, chapter["id"])
    plots = PlotService(store, tmp_path)
    return plots, PlotBatchService(plots), chapters


def graph(plots, chapter):
    return plots.create(chapter_id=chapter, session_id="s", operation_id="create" + chapter, content=graph_content())


@pytest.mark.parametrize("pause_last", [False, True])
def test_finished_queue_releases_same_session_graph_creation_confirmation_and_upstream(batch_env, pause_last):
    plots, batches, chapters = batch_env
    b = batches.create(session_id="s", operation_id="batch", chapter_ids=chapters)
    originals = []
    for chapter in chapters:
        current = graph(plots, chapter)
        originals.append(current["id"])
        token = confirm(plots, current, operation_id="confirm" + chapter)["confirmation_id"]
        plots.transition(current["id"], token, "draft_ready", artifact_id="draft" + chapter)
        if pause_last and chapter == chapters[-1]:
            batches.command(b["id"], "pause", operation_id="pause", expected_revision=batches.get(b["id"])["revision"])
        plots.transition(current["id"], token, "applied")
    assert batches.get(b["id"])["status"] == "completed"
    assert batches.upstream("s", chapters[-1]) is None
    fresh = plots.create(chapter_id=chapters[0], session_id="s", operation_id="redo", content=graph_content())
    assert "batch_id" not in fresh["source"]
    assert confirm(plots, fresh, operation_id="confirm-redo")["status"] == "confirmed_pending"
    new = batches.create(session_id="s", operation_id="again", chapter_ids=chapters[1:])
    assert new["id"] != b["id"]
    assert [item["graph_id"] for item in batches.get(b["id"])["items"]] == originals
    assert {row["status"] for row in batches.list_session("s")} == {"active", "completed"}


def test_full_queue_of_staged_drafts_is_reviewable_and_remains_dependent(batch_env, monkeypatch):
    plots, batches, chapters = batch_env
    b = batches.create(session_id="s", operation_id="drafts", chapter_ids=chapters[:2], mode="continuous")
    drafts = {
        cid: {"kind": "unapplied_draft", "version": 1, "chapter_id": cid, "artifact_id": cid, "content": "起航"}
        for cid in chapters[:2]
    }
    monkeypatch.setattr(PlotBatchService, "_candidate", lambda self, g: drafts[g["chapter_id"]])
    for chapter in chapters[:2]:
        current = graph(plots, chapter)
        token = confirm(plots, current, operation_id="confirm" + chapter)["confirmation_id"]
        plots.transition(current["id"], token, "draft_ready", artifact_id=chapter)
    waiting = batches.get(b["id"])
    assert waiting["status"] == "active" and waiting["current_chapter_id"] == chapters[0]
    with pytest.raises(PlotError):
        batches.create(session_id="s", operation_id="again", chapter_ids=chapters)
    drafts[chapters[0]].update(version=2, content="停泊")
    assert plots.get(current["id"])["status"] == "stale"
    assert batches.get(b["id"])["current_chapter_id"] == chapters[1]


def test_step_batch_requires_independent_author_confirmations_and_application(batch_env):
    plots, batches, chapters = batch_env
    b = batches.create(session_id="s", operation_id="batch", chapter_ids=chapters, mode="step")
    assert batches.create(session_id="s", operation_id="batch", chapter_ids=chapters, mode="step") == b
    with pytest.raises(PlotError):
        batches.create(session_id="s", operation_id="batch", chapter_ids=chapters[1:], mode="step")
    assert b["current_chapter_id"] == chapters[0] and not batches.list_session("other")
    first = graph(plots, chapters[0])
    second = graph(plots, chapters[1])
    with pytest.raises(PlotError):
        confirm(plots, second, operation_id="out-of-order")
    cid = confirm(plots, first)["confirmation_id"]
    plots.transition(first["id"], cid, "draft_ready", artifact_id="draft")
    assert batches.get(b["id"])["current_chapter_id"] == chapters[0]
    with pytest.raises(PlotError):
        confirm(plots, second, operation_id="too-soon")
    plots.transition(first["id"], cid, "applied")
    current = batches.get(b["id"])
    assert current["current_chapter_id"] == chapters[1]
    assert not plots.pending_dispatches()
    paused = batches.command(b["id"], "pause", operation_id="pause", expected_revision=current["revision"])
    assert paused["status"] == "paused"
    resumed_service = PlotBatchService(PlotService(plots.store))
    assert resumed_service.list_session("s")[0]["status"] == "paused"
    with pytest.raises(PlotError):
        confirm(plots, second, operation_id="paused")
    resumed = resumed_service.command(b["id"], "resume", operation_id="resume", expected_revision=paused["revision"])
    assert resumed["current_chapter_id"] == chapters[1]
    second = plots.save(second["id"], content=content_of(second), expected_revision=1, operation_id="sync", rebind=True)
    assert confirm(plots, second, operation_id="c2")["status"] == "confirmed_pending"
    assert batches.get(b["id"])["items"][2]["status"] == "waiting"


def test_continuous_batch_requires_versioned_candidate_and_detects_changed_draft(batch_env, monkeypatch):
    plots, batches, chapters = batch_env
    b = batches.create(session_id="s", operation_id="batch", chapter_ids=chapters, mode="continuous")
    first = graph(plots, chapters[0])
    cid = confirm(plots, first)["confirmation_id"]
    plots.transition(first["id"], cid, "draft_ready", artifact_id="draft")
    assert batches.get(b["id"])["current_chapter_id"] == chapters[0]
    draft = {
        "artifact_id": "draft",
        "version": 1,
        "content": "船已出港",
        "chapter_id": chapters[0],
        "kind": "unapplied_draft",
    }
    monkeypatch.setattr(PlotBatchService, "_candidate", lambda self, g: dict(draft))
    assert batches.get(b["id"])["current_chapter_id"] == chapters[1]
    g = graph(plots, chapters[1])
    assert plots.batch_handoff(g["id"]) == draft
    assert "船已出港" not in str(g["source"])
    cid = confirm(plots, g, operation_id="c2")["confirmation_id"]
    draft.update(version=2, content="船停在岸边")
    assert batches.get(b["id"])["items"][1]["status"] == "stale"
    assert plots.get(g["id"])["status"] == "stale"
    with pytest.raises(PlotError):
        plots.check_confirmation(g["id"], cid, "s")
    assert not plots.pending_dispatches()
    rebound = plots.save(g["id"], content=content_of(g), operation_id="rebind", expected_revision=1, rebind=True)
    assert plots.batch_handoff(rebound["id"])["version"] == 2
    assert rebound["status"] == "review"


def test_invalid_or_duplicate_batch_is_not_scheduled(batch_env):
    plots, batches, chapters = batch_env
    for group in (chapters + [chapters[0]], chapters + ["foreign"], [], [chapters[0]]):
        with pytest.raises(PlotError):
            batches.create(session_id="s", operation_id="bad", chapter_ids=group, mode="step")
    b = batches.create(session_id="s", operation_id="batch", chapter_ids=chapters, mode="step")
    with pytest.raises(PlotError):
        batches.create(session_id="s", operation_id="dupe", chapter_ids=chapters, mode="continuous")
    canceled = batches.command(b["id"], "cancel", operation_id="stop", expected_revision=b["revision"])
    assert canceled["status"] == "canceled"
    with pytest.raises(PlotError):
        batches.command(b["id"], "resume", operation_id="resume", expected_revision=canceled["revision"])


def test_real_artifact_version_handoff_and_batch_restore_pause(batch_env, tmp_path):
    from backend.agent_store import AgentStore
    from backend.story_backup import create_story_backup, restore_story_backup

    plots, batches, chapters = batch_env
    agent = AgentStore(plots.store)
    sid = agent.create_session()["id"]
    b = batches.create(session_id=sid, operation_id="batch", chapter_ids=chapters[:2], mode="continuous")
    first = plots.create(chapter_id=chapters[0], session_id=sid, operation_id="g", content=graph_content())
    cid = confirm(plots, first, session_id=sid)["confirmation_id"]
    turn = agent.create_turn(sid, request_id="draft", prompt="按确认版写正文")
    attempt = agent.claim_attempt(turn["current_attempt_id"], worker_id="test")
    completed = agent.finalize_success(
        attempt_id=attempt["id"],
        worker_id="test",
        lease_token=attempt["lease_token"],
        assistant_text="船已出港",
        result_history=[],
        artifact={
            "kind": "draft",
            "target_chapter_id": chapters[0],
            "source_manifest": {"plot_confirmation_id": cid, "plot_graph_id": first["id"], "plot_revision": 1},
        },
    )
    aid = completed["artifact"]["artifact_id"]
    plots.transition(first["id"], cid, "draft_ready", artifact_id=aid, turn_id=turn["id"])
    assert batches.get(b["id"])["current_chapter_id"] == chapters[1]
    second = plots.create(chapter_id=chapters[1], session_id=sid, operation_id="next", content=graph_content())
    assert plots.batch_handoff(second["id"])["content"] == "船已出港"
    agent.revise_artifact(aid, expected_artifact_version=1, patch={"content": "船没有出港"})
    assert plots.get(second["id"])["status"] == "stale"
    with pytest.raises(PlotError):
        plots.batch_handoff(second["id"])
    archive = create_story_backup(plots.store, tmp_path, tmp_path / "backup.zip")
    target = tmp_path / "restored"
    restore_story_backup(archive, target, project_id="alpha")
    copy = PlotService(StoryStateStore(target, project_id="alpha"))
    assert PlotBatchService(copy).get(b["id"])["status"] == "paused"
    assert not copy.pending_dispatches()


def test_batch_http_session_and_revision_fences(tmp_path, monkeypatch):
    from backend.agent_store import AgentStore
    from test_story_blueprint_api import client as isolated_client, _project, _chapter

    gen = isolated_client.__wrapped__(monkeypatch, tmp_path)
    client = next(gen)
    try:
        _project(client)
        _project(client, "beta")
        store, c1 = _chapter(tmp_path)
        c2 = store.create_chapter(note_path="2.md", title="第二章")
        sid = AgentStore(store).create_session()["id"]
        path = "/api/story/plot-batches"
        body = {"session_id": sid, "chapter_ids": [c1["id"], c2["id"]], "operation_id": "create", "mode": "step"}
        assert client.post(path + "?project_id=beta", json=body).status_code == 409
        result = client.post(path + "?project_id=alpha", json=body)
        assert result.status_code == 200, result.text
        bid = result.json()["id"]
        assert client.get(path + f"/{bid}?project_id=beta").status_code == 404
        assert client.get(path + f"?project_id=alpha&session_id={sid}").json()["items"][0]["id"] == bid
        cmd = path + f"/{bid}/pause?project_id=alpha"
        assert client.post(cmd, json={"expected_revision": 0, "operation_id": "pause"}).status_code == 409
        assert client.post(cmd, json={"expected_revision": 1, "operation_id": "pause"}).json()["status"] == "paused"
    finally:
        gen.close()
