"""本地工作区健康检查。

它只读项目文件，不重建索引、不修复数据，方便 UI 在执行智能任务前给出清晰诊断。
"""
from __future__ import annotations

import json
from pathlib import Path

from .project_store import PROJECT_DIRS, ProjectError, _parse_chapter_text


def _check(key: str, label: str, ok: bool, detail: str) -> dict:
    return {"key": key, "label": label, "ok": ok, "detail": detail}


def check(root) -> dict:
    root = Path(root)
    checks = []
    project_file = root / "project.json"
    if not project_file.exists():
        checks.append(_check("project", "项目文件", False, "缺少 project.json"))
    else:
        try:
            data = json.loads(project_file.read_text(encoding="utf-8"))
            valid = isinstance(data, dict) and bool(data.get("title") is not None)
            checks.append(_check(
                "project", "项目文件", valid,
                "project.json 可读取" if valid else "project.json 必须是 JSON 对象"))
        except (OSError, json.JSONDecodeError) as exc:
            checks.append(_check("project", "项目文件", False, f"读取失败：{exc}"))

    for directory in PROJECT_DIRS:
        path = root / directory
        checks.append(_check(
            f"dir:{directory}", f"目录 {directory}", path.is_dir(),
            "目录正常" if path.is_dir() else "目录缺失"))

    canon = root / "canon"
    for path in sorted(canon.glob("*.json")) if canon.is_dir() else []:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            valid = isinstance(data, dict)
            detail = "JSON 可读取" if valid else "必须是 JSON 对象"
        except (OSError, json.JSONDecodeError) as exc:
            valid, detail = False, f"读取失败：{exc}"
        checks.append(_check(f"canon:{path.name}", f"正典 {path.name}", valid, detail))

    chapters = root / "chapters"
    chapter_count = 0
    for path in sorted(chapters.glob("*.md")) if chapters.is_dir() else []:
        chapter_count += 1
        try:
            _parse_chapter_text(path.read_text(encoding="utf-8"))
            valid, detail = True, "章节格式正常"
        except (OSError, ProjectError) as exc:
            valid, detail = False, str(exc)
        checks.append(_check(f"chapter:{path.name}", f"章节 {path.name}", valid, detail))

    return {
        "ok": all(item["ok"] for item in checks),
        "chapter_count": chapter_count,
        "checks": checks,
    }
