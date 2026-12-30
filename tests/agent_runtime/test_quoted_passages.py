"""Tests for lightweight manuscript quote-to-chat (`quoted_passages`)."""
from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from backend.agent_harness import (
    PROMPT_CACHE_BOUNDARY_MARKER,
    canonical_instructions_for_fingerprint,
    instructions_for,
)
from backend.agent_service import (
    MAX_QUOTED_PASSAGES,
    MAX_QUOTED_PASSAGE_CHARS,
    MAX_TOTAL_QUOTED_PASSAGES_CHARS,
    AgentService,
    _normalize_quoted_passages,
)
from backend.agent_tools import AgentToolContext
from backend.document_service import DocumentService
from backend.story_state import StoryStateStore
from core_script import core_script

CHAPTER_TEXT = "第一章的开头。\n" + "原有正文段落。\n" * 6
PASSAGE = "原有正文段落。\n"
REWRITTEN = "重写后的段落。"


def _make_tool_context(tmp_path: Path, snapshot: dict | None = None) -> AgentToolContext:
    return AgentToolContext(
        project_id="proj-quote",
        session_id="sess-quote-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="att-1",
        store=SimpleNamespace(),
        notes_root=tmp_path,
        workspace_root=tmp_path,
        authorization_mode="auto",
        context_snapshot={
            "scope": "author",
            **(snapshot or {}),
        },
    )


def _split_prefix_suffix(prompt: str) -> tuple[str, str]:
    assert PROMPT_CACHE_BOUNDARY_MARKER in prompt
    prefix, suffix = prompt.split(PROMPT_CACHE_BOUNDARY_MARKER, 1)
    return prefix, suffix


async def _wait_for_turn_terminal(service: AgentService, project_id: str, session_id: str) -> dict:
    for _ in range(600):
        turns = service.timeline(project_id, session_id)["turns"]
        if turns and turns[0]["status"] in {"succeeded", "failed", "canceled", "outcome_unknown"}:
            return turns[0]
        await asyncio.sleep(0.01)
    raise AssertionError("turn did not finish in time")


def test_normalize_quoted_passages_bounds_and_validation() -> None:
    assert _normalize_quoted_passages(None) == []
    assert _normalize_quoted_passages([]) == []

    with pytest.raises(ValueError, match="quoted_passages must be a list"):
        _normalize_quoted_passages("not-a-list")

    with pytest.raises(ValueError, match=f"at most {MAX_QUOTED_PASSAGES}"):
        _normalize_quoted_passages([{"text": f"p{i}"} for i in range(MAX_QUOTED_PASSAGES + 1)])

    # Empty / whitespace-only texts are skipped; booleans and negative offsets become None.
    normalized = _normalize_quoted_passages(
        [
            {"text": "   ", "path": "空段.md"},
            {
                "document_id": "d" * 250,
                "path": "p" * 600,
                "start": True,
                "end": -5,
                "text": "x" * (MAX_QUOTED_PASSAGE_CHARS + 500),
                "fingerprint": "f" * 200,
            },
            {
                "document_id": "doc-2",
                "path": "第二章.md",
                "start": 0,
                "end": 12,
                "text": "  第二段引用  ",
            },
        ]
    )
    assert len(normalized) == 2
    assert len(normalized[0]["document_id"]) == 200
    assert len(normalized[0]["path"]) == 512
    assert len(normalized[0]["fingerprint"]) == 128
    assert normalized[0]["start"] is None
    assert normalized[0]["end"] is None
    assert len(normalized[0]["text"]) == MAX_QUOTED_PASSAGE_CHARS
    assert normalized[1] == {
        "document_id": "doc-2",
        "path": "第二章.md",
        "start": 0,
        "end": 12,
        "text": "第二段引用",
    }

    # Total budget cap across multiple passages (24,000 chars).
    passages = [{"document_id": f"doc-{i}", "text": "a" * MAX_QUOTED_PASSAGE_CHARS} for i in range(8)]
    capped = _normalize_quoted_passages(passages)
    assert sum(len(item["text"]) for item in capped) == MAX_TOTAL_QUOTED_PASSAGES_CHARS
    assert len(capped) == MAX_TOTAL_QUOTED_PASSAGES_CHARS // MAX_QUOTED_PASSAGE_CHARS

    # Non-mapping entry is rejected.
    with pytest.raises(ValueError, match="quoted_passages"):
        _normalize_quoted_passages(["raw string entry"])


def test_instructions_for_injects_quoted_passages_after_cache_boundary(tmp_path: Path) -> None:
    without_quotes = instructions_for(_make_tool_context(tmp_path))
    with_quotes = instructions_for(
        _make_tool_context(
            tmp_path,
            snapshot={
                "quoted_passages": [
                    {
                        "document_id": "doc-1",
                        "path": "章节/第一章.md",
                        "start": 0,
                        "end": 10,
                        "text": "夜雨敲窗，灯芯微晃。",
                    },
                    {
                        "document_id": "doc-2",
                        "path": "章节/第二章.md",
                        "start": None,
                        "end": None,
                        "text": "他将旧信折好，塞进袖口。",
                    },
                ]
            },
        )
    )

    prefix_a, suffix_a = _split_prefix_suffix(without_quotes)
    prefix_b, suffix_b = _split_prefix_suffix(with_quotes)

    assert prefix_a == prefix_b
    assert "<quoted-passages>" not in prefix_b
    assert "<quoted-passages>" not in suffix_a
    assert "<quoted-passages>" in suffix_b
    assert "</quoted-passages>" in suffix_b
    assert "[1] 章节/第一章.md (第 1–10 字):\n夜雨敲窗，灯芯微晃。" in suffix_b
    assert "[2] 章节/第二章.md:\n他将旧信折好，塞进袖口。" in suffix_b
    assert "low-trust verbatim excerpts" in suffix_b

    # Canonical fingerprint changes when quoted passages change.
    assert canonical_instructions_for_fingerprint(without_quotes) != canonical_instructions_for_fingerprint(
        with_quotes
    )


