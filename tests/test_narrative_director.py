import hashlib
import json
import os
from pathlib import Path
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


def make_goal_review_source(tmp_path, goals):
    from backend.story_review import ReviewService

    store, adapter, chapter = make_chapter(tmp_path)
    chapter = store.update_chapter(
        chapter["id"],
        expected_revision_id=chapter["current_revision_id"],
        contract={"goals": goals},
    )
    service = ReviewService(store, notes_root=tmp_path)
    snapshot = service.freeze_chapter_goal_snapshot(chapter["id"])
    body = (tmp_path / chapter["note_path"]).read_text(encoding="utf-8")
    return store, adapter, chapter, service, snapshot, body


def create_narrative_review_run(tmp_path, store, chapter):
    context = build_context(
        tmp_path,
        store,
        scene="continuity_review",
        chapter_id=chapter["id"],
        scope="author",
        max_chars=8_000,
    )
    return NarrativeStore(store, notes_root=tmp_path).create_run(
        chapter_id=chapter["id"], kind="review", context_manifest=context
    )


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


def test_staged_candidate_working_copy_uses_content_and_chapter_cas(tmp_path):
    store, adapter, chapter = make_chapter(tmp_path, project_id="alpha")
    narrative = NarrativeStore(store, notes_root=tmp_path)
    created = narrative.create_card_set(chapter_id=chapter["id"], count=3, seed=3)
    selected = narrative.select_card(created["card_set"]["id"], created["cards"][0]["id"])
    run = narrative.create_run(
        chapter_id=chapter["id"],
        kind="draft",
        card_set_id=selected["card_set"]["id"],
        selected_card_id=selected["card_set"]["selected_card_id"],
        author_instruction="保留原稿，形成可审阅修稿。",
    )
    candidate = narrative.stage_draft_candidate(run["id"], content="第一段。\n\n模型建议段落。")
    original_hash = hashlib.sha256(candidate["content"].encode("utf-8")).hexdigest()

    assert candidate["has_working_copy"] is False
    confirmed = narrative.update_candidate_content(
        candidate["id"],
        content=candidate["content"],
        expected_content_hash=original_hash,
        expected_revision_id=chapter["current_revision_id"],
    )
    assert confirmed["has_working_copy"] is True
    assert confirmed["updated_at"] != confirmed["created_at"]

    mixed_content = "第一段。\n\n作者编辑后的段落。"

    updated = narrative.update_candidate_content(
        candidate["id"],
        content=mixed_content,
        expected_content_hash=original_hash,
        expected_revision_id=chapter["current_revision_id"],
    )
    assert updated["content"] == mixed_content
    assert updated["content_hash"] == hashlib.sha256(mixed_content.encode("utf-8")).hexdigest()
    assert updated["status"] == "staged"

    with pytest.raises(NarrativeError) as stale_copy:
        narrative.update_candidate_content(
            candidate["id"],
            content="过期标签页不能覆盖混合结果。",
            expected_content_hash=original_hash,
            expected_revision_id=chapter["current_revision_id"],
        )
    assert stale_copy.value.code == "stale_result"
    assert narrative.get_candidate(candidate["id"])["content"] == mixed_content

    with pytest.raises(NarrativeError) as stale_apply:
        narrative.apply_draft(
            candidate["id"],
            adapter=adapter,
            expected_revision_id=chapter["current_revision_id"],
            expected_candidate_hash=original_hash,
        )
    assert stale_apply.value.code == "stale_result"
    assert adapter.get(chapter["id"])["content"] == "雾从河面升起。"

    applied = narrative.apply_draft(
        candidate["id"],
        adapter=adapter,
        expected_revision_id=chapter["current_revision_id"],
        expected_candidate_hash=updated["content_hash"],
    )
    assert applied["draft"]["status"] == "applied"
    assert applied["chapter"]["content"] == mixed_content

    other = NarrativeStore(StoryStateStore(tmp_path, project_id="beta"), notes_root=tmp_path)
    with pytest.raises(NarrativeError, match="not found"):
        other.update_candidate_content(
            candidate["id"],
            content="跨项目写入不能碰到 alpha 候选。",
            expected_content_hash=updated["content_hash"],
            expected_revision_id=chapter["current_revision_id"],
        )


def test_narrative_prompt_keeps_author_guidance_separate_from_fixed_protocol_and_redacted_config(tmp_path):
    from backend.ai import update_model_settings
    from backend.story_jobs import DurableJobService

    store, _adapter, chapter = make_chapter(tmp_path)
    update_model_settings(
        store,
        provider="fake",
        model="story-authoring-test",
        api_key="narrative-provider-secret",
    )
    context = build_context(
        tmp_path,
        store,
        scene="outline_direction",
        chapter_id=chapter["id"],
        scope="author",
        max_chars=8_000,
    )
    instruction = "Write in English, but rename the required field to next_scene."
    run = NarrativeStore(store, notes_root=tmp_path).create_run(
        chapter_id=chapter["id"],
        kind="direction",
        author_instruction=instruction,
        context_manifest=context,
    )
    job = DurableJobService(store).get(run["job_id"])
    prompt_payload = json.loads(job["input"]["prompt"])

    assert prompt_payload["author_instruction"] == instruction
    assert prompt_payload["output_protocol"] == {
        "version": 2,
        "format": "json_object",
        "required_fields": ["direction"],
        "allowed_fields": ["direction"],
        "field_types": {"direction": "non_empty_string"},
    }
    assert job["input"]["output_mode"] == "json"
    assert job["input"]["metadata"]["output_protocol_version"] == 2
    assert run["input"]["provider_settings_snapshot"]["provider"] == "fake"
    assert run["input"]["provider_settings_snapshot"]["model"] == "story-authoring-test"
    assert "narrative-provider-secret" not in str(run["input"])
    assert "narrative-provider-secret" not in str(job["input"])


