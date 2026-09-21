"""T15: 会话成果（artifact）—— 可审阅的对象，且「审阅」与「落盘」分离。

契约见 contracts 的 C-AR-00 / C-AR-10。本文件只覆盖 T15（成果对象、查询、修订）：
应用与回滚是 C-AR-11（T16），kind 的创作语义由 T16/T17 的工作流决定。

被断言锁住的性质，逐条对应一个用例：
1. 成果行、可见事件、turn 成功态**同一事务** —— 中途崩溃不留半条成果。
2. 成果存在 ≠ 磁盘变化 —— staged 阶段 vault 的 notes 树不得多一个文件。
3. 正文与 turn 的 assistant_text 同源，不接受旁路注入的另一份文本。
4. 列表只给摘要，单查才给正文；`content_ref`/`content_sha256` 让 T16 能核对字节。
5. 修订是 CAS（`expected_artifact_version`），留下可见事件；已丢弃的不可再改。
6. 执行态不混入成果态：status 只有 `staged|superseded|applied|discarded`。
7. 未终止的流式内容以 `incomplete` 落地，且明确不可应用。
8. 有目标绑定的新成果把同目标的旧成果标 `superseded`，不删；无绑定的对话互不覆盖。
9. 项目与会话都是边界：跨项目、跨会话读到同一条 404，不回显存在性。
"""

import pytest
from fastapi.testclient import TestClient

import backend.main as main
from backend.agent_store import MAX_ARTIFACT_CONTENT_CHARS, AgentConflict, AgentStore
from backend.story_state import StoryStateStore


def _store(tmp_path, project_id="alpha"):
    return AgentStore(StoryStateStore(tmp_path, project_id=project_id))


def _finalize(store, session_id, *, prompt, text, run_id, artifact=None, kind="assistant_answer", **extra):
    """One complete turn, driven the way the service drives it: claim → finalize."""
    turn = store.create_turn(session_id, request_id=f"req-{run_id}", prompt=prompt)
    claimed = store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert claimed is not None
    result = store.finalize_success(
        attempt_id=claimed["id"],
        assistant_text=text,
        result_history=[],
        worker_id="worker",
        lease_token=claimed["lease_token"],
        artifact=None if artifact is False else {"kind": kind, **extra},
    )
    return turn, result


# ── 同一事务 ───────────────────────────────────────────────────────────────


def test_a_successful_turn_stages_one_artifact_and_one_visible_event(tmp_path):
    store = _store(tmp_path)
    session = store.create_session()
    turn, result = _finalize(
        store, session["id"], prompt="写一段", text="夜色压下来。", run_id="a1", title="第一章结尾"
    )

    rows = store.list_artifacts(session["id"])["artifacts"]
    assert len(rows) == 1
    row = rows[0]
    assert row["turn_id"] == turn["id"]
    assert row["kind"] == "assistant_answer"
    assert row["title"] == "第一章结尾"
    assert row["artifact_version"] == 1
    assert row["status"] == "staged"
    assert row["incomplete"] is False
    assert result["artifact"]["artifact_id"] == row["artifact_id"]
    assert [event["type"] for event in store.list_events(session["id"])] == [
        "artifact_staged",
        "run_finished",
    ]


def test_the_artifact_body_is_the_finalized_answer_and_nothing_else(tmp_path):
    """T16 applies *this* text; a second copy in the write path is how drift starts."""
    store = _store(tmp_path)
    session = store.create_session()
    _finalize(store, session["id"], prompt="写", text="同一份正文", run_id="same", kind="draft")

    artifact_id = store.list_artifacts(session["id"])["artifacts"][0]["artifact_id"]
    assert store.get_artifact(artifact_id)["content"] == "同一份正文"
    assert store.get_turn(store.list_artifacts(session["id"])["artifacts"][0]["turn_id"])["assistant_text"] == "同一份正文"


