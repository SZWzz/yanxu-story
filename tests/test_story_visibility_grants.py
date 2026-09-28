"""DEC-007 第 1 片（K04 的第三道门）：项目内 **POV 名单** 这个形状，与 `visibility` 作为独立门。

作者裁定（`docs/DEVELOPMENT.md#DEC-007`，OPEN-024 选 B）说的是三件事，本文件的判据一件件对得上：

* **新增一张项目内的名单表**：`pov-limited` 要求人物在**显式名单**里，端点身份不自动授予知情；
* **`visibility` 是独立门，与认知、披露两轴取交集**：`public` 只是"可以继续按两轴判"，
  `private` 永不进模型（**含作者档的模型输入**），作者本地界面照读；
* **旧库里 `pov-limited` 而名单为空 ⇒ 拒绝并提示作者补标**，不推定端点、不迁移成 `public`；未知值同样拒绝。

新增持久化形状要接满登记（DEC-007 明写：迁移、备份、恢复、删除、快照、差分、项目隔离），
本文件末尾那几条判据就是逐格对着这张清单写的 —— 少接一处，对应那条会红。
"""

from __future__ import annotations

import pytest

from backend.story_state import StoryStateError, StoryStateStore


@pytest.fixture
def store(tmp_path):
    return StoryStateStore(tmp_path, project_id="alpha")


def _cast(store: StoryStateStore):
    wen = store.create_entity(kind="character", name="示例人物")["id"]
    lu = store.create_entity(kind="character", name="陆大有")["id"]
    return wen, lu


def _relation(store: StoryStateStore, *, visibility: str = "public", relation_type: str = "盟友"):
    wen, lu = _cast_pair(store)
    return store.create_relationship(
        source_entity_id=wen, target_entity_id=lu, relation_type=relation_type, visibility=visibility
    )["id"]


def _cast_pair(store: StoryStateStore):
    ids = {}
    for name in ("示例人物", "陆大有"):
        found = [item for item in store.list_entities() if item["name"] == name]
        ids[name] = found[0]["id"] if found else store.create_entity(kind="character", name=name)["id"]
    return ids["示例人物"], ids["陆大有"]


def test_a_visibility_grant_is_a_project_scoped_row_of_its_own(store):
    """名单是**一张表**，不是关系行里的一个字符串格：能逐条加、逐条撤、按记录问回来。"""
    wen, lu = _cast(store)
    relation = _relation(store)
    other = StoryStateStore(store.vault_root, project_id="beta")
    other_wen = other.create_entity(kind="character", name="别本书的示例人物")["id"]

    grant = store.add_visibility_grant(record_type="relationship", record_id=relation, entity_id=wen)
    assert grant["id"]
    listed = store.list_visibility_grants(record_type="relationship", record_id=relation)
    assert [item["entity_id"] for item in listed] == [wen]
    assert listed[0]["record_type"] == "relationship" and listed[0]["record_id"] == relation

    # 同一条记录对同一个人物只该有一条：重复点名不许变成两条
    again = store.add_visibility_grant(record_type="relationship", record_id=relation, entity_id=wen)
    assert [item["entity_id"] for item in store.list_visibility_grants()] == [wen]
    assert again["id"] == grant["id"]

    assert store.remove_visibility_grant(grant["id"])["id"] == grant["id"]
    assert store.list_visibility_grants() == []
    assert store.remove_visibility_grant("grant_missing") is None

    # 项目隔离：别的人物的 id 与别的书记录都不能挂进来
    with pytest.raises(StoryStateError, match="not in this project"):
        store.add_visibility_grant(record_type="relationship", record_id=relation, entity_id=other_wen)
    # 载体那一类（章节）不进名单：给"谁能看见某章存在"点名没有对应判定
    chapter = store.create_chapter(title="第1章", note_path="章节/0001.md")
    with pytest.raises(StoryStateError, match="not a judgement"):
        store.add_visibility_grant(record_type="chapter", record_id=chapter["id"], entity_id=wen)


