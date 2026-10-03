"""D1/D2/D4 guards for the ``backend/story_state_base.py`` lift (step 6b-0).

Plan: docs/superpowers/plans/2026-10-02-backend-monolith-extraction-plan.md step 6.
Errors, validated enums and pure helpers move to a base module so per-domain
repositories can import them without importing the ``story_state`` facade back.

* D1: ``backend.story_state`` keeps every top-level binding it had at HEAD.
* D2: every moved name is the *same object* the base module exposes.
* D4: the base module must not import ``backend.story_state`` back.
"""

from __future__ import annotations

import ast
import importlib
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]

FROZEN_SURFACE = frozenset(
    ['AGENT_SCHEMA_VERSION', 'Any', 'CHAPTER_STATUSES', 'COGNITION_BEARING_RECORD_TYPES', 'COGNITION_STANCES', 'COGNITION_STANCE_ALIASES', 'COGNITION_STANCE_EPISTEMICS', 'ContextVar', 'ENTITY_KINDS', 'ENTITY_STATUSES', 'EPISODE_OCCURRENCES', 'EPISODE_ORIGINS', 'FACT_STATUSES', 'Iterable', 'Iterator', 'Mapping', 'POSITION_EDGE_KINDS', 'PROJECT_ID_RE', 'PROPOSAL_STATUSES', 'Path', 'RELATION_CONFIDENCES', 'RELATION_SOURCES', 'RELATION_STATUSES', 'RELATION_TYPES', 'RELATION_TYPE_ALIASES', 'RELATION_TYPE_ALIASES_BY_ID', 'RELATION_VISIBILITIES', 'SCHEMA_NAME', 'SCHEMA_VERSION', 'SCOPE_RECORD_TYPES', 'STORY_ENTITY_NAME_MAX_CHARS', 'STORY_ENTITY_SUMMARY_MAX_CHARS', 'STORY_QUERY_MAX_CHARS', 'STORY_SCHEMA_VERSION', 'StoryStateError', 'StoryStateStore', 'StoryRevisionError', 'StoryTimelineRuleError', 'THREAD_NODE_STAGES', 'THREAD_NODE_STAGE_ALIASES', 'THREAD_NODE_STAGE_LABELS', 'THREAD_STATUSES', 'VISIBILITY_CARRIER_TABLES', '_ClosingConnection', '_ConnectionScopeProxy', '_TransactionConnectionProxy', '_json_value', '_normalized_relation_key', '_now', '_pagination_window', '_schema_pending_work', '_schema_shape', 'build_story_graph', 'canonical_relation_type', 'contextmanager', 'datetime', 'hashlib', 'initialize_extension_schema', 'interval_for_episode', 'intervals_conflict', 'json', 'open_readonly', 'os', 're', 'resolve_thread_node_stage', 'shutil', 'sqlite3', 'tempfile', 'timezone', 'uuid']
)

MOVED = (
    "PROJECT_ID_RE",
    "ENTITY_KINDS",
    "ENTITY_STATUSES",
    "STORY_ENTITY_NAME_MAX_CHARS",
    "STORY_ENTITY_SUMMARY_MAX_CHARS",
    "STORY_QUERY_MAX_CHARS",
    "PROPOSAL_STATUSES",
    "RELATION_STATUSES",
    "RELATION_VISIBILITIES",
    "RELATION_SOURCES",
    "RELATION_CONFIDENCES",
    "COGNITION_STANCES",
    "COGNITION_STANCE_ALIASES",
    "COGNITION_STANCE_EPISTEMICS",
    "SCOPE_RECORD_TYPES",
    "COGNITION_BEARING_RECORD_TYPES",
    "VISIBILITY_CARRIER_TABLES",
    "CHAPTER_STATUSES",
    "FACT_STATUSES",
    "THREAD_STATUSES",
    "SCHEMA_NAME",
    "SCHEMA_VERSION",
    "RELATION_TYPES",
    "RELATION_TYPE_ALIASES_BY_ID",
    "_normalized_relation_key",
    "RELATION_TYPE_ALIASES",
    "canonical_relation_type",
    "StoryStateError",
    "StoryRevisionError",
    "_now",
    "_json_value",
    "_pagination_window",
)


def test_base_module_is_importable() -> None:
    module = importlib.import_module("backend.story_state_base")
    missing = sorted(name for name in MOVED if not hasattr(module, name))
    assert missing == [], f"backend.story_state_base 缺少：{missing}"


def test_facade_still_exposes_every_pre_split_binding() -> None:
    facade = importlib.import_module("backend.story_state")
    missing = sorted(name for name in FROZEN_SURFACE if not hasattr(facade, name))
    assert missing == [], f"backend.story_state 丢了搬移前存在的名字：{missing}"


@pytest.mark.parametrize("name", MOVED)
def test_facade_name_is_the_base_object(name: str) -> None:
    facade = importlib.import_module("backend.story_state")
    base = importlib.import_module("backend.story_state_base")
    assert getattr(facade, name) is getattr(base, name), (
        f"backend.story_state.{name} 必须是 backend.story_state_base.{name} 的同一个对象"
    )


def test_base_module_does_not_import_the_facade_back() -> None:
    path = REPO_ROOT / "backend" / "story_state_base.py"
    assert path.exists(), f"backend/story_state_base.py 还没有落地：{path}"
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = "." * node.level + (node.module or "")
            imported.add(base)
            imported.update(f"{base}.{alias.name}" for alias in node.names)
    offenders = sorted(name for name in imported if "story_state" == name.split(".")[-1] and "base" not in name)
    assert offenders == [], f"基座模块回指 facade：{offenders}"
