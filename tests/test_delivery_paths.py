"""交付文件路径的可移植性（P0-2，2026-11-24）。

审计发现：真实 vault 上 4/4 交付下载返回 400，`create_story_backup` 整体拒绝。
根因不是下载路由写错了，是 `artifact_path` 存的是**这台机器这一刻的绝对路径**：

    <REPO>/data/.storyide/deliveries/default/delivery_x.md
    ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^ 旧 vault 根，文件其实在 yanxu-story/data 下

vault 一旦搬家（换目录、升级副本、恢复到别处），记录就指向一个不存在的地方，
而文件好好躺在新的 `.storyide/deliveries/<project>/` 里。于是同一个根因长出三个出口：
下载 400、备份整体拒绝、升级副本指向源 vault。

这一文件守的是「路径怎么存、怎么解析」这一层，不守 HTTP 与界面。
"""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import pytest

from backend.delivery_paths import (
    DELIVERY_EXTENSIONS,
    delivery_root,
    relative_delivery_path,
    resolve_delivery_path,
)
from backend.story_documents import ChapterDocumentAdapter
from backend.story_narrative import NarrativeStore
from backend.story_state import StoryStateStore


def _project(tmp_path: Path, project_id: str = "alpha") -> StoryStateStore:
    catalog = StoryStateStore(tmp_path, project_id="default")
    catalog.get_project()
    catalog.create_project(project_id=project_id, name="路径门禁")
    return StoryStateStore(tmp_path, project_id=project_id)


def _delivery(tmp_path: Path, project_id: str = "alpha", *, format: str = "markdown") -> dict:
    store = _project(tmp_path, project_id)
    ChapterDocumentAdapter(tmp_path, store).create(
        note_path="01.md", title="第一章", content="# 第一章\n她推门进来。\n", status="completed"
    )
    return NarrativeStore(store, notes_root=tmp_path).create_delivery(format=format, title="交付")


def test_the_extension_table_covers_every_declared_format():
    """后缀表只有一份。三份副本正是 epub/docx 备份被拒的原因。"""
    from backend.story_narrative import DELIVERY_FORMATS

    assert set(DELIVERY_EXTENSIONS) == set(DELIVERY_FORMATS)
    assert DELIVERY_EXTENSIONS["epub"] == ".epub"
    assert DELIVERY_EXTENSIONS["docx"] == ".docx"


def test_a_new_delivery_stores_a_vault_relative_path(tmp_path):
    """库里存的是相对 vault 根的路径 —— 绝对路径会随 vault 搬家而失效。"""
    artifact = _delivery(tmp_path)
    store = StoryStateStore(tmp_path, project_id="alpha")
    with store._connect() as connection:
        stored = connection.execute(
            "SELECT artifact_path FROM delivery_artifacts WHERE id = ?", (artifact["id"],)
        ).fetchone()[0]

    assert not Path(stored).is_absolute(), f"库里仍是绝对路径：{stored}"
    assert stored == relative_delivery_path("alpha", Path(artifact["artifact_path"]).name)
    assert stored.startswith(".storyide/deliveries/alpha/")


def test_the_api_still_hands_out_a_usable_absolute_path(tmp_path):
    """接口形状不变：14 处测试直接 open() 这个字段，一条都不许改。"""
    artifact = _delivery(tmp_path)
    assert Path(artifact["artifact_path"]).is_absolute()
    assert Path(artifact["artifact_path"]).is_file()


def test_a_relocated_vault_still_downloads_its_delivery(tmp_path):
    """vault 搬家之后，记录仍能解析到新位置的文件。

    这是 P0-2 的核心判据：真实 vault 上 4/4 下载 400，就是因为搬家后没人重写路径。
    """
    artifact = _delivery(tmp_path)
    body = Path(artifact["artifact_path"]).read_bytes()

    moved = tmp_path / "moved-vault"
    shutil.move(str(tmp_path / ".storyide"), str(moved / ".storyide"))
    shutil.move(str(tmp_path / "01.md"), str(moved / "01.md"))

    store = StoryStateStore(moved, project_id="alpha")
    reopened = NarrativeStore(store, notes_root=moved).get_delivery(artifact["id"])
    resolved = Path(reopened["artifact_path"])

    assert resolved.is_file(), f"搬家后解析不到文件：{resolved}"
    assert resolved.read_bytes() == body
    assert resolved.is_relative_to(moved)


def test_a_legacy_absolute_path_is_repaired_on_open(tmp_path):
    """旧库（绝对路径指向已不存在的旧 vault）打开后被改写成相对路径。"""
    artifact = _delivery(tmp_path)
    store = StoryStateStore(tmp_path, project_id="alpha")
    stale = str(tmp_path / "old-vault" / ".storyide" / "deliveries" / "alpha" / Path(artifact["artifact_path"]).name)
    with store._connect() as connection:
        connection.execute(
            "UPDATE delivery_artifacts SET artifact_path = ? WHERE id = ?", (stale, artifact["id"])
        )
        # 真正的旧库没有这个标记 —— 迁移是"每次打开都跑、靠标记只生效一次"。
        connection.execute("DELETE FROM schema_meta WHERE key = 'delivery_paths_relative'")

    # 重新打开：迁移应当把这一行改写成相对路径。
    reopened = StoryStateStore(tmp_path, project_id="alpha")
    with reopened._connect() as connection:
        repaired = connection.execute(
            "SELECT artifact_path FROM delivery_artifacts WHERE id = ?", (artifact["id"],)
        ).fetchone()[0]

    assert not Path(repaired).is_absolute(), f"旧库没有被修复：{repaired}"
    assert Path(repaired).name == Path(artifact["artifact_path"]).name
    assert resolve_delivery_path(tmp_path, "alpha", repaired) is not None