def test_grants_survive_a_commit_restore_and_are_counted_in_a_backup(store):
    """登记 1/2：快照键 + 恢复 + 备份对账计数。名单被恢复抹掉，等于把作者点过的许可静默收回。"""
    from backend.story_backup import counted_table_names

    wen, lu = _cast(store)
    relation = _relation(store)
    assert "story_visibility_grants" in set(counted_table_names()), "新表没进备份清单"

    grant = store.add_visibility_grant(record_type="relationship", record_id=relation, entity_id=wen)
    commit = store.create_commit(message="把示例人物丙列进名单")
    store.remove_visibility_grant(grant["id"])
    assert store.list_visibility_grants() == []

    store.restore_commit(commit["id"])
    assert [item["id"] for item in store.list_visibility_grants()] == [grant["id"]]
    assert store.list_visibility_grants(record_id=relation)[0]["entity_id"] == wen


def test_the_history_diff_shows_a_grant_being_added_and_revoked(store):
    """登记 3：故事提交的差分看得见"作者点了谁的名单"，否则历史视图会漏一整类许可变更。"""
    wen, lu = _cast(store)
    relation = _relation(store)
    base = store.create_commit(message="还没点名")
    grant = store.add_visibility_grant(record_type="relationship", record_id=relation, entity_id=wen)
    named = store.create_commit(message="点名示例人物")
    store.remove_visibility_grant(grant["id"])
    revoked = store.create_commit(message="撤回来")

    added = store.diff_commit(base["id"], target_commit_id=named["id"])
    assert [item["id"] for item in added["visibility_grants"]["added"]] == [grant["id"]]
    removed = store.diff_commit(named["id"], target_commit_id=revoked["id"])
    assert [item["id"] for item in removed["visibility_grants"]["removed"]] == [grant["id"]]


def test_deleting_a_person_takes_the_grants_made_to_them(store):
    """登记 4：人物那一侧跟着 `entities` 走 CASCADE（与认知行同一形状）。

    记录那一侧**不**级联，这是照着现形状写的而不是省事：`delete_relationship` 今天也不清
    认知/披露子表（实测），许可与它们一样是 (record_type, record_id) 的间接引用；
    孤儿许可不会再给谁放行，因为 id 是一次性 uuid，永不重用。
    """
    wen, _lu = _cast(store)
    relation = _relation(store, visibility="pov-limited")
    # 用**非端点**人物来量名单的级联：端点那一支会先把关系自己 CASCADE 掉（实测），
    # 那时"许可没了"是因为记录没了，量不到我想问的那一格。
    watcher = store.create_entity(kind="character", name="听差")["id"]
    store.add_visibility_grant(record_type="relationship", record_id=relation, entity_id=wen)
    doomed = store.add_visibility_grant(record_type="relationship", record_id=relation, entity_id=watcher)

    store.delete_entity(watcher, expected_revision_id=store.get_entity(watcher)["revision_id"])
    assert [item["entity_id"] for item in store.list_visibility_grants()] == [wen]
    # 问还活着的那个人：名单上只剩他一个（删掉的那个人已无从问起 —— 问他会直接报"不在这个项目里"）
    assert store.record_scope(
        record_type="relationship", record_id=relation, viewer_entity_id=wen
    )["pov_grant_count"] == 1


def test_deleting_a_project_clears_its_grants_and_counts_them(tmp_path):
    """登记 5/6：项目删除与逐表计数（含删除优先序 —— 名单先于它所依附的记录删）。"""
    default = StoryStateStore(tmp_path, project_id="default")
    default.get_project()
    # `delete_project` 对"只是被用起来、没建过行"的隐式项目是直接拒的（既有守卫，不是本条要量的）
    default.create_project(project_id="alpha", name="甲项目")
    default.create_project(project_id="beta", name="乙项目")
    alpha = StoryStateStore(tmp_path, project_id="alpha")
    wen, _ = _cast(alpha)
    relation = _relation(alpha)
    alpha.add_visibility_grant(record_type="relationship", record_id=relation, entity_id=wen)
    beta = StoryStateStore(tmp_path, project_id="beta")
    beta_wen = beta.create_entity(kind="character", name="别本书的人物")["id"]
    beta_relation = beta.create_relationship(
        source_entity_id=beta_wen, target_entity_id=beta.create_entity(kind="character", name="甲")["id"],
        relation_type="盟友",
    )["id"]
    beta.add_visibility_grant(record_type="relationship", record_id=beta_relation, entity_id=beta_wen)

    deleted = alpha.delete_project()["deleted_rows"]
    assert deleted.get("story_visibility_grants") == 1, deleted
    assert alpha.list_visibility_grants() == []
    assert [item["entity_id"] for item in beta.list_visibility_grants()] == [beta_wen], "串到别的项目去了"


