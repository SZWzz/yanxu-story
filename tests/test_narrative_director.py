import hashlib
import json
import sqlite3
from threading import Event, Thread

import pytest

from backend.context_builder import build_context
from backend.story_documents import ChapterDocumentAdapter
from backend.story_narrative import NarrativeError, NarrativeStore
from backend.story_state import StoryStateError, StoryStateStore


def make_chapter(tmp_path, *, project_id="alpha", title="第一章"):
    store = StoryStateStore(tmp_path, project_id=project_id)
    adapter = ChapterDocumentAdapter(tmp_path, store)
    chapter = adapter.create(
        note_path=f"{title}.md",
        title=title,
        content="雾从河面升起。",
        status="drafting",
    )
    return store, adapter, chapter


def make_setting_candidate(tmp_path, *, payload):
    from backend.story_jobs import DurableJobService

    store, _adapter, _chapter = make_chapter(tmp_path)
    narrative = NarrativeStore(store, notes_root=tmp_path)
    context = build_context(
        tmp_path,
        store,
        scene="relationship_analysis",
        chapter_id=None,
        scope="project",
    )
    run = narrative.create_run(kind="setting", chapter_id="", context_manifest=context)
    jobs = DurableJobService(store)
    _job, lease_token = jobs.claim(worker_id="test-worker", job_id=run["job_id"])
    jobs.finish(
        run["job_id"],
        lease_token,
        result={"output": {"candidates": [{"kind": "entity", "payload": payload}]}},
    )
    narrative.sync_run(run["id"])
    candidate = narrative.stage_setting_candidates(run["id"])["candidates"][0]
    return store, narrative, candidate


def test_card_set_is_deterministic_and_project_scoped(tmp_path):
    store, _adapter, chapter = make_chapter(tmp_path)
    narrative = NarrativeStore(store)

    first = narrative.create_card_set(chapter_id=chapter["id"], count=3, seed=17)
    second = narrative.create_card_set(chapter_id=chapter["id"], count=3, seed=17)

    assert [card["type"] for card in first["cards"]] == [card["type"] for card in second["cards"]]
    assert [card["premise"] for card in first["cards"]] == [card["premise"] for card in second["cards"]]
    assert first["card_set"]["status"] == "ready"
    assert all(card["status"] == "active" and card["locked"] is False for card in first["cards"])

    other_store = StoryStateStore(tmp_path, project_id="beta")
    other_narrative = NarrativeStore(other_store)
    with pytest.raises(NarrativeError, match="project"):
        other_narrative.get_card_set(first["card_set"]["id"])


def test_card_set_exposes_client_rendering_schema(tmp_path):
    store, _adapter, chapter = make_chapter(tmp_path)
    narrative = NarrativeStore(store)

    result = narrative.create_card_set(chapter_id=chapter["id"], count=2, seed=17)
    schema = result["card_schema"]

    assert schema["version"] == 1
    assert schema["kind"] == "narrative_card"
    assert schema["layout"]["mode"] == "responsive-actions"
    assert [field["source"] for field in schema["fields"]] == ["title", "type", "premise"]
    assert [action["id"] for action in schema["actions"]] == [
        "select_card",
        "lock_card",
        "replace_card",
    ]
    assert len(result["cards"]) == 2


def test_card_lock_replace_select_and_stale_rejection(tmp_path):
    store, adapter, chapter = make_chapter(tmp_path)
    narrative = NarrativeStore(store)
    created = narrative.create_card_set(chapter_id=chapter["id"], count=3, seed=9)
    card = created["cards"][0]

    locked = narrative.update_card(created["card_set"]["id"], card["id"], locked=True)
    assert locked["locked"] is True
    with pytest.raises(NarrativeError, match="locked"):
        narrative.replace_card(created["card_set"]["id"], card["id"])

    narrative.update_card(created["card_set"]["id"], card["id"], locked=False)
    replacement = narrative.replace_card(created["card_set"]["id"], card["id"], seed=21)
    assert replacement["id"] != card["id"]
    assert replacement["position"] == card["position"]
    assert narrative.get_card(card["id"])["status"] == "replaced"

    selected = narrative.select_card(created["card_set"]["id"], replacement["id"])
    assert selected["card_set"]["status"] == "selected"
    assert selected["card_set"]["selected_card_id"] == replacement["id"]

    adapter.update(
        chapter["id"],
        expected_revision_id=chapter["current_revision_id"],
        content="作者已经改过这一章。",
        content_supplied=True,
    )
    with pytest.raises(NarrativeError, match="stale"):
        narrative.select_card(created["card_set"]["id"], replacement["id"])


