"""T16: 把一份已审阅的成果写进它自己的目标 —— apply 服务。

契约 C-AR-11。交接表原文：「artifact apply 服务，复用授权与 operation；全文
diff/精修/应用 UI」，门禁「幂等写入、目标 CAS、精修后旧授权无效；不要求模型重抄
正文，不增加第二审批队列」。回滚/历史恢复不在此文件（属 T17 的「授权提交与历史恢
复贯通」），这里也不新建第二套 trash/restore。

被断言锁住的事实：
1. apply 只落一次：同一 `request_id` 连打两次只有一版正文、journal 只有一行。
2. 换了 `request_id` 的第二次也必须被目标 CAS 挡住（不是靠 id 去重兜底）。
3. 崩溃留下的 in-doubt 记入 journal 后，apply 回答 `outcome_unknown`，成果仍是
   `staged`，绝不自动重放。
4. 写盘抛错时不谎报已应用。
5. 正文与 `content_sha256` 不符即拒写（写进去的必须是作者看过的那一份）。
6. 精修（版本 +1）后旧版本 apply 失效；未绑定目标 / `incomplete` 不可应用；apply
   不接受正文、不接受改目标（要换目标请走修订）。
7. 目标 CAS 认的是调用方声明的 `target_version`（作者刚读到的那一版）：既不能因为它
   与成果基线不同就拒写，也不能因为它报错了就退回基线赌一次。
"""

import pytest
from fastapi.testclient import TestClient
from pathlib import Path
from uuid import uuid4

import backend.main as main
from backend.agent_service import AgentService
from backend.document_service import DocumentService
from backend.project_context import ProjectContextRegistry
from backend.story_state import StoryStateStore


def _services(tmp_path, project_id="alpha"):
    """One store, one notes root, two services over them — the production wiring."""
    story = StoryStateStore(tmp_path, project_id=project_id)
    service = AgentService(lambda _pid: story, lambda _pid: tmp_path)
    documents = DocumentService(store=story, notes_root=tmp_path)
    # The Agent side of the same project: `service._store(...)` is the AgentStore the
    # production code uses, so the tests cannot accidentally talk to a second database.
    return service, service._store(project_id), documents


def _staged(tmp_path, *, body="夜色压下来，她没有回头。", project_id="alpha", bind=True, **artifact):
    service, store, documents = _services(tmp_path, project_id)
    # One case may stage several artifacts in the same vault, and each needs its own
    # file and its own seed operation id: reusing either would make the second call a
    # replay of the first and quietly return someone else's result.
    token = uuid4().hex[:8]
    path = f"章节/第八章-{token}.md"
    written = documents.save_path(
        path, "旧正文", expected_fingerprint=None, if_absent=True, operation_id=f"op-seed-{token}"
    )
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="req-a", prompt="写")
    claimed = store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    spec = {"kind": "draft", "title": "第八章结尾"}
    if bind:
        spec["target_document_id"] = written["document_id"]
        spec["base_fingerprint"] = written["content_fingerprint"]
    spec.update(artifact)
    result = store.finalize_success(
        attempt_id=claimed["id"],
        assistant_text=body,
        result_history=[],
        worker_id="worker",
        lease_token=claimed["lease_token"],
        artifact=spec,
    )
    artifact_row = result["artifact"]
    return {
        "service": service,
        "store": store,
        "documents": documents,
        "session_id": session["id"],
        "artifact_id": artifact_row["artifact_id"],
        "version": artifact_row["artifact_version"],
        "target": written["document_id"],
        "path": path,
        "fingerprint": written["content_fingerprint"],
        "body": body,
    }


def _read(documents, path):
    return (documents.notes_root / path).read_text(encoding="utf-8")


def test_apply_writes_the_reviewed_text_once_and_marks_the_artifact_applied(tmp_path):
    ctx = _staged(tmp_path)
    outcome = ctx["service"].apply_artifact(
        "alpha",
        ctx["session_id"],
        ctx["artifact_id"],
        artifact_version=ctx["version"],
        request_id="op-apply-1",
        target_version=ctx["fingerprint"],
    )
    assert outcome["status"] == "applied"
    assert outcome["replayed"] is False
    assert _read(ctx["documents"], ctx["path"]) == ctx["body"]

    stored = ctx["store"].get_artifact(ctx["artifact_id"])
    assert stored["status"] == "applied"
    assert stored["applied_operation_id"] == "op-apply-1"
    assert stored["applied_result"] == {
        "operation_id": "op-apply-1",
        "document_id": ctx["target"],
        "path": ctx["path"],
        "content_fingerprint": outcome["content_fingerprint"],
        "chapter_id": None,
        "chapter_revision_id": None,
        "status": "applied",
        "replayed": False,
    }
    types = [event["type"] for event in ctx["store"].list_events(ctx["session_id"])]
    assert "artifact_applied" in types


