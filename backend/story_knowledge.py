"""Project-scoped tags and derived StoryIDE knowledge graph services.

The services in this module deliberately sit on top of the current note index
and StoryStateStore. Tags, backlinks, graph nodes and retrieval hits are
derived views. They never become a second canon store and never infer a Story
entity from ordinary prose.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from threading import RLock
from typing import Any, Callable, Iterable, Mapping, Sequence
from uuid import uuid4

from . import note_index
from .story_state import (
    ENTITY_KINDS,
    ENTITY_STATUSES,
    FACT_STATUSES,
    RELATION_STATUSES,
    RELATION_TYPES,
    StoryRevisionError,
    StoryStateError,
    StoryStateStore,
    THREAD_STATUSES,
    canonical_relation_type,
)
from .story_rag import lexical_search, retrieve_story_context
from .document_service import DocumentService
from .story_documents import content_fingerprint
from .utils import (
    get_backlinks,
    get_note_content,
    get_notes_by_tag,
    parse_tags,
    scan_notes_fast_walk,
    validate_path_security,
)


TAG_FIELD_RE = re.compile(r"^(?P<indent>\s*)tags\s*:\s*(?P<value>.*?)(?:\r?\n)?$")
TAG_LIST_ITEM_RE = re.compile(r"^\s*-\s+.+$")
TAG_BATCH_OPERATIONS = {"rename", "merge"}
GRAPH_VIEWS = {"documents", "story", "unified", "rag"}
GRAPH_NODE_TYPES = {
    "note",
    "folder",
    "chapter",
    "entity",
    "fact",
    "relationship",
    "thread",
    "tag",
    "retrieval_hit",
}

STORY_RULE_FORMAT_VERSION = 1
RULE_FIELD_RE = re.compile(r"^\s*[-*]\s*(?P<key>[^:：]+?)\s*[:：]\s*(?P<value>.*?)\s*$")
HEADING_RE = re.compile(r"^(?P<marks>#{1,6})\s+(?P<title>.+?)\s*$")
STORY_MARKER_RE = re.compile(
    r"^\s*<!--\s*storyide:(?P<kind>[a-z_]+):(?P<id>[^\s<>]+)\s*-->\s*$",
    re.IGNORECASE | re.MULTILINE,
)
COMPACT_RELATION_RE = re.compile(
    r"^\s*[-*]\s*(?P<source>.+?)\s+(?:--|—|－)\s*"
    r"(?P<relation>.+?)\s*(?:-->|→|->)\s*(?P<target>.+?)\s*$"
)

STORY_ENTRY_DEFINITIONS: dict[str, dict[str, Any]] = {
    "world": {
        "path": "世界.md",
        "title": "世界设定",
        "tags": ["世界设定"],
    },
    "entities": {
        "path": "人物.md",
        "title": "人物设定",
        "tags": ["人物设定"],
    },
    "relations": {
        "path": "关系.md",
        "title": "关系与事实",
        "tags": ["关系"],
    },
    "threads": {
        "path": "故事线.md",
        "title": "故事线",
        "tags": ["故事线"],
    },
}

_STORY_RULE_WRITE_LOCK = RLock()
_ENTITY_RULE_MODULES = {
    "character": "entities",
    "organization": "entities",
    "faction": "entities",
    "world": "world",
    "world_rule": "world",
    "place": "world",
    "location": "world",
    "term": "world",
    "object": "world",
    "item": "world",
    "event": "world",
    # These two kinds are exposed by the existing generic setting form. Keep
    # them useful when that form is used instead of the dedicated data forms.
    "thread": "threads",
    "fact": "relations",
}
_STORY_RULE_SECTIONS = {
    "world": {"规则", "世界规则", "约束", "rules", "world rules"},
    "entities": {"人物", "角色", "人物设定", "entities", "characters"},
    "relations": {"关系", "关系设定", "relations", "relationships"},
    "threads": {"故事线", "线程", "剧情线", "threads", "story threads"},
}


def _story_entry_template(definition: Mapping[str, Any]) -> str:
    """Return a small, human-editable rule document template.

    The examples stay in comments so a newly scaffolded file does not create
    fake characters, relations, or plot threads merely by being opened.
    """

    key = str(definition["path"]).split(".", 1)[0]
    common = (
        "---\n"
        f"tags: {json.dumps(definition['tags'], ensure_ascii=False)}\n"
        f"story_role: {key}\n"
        f"format_version: {STORY_RULE_FORMAT_VERSION}\n"
        "---\n\n"
        f"# {definition['title']}\n\n"
        "> 这是项目规则文档。可以直接编辑 Markdown；侧边栏只读取下方约定格式的内容。\n\n"
    )
    if key == "世界":
        return common + (
            "## 规则\n\n"
            "<!-- 示例格式（不会被读取）：- 时代：蒸汽与潮汐共存。请在本行之后添加真实规则。 -->\n"
        )
    if key == "人物":
        return common + (
            "## 人物\n\n"
            "<!-- 示例格式（不会被读取）：### 顾宁；- 类型：人物；- 简介：灯塔守望者；- 状态：有效。请在本行之后添加真实人物。 -->\n"
        )
    if key == "关系":
        return common + (
            "## 关系\n\n"
            "<!-- 示例格式（不会被读取）：### 顾宁与林澈；- 主体：顾宁；- 关系：朋友；- 对象：林澈；- 状态：进行中。 -->\n\n"
            "## 事实\n\n"
            "<!-- 示例格式（不会被读取）：### 灯塔位置；- 主体：灯塔；- 谓词：位于；- 对象：雾港。 -->\n"
        )
    return common + (
        "## 故事线\n\n"
        "<!-- 示例格式（不会被读取）：### 灯塔的秘密；- 摘要：顾宁必须查明灯塔熄灭的原因。；- 状态：进行中。请在本行之后添加真实故事线。 -->\n"
    )


def _normalized_rule_key(value: Any) -> str:
    return re.sub(r"[\s_\-/]+", "", str(value or "").strip().casefold())


_KNOWN_RULE_SECTION_TITLES = {
    _normalized_rule_key(name)
    for section_names in _STORY_RULE_SECTIONS.values()
    for name in section_names
}
_KNOWN_RULE_SECTION_TITLES.update(
    _normalized_rule_key(name)
    for name in ("事实", "关系事实", "fact", "facts")
)


def _strip_markdown_comment(line: str) -> str:
    """Ignore HTML comment lines used for format documentation."""

    # Generated Story blocks use a standalone marker as their stable identity.
    # It is metadata, not prose, so keep it available to the named-block parser
    # while ordinary comments remain invisible to the rule reader.
    if STORY_MARKER_RE.match(line):
        return line
    # Do not treat Markdown's ``-->`` relation arrow as a comment terminator.
    # Complete comment blocks are removed by ``_without_markdown_comments``
    # before section parsing; these checks only handle a stray marker line.
    if "<!--" in line or line.strip() == "-->":
        return ""
    return line


def _without_markdown_comments(content: str) -> str:
    """Remove comments while preserving standalone Story block markers.

    The original scaffold used a multiline example comment.  Protecting only
    standalone markers means a marker inside that example is still removed as
    part of the surrounding comment, while generated blocks outside comments
    retain their stable identity for reverse synchronization.
    """

    placeholders: dict[str, str] = {}

    def protect(match: re.Match[str]) -> str:
        prefix = content[: match.start()]
        # A marker nested inside a legacy multiline example comment must stay
        # inside that comment.  Otherwise protecting its closing ``-->`` would
        # make the whole legacy block disappear and break existing projects.
        # Standalone markers at comment depth zero are the generated identity
        # metadata that should survive comment removal.
        if prefix.count("<!--") > prefix.count("-->"):
            return match.group(0)
        token = f"__STORYIDE_MARKER_{len(placeholders)}__"
        placeholders[token] = match.group(0)
        return token

    protected = STORY_MARKER_RE.sub(protect, content)
    stripped = re.sub(r"<!--.*?-->", "", protected, flags=re.DOTALL)
    for token, marker in placeholders.items():
        stripped = stripped.replace(token, marker)
    return stripped


def _story_marker(line: str) -> dict[str, str] | None:
    match = STORY_MARKER_RE.match(line)
    if not match:
        return None
    return {
        "kind": match.group("kind").lower(),
        "id": match.group("id").strip(),
    }


def _frontmatter_values(content: str) -> dict[str, str]:
    lines = content.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    end = next((index for index in range(1, len(lines)) if lines[index].strip() == "---"), None)
    if end is None:
        return {}
    values: dict[str, str] = {}
    for line in lines[1:end]:
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        values[_normalized_rule_key(key)] = value.strip().strip("\"'")
    return values


def _section_lines(
    content: str,
    names: set[str],
    *,
    retain_unknown_level_two: bool = False,
) -> tuple[str, list[str]]:
    """Return the first explicit level-2 rule section and its body.

    A level-2 heading normally starts a sibling rule section.  Older project
    documents, however, were sometimes written with a level-2 heading for an
    individual entry (for example ``## 顾宁`` inside ``## 人物``).  The named
    block parser asks this function to retain unknown level-2 headings so it
    can handle that authoring style without allowing a known sibling section
    such as ``## 事实`` to bleed into the preceding section.
    """

    wanted = {_normalized_rule_key(name) for name in names}
    active_title = ""
    collected: list[str] = []
    active = False
    for raw_line in _without_markdown_comments(content).splitlines():
        line = _strip_markdown_comment(raw_line)
        heading = HEADING_RE.match(line)
        if heading:
            level = len(heading.group("marks"))
            title = heading.group("title").strip()
            if level == 1:
                if active:
                    break
                active = False
                active_title = ""
                continue
            if level == 2:
                normalized_title = _normalized_rule_key(title)
                if active:
                    if normalized_title in _KNOWN_RULE_SECTION_TITLES:
                        break
                    if retain_unknown_level_two:
                        # A non-section level-two heading can be an entry
                        # title; retain it for `_named_rule_blocks` to
                        # interpret.
                        collected.append(line)
                        continue
                    break
                active = normalized_title in wanted
                active_title = title if active else ""
                continue
        if active:
            collected.append(line)
    return active_title, collected


def _field_map(lines: Iterable[str]) -> dict[str, str]:
    fields: dict[str, str] = {}
    for raw_line in lines:
        match = RULE_FIELD_RE.match(_strip_markdown_comment(raw_line))
        if match:
            fields[_normalized_rule_key(match.group("key"))] = match.group("value").strip()
    return fields


def _named_rule_blocks(content: str, names: set[str]) -> tuple[str, list[dict[str, Any]]]:
    section_title, lines = _section_lines(content, names, retain_unknown_level_two=True)
    blocks: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    pending_marker: dict[str, str] | None = None
    for raw_line in lines:
        line = _strip_markdown_comment(raw_line)
        marker = _story_marker(line)
        if marker:
            # Markers are emitted immediately before a heading.  Keeping the
            # pending value separate also handles a blank line between them.
            pending_marker = marker
            continue
        heading = HEADING_RE.match(line)
        is_level_three_entry = heading and len(heading.group("marks")) == 3
        is_legacy_level_two_entry = (
            heading
            and len(heading.group("marks")) == 2
            and _normalized_rule_key(heading.group("title")) not in _KNOWN_RULE_SECTION_TITLES
        )
        if is_level_three_entry or is_legacy_level_two_entry:
            if current is not None:
                current["fields"] = _field_map(current.pop("lines", []))
                blocks.append(current)
            current = {
                "title": heading.group("title").strip(),
                "heading_level": len(heading.group("marks")),
                "lines": [],
            }
            if pending_marker:
                current["marker"] = pending_marker
                pending_marker = None
        elif current is not None:
            current["lines"].append(line)
    if current is not None:
        current["fields"] = _field_map(current.pop("lines", []))
        blocks.append(current)
    return section_title, [
        block
        for block in blocks
        if block.get("title")
        and (
            block.get("heading_level") == 3
            or block.get("fields")
        )
    ]


def _first_field(fields: Mapping[str, str], *names: str) -> str:
    for name in names:
        value = fields.get(_normalized_rule_key(name), "").strip()
        if value:
            return value
    return ""


def _split_rule_values(value: Any) -> list[str]:
    text = str(value or "").strip().strip("[]")
    if not text:
        return []
    return [item.strip().strip("\"'") for item in re.split(r"[,，、;；|]", text) if item.strip()]


def _stable_rule_id(project_id: str, module: str, path: str, seed: str) -> str:
    digest = hashlib.sha256(f"{project_id}\0{module}\0{path}\0{seed}".encode("utf-8")).hexdigest()[:20]
    return f"rule:{module}:{digest}"


def _rule_entry_identity(
    project_id: str,
    module: str,
    path: str,
    block: Mapping[str, Any],
    index: int,
    seen: dict[str, int],
) -> tuple[str, str]:
    """Return a stable source key and public parser id for one rule block.

    GUI-created blocks carry an ``entity``/``relationship``/``fact``/``thread``
    marker.  A copied block can temporarily carry the same marker as its
    source, so duplicate occurrences receive a deterministic copy suffix and
    can be associated with their own imported record after the first sync.
    Hand-written blocks use their ordinal position as a compatibility identity;
    this keeps a title edit from becoming a second record during a later sync.
    """

    marker = block.get("marker") or {}
    if marker.get("kind") and marker.get("id"):
        base = f"{marker['kind']}:{marker['id']}"
        public_id = str(marker["id"])
    else:
        base = f"position:{module}:{path}:{index}"
        public_id = _stable_rule_id(project_id, module, path, base)

    occurrence = seen.get(base, 0) + 1
    seen[base] = occurrence
    if occurrence > 1:
        source_key = f"{base}:copy:{occurrence}"
        public_id = _stable_rule_id(project_id, module, path, source_key)
    else:
        source_key = base
    return public_id, source_key


def _rule_source(project_id: str, path: str, module: str) -> dict[str, str]:
    return {"project_id": project_id, "document_path": path, "document_module": module, "source": "document"}


def _parse_world_rules(content: str) -> list[dict[str, str]]:
    _section, lines = _section_lines(content, {"规则", "世界规则", "约束", "rules", "world rules"})
    rules: list[dict[str, str]] = []
    pending_marker: dict[str, str] | None = None
    for raw_line in lines:
        marker = _story_marker(raw_line)
        if marker:
            pending_marker = marker
            continue
        line = raw_line.strip()
        if not line.startswith(("-", "*")):
            continue
        text = line[1:].strip()
        if not text:
            continue
        if ":" in text or "：" in text:
            key, value = re.split(r"[:：]", text, maxsplit=1)
            rule = {"name": key.strip(), "value": value.strip(), "text": text}
        else:
            rule = {"name": "规则", "value": text, "text": text}
        if pending_marker:
            rule["marker"] = pending_marker
            pending_marker = None
        rules.append(rule)
    return rules


def _parse_rule_document_content(content: str, project_id: str, module: str, path: str) -> dict[str, Any]:
    source = _rule_source(project_id, path, module)
    if module == "world":
        identities: dict[str, int] = {}
        rules = []
        for index, rule in enumerate(_parse_world_rules(content)):
            public_id, source_key = _rule_entry_identity(
                project_id, module, path, rule, index, identities
            )
            rules.append({
                **source,
                **rule,
                "id": public_id,
                "source_entry_key": source_key,
            })
        return {"rules": rules, "entries": rules, "entry_count": len(rules)}

    if module == "entities":
        _section, blocks = _named_rule_blocks(content, {"人物", "角色", "人物设定", "entities", "characters"})
        entries = []
        identities: dict[str, int] = {}
        for index, block in enumerate(blocks):
            fields = block["fields"]
            name = block["title"]
            public_id, source_key = _rule_entry_identity(
                project_id, module, path, block, index, identities
            )
            entries.append({
                **source,
                "id": public_id,
                "source_entry_key": source_key,
                "marker": block.get("marker"),
                "name": name,
                "kind": _first_field(fields, "类型", "kind") or "character",
                "aliases": _split_rule_values(_first_field(fields, "别名", "aliases")),
                "summary": _first_field(fields, "简介", "摘要", "描述", "summary", "description"),
                "status": _first_field(fields, "状态", "status") or "active",
            })
        return {"entries": entries, "entry_count": len(entries)}

    relation_section, relation_blocks = _named_rule_blocks(
        content, {"关系", "关系设定", "relations", "relationships"}
    )
    fact_section, fact_blocks = _named_rule_blocks(content, {"事实", "关系事实", "facts"})
    relationships: list[dict[str, Any]] = []
    facts: list[dict[str, Any]] = []
    identities: dict[str, int] = {}

    def add_relation(block: Mapping[str, Any], index: int, is_fact: bool = False) -> None:
        fields = block.get("fields", {})
        subject = _first_field(fields, "主体", "来源", "主语", "source", "subject")
        target = _first_field(fields, "对象", "目标", "客体", "target", "object")
        predicate = _first_field(fields, "关系", "谓词", "类型", "relation", "relation_type", "predicate")
        if not subject or not predicate or not target:
            return
        public_id, source_key = _rule_entry_identity(
            project_id, module, path, block, index, identities
        )
        common = {
            **source,
            "id": public_id,
            "source_entry_key": source_key,
            "marker": block.get("marker"),
            "title": block.get("title", ""),
            "subject_name": subject,
            "predicate": predicate,
            "object_name": target,
            "status": _first_field(fields, "状态", "status") or "active",
        }
        if is_fact:
            facts.append(common)
        else:
            relationships.append({
                **common,
                "source_name": subject,
                "target_name": target,
                "relation_type": predicate,
            })

    for index, block in enumerate(relation_blocks):
        add_relation(block, index)
    for index, block in enumerate(fact_blocks, start=len(relation_blocks)):
        add_relation(block, index, is_fact=True)

    compact_identities: dict[str, int] = {}
    for raw_line in _section_lines(content, {"关系", "关系设定", "relations", "relationships"})[1]:
        match = COMPACT_RELATION_RE.match(raw_line)
        if not match:
            continue
        source_name = match.group("source").strip()
        relation = match.group("relation").strip()
        target_name = match.group("target").strip()
        if source_name and relation and target_name:
            compact_text = raw_line.strip()
            compact_base = "compact:" + hashlib.sha256(compact_text.encode("utf-8")).hexdigest()[:20]
            occurrence = compact_identities.get(compact_base, 0) + 1
            compact_identities[compact_base] = occurrence
            compact_source_key = compact_base if occurrence == 1 else f"{compact_base}:copy:{occurrence}"
            relationships.append({
                **source,
                "id": _stable_rule_id(project_id, module, path, compact_source_key),
                "source_entry_key": compact_source_key,
                "source_text": compact_text,
                "source_name": source_name,
                "target_name": target_name,
                "relation_type": relation,
                "subject_name": source_name,
                "predicate": relation,
                "object_name": target_name,
                "status": "active",
            })
    entries = [*relationships, *facts]
    return {
        "relationships": relationships,
        "facts": facts,
        "entries": entries,
        "entry_count": len(entries),
        "sections": [title for title in (relation_section, fact_section) if title],
    }


def _parse_story_threads(content: str, project_id: str, path: str) -> list[dict[str, Any]]:
    _section, blocks = _named_rule_blocks(content, {"故事线", "线程", "剧情线", "threads", "story threads"})
    source = _rule_source(project_id, path, "threads")
    entries = []
    identities: dict[str, int] = {}
    for index, block in enumerate(blocks):
        fields = block["fields"]
        title = block["title"]
        public_id, source_key = _rule_entry_identity(
            project_id, "threads", path, block, index, identities
        )
        entries.append({
            **source,
            "id": public_id,
            "source_entry_key": source_key,
            "marker": block.get("marker"),
            "title": title,
            "summary": _first_field(fields, "摘要", "简介", "描述", "summary", "description"),
            "status": _first_field(fields, "状态", "status") or "open",
            "entity_names": _split_rule_values(_first_field(fields, "人物", "角色", "entities", "characters")),
            "chapter_names": _split_rule_values(_first_field(fields, "章节", "chapters")),
        })
    return entries


def parse_story_rule_document(notes_root: str | Path, project_id: str, module: str) -> dict[str, Any]:
    """Read one explicit project rule Markdown document without mutating it."""

    definition = STORY_ENTRY_DEFINITIONS.get(module)
    if definition is None:
        raise StoryStateError("unsupported story entry")
    root = Path(notes_root).expanduser().resolve()
    path = str(definition["path"])
    target = (root / path).resolve()
    if not validate_path_security(str(root), target):
        raise StoryStateError("invalid story rule document path")
    base: dict[str, Any] = {
        "module": module,
        "path": path,
        "title": definition["title"],
        "exists": target.is_file(),
        "valid": True,
        "status": "missing",
        "format_version": None,
        "fingerprint": "",
        "errors": [],
        "warnings": [],
        "entries": [],
        "entry_count": 0,
        "has_rule_section": False,
    }
    if not target.is_file():
        return base

    content = target.read_text(encoding="utf-8")
    base["status"] = "ready"
    base["fingerprint"] = hashlib.sha256(content.encode("utf-8")).hexdigest()
    frontmatter = _frontmatter_values(content)
    section_names = set(_STORY_RULE_SECTIONS.get(module, set()))
    if module == "relations":
        section_names.update({"事实", "关系事实", "facts"})
    base["has_rule_section"] = any(
        len(heading.group("marks")) == 2
        and _normalized_rule_key(heading.group("title"))
        in {_normalized_rule_key(name) for name in section_names}
        for heading in (
            HEADING_RE.match(line)
            for line in _without_markdown_comments(content).splitlines()
        )
        if heading
    )
    base["format_version"] = frontmatter.get("formatversion")
    declared_role = frontmatter.get("storyrole")
    if declared_role and _normalized_rule_key(declared_role) not in {
        _normalized_rule_key(module),
        _normalized_rule_key(path.split(".", 1)[0]),
    }:
        base["errors"].append(f"story_role must be {module}")
    if frontmatter.get("formatversion") not in {None, str(STORY_RULE_FORMAT_VERSION)}:
        base["warnings"].append(f"unsupported format_version: {frontmatter['formatversion']}")

    parsed = _parse_rule_document_content(content, project_id, module, path)
    if module == "threads":
        parsed["entries"] = _parse_story_threads(content, project_id, path)
        parsed["entry_count"] = len(parsed["entries"])
    base.update(parsed)
    base["valid"] = not base["errors"]
    if base["errors"]:
        base["status"] = "invalid"
    elif not base.get("entry_count"):
        base["status"] = "empty"
    return base


def read_story_rule_documents(notes_root: str | Path, project_id: str) -> dict[str, Any]:
    """Return all four author rule documents as a project-scoped derived view."""

    documents = {
        module: parse_story_rule_document(notes_root, project_id, module)
        for module in STORY_ENTRY_DEFINITIONS
    }
    return {
        "project_id": project_id,
        "format_version": STORY_RULE_FORMAT_VERSION,
        "documents": documents,
        "summary": {
            module: {
                "exists": document["exists"],
                "status": document["status"],
                "entry_count": document.get("entry_count", 0),
            }
            for module, document in documents.items()
        },
    }


def story_rule_document_paths(notes_root: str | Path) -> tuple[Path, ...]:
    """四份作者规则文档的绝对路径 —— 只从 `STORY_ENTRY_DEFINITIONS` 派生。

    范围判定要按 DEC-005 把它们（判不动的项目自由文本）挡在模型输入之外，
    而"哪四份"这个问题已经有主了；在这里再抄一遍文件名就是第二份口径。
    """

    root = Path(notes_root).expanduser().resolve(strict=False)
    return tuple(root / str(definition["path"]) for definition in STORY_ENTRY_DEFINITIONS.values())


def story_rule_module_for_path(note_path: str) -> str | None:
    """Return the rule module for an exact project-root Markdown path.

    A nested file with the same basename is ordinary author content. Only the
    four canonical root documents participate in reverse synchronization.
    """

    normalized = str(note_path or "").replace("\\", "/").strip("/")
    for module, definition in STORY_ENTRY_DEFINITIONS.items():
        if normalized == str(definition["path"]):
            return module
    return None


def _write_story_document(
    store: StoryStateStore,
    root: Path,
    note_path: str,
    content: str,
    *,
    expected_fingerprint: str | None,
    if_absent: bool = False,
    before_finalize: Callable[[dict[str, Any]], Any] | None = None,
) -> dict[str, Any]:
    """Write one story document *through* the document service, not beside it.

    Story entry documents are ordinary markdown files whose fixed paths (`人物.md`,
    `关系.md`, …) are plausible chapter titles, and a chapter may be registered at any
    path the author chooses. `DocumentService` is the only place that knows the chapter
    revision chain and the operation journal, so a settings write done with `save_note`
    could change a registered chapter's bytes with no version row and no
    compare-and-set — the same loss channel T17 closed for the editor and for artifacts.
    """

    service = DocumentService(store=store, notes_root=root)
    result = service.save_path(
        note_path,
        content,
        expected_fingerprint=expected_fingerprint,
        if_absent=if_absent,
        operation_id=f"story-sync-{uuid4().hex}",
        author="story-sync",
        before_finalize=before_finalize,
    )
    if result.get("status") != "applied":
        raise StoryStateError(f"story document write not applied: {result.get('status')}")
    return result


def ensure_story_entry(
    notes_root: str | Path,
    module: str,
    store: StoryStateStore,
) -> dict[str, Any]:
    """Create one author-visible Story entry without overwriting its content.

    Story entry documents intentionally remain ordinary Markdown files in the
    current project document root. Chapters are deliberately not handled here:
    they are ordinary Markdown documents created from the project's Files
    panel and can live in any author-selected project folder.
    """

    key = str(module or "").strip().lower()
    root = Path(notes_root).expanduser().resolve()
    definition = STORY_ENTRY_DEFINITIONS.get(key)
    if definition is None:
        raise StoryStateError("unsupported story entry")

    note_path = str(definition["path"])
    target = (root / note_path).resolve()
    if not validate_path_security(str(root), target) or target.suffix.lower() != ".md":
        raise StoryStateError("invalid story entry path")
    if target.exists() and not target.is_file():
        raise StoryStateError("story entry path is not a file")

    created = not target.exists()
    if created:
        content = _story_entry_template(definition)
        _write_story_document(store, root, note_path, content, expected_fingerprint=None, if_absent=True)

    return {
        "module": key,
        "project_id": None,
        "folder": "",
        "path": note_path,
        "created": created,
    }


def _single_line_rule_value(value: Any) -> str:
    """Make a record field safe to place on one Markdown line."""

    text = str(value or "").replace("<!--", "").replace("-->", "")
    return re.sub(r"\s+", " ", text).strip()


def _story_rule_block(
    marker: str,
    title: str,
    fields: Sequence[tuple[str, Any]],
    *,
    status_allowed: set[str] | None = None,
) -> str:
    lines = [marker, f"### {_single_line_rule_value(title)}"]
    for label, value in fields:
        normalized = _single_line_rule_value(
            _rule_display_value(label, value, status_allowed=status_allowed)
        )
        if normalized:
            lines.append(f"- {label}：{normalized}")
    return "\n".join(lines)


def _append_story_rule_block(
    notes_root: str | Path,
    module: str,
    section_title: str,
    marker: str,
    block: str,
    store: StoryStateStore,
    before_finalize: Callable[[dict[str, Any]], Any] | None = None,
) -> dict[str, Any]:
    """Append one generated block to an author document without overwriting it.

    The marker makes retries idempotent. Existing author text is preserved and
    the block is inserted into the matching level-two section so the parser
    continues to see both hand-written and GUI-created records.
    """

    key = str(module or "").strip().lower()
    definition = STORY_ENTRY_DEFINITIONS.get(key)
    if definition is None:
        raise StoryStateError("unsupported story entry")

    root = Path(notes_root).expanduser().resolve()
    target = (root / str(definition["path"])).resolve()
    if not validate_path_security(str(root), target):
        raise StoryStateError("invalid story rule document path")

    with _STORY_RULE_WRITE_LOCK:
        if target.exists() and not target.is_file():
            raise StoryStateError("story entry path is not a file")
        document_created = not target.exists()
        if document_created:
            content = _story_entry_template(definition)
        else:
            try:
                content = target.read_text(encoding="utf-8")
            except OSError as exc:
                raise StoryStateError("failed to read story rule document") from exc

        if marker in content:
            return {
                "module": key,
                "path": str(definition["path"]),
                "changed": False,
                "document_created": False,
                "marker": marker,
            }

        newline = "\r\n" if "\r\n" in content else "\n"
        lines = content.splitlines(keepends=True)
        wanted = {_normalized_rule_key(name) for name in _STORY_RULE_SECTIONS[key]}
        section_end: int | None = None
        for index, raw_line in enumerate(lines):
            heading = HEADING_RE.match(raw_line.rstrip("\r\n"))
            if not heading or len(heading.group("marks")) != 2:
                continue
            if _normalized_rule_key(heading.group("title")) not in wanted:
                continue
            section_end = len(lines)
            for following, following_line in enumerate(lines[index + 1 :], start=index + 1):
                following_heading = HEADING_RE.match(following_line.rstrip("\r\n"))
                if following_heading and len(following_heading.group("marks")) <= 2:
                    section_end = following
                    break
            break

        block_text = block.replace("\n", newline).rstrip("\r\n") + newline
        if section_end is None:
            base = content.rstrip("\r\n")
            new_content = (
                f"{base}{newline}{newline}## {section_title}{newline}{newline}"
                f"{block_text}{newline}"
            )
        else:
            prefix = "".join(lines[:section_end])
            suffix = "".join(lines[section_end:])
            if prefix and not prefix.endswith(("\n", "\r")):
                prefix += newline
            if not prefix.endswith(newline + newline):
                prefix += newline
            new_content = f"{prefix}{block_text}{newline}{suffix}"

        # CAS on the bytes this function just read, under the same lock: an author who
        # saved in between is told so instead of being overwritten.
        operation = _write_story_document(
            store,
            root,
            str(definition["path"]),
            new_content,
            expected_fingerprint=None if document_created else content_fingerprint(content),
            if_absent=document_created,
            before_finalize=before_finalize,
        )
        return {
            "module": key,
            "path": str(definition["path"]),
            "changed": True,
            "document_created": document_created,
            "marker": marker,
            "operation_id": operation.get("operation_id"),
            "chapter_revision_id": operation.get("chapter_revision_id"),
            "content_fingerprint": operation.get("content_fingerprint"),
        }


def _story_rule_source_metadata(entry: Mapping[str, Any]) -> dict[str, Any]:
    """Persist the exact author-document identity for reverse synchronization."""

    source = {
        "module": str(entry.get("document_module") or entry.get("module") or ""),
        "document_path": str(entry.get("document_path") or entry.get("path") or ""),
        "entry_key": str(entry.get("source_entry_key") or ""),
    }
    if entry.get("source_text"):
        source["text"] = str(entry["source_text"])
    return {"story_rule_source": source}


def _story_record_source_metadata(
    module: str,
    record_type: str,
    record_id: str,
) -> dict[str, Any]:
    definition = STORY_ENTRY_DEFINITIONS.get(module)
    if definition is None:
        raise StoryStateError("unsupported story entry")
    return _story_rule_source_metadata(
        {
            "document_module": module,
            "document_path": definition["path"],
            "source_entry_key": f"{record_type}:{record_id}",
        }
    )


def _top_level_story_marker_indices(content: str) -> dict[str, list[int]]:
    """Return generated marker lines, excluding markers inside HTML comments."""

    indices: dict[str, list[int]] = {}
    depth = 0
    for index, raw_line in enumerate(content.splitlines(keepends=True)):
        line = raw_line.rstrip("\r\n")
        if depth == 0:
            marker = _story_marker(line)
            if marker:
                value = f"<!-- storyide:{marker['kind']}:{marker['id']} -->"
                indices.setdefault(value, []).append(index)
        depth = max(0, depth + line.count("<!--") - line.count("-->"))
    return indices


def _story_rule_section_names(module: str) -> set[str]:
    names = set(_STORY_RULE_SECTIONS.get(module, set()))
    if module == "relations":
        names.update({"事实", "关系事实", "facts"})
    return names


def _remove_heading_rule_block(content: str, module: str, title: str) -> tuple[str, bool]:
    """Remove one unmarked author block when its source identity is known."""
    wanted = {_normalized_rule_key(name) for name in _story_rule_section_names(module)}
    lines = content.splitlines(keepends=True)
    comment_depth = 0
    active = False
    target_start: int | None = None
    target_level: int | None = None

    for index, raw_line in enumerate(lines):
        line = raw_line.rstrip("\r\n")
        visible = comment_depth == 0
        heading = HEADING_RE.match(line) if visible else None
        if heading:
            level = len(heading.group("marks"))
            heading_title = heading.group("title").strip()
            normalized_title = _normalized_rule_key(heading_title)
            if level == 1:
                active = False
            elif level == 2:
                if normalized_title in wanted:
                    active = True
                elif normalized_title in _KNOWN_RULE_SECTION_TITLES:
                    active = False
                elif active and heading_title == title:
                    target_start = index
                    target_level = level
                    break
            elif active and level == 3 and heading_title == title:
                target_start = index
                target_level = level
                break
        comment_depth = max(0, comment_depth + line.count("<!--") - line.count("-->"))

    if target_start is None or target_level is None:
        return content, False

    end = target_start + 1
    comment_depth = 0
    for index in range(target_start + 1, len(lines)):
        line = lines[index].rstrip("\r\n")
        if comment_depth == 0:
            heading = HEADING_RE.match(line)
            if heading and len(heading.group("marks")) <= target_level:
                end = index
                break
        comment_depth = max(0, comment_depth + line.count("<!--") - line.count("-->"))
    else:
        end = len(lines)
    return "".join(lines[:target_start] + lines[end:]), True


def _remove_world_rule_block(content: str, rule: Mapping[str, Any]) -> tuple[str, bool]:
    wanted = {_normalized_rule_key(name) for name in _STORY_RULE_SECTIONS["world"]}
    lines = content.splitlines(keepends=True)
    active = False
    expected_text = str(rule.get("text") or "").strip()
    for index, raw_line in enumerate(lines):
        line = raw_line.rstrip("\r\n")
        heading = HEADING_RE.match(line)
        if heading:
            level = len(heading.group("marks"))
            title = heading.group("title").strip()
            if level == 2:
                active = _normalized_rule_key(title) in wanted
            elif level <= 1:
                active = False
            continue
        if not active or not line.strip().startswith(("-", "*")):
            continue
        text = line.strip()[1:].strip()
        if text == expected_text:
            return "".join(lines[:index] + lines[index + 1:]), True
    return content, False


def _remove_compact_relation_line(content: str, source_text: str) -> tuple[str, bool]:
    relation_names = {_normalized_rule_key(name) for name in _STORY_RULE_SECTIONS["relations"]}
    lines = content.splitlines(keepends=True)
    active = False
    comment_depth = 0
    for index, raw_line in enumerate(lines):
        line = raw_line.rstrip("\r\n")
        if comment_depth == 0:
            heading = HEADING_RE.match(line)
            if heading:
                level = len(heading.group("marks"))
                normalized = _normalized_rule_key(heading.group("title"))
                if level == 2:
                    active = normalized in relation_names
                elif level <= 1:
                    active = False
            elif active and line.strip() == source_text.strip():
                return "".join(lines[:index] + lines[index + 1:]), True
        comment_depth = max(0, comment_depth + line.count("<!--") - line.count("-->"))
    return content, False


def _remove_story_rule_block(
    notes_root: str | Path,
    record_type: str,
    record: Mapping[str, Any],
    store: StoryStateStore,
) -> dict[str, Any]:
    """Remove only the source block belonging to one structured Story record."""

    kind = str(record_type or "").strip().lower()
    record_id = _single_line_rule_value(record.get("id"))
    if not record_id:
        raise StoryStateError("story record id is required for document deletion")
    stored_source = (record.get("metadata") or {}).get("story_rule_source") or {}
    if kind == "entity":
        module = _story_entity_module(record.get("kind"))
        stored_module = str(stored_source.get("module") or "").strip()
        if (
            stored_module in STORY_ENTRY_DEFINITIONS
            and stored_source.get("document_path") == STORY_ENTRY_DEFINITIONS[stored_module]["path"]
        ):
            module = stored_module
        marker = f"<!-- storyide:entity:{record_id} -->"
    elif kind == "relationship":
        module = "relations"
        marker = f"<!-- storyide:relationship:{record_id} -->"
    elif kind == "fact":
        module = "relations"
        marker = f"<!-- storyide:fact:{record_id} -->"
    elif kind == "thread":
        module = "threads"
        marker = f"<!-- storyide:thread:{record_id} -->"
    else:
        raise StoryStateError(f"unsupported story record type: {record_type}")

    definition = STORY_ENTRY_DEFINITIONS[module]
    root = Path(notes_root).expanduser().resolve()
    target = (root / str(definition["path"])).resolve()
    if not validate_path_security(str(root), target):
        raise StoryStateError("invalid story rule document path")
    result = {
        "module": module,
        "path": str(definition["path"]),
        "marker": marker,
        "changed": False,
        "linked": False,
    }
    if not target.is_file():
        result["reason"] = "document_missing"
        return result

    try:
        content = target.read_text(encoding="utf-8")
    except OSError as exc:
        raise StoryStateError("failed to read story rule document") from exc

    marker_lines = _top_level_story_marker_indices(content)
    if marker in marker_lines:
        lines = content.splitlines(keepends=True)
        start = marker_lines[marker][0]
        end = start + 1
        if module == "world":
            while end < len(lines) and not lines[end].strip():
                end += 1
            if end < len(lines) and lines[end].strip().startswith(("-", "*")):
                end += 1
        else:
            while end < len(lines) and not lines[end].strip():
                end += 1
            heading = HEADING_RE.match(lines[end].rstrip("\r\n")) if end < len(lines) else None
            if heading and len(heading.group("marks")) in {2, 3}:
                heading_level = len(heading.group("marks"))
                end += 1
                while end < len(lines):
                    candidate = lines[end].rstrip("\r\n")
                    if _story_marker(candidate) or (
                        HEADING_RE.match(candidate)
                        and len(HEADING_RE.match(candidate).group("marks")) <= heading_level
                    ):
                        break
                    if candidate.strip() and not (
                        RULE_FIELD_RE.match(candidate) or candidate.strip().startswith(("-", "*"))
                    ):
                        break
                    end += 1
            else:
                while end < len(lines):
                    candidate = lines[end].rstrip("\r\n")
                    next_heading = HEADING_RE.match(candidate)
                    if _story_marker(candidate) or (next_heading and len(next_heading.group("marks")) <= 3):
                        break
                    end += 1
        new_content = "".join(lines[:start] + lines[end:])
        _write_story_document(
            store,
            root,
            str(definition["path"]),
            new_content,
            expected_fingerprint=content_fingerprint(content),
        )
        result.update({"changed": True, "linked": True})
        return result

    source = stored_source
    if source.get("module") != module or source.get("document_path") != definition["path"]:
        result["reason"] = "not_linked"
        return result
    source_key = str(source.get("entry_key") or "")
    if source_key.startswith("compact:") and source.get("text"):
        new_content, changed = _remove_compact_relation_line(content, str(source["text"]))
        if changed:
            _write_story_document(
                store,
                root,
                str(definition["path"]),
                new_content,
                expected_fingerprint=content_fingerprint(content),
            )
            result.update({"changed": True, "linked": True})
        else:
            result["reason"] = "source_block_missing"
        return result
    if not source_key.startswith("position:"):
        result["reason"] = "source_block_missing"
        return result

    document = parse_story_rule_document(root, str(record.get("project_id") or ""), module)
    entry = next(
        (candidate for candidate in document.get("entries", []) if candidate.get("source_entry_key") == source_key),
        None,
    )
    if entry is None:
        result["reason"] = "source_block_missing"
        return result
    if module == "world":
        new_content, changed = _remove_world_rule_block(content, entry)
    else:
        title = str(entry.get("title") or record.get("name") or record.get("title") or "").strip()
        new_content, changed = _remove_heading_rule_block(content, module, title) if title else (content, False)
    if changed:
        _write_story_document(
            store,
            root,
            str(definition["path"]),
            new_content,
            expected_fingerprint=content_fingerprint(content),
        )
        result.update({"changed": True, "linked": True})
    else:
        result["reason"] = "source_block_missing"
    return result


def _get_story_record(
    store: StoryStateStore,
    record_type: str,
    record_id: str,
) -> dict[str, Any] | None:
    kind = str(record_type or "").strip().lower()
    if kind == "entity":
        return store.get_entity(record_id)
    if kind == "relationship":
        return store.get_relationship(record_id)
    if kind == "fact":
        return store.get_fact(record_id)
    if kind == "thread":
        return store.get_thread(record_id)
    raise StoryStateError(f"unsupported story record type: {record_type}")


def _record_source_key(record: Mapping[str, Any]) -> str:
    return str(
        ((record.get("metadata") or {}).get("story_rule_source") or {}).get("entry_key")
        or ""
    ).strip()


def _persist_story_record_source(
    store: StoryStateStore,
    record_type: str,
    record: Mapping[str, Any],
) -> dict[str, Any]:
    """Remember the generated Markdown identity on a structured record."""

    kind = str(record_type or "").strip().lower()
    record_id = _single_line_rule_value(record.get("id"))
    if not record_id:
        raise StoryStateError("story record id is required for document sync")
    current = _get_story_record(store, kind, record_id)
    if current is None:
        raise StoryStateError("story record not found")
    if kind == "entity":
        module = _story_entity_module(current.get("kind"))
    elif kind in {"relationship", "fact"}:
        module = "relations"
    elif kind == "thread":
        module = "threads"
    else:
        raise StoryStateError(f"unsupported story record type: {record_type}")
    source_metadata = _story_record_source_metadata(module, kind, record_id)
    metadata = dict(current.get("metadata") or {})
    if metadata.get("story_rule_source") == source_metadata["story_rule_source"]:
        return current
    metadata["story_rule_source"] = source_metadata["story_rule_source"]
    # 四支走同一份 owner：守卫钉在**这一次读到的那一行**的 `updated_at` 上，撞车才重读重算
    # （`_sync_write` 只 Own `story_rule_source` 那一格，别的是别人家的键）。
    # 原来 relationship / fact / thread 三支带的是 `expected_revision_id`，而这三张表的 `revision_id`
    # 由调用方自填、服务端写一次**不前进**（实测）—— 那是假牙，三支都实测丢过作者同时写的键；
    # entity 那一支上一轮补的 bespoke 重试循环也收进同一处，同一件事不留四套写法（DEV-20260927-021）。
    return _sync_write(store, kind, current, {"metadata": metadata})[0]


def _story_record_note_path(notes_root: str | Path, record_type: str, record: Mapping[str, Any]) -> Path:
    kind = str(record_type or "").strip().lower()
    if kind == "entity":
        module = _story_entity_module(record.get("kind"))
    elif kind in {"relationship", "fact"}:
        module = "relations"
    elif kind == "thread":
        module = "threads"
    else:
        raise StoryStateError(f"unsupported story record type: {record_type}")
    stored_source = (record.get("metadata") or {}).get("story_rule_source") or {}
    stored_module = str(stored_source.get("module") or "").strip()
    if (
        stored_module in STORY_ENTRY_DEFINITIONS
        and stored_source.get("document_path") == STORY_ENTRY_DEFINITIONS[stored_module]["path"]
    ):
        module = stored_module
    root = Path(notes_root).expanduser().resolve()
    target = (root / str(STORY_ENTRY_DEFINITIONS[module]["path"])).resolve()
    if not validate_path_security(str(root), target):
        raise StoryStateError("invalid story rule document path")
    return target


def _detach_entity_from_threads(store: StoryStateStore, entity_id: str) -> int:
    """把某实体从所有线程成员里摘掉；返回动过几条线程。

    `entity_ids` 是整列覆写：不带守卫时，作者刚加进来的成员会跟着被删的那个一起消失。
    守卫用服务端签发的 `revision_id`，并附带 `updated_at` 作第二道检查。
    撞车时按**新读到的成员表**重算，幂等且不抹人。

    两处删除路径共用这一份（`#_delete_story_record_impl` 与
    `#sync_story_rule_documents` 里的 `remove_stale_record`）：以前各写一份，同步那一份
    压根没带守卫，实测会把并发加进来的成员抹掉（DEV-20260927-022）。
    """

    detached = 0
    for thread in store.list_threads():
        if entity_id not in (thread.get("entity_ids") or []):
            continue
        row = thread
        for attempt in (1, 2):
            remaining = [item for item in row.get("entity_ids") or [] if item != entity_id]
            try:
                store.update_thread(
                    thread["id"],
                    expected_revision_id=row.get("revision_id"),
                    expected_updated_at=row.get("updated_at"),
                    entity_ids=remaining,
                )
                break
            except StoryStateError as exc:
                if "revision conflict" not in str(exc) or attempt == 2:
                    raise
                row = store.get_thread(thread["id"]) or {}
                if entity_id not in (row.get("entity_ids") or []):
                    break  # 别人已经把它摘掉了，不必再写一次
        detached += 1
    return detached


def _delete_story_record_impl(
    notes_root: str | Path,
    store: StoryStateStore,
    record_type: str,
    record_id: str,
    *,
    expected_revision_id: str | None = None,
    expected_updated_at: str | None = None,
    remove_target_document: bool = True,
) -> dict[str, Any]:
    """Delete a record and its author-document block as one local operation."""

    kind = str(record_type or "").strip().lower()
    normalized_id = _single_line_rule_value(record_id)
    if not normalized_id:
        raise StoryStateError("story record id is required for deletion")
    current = _get_story_record(store, kind, normalized_id)
    if current is None:
        raise StoryStateError(f"{kind} not found")
    if not isinstance(expected_revision_id, str) or not expected_revision_id.strip():
        raise StoryRevisionError(
            "expected_revision_required", "expected_revision_id is required"
        )
    if expected_revision_id != current.get("revision_id"):
        raise StoryRevisionError(
            "revision_conflict", f"revision conflict: the {kind} version is stale", status=409
        )
    if expected_updated_at is not None and expected_updated_at != current.get("updated_at"):
        raise StoryRevisionError(
            "revision_conflict", f"revision conflict: the {kind} row is stale", status=409
        )

    dependents: list[tuple[str, dict[str, Any]]] = []
    if kind == "entity":
        dependents.extend(("relationship", item) for item in store.list_relationships(entity_id=normalized_id))
        dependents.extend(("fact", item) for item in store.list_facts(entity_id=normalized_id))

    records = dependents + [(kind, current)]
    snapshots: dict[Path, str] = {}
    for child_type, child in records:
        if child_type == "entity" and not remove_target_document:
            continue
        target = _story_record_note_path(notes_root, child_type, child)
        if target in snapshots or not target.is_file():
            continue
        try:
            snapshots[target] = target.read_text(encoding="utf-8")
        except OSError as exc:
            raise StoryStateError("failed to read story rule document") from exc

    document_results: list[dict[str, Any]] = []
    detached_threads = 0
    # 「我们写出去的那一版」按文件记下来：回滚只准撤销自己的写（审计 F05 的口径）。
    # 只有真的改动了文档的那一次才算数 —— 没写过的文件不在回滚范围内，哪怕它被读过。
    ours: dict[Path, str] = {}
    lock_root = Path(notes_root).expanduser().resolve()

    def _mark_ours(result: Mapping[str, Any]) -> None:
        if not result.get("changed"):
            return
        relative = str(result.get("path") or "")
        target = lock_root / relative
        if target.is_file():
            ours[target] = target.read_text(encoding="utf-8")

    try:
        # Remove dependents first so deleting a character/world entry cannot
        # leave a dangling relation or fact in 关系.md.
        for child_type, child in dependents:
            document_results.append(_remove_story_rule_block(notes_root, child_type, child, store))
            _mark_ours(document_results[-1])
        if remove_target_document:
            document_results.append(_remove_story_rule_block(notes_root, kind, current, store))
            _mark_ours(document_results[-1])

        if kind == "entity":
            detached_threads += _detach_entity_from_threads(store, normalized_id)

        for child_type, child in dependents:
            if child_type == "relationship":
                store.delete_relationship(child["id"], expected_revision_id=child.get("revision_id"))
            else:
                store.delete_fact(child["id"], expected_revision_id=child.get("revision_id"))
        if kind == "entity":
            store.delete_entity(
                normalized_id,
                expected_revision_id=expected_revision_id,
                expected_updated_at=expected_updated_at,
            )
        elif kind == "relationship":
            store.delete_relationship(
                normalized_id,
                expected_revision_id=expected_revision_id,
                expected_updated_at=expected_updated_at,
            )
        elif kind == "fact":
            store.delete_fact(normalized_id, expected_revision_id=expected_revision_id)
        else:
            store.delete_thread(normalized_id, expected_revision_id=expected_revision_id)
    except Exception:
        restore_root = Path(notes_root).expanduser().resolve()
        for target, content in snapshots.items():
            if target not in ours or not target.is_file():
                # 我们没写过这个文件（或它已经不在了）：不动它。
                continue
            try:
                current = target.read_text(encoding="utf-8")
            except OSError:
                continue
            if current != ours[target]:
                # 有人在我们之后动过：留下他们的那一版，宁可让设定块多留一会儿。
                continue
            try:
                _write_story_document(
                    store,
                    restore_root,
                    str(target.relative_to(restore_root)),
                    content,
                    expected_fingerprint=content_fingerprint(current),
                )
            except StoryStateError:
                # 又有人抢先了：同样是"不覆盖别人"，原异常照常抛出。
                continue
        raise

    return {
        "record_type": kind,
        "record_id": normalized_id,
        "deleted": True,
        "document_sync": {
            "changed": any(item.get("changed") for item in document_results),
            "removed_blocks": sum(1 for item in document_results if item.get("changed")),
            "results": document_results,
        },
        "cascaded": {
            "relationships": sum(1 for child_type, _child in dependents if child_type == "relationship"),
            "facts": sum(1 for child_type, _child in dependents if child_type == "fact"),
            "detached_threads": detached_threads,
        },
    }


def delete_story_record(
    notes_root: str | Path,
    store: StoryStateStore,
    record_type: str,
    record_id: str,
    *,
    expected_revision_id: str | None = None,
    expected_updated_at: str | None = None,
) -> dict[str, Any]:
    """Delete a Story record and keep its author-facing Markdown in sync."""

    with _STORY_RULE_WRITE_LOCK:
        return _delete_story_record_impl(
            notes_root,
            store,
            record_type,
            record_id,
            expected_revision_id=expected_revision_id,
            expected_updated_at=expected_updated_at,
        )


def _story_entity_module(kind: Any) -> str:
    return _ENTITY_RULE_MODULES.get(str(kind or "").strip().lower(), "world")


_RULE_ENTITY_KIND_ALIASES = {
    "人物": "character",
    "角色": "character",
    "组织": "organization",
    "势力": "faction",
    "地点": "place",
    "位置": "location",
    "术语": "term",
    "概念": "term",
    "物件": "object",
    "物品": "item",
    "事件": "event",
    "世界": "world",
    "世界规则": "world_rule",
    "规则": "world_rule",
}
_RULE_STATUS_ALIASES = {
    "启用": "active",
    "有效": "active",
    "当前": "active",
    "活动": "active",
    "归档": "archived",
    "已归档": "archived",
    "过时": "stale",
    "陈旧": "stale",
    "结束": "ended",
    "已结束": "ended",
    "传闻": "rumored",
    "秘密": "secret",
    "争议": "disputed",
    "未知": "unknown",
    "进行中": "open",
    "开放": "open",
    "已解决": "resolved",
    "休眠": "dormant",
}
_RULE_RELATION_ALIASES = {
    "恋爱": "romantic",
    "恋爱关系": "romantic",
    "恋人": "romantic",
    "夫妻": "spouse",
    "配偶": "spouse",
    "订婚": "engaged",
    "订婚关系": "engaged",
    "前任": "ex_spouse",
    "前配偶": "ex_spouse",
    "亲子": "parent_child",
    "亲子关系": "parent_child",
    "父子": "parent_child",
    "父女": "parent_child",
    "母子": "parent_child",
    "母女": "parent_child",
    "兄弟姐妹": "siblings",
    "兄妹": "siblings",
    "姐弟": "siblings",
    "朋友": "friend",
    "好友": "friend",
    "对手": "rival",
    "竞争": "rival",
    "敌对": "hostile_to",
    "敌人": "hostile_to",
    "导师": "mentor",
    "师徒": "mentor",
    "成员": "member_of",
    "属于": "member_of",
    "隶属": "member_of",
    "成员属于": "member_of",
    "领导": "leader_of",
    "领导者属于": "leader_of",
    "盟友": "allied_with",
    "同盟": "allied_with",
    "盟友关系": "allied_with",
    "线人关系": "informant_of",
    "曾属于": "former_member_of",
}
_RULE_ENTITY_KIND_LABELS = {
    "world": "世界",
    "character": "人物",
    "organization": "组织",
    "faction": "派系",
    "place": "地点",
    "location": "地点",
    "term": "术语",
    "world_rule": "世界规则",
    "object": "物件",
    "item": "物品",
    "event": "事件",
    "thread": "故事线",
    "fact": "事实",
}
_RULE_STATUS_LABELS = {
    "active": "有效",
    "archived": "已归档",
    "stale": "已过时",
    "ended": "已结束",
    "rumored": "传闻",
    "secret": "秘密",
    "disputed": "有争议",
    "unknown": "未知",
    "open": "进行中",
    "resolved": "已解决",
    "dormant": "暂时搁置",
}
_RULE_RELATION_LABELS = {
    "romantic": "恋爱关系",
    "spouse": "配偶",
    "engaged": "订婚关系",
    "ex_spouse": "前配偶",
    "parent_child": "亲子关系",
    "siblings": "兄弟姐妹",
    "friend": "朋友",
    "rival": "对手",
    "mentor": "导师",
    "member_of": "成员属于",
    "leader_of": "领导者属于",
    "allied_with": "盟友",
    "hostile_to": "敌对",
    "informant_of": "线人关系",
    "former_member_of": "曾属于",
}
_WORLD_ENTITY_KINDS = {
    kind for kind, module in _ENTITY_RULE_MODULES.items() if module == "world"
}


def _canonical_rule_value(value: Any, aliases: Mapping[str, str], allowed: set[str], field: str) -> str:
    raw = str(value or "").strip()
    normalized = _normalized_rule_key(raw)
    for candidate in allowed:
        if _normalized_rule_key(candidate) == normalized:
            return candidate
    mapped = aliases.get(normalized)
    if mapped in allowed:
        return mapped
    raise StoryStateError(f"unsupported {field}: {raw}")


def _canonical_rule_entity_kind(value: Any) -> str:
    return _canonical_rule_value(value, _RULE_ENTITY_KIND_ALIASES, ENTITY_KINDS, "entity kind")


def _canonical_rule_status(value: Any, allowed: set[str], default: str, field: str) -> str:
    raw = str(value or "").strip()
    if not raw:
        return default
    return _canonical_rule_value(raw, _RULE_STATUS_ALIASES, allowed, field)


def _canonical_rule_relation_type(value: Any) -> str:
    raw = str(value or "").strip()
    try:
        return canonical_relation_type(raw)
    except StoryStateError as exc:
        raise StoryStateError(f"unsupported relation type: {raw}") from exc


def _rule_display_entity_kind(value: Any) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    try:
        return _RULE_ENTITY_KIND_LABELS.get(_canonical_rule_entity_kind(raw), raw)
    except StoryStateError:
        return raw


def _rule_display_status(value: Any, allowed: set[str] | None = None) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    candidates = (allowed,) if allowed is not None else (
        ENTITY_STATUSES,
        RELATION_STATUSES,
        FACT_STATUSES,
        THREAD_STATUSES,
    )
    for status_values in candidates:
        try:
            canonical = _canonical_rule_status(raw, status_values, "", "story status")
        except StoryStateError:
            continue
        return _RULE_STATUS_LABELS.get(canonical, canonical)
    return raw


def _rule_display_relation_type(value: Any) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    try:
        return _RULE_RELATION_LABELS.get(_canonical_rule_relation_type(raw), raw)
    except StoryStateError:
        return raw


def _rule_display_value(
    label: Any,
    value: Any,
    *,
    status_allowed: set[str] | None = None,
) -> str:
    """Render enum-like Markdown values in the author's Chinese vocabulary."""

    field = _normalized_rule_key(label)
    if field in {_normalized_rule_key("类型"), "kind"}:
        return _rule_display_entity_kind(value)
    if field in {_normalized_rule_key("关系"), "relation", "relationtype"}:
        return _rule_display_relation_type(value)
    if field in {_normalized_rule_key("状态"), "status"}:
        return _rule_display_status(value, status_allowed)
    return str(value or "").strip()


def _world_rule_entity(rule: Mapping[str, Any]) -> dict[str, Any]:
    """Convert one ``世界.md`` rule into an entity-shaped import record."""

    name = str(rule.get("name") or "").strip()
    value = str(rule.get("value") or "").strip()
    kind = "world_rule"
    summary = value
    typed = re.search(
        r"[（(]\s*类型\s*[:：]\s*(?P<kind>[^)）]+?)\s*[)）]\s*[。.!！！？?]?\s*$",
        value,
    )
    if typed:
        candidate = typed.group("kind").strip()
        summary = value[: typed.start()].rstrip()
        try:
            canonical = _canonical_rule_entity_kind(candidate)
        except StoryStateError:
            canonical = "world_rule"
        if canonical in _WORLD_ENTITY_KINDS:
            kind = canonical
        else:
            summary = value
    else:
        typed_only = re.fullmatch(r"类型\s*[:：]\s*(?P<kind>.+)", value)
        if typed_only:
            try:
                canonical = _canonical_rule_entity_kind(typed_only.group("kind"))
            except StoryStateError:
                canonical = "world_rule"
            if canonical in _WORLD_ENTITY_KINDS:
                kind = canonical
                summary = ""
    return {
        "name": name,
        "kind": kind,
        "summary": summary,
        "aliases": [],
        "status": "active",
    }


def _find_entity_by_key(
    entities: Sequence[Mapping[str, Any]],
    *,
    kind: str,
    name: str,
) -> Mapping[str, Any] | None:
    matches = [
        entity for entity in entities
        if entity.get("kind") == kind and entity.get("name") == name
    ]
    if len(matches) > 1:
        raise StoryStateError(f"ambiguous entity reference: {kind}/{name}")
    return matches[0] if matches else None


def _find_entity_for_rule(
    entities: Sequence[Mapping[str, Any]],
    entry: Mapping[str, Any],
    *,
    kind: str,
    name: str,
) -> tuple[Mapping[str, Any] | None, bool]:
    """Resolve imported rows by stable source identity, never by display name.

    A copied or renamed heading cannot identify a record. Duplicate natural keys
    are reported as ambiguous so an author can attach an explicit marker.
    """

    marker = entry.get("marker") or {}
    source_key = str(entry.get("source_entry_key") or "").strip()
    marker_key = f"{marker.get('kind')}:{marker.get('id')}" if marker.get("kind") and marker.get("id") else ""
    # A copied block keeps the original marker but receives a ``:copy:N``
    # source key.  It must not resolve back to the source entity, otherwise
    # editing the copy would rename the original as well.
    if marker.get("kind") == "entity" and marker.get("id") and source_key == marker_key:
        marked = next(
            (entity for entity in entities if entity.get("id") == marker.get("id")),
            None,
        )
        if marked is not None:
            return marked, True

    if source_key:
        sourced = next(
            (
                entity
                for entity in entities
                if (entity.get("metadata") or {}).get("story_rule_source", {}).get("entry_key")
                == source_key
            ),
            None,
        )
        if sourced is not None:
            return sourced, True

    _find_entity_by_key(entities, kind=kind, name=name)  # raise on ambiguous fallback only
    return None, False


def _story_rule_entity_metadata(entry: Mapping[str, Any]) -> dict[str, Any]:
    """Return the small source identity persisted on imported entities."""
    return _story_rule_source_metadata(entry)


def _story_rule_source_stamp(entry: Mapping[str, Any], fallback: str) -> str:
    marker = entry.get("marker") or {}
    source_id = entry.get("id") or entry.get("source_entry_key") or marker.get("id")
    return f"document:{source_id or fallback}"


def _resolve_story_entity(
    entities: Sequence[Mapping[str, Any]],
    name: Any,
) -> Mapping[str, Any] | None:
    """Resolve an author-written name without guessing through ambiguity."""

    candidate = str(name or "").strip()
    if not candidate:
        return None
    exact = [entity for entity in entities if entity.get("name") == candidate]
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        raise StoryStateError(f"ambiguous entity reference: {candidate}")
    folded = candidate.casefold()
    names = [entity for entity in entities if str(entity.get("name") or "").casefold() == folded]
    if len(names) == 1:
        return names[0]
    if len(names) > 1:
        raise StoryStateError(f"ambiguous entity reference: {candidate}")
    aliases = [
        entity
        for entity in entities
        if any(str(alias).casefold() == folded for alias in entity.get("aliases", []))
    ]
    if len(aliases) == 1:
        return aliases[0]
    if len(aliases) > 1:
        raise StoryStateError(f"ambiguous entity alias: {candidate}")
    return None


def _find_relationship_for_rule(
    relationships: Sequence[Mapping[str, Any]],
    entry: Mapping[str, Any] | None = None,
    *,
    source_id: str,
    target_id: str,
    relation_type: str,
) -> Mapping[str, Any] | None:
    if entry is not None:
        source_key = str(entry.get("source_entry_key") or "").strip()
        marker = entry.get("marker") or {}
        if marker.get("kind") == "relationship" and marker.get("id"):
            marked = next(
                (relationship for relationship in relationships if relationship.get("id") == marker["id"]),
                None,
            )
            if marked is not None:
                return marked
        marker_key = (
            f"{marker.get('kind')}:{marker.get('id')}"
            if marker.get("kind") and marker.get("id")
            else ""
        )
        for relationship in relationships:
            source = (relationship.get("metadata") or {}).get("story_rule_source") or {}
            stored_key = str(source.get("entry_key") or "").strip()
            if source_key and stored_key == source_key:
                return relationship
            if marker_key and stored_key == marker_key:
                return relationship
    symmetric = RELATION_TYPES[relation_type].get("direction") == "symmetric"
    for relationship in relationships:
        if relationship.get("relation_type") != relation_type:
            continue
        endpoints = (relationship.get("source_entity_id"), relationship.get("target_entity_id"))
        if endpoints == (source_id, target_id) or (
            symmetric and endpoints == (target_id, source_id)
        ):
            return relationship
    return None


def _find_fact_for_rule(
    facts: Sequence[Mapping[str, Any]],
    entry: Mapping[str, Any] | None = None,
    *,
    subject_id: str,
    predicate: str,
    object_entity_id: str | None,
    object_value: str | None,
) -> Mapping[str, Any] | None:
    if entry is not None:
        source_key = str(entry.get("source_entry_key") or "").strip()
        marker = entry.get("marker") or {}
        if marker.get("kind") == "fact" and marker.get("id"):
            marked = next((fact for fact in facts if fact.get("id") == marker["id"]), None)
            if marked is not None:
                return marked
        marker_key = (
            f"{marker.get('kind')}:{marker.get('id')}"
            if marker.get("kind") and marker.get("id")
            else ""
        )
        for fact in facts:
            source = (fact.get("metadata") or {}).get("story_rule_source") or {}
            stored_key = str(source.get("entry_key") or "").strip()
            if source_key and stored_key == source_key:
                return fact
            if marker_key and stored_key == marker_key:
                return fact
    for fact in facts:
        if (
            fact.get("subject_entity_id") == subject_id
            and fact.get("predicate") == predicate
            and fact.get("object_entity_id") == object_entity_id
            and fact.get("object_value") == object_value
        ):
            return fact
    return None


def _find_chapter_for_rule(
    chapters: Sequence[Mapping[str, Any]],
    name: Any,
) -> Mapping[str, Any] | None:
    candidate = str(name or "").strip()
    if not candidate:
        return None
    exact = [
        chapter
        for chapter in chapters
        if chapter.get("title") == candidate or chapter.get("note_path") == candidate
    ]
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        raise StoryStateError(f"ambiguous chapter reference: {candidate}")
    folded = candidate.casefold()
    folded_matches = [
        chapter
        for chapter in chapters
        if folded in {
            str(chapter.get("title") or "").casefold(),
            str(chapter.get("note_path") or "").casefold(),
        }
    ]
    if len(folded_matches) > 1:
        raise StoryStateError(f"ambiguous chapter reference: {candidate}")
    return folded_matches[0] if folded_matches else None


def _sync_result(project_id: str) -> dict[str, Any]:
    return {
        "project_id": project_id,
        "format_version": STORY_RULE_FORMAT_VERSION,
        "status": "synced",
        "changed": False,
        "created": {key: 0 for key in ("entities", "relationships", "facts", "threads")},
        "updated": {key: 0 for key in ("entities", "relationships", "facts", "threads")},
        "deleted": {key: 0 for key in ("entities", "relationships", "facts", "threads")},
        "skipped": {key: 0 for key in ("entities", "relationships", "facts", "threads")},
        "errors": [],
        "warnings": [],
        "documents": {},
    }


_SYNC_OWNED_METADATA_KEY = "story_rule_source"


def _sync_write(
    store: StoryStateStore, kind: str, row: Mapping[str, Any], changes: Mapping[str, Any]
) -> tuple[dict[str, Any], bool]:
    """反向同步的写入：守卫钉在**调用方读过的那一行**上，撞车才重算。

    为什么要有这一处（K01 §8 第 2 条"其它更新入口逐条核实、不许类推"量出来的，DEV-20260927-020）：
    四个 upsert 都把 `metadata` 当**整列**写回，而那份值是调用方这一次读出来的 —— 读到过期快照
    就等于把别人刚写进去的键一起写回去，且静默。

    两半都得在，缺一不可：
    - 守卫用 `row["revision_id"]`，可选地再校验 `row["updated_at"]`。令牌必须来自**调用方读过的那一行**，
      才能发现它在期间被人改过；在写入前重新读现值会抹掉"我手上这份是旧的"这一事实。
    - 撞车后按**新读到的那一行**重算：同步要落的只是它自己那一格（`story_rule_source`），
      重算因此是幂等的；两次都撞才把冲突报出去，不静默覆盖作者手写
      （与 `#_persist_story_record_source` 同一口径）。
    """

    updaters = {
        "entity": (store.update_entity, store.get_entity),
        "relationship": (store.update_relationship, store.get_relationship),
        "fact": (store.update_fact, store.get_fact),
        "thread": (store.update_thread, store.get_thread),
    }
    update, get = updaters[kind]
    record_id = str(row["id"])
    current = dict(row)
    for attempt in (1, 2):
        payload = dict(changes)
        if "metadata" in payload:
            # `changes["metadata"]` 里除了自己那一格，别的全是调用方那一次读带出来的旧值 —— 不许跟着写回去
            owned = (payload["metadata"] or {}).get(_SYNC_OWNED_METADATA_KEY)
            merged = dict(current.get("metadata") or {})
            if owned is None or merged.get(_SYNC_OWNED_METADATA_KEY) == owned:
                payload.pop("metadata")
            else:
                merged[_SYNC_OWNED_METADATA_KEY] = owned
                payload["metadata"] = merged
        if not payload:
            return current, False
        try:
            return update(
                record_id,
                expected_revision_id=current["revision_id"],
                expected_updated_at=current["updated_at"],
                **payload,
            ), True
        except StoryStateError as exc:
            if "revision conflict" not in str(exc):
                raise
            if attempt == 2:
                raise
            fresh = get(record_id)  # 只有真撞车才多读这一次现值
            if fresh is None:
                raise StoryStateError(f"{kind} not found") from exc
            current = fresh
    raise AssertionError("unreachable")  # pragma: no cover


def sync_story_rule_documents(
    notes_root: str | Path,
    store: StoryStateStore,
) -> dict[str, Any]:
    """Import explicit root rule Markdown into the project's Story state.

    A valid document with an explicit rule section is reconciled in both
    directions: entries are imported/upserted and previously linked entries
    removed by the author are deleted from Story state. Missing files, empty
    files, invalid files, and files without an explicit rule section are never
    destructive. Natural keys keep hand-written blocks compatible while source
    metadata keeps generated GUI blocks tied to their exact identity.
    """

    with _STORY_RULE_WRITE_LOCK:
        view = read_story_rule_documents(notes_root, store.project_id)
        result = _sync_result(store.project_id)
        invalid_modules: set[str] = set()

        for module, document in view["documents"].items():
            module_result = {
                "path": document["path"],
                "status": document["status"],
                "valid": document["valid"],
                "entry_count": document.get("entry_count", 0),
                "applied": 0,
                "created": 0,
                "updated": 0,
                "deleted": 0,
                "skipped": 0,
            }
            result["documents"][module] = module_result
            for warning in document.get("warnings", []):
                result["warnings"].append(f"{module}: {warning}")
            if not document.get("valid", True):
                invalid_modules.add(module)
                for error in document.get("errors", []):
                    result["errors"].append(f"{module}: {error}")

        def mark_created(module: str, record_type: str) -> None:
            module_result = result["documents"][module]
            module_result["applied"] += 1
            module_result["created"] += 1
            result["created"][record_type] += 1
            result["changed"] = True

        def mark_updated(module: str, record_type: str) -> None:
            module_result = result["documents"][module]
            module_result["applied"] += 1
            module_result["updated"] += 1
            result["updated"][record_type] += 1
            result["changed"] = True

        def mark_deleted(module: str, record_type: str) -> None:
            module_result = result["documents"][module]
            module_result["deleted"] += 1
            result["deleted"][record_type] += 1
            result["changed"] = True

        def mark_skipped(module: str, record_type: str, message: str, *, warning: bool = False) -> None:
            result["documents"][module]["skipped"] += 1
            result["skipped"][record_type] += 1
            target = result["warnings"] if warning else result["errors"]
            target.append(f"{module}: {message}")

        def process_entity(module: str, entry: Mapping[str, Any]) -> None:
            try:
                if module == "world":
                    candidate = _world_rule_entity(entry)
                else:
                    candidate = {
                        "name": str(entry.get("name") or "").strip(),
                        "kind": _canonical_rule_entity_kind(entry.get("kind")),
                        "summary": str(entry.get("summary") or "").strip(),
                        "aliases": [
                            str(alias).strip()
                            for alias in entry.get("aliases", [])
                            if str(alias).strip()
                        ],
                        "status": _canonical_rule_status(
                            entry.get("status"), ENTITY_STATUSES, "active", "entity status"
                        ),
                    }
                name = candidate["name"]
                if not name:
                    raise StoryStateError("entity name is required")
                existing, _matched_by_source = _find_entity_for_rule(
                    store.list_entities(status=None),
                    entry,
                    kind=candidate["kind"],
                    name=name,
                )
                source_metadata = _story_rule_entity_metadata(entry)
                source_stamp = _story_rule_source_stamp(entry, f"{module}:{candidate['kind']}:{name}")
                if existing is None:
                    store.create_entity(**candidate, metadata=source_metadata, source_stamp=source_stamp)
                    mark_created(module, "entities")
                    return
                metadata = dict(existing.get("metadata") or {})
                metadata["story_rule_source"] = source_metadata["story_rule_source"]
                changes = {
                    field: candidate[field]
                    for field in ("kind", "name", "summary", "aliases", "status")
                    if existing.get(field) != candidate[field]
                }
                # The Markdown marker remains an identity source even if an
                # author replaces the metadata column. Always offer the owned
                # source key to _sync_write so its retry can restore that key
                # on a fresh row without losing the author's other keys.
                changes["metadata"] = metadata
                if existing.get("source_stamp") != source_stamp:
                    changes["source_stamp"] = source_stamp
                if changes and _sync_write(store, "entity", existing, changes)[1]:
                    mark_updated(module, "entities")
                else:
                    result["documents"][module]["applied"] += 1
            except StoryStateError as exc:
                mark_skipped(module, "entities", f"{entry.get('name') or entry.get('title')}: {exc}")

        for module in ("world", "entities"):
            document = view["documents"][module]
            if module in invalid_modules or not document.get("exists") or not document.get("entry_count"):
                continue
            seen: set[tuple[str, str]] = set()
            for entry in document.get("entries", []):
                if module == "world":
                    candidate = _world_rule_entity(entry)
                else:
                    try:
                        candidate = {
                            "name": str(entry.get("name") or "").strip(),
                            "kind": _canonical_rule_entity_kind(entry.get("kind")),
                        }
                    except StoryStateError:
                        candidate = {"name": str(entry.get("name") or "").strip(), "kind": ""}
                key = (candidate["kind"], candidate["name"])
                if key in seen:
                    mark_skipped(module, "entities", f"duplicate entity block: {candidate['name']}", warning=True)
                    continue
                seen.add(key)
                process_entity(module, entry)

        entities = store.list_entities(status=None)

        def process_relationship(entry: Mapping[str, Any]) -> None:
            module = "relations"
            try:
                relation_type = _canonical_rule_relation_type(entry.get("relation_type"))
                source = _resolve_story_entity(entities, entry.get("source_name"))
                target = _resolve_story_entity(entities, entry.get("target_name"))
                if source is None:
                    raise StoryStateError(f"relationship source not found: {entry.get('source_name')}")
                if target is None:
                    raise StoryStateError(f"relationship target not found: {entry.get('target_name')}")
                status = _canonical_rule_status(
                    entry.get("status"), RELATION_STATUSES, "active", "relationship status"
                )
                existing = _find_relationship_for_rule(
                    store.list_relationships(),
                    entry,
                    source_id=source["id"],
                    target_id=target["id"],
                    relation_type=relation_type,
                )
                source_metadata = _story_rule_source_metadata(entry)
                source_stamp = _story_rule_source_stamp(entry, relation_type)
                if existing is None:
                    store.create_relationship(
                        source_entity_id=source["id"],
                        target_entity_id=target["id"],
                        relation_type=relation_type,
                        direction=RELATION_TYPES[relation_type]["direction"],
                        status=status,
                        source_stamp=source_stamp,
                        metadata=source_metadata,
                    )
                    mark_created(module, "relationships")
                else:
                    metadata = dict(existing.get("metadata") or {})
                    if source_metadata["story_rule_source"].get("entry_key"):
                        metadata["story_rule_source"] = source_metadata["story_rule_source"]
                    changes: dict[str, Any] = {
                        field: value
                        for field, value in {
                            "source_entity_id": source["id"],
                            "target_entity_id": target["id"],
                            "relation_type": relation_type,
                            "direction": RELATION_TYPES[relation_type]["direction"],
                            "status": status,
                        }.items()
                        if existing.get(field) != value
                    }
                    changes["metadata"] = metadata
                    if existing.get("source_stamp") != source_stamp:
                        changes["source_stamp"] = source_stamp
                    if changes and _sync_write(store, "relationship", existing, changes)[1]:
                        mark_updated(module, "relationships")
                    else:
                        result["documents"][module]["applied"] += 1
            except StoryStateError as exc:
                mark_skipped(module, "relationships", f"{entry.get('title') or entry.get('source_name')}: {exc}")

        def process_fact(entry: Mapping[str, Any]) -> None:
            module = "relations"
            try:
                subject = _resolve_story_entity(entities, entry.get("subject_name"))
                if subject is None:
                    raise StoryStateError(f"fact subject not found: {entry.get('subject_name')}")
                object_entity = _resolve_story_entity(entities, entry.get("object_name"))
                object_entity_id = object_entity["id"] if object_entity is not None else None
                object_value = None if object_entity is not None else str(entry.get("object_name") or "").strip()
                predicate = str(entry.get("predicate") or "").strip().lower()
                if not predicate:
                    raise StoryStateError("fact predicate is required")
                status = _canonical_rule_status(entry.get("status"), FACT_STATUSES, "active", "fact status")
                existing = _find_fact_for_rule(
                    store.list_facts(),
                    entry,
                    subject_id=subject["id"],
                    predicate=predicate,
                    object_entity_id=object_entity_id,
                    object_value=object_value,
                )
                source_metadata = _story_rule_source_metadata(entry)
                source_stamp = _story_rule_source_stamp(entry, predicate)
                if existing is None:
                    store.create_fact(
                        subject_entity_id=subject["id"],
                        predicate=predicate,
                        object_entity_id=object_entity_id,
                        object_value=object_value,
                        status=status,
                        source_stamp=source_stamp,
                        metadata=source_metadata,
                    )
                    mark_created(module, "facts")
                else:
                    metadata = dict(existing.get("metadata") or {})
                    if source_metadata["story_rule_source"].get("entry_key"):
                        metadata["story_rule_source"] = source_metadata["story_rule_source"]
                    changes: dict[str, Any] = {
                        field: value
                        for field, value in {
                            "subject_entity_id": subject["id"],
                            "predicate": predicate,
                            "object_entity_id": object_entity_id,
                            "object_value": object_value,
                            "status": status,
                        }.items()
                        if existing.get(field) != value
                    }
                    changes["metadata"] = metadata
                    if existing.get("source_stamp") != source_stamp:
                        changes["source_stamp"] = source_stamp
                    if changes and _sync_write(store, "fact", existing, changes)[1]:
                        mark_updated(module, "facts")
                    else:
                        result["documents"][module]["applied"] += 1
            except StoryStateError as exc:
                mark_skipped(module, "facts", f"{entry.get('title') or entry.get('subject_name')}: {exc}")

        relations_document = view["documents"]["relations"]
        if "relations" not in invalid_modules and relations_document.get("exists") and relations_document.get("entry_count"):
            seen_relationships: set[tuple[str, str, str]] = set()
            for entry in relations_document.get("relationships", []):
                key = (
                    str(entry.get("source_name") or "").strip(),
                    str(entry.get("target_name") or "").strip(),
                    str(entry.get("relation_type") or "").strip(),
                )
                if key in seen_relationships:
                    mark_skipped("relations", "relationships", f"duplicate relationship block: {key[0]}", warning=True)
                    continue
                seen_relationships.add(key)
                process_relationship(entry)
            seen_facts: set[tuple[str, str, str]] = set()
            for entry in relations_document.get("facts", []):
                key = (
                    str(entry.get("subject_name") or "").strip(),
                    str(entry.get("predicate") or "").strip(),
                    str(entry.get("object_name") or "").strip(),
                )
                if key in seen_facts:
                    mark_skipped("relations", "facts", f"duplicate fact block: {key[0]}", warning=True)
                    continue
                seen_facts.add(key)
                process_fact(entry)

        threads_document = view["documents"]["threads"]
        if "threads" not in invalid_modules and threads_document.get("exists") and threads_document.get("entry_count"):
            seen_titles: set[str] = set()
            chapters = store.list_chapters()
            for entry in threads_document.get("entries", []):
                title = str(entry.get("title") or "").strip()
                if title in seen_titles:
                    mark_skipped("threads", "threads", f"duplicate thread block: {title}", warning=True)
                    continue
                seen_titles.add(title)
                try:
                    status = _canonical_rule_status(entry.get("status"), THREAD_STATUSES, "open", "thread status")
                    entity_ids: list[str] = []
                    for name in entry.get("entity_names", []):
                        entity = _resolve_story_entity(entities, name)
                        if entity is None:
                            mark_skipped("threads", "threads", f"thread {title}: entity not found: {name}", warning=True)
                            continue
                        entity_ids.append(entity["id"])
                    chapter_ids: list[str] = []
                    for name in entry.get("chapter_names", []):
                        chapter = _find_chapter_for_rule(chapters, name)
                        if chapter is None:
                            mark_skipped("threads", "threads", f"thread {title}: chapter not found: {name}", warning=True)
                            continue
                        chapter_ids.append(chapter["id"])
                    source_key = str(entry.get("source_entry_key") or "").strip()
                    marker = entry.get("marker") or {}
                    marker_key = (
                        f"{marker.get('kind')}:{marker.get('id')}"
                        if marker.get("kind") and marker.get("id")
                        else ""
                    )
                    existing = next(
                        (
                            thread
                            for thread in store.list_threads()
                            if source_key
                            and _record_source_key(thread) in {source_key, marker_key}
                        ),
                        None,
                    )
                    if existing is None and marker.get("kind") == "thread" and marker.get("id"):
                        existing = next(
                            (
                                thread
                                for thread in store.list_threads()
                                if thread.get("id") == marker["id"]
                            ),
                            None,
                        )
                    if existing is None:
                        same_title = [thread for thread in store.list_threads() if thread.get("title") == title]
                        if len(same_title) > 1:
                            raise StoryStateError(f"ambiguous story line reference: {title}")
                    values = {
                        "title": title,
                        "summary": str(entry.get("summary") or "").strip(),
                        "status": status,
                        "entity_ids": entity_ids,
                        "chapter_ids": chapter_ids,
                    }
                    source_metadata = _story_rule_source_metadata(entry)
                    source_stamp = _story_rule_source_stamp(entry, title)
                    if existing is None:
                        store.create_thread(
                            **values,
                            source_stamp=source_stamp,
                            metadata=source_metadata,
                        )
                        mark_created("threads", "threads")
                    else:
                        metadata = dict(existing.get("metadata") or {})
                        if source_metadata["story_rule_source"].get("entry_key"):
                            metadata["story_rule_source"] = source_metadata["story_rule_source"]
                        changes = {
                            field: value
                            for field, value in values.items()
                            if existing.get(field) != value
                        }
                        changes["metadata"] = metadata
                        if existing.get("source_stamp") != source_stamp:
                            changes["source_stamp"] = source_stamp
                        if changes and _sync_write(store, "thread", existing, changes)[1]:
                            mark_updated("threads", "threads")
                        else:
                            result["documents"]["threads"]["applied"] += 1
                except StoryStateError as exc:
                    mark_skipped("threads", "threads", f"{title}: {exc}")

        def can_reconcile(module: str) -> bool:
            document = view["documents"][module]
            module_result = result["documents"][module]
            return bool(
                document.get("exists")
                and document.get("valid")
                and document.get("has_rule_section")
                and module_result.get("skipped", 0) == 0
            )

        def source_belongs_to(record: Mapping[str, Any], module: str) -> bool:
            source = (record.get("metadata") or {}).get("story_rule_source") or {}
            return bool(
                _record_source_key(record)
                and source.get("module") == module
                and source.get("document_path") == STORY_ENTRY_DEFINITIONS[module]["path"]
            )

        def entity_natural_key(module: str, entry: Mapping[str, Any]) -> tuple[str, str] | None:
            try:
                candidate = _world_rule_entity(entry) if module == "world" else {
                    "name": str(entry.get("name") or "").strip(),
                    "kind": _canonical_rule_entity_kind(entry.get("kind")),
                }
            except StoryStateError:
                return None
            if not candidate.get("name"):
                return None
            return str(candidate["kind"]), str(candidate["name"])

        def remove_stale_record(record_type: str, record: Mapping[str, Any]) -> None:
            """Remove state already deleted from Markdown.

            删除为什么带两枚令牌（K02 删除侧，DEV-20260927-028）：`revision_id` 服务端写一次
            不前进，只带它等于把作者刚改过的那一行静默删掉；`updated_at` 才是会前进的那枚。
            撞车抛 StoryStateError，外层那圈本来就 `mark_skipped` 并写进 `errors` ——
            "没删成"要报出来，不许藏。

            The target block is already gone. Dependent generated blocks still
            need removing, but positional hand-written blocks are left alone
            to avoid deleting a different block after indexes shift.
            """

            if record_type == "entity":
                relationships = store.list_relationships(entity_id=record["id"])
                facts = store.list_facts(entity_id=record["id"])
                for relationship in relationships:
                    if _record_source_key(relationship).startswith("relationship:") or not _record_source_key(relationship):
                        _remove_story_rule_block(notes_root, "relationship", relationship, store)
                    store.delete_relationship(
                        relationship["id"],
                        expected_revision_id=relationship.get("revision_id"),
                        expected_updated_at=relationship.get("updated_at"),
                    )
                    mark_deleted("relations", "relationships")
                for fact in facts:
                    if _record_source_key(fact).startswith("fact:") or not _record_source_key(fact):
                        _remove_story_rule_block(notes_root, "fact", fact, store)
                    store.delete_fact(
                        fact["id"],
                        expected_revision_id=fact.get("revision_id"),
                        expected_updated_at=fact.get("updated_at"),
                    )
                    mark_deleted("relations", "facts")
                _detach_entity_from_threads(store, str(record["id"]))
                # 上面几支子记录都带着会前进的令牌，实体自己也不能是裸的：
                # 这一支此前一枚都不带，作者刚改过的人物会被静默删掉（DEV-20260927-033 的判据）
                store.delete_entity(
                    record["id"],
                    expected_revision_id=record.get("revision_id"),
                    expected_updated_at=record.get("updated_at"),
                )
                mark_deleted(_story_entity_module(record.get("kind")), "entities")
                return
            if record_type == "relationship":
                store.delete_relationship(
                    record["id"],
                    expected_revision_id=record.get("revision_id"),
                    expected_updated_at=record.get("updated_at"),
                )
                mark_deleted("relations", "relationships")
                return
            if record_type == "fact":
                store.delete_fact(
                    record["id"],
                    expected_revision_id=record.get("revision_id"),
                    expected_updated_at=record.get("updated_at"),
                )
                mark_deleted("relations", "facts")
                return
            store.delete_thread(
                record["id"],
                expected_revision_id=record.get("revision_id"),
                expected_updated_at=record.get("updated_at"),
            )
            mark_deleted("threads", "threads")

        if can_reconcile("world") or can_reconcile("entities"):
            for module in ("world", "entities"):
                if not can_reconcile(module):
                    continue
                document = view["documents"][module]
                current_source_keys = {
                    str(entry.get("source_entry_key") or "").strip()
                    for entry in document.get("entries", [])
                    if str(entry.get("source_entry_key") or "").strip()
                }
                current_natural_keys = {
                    key
                    for entry in document.get("entries", [])
                    if (key := entity_natural_key(module, entry)) is not None
                }
                for entity in list(store.list_entities(status=None)):
                    if not source_belongs_to(entity, module):
                        continue
                    source_key = _record_source_key(entity)
                    natural_key = (entity.get("kind", ""), entity.get("name", ""))
                    if source_key in current_source_keys or natural_key in current_natural_keys:
                        continue
                    try:
                        remove_stale_record("entity", entity)
                    except StoryStateError as exc:
                        mark_skipped(module, "entities", f"delete {entity.get('name')}: {exc}")

        if can_reconcile("relations"):
            entities = store.list_entities(status=None)
            document = view["documents"]["relations"]
            current_relationship_keys = {
                str(entry.get("source_entry_key") or "").strip()
                for entry in document.get("relationships", [])
                if str(entry.get("source_entry_key") or "").strip()
            }
            current_relationship_signatures: set[tuple[str, str, str]] = set()
            for entry in document.get("relationships", []):
                try:
                    source = _resolve_story_entity(entities, entry.get("source_name"))
                    target = _resolve_story_entity(entities, entry.get("target_name"))
                    relation_type = _canonical_rule_relation_type(entry.get("relation_type"))
                except StoryStateError:
                    continue
                if source is not None and target is not None:
                    current_relationship_signatures.add((source["id"], target["id"], relation_type))

            for relationship in list(store.list_relationships()):
                if not source_belongs_to(relationship, "relations"):
                    continue
                source_key = _record_source_key(relationship)
                signature = (
                    relationship.get("source_entity_id"),
                    relationship.get("target_entity_id"),
                    relationship.get("relation_type"),
                )
                symmetric = RELATION_TYPES.get(relationship.get("relation_type"), {}).get("direction") == "symmetric"
                present = signature in current_relationship_signatures or (
                    symmetric
                    and (signature[1], signature[0], signature[2]) in current_relationship_signatures
                )
                if source_key in current_relationship_keys or present:
                    continue
                try:
                    remove_stale_record("relationship", relationship)
                except StoryStateError as exc:
                    mark_skipped("relations", "relationships", f"delete relationship: {exc}")

            current_fact_keys = {
                str(entry.get("source_entry_key") or "").strip()
                for entry in document.get("facts", [])
                if str(entry.get("source_entry_key") or "").strip()
            }
            current_fact_signatures: set[tuple[Any, Any, Any, Any]] = set()
            for entry in document.get("facts", []):
                try:
                    subject = _resolve_story_entity(entities, entry.get("subject_name"))
                    object_entity = _resolve_story_entity(entities, entry.get("object_name"))
                except StoryStateError:
                    continue
                if subject is None:
                    continue
                object_id = object_entity["id"] if object_entity is not None else None
                object_value = None if object_entity is not None else str(entry.get("object_name") or "").strip()
                current_fact_signatures.add(
                    (subject["id"], str(entry.get("predicate") or "").strip().lower(), object_id, object_value)
                )
            for fact in list(store.list_facts()):
                if not source_belongs_to(fact, "relations"):
                    continue
                signature = (
                    fact.get("subject_entity_id"),
                    fact.get("predicate"),
                    fact.get("object_entity_id"),
                    fact.get("object_value"),
                )
                if _record_source_key(fact) in current_fact_keys or signature in current_fact_signatures:
                    continue
                try:
                    remove_stale_record("fact", fact)
                except StoryStateError as exc:
                    mark_skipped("relations", "facts", f"delete fact: {exc}")

        if can_reconcile("threads"):
            document = view["documents"]["threads"]
            current_thread_keys = {
                str(entry.get("source_entry_key") or "").strip()
                for entry in document.get("entries", [])
                if str(entry.get("source_entry_key") or "").strip()
            }
            current_thread_titles = {
                str(entry.get("title") or "").strip() for entry in document.get("entries", [])
            }
            for thread in list(store.list_threads()):
                if not source_belongs_to(thread, "threads"):
                    continue
                if _record_source_key(thread) in current_thread_keys or thread.get("title") in current_thread_titles:
                    continue
                try:
                    remove_stale_record("thread", thread)
                except StoryStateError as exc:
                    mark_skipped("threads", "threads", f"delete {thread.get('title')}: {exc}")

        if invalid_modules:
            result["status"] = "partial" if result["changed"] else "invalid"
        elif result["errors"]:
            result["status"] = "partial"
        return result


def story_record_document_path(record_type: str, record: Mapping[str, Any]) -> str:
    """Return the project-relative author document owned by one Story record."""

    kind = str(record_type or "").strip().lower()
    if kind == "entity":
        module = _story_entity_module(record.get("kind"))
    elif kind in {"relationship", "fact"}:
        module = "relations"
    elif kind == "thread":
        module = "threads"
    else:
        raise StoryStateError(f"unsupported story record type: {record_type}")
    definition = STORY_ENTRY_DEFINITIONS.get(module)
    if definition is None:
        raise StoryStateError("unsupported story entry")
    return str(definition["path"])


def _story_entity_document_block(record: Mapping[str, Any]) -> tuple[str, str, str, str]:
    """Build the canonical marker block for an entity from the current record."""

    entity_kind = _single_line_rule_value(record.get("kind"))
    module = _story_entity_module(entity_kind)
    record_id = _single_line_rule_value(record.get("id"))
    marker = f"<!-- storyide:entity:{record_id} -->"
    name = _single_line_rule_value(record.get("name"))
    summary = _single_line_rule_value(record.get("summary"))
    if module == "entities":
        aliases = "、".join(
            _single_line_rule_value(alias)
            for alias in (record.get("aliases") or [])
            if _single_line_rule_value(alias)
        )
        block = _story_rule_block(
            marker,
            name,
            (
                ("类型", entity_kind),
                ("别名", aliases),
                ("简介", summary),
                ("状态", record.get("status")),
            ),
            status_allowed=ENTITY_STATUSES,
        )
        return module, "人物", marker, block
    if module == "threads":
        block = _story_rule_block(
            marker,
            name,
            (("摘要", summary), ("状态", record.get("status"))),
            status_allowed=THREAD_STATUSES,
        )
        return module, "故事线", marker, block
    if module == "relations":
        block = _story_rule_block(
            marker,
            name,
            (("主体", name), ("关系", entity_kind), ("对象", summary or name), ("状态", record.get("status"))),
            status_allowed=RELATION_STATUSES,
        )
        return module, "关系", marker, block
    display_kind = _rule_display_entity_kind(entity_kind)
    world_value = summary or f"类型：{display_kind}"
    if summary:
        world_value = f"{summary}（类型：{display_kind}）"
    block = f"{marker}\n- {name}：{_single_line_rule_value(world_value)}"
    return module, "规则", marker, block


def _story_relationship_document_block(
    record: Mapping[str, Any], store: StoryStateStore
) -> tuple[str, str]:
    """Build the marker block for a relationship from project-owned endpoint names."""

    record_id = _single_line_rule_value(record.get("id"))
    source = store.get_entity(str(record.get("source_entity_id") or ""))
    target = store.get_entity(str(record.get("target_entity_id") or ""))
    if not record_id:
        raise StoryStateError("story relationship id is required for document sync")
    if source is None or target is None:
        raise StoryStateError("relationship endpoints must belong to this project")
    relation_type = _single_line_rule_value(record.get("relation_type"))
    display_relation_type = _rule_display_relation_type(relation_type)
    marker = f"<!-- storyide:relationship:{record_id} -->"
    block = _story_rule_block(
        marker,
        f"{source['name']}与{target['name']}：{display_relation_type}",
        (
            ("主体", source["name"]),
            ("关系", relation_type),
            ("对象", target["name"]),
            ("状态", record.get("status")),
            ("说明", record.get("notes")),
        ),
        status_allowed=RELATION_STATUSES,
    )
    return marker, block


def _replace_story_entity_block(content: str, module: str, marker: str, block: str) -> str:
    """Replace exactly one generated entity block while retaining document surroundings."""

    marker_lines = _top_level_story_marker_indices(content)
    if len(marker_lines.get(marker, [])) != 1:
        raise StoryRevisionError(
            "story_document_source_conflict",
            "the linked entity marker is missing or duplicated",
            status=409,
        )

    lines = content.splitlines(keepends=True)
    start = marker_lines[marker][0]
    end = start + 1
    if module == "world":
        while end < len(lines) and not lines[end].strip():
            end += 1
        if end < len(lines) and lines[end].strip().startswith(("-", "*")):
            end += 1
    else:
        while end < len(lines) and not lines[end].strip():
            end += 1
        heading = HEADING_RE.match(lines[end].rstrip("\r\n")) if end < len(lines) else None
        if heading and len(heading.group("marks")) in {2, 3}:
            heading_level = len(heading.group("marks"))
            end += 1
            while end < len(lines):
                candidate = lines[end].rstrip("\r\n")
                next_heading = HEADING_RE.match(candidate)
                if _story_marker(candidate) or (next_heading and len(next_heading.group("marks")) <= heading_level):
                    break
                if candidate.strip() and not (
                    RULE_FIELD_RE.match(candidate) or candidate.strip().startswith(("-", "*"))
                ):
                    break
                end += 1
        else:
            while end < len(lines):
                candidate = lines[end].rstrip("\r\n")
                next_heading = HEADING_RE.match(candidate)
                if _story_marker(candidate) or (next_heading and len(next_heading.group("marks")) <= 3):
                    break
                end += 1
    while end < len(lines) and not lines[end].strip():
        end += 1

    newline = "\r\n" if "\r\n" in content else "\n"
    replacement = block.replace("\n", newline).rstrip("\r\n") + newline
    if end < len(lines):
        replacement += newline
    return "".join(lines[:start]) + replacement + "".join(lines[end:])


def sync_story_record(
    notes_root: str | Path,
    store: StoryStateStore,
    record_type: str,
    record: Mapping[str, Any],
    *,
    before_finalize: Callable[[dict[str, Any]], Any] | None = None,
) -> dict[str, Any]:
    """Persist a newly-created Story record in its author-facing Markdown.

    SQLite remains the structured index, while the generated Markdown block is
    the visible, editable project document. This one entry point is shared by
    HTTP/MCP callers so the two representations cannot silently diverge on
    creation.
    """

    kind = str(record_type or "").strip().lower()
    record_id = _single_line_rule_value(record.get("id"))
    if not record_id:
        raise StoryStateError("story record id is required for document sync")
    # Store the generated marker identity before writing the block.  This is
    # what lets a later Markdown save distinguish “author removed this GUI
    # record” from an unrelated hand-written entry with the same title.
    persisted_record = _persist_story_record_source(store, kind, record)
    # API callers pass the freshly-created dict through this function. Keep
    # its revision/metadata current after the source link write so a delete
    # immediately following creation does not fail against a stale timestamp.
    if isinstance(record, dict):
        record.update(persisted_record)

    if kind == "entity":
        module, section_title, marker, block = _story_entity_document_block(record)
        return _append_story_rule_block(
            notes_root, module, section_title, marker, block, store=store, before_finalize=before_finalize
        )

    if kind == "relationship":
        marker, block = _story_relationship_document_block(record, store)
        return _append_story_rule_block(
            notes_root, "relations", "关系", marker, block, store=store, before_finalize=before_finalize
        )

    if kind == "fact":
        subject = store.get_entity(str(record.get("subject_entity_id") or ""))
        if subject is None:
            raise StoryStateError("fact subject must belong to this project")
        object_entity = None
        if record.get("object_entity_id"):
            object_entity = store.get_entity(str(record["object_entity_id"]))
            if object_entity is None:
                raise StoryStateError("fact object must belong to this project")
        object_name = object_entity["name"] if object_entity else record.get("object_value")
        predicate = _single_line_rule_value(record.get("predicate"))
        marker = f"<!-- storyide:fact:{record_id} -->"
        block = _story_rule_block(
            marker,
            f"{subject['name']}{predicate}{object_name}",
            (
                ("主体", subject["name"]),
                ("谓词", predicate),
                ("对象", object_name),
                ("状态", record.get("status")),
            ),
            status_allowed=FACT_STATUSES,
        )
        return _append_story_rule_block(
            notes_root, "relations", "事实", marker, block, store=store, before_finalize=before_finalize
        )

    if kind == "thread":
        entity_names = []
        for entity_id in record.get("entity_ids") or []:
            entity = store.get_entity(str(entity_id))
            if entity is not None:
                entity_names.append(entity["name"])
        marker = f"<!-- storyide:thread:{record_id} -->"
        block = _story_rule_block(
            marker,
            record.get("title"),
            (
                ("摘要", record.get("summary")),
                ("状态", record.get("status")),
                ("人物", "、".join(entity_names)),
            ),
            status_allowed=THREAD_STATUSES,
        )
        return _append_story_rule_block(
            notes_root, "threads", "故事线", marker, block, store=store, before_finalize=before_finalize
        )

    raise StoryStateError(f"unsupported story record type: {record_type}")


def update_story_entity_record(
    notes_root: str | Path,
    store: StoryStateStore,
    entity_id: str,
    *,
    expected_revision_id: str | None,
    expected_updated_at: str | None = None,
    **changes: Any,
) -> dict[str, Any]:
    """Update an entity with CAS and synchronize its linked generated Markdown block."""

    current = store.get_entity(entity_id)
    if current is None:
        raise StoryStateError("entity not found")
    if not isinstance(expected_revision_id, str) or not expected_revision_id.strip():
        raise StoryRevisionError("expected_revision_required", "expected_revision_id is required")
    if expected_revision_id != current.get("revision_id"):
        raise StoryRevisionError("revision_conflict", "revision conflict: the entity version is stale", status=409)
    if expected_updated_at is not None and expected_updated_at != current.get("updated_at"):
        raise StoryRevisionError("revision_conflict", "revision conflict: entity changed before it was saved", status=409)

    source = (current.get("metadata") or {}).get("story_rule_source")
    if not isinstance(source, Mapping) or not source:
        updated = store.update_entity(
            entity_id,
            expected_revision_id=expected_revision_id,
            expected_updated_at=expected_updated_at,
            **changes,
        )
        updated["document_sync"] = {
            "path": None,
            "changed": False,
            "operation_id": None,
            "chapter_revision_id": None,
        }
        return updated

    source_module = str(source.get("module") or "").strip()
    source_path = str(source.get("document_path") or "").strip()
    definition = STORY_ENTRY_DEFINITIONS.get(source_module)
    if definition is None or source_path != definition["path"]:
        raise StoryRevisionError(
            "story_document_source_conflict", "the linked entity document identity is invalid", status=409
        )
    if str(source.get("entry_key") or "") != f"entity:{entity_id}":
        raise StoryRevisionError(
            "story_document_source_conflict", "the entity does not own a generated marker block", status=409
        )

    updated_record = {**current, **changes}
    module, _section_title, marker, block = _story_entity_document_block(updated_record)
    if module != source_module:
        raise StoryRevisionError(
            "story_document_source_conflict", "changing this entity type would move its linked document", status=409
        )

    root = Path(notes_root).expanduser().resolve()
    target = (root / source_path).resolve()
    if not validate_path_security(str(root), target):
        raise StoryStateError("invalid story rule document path")
    if not target.is_file():
        raise StoryRevisionError(
            "story_document_source_conflict", "the linked entity document is missing", status=409
        )
    try:
        content = target.read_text(encoding="utf-8")
    except OSError as exc:
        raise StoryStateError("failed to read story rule document") from exc
    new_content = _replace_story_entity_block(content, module, marker, block)

    if new_content == content:
        updated = store.update_entity(
            entity_id,
            expected_revision_id=expected_revision_id,
            expected_updated_at=expected_updated_at,
            **changes,
        )
        updated["document_sync"] = {
            "path": source_path,
            "changed": False,
            "operation_id": None,
            "chapter_revision_id": None,
        }
        return updated

    updated_entity: dict[str, Any] = {}

    def finalize_entity(_document_result: dict[str, Any]) -> None:
        updated_entity.update(
            store.update_entity(
                entity_id,
                expected_revision_id=expected_revision_id,
                expected_updated_at=expected_updated_at,
                **changes,
            )
        )

    operation = _write_story_document(
        store,
        root,
        source_path,
        new_content,
        expected_fingerprint=content_fingerprint(content),
        before_finalize=finalize_entity,
    )
    updated_entity["document_sync"] = {
        "path": source_path,
        "changed": True,
        "operation_id": operation.get("operation_id"),
        "chapter_revision_id": operation.get("chapter_revision_id"),
    }
    return updated_entity


def update_story_relationship_record(
    notes_root: str | Path,
    store: StoryStateStore,
    relationship_id: str,
    *,
    expected_revision_id: str | None,
    expected_updated_at: str | None = None,
    **changes: Any,
) -> dict[str, Any]:
    """Update a relationship with CAS and synchronize its linked Markdown block."""

    current = store.get_relationship(relationship_id)
    if current is None:
        raise StoryStateError("relationship not found")
    if not isinstance(expected_revision_id, str) or not expected_revision_id.strip():
        raise StoryRevisionError("expected_revision_required", "expected_revision_id is required")
    if expected_revision_id != current.get("revision_id"):
        raise StoryRevisionError("revision_conflict", "revision conflict: relationship version is stale", status=409)
    if expected_updated_at is not None and expected_updated_at != current.get("updated_at"):
        raise StoryRevisionError("revision_conflict", "revision conflict: relationship changed before it was saved", status=409)

    source = (current.get("metadata") or {}).get("story_rule_source")
    if not isinstance(source, Mapping) or not source:
        updated = store.update_relationship(
            relationship_id,
            expected_revision_id=expected_revision_id,
            expected_updated_at=expected_updated_at,
            **changes,
        )
        updated["document_sync"] = {
            "path": None,
            "changed": False,
            "operation_id": None,
            "chapter_revision_id": None,
        }
        return updated

    source_path = str(source.get("document_path") or "").strip()
    definition = STORY_ENTRY_DEFINITIONS.get("relations")
    if (
        source.get("module") != "relations"
        or definition is None
        or source_path != definition["path"]
        or str(source.get("entry_key") or "") != f"relationship:{relationship_id}"
    ):
        raise StoryRevisionError(
            "story_document_source_conflict",
            "the linked relationship document identity is invalid",
            status=409,
        )

    validation_values = {
        key: current[key]
        for key in (
            "source_entity_id",
            "target_entity_id",
            "relation_type",
            "direction",
            "evidence",
            "status",
            "valid_from",
            "valid_to",
            "visibility",
            "source",
            "confidence",
            "revision_id",
            "source_stamp",
            "notes",
            "metadata",
        )
    }
    validation_values.update(changes)
    store.validate_relationship_input(**validation_values)
    updated_record = {**current, **changes}
    marker, block = _story_relationship_document_block(updated_record, store)
    root = Path(notes_root).expanduser().resolve()
    target = (root / source_path).resolve()
    if not validate_path_security(str(root), target):
        raise StoryStateError("invalid story rule document path")
    if not target.is_file():
        raise StoryRevisionError(
            "story_document_source_conflict",
            "the linked relationship document is missing",
            status=409,
        )
    try:
        content = target.read_text(encoding="utf-8")
    except OSError as exc:
        raise StoryStateError("failed to read story rule document") from exc
    new_content = _replace_story_entity_block(content, "relations", marker, block)

    if new_content == content:
        updated = store.update_relationship(
            relationship_id,
            expected_revision_id=expected_revision_id,
            expected_updated_at=expected_updated_at,
            **changes,
        )
        updated["document_sync"] = {
            "path": source_path,
            "changed": False,
            "operation_id": None,
            "chapter_revision_id": None,
        }
        return updated

    updated_relationship: dict[str, Any] = {}

    def finalize_relationship(_document_result: dict[str, Any]) -> None:
        updated_relationship.update(
            store.update_relationship(
                relationship_id,
                expected_revision_id=expected_revision_id,
                expected_updated_at=expected_updated_at,
                **changes,
            )
        )

    operation = _write_story_document(
        store,
        root,
        source_path,
        new_content,
        expected_fingerprint=content_fingerprint(content),
        before_finalize=finalize_relationship,
    )
    updated_relationship["document_sync"] = {
        "path": source_path,
        "changed": True,
        "operation_id": operation.get("operation_id"),
        "chapter_revision_id": operation.get("chapter_revision_id"),
    }
    return updated_relationship


def normalize_tag(value: Any) -> str:
    """Return the stable, user-facing tag value used by the current index."""

    text = str(value or "").strip()
    if text.startswith("#"):
        text = text[1:].strip()
    return text.casefold()


def normalize_tags(values: Iterable[Any]) -> list[str]:
    """Normalize tags deterministically while keeping one value per tag."""

    normalized = {normalize_tag(value) for value in values}
    normalized.discard("")
    return sorted(normalized)


def _content_fingerprint(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def _frontmatter_bounds(lines: Sequence[str]) -> tuple[int, int] | None:
    if not lines or lines[0].strip() != "---":
        return None
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            return 0, index
    return None


def _line_ending(content: str) -> str:
    return "\r\n" if "\r\n" in content else "\n"


def update_frontmatter_tags(content: str, tags: Iterable[Any]) -> str:
    """Update only the frontmatter ``tags`` field and preserve the body.

    A compact JSON array is valid YAML and is intentionally used for the
    rewritten field. Existing frontmatter keys and body text remain byte-for-
    byte unchanged apart from the replaced tags field.
    """

    normalized = normalize_tags(tags)
    newline = _line_ending(content)
    lines = content.splitlines(keepends=True)
    bounds = _frontmatter_bounds(lines)
    serialized = json.dumps(normalized, ensure_ascii=False)

    if bounds is None:
        prefix = f"---{newline}tags: {serialized}{newline}---{newline}{newline}"
        return prefix + content

    _start, end = bounds
    tag_line_index: int | None = None
    tag_indent = ""
    old_value = ""
    for index in range(1, end):
        match = TAG_FIELD_RE.match(lines[index])
        if match:
            tag_line_index = index
            tag_indent = match.group("indent")
            old_value = match.group("value").strip()
            break

    replacement = f"{tag_indent}tags: {serialized}{newline}"
    if tag_line_index is None:
        lines.insert(end, replacement)
        return "".join(lines)

    lines[tag_line_index] = replacement
    # If the old value was a YAML list, remove only its list-item lines. Do
    # not consume the next frontmatter key or the body delimiter.
    if not old_value:
        index = tag_line_index + 1
        while index < end and TAG_LIST_ITEM_RE.match(lines[index].rstrip("\r\n")):
            del lines[index]
            end -= 1
    return "".join(lines)


def update_note_tags(
    notes_root: str | Path,
    note_path: str,
    *,
    add: Iterable[Any] = (),
    remove: Iterable[Any] = (),
    expected_fingerprint: str | None = None,
    document_service: DocumentService | None = None,
    operation_id: str | None = None,
    operation_args_hash: str | None = None,
) -> dict[str, Any]:
    """Apply an author-confirmed single-note tag update safely."""

    root = Path(notes_root).expanduser().resolve()
    normalized_path = note_path.replace("\\", "/")
    if document_service is not None:
        if document_service.notes_root != root:
            raise StoryStateError("DocumentService belongs to a different project document root")
        normalized_path = document_service.normalize_path(note_path)
    normalized_add = sorted(set(normalize_tags(add)))
    normalized_remove = sorted(set(normalize_tags(remove)))
    stable_operation_id = operation_id or f"tag-update:{uuid4().hex}"
    args_hash = operation_args_hash
    if document_service is not None and args_hash is None:
        args_hash = document_service._operation_args_fingerprint(
            {
                "kind": "update_note_tags",
                "path": normalized_path,
                "add": normalized_add,
                "remove": normalized_remove,
                "expected_fingerprint": expected_fingerprint,
            }
        )
    if document_service is not None and args_hash is not None:
        replay = document_service.replay_operation(
            stable_operation_id,
            kind="save",
            path=normalized_path,
            args_hash=args_hash,
        )
        if replay is not None:
            recorded = replay.get("tag_result")
            if isinstance(recorded, dict):
                return recorded
            raise StoryStateError("tag operation replay result is unavailable")

    target = (root / note_path).resolve()
    if not validate_path_security(str(root), target) or target.suffix.lower() != ".md":
        raise StoryStateError("invalid note path")
    content = get_note_content(str(root), note_path)
    if content is None:
        raise StoryStateError("note not found")
    current_fingerprint = _content_fingerprint(content)
    if expected_fingerprint and expected_fingerprint != current_fingerprint:
        raise StoryStateError("content fingerprint conflict")

    current = set(normalize_tags(parse_tags(content)))
    current.update(normalized_add)
    current.difference_update(normalized_remove)
    next_tags = sorted(current)
    updated_content = update_frontmatter_tags(content, next_tags)
    changed = updated_content != content
    if changed:
        if document_service is None:
            raise StoryStateError("DocumentService is required to write note tags")
        tag_result = {
            "path": normalized_path,
            "tags": next_tags,
            "changed": True,
            "content_fingerprint": _content_fingerprint(updated_content),
            "previous_content_fingerprint": current_fingerprint,
        }
        document_service.save_path(
            normalized_path,
            updated_content,
            expected_fingerprint=current_fingerprint,
            operation_id=stable_operation_id,
            operation_args_hash=args_hash,
            author="author",
            operation_result_extra={"tag_result": tag_result},
        )
        return tag_result
    return {
        "path": normalized_path,
        "tags": next_tags,
        "changed": changed,
        "content_fingerprint": _content_fingerprint(updated_content),
        "previous_content_fingerprint": current_fingerprint,
    }


def _tag_batch_paths(notes_root: str | Path, source_tag: str, paths: Iterable[str] | None) -> list[str]:
    if paths is not None:
        return sorted({str(path).replace("\\", "/") for path in paths if str(path).strip()})
    return sorted(
        str(note.get("path", "")).replace("\\", "/")
        for note in get_notes_by_tag(str(notes_root), source_tag)
        if note.get("path")
    )


def _validate_tag_batch(operation: str, source_tag: Any, target_tag: Any) -> tuple[str, str]:
    if operation not in TAG_BATCH_OPERATIONS:
        raise StoryStateError("unsupported tag operation")
    source = normalize_tag(source_tag)
    target = normalize_tag(target_tag)
    if not source or not target:
        raise StoryStateError("from_tag and to_tag are required")
    if source == target:
        raise StoryStateError("from_tag and to_tag must differ")
    return source, target


def preview_tag_batch(
    notes_root: str | Path,
    *,
    operation: str,
    source_tag: Any,
    target_tag: Any,
    paths: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Build a deterministic, fingerprinted preview for rename/merge."""

    source, target = _validate_tag_batch(operation, source_tag, target_tag)
    root = Path(notes_root).expanduser().resolve()
    changes: list[dict[str, Any]] = []
    for path in _tag_batch_paths(root, source, paths):
        content = get_note_content(str(root), path)
        if content is None:
            raise StoryStateError(f"note not found: {path}")
        current_tags = normalize_tags(parse_tags(content))
        if source not in current_tags:
            continue
        next_tags = normalize_tags([target if tag == source else tag for tag in current_tags])
        updated_content = update_frontmatter_tags(content, next_tags)
        changes.append(
            {
                "path": path,
                "before_tags": current_tags,
                "after_tags": next_tags,
                "before_fingerprint": _content_fingerprint(content),
                "after_fingerprint": _content_fingerprint(updated_content),
            }
        )

    preview_payload = {
        "operation": operation,
        "from_tag": source,
        "to_tag": target,
        "changes": changes,
    }
    preview_id = hashlib.sha256(
        json.dumps(preview_payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    return {
        "preview_id": preview_id,
        "operation": operation,
        "from_tag": source,
        "to_tag": target,
        "changed_count": len(changes),
        "changes": changes,
        "paths": [change["path"] for change in changes],
    }


def apply_tag_batch(
    notes_root: str | Path,
    *,
    operation: str,
    source_tag: Any,
    target_tag: Any,
    preview_id: str,
    paths: Iterable[str] | None = None,
    document_service: DocumentService | None = None,
    operation_id: str | None = None,
) -> dict[str, Any]:
    """Apply a batch only when the current files still match its preview."""
    batch_operation_id = operation_id or f"tag-batch:{preview_id}"
    batch_args_hash = None
    if document_service is not None:
        batch_args_hash = document_service._operation_args_fingerprint(
            {
                "kind": "tag_batch",
                "operation": operation,
                "source_tag": normalize_tag(source_tag),
                "target_tag": normalize_tag(target_tag),
                "preview_id": preview_id,
            }
        )
        replay = document_service.replay_operation(
            batch_operation_id,
            kind="tag_batch",
            path="@tag-batch",
            args_hash=batch_args_hash,
        )
        if replay is not None:
            recorded = replay.get("tag_batch_result")
            if isinstance(recorded, dict):
                return {**recorded, "replayed": True}
            raise StoryStateError("tag batch replay result is unavailable")

    preview = preview_tag_batch(
        notes_root,
        operation=operation,
        source_tag=source_tag,
        target_tag=target_tag,
        paths=paths,
    )
    if not preview_id or preview_id != preview["preview_id"]:
        raise StoryStateError("tag preview is stale")
    if preview["changes"] and document_service is None:
        raise StoryStateError("DocumentService is required to apply a tag batch")

    root = Path(notes_root).expanduser().resolve()
    if document_service is not None:
        begun = document_service.begin_journaled_operation(
            batch_operation_id,
            document_id=None,
            path="@tag-batch",
            kind="tag_batch",
            args_hash=batch_args_hash or "",
            intent={"preview": preview},
        )
        if begun["replayed"]:
            recorded = document_service.documents.operation_result(batch_operation_id) or {}
            result = recorded.get("tag_batch_result")
            if isinstance(result, dict):
                return {**result, "replayed": True}
            raise StoryStateError("tag batch replay result is unavailable")

    try:
        for change in preview["changes"]:
            before_tags = set(change["before_tags"])
            after_tags = set(change["after_tags"])
            result = update_note_tags(
                root,
                change["path"],
                add=sorted(after_tags - before_tags),
                remove=sorted(before_tags - after_tags),
                expected_fingerprint=change["before_fingerprint"],
                document_service=document_service,
                operation_id=(
                    f"{batch_operation_id}:{hashlib.sha256(change['path'].encode('utf-8')).hexdigest()}"
                ),
                operation_args_hash=(
                    document_service._operation_args_fingerprint(
                        {
                            "kind": "tag_batch_child",
                            "batch_args_hash": batch_args_hash,
                            "path": change["path"],
                        }
                    )
                    if document_service is not None
                    else None
                ),
            )
            if result["content_fingerprint"] != change["after_fingerprint"]:
                raise StoryStateError("tag update fingerprint mismatch")
    except Exception:
        if document_service is not None:
            document_service.finish_journaled_operation(
                batch_operation_id,
                "outcome_unknown",
                result={"intent": {"preview": preview}},
                error_code="tag_batch_interrupted",
            )
        raise

    result = {
        "preview_id": preview["preview_id"],
        "operation": preview["operation"],
        "from_tag": preview["from_tag"],
        "to_tag": preview["to_tag"],
        "changed_count": preview["changed_count"],
        "paths": preview["paths"],
        "replayed": False,
    }
    if document_service is not None:
        document_service.finish_journaled_operation(
            batch_operation_id,
            "applied",
            result={"intent": {"preview": preview}, "tag_batch_result": result},
        )
    return result


def _note_node_id(view: str, path: str) -> str:
    return path if view == "documents" else f"note:{path}"


def _add_node(nodes: dict[str, dict[str, Any]], node: Mapping[str, Any]) -> None:
    node_id = str(node["id"])
    if node_id not in nodes:
        nodes[node_id] = dict(node)


def _add_edge(
    edges: list[dict[str, Any]],
    seen: set[tuple[str, str, str]],
    *,
    source: str,
    target: str,
    edge_type: str,
    **extra: Any,
) -> None:
    key = (source, target, edge_type)
    if key in seen:
        return
    seen.add(key)
    edge = {"id": f"{edge_type}:{source}:{target}", "source": source, "target": target, "type": edge_type}
    edge.update(extra)
    edges.append(edge)


def _derive_backlink_edges(
    edges: Iterable[Mapping[str, Any]],
    node_ids: set[str],
) -> list[dict[str, Any]]:
    """Expose incoming document references as a graph dimension.

    The canonical graph keeps one directed link edge. Backlinks are a
    reversible projection of those edges, so this DTO never creates a second
    persisted fact or changes the graph's canonical edge list.
    """
    derived: list[dict[str, Any]] = []
    for edge in edges:
        reference_type = str(edge.get("type", ""))
        if reference_type not in {"wikilink", "markdown_link"}:
            continue
        source = str(edge.get("source", ""))
        target = str(edge.get("target", ""))
        if source not in node_ids or target not in node_ids:
            continue
        derived.append(
            {
                "id": f"backlink:{source}:{target}",
                "source": source,
                "target": target,
                "type": "backlink",
                "metadata": {
                    "direction": "incoming",
                    "reference_type": reference_type,
                    "canonical_edge_id": edge.get("id", ""),
                },
            }
        )
    return sorted(derived, key=lambda item: (item["source"], item["target"]))


def _evidence_source_path(evidence: Mapping[str, Any]) -> str:
    source = str(evidence.get("source", "")).strip().replace("\\", "/")
    return source


def _build_graph_base(
    notes_root: str | Path,
    store: StoryStateStore,
    *,
    view: str,
    query: str = "",
    limit: int = 500,
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    if view not in GRAPH_VIEWS:
        raise StoryStateError("unsupported graph view")
    root = Path(notes_root).expanduser().resolve()
    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []
    seen_edges: set[tuple[str, str, str]] = set()
    note_paths: set[str] = set()

    include_documents = view in {"documents", "unified", "rag"}
    include_story = view in {"story", "unified", "rag"}
    if include_documents:
        notes, folders = scan_notes_fast_walk(str(root), include_media=True)
        note_paths = {note["path"] for note in notes if note.get("type") == "note"}
        for note in notes:
            if note.get("type") != "note":
                continue
            path = str(note["path"])
            _add_node(
                nodes,
                {
                    "id": _note_node_id(view, path),
                    "type": "note",
                    "label": note.get("name") or Path(path).stem,
                    "project_id": store.project_id,
                    "path": path,
                    "source_ref": f"note:{path}",
                    "tags": list(note.get("tags") or []),
                    "metadata": {"folder": note.get("folder", ""), "modified": note.get("modified", "")},
                },
            )
        if view == "unified":
            for folder in folders:
                _add_node(
                    nodes,
                    {
                        "id": f"folder:{folder}",
                        "type": "folder",
                        "label": folder,
                        "project_id": store.project_id,
                        "source_ref": f"folder:{folder}",
                    },
                )
            for path in sorted(note_paths):
                folder = str(Path(path).parent).replace("\\", "/")
                if folder != "." and f"folder:{folder}" in nodes:
                    _add_edge(
                        edges,
                        seen_edges,
                        source=_note_node_id(view, path),
                        target=f"folder:{folder}",
                        edge_type="folder_document",
                    )

        _note_paths, link_edges = note_index.get_graph_data(str(root))
        for source, target, link_type in link_edges:
            if source not in note_paths or target not in note_paths:
                continue
            _add_edge(
                edges,
                seen_edges,
                source=_note_node_id(view, source),
                target=_note_node_id(view, target),
                edge_type=link_type,
            )

        if view == "unified":
            tag_counts = note_index.get_all_tags(str(root))
            for tag in sorted(tag_counts):
                tag_id = f"tag:{normalize_tag(tag)}"
                _add_node(
                    nodes,
                    {
                        "id": tag_id,
                        "type": "tag",
                        "label": tag,
                        "project_id": store.project_id,
                        "source_ref": tag_id,
                        "count": tag_counts[tag],
                    },
                )
                for path in sorted(note_index.get_paths_for_tag(tag, str(root))):
                    if path in note_paths:
                        _add_edge(
                            edges,
                            seen_edges,
                            source=_note_node_id(view, path),
                            target=tag_id,
                            edge_type="tag_document",
                        )

    if include_story:
        chapters = store.list_chapters()
        entities = store.list_entities(status=None)
        facts = store.list_facts()
        relationships = store.list_relationships()
        threads = store.list_threads()
        entity_ids = {entity["id"] for entity in entities}

        for entity in entities:
            _add_node(
                nodes,
                {
                    "id": f"entity:{entity['id']}",
                    "type": "entity",
                    "kind": entity["kind"],
                    "label": entity["name"],
                    "status": entity["status"],
                    "project_id": store.project_id,
                    "source_ref": f"entity:{entity['id']}",
                    "metadata": {"summary": entity.get("summary", ""), "aliases": entity.get("aliases", [])},
                },
            )
        for chapter in chapters:
            _add_node(
                nodes,
                {
                    "id": f"chapter:{chapter['id']}",
                    "type": "chapter",
                    "label": chapter["title"],
                    "status": chapter["status"],
                    "project_id": store.project_id,
                    "source_ref": f"chapter:{chapter['id']}",
                    "note_path": chapter.get("note_path", ""),
                    "metadata": {"contract": chapter.get("contract", {}), "pov_entity_id": chapter.get("pov_entity_id")},
                },
            )
            chapter_id = f"chapter:{chapter['id']}"
            participant_ids = list(chapter.get("participant_entity_ids") or [])
            if chapter.get("pov_entity_id"):
                participant_ids.insert(0, chapter["pov_entity_id"])
            for entity_id in dict.fromkeys(participant_ids):
                if entity_id in entity_ids:
                    _add_edge(
                        edges,
                        seen_edges,
                        source=chapter_id,
                        target=f"entity:{entity_id}",
                        edge_type="chapter_entity",
                    )
            note_path = str(chapter.get("note_path") or "").replace("\\", "/")
            if view == "unified" and note_path in note_paths:
                _add_edge(
                    edges,
                    seen_edges,
                    source=chapter_id,
                    target=_note_node_id(view, note_path),
                    edge_type="chapter_document",
                )
        for fact in facts:
            fact_id = f"fact:{fact['id']}"
            _add_node(
                nodes,
                {
                    "id": fact_id,
                    "type": "fact",
                    "label": fact["predicate"],
                    "status": fact["status"],
                    "project_id": store.project_id,
                    "source_ref": fact_id,
                    "metadata": {"notes": fact.get("notes", ""), "object_value": fact.get("object_value") or ""},
                },
            )
            subject = fact.get("subject_entity_id")
            object_entity = fact.get("object_entity_id")
            if subject in entity_ids:
                _add_edge(edges, seen_edges, source=fact_id, target=f"entity:{subject}", edge_type="fact_entity")
            if object_entity in entity_ids:
                _add_edge(edges, seen_edges, source=fact_id, target=f"entity:{object_entity}", edge_type="fact_entity")
            if subject in entity_ids and object_entity in entity_ids:
                _add_edge(
                    edges,
                    seen_edges,
                    source=f"entity:{subject}",
                    target=f"entity:{object_entity}",
                    edge_type="fact",
                    label=fact["predicate"],
                    status=fact["status"],
                )
            if view == "unified":
                _add_evidence_edges(edges, seen_edges, fact_id, fact.get("evidence", []), note_paths, view, nodes, store)

        for relationship in relationships:
            relationship_id = f"relationship:{relationship['id']}"
            _add_node(
                nodes,
                {
                    "id": relationship_id,
                    "type": "relationship",
                    "label": relationship["relation_type"],
                    "status": relationship["status"],
                    "project_id": store.project_id,
                    "source_ref": relationship_id,
                    "metadata": {"confidence": relationship.get("confidence", ""), "visibility": relationship.get("visibility", "")},
                },
            )
            source_entity = relationship.get("source_entity_id")
            target_entity = relationship.get("target_entity_id")
            if source_entity in entity_ids and target_entity in entity_ids:
                _add_edge(
                    edges,
                    seen_edges,
                    source=f"entity:{source_entity}",
                    target=f"entity:{target_entity}",
                    edge_type=relationship["relation_type"],
                    status=relationship["status"],
                    relationship_id=relationship["id"],
                )
                _add_edge(edges, seen_edges, source=relationship_id, target=f"entity:{source_entity}", edge_type="relationship_entity")
                _add_edge(edges, seen_edges, source=relationship_id, target=f"entity:{target_entity}", edge_type="relationship_entity")
            if view == "unified":
                _add_evidence_edges(
                    edges,
                    seen_edges,
                    relationship_id,
                    relationship.get("evidence", []),
                    note_paths,
                    view,
                    nodes,
                    store,
                )

        for thread in threads:
            thread_id = f"thread:{thread['id']}"
            _add_node(
                nodes,
                {
                    "id": thread_id,
                    "type": "thread",
                    "label": thread["title"],
                    "status": thread["status"],
                    "project_id": store.project_id,
                    "source_ref": thread_id,
                    "metadata": {"summary": thread.get("summary", "")},
                },
            )
            for entity_id in thread.get("entity_ids", []):
                if entity_id in entity_ids:
                    _add_edge(edges, seen_edges, source=thread_id, target=f"entity:{entity_id}", edge_type="thread_entity")
            for chapter_id in thread.get("chapter_ids", []):
                if f"chapter:{chapter_id}" in nodes:
                    _add_edge(edges, seen_edges, source=thread_id, target=f"chapter:{chapter_id}", edge_type="thread_chapter")

    if view == "rag":
        if query.strip():
            retrieval = retrieve_story_context(root, store, query, limit=min(limit, 100), include_story_data=True)
            for result in retrieval.get("results", []):
                source_id = str(result.get("id") or "")
                if not source_id:
                    continue
                hit_id = f"retrieval:{source_id}"
                _add_node(
                    nodes,
                    {
                        "id": hit_id,
                        "type": "retrieval_hit",
                        "label": result.get("title") or result.get("path") or source_id,
                        "project_id": store.project_id,
                        "source_ref": source_id,
                        "score": result.get("score", 0),
                        "snippet": result.get("snippet", ""),
                        "metadata": {"query": query, "matched_terms": result.get("matched_terms", [])},
                    },
                )
                if source_id in nodes:
                    _add_edge(edges, seen_edges, source=hit_id, target=source_id, edge_type="retrieval_hit")
            for result in retrieval.get("story_results", []):
                source_id = f"{result.get('type', 'story')}:{result.get('id', '')}"
                if source_id.endswith(":"):
                    continue
                hit_id = f"retrieval:{source_id}"
                _add_node(
                    nodes,
                    {
                        "id": hit_id,
                        "type": "retrieval_hit",
                        "label": result.get("label") or source_id,
                        "project_id": store.project_id,
                        "source_ref": source_id,
                        "score": result.get("score", 0),
                        "snippet": result.get("summary", ""),
                        "metadata": {"query": query},
                    },
                )
                if source_id in nodes:
                    _add_edge(edges, seen_edges, source=hit_id, target=source_id, edge_type="retrieval_hit")

    return nodes, edges, {"note_paths": note_paths, "query": query}


def _add_evidence_edges(
    edges: list[dict[str, Any]],
    seen_edges: set[tuple[str, str, str]],
    source_id: str,
    evidence: Iterable[Mapping[str, Any]],
    note_paths: set[str],
    view: str,
    nodes: dict[str, dict[str, Any]],
    store: StoryStateStore,
) -> None:
    for item in evidence:
        path = _evidence_source_path(item)
        if not path or path not in note_paths or view != "unified":
            continue
        target_id = _note_node_id(view, path)
        _add_edge(
            edges,
            seen_edges,
            source=source_id,
            target=target_id,
            edge_type="evidence_document",
            locator=item.get("locator", ""),
            quote=item.get("quote", ""),
            revision_id=item.get("revision_id", ""),
        )


def build_unified_graph(
    notes_root: str | Path,
    store: StoryStateStore,
    *,
    view: str = "documents",
    node_types: Iterable[str] | None = None,
    edge_types: Iterable[str] | None = None,
    tag: str | None = None,
    root: str | None = None,
    depth: int = 1,
    query: str = "",
    limit: int = 500,
) -> dict[str, Any]:
    """Return a filtered, project-scoped graph DTO."""

    if not isinstance(limit, int) or not 1 <= limit <= 1000:
        raise StoryStateError("limit must be between 1 and 1000")
    if not isinstance(depth, int) or not 0 <= depth <= 8:
        raise StoryStateError("depth must be between 0 and 8")
    requested_nodes = {str(item).strip() for item in (node_types or ()) if str(item).strip()}
    requested_edges = {str(item).strip() for item in (edge_types or ()) if str(item).strip()}
    invalid_nodes = requested_nodes - GRAPH_NODE_TYPES
    if invalid_nodes:
        raise StoryStateError(f"unsupported graph node type: {sorted(invalid_nodes)[0]}")

    nodes, edges, meta = _build_graph_base(notes_root, store, view=view, query=query, limit=limit)
    if tag:
        normalized_tag = normalize_tag(tag)
        if view == "documents":
            matching_paths = note_index.get_paths_for_tag(normalized_tag, str(notes_root))
            nodes = {node_id: node for node_id, node in nodes.items() if node.get("path") in matching_paths}
        else:
            matching_paths = note_index.get_paths_for_tag(normalized_tag, str(notes_root))
            allowed = {
                node_id
                for node_id, node in nodes.items()
                if node.get("path") in matching_paths
                or (node.get("type") == "tag" and normalize_tag(node.get("label")) == normalized_tag)
            }
            # Keep the immediate story/document neighborhood so a tag can
            # reveal its chapter and linked canon without drawing everything.
            for edge in edges:
                if edge["source"] in allowed or edge["target"] in allowed:
                    allowed.add(edge["source"])
                    allowed.add(edge["target"])
            nodes = {node_id: node for node_id, node in nodes.items() if node_id in allowed}

    if query.strip() and view != "rag":
        needle = query.casefold()
        matching = {
            node_id
            for node_id, node in nodes.items()
            if needle in " ".join(
                str(node.get(key, ""))
                for key in ("label", "path", "source_ref", "snippet")
            ).casefold()
            or needle in json.dumps(node.get("metadata", {}), ensure_ascii=False).casefold()
        }
        nodes = {node_id: node for node_id, node in nodes.items() if node_id in matching}

    if requested_nodes:
        nodes = {node_id: node for node_id, node in nodes.items() if node.get("type") in requested_nodes}

    edges = [edge for edge in edges if edge["source"] in nodes and edge["target"] in nodes]
    if requested_edges:
        edges = [edge for edge in edges if edge.get("type") in requested_edges]

    if root:
        root_id = root
        if view != "documents" and root in meta.get("note_paths", set()):
            root_id = f"note:{root}"
        if root_id not in nodes:
            raise StoryStateError("graph root not found")
        adjacency: dict[str, set[str]] = {}
        for edge in edges:
            adjacency.setdefault(edge["source"], set()).add(edge["target"])
            adjacency.setdefault(edge["target"], set()).add(edge["source"])
        visible = {root_id}
        frontier = {root_id}
        for _ in range(depth):
            next_frontier = {neighbor for item in frontier for neighbor in adjacency.get(item, set())} - visible
            visible.update(next_frontier)
            frontier = next_frontier
        nodes = {node_id: node for node_id, node in nodes.items() if node_id in visible}
        edges = [edge for edge in edges if edge["source"] in nodes and edge["target"] in nodes]

    sorted_nodes = sorted(nodes.values(), key=lambda item: (str(item.get("type", "")), str(item.get("label", "")).casefold(), str(item["id"])))
    if len(sorted_nodes) > limit:
        sorted_nodes = sorted_nodes[:limit]
    node_ids = {node["id"] for node in sorted_nodes}
    sorted_edges = sorted(
        (edge for edge in edges if edge["source"] in node_ids and edge["target"] in node_ids),
        key=lambda item: (str(item.get("type", "")), item["source"], item["target"]),
    )
    backlink_edges = _derive_backlink_edges(sorted_edges, node_ids)
    return {
        "project_id": store.project_id,
        "view": view,
        "nodes": sorted_nodes,
        "edges": sorted_edges,
        "dimensions": {
            "backlinks": {
                "edges": backlink_edges,
                "count": len(backlink_edges),
            }
        },
        "filters": {
            "node_types": sorted(requested_nodes),
            "edge_types": sorted(requested_edges),
            "tag": normalize_tag(tag) if tag else "",
            "root": root or "",
            "depth": depth,
            "query": query,
            "limit": limit,
        },
    }


def get_note_backlink_view(notes_root: str | Path, note_path: str, project_id: str) -> dict[str, Any]:
    """Return a stable backlink response without requiring note content."""

    return {
        "project_id": project_id,
        "path": note_path,
        "backlinks": get_backlinks(str(notes_root), note_path),
    }
