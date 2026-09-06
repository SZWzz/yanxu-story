"""故事骨架向导的轻量数据与幂等物化测试。"""

from storyos_legacy import project_store as ps
from storyos_legacy import story_index as si
from storyos_legacy import templates


def test_new_project_has_resumable_setup_draft(tmp_path):
    root = tmp_path / "novel"
    project = ps.create_project(root, title="测试故事")

    assert project["setup"]["status"] == "not_started"
    assert project["setup"]["draft"]["characters"] == []

    draft = project["setup"]["draft"]
    draft["story_profile"]["premise"] = "一个失去记忆的人寻找自己的名字"
    saved = ps.save_setup(
        root, draft=draft, status="in_progress", template_id="character-driven",
        current_step=2, title="失忆者",
    )
    reopened = ps.open_project(root)
    assert saved["title"] == "失忆者"
    assert reopened["setup"]["current_step"] == 2
    assert reopened["setup"]["draft"]["story_profile"]["premise"] == draft["story_profile"]["premise"]


def test_old_project_gets_setup_defaults_without_migration(tmp_path):
    root = tmp_path / "legacy"
    root.mkdir()
    (root / "project.json").write_text(
        '{"version": 1, "title": "旧故事", "next_chapter_no": 1, "immutable_chapter_nos": []}\n',
        encoding="utf-8",
    )

    reopened = ps.open_project(root)

    assert reopened["version"] == 1
    assert reopened["setup"]["status"] == "not_started"
    assert reopened["setup"]["draft"]["world_anchor"]["rules"] == ""
    assert '"setup"' not in (root / "project.json").read_text(encoding="utf-8")


def test_setup_canon_upserts_by_name_and_relation(tmp_path):
    root = tmp_path / "novel"
    ps.create_project(root)

    first = si.upsert_entity(root, name="林昭", type="character", definition="主角")
    second = si.upsert_entity(root, name="顾宁", type="character", definition="对立者")
    si.upsert_relation(root, from_name=first["name"], to_name=second["name"], type="怀疑", valid_from=1)
    si.upsert_entity(root, name="林昭", type="character", definition="主角，正在寻找真相")
    si.upsert_relation(root, from_name="林昭", to_name="顾宁", type="怀疑", valid_from=1)

    assert len(si.list_entities(root)) == 2
    assert len(si.list_relations(root)) == 1
    assert "正在寻找真相" in si.list_entities(root)[0]["definition"]


def test_templates_are_lightweight_and_stable():
    items = templates.list_templates()
    assert [item["id"] for item in items] == [
        "light-novel", "character-driven", "mystery", "fantasy-world",
    ]
    assert templates.has_template("light-novel")
    assert not templates.has_template("unknown")