def test_narrative_run_keeps_structured_input_and_draft_is_staged(tmp_path):
    store, adapter, chapter = make_chapter(tmp_path)
    narrative = NarrativeStore(store)
    created = narrative.create_card_set(chapter_id=chapter["id"], count=3, seed=3)
    selected = narrative.select_card(created["card_set"]["id"], created["cards"][0]["id"])

    run = narrative.create_run(
        chapter_id=chapter["id"],
        kind="draft",
        card_set_id=selected["card_set"]["id"],
        selected_card_id=selected["card_set"]["selected_card_id"],
        author_instruction="保持克制的第三人称。",
    )
    assert run["status"] == "queued"
    assert run["input"]["card_id"] == selected["card_set"]["selected_card_id"]
    assert run["input"]["chapter_revision_id"] == chapter["current_revision_id"]

    candidate = narrative.stage_draft_candidate(
        run["id"],
        title="第一章·候选",
        content="雾散开，灯塔露出黑色的轮廓。",
        risks=[{"code": "unresolved_thread", "severity": "info"}],
    )
    assert candidate["status"] == "staged"
    applied = narrative.apply_draft(candidate["id"], adapter=adapter, author="author")
    assert applied["draft"]["status"] == "applied"
    assert applied["chapter"]["current_revision_id"] != chapter["current_revision_id"]
    assert "灯塔" in adapter.get(chapter["id"])["content"]

    with pytest.raises(NarrativeError, match="already"):
        narrative.apply_draft(candidate["id"], adapter=adapter)


def test_draft_apply_rolls_back_the_chapter_if_candidate_finalization_fails(tmp_path, monkeypatch):
    store, adapter, chapter = make_chapter(tmp_path)
    narrative = NarrativeStore(store, notes_root=tmp_path)
    run = narrative.create_run(chapter_id=chapter["id"], kind="draft")
    candidate = narrative.stage_draft_candidate(
        run["id"],
        title="候选正文",
        content="模型生成的正文。",
    )

    def fail_finalization(*_args, **_kwargs):
        raise NarrativeError("candidate finalization failed")

    monkeypatch.setattr(narrative, "_mark_candidate_applied", fail_finalization)

    with pytest.raises(NarrativeError, match="finalization failed"):
        narrative.apply_draft(candidate["id"], adapter=adapter)

    assert store.get_chapter(chapter["id"])["current_revision_id"] == chapter["current_revision_id"]
    assert adapter.get(chapter["id"])["content"] == "雾从河面升起。"
    assert narrative.get_candidate(candidate["id"])["status"] == "staged"


def test_draft_candidate_cannot_overwrite_an_external_edit(tmp_path):
    store, adapter, chapter = make_chapter(tmp_path)
    narrative = NarrativeStore(store, notes_root=tmp_path)
    run = narrative.create_run(chapter_id=chapter["id"], kind="draft")
    candidate = narrative.stage_draft_candidate(
        run["id"],
        title="候选正文",
        content="模型生成的正文。",
    )

    external_text = "外部编辑器刚保存的正文。"
    (tmp_path / chapter["note_path"]).write_text(external_text, encoding="utf-8")

    current = narrative.get_candidate(candidate["id"])
    assert current["freshness"]["state"] == "stale"
    with pytest.raises(NarrativeError, match="stale"):
        narrative.apply_draft(candidate["id"], adapter=adapter)
    assert narrative.get_candidate(candidate["id"])["status"] == "stale"
    assert (tmp_path / chapter["note_path"]).read_text(encoding="utf-8") == external_text


