"""Plan A 集成测试的共用夹具：临时 vault、LF 文档构造、附件与引用夹具。

只打开临时目录；不碰作者 live vault。文档一律用 `newline=""` 落盘，写出产品会写出的那些字节。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping, Sequence

import pytest

from backend.story_state import StoryStateStore

PEOPLE_TEMPLATE = "# 人物设定\n\n## 人物\n\n{blocks}"
WORLD_TEMPLATE = "# 世界设定\n\n## 规则\n\n{lines}"


def entity_block(name: str, *, kind: str = "character", summary: str = "") -> str:
    lines = [f"### {name}", f"- 类型：{kind}"]
    if summary:
        lines.append(f"- 简介：{summary}")
    lines.append("- 状态：active")
    return "\n".join(lines) + "\n"


def people_doc(*names: str) -> str:
    return PEOPLE_TEMPLATE.format(blocks="\n".join(entity_block(name) for name in names))


def world_doc(*rules: tuple[str, str]) -> str:
    return WORLD_TEMPLATE.format(lines="\n".join(f"- {name}：{value}" for name, value in rules))


def write_doc(notes: Path, name: str, text: str) -> None:
    """按产品会写出的字节落盘：默认文本模式在 Windows 上会把 `\\n` 翻成 `\\r\\n`。"""

    (notes / name).write_text(text, encoding="utf-8", newline="")


def write_world_doc(notes: Path, rules: Sequence[tuple[str, str]]) -> str:
    text = world_doc(*rules)
    write_doc(notes, "世界.md", text)
    return text


def entities_rows(store: Any) -> list[Mapping[str, Any]]:
    return store.list_entities(status=None)


def ids_by_name(store: Any) -> dict[str, str]:
    return {row["name"]: row["id"] for row in entities_rows(store)}


def names_by_id(store: Any) -> dict[str, str]:
    return {row["id"]: row["name"] for row in entities_rows(store)}


def asset_holder(store: Any, asset_id: str) -> str | None:
    """那张图现在属于谁（按当前名字回答）。"""

    owner = next(
        (asset["record_id"] for asset in store.list_assets() if asset["id"] == asset_id),
        None,
    )
    return names_by_id(store).get(owner)


@pytest.fixture
def identity_vault(tmp_path: Path):
    """`(store, notes, write_people)`：一个临时项目，外加"按名字重写人物.md"。"""

    store = StoryStateStore(tmp_path / "vault", project_id="identity")
    notes = tmp_path / "notes"
    notes.mkdir(parents=True, exist_ok=True)

    def write_people(names: Sequence[str]) -> str:
        text = people_doc(*names)
        write_doc(notes, "人物.md", text)
        return text

    return store, notes, write_people
