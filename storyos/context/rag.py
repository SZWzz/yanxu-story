"""Story-aware hybrid retrieval with hard visibility filters before ranking."""

from __future__ import annotations

import copy
import hashlib
import json
import math
import re
from typing import Any, Sequence
import uuid

from ..ai.provider import ModelRequest, Provider
from ..storage.db import ProjectSession, json_dumps
from .builder import ContextBudgetExceeded, ContextBundle
from .embeddings import EmbeddingProvider
from .reranker import RerankRequest, RerankerProvider


class IndexRebuildCanceled(RuntimeError):
    """The owner canceled an in-progress index build before activation."""


_INDEX_STATUS_CACHE: dict[str, tuple[int, dict[str, Any]]] = {}


def _index_status_cache_key(session: ProjectSession) -> str:
    return f"{session.database_path.resolve()}::{session.project_id}"


def invalidate_embedding_index_status_cache(session: ProjectSession) -> None:
    """Invalidate the process-local status snapshot after index writes."""

    _INDEX_STATUS_CACHE.pop(_index_status_cache_key(session), None)


def _tokens(value: str) -> set[str]:
    lowered = value.lower()
    tokens = {item for item in re.findall(r"[\w-]+", lowered, flags=re.UNICODE) if item}
    # ``\w`` treats a whole Chinese sentence as one token. Keep that useful
    # phrase token, but add overlapping CJK bigrams so queries such as
    # ``潮汐表`` still match ``查看潮汐表`` without a third-party segmenter.
    for segment in re.findall(r"[\u4e00-\u9fff]+", lowered):
        tokens.update(segment[index:index + 2] for index in range(max(0, len(segment) - 1)))
    return tokens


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


def _rerank_query(intent: dict) -> str:
    return " ".join(str(value) for value in intent.get("entities", [])) + " " + str(intent.get("query", ""))


def _validated_ranked_ids(ranked: Any, by_id: dict[str, dict]) -> tuple[list[str], dict[str, float]]:
    if hasattr(ranked, "ranked_ids"):
        ids = [str(item) for item in ranked.ranked_ids]
        scores = {str(key): float(value) for key, value in dict(getattr(ranked, "scores", {})).items()}
    else:
        values = ranked.get("ranked", ranked.get("order", [])) if isinstance(ranked, dict) else ranked
        ids = [str(item.get("id")) if isinstance(item, dict) else str(item) for item in values] if isinstance(values, list) else []
        scores = {str(item.get("id")): float(item["score"]) for item in values if isinstance(item, dict) and item.get("id") is not None and item.get("score") is not None} if isinstance(values, list) else {}
    if not ids or len(ids) != len(set(ids)) or any(item_id not in by_id for item_id in ids):
        return [], {}
    return ids, {item_id: score for item_id, score in scores.items() if item_id in by_id}


def rerank_candidates(candidates: list[dict], intent: dict, provider: RerankerProvider | Provider | None = None, *, model: str = "") -> list[dict]:
    """Optionally ask an LLM to reorder already filtered candidates."""

    deterministic = sorted(
        (dict(candidate) for candidate in candidates),
        key=lambda candidate: (-float(candidate.get("score", 0)), str(candidate.get("id", candidate.get("chapter_id", "")))),
    )
    if provider is None or not deterministic:
        return deterministic
    try:
        by_id = {str(item.get("id", item.get("chapter_id"))): item for item in deterministic}
        if hasattr(provider, "rerank"):
            request = RerankRequest(
                query=_rerank_query(intent).strip(),
                documents=tuple({"id": item_id, "text": str(by_id[item_id].get("text", ""))} for item_id in by_id),
                top_n=len(by_id),
            )
            reranked = provider.rerank(request)
        else:
            request = ModelRequest(
                prompt=json_dumps({"intent": intent, "candidates": [{"id": item.get("id", item.get("chapter_id")), "score": item.get("score", 0), "text": item.get("text", "")} for item in deterministic]}),
                output_mode="json",
                model=model or "reranker",
                max_tokens=1200,
            )
            reranked = provider.generate(request)
            reranked = reranked.output
        ids, rerank_scores = _validated_ranked_ids(reranked, by_id)
        if not ids:
            return deterministic
        ordered = []
        for item_id in ids:
            item = dict(by_id[item_id])
            if item_id in rerank_scores:
                item["rerank_score"] = rerank_scores[item_id]
            ordered.append(item)
        return ordered + [item for item in deterministic if str(item.get("id", item.get("chapter_id"))) not in set(ids)]
    except Exception:
        return deterministic