def test_a_crash_after_the_artifact_row_leaves_no_half_written_artifact(tmp_path, monkeypatch):
    """Either the turn succeeded *and* the artifact exists, or neither does.

    A reader that saw a `staged` artifact for a turn that never finished would offer an
    apply for text the author never got an answer about.
    """
    store = _store(tmp_path)
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="req-crash", prompt="崩溃")
    claimed = store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    original = store._append_event_connection

    def fail_on_the_last_frame(*_args, **kwargs):
        if kwargs.get("event_type") == "run_finished":
            raise RuntimeError("simulated crash")
        return original(*_args, **kwargs)

    monkeypatch.setattr(store, "_append_event_connection", fail_on_the_last_frame)
    with pytest.raises(RuntimeError):
        store.finalize_success(
            attempt_id=claimed["id"],
            assistant_text="半成品",
            result_history=[],
            worker_id="worker",
            lease_token=claimed["lease_token"],
            artifact={"kind": "assistant_answer"},
        )
    monkeypatch.setattr(store, "_append_event_connection", original)

    assert store.list_artifacts(session["id"])["artifacts"] == []
    assert store.get_turn(turn["id"])["status"] == "running"
    assert store.list_events(session["id"]) == []


def test_staging_an_artifact_touches_no_file_in_the_vault(tmp_path):
    """C-AR-10 keeps review and writing separate; only T16's apply may hit the disk."""

    def notes_tree():
        # The project database itself is expected; the author's markdown is what must
        # not gain a byte, which is the whole difference between staged and applied.
        return sorted(
            str(path.relative_to(tmp_path))
            for path in tmp_path.rglob("*")
            if ".storyide" not in path.relative_to(tmp_path).parts
        )

    before = notes_tree()
    store = _store(tmp_path)
    session = store.create_session()
    _finalize(store, session["id"], prompt="写", text="整章正文" * 50, run_id="disk")
    assert notes_tree() == before, "staged 成果不得在 vault 里留下任何文件"


# ── 摘要 / 正文 / 修订 ─────────────────────────────────────────────────────


def test_the_list_is_summaries_and_only_the_single_read_carries_content(tmp_path):
    store = _store(tmp_path)
    session = store.create_session()
    _finalize(store, session["id"], prompt="写", text="正文很长" * 100, run_id="long", kind="outline")

    page = store.list_artifacts(session["id"])
    assert len(page["artifacts"]) == 1
    row = page["artifacts"][0]
    assert "content" not in row
    assert row["content_chars"] == 400
    assert row["content_ref"] == f"sha256:{row['content_sha256']}"
    assert row["kind"] == "outline"

    one = store.get_artifact(row["artifact_id"])
    assert one["content"] == "正文很长" * 100
    assert one["content_sha256"] == row["content_sha256"]


def test_revising_bumps_the_version_cas_protects_it_and_leaves_an_event(tmp_path):
    store = _store(tmp_path)
    session = store.create_session()
    _turn, result = _finalize(store, session["id"], prompt="写", text="原草拟", run_id="rev")
    artifact_id = result["artifact"]["artifact_id"]

    revised = store.revise_artifact(
        artifact_id,
        expected_artifact_version=1,
        patch={"content": "作者改过", "title": "改后", "target_document_id": "doc-1"},
    )
    assert revised["artifact_version"] == 2
    assert revised["title"] == "改后"
    assert revised["target_document_id"] == "doc-1"
    after = store.get_artifact(artifact_id)
    assert after["content"] == "作者改过"
    assert after["content_sha256"] != result["artifact"]["content_sha256"]
    # 绑定目标之前没有「可应用」一说：没有落点的文本不能假装能应用。
    assert result["artifact"]["applicable"] is False
    assert after["applicable"] is True
    # 正文变了，绑定目标的依据也必须跟着变，否则 T16 会拿旧指纹去写。
    assert after["content_ref"] == f"sha256:{after['content_sha256']}"

    types = [event["type"] for event in store.list_events(session["id"])]
    assert types.count("artifact_revised") == 1

    with pytest.raises(AgentConflict, match="artifact version"):
        store.revise_artifact(artifact_id, expected_artifact_version=1, patch={"title": "迟到修订"})
    assert store.get_artifact(artifact_id)["artifact_version"] == 2
    assert len([e for e in store.list_events(session["id"]) if e["type"] == "artifact_revised"]) == 1


