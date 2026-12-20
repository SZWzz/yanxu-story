"""D1/D4 + behaviour guards for the read-side Story graph projection split (step 6a).

Plan: docs/superpowers/plans/2026-10-02-backend-monolith-extraction-plan.md step 6.
The store keeps the connection/transaction, the SQL reads and the scope judgment;
``backend.story_graph_projection`` owns only the pure DTO shaping (bounded
neighborhood and scoped graph), so a database is not needed to test the shape.

* D1: ``StoryStateStore`` keeps every public graph entry point.
* D4: the projection module must not import ``backend.story_state`` back.
* behaviour: ``GOLDEN`` is the public graph output captured *before* the lift
  (``GRAPH_PROJECTION_CAPTURE=1``) and must not change.
"""

from __future__ import annotations

import ast
import importlib
import itertools
import json
import os
from pathlib import Path
from typing import Any

import pytest

from backend.story_state import StoryStateStore

PUBLIC_METHODS = (
    "story_graph",
    "story_graph_neighborhood",
    "story_graph_for_scope",
    "_story_graph_for_scope_snapshot",
)


@pytest.fixture
def deterministic_ids(monkeypatch):
    """The golden must not depend on random uuid4 ids."""
    counter = itertools.count(1)

    def fake_new_id(prefix: str) -> str:
        return f"{prefix}_id{next(counter)}"

    monkeypatch.setattr(StoryStateStore, "_new_id", staticmethod(fake_new_id))


