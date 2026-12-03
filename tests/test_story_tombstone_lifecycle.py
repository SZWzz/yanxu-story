"""可恢复删除的生命周期：保留期限、过期之后的可见提示、显式删除优先，以及矩阵反腐烂。

依据：`docs/superpowers/specs/2026-10-03-recoverable-entry-deletion-design.md` §3/§5/§6/§9/§10。
用真 parser + 真临时 store，不走 HTTP；只开临时 vault。
"""

from datetime import datetime, timedelta, timezone

from backend.story_entry_tombstones import (
    SNAPSHOT_TABLES,
    list_tombstones,
    purge_expired_tombstones,
    retention_days,
    tombstone_record,
)
from backend.story_knowledge import sync_story_record, sync_story_rule_documents
from backend.story_record_markdown import _delete_story_record_impl

from story_identity_fixtures import (
    ids_by_name,
    identity_vault,  # noqa: F401  （fixture 靠模块命名空间暴露给 pytest）
)

#: 快照矩阵**故意不覆盖**的表 → 必须逐条写明理由（空话会让守卫失去意义）。
MATRIX_EXCLUSIONS = {
    "story_catalog_members": (
        "导航目录成员今天就不随记录删除（既有语义：留悬空行），可恢复删除不改它，"
        "所以也没有「要恢复的行」——设计 §3 矩阵末两行"
    ),
    "story_entry_tombstones": (
        "它**就是** tombstone 本身：删一条记录是往里**写**行，不是丢行；"
        "把它自己快照进自己没有意义，粘回也不该复活「tombstone 的行」"
    ),
}


#: 矩阵里**这个库里可能还没有**的表 → 逐条写明为什么可以先登记（表不存在时快照自动跳过）。
MATRIX_PENDING_TABLES = {
}


def _backdate(store, days: int) -> None:
    """把这张表里的 tombstone 全改成 `days` 天前（模拟"放久了"）。"""

    stamp = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="microseconds")
    with store._connect() as connection:
        connection.execute(
            "UPDATE story_entry_tombstones SET tombstoned_at = ? WHERE project_id = ?",
            (stamp, store.project_id),
        )


def _cut_person(store, notes, write_people) -> str:
    """造出"剪下「甲」保存"之后的状态，返回甲的原 id。"""

    write_people(["甲", "乙"])
    sync_story_rule_documents(notes, store)
    before = ids_by_name(store)["甲"]
    write_people(["乙"])
    sync_story_rule_documents(notes, store)
    return before


def test_the_retention_default_is_bounded_and_ignores_junk(monkeypatch):
    """期限口径：默认 30 天；调不出数字或越界一律回默认（不抛、不静默取 0）。"""

    monkeypatch.delenv("STORYIDE_TOMBSTONE_RETENTION_DAYS", raising=False)
    assert retention_days() == 30
    for junk in ("", "abc", "0", "-3", "99999"):
        monkeypatch.setenv("STORYIDE_TOMBSTONE_RETENTION_DAYS", junk)
        assert retention_days() == 30, f"{junk!r} 应当回默认值"
    monkeypatch.setenv("STORYIDE_TOMBSTONE_RETENTION_DAYS", "7")
    assert retention_days() == 7


def test_an_expired_tombstone_is_dropped_on_the_write_path_and_a_fresh_one_is_not(identity_vault):
    """写路径顺带清过期 tombstone：过期的走、没到期的留（有界、只在写路径）。"""

    store, notes, write_people = identity_vault
    _cut_person(store, notes, write_people)
    assert len(list_tombstones(store)) == 1

    sync_story_rule_documents(notes, store)
    assert len(list_tombstones(store)) == 1, "还没到期就被清掉了：粘回窗口被无端缩短"

    _backdate(store, 40)
    sync_story_rule_documents(notes, store)
    assert list_tombstones(store) == [], "过期的 tombstone 没在写路径上被清掉"

    # 反向对照：直接调清理入口也走得掉（证明上面那句红不是"清理压根没实现"）
    _cut_person(store, notes, write_people)
    _backdate(store, 40)
    purged = purge_expired_tombstones(store)
    assert purged["count"] == 1 and purged["retention_days"] == 30
    assert list_tombstones(store) == []