def test_discarding_is_terminal_and_only_the_four_review_statuses_are_storeable(tmp_path):
    store = _store(tmp_path)
    session = store.create_session()
    _turn, result = _finalize(store, session["id"], prompt="写", text="不要了", run_id="drop")
    artifact_id = result["artifact"]["artifact_id"]

    discarded = store.revise_artifact(artifact_id, expected_artifact_version=1, patch={"status": "discarded"})
    assert discarded["status"] == "discarded"
    assert discarded["applicable"] is False
    with pytest.raises(AgentConflict, match="no longer editable"):
        store.revise_artifact(artifact_id, expected_artifact_version=2, patch={"title": "改写历史"})

    # `applied` 由 T16 在写成功时写；执行态永远不属于成果。
    # `superseded` is the store's own judgement about which version of a target stands,
    # and `applied` belongs to the write path: a PATCH that could set either would let
    # the UI claim a state it never caused.
    for illegal in ("running", "failed", "unknown", "applied", "stale", "superseded"):
        with pytest.raises(ValueError, match="invalid artifact status"):
            store.revise_artifact(artifact_id, expected_artifact_version=2, patch={"status": illegal})


def test_an_oversized_body_is_refused_not_silently_truncated(tmp_path):
    store = _store(tmp_path)
    session = store.create_session()
    with pytest.raises(ValueError, match="exceeds"):
        _finalize(
            store,
            session["id"],
            prompt="写",
            text="x" * (MAX_ARTIFACT_CONTENT_CHARS + 1),
            run_id="huge",
        )
    assert store.list_artifacts(session["id"])["artifacts"] == []


# ── supersede / incomplete ─────────────────────────────────────────────────


def test_a_target_bound_successor_supersedes_the_old_staged_one_without_deleting_it(tmp_path):
    store = _store(tmp_path)
    session = store.create_session()
    _turn1, r1 = _finalize(
        store, session["id"], prompt="第一稿", text="旧版本", run_id="t1", kind="draft", target_document_id="doc-1"
    )
    _turn2, r2 = _finalize(
        store, session["id"], prompt="第二稿", text="新版本", run_id="t2", kind="draft", target_document_id="doc-1"
    )

    rows = store.list_artifacts(session["id"])["artifacts"]
    assert len(rows) == 2, "旧成果必须留着：作者要能看见这一目标改过主意"
    by_id = {row["artifact_id"]: row for row in rows}
    assert by_id[r1["artifact"]["artifact_id"]]["status"] == "superseded"
    assert by_id[r2["artifact"]["artifact_id"]]["status"] == "staged"
    # 被取代不是被删除：正文仍可按 id 读回。
    assert store.get_artifact(r1["artifact"]["artifact_id"])["content"] == "旧版本"


def test_unbound_conversation_answers_do_not_supersede_each_other(tmp_path):
    store = _store(tmp_path)
    session = store.create_session()
    _finalize(store, session["id"], prompt="问一", text="答一", run_id="q1")
    _finalize(store, session["id"], prompt="问二", text="答二", run_id="q2")

    rows = store.list_artifacts(session["id"])["artifacts"]
    assert [row["status"] for row in rows] == ["staged", "staged"]


def test_an_unterminated_stream_is_staged_as_incomplete_and_not_applicable(tmp_path):
    """A degraded run kept partial text; presenting it as an answer would be a lie."""
    store = _store(tmp_path)
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="req-partial", prompt="等截断")
    claimed = store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    store.finalize_terminal(
        attempt_id=claimed["id"],
        status="failed",
        error_code="usage_limit_exceeded",
        error_message="额度用尽",
        worker_id="worker",
        lease_token=claimed["lease_token"],
        event_type="run_failed",
        payload={"code": "usage_limit_exceeded"},
        incomplete_artifact={"kind": "assistant_answer", "content": "只写到一半"},
    )

    rows = store.list_artifacts(session["id"])["artifacts"]
    assert len(rows) == 1
    one = store.get_artifact(rows[0]["artifact_id"])
    assert one["incomplete"] is True
    assert one["applicable"] is False
    assert one["status"] == "staged"


