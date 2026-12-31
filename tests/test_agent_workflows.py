"""T17 第 1 步：让「应用成果」真的落到章节正文该去的位置。

两份探测都是先写红再修的黑盒断言，它们各自锁住一条已经存在但从未被链路证明的性质：

1. **选段成果不得覆盖整篇文档**。局部重写的成果正文只是被引用的那一段，而文件的其余部分
   必须原样留下。落点取自成果自己的 `source_manifest`（作者引用过的区间），并且只有当目标
   仍是作者看到的那一版时才允许按偏移写进去 —— 否则区间指向的是别处的文字。
2. **改一章的正文必须留版本痕迹**。主计划 §「章节」行要求「阻止 notes/patch 绕过章节版本」，
   而 `chapter_write_requires_revision` 守卫此前只存在于三条路由里（`main.py:2332`、`:4237`、
   `:4490`、`:4621`），`DocumentService._conditional_write` 本身不认章节：任何直接调用服务的
   写路径（含 T16 的 apply）都能改开一章而不新增 `chapter_revisions` 行。收进服务层之后，
   链条由写入者自己接上（并发提交被 store 的原子 CAS 拒掉并回滚本次写），声明了旧 revision
   的调用直接冲突。
"""

import sys
from pathlib import Path
from uuid import uuid4

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))

from conftest import submitted_turn, wait_for_submitted_turn
from backend.agent_service import AgentService  # noqa: E402
from backend.document_service import DocumentService  # noqa: E402
from backend.project_context import ProjectContextRegistry  # noqa: E402
from backend.story_documents import ChapterDocumentAdapter, content_fingerprint  # noqa: E402
from backend.story_state import StoryStateStore, StoryStateError  # noqa: E402
from core_script import core_script  # noqa: E402

CHAPTER_TEXT = "第一章的开头。\n" + "原有正文段落。\n" * 12
PASSAGE = "原有正文段落。\n"
REWRITTEN = "重写后的段落。"


def _services(tmp_path, project_id="alpha", notes_root=None):
    """One store, one notes root, two services over them — the production wiring."""
    store = StoryStateStore(tmp_path, project_id=project_id)
    root = tmp_path if notes_root is None else notes_root
    return AgentService(lambda _pid: store, lambda _pid: root), store, DocumentService(store=store, notes_root=root)


def _seed_document(documents, path, text):
    return documents.save_path(
        path, text, expected_fingerprint=None, if_absent=True, operation_id=f"seed-{uuid4().hex[:8]}"
    )


def _prepared_context(service, project_id, session_id, content, context, *, target_selection=None):
    request_context = {**dict(context), "query": content}
    if target_selection is not None:
        request_context["target_selection"] = dict(target_selection)
    preview = service.preview_context(project_id, session_id, context=request_context)
    return {
        **request_context,
        "context_preparation_id": preview["preparation_id"],
        "context_fingerprint": preview["fingerprint"],
    }


def _stage(service, *, body, target, manifest, project_id="alpha", title="改后段落"):
    """Stage a target-bound artifact the way a finished turn does."""
    store = service._store(project_id)
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id=f"req-{uuid4().hex[:8]}", prompt="改这一段")
    claimed = store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    result = store.finalize_success(
        attempt_id=claimed["id"],
        assistant_text=body,
        result_history=[],
        worker_id="worker",
        lease_token=claimed["lease_token"],
        artifact={
            "kind": "draft",
            "title": title,
            "target_document_id": target["document_id"],
            "base_fingerprint": target["content_fingerprint"],
            "source_manifest": manifest,
        },
    )
    return {
        "session_id": session["id"],
        "artifact_id": result["artifact"]["artifact_id"],
        "version": result["artifact"]["artifact_version"],
        "fingerprint": target["content_fingerprint"],
    }


def _apply(ctx, service, *, request_id, target_version=None):
    return service.apply_artifact(
        "alpha",
        ctx["session_id"],
        ctx["artifact_id"],
        artifact_version=ctx["version"],
        request_id=request_id,
        target_version=ctx["fingerprint"] if target_version is None else target_version,
    )


def _run(coro):
    import asyncio

    return asyncio.run(coro)


def _artifact(service, artifact_id):
    """Artifact rows belong to the Agent store, not the story store."""
    return service._store("alpha").get_artifact(artifact_id)


def _selection_manifest(path, start, end):
    return {"source": "selection", "path": path, "start": start, "end": end}


def test_a_quoted_passage_is_written_back_in_place(tmp_path):
    """局部重写：只替换作者引用过的那一段，其余一字不动。"""
    service, store, documents = _services(tmp_path)
    written = _seed_document(documents, "章节/第一章.md", CHAPTER_TEXT)
    start = CHAPTER_TEXT.index(PASSAGE)
    ctx = _stage(
        service,
        body=REWRITTEN,
        target=written,
        manifest=_selection_manifest("章节/第一章.md", start, start + len(PASSAGE)),
    )

    assert _apply(ctx, service, request_id="op-splice")["status"] == "applied"
    after = (documents.notes_root / "章节/第一章.md").read_text(encoding="utf-8")
    # A whole-file overwrite would also report `applied` — and delete twelve paragraphs.
    assert after == CHAPTER_TEXT[:start] + REWRITTEN + CHAPTER_TEXT[start + len(PASSAGE) :]
    assert after.startswith("第一章的开头。\n")
    assert after.count("原有正文段落。") == CHAPTER_TEXT.count("原有正文段落。") - 1


