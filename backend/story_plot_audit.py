"""Durable, revision-bound plot reviews. Only the author may still confirm a route."""

from __future__ import annotations

import json
from uuid import uuid4

from .story_canonical import canonical_json, canonical_size
from .story_plot_audit_boundary import original_body, successor
from .story_plot_rules import PlotError, conflict, identifier, issues, require, validate
from .story_state_base import _now


ACTIVE = ("queued", "running")
REVIEWABLE = ("review", "editing")
RETRY_FAILURES = ("invalid_output", "failed", "unavailable", "canceled")
MAX_REPAIRS = 2


def _decode(row):
    if not row:
        return None
    result = dict(row)
    for key in ("roles", "scope", "issues"):
        result[key] = json.loads(result.pop(key + "_json"))
    # Older audits and reviews that did not read the next chapter store
    # just a list of node IDs. The public scene scope remains a list.
    if isinstance(result["scope"], dict):
        scope = result["scope"]
        for name in ("successor", "retry_of", "progress"):
            if scope.get(name):
                result[name] = scope[name]
        result["scope"] = scope["nodes"]
    return result


def _scope(nodes, *, successor=None, retry_of=None, progress=None):
    """Extend the existing boundary envelope without storing prompts or drafts."""
    if not (successor or retry_of or progress):
        return canonical_json(nodes)
    data = {"nodes": nodes, "successor": successor}
    if retry_of:
        data["retry_of"] = retry_of
    if progress:
        data["progress"] = progress
    return canonical_json(data)