def _store(tmp_path: Path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    shen = store.create_entity(kind="character", name="示例人物")
    lin = store.create_entity(kind="character", name="甲示例")
    light = store.create_entity(kind="location", name="灯塔")
    chapter = store.create_chapter(note_path="chapters/one.md", title="第一章", status="drafting")
    thread = store.create_thread(
        title="失踪的灯",
        entity_ids=[shen["id"], light["id"]],
        chapter_ids=[chapter["id"]],
    )
    relationship = store.create_relationship(
        source_entity_id=shen["id"],
        target_entity_id=lin["id"],
        relation_type="friend",
    )
    fact = store.create_fact(
        subject_entity_id=shen["id"],
        predicate="witnessed",
        object_entity_id=light["id"],
        object_value="灯标被挪过",
    )
    return store, {
        "shen": shen["id"],
        "lin": lin["id"],
        "light": light["id"],
        "chapter": chapter["id"],
        "thread": thread["id"],
        "relationship": relationship["id"],
        "fact": fact["id"],
    }


def _projection(tmp_path: Path) -> dict[str, Any]:
    store, ids = _store(tmp_path)
    return {
        "graph": store.story_graph(),
        "scoped_author": store.story_graph_for_scope(),
        "scoped_pov": store.story_graph_for_scope(viewer_entity_id=ids["shen"]),
        "neighborhood_entity_depth1": store.story_graph_neighborhood(
            focus_type="entity", focus_id=ids["shen"], depth=1
        ),
        "neighborhood_entity_depth2": store.story_graph_neighborhood(
            focus_type="entity", focus_id=ids["shen"], depth=2
        ),
        "neighborhood_thread": store.story_graph_neighborhood(
            focus_type="thread", focus_id=ids["thread"], depth=1
        ),
    }


def test_the_public_graph_dto_is_unchanged_by_the_projection_lift(tmp_path, deterministic_ids) -> None:
    observed = _projection(tmp_path)
    if os.environ.get("GRAPH_PROJECTION_CAPTURE"):
        print(json.dumps(observed, ensure_ascii=True, indent=1, sort_keys=True))
        return
    assert observed == GOLDEN, json.dumps(
        {"observed": observed, "golden": GOLDEN}, ensure_ascii=True, indent=1, sort_keys=True
    )


def test_owner_module_is_importable() -> None:
    module = importlib.import_module("backend.story_graph_projection")
    for name in ("graph_scope_judgeables", "build_scoped_graph_response", "neighborhood_adjacency_query", "build_neighborhood_response"):
        assert callable(getattr(module, name, None)), f"backend.story_graph_projection 缺少 {name}"


@pytest.mark.parametrize("name", PUBLIC_METHODS)
def test_the_store_keeps_every_public_graph_entry_point(name: str) -> None:
    assert callable(getattr(StoryStateStore, name, None)), f"StoryStateStore 丢了 {name}"


def test_owner_module_does_not_import_the_store_back() -> None:
    path = Path(__file__).resolve().parents[1] / "backend" / "story_graph_projection.py"
    assert path.exists(), f"backend/story_graph_projection.py 还没有落地：{path}"
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = "." * node.level + (node.module or "")
            imported.add(base)
            imported.update(f"{base}.{alias.name}" for alias in node.names)
    offenders = sorted(name for name in imported if "story_state" in name.split("."))
    assert offenders == [], f"投影模块回指 facade（会重新拉出读侧依赖环）：{offenders}"


GOLDEN: dict[str, Any] = json.loads(
    r"""{
 "graph": {
  "edges": [
   {
    "family": "relationship",
    "id": "rel_id12",
    "source": "ent_id1",
    "status": "active",
    "target": "ent_id3",
    "type": "friend"
   },
   {
    "family": "fact",
    "id": "fact_id15",
    "label": "witnessed",
    "source": "ent_id1",
    "status": "active",
    "target": "ent_id5",
    "type": "fact"
   },
   {
    "family": "thread",
    "id": "thread_id10:ent_id1",
    "source": "thread_id10",
    "status": "open",
    "target": "ent_id1",
    "type": "thread"
   },
   {
    "family": "thread",
    "id": "thread_id10:ent_id5",
    "source": "thread_id10",
    "status": "open",
    "target": "ent_id5",
    "type": "thread"
   },
   {
    "family": "thread",
    "id": "thread_id10:chapter_id7",
    "source": "thread_id10",
    "status": "open",
    "target": "chapter_id7",
    "type": "thread"
   }
  ],
  "nodes": [
   {
    "aliases": [],
    "id": "ent_id5",
    "kind": "location",
    "label": "\u706f\u5854",
    "status": "active",
    "summary": "",
    "type": "entity"
   },
   {
    "aliases": [],
    "id": "ent_id3",
    "kind": "character",
    "label": "\u7532\u793a\u4f8b",
    "status": "active",
    "summary": "",
    "type": "entity"
   },
   {
    "aliases": [],
    "id": "ent_id1",
    "kind": "character",
    "label": "\u793a\u4f8b\u4eba\u7269",
    "status": "active",
    "summary": "",
    "type": "entity"
   },
   {
    "id": "chapter_id7",
    "label": "\u7b2c\u4e00\u7ae0",
    "status": "drafting",
    "type": "chapter"
   },
   {
    "id": "thread_id10",
    "label": "\u5931\u8e2a\u7684\u706f",
    "status": "open",
    "type": "thread"
   }
  ]
 },
 "neighborhood_entity_depth1": {
  "edges": [
   {
    "family": "fact",
    "id": "fact_id15",
    "label": "witnessed",
    "level": 1,
    "source": "ent_id1",
    "source_type": "entity",
    "status": "active",
    "target": "ent_id5",
    "target_type": "entity",
    "type": "fact"
   },
   {
    "family": "relationship",
    "id": "rel_id12",
    "label": "friend",
    "level": 1,
    "source": "ent_id1",
    "source_type": "entity",
    "status": "active",
    "target": "ent_id3",
    "target_type": "entity",
    "type": "friend"
   },
   {
    "family": "thread",
    "id": "thread_id10:ent_id1",
    "label": "\u4eba\u7269",
    "level": 1,
    "source": "thread_id10",
    "source_type": "thread",
    "status": "open",
    "target": "ent_id1",
    "target_type": "entity",
    "type": "thread"
   }
  ],
  "nodes": [
   {
    "id": "ent_id1",
    "kind": "character",
    "label": "\u793a\u4f8b\u4eba\u7269",
    "level": 0,
    "status": "active",
    "type": "entity"
   },
   {
    "id": "ent_id3",
    "kind": "character",
    "label": "\u7532\u793a\u4f8b",
    "level": 1,
    "status": "active",
    "type": "entity"
   },
   {
    "id": "ent_id5",
    "kind": "location",
    "label": "\u706f\u5854",
    "level": 1,
    "status": "active",
    "type": "entity"
   },
   {
    "id": "thread_id10",
    "label": "\u5931\u8e2a\u7684\u706f",
    "level": 1,
    "status": "open",
    "type": "thread"
   }
  ],
  "page": {
   "can_continue": true,
   "continuation": "increase-depth",
   "depth": 1,
   "edge_limit": 200,
   "node_limit": 100,
   "truncated": false
  },
  "project_id": "alpha",
  "scope": {
   "at_position_id": null,
   "filtered": false,
   "limited": false,
   "purpose": "author_view",
   "reader_position_id": null,
   "viewer_entity_id": null
  }
 },
 "neighborhood_entity_depth2": {
  "edges": [
   {
    "family": "fact",
    "id": "fact_id15",
    "label": "witnessed",
    "level": 1,
    "source": "ent_id1",
    "source_type": "entity",
    "status": "active",
    "target": "ent_id5",
    "target_type": "entity",
    "type": "fact"
   },
   {
    "family": "relationship",
    "id": "rel_id12",
    "label": "friend",
    "level": 1,
    "source": "ent_id1",
    "source_type": "entity",
    "status": "active",
    "target": "ent_id3",
    "target_type": "entity",
    "type": "friend"
   },
   {
    "family": "thread",
    "id": "thread_id10:ent_id1",
    "label": "\u4eba\u7269",
    "level": 1,
    "source": "thread_id10",
    "source_type": "thread",
    "status": "open",
    "target": "ent_id1",
    "target_type": "entity",
    "type": "thread"
   },
   {
    "family": "thread",
    "id": "thread_id10:chapter_id7",
    "label": "\u7ae0\u8282",
    "level": 2,
    "source": "thread_id10",
    "source_type": "thread",
    "status": "open",
    "target": "chapter_id7",
    "target_type": "chapter",
    "type": "thread"
   },
   {
    "family": "thread",
    "id": "thread_id10:ent_id5",
    "label": "\u4eba\u7269",
    "level": 2,
    "source": "thread_id10",
    "source_type": "thread",
    "status": "open",
    "target": "ent_id5",
    "target_type": "entity",
    "type": "thread"
   }
  ],
  "nodes": [
   {
    "id": "ent_id1",
    "kind": "character",
    "label": "\u793a\u4f8b\u4eba\u7269",
    "level": 0,
    "status": "active",
    "type": "entity"
   },
   {
    "id": "ent_id3",
    "kind": "character",
    "label": "\u7532\u793a\u4f8b",
    "level": 1,
    "status": "active",
    "type": "entity"
   },
   {
    "id": "ent_id5",
    "kind": "location",
    "label": "\u706f\u5854",
    "level": 1,
    "status": "active",
    "type": "entity"
   },
   {
    "id": "thread_id10",
    "label": "\u5931\u8e2a\u7684\u706f",
    "level": 1,
    "status": "open",
    "type": "thread"
   },
   {
    "id": "chapter_id7",
    "label": "\u7b2c\u4e00\u7ae0",
    "level": 2,
    "status": "drafting",
    "type": "chapter"
   }
  ],
  "page": {
   "can_continue": false,
   "continuation": null,
   "depth": 2,
   "edge_limit": 200,
   "node_limit": 100,
   "truncated": false
  },
  "project_id": "alpha",
  "scope": {
   "at_position_id": null,
   "filtered": false,
   "limited": false,
   "purpose": "author_view",
   "reader_position_id": null,
   "viewer_entity_id": null
  }
 },
 "neighborhood_thread": {
  "edges": [
   {
    "family": "thread",
    "id": "thread_id10:chapter_id7",
    "label": "\u7ae0\u8282",
    "level": 1,
    "source": "thread_id10",
    "source_type": "thread",
    "status": "open",
    "target": "chapter_id7",
    "target_type": "chapter",
    "type": "thread"
   },
   {
    "family": "thread",
    "id": "thread_id10:ent_id1",
    "label": "\u4eba\u7269",
    "level": 1,
    "source": "thread_id10",
    "source_type": "thread",
    "status": "open",
    "target": "ent_id1",
    "target_type": "entity",
    "type": "thread"
   },
   {
    "family": "thread",
    "id": "thread_id10:ent_id5",
    "label": "\u4eba\u7269",
    "level": 1,
    "source": "thread_id10",
    "source_type": "thread",
    "status": "open",
    "target": "ent_id5",
    "target_type": "entity",
    "type": "thread"
   }
  ],
  "nodes": [
   {
    "id": "thread_id10",
    "label": "\u5931\u8e2a\u7684\u706f",
    "level": 0,
    "status": "open",
    "type": "thread"
   },
   {
    "id": "chapter_id7",
    "label": "\u7b2c\u4e00\u7ae0",
    "level": 1,
    "status": "drafting",
    "type": "chapter"
   },
   {
    "id": "ent_id1",
    "kind": "character",
    "label": "\u793a\u4f8b\u4eba\u7269",
    "level": 1,
    "status": "active",
    "type": "entity"
   },
   {
    "id": "ent_id5",
    "kind": "location",
    "label": "\u706f\u5854",
    "level": 1,
    "status": "active",
    "type": "entity"
   }
  ],
  "page": {
   "can_continue": true,
   "continuation": "increase-depth",
   "depth": 1,
   "edge_limit": 200,
   "node_limit": 100,
   "truncated": false
  },
  "project_id": "alpha",
  "scope": {
   "at_position_id": null,
   "filtered": false,
   "limited": false,
   "purpose": "author_view",
   "reader_position_id": null,
   "viewer_entity_id": null
  }
 },
 "scoped_author": {
  "edges": [
   {
    "family": "relationship",
    "id": "rel_id12",
    "scope": {
     "allowed": true,
     "asset_count": 0,
     "at_position_id": null,
     "coverage_gap": false,
     "degraded": false,
     "disclosed_at_position_id": null,
     "epistemic": "canon",
     "evidence_state": "none",
     "occurred_at_position_id": null,
     "pov_grant_count": 0,
     "purpose": "author_view",
     "reader_position_id": null,
     "reason": "",
     "reasons": [],
     "record_id": "rel_id12",
     "record_type": "relationship",
     "viewer_beliefs": [],
     "viewer_entity_id": null,
     "visibility": "public"
    },
    "source": "ent_id1",
    "status": "active",
    "target": "ent_id3",
    "type": "friend"
   },
   {
    "family": "fact",
    "id": "fact_id15",
    "label": "witnessed",
    "scope": {
     "allowed": true,
     "asset_count": 0,
     "at_position_id": null,
     "coverage_gap": false,
     "degraded": false,
     "disclosed_at_position_id": null,
     "epistemic": "canon",
     "evidence_state": "none",
     "occurred_at_position_id": null,
     "pov_grant_count": 0,
     "purpose": "author_view",
     "reader_position_id": null,
     "reason": "",
     "reasons": [],
     "record_id": "fact_id15",
     "record_type": "fact",
     "viewer_beliefs": [],
     "viewer_entity_id": null,
     "visibility": ""
    },
    "source": "ent_id1",
    "status": "active",
    "target": "ent_id5",
    "type": "fact"
   },
   {
    "family": "thread",
    "id": "thread_id10:ent_id1",
    "source": "thread_id10",
    "status": "open",
    "target": "ent_id1",
    "type": "thread"
   },
   {
    "family": "thread",
    "id": "thread_id10:ent_id5",
    "source": "thread_id10",
    "status": "open",
    "target": "ent_id5",
    "type": "thread"
   },
   {
    "family": "thread",
    "id": "thread_id10:chapter_id7",
    "source": "thread_id10",
    "status": "open",
    "target": "chapter_id7",
    "type": "thread"
   }
  ],
  "nodes": [
   {
    "aliases": [],
    "id": "ent_id5",
    "kind": "location",
    "label": "\u706f\u5854",
    "scope": {
     "allowed": true,
     "asset_count": 0,
     "at_position_id": null,
     "coverage_gap": false,
     "degraded": false,
     "disclosed_at_position_id": null,
     "epistemic": "canon",
     "evidence_state": "none",
     "occurred_at_position_id": null,
     "pov_grant_count": 0,
     "purpose": "author_view",
     "reader_position_id": null,
     "reason": "",
     "reasons": [],
     "record_id": "ent_id5",
     "record_type": "entity",
     "viewer_beliefs": [],
     "viewer_entity_id": null,
     "visibility": ""
    },
    "status": "active",
    "summary": "",
    "type": "entity"
   },
   {
    "aliases": [],
    "id": "ent_id3",
    "kind": "character",
    "label": "\u7532\u793a\u4f8b",
    "scope": {
     "allowed": true,
     "asset_count": 0,
     "at_position_id": null,
     "coverage_gap": false,
     "degraded": false,
     "disclosed_at_position_id": null,
     "epistemic": "canon",
     "evidence_state": "none",
     "occurred_at_position_id": null,
     "pov_grant_count": 0,
     "purpose": "author_view",
     "reader_position_id": null,
     "reason": "",
     "reasons": [],
     "record_id": "ent_id3",
     "record_type": "entity",
     "viewer_beliefs": [],
     "viewer_entity_id": null,
     "visibility": ""
    },
    "status": "active",
    "summary": "",
    "type": "entity"
   },
   {
    "aliases": [],
    "id": "ent_id1",
    "kind": "character",
    "label": "\u793a\u4f8b\u4eba\u7269",
    "scope": {
     "allowed": true,
     "asset_count": 0,
     "at_position_id": null,
     "coverage_gap": false,
     "degraded": false,
     "disclosed_at_position_id": null,
     "epistemic": "canon",
     "evidence_state": "none",
     "occurred_at_position_id": null,
     "pov_grant_count": 0,
     "purpose": "author_view",
     "reader_position_id": null,
     "reason": "",
     "reasons": [],
     "record_id": "ent_id1",
     "record_type": "entity",
     "viewer_beliefs": [],
     "viewer_entity_id": null,
     "visibility": ""
    },
    "status": "active",
    "summary": "",
    "type": "entity"
   },
   {
    "id": "chapter_id7",
    "label": "\u7b2c\u4e00\u7ae0",
    "scope": {
     "allowed": true,
     "asset_count": 0,
     "at_position_id": null,
     "coverage_gap": false,
     "degraded": false,
     "disclosed_at_position_id": null,
     "epistemic": "canon",
     "evidence_state": "none",
     "occurred_at_position_id": null,
     "pov_grant_count": 0,
     "purpose": "author_view",
     "reader_position_id": null,
     "reason": "",
     "reasons": [],
     "record_id": "chapter_id7",
     "record_type": "chapter",
     "viewer_beliefs": [],
     "viewer_entity_id": null,
     "visibility": ""
    },
    "status": "drafting",
    "type": "chapter"
   },
   {
    "id": "thread_id10",
    "label": "\u5931\u8e2a\u7684\u706f",
    "scope": {
     "allowed": true,
     "asset_count": 0,
     "at_position_id": null,
     "coverage_gap": false,
     "degraded": false,
     "disclosed_at_position_id": null,
     "epistemic": "canon",
     "evidence_state": "none",
     "occurred_at_position_id": null,
     "pov_grant_count": 0,
     "purpose": "author_view",
     "reader_position_id": null,
     "reason": "",
     "reasons": [],
     "record_id": "thread_id10",
     "record_type": "thread",
     "viewer_beliefs": [],
     "viewer_entity_id": null,
     "visibility": ""
    },
    "status": "open",
    "type": "thread"
   }
  ],
  "project_id": "alpha",
  "scope": {
   "at_position_id": null,
   "purpose": "author_view",
   "reader_position_id": null,
   "viewer_entity_id": null
  },
  "withheld": []
 },
 "scoped_pov": {
  "edges": [],
  "nodes": [
   {
    "aliases": [],
    "id": "ent_id5",
    "kind": "location",
    "label": "\u706f\u5854",
    "scope": {
     "allowed": true,
     "asset_count": 0,
     "at_position_id": null,
     "believed_content": "",
     "coverage_gap": false,
     "degraded": false,
     "disclosed_at_position_id": null,
     "epistemic": "canon",
     "evidence_state": "none",
     "occurred_at_position_id": null,
     "pov_grant_count": 0,
     "purpose": "pov_generation",
     "reader_position_id": null,
     "reason": "",
     "reasons": [],
     "record_id": "ent_id5",
     "record_type": "entity",
     "viewer_entity_id": "ent_id1",
     "visibility": ""
    },
    "status": "active",
    "summary": "",
    "type": "entity"
   },
   {
    "aliases": [],
    "id": "ent_id3",
    "kind": "character",
    "label": "\u7532\u793a\u4f8b",
    "scope": {
     "allowed": true,
     "asset_count": 0,
     "at_position_id": null,
     "believed_content": "",
     "coverage_gap": false,
     "degraded": false,
     "disclosed_at_position_id": null,
     "epistemic": "canon",
     "evidence_state": "none",
     "occurred_at_position_id": null,
     "pov_grant_count": 0,
     "purpose": "pov_generation",
     "reader_position_id": null,
     "reason": "",
     "reasons": [],
     "record_id": "ent_id3",
     "record_type": "entity",
     "viewer_entity_id": "ent_id1",
     "visibility": ""
    },
    "status": "active",
    "summary": "",
    "type": "entity"
   },
   {
    "aliases": [],
    "id": "ent_id1",
    "kind": "character",
    "label": "\u793a\u4f8b\u4eba\u7269",
    "scope": {
     "allowed": true,
     "asset_count": 0,
     "at_position_id": null,
     "believed_content": "",
     "coverage_gap": false,
     "degraded": false,
     "disclosed_at_position_id": null,
     "epistemic": "canon",
     "evidence_state": "none",
     "occurred_at_position_id": null,
     "pov_grant_count": 0,
     "purpose": "pov_generation",
     "reader_position_id": null,
     "reason": "",
     "reasons": [],
     "record_id": "ent_id1",
     "record_type": "entity",
     "viewer_entity_id": "ent_id1",
     "visibility": ""
    },
    "status": "active",
    "summary": "",
    "type": "entity"
   },
   {
    "id": "chapter_id7",
    "label": "\u7b2c\u4e00\u7ae0",
    "scope": {
     "allowed": true,
     "asset_count": 0,
     "at_position_id": null,
     "believed_content": "",
     "coverage_gap": false,
     "degraded": false,
     "disclosed_at_position_id": null,
     "epistemic": "canon",
     "evidence_state": "none",
     "occurred_at_position_id": null,
     "pov_grant_count": 0,
     "purpose": "pov_generation",
     "reader_position_id": null,
     "reason": "",
     "reasons": [],
     "record_id": "chapter_id7",
     "record_type": "chapter",
     "viewer_entity_id": "ent_id1",
     "visibility": ""
    },
    "status": "drafting",
    "type": "chapter"
   }
  ],
  "project_id": "alpha",
  "scope": {
   "at_position_id": null,
   "purpose": "pov_generation",
   "reader_position_id": null,
   "viewer_entity_id": "ent_id1"
  },
  "withheld": [
   {
    "coverage_gap": true,
    "epistemic": "unknown",
    "evidence_state": "none",
    "graph_kind": "node",
    "reason": "no cognition recorded for this viewer",
    "record_id": "thread_id10",
    "record_type": "thread"
   },
   {
    "coverage_gap": true,
    "epistemic": "unknown",
    "evidence_state": "none",
    "graph_kind": "edge",
    "reason": "no cognition recorded for this viewer",
    "record_id": "rel_id12",
    "record_type": "relationship"
   },
   {
    "coverage_gap": true,
    "epistemic": "unknown",
    "evidence_state": "none",
    "graph_kind": "edge",
    "reason": "no cognition recorded for this viewer",
    "record_id": "fact_id15",
    "record_type": "fact"
   }
  ]
 }
}"""
)
