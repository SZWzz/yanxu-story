"""AM19: author-material documents stay out of model input."""

from __future__ import annotations

from backend import story_rag
from backend.story_material_field_service import MaterialFieldService
from backend.story_state import StoryStateStore

SENTINEL = "天风雷-绝密-SENTINEL"


def _vault(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    store.create_project(project_id="alpha", name="alpha")
    notes = tmp_path / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    return store, notes


def test_author_material_documents_never_reach_the_model_input(tmp_path):
    store, notes = _vault(tmp_path)
    entity = store.create_entity(kind="character", name="顾宁")
    fields = MaterialFieldService(store, notes)
    field = fields.create_field("builtin:character", "灵根", "text")
    before = fields.read_values(entity["id"])
    fields.write_values(entity["id"], {field["id"]: SENTINEL}, before["revision_id"])
    assert (notes / "自定义资料.md").exists()

    counter: dict[str, int] = {}
    hits = story_rag.lexical_search(str(notes), SENTINEL, limit=5, excluded_counter=counter)

    assert [hit["path"] for hit in hits] == []
    assert counter.get("author_material_documents", 0) >= 1
    # Author-facing reads remain available; protection applies only to model input.
    assert fields.read_values(entity["id"])["values"][field["id"]] == SENTINEL


def test_the_exclusion_is_targeted_not_a_blanket_stop(tmp_path):
    _store, notes = _vault(tmp_path)
    (notes / "普通笔记.md").write_text(f"# 笔记\n\n{SENTINEL}\n", encoding="utf-8")
    (notes / "自定义资料.md").write_text(f"# 作者资料\n\n{SENTINEL}\n", encoding="utf-8")

    hits = story_rag.lexical_search(str(notes), SENTINEL, limit=5)

    assert [hit["path"] for hit in hits] == ["普通笔记.md"]