def test_a_failed_run_without_any_partial_text_stages_nothing(tmp_path):
    store = _store(tmp_path)
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="req-none", prompt="全失败")
    claimed = store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    store.finalize_terminal(
        attempt_id=claimed["id"],
        status="failed",
        error_code="provider_unavailable",
        error_message="没有可用的模型服务",
        worker_id="worker",
        lease_token=claimed["lease_token"],
        event_type="run_failed",
        payload={"code": "provider_unavailable"},
    )
    assert store.list_artifacts(session["id"])["artifacts"] == []


def test_a_second_page_walks_the_cursor_without_repeating_or_losing_a_row(tmp_path):
    store = _store(tmp_path)
    session = store.create_session()
    ids = []
    for index in range(5):
        _turn, result = _finalize(
            store,
            session["id"],
            prompt=f"第{index}问",
            text=f"答案{index}",
            run_id=f"page-{index}",
            kind="draft",
            # 目标绑定各不相同，避免 supersede 混进这条分页断言。
            target_document_id=f"doc-{index}",
        )
        ids.append(result["artifact"]["artifact_id"])

    seen, cursor = [], None
    for _ in range(5):
        page = store.list_artifacts(session["id"], limit=2, cursor=cursor)
        seen.extend(row["artifact_id"] for row in page["artifacts"])
        if not page["has_more"]:
            assert cursor is not None, "最后一页之前应当出现过游标"
            break
        cursor = page["next_cursor"]
    assert seen == ids, "按产生顺序翻页：既不重复也不漏"


# ── 边界：项目与会话 ────────────────────────────────────────────────────────


def test_a_session_that_does_not_exist_answers_404_not_an_empty_list(client):
    empty = client.get("/api/agent/sessions/agent_session_none/artifacts?project_id=default")
    assert empty.status_code == 404


def test_another_project_cannot_read_the_artifact(tmp_path):
    alpha = AgentStore(StoryStateStore(tmp_path / "a", project_id="alpha"))
    beta = AgentStore(StoryStateStore(tmp_path / "b", project_id="beta"))
    session = alpha.create_session()
    _turn, result = _finalize(alpha, session["id"], prompt="写", text="只属于 alpha", run_id="iso")
    artifact_id = result["artifact"]["artifact_id"]

    assert alpha.get_artifact(artifact_id)["content"] == "只属于 alpha"
    assert beta.get_artifact(artifact_id) is None
    assert beta.list_artifacts(session["id"])["artifacts"] == []


def test_the_turn_becomes_a_target_binding_without_inventing_a_kind(tmp_path):
    """What the author quoted is what the candidate is bound to; nothing else is guessed."""
    from backend.agent_service import _artifact_spec

    plain = _artifact_spec({"chapter_id": None, "context": {}})
    assert plain == {"kind": "assistant_answer", "source_manifest": {"source": "conversation"}}
    # 没有目标就不可应用：这是 `applicable` 的判据，不是前端的美化。
    assert "target_document_id" not in plain

    quoted = _artifact_spec(
        {
            "chapter_id": "ch-3",
            "context": {
                "selection": {
                    "document_id": "doc-9",
                    "path": "章节/第三章.md",
                    "fingerprint": "fp_abc",
                    "start": 4,
                    "end": 40,
                    "text": "被引用的正文绝不进清单",
                }
            },
        }
    )
    assert quoted["target_document_id"] == "doc-9"
    assert quoted["target_chapter_id"] == "ch-3"
    assert quoted["base_fingerprint"] == "fp_abc"
    assert quoted["source_manifest"] == {
        "source": "selection",
        "path": "章节/第三章.md",
        "start": 4,
        "end": 40,
    }


# ── HTTP facade ────────────────────────────────────────────────────────────


@pytest.fixture()
def client(monkeypatch, tmp_path):
    from backend.project_context import ProjectContextRegistry

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    monkeypatch.setitem(main.config["storage"], "plugins_dir", str(tmp_path / "plugins"))
    monkeypatch.setattr(
        main,
        "_project_contexts",
        ProjectContextRegistry(default_project_id=main._story_project_id),
    )
    with TestClient(main.app) as test_client:
        yield test_client


