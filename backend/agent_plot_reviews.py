"""Read-only links from chapter boundaries to verified reads in the viewing conversation."""

from __future__ import annotations

import json
import re
import sqlite3

from .agent_store_transcript import AgentTranscriptStoreMixin
from .agent_store_util import AgentConflict
from .story_documents import content_fingerprint


_CHECK = r"(?:核对|复核|检查|对照|查验)"
_SEAM = r"(?:衔接|承接|过渡|接缝|连贯|接得上)"
_STEP = {"previous": -1, "next": 1}


def _request(row, chapters, position, neighbors):
    """A chapter read during ordinary drafting does not constitute a review."""
    if not isinstance(row["prompt"], str):
        return (), {}
    text = re.sub(r"\s+", "", row["prompt"])
    # Treat an explicit exclusion locally: "核对上章结尾，不用检查下章开头".
    text = re.sub(rf"(?:不(?:需要|要|用|必|需)?|无需|别)(?:再)?(?:{_CHECK}|看|管|考虑)[^，。,；;]*", "", text)
    seam = re.search(_SEAM, text)
    if not re.search(_CHECK, text) and not ("看看" in text and seam):
        return (), {}
    refs = json.loads(row["mentions"] or "[]")
    mentioned = {r["source_id"] for r in refs if isinstance(r, dict) and str(r.get("source_id")).startswith("chapter:")}

    def matches(doc):
        if mentioned:
            return mentioned == {"chapter:" + doc["id"]}
        if row["bound"]:
            return row["bound"] == doc["id"]
        title = re.sub(r"\s+", "", doc["title"])
        return title and "@" + title in text

    candidates = [position, *(position + _STEP[s] for s in neighbors)]
    origins = [i for i in candidates if matches(chapters[i])]
    if len(origins) != 1:
        return (), {}
    origin = origins[0]
    both = seam and re.search(r"上下章|前后章|前后文", text)
    sides = []
    for side, chapter, boundary in (
        ("previous", r"[上前]一?章", "结尾|末尾|收尾|章末"),
        ("next", r"[下后]一?章", "开头|开篇|开场|章首"),
    ):
        if both or re.search(rf"{chapter}的?(?:{boundary})", text) or (seam and re.search(chapter, text)):
            sides.append(side)
    if origin == position:
        return sides, {}
    # From the opposite page, require an unambiguous two- or three-chapter
    # check. All historical paths must still occupy the requested positions.
    targets = [origin + _STEP[s] for s in sides]
    if position not in targets or any(i < 0 or i >= len(chapters) for i in targets):
        return (), {}
    paths = {chapters[i]["id"]: chapters[i]["note_path"] for i in (origin, *targets)}
    return ("previous" if origin < position else "next",), paths


def _chapter_read(db, row, project_id):
    # The event projection truncates long results at 4,000 characters. Only
    # inspect the integrity-checked tool record, never return it to the UI.
    try:
        message = AgentTranscriptStoreMixin._read_transcript_payload(db, row)["message"]
        if (message["tool_name"] != "read_chapter" or message["is_error"] is not False
                or message["details"]["kind"] != "ok"):
            return None
        data = json.loads(message["content"][0]["text"])
        chapter, text = data["chapter"], data["content"]
        if (data["project_id"] != project_id or data["withheld"] != [] or not isinstance(chapter["id"], str)
                or not isinstance(text, str)
                or not text.strip() or not chapter["current_revision_id"]):
            return None
        return chapter["id"], chapter.get("note_path"), (chapter["current_revision_id"], content_fingerprint(text))
    except (AgentConflict, TypeError, ValueError, KeyError, IndexError, RecursionError):
        return None


def chat_reviews(store, session_id, current, previous, following, chapters):
    """Match both sides independently, within one successful attempt and one project."""
    if not session_id or not (previous or following) or not store.agent_db_path.is_file():
        return {}
    # A batch or an explicit predecessor may skip a chapter in manuscript order.
    position = next(i for i, chapter in enumerate(chapters) if chapter["id"] == current["id"])
    neighbors = {}
    for side, doc in (("previous", previous), ("next", following)):
        i = position + _STEP[side]
        if doc and 0 <= i < len(chapters) and chapters[i]["id"] == doc["id"]:
            neighbors[side] = doc
    if not neighbors:
        return {}
    documents = {
        doc["id"]: (doc["current_revision_id"], content_fingerprint(doc["content"]))
        for doc in (current, *neighbors.values()) if doc.get("content_available")
    }
    if current["id"] not in documents:
        return {}
    try:
        with store._open_agent_connection() as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA busy_timeout=50")
            return _lookup(db, store.project_id, session_id, chapters, position, neighbors, documents)
    except (sqlite3.Error, OSError):
        # A locked or older Agent database must not block the manuscript comparison.
        return {}


def _lookup(db, project_id, session_id, chapters, position, neighbors, documents):
    # Bound the indexed session window before unpacking any transcript data.
    rows = db.execute(
        """SELECT e.*, t.prompt,
                  coalesce(nullif(t.chapter_id,''),nullif(json_extract(t.context_json,'$.chapter_id'),''),s.chapter_id) AS bound,
                  json_extract(t.context_json,'$.mentioned_references') AS mentions
           FROM agent_v2_sessions s
           JOIN agent_v2_transcript_entries e ON e.project_id=s.project_id AND e.session_id=s.id
           JOIN agent_v2_turns t ON t.project_id=e.project_id AND t.session_id=e.session_id
                AND t.id=e.turn_id AND t.current_attempt_id=e.attempt_id
           WHERE s.project_id=? AND s.id=? AND s.archived=0
             AND e.sequence > s.transcript_committed_sequence-512 AND e.role='toolResult'
             AND e.payload_bytes <= 131072 AND t.status='succeeded' AND trim(t.assistant_text)!=''
             AND json_valid(t.context_json)
             AND coalesce(json_type(t.context_json,'$.mentioned_references'),'array')='array'
           ORDER BY e.sequence DESC LIMIT 128""",
        (project_id, session_id),
    )
    result, reads, requested = {}, {}, {}
    for row in rows:
        turn = row["turn_id"]
        if turn not in requested:
            requested[turn] = _request(row, chapters, position, neighbors)
        if not requested[turn][0]:
            continue
        read = _chapter_read(db, row, project_id)
        if read:
            reads.setdefault(turn, {}).setdefault(read[0], read[1:])
    current_id = chapters[position]["id"]
    for turn, seen in reads.items():
        sides, expected = requested[turn]
        if current_id not in seen or (expected and expected != {cid: item[0] for cid, item in seen.items()}):
            continue
        for side in sides:
            neighbor = neighbors.get(side)
            if not neighbor or side in result or neighbor["id"] not in seen or neighbor["id"] not in documents:
                continue
            fresh = all(seen[cid][1] == documents[cid] for cid in (current_id, neighbor["id"]))
            result[side] = {"session_id": session_id, "turn_id": turn, "status": "current" if fresh else "stale"}
        if len(result) == len(neighbors):
            break
    return result