def test_the_same_request_id_twice_lands_exactly_one_version_on_disk(tmp_path):
    ctx = _staged(tmp_path)
    args = dict(
        artifact_version=ctx["version"], request_id="op-apply-2", target_version=ctx["fingerprint"]
    )
    first = ctx["service"].apply_artifact("alpha", ctx["session_id"], ctx["artifact_id"], **args)
    second = ctx["service"].apply_artifact("alpha", ctx["session_id"], ctx["artifact_id"], **args)

    assert first["status"] == "applied" and first["replayed"] is False
    # 第二次仍是 applied，但必须显式说出它是重放，而不是再写一遍。
    assert second["status"] == "applied" and second["replayed"] is True
    assert _read(ctx["documents"], ctx["path"]) == ctx["body"]

    journal = ctx["documents"].operation_status("op-apply-2")
    assert journal["status"] == "applied"
    # 只有一行 journal：幂等靠 journal，而不是靠“再写一次也不会错”。
    assert ctx["store"].get_artifact(ctx["artifact_id"])["applied_operation_id"] == "op-apply-2"


def test_retry_after_document_commit_but_before_artifact_ack_does_not_append_twice(tmp_path, monkeypatch):
    ctx = _staged(tmp_path, source_manifest={"source": "chapter"})
    expected_text = "旧正文\n\n" + ctx["body"]

    def lose_ack(*_args, **_kwargs):
        raise RuntimeError("simulated process loss after document transaction")

    monkeypatch.setattr(ctx["store"], "mark_artifact_applied", lose_ack)
    with pytest.raises(RuntimeError, match="after document transaction"):
        ctx["service"].apply_artifact(
            "alpha",
            ctx["session_id"],
            ctx["artifact_id"],
            artifact_version=ctx["version"],
            request_id="op-lost-append-ack",
            target_version=ctx["fingerprint"],
        )

    assert _read(ctx["documents"], ctx["path"]) == expected_text
    journal = ctx["documents"].operation_status("op-lost-append-ack")
    assert journal["status"] == "applied"
    recorded = ctx["documents"].operation_result("op-lost-append-ack")
    assert recorded["_agent_artifact_apply"] == {
        "artifact_id": ctx["artifact_id"],
        "artifact_version": ctx["version"],
        "content_sha256": ctx["store"].get_artifact(ctx["artifact_id"])["content_sha256"],
        "target_document_id": ctx["target"],
        "expected_fingerprint": ctx["fingerprint"],
        "placement": "append",
    }
    assert "_agent_artifact_apply" not in journal
    assert ctx["store"].get_artifact(ctx["artifact_id"])["status"] == "staged"

    restarted = AgentService(
        lambda project_id: StoryStateStore(tmp_path, project_id=project_id),
        lambda _project_id: tmp_path,
    )
    replay = restarted.apply_artifact(
        "alpha",
        ctx["session_id"],
        ctx["artifact_id"],
        artifact_version=ctx["version"],
        request_id="op-lost-append-ack",
        target_version=ctx["fingerprint"],
    )

    assert replay["status"] == "applied"
    assert replay["replayed"] is True
    assert replay["artifact"]["status"] == "applied"
    assert replay["artifact"]["applied_operation_id"] == "op-lost-append-ack"
    assert _read(ctx["documents"], ctx["path"]) == expected_text


