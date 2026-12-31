"""Project-owned, versioned chapter plots and their author confirmation outbox.

A revision never changes; its workflow can be invalidated without modifying the
revision. An operation, its changes, and its durable receipt commit together.
"""

from __future__ import annotations

from functools import wraps
from inspect import signature
import json
from uuid import uuid4

from .document_store import trashed_document_paths
from .story_blueprint_service import BlueprintNotFound
from .story_canonical import canonical_hash, canonical_json, canonical_size
from .story_documents import ChapterDocumentAdapter, content_fingerprint
from .story_plot_batch import PlotBatchService
from . import story_plot_alternatives
from .story_plot_continuity import predecessor_snapshot
from .story_plot_audit import PlotAudits
from .story_plot_rules import (
    PlotError,
    changes,
    conflict,
    content_of,
    empty_plot,
    identifier,
    index,
    issues,
    require,
    unique_ids,
    valid_text,
    validate,
)
from .story_state_base import _now

MODES = ("new", "continue", "rewrite")
ACTIVE = ("confirmed_pending", "drafting", "draft_ready")
SELECT_GRAPH = """
SELECT g.*, w.session_id, w.origin_turn_id, w.mode, w.status, w.confirmation_id,
    w.turn_id, w.artifact_id, r.content_hash, r.source_json, r.content_json
FROM story_plot_graphs g JOIN story_plot_workflows w
 ON g.project_id=w.project_id AND g.id=w.graph_id
JOIN story_plot_revisions r ON g.project_id=r.project_id AND g.id=r.graph_id AND g.revision=r.revision
WHERE g.project_id=? AND g.id=?
"""


def _missing():
    raise PlotError("plot_not_found", "剧情图、来源或请求不存在或不可见。", 404)


def _mutation(fn):
    sig = signature(fn)

    @wraps(fn)
    def apply(self, *args, **kwargs):
        parameters = sig.bind(self, *args, **kwargs)
        parameters.apply_defaults()
        data = parameters.arguments
        del data["self"]
        op = data.pop("operation_id")
        # Requests made before blueprint selection guards must still replay.
        if data.get("expected_blueprint") is None:
            data.pop("expected_blueprint", None)
        require(identifier(op, 512), "缺少有效的操作 ID。")
        try:
            digest = canonical_hash(data)
        except (ValueError, TypeError, RecursionError) as exc:
            raise PlotError("plot_invalid", "剧情图数据格式错误。") from exc
        with self.store.transaction(immediate=True) as db:
            receipt = self._receipt(db, op)
            if receipt:
                if receipt["kind"] != fn.__name__ or receipt["args_hash"] != digest:
                    conflict("操作号已用于其他请求。")
                graph = self.get(receipt["graph_id"])
                if graph["revision"] != receipt["revision"] or receipt["confirmation_id"] != graph["confirmation_id"]:
                    conflict("原操作已成功，但图已更新。请查询操作回执并刷新。")
                return graph
            graph_id = fn(self, *args, **kwargs)
            graph = self.get(graph_id)
            if fn.__name__ in {"stage", "create", "save"} or (fn.__name__ == "resolve" and data["accept"]):
                self.audits.enqueue(graph, self.audit_mode, generated=fn.__name__ == "stage")
            # Avoid committing a graph the detail endpoint can no longer read.
            # In particular, a review carries both the base and the proposal.
            if canonical_size(graph) > 320 * 1024:
                raise PlotError("plot_too_large", "当前图、蓝图和建议合计超过 320 KiB，请缩短场景或拆分剧情。", 413)
            db.execute(
                """INSERT INTO story_plot_operations
                (project_id,operation_id,graph_id,kind,args_hash,revision,confirmation_id,created_at)
                VALUES(?,?,?,?,?,?,?,?)""",
                (self.pid, op, graph_id, fn.__name__, digest, graph["revision"], graph["confirmation_id"], _now()),
            )
            return graph

    return apply