def test_a_splice_refuses_a_target_that_is_not_the_one_the_author_read(tmp_path):
    """偏移属于作者看到的那一版：目标变了就不能照旧坐标下刀。"""
    service, store, documents = _services(tmp_path)
    written = _seed_document(documents, "章节/第一章.md", CHAPTER_TEXT)
    start = CHAPTER_TEXT.index(PASSAGE)
    ctx = _stage(
        service,
        body=REWRITTEN,
        target=written,
        manifest=_selection_manifest("章节/第一章.md", start, start + len(PASSAGE)),
    )
    moved = documents.save(
        written["document_id"],
        "别人加的开头\n" + CHAPTER_TEXT,
        expected_fingerprint=written["content_fingerprint"],
        operation_id="op-outside",
    )

    refused = _apply(ctx, service, request_id="op-splice-stale", target_version=moved["content_fingerprint"])
    assert refused["status"] == "stale"
    assert "引用" in refused["detail"]
    assert (documents.notes_root / "章节/第一章.md").read_text(encoding="utf-8") == "别人加的开头\n" + CHAPTER_TEXT
    assert _artifact(service, ctx["artifact_id"])["status"] == "staged"


def test_an_unusable_selection_range_is_refused_rather_than_guessed(tmp_path):
    """区间残缺或越界的成果不可应用，而不是退化成「猜一个位置写」。"""
    service, store, documents = _services(tmp_path)
    written = _seed_document(documents, "章节/第一章.md", CHAPTER_TEXT)
    ctx = _stage(
        service,
        body=REWRITTEN,
        target=written,
        manifest={"source": "selection", "path": "章节/第一章.md", "start": 999999, "end": 1000000},
    )

    outcome = _apply(ctx, service, request_id="op-splice-out-of-range")
    assert outcome["status"] == "bad_placement"
    assert (documents.notes_root / "章节/第一章.md").read_text(encoding="utf-8") == CHAPTER_TEXT
    assert _artifact(service, ctx["artifact_id"])["status"] == "staged"

    # Same for a selection with no usable coordinates at all.
    loose = _stage(
        service,
        body=REWRITTEN,
        target=written,
        manifest={"source": "selection", "path": "章节/第一章.md"},
    )
    assert _apply(loose, service, request_id="op-splice-no-coords")["status"] == "bad_placement"


def test_writing_a_chapter_body_records_a_revision(tmp_path):
    """章节正文被改写必须留下 `chapter_revisions`，否则章节版本被绕过。"""
    root = tmp_path / "alpha"
    root.mkdir(parents=True, exist_ok=True)
    service, store, documents = _services(tmp_path, notes_root=root)
    written = _seed_document(documents, "第一章.md", CHAPTER_TEXT)
    chapter = store.create_chapter(
        note_path="第一章.md",
        title="第一章",
        content_hash=content_fingerprint(CHAPTER_TEXT),
        content_length=len(CHAPTER_TEXT),
    )
    ctx = _stage(service, body=REWRITTEN, target=written, manifest={"source": "document"})
    before = store.list_chapter_revisions(chapter["id"])

    outcome = _apply(ctx, service, request_id="op-chapter-apply")
    assert outcome["status"] == "applied", outcome
    after = store.list_chapter_revisions(chapter["id"])
    added = [row for row in after if row["id"] not in {item["id"] for item in before}]
    assert len(added) == 1
    assert added[0]["content_hash"] == content_fingerprint(REWRITTEN)
    # 历史里要分得清这一版是谁写的：作者手改与 Agent 应用不能混成同一个来源。
    assert added[0]["author"] == "agent"
    assert store.get_chapter(chapter["id"])["current_revision_id"] == added[0]["id"]
    # The chapter adapter must agree with the file it reads.
    assert ChapterDocumentAdapter(root, store).get(chapter["id"])["content"] == REWRITTEN


def test_a_rejected_chapter_chain_restores_our_own_write(tmp_path, monkeypatch):
    """链条被并发提交抢下时，回滚只针对「还是我们写的那一版」，不留半章。"""
    root = tmp_path / "alpha"
    root.mkdir(parents=True, exist_ok=True)
    service, store, documents = _services(tmp_path, notes_root=root)
    written = _seed_document(documents, "c.md", CHAPTER_TEXT)
    store.create_chapter(
        note_path="c.md",
        title="第一章",
        content_hash=content_fingerprint(CHAPTER_TEXT),
        content_length=len(CHAPTER_TEXT),
    )
    ctx = _stage(service, body=REWRITTEN, target=written, manifest={"source": "document"})
    def racing_update(*args, **kwargs):
        # 我们写盘之后、记账之前，另一个人提交了 —— store 的原子 CAS 这一枪拒了。
        raise StoryStateError("revision conflict: chapter changed before it was saved")

    monkeypatch.setattr(store, "update_chapter", racing_update)
    outcome = service.apply_artifact(
        "alpha",
        ctx["session_id"],
        ctx["artifact_id"],
        artifact_version=ctx["version"],
        request_id="op-raced",
        target_version=ctx["fingerprint"],
    )
    assert outcome["status"] == "stale"
    assert (root / "c.md").read_text(encoding="utf-8") == CHAPTER_TEXT
    assert documents.operation_status("op-raced")["status"] == "failed"
    assert _artifact(service, ctx["artifact_id"])["status"] == "staged"


def test_a_rollback_never_eats_a_commit_that_landed_after_our_write(tmp_path, monkeypatch):
    """磁盘上已经不是我们写的字节时，回滚必须停手（审计 F05 的同一课）。"""
    root = tmp_path / "alpha"
    root.mkdir(parents=True, exist_ok=True)
    service, store, documents = _services(tmp_path, notes_root=root)
    written = _seed_document(documents, "c.md", CHAPTER_TEXT)
    store.create_chapter(
        note_path="c.md",
        title="第一章",
        content_hash=content_fingerprint(CHAPTER_TEXT),
        content_length=len(CHAPTER_TEXT),
    )
    ctx = _stage(service, body=REWRITTEN, target=written, manifest={"source": "document"})
    theirs = "并发提交的另一版正文\n"

    def racing_update(*args, **kwargs):
        (root / "c.md").write_text(theirs, encoding="utf-8")
        raise StoryStateError("revision conflict: chapter changed before it was saved")

    monkeypatch.setattr(store, "update_chapter", racing_update)
    outcome = service.apply_artifact(
        "alpha",
        ctx["session_id"],
        ctx["artifact_id"],
        artifact_version=ctx["version"],
        request_id="op-raced-theirs",
        target_version=ctx["fingerprint"],
    )
    assert outcome["status"] == "stale"
    assert (root / "c.md").read_text(encoding="utf-8") == theirs


