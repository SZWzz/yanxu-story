"""K03 片 1 的判据：故事位置、关系阶段（episode），以及"编辑当前值不得覆盖全部阶段"。

口径来自 K 计划 §4.2 与 §6 K03（另见 2026-09-25 的技术意见第 3 条；按 DEC-002 它不是作者裁定）：

* 关系行保留**稳定身份**（id 不变、四列唯一键不放开），多阶段另建 episode；
* 旧的一条关系迁移成**一段 legacy episode**，时点留空 —— 未知就是未知，不猜日期；
* 结盟→决裂→再结盟要能按故事位置问出对应那一阶段；
* 同一条关系上互相矛盾的重叠区间要么拒，要么被**显式标成争议**，不能悄悄并存；
* 通过旧接口改"当前值"只动 current 投影，历史阶段原样留着。

2026-09-27 片 4 在这一族上补最后一条：**阶段要作用到送给模型的材料里**，
不是只提供一个 `relationship_episode_at` 查询 —— 打包层此前只读关系行的当前 status。
"""

from __future__ import annotations

import json
import zipfile

import pytest

from backend.context_builder import build_context
from backend.story_state import StoryStateError, StoryStateStore
from backend.utils import save_note


@pytest.fixture
def store(tmp_path):
    return StoryStateStore(tmp_path, project_id="alpha")


def _pair(store: StoryStateStore) -> tuple[str, str]:
    a = store.create_entity(kind="faction", name="潮线帮")
    b = store.create_entity(kind="faction", name="盐帮")
    return a["id"], b["id"]


def _alliance(store: StoryStateStore) -> tuple[str, str, str]:
    """造一对势力、一条同盟关系和三个故事位置（第 3/20/50 章那一幕）。"""
    left, right = _pair(store)
    relationship = store.create_relationship(
        source_entity_id=left, target_entity_id=right, relation_type="allied_with", status="active"
    )
    positions = [
        store.create_position(label="第3章·初次结盟", chapter_id=store.create_chapter(
            note_path=f"章节/ep-{i + 1}.md", title=f"第{i + 1}章", status="completed"
        )["id"], ordinal=(i + 1) * 10)
        for i in range(3)
    ]
    return relationship["id"], left, positions[0]["id"]


def test_positions_carry_no_invented_dates(store):
    """故事位置可以不知道发生在哪天：字段留空就是空，不能填一个假日期顶上。"""
    position = store.create_position(label="序章之前")
    assert position["id"].startswith("pos_")
    assert position["ordinal"] is None
    assert position["chapter_id"] is None
    assert position["calendar_label"] == "", "虚构日历标签没给就该是空，不是编出来的"


def test_an_existing_relationship_migrates_into_one_legacy_episode_without_a_time(store):
    """§6 K03：旧单关系迁移为保留稳定身份的一段 legacy episode，**不猜时点**。"""
    left, right = _pair(store)
    legacy = store.create_relationship(
        source_entity_id=left,
        target_entity_id=right,
        relation_type="allied_with",
        status="active",
        valid_from="0003-01-01",
        valid_to="0019-01-01",
    )

    reopened = StoryStateStore(store.vault_root, project_id="alpha")
    episodes = reopened.list_relationship_episodes(legacy["id"])
    assert len(episodes) == 1, f"旧关系没有被迁移成恰好一段 legacy episode：{episodes}"
    episode = episodes[0]
    assert episode["origin"] == "legacy"
    assert episode["relationship_id"] == legacy["id"], "episode 换了关系身份"
    assert episode["start_position_id"] is None and episode["end_position_id"] is None, (
        "迁移给旧关系编了故事位置"
    )
    # 裸 ISO 原样留在关系行上，作为 legacy 值；不映射、不删
    assert reopened.get_relationship(legacy["id"])["valid_from"] == "0003-01-01"
    # 重跑迁移不能长出第二段
    again = StoryStateStore(store.vault_root, project_id="alpha")
    again._initialize()
    assert len(again.list_relationship_episodes(legacy["id"])) == 1


