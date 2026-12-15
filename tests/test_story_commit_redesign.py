"""Story Commit 重做（2026-12-11）：快照形状、恢复语义、压缩、分页、蓝图。"""

from __future__ import annotations

import json
import sqlite3

import pytest

from backend.story_state import StoryStateError, StoryStateStore


def _store(tmp_path, project_id="alpha"):
    store = StoryStateStore(tmp_path, project_id=project_id)
    store.get_project()
    return store


def _chapter_with_revision(store, *, title="第1章", body="第一版正文。", content_hash="h1"):
    chapter = store.create_chapter(
        note_path=f"章节/{title}.md", title=title, status="drafting"
    )
    store.update_chapter(
        chapter["id"],
        content=body,
        content_hash=content_hash,
        content_length=len(body),
        author="author",
    )
    return store.get_chapter(chapter["id"])


# ── P0-1：快照瘦身 ───────────────────────────────────────────────────────


def test_a_commit_snapshot_does_not_carry_proposals_or_chapter_revisions(tmp_path):
    """提案是审阅队列、章节修订是正文历史，都不是正典。"""

    store = _store(tmp_path)
    _chapter_with_revision(store)

    commit = store.create_commit(message="checkpoint")
    snapshot = store.get_commit(commit["id"])["snapshot"]

    assert "proposals" not in snapshot
    assert "chapter_revisions" not in snapshot
    chapter = snapshot["chapters"][0]
    assert "current_revision_id" not in chapter
    assert "content_hash" not in chapter
    assert chapter["title"] == "第1章"


# ── P0-4：恢复只回退正典 ─────────────────────────────────────────────────


def test_restoring_a_commit_keeps_the_prose_and_its_revision_chain(tmp_path):
    """恢复不动正文、不动修订链、不动当前修订指针。"""

    store = _store(tmp_path)
    chapter = _chapter_with_revision(store, body="第一版正文。", content_hash="h1")
    commit = store.create_commit(message="checkpoint")

    store.update_chapter(
        chapter["id"],
        content="第二版正文。",
        content_hash="h2",
        content_length=6,
        author="author",
    )
    before = store.get_chapter(chapter["id"])
    revisions_before = store.list_chapter_revisions(chapter["id"])
    assert len(revisions_before) >= 2

    store.restore_commit(commit["id"])

    after = store.get_chapter(chapter["id"])
    assert after["current_revision_id"] == before["current_revision_id"]
    assert after["content_hash"] == before["content_hash"]
    assert len(store.list_chapter_revisions(chapter["id"])) == len(revisions_before)


def test_restoring_a_commit_does_not_touch_proposals(tmp_path):
    store = _store(tmp_path)
    proposal = store.create_proposal(
        kind="entity",
        payload={"action": "create", "entity": {"kind": "character", "name": "小满"}},
        source_revision="rev-1",
    )
    commit = store.create_commit(message="checkpoint")
    store.set_proposal_status(proposal["id"], "rejected")

    store.restore_commit(commit["id"])

    assert store.get_proposal(proposal["id"])["status"] == "rejected"


# ── P0-2：压缩 ───────────────────────────────────────────────────────────


def test_a_new_commit_stores_a_compressed_snapshot(tmp_path):
    store = _store(tmp_path)
    commit = store.create_commit(message="checkpoint")

    with store._connect() as connection:
        row = connection.execute(
            "SELECT snapshot_encoding, length(snapshot_json) FROM story_commits WHERE id = ?",
            (commit["id"],),
        ).fetchone()

    assert row["snapshot_encoding"] == "zlib+json"
    assert store.get_commit(commit["id"])["snapshot"]["project"]["id"] == "alpha"


def test_a_legacy_plain_json_snapshot_still_reads(tmp_path):
    store = _store(tmp_path)
    commit = store.create_commit(message="checkpoint")
    snapshot = store.get_commit(commit["id"])["snapshot"]

    with store._connect() as connection:
        connection.execute(
            "UPDATE story_commits SET snapshot_json = ?, snapshot_encoding = 'json' WHERE id = ?",
            (json.dumps(snapshot, ensure_ascii=False), commit["id"]),
        )

    assert store.get_commit(commit["id"])["snapshot"]["project"]["id"] == "alpha"


# ── P0-5：分页 ───────────────────────────────────────────────────────────


def test_commit_list_pages_with_a_cursor(tmp_path):
    store = _store(tmp_path)
    made = [store.create_commit(message=f"c{index}")["id"] for index in range(5)]

    first = store.list_commits_page(limit=2)
    assert [row["id"] for row in first["commits"]] == [made[4], made[3]]
    assert first["has_more"] is True

    second = store.list_commits_page(limit=2, cursor=first["next_cursor"])
    assert [row["id"] for row in second["commits"]] == [made[2], made[1]]

    third = store.list_commits_page(limit=2, cursor=second["next_cursor"])
    assert [row["id"] for row in third["commits"]] == [made[0]]
    assert third["has_more"] is False


