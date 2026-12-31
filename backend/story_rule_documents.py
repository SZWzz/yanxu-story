"""Story rule documents: parse, render, and rewrite the rule blocks inside vault notes."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from threading import RLock
from typing import Any, Callable, Iterable, Mapping, Sequence
from uuid import uuid4

from .document_service import DocumentService
from .story_documents import content_fingerprint
from .story_world_rule_markdown import (
    is_owner_world_field,
    is_world_rule_profile_field,
    parse_owner_world_field,
    parse_world_rule_profile,
)
from .story_profile_markdown import has_character_profile_fields, parse_character_profile
from .story_world_profile_markdown import has_world_profile_fields, parse_world_profile
from .story_organization_profile_markdown import (
    has_organization_profile_fields,
    parse_organization_profile,
)
from .story_faction_profile_markdown import has_faction_profile_fields, parse_faction_profile
from .story_place_profile_markdown import is_place_profile_field, parse_place_profile
from .story_term_profile_markdown import is_term_profile_field, parse_term_profile
from .story_object_profile_markdown import is_object_profile_field, parse_object_profile
from .story_state import (
    ENTITY_KINDS,
    ENTITY_STATUSES,
    FACT_STATUSES,
    RELATION_STATUSES,
    THREAD_STATUSES,
    StoryRevisionError,
    StoryStateError,
    StoryStateStore,
    canonical_relation_type,
)
from .utils import validate_path_security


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
    "world_profiles": {
        "path": "世界资料.md",
        "title": "世界资料",
        "tags": ["世界资料"],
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
    "world": "world_profiles",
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
    "world_profiles": {"世界", "世界设定", "worlds", "world profiles"},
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
    if key == "世界资料":
        return common + (
            "## 世界\n\n"
            "<!-- 示例格式（不会被读取）：### 示例世界；- 类型：世界；- 简介：仙门与王朝并立。 -->\n"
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

    return _strip_markdown_comments(content, keep_line_breaks=False)


def _strip_markdown_comments(content: str, *, keep_line_breaks: bool) -> str:
    """`keep_line_breaks=True` 时只去掉注释**文本**、保留它占用的换行。

    行数保持不变 ⇒ 剥离后的行下标就等于原正文行号 —— 补 marker 的计划要按原正文行插入，
    所以位置计算需要这一份；剥离注释的既有语义（连换行一起删）保持给其它调用方用。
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
    if keep_line_breaks:
        # 只去文本、保留注释占用的换行：行数不变 ⇒ 下标就是原正文行号。
        stripped = re.sub(
            r"<!--.*?-->",
            lambda match: "\n" * match.group(0).count("\n"),
            protected,
            flags=re.DOTALL,
        )
    else:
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


def _raw_line_numbers(content: str) -> list[int]:
    """剥离注释后的第 i 行 ↔ **原正文**行号；对不上就返回空表（调用方退回剥离行号）。

    剥离注释会**连它占用的换行一起删**，所以剥离行下标不能直接当行号：补 marker 的计划要按原
    正文行插入，错位就会插错地方。这里拿"保留换行"的那一份做基准：它与原正文行数一致，且剥离后
    的每一行都能在其中按顺序找到。纯顺序对齐，不做子串/标题猜测；对不上就回空表，宁可保守。
    """

    aligned = _strip_markdown_comments(content, keep_line_breaks=True).splitlines()
    stripped = _without_markdown_comments(content).splitlines()
    numbers: list[int] = []
    cursor = 0
    for line in stripped:
        while cursor < len(aligned) and aligned[cursor] != line:
            cursor += 1
        if cursor >= len(aligned):
            return []
        numbers.append(cursor)
        cursor += 1
    return numbers


def _section_lines_with_offset(
    content: str,
    names: set[str],
    *,
    retain_unknown_level_two: bool = False,
) -> tuple[str, list[str], list[int]]:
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
    offsets: list[int] = []
    active = False
    raw_numbers = _raw_line_numbers(content)
    for stripped_index, raw_line in enumerate(_without_markdown_comments(content).splitlines()):
        # 行号必须指向**原正文**：剥离注释会丢行，所以这里换回原始下标。
        line_index = raw_numbers[stripped_index] if stripped_index < len(raw_numbers) else stripped_index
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
                        offsets.append(line_index)
                        collected.append(line)
                        continue
                    break
                active = normalized_title in wanted
                active_title = title if active else ""
                continue
        if active:
            offsets.append(line_index)
            collected.append(line)
    return active_title, collected, offsets


