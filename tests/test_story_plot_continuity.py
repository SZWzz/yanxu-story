"""A chapter seam is a projection of the actual upstream revision, never a new scene."""

import json

import pytest

from backend import story_seam_review
from backend.story_continuity_service import ChapterSettlementService
from backend.story_plot import PlotError, PlotService
from backend.story_plot_batch import PlotBatchService
from backend.story_review import ReviewService
from backend.story_state import StoryStateStore
from test_story_plot import blueprint, confirm, content_of, graph_content


@pytest.fixture()
def story(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.create_project(project_id="alpha", name="Alpha")
    chapters = {}
    for n in (10, 2, 1):
        (tmp_path / f"{n}.md").write_text("雨夜，林舟登船。" if n == 1 else "", encoding="utf-8")
        cid = store.create_chapter(note_path=f"{n}.md", title=f"第{n}章")["id"]
        chapters[n] = cid
        blueprint(store, cid)
    return PlotService(store, tmp_path), chapters


def create(plots, cid, *, sid="s", op="create", **start):
    data = graph_content()
    data["nodes"][0].update(start)
    return plots.create(chapter_id=cid, session_id=sid, operation_id=op + cid, content=data)


def settle(plots, cid):
    return ChapterSettlementService(plots.store, plots.documents.notes_root).save_author_settlement(
        cid,
        {
            "actual_exit_state": {
                "location": "渡船",
                "time_anchor": "夜间",
                "open_threads": ["谁留下船票"],
                "hook": "有人在敲窗",
                "pov_knowledge": ["妹妹在船上"],
            },
            "deviations": ["没有留在码头"],
            "resolved_threads": ["船已找到"],
            "new_facts": ["票上有暗号"],
        },
    )


def test_live_handoff_drops_outdated_settlement_after_external_edit(story, tmp_path):
    from backend.story_plot_continuity import resolve_plot_handoff

    plots, chapters = story
    assert not resolve_plot_handoff(plots, chapters[1], "s")
    receipt = settle(plots, chapters[1])
    before = resolve_plot_handoff(plots, chapters[2], "s")
    assert before["source_kind"] == "settlement" and before["source_revision"] == receipt["id"]
    assert before["exit_state"]["location"] == "渡船" and before["new_facts"] == ["票上有暗号"]
    graph = create(plots, chapters[2])
    assert resolve_plot_handoff(plots, chapters[2], "s", graph=graph) == before
    (tmp_path / "1.md").write_text("潮水" * 1000 + "船已沉没。", encoding="utf-8")
    current = resolve_plot_handoff(plots, chapters[2], "s")
    assert current["source_kind"] == "document" and current["excerpt"].endswith("船已沉没。")
    assert len(current["excerpt"]) == 1200 and current["exit_state"] == {}
    assert current["new_facts"] == [] and "有人在敲窗" not in str(current)
    assert plots.get(graph["id"])["status"] == "stale"


def test_opening_applied_graph_checks_both_live_boundaries_without_writes_or_provider(story, tmp_path, monkeypatch):
    plots, chapters = story
    ending = "他把灯笼放在靠窗的那张桌上，伸手推开窗户。"
    last = "识海里那半盏灯还亮着，不催他，也不灭。"
    opening = "识海里那半盏灯亮着，不催，也不灭。"
    for number, text in ((1, "船靠了岸。" + ending), (2, ending + "天色渐暗。" + last), (10, opening + "有风。")):
        (tmp_path / f"{number}.md").write_text(f"# 第{number}章\n\n" + text, encoding="utf-8")
    graph = create(plots, chapters[2])
    cid = confirm(plots, graph)["confirmation_id"]
    plots.transition(graph["id"], cid, "draft_ready", artifact_id="draft")
    plots.transition(graph["id"], cid, "applied")
    monkeypatch.setattr(story_seam_review, "call_configured_model_text", lambda **kw: pytest.fail("unexpected AI check"))
    baseline = plots.get(graph["id"])
    result = plots.continuity(graph["id"])
    for side, pair in (("previous", (ending, ending)), ("next", (last, opening))):
        edge = result[side]
        assert edge["auto_check"] == {
            "before": "document", "after": "document", "checked": ["repetition"], "flagged": ["repetition"],
        }
        assert {"label": "相似句", "before": pair[0], "after": pair[1]} in edge["rows"]
        assert edge["seam_review"]["status"] == "unchecked" and edge["state"] != "aligned"
    (tmp_path / "10.md").write_text("# 第10章\n\n船上只剩一盏快要被风吹熄的旧油灯。", encoding="utf-8")
    again = plots.continuity(graph["id"])
    assert again["next"]["auto_check"]["flagged"] == []
    assert again["previous"] == result["previous"]
    assert plots.get(graph["id"]) == baseline
    # A historical graph still warns about its old source. Its local comparison
    # should nevertheless reflect the new prose on disk.
    (tmp_path / "1.md").write_text("天色暗下来的时候，她还在等末班船。", encoding="utf-8")
    changed = plots.continuity(graph["id"])["previous"]
    assert changed["state"] == "stale" and changed["auto_check"]["flagged"] == []
    with plots.store._connect() as db:
        assert db.execute("SELECT count(*) FROM story_audits").fetchone()[0] == 0


def test_automatic_check_reads_existing_prose_when_scenes_only_have_titles(story, tmp_path):
    plots, chapters = story
    repeated = "船舱里最后一盏油灯还亮着，照着门边的旧木箱。"
    for number in (1, 2, 10):
        (tmp_path / f"{number}.md").write_text(repeated, encoding="utf-8")
    settle(plots, chapters[1])
    current = create(plots, chapters[2])
    create(plots, chapters[10])
    edges = plots.continuity(current["id"])
    for side in ("previous", "next"):
        assert edges[side]["auto_check"] == {
            "before": "document", "after": "document", "checked": ["repetition"], "flagged": ["repetition"],
        }
    assert edges["next"]["source"] == "document"


def test_automatic_check_tracks_selected_first_and_last_scene_even_before_prose(story, tmp_path):
    plots, chapters = story
    settle(plots, chapters[1])
    current = create(plots, chapters[2], time_anchor="夜间", location="渡船")
    following = create(plots, chapters[10], time_anchor="清晨", location="码头")
    data = content_of(current)
    data["nodes"][2].update(time_anchor="夜间", location="码头", outcome="她把船票撕成了大小一样的四片。")
    data["nodes"].append({"id": "n4", "title": "另一处", "time_anchor": "清晨", "location": "码头"})
    data["routes"].append({"id": "r2", "title": "次线", "node_ids": ["n1", "n2", "n4"]})
    saved = plots.save(current["id"], content=data, expected_revision=1, operation_id="exit")
    result = plots.continuity(saved["id"])
    assert result["previous"]["auto_check"] == {
        "before": "settlement", "after": "plot", "checked": ["time", "location"], "flagged": [],
    }
    outgoing = result["next"]["auto_check"]
    assert outgoing == {"before": "plot", "after": "plot", "checked": ["time", "location"], "flagged": ["time"]}
    assert {"label": "时间", "before": "夜间", "after": "清晨"} in result["next"]["rows"]
    assert plots.continuity(following["id"])["previous"]["auto_check"] == outgoing
    data["selected_route_id"] = "r2"
    plots.save(current["id"], content=data, expected_revision=2, operation_id="switch")
    switched = plots.continuity(current["id"])["next"]
    assert switched["auto_check"]["flagged"] == []
    assert "撕成了" not in str(switched)


def test_automatic_check_uses_adopted_next_entry_only_until_real_prose_exists(story, tmp_path):
    from test_story_blueprint_continuity import _adopt_chapter_blueprint

    plots, chapters = story
    current = create(plots, chapters[2])
    data = content_of(current)
    ending = "她把船票撕成了大小一样的四片。"
    data["nodes"][-1].update(location="码头", outcome=ending)
    plots.save(current["id"], content=data, expected_revision=1, operation_id="last")
    _adopt_chapter_blueprint(
        plots.store.blueprint_service(), chapters[10],
        {"kind": "chapter", "title": "靠岸", "purpose": "登船", "continuity": {"entry_state": {"location": "渡船"}}},
        "next",
    )
    edge = plots.continuity(current["id"])["next"]
    assert edge["source"] == "blueprint" and "渡船" in edge["summary"]
    assert edge["auto_check"] == {
        "before": "plot", "after": "blueprint", "checked": ["location"], "flagged": ["location"],
    }
    assert not edge["seam_review"]["available"]
    (tmp_path / "10.md").write_text(ending, encoding="utf-8")
    edge = plots.continuity(current["id"])["next"]
    assert edge["source"] == "document" and edge["auto_check"]["flagged"] == ["repetition"]
    assert "渡船" not in str(edge["rows"])


def test_automatic_check_does_not_rate_a_stub_missing_prose_or_intentional_jump(story, tmp_path):
    plots, chapters = story
    (tmp_path / "10.md").write_text("# 第10章\n", encoding="utf-8")
    graph = create(plots, chapters[2], intentional_jump=True)
    result = plots.continuity(graph["id"])
    assert result["previous"]["state"] == "intentional"
    assert result["previous"]["auto_check"] is None
    assert result["next"]["auto_check"] is None
    assert result["next"]["source"] == "none"
    (tmp_path / "1.md").write_text("# 旧章名\n", encoding="utf-8")
    assert plots.continuity(graph["id"])["previous"]["source"] == "none"


def test_continuous_handoff_is_bound_before_first_scene_and_never_crosses_sessions(story, tmp_path, monkeypatch):
    from backend.story_plot_continuity import resolve_plot_handoff

    plots, chapters = story
    (tmp_path / "10.md").write_text("她在船上。", encoding="utf-8")
    monkeypatch.setattr(story_seam_review, "call_configured_model_text", lambda *a, **kw: {"text": '{"findings":[]}'})
    story_seam_review.run_seam_review(plots.store, tmp_path, chapter_id=chapters[10], prev_chapter_id=chapters[1])
    batch = PlotBatchService(plots)
    batch.create(session_id="s", operation_id="batch", chapter_ids=[chapters[1], chapters[10]], mode="continuous")
    first = create(plots, chapters[1])
    cid = confirm(plots, first)["confirmation_id"]
    plots.transition(first["id"], cid, "draft_ready", artifact_id="draft")
    draft = {
        "artifact_id": "draft",
        "version": 1,
        "content": "她没有上船",
        "chapter_id": chapters[1],
        "kind": "unapplied_draft",
    }
    monkeypatch.setattr(PlotBatchService, "_candidate", lambda self, g: dict(draft))
    pre = resolve_plot_handoff(plots, chapters[10], "s")
    assert pre["chapter_id"] == chapters[1] and pre["source_kind"] == "candidate" and pre["candidate"] == draft
    assert "没有上船" not in str(resolve_plot_handoff(plots, chapters[10], "other"))
    second = create(plots, chapters[10])
    assert resolve_plot_handoff(plots, chapters[10], "s", graph=second) == pre
    with pytest.raises(PlotError):
        resolve_plot_handoff(plots, chapters[10], "other", graph=second)
    assert plots.continuity(second["id"])["previous"]["source"] == "candidate"
    assert plots.continuity(second["id"])["previous"]["auto_check"] is None
    assert plots.continuity(second["id"])["previous"]["seam_review"]["status"] == "unchecked"
    assert not plots.continuity(second["id"])["previous"]["seam_review"]["available"]
    for viewer in ("", "other"):
        projected = plots.continuity(second["id"], session_id=viewer)
        assert "她没有上船" not in str(projected)
        assert "原会话" in str(projected["previous"]["warnings"])
        assert projected["previous"]["seam_review"]["status"] == "unchecked"
    assert plots.continuity(second["id"], session_id="s")["previous"]["source"] == "candidate"
    draft.update(version=2, content="她留在码头")
    assert plots.continuity(second["id"])["previous"]["state"] == "stale"
    with pytest.raises(PlotError):
        resolve_plot_handoff(plots, chapters[10], "s", graph=second)


def test_author_jump_is_a_revision_and_agents_cannot_waive_it(story, tmp_path):
    plots, chapters = story
    (tmp_path / "2.md").write_text("十年后，渡口人迹罕至。", encoding="utf-8")
    create(plots, chapters[1])
    g = create(plots, chapters[2], location="码头")
    changed = content_of(g)
    changed["nodes"][0]["intentional_jump"] = True
    with pytest.raises(PlotError):
        plots.propose(g["id"], expected_revision=1, operation_id="agent", content=changed, node_ids=["n1"])
    saved = plots.save(g["id"], content=changed, expected_revision=1, operation_id="jump")
    assert saved["revision"] == 2 and saved["nodes"][0]["intentional_jump"] is True
    assert plots.continuity(g["id"])["previous"]["state"] == "intentional"
    assert not plots.continuity(g["id"])["previous"]["seam_review"]["available"]
    reloaded = PlotService(plots.store)
    assert reloaded.continuity(g["id"])["previous"]["state"] == "intentional"
    with pytest.raises(PlotError):
        reloaded.propose(g["id"], expected_revision=2, operation_id="unset", content=content_of(g), node_ids=["n1"])
    changed["nodes"][0]["intentional_jump"] = 1
    with pytest.raises(PlotError):
        plots.save(g["id"], content=changed, expected_revision=2, operation_id="bad")


def test_neighbors_only_project_selected_routes_and_compare_actual_exit(story, tmp_path):
    plots, chapters = story
    first = create(plots, chapters[1])
    settle(plots, chapters[1])
    second = create(plots, chapters[2], location="码头", time_anchor="夜间")
    data = plots.continuity(second["id"])
    assert data["project_id"] == "alpha" and data["revision"] == 1 and data["chapter_id"] == chapters[2]
    prev = data["previous"]
    assert prev["source"] == "settlement" and prev["state"] == "review" and prev["graph_id"] == first["id"]
    assert prev["plan_issue_count"] > 0 and not prev["seam_review"]["available"]
    assert prev["summary"] and len(prev["scenes"]) == 3
    assert {"label": "地点", "before": "渡船", "after": "码头"} in prev["rows"]
    assert "谁留下船票" in str(prev["rows"]) and "票上有暗号" in str(prev["rows"])
    assert data["next"]["chapter_id"] == chapters[10] and data["next"]["can_plan"]
    other = plots.continuity(first["id"])
    assert not other["previous"] and other["next"]["graph_id"] == second["id"]
    assert other["next"]["rows"] == prev["rows"]
    (tmp_path / "1.md").write_text("渡船失火。", encoding="utf-8")
    assert plots.continuity(first["id"])["next"]["state"] == "stale"
    stale = plots.continuity(second["id"])["previous"]
    assert stale["state"] == "stale" and "渡船失火" in stale["summary"]
    with pytest.raises(PlotError):
        confirm(plots, second)
    rebound = plots.save(
        second["id"], content=content_of(second), expected_revision=1, rebind=True, operation_id="check"
    )
    assert plots.continuity(rebound["id"])["previous"]["state"] != "stale"
    assert "渡船失火" not in str(rebound["source"])
    assert plots.get(first["id"])["revision"] == 1


def test_batch_next_cannot_skip_application_or_pause(story):
    plots, chapters = story
    batches = PlotBatchService(plots)
    b = batches.create(session_id="s", operation_id="batch", chapter_ids=[chapters[1], chapters[10]])
    first = create(plots, chapters[1])
    nxt = plots.continuity(first["id"])["next"]
    assert nxt["chapter_id"] == chapters[10] and not nxt["can_plan"] and nxt["blocked_reason"]
    cid = confirm(plots, first)["confirmation_id"]
    plots.transition(first["id"], cid, "draft_ready", artifact_id="draft")
    plots.transition(first["id"], cid, "applied")
    assert plots.continuity(first["id"])["next"]["can_plan"]
    batches.command(b["id"], "pause", operation_id="pause", expected_revision=batches.get(b["id"])["revision"])
    assert not plots.continuity(first["id"])["next"]["can_plan"]


def test_continuity_endpoint_is_project_scoped(tmp_path, monkeypatch):
    from test_story_blueprint_api import client as isolated_client, _project, _chapter

    gen = isolated_client.__wrapped__(monkeypatch, tmp_path)
    client = next(gen)
    try:
        _project(client)
        _project(client, "beta")
        store, first = _chapter(tmp_path)
        second = store.create_chapter(note_path="章节/2.md", title="第二章")
        plots = PlotService(store, tmp_path)
        g = create(plots, second["id"], sid="")
        url = "/api/story/plot-graphs/" + g["id"] + "/continuity"
        assert client.get(url, params={"project_id": "beta"}).status_code == 404
        response = client.get(url, params={"project_id": "alpha"})
        assert response.status_code == 200, response.text
        assert response.json()["previous"]["chapter_id"] == first["id"]
    finally:
        gen.close()


def test_fresh_comparison_no_false_conflict_and_respects_seam_waivers(story, monkeypatch):
    from backend import story_plot_neighbors as links

    plots, chapters = story
    prior = chapters[1]
    ChapterSettlementService(plots.store, plots.documents.notes_root).save_author_settlement(
        prior, {"actual_exit_state": {"location": "渡船", "time_anchor": "夜间"}}
    )
    graph = create(plots, chapters[2], location="渡船", time_anchor="夜间")
    edge = plots.continuity(graph["id"])["previous"]
    assert edge["state"] == "aligned" and not edge["warnings"]
    live = {
        "chapter_id": chapters[2],
        "prev_chapter_id": prior,
        "prev_chapter_revision_id": "r1",
        "curr_chapter_revision_id": "r2",
        "freshness": {"state": "fresh"},
        "findings": [{"waived": False, "message": "船票不见了"}, {"waived": True, "message": "刻意倒叙"}],
    }
    monkeypatch.setattr(links, "get_latest_seam_review", lambda *a, **kw: live)
    previous = {**plots._chapter(prior), "current_revision_id": "r1"}
    current = {**plots._chapter(chapters[2]), "current_revision_id": "r2", "content": "上岸了。"}
    summary, warnings = links._current_seam_review(plots, previous, current)
    assert summary["count"] == 1 and warnings == ["船票不见了"]
    live["prev_chapter_revision_id"] = "earlier"
    summary, warnings = links._current_seam_review(plots, previous, current)
    assert summary["status"] == "stale" and not warnings


def test_applied_seams_use_exact_pair_and_live_prose_even_with_stale_settlements(story, tmp_path, monkeypatch):
    plots, chapters = story
    settle(plots, chapters[1])
    (tmp_path / "2.md").write_text("他离开了。", encoding="utf-8")
    settle(plots, chapters[2])
    for number, text in [(1, "他在渡口等船。"), (2, "他上船了。"), (10, "天亮了。")]:
        (tmp_path / f"{number}.md").write_text(text, encoding="utf-8")
    graph = create(plots, chapters[2])
    confirmation = confirm(plots, graph)["confirmation_id"]
    plots.transition(graph["id"], confirmation, "draft_ready", artifact_id="draft")
    plots.transition(graph["id"], confirmation, "applied")
    prompts = []

    def respond(*args, **kwargs):
        prompts.append(kwargs["user_prompt"])
        return {"text": '{"findings":[]}'}

    monkeypatch.setattr(story_seam_review, "call_configured_model_text", respond)

    def check(previous, current):
        story_seam_review.run_seam_review(
            plots.store, tmp_path, chapter_id=chapters[current], prev_chapter_id=chapters[previous]
        )

    def edge(side):
        return plots.continuity(graph["id"])[side]

    check(1, 10)
    assert "有人在敲窗" not in prompts[0] and "他在渡口等船" in prompts[0]
    for side in ("previous", "next"):
        assert edge(side)["seam_review"] == {"status": "unchecked", "count": 0, "available": True}
    check(1, 2)
    assert edge("previous")["seam_review"] == {"status": "passed", "count": 0, "available": True}
    assert edge("next")["seam_review"]["status"] == "unchecked"
    check(2, 10)
    check(1, 10)  # A later review of a different pair must not hide the matching review.
    assert all("有人在敲窗" not in prompt for prompt in prompts)
    for side in ("previous", "next"):
        current = edge(side)
        assert current["state"] == "review" and current["settlement_stale"] is True
        assert not current["warnings"]
        assert current["seam_review"] == {"status": "passed", "count": 0, "available": True}
    (tmp_path / "2.md").write_text("他又下了船。", encoding="utf-8")
    for side in ("previous", "next"):
        assert edge(side)["seam_review"] == {"status": "stale", "count": 0, "available": True}


def test_seam_issues_count_all_open_findings_and_preserve_author_waivers(story, tmp_path, monkeypatch):
    plots, chapters = story
    (tmp_path / "2.md").write_text("他醒了。", encoding="utf-8")
    graph = create(plots, chapters[2])
    issue = {"rule_id": "seam.time_jump", "severity": "warning", "message": "核实天色"}
    monkeypatch.setattr(
        story_seam_review, "call_configured_model_text",
        lambda *a, **kw: {"text": json.dumps({"findings": [issue] * 8})},
    )
    review = ReviewService(plots.store, notes_root=tmp_path)

    def edge():
        return plots.continuity(graph["id"])["previous"]

    result = story_seam_review.run_seam_review(plots.store, tmp_path, chapter_id=chapters[2])
    review.waive_finding(result["findings"][0]["id"], reason="故意留白")
    assert edge()["seam_review"] == {"status": "issues", "count": 7, "available": True}
    assert edge()["warnings"].count("核实天色") == 6
    assert edge()["plan_issue_count"] == 0
    assert edge()["settlement_stale"] is False
    previous = tmp_path / "1.md"
    original = previous.read_text(encoding="utf-8")
    previous.write_text("改动了结尾。", encoding="utf-8")
    assert "核实天色" not in edge()["warnings"]
    old = story_seam_review.get_latest_seam_review(plots.store, tmp_path, chapter_id=chapters[2])
    assert old["freshness"] == {"state": "stale", "reason": "seam_source_changed"}
    assert all(item["freshness"]["state"] == "stale" for item in old["findings"])
    previous.write_text(original, encoding="utf-8")
    for item in result["findings"][1:]:
        review.waive_finding(item["id"], reason="故意留白")
    assert edge()["seam_review"] == {"status": "waived", "count": 0, "available": True}
    story_seam_review.run_seam_review(plots.store, tmp_path, chapter_id=chapters[2])
    assert edge()["seam_review"] == {"status": "waived", "count": 0, "available": True}
    (tmp_path / "1.md").write_text("他在船上看日出。", encoding="utf-8")
    assert edge()["state"] == "stale"
    assert edge()["seam_review"] == {"status": "stale", "count": 0, "available": True}
    story_seam_review.run_seam_review(plots.store, tmp_path, chapter_id=chapters[2])
    assert edge()["state"] == "stale"
    assert edge()["seam_review"] == {"status": "issues", "count": 8, "available": True}


def test_queue_order_replaces_file_order_and_binds_actual_upstream(story, tmp_path):
    from backend.story_plot_continuity import resolve_plot_handoff

    plots, chapters = story
    batches = PlotBatchService(plots)
    batches.create(session_id="s", operation_id="q", chapter_ids=[chapters[1], chapters[10]])
    first = create(plots, chapters[1])
    cid = confirm(plots, first)["confirmation_id"]
    plots.transition(first["id"], cid, "draft_ready", artifact_id="draft")
    plots.transition(first["id"], cid, "applied")
    before = resolve_plot_handoff(plots, chapters[10], "s")
    last = create(plots, chapters[10])
    assert resolve_plot_handoff(plots, chapters[10], "s", graph=last) == before
    assert plots.continuity(last["id"])["previous"]["chapter_id"] == chapters[1]
    assert not plots.continuity(last["id"])["next"]
    (tmp_path / "2.md").write_text("不相关的章节", encoding="utf-8")
    assert plots.get(last["id"])["status"] == "review"
    (tmp_path / "1.md").write_text("回头找人", encoding="utf-8")
    assert plots.get(last["id"])["status"] == "stale"


def test_hidden_route_and_archived_neighbors_are_not_projected(story):
    plots, chapters = story
    alternate = graph_content()
    alternate["nodes"].append({"id": "hidden", "title": "保密的备选结局"})
    alternate["routes"].append({"id": "r2", "title": "备选", "node_ids": ["hidden"]})
    plots.create(chapter_id=chapters[1], session_id="s", operation_id="first", content=alternate)
    plots.store.update_chapter(chapters[2], status="archived")
    graph = create(plots, chapters[10])
    previous = plots.continuity(graph["id"])["previous"]
    assert previous["chapter_id"] == chapters[1]
    assert "保密的备选结局" not in str(previous) and len(previous["scenes"]) == 3


def test_queue_target_without_graph_does_not_resurrect_old_work_or_invent_jump(story):
    plots, chapters = story
    create(plots, chapters[10], sid="unrelated")
    queue = PlotBatchService(plots)
    queue.create(session_id="s", operation_id="q", chapter_ids=[chapters[1], chapters[10]])
    first = create(plots, chapters[1])
    edge = plots.continuity(first["id"])["next"]
    assert not edge["graph_id"] and not edge["can_plan"] and not edge["scenes"]
    cid = confirm(plots, first)["confirmation_id"]
    plots.transition(first["id"], cid, "draft_ready", artifact_id="draft")
    plots.transition(first["id"], cid, "applied")
    edge = plots.continuity(first["id"])["next"]
    assert edge["can_plan"] and not edge["warnings"] and "雨夜" in str(edge["rows"])


def test_stale_local_input_keeps_neighbors_and_applying_candidate_previews_actual_ending(story, tmp_path, monkeypatch):
    plots, chapters = story
    batch = PlotBatchService(plots)
    batch.create(session_id="s", operation_id="q", chapter_ids=[chapters[1], chapters[2]], mode="continuous")
    first = create(plots, chapters[1])
    cid = confirm(plots, first)["confirmation_id"]
    plots.transition(first["id"], cid, "draft_ready", artifact_id="draft")
    draft = {
        "artifact_id": "draft",
        "version": 1,
        "content": "船上有火光",
        "chapter_id": chapters[1],
        "kind": "unapplied_draft",
    }
    monkeypatch.setattr(PlotBatchService, "_candidate", lambda self, g: dict(draft))
    second = create(plots, chapters[2])
    (tmp_path / "2.md").write_text("下章底稿变了", encoding="utf-8")
    pair = plots.continuity(second["id"])
    assert pair["previous"]["state"] == "stale" and pair["next"]["chapter_id"] == chapters[10]
    (tmp_path / "1.md").write_text("正文实际写了码头失火。", encoding="utf-8")
    plots.transition(first["id"], cid, "applied")
    edge = plots.continuity(second["id"])["previous"]
    assert edge["state"] == "stale" and edge["source"] == "document"
    assert "码头失火" in edge["summary"] and "船上有火光" not in str(edge)


def test_applied_downstream_displays_real_opening_without_rating_old_plan_as_verified(story, tmp_path):
    plots, chapters = story
    first = create(plots, chapters[1])
    ChapterSettlementService(plots.store, tmp_path).save_author_settlement(
        chapters[1], {"actual_exit_state": {"location": "渡船"}}
    )
    second = create(plots, chapters[2], location="渡船")
    cid = confirm(plots, second)["confirmation_id"]
    plots.transition(second["id"], cid, "draft_ready", artifact_id="draft")
    plots.transition(second["id"], cid, "applied")
    (tmp_path / "2.md").write_text("许多年后，她搬去了北京。", encoding="utf-8")
    edge = plots.continuity(first["id"])["next"]
    assert edge["source"] == "document" and "北京" in edge["summary"] and edge["state"] != "aligned"
    assert "北京" in str(plots.continuity(second["id"])["previous"]["rows"])


def test_old_sequential_queue_binding_keeps_same_handoff_identity(story):
    from backend.story_canonical import canonical_hash

    plots, chapters = story
    PlotBatchService(plots).create(session_id="s", operation_id="q", chapter_ids=[chapters[1], chapters[2]])
    first = create(plots, chapters[1])
    cid = confirm(plots, first)["confirmation_id"]
    plots.transition(first["id"], cid, "draft_ready", artifact_id="draft")
    plots.transition(first["id"], cid, "applied")
    second = create(plots, chapters[2])
    original = plots.store.blueprint_service().current("chapter:" + chapters[2])["predecessor_handoff"]
    assert second["source"]["handoff_hash"] == canonical_hash(original)