class PlotAudits:
    def __init__(self, plots):
        self.plots = plots
        self.store = plots.store
        self.pid = plots.pid

    def get(self, audit_id):
        with self.store._connect() as db:
            return _decode(
                db.execute(
                    "SELECT * FROM story_plot_audits WHERE project_id=? AND id=?", (self.pid, audit_id)
                ).fetchone()
            )

    def decorate(self, db, graph, *, source=None):
        row = db.execute(
            """SELECT id,status,scope_json FROM story_plot_audits WHERE project_id=? AND graph_id=? AND revision=?
               ORDER BY rowid DESC LIMIT 1""",
            (self.pid, graph["id"], graph["revision"]),
        ).fetchone()
        if row:
            # Generating a draft leaves the reviewed graph revision intact.
            status = row["status"] if graph["status"] in (*REVIEWABLE, "draft_ready") else "stale"
            scope = json.loads(row["scope_json"])
            metadata = scope if isinstance(scope, dict) else {}
            snapshot = graph if source is None else {**graph, "source": source}
            if graph["status"] == "applied" and (row["status"] == "timed_out" or metadata.get("retry_of")):
                if original_body(self.plots, snapshot) is not None:
                    status = row["status"]
            if status in ("completed", "invalid_output", "timed_out") and metadata.get("successor"):
                if not successor(self.plots, snapshot, expected=metadata["successor"]):
                    status = "stale"
            graph.update(audit_id=row["id"], audit_status=status)

    def report(self, gid):
        with self.store.transaction():
            graph = self.plots.get(gid)
            row = self.get(graph["audit_id"]) if graph.get("audit_id") else None
            status = graph.get("audit_status", "idle")
            progress = row.get("progress", {}) if row and status == "timed_out" else {}
            return {
                "graph_id": gid,
                "revision": graph["revision"],
                "status": status,
                "id": row["id"] if row else "",
                "round": row["round"] if row else 0,
                "total": len(row["roles"]) if row else 0,
                "completed": row["completed"] if row else 0,
                "message": row["message"] if row and status != "stale" else "",
                "timed_out_roles": progress.get("timed_out", []),
                "issues": row["issues"] if row and status in ("completed", "invalid_output", "timed_out") else [],
            }

    def invalidate(self, db, gid):
        db.execute(
            """UPDATE story_plot_audits SET status='stale' WHERE project_id=? AND graph_id=?
               AND status IN ('queued','running')""",
            (self.pid, gid),
        )

    def _insert(self, graph, session_id, mode, trigger, scope, operation, round_no=0, *, retry=None):
        from .story_plot_audit_rules import review_roles

        audit_id = uuid4().hex
        roles = review_roles(graph, scope)
        with self.store._connect() as db:
            db.execute(
                """INSERT INTO story_plot_audits
                   (project_id,graph_id,id,operation_id,session_id,parent_turn_id,revision,trigger,mode,
                    round,scope_json,roles_json,status,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,'queued',?)""",
                (
                    self.pid,
                    graph["id"],
                    audit_id,
                    operation,
                    session_id,
                    retry["parent_turn_id"] if retry else graph["origin_turn_id"],
                    graph["revision"],
                    trigger,
                    mode,
                    round_no,
                    _scope(scope, retry_of=retry["id"] if retry else None),
                    canonical_json(roles),
                    _now(),
                ),
            )
        graph.update(audit_id=audit_id, audit_status="queued")

    def enqueue(self, graph, mode, *, generated):
        """Called inside the graph transaction. Batch updates never trigger a provider."""
        if (
            mode not in ("auto", "full")
            or not graph["session_id"]
            or graph["status"] not in REVIEWABLE
            or not graph["nodes"]
            or graph["proposals"]
        ):
            return
        from .story_plot_audit_rules import audit_scope, needs_review

        gid = graph["id"]
        previous = None
        if not generated and graph["revision"] > 1:
            with self.store._connect() as db:
                # Consecutive edits may supersede a queued/running review. Compare
                # against the last reviewed snapshot rather than losing the first edit.
                base = db.execute(
                    """SELECT max(revision) FROM story_plot_audits
                       WHERE project_id=? AND graph_id=? AND status='completed'""",
                    (self.pid, gid),
                ).fetchone()[0]
                first = db.execute(
                    """SELECT trigger,revision FROM story_plot_audits
                       WHERE project_id=? AND graph_id=? ORDER BY rowid LIMIT 1""",
                    (self.pid, gid),
                ).fetchone()
            if not base and first is not None:
                base = 0 if first["trigger"] == "generated" else first["revision"] - 1
            if base is None:
                base = graph["revision"] - 1
            if base:
                previous = self.plots.revision(gid, base)
        scope = audit_scope(graph, previous)
        if scope and (mode == "full" or self.plots.review_requested or needs_review(graph, scope)):
            self._insert(
                graph,
                graph["session_id"],
                mode,
                "generated" if generated else "edit",
                scope,
                f"auto:{gid}:{graph['revision']}",
            )

    def request(self, gid, *, expected_revision, session_id, operation_id, retry_audit_id=""):
        from .story_plot_audit_rules import audit_scope

        require(identifier(operation_id, 512) and identifier(session_id, 512), "缺少审查操作或会话。")
        with self.store.transaction(immediate=True) as db:
            graph = self.plots._expected(gid, expected_revision)
            if graph["session_id"] and graph["session_id"] != session_id:
                conflict("请在原会话中审查当前版本。")
            status = graph.get("audit_status")
            op = "manual:" + operation_id
            prior = _decode(db.execute(
                "SELECT * FROM story_plot_audits WHERE project_id=? AND operation_id=?", (self.pid, op)
            ).fetchone())
            if prior:
                if (prior["session_id"] != session_id or prior["id"] != graph.get("audit_id")
                        or prior.get("retry_of", "") != retry_audit_id):
                    conflict("该操作已经处理，请刷新当前审查。")
                return self.report(gid)
            if status in ACTIVE:
                conflict("当前版本已在审查。")
            if status == "outcome_unknown":
                conflict("审查结果未知，请先核对任务记录。")
            draft_review = graph["status"] == "draft_ready" and status in ("timed_out", "stale", *RETRY_FAILURES)
            frozen_retry = graph["status"] == "applied" and status in ("timed_out", *RETRY_FAILURES) and retry_audit_id
            if (graph["status"] not in REVIEWABLE and not draft_review and not frozen_retry) or graph["proposals"]:
                conflict("请核对剧情图版本和待处理改动后再审查。")
            retry = None
            if retry_audit_id:
                if (status != "timed_out" and not frozen_retry) or graph.get("audit_id") != retry_audit_id:
                    conflict("超时审查已更新，请刷新当前审查。")
                retry = self.get(retry_audit_id)
                if retry["session_id"] != session_id:
                    conflict("请在原会话中重试。")
            scope = retry["scope"] if retry else audit_scope(graph)
            require(scope, "请先在选用路线中添加场景。")
            self._insert(graph, session_id, "ask", "manual", scope, op, retry=retry)
            return self.report(gid)

    def cancel(self, gid, audit_id, expected_revision, session_id):
        with self.store.transaction(immediate=True) as db:
            graph = self.plots._expected(gid, expected_revision)
            row = self.get(audit_id)
            if (
                not row
                or graph.get("audit_id") != audit_id
                or row["session_id"] != session_id
                or row["status"] not in (*ACTIVE, "canceled")
            ):
                conflict("审查已结束或版本已变化，请刷新。")
            db.execute(
                "UPDATE story_plot_audits SET status='canceled' WHERE project_id=? AND id=?", (self.pid, audit_id)
            )
            return self.report(gid)

    def claim(self, audit_id):
        with self.store.transaction(immediate=True) as db:
            won = db.execute(
                """UPDATE story_plot_audits SET status='running' WHERE project_id=? AND id=? AND status='queued'""",
                (self.pid, audit_id),
            ).rowcount
            return self.get(audit_id) if won else None

    def bind_parent(self, audit_id, turn_id):
        """Freeze the same-session parent for a hand-drawn graph before any child is sent."""
        with self.store.transaction(immediate=True) as db:
            return bool(
                db.execute(
                    """UPDATE story_plot_audits SET parent_turn_id=? WHERE project_id=? AND id=?
                   AND status='running' AND parent_turn_id=''""",
                    (turn_id, self.pid, audit_id),
                ).rowcount
            )

    def bind_successor(self, row, binding):
        """Freeze only digests on the running audit, never in the graph revision."""
        with self.store.transaction(immediate=True) as db:
            return bool(
                db.execute(
                    """UPDATE story_plot_audits SET scope_json=? WHERE project_id=? AND id=?
                       AND status='running' AND scope_json=?""",
                    (
                        _scope(row["scope"], successor=binding, retry_of=row.get("retry_of")),
                        self.pid,
                        row["id"],
                        _scope(row["scope"], retry_of=row.get("retry_of")),
                    ),
                ).rowcount
            )

    def pending(self):
        with self.store._connect() as db:
            return [
                _decode(row)
                for row in db.execute(
                    "SELECT * FROM story_plot_audits WHERE project_id=? AND status='queued' ORDER BY rowid", (self.pid,)
                )
            ]

    def recover(self):
        with self.store.transaction(immediate=True) as db:
            rows = [
                _decode(row)
                for row in db.execute(
                    "SELECT * FROM story_plot_audits WHERE project_id=? AND status='running'", (self.pid,)
                )
            ]
            db.execute(
                """UPDATE story_plot_audits SET status='outcome_unknown',message='服务中断，审查结果未知，未自动重试。'
                   WHERE project_id=? AND status='running'""",
                (self.pid,),
            )
            return rows

    def advance(self, audit_id):
        with self.store._connect() as db:
            db.execute(
                """UPDATE story_plot_audits SET completed=completed+1
                          WHERE project_id=? AND id=? AND status='running'""",
                (self.pid, audit_id),
            )

    def finish(self, audit_id, status, findings, message="", *, progress=None):
        with self.store.transaction(immediate=True) as db:
            row = self.get(audit_id)
            if not row or row["status"] != "running":
                return False
            graph = self.plots.get(row["graph_id"])
            if (
                graph.get("audit_status") != "running"
                or graph.get("audit_id") != audit_id
                or (
                    status in ("completed", "invalid_output", "timed_out")
                    and row.get("successor")
                    and not successor(self.plots, graph, expected=row["successor"])
                )
            ):
                status, findings, message = "stale", [], ""
            scope = _scope(row["scope"], successor=row.get("successor"), retry_of=row.get("retry_of"),
                           progress=progress if status == "timed_out" else None)
            return bool(
                db.execute(
                    """UPDATE story_plot_audits SET status=?,issues_json=?,message=?,scope_json=?
                   WHERE project_id=? AND id=? AND status='running'""",
                    (status, canonical_json(findings), message, scope, self.pid, audit_id),
                ).rowcount
            ) and status != "stale"

    def complete(self, audit_id, findings, *, allow_repair):
        """Commit all validated reports, any safe correction and the recheck together."""
        from .story_plot_audit_rules import audit_scope, auto_repair

        with self.store.transaction(immediate=True):
            row = self.get(audit_id)
            if not row or row["status"] != "running":
                return None
            graph = self.plots.get(row["graph_id"])
            if not self.finish(audit_id, "completed", findings):
                return None
            if (
                not allow_repair
                or row["mode"] != "full"
                or row["trigger"] != "generated"
                or row["round"] >= MAX_REPAIRS
                or graph["proposals"]
                or graph.get("audit_id") != audit_id
                or graph.get("audit_status") != "running"
            ):
                return None
            candidate = auto_repair(graph, findings, row["scope"], protect_end=bool(row.get("successor")))
            if not candidate:
                return None
            try:
                content = validate(self.store, candidate, graph)
                proposed = {**graph, **content}
                if canonical_size(proposed) > 318 * 1024 or any(x["blocking"] for x in issues(proposed)):
                    return None
            except PlotError:
                return None
            self.plots._commit(graph, content, graph["source"], "agent", "review")
            next_graph = self.plots.get(graph["id"])
            # Recheck the full selected route after an automatic repair: it
            # must not hide unresolved reports on unaffected scenes.
            self._insert(
                next_graph,
                row["session_id"],
                "full",
                "generated",
                audit_scope(next_graph),
                "recheck:" + audit_id,
                row["round"] + 1,
            )
            return next_graph["audit_id"]