def _section_lines(
    content: str,
    names: set[str],
    *,
    retain_unknown_level_two: bool = False,
) -> tuple[str, list[str]]:
    """兼容包装：行偏移由 `_section_lines_with_offset` 提供（补 marker 的计划要用它）。"""

    title, lines, _offsets = _section_lines_with_offset(
        content, names, retain_unknown_level_two=retain_unknown_level_two
    )
    return title, lines


def _field_map(lines: Iterable[str]) -> dict[str, str]:
    fields: dict[str, str] = {}
    for raw_line in lines:
        match = RULE_FIELD_RE.match(_strip_markdown_comment(raw_line))
        if match:
            fields[_normalized_rule_key(match.group("key"))] = match.group("value").strip()
    return fields


def _named_rule_blocks(content: str, names: set[str]) -> tuple[str, list[dict[str, Any]]]:
    section_title, lines, line_offsets = _section_lines_with_offset(
        content, names, retain_unknown_level_two=True
    )
    blocks: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    pending_marker: dict[str, str] | None = None
    pending_marker_line: int | None = None
    for raw_index, raw_line in enumerate(lines):
        line_index = line_offsets[raw_index] if raw_index < len(line_offsets) else raw_index
        line = _strip_markdown_comment(raw_line)
        marker = _story_marker(line)
        if marker:
            # Markers are emitted immediately before a heading.  Keeping the
            # pending value separate also handles a blank line between them.
            pending_marker = marker
            pending_marker_line = line_index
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
                "start_line": line_index,
            }
            if pending_marker:
                current["marker"] = pending_marker
                current["marker_line"] = pending_marker_line
                pending_marker = None
                pending_marker_line = None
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