def test_a_preview_shows_the_exact_text_and_never_writes(tmp_path):
    """预览与写入共用一个算法：作者看到的就是会落盘的那一版，而磁盘不动。"""
    service, store, documents = _services(tmp_path)
    written = _seed_document(documents, "章节/第一章.md", CHAPTER_TEXT)
    start = CHAPTER_TEXT.index(PASSAGE)
    ctx = _stage(
        service,
        body=REWRITTEN,
        target=written,
        manifest=_selection_manifest("章节/第一章.md", start, start + len(PASSAGE)),
    )

    plan = service.preview_artifact_apply(
        "alpha",
        ctx["session_id"],
        ctx["artifact_id"],
        artifact_version=ctx["version"],
        target_version=ctx["fingerprint"],
    )
    assert plan["status"] == "ready"
    assert plan["placement"] == "splice"
    assert plan["written_text"] == CHAPTER_TEXT[:start] + REWRITTEN + CHAPTER_TEXT[start + len(PASSAGE) :]
    assert plan["target_version"] == ctx["fingerprint"]
    assert (documents.notes_root / "章节/第一章.md").read_text(encoding="utf-8") == CHAPTER_TEXT
    assert _artifact(service, ctx["artifact_id"])["status"] == "staged"
    # 预览不消耗任何幂等凭据：同一个请求号随后仍然只落一次。
    assert _apply(ctx, service, request_id="op-after-preview")["status"] == "applied"


def test_a_preview_answers_the_refusal_the_write_would_answer(tmp_path):
    service, store, documents = _services(tmp_path)
    written = _seed_document(documents, "章节/第一章.md", CHAPTER_TEXT)
    start = CHAPTER_TEXT.index(PASSAGE)
    ctx = _stage(
        service,
        body=REWRITTEN,
        target=written,
        manifest=_selection_manifest("章节/第一章.md", start, start + len(PASSAGE)),
    )
    moved = documents.save(
        written["document_id"],
        "别人加的开头\n" + CHAPTER_TEXT,
        expected_fingerprint=written["content_fingerprint"],
        operation_id="op-outside-first",
    )

    plan = service.preview_artifact_apply(
        "alpha",
        ctx["session_id"],
        ctx["artifact_id"],
        artifact_version=ctx["version"],
        target_version=moved["content_fingerprint"],
    )
    assert plan["status"] == "stale"
    assert "引用" in plan["detail"]
    written_out = _apply(ctx, service, request_id="op-after-refused-preview", target_version=moved["content_fingerprint"])
    assert written_out["status"] == plan["status"]
    assert written_out["detail"] == plan["detail"]


def test_previewing_an_applied_artifact_reports_the_row_rather_than_replaying(tmp_path):
    service, store, documents = _services(tmp_path)
    written = _seed_document(documents, "章节/第一章.md", CHAPTER_TEXT)
    ctx = _stage(service, body=REWRITTEN, target=written, manifest={"source": "document"})
    assert _apply(ctx, service, request_id="op-then-preview")["status"] == "applied"
    after = (documents.notes_root / "章节/第一章.md").read_text(encoding="utf-8")

    plan = service.preview_artifact_apply(
        "alpha",
        ctx["session_id"],
        ctx["artifact_id"],
        artifact_version=ctx["version"],
        target_version=documents.current_fingerprint(written["document_id"]),
    )
    assert plan["status"] == "already_applied"
    assert plan["operation_id"] == "op-then-preview"
    assert "written_text" not in plan
    assert (documents.notes_root / "章节/第一章.md").read_text(encoding="utf-8") == after


def test_a_real_turn_stages_the_reviewable_artifact_and_it_splices(tmp_path):
    """从「发任务」到「按落点改文件」全程走服务，不往数据库里手插东西。

    这条用例同时更正 T15/T16 记的一句「端到端需要可用模型服务」：注入一条脚本流
    （`core_script` + `stream_fn_factory`，P09 起这就是默认引擎的模型面）就能把一次真回合
    跑到底，所以「成功回合会暂存成果」今天就能在 Python 层证明；真 provider 的 canary
    是另一件事，记在 §8 验收 4。
    """
    import asyncio

    store = StoryStateStore(tmp_path, project_id="alpha")
    root = tmp_path / "alpha"
    root.mkdir(parents=True, exist_ok=True)
    service = AgentService(
        lambda _pid: store,
        lambda _pid: root,
        stream_fn_factory=lambda **_kw: core_script(output_text=REWRITTEN),
    )
    documents = DocumentService(store=store, notes_root=root)
    written = _seed_document(documents, "第一章.md", CHAPTER_TEXT)
    start = CHAPTER_TEXT.index(PASSAGE)

    async def exercise():
        session = service.create_session("alpha")
        context = _prepared_context(
            service,
            "alpha",
            session["id"],
            "把这一段改紧一点",
            {
                "workflow": "rewrite_selection",
                "selection": {
                    "document_id": written["document_id"],
                    "path": "第一章.md",
                    "fingerprint": written["content_fingerprint"],
                    "start": start,
                    "end": start + len(PASSAGE),
                    "text": PASSAGE,
                },
            },
        )
        await service.submit_message(
            "alpha",
            session["id"],
            request_id="req-e2e",
            content="把这一段改紧一点",
            provider="fake",
            context=context,
        )
        for _ in range(600):
            turn = service.timeline("alpha", session["id"])["turns"][0]
            if turn["status"] in {"succeeded", "failed", "canceled", "outcome_unknown"}:
                return session["id"], turn
            await asyncio.sleep(0.01)
        raise AssertionError("回合没有在预期时间内进入终态")

    session_id, turn = _run(exercise())
    assert turn["status"] == "succeeded", turn

    staged = service.list_artifacts("alpha", session_id)["artifacts"]
    assert [item["kind"] for item in staged] == ["passage_rewrite"]
    artifact = staged[0]
    assert artifact["target_document_id"] == written["document_id"]
    assert artifact["base_fingerprint"] == written["content_fingerprint"]
    assert artifact["source_manifest"]["source"] == "selection"
    assert artifact["source_manifest"]["start"] == start
    assert artifact["applicable"] is True
    assert artifact["incomplete"] is False
    # 回合里存的答案与成果存的是同一份字节：不存在「两个正文」。
    assert service.get_artifact("alpha", session_id, artifact["artifact_id"])["content"] == REWRITTEN

    applied = service.apply_artifact(
        "alpha",
        session_id,
        artifact["artifact_id"],
        artifact_version=artifact["artifact_version"],
        request_id="op-e2e-apply",
        target_version=written["content_fingerprint"],
    )
    assert applied["status"] == "applied"
    assert applied["placement"] == "splice"
    after = (root / "第一章.md").read_text(encoding="utf-8")
    assert after == CHAPTER_TEXT[:start] + REWRITTEN + CHAPTER_TEXT[start + len(PASSAGE) :]


