"""Optional, read-only manuscript evidence for the final scene of a plot review."""

from __future__ import annotations

import json

from .story_blueprint_rules import chapter_blueprint_projection
from .story_canonical import canonical_hash
from .story_documents import content_fingerprint
from .story_plot_continuity import route_scenes, visible_chapters
from .story_seam_review import seam_body
from .story_state_base import StoryStateError


def original_body(plots, graph):
    """The only permitted source drift is the graph's own application, one revision later."""
    source = graph["source"]
    cid = graph["chapter_id"]
    if graph["project_id"] != plots.pid or source.get("chapter_id") != cid or not source.get("content_available"):
        return None
    try:
        chapter = plots.store.get_chapter(cid)
        if not chapter:
            return None
        revision = plots.store.get_chapter_revision(cid, chapter["current_revision_id"])
        if revision["base_revision_id"] != source["base_revision_id"]:
            return None
        original = plots.store.get_chapter_revision(cid, source["base_revision_id"])
    except StoryStateError:
        return None
    if content_fingerprint(original["content"]) != source["fingerprint"]:
        return None
    # Verify the current file still matches its saved revision and that the
    # blueprint, upstream handoff, batch and author-selected sources are intact.
    expected = {**source, "base_revision_id": revision["id"], "fingerprint": revision["content_hash"]}
    return original["content"] if plots._fresh(expected) else None


def _direct(blueprint, current):
    continuity = (blueprint or {}).get("continuity") or {}
    inherited = (continuity.get("inherits_from") or {}).get("chapter_id")
    return (not inherited or inherited == current) and continuity.get("transition_mode", "direct") == "direct"


def _linked(db, graph, chapter):
    """A queue or a selected downstream plan may rule out the manuscript join.

    Read the queue order directly: projecting a live batch can load staged
    artifacts. Looking up a decorated plot here would recurse into its audit.
    """
    pid, sid, current = graph["project_id"], graph["session_id"], graph["chapter_id"]
    batch = graph["source"].get("batch_id")
    if batch:
        row = db.execute(
            "SELECT chapters_json FROM story_plot_batches WHERE project_id=? AND id=? AND session_id=?",
            (pid, batch, sid),
        ).fetchone()
        items = json.loads(row["chapters_json"]) if row else []
        at = next((i for i, item in enumerate(items) if item["graph_id"] == graph["id"]), None)
        if at is None or (at + 1 < len(items) and items[at + 1]["chapter_id"] != chapter["id"]):
            return False
    blueprint, diagnostics = chapter_blueprint_projection(chapter)
    if any(d["code"] == "invalid_continuity" for d in diagnostics) or not _direct(blueprint, current):
        return False
    row = db.execute(
        """SELECT r.source_json, r.content_json, r.content_hash FROM story_plot_graphs g
           JOIN story_plot_workflows w ON w.project_id=g.project_id AND w.graph_id=g.id
           JOIN story_plot_revisions r ON r.project_id=g.project_id AND r.graph_id=g.id AND r.revision=g.revision
           WHERE g.project_id=? AND g.chapter_id=? AND w.status!='canceled'
           ORDER BY (w.session_id=? OR w.session_id='') DESC,g.updated_at DESC,g.id LIMIT 1""",
        (pid, chapter["id"], sid),
    ).fetchone()
    if not row:
        return True
    source = json.loads(row["source_json"])
    content = json.loads(row["content_json"])
    if canonical_hash(content) != row["content_hash"]:
        return False
    scenes = route_scenes(content)
    return (
        source.get("predecessor_id") == current
        and _direct(source.get("blueprint"), current)
        and (source.get("batch_dependency") or {}).get("kind") not in ("waiting", "unapplied_draft")
        and not (scenes and scenes[0].get("intentional_jump"))
    )


def successor(plots, graph, *, visible=None, expected=None):
    """Gate before opening prose. A saved binding may only recheck that same file."""
    if graph["project_id"] != plots.pid or not (visible or expected):
        return None
    with plots.store.transaction() as db:
        chapters = visible_chapters(plots.store)
        chapter = next((b for a, b in zip(chapters, chapters[1:]) if a["id"] == graph["chapter_id"]), None)
        if not chapter or not chapter.get("current_revision_id") or (visible and not visible(chapter["id"])):
            return None
        identity = canonical_hash([chapter["id"], chapter["note_path"], chapter["current_revision_id"]])
        if expected and expected.get("source") != identity:
            return None
        try:
            linked = _linked(db, graph, chapter)
        except (KeyError, TypeError, ValueError, AttributeError):
            # An unreadable neighboring plan must not break the current plot.
            return None
        if not linked:
            return None
        try:
            doc = plots.documents.get(chapter["id"])
        except (OSError, UnicodeError):
            return None
        opening = seam_body(doc["content"], doc["title"])[:640] if doc and doc["content_available"] else ""
        if not opening:
            return None
        binding = {"source": identity, "prose": content_fingerprint(doc["content"])}
        return (opening, binding) if not expected or expected == binding else None
