"""作者资料的来源协调（AM12）：受管块 + 指纹 CAS + 走文档服务那条写路径。

为什么复用 `_write_story_document` 而不是自己写文件：固定名的资料文档也可能是作者登记过的章节
路径，只有 `DocumentService` 知道章节版本链与操作账本。绕开它写字节，等于绕过 compare-and-set
与回执 —— 那正是 T17 关闭过的丢失通道。

三条对外语义：
* `material_link_state()` 明说这份文档**在不在**（缺失就是 `not_linked`，不是“已同步”）。
* 写之前先比对源指纹；别人改过就先拒绝，不改任何东西。
* 只有文档服务回 `applied` 才算成功；否则显式报错，不返回 success。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from .story_documents import content_fingerprint
from .story_material_markdown import (
    MATERIAL_BLOCK_KINDS,
    render_extension_block,
    render_field_block,
    render_template_block,
    render_type_block,
    upsert_block,
    remove_block,
)
from .story_rule_documents import _write_story_document
from .story_state_base import StoryStateError

#: 四个作者资料文档：类型目录 / 扩展字段 / 模板 / 自定义条目。
MATERIAL_DOCUMENTS: dict[str, str] = {
    "material_type": "资料类型.md",
    "material_field": "资料扩展.md",
    "material_template": "资料模板.md",
    "material_extension": "自定义资料.md",
}


def material_document_path(kind: str) -> str:
    if kind not in MATERIAL_DOCUMENTS:
        raise StoryStateError(f"unsupported material document kind: {kind}")
    return MATERIAL_DOCUMENTS[kind]


def read_material_document(notes_root: str | Path, kind: str) -> str:
    root = Path(notes_root).expanduser().resolve()
    target = (root / material_document_path(kind)).resolve()
    if not str(target).startswith(str(root)):
        raise StoryStateError("invalid material document path")
    if not target.is_file():
        return ""
    return target.read_text(encoding="utf-8")


def material_link_state(notes_root: str | Path, kind: str) -> dict[str, Any]:
    """这份文档到底有没有来源：`linked` / `not_linked`。"""

    path = material_document_path(kind)
    root = Path(notes_root).expanduser().resolve()
    target = root / path
    linked = target.is_file()
    return {
        "kind": kind,
        "path": path,
        "status": "linked" if linked else "not_linked",
        "fingerprint": content_fingerprint(target.read_text(encoding="utf-8")) if linked else None,
    }


def _precheck_block(kind: str, block_id: str, lines: Iterable[str]) -> list[str]:
    if kind not in MATERIAL_BLOCK_KINDS:
        raise StoryStateError(f"unsupported material block kind: {kind}")
    clean_id = str(block_id or "").strip()
    if not clean_id:
        raise StoryStateError("material block id must not be empty")
    prepared = [str(line) for line in lines]
    if any(marker_ish(line) for line in prepared):
        raise StoryStateError("a material block line must not look like a marker")
    return prepared


def marker_ish(line: str) -> bool:
    from .story_material_markdown import parse_marker

    return parse_marker(line) is not None


def sync_material_block(
    store: Any,
    notes_root: str | Path,
    kind: str,
    block_id: str,
    lines: Iterable[str],
    *,
    expected_fingerprint: str | None = None,
    before_finalize: Callable[[dict[str, Any]], Any] | None = None,
    create_if_missing: bool = False,
) -> dict[str, Any]:
    """把一个受管块写回文档；返回回执（含新指纹与 operation_id）。"""

    state = material_link_state(notes_root, kind)
    if state["status"] == "not_linked" and not create_if_missing:
        raise StoryStateError(
            f"material source document is not linked: {state['path']} (nothing was written)"
        )
    prepared = _precheck_block(kind, block_id, lines)
    current = read_material_document(notes_root, kind)
    if expected_fingerprint is not None and current and content_fingerprint(current) != expected_fingerprint:
        raise StoryStateError(
            "material source document changed since it was read; nothing was written"
        )
    updated = upsert_block(current, kind, block_id, prepared)
    if updated == current:
        return {
            "changed": False,
            "path": state["path"],
            "fingerprint": content_fingerprint(current),
            "operation_id": None,
        }
    operation = _write_story_document(
        store,
        Path(notes_root).expanduser().resolve(),
        state["path"],
        updated,
        expected_fingerprint=content_fingerprint(current) if current else None,
        if_absent=not current,
        before_finalize=before_finalize,
    )
    return {
        "changed": True,
        "path": state["path"],
        "fingerprint": content_fingerprint(updated),
        "operation_id": operation.get("operation_id"),
        "status": operation.get("status"),
    }


def drop_material_block(
    store: Any,
    notes_root: str | Path,
    kind: str,
    block_id: str,
    *,
    expected_fingerprint: str | None = None,
    before_finalize: Callable[[dict[str, Any]], Any] | None = None,
) -> dict[str, Any]:
    state = material_link_state(notes_root, kind)
    if state["status"] == "not_linked":
        return {"changed": False, "path": state["path"], "fingerprint": None, "operation_id": None}
    current = read_material_document(notes_root, kind)
    if expected_fingerprint is not None and content_fingerprint(current) != expected_fingerprint:
        raise StoryStateError(
            "material source document changed since it was read; nothing was written"
        )
    updated = remove_block(current, kind, block_id)
    if updated == current:
        return {
            "changed": False,
            "path": state["path"],
            "fingerprint": content_fingerprint(current),
            "operation_id": None,
        }
    operation = _write_story_document(
        store,
        Path(notes_root).expanduser().resolve(),
        state["path"],
        updated,
        expected_fingerprint=content_fingerprint(current),
        before_finalize=before_finalize,
    )
    return {
        "changed": True,
        "path": state["path"],
        "fingerprint": content_fingerprint(updated),
        "operation_id": operation.get("operation_id"),
        "status": operation.get("status"),
    }


def sync_material_extension(
    store: Any,
    notes_root: str | Path,
    entity_id: str,
    *,
    type_id: str,
    type_label: str,
    field_values: Iterable[Mapping[str, Any]],
    expected_fingerprint: str | None = None,
    before_finalize: Callable[[dict[str, Any]], Any] | None = None,
    create_if_missing: bool = False,
) -> dict[str, Any]:
    """一条资料的补充设定：条目 ID 与属性 ID 是身份，标题只是给人看的。

    `create_if_missing` 默认 **False**：来源缺失就是 `not_linked`（显式报错），
    由调用方明确决定要不要新建这份文档 —— 默认“悄悄建一份”会让 not_linked 永远出不来。
    """

    from .story_material_markdown import parse_marker

    block = render_extension_block(
        entity_id, type_id=type_id, type_label=type_label, field_values=field_values
    )
    body = [line for line in block.split("\n")[1:] if not parse_marker(line)]
    return sync_material_block(
        store,
        notes_root,
        "material_extension",
        entity_id,
        body,
        expected_fingerprint=expected_fingerprint,
        before_finalize=before_finalize,
        create_if_missing=create_if_missing,
    )


def sync_type_definition(store: Any, notes_root: str | Path, row: Mapping[str, Any], **kwargs: Any) -> dict[str, Any]:
    from .story_material_markdown import parse_marker

    block = render_type_block(
        str(row["id"]),
        label=str(row["label"]),
        base_kind=str(row["base_kind"]),
        active=bool(row.get("active", True)),
    )
    body = [line for line in block.split("\n")[1:] if not parse_marker(line)]
    return sync_material_block(store, notes_root, "material_type", str(row["id"]), body, **kwargs)


def sync_field_definition(store: Any, notes_root: str | Path, row: Mapping[str, Any], **kwargs: Any) -> dict[str, Any]:
    from .story_material_markdown import parse_marker

    block = render_field_block(
        str(row["id"]),
        label=str(row["label"]),
        value_type=str(row["value_type"]),
        owner_entity_id=str(row.get("owner_entity_id") or ""),
    )
    body = [line for line in block.split("\n")[1:] if not parse_marker(line)]
    return sync_material_block(store, notes_root, "material_field", str(row["id"]), body, **kwargs)


def sync_template_definition(store: Any, notes_root: str | Path, row: Mapping[str, Any], **kwargs: Any) -> dict[str, Any]:
    from .story_material_markdown import parse_marker

    block = render_template_block(
        str(row["id"]),
        label=str(row["label"]),
        type_key=str(row["type_key"]),
        field_ids=row.get("field_ids") or (),
    )
    body = [line for line in block.split("\n")[1:] if not parse_marker(line)]
    return sync_material_block(store, notes_root, "material_template", str(row["id"]), body, **kwargs)
