"""手写条目的 marker 补写计划（修订 Plan B §1.1 / §3 Task 2）。

同步只**算**计划、调用方落盘：这里的函数是纯的 —— 拿"条目 → 记录 ID"的绑定，算出
"哪一行前面该插什么 marker"（或"哪一行的借来 marker 该换成自己的"），并在返回前自检：
把计划应用到一个字符串上、用同一个解析器重新解析，条目数与每条绑定的身份必须对得上；
对不上就返回 `problems`，调用方据此拒绝落盘（宁可不补，也不许把 marker 插错地方）。

**先行件状态**：本模块的真解析器往返测试要等 Plan B Task 1 落地
（`backend/story_rule_documents.py` 提供 `parse_story_rule_content` 与条目的 `source_line`）。
在那之前，`reparse` 由调用方注入（单测用桩）；默认入口拿不到真解析器时返回明确的
`self_check_unavailable`，**不静默跳过自检**。

marker 字面格式只在这里声明一次（`marker_line_text`）；既有 GUI writer 改调它属 Task 1/3 的接线。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Mapping, Sequence

# 模块 → 它包含的集合；模块名用复数入口名，集合名与文档解析结果里的键一致。
COLLECTIONS_BY_MODULE: dict[str, tuple[str, ...]] = {
    "world": ("world",),
    "entities": ("entities",),
    "relations": ("relationships", "facts"),
    "threads": ("threads",),
}
# 集合 → 单数记录类型（marker 里用的就是它）。
RECORD_TYPE_BY_COLLECTION: dict[str, str] = {
    "world": "entity",
    "entities": "entity",
    "relationships": "relationship",
    "facts": "fact",
    "threads": "thread",
}

ReParser = Callable[[str], Mapping[str, Any]]


@dataclass(frozen=True)
class BoundRuleEntry:
    """一条**真的写进了数据库**的条目与该记录的绑定（Plan A 的 `applied_entries` 喂进来）。"""

    collection: str
    entry_index: int
    entry: Mapping[str, Any]
    record_type: str
    record_id: str


@dataclass(frozen=True)
class DocumentPromotionPlan:
    """一份文档的补写计划（内部类型；公开 DTO 由 HTTP 层做白名单投影）。"""

    module: str
    path: str
    project_id: str
    source_content: str
    source_fingerprint: str
    byte_fingerprint: str
    edits: tuple[dict[str, Any], ...]
    expected_bindings: tuple[dict[str, Any], ...]


def marker_line_text(record_type: str, record_id: str) -> str:
    """唯一共享的 marker 字面格式器：`<!-- storyide:entity:ent_x -->`。"""

    return f"<!-- storyide:{record_type}:{record_id} -->"


def _problem(code: str, message: str) -> str:
    return f"{code}: {message}"


def _expected_line_text(entry: Mapping[str, Any]) -> str | None:
    """条目在原文里那**一整行**的精确文本（不做子串判断，避免把别人的标题认成自己的）。"""

    text = str(entry.get("text") or "").strip()
    if text:
        return text  # 世界规则的列表项：解析器把整行原样保留在 `text` 上
    name = str(entry.get("name") or "").strip()
    if not name:
        return None
    level = entry.get("heading_level")
    level = int(level) if isinstance(level, int) and level > 0 else 3
    return f"{'#' * level} {name}"


def _marker_of(entry: Mapping[str, Any]) -> tuple[str, str]:
    marker = entry.get("marker") or {}
    return str(marker.get("kind") or "").strip().lower(), str(marker.get("id") or "").strip()


def _binding_edit(
    module: str, binding: Any, content_lines: Sequence[str]
) -> tuple[dict[str, Any] | None, list[str]]:
    """返回 `(edit, problems)`；`edit is None` 且 `problems` 为空表示"已经是对的，不用补"。"""

    if not isinstance(binding, BoundRuleEntry):
        return None, [_problem("invalid_binding", "binding must be a BoundRuleEntry")]
    if binding.collection not in COLLECTIONS_BY_MODULE.get(module, ()):
        return None, [
            _problem(
                "invalid_binding",
                f"collection {binding.collection!r} is not part of module {module!r}",
            )
        ]
    expected_type = RECORD_TYPE_BY_COLLECTION[binding.collection]
    if binding.record_type != expected_type:
        return None, [
            _problem(
                "invalid_binding",
                f"record_type {binding.record_type!r} does not match collection {binding.collection!r}",
            )
        ]
    record_id = str(binding.record_id or "").strip()
    if not record_id:
        return None, [_problem("invalid_binding", "record_id is required")]

    entry = binding.entry or {}
    name = str(entry.get("name") or "").strip()
    source_line = entry.get("source_line")
    if not isinstance(source_line, int) or not 0 <= source_line < len(content_lines):
        return None, [_problem("invalid_line", f"{name!r} has no usable source_line")]
    expected = _expected_line_text(entry)
    if expected is None or content_lines[source_line].strip() != expected:
        return None, [
            _problem("stale_line", f"the line recorded for {name!r} does not hold it any more")
        ]

    marker_kind, marker_id = _marker_of(entry)
    if marker_kind and marker_id:
        if marker_kind == binding.record_type and marker_id == record_id:
            return None, []  # 已经是正确身份：不补
        marker_line = entry.get("marker_line")
        if not isinstance(marker_line, int) or not 0 <= marker_line < len(content_lines):
            return None, [
                _problem("invalid_line", f"{name!r} needs marker_line to replace a borrowed marker")
            ]
        current = content_lines[marker_line].strip()
        if current != marker_line_text(marker_kind, marker_id):
            return None, [
                _problem("stale_line", f"the marker line recorded for {name!r} does not hold it")
            ]
        # 复制块借了原记录的 marker：换成它自己的（替换而不是再插一行）。
        return (
            {
                "line": marker_line + 1,
                "removeText": current,
                "text": f"{marker_line_text(binding.record_type, record_id)}\n",
            },
            [],
        )

    return {"line": source_line + 1, "text": f"{marker_line_text(binding.record_type, record_id)}\n"}, []


def apply_marker_edits(content: str, edits: Sequence[Mapping[str, Any]]) -> str:
    """把计划应用成新文本。

    纯插入是"把 marker 行拼到目标行的**行首**"，不是往行列表里插一项 —— 行数不变，因此
    各笔编辑互不影响行号，应用顺序不改变结果（这里仍按行号倒序处理，只为行为确定）。
    `removeText` 表示"整行替换"（复制块把借来的 marker 换成自己的）。
    """

    lines = content.splitlines(keepends=True)
    for edit in sorted(edits, key=lambda item: int(item["line"]), reverse=True):
        index = int(edit["line"]) - 1
        if not 0 <= index < len(lines):
            raise ValueError(f"edit line out of range: {edit['line']}")
        remove_text = edit.get("removeText")
        if remove_text is not None and lines[index].rstrip("\r\n") != str(remove_text):
            raise ValueError(f"edit removeText does not match line {edit['line']}")
        text = str(edit["text"])
        lines[index] = text if remove_text is not None else f"{text}{lines[index]}"
    return "".join(lines)


def _collections_from_parse(module: str, parsed: Mapping[str, Any]) -> dict[str, list[Any]]:
    if module == "relations":
        return {
            "relationships": list(parsed.get("relationships") or []),
            "facts": list(parsed.get("facts") or []),
        }
    if module == "world":
        return {"world": list(parsed.get("rules") or parsed.get("entries") or [])}
    return {COLLECTIONS_BY_MODULE[module][0]: list(parsed.get("entries") or [])}


def _self_check(
    module: str,
    content: str,
    bindings: Sequence[BoundRuleEntry],
    edits: Sequence[Mapping[str, Any]],
    reparse: ReParser,
) -> list[str]:
    """先应用、再用**同一个**解析器重解析：条目数、每条绑定的名字与身份都必须一致。"""

    try:
        before = _collections_from_parse(module, reparse(content))
        after = _collections_from_parse(module, reparse(apply_marker_edits(content, edits)))
    except Exception as exc:  # 解析器自身的失败也算自检不通过，不许把计划放出去
        return [_problem("self_check", f"reparse failed: {type(exc).__name__}: {exc}")]

    before_total = sum(len(rows) for rows in before.values())
    after_total = sum(len(rows) for rows in after.values())
    if before_total != after_total:
        return [
            _problem("self_check", f"entry count changed: {before_total} -> {after_total}")
        ]

    problems: list[str] = []
    for binding in bindings:
        rows = after.get(binding.collection) or []
        if not 0 <= binding.entry_index < len(rows):
            problems.append(
                _problem("self_check", f"{binding.collection}[{binding.entry_index}] is missing after the plan")
            )
            continue
        row = rows[binding.entry_index]
        name = str(binding.entry.get("name") or row.get("name") or row.get("title") or "").strip()
        row_name = str(row.get("name") or row.get("title") or "").strip()
        if name and row_name != name:
            problems.append(
                _problem("self_check", f"{binding.collection}[{binding.entry_index}] became {row_name!r}")
            )
            continue
        kind, marker_id = _marker_of(row)
        if kind != binding.record_type or marker_id != binding.record_id:
            problems.append(
                _problem(
                    "self_check",
                    f"{name!r} did not take the marker {binding.record_type}:{binding.record_id}",
                )
            )
    return problems


def _default_reparse(project_id: str, module: str, path: str) -> ReParser | None:
    """Task 1 落地后这里接上真解析器；现在拿不到就返回 `None`（调用方报明确问题）。"""

    try:
        from .story_rule_documents import parse_story_rule_content
    except ImportError:
        return None

    def adapter(content: str) -> Mapping[str, Any]:
        return parse_story_rule_content(content, project_id, module, path)

    return adapter


def plan_marker_edits(
    module: str,
    content: str,
    bindings: Sequence[BoundRuleEntry],
    *,
    project_id: str,
    path: str,
    reparse: ReParser | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """返回 `(edits, problems)`；`problems` 非空时调用方**必须**放弃落盘。

    输入类型不合法（模块名、集合、记录类型、行号）一律形成明确问题并**整体拒绝**，
    不抛未捕获的 `KeyError`；重复落在同一行的两笔编辑同样整体拒绝。
    """

    if module not in COLLECTIONS_BY_MODULE:
        return [], [_problem("invalid_module", f"unsupported module {module!r}")]

    lines = content.splitlines()
    edits: list[dict[str, Any]] = []
    problems: list[str] = []
    for binding in bindings or ():
        edit, binding_problems = _binding_edit(module, binding, lines)
        problems.extend(binding_problems)
        if edit is not None:
            edits.append(edit)
    if problems:
        return [], problems

    seen_lines: set[int] = set()
    for edit in edits:
        if edit["line"] in seen_lines:
            return [], [_problem("duplicate_line", f"two edits target line {edit['line']}")]
        seen_lines.add(edit["line"])
    edits.sort(key=lambda item: item["line"])

    parser = reparse if reparse is not None else _default_reparse(project_id, module, path)
    if parser is None:
        return [], [
            _problem(
                "self_check_unavailable",
                "parse_story_rule_content is not available yet (Plan B Task 1); refusing to plan unverified",
            )
        ]
    problems = _self_check(module, content, bindings, edits, parser)
    if problems:
        return [], problems
    return edits, []