def test_corrupt_document_apply_receipt_requires_reconciliation_without_rewriting(tmp_path, monkeypatch):
    ctx = _staged(tmp_path, source_manifest={"source": "chapter"})
    expected_text = "旧正文\n\n" + ctx["body"]

    def lose_ack(*_args, **_kwargs):
        raise RuntimeError("simulated process loss after document transaction")

    monkeypatch.setattr(ctx["store"], "mark_artifact_applied", lose_ack)
    with pytest.raises(RuntimeError, match="after document transaction"):
        ctx["service"].apply_artifact(
            "alpha",
            ctx["session_id"],
            ctx["artifact_id"],
            artifact_version=ctx["version"],
            request_id="op-corrupt-apply-receipt",
            target_version=ctx["fingerprint"],
        )
    monkeypatch.undo()

    with ctx["documents"].store._connect() as connection:
        connection.execute(
            "UPDATE document_operations SET result_json = ? WHERE operation_id = ?",
            ("{corrupt", "op-corrupt-apply-receipt"),
        )

    restarted = AgentService(
        lambda project_id: StoryStateStore(tmp_path, project_id=project_id),
        lambda _project_id: tmp_path,
    )
    retry = restarted.apply_artifact(
        "alpha",
        ctx["session_id"],
        ctx["artifact_id"],
        artifact_version=ctx["version"],
        request_id="op-corrupt-apply-receipt",
        target_version=ctx["fingerprint"],
    )

    assert retry["status"] == "outcome_unknown"
    assert ctx["store"].get_artifact(ctx["artifact_id"])["status"] == "staged"
    assert ctx["documents"].operation_status("op-corrupt-apply-receipt")["status"] == "applied"
    assert _read(ctx["documents"], ctx["path"]) == expected_text


def test_a_new_request_id_cannot_write_the_same_target_twice(tmp_path):
    """Idempotency must not be the only thing standing between two applies.

    With a fresh operation id the CAS has to refuse: the file is no longer the version
    the reviewed text was written against.
    """
    ctx = _staged(tmp_path)
    ctx["service"].apply_artifact(
        "alpha",
        ctx["session_id"],
        ctx["artifact_id"],
        artifact_version=ctx["version"],
        request_id="op-apply-3",
        target_version=ctx["fingerprint"],
    )
    refused = ctx["service"].apply_artifact(
        "alpha",
        ctx["session_id"],
        ctx["artifact_id"],
        artifact_version=ctx["version"],
        request_id="op-apply-4",
        target_version=ctx["fingerprint"],
    )
    # 已应用的成果不是“再来一次”的入口：要再写必须精修出新版本。
    assert refused["status"] == "already_applied"
    assert _read(ctx["documents"], ctx["path"]) == ctx["body"]
    assert ctx["store"].get_artifact(ctx["artifact_id"])["applied_operation_id"] == "op-apply-3"


def test_a_target_changed_outside_is_stale_rather_than_overwritten(tmp_path):
    """The CAS has to work on the file, not only on the operation id."""
    ctx = _staged(tmp_path)
    moved = ctx["documents"].save(
        ctx["target"], "作者自己在编辑器里改了", expected_fingerprint=ctx["fingerprint"], operation_id="op-outside"
    )
    outcome = ctx["service"].apply_artifact(
        "alpha",
        ctx["session_id"],
        ctx["artifact_id"],
        artifact_version=ctx["version"],
        request_id="op-after-outside",
        target_version=ctx["fingerprint"],
    )
    assert outcome["status"] == "stale"
    assert _read(ctx["documents"], ctx["path"]) == "作者自己在编辑器里改了"
    assert ctx["store"].get_artifact(ctx["artifact_id"])["status"] == "staged"
    # 目标的新版本要能被下一次应用当作前置条件用上（作者据此重读）。
    assert moved["content_fingerprint"] != ctx["fingerprint"]


def test_the_target_version_the_author_read_is_the_one_that_counts(tmp_path):
    """CAS 的前置条件是「作者看到的那一版」，不是成果里顺手记下的那一版。

    作者重读目标后带的是新指纹；只看 `base_fingerprint` 的实现会把这条合法路径挡死，
    也会放走一条没有依据的声明 —— 两头都要钉住。
    """
    ctx = _staged(tmp_path)
    moved = ctx["documents"].save(
        ctx["target"], "作者改过了", expected_fingerprint=ctx["fingerprint"], operation_id="op-moved"
    )
    assert moved["content_fingerprint"] != ctx["fingerprint"]

    outcome = ctx["service"].apply_artifact(
        "alpha",
        ctx["session_id"],
        ctx["artifact_id"],
        artifact_version=ctx["version"],
        request_id="op-after-reread",
        target_version=moved["content_fingerprint"],
    )
    assert outcome["status"] == "applied"
    assert _read(ctx["documents"], ctx["path"]) == ctx["body"]
    assert ctx["store"].get_artifact(ctx["artifact_id"])["applied_operation_id"] == "op-after-reread"


