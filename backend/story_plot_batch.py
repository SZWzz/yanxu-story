"""Sequential chapter review. A queue tracks work, it never grants approval."""

from __future__ import annotations

import hashlib
import json
from uuid import uuid4

from .story_canonical import canonical_hash, canonical_json
from .story_plot_rules import PlotError, conflict, identifier, require, unique_ids
from .story_state_base import _now


class PlotBatchService:
    def __init__(self, plots):
        self.plots = plots
        self.store = plots.store
        self.pid = plots.pid

    def _read(self, db, batch_id):
        row = db.execute(
            "SELECT * FROM story_plot_batches WHERE project_id=? AND id=?", (self.pid, batch_id)
        ).fetchone()
        if not row:
            raise PlotError("plot_not_found", "连写任务不存在或不可见。", 404)
        return row

    def _active(self, db, session_id, *, retire_completed=False):
        row = db.execute(
            """SELECT * FROM story_plot_batches WHERE project_id=? AND session_id=?
          AND status IN ('active','paused')""",
            (self.pid, session_id),
        ).fetchone()
        if not row or any(not item["graph_id"] for item in json.loads(row["chapters_json"])):
            return row
        if self._project(db, row)["status"] != "completed":
            return row
        # Reading a queue must not mutate it. Release the unique index slot
        # only inside the transaction creating its successor.
        if retire_completed:
            db.execute(
                "UPDATE story_plot_batches SET status='completed' WHERE project_id=? AND id=?",
                (self.pid, row["id"]),
            )
        return None

    def _candidate(self, graph):
        """Read only a complete staged candidate from the exact confirmed turn."""
        if not graph["turn_id"] or not graph["artifact_id"]:
            return None
        with self.store._agent_connect() as db:
            if not self.store._table_exists(db, "agent_v2_artifacts"):
                return None
            artifact = db.execute(
                """SELECT content_text,content_sha256,artifact_version,source_manifest_json
                FROM agent_v2_artifacts WHERE project_id=? AND session_id=? AND turn_id=?
                AND artifact_id=? AND target_chapter_id=? AND status='staged' AND incomplete=0""",
                (self.pid, graph["session_id"], graph["turn_id"], graph["artifact_id"], graph["chapter_id"]),
            ).fetchone()
        if not artifact:
            return None
        manifest = json.loads(artifact["source_manifest_json"])
        body = artifact["content_text"]
        if (
            not body.strip()
            or hashlib.sha256(body.encode("utf-8")).hexdigest() != artifact["content_sha256"]
            or manifest.get("plot_confirmation_id") != graph["confirmation_id"]
            or manifest.get("plot_graph_id") != graph["id"]
            or manifest.get("plot_revision") != graph["revision"]
        ):
            return None
        return {
            "kind": "unapplied_draft",
            "artifact_id": graph["artifact_id"],
            "version": artifact["artifact_version"],
            "chapter_id": graph["chapter_id"],
            "content": body,
        }

    def _project(self, db, row, *, until=None):
        """Derive the cursor and upstream identity afresh, never from stale UI flags."""
        result = dict(row)
        chapters = json.loads(result.pop("chapters_json"))
        result["current_chapter_id"] = None
        result["items"] = []
        previous = None
        for entry in chapters:
            cid = entry["chapter_id"]
            if until == cid:
                return previous
            chapter = self.store.get_chapter(cid)
            item = {**entry, "title": chapter["title"] if chapter else "章节不可用", "status": "waiting"}
            graph_id = entry["graph_id"]
            done = False
            upstream = None
            if graph_id:
                graph = self.plots._read(db, graph_id)
                source = graph["source"]
                state = graph["status"]
                if state not in ("applied", "canceled") and (
                    not self.plots._core_fresh(source) or source.get("batch_dependency") != previous
                ):
                    state = "stale"
                if state == "applied":
                    upstream = {
                        "kind": "applied",
                        "chapter_id": cid,
                        "graph_id": graph_id,
                        "revision": graph["revision"],
                    }
                    done = True
                elif row["mode"] == "continuous" and state == "draft_ready":
                    candidate = self._candidate(graph)
                    if candidate:
                        upstream = {k: v for k, v in candidate.items() if k != "content"}
                        upstream.update(graph_id=graph_id, content_hash=canonical_hash(candidate["content"]))
                        done = True
                    else:
                        state = "stale"
                item.update(status=state, revision=graph["revision"])
            result["items"].append(item)
            if not done and not result["current_chapter_id"]:
                result["current_chapter_id"] = cid
            previous = upstream if not result["current_chapter_id"] else {"kind": "waiting", "chapter_id": cid}
        if until:
            conflict("章节未列入本次连写。")
        if result["current_chapter_id"] is None and result["status"] in ("active", "paused"):
            # A staged draft can feed the next chapter without authorizing
            # completion. Return to the first such draft once all are written.
            staged = next((item for item in result["items"] if item["status"] == "draft_ready"), None)
            if staged:
                result["current_chapter_id"] = staged["chapter_id"]
            else:
                result["status"] = "completed"
        return result

    def get(self, batch_id):
        with self.store.transaction() as db:
            return self._project(db, self._read(db, batch_id))

    def list_session(self, session_id):
        require(identifier(session_id, 512), "会话标识无效。")
        with self.store.transaction() as db:
            rows = db.execute(
                """SELECT * FROM story_plot_batches WHERE project_id=? AND session_id=?
                ORDER BY updated_at DESC LIMIT 20""",
                (self.pid, session_id),
            )
            return [self._project(db, row) for row in rows]

    def _replay(self, db, op, digest):
        require(identifier(op, 512), "操作号无效。")
        row = db.execute(
            """SELECT * FROM story_plot_batch_operations WHERE project_id=? AND operation_id=?""", (self.pid, op)
        ).fetchone()
        if row:
            if row["args_hash"] != digest:
                conflict("连写操作号已用于其他请求。")
            return self.get(row["batch_id"])
        return None

    def _record(self, db, op, digest, batch_id):
        db.execute(
            """INSERT INTO story_plot_batch_operations(project_id,operation_id,batch_id,args_hash)
                     VALUES(?,?,?,?)""",
            (self.pid, op, batch_id, digest),
        )
        return self.get(batch_id)

    def create(self, *, session_id, chapter_ids, operation_id, mode="step"):
        require(
            identifier(session_id, 512) and unique_ids(chapter_ids, 32) and len(chapter_ids) >= 2,
            "请选择同一会话中的 2 至 32 个不同章节。",
        )
        require(mode in ("step", "continuous"), "连写方式无效。")
        digest = canonical_hash(["create", session_id, chapter_ids, mode])
        with self.store.transaction(immediate=True) as db:
            replay = self._replay(db, operation_id, digest)
            if replay:
                return replay
            if self._active(db, session_id, retire_completed=True):
                conflict("本会话已有未完成的连写任务。")
            for chapter_id in chapter_ids:
                self.plots._chapter(chapter_id)
            batch_id = uuid4().hex
            chapters = [{"chapter_id": c, "graph_id": None} for c in chapter_ids]
            db.execute(
                """INSERT INTO story_plot_batches
                        (project_id,id,session_id,mode,status,revision,chapters_json,updated_at)
                        VALUES(?,?,?,?,'active',1,?,?)""",
                (self.pid, batch_id, session_id, mode, canonical_json(chapters), _now()),
            )
            return self._record(db, operation_id, digest, batch_id)

    def command(self, batch_id, action, *, operation_id, expected_revision):
        states = {"pause": "paused", "resume": "active", "cancel": "canceled"}
        require(action in states, "连写操作无效。")
        digest = canonical_hash([batch_id, action, expected_revision])
        with self.store.transaction(immediate=True) as db:
            replay = self._replay(db, operation_id, digest)
            if replay:
                return replay
            batch = self.get(batch_id)
            if (
                type(expected_revision) is not int
                or expected_revision != batch["revision"]
                or batch["status"] not in ("active", "paused")
                or batch["status"] == states[action]
            ):
                conflict("连写任务状态已变，请刷新后重试。")
            db.execute(
                """UPDATE story_plot_batches SET status=?,revision=revision+1,updated_at=?
                WHERE project_id=? AND id=?""",
                (states[action], _now(), self.pid, batch_id),
            )
            if action == "cancel":
                for item in batch["items"]:
                    db.execute(
                        """UPDATE story_plot_workflows SET status='canceled',confirmation_id=NULL
                          WHERE project_id=? AND graph_id=? AND status IN ('building','confirmed_pending','drafting')""",
                        (self.pid, item["graph_id"]),
                    )
            return self._record(db, operation_id, digest, batch_id)

    def attach(self, source, session_id, graph_id, *, building=False):
        if not session_id:
            return
        with self.store._connect() as db:
            row = self._active(db, session_id)
            if not row:
                return
            chapters = json.loads(row["chapters_json"])
            cid = source["chapter_id"]
            entry = next((i for i in chapters if i["chapter_id"] == cid), None)
            if not entry:
                return
            upstream = self._project(db, row, until=cid)
            if building and (row["status"] != "active" or (upstream or {}).get("kind") == "waiting"):
                conflict("请先完成连写队列中的前一章或恢复已暂停的任务。")
            if entry["graph_id"] != graph_id:
                if entry["graph_id"] and self.plots._read(db, entry["graph_id"])["status"] != "canceled":
                    conflict("本章已有连写工作图，请打开原图或先取消原任务。")
                entry["graph_id"] = graph_id
                db.execute(
                    """UPDATE story_plot_batches SET chapters_json=?, revision=revision+1,updated_at=?
                              WHERE project_id=? AND id=?""",
                    (canonical_json(chapters), _now(), self.pid, row["id"]),
                )
            if (
                upstream
                and upstream["kind"] in ("applied", "unapplied_draft")
                and upstream["chapter_id"] != source["predecessor_id"]
            ):
                source.update(self.plots._source(cid, source["blueprint_draft_id"], upstream))
            source.update(batch_id=row["id"], batch_dependency=upstream)

    def matches(self, source):
        if not source.get("batch_id"):
            return True
        with self.store._connect() as db:
            row = self._read(db, source["batch_id"])
            if row["status"] == "canceled":
                return False
            upstream = self._project(db, row, until=source["chapter_id"])
            return upstream == source["batch_dependency"]

    def guard_confirmation(self, graph, session_id):
        with self.store._connect() as db:
            row = self._active(db, session_id)
            if not row:
                return
            batch = self._project(db, row)
            item = next((i for i in batch["items"] if i["chapter_id"] == graph["chapter_id"]), None)
            if not item:
                return
            if batch["status"] != "active" or graph["chapter_id"] != batch["current_chapter_id"]:
                conflict("请先完成队列中的前一章或恢复已暂停的任务。")
            if item["graph_id"] != graph["id"] or graph["source"].get("batch_id") != row["id"]:
                conflict("请在连写任务中选择本章工作图并核对来源。")

    def upstream(self, session_id, chapter_id):
        """Look up the same predecessor the first graph revision will bind to."""
        if not session_id:
            return None
        with self.store.transaction() as db:
            row = self._active(db, session_id)
            if not row or not any(c["chapter_id"] == chapter_id for c in json.loads(row["chapters_json"])):
                return None
            return self._project(db, row, until=chapter_id)

    def handoff(self, graph_id):
        with self.store.transaction() as db:
            graph = self.plots.get(graph_id)
            dep = graph["source"].get("batch_dependency") or {}
            if dep.get("kind") != "unapplied_draft":
                return None
            if graph["status"] == "stale":
                conflict("前章临时承接已变化，请重新核对。")
            return self.candidate_for(dep, graph["session_id"])

    def candidate_for(self, dep, session_id):
        with self.store.transaction() as db:
            prior = self.plots._read(db, dep["graph_id"])
            candidate = self._candidate(prior)
            if (
                session_id != prior["session_id"]
                or prior["chapter_id"] != dep["chapter_id"]
                or prior["status"] != "draft_ready"
                or not candidate
                or candidate["artifact_id"] != dep["artifact_id"]
                or candidate["version"] != dep["version"]
                or canonical_hash(candidate["content"]) != dep["content_hash"]
            ):
                conflict("前章临时承接已变化，请重新核对。")
            return candidate
