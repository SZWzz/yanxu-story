"""A conversation about a seam is evidence about two manuscripts, not approval."""

import asyncio
import json
import sqlite3

import pytest

from backend.agent_core.types import AssistantMessage, StopReason, ToolCall
from backend.agent_service import AgentService
from backend.agent_store import AgentStore
from backend.story_documents import ChapterDocumentAdapter
from backend.story_state import StoryStateStore
from core_script import CoreScript
from test_plot_dispatch import wait_terminal


@pytest.fixture
def scene(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.create_project(project_id="alpha", name="甲")
    docs = ChapterDocumentAdapter(tmp_path, store)
    chapters = [
        docs.create(note_path=f"{n}.md", title=title, content="雨夜。\n" * 1200 + title)
        for n, title in enumerate(("第一章", "第二章 雨中来信", "第三章"), 1)
    ]
    journal = AgentStore(store)
    sid = journal.create_session()["id"]
    return journal, sid, [docs.get(c["id"]) for c in chapters]


def _check(scene, prompt, *, reads=(0, 1, 2), bound=True, withheld=None, failed=False):
    journal, sid, chapters = scene
    center = chapters[1]["id"]
    context = {"chapter_id": center} if bound else {
        "mentioned_references": [{"source_id": "chapter:" + center, "kind": "chapter", "label": chapters[1]["title"]}]
    }
    turn = journal.create_turn(sid, request_id=prompt, prompt=prompt, context=context)
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    history = [{"role": "user", "content": prompt}]
    for i in reads:
        chapter = chapters[i]
        result = {
            "project_id": "alpha",
            "chapter": {k: chapter[k] for k in ("id", "current_revision_id", "content_hash", "note_path")},
            "content": chapter["content"],
            "scope": {"scope": "author"},
            "withheld": [{"reason": "blocked"}] if i == withheld else [],
        }
        history.append({
            "role": "toolResult", "tool_call_id": f"read-{i}", "tool_name": "read_chapter",
            "is_error": False, "details": {"kind": "ok"},
            "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
        })
    args = dict(attempt_id=attempt["id"], worker_id="worker", lease_token=attempt["lease_token"], result_history=history)
    if failed:
        journal.finalize_terminal(status="failed", error_code="provider_unavailable", **args)
    else:
        journal.finalize_success(assistant_text="上章收尾接得上。下章开头需要补一处过渡。", **args)
    return turn["id"]


def _reviews(scene, index=1, *, sequence=None):
    from backend.agent_plot_reviews import chat_reviews

    journal, sid, chapters = scene
    prev = chapters[index - 1] if index else None
    following = chapters[index + 1] if index + 1 < len(chapters) else None
    return chat_reviews(journal.story_store, sid, chapters[index], prev, following, sequence or chapters)


def test_reverse_lookup_only_reuses_requested_side_with_exact_reads_and_unchanged_paths(scene):
    _, _, chapters = scene
    turn = _check(scene, "核对上章结尾", reads=(1, 0))
    assert _reviews(scene, 0)["next"]["turn_id"] == turn
    assert not _reviews(scene, 2)
    chapters[0]["content"] += "正文已变。"
    assert _reviews(scene, 0)["next"]["status"] == "stale"
    chapters[0]["note_path"] = "a.md"
    assert not _reviews(scene, 0)


def test_reverse_lookup_rejects_ambiguous_extra_reads_or_missing_side(scene):
    _check(scene, "核对上章结尾")
    _check(scene, "核对上下章衔接", reads=(0, 1))
    assert not _reviews(scene, 0)


def test_nonadjacent_queue_and_reordered_chapters_do_not_match_a_chat_check(scene):
    _, _, chapters = scene
    _check(scene, "核对上下章衔接")
    reordered = [chapters[0], chapters[2], chapters[1]]
    assert not _reviews(scene, 0, sequence=reordered)
    assert not _reviews(scene, 1, sequence=reordered)
    chapters[2]["note_path"] = "renamed.md"
    assert not _reviews(scene, 0)


def test_unbound_chapter_mention_matches_both_seams_and_limits_the_projection(scene):
    journal, sid, chapters = scene
    turn = _check(scene, "@第二章 雨中来信 核对下第二章的上章结尾和下章开头", bound=False)
    receipt = {"session_id": sid, "turn_id": turn, "status": "current"}
    assert _reviews(scene) == {"previous": receipt, "next": receipt}
    assert not _reviews((journal, "", chapters))
    assert not _reviews((journal, journal.create_session()["id"], chapters))
    # An external file edit need not change the stored revision or content hash.
    chapters[0]["content"] += "变了。"
    assert _reviews(scene) == {"previous": {**receipt, "status": "stale"}, "next": receipt}
    chapters[1]["current_revision_id"] = "new-revision"
    assert all(item["status"] == "stale" for item in _reviews(scene).values())


def test_each_side_uses_its_own_latest_verified_conclusion(scene):
    before = _check(scene, "核对上一章结尾和本章开头")
    assert list(_reviews(scene)) == ["previous"]
    after = _check(scene, "请检查本章结尾和下一章开头")
    reviews = _reviews(scene)
    assert reviews["previous"]["turn_id"] == before
    assert reviews["next"]["turn_id"] == after


@pytest.mark.parametrize(("prompt", "checked"), [
    ("不用检查上章结尾，只核对下章开头。", "next"),
    ("核对上章结尾，不必检查下章开头。", "previous"),
    ("看看本章和下章是否衔接。", "next"),
])
def test_one_sided_conversation_excludes_the_other_boundary(scene, prompt, checked):
    journal, _, _ = scene
    turn = _check(scene, prompt)
    with journal._connect() as db:
        db.execute("UPDATE agent_v2_turns SET chapter_id='' WHERE id=?", (turn,))
    assert list(_reviews(scene)) == [checked]


@pytest.mark.parametrize("fault", [
    "ALTER TABLE agent_v2_transcript_entries RENAME TO old_entries",
    "ALTER TABLE agent_v2_transcript_entries RENAME COLUMN payload_bytes TO old_size",
    "UPDATE agent_v2_transcript_entries SET payload_json='zlib+b64:!!!' WHERE role='toolResult'",
    "UPDATE agent_v2_turns SET context_json='{'",
    """UPDATE agent_v2_turns SET context_json='{"mentioned_references":"broken"}'""",
])
def test_missing_or_corrupt_optional_history_never_blocks_the_plot(scene, fault):
    journal, _, _ = scene
    _check(scene, "核对上下章衔接")
    with journal._connect() as db:
        db.execute(fault)
    assert not _reviews(scene)


def test_unavailable_agent_database_never_blocks_the_plot(scene, monkeypatch):
    journal, _, _ = scene
    _check(scene, "核对上下章衔接")

    def locked():
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(journal.story_store, "_open_agent_connection", locked)
    assert not _reviews(scene)


def test_long_chapter_reads_survive_event_truncation_in_a_real_unbound_turn(scene, tmp_path):
    journal, _, chapters = scene

    class ReviewStream(CoreScript):
        def _next_message(self, context):
            if len(self.calls) == 1:
                calls = [ToolCall(id="list", name="list_story_chapters", arguments={})]
            elif len(self.calls) == 2:
                calls = [ToolCall(id=c["id"], name="read_chapter", arguments={"chapter_id": c["id"]}) for c in chapters]
            else:
                return super()._next_message(context)
            return AssistantMessage(content=calls, stop_reason=StopReason.TOOL_USE)

    script = ReviewStream(output_text="上章结尾顺畅，下章开头的地点有跳跃。")
    host = AgentService(lambda _: journal.story_store, lambda _: tmp_path, stream_fn_factory=lambda **_: script)
    sid = host.create_session("alpha", context={"scope": "author"})["id"]
    chapter = chapters[1]

    async def run():
        await host.submit_message(
            "alpha", sid, request_id="seam", content="@第二章 雨中来信 核对下第二章的上章结尾和下章开头",
            context={"scope": "author", "mentioned_references": [
                {"kind": "chapter", "source_id": "chapter:" + chapter["id"], "label": chapter["title"]},
            ]},
        )
        return await wait_terminal(host, {"session_id": sid})

    turn = asyncio.run(run())
    reads = [e["payload"] for e in journal.list_events(sid) if e["type"] == "tool_finished"
             and e["payload"].get("tool_name") == "read_chapter"]
    assert len(reads) == 3 and all(r["outcome"] == "success" for r in reads)
    assert all(len(r["result"]["content"]) < 4000 for r in reads)
    receipt = {"session_id": sid, "turn_id": turn["id"], "status": "current"}
    assert _reviews((journal, sid, chapters)) == {"previous": receipt, "next": receipt}
    assert _reviews((journal, sid, chapters), 0) == {"next": receipt}
    assert _reviews((journal, sid, chapters), 2) == {"previous": receipt}


@pytest.mark.parametrize("prompt,options", [
    ("续写本章，注意上章结尾和下章开头", {}),
    ("先看看上章结尾，再续写本章", {}),
    ("看看下章开头", {}),
    ("不要核对上章结尾和下章开头", {}),
    ("核对这三章的人物名字", {}),
    ("核对上下章衔接", {"reads": (0, 2)}),
    ("核对上章结尾", {"withheld": 0}),
    ("核对下章开头", {"failed": True}),
])
def test_reading_chapters_alone_does_not_mean_a_seam_was_checked(scene, prompt, options):
    _check(scene, prompt, **options)
    assert not _reviews(scene)