class PlotService:
    def __init__(self, store, notes_root=None, *, audit_mode="ask"):
        self.store = store
        self.pid = store.project_id
        self.documents = ChapterDocumentAdapter(notes_root or store.vault_root, store)
        self.audit_mode = audit_mode
        self.review_requested = False
        self.audits = PlotAudits(self)

    def _receipt(self, db, op):
        return db.execute(
            "SELECT * FROM story_plot_operations WHERE project_id=? AND operation_id=?", (self.pid, op)
        ).fetchone()

    def operation(self, operation_id):
        with self.store._connect() as db:
            row = self._receipt(db, operation_id)
            if not row:
                _missing()
            result = dict(row)
            del result["args_hash"]
            return {**result, "status": "succeeded"}

    def _chapter(self, chapter_id):
        chapter = self.documents.get(chapter_id)
        if not chapter or chapter["status"] == "archived" or chapter["note_path"] in trashed_document_paths(self.store):
            _missing()
        return chapter

    def _source(self, chapter_id, draft_id="", dependency=None, *, expected_blueprint=None):
        chapter = self._chapter(chapter_id)
        scope = f"chapter:{chapter_id}"
        service = self.store.blueprint_service()
        try:
            current = service.current(scope)
            draft = service.draft(draft_id) if draft_id else None
        except BlueprintNotFound:
            _missing()
        if draft:
            if draft["scope_key"] != scope:
                _missing()
            if draft["status"] not in ("proposed", "editing") or draft["freshness"]["state"] != "fresh":
                conflict("蓝图提案已变化或失效，请重新选择。")
            kind = "proposal"
            blueprint = draft["content"]
        elif current["alignment"] == "adopted":
            kind = "adopted"
            blueprint = current["content"]
        else:
            kind = "none"
            blueprint = None
        target = current["target_ref"]
        if expected_blueprint is not None:
            actual = {
                "content_hash": (draft or current)["content_hash"],
                "adopted_revision_id": current["adopted_revision_id"],
                "book_revision_id": target["book_revision_id"],
                "draft_revision": draft["revision"] if draft else None,
            }
            if kind == "none" or expected_blueprint != actual:
                conflict("所选蓝图已更新，请重新选择后再试。")
        predecessor = predecessor_snapshot(self, chapter_id, blueprint or current["content"], dependency)
        prev_id = predecessor.get("chapter_id")
        prev = self.documents.get(prev_id) if prev_id else None
        return {
            "chapter_id": chapter_id,
            "note_path": chapter["note_path"],
            "base_revision_id": chapter.get("current_revision_id"),
            "content_available": chapter["content_available"],
            "fingerprint": content_fingerprint(chapter["content"]),
            "kind": kind,
            "blueprint": blueprint,
            "blueprint_draft_id": draft_id,
            "blueprint_draft_revision": draft["revision"] if draft else None,
            "blueprint_revision_id": current["adopted_revision_id"],
            "blueprint_hash": draft["content_hash"] if draft else current["content_hash"],
            "adopted_hash": current["content_hash"],
            "book_revision_id": target["book_revision_id"],
            "book_hash": target["book_hash"],
            "handoff_hash": canonical_hash(predecessor),
            "predecessor_id": prev_id,
            "predecessor_revision_id": prev.get("current_revision_id") if prev else None,
            "predecessor_fingerprint": content_fingerprint(prev["content"])
            if prev and prev["content_available"]
            else None,
        }

    def batch_handoff(self, graph_id):
        return PlotBatchService(self).handoff(graph_id)

    def continuity(self, graph_id, *, session_id=None):
        from .story_plot_neighbors import project_neighbors

        with self.store.transaction():
            graph = self.get(graph_id)
            return project_neighbors(self, graph, graph["session_id"] if session_id is None else session_id)

    def _fresh(self, source):
        return self._core_fresh(source) and PlotBatchService(self).matches(source)

    def _core_fresh(self, source):
        try:
            snapshot = {
                k: v for k, v in source.items() if k not in ("batch_id", "batch_dependency", "alternative_routes")
            }
            return snapshot == self._source(
                source["chapter_id"], source["blueprint_draft_id"], source.get("batch_dependency")
            )
        except PlotError:
            return False

    def _project_draft_status(self, db, graph):
        # Discard is committed in the agent journal. Derive the next author action
        # from that receipt instead of trying to commit a second database write.
        if (
            graph["status"] != "draft_ready" or not graph["confirmation_id"] or not graph["turn_id"]
            or not graph["artifact_id"] or not self.store.agent_db_path.is_file()
        ):
            return
        with self.store._agent_connect() as journal:
            row = journal.execute(
                """SELECT a.source_manifest_json FROM agent_v2_artifacts a
                WHERE a.project_id=? AND a.session_id=? AND a.turn_id=? AND a.artifact_id=?
                  AND a.target_chapter_id=? AND a.kind='chapter_continuation' AND a.incomplete=0
                  AND a.status='discarded' AND a.applied_operation_id IS NULL
                  AND NOT EXISTS (
                    SELECT 1 FROM agent_v2_artifacts child WHERE child.project_id=a.project_id
                    AND child.parent_artifact_id=a.artifact_id AND child.status IN ('staged','applied')
                  )""",
                (self.pid, graph["session_id"], graph["turn_id"], graph["artifact_id"], graph["chapter_id"]),
            ).fetchone()
        if not row:
            return
        try:
            manifest = json.loads(row["source_manifest_json"])
        except json.JSONDecodeError:
            return
        if (
            not isinstance(manifest, dict) or manifest.get("plot_confirmation_id") != graph["confirmation_id"]
            or manifest.get("plot_graph_id") != graph["id"] or manifest.get("plot_revision") != graph["revision"]
        ):
            return
        # A revision imported into chapter review has its own decision and lifecycle.
        successor = db.execute(
            """SELECT 1 FROM draft_candidates d JOIN narrative_runs r
               ON r.project_id=d.project_id AND r.id=d.narrative_run_id
               WHERE d.project_id=? AND d.chapter_id=? AND d.status IN ('staged','applied')
               AND json_extract(r.input_json, '$.plot_artifact.artifact_id')=?
               AND json_extract(r.input_json, '$.plot_artifact.plot_confirmation_id')=? LIMIT 1""",
            (self.pid, graph["chapter_id"], graph["artifact_id"], graph["confirmation_id"]),
        ).fetchone()
        if not successor:
            graph.update(status="review", confirmation_id=None, turn_id="", artifact_id="")

    def _read(self, db, graph_id):
        row = db.execute(SELECT_GRAPH, (self.pid, graph_id)).fetchone()
        if not row:
            _missing()
        graph = dict(row)
        self._project_draft_status(db, graph)
        if graph["status"] == "outcome_unknown":
            graph.update(status="stale", outcome="outcome_unknown")
        graph["workflow_id"] = graph_id
        graph["source"] = json.loads(graph.pop("source_json"))
        content = json.loads(graph.pop("content_json"))
        if canonical_hash(content) != graph["content_hash"]:
            conflict("剧情图快照摘要不一致，请核对备份。")
        graph.update(content)
        graph["proposals"] = []
        for row in db.execute(
            """SELECT id,base_revision,scope_json,content_json,reason FROM story_plot_changes
                                WHERE project_id=? AND graph_id=? AND status='pending'""",
            (self.pid, graph_id),
        ):
            proposal = dict(row)
            proposal["node_ids"] = json.loads(proposal.pop("scope_json"))
            candidate = proposal["content"] = json.loads(proposal.pop("content_json"))
            base = (
                content
                if proposal["base_revision"] == graph["revision"]
                else self.revision(graph_id, proposal["base_revision"])
            )
            proposal.update(changes(base, candidate))
            graph["proposals"].append(proposal)
        return graph

    def get(self, graph_id):
        with self.store.transaction() as db:
            graph = self._read(db, graph_id)
            if graph["status"] not in ("applied", "canceled", "stale") and not self._fresh(graph["source"]):
                graph["status"] = "stale"
            graph["issues"] = issues(graph)
            self.audits.decorate(db, graph)
            return graph

    def list_graphs(self, chapter_id):
        return self._summaries(chapter_id=chapter_id)

    def list_session(self, session_id):
        require(identifier(session_id, 512), "会话标识无效。")
        return self._summaries(session_id=session_id)

    def _summaries(self, *, chapter_id=None, session_id=None):
        column = "w.session_id" if session_id else "g.chapter_id"
        with self.store.transaction() as db:
            rows = db.execute(
                f"""SELECT g.*,w.status,w.session_id,w.mode,w.origin_turn_id,
                       w.confirmation_id,w.turn_id,w.artifact_id,r.source_json
                FROM story_plot_graphs g JOIN story_plot_workflows w ON g.project_id=w.project_id AND g.id=w.graph_id
                JOIN story_plot_revisions r ON g.project_id=r.project_id AND g.id=r.graph_id AND g.revision=r.revision
                WHERE g.project_id=? AND {column}=? ORDER BY g.updated_at DESC,g.id LIMIT ?""",
                (self.pid, session_id or chapter_id, 50 if session_id else -1),
            )
            out = []
            for row in rows:
                summary = dict(row)
                self._project_draft_status(db, summary)
                del summary["confirmation_id"]
                if summary["status"] == "outcome_unknown":
                    summary.update(status="stale", outcome="outcome_unknown")
                source = json.loads(summary.pop("source_json"))
                if summary["status"] not in ("applied", "canceled", "stale") and not self._fresh(source):
                    summary["status"] = "stale"
                # Only a ready draft in its own session needs a deep link to the prose turn.
                if not session_id or summary["status"] != "draft_ready":
                    del summary["turn_id"], summary["artifact_id"]
                self.audits.decorate(db, summary, source=source)
                out.append(summary)
            return out

    def history(self, graph_id):
        with self.store._connect() as db:
            rows = db.execute(
                """SELECT revision,created_at,modified_by,content_hash FROM story_plot_revisions
                WHERE project_id=? AND graph_id=? ORDER BY revision DESC""",
                (self.pid, graph_id),
            ).fetchall()
            if not rows:
                _missing()
            return [dict(r) for r in rows]

    def revision(self, graph_id, revision):
        with self.store._connect() as db:
            row = db.execute(
                """SELECT revision,content_json,source_json,content_hash,modified_by,created_at
                 FROM story_plot_revisions WHERE project_id=? AND graph_id=? AND revision=?""",
                (self.pid, graph_id, revision),
            ).fetchone()
            if not row:
                _missing()
            result = dict(row)
            result.update(json.loads(result.pop("content_json")))
            result["source"] = json.loads(result.pop("source_json"))
            return result

    def changes(self, graph_id, since):
        with self.store.transaction() as db:
            graph = self._read(db, graph_id)
            require(type(since) is int and 0 <= since <= graph["revision"], "起始版本无效。")
            rows = db.execute(
                """SELECT revision,modified_by,changes_json FROM story_plot_revisions
                WHERE project_id=? AND graph_id=? AND revision>? ORDER BY revision""",
                (self.pid, graph_id, since),
            )
            return {
                "graph_id": graph_id,
                "since": since,
                "revision": graph["revision"],
                "items": [
                    {"revision": r["revision"], "modified_by": r["modified_by"], **json.loads(r["changes_json"])}
                    for r in rows
                ],
            }

    def _expected(self, graph_id, revision):
        graph = self.get(graph_id)
        if type(revision) is not int or revision != graph["revision"]:
            conflict(f"当前图版本为 V{graph['revision']}，请先查看变更。")
        self._chapter(graph["chapter_id"])
        return graph

    def _commit(self, old, content, source, by, status):
        graph_id = old["id"]
        rev = old["revision"] + 1
        now = _now()
        diff = changes(old, content)
        diff["source_changed"] = source != old.get("source")
        with self.store._connect() as db:
            changed = db.execute(
                """UPDATE story_plot_graphs SET revision=?,updated_at=?
                WHERE project_id=? AND id=? AND revision=?""",
                (rev, now, self.pid, graph_id, rev - 1),
            )
            if not changed.rowcount:
                conflict("剧情图版本已变化。")
            self.audits.invalidate(db, graph_id)
            db.execute(
                """INSERT INTO story_plot_revisions
                (project_id,graph_id,revision,content_json,content_hash,source_json,changes_json,modified_by,created_at)
                VALUES (?,?,?,?,?,?,?,?,?)""",
                (
                    self.pid,
                    graph_id,
                    rev,
                    canonical_json(content),
                    canonical_hash(content),
                    canonical_json(source),
                    canonical_json(diff),
                    by,
                    now,
                ),
            )
            db.execute(
                """UPDATE story_plot_workflows SET status=?,confirmation_id=NULL,turn_id='',artifact_id=''
                WHERE project_id=? AND graph_id=?""",
                (status, self.pid, graph_id),
            )
            return graph_id

    @_mutation
    def create(
        self,
        *,
        chapter_id,
        operation_id,
        title="",
        session_id="",
        mode="continue",
        content=None,
        blueprint_draft_id="",
        expected_blueprint=None,
        building=False,
        origin_turn_id="",
    ):
        require(
            identifier(chapter_id) and valid_text(title, 256) and mode in MODES and type(building) is bool,
            "章、图标题或写作模式无效。",
        )
        require(
            all(v == "" or identifier(v, 512) for v in (blueprint_draft_id, session_id, origin_turn_id)),
            "蓝图、会话或任务标识无效。",
        )
        source = self._source(chapter_id, blueprint_draft_id, expected_blueprint=expected_blueprint)
        if building and (source["kind"] == "none" or not session_id):
            conflict("请先准备本章蓝图并绑定会话。")
        data = validate(self.store, empty_plot() if content is None else content, author=not building)
        return self._insert_graph(chapter_id=chapter_id, session_id=session_id, source=source, data=data,
                                  mode=mode, title=title, building=building, origin_turn_id=origin_turn_id)

    def _insert_graph(self, *, chapter_id, session_id, source, data, mode, title, building, origin_turn_id):
        graph_id = uuid4().hex
        with self.store._connect() as db:
            db.execute(
                """INSERT INTO story_plot_graphs(project_id,id,chapter_id,title,revision,updated_at)
                VALUES(?,?,?,?,0,?)""",
                (
                    self.pid,
                    graph_id,
                    chapter_id,
                    title.strip() or self._chapter(chapter_id)["title"] + " · 剧情编排",
                    _now(),
                ),
            )
            db.execute(
                """INSERT INTO story_plot_workflows(project_id,graph_id,session_id,origin_turn_id,mode,status)
                VALUES(?,?,?,?,?,'editing')""",
                (self.pid, graph_id, session_id, origin_turn_id, mode),
            )
        PlotBatchService(self).attach(source, session_id, graph_id, building=building)
        state = "building" if building else "review" if source["kind"] != "none" and data["nodes"] else "editing"
        return self._commit({"id": graph_id, "revision": 0}, data, source, "agent" if building else "author", state)

    def preview_alternatives(self, **request):
        with self.store.transaction():
            return story_plot_alternatives.alternatives(self, **request)

    @_mutation
    def import_alternatives(self, *, operation_id, preview_hash, chapter_id, session_id, sandbox_id,
                            branch_ids, graph_ref=None, keep_ids=None):
        require(identifier(preview_hash), "请先查看新增路线。")
        return story_plot_alternatives.alternatives(
            self, chapter_id=chapter_id, session_id=session_id, sandbox_id=sandbox_id, branch_ids=branch_ids,
            graph_ref=graph_ref, keep_ids=keep_ids, write_hash=preview_hash,
        )

    def preview_chapter(self, **request):
        with self.store.transaction():
            return story_plot_alternatives.chapter_preview(self, **request)[0]

    def return_chapter(self, **request):
        return story_plot_alternatives.return_chapter(self, **request)

    @_mutation
    def save(
        self, graph_id, *, expected_revision, operation_id, content, blueprint_draft_id="", rebind=False,
        expected_blueprint=None,
    ):
        graph = self._expected(graph_id, expected_revision)
        if graph["status"] in ("canceled", "applied"):
            conflict("任务已结束，请从现有图创建工作副本。")
        require(
            type(rebind) is bool and (blueprint_draft_id == "" or identifier(blueprint_draft_id)),
            "重新绑定的来源无效。",
        )
        data = validate(self.store, content, graph, author=True)
        source = graph["source"]
        if rebind or blueprint_draft_id:
            source = self._source(graph["chapter_id"], blueprint_draft_id, expected_blueprint=expected_blueprint)
            if graph["source"].get("alternative_routes"):
                source["alternative_routes"] = graph["source"]["alternative_routes"]
            PlotBatchService(self).attach(source, graph["session_id"], graph_id)
        elif expected_blueprint is not None:
            conflict("只有重新绑定时才能选择蓝图。")
        state = "review" if source["kind"] != "none" and data["nodes"] else "editing"
        if graph["status"] == "stale" and not (rebind or blueprint_draft_id):
            state = graph.get("outcome", "stale")
        return self._commit(graph, data, source, "author", state)

    @_mutation
    def stage(self, graph_id, *, expected_revision, operation_id, content, complete):
        graph = self._expected(graph_id, expected_revision)
        require(type(complete) is bool, "生成阶段无效。")
        if graph["status"] != "building":
            conflict("该生成批次已停止或被作者接管。")
        data = validate(self.store, content)
        if complete:
            require(data["nodes"], "不能提交空白剧情图。")
        return self._commit(graph, data, graph["source"], "agent", "review" if complete else "building")

    @_mutation
    def propose(self, graph_id, *, expected_revision, operation_id, content, reason="", node_ids=None):
        graph = self._expected(graph_id, expected_revision)
        if graph["status"] not in ("review", "editing") or graph["proposals"]:
            conflict("当前不能提交建议，请先处理已有任务。")
        require(valid_text(reason), "建议理由过长或格式错误。")
        candidate = validate(self.store, content, graph, node_ids=node_ids)
        delta = changes(graph, candidate)
        require(delta["details"], "建议没有改动。")
        with self.store._connect() as db:
            db.execute(
                """INSERT INTO story_plot_changes
                (project_id,graph_id,id,base_revision,scope_json,content_json,reason,status,created_at)
                VALUES(?,?,?,?,?,?,?,'pending',?)""",
                (
                    self.pid,
                    graph_id,
                    uuid4().hex,
                    expected_revision,
                    canonical_json(node_ids or []),
                    canonical_json(candidate),
                    reason,
                    _now(),
                ),
            )
        return graph_id

    @_mutation
    def resolve(self, graph_id, *, expected_revision, operation_id, proposal_id, accept, node_ids=None):
        graph = self._expected(graph_id, expected_revision)
        require(type(accept) is bool and (node_ids is None or unique_ids(node_ids)), "请选择有效的建议操作。")
        pending = next((p for p in graph["proposals"] if p["id"] == proposal_id), None)
        if pending is None:
            _missing()
        if accept:
            if pending["base_revision"] != expected_revision or graph["status"] not in ("editing", "review"):
                conflict("建议已过期，请重新推演。")
            candidate = pending["content"]
            if node_ids:
                old = index(graph, "nodes")
                proposed = index(candidate, "nodes")
                require(
                    set(node_ids) <= set(pending["changed_node_ids"]) & old.keys() & proposed.keys(),
                    "仅可单独合并已有场景的内容变化。",
                )
                candidate = content_of(graph)
                candidate["nodes"] = [proposed[n] if n in node_ids else old[n] for n in old]
            data = validate(self.store, candidate, graph, node_ids=pending["node_ids"])
            self._commit(graph, data, graph["source"], "agent", graph["status"])
        with self.store._connect() as db:
            db.execute(
                """UPDATE story_plot_changes SET status=? WHERE project_id=? AND graph_id=? AND id=?""",
                ("accepted" if accept else "rejected", self.pid, graph_id, proposal_id),
            )
        return graph_id

    def _binding(self, graph, session_id, mode):
        return canonical_hash(
            {
                "project_id": self.pid,
                "graph_id": graph["id"],
                "revision": graph["revision"],
                "content_hash": graph["content_hash"],
                "source": graph["source"],
                "route_id": graph["selected_route_id"],
                "session_id": session_id,
                "mode": mode,
                "origin_turn_id": graph["origin_turn_id"],
            }
        )

    @_mutation
    def confirm(self, graph_id, *, expected_revision, operation_id, session_id, route_id, mode="continue"):
        graph = self._expected(graph_id, expected_revision)
        if graph.get("audit_status") in ("queued", "running"):
            conflict("剧情审查中，请等待完成，或取消审查后再确认。")
        if graph["status"] != "review" or any(i["blocking"] for i in graph["issues"]):
            conflict("尚不能确认，请核对当前版本、来源和待处理问题。")
        if graph["session_id"] and graph["session_id"] != session_id:
            conflict("请在原会话中确认剧情图。")
        require(
            identifier(session_id, 512) and mode in MODES and route_id == graph["selected_route_id"],
            "请核对目标会话、写作模式及所选路线。",
        )
        validate(self.store, content_of(graph), graph, author=True)
        if mode == "new":
            chapter = self._chapter(graph["chapter_id"])
            body = chapter["content"].strip()
            if body and body != "# " + chapter["title"]:
                conflict("本章已有正文，请选择续写或重写整章。")
        PlotBatchService(self).guard_confirmation(graph, session_id)
        cid = uuid4().hex
        with self.store._connect() as db:
            db.execute(
                """INSERT INTO story_plot_confirmations
              (project_id,graph_id,id,session_id,revision,route_id,mode,binding_hash,created_at)
              VALUES(?,?,?,?,?,?,?,?,?)""",
                (
                    self.pid,
                    graph_id,
                    cid,
                    session_id,
                    expected_revision,
                    route_id,
                    mode,
                    self._binding(graph, session_id, mode),
                    _now(),
                ),
            )
            db.execute(
                """UPDATE story_plot_workflows SET status='confirmed_pending',turn_id='',artifact_id='',session_id=?,confirmation_id=?,mode=?
                WHERE project_id=? AND graph_id=?""",
                (session_id, cid, mode, self.pid, graph_id),
            )
        return graph_id

    @_mutation
    def cancel(self, graph_id, *, expected_revision, operation_id):
        graph = self._expected(graph_id, expected_revision)
        if graph["status"] == "applied":
            conflict("已应用的正文不能通过取消编排任务撤回。")
        with self.store._connect() as db:
            self.audits.invalidate(db, graph_id)
            db.execute(
                """UPDATE story_plot_workflows SET status='canceled',confirmation_id=NULL
                WHERE project_id=? AND graph_id=?""",
                (self.pid, graph_id),
            )
            db.execute(
                """UPDATE story_plot_changes SET status='canceled'
                WHERE project_id=? AND graph_id=? AND status='pending'""",
                (self.pid, graph_id),
            )
        return graph_id

    def check_confirmation(self, graph_id, confirmation_id, session_id):
        with self.store.transaction() as db:
            graph = self.get(graph_id)
            if (
                graph["status"] not in ACTIVE
                or graph["confirmation_id"] != confirmation_id
                or graph["session_id"] != session_id
                or not confirmation_id
            ):
                conflict("剧情确认已失效或来源已变化，请重新核实。")
            row = db.execute(
                """SELECT binding_hash FROM story_plot_confirmations
                WHERE project_id=? AND graph_id=? AND id=? AND session_id=? AND revision=?""",
                (self.pid, graph_id, confirmation_id, session_id, graph["revision"]),
            ).fetchone()
            if not row or row["binding_hash"] != self._binding(graph, session_id, graph["mode"]):
                conflict("剧情确认依据不一致。")
            validate(self.store, content_of(graph), graph, author=True)
            return graph

    def pending_dispatches(self):
        with self.store.transaction() as db:
            pending = db.execute(
                """SELECT graph_id,confirmation_id,session_id FROM story_plot_workflows
                WHERE project_id=? AND status IN ('confirmed_pending','drafting') ORDER BY graph_id""",
                (self.pid,),
            )
            out = []
            for row in pending:
                try:
                    out.append(self.check_confirmation(*row))
                except PlotError:
                    continue
            return out

    def transition(self, graph_id, confirmation_id, status, *, turn_id="", artifact_id=""):
        with self.store.transaction(immediate=True) as db:
            graph = self._read(db, graph_id)
            if not confirmation_id or graph["confirmation_id"] != confirmation_id:
                conflict("已撤销的确认不能接收迟到结果。")
            if graph["turn_id"] and turn_id and graph["turn_id"] != turn_id:
                conflict("正文任务标识冲突。")
            if graph["artifact_id"] and artifact_id and graph["artifact_id"] != artifact_id:
                conflict("正文候选标识冲突。")
            if status == "applied":
                # The manuscript already changed at this point. Its caller verified
                # the source immediately before the explicit author write.
                if graph["status"] not in ("draft_ready", "applied"):
                    conflict("尚无可应用的正文候选。")
            else:
                self.check_confirmation(graph_id, confirmation_id, graph["session_id"])
                if graph["status"] == "draft_ready" and status != "draft_ready":
                    conflict("已完成的起草不能回退。")
                require(status in ("drafting", "draft_ready", "failed", "outcome_unknown"), "起草状态无效。")
            if status == "draft_ready":
                require(artifact_id or graph["artifact_id"], "缺少正文候选。")
            if status in ("failed", "outcome_unknown"):
                confirmation_id = None
                if status == "failed":
                    status = "review"
            db.execute(
                """UPDATE story_plot_workflows SET status=?,confirmation_id=?,turn_id=?,artifact_id=?
                WHERE project_id=? AND graph_id=?""",
                (
                    status,
                    confirmation_id,
                    turn_id or graph["turn_id"],
                    artifact_id or graph["artifact_id"],
                    self.pid,
                    graph_id,
                ),
            )
