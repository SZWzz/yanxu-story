"""Offline recovery reuses a failed tool call, never a truncated event or a new model."""

import json

import pytest

from backend.agent_store import AgentStore
from backend.story_documents import content_fingerprint
from backend.story_plot import PlotService
from backend.story_state import StoryStateStore
from child_process import run_python_child
from test_story_plot import blueprint, graph_content


@pytest.fixture
def failed(tmp_path):
    store = StoryStateStore(tmp_path)
    store.create_project(project_id="default", name="甲")
    (tmp_path / "1.md").write_text("渡口。", encoding="utf-8")
    cid = store.create_chapter(note_path="1.md", title="第一章", content_hash=content_fingerprint("渡口。"))["id"]
    actor = store.create_entity(kind="character", name="船夫")["id"]
    blueprint(store, cid)
    current = store.blueprint_service().current(f"chapter:{cid}")
    result = {k: current[k] for k in ("alignment", "content_hash", "adopted_revision_id")}
    result["scope_key"] = f"chapter:{cid}"
    result["target"] = {
        k: current["target_ref"][k]
        for k in ("scope_key", "adopted_revision_id", "current_content_hash", "book_revision_id")
    }
    result["predecessor_handoff"] = current.get("predecessor_handoff")
    agents = AgentStore(store)
    sid = agents.create_session(authorization_mode="full")["id"]
    context = {"chapter_id": cid, "scope": "author", "_plot_phase": "plan", "_plot_mode": "continue"}
    chapter = store.get_chapter(cid)
    context["recovery_source_snapshot"] = {
        "availability": "captured",
        "chapter_id": cid,
        "chapter_revision_id": chapter["current_revision_id"],
        "chapter_content_hash": chapter["content_hash"] or None,
    }
    turn = agents.create_turn(sid, request_id="r", chapter_id=cid, prompt="编排剧情", context=context)
    tid = turn["id"]
    attempt = agents.claim_attempt(turn["current_attempt_id"], worker_id="test")

    def event(tool, call, status, data):
        agents.append_event(
            sid,
            turn_id=tid,
            run_id=attempt["run_id"],
            attempt_id=attempt["id"],
            event_type="tool_finished",
            status=status,
            payload={"tool_name": tool, "tool_call_id": call, "result": data, "outcome": status},
        )

    event("read_blueprint", "read", "succeeded", result)
    history = []
    for call in ("first", "second"):
        content = graph_content()
        content["nodes"][0].update(title=call, actor_ids=["typo"], notes="原备注")
        content["nodes"][2].update(actor_ids=["typo"])
        content["routes"][0]["notes"] = "路线说明"
        if call == "first":
            content = json.dumps(content)
        else:
            content.update(schema_version=1)
        args = {"chapter_id": cid, "content": content}
        history.append(
            {
                "role": "assistant",
                "content": [
                    {"type": "toolCall", "id": call, "name": "stage_plot_graph", "arguments": args},
                ],
            }
        )
        history.append(
            {
                "role": "toolResult",
                "tool_call_id": call,
                "tool_name": "stage_plot_graph",
                "is_error": True,
                "content": [{"type": "text", "text": "invalid"}],
            }
        )
        event("stage_plot_graph", call, "failed", "Invalid arguments for stage_plot_graph: content")
    agents.finalize_terminal(
        attempt_id=attempt["id"],
        worker_id="test",
        lease_token=attempt["lease_token"],
        status="failed",
        error_code="agent_loop_circuit_open",
        result_history=history,
    )
    req = dict(vault=tmp_path, project="default", session=sid, turn=tid, chapter=cid, call="second")
    return req, agents, PlotService(store), actor


def recover(req, **overrides):
    from backend.plot_recovery import recover_plot

    return recover_plot(**(req | overrides))


@pytest.mark.parametrize("selected", ["first", "second"])
def test_recovery_previews_full_failed_call_and_restores_review_once(failed, selected):
    req, agents, plots, actor = failed
    req["call"] = selected
    path = req["vault"] / "1.md"
    raw = recover(req)
    assert raw["invalid_actors"] == ["typo"]
    assert raw["route_notes"] == {"r1": "路线说明"}
    assert not raw.get("fingerprint")
    assert plots.list_graphs(req["chapter"]) == []
    req.update(actor=[f"typo={actor}"], preserve_route_notes=True)
    preview = recover(req)
    assert preview["status"] == "preview"
    assert plots.list_graphs(req["chapter"]) == []
    saved = recover(req, apply=preview["fingerprint"])
    replay = recover(req, apply=preview["fingerprint"])
    assert saved["graph_id"] == replay["graph_id"]
    assert len(plots.list_graphs(req["chapter"])) == 1
    assert plots.list_session(req["session"])[0]["id"] == saved["graph_id"]
    graph = plots.get(saved["graph_id"])
    assert graph["revision"] == 2 and graph["status"] == "review"
    assert graph["origin_turn_id"] == req["turn"] and graph["session_id"] == req["session"]
    assert not graph["confirmation_id"] and not graph["turn_id"] and not graph["artifact_id"]
    assert graph["nodes"][0]["modified_by"] == "agent" and graph["nodes"][0]["title"] == selected
    assert all(n["actor_ids"] == [actor] for n in graph["nodes"][::2])
    assert all(text in graph["nodes"][0]["notes"] for text in ("原备注", "路线说明"))
    with plots.store._connect() as db:
        assert not db.execute("SELECT 1 FROM story_plot_audits").fetchone()
    assert agents.get_turn(req["turn"])["status"] == "failed"
    assert path.read_text(encoding="utf-8") == "渡口。"


