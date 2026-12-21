import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.story_analysis_import import (
    extract_analysis_template,
    scan_reference_proper_noun_leaks,
)
from backend.story_blueprint_rules import (
    BlueprintValidationError,
    blueprint_content_hash,
    empty_book_content,
    normalize_book_content,
)
from backend.story_review import ReviewService, content_fingerprint
from backend.story_state import StoryStateStore
from backend.story_style_compiler import compile_style_rules


def test_reference_isolation_preserves_legacy_hash_and_compiles_into_style_taboos():
    legacy = empty_book_content()
    assert "reference_isolation" not in legacy
    assert blueprint_content_hash(normalize_book_content({})) == blueprint_content_hash(legacy)

    configured = normalize_book_content({
        "reference_isolation": {
            "source_analysis_path": "notes/参考样本甲拆书.md",
            "template_name": "参考样本甲 · 黄金前三章",
            "forbidden_proper_nouns": [" 顾长安 ", "天机阁", "顾长安"],
            "local_replacement_hints": {"天机阁": "司天监"},
        }
    })
    iso = configured["reference_isolation"]
    assert iso["forbidden_proper_nouns"] == ["顾长安", "天机阁"]
    assert iso["local_replacement_hints"] == {"天机阁": "司天监"}

    compiled = compile_style_rules(configured, scene_type="confrontation")
    assert "天机阁" in compiled["compiled_text"]
    assert "顾长安" in compiled["forbidden_proper_nouns"]

    with pytest.raises(BlueprintValidationError):
        normalize_book_content({"reference_isolation": "invalid"})


def test_import_analysis_extracts_structure_and_leak_guard_scans_with_project_isolation(
    monkeypatch, tmp_path
):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    store = main.get_story_store(None)

    analysis_dir = tmp_path / "notes"
    analysis_dir.mkdir(parents=True, exist_ok=True)
    analysis_md = analysis_dir / "ref_analysis.md"
    analysis_md.write_text(
        "# 《参考样本甲》黄金前三章拆书结构\n\n"
        "## 节奏骨架\n"
        "- 第1章：雨夜切入悬念，主角带伤现身。\n"
        "- 第2章：势力压迫试探，抛出一半线索。\n\n"
        "## 参考专名清单\n"
        "- 人物：顾长安、谢无妄\n"
        "- 势力/地点：天机阁、苍梧洲\n"
        "- 禁混入：太虚剑气\n",
        encoding="utf-8",
    )

    resp = client.post(
        "/api/story/blueprints/import-analysis",
        json={"source_path": "notes/ref_analysis.md"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "参考样本甲" in data["template_name"]
    assert "第1章" in data["suggested_structure"]
    nouns = set(data["reference_isolation"]["forbidden_proper_nouns"])
    assert {"顾长安", "谢无妄", "天机阁", "苍梧洲", "太虚剑气"} <= nouns

    # Traversal attempt rejected
    bad_path = client.post(
        "/api/story/blueprints/import-analysis",
        json={"source_path": "../secret.md"},
    )
    assert bad_path.status_code in {400, 404}

    # Adopt book blueprint with isolation list
    book_service = store.blueprint_service()
    draft = book_service.save_draft(
        scope_key="book",
        content={
            **empty_book_content(),
            "structure": data["suggested_structure"],
            "reference_isolation": {
                **data["reference_isolation"],
                "local_replacement_hints": {"天机阁": "司天监"},
            },
        },
        base_content_hash=book_service.current("book")["content_hash"],
        base_adopted_revision_id=book_service.current("book")["adopted_revision_id"],
        base_book_revision_id=None,
        operation_id="op_iso_draft",
    )
    cur = book_service.current("book")
    book_service.adopt(
        draft_id=draft["draft_id"],
        expected_draft_revision=draft["revision"],
        expected_current_hash=cur["content_hash"],
        expected_adopted_revision_id=cur["adopted_revision_id"],
        operation_id="op_iso_adopt",
    )

    (tmp_path / "chapters").mkdir(parents=True, exist_ok=True)
    body = "# 第8章\n\n沈青抬头望向城北，传闻那案子背后竟有天机阁的影子。\n"
    (tmp_path / "chapters" / "ch08.md").write_text(body, encoding="utf-8")
    ch = store.create_chapter(note_path="chapters/ch08.md", title="第8章", status="drafting")
    ch = store.update_chapter(
        ch["id"],
        content_hash=content_fingerprint(body),
        content_length=len(body),
        content=body,
    )

    audit = ReviewService(store, notes_root=tmp_path).create_audit(
        chapter_id=ch["id"],
        chapter_revision_id=ch["current_revision_id"],
        run_rules=True,
    )
    leak_findings = [f for f in audit["findings"] if f["rule_id"] == "blueprint.reference_noun_leak"]
    assert leak_findings
    assert leak_findings[0]["severity"] == "warning"
    assert "天机阁" in leak_findings[0]["message"]
    assert leak_findings[0]["source"]["suggested_replacement"] == "司天监"
    assert leak_findings[0]["source"]["paragraph_index"] == 3

    # Verify project isolation: beta has empty isolation list -> zero findings on same text
    beta = StoryStateStore(tmp_path, project_id="beta")
    beta_book = beta.blueprint_service().current("book")["content"]
    assert scan_reference_proper_noun_leaks(body, book_content=beta_book) == []