def test_pasting_back_after_the_retention_window_creates_a_new_record(identity_vault):
    """C4（无 marker 那条路）：期限过了再粘回，不可能再认出旧身份 ⇒ 落成新建，不假装恢复。

    「没有 marker 就认不出」是**诚实**的结论：tombstone 已经清掉，手写条目身上除了名字
    没有任何指向旧记录的东西，名字又不构成身份（同名的另一个人是常事）。带 marker 的粘回
    另有判据（见下一条），它至少能说出"这个 id 已经不可恢复"。
    """

    store, notes, write_people = identity_vault
    gone = _cut_person(store, notes, write_people)
    _backdate(store, 40)

    write_people(["甲", "乙"])
    result = sync_story_rule_documents(notes, store)

    assert ids_by_name(store)["甲"] != gone, "超过期限还拿回了原 id，等于没有保留期限"
    assert result["deleted"]["entities"] == 0
    assert result["revived"] == [], "没有 tombstone 却说复活了"
    assert result["created"]["entities"] == 1


def test_pasting_back_an_unknown_marker_says_it_cannot_be_recovered(identity_vault):
    """C4（带 marker 那条路）：id 已经不在可恢复范围里 ⇒ 说出来 + 不猜（模块冻结待裁决）。"""

    from story_identity_fixtures import entity_block, write_doc

    store, notes, write_people = identity_vault
    write_people(["甲", "乙"])
    sync_story_rule_documents(notes, store)
    gone = ids_by_name(store)["甲"]

    def marked(names_with_ids) -> None:
        blocks = "\n".join(
            f"<!-- storyide:entity:{record_id} -->\n{entity_block(name)}"
            for name, record_id in names_with_ids
        )
        write_doc(notes, "人物.md", f"# 人物设定\n\n## 人物\n\n{blocks}")

    marked([("甲", gone), ("乙", ids_by_name(store)["乙"])])
    sync_story_rule_documents(notes, store)
    marked([("乙", ids_by_name(store)["乙"])])
    sync_story_rule_documents(notes, store)
    assert "甲" not in ids_by_name(store)
    _backdate(store, 40)

    marked([("甲", gone), ("乙", ids_by_name(store)["乙"])])
    result = sync_story_rule_documents(notes, store)

    assert "甲" not in ids_by_name(store), "旧 id 已经不在了，不许凭空复活"
    assert result["created"]["entities"] == 0, "未知 marker 不许猜成新建（§0.2 的保守口径）"
    assert any("无法自动恢复" in item for item in result["warnings"]), (
        f"必须说出这一格为什么恢复不了，当前 warnings = {result['warnings']}"
    )
    assert result["needs_decision"], "未知 marker 要交给作者裁决，不能静默跳过"


def test_an_explicit_delete_forgets_the_tombstones_it_cascades(identity_vault):
    """C6：显式删除优先于恢复 —— 连**已经进了 tombstone** 的子记录也一起忘掉。"""

    store, notes, write_people = identity_vault
    write_people(["甲", "乙"])
    sync_story_rule_documents(notes, store)
    ids = ids_by_name(store)

    relation = store.create_relationship(
        source_entity_id=ids["甲"], target_entity_id=ids["乙"], relation_type="friend"
    )
    # 关系条目被剪掉 ⇒ 它的行进了 tombstone（活表里已经没有它了）
    tombstone_record(
        store,
        "relationship",
        relation,
        module="relations",
        source_key=f"relationship:{relation['id']}",
    )
    assert [row["record_id"] for row in list_tombstones(store)] == [relation["id"]]
    assert store.get_relationship(relation["id"]) is None

    entity = store.get_entity(ids["甲"])
    _delete_story_record_impl(
        notes,
        store,
        "entity",
        ids["甲"],
        expected_revision_id=entity["revision_id"],
        expected_updated_at=entity["updated_at"],
    )
    assert list_tombstones(store) == [], (
        "显式删除之后还能把子记录粘回来，等于显式删除不作数"
    )