def test_an_alliance_that_breaks_and_renews_answers_per_story_position(store):
    """§7 那一行：第 3/20/50 章结盟→决裂→再结盟，问哪个位置就答哪个阶段。"""
    left, right = _pair(store)
    relationship = store.create_relationship(
        source_entity_id=left, target_entity_id=right, relation_type="allied_with", status="active"
    )
    first = store.create_position(label="第3章", ordinal=30)
    rift = store.create_position(label="第20章", ordinal=200)
    renewed = store.create_position(label="第50章", ordinal=500)

    store.add_relationship_episode(
        relationship["id"], status="active", start_position_id=first["id"], end_position_id=rift["id"]
    )
    store.add_relationship_episode(relationship["id"], status="ended", start_position_id=rift["id"], end_position_id=renewed["id"])
    store.add_relationship_episode(relationship["id"], status="active", start_position_id=renewed["id"])

    assert store.relationship_episode_at(relationship["id"], at_position_id=first["id"])["status"] == "active"
    assert store.relationship_episode_at(relationship["id"], at_position_id=rift["id"])["status"] == "ended"
    assert store.relationship_episode_at(relationship["id"], at_position_id=renewed["id"])["status"] == "active"
    assert len(store.list_relationship_episodes(relationship["id"])) == 4  # 一段 legacy + 三段本次写的

    # 未知时点要明说，不能回一个"大概是最早那段"
    unknown = store.relationship_episode_at(relationship["id"], at_position_id=store.create_position(label="没排序")["id"])
    assert unknown["status"] == "unknown" and unknown["episode"] is None, unknown


def test_editing_the_current_projection_keeps_every_earlier_phase(store):
    """旧客户端改"当前值"不得把全部历史阶段一起覆盖掉（§6 K03 的硬判据）。"""
    relationship_id, _, position_id = _alliance(store)
    store.add_relationship_episode(relationship_id, status="active", start_position_id=position_id)
    before = store.list_relationship_episodes(relationship_id)

    store.update_relationship(
        relationship_id,
        status="ended",
        expected_revision_id=store.get_relationship(relationship_id)["revision_id"],
    )

    after = store.list_relationship_episodes(relationship_id)
    assert [item["id"] for item in after] == [item["id"] for item in before], "改当前值动了历史阶段集合"
    assert [item["status"] for item in after] == [item["status"] for item in before], "改当前值改写了历史阶段的状态"
    assert store.get_relationship(relationship_id)["status"] == "ended", "current 投影本身没跟着走"


def test_contradictory_overlapping_phases_are_refused_or_marked_disputed(store):
    """同一关系上重叠且互相矛盾的区间：要么拒，要么**显式**列成争议，不能悄悄并存。"""
    left, right = _pair(store)
    relationship = store.create_relationship(
        source_entity_id=left, target_entity_id=right, relation_type="allied_with", status="active"
    )
    early = store.create_position(label="早", ordinal=10)
    late = store.create_position(label="晚", ordinal=90)
    store.add_relationship_episode(
        relationship["id"], status="active", start_position_id=early["id"], end_position_id=late["id"]
    )

    with pytest.raises(StoryStateError, match="overlap"):
        store.add_relationship_episode(
            relationship["id"], status="ended", start_position_id=early["id"], end_position_id=late["id"]
        )

    # 显式承认它是争议才允许并存，并且带来源，供 K04 的范围判定与界面核查用
    disputed = store.add_relationship_episode(
        relationship["id"],
        status="disputed",
        start_position_id=early["id"],
        end_position_id=late["id"],
        allow_overlap=True,
        notes="两处原文互相矛盾，作者尚未裁定",
    )
    assert disputed["status"] == "disputed"
    assert "overlap" in (disputed.get("notes") or "").lower() or disputed.get("metadata", {}).get("overlap_accepted")

    # 争议一旦被显式裁定，读取"那个位置"要能告诉作者这里有争议，而不是随便挑一阶段
    at = store.relationship_episode_at(relationship["id"], at_position_id=early["id"])
    assert at["status"] == "disputed" and len(at["candidates"]) >= 2, at


