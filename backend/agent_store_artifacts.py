"""Reviewable agent artifacts, recovery candidates and scoped tool-output grants."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
import sqlite3
import uuid
from typing import Any, Mapping

from .agent_plot_prose import plot_artifact_prose
from .agent_store_attempts import MAX_ASSISTANT_TEXT_CHARS
from .agent_store_util import AgentConflict, _json

# A staged answer is stored next to the turn, so it takes the same ceiling as the
# assistant text it came from; a *revision* is author-typed and takes the same limit
# rather than a silent second, larger one.
MAX_ARTIFACT_CONTENT_CHARS = MAX_ASSISTANT_TEXT_CHARS
ARTIFACT_STATUSES = {"staged", "superseded", "applied", "discarded"}
ARTIFACT_EDITABLE_STATUSES = {"staged"}
ARTIFACT_ID_PREFIX = "agent_artifact_"

# A kind is a machine token the workflow chooses (`draft`, `outline`, `audit`), not free
# text: the UI maps it to a label and a target binding, so a stray kind would render as
# an unlabeled object nobody can apply.
_ARTIFACT_KIND_RE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_ARTIFACT_SELECT_SQL = """SELECT artifact.rowid AS rowid, artifact.*,
    NULL AS task_id, NULL AS item_id
    FROM agent_v2_artifacts AS artifact"""
# A page can hold 100 artifacts. Do not load full draft bodies for the picker.
_ARTIFACT_SUMMARY_SQL = """SELECT artifact.rowid AS rowid,
    artifact_id, project_id, session_id, turn_id, attempt_id, kind, title,
    artifact_version, target_document_id, target_chapter_id, base_fingerprint,
    content_sha256, content_chars, source_manifest_json, applied_result_json,
    status, incomplete, applied_operation_id, created_at, updated_at, parent_artifact_id,
    NULL AS task_id, NULL AS item_id
    FROM agent_v2_artifacts AS artifact"""


def _encode_artifact_cursor(rowid: int) -> str:
    return base64.urlsafe_b64encode(str(int(rowid)).encode("ascii")).decode("ascii").rstrip("=")


def _decode_artifact_cursor(cursor: str) -> int:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        return int(base64.urlsafe_b64decode(padded.encode("ascii")).decode("ascii"))
    except (ValueError, UnicodeDecodeError, binascii.Error) as exc:
        raise ValueError("invalid artifact cursor") from exc


def _optional_text(value: Any, limit: int) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if len(text) > limit:
        raise ValueError(f"value exceeds {limit} characters")
    return text


def _artifact_title(body: str) -> str:
    """The first non-empty line, unless it is markdown noise — then the kind stands."""
    for line in str(body or "").splitlines():
        stripped = line.strip().lstrip("#>-* ").strip()
        if stripped:
            return stripped[:60]
    return ""


def reviewed_plot_title(artifact: Mapping[str, Any], prose: str) -> str:
    """Replace a title auto-derived from a delivery preface, preserving author titles."""
    if artifact["title"] == _artifact_title(artifact["content"]):
        return _artifact_title(prose)
    return artifact["title"]


class AgentArtifactStoreMixin:
    """Persist staged author-facing content separately from private tool outputs."""

    def _continue_recovery_candidate_connection(
        self,
        connection: sqlite3.Connection,
        *,
        artifact_id: str,
        session_id: str,
        request_id: str,
        turn_id: str,
        created_at: str,
    ) -> dict[str, Any]:
        row = connection.execute(
            "SELECT * FROM agent_v2_artifacts WHERE project_id = ? AND artifact_id = ?",
            (self.project_id, artifact_id),
        ).fetchone()
        if row is None or str(row["session_id"]) != session_id:
            raise KeyError("recovery candidate not found")
        current = self._artifact_dict(row)
        if not bool(current.get("incomplete")):
            raise AgentConflict("artifact is not an incomplete recovery candidate")
        manifest = current.get("source_manifest")
        manifest = dict(manifest) if isinstance(manifest, Mapping) else {}
        recovery = manifest.get("recovery")
        recovery = dict(recovery) if isinstance(recovery, Mapping) else {}
        resolution = str(recovery.get("resolution_state") or "open")
        if resolution != "open":
            raise AgentConflict("recovery candidate is no longer open")
        recovery.update(
            {
                "resolution_state": "continued",
                "continued_request_id": request_id,
                "continued_turn_id": turn_id,
            }
        )
        manifest["recovery"] = recovery
        cursor = connection.execute(
            "UPDATE agent_v2_artifacts SET source_manifest_json = ?, artifact_version = artifact_version + 1, "
            "updated_at = ? WHERE project_id = ? AND artifact_id = ? AND artifact_version = ? AND incomplete = 1",
            (
                json.dumps(manifest, ensure_ascii=False, separators=(",", ":")),
                created_at,
                self.project_id,
                artifact_id,
                int(current["artifact_version"]),
            ),
        )
        if cursor.rowcount != 1:
            raise AgentConflict("recovery candidate changed while it was being continued")
        event = self._append_event_connection(
            connection,
            session_id,
            turn_id=str(current["turn_id"]),
            run_id="",
            attempt_id=str(current["attempt_id"]),
            event_type="recovery_candidate_continued",
            status="continued",
            payload={
                "artifact_id": artifact_id,
                "artifact_version": int(current["artifact_version"]) + 1,
                "continued_turn_id": turn_id,
                "content_sha256": str(current["content_sha256"]),
            },
            created_at=created_at,
        )
        return self._event_row(event)

    @staticmethod
    def _recovery_candidate_spec(turn: sqlite3.Row, *, failure_code: str) -> dict[str, Any] | None:
        context = _json(turn["context_json"], {})
        context = context if isinstance(context, Mapping) else {}
        # New ordinary-chat turns persist an explicit null to distinguish "no draft
        # artifact was intended" from older turn rows that predate this marker.
        if "recovery_artifact_spec" in context and context.get("recovery_artifact_spec") is None:
            return None
        raw_snapshot = context.get("recovery_source_snapshot")
        raw_snapshot = raw_snapshot if isinstance(raw_snapshot, Mapping) else {}
        raw_schema_version = raw_snapshot.get("schema_version")
        source_snapshot: dict[str, Any] = {
            "schema_version": raw_schema_version
            if isinstance(raw_schema_version, int) and not isinstance(raw_schema_version, bool)
            else 1,
            "availability": str(raw_snapshot.get("availability") or "captured")[:20]
            if raw_snapshot
            else "unavailable",
        }
        for key, limit in (
            ("chapter_id", 128),
            ("chapter_revision_id", 128),
            ("chapter_content_hash", 128),
            ("target_chapter_id", 128),
            ("target_document_id", 128),
            ("base_fingerprint", 128),
            ("context_preparation_id", 128),
            ("context_fingerprint", 128),
            ("source_versions_fingerprint", 128),
        ):
            value = raw_snapshot.get(key)
            if value is not None and str(value).strip():
                source_snapshot[key] = str(value).strip()[:limit]
        count = raw_snapshot.get("source_version_count")
        if isinstance(count, int) and not isinstance(count, bool) and count >= 0:
            source_snapshot["source_version_count"] = count

        raw_spec = context.get("recovery_artifact_spec") or raw_snapshot.get("artifact_spec")
        raw_spec = raw_spec if isinstance(raw_spec, Mapping) else {}
        kind = str(raw_spec.get("kind") or "assistant_answer").strip()
        if not _ARTIFACT_KIND_RE.fullmatch(kind):
            kind = "assistant_answer"
        spec: dict[str, Any] = {"kind": kind}
        for key in ("target_document_id", "target_chapter_id", "base_fingerprint"):
            value = raw_spec.get(key)
            if value is not None and str(value).strip():
                spec[key] = str(value).strip()[:128]
        raw_manifest = raw_spec.get("source_manifest")
        raw_manifest = raw_manifest if isinstance(raw_manifest, Mapping) else {}
        manifest: dict[str, Any] = {}
        if raw_manifest.get("source") is not None:
            manifest["source"] = str(raw_manifest.get("source") or "")[:40]
        if raw_manifest.get("path") is not None:
            manifest["path"] = str(raw_manifest.get("path") or "")[:512]
        for key in ("start", "end"):
            value = raw_manifest.get(key)
            if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                manifest[key] = value
        if raw_manifest.get("chapter_id") is not None:
            manifest["chapter_id"] = str(raw_manifest.get("chapter_id") or "")[:128]
        if not spec.get("target_chapter_id") and turn["chapter_id"]:
            spec["target_chapter_id"] = str(turn["chapter_id"])[:128]
        if not manifest:
            manifest["source"] = "recovery"
        manifest["recovery"] = {
            "failure_code": str(failure_code or "service_restarted")[:80],
            "resolution_state": "open",
            "source_snapshot": source_snapshot,
        }
        spec["source_manifest"] = manifest
        return spec

    # ── 成果（artifact）：T15 的暂存、查询与修订 ─────────────────────────────

    @staticmethod
    def _artifact_dict(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item.pop("rowid", None)
        item["source_manifest"] = _json(item.pop("source_manifest_json", "{}"), {})
        item["applied_result"] = _json(item.pop("applied_result_json", "{}"), {})
        if "content_text" in item:
            item["content"] = item.pop("content_text")
        item["incomplete"] = bool(item.get("incomplete"))
        # Where the bytes are and which bytes they are: T16 reads through this ref and
        # must be able to prove the body it applies is the one the author reviewed.
        item["content_ref"] = f"sha256:{item['content_sha256']}"
        # `applicable` is derived, never stored: a discarded or superseded object must
        # not stay applicable because some column still says staged, and text with no
        # bound target has nothing to be applied *to*.
        item["applicable"] = (
            item["status"] == "staged"
            and not item["incomplete"]
            and bool(item["target_document_id"] or item["target_chapter_id"])
        )
        return item

    def _stage_artifact_connection(
        self,
        connection: sqlite3.Connection,
        *,
        session_id: str,
        turn_id: str,
        attempt_id: str,
        run_id: str,
        content: str,
        spec: Mapping[str, Any],
        created_at: str,
        incomplete: bool = False,
        event_type: str = "artifact_staged",
    ) -> tuple[dict[str, Any], sqlite3.Row]:
        body = str(content or "")
        if len(body) > MAX_ARTIFACT_CONTENT_CHARS:
            raise ValueError("artifact content exceeds the Agent response limit")
        kind = str(spec.get("kind") or "").strip()
        if not _ARTIFACT_KIND_RE.match(kind):
            raise ValueError("artifact kind must be a lowercase token")
        artifact_id = f"{ARTIFACT_ID_PREFIX}{uuid.uuid4().hex}"
        digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
        title = _optional_text(spec.get("title"), 200) or _artifact_title(body)
        target_document_id = _optional_text(spec.get("target_document_id"), 128)
        target_chapter_id = _optional_text(spec.get("target_chapter_id"), 128)
        base_fingerprint = _optional_text(spec.get("base_fingerprint"), 128)
        manifest = spec.get("source_manifest") if isinstance(spec.get("source_manifest"), Mapping) else {}
        if not body.strip():
            raise ValueError("artifact content is empty")
        if incomplete and isinstance(manifest.get("recovery"), Mapping):
            self._prune_recovery_candidate_history_connection(
                connection, created_at=created_at
            )
        # Only target-bound work supersedes: two plain answers in one session are both
        # things the author asked for, and hiding the older one would lose a real answer.
        if target_document_id or target_chapter_id:
            connection.execute(
                "UPDATE agent_v2_artifacts SET status = 'superseded', updated_at = ? "
                "WHERE project_id = ? AND session_id = ? AND kind = ? AND status = 'staged' "
                "AND COALESCE(target_document_id, '') = ? AND COALESCE(target_chapter_id, '') = ? "
                "AND incomplete = 0",
                (
                    created_at,
                    self.project_id,
                    session_id,
                    kind,
                    target_document_id or "",
                    target_chapter_id or "",
                ),
            )
        connection.execute(
            """
            INSERT INTO agent_v2_artifacts (
                artifact_id, project_id, session_id, turn_id, attempt_id, kind, title,
                artifact_version, target_document_id, target_chapter_id, base_fingerprint,
                content_text, content_sha256, content_chars, source_manifest_json, status,
                incomplete, applied_operation_id, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, 'staged', ?, NULL, ?, ?)
            """,
            (
                artifact_id, self.project_id, session_id, turn_id, attempt_id, kind, title,
                target_document_id, target_chapter_id, base_fingerprint,
                body, digest, len(body),
                json.dumps(dict(manifest or {}), ensure_ascii=False, separators=(",", ":")),
                1 if incomplete else 0, created_at, created_at,
            ),
        )
        stored = self._get_artifact_connection(connection, artifact_id)
        event = self._append_event_connection(
            connection,
            session_id,
            turn_id=turn_id,
            run_id=run_id,
            attempt_id=attempt_id,
            event_type=event_type,
            status="running",
            payload={
                "artifact_id": artifact_id,
                "kind": kind,
                "title": title,
                "artifact_version": 1,
                "status": "staged",
                "incomplete": bool(incomplete),
                "content_chars": len(body),
                "content_sha256": digest,
            },
            created_at=created_at,
        )
        return self._artifact_dict(stored), event

    def stage_plan_step_output(
        self,
        *,
        session_id: str,
        plan_id: str,
        step_id: str,
        binding_id: str,
        run_id: str,
        content: str,
        title: str,
        kind: str = "plan_step_output",
        source_manifest: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """HUP-06：把一次 Plan Step 的终稿存成**作者可读**的待审产物。

        复用已有的 artifact 存储与 `artifact_staged` 事件；产物的 owner 是一个
        `planstep_*` 执行回合（同一个 binding 固定同一个 turn id），所以
        `GET /agent/sessions/{session}/artifacts` 能直接读到，而不需要第二套产物 API。
        产物仍是 `staged`，不会被当成正典写入，也不会被"生成结束"冒充成已采用。
        """

        body = str(content or "")
        if not body.strip():
            raise ValueError("a plan step output needs non-empty content")
        digest_id = hashlib.sha256(str(binding_id).encode("utf-8")).hexdigest()[:24]
        turn_id = f"planstep_{digest_id}"
        request_id = f"plan:{plan_id}:{step_id}:{binding_id}"
        created_at = self._store_now()
        spec = {
            "kind": kind,
            "title": title,
            "source_manifest": dict(source_manifest or {}),
        }
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                """SELECT * FROM agent_v2_artifacts
                WHERE project_id = ? AND turn_id = ? AND kind = ? ORDER BY created_at DESC LIMIT 1""",
                (self.project_id, turn_id, spec["kind"]),
            ).fetchone()
            if existing is not None:
                # 同一个 binding 只有一份产物：恢复重放读回已提交的那一份，不再造第二份。
                return self._artifact_dict(existing)
            if connection.execute(
                "SELECT 1 FROM agent_v2_turns WHERE id = ? AND project_id = ?",
                (turn_id, self.project_id),
            ).fetchone() is None:
                connection.execute(
                    """INSERT INTO agent_v2_turns (
                        id, session_id, project_id, request_id, prompt, context_json,
                        provider, model, status, assistant_text, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, '{}', '', '', 'succeeded', ?, ?, ?)""",
                    (
                        turn_id,
                        session_id,
                        self.project_id,
                        request_id,
                        title,
                        body,
                        created_at,
                        created_at,
                    ),
                )
            stored, _event = self._stage_artifact_connection(
                connection,
                session_id=session_id,
                turn_id=turn_id,
                attempt_id="",
                run_id=run_id,
                content=body,
                spec=spec,
                created_at=created_at,
            )
            return stored

    def _get_artifact_connection(
        self, connection: sqlite3.Connection, artifact_id: str
    ) -> sqlite3.Row | None:
        return connection.execute(
            _ARTIFACT_SELECT_SQL + " WHERE artifact.project_id = ? AND artifact.artifact_id = ?",
            (self.project_id, artifact_id),
        ).fetchone()

    def get_artifact(self, artifact_id: str, *, session_id: str | None = None) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = self._get_artifact_connection(connection, artifact_id)
            if row is None:
                return None
            stored = self._artifact_dict(row)
            if session_id is not None and stored["session_id"] != session_id:
                # Answer exactly as a row that never existed would: a session id must
                # not become a way to probe whether another session holds a given id.
                return None
            return stored

    def list_artifact_revision_history(self, artifact_id: str, *, limit: int = 100) -> dict[str, Any]:
        """Return a bounded audit trail of artifact versions without old bodies."""
        size = max(1, min(int(limit), 100))
        with self._connect() as connection:
            artifact = connection.execute(
                "SELECT session_id, turn_id FROM agent_v2_artifacts "
                "WHERE project_id = ? AND artifact_id = ?",
                (self.project_id, artifact_id),
            ).fetchone()
            if artifact is None:
                raise KeyError("artifact not found")
            rows = connection.execute(
                """SELECT sequence, type, status, payload_json, created_at
                FROM agent_v2_events
                WHERE project_id = ? AND session_id = ? AND turn_id = ?
                  AND type IN ('artifact_staged', 'artifact_revised', 'artifact_applied')
                  AND json_valid(payload_json)
                  AND json_extract(payload_json, '$.artifact_id') = ?
                ORDER BY sequence DESC LIMIT ?""",
                (
                    self.project_id,
                    str(artifact["session_id"]),
                    str(artifact["turn_id"]),
                    artifact_id,
                    size + 1,
                ),
            ).fetchall()
        truncated = len(rows) > size
        events: list[dict[str, Any]] = []
        for row in reversed(rows[:size]):
            payload = _json(row["payload_json"], {})
            if not isinstance(payload, Mapping):
                continue
            events.append(
                {
                    "sequence": int(row["sequence"]),
                    "type": str(row["type"]),
                    "artifact_version": int(payload.get("artifact_version") or 0),
                    "status": str(payload.get("status") or row["status"] or ""),
                    "content_sha256": str(payload.get("content_sha256") or "") or None,
                    "content_chars": payload.get("content_chars")
                    if isinstance(payload.get("content_chars"), int)
                    else None,
                    "parent_artifact_id": str(payload.get("parent_artifact_id") or "") or None,
                    "created_at": str(row["created_at"]),
                }
            )
        return {"revision_history": events, "revision_history_truncated": truncated}

    def put_tool_output(
        self,
        *,
        session_id: str,
        content: bytes,
        media_type: str = "text/plain",
        source_call_id: str = "",
        source_tool_name: str = "",
        turn_id: str = "",
        child: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """C4：把一份工具结果**原文**按内容寻址存下来（同会话同内容只存一份）。

        内容寻址是包的硬要求（引用必须是 `sha256:…`）：同一份字节在同会话里重复存不会产生第二行，
        于是同一个 ref 永远指向同一份内容。返回形状与包的 `ArtifactRef` 字段一一对应。

        RB02：同一次事务里记一条**签发/授权** owner：父侧（`child=None`）记 `session`，孩子侧记
        `child` + child run / attempt / call / 工具名 / 范围指纹 / 来源版本。原文与授权要么都落、
        要么都不落 —— 不能出现"有引用却没有签发记录"的中间态。
        """

        payload = bytes(content)
        digest = hashlib.sha256(payload).hexdigest()
        artifact_id = f"sha256:{digest}"
        text_length = len(payload.decode("utf-8", errors="replace"))
        child_scope = dict(child or {})
        owner_kind = "child" if child_scope else "session"
        owner_id = str(child_scope.get("child_run_id") or "") if child_scope else str(session_id)
        moment = self._store_now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """INSERT OR IGNORE INTO agent_v2_tool_outputs(
                       artifact_id, project_id, session_id, turn_id, content, media_type,
                       content_sha256, byte_length, char_length, source_call_id, source_tool_name, created_at)
                   VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    artifact_id,
                    self.project_id,
                    str(session_id),
                    str(turn_id or ""),
                    payload,
                    str(media_type or "text/plain"),
                    digest,
                    len(payload),
                    text_length,
                    str(source_call_id or ""),
                    str(source_tool_name or ""),
                    moment,
                ),
            )
            connection.execute(
                """INSERT OR IGNORE INTO agent_v2_child_artifact_grants(
                       project_id, session_id, artifact_id, owner_kind, owner_id, child_run_id,
                       attempt_id, call_id, tool_name, scope_fingerprint, source_version,
                       char_length, created_at)
                   VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    self.project_id,
                    str(session_id),
                    artifact_id,
                    owner_kind,
                    owner_id,
                    str(child_scope.get("child_run_id") or ""),
                    str(child_scope.get("attempt_id") or ""),
                    str(child_scope.get("call_id") or source_call_id or ""),
                    str(child_scope.get("tool_name") or source_tool_name or ""),
                    str(child_scope.get("scope_fingerprint") or ""),
                    str(child_scope.get("source_version") or ""),
                    text_length,
                    moment,
                ),
            )
        return {
            "artifact_id": artifact_id,
            "byte_length": len(payload),
            "char_length": text_length,
            "media_type": str(media_type or "text/plain"),
            "source_call_id": str(source_call_id or ""),
            "source_tool_name": str(source_tool_name or ""),
        }

    def resolve_tool_output_grant(
        self,
        session_id: str,
        artifact_id: str,
        *,
        child_run_id: str = "",
        scope_fingerprint: str = "",
    ) -> dict[str, Any] | None:
        """这条引用在**这次的读主体**下是不是签发过的（RB02 的唯一授权判定）。

        读主体的种类只有两种，而且区分是结构性的：

        * 孩子（`child_run_id` 非空）：必须有一条属于**这一个孩子**的 `child` 签发记录，且记录的
          范围指纹与孩子**当前**的持久范围指纹一致（POV 收窄/换版本后旧引用失效）；
        * 父/会话（`child_run_id` 为空）：必须有一条 `session` 签发记录 —— 同一 session 里有这条
          字节不等于父任务可以读它。

        返回签发记录（含来源 attempt/call/tool/版本），或 `None`。
        """

        with self._connect() as connection:
            row = connection.execute(
                """SELECT * FROM agent_v2_child_artifact_grants
                WHERE project_id = ? AND session_id = ? AND artifact_id = ?
                  AND owner_kind = ? AND owner_id = ?""",
                (
                    self.project_id,
                    str(session_id),
                    str(artifact_id),
                    "child" if str(child_run_id or "") else "session",
                    str(child_run_id or session_id),
                ),
            ).fetchone()
        if row is None:
            return None
        grant = dict(row)
        if str(child_run_id or ""):
            current = str((self.get_child_run(str(child_run_id)) or {}).get("scope_fingerprint") or "")
            recorded = str(grant.get("scope_fingerprint") or "")
            # 范围变了，旧引用就不再可信：宁可让模型收到"读不到"，也不拿旧范围的结果给新范围作证。
            if recorded and current and recorded != current:
                return None
        return grant

    def tool_output_from_turn(self, session_id: str, turn_id: str, artifact_id: str) -> bool:
        """Narrow artifact reads in a scoped book turn. The regular owner grant is still required."""
        with self._connect() as connection:
            return connection.execute(
                "SELECT 1 FROM agent_v2_tool_outputs WHERE project_id=? AND session_id=? AND turn_id=? AND artifact_id=?",
                (self.project_id, session_id, turn_id, artifact_id),
            ).fetchone() is not None

    def get_tool_output(
        self, session_id: str, artifact_id: str, *, child_run_id: str = "", scope_fingerprint: str = ""
    ) -> bytes | None:
        """C4：读回原文；**先过授权**，再按项目与会话隔离（跨项目/跨会话/未授权都是"不存在"）。"""

        if self.resolve_tool_output_grant(
            session_id, artifact_id, child_run_id=child_run_id, scope_fingerprint=scope_fingerprint
        ) is None:
            return None
        with self._connect() as connection:
            row = connection.execute(
                "SELECT content FROM agent_v2_tool_outputs "
                "WHERE project_id = ? AND session_id = ? AND artifact_id = ?",
                (self.project_id, str(session_id), str(artifact_id)),
            ).fetchone()
        if row is None:
            return None
        return bytes(row[0])

    def holds_tool_output(
        self, session_id: str, artifact_id: str, *, child_run_id: str = "", scope_fingerprint: str = ""
    ) -> bool:
        """C4：`get_tool_output` 会不会读出内容（便宜的那一半）——同样先过授权。"""

        if self.resolve_tool_output_grant(
            session_id, artifact_id, child_run_id=child_run_id, scope_fingerprint=scope_fingerprint
        ) is None:
            return False
        with self._connect() as connection:
            row = connection.execute(
                "SELECT 1 FROM agent_v2_tool_outputs "
                "WHERE project_id = ? AND session_id = ? AND artifact_id = ?",
                (self.project_id, str(session_id), str(artifact_id)),
            ).fetchone()
        return row is not None

    def list_artifacts(
        self,
        session_id: str,
        *,
        limit: int = 20,
        cursor: str | None = None,
        kind: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        """Summaries only, in the order the author produced them."""
        size = max(1, min(int(limit), 100))
        if status is not None and status not in ARTIFACT_STATUSES:
            raise ValueError("invalid artifact status")
        after = _decode_artifact_cursor(cursor) if cursor else 0
        clauses = ["artifact.project_id = ?", "artifact.session_id = ?", "artifact.rowid > ?"]
        params: list[Any] = [self.project_id, session_id, after]
        if kind:
            clauses.append("kind = ?")
            params.append(kind)
        if status:
            clauses.append("status = ?")
            params.append(status)
        return self._artifact_page(clauses, params, size=size, newest_first=False)

    def list_project_artifacts(self, *, limit: int = 100, cursor: str | None = None) -> dict[str, Any]:
        """Recent summaries for author-picked lineage sources within this project."""
        size = max(1, min(int(limit), 100))
        before = _decode_artifact_cursor(cursor) if cursor else None
        clauses = ["artifact.project_id = ?"]
        params: list[Any] = [self.project_id]
        if before is not None:
            clauses.append("artifact.rowid < ?")
            params.append(before)
        return self._artifact_page(clauses, params, size=size, newest_first=True)

    def _artifact_page(
        self, clauses: list[str], params: list[Any], *, size: int, newest_first: bool,
    ) -> dict[str, Any]:
        order = "DESC" if newest_first else "ASC"
        with self._connect() as connection:
            rows = connection.execute(
                _ARTIFACT_SUMMARY_SQL + " WHERE " + " AND ".join(clauses)
                + f" ORDER BY artifact.rowid {order} LIMIT ?",
                (*params, size + 1),
            ).fetchall()
        page = rows[:size]
        has_more = len(rows) > size
        return {
            "artifacts": [self._artifact_dict(row) for row in page],
            "next_cursor": _encode_artifact_cursor(int(page[-1]["rowid"])) if has_more else None,
            "has_more": has_more,
        }

    def mark_artifact_applied(
        self,
        artifact_id: str,
        *,
        operation_id: str,
        expected_artifact_version: int,
        result: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Record that the reviewed bytes reached the workspace, and say so durably.

        Only this method and the apply path can move a row to `applied`; a PATCH cannot
        claim a write that never happened.
        """
        now = self._store_now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = self._get_artifact_connection(connection, artifact_id)
            if row is None:
                raise KeyError("artifact not found")
            current = self._artifact_dict(row)
            if int(expected_artifact_version) != int(current["artifact_version"]):
                raise AgentConflict("artifact version changed under the apply")
            if current["status"] != "staged":
                raise AgentConflict(f"artifact is {current['status']}, not staged")
            connection.execute(
                "UPDATE agent_v2_artifacts SET status = 'applied', applied_operation_id = ?, "
                "applied_result_json = ?, "
                "target_document_id = COALESCE(?, target_document_id), updated_at = ? "
                "WHERE project_id = ? AND artifact_id = ?",
                (
                    operation_id,
                    json.dumps(
                        {
                            key: result[key]
                            for key in (
                                "operation_id", "document_id", "path", "content_fingerprint",
                                "chapter_id", "chapter_revision_id", "status", "replayed",
                            )
                            if key in result
                        },
                        ensure_ascii=False,
                        separators=(",", ":"),
                    ),
                    result.get("document_id"),
                    now,
                    self.project_id,
                    artifact_id,
                ),
            )
            updated = self._get_artifact_connection(connection, artifact_id)
            event = self._append_event_connection(
                connection,
                str(updated["session_id"]),
                turn_id=str(updated["turn_id"]),
                run_id=str(result.get("run_id") or ""),
                attempt_id=str(updated["attempt_id"]),
                event_type="artifact_applied",
                status="succeeded",
                payload={
                    "artifact_id": artifact_id,
                    "artifact_version": int(updated["artifact_version"]),
                    "operation_id": operation_id,
                    "path": str(result.get("path") or ""),
                    "document_id": result.get("document_id"),
                    "content_sha256": updated["content_sha256"],
                    "replayed": bool(result.get("replayed")),
                },
                created_at=now,
            )
        applied = self._artifact_dict(updated)
        applied["events"] = [self._event_row(event)]
        return applied

    def revise_artifact(
        self,
        artifact_id: str,
        *,
        expected_artifact_version: int,
        patch: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Author-side revision of a staged object, guarded by its own version.

        Re-binding the target or the base fingerprint is what makes an earlier approval
        stop covering this text; T16 re-reads the bytes it is about to write.
        """
        fields = {
            "title", "content", "kind", "target_document_id", "target_chapter_id",
            "base_fingerprint", "source_manifest", "status", "parent_artifact_id",
        }
        unknown = set(patch) - fields
        if unknown:
            raise ValueError(f"unsupported artifact fields: {sorted(unknown)}")
        if not patch:
            raise ValueError("nothing to change")
        status = patch.get("status")
        # `staged` and `discarded` are the only states an author may put a candidate
        # into: `superseded` is the store's own judgement about which version of a
        # target stands, and `applied` may only be written by the path that actually
        # changed the file — otherwise the UI could report a write that never happened.
        if status is not None and status not in {"staged", "discarded"}:
            raise ValueError("invalid artifact status")
        if "content" in patch:
            body = str(patch.get("content") or "")
            if not body.strip():
                raise ValueError("artifact content is empty")
            if len(body) > MAX_ARTIFACT_CONTENT_CHARS:
                raise ValueError("artifact content exceeds the Agent response limit")
        if "kind" in patch and not _ARTIFACT_KIND_RE.match(str(patch.get("kind") or "").strip()):
            raise ValueError("artifact kind must be a lowercase token")

        now = self._store_now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = self._get_artifact_connection(connection, artifact_id)
            if row is None:
                raise KeyError("artifact not found")
            current = self._artifact_dict(row)
            if (
                current["incomplete"]
                and current["status"] == "discarded"
                and dict(patch) == {"status": "discarded"}
            ):
                return {**current, "events": []}
            if current["incomplete"] and dict(patch) == {"status": "discarded"}:
                manifest = current.get("source_manifest")
                recovery = manifest.get("recovery") if isinstance(manifest, Mapping) else None
                if isinstance(recovery, Mapping) and str(recovery.get("resolution_state") or "") == "continued":
                    raise AgentConflict("recovery candidate has already been continued")
            if current["incomplete"] and dict(patch) != {"status": "discarded"}:
                raise AgentConflict("incomplete recovery candidate is read-only; it may only be discarded")
            if current["status"] not in ARTIFACT_EDITABLE_STATUSES:
                raise AgentConflict("artifact is no longer editable")
            if int(expected_artifact_version) != int(current["artifact_version"]):
                raise AgentConflict(
                    f"artifact version {expected_artifact_version} is not the current "
                    f"{current['artifact_version']}"
                )
            proposed = {
                "title": current["title"], "kind": current["kind"], "content": current["content"],
                "target_document_id": current["target_document_id"],
                "target_chapter_id": current["target_chapter_id"],
                "base_fingerprint": current["base_fingerprint"], "status": current["status"],
                "parent_artifact_id": current["parent_artifact_id"],
            }
            for key in ("title", "kind", "content", "target_document_id", "target_chapter_id", "base_fingerprint"):
                if key in patch:
                    proposed[key] = (
                        _optional_text(patch[key], 128)
                        if key.startswith("target") or key == "base_fingerprint"
                        else str(patch[key]).strip()[:200]
                        if key == "title"
                        else str(patch[key])
                    )
            if "parent_artifact_id" in patch:
                proposed["parent_artifact_id"] = _optional_text(patch["parent_artifact_id"], 160)
            if status is not None:
                proposed["status"] = str(status)
            parent_artifact_id = proposed["parent_artifact_id"]
            if parent_artifact_id:
                if parent_artifact_id == artifact_id:
                    raise AgentConflict("artifact lineage cycle")
                parent = connection.execute(
                    "SELECT parent_artifact_id FROM agent_v2_artifacts "
                    "WHERE project_id = ? AND artifact_id = ?",
                    (self.project_id, parent_artifact_id),
                ).fetchone()
                if parent is None:
                    raise KeyError("artifact parent not found")
                visited: set[str] = set()
                ancestor_id: str | None = parent_artifact_id
                while ancestor_id:
                    if ancestor_id == artifact_id or ancestor_id in visited:
                        raise AgentConflict("artifact lineage cycle")
                    visited.add(ancestor_id)
                    ancestor = connection.execute(
                        "SELECT parent_artifact_id FROM agent_v2_artifacts "
                        "WHERE project_id = ? AND artifact_id = ?",
                        (self.project_id, ancestor_id),
                    ).fetchone()
                    if ancestor is None:
                        break
                    ancestor_id = str(ancestor["parent_artifact_id"] or "") or None
            if all(proposed[key] == current[key] for key in proposed) and (
                "source_manifest" not in patch
                or dict(patch.get("source_manifest") or {}) == dict(current["source_manifest"])
            ):
                raise ValueError("nothing to change")

            body = proposed["content"]
            digest = (
                hashlib.sha256(body.encode("utf-8")).hexdigest()
                if "content" in patch
                else current["content_sha256"]
            )
            manifest = (
                dict(patch["source_manifest"])
                if isinstance(patch.get("source_manifest"), Mapping)
                else dict(current["source_manifest"])
            )
            if current["source_manifest"].get("plot_confirmation_id"):
                # Carry the original evidence through metadata-only revisions. Once
                # the author edits the prose, use the revised bytes verbatim.
                prose, full_chapter = plot_artifact_prose(current)
                if full_chapter:
                    manifest["plot_full_chapter"] = True
                if prose != current["content"] and body == current["content"]:
                    manifest["plot_wrapped_sha256"] = digest
                else:
                    manifest.pop("plot_wrapped_sha256", None)
                    if prose != current["content"] and "title" not in patch:
                        proposed["title"] = reviewed_plot_title(current, body)
            if current["incomplete"] and proposed["status"] == "discarded":
                recovery = manifest.get("recovery")
                recovery = dict(recovery) if isinstance(recovery, Mapping) else {}
                recovery["resolution_state"] = "discarded"
                manifest["recovery"] = recovery
            connection.execute(
                "UPDATE agent_v2_artifacts SET title = ?, kind = ?, content_text = ?, "
                "content_sha256 = ?, content_chars = ?, target_document_id = ?, "
                "target_chapter_id = ?, base_fingerprint = ?, source_manifest_json = ?, "
                "parent_artifact_id = ?, "
                "status = ?, artifact_version = artifact_version + 1, updated_at = ? "
                "WHERE project_id = ? AND artifact_id = ? AND artifact_version = ?",
                (
                    proposed["title"] or _artifact_title(body),
                    proposed["kind"],
                    body,
                    digest,
                    len(body),
                    proposed["target_document_id"],
                    proposed["target_chapter_id"],
                    proposed["base_fingerprint"],
                    json.dumps(manifest, ensure_ascii=False, separators=(",", ":")),
                    proposed["parent_artifact_id"],
                    proposed["status"],
                    now,
                    self.project_id,
                    artifact_id,
                    int(expected_artifact_version),
                ),
            )
            updated = self._get_artifact_connection(connection, artifact_id)
            revision_event = self._append_event_connection(
                connection,
                str(updated["session_id"]),
                turn_id=str(updated["turn_id"]),
                run_id="",
                attempt_id=str(updated["attempt_id"]),
                event_type="artifact_revised",
                status="running",
                payload={
                    "artifact_id": artifact_id,
                    "artifact_version": int(updated["artifact_version"]),
                    "status": str(updated["status"]),
                    "content_sha256": digest,
                    "content_chars": len(body),
                    "parent_artifact_id": updated["parent_artifact_id"],
                },
                created_at=now,
            )
        # Same idiom as the interaction paths: the caller publishes what the
        # transaction produced, so a published event can never precede the row.
        revised = self._artifact_dict(updated)
        revised["events"] = [self._event_row(revision_event)]
        return revised