def test_the_snapshot_matrix_covers_every_table_a_record_delete_touches(identity_vault):
    """反腐烂：分母**量出来**（外键级联 + (record_type, record_id) 间接引用），不是手抄的。"""

    store, _notes, _write = identity_vault
    parents = ("entities", "relationships", "facts", "threads")
    with store._connect() as connection:
        tables = [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        ]
        cascaded = set()
        for table in tables:
            for row in connection.execute(f'PRAGMA foreign_key_list("{table}")').fetchall():
                if row[2] in parents:
                    cascaded.add(table)
        indirect = set()
        for table in tables:
            columns = {
                row[1] for row in connection.execute(f'PRAGMA table_info("{table}")').fetchall()
            }
            if {"record_type", "record_id"} <= columns:
                indirect.add(table)

    derived = cascaded | indirect
    assert len(derived) >= 10, f"分母只抖出 {len(derived)} 张表，扫描形状大概变了：{sorted(derived)}"
    for table, reason in MATRIX_EXCLUSIONS.items():
        assert reason.strip(), f"{table} 的排除理由不能是空话"
        assert table in derived, f"排除清单里的 {table} 不在分母里，是条死条目"
        assert table not in SNAPSHOT_TABLES
    missing = sorted(derived - SNAPSHOT_TABLES - set(MATRIX_EXCLUSIONS))
    assert not missing, (
        "这些表会被「删掉一条记录」带走、或者按 (record_type, record_id) 指着它，"
        f"却不在快照矩阵里：{missing} —— 少了它们的行，粘回之后就是静默缺件"
    )
    for table, reason in MATRIX_PENDING_TABLES.items():
        assert reason.strip(), f"{table} 的先登记理由不能是空话"
        assert table in SNAPSHOT_TABLES, f"{table} 不在矩阵里，这条登记是死的"
    # 矩阵里的名字要么这个库真有，要么已登记为"尚未入库的表"（防止写错表名混进来）
    unknown = sorted(SNAPSHOT_TABLES - set(tables) - set(MATRIX_PENDING_TABLES))
    assert not unknown, f"矩阵里有既不认识、也说不出来源的表：{unknown}"
    for required in ("entities", "relationships", "facts", "threads", "story_assets"):
        assert required in SNAPSHOT_TABLES, f"快照矩阵漏了 {required}"


def test_pasting_back_a_world_restores_its_world_profile(identity_vault):
    store, notes, _write_people = identity_vault
    world = store.create_entity(kind="world", name="示例世界", summary="灵气与王朝并立")
    store.update_world_profile(
        world["id"],
        {"era_context": "灵气衰退期", "geography": "九州"},
        expected_revision_id=world["revision_id"],
    )
    world = store.get_entity(world["id"])
    sync_story_record(notes, store, "entity", world)
    path = notes / "世界资料.md"
    original = path.read_text(encoding="utf-8")
    path.write_text(
        "---\ntags: [世界资料]\nstory_role: 世界资料\nformat_version: 1\n---\n\n"
        "# 世界资料\n\n## 世界\n",
        encoding="utf-8",
    )

    sync_story_rule_documents(notes, store)
    assert store.get_entity(world["id"]) is None

    legacy_document = original.replace("- 时代背景：灵气衰退期\n", "").replace("- 地理格局：九州\n", "")
    path.write_text(legacy_document, encoding="utf-8")
    result = sync_story_rule_documents(notes, store)

    assert [item["record_id"] for item in result["revived"] if item["record_type"] == "entity"] == [world["id"]]
    assert store.get_world_profile(world["id"])["profile"] == {
        "era_context": "灵气衰退期", "geography": "九州",
    }