def test_position_order_is_explicit_and_rejects_a_precedence_cycle(store):
    """故事顺序是显式约束：先于关系成环要拒（§4.2 明说"先后约束拒绝环"）。"""
    a = store.create_position(label="甲", ordinal=1)
    b = store.create_position(label="乙", ordinal=2)
    store.add_position_precedence(before_position_id=a["id"], after_position_id=b["id"])

    with pytest.raises(StoryStateError, match="cycle"):
        store.add_position_precedence(before_position_id=b["id"], after_position_id=a["id"])

    order = store.position_order(a["id"])
    assert order["before"] == [] and [item["id"] for item in order["after"]] == [b["id"]]
    # 因果边与先后边是分开的两件事：加先后不产生因果
    assert order["causes"] == []


def test_causal_edges_are_kept_separate_from_sequence(store):
    """先后边与因果边分开存：A 早于 B 不等于 A 导致 B。"""
    a = store.create_position(label="灯灭", ordinal=1)
    b = store.create_position(label="开舱", ordinal=2)
    store.add_position_precedence(before_position_id=a["id"], after_position_id=b["id"])
    cause = store.add_position_cause(source_position_id=a["id"], target_position_id=b["id"], note="灯灭迫使开舱")

    assert cause["id"]
    order = store.position_order(a["id"])
    assert [item["id"] for item in order["causes"]] == [b["id"]]
    assert order["before"] == []

    # 因果自成环也要拒，且不能被先后边掩护过去
    with pytest.raises(StoryStateError, match="cycle"):
        store.add_position_cause(source_position_id=b["id"], target_position_id=a["id"])


def test_a_planned_phase_never_answers_as_something_that_already_happened(store):
    """计划与正典分开：标成计划的阶段不能当"已发生"回给续写。"""
    left, right = _pair(store)
    relationship = store.create_relationship(
        source_entity_id=left, target_entity_id=right, relation_type="allied_with", status="active"
    )
    later = store.create_position(label="第61章（还没写）", ordinal=610)
    planned = store.add_relationship_episode(
        relationship["id"], status="active", start_position_id=later["id"], occurrence="planned"
    )
    assert planned["occurrence"] == "planned"

    as_of = store.relationship_episode_at(relationship["id"], at_position_id=later["id"])
    assert as_of["occurrence"] == "planned", as_of
    # 只要"已发生"的那一答：计划中的阶段不能顶上来
    occurred = store.relationship_episode_at(relationship["id"], at_position_id=later["id"], only_occurred=True)
    assert occurred["status"] == "unknown" and occurred["episode"] is None, occurred


def test_navigation_projection_and_relationship_phases_survive_a_commit_restore(store):
    """阶段与目录一样要进 Story 提交历史：恢复不能把多阶段压回一条当前值。"""
    left, right = _pair(store)
    relationship = store.create_relationship(
        source_entity_id=left, target_entity_id=right, relation_type="allied_with", status="active"
    )
    early = store.create_position(label="结盟", ordinal=10)
    rift = store.create_position(label="决裂", ordinal=20)
    episode = store.add_relationship_episode(
        relationship["id"], status="active", start_position_id=early["id"], end_position_id=rift["id"]
    )
    catalog = store.create_catalog(name="势力关系")["id"]
    member = store.add_catalog_member(catalog, record_type="relationship", record_id=relationship["id"])

    commit = store.create_commit(message="记下这段同盟阶段")
    store.remove_relationship_episode(episode["id"])
    store.remove_catalog_member(member["id"])
    assert store.list_relationship_episodes(relationship["id"]) != []  # legacy 那段还在，但本次这段没了
    assert all(item["id"] != episode["id"] for item in store.list_relationship_episodes(relationship["id"]))

    store.restore_commit(commit["id"])
    assert [item["id"] for item in store.list_relationship_episodes(relationship["id"]) if item["id"] == episode["id"]]
    assert [item["id"] for item in store.list_catalog_members(catalog)] == [member["id"]]