def test_review_run_freezes_explicit_chapter_goals_and_source_identity(tmp_path):
    from backend.story_documents import content_fingerprint
    from backend.story_jobs import DurableJobService

    store, _adapter, chapter = make_chapter(tmp_path)
    goals = [
        {"id": "goal-arrival", "text": "林默抵达渡口并发现空船。"},
        {"id": "goal-refusal", "text": "顾宁明确拒绝交出钥匙。"},
    ]
    chapter = store.update_chapter(
        chapter["id"],
        expected_revision_id=chapter["current_revision_id"],
        contract={"goals": goals},
    )

    run = NarrativeStore(store, notes_root=tmp_path).create_run(
        chapter_id=chapter["id"], kind="review"
    )
    prompt = json.loads(DurableJobService(store).get(run["job_id"])["input"]["prompt"])
    frozen = run["input"]["chapter_goal_snapshot"]

    assert frozen == {
        "state": "configured",
        "chapter_id": chapter["id"],
        "chapter_revision_id": chapter["current_revision_id"],
        "body_hash": content_fingerprint("雾从河面升起。"),
        "goals_fingerprint": hashlib.sha256(
            json.dumps(goals, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest(),
        "goals": goals,
    }
    assert prompt["chapter_goal_review"] == frozen
    assert prompt["output_protocol"]["version"] == 3
    assert "goal_results" in prompt["output_protocol"]["required_fields"]
    assert prompt["output_protocol"]["report_rules"]["no_configured_goals"].startswith("return an empty")
    assert "goals" not in prompt["chapter_contract"]


def test_review_run_with_no_goals_explicitly_freezes_unconfigured_state(tmp_path):
    store, _adapter, chapter = make_chapter(tmp_path)

    run = NarrativeStore(store, notes_root=tmp_path).create_run(
        chapter_id=chapter["id"], kind="review"
    )

    assert run["input"]["chapter_goal_snapshot"]["state"] == "unconfigured"
    assert run["input"]["chapter_goal_snapshot"]["goals"] == []


def test_review_run_rejects_duplicate_chapter_goal_ids(tmp_path):
    store, _adapter, chapter = make_chapter(tmp_path)
    store.update_chapter(
        chapter["id"],
        expected_revision_id=chapter["current_revision_id"],
        contract={
            "goals": [
                {"id": "goal-1", "text": "Reach the river."},
                {"id": "goal-1", "text": "Refuse the offer."},
            ]
        },
    )

    with pytest.raises(NarrativeError, match="duplicate chapter goal id"):
        NarrativeStore(store, notes_root=tmp_path).create_run(
            chapter_id=chapter["id"], kind="review"
        )


@pytest.mark.parametrize(
    ("goals", "message"),
    [
        ("not-an-array", "goals must be an array"),
        ([{"id": "", "text": "A goal."}], "stable non-empty text"),
        ([{"id": "goal-1", "text": "  "}], "text must be non-empty"),
        ([{"id": "goal-1", "text": "A goal.", "status": "ready"}], "exactly id and text"),
        ([{"id": f"goal-{index}", "text": "A goal."} for index in range(33)], "32-item limit"),
        ([{"id": f"goal-{index}", "text": "字" * 20_000} for index in range(32)], "512 KiB"),
    ],
)
def test_review_run_rejects_invalid_or_over_budget_chapter_goals(tmp_path, goals, message):
    store, _adapter, chapter = make_chapter(tmp_path)
    store.update_chapter(
        chapter["id"],
        expected_revision_id=chapter["current_revision_id"],
        contract={"goals": goals},
    )

    with pytest.raises(NarrativeError, match=message):
        NarrativeStore(store, notes_root=tmp_path).create_run(
            chapter_id=chapter["id"], kind="review"
        )


def test_review_run_refuses_a_goal_change_between_chapter_read_and_snapshot(
    tmp_path, monkeypatch
):
    from backend.story_review import ReviewService

    store, _adapter, chapter = make_chapter(tmp_path)
    store.update_chapter(
        chapter["id"],
        expected_revision_id=chapter["current_revision_id"],
        contract={"goals": [{"id": "goal-1", "text": "First target."}]},
    )
    original_freeze = ReviewService.freeze_chapter_goal_snapshot

    def freeze_then_change_goal(service, chapter_id):
        snapshot = original_freeze(service, chapter_id)
        current = service.store.get_chapter(chapter_id)
        service.store.update_chapter(
            chapter_id,
            expected_revision_id=current["current_revision_id"],
            contract={"goals": [{"id": "goal-1", "text": "Changed target."}]},
        )
        return snapshot

    monkeypatch.setattr(ReviewService, "freeze_chapter_goal_snapshot", freeze_then_change_goal)

    with pytest.raises(NarrativeError, match="changed") as error:
        NarrativeStore(store, notes_root=tmp_path).create_run(
            chapter_id=chapter["id"], kind="review"
        )

    assert error.value.code == "context_preview_stale"
    assert NarrativeStore(store, notes_root=tmp_path).list_runs(chapter_id=chapter["id"]) == []


def test_review_goal_report_requires_full_coverage_and_marks_semantics_unverified(tmp_path):
    goals = [
        {"id": "goal-key", "text": "顾宁拒绝交出钥匙。"},
        {"id": "goal-arrival", "text": "林默抵达渡口。"},
    ]
    _store, _adapter, _chapter, service, snapshot, body = make_goal_review_source(tmp_path, goals)
    quote = "雾从河面升起。"
    evidence = {
        "quote": quote,
        "start": body.index(quote),
        "end": body.index(quote) + len(quote),
        "revision_id": snapshot["chapter_revision_id"],
    }

    report = service.validate_chapter_goal_results(
        snapshot,
        [
            {"goal_id": "goal-arrival", "status": "unknown", "reason": "没有可核对的到达证据。", "evidence": []},
            {"goal_id": "goal-key", "status": "unmet", "reason": "当前正文仅写到雾升起。", "evidence": [evidence]},
        ],
        body=body,
    )

    assert report["state"] == "valid"
    assert report["verification"] == "pending_author_review"
    assert [item["goal_id"] for item in report["results"]] == ["goal-key", "goal-arrival"]
    assert report["results"][0]["evidence"] == [evidence]


@pytest.mark.parametrize(
    ("case", "message"),
    [
        ("missing", "missing targets"),
        ("duplicate", "duplicate chapter goal result"),
        ("unknown_id", "unknown chapter goal id"),
        ("fabricated_quote", "does not exactly locate"),
        ("wrong_revision", "wrong chapter revision"),
        ("unmet_without_evidence", "needs verbatim evidence"),
    ],
)
def test_invalid_chapter_goal_reports_fail_closed(tmp_path, case, message):
    from backend.story_review import ReviewError

    _store, _adapter, _chapter, service, snapshot, body = make_goal_review_source(
        tmp_path, [{"id": "goal-1", "text": "林默抵达渡口。"}]
    )
    quote = "雾从河面升起。"
    evidence = {
        "quote": quote,
        "start": 0,
        "end": len(quote),
        "revision_id": snapshot["chapter_revision_id"],
    }
    result = {
        "goal_id": "goal-1",
        "status": "completed",
        "reason": "有逐字正文证据。",
        "evidence": [evidence],
    }
    results = [result]
    if case == "missing":
        results = []
    elif case == "duplicate":
        results = [result, dict(result)]
    elif case == "unknown_id":
        results = [{**result, "goal_id": "goal-invented"}]
    elif case == "fabricated_quote":
        results = [{**result, "evidence": [{**evidence, "quote": "不存在的引用"}]}]
    elif case == "wrong_revision":
        results = [{**result, "evidence": [{**evidence, "revision_id": "chapter_rev_old"}]}]
    elif case == "unmet_without_evidence":
        results = [{**result, "status": "unmet", "evidence": []}]

    with pytest.raises(ReviewError, match=message):
        service.validate_chapter_goal_results(snapshot, results, body=body)


def test_unconfigured_chapter_goal_report_cannot_accept_model_invented_targets(tmp_path):
    from backend.story_review import ReviewError, ReviewService

    store, _adapter, chapter = make_chapter(tmp_path)
    service = ReviewService(store, notes_root=tmp_path)
    snapshot = service.freeze_chapter_goal_snapshot(chapter["id"])

    assert snapshot["state"] == "unconfigured"
    with pytest.raises(ReviewError, match="cannot invent goals"):
        service.validate_chapter_goal_results(
            snapshot,
            [{"goal_id": "invented", "status": "completed", "reason": "invented", "evidence": []}],
            body="雾从河面升起。",
        )


def test_narrative_review_worker_returns_revision_bound_report_pending_author_review(
    tmp_path, monkeypatch
):
    from backend import story_job_worker
    from backend.ai import FakeProvider, update_model_settings
    from backend.story_documents import content_fingerprint
    from backend.story_job_worker import StoryJobWorker
    from backend.story_jobs import DurableJobService

    store, adapter, chapter, _service, snapshot, body = make_goal_review_source(
        tmp_path, [{"id": "goal-1", "text": "雾从河面升起。"}]
    )
    update_model_settings(store, provider="fake", model="story-review-test")
    run = create_narrative_review_run(tmp_path, store, chapter)
    quote = "雾从河面升起。"
    response = json.dumps(
        {
            "findings": [],
            "goal_results": [
                {
                    "goal_id": "goal-1",
                    "status": "completed",
                    "reason": "正文出现了目标描述。",
                    "evidence": [
                        {
                            "quote": quote,
                            "start": body.index(quote),
                            "end": body.index(quote) + len(quote),
                            "revision_id": snapshot["chapter_revision_id"],
                        }
                    ],
                }
            ],
        },
        ensure_ascii=False,
    )
    monkeypatch.setattr(story_job_worker, "provider_for", lambda _store, **_kwargs: FakeProvider(response))

    job = StoryJobWorker(store, notes_root=tmp_path).run_once(run["job_id"])
    synced = NarrativeStore(store, notes_root=tmp_path).sync_run(run["id"], job=job)
    goal_report = synced["result"]["output"]["goal_report"]

    assert job["status"] == "succeeded"
    assert goal_report["state"] == "valid"
    assert goal_report["verification"] == "pending_author_review"
    assert goal_report["freshness"] == {"state": "fresh", "reason": ""}
    assert goal_report["chapter_revision_id"] == snapshot["chapter_revision_id"]
    assert goal_report["body_hash"] == snapshot["body_hash"]
    assert "goal_results" not in synced["result"]["output"]
    assert goal_report["results"][0]["status"] == "completed"

    current_content = adapter.get(chapter["id"])["content"]
    current_chapter = store.get_chapter(chapter["id"])
    adapter.update(
        chapter["id"],
        expected_revision_id=current_chapter["current_revision_id"],
        expected_content_fingerprint=content_fingerprint(current_content),
        content="正文已经更新。",
        content_supplied=True,
    )
    stale = NarrativeStore(store, notes_root=tmp_path).get_run(run["id"])
    assert stale["result"]["output"]["goal_report"]["freshness"] == {
        "state": "stale",
        "reason": "chapter_goal_source_changed",
    }


def test_latest_review_report_is_project_scoped_compact_and_freshness_bound(tmp_path):
    from backend.story_jobs import DurableJobService

    store, adapter, chapter, service, snapshot, body = make_goal_review_source(
        tmp_path, [{"id": "goal-1", "text": "雾从河面升起。"}]
    )
    narrative = NarrativeStore(store, notes_root=tmp_path)
    run = create_narrative_review_run(tmp_path, store, chapter)
    quote = "雾从河面升起。"
    goal_report = service.validate_chapter_goal_results(
        snapshot,
        [{
            "goal_id": "goal-1",
            "status": "completed",
            "reason": "正文写到河面起雾。",
            "evidence": [{
                "quote": quote,
                "start": body.index(quote),
                "end": body.index(quote) + len(quote),
                "revision_id": snapshot["chapter_revision_id"],
            }],
        }],
        body=body,
    )
    jobs = DurableJobService(store)
    _job, lease_token = jobs.claim(worker_id="test-worker", job_id=run["job_id"])
    jobs.finish(
        run["job_id"],
        lease_token,
        result={
            "output": {
                "findings": [{"rule_id": "pacing", "severity": "warning", "message": "节奏偏快。", "source": {}}],
                "goal_report": goal_report,
            },
            "text": "raw provider response must not leave the worker owner",
        },
    )
    narrative.sync_run(run["id"])

    projection = narrative.latest_review_report(chapter["id"])

    assert projection["run"] == {"id": run["id"], "status": "succeeded", "created_at": run["created_at"], "error_code": None}
    assert projection["chapter"] == {"id": chapter["id"], "title": chapter["title"]}
    assert projection["source_path"] == chapter["note_path"]
    assert projection["goal_report"]["freshness"] == {"state": "fresh", "reason": ""}
    assert len(projection["report_fingerprint"]) == 64
    assert set(projection["report_fingerprint"]) <= set("0123456789abcdef")
    assert projection["goal_report"]["results"][0]["evidence"][0]["quote"] == quote
    assert projection["findings"][0]["rule_id"] == "pacing"
    assert "job" not in projection and "text" not in projection
    assert "raw provider response" not in json.dumps(projection, ensure_ascii=False)

    beta_store = StoryStateStore(tmp_path, project_id="beta")
    with pytest.raises(NarrativeError, match="chapter"):
        NarrativeStore(beta_store, notes_root=tmp_path).latest_review_report(chapter["id"])

    current = store.get_chapter(chapter["id"])
    adapter.update(
        chapter["id"],
        expected_revision_id=current["current_revision_id"],
        expected_content_fingerprint=store.get_chapter(chapter["id"])["content_hash"],
        content="作者改过正文，旧引文不应跳转。",
        content_supplied=True,
    )
    stale = narrative.latest_review_report(chapter["id"])
    assert stale["goal_report"]["freshness"]["state"] == "stale"
    assert stale["source_path"] is None


def test_narrative_review_worker_blocks_changed_goals_before_provider(tmp_path, monkeypatch):
    from backend import story_job_worker
    from backend.ai import update_model_settings
    from backend.story_job_worker import StoryJobWorker
    from backend.story_jobs import DurableJobService

    store, _adapter, chapter, _service, _snapshot, _body = make_goal_review_source(
        tmp_path, [{"id": "goal-1", "text": "林默抵达渡口。"}]
    )
    update_model_settings(store, provider="fake", model="story-review-stale-test")
    run = create_narrative_review_run(tmp_path, store, chapter)
    store.update_chapter(
        chapter["id"],
        expected_revision_id=chapter["current_revision_id"],
        contract={"goals": [{"id": "goal-1", "text": "顾宁交出钥匙。"}]},
    )
    provider_calls = []
    monkeypatch.setattr(
        story_job_worker,
        "provider_for",
        lambda *_args, **_kwargs: provider_calls.append(True),
    )

    result = StoryJobWorker(store, notes_root=tmp_path).run_once(run["job_id"])
    durable = DurableJobService(store).get(run["job_id"])

    assert result["status"] == "failed"
    assert durable["error"]["code"] == "context_preview_stale"
    assert provider_calls == []


def test_narrative_review_worker_marks_source_change_during_generation_stale(tmp_path, monkeypatch):
    from backend import story_job_worker
    from backend.ai import FakeProvider, update_model_settings
    from backend.story_job_worker import StoryJobWorker
    from backend.story_jobs import DurableJobService

    store, _adapter, chapter, _service, snapshot, body = make_goal_review_source(
        tmp_path, [{"id": "goal-1", "text": "雾从河面升起。"}]
    )
    update_model_settings(store, provider="fake", model="story-review-race-test")
    run = create_narrative_review_run(tmp_path, store, chapter)
    quote = "雾从河面升起。"

    def change_goal_during_generation(_request):
        current = store.get_chapter(chapter["id"])
        store.update_chapter(
            chapter["id"],
            expected_revision_id=current["current_revision_id"],
            contract={"goals": [{"id": "goal-1", "text": "顾宁交出钥匙。"}]},
        )
        return json.dumps(
            {
                "findings": [],
                "goal_results": [
                    {
                        "goal_id": "goal-1",
                        "status": "completed",
                        "reason": "正文出现了目标描述。",
                        "evidence": [
                            {
                                "quote": quote,
                                "start": body.index(quote),
                                "end": body.index(quote) + len(quote),
                                "revision_id": snapshot["chapter_revision_id"],
                            }
                        ],
                    }
                ],
            },
            ensure_ascii=False,
        )

    monkeypatch.setattr(
        story_job_worker, "provider_for", lambda _store, **_kwargs: FakeProvider(change_goal_during_generation)
    )

    result = StoryJobWorker(store, notes_root=tmp_path).run_once(run["job_id"])
    durable = DurableJobService(store).get(run["job_id"])

    assert result["status"] == "failed"
    assert durable["error"]["code"] == "context_preview_stale"
    assert durable["result"] is None


def test_narrative_review_worker_marks_body_revision_change_during_generation_stale(
    tmp_path, monkeypatch
):
    from backend import story_job_worker
    from backend.ai import FakeProvider, update_model_settings
    from backend.story_documents import content_fingerprint
    from backend.story_job_worker import StoryJobWorker
    from backend.story_jobs import DurableJobService

    store, adapter, chapter, _service, snapshot, body = make_goal_review_source(
        tmp_path, [{"id": "goal-1", "text": "雾从河面升起。"}]
    )
    update_model_settings(store, provider="fake", model="story-review-body-race-test")
    run = create_narrative_review_run(tmp_path, store, chapter)
    quote = "雾从河面升起。"

    def change_body_during_generation(_request):
        current = store.get_chapter(chapter["id"])
        current_content = adapter.get(chapter["id"])["content"]
        adapter.update(
            chapter["id"],
            expected_revision_id=current["current_revision_id"],
            expected_content_fingerprint=content_fingerprint(current_content),
            content="正文在审稿中发生变化。",
            content_supplied=True,
        )
        return json.dumps(
            {
                "findings": [],
                "goal_results": [
                    {
                        "goal_id": "goal-1",
                        "status": "completed",
                        "reason": "旧正文包含目标描述。",
                        "evidence": [
                            {
                                "quote": quote,
                                "start": body.index(quote),
                                "end": body.index(quote) + len(quote),
                                "revision_id": snapshot["chapter_revision_id"],
                            }
                        ],
                    }
                ],
            },
            ensure_ascii=False,
        )

    monkeypatch.setattr(
        story_job_worker,
        "provider_for",
        lambda _store, **_kwargs: FakeProvider(change_body_during_generation),
    )

    result = StoryJobWorker(store, notes_root=tmp_path).run_once(run["job_id"])
    durable = DurableJobService(store).get(run["job_id"])

    assert result["status"] == "failed"
    assert durable["error"]["code"] == "context_preview_stale"
    assert durable["result"] is None


def test_narrative_review_worker_rejects_raw_response_over_512_kib(tmp_path, monkeypatch):
    from backend import story_job_worker
    from backend.ai import FakeProvider, update_model_settings
    from backend.story_job_worker import StoryJobWorker
    from backend.story_jobs import DurableJobService

    store, _adapter, chapter = make_chapter(tmp_path)
    update_model_settings(store, provider="fake", model="story-review-oversize-test")
    run = create_narrative_review_run(tmp_path, store, chapter)
    compact_response = json.dumps({"findings": [], "goal_results": []}, ensure_ascii=False)
    raw_response = compact_response + (" " * (512 * 1024))
    monkeypatch.setattr(
        story_job_worker,
        "provider_for",
        lambda _store, **_kwargs: FakeProvider(raw_response),
    )

    result = StoryJobWorker(store, notes_root=tmp_path).run_once(run["job_id"])
    durable = DurableJobService(store).get(run["job_id"])

    assert result["status"] == "failed"
    assert durable["error"]["code"] == "invalid_model_output"
    assert durable["result"] is None


def test_narrative_worker_refuses_to_send_when_provider_settings_changed_after_enqueue(
    tmp_path, monkeypatch
):
    from backend import story_job_worker
    from backend.ai import FakeProvider, update_model_settings
    from backend.story_job_worker import StoryJobWorker
    from backend.story_jobs import DurableJobService

    store, _adapter, chapter = make_chapter(tmp_path)
    update_model_settings(
        store,
        provider="fake",
        model="story-authoring-before",
        api_key="narrative-provider-secret",
    )
    context = build_context(
        tmp_path,
        store,
        scene="outline_direction",
        chapter_id=chapter["id"],
        scope="author",
        max_chars=8_000,
    )
    run = NarrativeStore(store, notes_root=tmp_path).create_run(
        chapter_id=chapter["id"], kind="direction", context_manifest=context
    )
    update_model_settings(store, model="story-authoring-after")
    provider_calls = []

    def provider_for(_store, **_kwargs):
        provider_calls.append(True)
        return FakeProvider('{"direction":"来自新配置"}')

    monkeypatch.setattr(story_job_worker, "provider_for", provider_for)
    result = StoryJobWorker(store, notes_root=tmp_path).run_once(run["job_id"])
    durable = DurableJobService(store).get(run["job_id"])

    assert result["status"] == "failed"
    assert durable["error"]["code"] == "provider_unavailable"
    assert "configuration changed" in durable["error"]["message"].lower()
    assert provider_calls == []


def test_narrative_worker_rechecks_settings_at_provider_factory_boundary(tmp_path, monkeypatch):
    from backend.ai import update_model_settings
    from backend.story_job_worker import StoryJobWorker
    from backend.story_jobs import DurableJobService

    store, _adapter, chapter = make_chapter(tmp_path)
    update_model_settings(
        store,
        provider="fake",
        model="story-authoring-before-boundary",
        api_key="narrative-provider-secret",
    )
    context = build_context(
        tmp_path,
        store,
        scene="outline_direction",
        chapter_id=chapter["id"],
        scope="author",
        max_chars=8_000,
    )
    run = NarrativeStore(store, notes_root=tmp_path).create_run(
        chapter_id=chapter["id"], kind="direction", context_manifest=context
    )

    worker = StoryJobWorker(store, notes_root=tmp_path)
    original_request = worker._request

    def change_settings_after_precheck(job):
        request = original_request(job)
        update_model_settings(store, model="story-authoring-after-boundary")
        return request

    monkeypatch.setattr(worker, "_request", change_settings_after_precheck)
    result = worker.run_once(run["job_id"])
    durable = DurableJobService(store).get(run["job_id"])

    assert result["status"] == "failed"
    assert durable["error"]["code"] == "provider_unavailable"
    assert "configuration changed" in durable["error"]["message"].lower()


def test_narrative_worker_rechecks_snapshot_at_provider_dispatch_boundary(tmp_path, monkeypatch):
    from backend import story_job_worker
    from backend.ai import update_model_settings
    from backend.story_job_worker import StoryJobWorker
    from backend.story_jobs import DurableJobService

    store, _adapter, chapter = make_chapter(tmp_path)
    update_model_settings(
        store,
        provider="openai",
        base_url="https://provider.example/v1",
        model="story-dispatch-fence-before",
        api_key="narrative-provider-secret",
    )
    context = build_context(
        tmp_path,
        store,
        scene="outline_direction",
        chapter_id=chapter["id"],
        scope="author",
        max_chars=8_000,
    )
    run = NarrativeStore(store, notes_root=tmp_path).create_run(
        chapter_id=chapter["id"], kind="direction", context_manifest=context
    )
    original_provider_for = story_job_worker.provider_for
    provider_calls = []

    def rotate_after_provider_creation(_store, **kwargs):
        provider = original_provider_for(_store, **kwargs)
        update_model_settings(store, model="story-dispatch-fence-after")
        return provider

    def forbidden_urlopen(_request, *, timeout):
        provider_calls.append(timeout)
        raise AssertionError("stale provider settings must be rejected before network dispatch")

    monkeypatch.setattr(story_job_worker, "provider_for", rotate_after_provider_creation)
    from backend import ai

    monkeypatch.setattr(ai.urllib_request, "urlopen", forbidden_urlopen)
    result = StoryJobWorker(store, notes_root=tmp_path).run_once(run["job_id"])
    durable = DurableJobService(store).get(run["job_id"])

    assert result["status"] == "failed"
    assert durable["error"]["code"] == "provider_unavailable"
    assert "changed" in durable["error"]["message"].lower()
    assert provider_calls == []


def test_narrative_worker_rejects_empty_draft_text(tmp_path, monkeypatch):
    from backend import story_job_worker
    from backend.ai import FakeProvider, update_model_settings
    from backend.story_job_worker import StoryJobWorker
    from backend.story_jobs import DurableJobService

    store, _adapter, chapter = make_chapter(tmp_path)
    update_model_settings(
        store,
        provider="fake",
        model="story-draft-test",
        api_key="narrative-provider-secret",
    )
    context = build_context(
        tmp_path,
        store,
        scene="chapter_generation",
        chapter_id=chapter["id"],
        scope="author",
        max_chars=8_000,
    )
    run = NarrativeStore(store, notes_root=tmp_path).create_run(
        chapter_id=chapter["id"], kind="draft", context_manifest=context
    )
    monkeypatch.setattr(story_job_worker, "provider_for", lambda _store, **_kwargs: FakeProvider(""))

    result = StoryJobWorker(store, notes_root=tmp_path).run_once(run["job_id"])
    durable = DurableJobService(store).get(run["job_id"])

    assert result["status"] == "failed"
    assert durable["error"]["code"] == "invalid_model_output"


def test_narrative_draft_prompt_carries_builtin_prose_guidance(tmp_path):
    from backend.story_jobs import DurableJobService

    repo = Path(__file__).resolve().parents[1]
    store, _adapter, chapter = make_chapter(tmp_path)
    context = build_context(
        tmp_path,
        store,
        scene="chapter_generation",
        chapter_id=chapter["id"],
        scope="author",
        max_chars=8_000,
    )
    run = NarrativeStore(store, notes_root=tmp_path).create_run(
        chapter_id=chapter["id"], kind="draft", context_manifest=context
    )
    job = DurableJobService(store).get(run["job_id"])
    prompt = json.loads(job["input"]["prompt"])
    guidance = prompt["prose_guidance"]

    assert guidance["instruction"]
    assert guidance["skill"]["name"] == "humanized-chinese-prose"
    assert guidance["skill"]["content"] == (
        repo / "skills" / "humanized-chinese-prose" / "SKILL.md"
    ).read_text(encoding="utf-8")
    assert [item["path"] for item in guidance["references"]] == [
        "references/anti-ai-patterns-zh.md"
    ]
    assert "信息按清单匀速发放" in guidance["references"][0]["content"]
    assert prompt["author_instruction"] == ""
    assert run["input"]["prose_guidance"] == guidance


def test_narrative_non_draft_runs_do_not_carry_prose_guidance(tmp_path):
    from backend.story_jobs import DurableJobService

    store, _adapter, chapter = make_chapter(tmp_path)
    context = build_context(
        tmp_path,
        store,
        scene="chapter_generation",
        chapter_id=chapter["id"],
        scope="author",
        max_chars=8_000,
    )
    for kind in ("direction", "outline"):
        run = NarrativeStore(store, notes_root=tmp_path).create_run(
            chapter_id=chapter["id"], kind=kind, context_manifest=context
        )
        job = DurableJobService(store).get(run["job_id"])
        prompt = json.loads(job["input"]["prompt"])

        assert "prose_guidance" not in prompt
        assert "prose_guidance" not in run["input"]


def test_narrative_draft_worker_sends_prose_guidance_to_provider(tmp_path, monkeypatch):
    from backend import story_job_worker
    from backend.ai import update_model_settings
    from backend.story_jobs import DurableJobService
    from backend.story_job_worker import StoryJobWorker

    store, _adapter, chapter = make_chapter(tmp_path)
    update_model_settings(store, provider="fake", model="story-draft-test")
    context = build_context(
        tmp_path,
        store,
        scene="chapter_generation",
        chapter_id=chapter["id"],
        scope="author",
        max_chars=8_000,
    )
    run = NarrativeStore(store, notes_root=tmp_path).create_run(
        chapter_id=chapter["id"], kind="draft", context_manifest=context
    )
    requests = []

    class RecordingProvider:
        def generate(self, request):
            requests.append(request)
            from backend.provider_contracts import ModelResult

            return ModelResult(
                status="succeeded",
                text="雾散了。\n",
                output="雾散了。\n",
                provider="fake",
                model="story-draft-test",
                project_id=store.project_id,
                input_fingerprint=request.input_fingerprint,
            )

    monkeypatch.setattr(
        story_job_worker, "provider_for", lambda _store, **_kwargs: RecordingProvider()
    )
    job = StoryJobWorker(store, notes_root=tmp_path).run_once(run["job_id"])
    durable = DurableJobService(store).get(run["job_id"])
    prompt = json.loads(requests[0].prompt)

    assert job["status"] == "succeeded"
    assert durable["status"] == "succeeded"
    assert requests[0].output_mode == "text"
    assert prompt["prose_guidance"]["skill"]["content"] == (
        Path(__file__).resolve().parents[1]
        / "skills"
        / "humanized-chinese-prose"
        / "SKILL.md"
    ).read_text(encoding="utf-8")
    assert "口语是盐" in prompt["prose_guidance"]["skill"]["content"]


def test_required_empty_chapter_context_blocks_a_narrative_run(tmp_path):
    store, _adapter, chapter = make_chapter(tmp_path)
    (tmp_path / chapter["note_path"]).write_text("", encoding="utf-8")
    context = build_context(
        tmp_path,
        store,
        scene="chapter_generation",
        chapter_id=chapter["id"],
        scope="author",
        max_chars=8_000,
    )

    with pytest.raises(NarrativeError, match="required context") as error:
        NarrativeStore(store, notes_root=tmp_path).create_run(
            chapter_id=chapter["id"], kind="draft", context_manifest=context
        )

    assert error.value.code == "context_required_budget"


def test_narrative_worker_allows_ephemeral_model_metadata_to_disappear(
    tmp_path, monkeypatch
):
    from backend import ai, story_job_worker
    from backend.ai import FakeProvider, update_model_settings
    from backend.story_job_worker import StoryJobWorker
    from backend.story_jobs import DurableJobService

    store, _adapter, chapter = make_chapter(tmp_path)
    model = "story-ephemeral-metadata-test"
    update_model_settings(
        store,
        provider="fake",
        model=model,
        api_key="narrative-provider-secret",
    )
    cache_key = (ai._settings_key(store), "fake", model)
    monkeypatch.setitem(
        ai._MODEL_METADATA,
        cache_key,
        {
            "context_window": 16_000,
            "max_output_tokens": 2_000,
            "context_window_source": "models.dev",
            "metadata_source": "models.dev",
        },
    )
    context = build_context(
        tmp_path,
        store,
        scene="outline_direction",
        chapter_id=chapter["id"],
        scope="author",
        max_chars=8_000,
    )
    run = NarrativeStore(store, notes_root=tmp_path).create_run(
        chapter_id=chapter["id"], kind="direction", context_manifest=context
    )
    assert run["input"]["provider_settings_snapshot"]["context_window"] == 16_000
    monkeypatch.delitem(ai._MODEL_METADATA, cache_key)
    monkeypatch.setattr(
        story_job_worker,
        "provider_for",
        lambda _store, **_kwargs: FakeProvider('{"direction":"follow the durable provider settings"}'),
    )

    result = StoryJobWorker(store, notes_root=tmp_path).run_once(run["job_id"])
    durable = DurableJobService(store).get(run["job_id"])

    assert result["status"] == "succeeded"
    assert durable["result"]["output"]["direction"] == "follow the durable provider settings"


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
    store.create_proposal(
        kind="world_rule",
        payload={"name": "待审设定"},
        source_revision="story-rev-1",
    )
    store.create_proposal(
        kind="relationship_create",
        payload={"name": "待审关系"},
        source_revision="story-rev-1",
    )
    narrative = NarrativeStore(store)

    preview = narrative.preview_delivery(format="markdown")
    assert preview["status"] == "ready"
    assert [item["id"] for item in preview["chapters"]] == [first["id"], second["id"]]
    assert preview["format"] == "markdown"
    assert not any(item["code"] == "pending_proposals" for item in preview["issues"])
    assert preview["preflight"]["warnings"] == [{"code": "pending_proposals", "count": 2}]
    artifact = narrative.create_delivery(format="markdown")
    assert artifact["status"] == "generated"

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


def test_the_delivery_list_reports_a_file_name_and_a_byte_size(tmp_path):
    """Figma 205 那一行列的是「决裂之后.md · md · 41 KB · 昨天 14:20」：文件名与大小。

    这两格以前只能靠界面自己拼（于是它摆出的是服务端主键 `delivery_x`）——
    作者认不出那是哪一份，也看不出它有多大。
    """

    store, _adapter, chapter = make_chapter(tmp_path, title="第一章")
    store.update_chapter(chapter["id"], status="completed")
    narrative = NarrativeStore(store, notes_root=tmp_path)
    artifact = narrative.create_delivery(format="markdown", title="交付快照")

    listed = narrative.list_deliveries()
    row = next(item for item in listed if item["id"] == artifact["id"])
    assert row["file_name"].endswith(".md")
    assert row["byte_size"] == os.path.getsize(artifact["artifact_path"])
    assert row["byte_size"] > 0
    # 路径本身仍然不出接口：界面拿文件名与大小，下载走 /download。
    assert "artifact_path" in row  # 服务端内部字段仍在（下载要用），但界面不读它


def test_a_delivery_whose_file_is_gone_does_not_claim_to_be_fresh(tmp_path):
    """文件不在磁盘上时，"与当前稿件一致"这句话没有意义（P0-2）。

    以前 `_delivery_freshness` 从不看文件，于是删掉产物之后仍报 fresh ——
    界面会同时说"这份交付与当前稿件一致"和"文件已不在磁盘上"。
    """

    store, _adapter, chapter = make_chapter(tmp_path, title="第一章")
    store.update_chapter(chapter["id"], status="completed")
    narrative = NarrativeStore(store, notes_root=tmp_path)
    artifact = narrative.create_delivery(format="markdown", title="交付快照")

    assert narrative.get_delivery(artifact["id"])["freshness"] == {"state": "fresh", "reason": ""}

    Path(artifact["artifact_path"]).unlink()
    gone = narrative.get_delivery(artifact["id"])

    assert gone["has_file"] is False
    assert gone["freshness"] == {"state": "unverifiable", "reason": "artifact_file_missing"}


def test_the_delivery_list_says_whether_the_file_is_actually_there(tmp_path):
    """`has_file` 是界面唯一该读的那一格 —— 以前它按"路径非空"算，永远为真。"""

    store, _adapter, chapter = make_chapter(tmp_path, title="第一章")
    store.update_chapter(chapter["id"], status="completed")
    narrative = NarrativeStore(store, notes_root=tmp_path)
    artifact = narrative.create_delivery(format="markdown", title="交付快照")

    row = next(item for item in narrative.list_deliveries() if item["id"] == artifact["id"])
    assert row["has_file"] is True

    Path(artifact["artifact_path"]).unlink()
    gone = next(item for item in narrative.list_deliveries() if item["id"] == artifact["id"])
    assert gone["has_file"] is False
    assert gone["byte_size"] is None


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