def test_draft_candidate_stales_when_its_chapter_contract_or_title_changes(tmp_path):
    store, adapter, chapter = make_chapter(tmp_path)
    store.update_chapter(chapter["id"], contract={"must_include": ["雾港"]})
    chapter = store.get_chapter(chapter["id"])
    narrative = NarrativeStore(store, notes_root=tmp_path)
    run = narrative.create_run(chapter_id=chapter["id"], kind="draft")
    candidate = narrative.stage_draft_candidate(
        run["id"],
        title="候选正文",
        content="模型生成的正文。",
    )

    store.update_chapter(chapter["id"], contract={"must_include": ["灯塔"]})

    current = narrative.get_candidate(candidate["id"])
    assert current["freshness"] == {"state": "stale", "reason": "chapter_contract_changed"}
    with pytest.raises(NarrativeError, match="stale"):
        narrative.apply_draft(candidate["id"], adapter=adapter)

    current_chapter = store.get_chapter(chapter["id"])
    next_run = narrative.create_run(chapter_id=chapter["id"], kind="draft")
    next_candidate = narrative.stage_draft_candidate(
        next_run["id"],
        title="另一份候选正文",
        content="另一段模型生成正文。",
    )
    store.update_chapter(chapter["id"], title="第一章（改名）")
    assert current_chapter["current_revision_id"] == store.get_chapter(chapter["id"])["current_revision_id"]
    assert narrative.get_candidate(next_candidate["id"])["freshness"] == {
        "state": "stale",
        "reason": "chapter_metadata_changed",
    }


def test_draft_candidate_stales_when_its_story_context_changes(tmp_path):
    store, _adapter, chapter = make_chapter(tmp_path)
    narrative = NarrativeStore(store, notes_root=tmp_path)
    context = build_context(
        tmp_path,
        store,
        scene="chapter_generation",
        chapter_id=chapter["id"],
        scope="author",
    )
    run = narrative.create_run(chapter_id=chapter["id"], kind="draft", context_manifest=context)
    candidate = narrative.stage_draft_candidate(
        run["id"],
        title="候选正文",
        content="模型生成的正文。",
    )
    assert candidate["freshness"]["state"] == "fresh"

    store.create_entity(kind="character", name="后来加入的人物")

    current = narrative.get_candidate(candidate["id"])
    assert current["freshness"] == {"state": "stale", "reason": "source_context_changed"}
    with pytest.raises(NarrativeError, match="stale"):
        narrative.apply_draft(candidate["id"], adapter=ChapterDocumentAdapter(tmp_path, store))


def test_draft_candidate_stales_when_final_model_input_changes_without_manifest_drift(tmp_path, monkeypatch):
    from backend import context_prep

    store, adapter, chapter = make_chapter(tmp_path)
    narrative = NarrativeStore(store, notes_root=tmp_path)
    context = build_context(
        tmp_path,
        store,
        scene="chapter_generation",
        chapter_id=chapter["id"],
        scope="author",
    )
    assert context["model_input_fingerprint"] == hashlib.sha256(
        context["model_input"].encode("utf-8")
    ).hexdigest()
    run = narrative.create_run(chapter_id=chapter["id"], kind="draft", context_manifest=context)
    candidate = narrative.stage_draft_candidate(
        run["id"],
        title="候选正文",
        content="模型生成的正文。",
    )
    assert candidate["freshness"]["state"] == "fresh"

    prepare = context_prep.prepare_task_context

    def changed_final_input(*args, **kwargs):
        artifact = prepare(*args, **kwargs)
        artifact["model_input"] += "\n\n新增的最终模型上下文块"
        artifact["preparation_id"] = "prep_changed_final_input"
        return artifact

    monkeypatch.setattr(context_prep, "prepare_task_context", changed_final_input)

    current = narrative.get_candidate(candidate["id"])
    assert current["freshness"] == {"state": "stale", "reason": "source_context_changed"}
    with pytest.raises(NarrativeError, match="stale"):
        narrative.apply_draft(candidate["id"], adapter=adapter)