@pytest.mark.parametrize("key", ["session", "project", "turn", "call", "chapter"])
def test_recovery_not_found_or_cross_project(failed, key):
    req, _, plots, _ = failed
    with pytest.raises(ValueError):
        recover(req, **{key: "foreign"})
    assert plots.list_graphs(req["chapter"]) == []


@pytest.mark.parametrize("change", ["file", "call", "graph", "actor", "token", "status", "blueprint", "scope"])
def test_recovery_rejects_changed_evidence_and_never_overwrites(failed, change):
    req, agents, plots, actor = failed
    req.update(actor=[f"typo={actor}"], preserve_route_notes=True)
    fingerprint = recover(req)["fingerprint"]
    if change == "file":
        (req["vault"] / "1.md").write_text("岸边。", encoding="utf-8")
    elif change == "call":
        req["call"] = "first"
    elif change == "graph":
        plots.create(chapter_id=req["chapter"], operation_id="author")
    elif change == "actor":
        other = plots.store.create_entity(kind="character", name="买家")
        req["actor"] = [f"typo={actor}", f"n1:typo={other['id']}"]
    elif change == "token":
        fingerprint = "0" * 64
    elif change == "status":
        agents.update_turn(req["turn"], status="outcome_unknown")
    elif change == "scope":
        agents.update_turn(req["turn"], context={"_plot_phase": "plan", "scope": "reader_blind"})
    else:
        with agents._connect() as db:
            db.execute(
                "UPDATE agent_v2_events SET payload_json=json_set(payload_json,'$.result.adopted_revision_id','x') "
                "WHERE turn_id=? AND status='succeeded'",
                (req["turn"],),
            )
    before = plots.list_graphs(req["chapter"])
    with pytest.raises(ValueError):
        recover(req, apply=fingerprint)
    assert plots.list_graphs(req["chapter"]) == before


def test_recovery_cli_dry_run_and_local_id_fix(failed):
    req, _, plots, actor = failed
    buyer = plots.store.create_entity(kind="character", name="买家")["id"]
    args = ["scripts/recover_plot.py"]
    for key, value in req.items():
        args.extend(["--" + key, str(value)])
    args += ["--actor", f"typo={actor}", "--actor", f"n1:typo={buyer}", "--preserve-route-notes"]
    dry = run_python_child([*args, "--dry-run"])
    assert dry.returncode == 0, (dry.stdout, dry.stderr)
    assert plots.list_graphs(req["chapter"]) == []
    write = run_python_child(args + ["--apply", json.loads(dry.stdout)["fingerprint"]])
    assert write.returncode == 0, (write.stdout, write.stderr)
    graph = plots.get(json.loads(write.stdout)["graph_id"])
    assert graph["nodes"][0]["actor_ids"] == [buyer] and graph["nodes"][2]["actor_ids"] == [actor]


def test_recovery_rolls_back_partial_creation(failed, monkeypatch):
    req, _, plots, actor = failed
    req.update(actor=[f"typo={actor}"], preserve_route_notes=True)
    fingerprint = recover(req)["fingerprint"]

    def interrupt(*args, **kwargs):
        raise OSError("interrupted")

    monkeypatch.setattr(PlotService, "stage", interrupt)
    with pytest.raises(OSError):
        recover(req, apply=fingerprint)
    assert plots.list_graphs(req["chapter"]) == []


@pytest.mark.parametrize("case", ["no_write", "no_candidate", "manifest", "forbidden", "unverified", "edited"])
def test_cannot_recover_restricted_turns_or_uncertain_source(failed, case):
    req, agents, plots, actor = failed
    context = agents.get_turn(req["turn"])["context"]
    if case in ("no_write", "no_candidate"):
        context["write_policy"] = case
    elif case == "manifest":
        context["tool_exposure_manifest"] = {"author_constraints": ["no_candidate"]}
    elif case == "forbidden":
        with agents._connect() as db:
            db.execute(
                "UPDATE agent_v2_events SET payload_json=json_set(payload_json,'$.result','approval_denied') "
                "WHERE turn_id=? AND status='failed'",
                (req["turn"],),
            )
    elif case == "edited":
        (req["vault"] / "1.md").write_text("正文已外改。", encoding="utf-8")
    else:
        context["recovery_source_snapshot"]["chapter_content_hash"] = None
        with plots.store._connect() as db:
            db.execute("UPDATE chapters SET content_hash='' WHERE id=?", (req["chapter"],))
    agents.update_turn(req["turn"], context=context)
    with pytest.raises(ValueError):
        recover(req, actor=[f"typo={actor}"], preserve_route_notes=True)
    assert plots.list_graphs(req["chapter"]) == []