def retrieve_story_context(
    session: ProjectSession,
    *,
    chapter_id: str,
    intent: dict,
    scope: str = "pov",
    max_chars: int = 12000,
    embedding_provider: EmbeddingProvider | None = None,
    reranker_provider: RerankerProvider | Provider | None = None,
    reranker_model: str | None = None,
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
    _apply_vector_scores(session, candidates, intent, embedding_provider)
    resolved_reranker_model = str(reranker_model or "")
    if reranker_provider is None:
        try:
            from .settings import get_rag_settings, reranker_for

            settings = get_rag_settings(session.project_id, session=session)
            if reranker_model is None:
                resolved_reranker_model = settings.reranker_model
            reranker_provider = reranker_for(session.project_id, session=session)
        except Exception:
            # A configured reranker is an optional second-stage enhancement;
            # keyword/vector ranking remains authoritative when it is absent.
            reranker_provider = None
    ranked = rerank_candidates(candidates, intent, provider=reranker_provider, model=resolved_reranker_model)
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


def _content_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _chunks_content_sha256(texts: Sequence[str]) -> str:
    return hashlib.sha256(json_dumps([_content_sha256(text) for text in texts]).encode("utf-8")).hexdigest()


def _cosine(left: Sequence[float], right: Sequence[float]) -> float:
    if len(left) != len(right) or not left or not right:
        return 0.0
    numerator = sum(float(a) * float(b) for a, b in zip(left, right))
    left_norm = math.sqrt(sum(float(value) * float(value) for value in left))
    right_norm = math.sqrt(sum(float(value) * float(value) for value in right))
    if not left_norm or not right_norm:
        return 0.0
    return numerator / (left_norm * right_norm)


def _active_index(session: ProjectSession) -> dict[str, Any] | None:
    status = get_embedding_index_status(session)
    return status.get("active")


def _apply_vector_scores(
    session: ProjectSession,
    candidates: list[dict[str, Any]],
    intent: dict[str, Any],
    embedding_provider: EmbeddingProvider | None,
) -> None:
    active = _active_index(session)
    if not active or active.get("stale"):
        return
    query = " ".join(str(value) for value in intent.get("entities", [])) + " " + str(intent.get("query", ""))
    if not query.strip():
        return
    if embedding_provider is None:
        try:
            from .settings import provider_for

            embedding_provider = provider_for(session.project_id, session=session)
        except Exception:
            # Vector retrieval is an optional enhancement. The deterministic
            # candidates built above remain authoritative when a provider is
            # unavailable or disabled.
            return
    if (
        str(getattr(embedding_provider, "name", "")) != str(active.get("provider", ""))
        or str(getattr(embedding_provider, "model", "")) != str(active.get("model", ""))
        or int(getattr(embedding_provider, "dimensions", 0)) != int(active.get("dimensions", 0))
    ):
        return
    try:
        try:
            batch = embedding_provider.embed([query], task="query")
        except TypeError:
            batch = embedding_provider.embed([query])
        if int(getattr(batch, "dimensions", 0)) != int(active.get("dimensions", 0)):
            return
        active_revision = str(active.get("model_revision", ""))
        batch_revision = str(getattr(batch, "model_revision", "") or getattr(embedding_provider, "model", ""))
        if active_revision and batch_revision != active_revision:
            return
        query_vector = batch.vectors[0]
        rows_by_source = {f"{item['chapter_id']}\0{item['revision_id']}": item for item in candidates}
        connection = session.connect()
        try:
            rows = connection.execute(
                """SELECT source_ref_json, embedding_json
                   FROM memory_chunks
                   WHERE project_id = ? AND index_generation = ? AND embedding_json IS NOT NULL""",
                (session.project_id, active["index_generation"]),
            ).fetchall()
        finally:
            connection.close()
        for row in rows:
            try:
                source_ref = json.loads(row[0] or "{}")
                vector = json.loads(row[1] or "[]")
                key = f"{source_ref.get('chapter_id')}\0{source_ref.get('revision_id')}"
                candidate = rows_by_source.get(key)
                if candidate is None:
                    continue
                score = _cosine(query_vector, vector)
                candidate["vector_score"] = score
                candidate["score"] += max(0.0, score) * 4.0
                if score > 0 and candidate["retrieval_channel"] == "chapter":
                    candidate["retrieval_channel"] = "vector"
            except (TypeError, ValueError, json.JSONDecodeError):
                continue
    except Exception:
        return


def _chapter_embedding_chunks(session: ProjectSession, *, chunker_version: str = "v1") -> list[dict[str, Any]]:
    rows = _chapter_rows(session)
    return [
        {
            "id": row[0],
            "text": f"{row[1]}\n{row[5]}",
            "source_ref": {"chapter_id": row[0], "revision_id": row[4], "display_order": row[3], "pov": row[2]},
            "chunker_version": chunker_version,
        }
        for row in rows
    ]


def get_embedding_index_status(session: ProjectSession) -> dict[str, Any]:
    cache_key = _index_status_cache_key(session)
    workspace_revision = session.refresh().workspace_revision
    cached = _INDEX_STATUS_CACHE.get(cache_key)
    if cached is not None and cached[0] == workspace_revision:
        return copy.deepcopy(cached[1])
    connection = session.connect()
    try:
        rows = connection.execute(
            """SELECT i.index_generation, i.provider, i.model, i.dimensions, i.normalization,
                      i.content_sha256, i.model_revision, i.chunker_version, i.status, i.activated,
                      i.created_at, COUNT(c.id) AS chunk_count
               FROM embedding_indexes i
               LEFT JOIN memory_chunks c ON c.project_id = i.project_id AND c.index_generation = i.index_generation
               WHERE i.project_id = ?
               GROUP BY i.rowid
               ORDER BY i.activated DESC, i.rowid DESC""",
            (session.project_id,),
        ).fetchall()
    finally:
        connection.close()
    indexes = [
        {
            "index_generation": row[0],
            "provider": row[1],
            "model": row[2],
            "dimensions": int(row[3]),
            "normalization": row[4],
            "content_sha256": row[5],
            "model_revision": row[6],
            "chunker_version": row[7],
            "status": row[8],
            "activated": bool(row[9]),
            "created_at": row[10],
            "chunk_count": int(row[11]),
        }
        for row in rows
    ]
    active = next((item for item in indexes if item["activated"] and item["status"] == "ready"), None)
    if active:
        expected = _chunks_content_sha256([str(item["text"]) for item in _chapter_embedding_chunks(session, chunker_version=active["chunker_version"])])
        active["stale"] = expected != active["content_sha256"]
    building = next((item for item in indexes if item["status"] == "building"), None)
    result = {
        "active": active,
        "building": building,
        "rebuild_recommended": bool(active and active.get("stale")),
        "indexes": indexes,
    }
    _INDEX_STATUS_CACHE[cache_key] = (workspace_revision, result)
    return copy.deepcopy(result)


def rebuild_embedding_index(
    session: ProjectSession,
    *,
    provider: EmbeddingProvider,
    model_revision: str = "",
    chunker_version: str = "v1",
    index_generation: str | None = None,
    progress: Any | None = None,
    is_canceled: Any | None = None,
    batch_size: int = 32,
) -> dict[str, Any]:
    chunks = _chapter_embedding_chunks(session, chunker_version=chunker_version)
    if index_generation is None:
        index_generation = "idx-" + uuid.uuid4().hex[:16]
    active = _active_index(session)
    return index_embeddings(
        session,
        index_generation=index_generation,
        model_revision=model_revision,
        chunker_version=chunker_version,
        chunks=chunks,
        provider=provider,
        progress=progress,
        is_canceled=is_canceled,
        batch_size=batch_size,
        reuse_from_index_generation=active["index_generation"] if active else None,
    )


def _reusable_embeddings(
    session: ProjectSession,
    *,
    index_generation: str | None,
    provider: EmbeddingProvider,
    model_revision: str,
    chunker_version: str,
) -> dict[tuple[str, str], list[float]]:
    """Load safe document vectors from the active generation for reuse.

    Reuse is intentionally conservative: provider identity, dimensions,
    model revision, chunker version, source identity, and content hash must
    all match. A changed provider or chunker therefore performs a clean build.
    """

    if not index_generation:
        return {}
    expected_revision = str(model_revision or getattr(provider, "model", ""))
    connection = session.connect()
    try:
        index = connection.execute(
            """SELECT provider, model, dimensions, model_revision, chunker_version
               FROM embedding_indexes
               WHERE project_id = ? AND index_generation = ? AND status = 'ready'""",
            (session.project_id, index_generation),
        ).fetchone()
        if index is None or (
            str(index[0]) != str(getattr(provider, "name", ""))
            or str(index[1]) != str(getattr(provider, "model", ""))
            or int(index[2]) != int(getattr(provider, "dimensions", 0))
            or str(index[3] or "") != expected_revision
            or str(index[4] or "v1") != str(chunker_version)
        ):
            return {}
        rows = connection.execute(
            """SELECT source_ref_json, content_sha256, embedding_json,
                      embedding_provider, embedding_model, embedding_dimensions,
                      chunker_version
               FROM memory_chunks
               WHERE project_id = ? AND index_generation = ? AND embedding_json IS NOT NULL""",
            (session.project_id, index_generation),
        ).fetchall()
    finally:
        connection.close()
    reusable: dict[tuple[str, str], list[float]] = {}
    for row in rows:
        if (
            str(row[3] or "") != str(getattr(provider, "name", ""))
            or str(row[4] or "") != str(getattr(provider, "model", ""))
            or int(row[5] or 0) != int(getattr(provider, "dimensions", 0))
            or str(row[6] or "v1") != str(chunker_version)
        ):
            continue
        try:
            vector = json.loads(row[2] or "[]")
        except (TypeError, ValueError, json.JSONDecodeError):
            continue
        if not isinstance(vector, list) or len(vector) != int(getattr(provider, "dimensions", 0)):
            continue
        reusable[(str(row[0] or "{}"), str(row[1] or ""))] = [float(value) for value in vector]
    return reusable


def index_embeddings(
    session: ProjectSession,
    *,
    index_generation: str,
    chunks: list[dict],
    provider: EmbeddingProvider,
    model_revision: str = "",
    chunker_version: str = "v1",
    progress: Any | None = None,
    is_canceled: Any | None = None,
    batch_size: int = 32,
    reuse_from_index_generation: str | None = None,
) -> dict:
    if not str(index_generation).strip() or not isinstance(chunks, list):
        raise ValueError("index_generation and chunks are required")
    invalidate_embedding_index_status_cache(session)
    batch_size = max(1, min(int(batch_size or 32), 256))
    texts = [str(chunk.get("text", chunk.get("normalized_text", ""))) for chunk in chunks]
    content_sha256 = _chunks_content_sha256(texts)
    chunker_version = str(chunker_version or "v1")
    if is_canceled and is_canceled():
        raise IndexRebuildCanceled("index rebuild canceled")

    # The build row is never activated until every batch has been written. A
    # previous active generation therefore remains usable if this build fails.
    with session.transaction() as connection:
        connection.execute(
            """INSERT INTO embedding_indexes
               (id, project_id, index_generation, provider, model, dimensions, normalization,
                content_sha256, model_revision, chunker_version, status, activated)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'building', 0)
               ON CONFLICT(project_id, index_generation) DO UPDATE SET
                 provider=excluded.provider, model=excluded.model, dimensions=excluded.dimensions,
                 normalization=excluded.normalization, content_sha256=excluded.content_sha256,
                 model_revision=excluded.model_revision, chunker_version=excluded.chunker_version,
                 status='building', activated=0""",
            (f"embedding-index-{uuid.uuid4()}", session.project_id, index_generation, provider.name, provider.model, int(provider.dimensions), "none", content_sha256, str(model_revision or provider.model), chunker_version),
        )
        connection.execute("DELETE FROM memory_chunks WHERE project_id = ? AND index_generation = ?", (session.project_id, index_generation))

    first_batch = None
    completed = 0
    reused_count = 0
    reusable = _reusable_embeddings(
        session,
        index_generation=reuse_from_index_generation,
        provider=provider,
        model_revision=model_revision,
        chunker_version=chunker_version,
    )
    try:
        for start in range(0, len(chunks), batch_size):
            if is_canceled and is_canceled():
                raise IndexRebuildCanceled("index rebuild canceled")
            current_chunks = chunks[start : start + batch_size]
            current_texts = texts[start : start + batch_size]
            vectors: list[list[float] | None] = [None] * len(current_chunks)
            missing_positions: list[int] = []
            missing_texts: list[str] = []
            for local_position, chunk in enumerate(current_chunks):
                source_ref = chunk.get("source_ref", chunk.get("source", {}))
                source_json = json_dumps(source_ref if isinstance(source_ref, dict) else {"ref": str(source_ref)})
                reusable_vector = reusable.get((source_json, _content_sha256(current_texts[local_position])))
                if reusable_vector is None:
                    missing_positions.append(local_position)
                    missing_texts.append(current_texts[local_position])
                else:
                    vectors[local_position] = reusable_vector
                    reused_count += 1
            if missing_texts:
                try:
                    batch = provider.embed(missing_texts, task="document")
                except TypeError:
                    batch = provider.embed(missing_texts)
                if len(batch.vectors) != len(missing_texts):
                    raise ValueError("embedding result count does not match chunks")
                for local_position, vector in zip(missing_positions, batch.vectors):
                    vectors[local_position] = vector
            else:
                batch = first_batch or type(
                    "ReusedBatch",
                    (),
                    {
                        "provider": provider.name,
                        "model": provider.model,
                        "dimensions": int(provider.dimensions),
                        "normalization": "none",
                    },
                )()
            if first_batch is None:
                first_batch = batch
                model_revision = str(model_revision or getattr(batch, "model_revision", "") or batch.model)
                with session.transaction() as connection:
                    connection.execute(
                        """UPDATE embedding_indexes
                           SET provider = ?, model = ?, dimensions = ?, normalization = ?, model_revision = ?
                           WHERE project_id = ? AND index_generation = ?""",
                        (batch.provider, batch.model, batch.dimensions, batch.normalization, model_revision, session.project_id, index_generation),
                    )
            elif (batch.provider, batch.model, int(batch.dimensions)) != (first_batch.provider, first_batch.model, int(first_batch.dimensions)):
                raise ValueError("embedding metadata changed during index rebuild")
            if any(vector is None for vector in vectors):
                raise ValueError("embedding result contains an empty vector")
            if int(batch.dimensions) != int(provider.dimensions):
                raise ValueError("embedding dimensions do not match provider")
            with session.transaction() as connection:
                for position, (chunk, vector) in enumerate(zip(current_chunks, vectors), start=start):
                    assert vector is not None
                    if len(vector) != int(batch.dimensions):
                        raise ValueError("embedding vector dimensions do not match metadata")
                    source_ref = chunk.get("source_ref", chunk.get("source", {}))
                    memory_id = chunk.get("memory_id")
                    chunk_id = f"embedding-{index_generation}-{chunk.get('id', uuid.uuid4())}"
                    text = texts[position]
                    connection.execute(
                        """INSERT OR REPLACE INTO memory_chunks
                           (id, project_id, memory_id, source_ref_json, normalized_text, lexical_terms, embedding_json,
                            embedding_provider, embedding_model, embedding_dimensions, index_generation, content_sha256, chunker_version)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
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
                            _content_sha256(text),
                            chunker_version,
                        ),
                    )
            invalidate_embedding_index_status_cache(session)
            completed += len(current_chunks)
            if progress:
                progress(completed, len(chunks))

        if is_canceled and is_canceled():
            raise IndexRebuildCanceled("index rebuild canceled")
        if first_batch is None:
            # Empty books still produce a valid, searchable empty generation.
            first_batch = type(
                "EmptyBatch",
                (),
                {"provider": provider.name, "model": provider.model, "dimensions": int(provider.dimensions), "normalization": "none"},
            )()
            model_revision = str(model_revision or provider.model)
        with session.transaction() as connection:
            connection.execute("UPDATE embedding_indexes SET activated = 0 WHERE project_id = ?", (session.project_id,))
            connection.execute("UPDATE embedding_indexes SET activated = 1, status = 'ready', model_revision = ? WHERE project_id = ? AND index_generation = ?", (str(model_revision or first_batch.model), session.project_id, index_generation))
        invalidate_embedding_index_status_cache(session)
        return {"index_generation": index_generation, "provider": first_batch.provider, "model": first_batch.model, "dimensions": first_batch.dimensions, "count": len(chunks), "reused": reused_count, "content_sha256": content_sha256, "model_revision": str(model_revision or first_batch.model), "chunker_version": chunker_version, "status": "ready"}
    except IndexRebuildCanceled:
        with session.transaction() as connection:
            connection.execute("UPDATE embedding_indexes SET status = 'canceled', activated = 0 WHERE project_id = ? AND index_generation = ?", (session.project_id, index_generation))
        invalidate_embedding_index_status_cache(session)
        raise
    except Exception:
        with session.transaction() as connection:
            connection.execute("UPDATE embedding_indexes SET status = 'failed', activated = 0 WHERE project_id = ? AND index_generation = ?", (session.project_id, index_generation))
        invalidate_embedding_index_status_cache(session)
        raise
