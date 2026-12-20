"""D1/D4 + behaviour guards for the entities repository lift (step 6b-1).

The store keeps the connection/transaction; ``backend.story_entities_repository``
owns the entity reads/writes and ``StoryStateStore`` keeps same-signature
facades.  ``GOLDEN`` is a write/read cycle captured before the lift
(``ENTITY_REPO_CAPTURE=1``) and must not change.
"""

from __future__ import annotations

import ast
import itertools
import json
import os
from pathlib import Path
from typing import Any

import pytest

from backend.story_state import StoryStateStore

METHODS = ("create_entity", "get_entity", "list_entities", "list_entity_options", "update_entity", "delete_entity")


@pytest.fixture
def deterministic_ids(monkeypatch):
    counter = itertools.count(1)

    def fake_new_id(prefix: str) -> str:
        return f"{prefix}_id{next(counter)}"

    monkeypatch.setattr(StoryStateStore, "_new_id", staticmethod(fake_new_id))


def _scrub(value: Any) -> Any:
    """Replace volatile wall-clock fields so the golden is stable."""
    if isinstance(value, dict):
        return {
            key: ("<ts>" if key in {"created_at", "updated_at"} and isinstance(item, str) else _scrub(item))
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_scrub(item) for item in value]
    return value


def _scenario(tmp_path: Path) -> dict[str, Any]:
    store = StoryStateStore(tmp_path, project_id="alpha")
    created = store.create_entity(kind="character", name="示例人物", summary="刀客", aliases=["示例人物"])
    got = store.get_entity(created["id"])
    listed = store.list_entities()
    options = store.list_entity_options()
    updated = store.update_entity(
        created["id"], expected_revision_id=created["revision_id"], summary="改过"
    )
    listed_query = store.list_entities(kind="character", query="示例")
    deleted = store.delete_entity(created["id"], expected_revision_id=updated["revision_id"])
    return {
        "created": created,
        "got": got,
        "listed": listed,
        "options": options,
        "updated": updated,
        "listed_query": listed_query,
        "deleted": deleted,
        "after_delete": store.get_entity(created["id"]),
    }


def test_the_entity_read_write_cycle_is_unchanged_by_the_lift(tmp_path, deterministic_ids) -> None:
    observed = _scrub(_scenario(tmp_path))
    if os.environ.get("ENTITY_REPO_CAPTURE"):
        print(json.dumps(observed, ensure_ascii=True, indent=1, sort_keys=True))
        return
    assert observed == GOLDEN, json.dumps(
        {"observed": observed, "golden": GOLDEN}, ensure_ascii=True, indent=1, sort_keys=True
    )


def test_owner_module_is_importable() -> None:
    module = __import__("backend.story_entities_repository", fromlist=["*"])
    for name in METHODS:
        assert callable(getattr(module, name, None)), f"backend.story_entities_repository 缺少 {name}"


@pytest.mark.parametrize("name", METHODS)
def test_the_store_keeps_every_entity_entry_point(name: str) -> None:
    assert callable(getattr(StoryStateStore, name, None)), f"StoryStateStore 丢了 {name}"


def test_owner_module_does_not_import_the_store_back() -> None:
    path = Path(__file__).resolve().parents[1] / "backend" / "story_entities_repository.py"
    assert path.exists(), f"backend/story_entities_repository.py 还没有落地：{path}"
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = "." * node.level + (node.module or "")
            imported.add(base)
            imported.update(f"{base}.{alias.name}" for alias in node.names)
    offenders = sorted(name for name in imported if name.split(".")[-1] == "story_state")
    assert offenders == [], f"仓库模块回指 facade：{offenders}"


GOLDEN: dict[str, Any] = json.loads(
    r"""
{
 "after_delete": null,
 "created": {
  "aliases": [
   "\u793a\u4f8b\u4eba\u7269"
  ],
  "created_at": "<ts>",
  "id": "ent_id1",
  "kind": "character",
  "metadata": {},
  "name": "\u793a\u4f8b\u4eba\u7269",
  "project_id": "alpha",
  "revision_id": "rev_id2",
  "source_stamp": null,
  "status": "active",
  "summary": "\u5200\u5ba2",
  "updated_at": "<ts>"
 },
 "deleted": {
  "aliases": [
   "\u793a\u4f8b\u4eba\u7269"
  ],
  "created_at": "<ts>",
  "id": "ent_id1",
  "kind": "character",
  "metadata": {},
  "name": "\u793a\u4f8b\u4eba\u7269",
  "project_id": "alpha",
  "revision_id": "rev_id3",
  "source_stamp": null,
  "status": "active",
  "summary": "\u6539\u8fc7",
  "updated_at": "<ts>"
 },
 "got": {
  "aliases": [
   "\u793a\u4f8b\u4eba\u7269"
  ],
  "created_at": "<ts>",
  "id": "ent_id1",
  "kind": "character",
  "metadata": {},
  "name": "\u793a\u4f8b\u4eba\u7269",
  "project_id": "alpha",
  "revision_id": "rev_id2",
  "source_stamp": null,
  "status": "active",
  "summary": "\u5200\u5ba2",
  "updated_at": "<ts>"
 },
 "listed": [
  {
   "aliases": [
    "\u793a\u4f8b\u4eba\u7269"
   ],
   "created_at": "<ts>",
   "id": "ent_id1",
   "kind": "character",
   "metadata": {},
   "name": "\u793a\u4f8b\u4eba\u7269",
   "project_id": "alpha",
   "revision_id": "rev_id2",
   "source_stamp": null,
   "status": "active",
   "summary": "\u5200\u5ba2",
   "updated_at": "<ts>"
  }
 ],
 "listed_query": [
  {
   "aliases": [
    "\u793a\u4f8b\u4eba\u7269"
   ],
   "created_at": "<ts>",
   "id": "ent_id1",
   "kind": "character",
   "metadata": {},
   "name": "\u793a\u4f8b\u4eba\u7269",
   "project_id": "alpha",
   "revision_id": "rev_id3",
   "source_stamp": null,
   "status": "active",
   "summary": "\u6539\u8fc7",
   "updated_at": "<ts>"
  }
 ],
 "options": [
  {
   "aliases": [
    "\u793a\u4f8b\u4eba\u7269"
   ],
   "definition": "\u5200\u5ba2",
   "id": "ent_id1",
   "kind": "character",
   "label": "\u793a\u4f8b\u4eba\u7269",
   "matched_by": "definition",
   "project_id": "alpha",
   "status": "active"
  }
 ],
 "updated": {
  "aliases": [
   "\u793a\u4f8b\u4eba\u7269"
  ],
  "created_at": "<ts>",
  "id": "ent_id1",
  "kind": "character",
  "metadata": {},
  "name": "\u793a\u4f8b\u4eba\u7269",
  "project_id": "alpha",
  "revision_id": "rev_id3",
  "source_stamp": null,
  "status": "active",
  "summary": "\u6539\u8fc7",
  "updated_at": "<ts>"
 }
}
"""
)
