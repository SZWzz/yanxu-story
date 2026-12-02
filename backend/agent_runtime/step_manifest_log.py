"""H50-09/11：把 Step context manifest 落进项目自己的 `agent.sqlite3`（派发前可复核）。

为什么要落库：manifest 只在内存里，事后无法回答"这一步实际收到的是什么"。这里在**同一份**
项目数据库里建一张只追加的表（与 Harness 控制表同库不同表，不另建 control.db）：

    step_context_manifests(manifest_digest TEXT PRIMARY KEY, binding_id, plan_id, step_id,
                           namespace, materials_json, material_count, created_at)

主键是 manifest 摘要，重复发布同一条 manifest 不会产生第二行（幂等）。本模块只做持久化，
不含业务判定：谁在什么时候发布由 runner/调度决定。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..sqlite_support import open_writable

SCHEMA = """
CREATE TABLE IF NOT EXISTS step_context_manifests (
    manifest_digest TEXT PRIMARY KEY,
    binding_id TEXT NOT NULL,
    plan_id TEXT NOT NULL,
    step_id TEXT NOT NULL,
    namespace TEXT NOT NULL,
    material_count INTEGER NOT NULL,
    materials_json TEXT NOT NULL,
    created_at REAL NOT NULL
)
"""


class StepManifestLog:
    """按 manifest 摘要幂等追加；读取只按 binding 查。"""

    def __init__(self, database: str | Path) -> None:
        self.path = Path(database)
        connection = self._connect()
        try:
            connection.executescript(SCHEMA)
            connection.commit()
        finally:
            connection.close()

    def _connect(self) -> Any:
        # 开连接由持久层负责（`backend/sqlite_support.py`）：runtime 不自己连数据库。
        return open_writable(self.path, timeout=5.0)

    def publish(self, manifest: Any, *, created_at: float | None = None) -> str:
        digest = str(getattr(manifest, "digest", "") or "")
        if not digest.startswith("sha256:"):
            raise ValueError("a manifest must carry a sha256 digest")
        materials = [
            {
                "source_id": str(getattr(item, "source_id", "")),
                "source_digest": str(getattr(item, "source_digest", "")),
                "required": bool(getattr(item, "required", False)),
            }
            for item in getattr(manifest, "materials", ()) or ()
        ]
        connection = self._connect()
        try:
            connection.execute(
                "INSERT OR IGNORE INTO step_context_manifests"
                " (manifest_digest, binding_id, plan_id, step_id, namespace, material_count,"
                "  materials_json, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    digest,
                    str(getattr(manifest, "binding_id", "")),
                    str(getattr(manifest, "plan_id", "")),
                    str(getattr(manifest, "step_id", "")),
                    str(getattr(manifest, "namespace", "")),
                    len(materials),
                    json.dumps(materials, ensure_ascii=False, sort_keys=True),
                    float(created_at if created_at is not None else getattr(manifest, "created_at", 0.0)),
                ),
            )
            connection.commit()
        finally:
            connection.close()
        return digest

    def read(self, binding_id: str) -> list[dict[str, Any]]:
        connection = self._connect()
        try:
            rows = connection.execute(
                "SELECT manifest_digest, binding_id, plan_id, step_id, namespace, material_count,"
                " materials_json, created_at FROM step_context_manifests WHERE binding_id = ?"
                " ORDER BY created_at",
                (binding_id,),
            ).fetchall()
        finally:
            connection.close()
        return [
            {
                "manifest_digest": row[0],
                "binding_id": row[1],
                "plan_id": row[2],
                "step_id": row[3],
                "namespace": row[4],
                "material_count": row[5],
                "materials": json.loads(row[6]),
                "created_at": row[7],
            }
            for row in rows
        ]


async def assemble_and_publish(assembler: Any, log: StepManifestLog, **kwargs: Any) -> Any:
    """组装成功才发布：拒绝（`StepContextRefused`）时库里一条都没有。"""

    manifest = await assembler.assemble(**kwargs)
    log.publish(manifest)
    return manifest


__all__ = ["StepManifestLog", "assemble_and_publish"]