def test_an_old_vault_gains_the_phase_tables_and_one_baseline_each(tmp_path):
    """旧库（这三张表从来没存在过）升级：表长出、每条旧关系各得一段基线、旧行一字不动。

    与上面那条分开写，是因为上面那条的库从一开始就带着表，只证明"重跑不长第二份"；
    这一条走的是 `CREATE TABLE IF NOT EXISTS` + 增量迁移那条真路径。
    """
    store = StoryStateStore(tmp_path, project_id="alpha")
    left, right = _pair(store)
    first = store.create_relationship(
        source_entity_id=left, target_entity_id=right, relation_type="allied_with", status="active"
    )
    second = store.create_relationship(
        source_entity_id=left,
        target_entity_id=right,
        relation_type="rival",
        status="active",
        valid_from="0003-01-01",
    )
    before = store.get_relationship(second["id"])

    import sqlite3

    with sqlite3.connect(store.db_path) as connection:
        for table in ("relationship_episodes", "story_position_edges", "story_positions"):
            connection.execute(f"DROP TABLE {table}")
    store._initialize()

    reopened = StoryStateStore(tmp_path, project_id="alpha")
    assert len(reopened.list_relationship_episodes(first["id"])) == 1
    assert len(reopened.list_relationship_episodes(second["id"])) == 1
    assert reopened.get_relationship(second["id"]) == before, "升级动了旧关系行"
    for episodes in (
        reopened.list_relationship_episodes(first["id"]),
        reopened.list_relationship_episodes(second["id"]),
    ):
        assert episodes[0]["origin"] == "legacy" and episodes[0]["start_position_id"] is None


def test_the_archive_both_counts_and_carries_the_new_phase_rows(tmp_path):
    """K02 的"新表不漏备份"要量到 K03 这三张表上：清单点到名字，归档里也真有那些行。

    分两步判，是因为**恢复时的目录改名在 Windows 上被 ACL 挡住**（`os.replace` WinError 5），
    那条链本地判不了。这里判的是"备份带没带"，不是"发布回不回得去"，两件事不能互相冒充：
    光看 `counted_table_names()` 里有名字，判不出行是否真进了归档副本。
    """
    from backend.story_backup import create_story_backup

    store = StoryStateStore(tmp_path, project_id="alpha")
    left, right = _pair(store)
    relationship = store.create_relationship(
        source_entity_id=left, target_entity_id=right, relation_type="allied_with", status="active"
    )
    early = store.create_position(label="结盟", ordinal=10)
    rift = store.create_position(label="决裂", ordinal=20)
    store.add_position_precedence(before_position_id=early["id"], after_position_id=rift["id"])
    store.add_position_cause(source_position_id=early["id"], target_position_id=rift["id"], note="结盟导致决裂")
    episode = store.add_relationship_episode(
        relationship["id"], status="active", start_position_id=early["id"], end_position_id=rift["id"]
    )

    artifact = create_story_backup(store, tmp_path, tmp_path / "phases.zip")
    with zipfile.ZipFile(artifact) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        database_bytes = archive.read("story.sqlite3")

    counted = set(manifest["counted_tables"])
    assert {
        "story_positions",
        "story_position_edges",
        "relationship_episodes",
    } <= counted, f"新的三张表没进清单：{sorted(counted)}"
    counts = manifest["counts"]
    assert counts["story_positions"] == 2 and counts["story_position_edges"] == 2
    assert counts["relationship_episodes"] == 2, f"legacy 基线 + 本次这一段：{counts}"

    # 归档里的成员名是 `story.sqlite3`，仓库布局是 `<vault>/.storyide/story.sqlite3`。
    # 按成员名原位解开会让 store 自己新建一个空库，那就什么都判不到了。
    archived_vault = tmp_path / "archived"
    archived_vault.mkdir()
    (archived_vault / ".storyide").mkdir()
    (archived_vault / ".storyide" / "story.sqlite3").write_bytes(database_bytes)
    archived = StoryStateStore(archived_vault, project_id="alpha")

    assert sorted(item["id"] for item in archived.list_positions()) == sorted([early["id"], rift["id"]]), (
        "归档里的故事位置与写入时不是同一批"
    )
    archived_episodes = [item["id"] for item in archived.list_relationship_episodes(relationship["id"])]
    assert episode["id"] in archived_episodes, "归档里丢了关系阶段"
    assert archived.position_order(early["id"])["after"], "归档里丢了先后边，顺序问不出来了"
    assert archived.position_order(early["id"])["causes"], "归档里丢了因果边"


