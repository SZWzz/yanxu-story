"""A chapter can have many hypotheses and at most one selected draft route."""
from copy import deepcopy

import pytest

from backend import story_branch_sandbox
from backend.story_plot_rules import PlotError
from tests.test_story_plot import blueprint, confirm, content_of, env as plot_env, graph_content, ready


@pytest.fixture
def env(tmp_path):
    return plot_env.__wrapped__(tmp_path)


def branch(letter):
    return {
        "id": letter, "title": "走向" + letter, "summary": "两人无言", "downstream_impact": ["错过末班船"],
        "suggested_beats": [
            {"id": letter + "1", "title": "添饭" + letter, "beat_kind": "停顿", "action": "她挪了一下椅子。",
             "emotion": "为难", "subtext": "不想走", "hook_label": "未说完"},
            {"id": letter + "2", "title": "放下碗" + letter, "outcome": "他留了门。"},
        ],
    }


@pytest.fixture
def supper(env, monkeypatch):
    store, chapter, plots = env
    graph = ready(env)
    ref = {"graph_id": graph["id"], "revision": graph["revision"], "route_id": "r1", "node_ids": ["n2"]}
    sandbox = {
        "project_id": store.project_id, "chapter_id": chapter, "sandbox_id": "round", "branches": [branch("A"), branch("B")],
        "freshness": {"state": "fresh"}, "graph_ref": ref,
    }
    monkeypatch.setattr(story_branch_sandbox, "get_branch_sandbox", lambda *a, **kw: deepcopy(sandbox), raising=False)
    return plots, graph, sandbox, {
        "chapter_id": chapter, "session_id": "s", "sandbox_id": "round", "branch_ids": ["A", "B"], "graph_ref": ref,
    }


def test_read_only_compare_then_compile_two_branches_without_switching(supper):
    plots, old, _, args = supper
    preview = plots.preview_alternatives(**args)
    assert plots.get(old["id"]) == old
    assert [s["title"] for s in preview["routes"][0]["scenes"]] == ["船册", "添饭A", "放下碗A", "查到地址"]
    assert preview["join"]["id"] == "n3"
    result = plots.import_alternatives(operation_id="place", preview_hash=preview["preview_hash"], **args)
    assert result["revision"] == old["revision"] + 1
    assert result["selected_route_id"] == "r1"
    assert result["nodes"][:3] == old["nodes"]
    assert result["routes"][0] == old["routes"][0]
    assert result["edges"] == old["edges"]  # Never invent causality across the fork.
    assert len(result["routes"]) == 3
    assert len(result["nodes"]) == 7
    assert result["nodes"][3]["source_beat_id"] == "A1"
    assert result["nodes"][3]["emotion"] == "为难"
    assert result["nodes"][3]["kind"] == "停顿"
    assert result["nodes"][4]["outcome"] == "他留了门。"
    assert result == plots.import_alternatives(operation_id="place", preview_hash=preview["preview_hash"], **args)
    with pytest.raises(PlotError):
        plots.import_alternatives(operation_id="place", preview_hash="bad", **args)
    with pytest.raises(PlotError):
        plots.import_alternatives(operation_id="place2", preview_hash=preview["preview_hash"], **args)
    assert plots.get(old["id"]) == result


def test_confirmed_graph_is_copied_and_confirmation_survives(supper):
    plots, old, _, args = supper
    token = plots.preview_alternatives(**args)["preview_hash"]
    approved = confirm(plots, old)
    with pytest.raises(PlotError):
        plots.import_alternatives(operation_id="late", preview_hash=token, **args)
    preview = plots.preview_alternatives(**args)
    assert preview["copy"]
    copy = plots.import_alternatives(operation_id="copy", preview_hash=preview["preview_hash"], **args)
    assert copy["id"] != old["id"]
    assert copy["confirmation_id"] is None and copy["selected_route_id"] == "r1"
    assert plots.get(old["id"]) == approved
    assert plots.check_confirmation(old["id"], approved["confirmation_id"], "s") == approved


