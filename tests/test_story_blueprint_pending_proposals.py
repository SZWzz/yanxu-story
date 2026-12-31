"""待确认提案的跨 scope 收件箱（2026-12-11）。

提案原来只在蓝图工作区底部那条默认收起的「版本与提案」里，而且只显示当前 scope。
版本管理页要做一个跨 scope 的收件箱，所以先要一个不按 scope 过滤的查询。
"""

from __future__ import annotations

from backend.story_state import StoryStateStore

CHAPTER_CONTENT = {
    "kind": "chapter",
    "title": "第一章",
    "purpose": "让主角第一次看见灯塔",
    "goals": [{"id": "goal-1", "text": "灯塔必须出现"}],
}


def _env(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.create_project(project_id="alpha", name="Alpha")
    (tmp_path / "章节").mkdir(exist_ok=True)
    (tmp_path / "章节" / "1.md").write_text("章节正文原样。\n", encoding="utf-8")
    chapter = store.create_chapter(note_path="章节/1.md", title="第一章")
    return store, store.blueprint_service(), chapter


def _stage(service, scope_key: str, content, operation_id: str):
    return service.stage_proposal(
        target_snapshot=service.current(scope_key)["target_ref"],
        content=content,
        source={"kind": "agent_tool_call", "id": operation_id, "hash": f"h-{operation_id}"},
        operation_id=operation_id,
    )


def test_pending_proposals_span_every_scope(tmp_path):
    store, service, chapter = _env(tmp_path)
    book_scope = "book"
    chapter_scope = f"chapter:{chapter['id']}"
    _stage(service, book_scope, {"kind": "book", "premise": "全书前提"}, "op-book")
    _stage(service, chapter_scope, CHAPTER_CONTENT, "op-chapter")

    page = service.pending_proposals()

    assert page["count"] == 2
    assert {item["scope_key"] for item in page["items"]} == {book_scope, chapter_scope}
    labels = {item["scope_key"]: item["scope_label"] for item in page["items"]}
    assert labels[book_scope] == "全书蓝图"
    assert labels[chapter_scope] == "第一章"


def test_pending_proposals_skip_adopted_and_rejected(tmp_path):
    store, service, chapter = _env(tmp_path)
    scope_key = f"chapter:{chapter['id']}"
    staged = _stage(service, scope_key, CHAPTER_CONTENT, "op-1")
    service.adopt(
        draft_id=staged["proposal"]["id"],
        expected_draft_revision=staged["proposal"]["revision"],
        expected_current_hash=service.current(scope_key)["content_hash"],
        expected_adopted_revision_id=service.current(scope_key)["adopted_revision_id"],
        operation_id="op-adopt",
    )

    assert service.pending_proposals()["count"] == 0


def test_pending_proposals_are_newest_first(tmp_path):
    store, service, chapter = _env(tmp_path)
    _stage(service, "book", {"kind": "book", "premise": "第一条"}, "op-1")
    _stage(service, "book", {"kind": "book", "premise": "第二条"}, "op-2")

    items = service.pending_proposals()["items"]

    assert len(items) == 2
    assert items[0]["updated_at"] >= items[1]["updated_at"]


def test_pending_proposals_are_project_scoped(tmp_path):
    alpha, alpha_service, _chapter = _env(tmp_path / "alpha")
    beta = StoryStateStore(tmp_path / "beta", project_id="beta")
    beta.create_project(project_id="beta", name="Beta")
    _stage(alpha_service, "book", {"kind": "book", "premise": "Alpha 的提案"}, "op-alpha")

    assert beta.blueprint_service().pending_proposals()["count"] == 0


def test_scoped_review_filters_before_limiting_and_preserves_existing_work(tmp_path):
    store, service, chapter = _env(tmp_path)
    target = f"chapter:{chapter['id']}"
    before = service.current(target)
    body = (tmp_path / "章节" / "1.md").read_bytes()
    staged = _stage(service, target, CHAPTER_CONTENT, "op-chapter")["proposal"]
    for index in range(3):
        _stage(service, "book", {"kind": "book", "structure": f"未定的走向 {index}"}, f"op-book-{index}")
    page = service.pending_proposals(scope_key=target, limit=1)
    assert [row["id"] for row in page["items"]] == [staged["id"]]
    assert service.pending_proposals(scope_key="book", draft_id=staged["id"])["items"] == []
    assert service.pending_proposals(scope_key=target, draft_id=staged["id"])["count"] == 1
    assert service.pending_proposals()["count"] == 4
    assert service.current(target) == before
    assert store.get_chapter(chapter["id"]) == chapter
    assert (tmp_path / "章节" / "1.md").read_bytes() == body