def test_pasting_back_restores_the_records_field_change_history(identity_vault):
    """字段变更流水随记录一起被删，就必须随它一起回来。

    2026-12-02：`story_state_changes` 有 `entity_id … ON DELETE CASCADE`，删一条记录会带走
    它的流水，但它当时既不在快照矩阵、也不在排除清单 —— 粘回之后作者看到的是"这段历史
    从来没发生过"。矩阵守卫（本文件另一条用例）量出了这个缺口；这一条钉住修好之后的形状。
    """

    store, notes, write_people = identity_vault
    write_people(["甲", "乙"])
    sync_story_rule_documents(notes, store)
    # `story_state_changes` 的 project_id 有外键；身份夹具不像 app 那样先建 project 行，
    # 这里显式要一份（与真实入口一致），否则先红在 FK 上，量不到矩阵缺口。
    store.get_project()
    person = store.get_entity(ids_by_name(store)["甲"])
    assert person is not None
    position = store.create_position(label="第一章开头")
    store.record_story_state_changes(
        entity_id=person["id"],
        effective_position_id=position["id"],
        changes=[
            {
                "field_kind": "core",
                "field_id": "summary",
                "before": "旧的一句话",
                "after": "新的一句话",
            }
        ],
    )
    history_before = store.list_story_state_changes(person["id"])
    assert len(history_before) == 1

    write_people(["乙"])
    sync_story_rule_documents(notes, store)
    assert store.get_entity(person["id"]) is None
    assert store.list_story_state_changes(person["id"]) == [], "删记录时流水没被带走，前提不成立"

    write_people(["甲", "乙"])
    result = sync_story_rule_documents(notes, store)

    assert [item["record_id"] for item in result["revived"] if item["record_type"] == "entity"] == [person["id"]]
    history_after = store.list_story_state_changes(person["id"])
    assert len(history_after) == 1, "粘回之后流水少了：快照矩阵漏了 story_state_changes"
    assert history_after[0]["field_id"] == "summary"
    assert history_after[0]["before"] == "旧的一句话"


def test_pasting_back_an_organization_restores_profile_without_markdown_fields(identity_vault):
    store, notes, _write_people = identity_vault
    organization = store.create_entity(kind="organization", name="巡夜司", summary="王城夜间治安")
    store.update_organization_profile(
        organization["id"],
        {"purpose": "守护王城", "structure": "司主统领三处"},
        expected_revision_id=organization["revision_id"],
    )
    organization = store.get_entity(organization["id"])
    sync_story_record(notes, store, "entity", organization)
    path = notes / "人物.md"
    original = path.read_text(encoding="utf-8")
    path.write_text(
        "---\ntags: [人物设定]\nstory_role: 人物\nformat_version: 1\n---\n\n"
        "# 人物设定\n\n## 人物\n",
        encoding="utf-8",
    )
    sync_story_rule_documents(notes, store)
    assert store.get_entity(organization["id"]) is None

    legacy_document = original.replace("- 宗旨：守护王城\n", "").replace("- 组织结构：司主统领三处\n", "")
    path.write_text(legacy_document, encoding="utf-8")
    result = sync_story_rule_documents(notes, store)

    assert [item["record_id"] for item in result["revived"] if item["record_type"] == "entity"] == [organization["id"]]
    assert store.get_organization_profile(organization["id"])["profile"] == {
        "purpose": "守护王城", "structure": "司主统领三处",
    }


def test_pasting_back_a_faction_restores_profile_without_markdown_fields(identity_vault):
    store, notes, _write_people = identity_vault
    faction = store.create_entity(kind="faction", name="逐日盟", summary="反对王朝垄断灵脉")
    store.update_faction_profile(
        faction["id"], {"stance": "反对灵脉垄断"}, expected_revision_id=faction["revision_id"]
    )
    faction = store.get_entity(faction["id"])
    sync_story_record(notes, store, "entity", faction)
    path = notes / "人物.md"
    original = path.read_text(encoding="utf-8")
    path.write_text(
        "---\ntags: [人物设定]\nstory_role: 人物\nformat_version: 1\n---\n\n"
        "# 人物设定\n\n## 人物\n",
        encoding="utf-8",
    )
    sync_story_rule_documents(notes, store)
    assert store.get_entity(faction["id"]) is None
    path.write_text(original.replace("- 立场与主张：反对灵脉垄断\n", ""), encoding="utf-8")
    result = sync_story_rule_documents(notes, store)
    assert [item["record_id"] for item in result["revived"] if item["record_type"] == "entity"] == [faction["id"]]
    assert store.get_faction_profile(faction["id"])["profile"] == {"stance": "反对灵脉垄断"}