@pytest.mark.parametrize(
    "condition",
    [
        "active",
        "wrong_kind",
        "missing_failure",
        "invalid_json",
        "chapter_revision_id",
        "chapter_content_hash",
    ],
)
def test_recovery_requires_valid_actors_idle_session_and_authoritative_attempt(failed, condition):
    req, agents, plots, actor = failed
    if condition == "wrong_kind":
        actor = plots.store.create_entity(kind="location", name="庭院")["id"]
    elif condition == "active":
        agents.create_turn(req["session"], prompt="新的编排", request_id="new")
    elif condition.startswith("chapter_"):
        context = agents.get_turn(req["turn"])["context"]
        context["recovery_source_snapshot"][condition] = "stale"
        agents.update_turn(req["turn"], context=context)
    else:
        with agents._connect() as db:
            if condition == "missing_failure":
                db.execute("DELETE FROM agent_v2_events WHERE turn_id=? AND status='failed'", (req["turn"],))
            else:
                db.execute(
                    "UPDATE agent_v2_attempts SET result_history_json=json_set(result_history_json,"
                    "'$[2].content[0].arguments.content',?) WHERE turn_id=?",
                    ('{"nodes":[],' + json.dumps(graph_content())[1:], req["turn"]),
                )
    req.update(actor=[] if condition == "invalid_json" else [f"typo={actor}"], preserve_route_notes=True)
    with pytest.raises(ValueError):
        recover(req)
    assert plots.list_graphs(req["chapter"]) == []


def test_recovery_respects_custom_vault_project_layout(failed, monkeypatch):
    req, _, plots, actor = failed
    req.update(actor=[f"typo={actor}"], preserve_route_notes=True)
    monkeypatch.setenv("STORY_PROJECT_ID", "custom-root")
    with pytest.raises(ValueError):
        recover(req)
    notes = req["vault"] / ".storyide" / "projects" / "default" / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    (notes / "1.md").write_text("渡口。", encoding="utf-8")
    (req["vault"] / "1.md").write_text("其他项目", encoding="utf-8")
    assert recover(req)["status"] == "preview"
    assert recover(req, default_project_id="custom-root")["status"] == "preview"
    assert plots.list_graphs(req["chapter"]) == []


@pytest.mark.parametrize("trigger", ["manual", "edit", "unknown", "generated"])
def test_recovered_graph_uses_original_parent_for_new_read_only_reviews_only(failed, trigger):
    import asyncio
    from backend.agent_plot_audit import run_audit
    from backend.agent_service import AgentService
    from backend.story_plot_rules import content_of
    from core_script import core_script

    req, agents, plots, actor = failed
    req.update(actor=[f"typo={actor}"], preserve_route_notes=True)
    result = recover(req, apply=recover(req)["fingerprint"])
    graph = plots.get(result["graph_id"])
    assert graph["status"] == "review" and not graph.get("audit_id")
    script = core_script(output_text='{"issues":[]}')
    host = AgentService(lambda _: plots.store, lambda _: req["vault"], stream_fn_factory=lambda **_: script)
    if trigger == "edit":
        plots.audit_mode = "full"
        content = content_of(graph)
        content["nodes"][1]["outcome"] = "船家收回跳板"
        graph = plots.save(graph["id"], expected_revision=2, content=content, operation_id="author-edit")
        aid = graph["audit_id"]
    elif trigger == "generated":
        plots.audits.enqueue(graph, "full", generated=True)
        aid = graph["audit_id"]
    else:
        if trigger == "unknown":
            agents.update_turn(req["turn"], status="outcome_unknown")
        row = plots.audits.request(graph["id"], expected_revision=2, session_id=req["session"], operation_id="manual")
        aid = row["id"]

    async def run():
        await run_audit(host, "default", aid)
        await host.shutdown()

    asyncio.run(run())
    report = plots.audits.report(graph["id"])
    if trigger in ("unknown", "generated"):
        assert report["status"] == "unavailable"
        assert not script.calls
    else:
        assert report["status"] == "completed", (report, agents.list_child_runs(req["turn"]))
        assert script.calls
        assert all(row["profile"] == "readonly-analysis" for row in agents.list_child_runs(req["turn"]))
        assert agents.get_turn(req["turn"])["status"] == "failed"
        assert len(agents.list_turns(req["session"])) == 1
        assert plots.get(graph["id"])["revision"] == graph["revision"]