def _parse_world_rules(content: str) -> list[dict[str, Any]]:
    _section, lines, line_offsets = _section_lines_with_offset(
        content, {"规则", "世界规则", "约束", "rules", "world rules"}
    )
    rules: list[dict[str, Any]] = []
    pending_marker: dict[str, str] | None = None
    pending_marker_line: int | None = None
    for raw_index, raw_line in enumerate(lines):
        line_index = line_offsets[raw_index] if raw_index < len(line_offsets) else raw_index
        marker = _story_marker(raw_line)
        if marker:
            pending_marker = marker
            pending_marker_line = line_index
            continue
        indent = len(raw_line) - len(raw_line.lstrip())
        line = raw_line.strip()
        if not line.startswith(("-", "*")):
            continue
        text = line[1:].strip()
        if not text:
            continue
        if ":" in text or "：" in text:
            key, value = re.split(r"[:：]", text, maxsplit=1)
            rule = {"name": key.strip(), "value": value.strip(), "text": text,
                    "source_line": line_index}
        else:
            rule = {"name": "规则", "value": text, "text": text,
                    "source_line": line_index}
        if is_owner_world_field(rule.get("name")):
            if not rules:
                raise StoryStateError("所属世界字段必须跟在一条世界规则后")
            rules[-1]["owner_world_name"] = parse_owner_world_field(rule.get("value")) or ""
            continue
        if is_world_rule_profile_field(rule.get("name")):
            if not rules:
                raise StoryStateError("规则设定字段必须跟在一条世界规则后")
            rules[-1]["profile_fields_present"] = True
            profile = parse_world_rule_profile({rule["name"]: rule["value"]})
            if profile:
                rules[-1].setdefault("profile", {}).update(profile)
            continue
        if is_place_profile_field(rule.get("name")):
            if not rules or _world_rule_entity(rules[-1]).get("kind") not in {"place", "location"}:
                raise StoryStateError("地点档案字段必须跟在地点资料后")
            rules[-1]["place_profile_fields_present"] = True
            profile = parse_place_profile({rule["name"]: rule["value"]})
            if profile:
                rules[-1].setdefault("place_profile", {}).update(profile)
            continue
        if is_term_profile_field(rule.get("name")):
            if not rules or _world_rule_entity(rules[-1]).get("kind") != "term":
                raise StoryStateError("术语档案字段必须跟在术语资料后")
            rules[-1]["term_profile_fields_present"] = True
            profile = parse_term_profile({rule["name"]: rule["value"]})
            if profile:
                rules[-1].setdefault("term_profile", {}).update(profile)
            continue
        if is_object_profile_field(rule.get("name")):
            if not rules or _world_rule_entity(rules[-1]).get("kind") not in {"object", "item"}:
                raise StoryStateError("物件档案字段必须跟在物件资料后")
            rules[-1]["object_profile_fields_present"] = True
            profile = parse_object_profile({rule["name"]: rule["value"]})
            if profile:
                rules[-1].setdefault("object_profile", {}).update(profile)
            continue
        if indent:
            # Nested child bullets belong to their parent entry. Unknown child
            # labels are retained in Markdown but are not imported as rules.
            continue
        if pending_marker:
            rule["marker"] = pending_marker
            rule["marker_line"] = pending_marker_line
            pending_marker = None
            pending_marker_line = None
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
            if _world_rule_entity(rule).get("kind") in {"place", "location"}:
                rules[-1]["place_profile"] = parse_place_profile(
                    rule.get("place_profile") or {}
                )
                rules[-1]["place_profile_fields_present"] = bool(
                    rule.get("place_profile_fields_present")
                )
            if _world_rule_entity(rule).get("kind") == "term":
                rules[-1]["term_profile"] = parse_term_profile(
                    rule.get("term_profile") or {}
                )
                rules[-1]["term_profile_fields_present"] = bool(
                    rule.get("term_profile_fields_present")
                )
            if _world_rule_entity(rule).get("kind") in {"object", "item"}:
                rules[-1]["object_profile"] = parse_object_profile(
                    rule.get("object_profile") or {}
                )
                rules[-1]["object_profile_fields_present"] = bool(
                    rule.get("object_profile_fields_present")
                )
        return {"rules": rules, "entries": rules, "entry_count": len(rules)}

    if module in {"entities", "world_profiles"}:
        section_names = (
            {"人物", "角色", "人物设定", "entities", "characters"}
            if module == "entities"
            else {"世界", "世界设定", "worlds", "world profiles"}
        )
        default_kind = "character" if module == "entities" else "world"
        _section, blocks = _named_rule_blocks(content, section_names)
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
                "source_line": block.get("start_line"),
                "marker_line": block.get("marker_line"),
                "heading_level": block.get("heading_level"),
                "name": name,
                "kind": _first_field(fields, "类型", "kind") or default_kind,
                "aliases": _split_rule_values(_first_field(fields, "别名", "aliases")),
                "summary": _first_field(fields, "简介", "摘要", "描述", "summary", "description"),
                "status": _first_field(fields, "状态", "status") or "active",
            })
            if module == "entities":
                entries[-1]["profile"] = parse_character_profile(fields)
                entries[-1]["profile_fields_present"] = has_character_profile_fields(fields)
                if str(entries[-1]["kind"] or "").strip().casefold() in {"organization", "组织"}:
                    entries[-1]["organization_profile"] = parse_organization_profile(fields)
                    entries[-1]["organization_profile_fields_present"] = has_organization_profile_fields(fields)
                if str(entries[-1]["kind"] or "").strip().casefold() in {"faction", "势力"}:
                    entries[-1]["faction_profile"] = parse_faction_profile(fields)
                    entries[-1]["faction_profile_fields_present"] = has_faction_profile_fields(fields)
            else:
                entries[-1]["world_profile"] = parse_world_profile(fields)
                entries[-1]["world_profile_fields_present"] = has_world_profile_fields(fields)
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
            "source_line": block.get("start_line"),
            "marker_line": block.get("marker_line"),
            "heading_level": block.get("heading_level"),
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
    _compact_section, compact_lines, compact_offsets = _section_lines_with_offset(
        content, {"关系", "关系设定", "relations", "relationships"}
    )
    for raw_index, raw_line in enumerate(compact_lines):
        compact_line_index = (
            compact_offsets[raw_index] if raw_index < len(compact_offsets) else raw_index
        )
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
                "source_line": compact_line_index,
                "marker_line": None,
                "heading_level": None,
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
            "source_line": block.get("start_line"),
            "marker_line": block.get("marker_line"),
            "heading_level": block.get("heading_level"),
            "title": title,
            "summary": _first_field(fields, "摘要", "简介", "描述", "summary", "description"),
            "status": _first_field(fields, "状态", "status") or "open",
            "entity_names": _split_rule_values(_first_field(fields, "人物", "角色", "entities", "characters")),
            "chapter_names": _split_rule_values(_first_field(fields, "章节", "chapters")),
        })
    return entries


def parse_story_rule_content(
    content: str, project_id: str, module: str, path: str
) -> dict[str, Any]:
    """无文件 I/O 的正文解析入口：读文件那条路与它共用同一份实现。

    每条条目都带 `source_line`（0 基原正文行）和 `marker_line`（该条目所属 marker 行，没有则
    `None`）：补 marker 的计划要靠它们算出"插在哪一行"，并在返回计划前用**同一个**解析器重解析自检。
    """

    if module == "threads":
        entries = _parse_story_threads(content, project_id, path)
        return {"entries": entries, "entry_count": len(entries)}
    return _parse_rule_document_content(content, project_id, module, path)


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