def _stage(client, *, text="第一章草稿", kind="assistant_answer", target=None):
    """Produce one staged artifact through the same store the service uses."""
    service = main.get_story_agent_service()
    project = main._story_project_id
    store = service._store(project)
    session = store.create_session()
    extra = {"target_document_id": target} if target else {}
    _turn, result = _finalize(store, session["id"], prompt="写", text=text, run_id=f"web-{kind}", kind=kind, **extra)
    return session["id"], result["artifact"]["artifact_id"]


def test_the_three_routes_answer_with_the_documented_shape(client):
    session_id, artifact_id = _stage(client)

    listed = client.get(f"/api/agent/sessions/{session_id}/artifacts?project_id={main._story_project_id}")
    assert listed.status_code == 200
    body = listed.json()
    assert set(body) >= {"artifacts", "next_cursor", "has_more"}
    assert "content" not in body["artifacts"][0]

    one = client.get(
        f"/api/agent/sessions/{session_id}/artifacts/{artifact_id}?project_id={main._story_project_id}"
    )
    assert one.status_code == 200
    assert one.json()["content"] == "第一章草稿"

    patched = client.patch(
        f"/api/agent/sessions/{session_id}/artifacts/{artifact_id}?project_id={main._story_project_id}",
        json={"expected_artifact_version": 1, "content": "作者改过", "target_document_id": "doc-9"},
    )
    assert patched.status_code == 200, patched.text
    revised = patched.json()
    assert revised["artifact_version"] == 2
    assert revised["content"] == "作者改过"
    assert revised["target_document_id"] == "doc-9"


def test_the_patch_route_answers_the_machine_readable_refusals(client):
    session_id, artifact_id = _stage(client)
    url = f"/api/agent/sessions/{session_id}/artifacts/{artifact_id}?project_id={main._story_project_id}"

    missing = client.patch(url, json={"content": "没有前置版本"})
    assert missing.status_code == 400
    assert missing.json()["detail"]["code"] == "precondition_required"

    stale = client.patch(url, json={"expected_artifact_version": 7, "content": "旧版本"})
    assert stale.status_code == 409
    assert stale.json()["detail"]["code"] == "precondition_failed"

    empty = client.patch(url, json={"expected_artifact_version": 1})
    assert empty.status_code == 400
    assert empty.json()["detail"]["code"] == "empty_patch"

    execution_state = client.patch(
        url, json={"expected_artifact_version": 1, "status": "running"}
    )
    assert execution_state.status_code == 400
    assert execution_state.json()["detail"]["code"] == "invalid_patch"


def test_reads_never_leak_model_history_and_another_session_is_the_same_404(client):
    session_id, artifact_id = _stage(client)
    other = main.get_story_agent_service().create_session(main._story_project_id)

    one = client.get(
        f"/api/agent/sessions/{session_id}/artifacts/{artifact_id}?project_id={main._story_project_id}"
    ).json()
    # DTO 排除原始模型历史与隐藏推理：成果只有身份、来源、绑定与正文。
    allowed = {
        "artifact_id", "project_id", "session_id", "turn_id", "attempt_id", "kind", "title",
        "artifact_version", "target_document_id", "target_chapter_id", "base_fingerprint",
        "content_ref", "content_sha256", "content_chars", "content", "source_manifest",
        "status", "incomplete", "applicable", "applied_operation_id", "created_at", "updated_at",
    }
    assert set(one) <= allowed, sorted(set(one) - allowed)

    cross_session = client.get(
        f"/api/agent/sessions/{other['id']}/artifacts/{artifact_id}?project_id={main._story_project_id}"
    )
    absent = client.get(
        f"/api/agent/sessions/{other['id']}/artifacts/agent_artifact_none?project_id={main._story_project_id}"
    )
    assert cross_session.status_code == absent.status_code == 404
    assert cross_session.json()["detail"] == absent.json()["detail"]
