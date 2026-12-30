"""P2 tests: lossless story_commits keyframe + delta encoding and verified repacking."""

from __future__ import annotations

import json
import sqlite3
import zlib
from pathlib import Path

import pytest

from backend.story_commit_delta import (
    COMMIT_KEYFRAME_INTERVAL,
    DELTA_ENCODING,
    KEYFRAME_ENCODING,
    apply_snapshot_delta,
    compute_snapshot_delta,
)
from backend.story_commit_repository import compact_story_commits
from backend.story_state import StoryStateError, StoryStateStore


def _store(tmp_path: Path, project_id: str = "alpha") -> StoryStateStore:
    store = StoryStateStore(tmp_path, project_id=project_id)
    store.get_project()
    return store


def _canonical(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def test_delta_round_trip_complex_snapshots() -> None:
    parent = {
        "project": {"id": "alpha", "name": "旧书名", "meta": {"tags": ["悬疑"], "flag": True}},
        "entities": [
            {"id": "e1", "name": "林晚", "summary": "主角" * 50, "count": 1},
            {"id": "e2", "name": "陈昼", "summary": "配角" * 50, "count": 2},
            {"id": "e3", "name": "被删角色", "summary": "临时", "count": 3},
        ],
        "empty_list": [],
        "none_value": None,
        "scalar_list": [1, True, 1.0, "a", None],
        "removed_top": {"nested": [1, 2, 3]},
        "unchanged_top": [{"id": f"u{i}", "body": "不变" * 40} for i in range(5)],
    }
    current = {
        "project": {"id": "alpha", "name": "新书名", "meta": {"tags": ["悬疑", "古风"], "flag": False}},
        "entities": [
            {"id": "e2", "name": "陈昼", "summary": "配角" * 50, "count": 2},  # reordered
            {"id": "e4", "name": "沈策", "summary": "新角色", "count": 0},  # added
            {"id": "e1", "name": "林晚", "summary": "升级主角" * 50, "count": 1},  # modified
        ],
        "empty_list": [],
        "none_value": "不再为空",
        "scalar_list": [True, 1, 1.0, "b"],
        "added_top": {"hello": "世界"},
        "unchanged_top": [{"id": f"u{i}", "body": "不变" * 40} for i in range(5)],
    }

    delta = compute_snapshot_delta(parent, current, base_id="commit_001")
    assert delta["v"] == 1
    assert delta["base_id"] == "commit_001"
    assert "unchanged_top" not in delta.get("ops", {})

    rebuilt = apply_snapshot_delta(parent, delta)
    assert _canonical(rebuilt) == _canonical(current)
    # Must not mutate parent
    assert parent["project"]["name"] == "旧书名"


def test_delta_handles_unkeyed_and_duplicate_id_lists_and_bool_int_distinction() -> None:
    parent = {
        "items": [{"id": "dup", "v": 1}, {"id": "dup", "v": 2}],
        "mixed": [{"id": "a", "v": True}, {"v": 1}],
        "numbers": {"a": 1, "b": 1.0, "c": True},
    }
    current = {
        "items": [{"id": "dup", "v": 2}, {"id": "dup", "v": 3}],
        "mixed": [{"id": "a", "v": 1}, {"v": 1.0}],
        "numbers": {"a": True, "b": 1, "c": 1.0},
    }

    delta = compute_snapshot_delta(parent, current, base_id="c1")
    rebuilt = apply_snapshot_delta(parent, delta)
    assert _canonical(rebuilt) == _canonical(current)


def test_create_commit_writes_keyframes_and_deltas_across_50_commits(tmp_path: Path) -> None:
    store = _store(tmp_path)
    # Seed substantial canonical state so deltas are strictly smaller than full snapshots.
    for i in range(30):
        store.create_entity(
            kind="character",
            name=f"角色{i:02d}",
            summary=f"这是第{i}个角色的详细设定文本，" * 25,
        )
    entities = store.list_entities(status=None)

    commit_ids: list[str] = []
    expected_snapshots: dict[str, str] = {}
    for step in range(50):
        if step > 0:
            target = entities[step % len(entities)]
            updated = store.update_entity(
                target["id"],
                expected_revision_id=target["revision_id"],
                summary=f"第{step}轮更新后的设定，" * 15,
            )
            entities[step % len(entities)] = updated
        commit = store.create_commit(message=f"step-{step}")
        commit_ids.append(commit["id"])
        expected_snapshots[commit["id"]] = _canonical(store._story_snapshot())

    with store._connect() as connection:
        rows = connection.execute(
            """SELECT id, parent_id, snapshot_encoding, length(snapshot_json) AS bytes
            FROM story_commits WHERE project_id = ?
            ORDER BY created_at ASC, id ASC""",
            (store.project_id,),
        ).fetchall()

    assert len(rows) == 50
    encodings = [str(row["snapshot_encoding"]) for row in rows]
    assert encodings[0] == KEYFRAME_ENCODING
    assert encodings[COMMIT_KEYFRAME_INTERVAL] == KEYFRAME_ENCODING
    assert encodings[COMMIT_KEYFRAME_INTERVAL * 2] == KEYFRAME_ENCODING
    assert DELTA_ENCODING in encodings
    # At least the great majority of non-keyframe commits use delta encoding
    assert encodings.count(DELTA_ENCODING) >= 40

    # Every single commit round-trips identically via get_commit
    for cid in commit_ids:
        loaded = store.get_commit(cid)
        assert loaded is not None
        assert _canonical(loaded["snapshot"]) == expected_snapshots[cid]

    # diff_commit and restore_commit continue working transparently across delta chains
    diff = store.diff_commit(commit_ids[1], target_commit_id=commit_ids[45])
    assert diff["entities"]["changed"] or diff["entities"]["added"]

    target_expected = json.loads(expected_snapshots[commit_ids[5]])
    store.restore_commit(commit_ids[5])
    after_restore = store._story_snapshot()
    assert {e["id"]: e["summary"] for e in after_restore["entities"]} == {
        e["id"]: e["summary"] for e in target_expected["entities"]
    }


def test_compact_story_commits_repacks_legacy_full_snapshots_with_significant_savings(tmp_path: Path) -> None:
    store = _store(tmp_path)
    for i in range(40):
        store.create_entity(
            kind="character",
            name=f"人物{i:02d}",
            summary=f"人物{i}的完整背景档案，" * 30,
        )
    entities = store.list_entities(status=None)

    commit_ids: list[str] = []
    originals: dict[str, str] = {}
    for step in range(30):
        if step > 0:
            target = entities[step % len(entities)]
            updated = store.update_entity(
                target["id"],
                expected_revision_id=target["revision_id"],
                summary=f"修订{step}后的背景，" * 20,
            )
            entities[step % len(entities)] = updated
        snapshot = store._story_snapshot()
        cid = store.create_commit(message=f"legacy-{step}")["id"]
        commit_ids.append(cid)
        originals[cid] = _canonical(snapshot)
        # Force legacy full zlib+json (and mix in one plain 'json') on disk
        with store._connect() as connection:
            if step == 0:
                connection.execute(
                    "UPDATE story_commits SET snapshot_json = ?, snapshot_encoding = 'json' WHERE id = ?",
                    (json.dumps(snapshot, ensure_ascii=False), cid),
                )
            else:
                raw = zlib.compress(json.dumps(snapshot, ensure_ascii=False).encode("utf-8"), 6)
                connection.execute(
                    "UPDATE story_commits SET snapshot_json = ?, snapshot_encoding = 'zlib+json' WHERE id = ?",
                    (raw, cid),
                )

    preview = compact_story_commits(store, keyframe_interval=20, vacuum=False, dry_run=True)
    assert preview["dry_run"] is True
    assert preview["converted_count"] >= 25
    assert preview["bytes_after"] < preview["bytes_before"] * 0.5

    # Dry run must leave DB encodings untouched
    with store._connect() as connection:
        enc_set = {
            str(row[0])
            for row in connection.execute("SELECT snapshot_encoding FROM story_commits").fetchall()
        }
    assert DELTA_ENCODING not in enc_set

    result = compact_story_commits(store, keyframe_interval=20, vacuum=True, dry_run=False)
    assert result["dry_run"] is False
    assert result["verified_count"] == result["converted_count"]
    assert result["bytes_after"] < result["bytes_before"] * 0.5
    assert result["delta_count"] >= 25
    assert result["keyframe_count"] >= 2

    # Every commit replays identically to its exact original snapshot
    for cid in commit_ids:
        loaded = store.get_commit(cid)
        assert loaded is not None
        assert _canonical(loaded["snapshot"]) == originals[cid]

    # Idempotent second run converts 0 commits
    second = compact_story_commits(store, keyframe_interval=20, vacuum=False, dry_run=False)
    assert second["converted_count"] == 0


def test_corrupt_delta_broken_chain_and_cycle_raise_story_state_error(tmp_path: Path) -> None:
    store = _store(tmp_path)
    for i in range(15):
        store.create_entity(kind="character", name=f"角{i}", summary="长文本" * 40)
    c1 = store.create_commit(message="root")["id"]
    entities = store.list_entities(status=None)
    store.update_entity(
        entities[0]["id"],
        expected_revision_id=entities[0]["revision_id"],
        summary="微调",
    )
    c2 = store.create_commit(message="child")["id"]

    # Corrupt delta blob
    with store._connect() as connection:
        connection.execute(
            "UPDATE story_commits SET snapshot_json = ?, snapshot_encoding = ? WHERE id = ?",
            (b"not-zlib-at-all", DELTA_ENCODING, c2),
        )
    with pytest.raises(StoryStateError):
        store.get_commit(c2)

    # Mismatched base_id
    bad_delta = zlib.compress(
        json.dumps({"v": 1, "base_id": "wrong-parent", "ops": {}, "del": []}).encode("utf-8"),
        6,
    )
    with store._connect() as connection:
        connection.execute(
            "UPDATE story_commits SET snapshot_json = ?, snapshot_encoding = ? WHERE id = ?",
            (bad_delta, DELTA_ENCODING, c2),
        )
    with pytest.raises(StoryStateError):
        store.get_commit(c2)

    # Broken parent_id chain
    good_delta = zlib.compress(
        json.dumps({"v": 1, "base_id": "missing-parent", "ops": {}, "del": []}).encode("utf-8"),
        6,
    )
    with store._connect() as connection:
        connection.execute(
            "UPDATE story_commits SET parent_id = 'missing-parent', snapshot_json = ?, snapshot_encoding = ? WHERE id = ?",
            (good_delta, DELTA_ENCODING, c2),
        )
    with pytest.raises(StoryStateError):
        store.get_commit(c2)

    # Cycle in parent_id (c1 -> c2 -> c1) must not infinite loop
    cycle_delta = zlib.compress(
        json.dumps({"v": 1, "base_id": c2, "ops": {}, "del": []}).encode("utf-8"),
        6,
    )
    with store._connect() as connection:
        connection.execute(
            "UPDATE story_commits SET parent_id = ?, snapshot_json = ?, snapshot_encoding = ? WHERE id = ?",
            (c2, cycle_delta, DELTA_ENCODING, c1),
        )
        connection.execute(
            "UPDATE story_commits SET parent_id = ? WHERE id = ?",
            (c1, c2),
        )
    with pytest.raises(StoryStateError):
        store.get_commit(c2)


def test_delta_commit_respects_project_isolation(tmp_path: Path) -> None:
    alpha = _store(tmp_path, project_id="alpha")
    beta = _store(tmp_path, project_id="beta")
    for i in range(10):
        alpha.create_entity(kind="character", name=f"A{i}", summary="甲项目" * 40)
        beta.create_entity(kind="character", name=f"B{i}", summary="乙项目" * 40)

    a1 = alpha.create_commit(message="a1")["id"]
    b1 = beta.create_commit(message="b1")["id"]
    first_ent = alpha.list_entities(status=None)[0]
    alpha.update_entity(
        first_ent["id"],
        expected_revision_id=first_ent["revision_id"],
        summary="甲改",
    )
    a2 = alpha.create_commit(message="a2")["id"]

    assert alpha.get_commit(b1) is None
    assert beta.get_commit(a2) is None
    # Pointing a2's parent_id to beta's commit must fail loudly
    with alpha._connect() as connection:
        delta = zlib.compress(
            json.dumps({"v": 1, "base_id": b1, "ops": {}, "del": []}).encode("utf-8"), 6
        )
        connection.execute(
            "UPDATE story_commits SET parent_id = ?, snapshot_json = ?, snapshot_encoding = ? WHERE id = ?",
            (b1, delta, DELTA_ENCODING, a2),
        )
    with pytest.raises(StoryStateError):
        alpha.get_commit(a2)
