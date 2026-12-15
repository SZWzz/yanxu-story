"""K04 片 1 的判据：认知与披露记录，以及**一个**统一范围判定。

判据按 K 计划 §4.2「断言认知与披露」、§4.3「正典、计划、认知的边界」与 §6 K04 那五条：

* 真相与误解并存（人物的信念不证明该事为真，也不改写正典）；
* 作者知道但人物不知道 —— **"未知"不等于"已知不存在"**，缺标注不能默认已知；
* 插叙披露：读者被告知的位置与事情发生的位置**各自独立**；
* 视角切换：同一个问题换个人物，材料集就换；
* 原文改动导致证据过期：过期就是过期，降级并说出来。

范围判定只此一处：读取端与生成端都问同一个函数，不在客户端做第二套过滤（§6 K04 第三条）。
"""

from __future__ import annotations

import pytest

from backend.story_state import StoryStateError, StoryStateStore


@pytest.fixture
def store(tmp_path):
    return StoryStateStore(tmp_path, project_id="alpha")


def _cast(store: StoryStateStore):
    wen = store.create_entity(kind="character", name="示例人物")
    lu = store.create_entity(kind="character", name="陆大有")
    return wen["id"], lu["id"]


def _fact(store: StoryStateStore, subject_id: str, value: str = "灯标被挪过") -> str:
    return store.create_fact(
        subject_entity_id=subject_id, predicate="witnessed", object_value=value, status="active"
    )["id"]


def test_a_misbelief_sits_beside_the_canon_without_rewriting_it(store):
    """§4.3：人物相信某事不证明该事为真；误解与正典并存，两边都不被覆盖。"""
    wen, _ = _cast(store)
    fact = _fact(store, wen)

    cognition = store.record_cognition(
        wen,
        record_type="fact",
        record_id=fact,
        stance="misbelieves",
        content="灯标没人动，是我记错了",
    )
    assert cognition["id"].startswith("cog_")

    as_wen = store.record_scope(record_type="fact", record_id=fact, viewer_entity_id=wen)
    assert as_wen["allowed"] is True
    assert as_wen["epistemic"] == "misbelieved", as_wen
    assert as_wen["believed_content"] == "灯标没人动，是我记错了"

    # 正典行没被信念改写
    assert store.get_fact(fact)["object_value"] == "灯标被挪过"
    assert store.get_fact(fact)["status"] == "active"
    # 作者视图看得见全部，并知道这里有误解
    author = store.record_scope(record_type="fact", record_id=fact)
    assert author["allowed"] is True and author["epistemic"] == "canon"
    assert author["viewer_beliefs"] == ["misbelieved"]


def test_a_person_and_a_chapter_are_not_things_a_character_may_not_know(store):
    """§4.3 说的是"**断言**认知与披露"：能被判"他不知道"的只有一条条断言。

    K06 把视角过滤翻到现役链上之后量出来的形状（`build_context(scope="pov")`，一章两个角色）：
    `record_scope` 把认知轴套在**全部七种**记录上，于是 POV 生成包里
    「本章视角人物自己的卡片」和「正在写的这一章」都被报成
    `no cognition recorded for this viewer` 拿掉 —— 那不是保护视角，那是把包掏空。
    人物与章是"故事讲谁、讲在哪"的载体，不是人物脑内的一条知识。
    """
    wen, lu = _cast(store)
    notes = store.create_chapter(note_path="章节/0001.md", title="第1章", status="drafting", pov_entity_id=wen)
    fact = _fact(store, lu, value="灯标被人挪过")
    relationship = store.create_relationship(
        source_entity_id=wen, target_entity_id=lu, relation_type="rival", status="active"
    )

    person = store.record_scope(record_type="entity", record_id=wen, viewer_entity_id=wen)
    assert person["allowed"] is True, f"视角人物自己的卡片被认知轴挡下：{person['reason']}"
    assert person["coverage_gap"] is False

    chapter = store.record_scope(record_type="chapter", record_id=notes["id"], viewer_entity_id=wen)
    assert chapter["allowed"] is True, f"正在写的这一章被认知轴挡下：{chapter['reason']}"
    assert chapter["coverage_gap"] is False

    # 断言那一侧不许跟着放宽：没标过认知的关系与事实仍然挡下，并且报覆盖缺口
    as_wen_relation = store.record_scope(
        record_type="relationship", record_id=relationship["id"], viewer_entity_id=wen
    )
    assert as_wen_relation["allowed"] is False and as_wen_relation["coverage_gap"] is True
    as_wen_fact = store.record_scope(record_type="fact", record_id=fact, viewer_entity_id=wen)
    assert as_wen_fact["allowed"] is False and as_wen_fact["epistemic"] == "unknown"

    # 载体不是免检：作者显式管过披露进度时，章照样按读者位置设闸
    early = store.create_position(label="第1幕", ordinal=10)
    late = store.create_position(label="第9幕", ordinal=90)
    store.record_disclosure(record_type="chapter", record_id=notes["id"], position_id=late["id"])
    undisclosed = store.record_scope(
        record_type="chapter",
        record_id=notes["id"],
        viewer_entity_id=wen,
        reader_position_id=early["id"],
    )
    assert undisclosed["allowed"] is False, "披露轴被跟着放掉了"
    assert "not disclosed" in undisclosed["reason"], undisclosed