def test_pasting_back_a_location_restores_place_profile_without_reclassifying_kind(identity_vault):
    store, notes, _write_people = identity_vault
    location = store.create_entity(kind="location", name="旧灯塔", summary="港口北侧的灯塔")
    store.update_place_profile(
        location["id"], {"place_type": "灯塔", "access_limits": "仅守塔人可进入"},
        expected_revision_id=location["revision_id"],
    )
    location = store.get_entity(location["id"])
    sync_story_record(notes, store, "entity", location)
    path = notes / "世界.md"
    original = path.read_text(encoding="utf-8")
    path.write_text(
        "---\ntags: [世界设定]\nstory_role: 世界\nformat_version: 1\n---\n\n"
        "# 世界设定\n\n## 规则\n",
        encoding="utf-8",
    )
    sync_story_rule_documents(notes, store)
    assert store.get_entity(location["id"]) is None
    restored_markdown = original.replace("- 地点类别：灯塔\n", "")
    restored_markdown = restored_markdown.replace("- 进入限制：仅守塔人可进入\n", "")
    path.write_text(restored_markdown, encoding="utf-8")
    result = sync_story_rule_documents(notes, store)
    assert [item["record_id"] for item in result["revived"] if item["record_type"] == "entity"] == [location["id"]]
    assert store.get_entity(location["id"])["kind"] == "location"
    assert store.get_place_profile(location["id"])["profile"] == {
        "place_type": "灯塔", "access_limits": "仅守塔人可进入",
    }


def test_pasting_back_a_term_restores_its_profile_when_old_markdown_has_no_profile_fields(identity_vault):
    store, notes, _write_people = identity_vault
    term = store.create_entity(kind="term", name="灵气", summary="天地间可被修炼者吸收的能量")
    store.update_term_profile(
        term["id"], {"aliases": ["元气", "灵息"], "domain": "修炼体系"},
        expected_revision_id=term["revision_id"],
    )
    term = store.get_entity(term["id"])
    sync_story_record(notes, store, "entity", term)
    path = notes / "世界.md"
    original = path.read_text(encoding="utf-8")
    path.write_text(
        "---\ntags: [世界设定]\nstory_role: 世界\nformat_version: 1\n---\n\n"
        "# 世界设定\n\n## 规则\n",
        encoding="utf-8",
    )
    sync_story_rule_documents(notes, store)
    assert store.get_entity(term["id"]) is None
    restored_markdown = original.replace("- 术语别名：元气、灵息\n", "")
    restored_markdown = restored_markdown.replace("- 所属领域：修炼体系\n", "")
    path.write_text(restored_markdown, encoding="utf-8")

    result = sync_story_rule_documents(notes, store)

    assert [item["record_id"] for item in result["revived"] if item["record_type"] == "entity"] == [term["id"]]
    assert store.get_entity(term["id"])["kind"] == "term"
    assert store.get_entity(term["id"])["summary"] == "天地间可被修炼者吸收的能量"
    assert store.get_term_profile(term["id"])["profile"] == {
        "aliases": ["元气", "灵息"], "domain": "修炼体系",
    }


def test_pasting_back_an_item_restores_its_object_profile_when_old_markdown_has_no_profile_fields(identity_vault):
    store, notes, _write_people = identity_vault
    item = store.create_entity(kind="item", name="旧钥匙", summary="打开北塔的铜钥匙")
    store.update_object_profile(
        item["id"], {"category": "钥匙", "appearance_material": "铜制", "limits_cost": "只能开启北塔旧锁"},
        expected_revision_id=item["revision_id"],
    )
    item = store.get_entity(item["id"])
    sync_story_record(notes, store, "entity", item)
    path = notes / "世界.md"
    original = path.read_text(encoding="utf-8")
    path.write_text(
        "---\ntags: [世界设定]\nstory_role: 世界\nformat_version: 1\n---\n\n"
        "# 世界设定\n\n## 规则\n",
        encoding="utf-8",
    )
    sync_story_rule_documents(notes, store)
    assert store.get_entity(item["id"]) is None
    restored_markdown = original.replace("- 物件类别：钥匙\n", "")
    restored_markdown = restored_markdown.replace("- 外观与材质：铜制\n", "")
    restored_markdown = restored_markdown.replace("- 限制与代价：只能开启北塔旧锁\n", "")
    path.write_text(restored_markdown, encoding="utf-8")

    result = sync_story_rule_documents(notes, store)

    assert [item["record_id"] for item in result["revived"] if item["record_type"] == "entity"] == [item["id"]]
    assert store.get_entity(item["id"])["kind"] == "item"
    assert store.get_object_profile(item["id"])["profile"] == {
        "category": "钥匙", "appearance_material": "铜制", "limits_cost": "只能开启北塔旧锁",
    }
