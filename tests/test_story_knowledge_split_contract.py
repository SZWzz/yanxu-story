"""D1/D2/D4 guards for the ``backend/story_knowledge.py`` split (step 2).

Plan: docs/superpowers/plans/2026-10-02-backend-monolith-extraction-plan.md
Generated from the pre-split module by .scratch/sk_gen_test.py -- do not hand-edit
the two constant blocks below without regenerating them.

D1: ``FROZEN_SURFACE`` is every top-level binding the pre-split module had.
D2: every moved symbol must be the *same object* its owner module exposes.
D4: no owner module may import the facade back (that would recreate the
    ``story_knowledge <-> story_rag`` cycle the split is narrowing).
"""

from __future__ import annotations

import ast
import importlib
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]

FROZEN_SURFACE = frozenset(
    {'Any', 'COMPACT_RELATION_RE', 'Callable', 'DocumentService', 'ENTITY_KINDS', 'ENTITY_STATUSES', 'FACT_STATUSES', 'GRAPH_NODE_TYPES', 'GRAPH_VIEWS', 'HEADING_RE', 'Iterable', 'Mapping', 'Path', 'RELATION_STATUSES', 'RELATION_TYPES', 'RLock', 'RULE_FIELD_RE', 'STORY_ENTRY_DEFINITIONS', 'STORY_MARKER_RE', 'STORY_RULE_FORMAT_VERSION', 'Sequence', 'StoryRevisionError', 'StoryStateError', 'StoryStateStore', 'TAG_BATCH_OPERATIONS', 'TAG_FIELD_RE', 'TAG_LIST_ITEM_RE', 'THREAD_STATUSES', '_ENTITY_RULE_MODULES', '_KNOWN_RULE_SECTION_TITLES', '_RULE_ENTITY_KIND_ALIASES', '_RULE_ENTITY_KIND_LABELS', '_RULE_RELATION_ALIASES', '_RULE_RELATION_LABELS', '_RULE_STATUS_ALIASES', '_RULE_STATUS_LABELS', '_STORY_RULE_SECTIONS', '_STORY_RULE_WRITE_LOCK', '_SYNC_OWNED_METADATA_KEY', '_WORLD_ENTITY_KINDS', '_add_edge', '_add_evidence_edges', '_add_node', '_append_story_rule_block', '_build_graph_base', '_canonical_rule_entity_kind', '_canonical_rule_relation_type', '_canonical_rule_status', '_canonical_rule_value', '_content_fingerprint', '_delete_story_record_impl', '_derive_backlink_edges', '_detach_entity_from_threads', '_evidence_source_path', '_field_map', '_find_chapter_for_rule', '_find_entity_by_key', '_find_entity_for_rule', '_find_fact_for_rule', '_find_relationship_for_rule', '_first_field', '_frontmatter_bounds', '_frontmatter_values', '_get_story_record', '_line_ending', '_named_rule_blocks', '_normalized_rule_key', '_note_node_id', '_parse_rule_document_content', '_parse_story_threads', '_parse_world_rules', '_persist_story_record_source', '_record_source_key', '_remove_compact_relation_line', '_remove_heading_rule_block', '_remove_story_rule_block', '_remove_world_rule_block', '_replace_story_entity_block', '_resolve_story_entity', '_rule_display_entity_kind', '_rule_display_relation_type', '_rule_display_status', '_rule_display_value', '_rule_entry_identity', '_rule_source', '_section_lines', '_single_line_rule_value', '_split_rule_values', '_stable_rule_id', '_story_entity_document_block', '_story_entity_module', '_story_entry_template', '_story_marker', '_story_record_note_path', '_story_record_source_metadata', '_story_relationship_document_block', '_story_rule_block', '_story_rule_entity_metadata', '_story_rule_section_names', '_story_rule_source_metadata', '_story_rule_source_stamp', '_strip_markdown_comment', '_sync_result', '_sync_write', '_tag_batch_paths', '_top_level_story_marker_indices', '_validate_tag_batch', '_without_markdown_comments', '_world_rule_entity', '_write_story_document', 'apply_tag_batch', 'build_unified_graph', 'canonical_relation_type', 'content_fingerprint', 'delete_story_record', 'ensure_story_entry', 'get_backlinks', 'get_note_backlink_view', 'get_note_content', 'get_notes_by_tag', 'hashlib', 'json', 'lexical_search', 'normalize_tag', 'normalize_tags', 'note_index', 'parse_story_rule_document', 'parse_tags', 'preview_tag_batch', 're', 'read_story_rule_documents', 'retrieve_story_context', 'scan_notes_fast_walk', 'story_record_document_path', 'story_rule_document_paths', 'story_rule_module_for_path', 'sync_story_record', 'sync_story_rule_documents', 'update_frontmatter_tags', 'update_note_tags', 'update_story_entity_record', 'update_story_relationship_record', 'uuid4', 'validate_path_security'}
)

OWNER_MODULES = (
    "backend.story_rule_documents",
    "backend.story_record_markdown",
    "backend.note_tags",
    "backend.knowledge_graph",
)

OWNERS: dict[str, str] = {}


def _register(module: str, names: str) -> None:
    for name in names.split():
        OWNERS[name] = module