def test_the_repair_runs_only_once(tmp_path):
    """标记生效之后不再改写 —— 否则作者手动改过的路径每次打开都会被覆盖。"""
    artifact = _delivery(tmp_path)
    store = StoryStateStore(tmp_path, project_id="alpha")
    with store._connect() as connection:
        connection.execute(
            "UPDATE delivery_artifacts SET artifact_path = ? WHERE id = ?",
            (".storyide/deliveries/alpha/renamed-by-author.md", artifact["id"]),
        )

    reopened = StoryStateStore(tmp_path, project_id="alpha")
    with reopened._connect() as connection:
        kept = connection.execute(
            "SELECT artifact_path FROM delivery_artifacts WHERE id = ?", (artifact["id"],)
        ).fetchone()[0]

    assert kept == ".storyide/deliveries/alpha/renamed-by-author.md"


def test_a_legacy_path_whose_file_is_gone_is_left_alone(tmp_path):
    """找不到文件的行不改写 —— 不猜、不丢。"""
    artifact = _delivery(tmp_path)
    store = StoryStateStore(tmp_path, project_id="alpha")
    orphan = str(tmp_path / "old-vault" / ".storyide" / "deliveries" / "alpha" / "delivery_gone.md")
    with store._connect() as connection:
        connection.execute(
            "UPDATE delivery_artifacts SET artifact_path = ? WHERE id = ?", (orphan, artifact["id"])
        )

    reopened = StoryStateStore(tmp_path, project_id="alpha")
    with reopened._connect() as connection:
        kept = connection.execute(
            "SELECT artifact_path FROM delivery_artifacts WHERE id = ?", (artifact["id"],)
        ).fetchone()[0]

    assert kept == orphan, "找不到文件的行被改写了，等于凭空编一个位置"
    assert resolve_delivery_path(tmp_path, "alpha", kept) is None


def test_the_resolver_prefers_the_current_delivery_root_over_a_stale_absolute_path(tmp_path):
    """顺序不能反：绝对路径优先会让升级副本读到**源 vault** 的文件。

    实测：`upgrade_vault` 复制了文件但没改路径，绝对优先会解析回源 vault。
    """
    artifact = _delivery(tmp_path)
    name = Path(artifact["artifact_path"]).name
    stale = str(tmp_path / "old-vault" / ".storyide" / "deliveries" / "alpha" / name)

    resolved = resolve_delivery_path(tmp_path, "alpha", stale)
    assert resolved is not None
    assert resolved.is_relative_to(delivery_root(tmp_path, "alpha"))


def test_the_resolver_never_returns_a_path_outside_the_project_delivery_root(tmp_path):
    """越界守卫：记录说自己指向哪不重要，解析结果必须仍在自己的交付目录里。"""
    _delivery(tmp_path)
    assert resolve_delivery_path(tmp_path, "alpha", str(tmp_path / ".storyide" / "story.sqlite3")) is None
    assert resolve_delivery_path(tmp_path, "alpha", "/etc/passwd") is None
    assert resolve_delivery_path(tmp_path, "alpha", "") is None
    assert resolve_delivery_path(tmp_path, "alpha", "..") is None


def test_the_resolver_reads_windows_separators(tmp_path):
    """Windows 上搬过来的库会带 `\\`；`PurePosixPath` 会把整串当成文件名。"""
    artifact = _delivery(tmp_path)
    name = Path(artifact["artifact_path"]).name
    windows_style = f"C:\\Users\\author\\vault\\.storyide\\deliveries\\alpha\\{name}"

    resolved = resolve_delivery_path(tmp_path, "alpha", windows_style)
    assert resolved is not None, "Windows 分隔符没有被识别"
    assert resolved.name == name


def test_the_listing_reports_a_real_byte_size_after_a_relocation(tmp_path):
    """`byte_size` 以前拿失效的绝对路径去 stat()，真实 vault 上 4/4 都是 None。"""
    artifact = _delivery(tmp_path)
    moved = tmp_path / "moved-vault"
    shutil.move(str(tmp_path / ".storyide"), str(moved / ".storyide"))
    shutil.move(str(tmp_path / "01.md"), str(moved / "01.md"))

    store = StoryStateStore(moved, project_id="alpha")
    rows = NarrativeStore(store, notes_root=moved).list_deliveries()
    row = next(item for item in rows if item["id"] == artifact["id"])

    assert row["byte_size"] is not None and row["byte_size"] > 0
    assert row["has_file"] is True