def _relationship_material(store, notes_root, chapter_id: str, position_id: str):
    """把"送给模型的材料"摊开成 `manifest` 行，别拿整包文本做包含判断。"""
    bundle = build_context(
        notes_root, store, scene="continuity_review", chapter_id=chapter_id,
        scope="author", story_position_id=position_id, max_chars=12_000,
    )
    rows = {str(row["source_id"]): row for row in bundle["manifest"]}
    selected = {key for key, row in rows.items() if row.get("selected")}
    return rows, selected


def test_the_phase_at_the_readers_position_decides_which_relationships_go_to_the_model(store, tmp_path):
    """K03 片 4：阶段要作用到**送给模型的材料**上，不能只活在存储层的一个查询里。

    起手实测（2026-09-27 探针 `E:\\tmp\\k03_episode_probe.py`）两个方向都是反的：
    打包层看的是**关系行上的当前 status**（`{"active","confirmed","proposed"}` 白名单），
    于是"行已 ended 而该幕仍在同盟"的那条**没进包**，"行还 active 而该幕早已决裂"的那条**照样进包**。
    第三条钉的是**不许编造**：时点问不到阶段（legacy 那种没有时点的基线）时，
    沿用当前投影可以，但要在材料行里**说出来** —— 未知与"已知就是活跃"是两件事。
    """
    left, right = _pair(store)
    notes = tmp_path / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    save_note(str(notes), "章节/0001.md", "# 第1章\n\n潮线帮与盐帮在同一条航线上。\n")
    chapter = store.create_chapter(note_path="章节/0001.md", title="第1章", status="drafting")["id"]
    early = store.create_position(label="第1幕", ordinal=10)["id"]
    rift = store.create_position(label="第9幕", ordinal=90)["id"]

    still_on = store.create_relationship(
        source_entity_id=left, target_entity_id=right, relation_type="allied_with", status="ended"
    )["id"]
    store.add_relationship_episode(still_on, status="active", start_position_id=early, end_position_id=rift)
    store.add_relationship_episode(still_on, status="ended", start_position_id=rift)

    canal = store.create_entity(kind="faction", name="漕帮")["id"]
    salt = store.create_entity(kind="faction", name="盐船会")["id"]
    broken = store.create_relationship(
        source_entity_id=canal, target_entity_id=salt, relation_type="allied_with", status="active"
    )["id"]
    store.add_relationship_episode(broken, status="active", start_position_id=early, end_position_id=rift)
    store.add_relationship_episode(broken, status="ended", start_position_id=rift)

    # 只有"没有时点的基线阶段"：时点问不到 ⇒ 不许替作者挑一答，但要把沿用当前投影说明白
    legacy_pair = (store.create_entity(kind="faction", name="灯塔会")["id"],
                   store.create_entity(kind="faction", name="更夫行")["id"])
    untimed = store.create_relationship(
        source_entity_id=legacy_pair[0], target_entity_id=legacy_pair[1],
        relation_type="allied_with", status="active"
    )["id"]
    store.add_relationship_episode(untimed, status="active")

    at_early_rows, at_early_selected = _relationship_material(store, notes, chapter, early)
    at_rift_rows, at_rift_selected = _relationship_material(store, notes, chapter, rift)
    key = lambda relation_id: f"relationship:{relation_id}"  # noqa: E731

    assert key(still_on) in at_early_selected, (
        f"该幕仍在同盟的关系没进材料（行上 status 是 {store.get_relationship(still_on)['status']}）："
        f"{sorted(at_early_selected)}"
    )
    assert key(broken) not in at_rift_selected, (
        f"该幕早已决裂的关系仍被当成活跃材料送给模型：{at_rift_rows.get(key(broken))}"
    )
    assert key(untimed) in at_early_selected, "问不到阶段时应当沿用当前投影，而不是把关系整条抹掉"
    reason = str(at_early_rows[key(untimed)]["reason"])
    assert "阶段" in reason and ("未知" in reason or "沿用" in reason), (
        f"沿用当前投影这件事没在材料行里说出来，读者会以为那就是该幕的阶段：{reason!r}"
    )