def _real_turn(tmp_path, *, content="写", workflow=None, selection=None, chapter_id=None, answer=REWRITTEN, project_id="alpha"):
    """One real turn through the service with an injected model (no hand-inserted rows)."""
    import asyncio

    root = tmp_path / project_id
    root.mkdir(parents=True, exist_ok=True)
    store = StoryStateStore(tmp_path, project_id=project_id)
    service = AgentService(
        lambda _pid: store,
        lambda _pid: root,
        stream_fn_factory=lambda **_kw: core_script(output_text=answer),
    )

    async def exercise():
        context: dict = {}
        if selection is not None:
            context["selection"] = dict(selection)
        if workflow:
            context["workflow"] = workflow
        session = service.create_session(project_id, chapter_id=chapter_id)
        if context:
            context = _prepared_context(service, project_id, session["id"], content, context)
        if workflow == "continue_chapter":
            from plot_support import reviewed_chapter
            await reviewed_chapter(service, project_id, session["id"], chapter_id)
        else:
            await service.submit_message(
                project_id,
                session["id"],
                request_id=f"req-{uuid4().hex[:8]}",
                content=content,
                provider="fake",
                context=context or None,
            )
        for _ in range(600):
            turn = service.timeline(project_id, session["id"])["turns"][0]
            if turn["status"] in {"succeeded", "failed", "canceled", "outcome_unknown"}:
                return session["id"], turn
            await asyncio.sleep(0.01)
        raise AssertionError("回合没有在预期时间内进入终态")

    session_id, turn = _run(exercise())
    assert turn["status"] == "succeeded", turn
    return service, store, root, session_id, service.list_artifacts(project_id, session_id)["artifacts"]


def test_an_ordinary_answer_is_not_staged_as_a_review_artifact(tmp_path):
    service, _store, _root, session_id, staged = _real_turn(
        tmp_path,
        content="请解释这一段的人物关系。",
        answer="他们的关系仍然处于试探阶段。",
    )

    assert staged == []
    turn = service.timeline("alpha", session_id)["turns"][0]
    assert turn["assistant_text"] == "他们的关系仍然处于试探阶段。"


def test_continue_chapter_produces_an_appended_continuation(tmp_path):
    """续写本章：成果绑定到章节的文件，应用时只往后接，绝不替换整章。"""
    store = StoryStateStore(tmp_path, project_id="alpha")
    root = tmp_path / "alpha"
    root.mkdir(parents=True, exist_ok=True)
    (root / "第二章.md").write_text(CHAPTER_TEXT, encoding="utf-8")
    chapter = store.create_chapter(
        note_path="第二章.md",
        title="第二章",
        content_hash=content_fingerprint(CHAPTER_TEXT),
        content_length=len(CHAPTER_TEXT),
    )
    service, _unused, notes_root, session_id, staged = _real_turn(
        tmp_path,
        content="接着往下写",
        workflow="continue_chapter",
        chapter_id=chapter["id"],
        answer="新写的一段。\n",
    )
    assert [item["kind"] for item in staged] == ["chapter_continuation"]
    artifact = staged[0]
    assert artifact["target_chapter_id"] == chapter["id"]
    assert artifact["source_manifest"]["source"] == "chapter"
    assert artifact["applicable"] is True

    outcome = service.apply_artifact(
        "alpha",
        session_id,
        artifact["artifact_id"],
        artifact_version=artifact["artifact_version"],
        request_id="op-continue-apply",
    )
    assert outcome["status"] == "applied", outcome
    assert outcome["placement"] == "append"
    after = (notes_root / "第二章.md").read_text(encoding="utf-8")
    assert after.startswith(CHAPTER_TEXT.rstrip("\n"))
    assert after.endswith("新写的一段。\n")
    assert len(store.list_chapter_revisions(chapter["id"])) == 2


