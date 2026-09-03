"""项目与章节的 Markdown/JSON 读写。

原则:
- 正文与作者确认的设定是唯一事实源; 索引/缓存必须可重建。
- 所有写操作走 临时文件 + 原子 rename, 并由进程内写锁串行化 (增强点 2)。
- 章节序号提交后不可变, 新章节只递增分配 (增强点 5)。
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from pathlib import Path

_WRITE_LOCK = threading.Lock()

PROJECT_DIRS = ["canon", "chapters", "contracts", "candidates", "audits", "snapshots"]
CHAPTER_ID_RE = re.compile(r"^ch-(\d{3,})$")
FRONTMATTER_RE = re.compile(r"\A---\n(.*?)\n---\n?", re.S)


class ProjectError(Exception):
    """项目读写相关错误。"""


# ---------- 底层原子写 ----------

def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with _WRITE_LOCK:
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(text)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise


def _atomic_write_json(path: Path, data) -> None:
    _atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ProjectError(f"文件不存在: {path}")
    except json.JSONDecodeError as e:
        raise ProjectError(f"JSON 损坏: {path}: {e}")


# ---------- frontmatter ----------

def _dump_chapter_text(meta: dict, body: str) -> str:
    lines = ["---"]
    for key in ("id", "title", "pov", "status"):
        if key in meta:
            lines.append(f"{key}: {meta[key]}")
    for key, value in meta.items():
        if key not in ("id", "title", "pov", "status"):
            lines.append(f"{key}: {value}")
    lines.append("---")
    lines.append("")
    return "\n".join(lines) + body


def _parse_chapter_text(text: str):
    m = FRONTMATTER_RE.match(text)
    if not m:
        raise ProjectError("章节缺少 frontmatter")
    meta = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            meta[key.strip()] = value.strip()
    if "id" not in meta:
        raise ProjectError("frontmatter 缺少 id")
    return meta, text[m.end():]


# ---------- 项目 ----------

def create_project(path: str | Path, title: str = "未命名小说") -> dict:
    """创建项目目录骨架; 已存在则直接打开。"""
    root = Path(path)
    project_file = root / "project.json"
    if project_file.exists():
        return open_project(root)
    for d in PROJECT_DIRS:
        (root / d).mkdir(parents=True, exist_ok=True)
    project = {
        "version": 1,
        "title": title,
        "next_chapter_no": 1,
        # 已提交章节号不可变, 见 README 增强点 5
        "immutable_chapter_nos": [],
    }
    _atomic_write_json(project_file, project)
    return project


def open_project(path: str | Path) -> dict:
    project = _read_json(Path(path) / "project.json")
    project.setdefault("next_chapter_no", 1)
    project.setdefault("immutable_chapter_nos", [])
    return project


def _chapter_path(root: Path, chapter_id: str) -> Path:
    m = CHAPTER_ID_RE.match(chapter_id)
    if not m:
        raise ProjectError(f"非法章节 id: {chapter_id}")
    return root / "chapters" / f"{int(m.group(1)):03d}.md"


# ---------- 章节 ----------

def list_chapters(path: str | Path) -> list[dict]:
    """按章节号顺序返回 [{id, title, pov, status}]。"""
    root = Path(path)
    chapters = []
    for md in sorted((root / "chapters").glob("*.md")):
        meta, _ = _parse_chapter_text(md.read_text(encoding="utf-8"))
        chapters.append({
            "id": meta["id"],
            "title": meta.get("title", ""),
            "pov": meta.get("pov", ""),
            "status": meta.get("status", "draft"),
        })
    return chapters


def create_chapter(path: str | Path, title: str, pov: str = "") -> dict:
    """分配递增章节号并写入带 frontmatter 的 Markdown 文件。"""
    root = Path(path)
    project = open_project(root)
    no = project["next_chapter_no"]
    chapter_id = f"ch-{no:03d}"
    meta = {"id": chapter_id, "title": title, "pov": pov, "status": "draft"}
    target = _chapter_path(root, chapter_id)
    if target.exists():
        raise ProjectError(f"章节文件已存在: {target}")
    _atomic_write_text(target, _dump_chapter_text(meta, ""))
    project["next_chapter_no"] = no + 1
    _atomic_write_json(root / "project.json", project)
    return {**meta, "body": ""}


def read_chapter(path: str | Path, chapter_id: str) -> dict:
    md = _chapter_path(Path(path), chapter_id)
    if not md.exists():
        raise ProjectError(f"章节不存在: {chapter_id}")
    meta, body = _parse_chapter_text(md.read_text(encoding="utf-8"))
    return {
        "id": meta["id"],
        "title": meta.get("title", ""),
        "pov": meta.get("pov", ""),
        "status": meta.get("status", "draft"),
        "body": body,
    }


def save_chapter(path: str | Path, chapter_id: str, *, title: str, pov: str,
                 status: str, body: str) -> dict:
    """保存章节; 重读后内容必须完全一致。"""
    root = Path(path)
    md = _chapter_path(root, chapter_id)
    if not md.exists():
        raise ProjectError(f"章节不存在: {chapter_id}")
    old_meta, _ = _parse_chapter_text(md.read_text(encoding="utf-8"))
    if old_meta.get("id") != chapter_id:
        raise ProjectError(f"章节 id 不一致: 文件内为 {old_meta.get('id')}")
    meta = {"id": chapter_id, "title": title, "pov": pov, "status": status}
    _atomic_write_text(md, _dump_chapter_text(meta, body))
    return {**meta, "body": body}