def test_an_unverified_target_version_is_refused_even_when_the_base_matches(tmp_path):
    ctx = _staged(tmp_path)
    outcome = ctx["service"].apply_artifact(
        "alpha",
        ctx["session_id"],
        ctx["artifact_id"],
        artifact_version=ctx["version"],
        request_id="op-wrong-claim",
        target_version="fp-nobody-read-this",
    )
    # 声明错了就是错了：不能退回成果里记的基线去赌一次。
    assert outcome["status"] == "stale"
    assert _read(ctx["documents"], ctx["path"]) == "旧正文"
    assert ctx["store"].get_artifact(ctx["artifact_id"])["status"] == "staged"


def test_a_caller_that_declared_no_version_is_measured_against_the_stored_base(tmp_path):
    """不报版本 = 用成果落地时记的那一版作前置条件，而不是放弃 CAS。"""
    quiet = _staged(tmp_path)
    applied = quiet["service"].apply_artifact(
        "alpha",
        quiet["session_id"],
        quiet["artifact_id"],
        artifact_version=quiet["version"],
        request_id="op-no-version",
    )
    assert applied["status"] == "applied"
    assert _read(quiet["documents"], quiet["path"]) == quiet["body"]

    moved = _staged(tmp_path)
    moved["documents"].save(
        moved["target"], "别人改的", expected_fingerprint=moved["fingerprint"], operation_id="op-moved-away"
    )
    refused = moved["service"].apply_artifact(
        "alpha",
        moved["session_id"],
        moved["artifact_id"],
        artifact_version=moved["version"],
        request_id="op-no-version-too",
    )
    assert refused["status"] == "stale"
    assert _read(moved["documents"], moved["path"]) == "别人改的"


def test_a_crashed_attempt_stays_unknown_and_writes_nothing_by_itself(tmp_path):
    ctx = _staged(tmp_path)
    # The exact state a killed process leaves: a journal row that never finished.
    args_hash = ctx["documents"]._operation_args_fingerprint(
        {
            "path": ctx["path"],
            "document_id": ctx["target"],
            "content": ctx["body"],
            "expected_fingerprint": ctx["fingerprint"],
            "if_absent": False,
            "expected_revision_id": None,
            "expected_updated_at": None,
            "author": "agent",
            "chapter_changes": {},
            "chapter_create": {},
        }
    )
    ctx["documents"].documents.begin_operation(
        "op-crashed", document_id=ctx["target"], path=ctx["path"], kind="save", args_hash=args_hash
    )
    outcome = ctx["service"].apply_artifact(
        "alpha",
        ctx["session_id"],
        ctx["artifact_id"],
        artifact_version=ctx["version"],
        request_id="op-crashed",
        target_version=ctx["fingerprint"],
    )
    assert outcome["status"] == "outcome_unknown"
    assert ctx["store"].get_artifact(ctx["artifact_id"])["status"] == "staged"
    assert ctx["store"].get_artifact(ctx["artifact_id"])["applied_operation_id"] is None
    # 未确认就是未确认：磁盘上仍是旧正文。
    assert _read(ctx["documents"], ctx["path"]) == "旧正文"


def test_a_failing_write_is_never_reported_as_applied(tmp_path, monkeypatch):
    ctx = _staged(tmp_path)
    monkeypatch.setattr(
        DocumentService,
        "_atomic_write",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("disk gone")),
    )
    with pytest.raises(OSError):
        ctx["service"].apply_artifact(
            "alpha",
            ctx["session_id"],
            ctx["artifact_id"],
            artifact_version=ctx["version"],
            request_id="op-io-fail",
            target_version=ctx["fingerprint"],
        )
    stored = ctx["store"].get_artifact(ctx["artifact_id"])
    assert stored["status"] == "staged"
    assert stored["applied_operation_id"] is None
    journal = ctx["documents"].operation_status("op-io-fail")
    assert journal["status"] == "outcome_unknown"


def test_a_body_that_no_longer_matches_its_digest_is_refused(tmp_path):
    """What got reviewed must be what gets written — byte for byte."""
    ctx = _staged(tmp_path)
    with ctx["store"]._connect() as connection:
        connection.execute(
            "UPDATE agent_v2_artifacts SET content_text = ? WHERE artifact_id = ?",
            ("被人从库里换过的正文", ctx["artifact_id"]),
        )
    outcome = ctx["service"].apply_artifact(
        "alpha",
        ctx["session_id"],
        ctx["artifact_id"],
        artifact_version=ctx["version"],
        request_id="op-tampered",
        target_version=ctx["fingerprint"],
    )
    assert outcome["status"] == "integrity"
    assert _read(ctx["documents"], ctx["path"]) == "旧正文"