def test_a_planned_phase_is_not_packaged_as_something_that_already_happened(store, tmp_path):
    """片 5：材料里"那一幕是什么状态"这一答**不许把计划当既成事实**（K03 §先测第四条）。

    这一段是接在片 4 之后的自我证伪：片 4 我用 `relationship_episode_at` 的默认那一答
    （`only_occurred=False`），实测它会把"作者计划里从第 9 幕才同盟"直接答成 `active`，
    于是打包层照单收下，还在 `reason` 里写成"按所读那一幕的阶段：active" ——
    同一时点问 `only_occurred=True` 得到的是 unknown（"no episode covers this position"）。
    阶段词表里也没有 proposed/confirmed（`RELATION_STATUSES` 只有
    active/ended/rumored/secret/disputed/unknown），所以"还在计划里"这件事**只由 `occurrence` 表达**，
    不看它就是错的。
    """
    left, right = _pair(store)
    notes = tmp_path / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    save_note(str(notes), "章节/0001.md", "# 第1章\n\n两家对峙，第9幕之后才可能结盟。\n")
    chapter = store.create_chapter(note_path="章节/0001.md", title="第1章", status="drafting")["id"]
    early = store.create_position(label="第1幕", ordinal=10)["id"]
    rift = store.create_position(label="第9幕", ordinal=90)["id"]

    # 行上当前投影是 ended；第 9 幕那段"已同盟"**只是计划**
    planned = store.create_relationship(
        source_entity_id=left, target_entity_id=right, relation_type="allied_with", status="ended"
    )["id"]
    store.add_relationship_episode(planned, status="active", start_position_id=early, end_position_id=rift)
    store.add_relationship_episode(planned, status="active", start_position_id=rift, occurrence="planned")

    # 反向对照：另一对把最后一段写成已发生（occurred），同一时点就该被收下
    happened_pair = (store.create_entity(kind="faction", name="漕帮")["id"],
                     store.create_entity(kind="faction", name="盐船会")["id"])
    happened = store.create_relationship(
        source_entity_id=happened_pair[0], target_entity_id=happened_pair[1],
        relation_type="allied_with", status="ended"
    )["id"]
    store.add_relationship_episode(happened, status="active", start_position_id=early, end_position_id=rift)
    store.add_relationship_episode(happened, status="active", start_position_id=rift)

    rows, selected = _relationship_material(store, notes, chapter, rift)
    key = lambda relation_id: f"relationship:{relation_id}"  # noqa: E731

    assert key(happened) in selected, f"已发生的阶段没进材料：{sorted(selected)}"
    assert key(planned) not in selected, (
        f"只有计划里的阶段被当成第9幕的既成事实送进了材料：{rows.get(key(planned))}"
    )

    # 另一格：行自己是 active（照样该进包），而那一幕挂着的是一段**计划**（作者打算让它破裂）。
    # 计划不许改写字段的现值，更不许被写成"那一幕的阶段"。
    also = store.create_relationship(
        source_entity_id=left, target_entity_id=store.create_entity(kind="faction", name="灯塔会")["id"],
        relation_type="allied_with", status="active"
    )["id"]
    store.add_relationship_episode(also, status="active", start_position_id=early, end_position_id=rift)
    store.add_relationship_episode(also, status="ended", start_position_id=rift, occurrence="planned")
    rows2, selected2 = _relationship_material(store, notes, chapter, rift)
    assert key(also) in selected2, (
        f"计划里的「到第9幕破裂」把仍是 active 的关系挤出了材料：{sorted(selected2)}"
    )
    reason = str(rows2[key(also)]["reason"])
    assert "计划" in reason and "阶段：active" not in reason, (
        f"计划里的阶段被写成'所读那一幕的阶段'：{reason!r}"
    )

    # 第四格（把"看哪一段"这件事也钉住）：同一时点上并排挂着"已发生"和"计划"两段、状态同为 active，
    # 材料侧的说法要按**有没有已发生那一段**来写，而不是按查到的第一条 —— 那是一条行序依赖的措辞。
    third = store.create_relationship(
        source_entity_id=store.create_entity(kind="faction", name="更夫行")["id"],
        target_entity_id=right, relation_type="allied_with", status="ended"
    )["id"]
    store.add_relationship_episode(third, status="active", start_position_id=rift,
                                   occurrence="planned")
    store.add_relationship_episode(third, status="active", start_position_id=rift,
                                   occurrence="occurred")
    rows3, selected3 = _relationship_material(store, notes, chapter, rift)
    assert key(third) in selected3, (
        f"同一时点上已发生过的那一段被'只有计划'的说法盖掉了：{rows3.get(key(third))}"
    )
    assert "已发生" in str(rows3[key(third)]["reason"]), rows3[key(third)]["reason"]