@pytest.mark.parametrize("case", ["stale", "missing", "actor", "target", "identity", "over_limit", "interval", "duplicate"])
def test_import_checks_last_moment_authority_and_is_atomic(supper, case):
    plots, old, sandbox, args = supper
    token = plots.preview_alternatives(**args)["preview_hash"]
    if case == "stale":
        sandbox["freshness"] = {"state": "stale"}
    elif case == "missing":
        del sandbox["branches"][0]["suggested_beats"]
    elif case == "actor":
        sandbox["branches"][0]["suggested_beats"][0]["active_entity_id"] = "foreign"
    elif case == "target":
        sandbox["project_id"] = "foreign"
    elif case == "identity":
        sandbox["sandbox_id"] = "other"
    elif case == "over_limit":
        sandbox["branches"][0]["suggested_beats"] *= 8
    elif case == "duplicate":
        args["branch_ids"] = ["A", "A"]
    else:
        args["graph_ref"] = {**args["graph_ref"], "node_ids": ["n2", "n1"]}
    with pytest.raises(PlotError):
        plots.import_alternatives(operation_id="bad", preview_hash=token, **args)
    assert plots.get(old["id"]) == old


def test_preserve_locks_and_author_marked_context_and_reconnect_only_shared_edges(supper):
    plots, old, sandbox, args = supper
    data = content_of(old)
    data["nodes"][0]["locked"] = True
    data["edges"].append({"id": "contrast", "from": "n1", "to": "n3", "kind": "contrast", "route_id": "r1", "reason": "雨停"})
    graph = plots.save(old["id"], expected_revision=old["revision"], content=data, operation_id="lock")
    args["graph_ref"].update(revision=graph["revision"], node_ids=["n1", "n2", "n3"])
    args["keep_ids"] = ["n3"]
    preview = plots.preview_alternatives(**args)
    assert preview["preserved"] == ["n1", "n3"]
    new = plots.import_alternatives(operation_id="ok", preview_hash=preview["preview_hash"], **args)
    for route in new["routes"][1:]:
        assert route["node_ids"][0] == "n1" and route["node_ids"][-1] == "n3"
        assert next(e for e in new["edges"] if e["route_id"] == route["id"])["reason"] == "雨停"
    assert new["nodes"][:3] == graph["nodes"]


def test_without_graph_no_write_until_explicit_import(supper):
    plots, old, sandbox, args = supper
    sandbox.pop("graph_ref")
    args["graph_ref"] = None
    preview = plots.preview_alternatives(**args)
    assert len(plots.list_graphs(old["chapter_id"])) == 1
    graph = plots.import_alternatives(operation_id="newGraph", preview_hash=preview["preview_hash"], **args)
    assert graph["id"] != old["id"]
    assert len(graph["routes"]) == 3 and graph["selected_route_id"] == graph["routes"][0]["id"]
    assert plots.get(old["id"]) == old


def test_chapter_return_is_previewed_bound_and_replay_safe(supper):
    plots, old, _, args = supper
    choice = plots.preview_alternatives(**args)
    graph = plots.import_alternatives(operation_id="a", preview_hash=choice["preview_hash"], **args)
    service = plots.store.blueprint_service()
    scope = "chapter:" + old["chapter_id"]
    base = service.current(scope)
    before = plots.store.get_chapter(old["chapter_id"])
    request = dict(graph_id=old["id"], chapter_id=old["chapter_id"], route_id=graph["routes"][1]["id"],
                   expected_revision=graph["revision"], mode="append")
    preview = plots.preview_chapter(**request)
    assert [b["title"] for b in preview["after"]] == ["船册", "添饭A", "放下碗A", "查到地址"]
    assert not preview["before"] and preview["after"][1]["hook_label"] == "未说完"
    with pytest.raises(PlotError):
        plots.return_chapter(operation_id="wrong", preview_hash=preview["preview_hash"], **(request | {"mode": "replace"}))
    receipt = plots.return_chapter(operation_id="draft", preview_hash=preview["preview_hash"], **request)
    assert receipt == plots.return_chapter(operation_id="draft", preview_hash=preview["preview_hash"], **request)
    assert service.draft(receipt["draft_id"])["content"]["scene_beats"] == preview["after"]
    assert service.current(scope) == base and plots.store.get_chapter(old["chapter_id"]) == before
    assert plots.get(old["id"]) == graph
    plots.save(graph["id"], expected_revision=graph["revision"], operation_id="change", content=content_of(graph))
    with pytest.raises(PlotError):
        plots.return_chapter(operation_id="stale", preview_hash=preview["preview_hash"], **request)