def test_an_unlabelled_fact_is_not_what_the_character_knows(store):
    """缺认知标注时不能把全书事实默认变成人物已知；但"未知"也不是"已知不存在"。"""
    wen, lu = _cast(store)
    fact = _fact(store, wen)
    store.record_cognition(lu, record_type="fact", record_id=fact, stance="unaware")

    unknown = store.record_scope(record_type="fact", record_id=fact, viewer_entity_id=wen)
    assert unknown["allowed"] is False
    assert unknown["epistemic"] == "unknown"
    assert unknown["coverage_gap"] is True, "缺标注要能报'覆盖不足'，而不是当成没有"

    declared = store.record_scope(record_type="fact", record_id=fact, viewer_entity_id=lu)
    assert declared["allowed"] is False
    assert declared["epistemic"] == "unaware"
    assert declared["coverage_gap"] is False, "作者显式写过'他不知道'，就不该再报覆盖不足"

    both = store.filter_records_for_scope(
        [("fact", fact)], viewer_entity_id=wen
    )
    assert both["allowed"] == [] and len(both["excluded"]) == 1
    assert both["coverage_gaps"] == 1


def test_a_flashback_gates_pov_material_by_disclosure_not_by_occurrence(store):
    """插叙：事情发生在第 20 章那一幕，读者在第 3 章就读到了 —— **两条轴各一个参数**。

    拿一个 `at_position` 同时当"写到哪一幕"和"读者读到哪"就是把两条轴焊死，
    那样第一遍正文（读者位置 < 发生位置）会永远判成不可用。
    """
    wen, _ = _cast(store)
    event = store.create_event(title="账簿被翻出")["id"]
    happened = store.create_position(label="第20章", ordinal=200)
    revealed = store.create_position(label="第3章", ordinal=30)
    chapter_one = store.create_position(label="第1章", ordinal=10)
    store.record_cognition(
        wen, record_type="event", record_id=event, stance="knows", from_position_id=happened["id"]
    )
    store.record_disclosure(record_type="event", record_id=event, position_id=revealed["id"])

    before = store.record_scope(
        record_type="event",
        record_id=event,
        viewer_entity_id=wen,
        at_position_id=happened["id"],
        reader_position_id=chapter_one["id"],
    )
    assert before["allowed"] is False and "not disclosed" in before["reason"], before

    after = store.record_scope(
        record_type="event",
        record_id=event,
        viewer_entity_id=wen,
        at_position_id=happened["id"],
        reader_position_id=revealed["id"],
    )
    assert after["allowed"] is True, after
    assert after["occurred_at_position_id"] == happened["id"], "披露位置顶掉了发生位置"
    assert after["disclosed_at_position_id"] == revealed["id"], "两条轴在答案里要分得开"

    # 作者视图不受读者披露进度约束（他要能看全书）
    author = store.record_scope(record_type="event", record_id=event)
    assert author["allowed"] is True and author["disclosed_at_position_id"] == revealed["id"]