def test_revising_the_artifact_invalidates_the_older_version_apply(tmp_path):
    ctx = _staged(tmp_path)
    ctx["store"].revise_artifact(
        ctx["artifact_id"],
        expected_artifact_version=ctx["version"],
        patch={"content": "作者精修后的正文"},
    )
    stale = ctx["service"].apply_artifact(
        "alpha",
        ctx["session_id"],
        ctx["artifact_id"],
        artifact_version=ctx["version"],
        request_id="op-old-version",
        target_version=ctx["fingerprint"],
    )
    assert stale["status"] == "stale_version"
    assert _read(ctx["documents"], ctx["path"]) == "旧正文"

    fresh = ctx["service"].apply_artifact(
        "alpha",
        ctx["session_id"],
        ctx["artifact_id"],
        artifact_version=2,
        request_id="op-new-version",
        # 精修之后旧的 base_fingerprint 仍是目标的版本；这里显式给出作者看到的目标版本。
        target_version=ctx["fingerprint"],
    )
    assert fresh["status"] == "applied"
    assert _read(ctx["documents"], ctx["path"]) == "作者精修后的正文"


def test_unbound_incomplete_and_already_applied_artifacts_are_refused(tmp_path):
    loose = _staged(tmp_path, bind=False)
    refused = loose["service"].apply_artifact(
        "alpha",
        loose["session_id"],
        loose["artifact_id"],
        artifact_version=loose["version"],
        request_id="op-no-target",
        target_version=loose["fingerprint"],
    )
    assert refused["status"] == "awaiting_target"

    half = _staged(tmp_path)
    with half["store"]._connect() as connection:
        connection.execute(
            "UPDATE agent_v2_artifacts SET incomplete = 1 WHERE artifact_id = ?",
            (half["artifact_id"],),
        )
    assert (
        half["service"].apply_artifact(
            "alpha",
            half["session_id"],
            half["artifact_id"],
            artifact_version=half["version"],
            request_id="op-incomplete",
            target_version=half["fingerprint"],
        )["status"]
        == "incomplete"
    )

    done = _staged(tmp_path)
    first = done["service"].apply_artifact(
        "alpha",
        done["session_id"],
        done["artifact_id"],
        artifact_version=done["version"],
        request_id="op-once",
        target_version=done["fingerprint"],
    )
    assert first["status"] == "applied"
    again = done["service"].apply_artifact(
        "alpha",
        done["session_id"],
        done["artifact_id"],
        artifact_version=done["version"],
        request_id="op-twice-different-id",
        target_version=done["fingerprint"],
    )
    assert again["status"] == "already_applied"
    # 已应用的成果不会因为多点一次就被重写。
    assert _read(done["documents"], done["path"]) == done["body"]


def test_apply_never_writes_into_another_project_or_session(tmp_path):
    ctx = _staged(tmp_path, project_id="alpha")
    other_service, other_store, other_docs = _services(tmp_path / "beta", "beta")
    with pytest.raises(KeyError):
        other_service.apply_artifact(
            "beta",
            ctx["session_id"],
            ctx["artifact_id"],
            artifact_version=ctx["version"],
            request_id="op-cross",
            target_version=ctx["fingerprint"],
        )
    # 目标文档在 beta 项目里不存在，跨项目写必须落在别处之外。
    assert (tmp_path / "beta" / ctx["path"]).exists() is False
    assert ctx["store"].get_artifact(ctx["artifact_id"])["status"] == "staged"


# ── HTTP facade ────────────────────────────────────────────────────────────