def test_explicit_target_chapter_overrides_the_session_chapter_for_artifact_destination(tmp_path):
    import asyncio

    store = StoryStateStore(tmp_path, project_id="alpha")
    root = tmp_path / "alpha"
    root.mkdir(parents=True, exist_ok=True)
    (root / "当前章.md").write_text(CHAPTER_TEXT, encoding="utf-8")
    (root / "目标章.md").write_text("目标章原文。\n", encoding="utf-8")
    current = store.create_chapter(
        note_path="当前章.md", title="当前章", content_hash=content_fingerprint(CHAPTER_TEXT),
        content_length=len(CHAPTER_TEXT),
    )
    target_text = "目标章原文。\n"
    target = store.create_chapter(
        note_path="目标章.md", title="目标章", content_hash=content_fingerprint(target_text),
        content_length=len(target_text),
    )
    service = AgentService(
        lambda _pid: store, lambda _pid: root,
        stream_fn_factory=lambda **_kw: core_script(output_text="追加到所选章节。\n"),
    )

    async def exercise():
        session = service.create_session("alpha", chapter_id=current["id"])
        selection = {"kind": "chapter", "id": target["id"]}
        context = _prepared_context(
            service, "alpha", session["id"], "继续写",
            {"workflow": "continue_chapter"}, target_selection=selection,
        )
        await service.submit_message(
            "alpha", session["id"], request_id="req-target-chapter", content="继续写",
            context=context,
            target_selection=selection,
        )
        from plot_support import reviewed_chapter
        for _ in range(600):
            turns = service.timeline("alpha", session["id"])["turns"]
            if len(turns) == 1 and turns[0]["status"] == "failed":
                # Unstructured model prose in the planning turn must not be staged.
                assert not service.list_artifacts("alpha", session["id"])["artifacts"]
                origin = service._store("alpha").get_turn(turns[0]["id"])
                assert origin["chapter_id"] == target["id"]
                await reviewed_chapter(service, "alpha", session["id"], origin["chapter_id"])
                continue
            turn = turns[-1]
            if turn["status"] in {"succeeded", "failed", "canceled", "outcome_unknown"}:
                return session["id"], turn
            await asyncio.sleep(0.01)
        raise AssertionError("回合没有在预期时间内进入终态")

    session_id, turn = _run(exercise())
    assert turn["status"] == "succeeded", turn
    artifact = service.list_artifacts("alpha", session_id)["artifacts"][0]
    assert artifact["target_chapter_id"] == target["id"]
    assert artifact["target_document_id"] is not None
    assert artifact["source_manifest"]["source"] == "chapter"


def test_explicit_document_target_is_server_resolved_and_used_for_artifact(tmp_path):
    import asyncio

    store = StoryStateStore(tmp_path, project_id="alpha")
    root = tmp_path / "alpha"
    root.mkdir(parents=True, exist_ok=True)
    documents = DocumentService(store=store, notes_root=root)
    current = _seed_document(documents, "当前.md", "当前文档内容。\n")
    target = _seed_document(documents, "目标.md", "目标文档内容。\n")
    service = AgentService(
        lambda _pid: store, lambda _pid: root,
        stream_fn_factory=lambda **_kw: core_script(output_text="针对目标写出的正文。"),
    )

    async def exercise():
        session = service.create_session("alpha")
        selection = {"kind": "document", "id": target["document_id"]}
        context = _prepared_context(
            service, "alpha", session["id"], "生成文稿",
            {"workflow": "continue_chapter"}, target_selection=selection,
        )
        await service.submit_message(
            "alpha", session["id"], request_id="req-target-document", content="生成文稿",
            context=context,
            target_selection=selection,
        )
        for _ in range(600):
            turn = service.timeline("alpha", session["id"])["turns"][0]
            if turn["status"] in {"succeeded", "failed", "canceled", "outcome_unknown"}:
                return session["id"], turn
            await asyncio.sleep(0.01)
        raise AssertionError("回合没有在预期时间内进入终态")

    session_id, turn = _run(exercise())
    assert turn["status"] == "succeeded", turn
    artifact = service.list_artifacts("alpha", session_id)["artifacts"][0]
    assert artifact["target_document_id"] == target["document_id"]
    assert artifact["target_document_id"] != current["document_id"]
    assert artifact["target_chapter_id"] is None
    assert artifact["base_fingerprint"] == target["content_fingerprint"]


def test_rewrite_selection_produces_a_passage_rewrite_bound_to_the_quote(tmp_path):
    """局部重写：成果记的是作者引用过的位置，绑定与版本都取自那次引用。"""
    written_at = content_fingerprint(CHAPTER_TEXT)
    service, store, root, session_id, staged = _real_turn(
        tmp_path,
        content="把这段改紧一点",
        workflow="rewrite_selection",
        selection={
            "document_id": "doc-from-another-vault",
            "path": "第一章.md",
            "fingerprint": written_at,
            "start": 0,
            "end": 7,
            "text": "第一章的开头",
        },
    )
    assert [item["kind"] for item in staged] == ["passage_rewrite"]
    artifact = staged[0]
    assert artifact["source_manifest"]["source"] == "selection"
    assert artifact["base_fingerprint"] == written_at
    assert artifact["target_document_id"] == "doc-from-another-vault"
    # 引用的文件在这个项目里读不到：结果只能是「目标不在」，不能猜着写。
    refused = service.apply_artifact(
        "alpha",
        session_id,
        artifact["artifact_id"],
        artifact_version=artifact["artifact_version"],
        request_id="op-rewrite-missing-target",
    )
    assert refused["status"] == "target_missing"
    assert _artifact(service, artifact["artifact_id"])["status"] == "staged"


def test_continuity_check_produces_a_report_that_cannot_be_applied(tmp_path):
    """连续性检查是报告：能读、能改写成新一轮任务，但不存在「应用」这个动作。"""
    service, store, root, session_id, staged = _real_turn(
        tmp_path,
        content="检查一下人物和伏笔是否矛盾",
        workflow="continuity_check",
        answer="发现两处冲突：灯塔的时间线；顾遥的称谓。\n",
    )
    assert [item["kind"] for item in staged] == ["continuity_report"]
    artifact = staged[0]
    assert artifact["applicable"] is False
    assert artifact["target_document_id"] is None
    assert (
        service.apply_artifact(
            "alpha",
            session_id,
            artifact["artifact_id"],
            artifact_version=artifact["artifact_version"],
            request_id="op-report-apply",
        )["status"]
        == "awaiting_target"
    )

    # 作者把报告改绑到一份文档也应用不出去：报告的落点不是任何一种写入形状。
    documents = DocumentService(store=store, notes_root=root)
    written = _seed_document(documents, "报告目标.md", "# 目标\n")
    service.revise_artifact(
        "alpha",
        session_id,
        artifact["artifact_id"],
        expected_artifact_version=artifact["artifact_version"],
        patch={"target_document_id": written["document_id"]},
    )
    bound = service.get_artifact("alpha", session_id, artifact["artifact_id"])
    assert bound["target_document_id"] == written["document_id"]
    refused = service.apply_artifact(
        "alpha",
        session_id,
        artifact["artifact_id"],
        artifact_version=bound["artifact_version"],
        request_id="op-report-bound-apply",
        target_version=written["content_fingerprint"],
    )
    assert refused["status"] == "bad_placement"
    assert (root / "报告目标.md").read_text(encoding="utf-8") == "# 目标\n"


