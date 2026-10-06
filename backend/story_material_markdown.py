"""作者资料的 Markdown 受管块（AM12）。

四个文档共用一套规则：

* 一个受管块由一个**稳定 marker** 开头：`<!-- storyide:<kind>:<id> -->`。marker 里的 ID 就是身份，
  显示名只是给人看的：改名不换 ID，也不换块的位置。
* marker 之外的一切（作者自己写的段落、注释、空行）**原字节保留**；重写只换受管块那一段。
* 值里的换行/冒号/marker 形状的行都会被转义，所以正文永远长不出第二个 marker 来。
"""

from __future__ import annotations

import re
from typing import Any, Iterable, Mapping

MATERIAL_BLOCK_KINDS: tuple[str, ...] = (
    "material_type",
    "material_field",
    "material_template",
    "material_extension",
)

MARKER_RE = re.compile(r"^<!--\s*storyide:(?P<kind>[A-Za-z_]+):(?P<id>[^>\s]+)\s*-->\s*$")
_ESCAPE_PREFIX = "\u241c"  # 一个正文里不该出现的记号，用来吃掉行首的 marker 形状


def marker_for(kind: str, block_id: str) -> str:
    if kind not in MATERIAL_BLOCK_KINDS:
        raise ValueError(f"unsupported material block kind: {kind}")
    clean_id = str(block_id or "").strip()
    if not clean_id or "\n" in clean_id:
        raise ValueError("material block id must be a single non-empty line")
    return f"<!-- storyide:{kind}:{clean_id} -->"


def parse_marker(line: str) -> dict[str, str] | None:
    match = MARKER_RE.match(line.strip())
    if not match:
        return None
    kind = match.group("kind")
    if kind not in MATERIAL_BLOCK_KINDS:
        return None
    return {"kind": kind, "id": match.group("id")}


def escape_value(value: str) -> str:
    """把一段值写成一行：换行压成 `\\n` 字面量，行首的 marker 形状加前缀吃掉。"""

    text = str(value)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\\", "\\\\").replace("\n", "\\n")
    if MARKER_RE.match(text.strip()) or text.lstrip().startswith("<!--"):
        text = _ESCAPE_PREFIX + text
    return text


def unescape_value(value: str) -> str:
    text = str(value)
    if text.startswith(_ESCAPE_PREFIX):
        text = text[len(_ESCAPE_PREFIX):]
    return text.replace("\\n", "\n").replace("\\\\", "\\")


def render_block(kind: str, block_id: str, lines: Iterable[str]) -> str:
    """`lines` 是块内的作者可读行；marker 由这里加，调用方不许自己拼。"""

    body = [str(line) for line in lines]
    for line in body:
        if parse_marker(line) is not None:
            raise ValueError("a material block line must not be a marker")
    return "\n".join([marker_for(kind, block_id), *body])


def split_blocks(content: str) -> tuple[str, list[dict[str, Any]]]:
    """把文档切成 (块外的原文, 块列表)。块外的原文**原样返回**，不做任何规范化。"""

    lines = str(content).split("\n")
    prefix: list[str] = []
    blocks: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    allow_heading = False
    for line in lines:
        marker = parse_marker(line)
        if marker is not None:
            if current is not None:
                blocks.append(current)
            current = {"kind": marker["kind"], "id": marker["id"], "lines": []}
            allow_heading = True
            continue
        if current is None:
            prefix.append(line)
            continue
        stripped = line.strip()
        if allow_heading and stripped.startswith("### "):
            current["lines"].append(line)
            allow_heading = False
            continue
        if stripped == "" or stripped.startswith("- "):
            current["lines"].append(line)
            continue
        # 其它行都不属于受管块：块到此为止，这一行回到块外（作者的自由段落一个字都不动）。
        blocks.append(current)
        current = None
        prefix.append(line)
    if current is not None:
        blocks.append(current)
    for block in blocks:
        while block["lines"] and block["lines"][-1].strip() == "":
            block["lines"].pop()
    return "\n".join(prefix), blocks


def _is_section_start(line: str) -> bool:
    stripped = line.lstrip()
    return stripped.startswith("## ")