# ── P0-6：单条修订读取 ───────────────────────────────────────────────────


def test_a_single_chapter_revision_can_be_read(tmp_path):
    store = _store(tmp_path)
    chapter = _chapter_with_revision(store, body="第一版正文。", content_hash="h1")
    revision_id = chapter["current_revision_id"]

    revision = store.get_chapter_revision(chapter["id"], revision_id)

    assert revision["content"] == "第一版正文。"
    assert revision["content_hash"] == "h1"


def test_reading_a_revision_from_another_project_is_refused(tmp_path):
    alpha = _store(tmp_path / "alpha", project_id="alpha")
    beta = _store(tmp_path / "beta", project_id="beta")
    chapter = _chapter_with_revision(alpha)

    with pytest.raises(StoryStateError):
        beta.get_chapter_revision(chapter["id"], chapter["current_revision_id"])


# ── P0-7：蓝图进快照 ─────────────────────────────────────────────────────


def _seed_blueprint(store, *, scope_key="book", revision_id="bp_rev_1", content="第一版大纲"):
    with store._connect() as connection:
        connection.execute(
            """
            INSERT INTO story_blueprint_revisions
            (id, project_id, scope_key, content_json, content_hash, parent_revision_id,
             draft_id, source_json, adopted_at, created_at)
            VALUES (?, ?, ?, ?, ?, NULL, NULL, '{}', ?, ?)
            """,
            (
                revision_id,
                store.project_id,
                scope_key,
                json.dumps({"summary": content}, ensure_ascii=False),
                f"hash-{revision_id}",
                "2026-12-11T00:00:00+00:00",
                "2026-12-11T00:00:00+00:00",
            ),
        )
        connection.execute(
            """
            INSERT INTO story_blueprint_heads
            (project_id, scope_key, chapter_id, current_revision_id, created_at, updated_at)
            VALUES (?, ?, NULL, ?, ?, ?)
            ON CONFLICT(project_id, scope_key) DO UPDATE SET
                current_revision_id = excluded.current_revision_id,
                updated_at = excluded.updated_at
            """,
            (
                store.project_id,
                scope_key,
                revision_id,
                "2026-12-11T00:00:00+00:00",
                "2026-12-11T00:00:00+00:00",
            ),
        )


def _blueprint_head(store, scope_key="book"):
    with store._connect() as connection:
        row = connection.execute(
            "SELECT current_revision_id FROM story_blueprint_heads WHERE project_id = ? AND scope_key = ?",
            (store.project_id, scope_key),
        ).fetchone()
    return str(row["current_revision_id"]) if row else ""


def test_a_commit_captures_the_blueprint_current_state(tmp_path):
    store = _store(tmp_path)
    _seed_blueprint(store, revision_id="bp_rev_1", content="第一版大纲")

    commit = store.create_commit(message="checkpoint")
    snapshot = store.get_commit(commit["id"])["snapshot"]

    assert [head["scope_key"] for head in snapshot["blueprint_heads"]] == ["book"]
    assert [row["id"] for row in snapshot["blueprint_revisions"]] == ["bp_rev_1"]


def test_restoring_a_commit_puts_the_blueprint_head_back(tmp_path):
    store = _store(tmp_path)
    _seed_blueprint(store, revision_id="bp_rev_1", content="第一版大纲")
    commit = store.create_commit(message="checkpoint")

    _seed_blueprint(store, revision_id="bp_rev_2", content="第二版大纲")
    assert _blueprint_head(store) == "bp_rev_2"

    store.restore_commit(commit["id"])

    assert _blueprint_head(store) == "bp_rev_1"
    # 修订链只增不删
    with store._connect() as connection:
        ids = {
            row["id"]
            for row in connection.execute(
                "SELECT id FROM story_blueprint_revisions WHERE project_id = ?",
                (store.project_id,),
            )
        }
    assert ids == {"bp_rev_1", "bp_rev_2"}


# ── P1-12：标记 ──────────────────────────────────────────────────────────


def test_a_commit_can_be_tagged_and_the_page_carries_it(tmp_path):
    store = _store(tmp_path)
    commit = store.create_commit(message="checkpoint")

    tag = store.create_commit_tag(commit["id"], name="完稿")
    assert tag["name"] == "完稿"

    page = store.list_commits_page(limit=10)
    assert page["commits"][0]["tags"] == ["完稿"]
    assert [item["name"] for item in page["tags"]] == ["完稿"]

    store.delete_commit_tag("完稿")
    assert store.list_commits_page(limit=10)["commits"][0]["tags"] == []