def test_an_unknown_workflow_is_refused_rather_than_treated_as_a_plain_answer(tmp_path):

    store = StoryStateStore(tmp_path, project_id="alpha")
    root = tmp_path / "alpha"
    root.mkdir(parents=True, exist_ok=True)
    service = AgentService(
        lambda _pid: store,
        lambda _pid: root,
        stream_fn_factory=lambda **_kw: core_script(output_text="回答"),
    )
    session = service.create_session("alpha")
    with pytest.raises(ValueError, match="workflow"):
        _run(
            service.submit_message(
                "alpha",
                session["id"],
                request_id="req-bad-workflow",
                content="随便写",
                provider="fake",
                context={"workflow": "write_the_whole_book"},
            )
        )
    # 拒的是这条提交，不是把脏值存进会话：会话里没有任何回合被排上。
    assert service.timeline("alpha", session["id"])["turns"] == []


def test_a_continuation_is_added_after_the_existing_text(tmp_path):
    """续写：成果是接在后面的那一段，不是整章的新稿。"""
    service, store, documents = _services(tmp_path)
    written = _seed_document(documents, "章节/第二章.md", CHAPTER_TEXT)
    ctx = _stage(service, body="新写的一段。\n", target=written, manifest={"source": "chapter"})

    assert _apply(ctx, service, request_id="op-append")["status"] == "applied"
    after = (documents.notes_root / "章节/第二章.md").read_text(encoding="utf-8")
    assert after.startswith(CHAPTER_TEXT)
    assert after.endswith("新写的一段。\n")
    assert after == CHAPTER_TEXT.rstrip("\n") + "\n\n新写的一段。\n"


def test_an_empty_document_adopts_the_continuation_without_a_lead_gap(tmp_path):
    service, store, documents = _services(tmp_path)
    written = _seed_document(documents, "章节/空白章.md", "\n\n")
    ctx = _stage(service, body="第一段。\n", target=written, manifest={"source": "chapter"})

    assert _apply(ctx, service, request_id="op-append-empty")["status"] == "applied"
    assert (documents.notes_root / "章节/空白章.md").read_text(encoding="utf-8") == "第一段。\n"


def test_each_workflow_tells_the_model_which_shape_to_produce(tmp_path):
    """标签不能只贴在结果上：模型必须被明确告知这次是哪种任务。

    0.6.0 P10 起 `instructions_for` 是 `agent_harness` 的模块函数，也是服务层递给
    `CoreHarness` 的那一份（递进去这件事由
    `tests/agent_runtime/test_core_service_flow.py::test_the_core_run_does_not_ship_the_two_sentence_default_instructions`
    与 `tests/test_agent_memory.py` 的引擎侧用例钉住），这里钉的是三种任务各自的形状措辞。
    """
    from backend.agent_harness import instructions_for as render_instructions
    from backend.agent_tools import AgentToolContext

    def instructions_for(workflow: str, chapter_id: str | None = None) -> str:
        return render_instructions(
            AgentToolContext(
                project_id="alpha",
                session_id="session-1",
                turn_id="turn-1",
                run_id="run-1",
                attempt_id="attempt-1",
                store=StoryStateStore(tmp_path, project_id="alpha"),
                notes_root=tmp_path,
                workspace_root=tmp_path,
                context_snapshot={"workflow": workflow, "chapter_id": chapter_id},
            ),
            None,
        )

    shaped = {
        "continue_chapter": instructions_for("continue_chapter", "chapter-1"),
        "rewrite_selection": instructions_for("rewrite_selection"),
        "continuity_check": instructions_for("continuity_check"),
        "": instructions_for(""),
    }
    markers = {
        "write only a continuation after the existing ending": "continue_chapter",
        "只输出替换该段的新文字": "rewrite_selection",
        "do not rewrite or apply changes": "continuity_check",
    }
    for marker, owner in markers.items():
        # 每句指令只出现在它自己那种任务里：不串台，也不在普通回答里凭空冒出来。
        assert [name for name, text in shaped.items() if marker in text] == [owner]
    # 三种任务都走「成果 → 作者应用」，所以模型不得自己去调章节写入工具——那会是第二条写路径。
    for name in ("continue_chapter", "rewrite_selection", "continuity_check"):
        assert "Do not call write_chapter" in shaped[name]
    assert "Do not call write_chapter" not in shaped[""]


def test_default_agent_instructions_clarify_ambiguous_targets_and_bound_discovery():
    from backend.agent_harness import DEFAULT_INSTRUCTIONS

    assert "ask_user_question" in DEFAULT_INSTRUCTIONS
    assert "never guess" in DEFAULT_INSTRUCTIONS
    assert "not evidence of provider failure" in DEFAULT_INSTRUCTIONS
    assert "clearly implies" in DEFAULT_INSTRUCTIONS


@pytest.fixture
def agent_env(monkeypatch, tmp_path):
    """The real app against a temp vault, so the HTTP contract itself is what is tested."""
    import backend.main as main
    from fastapi.testclient import TestClient

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    monkeypatch.setitem(main.config["storage"], "plugins_dir", str(tmp_path / "plugins"))
    monkeypatch.setattr(
        main,
        "_project_contexts",
        ProjectContextRegistry(default_project_id=main._story_project_id),
    )
    with TestClient(main.app) as test_client:
        yield test_client, main, tmp_path


