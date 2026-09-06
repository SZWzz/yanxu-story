"""正典提交、快照与回滚。

快照 = snapshots/snap-NNN/ 整目录拷贝 (chapters/canon/contracts) + manifest.json
(manifest 含各文件 SHA-256、契约哈希、审查结果摘要) (增强点 3)。
回滚不删除任何快照, 只恢复工作区并移动 project.json 的 head_snapshot 指针。
"""
from __future__ import annotations

import hashlib
import shutil
import time
import zipfile
from pathlib import Path

from . import story_index as si
from .project_store import ProjectError, _atomic_write_json, _read_json

SNAPSHOT_DIRS = ("chapters", "canon", "contracts", "summaries")


class CommitError(ProjectError):
    pass


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _hash_tree(root: Path) -> dict:
    out = {}
    for d in SNAPSHOT_DIRS:
        base = root / d
        if not base.exists():
            continue
        for f in sorted(base.rglob("*")):
            if f.is_file():
                # Manifests are portable project data; never serialize the
                # host OS path separator into a snapshot key.
                out[f.relative_to(root).as_posix()] = _sha256(f)
    return out


def _next_snapshot_no(root: Path) -> int:
    project = _read_json(root / "project.json")
    no = project.get("next_snapshot_no", 1)
    project["next_snapshot_no"] = no + 1
    _atomic_write_json(root / "project.json", project)
    return no


def list_snapshots(root) -> list:
    root = Path(root)
    out = []
    snaps = root / "snapshots"
    if snaps.exists():
        for d in sorted(snaps.glob("snap-*")):
            mf = d / "manifest.json"
            if mf.exists():
                m = _read_json(mf)
                out.append({"id": d.name, "created_at": m.get("created_at"),
                            "chapter_id": m.get("chapter_id"),
                            "files": len(m.get("file_hashes", {}))})
    return out


def commit(root, *, chapter_id: str, audit_report: dict | None = None) -> dict:
    """提交: 不可变快照 + proposed 事实提升 canon + 章节号锁定。"""
    root = Path(root)
    no = _next_snapshot_no(root)
    snap_id = f"snap-{no:03d}"
    snap_dir = root / "snapshots" / snap_id
    snap_dir.mkdir(parents=True)

    file_hashes = _hash_tree(root)
    for d in SNAPSHOT_DIRS:
        src = root / d
        if src.exists():
            shutil.copytree(src, snap_dir / d)

    # 契约哈希
    contracts = {}
    for ct in (root / "contracts").glob("ct-*.json"):
        contracts[ct.stem] = _sha256(ct)

    promoted = si.promote_facts(root)
    # 提升后 canon 变化, 重新拷贝 canon 并补哈希
    if promoted:
        shutil.rmtree(snap_dir / "canon")
        shutil.copytree(root / "canon", snap_dir / "canon")
        file_hashes = _hash_tree(root)

    manifest = {
        "id": snap_id,
        "created_at": int(time.time()),
        "chapter_id": chapter_id,
        "file_hashes": file_hashes,
        "contract_hashes": contracts,
        "audit": {
            "findings": len(audit_report.get("findings", [])) if audit_report else None,
            "suppressed": audit_report.get("suppressed") if audit_report else None,
            "demo": audit_report.get("demo") if audit_report else None,
        },
        "promoted_facts": promoted,
    }
    _atomic_write_json(snap_dir / "manifest.json", manifest)

    # 更新项目指针与不可变章节号
    project = _read_json(root / "project.json")
    project["head_snapshot"] = snap_id
    chapter_no = int(chapter_id.split("-")[1])
    if chapter_no not in project["immutable_chapter_nos"]:
        project["immutable_chapter_nos"].append(chapter_no)
        project["immutable_chapter_nos"].sort()
    _atomic_write_json(root / "project.json", project)
    return manifest


def rollback(root, *, snapshot_id: str) -> dict:
    """回滚: 恢复快照内容到工作区, 快照本身不动。"""
    root = Path(root)
    snap_dir = root / "snapshots" / snapshot_id
    if not (snap_dir / "manifest.json").exists():
        raise CommitError(f"快照不存在: {snapshot_id}")
    for d in SNAPSHOT_DIRS:
        src = snap_dir / d
        dst = root / d
        if dst.exists():
            shutil.rmtree(dst)
        if src.exists():
            shutil.copytree(src, dst)
    project = _read_json(root / "project.json")
    project["head_snapshot"] = snapshot_id
    _atomic_write_json(root / "project.json", project)
    return {"rolled_back_to": snapshot_id, "snapshots_kept": len(list_snapshots(root))}


def export_zip(root) -> dict:
    """Markdown/JSON 完整导出: 正文 + 正典 + 契约 + 快照清单。"""
    root = Path(root)
    ts = time.strftime("%Y%m%d-%H%M%S")
    target = root / f"export-{ts}.zip"
    include = ("project.json", "chapters", "canon", "contracts", "summaries", "audits/latest.json")
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for item in include:
            p = root / item
            if p.is_file():
                z.write(p, item)
            elif p.is_dir():
                for f in sorted(p.rglob("*")):
                    if f.is_file():
                        z.write(f, f.relative_to(root).as_posix())
    return {"path": str(target), "files": len(zipfile.ZipFile(target).namelist())}