def story_rule_module_for_entity_kind(entity_kind: str) -> str | None:
    """Return the canonical Markdown module that owns an entity kind."""

    return _ENTITY_RULE_MODULES.get(str(entity_kind or "").strip().lower())


def agent_visible_story_rule_content(note_path: str, content: str) -> str:
    """Hide HTML-commented scaffolding from Agent reads of canonical rule docs.

    Keep line breaks stable for file-tool line ranges and preserve standalone
    StoryIDE identity markers, matching the parser's interpretation of these
    documents. Ordinary project notes remain byte-for-byte visible.
    """

    if story_rule_module_for_path(note_path) is None:
        return content
    return _strip_markdown_comments(content, keep_line_breaks=True)


def extract_story_rule_entry_markdown(
    notes_root: str | Path,
    project_id: str,
    module: str,
    source_entry_key: str,
) -> dict[str, str] | None:
    """Read one exact, current Markdown entry without broadening to its document.

    The source key is the parser's persisted identity, not a fuzzy name search.
    A missing or ambiguous key fails closed. Character/world profile entries
    are heading-delimited; world rules, places, and other records in 世界.md
    are delimited by the next parsed top-level rule (including attached profile
    fields).
    """

    key = str(source_entry_key or "").strip()
    if module not in {"entities", "world_profiles", "world"} or not key:
        return None
    definition = STORY_ENTRY_DEFINITIONS.get(module)
    if definition is None:
        return None
    root = Path(notes_root).expanduser().resolve()
    path = str(definition["path"])
    target = (root / path).resolve()
    if not validate_path_security(str(root), target) or not target.is_file():
        return None
    try:
        content = target.read_text(encoding="utf-8")
        parsed = parse_story_rule_content(content, project_id, module, path)
    except (OSError, UnicodeError, StoryStateError, ValueError):
        return None

    entries = parsed.get("entries") or []
    matches = [
        entry for entry in entries
        if str(entry.get("source_entry_key") or "").strip() == key
    ]
    if len(matches) != 1:
        return None
    entry = matches[0]
    source_line = entry.get("source_line")
    marker_line = entry.get("marker_line")
    if not isinstance(source_line, int) or isinstance(source_line, bool):
        return None

    visible = agent_visible_story_rule_content(path, content)
    lines = visible.splitlines()
    if not 0 <= source_line < len(lines):
        return None
    start_line = marker_line if isinstance(marker_line, int) and 0 <= marker_line <= source_line else source_line
    end_line = len(lines)

    if module == "world":
        starts: list[int] = []
        for candidate in entries:
            candidate_source_line = candidate.get("source_line")
            if not isinstance(candidate_source_line, int) or isinstance(candidate_source_line, bool):
                continue
            candidate_marker_line = candidate.get("marker_line")
            candidate_start = (
                candidate_marker_line
                if isinstance(candidate_marker_line, int) and 0 <= candidate_marker_line <= candidate_source_line
                else candidate_source_line
            )
            starts.append(candidate_start)
        later_starts = [line for line in starts if line > start_line]
        if later_starts:
            end_line = min(later_starts)
        # A sibling level-two section ends the world-rule list even when the
        # last rule has no following entry.
        for index in range(source_line + 1, end_line):
            heading = HEADING_RE.match(lines[index])
            if heading and len(heading.group("marks")) <= 2:
                end_line = index
                break
        world_entity = _world_rule_entity(entry)
        name = str(world_entity.get("name") or "").strip()
        kind = str(world_entity.get("kind") or "").strip()
    else:
        heading_level = entry.get("heading_level")
        if not isinstance(heading_level, int) or isinstance(heading_level, bool) or not 1 <= heading_level <= 6:
            return None
        for index in range(source_line + 1, len(lines)):
            heading = HEADING_RE.match(lines[index])
            if heading and len(heading.group("marks")) <= heading_level:
                end_line = index
                break
        name = str(entry.get("name") or "").strip()
        kind = str(entry.get("kind") or "").strip()

    text = "\n".join(lines[start_line:end_line]).strip()
    if not text:
        return None
    return {
        "path": path,
        "locator": f"{name} · L{source_line + 1}",
        "revision_id": hashlib.sha256(content.encode("utf-8")).hexdigest(),
        "text": text,
        "name": name,
        "kind": kind,
    }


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
        section_names = _STORY_RULE_SECTIONS[key]
        if key == "relations" and section_title == "事实":
            # The parser classifies each block by its section, even when a marker is present.
            section_names = _story_rule_section_names(key) - section_names
        wanted = {_normalized_rule_key(name) for name in section_names}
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
