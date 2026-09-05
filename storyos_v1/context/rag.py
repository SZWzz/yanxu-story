"""Story-aware hybrid retrieval with hard visibility filters before ranking."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Sequence
import uuid

from ..ai.provider import ModelRequest, Provider
from ..storage.db import ProjectSession, json_dumps
from .builder import ContextBudgetExceeded, ContextBundle
from .embeddings import EmbeddingProvider


def _tokens(value: str) -> set[str]:
    return {item for item in re.findall(r"[\w-]+", value.lower(), flags=re.UNICODE) if item}


def _chapter_rows(session: ProjectSession) -> list[Any]:
    connection = session.connect()
    try:
        return connection.execute(
            """SELECT c.id, c.title, c.pov, c.display_order, c.current_revision_id, r.body
               FROM chapters c JOIN chapter_revisions r ON r.id = c.current_revision_id
               WHERE c.project_id = ? ORDER BY c.display_order""",
            (session.project_id,),
        ).fetchall()
    finally:
        connection.close()


def _thread_sources(session: ProjectSession, requested: set[str], rows: Sequence[Any], target_order: int) -> tuple[set[str], set[int]]:
    if not requested:
        return set(), set()
    connection = session.connect()
    try:
        threads = connection.execute("SELECT id, payload_json FROM plot_threads WHERE project_id = ?", (session.project_id,)).fetchall()
    finally:
        connection.close()
    order_to_id = {int(row[3]): row[0] for row in rows}
    found: set[str] = set()
    orders: set[int] = set()
    for row in threads:
        if row[0] not in requested:
            continue
        found.add(row[0])
        try:
            payload = json.loads(row[1])
        except json.JSONDecodeError:
            payload = {}
        if not isinstance(payload, dict):
            continue
        values: list[int] = []
        for key in ("first_seen_chapter", "first_seen", "start_chapter", "chapter"):
            if payload.get(key) is not None:
                try:
                    values.append(int(payload[key]))
                except (TypeError, ValueError):
                    pass
        if payload.get("last_seen_chapter") is not None:
            try:
                values.append(int(payload["last_seen_chapter"]))
            except (TypeError, ValueError):
                pass
        if not values:
            continue
        start, end = min(values), min(max(values), target_order)
        orders.update(range(start, end + 1))
    return found, {order_to_id[order] for order in orders if order in order_to_id}


def rerank_candidates(candidates: list[dict], intent: dict, provider: Provider | None = None) -> list[dict]:
    """Optionally ask an LLM to reorder already filtered candidates."""

    deterministic = sorted(
        (dict(candidate) for candidate in candidates),
        key=lambda candidate: (-float(candidate.get("score", 0)), str(candidate.get("id", candidate.get("chapter_id", "")))),
    )
    if provider is None or not deterministic:
        return deterministic
    try:
        request = ModelRequest(
            prompt=json_dumps({"intent": intent, "candidates": [{"id": item.get("id", item.get("chapter_id")), "score": item.get("score", 0), "text": item.get("text", "")} for item in deterministic]}),
            output_mode="json",
            model="reranker",
            max_tokens=1200,
        )
        result = provider.generate(request)
        output = result.output
        ranked = output.get("ranked", output.get("order", [])) if isinstance(output, dict) else output
        ids = [str(item.get("id")) if isinstance(item, dict) else str(item) for item in ranked] if isinstance(ranked, list) else []
        by_id = {str(item.get("id", item.get("chapter_id"))): item for item in deterministic}
        if not ids or any(item_id not in by_id for item_id in ids):
            return deterministic
        return [by_id[item_id] for item_id in ids] + [item for item in deterministic if str(item.get("id", item.get("chapter_id"))) not in set(ids)]
    except Exception:
        return deterministic


def retrieve_story_context(
    session: ProjectSession,
    *,
    chapter_id: str,
    intent: dict,
    scope: str = "pov",
    max_chars: int = 12000,
) -> ContextBundle:
    if scope not in {"author", "pov"} or not isinstance(intent, dict) or max_chars < 1:
        raise ValueError("invalid context request")
    rows = _chapter_rows(session)
    target = next((row for row in rows if row[0] == chapter_id), None)
    if target is None:
        raise ValueError("chapter_not_found")
    requested_threads = {str(value) for value in intent.get("thread_ids", [])}
    found_threads, thread_chapters = _thread_sources(session, requested_threads, rows, int(target[3]))
    query_tokens = _tokens(" ".join(str(value) for value in intent.get("entities", [])) + " " + str(intent.get("query", "")))
    candidates: list[dict[str, Any]] = []
    for row in rows:
        if int(row[3]) > int(target[3]):
            continue
        if scope == "pov" and row[2] != target[2]:
            continue
        body = str(row[5])
        body_tokens = _tokens(body)
        score = 1.0 + float(len(query_tokens & body_tokens))
        channel = "chapter"
        if row[0] in thread_chapters:
            score += 10.0
            channel = "thread"
        if query_tokens & body_tokens:
            channel = "entity" if channel == "chapter" else channel
        candidates.append(
            {
                "id": row[0],
                "chapter_id": row[0],
                "revision_id": row[4],
                "title": row[1],
                "body": body,
                "text": body,
                "pov": row[2],
                "display_order": row[3],
                "score": score,
                "retrieval_channel": channel,
                "evidence_status": "current",
                "source_ref": {"chapter_id": row[0], "revision_id": row[4]},
            }
        )
    ranked = rerank_candidates(candidates, intent)
    visible: list[dict[str, Any]] = []
    omitted: list[dict[str, Any]] = []
    used = 0
    for item in ranked:
        rendered = f"## {item['title']}\n{item['body']}"
        extra = len(rendered) + (2 if visible else 0)
        if used + extra > max_chars:
            omitted.append({"chapter_id": item["chapter_id"], "reason": "context_budget"})
            continue
        visible.append(item)
        used += extra
    if not visible and ranked:
        raise ContextBudgetExceeded(f"context budget exceeded: {len(ranked[0]['body'])} > {max_chars}")
    manifest = {
        "project_id": session.project_id,
        "chapter_id": chapter_id,
        "scope": scope,
        "workspace_revision": session.refresh().workspace_revision,
        "threads": sorted(found_threads),
        "sources": [{"chapter_id": item["chapter_id"], "revision_id": item["revision_id"]} for item in visible],
        "omitted_sources": omitted,
    }
    model_input = "\n\n".join(f"## {item['title']}\n{item['body']}" for item in visible)
    fingerprint = hashlib.sha256(json_dumps({"manifest": manifest, "model_input": model_input}).encode("utf-8")).hexdigest()
    return ContextBundle(manifest, tuple(visible), model_input, fingerprint)


def index_embeddings(session: ProjectSession, *, index_generation: str, chunks: list[dict], provider: EmbeddingProvider) -> dict:
    if not str(index_generation).strip() or not isinstance(chunks, list):
        raise ValueError("index_generation and chunks are required")
    texts = [str(chunk.get("text", chunk.get("normalized_text", ""))) for chunk in chunks]
    batch = provider.embed(texts)
    if len(batch.vectors) != len(chunks):
        raise ValueError("embedding result count does not match chunks")
    with session.transaction() as connection:
        connection.execute(
            """INSERT INTO embedding_indexes (id, project_id, index_generation, provider, model, dimensions, normalization)
               VALUES (?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(project_id, index_generation) DO UPDATE SET provider=excluded.provider, model=excluded.model, dimensions=excluded.dimensions, normalization=excluded.normalization""",
            (f"embedding-index-{uuid.uuid4()}", session.project_id, index_generation, batch.provider, batch.model, batch.dimensions, batch.normalization),
        )
        for position, (chunk, vector) in enumerate(zip(chunks, batch.vectors)):
            source_ref = chunk.get("source_ref", chunk.get("source", {}))
            memory_id = chunk.get("memory_id")
            chunk_id = f"embedding-{index_generation}-{chunk.get('id', uuid.uuid4())}"
            text = texts[position]
            connection.execute(
                """INSERT OR REPLACE INTO memory_chunks
                   (id, project_id, memory_id, source_ref_json, normalized_text, lexical_terms, embedding_json, embedding_provider, embedding_model, embedding_dimensions, index_generation)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    chunk_id,
                    session.project_id,
                    memory_id,
                    json_dumps(source_ref if isinstance(source_ref, dict) else {"ref": str(source_ref)}),
                    text,
                    " ".join(sorted(_tokens(text))),
                    json_dumps(vector),
                    batch.provider,
                    batch.model,
                    batch.dimensions,
                    index_generation,
                ),
            )
    return {"index_generation": index_generation, "provider": batch.provider, "model": batch.model, "dimensions": batch.dimensions, "count": len(chunks), "status": "ready"}