def test_events_and_thread_nodes_are_context_candidates_with_shared_scope_filter(store, tmp_path):
    """K03 decision: discover both record types, then run each through the single scope gate."""
    viewer = store.create_entity(kind="character", name="阿文")["id"]
    notes = tmp_path / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    save_note(str(notes), "章节/0001.md", "# 第1章\n\n阿文在码头上等船。\n")
    chapter = store.create_chapter(
        note_path="章节/0001.md", title="第1章 等船", status="drafting", pov_entity_id=viewer
    )
    current = store.create_position(label="第1幕", ordinal=10)
    later = store.create_position(label="第9幕", ordinal=90)

    visible_event = store.create_event(
        title="公开事件：船钟响起", summary="船队回港", position_id=current["id"]
    )
    hidden_event = store.create_event(
        title="秘密事件：密约已签", summary="不能提前送进 POV", position_id=current["id"]
    )
    planned_event = store.create_event(
        title="计划事件：灯塔熄灭", position_id=later["id"], occurrence="planned"
    )
    visible_thread = store.create_thread(title="灯塔的钥匙")
    visible_node = store.add_thread_node(
        visible_thread["id"], stage="plant", event_id=hidden_event["id"],
        position_id=current["id"], note="伏笔节点可见，但不能把所连秘密事件的标题嵌进来",
    )
    planned_node = store.add_thread_node(
        visible_thread["id"], stage="payoff", event_id=planned_event["id"],
        position_id=later["id"], note="未来兑现仍只是计划",
    )
    hidden_thread = store.create_thread(title="未被阿文察觉的线索")
    parent_hidden_node = store.add_thread_node(
        hidden_thread["id"], stage="progress", position_id=current["id"], note="这个节点已向阿文披露",
    )
    hidden_node = store.add_thread_node(
        hidden_thread["id"], stage="progress", position_id=current["id"], note="秘密节点正文不得入 POV 包",
    )

    for record_type, record_id in (
        ("event", visible_event["id"]),
        ("thread_node", visible_node["id"]),
        ("event", planned_event["id"]),
        ("thread_node", planned_node["id"]),
        ("thread_node", parent_hidden_node["id"]),
    ):
        store.record_cognition(
            viewer,
            record_type=record_type,
            record_id=record_id,
            stance="knows",
            # The event/node assertions below verify that confirmed cognition
            # can carry the canonical source when the author supplied no
            # separate belief wording.
            content="" if record_id in {visible_event["id"], visible_node["id"]} else "阿文知道",
        )
        position = later["id"] if record_id in {planned_event["id"], planned_node["id"]} else current["id"]
        store.record_disclosure(record_type=record_type, record_id=record_id, position_id=position)
    store.record_cognition(
        viewer, record_type="event", record_id=hidden_event["id"], stance="knows", content="阿文知道"
    )
    store.record_disclosure(
        record_type="event", record_id=hidden_event["id"], position_id=later["id"]
    )
    store.record_cognition(
        viewer, record_type="thread_node", record_id=hidden_node["id"],
        stance="unaware", content="阿文明确不知道",
    )
    store.record_disclosure(
        record_type="thread_node", record_id=hidden_node["id"], position_id=current["id"]
    )
    store.record_cognition(
        viewer, record_type="thread", record_id=hidden_thread["id"], stance="unaware", content="阿文不知道这条线",
    )
    store.record_disclosure(
        record_type="thread", record_id=hidden_thread["id"], position_id=later["id"]
    )

    author_bundle = build_context(
        str(notes), store, scene="continuity_review", chapter_id=chapter["id"],
        scope="author", story_position_id=current["id"], max_chars=12_000,
    )
    author_ids = {str(row["source_id"]) for row in author_bundle["manifest"] if row.get("selected")}
    assert f"event:{visible_event['id']}" in author_ids
    assert f"event:{hidden_event['id']}" in author_ids
    assert f"event:{planned_event['id']}" in author_ids
    assert f"thread_node:{visible_node['id']}" in author_ids
    assert f"thread_node:{planned_node['id']}" in author_ids
    assert f"thread_node:{parent_hidden_node['id']}" in author_ids
    assert f"thread_node:{hidden_node['id']}" in author_ids
    assert f"发生状态：计划中，尚未发生" in author_bundle["model_input"]
    planned_row = next(
        row for row in author_bundle["manifest"] if row["source_id"] == f"event:{planned_event['id']}"
    )
    assert planned_row["status"] == "planned"
    assert planned_row["required"] is False, "计划只能作为标明未发生的可选证据，不能成为本章必须执行的任务"

    pov_bundle = build_context(
        str(notes), store, scene="continuity_review", chapter_id=chapter["id"],
        scope="pov", story_position_id=current["id"],
        source_ids=[f"event:{hidden_event['id']}", f"thread_node:{hidden_node['id']}"],
        max_chars=12_000,
    )
    selected = {str(row["source_id"]) for row in pov_bundle["manifest"] if row.get("selected")}
    omitted = {str(row["source_id"]): row for row in pov_bundle["manifest"] if not row.get("selected")}
    assert f"event:{visible_event['id']}" in selected, "已披露且 POV 知道的事件没进候选"
    assert f"thread_node:{visible_node['id']}" in selected, "已披露且 POV 知道的线索节点没进候选"
    assert f"thread_node:{parent_hidden_node['id']}" in selected, "节点判定通过后不应被父线程状态整行连坐"
    assert f"thread:{hidden_thread['id']}" in omitted, "父线程本身仍须按它自己的范围过滤"
    assert f"event:{planned_event['id']}" not in selected, "未来计划在早期 POV 位置被当成可见事实"
    assert f"thread_node:{planned_node['id']}" not in selected, "未来兑现计划在早期 POV 位置被当成已知"
    assert f"event:{hidden_event['id']}" in omitted and omitted[f"event:{hidden_event['id']}"]["omitted_code"] == "scope"
    assert f"thread_node:{hidden_node['id']}" in omitted and omitted[f"thread_node:{hidden_node['id']}"]["omitted_code"] == "scope"
    assert omitted[f"event:{hidden_event['id']}"]["priority"] == -1, "范围闸之前没有识别作者固定的事件来源"
    assert omitted[f"thread_node:{hidden_node['id']}"]["priority"] == -1, "范围闸之前没有识别作者固定的线索节点"
    assert "船钟响起" in pov_bundle["model_input"] and visible_node["note"] in pov_bundle["model_input"]
    for secret in (
        hidden_event["title"], hidden_event["summary"], hidden_node["note"], hidden_thread["title"],
    ):
        assert secret not in pov_bundle["model_input"], f"范围挡下的正文泄漏进模型输入：{secret}"
    assert "密约已签" not in pov_bundle["model_input"], "节点候选把被挡事件的标题嵌套泄漏"


