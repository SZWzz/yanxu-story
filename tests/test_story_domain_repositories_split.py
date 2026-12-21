"""D1/D4 + behaviour guards for the write-side domain repositories (step 6b).

Each ``backend/story_<domain>_repository.py`` owns a domain's public reads/writes
and receives the store as the shared connection/transaction owner. The store
keeps same-signature facades, and the repositories must not import the
``story_state`` facade back.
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

REPO_ROOT = Path(__file__).resolve().parents[1]

OWNERS: dict[str, tuple[str, ...]] = {
    "backend.story_entities_repository": (
        "create_entity", "get_entity", "list_entities", "list_entity_options", "update_entity", "delete_entity",
    ),
    "backend.story_catalog_repository": (
        "create_catalog", "get_catalog", "list_catalogs", "move_catalog", "delete_catalog",
        "add_catalog_member", "list_catalog_members", "move_catalog_member", "remove_catalog_member",
    ),
    "backend.story_fact_repository": (
        "validate_fact_input", "create_fact", "get_fact", "list_facts", "update_fact", "delete_fact",
    ),
    "backend.story_event_repository": (
        "create_event", "update_event", "delete_event", "get_event", "list_events",
    ),
    "backend.story_chapter_repository": (
        "create_chapter", "get_chapter", "find_chapter_by_note_path", "list_chapters", "chapter_sequence",
        "chapter_id_by_note_path", "list_chapter_revisions", "update_chapter_note_path", "update_chapter",
    ),
    "backend.story_thread_repository": (
        "create_thread", "get_thread", "list_threads", "update_thread", "delete_thread",
    ),
    "backend.story_relationship_repository": (
        "validate_relationship_input", "create_relationship", "get_relationship", "update_relationship",
        "delete_relationship", "list_relationships", "add_relationship_episode", "get_relationship_episode",
        "list_relationship_episodes", "remove_relationship_episode", "relationship_episode_at",
    ),
    "backend.story_position_repository": (
        "create_position", "get_position", "list_positions", "add_position_precedence",
        "add_position_cause", "position_order",
    ),
    "backend.story_thread_node_repository": (
        "add_thread_node", "get_thread_node", "list_thread_nodes", "update_thread_node",
        "remove_thread_node", "thread_roadmap", "thread_progress_at",
    ),
    "backend.story_cognition_repository": (
        "record_cognition", "get_cognition", "list_cognitions", "remove_cognition", "update_cognition",
        "record_disclosure", "get_disclosure", "list_disclosures", "remove_disclosure", "update_disclosure",
    ),
    "backend.story_scope_repository": (
        "record_scope", "filter_records_for_scope",
    ),
    "backend.story_asset_repository": (
        "add_asset", "list_assets", "remove_asset", "asset_count",
    ),
    "backend.story_project_repository": (
        "get_project", "list_projects", "project_has_story_data", "create_project", "claim_project",
        "update_project", "delete_project",
    ),
    "backend.story_commit_repository": (
        "create_proposal", "list_proposals", "get_proposal", "set_proposal_status", "create_commit",
        "get_commit", "diff_commit", "list_commits", "restore_commit",
    ),
    "backend.story_visibility_repository": (
        "add_visibility_grant", "list_visibility_grants", "remove_visibility_grant",
    ),
    "backend.story_diagnostics_repository": (
        "record_types_for_ids", "judgeable_records", "locate_record", "list_diagnostics",
    ),
    "backend.story_agent_memory_repository": (
        "get_agent_profile", "bump_agent_memory_revision",
    ),
    "backend.story_search_repository": (
        "search_story",
    ),
}


@pytest.fixture
def deterministic_ids(monkeypatch):
    counter = itertools.count(1)
    monkeypatch.setattr(
        StoryStateStore, "_new_id", staticmethod(lambda prefix: f"{prefix}_id{next(counter)}")
    )


def _scrub(value: Any) -> Any:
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
    shen = store.create_entity(kind="character", name="示例人物")
    lin = store.create_entity(kind="character", name="甲示例")
    chapter = store.create_chapter(note_path="chapters/one.md", title="第一章", status="drafting")
    thread = store.create_thread(title="失踪的灯", entity_ids=[shen["id"]], chapter_ids=[chapter["id"]])
    fact = store.create_fact(subject_entity_id=shen["id"], predicate="witnessed", object_value="灯标被挪过")
    event = store.create_event(title="灯灭了", summary="")
    catalog = store.create_catalog(name="角色表")
    store.add_catalog_member(catalog["id"], record_type="entity", record_id=shen["id"])
    return {
        "entities": store.list_entities(),
        "entity_options": store.list_entity_options(),
        "chapter": store.get_chapter(chapter["id"]),
        "chapters": store.list_chapters(),
        "chapter_sequence": store.chapter_sequence(),
        "thread": store.get_thread(thread["id"]),
        "threads": store.list_threads(),
        "fact": store.get_fact(fact["id"]),
        "facts": store.list_facts(),
        "catalog": store.get_catalog(catalog["id"]),
        "catalogs": store.list_catalogs(),
        "catalog_members": store.list_catalog_members(catalog["id"]),
        "event_created": event,
    }


def test_the_domain_read_write_snapshot_is_unchanged_by_the_lift(tmp_path, deterministic_ids) -> None:
    observed = _scrub(_scenario(tmp_path))
    if os.environ.get("DOMAIN_REPO_CAPTURE"):
        print(json.dumps(observed, ensure_ascii=True, indent=1, sort_keys=True))
        return
    assert observed == GOLDEN, json.dumps(
        {"observed": observed, "golden": GOLDEN}, ensure_ascii=True, indent=1, sort_keys=True
    )


@pytest.mark.parametrize("module_name", sorted(OWNERS))
def test_owner_module_is_importable(module_name: str) -> None:
    module = __import__(module_name, fromlist=["*"])
    missing = sorted(name for name in OWNERS[module_name] if not callable(getattr(module, name, None)))
    assert missing == [], f"{module_name} 缺少：{missing}"


@pytest.mark.parametrize("name", sorted({n for names in OWNERS.values() for n in names}))
def test_the_store_keeps_every_domain_entry_point(name: str) -> None:
    assert callable(getattr(StoryStateStore, name, None)), f"StoryStateStore 丢了 {name}"


@pytest.mark.parametrize("module_name", sorted(OWNERS))
def test_owner_modules_do_not_import_the_store_back(module_name: str) -> None:
    path = REPO_ROOT / (module_name.replace(".", "/") + ".py")
    assert path.exists(), f"{module_name} 还没有落地：{path}"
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
    assert offenders == [], f"{module_name} 回指 facade：{offenders}"


GOLDEN: dict[str, Any] = json.loads(
    r"""{
 "catalog": {
  "created_at": "<ts>",
  "id": "cat_id12",
  "metadata": {},
  "name": "\u89d2\u8272\u8868",
  "parent_id": null,
  "position": 1,
  "project_id": "alpha",
  "revision_id": "1",
  "updated_at": "<ts>"
 },
 "catalog_members": [
  {
   "catalog_id": "cat_id12",
   "created_at": "<ts>",
   "id": "catm_id13",
   "position": 1,
   "project_id": "alpha",
   "record_id": "ent_id1",
   "record_type": "entity",
   "updated_at": "<ts>"
  }
 ],
 "catalogs": [
  {
   "created_at": "<ts>",
   "id": "cat_id12",
   "metadata": {},
   "name": "\u89d2\u8272\u8868",
   "parent_id": null,
   "position": 1,
   "project_id": "alpha",
   "revision_id": "1",
   "updated_at": "<ts>"
  }
 ],
 "chapter": {
  "content_hash": "",
  "contract": {},
  "created_at": "<ts>",
  "current_revision_id": "chapter_rev_id6",
  "id": "chapter_id5",
  "note_path": "chapters/one.md",
  "participant_entity_ids": [],
  "pov_entity_id": null,
  "project_id": "alpha",
  "status": "drafting",
  "title": "\u7b2c\u4e00\u7ae0",
  "updated_at": "<ts>"
 },
 "chapter_sequence": [
  {
   "content_hash": "",
   "contract": {},
   "created_at": "<ts>",
   "current_revision_id": "chapter_rev_id6",
   "id": "chapter_id5",
   "note_path": "chapters/one.md",
   "participant_entity_ids": [],
   "pov_entity_id": null,
   "project_id": "alpha",
   "status": "drafting",
   "title": "\u7b2c\u4e00\u7ae0",
   "updated_at": "<ts>"
  }
 ],
 "chapters": [
  {
   "content_hash": "",
   "contract": {},
   "created_at": "<ts>",
   "current_revision_id": "chapter_rev_id6",
   "id": "chapter_id5",
   "note_path": "chapters/one.md",
   "participant_entity_ids": [],
   "pov_entity_id": null,
   "project_id": "alpha",
   "status": "drafting",
   "title": "\u7b2c\u4e00\u7ae0",
   "updated_at": "<ts>"
  }
 ],
 "entities": [
  {
   "aliases": [],
   "created_at": "<ts>",
   "id": "ent_id3",
   "kind": "character",
   "metadata": {},
   "name": "\u7532\u793a\u4f8b",
   "project_id": "alpha",
   "revision_id": "rev_id4",
   "source_stamp": null,
   "status": "active",
   "summary": "",
   "updated_at": "<ts>"
  },
  {
   "aliases": [],
   "created_at": "<ts>",
   "id": "ent_id1",
   "kind": "character",
   "metadata": {},
   "name": "\u793a\u4f8b\u4eba\u7269",
   "project_id": "alpha",
   "revision_id": "rev_id2",
   "source_stamp": null,
   "status": "active",
   "summary": "",
   "updated_at": "<ts>"
  }
 ],
 "entity_options": [
  {
   "aliases": [],
   "definition": "",
   "id": "ent_id3",
   "kind": "character",
   "label": "\u7532\u793a\u4f8b",
   "matched_by": "definition",
   "project_id": "alpha",
   "status": "active"
  },
  {
   "aliases": [],
   "definition": "",
   "id": "ent_id1",
   "kind": "character",
   "label": "\u793a\u4f8b\u4eba\u7269",
   "matched_by": "definition",
   "project_id": "alpha",
   "status": "active"
  }
 ],
 "event_created": {
  "created_at": "<ts>",
  "evidence": [],
  "id": "evt_id11",
  "metadata": {},
  "occurrence": "occurred",
  "position_id": null,
  "project_id": "alpha",
  "revision_id": "1",
  "summary": "",
  "title": "\u706f\u706d\u4e86",
  "updated_at": "<ts>"
 },
 "fact": {
  "confidence": "confirmed",
  "created_at": "<ts>",
  "evidence": [],
  "id": "fact_id10",
  "metadata": {},
  "notes": "",
  "object_entity_id": null,
  "object_value": "\u706f\u6807\u88ab\u632a\u8fc7",
  "predicate": "witnessed",
  "project_id": "alpha",
  "revision_id": "rev_id9",
  "source": "author",
  "source_stamp": null,
  "status": "active",
  "subject_entity_id": "ent_id1",
  "updated_at": "<ts>",
  "valid_from": null,
  "valid_to": null
 },
 "facts": [
  {
   "confidence": "confirmed",
   "created_at": "<ts>",
   "evidence": [],
   "id": "fact_id10",
   "metadata": {},
   "notes": "",
   "object_entity_id": null,
   "object_value": "\u706f\u6807\u88ab\u632a\u8fc7",
   "predicate": "witnessed",
   "project_id": "alpha",
   "revision_id": "rev_id9",
   "source": "author",
   "source_stamp": null,
   "status": "active",
   "subject_entity_id": "ent_id1",
   "updated_at": "<ts>",
   "valid_from": null,
   "valid_to": null
  }
 ],
 "thread": {
  "chapter_ids": [
   "chapter_id5"
  ],
  "created_at": "<ts>",
  "entity_ids": [
   "ent_id1"
  ],
  "id": "thread_id8",
  "metadata": {},
  "payoff_max_chapter": null,
  "payoff_min_chapter": null,
  "payoff_priority": "normal",
  "project_id": "alpha",
  "revision_id": "rev_id7",
  "source_stamp": null,
  "status": "open",
  "summary": "",
  "thread_kind": "plot",
  "title": "\u5931\u8e2a\u7684\u706f",
  "updated_at": "<ts>"
 },
 "threads": [
  {
   "chapter_ids": [
    "chapter_id5"
   ],
   "created_at": "<ts>",
   "entity_ids": [
    "ent_id1"
   ],
   "id": "thread_id8",
   "metadata": {},
   "payoff_max_chapter": null,
   "payoff_min_chapter": null,
   "payoff_priority": "normal",
   "project_id": "alpha",
   "revision_id": "rev_id7",
   "source_stamp": null,
   "status": "open",
   "summary": "",
   "thread_kind": "plot",
   "title": "\u5931\u8e2a\u7684\u706f",
   "updated_at": "<ts>"
  }
 ]
}"""
)