def test_draft_candidate_stales_when_manuscript_chapter_order_changes(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    adapter = ChapterDocumentAdapter(tmp_path, store)
    earlier = adapter.create(
        note_path="0001.md",
        title="第一章",
        content="前文：示例人物把账簿藏在甲板下。",
        status="completed",
    )
    current = adapter.create(
        note_path="0002.md",
        title="第二章",
        content="当前：陆大有登上了船。",
        status="drafting",
    )
    narrative = NarrativeStore(store, notes_root=tmp_path)
    context = build_context(
        tmp_path,
        store,
        scene="chapter_generation",
        chapter_id=current["id"],
        scope="author",
    )
    assert any(row.get("path") == earlier["note_path"] for row in context["manifest"])
    run = narrative.create_run(chapter_id=current["id"], kind="draft", context_manifest=context)
    candidate = narrative.stage_draft_candidate(
        run["id"],
        title="候选正文",
        content="模型生成的正文。",
    )
    assert narrative.get_candidate(candidate["id"])["freshness"]["state"] == "fresh"

    (tmp_path / earlier["note_path"]).rename(tmp_path / "9001.md")
    store.update_chapter_note_path(earlier["id"], "9001.md")

    stale = narrative.get_candidate(candidate["id"])
    assert stale["freshness"] == {"state": "stale", "reason": "source_context_changed"}
    with pytest.raises(NarrativeError, match="stale"):
        narrative.apply_draft(candidate["id"], adapter=adapter)
    assert adapter.get(current["id"])["content"] == "当前：陆大有登上了船。"


def test_draft_candidate_stales_when_a_relationship_changes(tmp_path):
    store, adapter, chapter = make_chapter(tmp_path)
    source = store.create_entity(kind="character", name="示例人物")
    target = store.create_entity(kind="character", name="陆大有")
    relationship = store.create_relationship(
        source_entity_id=source["id"],
        target_entity_id=target["id"],
        relation_type="rival",
        status="active",
    )
    narrative = NarrativeStore(store, notes_root=tmp_path)
    context = build_context(
        tmp_path,
        store,
        scene="chapter_generation",
        chapter_id=chapter["id"],
        scope="author",
    )
    run = narrative.create_run(chapter_id=chapter["id"], kind="draft", context_manifest=context)
    candidate = narrative.stage_draft_candidate(
        run["id"],
        title="候选正文",
        content="模型生成的正文。",
    )
    assert candidate["freshness"]["state"] == "fresh"

    store.update_relationship(
        relationship["id"], status="ended", expected_revision_id=relationship["revision_id"]
    )

    stale = narrative.get_candidate(candidate["id"])
    assert stale["freshness"] == {"state": "stale", "reason": "source_context_changed"}
    with pytest.raises(NarrativeError, match="stale"):
        narrative.apply_draft(candidate["id"], adapter=adapter)


def test_a_story_context_change_before_the_draft_write_rejects_the_candidate(tmp_path, monkeypatch):
    store, adapter, chapter = make_chapter(tmp_path)
    source = store.create_entity(kind="character", name="示例人物")
    target = store.create_entity(kind="character", name="陆大有")
    relationship = store.create_relationship(
        source_entity_id=source["id"],
        target_entity_id=target["id"],
        relation_type="rival",
        status="active",
    )
    narrative = NarrativeStore(store, notes_root=tmp_path)
    context = build_context(
        tmp_path,
        store,
        scene="chapter_generation",
        chapter_id=chapter["id"],
        scope="author",
    )
    run = narrative.create_run(chapter_id=chapter["id"], kind="draft", context_manifest=context)
    candidate = narrative.stage_draft_candidate(
        run["id"],
        title="候选正文",
        content="模型生成的正文。",
    )
    chapter_revision = chapter["current_revision_id"]
    original_update = adapter.update

    def update_after_context_change(chapter_id, **changes):
        store.update_relationship(
            relationship["id"], status="ended", expected_revision_id=relationship["revision_id"]
        )
        return original_update(chapter_id, **changes)

    monkeypatch.setattr(adapter, "update", update_after_context_change)

    with pytest.raises(NarrativeError, match="stale"):
        narrative.apply_draft(candidate["id"], adapter=adapter)

    after = narrative.get_candidate(candidate["id"])
    assert after["status"] == "stale"
    assert store.get_relationship(relationship["id"])["status"] == "ended"
    assert store.get_chapter(chapter["id"])["current_revision_id"] == chapter_revision
    assert adapter.get(chapter["id"])["content"] == "雾从河面升起。"


def test_draft_apply_serializes_story_context_writers_with_chapter_write(tmp_path, monkeypatch):
    store, adapter, chapter = make_chapter(tmp_path)
    source = store.create_entity(kind="character", name="示例人物")
    target = store.create_entity(kind="character", name="陆大有")
    relationship = store.create_relationship(
        source_entity_id=source["id"],
        target_entity_id=target["id"],
        relation_type="rival",
        status="active",
    )
    narrative = NarrativeStore(store, notes_root=tmp_path)
    context = build_context(
        tmp_path,
        store,
        scene="chapter_generation",
        chapter_id=chapter["id"],
        scope="author",
    )
    run = narrative.create_run(chapter_id=chapter["id"], kind="draft", context_manifest=context)
    candidate = narrative.stage_draft_candidate(
        run["id"],
        title="候选正文",
        content="模型生成的正文。",
    )

    other_store = StoryStateStore(tmp_path, project_id="alpha")
    writer_connections = []

    def connect_without_waiting_for_the_writer_lock():
        connection = sqlite3.connect(other_store.db_path, timeout=0)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        writer_connections.append(connection)
        return connection

    monkeypatch.setattr(other_store, "_connect", connect_without_waiting_for_the_writer_lock)

    freshness_check_started = Event()
    continue_freshness_check = Event()
    original_get_candidate = narrative.get_candidate
    candidate_reads = 0

    def pause_inside_pre_write_freshness_check(candidate_id):
        nonlocal candidate_reads
        candidate_reads += 1
        if candidate_reads == 2:
            freshness_check_started.set()
            if not continue_freshness_check.wait(timeout=5):
                raise AssertionError("timed out waiting to finish the draft freshness check")
        return original_get_candidate(candidate_id)

    monkeypatch.setattr(narrative, "get_candidate", pause_inside_pre_write_freshness_check)
    apply_result = []
    apply_error = []

    def apply_candidate():
        try:
            apply_result.append(narrative.apply_draft(candidate["id"], adapter=adapter))
        except Exception as exc:  # preserve the thread error for a useful assertion below
            apply_error.append(exc)

    apply_thread = Thread(target=apply_candidate)
    apply_thread.start()
    writer_error = None
    try:
        assert freshness_check_started.wait(timeout=5)
        try:
            other_store.update_relationship(
                relationship["id"],
                status="ended",
                expected_revision_id=relationship["revision_id"],
            )
        except Exception as exc:
            writer_error = exc
    finally:
        continue_freshness_check.set()
        apply_thread.join(timeout=5)
        for connection in writer_connections:
            connection.close()

    assert not apply_thread.is_alive()
    assert isinstance(writer_error, sqlite3.OperationalError)
    assert "locked" in str(writer_error).lower()
    assert apply_error == []
    assert apply_result[0]["draft"]["status"] == "applied"
    assert adapter.get(chapter["id"])["content"] == "模型生成的正文。"

    try:
        other_store.update_relationship(
            relationship["id"],
            status="ended",
            expected_revision_id=relationship["revision_id"],
        )
    finally:
        writer_connections[-1].close()
    assert store.get_relationship(relationship["id"])["status"] == "ended"


def test_draft_candidate_stays_stale_after_restoring_story_history(tmp_path):
    store, adapter, chapter = make_chapter(tmp_path)
    source = store.create_entity(kind="character", name="示例人物")
    target = store.create_entity(kind="character", name="陆大有")
    relationship = store.create_relationship(
        source_entity_id=source["id"],
        target_entity_id=target["id"],
        relation_type="rival",
        status="active",
    )
    narrative = NarrativeStore(store, notes_root=tmp_path)
    context = build_context(
        tmp_path,
        store,
        scene="chapter_generation",
        chapter_id=chapter["id"],
        scope="author",
    )
    run = narrative.create_run(chapter_id=chapter["id"], kind="draft", context_manifest=context)
    candidate = narrative.stage_draft_candidate(
        run["id"],
        title="候选正文",
        content="模型生成的正文。",
    )

    store.update_relationship(
        relationship["id"], status="ended", expected_revision_id=relationship["revision_id"]
    )
    changed_story = store.create_commit(message="关系结束后的故事状态")
    store.update_relationship(
        relationship["id"], status="active", expected_revision_id=store.get_relationship(relationship["id"])["revision_id"]
    )
    assert narrative.get_candidate(candidate["id"])["freshness"] == {
        "state": "stale",
        "reason": "source_context_changed",
    }, "回到相同可见值仍是新修订；旧输入绑定的来源版本不能被当作原版本"

    store.restore_commit(changed_story["id"])

    restored_relationship = store.get_relationship(relationship["id"])
    assert restored_relationship["status"] == "ended"
    restored_candidate = narrative.get_candidate(candidate["id"])
    assert restored_candidate["freshness"] == {"state": "stale", "reason": "source_context_changed"}
    with pytest.raises(NarrativeError, match="stale"):
        narrative.apply_draft(candidate["id"], adapter=adapter)
    assert adapter.get(chapter["id"])["content"] == "雾从河面升起。"


def test_draft_candidate_stales_when_pov_cognition_changes(tmp_path):
    store, adapter, chapter = make_chapter(tmp_path)
    viewer = store.create_entity(kind="character", name="视角人物")
    subject = store.create_entity(kind="character", name="证据人物")
    fact = store.create_fact(
        subject_entity_id=subject["id"],
        predicate="saw",
        object_value="密信",
        status="active",
    )
    narrative = NarrativeStore(store, notes_root=tmp_path)
    context = build_context(
        tmp_path,
        store,
        scene="chapter_generation",
        chapter_id=chapter["id"],
        scope="pov",
        viewer_entity_id=viewer["id"],
    )
    run = narrative.create_run(chapter_id=chapter["id"], kind="draft", context_manifest=context)
    candidate = narrative.stage_draft_candidate(
        run["id"],
        title="候选正文",
        content="模型生成的正文。",
    )
    assert candidate["freshness"]["state"] == "fresh"

    store.record_cognition(
        viewer["id"], record_type="fact", record_id=fact["id"], stance="knows"
    )

    stale = narrative.get_candidate(candidate["id"])
    assert stale["freshness"] == {"state": "stale", "reason": "source_context_changed"}
    with pytest.raises(NarrativeError, match="stale"):
        narrative.apply_draft(candidate["id"], adapter=adapter)


def test_draft_candidate_with_an_opaque_context_is_unverifiable_and_cannot_apply(tmp_path):
    store, adapter, chapter = make_chapter(tmp_path)
    narrative = NarrativeStore(store, notes_root=tmp_path)
    run = narrative.create_run(
        chapter_id=chapter["id"],
        kind="draft",
        context_manifest={"fingerprint": "client-context-without-recipe"},
    )
    candidate = narrative.stage_draft_candidate(
        run["id"],
        title="候选正文",
        content="模型生成的正文。",
    )

    assert candidate["freshness"] == {"state": "unverifiable", "reason": "context_options_missing"}
    with pytest.raises(NarrativeError, match="stale or cannot be verified"):
        narrative.apply_draft(candidate["id"], adapter=adapter)


def test_staging_setting_candidates_rebuilds_context_once_per_run(tmp_path, monkeypatch):
    from backend import context_builder
    from backend.story_jobs import DurableJobService

    store, _adapter, chapter = make_chapter(tmp_path)
    narrative = NarrativeStore(store, notes_root=tmp_path)
    context = build_context(
        tmp_path,
        store,
        scene="relationship_analysis",
        chapter_id=None,
        scope="project",
    )
    run = narrative.create_run(kind="setting", chapter_id="", context_manifest=context)
    jobs = DurableJobService(store)
    _job, lease_token = jobs.claim(worker_id="test-worker", job_id=run["job_id"])
    jobs.finish(
        run["job_id"],
        lease_token,
        result={
            "output": {
                "candidates": [
                    {"kind": "entity", "payload": {"kind": "character", "name": "顾宁"}},
                    {"kind": "entity", "payload": {"kind": "world", "name": "雾港"}},
                ]
            }
        },
    )
    narrative.sync_run(run["id"])

    original = context_builder.build_context
    calls = []

    def counted_build_context(*args, **kwargs):
        calls.append(None)
        return original(*args, **kwargs)

    monkeypatch.setattr(context_builder, "build_context", counted_build_context)
    staged = narrative.stage_setting_candidates(run["id"])

    assert len(staged["candidates"]) == 2
    assert len(calls) == 1, "同一叙事运行的一组候选只需重建一次来源上下文"


def test_setting_candidate_apply_rolls_back_canon_document_and_candidate_when_commit_fails(
    tmp_path, monkeypatch
):
    store, narrative, candidate = make_setting_candidate(
        tmp_path, payload={"kind": "character", "name": "顾宁"}
    )
    rule_document = tmp_path / "人物.md"
    previous_document = rule_document.read_text(encoding="utf-8") if rule_document.exists() else None

    def reject_commit(**_kwargs):
        raise StoryStateError("commit storage unavailable")

    monkeypatch.setattr(store, "create_commit", reject_commit)
    with pytest.raises(StoryStateError, match="commit storage unavailable"):
        narrative.apply_setting_candidate(candidate["id"], author_message="确认人物设定")

    assert store.list_entities(kind="character", query="顾宁", status=None) == []
    assert narrative.get_setting_candidate(candidate["id"])["status"] == "staged"
    assert store.list_commits() == []
    current_document = rule_document.read_text(encoding="utf-8") if rule_document.exists() else None
    assert current_document == previous_document


def test_setting_candidate_apply_marks_unknown_when_document_compensation_cannot_be_proved(
    tmp_path, monkeypatch
):
    from backend.document_service import DocumentService
    store, narrative, candidate = make_setting_candidate(
        tmp_path, payload={"kind": "character", "name": "顾宁"}
    )

    monkeypatch.setattr(
        DocumentService,
        "_restore_write_if_untouched",
        lambda _self, _target, *, written, previous: False,
    )

    def reject_commit(**_kwargs):
        raise StoryStateError("commit storage unavailable")

    monkeypatch.setattr(store, "create_commit", reject_commit)
    with pytest.raises(NarrativeError, match="outcome_unknown"):
        narrative.apply_setting_candidate(candidate["id"], author_message="确认人物设定")

    unresolved = narrative.get_setting_candidate(candidate["id"])
    assert unresolved["status"] == "outcome_unknown"
    assert store.list_entities(kind="character", query="顾宁", status=None) == []
    with pytest.raises(NarrativeError, match="outcome_unknown"):
        narrative.apply_setting_candidate(candidate["id"], author_message="再次确认")


def test_setting_candidate_apply_commits_canon_candidate_and_document_as_one_write(tmp_path):
    store, narrative, candidate = make_setting_candidate(
        tmp_path, payload={"kind": "character", "name": "顾宁"}
    )

    applied = narrative.apply_setting_candidate(candidate["id"], author_message="确认人物设定")

    assert applied["candidate"]["status"] == "applied"
    assert applied["created"]["name"] == "顾宁"
    assert applied["commit"]["id"]
    assert applied["document_sync"]["changed"] is True
    assert store.list_entities(kind="character", query="顾宁", status=None) == [applied["created"]]
    snapshot = store.get_commit(applied["commit"]["id"])["snapshot"]
    assert any(row["id"] == applied["created"]["id"] for row in snapshot["entities"])
    assert f"<!-- storyide:entity:{applied['created']['id']} -->" in (tmp_path / "人物.md").read_text(
        encoding="utf-8"
    )
    with pytest.raises(NarrativeError, match="already resolved"):
        narrative.apply_setting_candidate(candidate["id"], author_message="再次确认")
    assert len(store.list_commits()) == 1


def test_narrative_outcome_unknown_maps_to_conflict_response():
    from backend.http.errors import narrative_http_error

    response = narrative_http_error(
        NarrativeError("outcome_unknown: setting candidate requires reconciliation", code="outcome_unknown")
    )

    assert response.status_code == 409
    assert response.detail["code"] == "outcome_unknown"


def test_narrative_run_can_continue_with_author_direction_without_a_card(tmp_path):
    store, _adapter, chapter = make_chapter(tmp_path)
    narrative = NarrativeStore(store)

    run = narrative.create_run(
        chapter_id=chapter["id"],
        kind="draft",
        author_instruction="让林默先追查顾遥隐瞒的那段记忆。",
    )

    assert run["status"] == "queued"
    assert run["input"]["card_set_id"] is None
    assert run["input"]["card_id"] is None
    assert run["input"]["author_instruction"] == "让林默先追查顾遥隐瞒的那段记忆。"


def test_narrative_run_rejects_an_invalid_explicit_card_reference(tmp_path):
    store, _adapter, chapter = make_chapter(tmp_path)
    narrative = NarrativeStore(store)
    created = narrative.create_card_set(chapter_id=chapter["id"], count=3, seed=13)

    with pytest.raises(NarrativeError, match="selected card is invalid") as error:
        narrative.create_run(
            chapter_id=chapter["id"],
            kind="draft",
            card_set_id=created["card_set"]["id"],
            selected_card_id="card_missing",
        )

    assert error.value.code == "narrative_card_invalid"


def test_narrative_steps_carry_forward_the_previous_successful_step(tmp_path):
    store, _adapter, chapter = make_chapter(tmp_path)
    narrative = NarrativeStore(store)
    created = narrative.create_card_set(chapter_id=chapter["id"], count=3, seed=31)
    selected = narrative.select_card(created["card_set"]["id"], created["cards"][0]["id"])

    direction = narrative.create_run(
        chapter_id=chapter["id"],
        kind="direction",
        card_set_id=selected["card_set"]["id"],
        selected_card_id=selected["card_set"]["selected_card_id"],
    )
    with store._connect() as connection:
        connection.execute(
            "UPDATE narrative_runs SET status = 'succeeded', result_json = ? WHERE id = ?",
            (json.dumps({"direction": "先守住灯塔，再揭开代价"}, ensure_ascii=False), direction["id"]),
        )
    outline = narrative.create_run(
        chapter_id=chapter["id"],
        kind="outline",
        card_set_id=selected["card_set"]["id"],
        selected_card_id=selected["card_set"]["selected_card_id"],
    )

    assert outline["input"]["previous_run_id"] == direction["id"]
    assert outline["input"]["previous_kind"] == "direction"


def test_delivery_preflight_orders_chapters_and_blocks_incomplete(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    adapter = ChapterDocumentAdapter(tmp_path, store)
    second = adapter.create(note_path="02.md", title="第二章", content="二", status="completed")
    first = adapter.create(note_path="01.md", title="第一章", content="一", status="completed")
    narrative = NarrativeStore(store)

    preview = narrative.preview_delivery(format="markdown")
    assert preview["status"] == "ready"
    assert [item["id"] for item in preview["chapters"]] == [first["id"], second["id"]]
    assert preview["format"] == "markdown"

    draft = adapter.create(note_path="03.md", title="第三章", content="三", status="drafting")
    blocked = narrative.preview_delivery(format="html")
    assert blocked["status"] == "blocked"
    assert any(item["code"] == "chapter_not_completed" and item["chapter_id"] == draft["id"] for item in blocked["issues"])


def test_delivery_artifact_reports_external_source_edits_without_rewriting_history(tmp_path):
    store, adapter, chapter = make_chapter(tmp_path, title="第一章")
    store.update_chapter(chapter["id"], status="completed")
    narrative = NarrativeStore(store, notes_root=tmp_path)
    artifact = narrative.create_delivery(format="markdown", title="交付快照")
    with open(artifact["artifact_path"], encoding="utf-8") as saved_file:
        archived = saved_file.read()

    external_text = "外部程序已改写正文。"
    (tmp_path / chapter["note_path"]).write_text(external_text, encoding="utf-8")

    current = narrative.get_delivery(artifact["id"])
    assert current["freshness"]["state"] == "stale"
    assert current["freshness"]["reason"] == "content_changed"
    assert current["status"] == "generated", "历史交付仍可读，freshness 只描述它是否对应当前稿件"
    with open(artifact["artifact_path"], encoding="utf-8") as saved_file:
        assert saved_file.read() == archived

    adapter.update(
        chapter["id"],
        content=external_text,
        content_supplied=True,
        expected_revision_id=chapter["current_revision_id"],
    )
    second = narrative.create_delivery(format="markdown", title="修订后快照")
    store.update_chapter(chapter["id"], title="第一章（修订）")
    changed_title = narrative.get_delivery(second["id"])
    assert changed_title["freshness"]["state"] == "stale"
    assert changed_title["freshness"]["reason"] == "chapter_metadata_changed"


def test_narrative_rows_are_included_in_story_commit_restore(tmp_path):
    store, _adapter, chapter = make_chapter(tmp_path)
    store.update_chapter(chapter["id"], status="completed")
    narrative = NarrativeStore(store)
    created = narrative.create_card_set(chapter_id=chapter["id"], count=2, seed=5)
    narrative.select_card(created["card_set"]["id"], created["cards"][0]["id"])
    context = build_context(
        tmp_path,
        store,
        scene="chapter_generation",
        chapter_id=chapter["id"],
        scope="author",
    )
    run = narrative.create_run(chapter_id=chapter["id"], kind="draft", context_manifest=context)
    delivery = narrative.create_delivery(format="markdown", title="历史交付")
    checkpoint = store.create_commit(message="卡片选择")

    narrative.discard_card_set(created["card_set"]["id"])
    with store._connect() as connection:
        connection.execute("DELETE FROM narrative_runs WHERE id = ?", (run["id"],))
        connection.execute("DELETE FROM delivery_artifacts WHERE id = ?", (delivery["id"],))
    store.restore_commit(checkpoint["id"])
    restored = NarrativeStore(store).get_card_set(created["card_set"]["id"])
    assert restored["card_set"]["status"] == "selected"
    assert restored["card_set"]["selected_card_id"] == created["cards"][0]["id"]
    restored_run = narrative.get_run(run["id"], sync_job=False)
    assert restored_run["context_manifest"]["context_options"] == context["context_options"]
    restored_delivery = narrative.get_delivery(delivery["id"])
    assert restored_delivery["manifest"]["chapter_metadata"][chapter["id"]]["status"] == "completed"
    assert restored_delivery["freshness"]["state"] == "fresh"
