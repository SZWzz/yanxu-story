"""Resolve a chapter's upstream evidence once, with the same rules for canvas and model.

Only the identity of a source belongs in a plot revision. In particular, pending
drafts are read from the confirmed turn, never copied into the project graph.
"""

from __future__ import annotations

from .document_store import trashed_document_paths
from .story_continuity_hints import resolve_predecessor_handoff
from .story_continuity_service import ChapterSettlementService
from .story_documents import content_fingerprint
from .story_plot_batch import PlotBatchService
from .story_plot_rules import conflict, index
from .story_seam_review import seam_body


def visible_chapters(store):
    trash = trashed_document_paths(store)
    return [row for row in store.chapter_sequence() if row["status"] != "archived" and row["note_path"] not in trash]


def route_scenes(graph):
    if not graph:
        return []
    nodes = index(graph, "nodes")
    order = index(graph, "routes")[graph["selected_route_id"]]["node_ids"]
    return [nodes[nid] for nid in order]


def predecessor_snapshot(plots, chapter_id, blueprint, dependency=None):
    """Reuse chapter continuity, including explicit inheritance, with live file freshness."""
    continuity = (blueprint or {}).get("continuity") or {}
    target = continuity.get("inherits_from") or {}
    settlements = ChapterSettlementService(plots.store, plots.documents.notes_root)
    raw = resolve_predecessor_handoff(
        plots.store, chapter_id, inherits_from=target, settlement_lookup=settlements.get_effective_settlement
    )
    # Preserve the original identity of sequential queues. An override is
    # needed only if the author actually queued a different chapter.
    if (
        dependency
        and dependency["kind"] in ("applied", "unapplied_draft")
        and dependency["chapter_id"] != raw.get("chapter_id")
    ):
        target = {"chapter_id": dependency["chapter_id"]}
        raw = resolve_predecessor_handoff(
            plots.store, chapter_id, inherits_from=target, settlement_lookup=settlements.get_effective_settlement
        )
    prev_id = raw.get("chapter_id")
    if prev_id:
        doc = plots.store.get_chapter(prev_id)
        if not doc or doc["status"] == "archived" or doc["note_path"] in trashed_document_paths(plots.store):
            if target.get("chapter_id"):
                return {}
            chapters = visible_chapters(plots.store)
            at = next((i for i, row in enumerate(chapters) if row["id"] == chapter_id), 0)
            if at == 0:
                return {}
            raw = resolve_predecessor_handoff(
                plots.store,
                chapter_id,
                inherits_from={"chapter_id": chapters[at - 1]["id"]},
                settlement_lookup=settlements.get_effective_settlement,
            )
    return raw


def _document_exit(plots, raw):
    doc = plots.documents.get(raw["chapter_id"])
    if not doc:
        return {}
    body = seam_body(doc["content"], doc["title"]) if doc["content_available"] else ""
    data = {
        "chapter_id": doc["id"],
        "chapter_title": doc["title"],
        "source_kind": "none",
        "source_revision": "",
        "exit_state": {},
        "new_facts": [],
        "resolved_threads": [],
        "deviations": [],
        "excerpt": body[-1200:],
    }
    if raw.get("settlement_id") and not raw.get("settlement_stale") and doc["content_available"]:
        data.update(source_kind="settlement", source_revision=raw["settlement_id"], exit_state=raw["exit_state"])
        for key in ("new_facts", "resolved_threads", "deviations"):
            data[key] = raw.get(key, [])
    elif body:
        data.update(source_kind="document", source_revision=content_fingerprint(doc["content"]))
    elif raw.get("source_kind") == "blueprint_exit":
        data.update(
            source_kind="blueprint",
            source_revision=raw.get("blueprint_revision_id") or "",
            exit_state=raw["exit_state"],
        )
    if raw.get("settlement_stale"):
        data["settlement_stale"] = True
    return data


def resolve_plot_handoff(plots, chapter_id, session_id, *, graph=None, blueprint=None):
    """The only optional full text is a validated same-session batch candidate."""
    batches = PlotBatchService(plots)
    if graph is not None:
        if (
            graph["project_id"] != plots.pid
            or graph["chapter_id"] != chapter_id
            or (graph["session_id"] and graph["session_id"] != session_id)
        ):
            conflict("跨章承接与当前剧情图或会话不匹配。")
        dependency = graph["source"].get("batch_dependency")
        blueprint = graph["source"].get("blueprint")
    else:
        dependency = batches.upstream(session_id, chapter_id)
    if blueprint is None:
        blueprint = plots.store.blueprint_service().current("chapter:" + chapter_id)["content"]
    raw = predecessor_snapshot(plots, chapter_id, blueprint, dependency)
    if not raw.get("chapter_id"):
        return {}
    if (dependency or {}).get("kind") == "unapplied_draft":
        candidate = batches.handoff(graph["id"]) if graph else batches.candidate_for(dependency, session_id)
        if not candidate or candidate["chapter_id"] != raw["chapter_id"]:
            conflict("前章临时承接已变化，请重新核对。")
        data = {
            "chapter_id": raw["chapter_id"],
            "chapter_title": raw["chapter_title"],
            "source_kind": "candidate",
            "source_revision": str(candidate["version"]),
            "candidate": candidate,
            "excerpt": candidate["content"][-1200:],
            "exit_state": {},
            "new_facts": [],
            "resolved_threads": [],
            "deviations": [],
        }
    else:
        data = _document_exit(plots, raw)
    if data:
        scenes = route_scenes(graph)
        mode = (blueprint.get("continuity") or {}).get("transition_mode")
        data["intentional_jump"] = bool(scenes and scenes[0].get("intentional_jump")) or bool(mode and mode != "direct")
    return data
