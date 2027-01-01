import json
import os
from pathlib import Path

import pytest

from backend.story_documents import ChapterDocumentAdapter, content_fingerprint
from backend.story_engine_evidence import StoryEngineEvidenceService
from backend import story_engine_impact
from backend.story_engine_impact import StoryEngineImpactService
from backend.story_engine_queries import StoryQueryScope
import backend.story_engine_evidence
from backend.story_state import StoryStateStore


def _chapter(tmp_path, store, *, body="渡口的灯熄灭了。"):
    notes_root = tmp_path / "notes"
    notes_root.mkdir(exist_ok=True)
    chapter = ChapterDocumentAdapter(notes_root, store).create(
        note_path="chapters/ferry.md", title="渡口", content=body
    )
    return notes_root, chapter


def _reference(chapter, body, start=0, end=None, **extra):
    end = len(body) if end is None else end
    return {
        "source": chapter["note_path"],
        "locator": f"characters:{start}-{end}",
        "quote": body[start:end],
        "revision_id": chapter["current_revision_id"],
        "start": start,
        "end": end,
        **extra,
    }


def test_evidence_verifies_chapter_revision_hash_and_codepoint_range(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    body = "示例人物在渡口受伤。"
    notes_root, chapter = _chapter(tmp_path, store, body=body)
    start, end = 0, len("示例人物在渡口")

    result = StoryEngineEvidenceService(store, notes_root).verify_reference(
        _reference(chapter, body, start, end, content_hash=content_fingerprint(body))
    )

    assert result["status"] == "verified"
    assert result["chapter_id"] == chapter["id"]
    assert result["revision_id"] == chapter["current_revision_id"]
    assert result["content_hash"] == content_fingerprint(body)
    assert result["quote"] == body[start:end]
    assert result["locator"] == {"unit": "unicode_codepoint_range", "start": start, "end": end}
    assert result["start"] == start and result["end"] == end


def test_evidence_ranges_count_unicode_codepoints_including_astral_characters(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    body = "𠮷在渡口。"
    notes_root, chapter = _chapter(tmp_path, store, body=body)

    result = StoryEngineEvidenceService(store, notes_root).verify_reference(
        _reference(chapter, body, 0, 2)
    )

    assert result["status"] == "verified"
    assert result["quote"] == "𠮷在"


def test_evidence_rejects_old_revision_and_mismatched_quote_without_returning_quote(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    notes_root, chapter = _chapter(tmp_path, store)
    evidence = StoryEngineEvidenceService(store, notes_root)

    old_revision = evidence.verify_reference(
        _reference(chapter, "渡口的灯熄灭了。", revision_id="chapter_rev_old", quote="旧摘录")
    )
    wrong_quote = evidence.verify_reference(
        _reference(chapter, "渡口的灯熄灭了。", quote="错误摘录")
    )
    wrong_chapter = evidence.verify_reference(
        _reference(chapter, "渡口的灯熄灭了。", chapter_id="chapter_elsewhere")
    )

    assert old_revision["status"] == "source_stale"
    assert "quote" not in old_revision
    assert wrong_quote["status"] == "quote_mismatch"
    assert "quote" not in wrong_quote
    assert wrong_chapter["status"] == "source_stale"


def test_evidence_body_edit_invalidates_the_database_bound_source_hash(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    original = "正文的旧版本。"
    notes_root, chapter = _chapter(tmp_path, store, body=original)
    (notes_root / chapter["note_path"]).write_text("正文已被人工修改。", encoding="utf-8")

    result = StoryEngineEvidenceService(store, notes_root).verify_reference(
        _reference(chapter, original)
    )

    assert result["status"] == "source_stale"
    assert "quote" not in result


def test_evidence_rejects_paths_outside_the_project(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    notes_root, chapter = _chapter(tmp_path, store)
    evidence = StoryEngineEvidenceService(store, notes_root)
    outside = evidence.verify_reference(
        _reference(chapter, "正文", source="../secret.md", quote="正文")
    )
    assert outside["status"] == "unverifiable"
    assert "source" not in outside and "quote" not in outside


def test_evidence_rejects_paths_outside_the_project_and_symlinks(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    notes_root, chapter = _chapter(tmp_path, store)
    evidence = StoryEngineEvidenceService(store, notes_root)
    target = tmp_path / "outside"
    target.mkdir()
    (target / "secret.md").write_text("正文", encoding="utf-8")
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(target), str(notes_root / "linked"))
    else:
        (notes_root / "linked.md").symlink_to(target / "secret.md")
    linked = evidence.verify_reference(
        _reference(chapter, "正文", source="linked/secret.md" if os.name == "nt" else "linked.md", quote="正文")
    )

    assert linked["status"] == "unverifiable"
    assert "source" not in linked and "quote" not in linked


def test_evidence_fails_closed_when_secure_open_is_unavailable(tmp_path, monkeypatch):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    body = "不可降级的章节来源。"
    notes_root, chapter = _chapter(tmp_path, store, body=body)
    if os.name == "nt":
        import _winapi

        def denied(*args):
            raise PermissionError("access denied")

        monkeypatch.setattr(_winapi, "CreateFile", denied)
    else:
        monkeypatch.setattr(backend.story_engine_evidence.os, "supports_dir_fd", set())

    result = StoryEngineEvidenceService(store, notes_root).verify_reference(
        _reference(chapter, body)
    )

    assert result["status"] == "unverifiable"
    assert "source" not in result and "quote" not in result


@pytest.mark.skipif(os.name != "nt", reason="Windows reparse points")
def test_evidence_rejects_a_junction_swapped_in_after_path_validation(tmp_path, monkeypatch):
    import _winapi

    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    notes_root, chapter = _chapter(tmp_path, store)
    service = StoryEngineEvidenceService(store, notes_root)
    assert service._read_stable(chapter["note_path"])[0] == "verified"
    # Keep the exact bytes and simulate a path swap between the precheck and the open.
    (notes_root / "chapters").rename(notes_root / "original")
    _winapi.CreateJunction(str(notes_root / "original"), str(notes_root / "chapters"))
    monkeypatch.setattr(service, "_path_has_no_symlinks", lambda path: True)
    assert service._read_stable(chapter["note_path"]) == ("unverifiable", None, None)


def test_evidence_verifies_exact_multiline_chapter_bytes_and_enforces_byte_limit(tmp_path, monkeypatch):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    body = "# 渡口\n\n𠮷与船夫告别。\n"
    notes_root, chapter = _chapter(tmp_path, store, body=body)
    service = StoryEngineEvidenceService(store, notes_root)
    # The distributed Python 3.11 runtime predates pathlib's is_junction.
    monkeypatch.delattr(Path, "is_junction", raising=False)
    frozen = {"revision_id": chapter["current_revision_id"], "content_hash": content_fingerprint(body)}
    size = len(body.encode("utf-8"))
    monkeypatch.setattr(backend.story_engine_evidence, "MAX_EVIDENCE_DOCUMENT_BYTES", size)
    assert service.verify_chapter_snapshot(chapter["id"], **frozen)["status"] == "verified"
    monkeypatch.setattr(backend.story_engine_evidence, "MAX_EVIDENCE_DOCUMENT_BYTES", size - 1)
    assert service.verify_chapter_snapshot(chapter["id"], **frozen)["status"] == "unverifiable"


def test_evidence_scope_denial_omits_hidden_source_identity_and_text(tmp_path, monkeypatch):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    viewer = store.create_entity(kind="character", name="读者视角")
    body = "隐藏章节里的秘密。"
    notes_root, chapter = _chapter(tmp_path, store, body=body)
    monkeypatch.setattr(
        store,
        "record_scope",
        lambda **kwargs: {"allowed": False, "reason": "scope_denied"},
    )

    result = StoryEngineEvidenceService(store, notes_root).verify_reference(
        _reference(chapter, body),
        scope=StoryQueryScope(project_id="alpha", viewer_entity_id=viewer["id"], filtered=True),
    )

    encoded = json.dumps(result, ensure_ascii=False)
    assert result["status"] == "scope_denied"
    assert chapter["id"] not in encoded
    assert chapter["note_path"] not in encoded
    assert body not in encoded


def test_evidence_file_change_during_read_retries_once_then_returns_source_changed(
    tmp_path, monkeypatch
):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    body = "稳定前的正文。"
    notes_root, chapter = _chapter(tmp_path, store, body=body)
    actual = content_fingerprint(body)
    changed = "0" * 64
    seen = []

    evidence = StoryEngineEvidenceService(store, notes_root)

    def moving_file(_path):
        value = ((body, actual), ("正文正在变化。", changed), (body, actual), ("正文仍在变化。", changed))[len(seen)]
        seen.append(value)
        return value

    monkeypatch.setattr(evidence, "_read_secure_file", moving_file)
    result = evidence.verify_reference(_reference(chapter, body))

    assert result["status"] == "source_changed"
    assert len(seen) == 4
    assert "quote" not in result


def test_impact_returns_explicit_references_separately_from_required_updates(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    store.create_project(project_id="alpha", name="alpha")
    first = store.create_entity(kind="character", name="甲", summary="旧状态")
    second = store.create_entity(kind="character", name="乙")
    position = store.create_position(label="渡口", ordinal=10)
    relationship = store.create_relationship(
        source_entity_id=first["id"], target_entity_id=second["id"], relation_type="friend"
    )
    fact = store.create_fact(
        subject_entity_id=first["id"], predicate="身份", object_value="守灯人"
    )
    store.record_story_state_changes(
        entity_id=first["id"], effective_position_id=position["id"],
        changes=[{"field_kind": "core", "field_id": "summary", "before": "旧状态", "after": "受伤"}],
    )
    cognition = store.record_cognition(
        second["id"], record_type="entity", record_id=first["id"], stance="believes", content="身份未明"
    )
    disclosure = store.record_disclosure(record_type="entity", record_id=first["id"])
    thread = store.create_thread(title="渡口线索", entity_ids=[first["id"]])

    result = StoryEngineImpactService(store).analyze("entity", first["id"])
    edges = result["references"]

    assert result["focus"] == {"type": "entity", "id": first["id"]}
    assert {edge["relation"] for edge in edges} >= {
        "relationship_endpoint", "field_history", "cognition_target",
        "disclosure_target", "storyline_entity",
    }
    assert relationship["id"] in {edge["target"]["id"] for edge in edges}
    assert cognition["id"] in {edge["target"]["id"] for edge in edges}
    assert fact["id"] in {edge["target"]["id"] for edge in edges}
    assert thread["id"] in {edge["target"]["id"] for edge in edges}
    assert result["required_updates"] == []
    assert result["coverage"]["explicit_edges_only"] is True
    assert result["coverage"]["truncated"] is False
    assert all(edge["required_update"] is False for edge in edges)


def test_impact_author_scope_batches_visibility_checks_for_a_frontier(tmp_path, monkeypatch):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    focus = store.create_entity(kind="character", name="焦点")
    for index in range(16):
        other = store.create_entity(kind="character", name=f"关联人物{index}")
        store.create_relationship(
            source_entity_id=focus["id"], target_entity_id=other["id"], relation_type="friend"
        )

    statements = []
    connect = store._connect

    def traced_connect(*args, **kwargs):
        connection = connect(*args, **kwargs)
        connection.set_trace_callback(
            lambda statement: statements.append(statement)
            if statement.lstrip().upper().startswith("SELECT")
            else None
        )
        return connection

    monkeypatch.setattr(store, "_connect", traced_connect)
    result = StoryEngineImpactService(store).analyze("entity", focus["id"], depth=1)

    assert result["status"] == "ok"
    assert len(result["references"]) >= 16
    assert len(statements) <= 80


def test_impact_follows_event_storyline_node_links_and_stops_cycles(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    left = store.create_entity(kind="character", name="左")
    middle = store.create_entity(kind="character", name="中")
    right = store.create_entity(kind="character", name="右")
    for source, target in ((left, middle), (middle, right), (right, left)):
        store.create_relationship(
            source_entity_id=source["id"], target_entity_id=target["id"], relation_type="friend"
        )
    event = store.create_event(title="灯标熄灭")
    thread = store.create_thread(title="失踪的账簿")
    node = store.add_thread_node(thread["id"], stage="progress", event_id=event["id"])

    service = StoryEngineImpactService(store)
    event_result = service.analyze("event", event["id"], depth=2)
    cycle_result = service.analyze("entity", left["id"], depth=2)
    graph_result = StoryEngineImpactService(store).analyze(
        "entity", left["id"], depth=2, edge_limit=1
    )

    assert any(edge["target"]["id"] == node["id"] for edge in event_result["references"])
    assert any(edge["target"]["id"] == thread["id"] for edge in event_result["references"])
    assert graph_result["coverage"]["truncated"] is True
    assert len(graph_result["references"]) <= 1
    assert graph_result["coverage"]["truncation_reason"] == "edge_limit"
    assert graph_result["coverage"]["explicit_edges_complete"] is False
    assert len({(row["type"], row["id"]) for row in cycle_result["nodes"]}) == len(cycle_result["nodes"])
    assert len(cycle_result["references"]) < 20


def test_impact_reports_node_and_scan_budget_truncation(tmp_path, monkeypatch):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    focus = store.create_entity(kind="character", name="焦点")
    for index in range(3):
        other = store.create_entity(kind="character", name=f"关联{index}")
        store.create_relationship(
            source_entity_id=focus["id"], target_entity_id=other["id"], relation_type="friend"
        )

    node_limited = StoryEngineImpactService(store).analyze(
        "entity", focus["id"], depth=1, node_limit=1
    )
    monkeypatch.setattr(story_engine_impact, "MAX_IMPACT_SCAN_ROWS", 2)
    scan_limited = StoryEngineImpactService(store).analyze("entity", focus["id"], depth=1)

    assert node_limited["coverage"]["truncation_reason"] == "node_limit"
    assert node_limited["coverage"]["truncated"] is True
    assert scan_limited["coverage"]["truncation_reason"] == "scan_limit"
    assert scan_limited["coverage"]["truncated"] is True
    assert scan_limited["coverage"]["explicit_edges_complete"] is False


def test_impact_connects_only_verified_chapter_references(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    notes_root, chapter = _chapter(tmp_path, store, body="渡口的灯熄灭了。")
    body = "渡口的灯熄灭了。"
    event = store.create_event(
        title="灯标熄灭",
        evidence=[_reference(chapter, body, 0, len(body), content_hash=content_fingerprint(body))],
    )
    stale = store.create_event(
        title="旧版本摘录",
        evidence=[_reference(chapter, body, 0, len(body), revision_id="chapter_rev_old")],
    )

    result = StoryEngineImpactService(store, notes_root).analyze("event", event["id"], depth=1)
    stale_result = StoryEngineImpactService(store, notes_root).analyze("event", stale["id"], depth=1)

    assert any(
        edge["relation"] == "verified_chapter_evidence" and edge["target"]["id"] == chapter["id"]
        for edge in result["references"]
    )
    assert not any(edge["relation"] == "verified_chapter_evidence" for edge in stale_result["references"])


def test_impact_hides_denied_records_without_reporting_their_identity(tmp_path, monkeypatch):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    focus = store.create_entity(kind="character", name="公开人物")
    hidden = store.create_entity(kind="character", name="秘密人物")
    store.create_relationship(
        source_entity_id=focus["id"], target_entity_id=hidden["id"], relation_type="friend"
    )
    viewer = store.create_entity(kind="character", name="读者")
    original_scope = store.record_scope

    def hide_target(**kwargs):
        if kwargs.get("record_type") == "entity" and kwargs.get("record_id") == hidden["id"]:
            return {"allowed": False, "reason": "scope_denied"}
        return original_scope(**kwargs)

    monkeypatch.setattr(store, "record_scope", hide_target)
    result = StoryEngineImpactService(store).analyze(
        "entity", focus["id"], scope=StoryQueryScope(
            project_id="alpha", viewer_entity_id=viewer["id"], filtered=True
        ),
    )

    encoded = json.dumps(result, ensure_ascii=False)
    assert result["status"] == "ok"
    assert hidden["id"] not in encoded
    assert "秘密人物" not in encoded
    assert result["coverage"]["unsupported_dimensions"] == [
        "cognition", "disclosure", "chapter_evidence"
    ]


def test_impact_withholds_a_hidden_focus_without_echoing_its_id(tmp_path, monkeypatch):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    hidden = store.create_entity(kind="character", name="秘密人物")
    viewer = store.create_entity(kind="character", name="读者")
    monkeypatch.setattr(
        store, "record_scope", lambda **kwargs: {"allowed": False, "reason": "scope_denied"}
    )

    result = StoryEngineImpactService(store).analyze(
        "entity", hidden["id"], scope=StoryQueryScope(
            project_id="alpha", viewer_entity_id=viewer["id"], filtered=True
        ),
    )

    encoded = json.dumps(result, ensure_ascii=False)
    assert result["status"] == "scope_denied"
    assert result["focus"] is None
    assert hidden["id"] not in encoded
    assert "秘密人物" not in encoded


def test_impact_output_byte_cap_is_observable(tmp_path, monkeypatch):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    person = store.create_entity(kind="character", name="甲")
    for index in range(5):
        other = store.create_entity(kind="character", name=f"乙{index}")
        store.create_relationship(
            source_entity_id=person["id"], target_entity_id=other["id"], relation_type="friend"
        )
    monkeypatch.setattr(story_engine_impact, "MAX_IMPACT_OUTPUT_BYTES", 1_500)

    result = StoryEngineImpactService(store).analyze("entity", person["id"], depth=1)
    encoded = json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")

    assert result["coverage"]["truncated"] is True
    assert "output_limit" in result["coverage"]["truncation_reason"]
    assert len(encoded) <= 1_500


def test_impact_rejects_cross_project_scope_before_traversal(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    person = store.create_entity(kind="character", name="甲")

    with pytest.raises(ValueError) as exc:
        StoryEngineImpactService(store).analyze(
            "entity", person["id"], scope=StoryQueryScope(project_id="beta")
        )
    assert getattr(exc.value, "code", None) == "scope_denied"