def test_append_checks_combined_limit_without_losing_original_draft(env):
    store, chapter, plots = env
    scope = "chapter:" + chapter
    base = store.blueprint_service().current(scope)
    content = {**base["content"], "scene_beats": [{"id": f"b{i}", "title": "原场景"} for i in range(15)]}
    saved = store.blueprint_service().save_draft(
        scope_key=scope, content=content, base_content_hash=base["content_hash"],
        base_adopted_revision_id=None, base_book_revision_id=None, operation_id="original",
    )
    graph = plots.create(chapter_id=chapter, blueprint_draft_id=saved["draft_id"], content=graph_content(), operation_id="g")
    request = dict(graph_id=graph["id"], chapter_id=chapter, expected_revision=1, route_id="r1")
    with pytest.raises(PlotError, match="16"):
        plots.preview_chapter(**request, mode="append")
    preview = plots.preview_chapter(**request, mode="replace")
    assert len(preview["before"]) == 15 and len(preview["after"]) == 3
    saved_content = store.blueprint_service().draft(saved["draft_id"])["content"]
    (store.vault_root / "12.md").write_text("新底稿", encoding="utf-8")
    with pytest.raises(PlotError):
        plots.return_chapter(**request, mode="replace", preview_hash=preview["preview_hash"], operation_id="changed")
    assert store.blueprint_service().draft(saved["draft_id"])["content"] == saved_content


def test_http_preview_is_readonly_and_server_resolves_each_branch_id(monkeypatch, tmp_path):
    from test_story_blueprint_api import client as isolated_client, _project, _chapter

    harness = isolated_client.__wrapped__(monkeypatch, tmp_path)
    client = next(harness)
    try:
        _project(client)
        store, chapter = _chapter(tmp_path)
        cid = chapter["id"]
        blueprint(store, cid)
        sandbox = story_branch_sandbox.generate_read_only_branches(store, chapter_id=cid, mode="template")
        url = "/api/story/plot-graphs"
        request = {"chapter_id": cid, "sandbox_id": sandbox["sandbox_id"],
                   "branch_ids": [item["id"] for item in sandbox["branches"]]}

        def post(endpoint, data):
            return client.post(url + endpoint + "?project_id=alpha", json=data)

        preview = post("/alternatives/preview", request)
        assert preview.status_code == 200, preview.text
        assert not client.get(url + "?project_id=alpha&chapter_id=" + cid).json()["items"]
        command = {**request, "operation_id": "first", "preview_hash": preview.json()["preview_hash"]}
        assert post("/alternatives", {**command, "content": {}}).status_code == 422
        graph = post("/alternatives", command).json()
        assert post("/alternatives", command).json() == graph
        base = "/" + graph["id"]
        route = graph["routes"][1]
        selection = {"chapter_id": cid, "expected_revision": graph["revision"], "route_id": route["id"], "mode": "append"}
        diff = post(base + "/chapter-preview", selection)
        assert diff.status_code == 200, diff.text
        result = post(base + "/chapter-draft", {**selection, "operation_id": "back", "preview_hash": diff.json()["preview_hash"]})
        assert result.status_code == 200, result.text
        assert result.json()["status"] == "editing"
        assert post(base + "/chapter-preview", {**selection, "chapter_id": "wrong"}).status_code == 409
        assert client.get(url + base + "?project_id=alpha").json()["revision"] == graph["revision"]
    finally:
        harness.close()