def test_private_keeps_a_relationship_out_of_model_input_even_for_the_author_view(store):
    """DEC-007：`private` 永不进模型，**含作者档那一支**（`viewer_entity_id` 为空也挡）。"""
    relation = _relation(store, visibility="private")
    author_view = store.record_scope(record_type="relationship", record_id=relation)
    assert author_view["allowed"] is False
    assert author_view["visibility"] == "private"
    assert "private" in author_view["reason"]
    # 作者档不许把它算成"缺标注"：这是作者点过的限制，不是没标过的空洞
    assert author_view["coverage_gap"] is False

    cut = store.filter_records_for_scope(
        [("relationship", relation)], viewer_entity_id=None
    )
    assert cut["allowed"] == [] and cut["coverage_gaps"] == 0, cut
    assert cut["excluded"][0]["reason"]


def test_pov_limited_needs_the_name_on_the_list_and_still_asks_the_two_axes(store):
    """`pov-limited`＝名单 ∩ 两轴：端点身份不自动授予知情，进了名单也不等于知道。"""
    wen, lu = _cast(store)
    relation = _relation(store, visibility="pov-limited")

    # 名单为空 ⇒ 拒绝并提示作者补标（旧库迁移不许把这种情况推定成端点可见或 public）
    denied = store.record_scope(record_type="relationship", record_id=relation, viewer_entity_id=wen)
    assert denied["allowed"] is False and denied["pov_grant_count"] == 0
    assert "grant list" in denied["reason"] and "author" in denied["reason"], denied["reason"]
    assert denied["coverage_gap"] is False, "作者点过的限制不许算成缺标注"

    # 同一条关系的端点之一，也不因"是端点"而可给
    store.add_visibility_grant(record_type="relationship", record_id=relation, entity_id=lu)
    still = store.record_scope(record_type="relationship", record_id=relation, viewer_entity_id=wen)
    assert still["allowed"] is False and "grant list" in still["reason"], still["reason"]

    # 点名之后：两轴仍然要紧 —— 没有认知行就还是"这一档判不了他知不知道"
    store.add_visibility_grant(record_type="relationship", record_id=relation, entity_id=wen)
    unlisted_axis = store.record_scope(record_type="relationship", record_id=relation, viewer_entity_id=wen)
    assert unlisted_axis["allowed"] is False and unlisted_axis["pov_grant_count"] == 2, unlisted_axis
    # 门过了 ⇒ 这一档挡的是两轴，不是名单：理由里必须说"没认知标注"而不是"没点名"
    assert "cognition" in unlisted_axis["reason"] and unlisted_axis["coverage_gap"] is True

    store.record_cognition(wen, record_type="relationship", record_id=relation, stance="knows")
    granted = store.record_scope(record_type="relationship", record_id=relation, viewer_entity_id=wen)
    assert granted["allowed"] is True, granted["reason"]
    outsider = store.record_scope(record_type="relationship", record_id=relation, viewer_entity_id=lu)
    assert outsider["allowed"] is False and "cognition" in outsider["reason"]


def test_public_is_only_the_door_being_left_open_and_an_unknown_value_refuses(store):
    """`public`＝"可以继续按两轴判"（不自动可给）；未知值按判不动**拒绝**，不静默当 public。"""
    wen, _ = _cast(store)
    relation = _relation(store, visibility="public")
    missing_axis = store.record_scope(record_type="relationship", record_id=relation, viewer_entity_id=wen)
    assert missing_axis["allowed"] is False and missing_axis["coverage_gap"] is True
    store.record_cognition(wen, record_type="relationship", record_id=relation, stance="knows")
    assert store.record_scope(
        record_type="relationship", record_id=relation, viewer_entity_id=wen
    )["allowed"] is True

    with store._connect() as connection:  # noqa: SLF001 - 夹具就是要在库的形状上做手脚：模拟旧库脏值
        connection.execute("UPDATE relationships SET visibility = 'roommate' WHERE id = ?", (relation,))
    dirty = store.record_scope(record_type="relationship", record_id=relation, viewer_entity_id=wen)
    assert dirty["allowed"] is False
    assert dirty["visibility"] == "roommate"
    assert "not recognised" in dirty["reason"], dirty["reason"]
    assert dirty["coverage_gap"] is False