def test_story_timeline_rules_are_pure_and_kept_behind_store_facade(store):
    from backend.story_timeline_rules import (
        StoryTimelineRuleError,
        interval_for_episode,
        intervals_conflict,
        resolve_thread_node_stage,
    )

    ordinals = {"early": 10.0, "boundary": 20.0, "late": 30.0}
    early = interval_for_episode("early", "boundary", ordinals)
    next_phase = interval_for_episode("boundary", "late", ordinals)

    assert early == (10.0, 20.0)
    assert next_phase == (20.0, 30.0)
    assert intervals_conflict(early, next_phase) is False, "阶段边界使用左闭右开区间"
    assert intervals_conflict(early, (15.0, None)) is True
    assert interval_for_episode("missing", "late", ordinals) is None
    assert store._interval("early", "boundary", ordinals) == early
    assert store._intervals_conflict(early, (15.0, None)) is True

    assert resolve_thread_node_stage("兑现") == "payoff"
    assert store._resolve_thread_node_stage("兑现") == "payoff"
    with pytest.raises(StoryTimelineRuleError, match="unsupported storyline node stage"):
        resolve_thread_node_stage("不明阶段")
    with pytest.raises(StoryStateError, match="unsupported storyline node stage"):
        store._resolve_thread_node_stage("不明阶段")