def test_kept_team_branch_survives_backup_copy_and_project_removal(env, tmp_path):
    from backend.project_backup_service import _import_story_rows
    from backend.story_backup import create_story_backup, restore_story_backup
    from backend.story_plot import PlotService
    from backend.story_state import StoryStateStore

    store, chapter, plots = env
    thread = store.create_thread(title="寄错的船票")
    clue = store.add_thread_node(thread["id"], stage="plant", note="雨夜")["id"]
    graph = ready(env)
    # An older scene may carry a pre-existing thread reference. A hook that
    # happens to spell the same text is prose, never an identifier.
    option = {**branch("A"), "id": clue, "child_run_id": "child-1", "role": "读者"}
    option["suggested_beats"][0].update(thread_node_id=clue, hook_label=clue)
    manifest = story_branch_sandbox.build_branch_context_manifest(store, chapter_id=chapter, notes_root=tmp_path)
    sandbox = story_branch_sandbox._persist_comparison(
        store, chapter, "留哪条线索？", {**manifest, "generation_source": "team"}, [option], tmp_path
    )
    sid = sandbox["sandbox_id"]
    story_branch_sandbox.keep_branch_option(store, chapter_id=chapter, sandbox_id=sid, branch_id=clue)
    ref = dict(graph_id=graph["id"], revision=graph["revision"], route_id="r1", node_ids=["n1", "n2", "n3"])
    args = dict(chapter_id=chapter, session_id="s", sandbox_id=sid, branch_ids=[clue], graph_ref=ref)
    token = plots.preview_alternatives(**args)["preview_hash"]
    imported = plots.import_alternatives(**args, operation_id="import", preview_hash=token)
    approved = confirm(plots, imported)
    route = imported["routes"][1]
    node_id = route["node_ids"][0]
    rid = route["id"]

    archive = create_story_backup(store, tmp_path, tmp_path / "alpha.zip")
    target = tmp_path / "restored"
    restore_story_backup(archive, target, project_id="alpha")
    restored = StoryStateStore(target, project_id="alpha")
    restored_plot = PlotService(restored, target)
    snapshot = restored_plot.get(graph["id"])
    assert not restored_plot.pending_dispatches()
    assert snapshot["source"]["alternative_routes"] == imported["source"]["alternative_routes"]
    assert snapshot["routes"] == imported["routes"]
    saved = story_branch_sandbox.get_branch_sandbox(restored, chapter_id=chapter, sandbox_id=sid, notes_root=target)
    assert saved["kept_branch_ids"] == [clue]
    assert saved["branches"][0]["child_run_id"] == "child-1"

    other = StoryStateStore(tmp_path, project_id="beta")
    other.create_project(project_id="beta", name="副本")
    _import_story_rows(restored.db_path, store.db_path, source_project_id="alpha", target_project_id="beta")
    copied = PlotService(other, tmp_path)
    replica = copied.get(graph["id"])
    assert replica["status"] == "stale" and not replica["confirmation_id"] and not copied.pending_dispatches()
    assert replica["routes"] == imported["routes"]
    source = replica["source"]["alternative_routes"][rid]
    assert source["sandbox_id"] != sid
    saved = story_branch_sandbox.get_branch_sandbox(
        other, chapter_id=replica["chapter_id"], sandbox_id=source["sandbox_id"], notes_root=tmp_path
    )
    assert saved["kept_branch_ids"] == [clue]
    assert saved["context_manifest"]["project_id"] == "beta"
    assert saved["context_manifest"]["chapter_id"] == replica["chapter_id"]
    assert saved["branches"][0]["id"] == source["branch_id"] == clue
    assert saved["branches"][0]["suggested_beats"][0]["hook_label"] == clue
    assert saved["generation_source"] == "team"
    assert saved["branches"][0]["child_run_id"] == "child-1"
    local_clue = saved["branches"][0]["suggested_beats"][0]["thread_node_id"]
    assert local_clue != clue
    assert source["fields"][node_id] == {"thread_node_id": local_clue, "hook_label": clue}
    deleted = other.delete_project("beta")["deleted_rows"]
    assert deleted["story_branch_sandboxes"] == 1 and deleted["story_plot_graphs"] == 1
    assert plots.get(graph["id"]) == approved
    assert story_branch_sandbox.get_branch_sandbox(store, chapter_id=chapter, sandbox_id=sid)["kept_branch_ids"] == [clue]