def test_a_passage_rewrite_without_a_quoted_range_cannot_be_applied(tmp_path):
    """没有引用就没有可替换的区间：宁可不可应用，也不能把「重写这段」变成整篇覆盖。"""
    service, store, root, session_id, staged = _real_turn(
        tmp_path,
        content="把这段改紧一点",
        workflow="rewrite_selection",
        answer="重写后的段落。",
    )
    artifact = staged[0]
    assert artifact["kind"] == "passage_rewrite"
    assert artifact["applicable"] is False
    assert artifact["target_document_id"] is None
    assert (
        service.apply_artifact(
            "alpha",
            session_id,
            artifact["artifact_id"],
            artifact_version=artifact["artifact_version"],
            request_id="op-unquoted",
        )["status"]
        == "awaiting_target"
    )
    # 即使作者随后改绑一份文档，落点依旧认不出来 —— 它不是任何一种写入形状。
    documents = DocumentService(store=store, notes_root=root)
    written = _seed_document(documents, "某篇.md", "# 某篇\n")
    service.revise_artifact(
        "alpha",
        session_id,
        artifact["artifact_id"],
        expected_artifact_version=artifact["artifact_version"],
        patch={"target_document_id": written["document_id"]},
    )
    bound = service.get_artifact("alpha", session_id, artifact["artifact_id"])
    refused = service.apply_artifact(
        "alpha",
        session_id,
        artifact["artifact_id"],
        artifact_version=bound["artifact_version"],
        request_id="op-unquoted-bound",
        target_version=written["content_fingerprint"],
    )
    assert refused["status"] == "bad_placement"
    assert (root / "某篇.md").read_text(encoding="utf-8") == "# 某篇\n"


def test_a_restarted_service_still_tells_the_task_the_artifact_and_the_write(tmp_path):
    """重启后的历史恢复：任务、成果、写入凭据都还能只从服务端读出来。

    这是主计划 §10.1 链路末项「刷新恢复」在服务端的形状 —— 没有任何东西只活在内存里，
    也没有任何东西要靠浏览器替服务器记住。
    """
    import asyncio

    store = StoryStateStore(tmp_path, project_id="alpha")
    root = tmp_path / "alpha"
    root.mkdir(parents=True, exist_ok=True)

    def new_service(with_fresh_store: bool = False):
        # `with_fresh_store` opens a *second* connection to the same sqlite file: nothing
        # a restarted process could not have.
        provider = (lambda _pid: StoryStateStore(tmp_path, project_id="alpha")) if with_fresh_store else (
            lambda _pid: store
        )
        return AgentService(
            provider,
            lambda _pid: root,
            stream_fn_factory=lambda **_kw: core_script(output_text=REWRITTEN),
        )

    first = new_service()
    documents = DocumentService(store=store, notes_root=root)
    written = _seed_document(documents, "第一章.md", CHAPTER_TEXT)
    start = CHAPTER_TEXT.index(PASSAGE)

    async def run_turn():
        session = first.create_session("alpha")
        context = _prepared_context(
            first,
            "alpha",
            session["id"],
            "把这段改紧一点",
            {
                "workflow": "rewrite_selection",
                "selection": {
                    "document_id": written["document_id"],
                    "path": "第一章.md",
                    "fingerprint": written["content_fingerprint"],
                    "start": start,
                    "end": start + len(PASSAGE),
                    "text": PASSAGE,
                },
            },
        )
        await first.submit_message(
            "alpha",
            session["id"],
            request_id=f"req-{uuid4().hex[:8]}",
            content="把这段改紧一点",
            provider="fake",
            context=context,
        )
        for _ in range(600):
            turn = first.timeline("alpha", session["id"])["turns"][0]
            if turn["status"] in {"succeeded", "failed", "canceled", "outcome_unknown"}:
                return session["id"]
            await asyncio.sleep(0.01)
        raise AssertionError("回合没有在预期时间内进入终态")

    session_id = _run(run_turn())
    staged = first.list_artifacts("alpha", session_id)["artifacts"][0]
    applied = first.apply_artifact(
        "alpha",
        session_id,
        staged["artifact_id"],
        artifact_version=staged["artifact_version"],
        request_id="op-restart-apply",
        target_version=written["content_fingerprint"],
    )
    assert applied["status"] == "applied"
    expected = CHAPTER_TEXT[:start] + REWRITTEN + CHAPTER_TEXT[start + len(PASSAGE) :]

    # 换一个"进程"：新开一份 store 连接，同一份磁盘，什么都不能带过来。
    second = new_service(with_fresh_store=True)
    history = second.timeline("alpha", session_id)
    assert history["turns"][0]["status"] == "succeeded"
    assert history["turns"][0]["context"]["workflow"] == "rewrite_selection"

    restored = second.list_artifacts("alpha", session_id)["artifacts"][0]
    assert restored["status"] == "applied"
    assert restored["applied_operation_id"] == "op-restart-apply"
    assert restored["applicable"] is False
    assert second.get_artifact("alpha", session_id, restored["artifact_id"])["content"] == REWRITTEN

    # 重放同一个请求号仍然只有一版正文：幂等凭据在磁盘上，不在内存里。
    replay = second.apply_artifact(
        "alpha",
        session_id,
        restored["artifact_id"],
        artifact_version=restored["artifact_version"],
        request_id="op-restart-apply",
        target_version=written["content_fingerprint"],
    )
    assert replay["status"] == "applied"
    assert replay["replayed"] is True
    assert (root / "第一章.md").read_text(encoding="utf-8") == expected

    preview = second.preview_artifact_apply(
        "alpha",
        session_id,
        restored["artifact_id"],
        artifact_version=restored["artifact_version"],
        target_version=documents.current_fingerprint(written["document_id"]),
    )
    assert preview["status"] == "already_applied"

    # 可见事件按发生顺序可回放：成果先落地、回合再收尾、写入最后发生。
    types = [event["type"] for event in second._store("alpha").list_events(session_id)]
    assert types.index("artifact_staged") < types.index("run_finished") < types.index("artifact_applied")


