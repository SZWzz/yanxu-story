"""交付文件路径的唯一真相（P0-2，2026-11-24）。

交付产物落在 `<vault>/.storyide/deliveries/<project>/` 里，`delivery_artifacts.artifact_path`
记的是它。**记什么**这件事以前没有唯一答案：`create_delivery` 记绝对路径，备份与恢复各写一份
后缀表，升级只复制文件不改路径 —— 于是同一个根因长出三个出口（下载 400、备份整体拒绝、
升级副本指向源 vault）。

这一模块把两件事收成一份：

1. **后缀表** `DELIVERY_EXTENSIONS`。以前它有三份副本（`story_narrative` 的 `extension`、
   `story_backup` 的两处 `expected_suffix`），epub/docx 加进来时只改了一份 ——
   作者导出 EPUB 之后备份直接失败。
2. **解析** `resolve_delivery_path`。库里存**相对 vault 根**的路径，读的时候才解析成绝对路径。
   绝对路径会随 vault 搬家而失效，而文件其实好好躺在新的交付目录里。

只依赖标准库，因此 `story_narrative` / `story_backup` / `upgrade` 都能 import 而不成环。
"""

from __future__ import annotations

from pathlib import Path, PureWindowsPath

#: 交付格式 → 落盘后缀。**唯一**一份；`DELIVERY_FORMATS` 的键必须与它一致。
DELIVERY_EXTENSIONS: dict[str, str] = {
    "markdown": ".md",
    "html": ".html",
    "epub": ".epub",
    "docx": ".docx",
    "txt": ".txt",
}


def delivery_root(vault_root: str | Path, project_id: str) -> Path:
    """`<vault>/.storyide/deliveries/<project>` —— 交付文件唯一允许待的地方。"""
    return (Path(vault_root).expanduser() / ".storyide" / "deliveries" / _checked_project_id(project_id)).resolve()


def relative_delivery_path(project_id: str, filename: str) -> str:
    """库里该存的值：相对 vault 根、POSIX 分隔符。

    用 `as_posix()` 而不是 `str()`：Windows 上 `str()` 会给 `\\`，同一个库搬到 POSIX
    就再也解析不出来。
    """
    return (Path(".storyide") / "deliveries" / _checked_project_id(project_id) / filename).as_posix()


def resolve_delivery_path(vault_root: str | Path, project_id: str, stored: str | Path | None) -> Path | None:
    """把库里存的值解析成一个**确实存在、且在本项目交付目录里**的绝对路径。

    顺序是刻意的，不能反：

    1. 相对路径 → 相对 vault 根解析（新库的形状）。
    2. 取 basename，在当前交付目录里找同名文件（旧库的形状：绝对路径指向已搬走的 vault，
       而文件就在新位置）。**这一步必须排在绝对路径之前** —— 升级副本里源 vault 的文件
       可能还在，绝对优先会让副本读到源 vault 的字节。
    3. 绝对路径且确实存在、且在本项目交付目录里（测试直接塞绝对路径的形状）。

    任何一步的结果都必须落在 `delivery_root(...)` 之内；否则返回 `None`。
    调用方据此说"文件不在"，而不是拿到一个越界路径。
    """
    return _resolve(vault_root, project_id, stored)[0]


def explain_delivery_path(vault_root: str | Path, project_id: str, stored: str | Path | None) -> tuple[Path | None, str]:
    """`resolve_delivery_path` 加上"为什么没解析出来"。

    备份门禁要区分两件事：记录指向**别处**（越界，是安全问题）与记录指向**空气**
    （文件没了，是数据问题）。两者的消息不同，作者要看到的是对的那一句。
    """

    return _resolve(vault_root, project_id, stored)


def _resolve(vault_root: str | Path, project_id: str, stored: str | Path | None) -> tuple[Path | None, str]:
    root = delivery_root(vault_root, project_id)
    raw = str(stored or "")
    if not raw.strip():
        return None, "missing"

    candidate = Path(raw)
    if not candidate.is_absolute():
        resolved = _contained(Path(vault_root).expanduser() / candidate, root)
        if resolved is not None:
            return resolved, "ok"

    # `PureWindowsPath` 同时认 `/` 与 `\`；`PurePosixPath` 会把 `C:\a\b.md` 整串当文件名。
    name = PureWindowsPath(raw).name
    if _is_safe_filename(name):
        resolved = _contained(root / name, root)
        if resolved is not None:
            return resolved, "ok"

    if candidate.is_absolute():
        resolved = _contained(candidate, root)
        if resolved is not None:
            return resolved, "ok"
        # 文件确实在，只是不在本项目交付目录里 —— 这是越界，不是缺失。
        try:
            if candidate.expanduser().resolve().is_file():
                return None, "outside"
        except (OSError, RuntimeError):
            pass
    return None, "missing"


def _contained(path: Path, root: Path) -> Path | None:
    """`path` 解析后必须是一个**直接躺在** `root` 里的文件。"""
    try:
        resolved = path.expanduser().resolve()
    except (OSError, RuntimeError):
        return None
    if resolved.parent != root or not resolved.is_file():
        return None
    return resolved


def _is_safe_filename(name: str) -> bool:
    """一个能安全拼进交付目录的文件名（不认 `.`/`..`、不认分隔符）。"""
    return bool(name) and name not in {".", ".."} and "/" not in name and "\\" not in name


def _checked_project_id(project_id: str) -> str:
    value = str(project_id or "").strip()
    if not value or value in {".", ".."} or "/" in value or "\\" in value:
        raise ValueError(f"invalid project id for a delivery path: {project_id!r}")
    return value