_register("backend.story_rule_documents",
    "_story_entry_template _normalized_rule_key _strip_markdown_comment _without_markdown_comments _story_marker _frontmatter_values _section_lines _field_map _named_rule_blocks _first_field _split_rule_values _stable_rule_id _rule_entry_identity _rule_source _parse_world_rules _parse_rule_document_content _parse_story_threads parse_story_rule_document read_story_rule_documents story_rule_document_paths story_rule_module_for_path _write_story_document ensure_story_entry _single_line_rule_value _story_rule_block _append_story_rule_block _story_rule_source_metadata _top_level_story_marker_indices _story_rule_section_names _remove_heading_rule_block _remove_world_rule_block _remove_compact_relation_line _remove_story_rule_block _story_entity_module _canonical_rule_value _canonical_rule_entity_kind _canonical_rule_status _canonical_rule_relation_type _rule_display_entity_kind _rule_display_status _rule_display_relation_type _rule_display_value _world_rule_entity STORY_ENTRY_DEFINITIONS STORY_RULE_FORMAT_VERSION _ENTITY_RULE_MODULES _WORLD_ENTITY_KINDS COMPACT_RELATION_RE HEADING_RE RULE_FIELD_RE _KNOWN_RULE_SECTION_TITLES _STORY_RULE_SECTIONS _RULE_ENTITY_KIND_ALIASES _RULE_ENTITY_KIND_LABELS _RULE_STATUS_ALIASES _RULE_STATUS_LABELS _RULE_RELATION_ALIASES _RULE_RELATION_LABELS STORY_MARKER_RE _STORY_RULE_WRITE_LOCK")
_register("backend.story_record_markdown",
    "_get_story_record _record_source_key _persist_story_record_source _story_record_source_metadata _story_record_note_path _detach_entity_from_threads _delete_story_record_impl delete_story_record _find_entity_by_key _find_entity_for_rule _story_rule_entity_metadata _story_rule_source_stamp _resolve_story_entity _find_relationship_for_rule _find_fact_for_rule _find_chapter_for_rule _sync_result _sync_write sync_story_rule_documents story_record_document_path _story_entity_document_block _story_relationship_document_block _replace_story_entity_block sync_story_record update_story_entity_record update_story_relationship_record _SYNC_OWNED_METADATA_KEY")
_register("backend.note_tags",
    "normalize_tag normalize_tags _content_fingerprint _frontmatter_bounds _line_ending update_frontmatter_tags update_note_tags _tag_batch_paths _validate_tag_batch preview_tag_batch apply_tag_batch TAG_FIELD_RE TAG_LIST_ITEM_RE TAG_BATCH_OPERATIONS")
_register("backend.knowledge_graph",
    "_note_node_id _add_node _add_edge _derive_backlink_edges _evidence_source_path _build_graph_base _add_evidence_edges build_unified_graph get_note_backlink_view GRAPH_VIEWS GRAPH_NODE_TYPES")


def _module_import_names(path: Path) -> set[str]:
    """Absolute dotted names this file imports (``.utils`` -> ``backend.utils``)."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    parts = list(path.relative_to(REPO_ROOT).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    package = ".".join(parts)
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package.split(".")[: len(package.split(".")) - node.level + 1]
                if node.module:
                    base = base + node.module.split(".")
                dotted = ".".join(base)
            else:
                dotted = node.module or ""
            found.add(dotted)
            for alias in node.names:
                found.add(f"{dotted}.{alias.name}" if dotted else alias.name)
    return found


@pytest.mark.parametrize("module_name", OWNER_MODULES)
def test_owner_module_is_importable(module_name: str) -> None:
    module = importlib.import_module(module_name)
    expected = [name for name, owner in OWNERS.items() if owner == module_name]
    missing = sorted(name for name in expected if not hasattr(module, name))
    assert missing == [], f"{module_name} 缺少符号：{missing}"


def test_facade_still_exposes_every_pre_split_binding() -> None:
    facade = importlib.import_module("backend.story_knowledge")
    missing = sorted(name for name in FROZEN_SURFACE if not hasattr(facade, name))
    assert missing == [], f"backend.story_knowledge 丢了搬移前存在的名字：{missing}"


@pytest.mark.parametrize("name", sorted(OWNERS))
def test_facade_name_is_the_owner_object(name: str) -> None:
    facade = importlib.import_module("backend.story_knowledge")
    owner = importlib.import_module(OWNERS[name])
    assert getattr(facade, name) is getattr(owner, name), (
        f"backend.story_knowledge.{name} 必须是 {OWNERS[name]}.{name} 的同一个对象"
    )


@pytest.mark.parametrize("module_name", OWNER_MODULES)
def test_owner_modules_do_not_import_the_facade_back(module_name: str) -> None:
    path = REPO_ROOT / (module_name.replace(".", "/") + ".py")
    assert path.exists(), f"{module_name} 还没有落地：{path}"
    imports = _module_import_names(path)
    offenders = sorted(
        imported for imported in imports
        if imported in {"backend.story_knowledge", "story_knowledge"}
        or imported.startswith("backend.story_knowledge.")
    )
    assert offenders == [], f"{module_name} 回指 facade：{offenders}"


def test_the_rule_write_lock_is_one_object_across_modules() -> None:
    """Two copies of the lock would silently drop mutual exclusion."""
    rules = importlib.import_module("backend.story_rule_documents")
    records = importlib.import_module("backend.story_record_markdown")
    assert rules._STORY_RULE_WRITE_LOCK is records._STORY_RULE_WRITE_LOCK


def test_the_rule_layer_does_not_import_the_record_layer() -> None:
    """A->B would make the record layer's rules import a cycle."""
    path = REPO_ROOT / "backend" / "story_rule_documents.py"
    imports = _module_import_names(path)
    offenders = sorted(i for i in imports if i.startswith("backend.story_record_markdown"))
    assert offenders == [], f"规则层反向依赖记录层：{offenders}"
