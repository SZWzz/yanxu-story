"""K02 片 2 的判据：导航目录/成员、最小语义关系词表，以及"目录归类不改正典"这条不变量。

计划 §4.1/§4.2 的三件事在这里逐条可测：

1. **目录是导航投影，不是第二套事实**：成员以有类型的 `record_ref`（`record_type` + `record_id`）
   引用权威记录；同一条记录可以挂在两个目录下，实体行**只有一份**。
2. **目录 parent 关系无环**；拖动目录不写正典，删除导航引用不删实体。
3. **目录归类不复用语义关系**：移动/归类别不得往 `relationships` 写行；
   语义侧只补计划点名的最小程序词（`located_in` / `contains` / `participates_in`）。

跨项目引用必须被拒（作者要求项目隔离不变）。守卫那一条按作者第 7 条扩到**全部**
project-scoped 表，特殊处理必须登记理由。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from backend.story_state import StoryStateError, StoryStateStore

CATALOG_TABLES = ("story_catalogs", "story_catalog_members")


@pytest.fixture
def store(tmp_path):
    return StoryStateStore(tmp_path, project_id="alpha")


def _entity(store: StoryStateStore, kind: str, name: str) -> str:
    return store.create_entity(kind=kind, name=name)["id"]


def _table_names(store: StoryStateStore) -> set[str]:
    with store._connect() as connection:
        rows = connection.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    return {str(row[0]) for row in rows}


def _columns(store: StoryStateStore, table: str) -> set[str]:
    with store._connect() as connection:
        rows = connection.execute(f'PRAGMA table_info("{table}")').fetchall()
    return {str(row[1]) for row in rows}


def test_catalog_and_member_tables_exist_and_are_project_scoped(store):
    tables = _table_names(store)
    assert set(CATALOG_TABLES) <= tables, f"导航层级没建表，当前表里带 catalog 的只有 {sorted(t for t in tables if 'catalog' in t)}"
    for table in CATALOG_TABLES:
        assert "project_id" in _columns(store, table), f"{table} 没有 project_id，项目隔离无从可谈"


def test_story_graph_rules_build_a_pure_dto_from_store_rows():
    from backend.story_graph_rules import build_story_graph

    graph = build_story_graph(
        entities=[{"id": "ent_a", "kind": "character", "name": "阿青", "status": "active"}],
        chapters=[{"id": "ch_1", "title": "第一章", "status": "drafting"}],
        threads=[
            {
                "id": "thread_1",
                "title": "盐帮的债",
                "status": "open",
                "entity_ids": ["ent_a"],
                "chapter_ids": ["ch_1"],
            }
        ],
        relationships=[
            {
                "id": "rel_1",
                "source_entity_id": "ent_a",
                "target_entity_id": "ent_b",
                "relation_type": "rival",
                "status": "active",
            }
        ],
        facts=[
            {
                "id": "fact_text",
                "subject_entity_id": "ent_a",
                "object_entity_id": None,
                "predicate": "owes",
                "status": "active",
            },
            {
                "id": "fact_edge",
                "subject_entity_id": "ent_a",
                "object_entity_id": "ent_b",
                "predicate": "knows",
                "status": "active",
            },
        ],
    )

    assert graph == {
        "nodes": [
            {"id": "ent_a", "type": "entity", "kind": "character", "label": "阿青", "status": "active", "aliases": [], "summary": ""},
            {"id": "ch_1", "type": "chapter", "label": "第一章", "status": "drafting"},
            {"id": "thread_1", "type": "thread", "label": "盐帮的债", "status": "open"},
        ],
        "edges": [
            # 2026-12-12：每条边带 `family`，画布按它区分 关系/事实/故事线/章节。
            {"id": "rel_1", "source": "ent_a", "target": "ent_b", "family": "relationship", "type": "rival", "status": "active"},
            {"id": "fact_edge", "source": "ent_a", "target": "ent_b", "family": "fact", "type": "fact", "label": "knows", "status": "active"},
            {"id": "thread_1:ent_a", "source": "thread_1", "target": "ent_a", "family": "thread", "type": "thread", "status": "open"},
            {"id": "thread_1:ch_1", "source": "thread_1", "target": "ch_1", "family": "thread", "type": "thread", "status": "open"},
        ],
    }


def test_one_record_can_sit_in_two_catalogs_without_duplicating_the_entity(store):
    """同一记录多导航引用，实体只存一份 —— 计划 §4.1「分类是导航投影，不是复制实体」。"""
    entity_id = _entity(store, "character", "示例人物")
    north = store.create_catalog(name="第一卷人物")["id"]
    south = store.create_catalog(name="回忆线人物")["id"]

    store.add_catalog_member(north, record_type="entity", record_id=entity_id)
    store.add_catalog_member(south, record_type="entity", record_id=entity_id)

    assert len(store.list_entities()) == 1, "导航引用把实体复制成了两行"
    assert [item["record_id"] for item in store.list_catalog_members(north)] == [entity_id]
    assert [item["record_id"] for item in store.list_catalog_members(south)] == [entity_id]


def test_a_catalog_cannot_become_a_child_of_its_own_descendant(store):
    """目录无环：把 parent 挂到自己子孙下面必须被拒。"""
    parent = store.create_catalog(name="上层")["id"]
    child = store.create_catalog(name="下层", parent_id=parent)["id"]
    grandchild = store.create_catalog(name="下下层", parent_id=child)["id"]

    with pytest.raises(StoryStateError, match="cycle"):
        store.move_catalog(parent, parent_id=grandchild)

    # 自己挂自己也是环
    with pytest.raises(StoryStateError, match="cycle"):
        store.move_catalog(parent, parent_id=parent)


def test_moving_a_catalog_node_does_not_touch_the_canon_row(store):
    """拖动分类不改故事正典（作者第 1 条）。"""
    entity_id = _entity(store, "character", "灯守")
    before = store.get_entity(entity_id)

    from_catalog = store.create_catalog(name="草稿区")["id"]
    to_catalog = store.create_catalog(name="定稿区")["id"]
    member = store.add_catalog_member(from_catalog, record_type="entity", record_id=entity_id)

    store.move_catalog_member(member["id"], target_catalog_id=to_catalog)

    assert store.get_entity(entity_id) == before, "目录移动写到了实体行上：导航投影动了正典"
    assert store.list_catalog_members(from_catalog) == []
    assert [item["record_id"] for item in store.list_catalog_members(to_catalog)] == [entity_id]


def test_removing_a_navigation_reference_never_deletes_the_record(store):
    entity_id = _entity(store, "place", "旧港")
    catalog = store.create_catalog(name="地理")["id"]
    member = store.add_catalog_member(catalog, record_type="entity", record_id=entity_id)

    store.remove_catalog_member(member["id"])

    assert store.get_entity(entity_id) is not None, "删掉一条导航引用把实体本身删了"
    assert store.list_catalog_members(catalog) == []


def test_navigation_moves_never_write_story_relationships(store):
    """目录归类不复用语义关系：投影动作不许往 `relationships` 落行。"""
    entity_id = _entity(store, "organization", "盐帮")
    a = store.create_catalog(name="甲区")["id"]
    b = store.create_catalog(name="乙区")["id"]
    member = store.add_catalog_member(a, record_type="entity", record_id=entity_id)

    store.move_catalog_member(member["id"], target_catalog_id=b)
    store.remove_catalog_member(member["id"])
    store.delete_catalog(b)

    assert store.list_relationships() == [], "归类动作写进了语义关系表"
    assert store.get_entity(entity_id) is not None


def test_minimal_semantic_vocabulary_accepts_the_planned_types(store):
    """计划 §4.2 要求补的最小词表：located_in / contains / participates_in。"""
    harbor = _entity(store, "place", "旧港")
    district = _entity(store, "world", "潮线辖区")
    faction = _entity(store, "faction", "潮线帮")
    person = _entity(store, "character", "示例人物乙")

    located = store.create_relationship(
        source_entity_id=harbor, target_entity_id=district, relation_type="located_in"
    )
    contains = store.create_relationship(
        source_entity_id=district, target_entity_id=harbor, relation_type="contains"
    )
    participates = store.create_relationship(
        source_entity_id=person, target_entity_id=faction, relation_type="participates_in"
    )

    assert [located["relation_type"], contains["relation_type"], participates["relation_type"]] == [
        "located_in",
        "contains",
        "participates_in",
    ]


def test_catalog_membership_rejects_a_reference_from_another_project(store, tmp_path):
    """跨项目引用必须拒：项目隔离是要保留的资产。"""
    other = StoryStateStore(tmp_path, project_id="beta")
    foreign = other.create_entity(kind="character", name="别的项目的人")

    catalog = store.create_catalog(name="本地区")["id"]
    with pytest.raises(StoryStateError, match="project"):
        store.add_catalog_member(catalog, record_type="entity", record_id=foreign["id"])

    assert store.list_catalog_members(catalog) == []


def test_catalog_membership_checks_the_record_type_against_the_record_it_points_at(store):
    """record_ref 是有类型的：说 `fact` 却给一个实体 id，必须报错而不是静默存下。"""
    entity_id = _entity(store, "character", "裴渡")
    catalog = store.create_catalog(name="目录")["id"]

    with pytest.raises(StoryStateError):
        store.add_catalog_member(catalog, record_type="fact", record_id=entity_id)
    with pytest.raises(StoryStateError):
        store.add_catalog_member(catalog, record_type="nonsense", record_id=entity_id)
    with pytest.raises(StoryStateError):
        store.add_catalog_member(catalog, record_type="entity", record_id="ent_does_not_exist")

    store.add_catalog_member(catalog, record_type="entity", record_id=entity_id)


def test_migrations_are_idempotent_and_keep_legacy_identity_rows(store):
    """重跑迁移不得造出重复记录；旧 `kind=thread` 的兼容行原样可读（作者第 1 条）。"""
    legacy = store.create_entity(kind="thread", name="旧伏笔（历史上是 entity）")
    catalog = store.create_catalog(name="重复执行也要稳定")["id"]
    store.add_catalog_member(catalog, record_type="entity", record_id=legacy["id"])
    before_entities = len(store.list_entities())
    before_members = len(store.list_catalog_members(catalog))

    reopened = StoryStateStore(store.vault_root, project_id="alpha")
    reopened._initialize()
    reopened._initialize()

    assert len(reopened.list_entities()) == before_entities, "重跑迁移动了实体行数"
    assert len(reopened.list_catalog_members(catalog)) == before_members, "重跑迁移造出重复导航引用"
    kept = reopened.get_entity(legacy["id"])
    assert kept is not None and kept["name"] == "旧伏笔（历史上是 entity）" and kept["kind"] == "thread", (
        "旧身份行被重编号、按名字合并或改了 kind"
    )


def test_every_project_scoped_table_is_backed_up_or_registers_a_reason(store):
    """作者第 7 条：清单守卫覆盖**全部** project-scoped 表，特殊处理要写明理由。

    这一条同时是 K02「新表不漏备份」的退出判据。
    注意不能拿"表必须已存在"当判据：`story_rag*` / `story_*_idempotency` 这些是
    各自服务**懒建**的（盘点文档 §6 记过这一格），空库里根本没有它们 ——
    我第一版就是这么把自己的守卫判死的。
    """
    from backend import story_backup

    with store._connect() as connection:
        scoped = set(store._project_scoped_tables(connection))
    assert set(CATALOG_TABLES) <= scoped, "新目录表没被认成项目作用域表"

    counted = set(story_backup.counted_table_names())
    unexplained = {table for table in scoped if table not in counted and table not in story_backup.BACKUP_EXCLUSIONS}
    assert not unexplained, f"这些项目作用域表既不进对账清单又没有登记理由：{sorted(unexplained)}"

    overlap = counted & set(story_backup.BACKUP_EXCLUSIONS)
    assert not overlap, f"同一张表不能既进对账清单又被排除：{sorted(overlap)}"

    # 懒建表在当前库里查不到，但它的 DDL 必须真的存在于后端某处 ——
    # 否则"理由"就是在给一张已经被改名/删掉的表打掩护。
    created_anywhere = _tables_created_by_backend_code()
    for table, reason in story_backup.BACKUP_EXCLUSIONS.items():
        assert reason.strip(), f"{table} 的排除理由不能是空话"
        assert table in created_anywhere, f"排除清单里的 {table} 没有任何 CREATE TABLE 来源，是条死条目"


def test_a_lazily_created_project_table_cannot_stay_off_the_backup_inventory():
    """守卫不能只盯"当前库里存在的表"：一张从没被任何测试打开过的懒建表，漏登记也抓不到。

    上面那条 `test_every_project_scoped_table_is_backed_up_or_registers_a_reason` 拿
    `_project_scoped_tables(connection)` 比清单 —— 表不在库里就不进分母。K01 盘点 §6 那句
    "新表若靠懒建 ⇒ 清点见不到"的**残余缺口**正是这一条：本条改成拿后端源码里的建表语句当分母。
    2026-09-27 实测：后端 55 张 `CREATE TABLE IF NOT EXISTS` 里写着 `project_id` 列的 49 张，
    45 张进对账清单、4 张登记了理由，两边都不在的 0 张 —— 这条现在是绿的，它要钉的是**下一张**新表。
    """
    from backend import story_backup

    created = _table_bodies_created_by_backend_code()
    assert created, "后端源码里抖不出一张建表语句 ⇒ 扫描正则失效，这条守卫正在空跑"
    project_scoped = {
        name
        for name, body in created.items()
        if re.search(r"(?:^|[(,]\s*)project_id\s", body.strip(), flags=re.MULTILINE)
    }
    assert len(project_scoped) > 30, f"只抖出 {len(project_scoped)} 张项目作用域表，扫描形状大概变了"

    counted = set(story_backup.counted_table_names())
    excluded = set(story_backup.BACKUP_EXCLUSIONS)
    # Agent rows have their own agent.sqlite3 backup contract, knowledge
    # index/migration rows live in the rebuildable knowledge.sqlite3 domain,
    # and experimental multi-agent rows live in simulations.sqlite3.
    separate_database_tables = {
        table
        for table in project_scoped
        if table.startswith(("agent_", "agent_v2_", "knowledge_", "story_simulation_"))
        or table == "story_custom_agents"
    }
    unregistered = sorted(project_scoped - counted - excluded - separate_database_tables)
    assert not unregistered, (
        "这些表在代码里建、写着 project_id，却既不进备份对账清单又没有排除理由："
        f"{unregistered} —— 恢复之后没有任何一处会知道它们的行丢没丢"
    )


def _table_bodies_created_by_backend_code() -> dict[str, str]:
    """后端源码里每张 `CREATE TABLE IF NOT EXISTS x (…)` 的表名 → 列定义原文。"""

    source_root = Path(__file__).resolve().parents[1] / "backend"
    pattern = re.compile(r"CREATE TABLE IF NOT EXISTS\s+([A-Za-z0-9_]+)\s*\(")
    bodies: dict[str, str] = {}
    for module in sorted(source_root.rglob("*.py")):
        text = module.read_text(encoding="utf-8")
        for match in pattern.finditer(text):
            index = match.end() - 1
            depth = 0
            for offset in range(index, len(text)):
                char = text[offset]
                if char == "(":
                    depth += 1
                elif char == ")":
                    depth -= 1
                    if depth == 0:
                        bodies.setdefault(match.group(1), text[index + 1 : offset])
                        break
    return bodies


def _tables_created_by_backend_code() -> set[str]:
    """懒建表在当前库里查不到，但建它的 DDL 必须真的存在于后端某处。

    否则"排除理由"就是在给一张已被改名或删除的表打掩护。
    """
    return set(_table_bodies_created_by_backend_code())


def test_backup_manifest_verifies_the_navigation_tables(store, tmp_path):
    """作者第 7 条的可核部分：新表进对账清单，且跨项目归档不带别人的目录。

    这条只核**备份侧**（manifest + 作用域快照）。恢复侧的端到端在 Windows 上会撞
    `os.replace` 的 WinError 5（那 6 条备份门在 HEAD 基线里就是红的），
    所以这里不拿"没跑成"当"通过"，那条留成环境阻塞。
    """
    import json
    import zipfile

    from backend.story_backup import create_story_backup

    entity_id = _entity(store, "character", "示例人物")
    catalog = store.create_catalog(name="人物卷")["id"]
    store.add_catalog_member(catalog, record_type="entity", record_id=entity_id)

    other = StoryStateStore(store.vault_root, project_id="beta")
    other_catalog = other.create_catalog(name="别的项目的目录")["id"]
    other_member = other.add_catalog_member(
        other_catalog, record_type="entity", record_id=other.create_entity(kind="character", name="别人")["id"]
    )

    # StoryStateStore 只管库，notes 树是调用方给的路径 —— 备份要归档正文，这里造一个真空目录
    notes_root = tmp_path / "notes"
    notes_root.mkdir(parents=True, exist_ok=True)
    artifact = create_story_backup(store, notes_root, tmp_path / "k02-navigator.zip")
    with zipfile.ZipFile(artifact) as archive:
        manifest = json.loads(archive.read("manifest.json").decode("utf-8"))

    for table in CATALOG_TABLES:
        assert table in manifest["counted_tables"], f"{table} 没进 counted_tables：少一行的恢复会读成健康备份"
    assert manifest["counts"]["story_catalogs"] == 1
    assert manifest["counts"]["story_catalog_members"] == 1

    # 归档里的库是裁过的：beta 的目录与引用不能跟着 alpha 的备份走。
    # 直接查归档内那份 story.sqlite3 —— 用 StoryStateStore 去开解包目录只会让它
    # 自己建一张空库，把"没带过来"读成"带过来是空的"。
    unpacked_db = tmp_path / "unpacked" / "story.sqlite3"
    unpacked_db.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(artifact) as archive:
        unpacked_db.write_bytes(archive.read("story.sqlite3"))
    import sqlite3

    probe = sqlite3.connect(str(tmp_path / "unpacked" / "story.sqlite3"))
    probe.row_factory = sqlite3.Row
    try:
        carried_catalogs = probe.execute("SELECT project_id, id FROM story_catalogs").fetchall()
        carried_members = probe.execute("SELECT id FROM story_catalog_members").fetchall()
    finally:
        probe.close()
    assert [row["project_id"] for row in carried_catalogs] == ["alpha"]
    assert len(carried_members) == 1
    assert other_member["id"] not in {row[0] for row in carried_members}


def test_http_surface_exposes_the_projection_and_refuses_bad_references(tmp_path, monkeypatch):
    """§6 K02 checklist 第 11 行：新表要过 API 校验，悬空引用与成环得是 4xx 而不是 500。"""
    from fastapi.testclient import TestClient

    from backend import main

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    entity = client.post("/api/story/entities", json={"kind": "character", "name": "示例人物"}).json()
    root = client.post("/api/story/catalogs", json={"name": "人物"}).json()
    child = client.post("/api/story/catalogs", json={"name": "第一卷", "parent_id": root["id"]}).json()
    member = client.post(
        f"/api/story/catalogs/{root['id']}/members",
        json={"record_type": "entity", "record_id": entity["id"]},
    ).json()

    assert {item["id"] for item in client.get("/api/story/catalogs").json()["catalogs"]} == {root["id"], child["id"]}
    assert [item["id"] for item in client.get(f"/api/story/catalogs/{root['id']}/members").json()["members"]] == [
        member["id"]
    ]

    # 类型与所指记录对不上：拒
    wrong_type = client.post(
        f"/api/story/catalogs/{root['id']}/members",
        json={"record_type": "fact", "record_id": entity["id"]},
    )
    assert wrong_type.status_code == 400, wrong_type.text
    # 指向不存在的记录：拒
    dangling = client.post(
        f"/api/story/catalogs/{root['id']}/members",
        json={"record_type": "entity", "record_id": "ent_不存在"},
    )
    assert dangling.status_code == 400, dangling.text
    # 成环：拒
    loop = client.patch(f"/api/story/catalogs/{root['id']}", json={"parent_id": child["id"]})
    assert loop.status_code == 400, loop.text

    # 删导航引用不碰权威记录
    assert client.delete(f"/api/story/catalog-members/{member['id']}").status_code == 200
    assert client.get(f"/api/story/entities/{entity['id']}").status_code == 200


def test_an_existing_vault_upgrades_without_touching_legacy_rows(tmp_path):
    """§6 K02 第一条就要求测"旧数据库升级"：先造一棵只有旧表的库，再用当前代码开它。

    做法是把 K02 导航表从库里拿掉，再用当前代码打开一次 —— 断言是**旧值一字未动、新表按需长出**。
    旧 `kind=thread`/`kind=fact` 行、裸 ISO 时点和 JSON 引用仍作为原始兼容值保留；
    旧版本字段的升级语义由 `test_story_revision_contract.py` 单独覆盖。
    """
    import sqlite3

    legacy_root = tmp_path / "legacy"
    seed = StoryStateStore(legacy_root, project_id="alpha")
    person = seed.create_entity(kind="character", name="示例人物")
    ally = seed.create_entity(kind="character", name="示例人物乙")
    # 这两行是**要被原样保留的旧兼容形状**，不是拿来当关系端点的 ——
    # 词表对端点 kind 有硬校验（`allied_with` 只接受 character/organization/faction），
    # 我第一版把它们当了端点，于是这条升级测试自己先造出了一个非法形状。
    legacy_thread = seed.create_entity(kind="thread", name="旧伏笔（历史上是 entity）")
    legacy_fact_kind = seed.create_entity(kind="fact", name="旧断言（历史上是 entity）")
    relationship = seed.create_relationship(
        source_entity_id=person["id"],
        target_entity_id=ally["id"],
        relation_type="allied_with",
        valid_from="0003-01-01",
        valid_to="0019-01-01",
    )
    thread = seed.create_thread(
        title="旧故事线",
        summary="只有摘要与 ID 列表的那种",
        entity_ids=[person["id"]],
        chapter_ids=[],
    )
    fact = seed.create_fact(
        subject_entity_id=person["id"],
        predicate="旧断言",
        object_value="是",
        valid_from="0011-01-01",
    )

    before = {
        "entities": [(row["id"], row["kind"], row["name"], row["summary"]) for row in seed.list_entities()],
        "relationship": dict(seed.get_relationship(relationship["id"])),
        "thread": dict(seed.get_thread(thread["id"])),
        "fact": dict(seed.get_fact(fact["id"])),
    }

    # 假装这是 K02 之前的一棵树：把新表整张删掉（旧库里它们从来不存在）
    with sqlite3.connect(legacy_root / ".storyide" / "story.sqlite3") as raw:
        raw.execute("DROP TABLE IF EXISTS story_catalog_members")
        raw.execute("DROP TABLE IF EXISTS story_catalogs")
        raw.commit()
        assert raw.execute("SELECT COUNT(*) FROM sqlite_master WHERE name LIKE 'story_catalog%'").fetchone()[0] == 0

    upgraded = StoryStateStore(legacy_root, project_id="alpha")

    with upgraded._connect() as connection:
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert set(CATALOG_TABLES) <= tables, "打开旧库没有长出导航表，升级路径没生效"

    assert [(row["id"], row["kind"], row["name"], row["summary"]) for row in upgraded.list_entities()] == before["entities"], (
        "升级动了旧实体行（重编号、按名字合并或改了 kind）"
    )
    restored_relationship = upgraded.get_relationship(relationship["id"])
    assert restored_relationship["revision_id"] == before["relationship"]["revision_id"], "目录迁移改动了关系版本"
    assert restored_relationship["valid_from"] == "0003-01-01" and restored_relationship["valid_to"] == "0019-01-01", (
        "旧的裸 ISO 时点被猜测转换了"
    )
    assert upgraded.get_thread(thread["id"])["revision_id"] == before["thread"]["revision_id"]
    assert upgraded.get_thread(thread["id"])["entity_ids"] == [person["id"]]
    assert upgraded.get_fact(fact["id"])["valid_from"] == "0011-01-01"
    assert upgraded.get_fact(fact["id"])["revision_id"] == before["fact"]["revision_id"]
    assert legacy_fact_kind["kind"] == "fact" and upgraded.get_entity(legacy_fact_kind["id"]) is not None, (
        "kind=fact 的旧兼容行读不回来了"
    )


def test_repeat_migration_on_an_upgraded_vault_still_creates_nothing_new(tmp_path):
    """升级过一次的库再反复开：目录两张表不能长第二份，旧行也不能变多。"""
    import sqlite3

    root = tmp_path / "twice"
    seed = StoryStateStore(root, project_id="alpha")
    entity = seed.create_entity(kind="character", name="示例人物乙")
    catalog = seed.create_catalog(name="人物")["id"]
    seed.add_catalog_member(catalog, record_type="entity", record_id=entity["id"])

    with sqlite3.connect(root / ".storyide" / "story.sqlite3") as raw:
        raw.execute("DROP TABLE IF EXISTS story_catalog_members")
        raw.execute("DROP TABLE IF EXISTS story_catalogs")
        raw.commit()

    for _round in range(3):
        reopened = StoryStateStore(root, project_id="alpha")
        reopened._initialize()

    assert [item["id"] for item in reopened.list_catalogs()] == []
    assert len(reopened.list_entities()) == 1

    # 重建后再挂一次，仍然只有一行引用（UNIQUE 让重复挂载幂等）
    rebuilt = reopened.create_catalog(name="人物")["id"]
    first = reopened.add_catalog_member(rebuilt, record_type="entity", record_id=entity["id"])
    again = reopened.add_catalog_member(rebuilt, record_type="entity", record_id=entity["id"])
    assert first["id"] == again["id"], "重复挂载长出了第二行引用"
    assert len(reopened.list_catalog_members(rebuilt)) == 1


def test_commit_history_carries_the_navigation_projection(store):
    """目录也要进 Story 提交历史：改了投影要看得见，恢复要回得去（§6 K02 checklist 6/7/8）。"""
    entity_id = _entity(store, "place", "旧港")
    catalog = store.create_catalog(name="地理")["id"]
    member = store.add_catalog_member(catalog, record_type="entity", record_id=entity_id)

    commit = store.create_commit(message="建好地理目录")
    snapshot = store.get_commit(commit["id"])["snapshot"]
    assert {item["id"] for item in snapshot["catalogs"]} == {catalog}
    assert {item["id"] for item in snapshot["catalog_members"]} == {member["id"]}

    store.remove_catalog_member(member["id"])
    store.delete_catalog(catalog)
    assert store.list_catalogs() == []

    diff = store.diff_commit(commit["id"])
    for key in ("catalogs", "catalog_members"):
        removed = diff[key]["removed"]
        assert removed, f"{key} 在差异里看不见：作者翻历史时这一格永远是「没变化」"
    assert {item["id"] for item in diff["catalogs"]["removed"]} == {catalog}
    assert {item["id"] for item in diff["catalog_members"]["removed"]} == {member["id"]}

    store.restore_commit(commit["id"])
    assert [item["id"] for item in store.list_catalogs()] == [catalog]
    assert [item["id"] for item in store.list_catalog_members(catalog)] == [member["id"]]
    assert store.get_entity(entity_id) is not None



def test_deleting_a_project_clears_every_navigation_and_phase_table(tmp_path):
    """K02 / K03 / K04 新表"纳入项目删除"这句，从读码升级成读数（并且顺序是有牙的那一半）。

    `StoryStateStore#delete_project` 先按一份**删除顺序**（成员先于目录、节点先于事件与故事线、
    episode 先于关系……）删，再把它没点到的带 `project_id` 的表扫一遍 —— 所以"漏一张表"这件事
    结构上不会发生，会发生的是**某一张根本没被点到**：外键是 `PRAGMA foreign_keys = ON` 开着的，
    父表一删，子表常被级联先清空，那一行在 `deleted_rows` 里就成了 0。
    本条因此**逐张点名 `deleted_rows`**，而不是只看"整体没报错"：
    牙检 D1 实测把 `story_catalog_members` 从顺序里摘掉 ⇒ 目录的级联先清了它、计数报 0 ⇒
    这一格量的是"这张表被这张表自己的 DELETE 点到了吗"。
    既有那条 `test_project_catalog_can_delete_named_project_without_touching_default`
    只建了实体与故事线，量不到这几张新表；本条把九张表逐张点名，并钉住另一个项目一行不动。
    """

    default = StoryStateStore(tmp_path, project_id="default")
    default.get_project()
    # 显式建档：`delete_project` 对"隐式项目"（只是被用起来、没建过行的）是直接拒的，
    # 那是既有的一条守卫，不是本条要量的东西
    default.create_project(project_id="alpha", name="甲项目")
    default.create_project(project_id="beta", name="乙项目")
    alpha = StoryStateStore(tmp_path, project_id="alpha")
    beta = StoryStateStore(tmp_path, project_id="beta")

    def seed(store: StoryStateStore) -> None:
        person = store.create_entity(kind="character", name="阿文")["id"]
        parent = store.create_catalog(name="第一卷")["id"]
        child = store.create_catalog(name="章下", parent_id=parent)["id"]
        store.add_catalog_member(child, record_type="entity", record_id=person)
        early = store.create_position(label="第1幕", ordinal=10)["id"]
        late = store.create_position(label="第9幕", ordinal=90)["id"]
        store.add_position_precedence(before_position_id=early, after_position_id=late)
        event = store.create_event(title="押船的暗号被念出口", position_id=late)["id"]
        thread = store.create_thread(title="暗号来处")["id"]
        store.add_thread_node(thread, stage="payoff", event_id=event)
        left = store.create_entity(kind="faction", name="潮线帮")["id"]
        right = store.create_entity(kind="faction", name="盐帮")["id"]
        relationship = store.create_relationship(
            source_entity_id=left, target_entity_id=right, relation_type="allied_with"
        )["id"]
        store.add_relationship_episode(relationship, status="ended", start_position_id=late)
        store.record_cognition(person, record_type="event", record_id=event, stance="knows", content="听过一次")
        store.record_disclosure(record_type="event", record_id=event, position_id=late)

    seed(alpha)
    seed(beta)

    deleted = default.delete_project("alpha")

    # 九张新表逐张点名：这一格要的是"确实删到了这一张"，不是"整体没报错"
    for table in (
        "story_cognitions",
        "story_disclosures",
        "story_thread_nodes",
        "story_events",
        "relationship_episodes",
        "story_position_edges",
        "story_positions",
        "story_catalog_members",
        "story_catalogs",
    ):
        assert deleted["deleted_rows"].get(table, 0) >= 1, (
            f"删除没走到 {table}（deleted_rows={deleted['deleted_rows'].get(table)}）："
            "这一族留在项目里，或者删除顺序撞了外键"
        )
    assert alpha.list_catalogs() == [] and alpha.list_events() == [] and alpha.list_positions() == []
    # 反向对照：另一个项目一行不动
    assert beta.list_catalogs() and beta.list_events() and beta.list_positions()
    assert beta.list_relationships() and beta.list_threads()



def test_deleting_a_parent_row_first_cascades_or_detaches_instead_of_refusing(tmp_path):
    """删父行**不会**抛外键错 —— 它要么把子表清空，要么把引用摘成 NULL，两种都静默。

    这条判据是为了钉住产码里一句没有依据的说明：`StoryStateStore#delete_project` 的注释原先写着
    "反过来删会撞上外键"。实测（`<WINDOWS_PATH>`，五对父子表各删一次再回滚）
    **没有一对抛错** —— 子表的键是 `ON DELETE CASCADE`（成员、episode、位置边、认知）
    或 `ON DELETE SET NULL`（线程节点的 `event_id` / `position_id`）。
    ⇒ child-first 那份顺序要的从来不是"避开报错"，而是两件事：
    ① 让 `deleted_rows` 逐表说实话（被级联先清空的那张会报成 0，DEV-20260927-024 的 D1 就是这么红的）；
    ② 不在没人看见的情况下断链（本条同时钉住节点上那两条 SET NULL：事件与位置各一条）。注释已按实测改掉。
    """

    store = StoryStateStore(tmp_path, project_id="alpha")
    person = store.create_entity(kind="character", name="阿文")["id"]
    catalog = store.create_catalog(name="第一卷")["id"]
    store.add_catalog_member(catalog, record_type="entity", record_id=person)
    position = store.create_position(label="第1幕", ordinal=10)["id"]
    event = store.create_event(title="暗号被念出口", position_id=position)["id"]
    thread = store.create_thread(title="暗号来处")["id"]
    node = store.add_thread_node(thread, stage="payoff", event_id=event, position_id=position)["id"]

    with store._connect() as connection:
        connection.execute("DELETE FROM story_catalogs WHERE project_id = ?", (store.project_id,))
        members_left = int(connection.execute("SELECT COUNT(*) FROM story_catalog_members").fetchone()[0])
        connection.execute("DELETE FROM story_events WHERE project_id = ?", (store.project_id,))
        connection.execute("DELETE FROM story_positions WHERE project_id = ?", (store.project_id,))
        node_row = connection.execute(
            "SELECT event_id, position_id FROM story_thread_nodes WHERE id = ?", (node,)
        ).fetchone()

    assert members_left == 0, (
        "目录删掉之后成员行还在：子表不再是 ON DELETE CASCADE ⇒ "
        "本条、删除顺序那段注释，以及逐表点名那条判据的读数都要重判"
    )
    assert node_row is not None, "事件删掉把节点一起带走了：event_id 不再是 SET NULL，而是级联"
    event_link, position_link = node_row[0], node_row[1]
    assert event_link is None, f"节点与事件的链接没被摘成 NULL（实测 {event_link}）：FK 语义变了，注释要跟着改"
    assert position_link is None, f"节点与位置的链接没被摘成 NULL（实测 {position_link}）：那是节点上另一条 SET NULL"