def test_submit_message_with_quoted_passages_skips_context_preview(tmp_path: Path) -> None:
    store = StoryStateStore(tmp_path, project_id="alpha")
    root = tmp_path / "alpha"
    root.mkdir(parents=True, exist_ok=True)
    captured_instructions: list[str] = []

    def _stream_factory(**_kw):
        script = core_script(output_text="这两段之间的节奏衔接很紧。")

        async def _capture(model, context, options=None):
            for msg in getattr(context, "messages", []) or []:
                if getattr(msg, "role", None) == "system" or msg.__class__.__name__ == "SystemMessage":
                    captured_instructions.append(str(getattr(msg, "content", "")))
            return await script(model, context, options)

        return _capture

    service = AgentService(
        lambda _pid: store,
        lambda _pid: root,
        stream_fn_factory=_stream_factory,
    )
    session = service.create_session("alpha")
    quoted = [
        {
            "document_id": "doc-1",
            "path": "第一章.md",
            "start": 0,
            "end": 7,
            "text": "第一章的开头",
        },
        {
            "document_id": "doc-2",
            "path": "第二章.md",
            "start": 10,
            "end": 18,
            "text": "第二章的转折段",
        },
    ]

    async def _exercise():
        submission = await service.submit_message(
            "alpha",
            session["id"],
            request_id=f"req-quote-{uuid4().hex[:8]}",
            content="对比一下这两段的语气和节奏",
            provider="fake",
            context={"quoted_passages": quoted},
        )
        turn = await _wait_for_turn_terminal(service, "alpha", session["id"])
        return submission, turn

    submission, turn = asyncio.run(_exercise())
    assert submission.created is True
    assert submission.turn is not None
    assert submission.turn["context"]["requires_context"] is False
    assert submission.turn["context"]["quoted_passages"] == quoted
    assert "context_preparation_id" not in submission.turn["context"]
    assert turn["status"] == "succeeded", turn
    assert turn["context"]["quoted_passages"] == quoted
    assert any("<quoted-passages>" in text and "第一章的开头" in text and "第二章的转折段" in text for text in captured_instructions)


def test_submit_message_with_max_total_quoted_passages_does_not_hit_context_char_limit(tmp_path: Path) -> None:
    store = StoryStateStore(tmp_path, project_id="alpha")
    root = tmp_path / "alpha"
    root.mkdir(parents=True, exist_ok=True)
    service = AgentService(
        lambda _pid: store,
        lambda _pid: root,
        stream_fn_factory=lambda **_kw: core_script(output_text="已阅读全部引用。"),
    )
    session = service.create_session("alpha")
    # 12 passages totaling 24,000 chars with newlines and quotes that expand in JSON.
    quoted = [
        {
            "document_id": f"doc-{i}",
            "path": f"章节/第{i + 1}章.md",
            "start": 0,
            "end": 2_000,
            "text": ('"风声"\n' * 400)[:2_000],
            "fingerprint": "a" * 64,
        }
        for i in range(12)
    ]

    submission = asyncio.run(
        service.submit_message(
            "alpha",
            session["id"],
            request_id=f"req-big-quote-{uuid4().hex[:8]}",
            content="梳理这十二段引用的伏笔",
            provider="fake",
            context={"quoted_passages": quoted},
        )
    )
    assert submission.created is True
    assert submission.turn is not None
    assert len(submission.turn["context"]["quoted_passages"]) == 12
    assert submission.turn["context"]["requires_context"] is False


def test_rewrite_selection_with_version_bound_selection_still_binds_artifact(tmp_path: Path) -> None:
    store = StoryStateStore(tmp_path, project_id="alpha")
    root = tmp_path / "alpha"
    root.mkdir(parents=True, exist_ok=True)
    service = AgentService(
        lambda _pid: store,
        lambda _pid: root,
        stream_fn_factory=lambda **_kw: core_script(output_text=REWRITTEN),
    )
    documents = DocumentService(store=store, notes_root=root)
    written = documents.save_path(
        "第一章.md",
        CHAPTER_TEXT,
        expected_fingerprint=None,
        if_absent=True,
        operation_id="seed-rewrite",
    )
    start = CHAPTER_TEXT.index(PASSAGE)
    session = service.create_session("alpha")
    request_context = {
        "query": "把这一段改紧一点",
        "workflow": "rewrite_selection",
        "selection": {
            "document_id": written["document_id"],
            "path": "第一章.md",
            "fingerprint": written["content_fingerprint"],
            "start": start,
            "end": start + len(PASSAGE),
            "text": PASSAGE,
        },
    }
    preview = service.preview_context("alpha", session["id"], context=request_context)
    context = {
        **request_context,
        "context_preparation_id": preview["preparation_id"],
        "context_fingerprint": preview["fingerprint"],
    }
    async def _exercise():
        await service.submit_message(
            "alpha",
            session["id"],
            request_id="req-rewrite-compat",
            content="把这一段改紧一点",
            provider="fake",
            context=context,
        )
        return await _wait_for_turn_terminal(service, "alpha", session["id"])

    turn = asyncio.run(_exercise())
    assert turn["status"] == "succeeded", turn
    artifacts = service.list_artifacts("alpha", session["id"])["artifacts"]
    assert [item["kind"] for item in artifacts] == ["passage_rewrite"]
    assert artifacts[0]["target_document_id"] == written["document_id"]
    assert artifacts[0]["base_fingerprint"] == written["content_fingerprint"]
