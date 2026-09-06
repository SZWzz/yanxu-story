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

PROJECT_DIRS = ["canon", "chapters", "contracts", "candidates", "audits", "snapshots", "summaries"]
CHAPTER_ID_RE = re.compile(r"^ch-(\d{3,})$")
FRONTMATTER_RE = re.compile(r"\A---\n(.*?)\n---\n?", re.S)

SETUP_STATUSES = ("not_started", "in_progress", "completed", "skipped")


def _empty_setup() -> dict:
    return {
        "status": "not_started",
        "template_id": "light-novel",
        "current_step": 1,
        "draft": {
            "story_profile": {
                "genre": "",
                "tone": "",
                "pov": "",
                "premise": "",
            },
            "characters": [],
            "world_anchor": {
                "time_place": "",
                "rules": "",
                "factions": "",
                "taboos_costs": "",
            },
            "relations": [],
            "first_chapter": {
                "title": "",
                "pov": "",
                "objective": "",
                "conflict": "",
                "forbidden": "",
                "exit_state": "",
            },
        },
    }


def _merge_setup(raw: dict | None) -> dict:
    """补齐旧项目缺失的向导字段，同时保留用户已经填写的草稿。"""
    setup = _empty_setup()
    if isinstance(raw, dict):
        setup.update({key: value for key, value in raw.items() if key in setup})
        if setup.get("status") not in SETUP_STATUSES:
            setup["status"] = "not_started"
        if not isinstance(setup.get("current_step"), int) or setup["current_step"] < 1:
            setup["current_step"] = 1
        setup["current_step"] = min(setup["current_step"], 4)
        if not isinstance(setup.get("draft"), dict):
            setup["draft"] = {}
    defaults = _empty_setup()
    draft = setup["draft"]
    for key, default in defaults["draft"].items():
        if key not in draft:
            draft[key] = default
        elif isinstance(default, dict) and not isinstance(draft[key], dict):
            draft[key] = default
        elif isinstance(default, dict):
            for field, value in default.items():
                draft[key].setdefault(field, value)
    return setup


class ProjectError(Exception):
    """项目读写相关错误。"""


# ---------- 底层原子写 ----------

def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with _WRITE_LOCK:
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
        try:
            # Keep caller-provided line endings intact on Windows.  The legacy
            # importer hashes source bytes, so implicit newline translation
            # would turn CRLF into CRCRLF and make the source unverifiable.
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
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
        for directory in PROJECT_DIRS:
            (root / directory).mkdir(parents=True, exist_ok=True)
        return open_project(root)
    for d in PROJECT_DIRS:
        (root / d).mkdir(parents=True, exist_ok=True)
    project = {
        "version": 2,
        "title": title,
        "next_chapter_no": 1,
        # 已提交章节号不可变, 见 README 增强点 5
        "immutable_chapter_nos": [],
        "setup": _empty_setup(),
    }
    _atomic_write_json(project_file, project)
    return project


def open_project(path: str | Path) -> dict:
    project = _read_json(Path(path) / "project.json")
    project.setdefault("next_chapter_no", 1)
    project.setdefault("immutable_chapter_nos", [])
    project["setup"] = _merge_setup(project.get("setup"))
    return project


def save_setup(path: str | Path, *, draft: dict, status: str = "in_progress",
               template_id: str = "light-novel", current_step: int = 1,
               title: str | None = None) -> dict:
    """保存故事骨架草稿，状态只允许有限状态机中的值。"""
    if status not in SETUP_STATUSES:
        raise ProjectError(f"非法故事骨架状态: {status}")
    if not isinstance(draft, dict):
        raise ProjectError("故事骨架草稿必须是对象")
    if not isinstance(current_step, int) or not 1 <= current_step <= 4:
        raise ProjectError("故事骨架步骤必须在 1 到 4 之间")
    root = Path(path)
    project = open_project(root)
    if title is not None and title.strip():
        project["title"] = title.strip()
    setup = _merge_setup(project.get("setup"))
    setup.update({
        "status": status,
        "template_id": str(template_id or "light-novel").strip() or "light-novel",
        "current_step": current_step,
        "draft": draft,
    })
    project["setup"] = _merge_setup(setup)
    _atomic_write_json(root / "project.json", project)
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


def create_chapter(path: str | Path, title: str, pov: str = "", *,
                   objective: str = "", forbidden: str = "") -> dict:
    """分配递增章节号并写入带 frontmatter 的 Markdown 文件。"""
    root = Path(path)
    project = open_project(root)
    no = project["next_chapter_no"]
    chapter_id = f"ch-{no:03d}"
    meta = {"id": chapter_id, "title": title, "pov": pov, "status": "draft"}
    if objective.strip():
        meta["objective"] = objective.strip()
    if forbidden.strip():
        meta["forbidden"] = forbidden.strip()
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
        "objective": meta.get("objective", ""),
        "forbidden": meta.get("forbidden", ""),
        "body": body,
    }


def save_chapter(path: str | Path, chapter_id: str, *, title: str, pov: str,
                 status: str, body: str, objective: str = "",
                 forbidden: str = "") -> dict:
    """保存章节; 重读后内容必须完全一致。"""
    root = Path(path)
    md = _chapter_path(root, chapter_id)
    if not md.exists():
        raise ProjectError(f"章节不存在: {chapter_id}")
    old_meta, _ = _parse_chapter_text(md.read_text(encoding="utf-8"))
    if old_meta.get("id") != chapter_id:
        raise ProjectError(f"章节 id 不一致: 文件内为 {old_meta.get('id')}")
    meta = {"id": chapter_id, "title": title, "pov": pov, "status": status}
    if objective.strip():
        meta["objective"] = objective.strip()
    if forbidden.strip():
        meta["forbidden"] = forbidden.strip()
    _atomic_write_text(md, _dump_chapter_text(meta, body))
    return {**meta, "body": body}