def test_switching_the_viewer_switches_the_material_set(store):
    """同一个问题问两个人物：材料集不同，且差异全部来自各自的认知记录。"""
    wen, lu = _cast(store)
    secret = _fact(store, wen, value="盐帮欠的是血债")
    common = _fact(store, lu, value="旧港要涨潮")
    store.record_cognition(wen, record_type="fact", record_id=secret, stance="knows")
    store.record_cognition(wen, record_type="fact", record_id=common, stance="knows")
    store.record_cognition(lu, record_type="fact", record_id=common, stance="knows")

    records = [("fact", secret), ("fact", common)]
    wen_view = store.filter_records_for_scope(records, viewer_entity_id=wen)
    lu_view = store.filter_records_for_scope(records, viewer_entity_id=lu)

    assert [item["record_id"] for item in wen_view["allowed"]] == [secret, common]
    assert [item["record_id"] for item in lu_view["allowed"]] == [common]
    assert {item["record_id"] for item in lu_view["excluded"]} == {secret}
    # 排除项只带类型与理由，不带秘密正文（§4.3）
    assert all("content" not in item and "object_value" not in item for item in lu_view["excluded"])


def test_editing_the_source_text_ages_the_evidence_and_downgrades_the_answer(store):
    """原文一改，绑在旧修订上的证据就过期：过期不能当最新事实用。"""
    wen, _ = _cast(store)
    chapter = store.create_chapter(note_path="章节/第1章.md", title="第1章", status="completed")
    fact = _fact(store, wen)
    store.record_cognition(
        wen,
        record_type="fact",
        record_id=fact,
        stance="knows",
        evidence=[{"source": f"chapter:{chapter['id']}", "revision_id": chapter["current_revision_id"]}],
    )

    fresh = store.record_scope(record_type="fact", record_id=fact, viewer_entity_id=wen)
    assert fresh["evidence_state"] == "fresh" and fresh["allowed"] is True

    store.update_chapter(chapter["id"], content_hash="sha256:deadbeef", content_length=12)

    aged = store.record_scope(record_type="fact", record_id=fact, viewer_entity_id=wen)
    assert aged["evidence_state"] == "stale", aged
    assert aged["allowed"] is False and "stale" in aged["reason"]

    author = store.record_scope(record_type="fact", record_id=fact)
    assert author["allowed"] is True, "作者视图仍然看得见这条正典"
    assert author["evidence_state"] == "stale" and author["degraded"] is True, "但必须标成降级，不是已核实"


def test_cognition_intervals_are_half_open_and_an_unranked_position_degrades(store):
    """认知区间的读法与关系阶段一致：左闭右开；时点排不出来就答 unknown。"""
    wen, _ = _cast(store)
    fact = _fact(store, wen)
    formed = store.create_position(label="第5章", ordinal=50)
    broken = store.create_position(label="第15章", ordinal=150)
    store.record_cognition(
        wen,
        record_type="fact",
        record_id=fact,
        stance="knows",
        from_position_id=formed["id"],
        until_position_id=broken["id"],
    )

    assert store.record_scope(
        record_type="fact", record_id=fact, viewer_entity_id=wen, at_position_id=formed["id"]
    )["allowed"] is True
    assert store.record_scope(
        record_type="fact", record_id=fact, viewer_entity_id=wen, at_position_id=broken["id"]
    )["allowed"] is False, "到点结束之后他还知道，等于把遗忘写丢了"

    undated = store.record_scope(
        record_type="fact",
        record_id=fact,
        viewer_entity_id=wen,
        at_position_id=store.create_position(label="没排序")["id"],
    )
    assert undated["allowed"] is False and undated["epistemic"] == "unknown"


