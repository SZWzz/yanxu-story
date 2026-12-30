"""D1/D4 + behaviour guards for the commit snapshot/restore protocol (step 6c).

``backend.story_commit_protocol`` defines one ``SnapshotDomain`` per domain
(``snapshot(store)`` / ``restore(store, connection, snapshot, context)``); the
store keeps the connection/transaction and same-signature facades.  ``GOLDEN``
is a commit -> mutate -> restore cycle captured before the lift
(``COMMIT_PROTOCOL_CAPTURE=1``).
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

STORE_METHODS = (
    "_restore_catalog_rows",
    "_restore_story_phase_rows",
    "_restore_visibility_grant_rows",
    "_restore_asset_rows",
    "_restore_cognition_rows",
    "_restore_workflow_rows",
    "_workflow_snapshot_rows",
    "create_commit",
    "get_commit",
    "diff_commit",
    "restore_commit",
)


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
    chapter = store.create_chapter(note_path="chapters/one.md", title="第一章", status="drafting")
    catalog = store.create_catalog(name="角色表")
    member = store.add_catalog_member(catalog["id"], record_type="entity", record_id=shen["id"])
    store.record_cognition(knower_entity_id=shen["id"], record_type="chapter", record_id=chapter["id"], stance="knows")
    before = store.create_commit(message="checkpoint")

    store.create_entity(kind="character", name="甲示例")
    store.update_chapter(chapter["id"], expected_revision_id=store.get_chapter(chapter["id"])["current_revision_id"], title="改过的标题")
    store.remove_catalog_member(member["id"])
    store.create_catalog(name="临时目录")
    entity_names_after_mutation = sorted(row["name"] for row in store.list_entities())

    restored = store.restore_commit(before["id"])
    commit = store.get_commit(before["id"]) or {}
    return _scrub({
        "commit_keys": sorted((commit.get("snapshot") or {}).keys()),
        "entity_names_after_mutation": entity_names_after_mutation,
        "entity_names_after_restore": sorted(row["name"] for row in store.list_entities()),
        "chapter_title_after_restore": store.get_chapter(chapter["id"])["title"],
        "catalogs_after_restore": [row["name"] for row in store.list_catalogs()],
        "cognitions_after_restore": [row["record_type"] for row in store.list_cognitions()],
        "restored_from": restored["restored_from"],
    })


def test_the_commit_restore_cycle_is_unchanged_by_the_protocol_lift(tmp_path, deterministic_ids) -> None:
    observed = _scenario(tmp_path)
    if os.environ.get("COMMIT_PROTOCOL_CAPTURE"):
        print(json.dumps(observed, ensure_ascii=True, indent=1, sort_keys=True))
        return
    assert observed == GOLDEN, json.dumps(
        {"observed": observed, "golden": GOLDEN}, ensure_ascii=True, indent=1, sort_keys=True
    )


def test_owner_module_is_importable() -> None:
    module = __import__("backend.story_commit_protocol", fromlist=["*"])
    assert callable(getattr(module, "SnapshotDomain", None))
    domains = getattr(module, "SNAPSHOT_DOMAINS", None)
    assert isinstance(domains, tuple) and domains, "SNAPSHOT_DOMAINS 必须是按序非空的领域表"
    for domain in domains:
        assert callable(domain.snapshot), f"{domain.name} 缺 snapshot"
        assert callable(domain.restore), f"{domain.name} 缺 restore"
    for name in ("restore_catalog_rows", "restore_story_phase_rows", "restore_visibility_grant_rows",
                 "restore_asset_rows", "restore_cognition_rows", "restore_workflow_rows", "workflow_snapshot_rows"):
        assert callable(getattr(module, name, None)), f"backend.story_commit_protocol 缺少 {name}"


@pytest.mark.parametrize("name", STORE_METHODS)
def test_the_store_keeps_every_commit_entry_point(name: str) -> None:
    assert callable(getattr(StoryStateStore, name, None)), f"StoryStateStore 丢了 {name}"


def test_owner_module_does_not_import_the_store_back() -> None:
    path = Path(__file__).resolve().parents[1] / "backend" / "story_commit_protocol.py"
    assert path.exists(), f"backend/story_commit_protocol.py 还没有落地：{path}"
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
    assert offenders == [], f"提交协议模块回指 facade：{offenders}"


#: 2026-12-02 重抓（`COMMIT_PROTOCOL_CAPTURE=1`）：相对旧 golden 只多了快照的两个新域
#: `state_changes`、`time_settings`；`entity_names_*`、`chapter_title_after_restore`、
#: `catalogs_after_restore`、`cognitions_after_restore`、`restored_from` 逐字未变 ——
#: 也就是说恢复语义没变，只是快照多记了两类事实。
GOLDEN: dict[str, Any] = json.loads(
    r"""{
 "catalogs_after_restore": [
  "\u89d2\u8272\u8868"
 ],
 "chapter_title_after_restore": "\u7b2c\u4e00\u7ae0",
 "cognitions_after_restore": [
  "chapter"
 ],
 "commit_keys": [
  "assets",
  "audits",
  "blueprint_heads",
  "blueprint_revisions",
  "catalog_members",
  "catalogs",
  "chapters",
  "cognitions",
  "disclosures",
  "entities",
  "events",
  "facts",
  "findings",
  "job_events",
  "jobs",
  "material_bindings",
  "material_field_bindings",
  "material_fields",
  "material_options",
  "material_preference_order",
  "material_preferences",
  "material_tags",
  "material_templates",
  "material_types",
  "material_values",
  "narrative",
  "position_edges",
  "positions",
  "project",
  "proposal_meta",
  "relationship_episodes",
  "relationships",
  "settlements",
  "state_changes",
  "story_entity_profiles",
  "story_entity_resources",
  "story_faction_profiles",
  "story_object_profiles",
  "story_organization_profiles",
  "story_place_profiles",
  "story_resource_deltas",
  "story_term_profiles",
  "story_world_profiles",
  "story_world_rule_profiles",
  "thread_nodes",
  "threads",
  "time_settings",
  "visibility_grants",
  "waivers"
 ],
 "entity_names_after_mutation": [
  "\u7532\u793a\u4f8b",
  "\u793a\u4f8b\u4eba\u7269"
 ],
 "entity_names_after_restore": [
  "\u793a\u4f8b\u4eba\u7269"
 ],
 "restored_from": "commit_id8"
}"""
)