@pytest.fixture()
def env(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    monkeypatch.setitem(main.config["storage"], "plugins_dir", str(tmp_path / "plugins"))
    monkeypatch.setattr(
        main,
        "_project_contexts",
        ProjectContextRegistry(default_project_id=main._story_project_id),
    )
    with TestClient(main.app) as test_client:
        yield test_client, tmp_path


def test_the_apply_route_answers_the_documented_controlled_outcomes(env):
    client, vault = env
    ctx = _staged(vault, project_id=main._story_project_id)
    url = (
        f"/api/agent/sessions/{ctx['session_id']}/artifacts/{ctx['artifact_id']}/apply"
        f"?project_id={main._story_project_id}"
    )

    missing = client.post(url, json={"artifact_version": ctx["version"]})
    assert missing.status_code == 400
    assert missing.json()["detail"]["code"] == "precondition_required"

    # 请求体里没有正文、没有 provider 配置、没有工具名：模型不必重抄，也无法绕过授权。
    smuggled = client.post(url, json={"request_id": "x", "content": "偷偷塞进来的正文"})
    assert smuggled.status_code == 400
    assert smuggled.json()["detail"]["code"] == "invalid_patch"

    # 预览走 GET，且必须带作者看到的成果版本；它不改磁盘也不消耗幂等凭据。
    preview_url = (
        f"/api/agent/sessions/{ctx['session_id']}/artifacts/{ctx['artifact_id']}/apply-preview"
    )
    missing_version = client.get(preview_url, params={"project_id": main._story_project_id})
    assert missing_version.status_code == 400
    assert missing_version.json()["detail"]["code"] == "precondition_required"

    ready = client.get(
        preview_url,
        params={
            "project_id": main._story_project_id,
            "artifact_version": ctx["version"],
            "target_version": ctx["fingerprint"],
        },
    )
    assert ready.status_code == 200, ready.text
    assert ready.json()["status"] == "ready"
    assert ready.json()["placement"] == "replace"
    assert ready.json()["written_text"] == ctx["body"]
    assert ready.json()["artifact"]["artifact_id"] == ctx["artifact_id"]
    assert ready.json()["artifact"].get("content") is None
    assert (vault / ctx["path"]).read_text(encoding="utf-8") == "旧正文"

    ok = client.post(
        url,
        json={
            "artifact_version": ctx["version"],
            "request_id": "op-web-1",
            "target_version": ctx["fingerprint"],
        },
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["status"] == "applied"
    assert (vault / ctx["path"]).read_text(encoding="utf-8") == ctx["body"]

    stale = client.post(
        url,
        json={
            "artifact_version": ctx["version"],
            "request_id": "op-web-2",
            "target_version": ctx["fingerprint"],
        },
    )
    assert stale.status_code == 409
    assert stale.json()["status"] == "already_applied"

    absent = client.post(
        "/api/agent/sessions/agent_session_none/artifacts/agent_artifact_none/apply"
        f"?project_id={main._story_project_id}",
        json={"artifact_version": 1, "request_id": "op-web-3", "target_version": "fp"},
    )
    assert absent.status_code == 404


def test_the_client_names_exactly_the_statuses_the_service_can_answer():
    """跨层看守：服务端能答出的 status 集合，必须与客户端认识的集合逐字相同。

    起因是 `bad_placement`（C-AR-12 的落点拒绝）：后端会答，客户端的 `APPLY_STATUSES`
    漏了它，于是作者看到的是一条「结果未确认」——而服务器其实已经明确答过一次
    「不会写」。两边各抄一份清单迟早再次走偏，所以这里让 python 一侧同时读**服务代码**
    与**前端源码**：装配点里以 `status` 为键出现的字面量集合，必须等于 `agent/artifacts.ts` 里那份
    清单（`ready` 是预览通道的专属答案，客户端另有类型，不参与本条）。
    """

    import ast
    import re

    root = Path(__file__).resolve().parents[1]
    tree = ast.parse((root / "backend" / "agent_service_artifacts.py").read_text(encoding="utf-8"))
    emitted: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef) or node.name not in {"apply_artifact", "_plan_artifact_write"}:
            continue
        for sub in ast.walk(node):
            values: list[ast.expr] = []
            if isinstance(sub, ast.keyword) and sub.arg == "status":
                values = [sub.value]
            elif isinstance(sub, ast.Dict):
                values = [
                    value
                    for key, value in zip(sub.keys, sub.values)
                    if isinstance(key, ast.Constant) and key.value == "status" and value is not None
                ]
            for value in values:
                emitted |= {
                    literal.value
                    for literal in ast.walk(value)
                    if isinstance(literal, ast.Constant) and isinstance(literal.value, str)
                }

    client = (root / "frontend" / "src" / "services" / "agent" / "artifacts.ts").read_text(encoding="utf-8")
    listed = re.search(r"const APPLY_STATUSES: readonly string\[\] = \[(.*?)\];", client, re.S)
    assert listed is not None, "APPLY_STATUSES 清单不见了，客户端会把所有答案当成「未认识」"
    known = set(re.findall(r"'([a-z_]+)'", listed.group(1)))

    assert emitted - {"ready"} == known, (
        f"服务端多出：{sorted(emitted - known - {'ready'})}；客户端多出：{sorted(known - emitted)}"
    )