def test_cognition_and_disclosure_targets_must_be_real_records_in_this_project(store):
    """有类型的 record_ref：类型、所指、本项目三样都要对得上，悬空与跨项目都要拒。

    跨项目那一格必须拿**同一个 vault 的另一个 project** 来造：StoryIDE 是一个库多项目，
    另开一个临时库只会得到"这条记录不存在"，量不到项目边界。
    """
    wen, _ = _cast(store)
    other = StoryStateStore(store.vault_root, project_id="beta")
    foreign_fact = _fact(other, other.create_entity(kind="character", name="外人")["id"])

    with pytest.raises(StoryStateError, match="record type"):
        store.record_cognition(wen, record_type=" feelings ", record_id="x", stance="knows")
    with pytest.raises(StoryStateError, match="missing"):
        store.record_cognition(wen, record_type="fact", record_id="fact_not_here", stance="knows")
    with pytest.raises(StoryStateError, match="another project"):
        store.record_cognition(wen, record_type="fact", record_id=foreign_fact, stance="knows")
    with pytest.raises(StoryStateError, match="stance"):
        store.record_cognition(wen, record_type="fact", record_id=_fact(store, wen), stance="sort-of-knows")
    with pytest.raises(StoryStateError, match="knower"):
        store.record_cognition("ent_not_here", record_type="fact", record_id=_fact(store, wen), stance="knows")
    with pytest.raises(StoryStateError, match="missing"):
        store.record_disclosure(record_type="event", record_id="evt_not_here")


def test_cognitions_survive_a_commit_restore_and_are_counted(tmp_path):
    """认知与披露也要进提交历史与备份对账：恢复不能把人物的信念抹成"没人知道"。"""
    from backend.story_backup import counted_table_names

    store = StoryStateStore(tmp_path, project_id="alpha")
    wen, lu = _cast(store)
    fact = _fact(store, wen)
    cognition = store.record_cognition(
        wen, record_type="fact", record_id=fact, stance="misbelieves", content="没人动过"
    )
    disclosure = store.record_disclosure(record_type="fact", record_id=fact)

    assert {"story_cognitions", "story_disclosures"} <= set(counted_table_names())

    commit = store.create_commit(message="记下这次误解")
    store.remove_cognition(cognition["id"])
    store.remove_disclosure(disclosure["id"])
    assert store.list_cognitions() == [] and store.list_disclosures() == []

    store.restore_commit(commit["id"])
    assert [item["id"] for item in store.list_cognitions()] == [cognition["id"]]
    assert [item["id"] for item in store.list_disclosures()] == [disclosure["id"]]
    assert store.record_scope(
        record_type="fact", record_id=fact, viewer_entity_id=wen
    )["epistemic"] == "misbelieved"


def test_a_dangling_embedded_marker_does_not_block_the_whole_context(store):
    """正文里指向已删除记录的标记，不能让整章写不了。

    2026-12-08 在真实 vault 上实测：`build_context(scope="author")` 直接抛
    `scope reference points at a missing record: fact:fact_3859…`，而 agent 的默认
    scope 就是 `author`（`agent_service.py:1753`）—— 也就是说这个 vault 的写作路径
    是断的。

    成因是一条完整的链：记录被写进笔记正文时留下 `<!-- storyide:fact:<id> -->` 标记，
    记录被删除时只清了库里的行与引用，正文里的标记留着；打包层把标记当"嵌着的记录"
    送去统一范围判定，判定对不存在的记录抛错，整个 context 构建失败。

    正确行为：悬空标记按"判不动"处理（排除并记 coverage gap），不是让整趟失败。
    写入时拒绝悬空引用（`test_cognition_and_disclosure_targets_must_be_real_records_in_this_project`）
    仍然成立；这一条管的是**读路径遇到历史数据**。
    """

    wen, _ = _cast(store)
    fact = _fact(store, wen)
    chapter = store.create_chapter(note_path="章节/第1章.md", title="第1章", status="drafting")
    store.update_chapter(
        chapter["id"],
        content_hash="sha256:deadbeef",
        content_length=64,
        content=f"正文一段。\n<!-- storyide:fact:{fact} -->\n账簿藏在灯塔底座。\n",
    )

    # 记录被删掉，正文里的标记留下 —— 这正是真实 vault 的形状。
    store.delete_fact(fact, expected_revision_id=store.get_fact(fact)["revision_id"])

    verdicts = store.filter_records_for_scope([("fact", fact)])
    assert verdicts["allowed"] == [], "已删除的记录不能被判成可用"
    assert len(verdicts["excluded"]) == 1
    assert verdicts["excluded"][0]["record_id"] == fact
    assert verdicts["coverage_gaps"] == 1, "判不动的记录要记成覆盖缺口，不是静默放行"