def test_the_messages_route_carries_the_workflow_onto_the_turn(agent_env, monkeypatch):
    import backend.main as main
    from backend.http.routers import agent as agent_routes

    client, _main, vault = agent_env
    project_id = main._story_project_id
    store = StoryStateStore(vault, project_id=project_id)
    service = AgentService(
        lambda _pid: store,
        lambda _pid: vault,
        stream_fn_factory=lambda **_kw: core_script(output_text="发现一处矛盾。\n"),
    )
    monkeypatch.setattr(agent_routes, "get_story_agent_service", lambda: service)

    session = client.post(f"/api/agent/sessions?project_id={project_id}", json={}).json()["id"]
    context = {"note": "作者附的东西", "workflow": "continuity_check", "query": "检查伏笔"}
    preview = client.post(
        f"/api/agent/sessions/{session}/context-preview?project_id={project_id}",
        json={"context": context},
    )
    assert preview.status_code == 200, preview.text
    context.update({
        "context_preparation_id": preview.json()["preparation_id"],
        "context_fingerprint": preview.json()["fingerprint"],
    })
    accepted = client.post(
        f"/api/agent/sessions/{session}/messages?project_id={project_id}",
        json={
            "request_id": "req-route-workflow",
            "content": "检查伏笔",
            "workflow": "continuity_check",
            "context": context,
        },
    )
    assert accepted.status_code == 202, accepted.text
    # 提交是异步准备的：轮询到它落地，而不是假设响应里已经有回合。
    landed = wait_for_submitted_turn(
        client, session, "req-route-workflow", project_id=project_id
    )
    assert landed["context"]["workflow"] == "continuity_check"
    # 作者附的东西不能因为多了一个字段就被丢掉：引用与批注仍在同一份 context 里。
    assert landed["context"]["note"] == "作者附的东西"

    refused = client.post(
        f"/api/agent/sessions/{session}/messages?project_id={project_id}",
        json={"request_id": "req-route-bad", "content": "随便", "workflow": "write_the_book"},
    )
    assert refused.status_code == 400
    turns = client.get(f"/api/agent/sessions/{session}?project_id={project_id}").json()["turns"]
    # 名字不认识就是 400，不是「当成普通回答悄悄跑掉」：会话里只有那一条真任务。
    assert [turn["request_id"] for turn in turns] == ["req-route-workflow"]


def test_a_plain_chapter_save_keeps_the_revision_chain(tmp_path):
    """守卫收进服务层：不再依赖每条路由各自记得拦，声明错了也只拒写不覆盖。"""
    root = tmp_path / "alpha"
    root.mkdir(parents=True, exist_ok=True)
    service, store, documents = _services(tmp_path, notes_root=root)
    written = _seed_document(documents, "c.md", "# 原稿\n")
    chapter = store.create_chapter(
        note_path="c.md",
        title="第一章",
        content_hash=content_fingerprint("# 原稿\n"),
        content_length=len("# 原稿\n"),
    )

    saved = documents.save(
        written["document_id"],
        "# 编辑器里改的一版\n",
        expected_fingerprint=written["content_fingerprint"],
        operation_id="op-editor-save",
    )
    assert saved["status"] == "applied"
    assert saved["chapter_id"] == chapter["id"]
    assert saved["chapter_revision_id"] != chapter["current_revision_id"]
    assert len(store.list_chapter_revisions(chapter["id"])) == 2

    # 声明了旧 revision 就是旧了：拒写、不覆盖、journal 记账，全部要看到。
    rejected = None
    try:
        documents.save(
            written["document_id"],
            "# 拿旧版本再来一次\n",
            expected_fingerprint=saved["content_fingerprint"],
            operation_id="op-stale-revision-declared",
            expected_revision_id=chapter["current_revision_id"],
        )
    except StoryStateError as exc:
        rejected = str(exc)
    assert rejected is not None and "revision conflict" in rejected
    assert (root / "c.md").read_text(encoding="utf-8") == "# 编辑器里改的一版\n"
    # A refused attempt is still an answer: the journal records it, the id is spent.
    assert documents.operation_status("op-stale-revision-declared")["status"] == "failed"


def test_a_stale_chapter_revision_does_not_clobber_a_newer_one(tmp_path):
    """章节版本的前置条件与文件指纹同等重要：旧 revision 的申请不得覆盖新正文。"""
    root = tmp_path / "alpha"
    root.mkdir(parents=True, exist_ok=True)
    service, store, documents = _services(tmp_path, notes_root=root)
    written = _seed_document(documents, "c.md", CHAPTER_TEXT)
    chapter = store.create_chapter(
        note_path="c.md",
        title="第一章",
        content_hash=content_fingerprint(CHAPTER_TEXT),
        content_length=len(CHAPTER_TEXT),
    )
    ctx = _stage(service, body=REWRITTEN, target=written, manifest={"source": "document"})

    # The author commits a new revision through the chapter path: file and version move.
    newer = "作者自己改过的一版\n"
    ChapterDocumentAdapter(root, store).update(
        chapter["id"],
        content=newer,
        content_supplied=True,
        expected_revision_id=chapter["current_revision_id"],
        author="author",
    )
    stale = _apply(ctx, service, request_id="op-stale-revision")
    assert stale["status"] == "stale"
    assert (root / "c.md").read_text(encoding="utf-8") == newer
    # 一次被拒的 apply 不给章节版本链添一行（create + 作者自己那一版 = 2）。
    assert len(store.list_chapter_revisions(chapter["id"])) == 2
