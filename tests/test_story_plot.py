"""Chapter plot editing, provenance, revision checks and author-only approval."""

from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor

import pytest

from backend.story_plot import PlotError, PlotService
from backend.story_state import StoryStateStore


def graph_content():
    return {
        "nodes": [{"id": "n1", "title": "船册"}, {"id": "n2", "title": "拦船"}, {"id": "n3", "title": "查到地址"}],
        "routes": [{"id": "r1", "title": "主线", "node_ids": ["n1", "n2", "n3"]}],
        "selected_route_id": "r1",
        "edges": [{"id": "e", "route_id": "r1", "from": "n1", "to": "n2", "kind": "cause", "reason": "有一张重票"}],
    }


def content_of(graph):
    return deepcopy({k: graph[k] for k in graph_content()})


@pytest.fixture()
def env(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.create_project(project_id="alpha", name="Alpha")
    (tmp_path / "12.md").write_text("上文。", encoding="utf-8")
    chapter = store.create_chapter(note_path="12.md", title="渡口")
    return store, chapter["id"], PlotService(store, tmp_path)


def blueprint(store, chapter_id, *, adopt=True, participants=None):
    service = store.blueprint_service()
    scope = f"chapter:{chapter_id}"
    current = service.current(scope)
    proposal = service.stage_proposal(
        target_snapshot=current["target_ref"],
        content={"kind": "chapter", "title": "渡口", "purpose": "找妹妹", "participant_entity_ids": participants or []},
        source={"kind": "agent_tool_call", "id": "call1", "hash": "e" * 64, "session_id": "s"},
        operation_id=f"blueprint-{chapter_id}",
    )["proposal"]
    if adopt:
        service.adopt(
            draft_id=proposal["id"],
            expected_draft_revision=proposal["revision"],
            expected_current_hash=current["content_hash"],
            expected_adopted_revision_id=current["adopted_revision_id"],
            operation_id=f"adopt-{chapter_id}",
        )
    return proposal["id"]


def start(env, participants=None):
    store, chapter, plots = env
    blueprint(store, chapter, participants=participants)
    return plots.create(
        chapter_id=chapter,
        operation_id="start",
        session_id="s",
        mode="continue",
        content=graph_content(),
        building=True,
        origin_turn_id="origin",
    )


def ready(env, participants=None):
    graph = start(env, participants)
    return env[-1].stage(graph["id"], expected_revision=1, operation_id="done", content=graph_content(), complete=True)


def confirm(plots, graph, **overrides):
    return plots.confirm(
        graph["id"],
        **(
            {"operation_id": "c", "expected_revision": graph["revision"], "route_id": "r1", "session_id": "s"}
            | overrides
        ),
    )


def test_manual_graph_versioned_and_never_canonical(env):
    store, chapter_id, plots = env
    before = store.get_chapter(chapter_id)
    g = plots.create(chapter_id=chapter_id, operation_id="create")
    assert g["status"] == "editing" and not g["nodes"]
    g = plots.save(g["id"], expected_revision=1, operation_id="write", content=graph_content())
    assert g["status"] == "editing"
    assert g["nodes"][1]["modified_by"] == "author"
    assert plots.operation("write")["graph_id"] == g["id"]
    assert not plots.revision(g["id"], 1)["nodes"]
    assert [r["revision"] for r in plots.history(g["id"])] == [2, 1]
    assert plots.changes(g["id"], 1)["items"][0]["changed_node_ids"] == ["n1", "n2", "n3"]
    assert store.get_chapter(chapter_id) == before
    with pytest.raises(PlotError):
        confirm(plots, g)
    with pytest.raises(PlotError):
        plots.save(g["id"], expected_revision=1, operation_id="late", content=graph_content())
    with pytest.raises(PlotError):
        plots.save(g["id"], expected_revision=2, operation_id="write", content=graph_content())


def test_cross_project_and_invalid_input_do_not_save(env, tmp_path):
    _, chapter, plots = env
    other = StoryStateStore(tmp_path, project_id="beta")
    foreign = other.create_entity(kind="character", name="外部")
    g = plots.create(chapter_id=chapter, operation_id="new", content=graph_content())
    with pytest.raises(PlotError) as missing:
        PlotService(other, tmp_path).get(g["id"])
    assert missing.value.status_code == 404
    for i in range(8):
        bad = graph_content()
        if i == 0:
            bad["nodes"][0]["actor_ids"] = [foreign["id"]]
        elif i == 1:
            bad["nodes"].append(bad["nodes"][0])
        elif i == 2:
            bad["edges"][0]["from"] = "missing"
        elif i == 3:
            bad["routes"][0]["node_ids"].append("n1")
        elif i == 4:
            bad["nodes"][0]["bad"] = "x"
        elif i == 5:
            bad["nodes"][0]["notes"] = "超" * 196608
        elif i == 6:
            bad["nodes"][0]["locked"] = "false"
        else:
            bad["routes"][0]["node_ids"] = ["n1", "n3"]
        with pytest.raises(PlotError):
            plots.save(g["id"], expected_revision=1, content=bad, operation_id=f"bad-{i}")
    assert plots.get(g["id"])["revision"] == 1


def test_approval_is_immutable_single_dispatch_and_rechecks_source(env, tmp_path):
    store, chapter, plots = env
    g = ready(env)
    assert g["status"] == "review" and g["revision"] == 2
    assert g["origin_turn_id"] == "origin"
    assert not plots.pending_dispatches()
    assert g["source"]["blueprint"]["purpose"] == "找妹妹"
    for wrong in ({"session_id": "other"}, {"route_id": "other"}, {"expected_revision": 1}):
        with pytest.raises(PlotError):
            confirm(plots, g, **wrong)
    with ThreadPoolExecutor(2) as pool:
        a, b = list(pool.map(lambda _: confirm(plots, g), range(2)))
    cid = a["confirmation_id"]
    assert cid and cid == b["confirmation_id"]
    assert [i["id"] for i in plots.pending_dispatches()] == [g["id"]]
    assert plots.check_confirmation(g["id"], cid, "s")["mode"] == "continue"
    with pytest.raises(PlotError):
        plots.check_confirmation(g["id"], cid, "other")
    with pytest.raises(PlotError):
        confirm(plots, g, operation_id="duplicate")
    plots.transition(g["id"], cid, "drafting", turn_id="turn")
    assert plots.pending_dispatches()[0]["status"] == "drafting"
    (tmp_path / "12.md").write_text("外部改了文稿", encoding="utf-8")
    assert plots.get(g["id"])["status"] == "stale"
    with pytest.raises(PlotError):
        plots.check_confirmation(g["id"], cid, "s")
    with pytest.raises(PlotError):
        plots.transition(g["id"], cid, "draft_ready", artifact_id="late")
    g2 = plots.save(g["id"], expected_revision=2, content=graph_content(), rebind=True, operation_id="rebind")
    assert g2["revision"] == 3 and g2["status"] == "review"
    with pytest.raises(PlotError):
        plots.check_confirmation(g["id"], cid, "s")


def test_manual_import_checks_the_selected_blueprint_before_creating_or_rebinding(tmp_path, monkeypatch):
    from test_story_blueprint_api import client as isolated_client, _project, _chapter

    gen = isolated_client.__wrapped__(monkeypatch, tmp_path)
    client = next(gen)
    try:
        _project(client)
        store, chapter = _chapter(tmp_path)
        cid = chapter["id"]
        blueprint(store, cid)
        service = store.blueprint_service()
        current = service.current("chapter:" + cid)
        selection = {
            "content_hash": current["content_hash"],
            "adopted_revision_id": current["adopted_revision_id"],
            "book_revision_id": current["target_ref"]["book_revision_id"],
            "draft_revision": None,
        }
        path = "/api/story/plot-graphs"
        url = path + "?project_id=alpha"
        request = {"chapter_id": cid, "operation_id": "import", "content": graph_content()}
        for field in ("content_hash", "adopted_revision_id", "book_revision_id"):
            res = client.post(url, json={**request, "expected_blueprint": {**selection, field: "old"}})
            assert res.status_code == 409, res.text
        assert not client.get(url + "&chapter_id=" + cid).json()["items"]
        adopted = client.post(url, json={**request, "expected_blueprint": selection})
        assert adopted.status_code == 200, adopted.text
        graph = adopted.json()
        assert graph["source"]["blueprint_revision_id"] == selection["adopted_revision_id"]

        args = {
            "scope_key": "chapter:" + cid, "content": {**current["content"], "direction": "等到天明"},
            "base_content_hash": current["content_hash"], "base_adopted_revision_id": selection["adopted_revision_id"],
            "base_book_revision_id": selection["book_revision_id"],
        }
        draft = service.save_draft(**args, operation_id="save")
        expected = {**selection, "content_hash": draft["content_hash"], "draft_revision": draft["revision"]}
        # A second save can change only the draft revision, not the words.
        updated = service.save_draft(
            **args, draft_id=draft["draft_id"], expected_draft_revision=1, operation_id="same_text",
        )
        assert updated["content_hash"] == draft["content_hash"]
        selection_args = {"blueprint_draft_id": draft["draft_id"], "expected_blueprint": expected}
        new = {**request, **selection_args, "operation_id": "from_draft"}
        edit = {
            **selection_args, "rebind": True, "expected_revision": graph["revision"], "content": graph_content(),
            "operation_id": "bind",
        }
        graph_url = path + "/" + graph["id"] + "?project_id=alpha"
        assert client.post(url, json=new).status_code == 409
        assert client.patch(graph_url, json=edit).status_code == 409
        assert client.get(graph_url).json()["revision"] == graph["revision"]
        expected["draft_revision"] = updated["revision"]
        assert client.post(url, json=new).json()["source"]["blueprint_draft_revision"] == updated["revision"]
        assert client.patch(graph_url, json=edit).json()["source"]["blueprint"]["direction"] == "等到天明"
        assert service.current("chapter:" + cid) == current
    finally:
        gen.close()


def test_unbound_graph_keeps_legacy_operation_fingerprint(env):
    from backend.story_canonical import canonical_hash

    store, chapter, plots = env
    plots.create(chapter_id=chapter, operation_id="original")
    with store._connect() as db:
        receipt = plots._receipt(db, "original")
    assert receipt["args_hash"] == canonical_hash({
        "chapter_id": chapter, "session_id": "", "title": "", "mode": "continue", "content": None,
        "blueprint_draft_id": "", "building": False, "origin_turn_id": "",
    })


def test_proposal_isolated_from_adopted_blueprint(env):
    store, chapter, plots = env
    draft_id = blueprint(store, chapter, adopt=False)
    with pytest.raises(PlotError):
        plots.create(chapter_id=chapter, building=True, session_id="s", operation_id="bad")
    g = plots.create(
        chapter_id=chapter, session_id="s", content=graph_content(), blueprint_draft_id=draft_id, operation_id="new"
    )
    assert g["source"]["kind"] == "proposal"
    assert confirm(plots, g)["status"] == "confirmed_pending"
    bp = store.blueprint_service()
    assert bp.current(f"chapter:{chapter}")["adopted_revision_id"] is None
    bp.reject(draft_id=draft_id, expected_draft_revision=bp.draft(draft_id)["revision"], operation_id="reject")
    assert plots.get(g["id"])["status"] == "stale"
    assert not plots.pending_dispatches()


def test_edit_during_generation_and_locked_patch_protection(env):
    plots = env[-1]
    g = start(env)
    content = content_of(g)
    content["nodes"][0]["locked"] = True
    g = plots.save(g["id"], content=content, expected_revision=1, operation_id="lock")
    with pytest.raises(PlotError):
        plots.stage(g["id"], expected_revision=2, operation_id="too-late", content=graph_content(), complete=True)
    for i in range(5):
        patch = content_of(g)
        if i == 0:
            patch["nodes"][0]["locked"] = False
        elif i == 1:
            patch["nodes"][0]["title"] = "偷改"
        elif i == 2:
            patch["nodes"][2]["title"] = "范围外"
        elif i == 3:
            patch["edges"] = []
        else:
            patch["routes"][0]["node_ids"] = ["n2", "n3", "n1"]
        with pytest.raises(PlotError):
            plots.propose(g["id"], content=patch, node_ids=["n2"], expected_revision=2, operation_id=f"p-{i}")
    patch = content_of(g)
    patch["nodes"][1]["title"] = "暗查"
    patch["nodes"][2]["title"] = "找到妹妹"
    proposal = plots.propose(g["id"], content=patch, expected_revision=2, operation_id="proposal", reason="改动")
    assert proposal["nodes"] == g["nodes"]
    pid = proposal["proposals"][0]["id"]
    with pytest.raises(PlotError):
        confirm(plots, g)
    accepted = plots.resolve(
        g["id"], proposal_id=pid, expected_revision=2, operation_id="merge", node_ids=["n2"], accept=True
    )
    assert [n["title"] for n in accepted["nodes"]] == ["船册", "暗查", "查到地址"]
    assert accepted["nodes"][1]["modified_by"] == "agent"
    assert not accepted["proposals"]


def test_branches_revisions_and_late_merge_conflict(env):
    plots = env[-1]
    g = ready(env)
    patch = content_of(g)
    patch["nodes"][1]["title"] = "暗查"
    p = plots.propose(g["id"], content=patch, expected_revision=2, operation_id="patch")
    pid = p["proposals"][0]["id"]
    data = content_of(g)
    data["nodes"][1]["title"] = "追上去"
    data["routes"].append({"id": "secondary", "title": "另一条线", "node_ids": ["n3", "n1"]})
    data["edges"].append(
        {"id": "e2", "route_id": "secondary", "from": "n3", "to": "n1", "kind": "echo", "reason": "回扣"}
    )
    g = plots.save(g["id"], content=data, expected_revision=2, operation_id="author")
    assert g["status"] == "review"
    assert g["proposals"][0]["base_revision"] == 2
    with pytest.raises(PlotError):
        plots.resolve(g["id"], proposal_id=pid, expected_revision=3, operation_id="badaccept", accept=True)
    g = plots.resolve(g["id"], proposal_id=pid, expected_revision=3, operation_id="discard", accept=False)
    assert not g["proposals"] and g["nodes"][1]["title"] == "追上去"
    cid = confirm(plots, g)["confirmation_id"]
    plots.cancel(g["id"], expected_revision=3, operation_id="cancel")
    with pytest.raises(PlotError):
        plots.transition(g["id"], cid, "drafting")


def test_restart_lists_workflow_until_completed_and_retains_project_scope(env):
    plots = env[-1]
    g = ready(env)
    assert not plots.list_session("foreign")
    (card,) = plots.list_session("s")
    assert card["project_id"] == "alpha" and card["id"] == g["id"] and card["status"] == "review"
    cid = confirm(plots, g)["confirmation_id"]
    plots.transition(g["id"], cid, "drafting", turn_id="turn")
    restarted = PlotService(env[0])
    assert [i["id"] for i in restarted.pending_dispatches()] == [g["id"]]
    restarted.transition(g["id"], cid, "draft_ready", turn_id="turn", artifact_id="a")
    assert not plots.pending_dispatches()
    assert plots.check_confirmation(g["id"], cid, "s")["artifact_id"] == "a"
    for _ in range(2):
        plots.transition(g["id"], cid, "applied", artifact_id="a")
    assert plots.list_session("s")[0]["status"] == "applied"


def test_only_own_session_draft_card_identifies_the_confirmed_turn_and_artifact(env):
    _, chapter, plots = env
    graph = ready(env)
    cid = confirm(plots, graph)["confirmation_id"]
    plots.transition(graph["id"], cid, "draft_ready", turn_id="draft-turn", artifact_id="a")
    (card,) = plots.list_session("s")
    assert (card["origin_turn_id"], card["turn_id"], card["artifact_id"]) == ("origin", "draft-turn", "a")
    assert "confirmation_id" not in card
    assert not plots.list_session("other")
    (chapter_card,) = plots.list_graphs(chapter)
    assert "artifact_id" not in chapter_card and "turn_id" not in chapter_card
    plots.transition(graph["id"], cid, "applied", artifact_id="a")
    assert "artifact_id" not in plots.list_session("s")[0]


def test_only_causal_cycles_in_selected_route_block_confirmation(env):
    plots = env[-1]
    g = ready(env)
    content = content_of(g)
    content["edges"][0].update({"from": "n2", "to": "n1"})
    content["edges"].append(
        {"id": "echo", "kind": "echo", "from": "n1", "to": "n2", "route_id": "r1", "reason": "倒叙"}
    )
    g = plots.save(g["id"], content=content, operation_id="flashback", expected_revision=2)
    assert not any(i["blocking"] for i in g["issues"])
    content["edges"][1]["kind"] = "cause"
    g = plots.save(g["id"], content=content, operation_id="cycle", expected_revision=3)
    assert any(i["blocking"] and i["code"] == "causal_cycle" for i in g["issues"])
    with pytest.raises(PlotError):
        confirm(plots, g)
    content["routes"].append({"id": "r2", "title": "另一条线", "node_ids": ["n1", "n2", "n3"]})
    content["selected_route_id"] = "r2"
    g = plots.save(g["id"], content=content, operation_id="other", expected_revision=4)
    assert g["issues"] and not any(i["blocking"] for i in g["issues"])
    assert confirm(plots, g, route_id="r2")["status"] == "confirmed_pending"


def test_retry_after_failed_turn_gets_fresh_identity(env):
    plots = env[-1]
    g = ready(env)
    cid = confirm(plots, g)["confirmation_id"]
    plots.transition(g["id"], cid, "failed", turn_id="old")
    retry = confirm(plots, g, operation_id="retry")
    assert retry["confirmation_id"] != cid and not retry["turn_id"]
    plots.transition(g["id"], retry["confirmation_id"], "drafting", turn_id="new")


def test_backup_does_not_resume_pending_confirmation(env, tmp_path):
    from backend.story_backup import create_story_backup, restore_story_backup

    store, chapter, plots = env
    g = confirm(plots, ready(env))
    archive = create_story_backup(store, tmp_path, tmp_path / "alpha.zip")
    target = tmp_path / "restored"
    restore_story_backup(archive, target, project_id="alpha")
    restored = PlotService(StoryStateStore(target, project_id="alpha"), target)
    assert not restored.pending_dispatches()
    copy = restored.get(g["id"])
    assert copy["status"] == "stale" and copy["confirmation_id"] is None
    assert copy["nodes"] == g["nodes"]
    assert len(restored.history(g["id"])) == 2
    assert restored.operation("c")["revision"] == 2
    assert plots.pending_dispatches()[0]["confirmation_id"] == g["confirmation_id"]


def test_project_copy_remaps_references_without_rewriting_plot_prose_or_reusing_requests(env, tmp_path):
    from backend.project_backup_service import _import_story_rows

    store, chapter, plots = env
    actor = store.create_entity(kind="character", name="船夫")
    g = ready(env, participants=[actor["id"]])
    data = content_of(g)
    data["nodes"][0].update(actor_ids=[actor["id"]], notes=actor["id"])
    g = plots.save(g["id"], expected_revision=2, content=data, operation_id="cast")
    g = confirm(plots, g)
    other = StoryStateStore(tmp_path, project_id="beta")
    other.create_project(project_id="beta", name="Beta")
    _import_story_rows(store.db_path, store.db_path, source_project_id="alpha", target_project_id="beta")
    service = PlotService(other, tmp_path)
    copy = service.get(g["id"])
    assert other.get_chapter(copy["chapter_id"])
    assert not copy["session_id"] and not copy["origin_turn_id"] and not copy["confirmation_id"]
    assert copy["status"] == "stale"
    assert not service.pending_dispatches()
    with pytest.raises(PlotError):
        service.operation("c")
    referenced = copy["nodes"][0]["actor_ids"][0]
    assert other.get_entity(referenced)["name"] == "船夫"
    assert copy["nodes"][0]["notes"] == actor["id"]
    assert copy["source"]["blueprint"]["participant_entity_ids"] == [referenced]
    local_bp = other.blueprint_service().current("chapter:" + copy["chapter_id"])
    assert local_bp["alignment"] == "adopted"
    assert copy["source"]["blueprint_hash"] == local_bp["content_hash"]
    assert copy["source"]["chapter_id"] == copy["chapter_id"]
    rebound = service.save(g["id"], expected_revision=3, content=content_of(copy), rebind=True, operation_id="rebind")
    assert rebound["status"] == "review"
    assert confirm(service, rebound, session_id="s2")["status"] == "confirmed_pending"
    deleted = other.delete_project("beta")
    assert deleted["deleted_rows"]["story_plot_revisions"] == 4
    assert deleted["deleted_rows"]["story_plot_graphs"] == 1
    assert deleted["deleted_rows"]["story_plot_operations"] == 2
    assert plots.pending_dispatches()[0]["confirmation_id"] == g["confirmation_id"]


def test_new_requires_empty_chapter_and_combined_receipt_budget_is_atomic(env):
    plots = env[-1]
    g = ready(env)
    with pytest.raises(PlotError):
        confirm(plots, g, mode="new")
    data = content_of(g)
    fields = ("goal", "obstacle", "action", "outcome", "location")
    for node in data["nodes"]:
        node.update({k: "字" * 3800 for k in fields})
    g = plots.save(g["id"], expected_revision=2, content=data, operation_id="large")
    patch = content_of(g)
    patch["nodes"][0]["title"] = "建议改动"
    with pytest.raises(PlotError) as error:
        plots.propose(g["id"], content=patch, expected_revision=3, operation_id="patch", node_ids=["n1"])
    assert error.value.status_code == 413
    assert not plots.get(g["id"])["proposals"]
    with pytest.raises(PlotError):
        plots.operation("patch")


def test_author_unlock_required_and_explicit_selection_kept_when_merging_route_edit(env):
    plots = env[-1]
    g = ready(env)
    data = content_of(g)
    data["nodes"][1]["title"] = "手工校正"
    g = plots.save(g["id"], content=data, operation_id="fix", expected_revision=2)
    patch = content_of(g)
    patch["nodes"][1]["title"] = "建议改变"
    patch["routes"][0]["node_ids"] = ["n1", "n3", "n2"]
    p = plots.propose(g["id"], content=patch, operation_id="p", expected_revision=3, node_ids=["n2", "n3"])
    g = plots.resolve(
        g["id"], operation_id="accept", expected_revision=3, proposal_id=p["proposals"][0]["id"], accept=True
    )
    assert g["nodes"][1]["title"] == "建议改变"
    assert g["routes"][0]["node_ids"] == ["n1", "n3", "n2"]


def test_canceled_cannot_be_reopened_by_late_author_save(env):
    plots = env[-1]
    g = ready(env)
    plots.cancel(g["id"], expected_revision=2, operation_id="cancel")
    with pytest.raises(PlotError):
        plots.save(g["id"], expected_revision=2, content=content_of(g), operation_id="late-save")
    assert plots.get(g["id"])["status"] == "canceled"


def test_unknown_outcome_is_distinct_from_source_drift_and_never_resubmitted(env):
    plots = env[-1]
    g = confirm(plots, ready(env))
    plots.transition(g["id"], g["confirmation_id"], "outcome_unknown", turn_id="unknown")
    restored = PlotService(plots.store).get(g["id"])
    assert restored["status"] == "stale"
    assert any(i["code"] == "outcome_unknown" and i["blocking"] for i in restored["issues"])
    assert not plots.pending_dispatches()
    with pytest.raises(PlotError):
        confirm(plots, restored, operation_id="retry")


def test_max_graph_shape_and_concurrent_author_save_are_atomic(env):
    plots = env[-1]
    g = ready(env)
    ids = [f"n{i}" for i in range(64)]
    graph = {
        "nodes": [{"id": key, "title": f"场景 {key}", "notes": "岸边的浪声" * 50} for key in ids],
        "routes": [{"id": f"r{k}", "title": f"路线 {k}", "node_ids": ids[:]} for k in range(8)],
        "edges": [
            {
                "id": f"e{i}",
                "from": ids[i % 20],
                "to": ids[i % 20 + 1],
                "route_id": f"r{i // 20}",
                "reason": "船上有人打信号",
                "kind": "cause",
            }
            for i in range(160)
        ],
        "selected_route_id": "r0",
    }
    for key in ("nodes", "edges", "routes"):
        excessive = deepcopy(graph)
        excessive[key].append({**excessive[key][0], "id": "overflow"})
        with pytest.raises(PlotError):
            plots.save(g["id"], expected_revision=2, content=excessive, operation_id=f"bad-{key}")

    def submit(tab):
        data = deepcopy(graph)
        data["nodes"][0]["title"] = tab
        try:
            return plots.save(g["id"], expected_revision=2, content=data, operation_id=tab)
        except PlotError as exc:
            assert exc.status_code == 409
            return None

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(submit, ["甲", "乙"]))
    assert results.count(None) == 1
    current = plots.get(g["id"])
    assert current["revision"] == 3
    assert [len(current[k]) for k in ("nodes", "edges", "routes")] == [64, 160, 8]
    assert current["nodes"][0]["title"] in ("甲", "乙")
    assert not current["issues"]
