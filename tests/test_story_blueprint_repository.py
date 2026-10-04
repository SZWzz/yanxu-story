"""蓝图 repository：读写、CAS、项目隔离与作用域清理（B03）。"""

from __future__ import annotations

from backend import story_blueprint_repository as repo
from backend.story_state import StoryStateStore


def _insert_revision(store, revision_id: str, *, scope_key: str = "book", hash_value: str = "h1",
                     content: dict | None = None, adopted_at: str = "2026-10-04T00:00:00Z") -> None:
    repo.insert_revision(
        store,
        revision_id=revision_id,
        scope_key=scope_key,
        content=content or {"kind": "book", "premise": "前提"},
        content_hash=hash_value,
        parent_revision_id=None,
        draft_id=None,
        source={"kind": "manual"},
        adopted_at=adopted_at,
    )


def test_revisions_round_trip_and_never_leak_across_projects(tmp_path):
    alpha = StoryStateStore(tmp_path, project_id="alpha")
    beta = StoryStateStore(tmp_path, project_id="beta")
    _insert_revision(alpha, "rev_1")

    loaded = repo.get_revision(alpha, "rev_1")
    assert loaded is not None
    assert loaded["content"] == {"kind": "book", "premise": "前提"}
    assert loaded["content_hash"] == "h1"

    assert repo.get_revision(beta, "rev_1") is None
    assert repo.list_revisions(beta, "book", limit=10) == []
    assert repo.scope_row_counts(beta, "book") == {
        "story_blueprint_drafts": 0,
        "story_blueprint_revisions": 0,
        "story_blueprint_heads": 0,
    }


def test_history_pages_newest_first_with_an_anchor(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    for index in range(3):
        _insert_revision(
            store,
            f"rev_{index}",
            hash_value=f"h{index}",
            adopted_at=f"2026-10-04T00:0{index}:00Z",
        )

    first = repo.list_revisions(store, "book", limit=2)
    assert [row["id"] for row in first] == ["rev_2", "rev_1"]

    second = repo.list_revisions(store, "book", limit=2, after=(first[-1]["adopted_at"], first[-1]["id"]))
    assert [row["id"] for row in second] == ["rev_0"]
    assert repo.list_revisions(store, "other-scope", limit=10) == []


def test_draft_update_is_compare_and_set_on_the_revision(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    repo.insert_draft(
        store,
        draft_id="draft_1",
        scope_key="book",
        revision=1,
        origin="manual",
        status="editing",
        content={"kind": "book", "premise": "初稿"},
        content_hash="h1",
        base_content_hash="",
        base_adopted_revision_id=None,
        base_book_revision_id=None,
    )

    assert repo.update_draft(store, "draft_1", expected_revision=1, status="editing",
                             content={"kind": "book", "premise": "改过"}, content_hash="h2") is True
    assert repo.update_draft(store, "draft_1", expected_revision=1, status="editing") is False

    current = repo.get_draft(store, "draft_1")
    assert current is not None
    assert current["revision"] == 2
    assert current["content"] == {"kind": "book", "premise": "改过"}
    assert current["content_hash"] == "h2"


def test_head_upsert_is_one_row_per_scope(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    repo.upsert_head(store, scope_key="book", chapter_id=None, current_revision_id="rev_1")
    repo.upsert_head(store, scope_key="book", chapter_id=None, current_revision_id="rev_2")

    head = repo.get_head(store, "book")
    assert head is not None
    assert head["current_revision_id"] == "rev_2"
    assert repo.scope_row_counts(store, "book")["story_blueprint_heads"] == 1


def test_get_revisions_batches_and_filters_by_project(tmp_path):
    alpha = StoryStateStore(tmp_path, project_id="alpha")
    beta = StoryStateStore(tmp_path, project_id="beta")
    _insert_revision(alpha, "rev_a", hash_value="ha")
    _insert_revision(alpha, "rev_b", hash_value="hb")
    _insert_revision(beta, "rev_b", hash_value="hb")

    found = repo.get_revisions(alpha, ["rev_a", "rev_b", "", None])  # type: ignore[list-item]
    assert set(found) == {"rev_a", "rev_b"}
    assert found["rev_b"]["content_hash"] == "hb"
    assert repo.get_revisions(alpha, []) == {}
    assert repo.get_revisions(alpha, ["missing"]) == {}


def test_operations_are_replayable_and_scoped(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    repo.insert_operation(
        store,
        operation_id="op_1",
        kind="save_draft",
        input_fingerprint="fp_1",
        status="applied",
        receipt={"draft_id": "draft_1"},
    )

    loaded = repo.get_operation(store, "op_1")
    assert loaded is not None
    assert loaded["input_fingerprint"] == "fp_1"
    assert loaded["receipt"] == {"draft_id": "draft_1"}
    assert repo.get_operation(store, "op_missing") is None

    beta = StoryStateStore(tmp_path, project_id="beta")
    assert repo.get_operation(beta, "op_1") is None


def test_delete_scope_drops_children_then_the_head(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    scope = "chapter:ch_1"
    _insert_revision(store, "rev_1", scope_key=scope)
    repo.insert_draft(
        store,
        draft_id="draft_1",
        scope_key=scope,
        revision=1,
        origin="manual",
        status="editing",
        content={"kind": "chapter"},
        content_hash="h1",
        base_content_hash="",
        base_adopted_revision_id=None,
        base_book_revision_id=None,
    )
    repo.upsert_head(store, scope_key=scope, chapter_id="ch_1", current_revision_id="rev_1")

    counts = repo.delete_scope(store, scope)

    assert counts == {
        "story_blueprint_drafts": 1,
        "story_blueprint_revisions": 1,
        "story_blueprint_heads": 1,
    }
    assert repo.get_head(store, scope) is None
    assert repo.get_draft(store, "draft_1") is None
    assert repo.get_revision(store, "rev_1") is None