def upsert_block(content: str, kind: str, block_id: str, lines: Iterable[str]) -> str:
    """替换同 ID 的块；没有就在文档末尾追加。别的字节一个不动。"""

    prefix, blocks = split_blocks(content)
    matches = [block for block in blocks if block["kind"] == kind and block["id"] == block_id]
    if len(matches) > 1:
        # 同一身份出现两次：谁是真的无从判断，**拒绝**比悄悄合并安全（计划 §AM12）。
        raise ValueError(
            f"duplicate material marker for {kind}:{block_id} ({len(matches)} blocks); "
            "resolve the document by hand before syncing"
        )
    replacement = render_block(kind, block_id, lines)
    rendered: list[str] = []
    replaced = False
    for block in blocks:
        if block["kind"] == kind and block["id"] == block_id:
            rendered.append(replacement)
            replaced = True
            continue
        rendered.append(render_block(block["kind"], block["id"], block["lines"]))
    if not replaced:
        rendered.append(replacement)
    parts = [part for part in (prefix.rstrip("\n"), *rendered) if part != ""]
    return "\n\n".join(parts) + "\n"


def remove_block(content: str, kind: str, block_id: str) -> str:
    prefix, blocks = split_blocks(content)
    rendered = [
        render_block(block["kind"], block["id"], block["lines"])
        for block in blocks
        if not (block["kind"] == kind and block["id"] == block_id)
    ]
    parts = [part for part in (prefix.rstrip("\n"), *rendered) if part != ""]
    return ("\n\n".join(parts) + "\n") if parts else ""


def block_for(content: str, kind: str, block_id: str) -> dict[str, Any] | None:
    _prefix, blocks = split_blocks(content)
    for block in blocks:
        if block["kind"] == kind and block["id"] == block_id:
            return block
    return None


# --------------------------------------------------------------------------- 字段行


def _field_lines(values: Mapping[str, Any]) -> list[str]:
    return [f"- {key}：{escape_value(value)}" for key, value in values.items()]


def parse_field_lines(lines: Iterable[str]) -> dict[str, str]:
    fields: dict[str, str] = {}
    for line in lines:
        stripped = str(line).strip()
        if not stripped.startswith("- ") or "：" not in stripped:
            continue
        key, _, value = stripped[2:].partition("：")
        fields[key.strip()] = unescape_value(value.strip())
    return fields


def render_extension_block(
    entity_id: str,
    *,
    type_id: str,
    type_label: str,
    field_values: Iterable[Mapping[str, Any]],
) -> str:
    """一条资料的补充设定：条目 ID 与属性 ID 都是身份，标题只是给人看的。"""

    lines = [
        f"### {escape_value(type_label)}条目",
        f"- 条目ID：{escape_value(entity_id)}",
        f"- 资料类型ID：{escape_value(type_id)}",
    ]
    for entry in field_values:
        lines.extend(_field_lines({
            "属性ID": entry.get("field_id"),
            "属性名": entry.get("label"),
            "属性类型": entry.get("value_type"),
            "属性值": entry.get("value"),
        }))
    return render_block("material_extension", entity_id, lines)


def parse_extension_block(block: Mapping[str, Any]) -> dict[str, Any]:
    fields = parse_field_lines(block["lines"])
    values: dict[str, str] = {}
    current_id: str | None = None
    for line in block["lines"]:
        stripped = str(line).strip()
        if not stripped.startswith("- ") or "：" not in stripped:
            continue
        key, _, value = stripped[2:].partition("：")
        key = key.strip()
        if key == "属性ID":
            current_id = unescape_value(value.strip())
            continue
        if key == "属性值" and current_id is not None:
            values[current_id] = unescape_value(value.strip())
            current_id = None
    return {
        "entity_id": str(block["id"]),
        "type_id": fields.get("资料类型ID", ""),
        "values": values,
        "fields": fields,
    }


def render_type_block(
    type_id: str, *, label: str, base_kind: str, active: bool, field_ids: Iterable[str] = ()
) -> str:
    lines = [
        f"### {escape_value(label)}",
        f"- 资料类型ID：{escape_value(type_id)}",
        f"- 基础类型：{escape_value(base_kind)}",
        f"- 状态：{'启用' if active else '停用'}",
        f"- 字段ID：{escape_value('、'.join(str(item) for item in field_ids))}",
    ]
    return render_block("material_type", type_id, lines)


def render_field_block(field_id: str, *, label: str, value_type: str, owner_entity_id: str = "") -> str:
    lines = [
        f"### {escape_value(label)}",
        f"- 属性ID：{escape_value(field_id)}",
        f"- 属性类型：{escape_value(value_type)}",
        f"- 私有归属：{escape_value(owner_entity_id)}",
    ]
    return render_block("material_field", field_id, lines)


def render_template_block(template_id: str, *, label: str, type_key: str, field_ids: Iterable[str] = ()) -> str:
    lines = [
        f"### {escape_value(label)}",
        f"- 模板ID：{escape_value(template_id)}",
        f"- 资料类型ID：{escape_value(type_key)}",
        f"- 字段ID：{escape_value('、'.join(str(item) for item in field_ids))}",
    ]
    return render_block("material_template", template_id, lines)
