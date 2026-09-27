"""K02 第一片的真 CAS 判据（作者 2026-09-25 第 2 条处理意见里**已明确**的那部分）。

已明确的是两件事：

1. **条件更新要在 SQL 里带版本守卫**：读后预检挡不住"预检之后、写入之前"这一段窗口；
2. **守卫没命中要检查影响行数并报错**，不能当成写成功返回。

**没在这里断言的**（属盘点文档 §8 那条待裁空白，动了就是对外契约变更）：
"调用方不带预期版本时是否也拦"、"是否禁止调用方自填 `revision_id`"。
这两条等作者点头再写测试，不在这里替他决定。

窗口用 patch 预检那一读演出来（把读到的快照退回旧版本），而不是靠线程碰运气：
断言的是"旧快照的写不得盖掉新值"这条不变量。
"""

from __future__ import annotations

import pytest

from backend.story_state import StoryStateError, StoryStateStore


def _seed_thread(store: StoryStateStore) -> str:
    return store.create_thread(title="伏笔：灯楼的第二次熄灭")["id"]


def _seed_relationship(store: StoryStateStore) -> str:
    luna = store.create_entity(kind="character", name="Luna")
    mira = store.create_entity(kind="character", name="Mira")
    return store.create_relationship(
        source_entity_id=luna["id"],
        target_entity_id=mira["id"],
        relation_type="rival",
    )["id"]


def test_thread_write_with_a_stale_expectation_is_blocked_in_sql(tmp_path, monkeypatch):
    """带预期版本 + 预检读到旧快照：SQL 守卫必须拦住，且不把覆盖当成成功。"""
    store = StoryStateStore(tmp_path, project_id="alpha")
    thread_id = _seed_thread(store)

    advanced = store.update_thread(thread_id, summary="第一个提交", expected_revision_id=None)
    first_writer_revision = advanced["revision_id"]

    stale = dict(store.get_thread(thread_id) or {})
    stale["revision_id"] = "before-the-first-commit"
    monkeypatch.setattr(store, "get_thread", lambda *_a, **_k: dict(stale))

    with pytest.raises(StoryStateError, match="revision conflict"):
        store.update_thread(
            thread_id,
            summary="第二个写者基于旧快照",
            expected_revision_id="before-the-first-commit",
        )

    monkeypatch.undo()
    current = store.get_thread(thread_id)
    assert current["summary"] == "第一个提交", "旧快照的写盖掉了新值：条件更新没带版本守卫，或守卫没命中时没查行数"
    assert current["revision_id"] == first_writer_revision


def test_relationship_write_with_a_stale_expectation_is_blocked_in_sql(tmp_path, monkeypatch):
    store = StoryStateStore(tmp_path, project_id="alpha")
    relationship_id = _seed_relationship(store)

    store.update_relationship(relationship_id, notes="第一个提交", expected_revision_id=None)

    stale = dict(store.get_relationship(relationship_id) or {})
    stale["revision_id"] = "before-the-first-commit"
    monkeypatch.setattr(store, "get_relationship", lambda *_a, **_k: dict(stale))

    with pytest.raises(StoryStateError, match="revision conflict"):
        store.update_relationship(
            relationship_id,
            notes="第二个写者基于旧快照",
            expected_revision_id="before-the-first-commit",
        )

    monkeypatch.undo()
    assert store.get_relationship(relationship_id)["notes"] == "第一个提交"


def test_entity_write_with_a_stale_expectation_is_blocked_in_sql(tmp_path, monkeypatch):
    """entities 今天只能拿 `updated_at` 当预期版本，守卫也得写在 SQL 里。"""
    store = StoryStateStore(tmp_path, project_id="alpha")
    entity = store.create_entity(kind="character", name="Luna")

    advanced = store.update_entity(entity["id"], summary="第一个提交", expected_updated_at=None)

    stale = dict(store.get_entity(entity["id"]) or {})
    stale["updated_at"] = "1970-01-01T00:00:00Z"
    monkeypatch.setattr(store, "get_entity", lambda *_a, **_k: dict(stale))

    with pytest.raises(StoryStateError, match="revision conflict"):
        store.update_entity(
            entity["id"],
            summary="第二个写者基于旧快照",
            expected_updated_at="1970-01-01T00:00:00Z",
        )

    monkeypatch.undo()
    assert store.get_entity(entity["id"])["summary"] == advanced["summary"]


def test_fact_path_keeps_the_guards_it_already_has(tmp_path, monkeypatch):
    """回归保护：facts 今天是写真守卫 + 查行数的，K02 不能把它改回去。

    这一条**本来就应当是绿的** —— 它红了就说明这把尺子量错了东西。
    """
    store = StoryStateStore(tmp_path, project_id="alpha")
    luna = store.create_entity(kind="character", name="Luna")
    mira = store.create_entity(kind="character", name="Mira")
    fact = store.create_fact(
        subject_entity_id=luna["id"],
        predicate="distrusts",
        object_entity_id=mira["id"],
    )

    store.update_fact(fact["id"], notes="第一个提交")

    stale = dict(store.get_fact(fact["id"]) or {})
    stale["revision_id"] = "before-the-first-commit"
    monkeypatch.setattr(store, "get_fact", lambda *_a, **_k: dict(stale))

    with pytest.raises(StoryStateError, match="revision conflict"):
        store.update_fact(
            fact["id"],
            notes="第二个写者基于旧快照",
            expected_revision_id="before-the-first-commit",
        )


def test_entities_revision_column_is_an_open_question_not_a_test(tmp_path):
    """**这一格故意不写成断言**：给 entities 加服务端版本会撞上现有语义。

    `revision_id` 今天不只是版本计数 —— `backend/story_knowledge.py:2073`、:2131、:2245
    把它当**来源戳**写（`document:<条目 id>`，记"这条记录来自哪份设定文档"）。
    把这一列改成服务端自增，等于把那条溯源通道搬走，属盘点文档 §8 第 2 条待裁空白，
    需要作者定：版本列与来源戳分开，还是保留调用方自填。
    这里只钉住"当前 entities 没有版本列"这件事实，免得下一位以为已经处理过。
    """
    store = StoryStateStore(tmp_path, project_id="alpha")
    entity = store.create_entity(kind="character", name="Luna")

    assert "revision_id" not in entity, (
        "entities 已经多出 revision_id 了：§8 第 2 条要么已被裁定，要么这一列被顺手加了；"
        "两者都要停下来对齐，别让它悄悄通过"
    )


def test_an_entity_source_stamp_write_must_not_erase_a_concurrent_author_edit(tmp_path, monkeypatch):
    """设定文档同步往实体写"来源戳"，不许顺手抹掉作者同时改的其它 metadata。

    这一格是 K01 盘点 §8 第 2 条要求的"**其他更新入口要逐一核实，不能类推**"量出来的：
    `_persist_story_record_source` 的另外三支（关系 / 事实 / 故事线）都带预期版本，
    只有 entity 那一支 `store.update_entity(record_id, metadata=metadata)` 不带 ——
    而 metadata 是整列 JSON 覆写，读到旧快照就等于把别人的那半也写回去了。
    """

    from backend import story_knowledge as knowledge

    store = StoryStateStore(tmp_path, project_id="alpha")
    entity = store.create_entity(kind="character", name="Luna", summary="旧摘要")
    author_edit = store.update_entity(entity["id"], metadata={"作者的键": "作者的值"})

    real_get = knowledge._get_story_record
    reads = {"n": 0}

    def patched(store_, kind, record_id):
        row = real_get(store_, kind, record_id)
        reads["n"] += 1
        return dict(entity) if reads["n"] == 1 else row

    monkeypatch.setattr(knowledge, "_get_story_record", patched)
    knowledge._persist_story_record_source(store, "entity", author_edit)

    after = store.get_entity(entity["id"])
    assert (after["metadata"] or {}).get("作者的键") == "作者的值", (
        f"作者同时写的那一格被过期快照覆写掉了：{after['metadata']}"
    )
    assert "story_rule_source" in (after["metadata"] or {}), after["metadata"]
    assert reads["n"] >= 1


def test_detaching_a_deleted_entity_from_a_thread_must_not_erase_a_concurrently_added_member(tmp_path, monkeypatch):
    """删实体时把它从故事线成员里摘掉：同一时刻作者加进来的成员不许跟着消失。

    同一个形状的另一处（`_delete_story_record_impl`）：`entity_ids` 也是整列覆写，
    而这一支既不传预期版本也不看影响行数 —— 旁边几支删除都带了 `expected_revision_id`。
    """

    from backend import story_knowledge as knowledge

    store = StoryStateStore(tmp_path, project_id="alpha")
    luna = store.create_entity(kind="character", name="Luna")
    mira = store.create_entity(kind="character", name="Mira")
    thread = store.create_thread(title="伏笔", entity_ids=[luna["id"]])
    # 并发作者：往同一条线里又加了一个成员
    store.update_thread(thread["id"], entity_ids=[luna["id"], mira["id"]])

    stale_thread = dict(thread)
    real_list = StoryStateStore.list_threads
    state = {"first": True}

    def patched(self, *, status=None):
        rows = real_list(self, status=status)
        if not state["first"]:
            return rows
        state["first"] = False
        return [dict(stale_thread) if row["id"] == thread["id"] else row for row in rows]

    monkeypatch.setattr(StoryStateStore, "list_threads", patched)
    knowledge._delete_story_record_impl(tmp_path, store, "entity", luna["id"], remove_target_document=False)

    after = store.get_thread(thread["id"])
    members = after["entity_ids"] or []
    assert luna["id"] not in members, f"被删的实体还挂在成员里：{members}"
    assert mira["id"] in members, (
        f"一次过期的整列写入把作者并发加进来的成员抹掉了：{members}"
    )


def test_a_threads_revision_id_does_not_advance_on_a_server_side_write(tmp_path):
    """钉住一件事实（它决定上面那处守卫为什么必须用 `updated_at`）：
    `threads.revision_id` 由调用方自填，服务端写一次**不会**让它前进。

    于是"带 expected_revision_id"在并发下是**空守卫**：作者刚改过的那一行，
    版本戳与我手上那份旧快照仍然相等。这不是判据挑刺，是盘点 §8 第 2 条待裁的
    "版本列服务端生成 vs 调用方自填"的实测后果 —— 裁之前，能真挡住丢更新的令牌只有
    服务端每次写入都置新的 `updated_at`。
    """

    store = StoryStateStore(tmp_path, project_id="alpha")
    thread_id = _seed_thread(store)
    before = store.get_thread(thread_id)

    after = store.update_thread(thread_id, summary="并发的另一笔写")

    assert after["revision_id"] == before["revision_id"], (
        "revision_id 已经变成服务端生成了：§8 第 2 条要么已被裁定，要么这一列被顺手改了；"
        "那时本条与上面那道 updated_at 守卫的理由都要重新对齐"
    )
    assert after["updated_at"] != before["updated_at"], after
    with pytest.raises(StoryStateError, match="revision conflict"):
        store.update_thread(thread_id, summary="第三次", expected_updated_at=before["updated_at"])


# ---------------------------------------------------------------------------
# K02 片：作者规则文档的**反向同步**（`sync_story_rule_documents`）四处整列覆写。
#
# 同一个形状在 `_persist_story_record_source`（写"来源戳"那一支）与本文件上面的删除分支
# 已经各有一条判据；这四处是"逐条核实、不许类推"里剩下的那几条：同步先从库里读一份行，
# 改一个键，再**整列写回**，而写入时**一个 expected_ 都不带**。
# 窗口口径与本文件上面几条相同：patch"读现值"那一次演成旧快照，不靠线程碰运气。
#
# 为什么这一族此前没被问过来：`sync_story_rule_documents` **没有任何函数级判据**
# （tests 里只有 `read_story_rule_documents` 的解析与正向的 `sync_story_record`），
# 而它的入口是 `backend/main.py:1168` —— 没人问过一句"你和并发作者谁赢"。
#
# 形状要摆对才问得到（第一版判据就是摆错后被自己的反向断言抓出来的）：
# 陈旧快照里必须**缺**同步自己那一格，同步才会有活要干；快照里带着那一格时
# 它算出来的 `changes` 是空的，整支干脆不写 —— 看着像"没覆盖"，其实是"没写"。
# ---------------------------------------------------------------------------

_UPDATERS = {
    "entity": ("update_entity", "list_entities", "get_entity"),
    "relationship": ("update_relationship", "list_relationships", "get_relationship"),
    "fact": ("update_fact", "list_facts", "get_fact"),
    "thread": ("update_thread", "list_threads", "get_thread"),
}


def _rule_docs(tmp_path):
    """造五条记录 → 写进作者的规则文档（正向那一半）→ 取"正向同步之前"的旧快照。

    事实那一块要手工挪进 `## 事实` 小节：正向写文档时它被放进 `## 关系`
    （`_append_story_rule_block` 的 `section_title` 参数被 `_STORY_RULE_SECTIONS["relations"]`
    盖掉，而那组名字里没有"事实"），于是反向同步把这条事实当**关系**解析、
    报一句 `unsupported relation type: 守护` 就跳过 —— `process_fact` 那一支根本走不到。
    那是另一条缺陷（放置 vs 解析按小节分类），本轮只登记不顺手改（见 DEV-20260927-020 / OPEN-025）。
    """

    from backend.story_knowledge import sync_story_record

    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    notes = tmp_path / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    luna = store.create_entity(kind="character", name="Luna", summary="灯塔守望者")
    mira = store.create_entity(kind="character", name="Mira", summary="雾港调查员")
    rows = {
        "entity": luna,
        "mira": mira,
        "relationship": store.create_relationship(
            source_entity_id=luna["id"], target_entity_id=mira["id"],
            relation_type="rival", revision_id="document:rel-1",
        ),
        "fact": store.create_fact(
            subject_entity_id=luna["id"], predicate="守护", object_value="灯塔",
            revision_id="document:fact-1",
        ),
        "thread": store.create_thread(title="灯塔的秘密", entity_ids=[luna["id"]], revision_id="document:thread-1"),
    }
    # 旧快照：**正向同步之前**的那一份（metadata 里还没有 story_rule_source）
    # `sync_story_record` 会把 `record` 原地更新成新值，所以这里要深拷贝，不然快照会跟着变新
    import copy

    stale = {kind: copy.deepcopy(row) for kind, row in rows.items()}
    for kind in ("entity", "mira", "relationship", "fact", "thread"):
        sync_story_record(notes, store, "entity" if kind == "mira" else kind, rows[kind])

    path = notes / "关系.md"
    content = path.read_text(encoding="utf-8")
    marker = f"<!-- storyide:fact:{rows['fact']['id']} -->"
    head, _, fact_block = content.partition(marker)
    block, _, tail = fact_block.partition("## 事实")
    moved = f"{head}## 事实\n\n{marker}{block.rstrip()}\n{tail}"
    assert marker in moved and moved.index("## 事实") < moved.index(marker), "挪块失败，夹具就是错的"
    path.write_text(moved, encoding="utf-8")
    return store, notes, rows, stale


def _stale_first_list(monkeypatch, method, record_id, stale):
    """把同步"读现值"的那一次演成旧快照。"""

    real = getattr(StoryStateStore, method)
    state = {"calls": 0}

    def patched(self, *args, **kwargs):
        rows = real(self, *args, **kwargs)
        state["calls"] += 1
        if state["calls"] > 1:
            return rows
        return [dict(stale) if str(row.get("id")) == record_id else row for row in rows]

    monkeypatch.setattr(StoryStateStore, method, patched)
    return state


@pytest.mark.parametrize("kind", ["entity", "relationship", "fact", "thread"])
def test_a_rule_document_sync_must_not_erase_a_concurrent_metadata_key(tmp_path, monkeypatch, kind):
    """作者同时往同一行的 `metadata` 又加了一格，反向同步不许把那一格跟着旧快照一起抹掉。

    两头都钉：作者那半必须活着，**同步自己那一格（`story_rule_source`）也必须仍然落地** ——
    否则"不覆盖"只要写成"这一支干脆不写"就能骗过这条判据。
    """

    from backend.story_knowledge import sync_story_rule_documents

    store, notes, rows, stale_by_kind = _rule_docs(tmp_path)
    stale = stale_by_kind[kind]
    update_name, list_name, get_name = _UPDATERS[kind]
    live_before = getattr(store, get_name)(stale["id"])
    assert "story_rule_source" in (live_before.get("metadata") or {}), "正向同步没写进来源戳，下面的形状就是空的"
    # 作者那一笔写**整列覆写**自己的 metadata（换掉同步那一格）：这样"同步还要不要落地"
    # 才成为一件事 —— 只加键不改那一格时，撤掉撞车重算也只会被读成"干脆不写"，量不出丢工作
    edited = getattr(store, update_name)(stale["id"], metadata={"作者的键": "作者的值"})
    assert edited["updated_at"] != stale["updated_at"], (
        "夹具：作者那一笔写没前进 `updated_at`，那句守卫就成了空的"
    )
    if kind != "entity":
        assert edited["revision_id"] == stale["revision_id"], (
            "revision_id 已经变成服务端生成了：§8 第 2 条已被裁定或这一列被顺手改了，"
            "本条与四处守卫用哪个令牌都要重判（与本文件最后那条同一口径）"
        )

    state = _stale_first_list(monkeypatch, list_name, stale["id"], stale)
    sync_story_rule_documents(notes, store)
    assert state["calls"] >= 1, "同步那一读没被演出来，这条判据在空转"
    if kind == "thread":
        # 这一格今天不红，原因不是有守卫，而是那一支在循环里**又读了一次现值**（第二次读到的是新行）：
        # 把这条实测钉在这里，免得下一位把"绿"读成"这一支已经有牙"。真正的守卫在下面照旧要带。
        assert state["calls"] >= 2, (
            f"故事线那一支的第二次现值读没了（calls={state['calls']}）：这一格的红法要重新判"
        )

    metadata = (getattr(store, get_name)(stale["id"]) or {}).get("metadata") or {}
    assert metadata.get("作者的键") == "作者的值", (
        f"{kind}：反向同步拿过期快照整列覆写，把作者同时写的那一格抹掉了 ⇒ {metadata}"
    )
    assert "story_rule_source" in metadata, (
        f"{kind}：同步自己那一格没落地 —— 挡覆盖不许写成「这一支干脆不写」，且这说明同步没走到 upsert。"
        f"当前 metadata={metadata}"
    )



def test_a_fact_write_with_a_stale_updated_at_expectation_is_blocked_in_sql(tmp_path):
    """`update_fact` 也要能拿 `updated_at` 当守卫 —— 理由见本文件最后那条 `revision_id` 的实测。

    `revision_id` 由调用方自填、服务端写一次不前进，所以带它的守卫对"别人刚写过这一行"没有牙；
    `updated_at` 由服务端每次写入置新，是现在唯一真能挡住丢更新的令牌。版本列该不该改成服务端生成
    属盘点 §8 第 2 条待裁，这里不动那套语义（`update_thread` / `update_entity` 早已是同一口径）。
    """

    store = StoryStateStore(tmp_path, project_id="alpha")
    luna = store.create_entity(kind="character", name="Luna")
    mira = store.create_entity(kind="character", name="Mira")
    fact = store.create_fact(subject_entity_id=luna["id"], predicate="distrusts", object_entity_id=mira["id"])

    first = store.update_fact(fact["id"], notes="第一个提交")
    assert first["revision_id"] == fact["revision_id"], (
        "revision_id 已经会随服务端写入前进了：§8 第 2 条已被裁定，本条与四处守卫的令牌都要重判"
    )
    with pytest.raises(StoryStateError, match="revision conflict"):
        store.update_fact(fact["id"], notes="基于旧快照", expected_updated_at=fact["updated_at"])
    assert store.get_fact(fact["id"])["notes"] == first["notes"], "守卫没命中却不查行数"


def test_a_relationship_write_with_a_stale_updated_at_expectation_is_blocked_in_sql(tmp_path):
    """同一件事的关系那一支：新加的守卫要在 SQL 里，且没命中要报错而不是当成写成功。"""

    store = StoryStateStore(tmp_path, project_id="alpha")
    luna = store.create_entity(kind="character", name="Luna")
    mira = store.create_entity(kind="character", name="Mira")
    relationship = store.create_relationship(
        source_entity_id=luna["id"], target_entity_id=mira["id"], relation_type="rival"
    )

    first = store.update_relationship(relationship["id"], notes="第一个提交")
    assert first["revision_id"] == relationship["revision_id"], (
        "revision_id 已经会随服务端写入前进了：§8 第 2 条已被裁定，本条与四处守卫的令牌都要重判"
    )
    with pytest.raises(StoryStateError, match="revision conflict"):
        store.update_relationship(
            relationship["id"], notes="基于旧快照", expected_updated_at=relationship["updated_at"]
        )
    assert store.get_relationship(relationship["id"])["notes"] == first["notes"], "守卫没命中却不查行数"

@pytest.mark.parametrize("kind", ["relationship", "fact", "thread"])
def test_a_source_stamp_write_must_not_erase_a_concurrent_author_edit(tmp_path, monkeypatch, kind):
    """同一形状剩下那三支：带的 `expected_revision_id` 挡不住任何丢更新，因为那一列**不前进**。

    entity 那一支上面已经改过（撞车后按新值重算），当时那条注释写着"另外三支都带了预期版本"——
    这句本轮被实测证伪：`relationships` / `facts` / `threads` 的 `revision_id` 由调用方自填，
    服务端写一次不会让它前进（本文件最后那条与 DEV-20260927-020 量 facts / relationships 同一读法），
    所以"带着 expected_revision_id"与"有守卫"是两件事。判据形状照 entity 那条来，只换记录类型。
    """

    from backend import story_knowledge as knowledge

    store = StoryStateStore(tmp_path, project_id="alpha")
    luna = store.create_entity(kind="character", name="Luna")
    mira = store.create_entity(kind="character", name="Mira")
    made = {
        "relationship": lambda: store.create_relationship(
            source_entity_id=luna["id"], target_entity_id=mira["id"], relation_type="rival"
        ),
        "fact": lambda: store.create_fact(
            subject_entity_id=luna["id"], predicate="distrusts", object_entity_id=mira["id"]
        ),
        "thread": lambda: store.create_thread(title="伏笔：灯楼的第二次熄灭"),
    }[kind]()
    read = {"relationship": store.get_relationship, "fact": store.get_fact, "thread": store.get_thread}[kind]
    write = {
        "relationship": store.update_relationship,
        "fact": store.update_fact,
        "thread": store.update_thread,
    }[kind]

    stale = dict(made)
    # 并发作者：整列覆写自己的 metadata（换掉同步那一格），于是"来源戳要不要落地"成为一件事
    edited = write(made["id"], metadata={"作者的键": "作者的值"})
    assert edited["revision_id"] == stale["revision_id"], (
        "revision_id 现在会随服务端写入前进了：§8 第 2 条已被裁定，本条与守卫的理由都要重判"
    )
    assert edited["updated_at"] != stale["updated_at"], "夹具：作者那一笔没前进 updated_at，守卫就成了空的"

    real_get = knowledge._get_story_record
    reads = {"n": 0}

    def patched(store_, record_kind, record_id):
        row = real_get(store_, record_kind, record_id)
        reads["n"] += 1
        return dict(stale) if reads["n"] == 1 else row

    monkeypatch.setattr(knowledge, "_get_story_record", patched)
    knowledge._persist_story_record_source(store, kind, edited)
    assert reads["n"] >= 1, "那一读没被演出来，这条判据在空转"

    metadata = (read(made["id"]) or {}).get("metadata") or {}
    assert metadata.get("作者的键") == "作者的值", (
        f"{kind}：写来源戳时拿过期快照整列覆写，把作者同时写的那一格抹掉了 ⇒ {metadata}"
    )
    assert "story_rule_source" in metadata, (
        f"{kind}：来源戳没落地 —— 挡覆盖不许写成「这一支干脆不写」，metadata={metadata}"
    )



def test_removing_an_entity_from_a_rule_document_must_not_erase_a_concurrently_added_thread_member(
    tmp_path, monkeypatch
):
    """作者在文档里删掉一个条目 ⇒ 同步把该实体从正典删掉，并把它从线程成员里摘掉。

    摘的那一步读的是**这一次读到的成员表**、写的又是整列。第一版判据把窗口演在
    `list_threads` 那一次读上，结果**它是绿的** —— 因为这一趟同步前后一共读了三次线程表，
    我只演中了第一次，删除那一步读到的是新值。绿不是"挡住了"，是"没演到那一幕"，
    所以换成下面这种注入：在同步**落笔那一刻**再让并发者提交一笔。
    这样窗口与"读了几次"无关，测的是"写的时候有没有守卫"这一件事。
    """

    from backend.story_knowledge import sync_story_record, sync_story_rule_documents

    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    notes = tmp_path / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    luna = store.create_entity(kind="character", name="Luna", summary="要被删掉的那位")
    mira = store.create_entity(kind="character", name="Mira", summary="留下的一位")
    ahe = store.create_entity(kind="character", name="Ahe", summary="并发加进来的那位")
    thread = store.create_thread(title="伏笔", entity_ids=[luna["id"], mira["id"]])
    for row in (luna, mira):
        sync_story_record(notes, store, "entity", row)
    sync_story_record(notes, store, "thread", store.get_thread(thread["id"]))

    path = notes / "人物.md"
    content = path.read_text(encoding="utf-8")
    marker = f"<!-- storyide:entity:{luna['id']} -->"
    head, _, rest = content.partition(marker)
    _, _, tail = rest.partition("<!-- storyide:entity:")
    path.write_text(head + "<!-- storyide:entity:" + tail, encoding="utf-8")
    assert marker not in path.read_text(encoding="utf-8"), "夹具没把那一块删掉"

    real_update = StoryStateStore.update_thread
    raced = {"n": 0}

    def patched(self, thread_id, **changes):
        if thread_id == thread["id"] and "entity_ids" in changes and not raced["n"]:
            raced["n"] += 1
            # 并发作者抢在同步落笔之前提交：往同一条线里又加了一位
            real_update(self, thread_id, entity_ids=[luna["id"], mira["id"], ahe["id"]])
        return real_update(self, thread_id, **changes)

    monkeypatch.setattr(StoryStateStore, "update_thread", patched)
    sync_story_rule_documents(notes, store)
    monkeypatch.undo()
    assert raced["n"] >= 1, "同步根本没走「改线程成员」那一步，这一格问不到这件事"

    members = (store.get_thread(thread["id"]) or {}).get("entity_ids") or []
    assert store.get_entity(luna["id"]) is None, "夹具：同步没把这个实体删掉，下面两句就是在空转"
    assert luna["id"] not in members, f"被删的实体还挂在成员里：{members}"
    assert ahe["id"] in members, (
        f"同步按落笔之前的成员表整列写回，把并发加进来的那位抹掉了 ⇒ {members}"
    )


def test_the_thread_branch_is_guarded_even_when_every_list_read_is_stale(tmp_path, monkeypatch):
    """DEV-20260927-021 未做①：反向同步 thread 那一支的**独立**丢更新判据。

    上面那条 parametrized 判据对 thread 那一格是**借来的绿**：那一支在自己的循环里读现值读了两次
    （`backend/story_knowledge.py` 的 `sync_story_rule_documents` 里先扫成员、再按标题取 `existing`），
    而 `#_stale_first_list` 只演第一次 ⇒ 喂给 `#_sync_write` 的那一行是新值，
    守卫压根没被试过，"绿"读出来却像"这一支已经有牙"。
    这里把**每一次** `list_threads` 都演成旧快照，只留 `#_sync_write` 撞车后自己那一次
    `store.get_thread` 读到现值 —— 于是"作者那一格还活着"只剩一个解释：守卫。

    三样分开钉：①结果对（不红就是真没丢）；②守卫确实试过（第一次写带的是那枚**过期**令牌）；
    ③救场的是守卫的重算而不是又一次读表（第二次写带的是新令牌，且 `get_thread` 被走过）。
    少了②③，一条只看结果的判据会把"碰巧读到新值"当成"守卫生效"——那正是这一片要替换掉的东西。
    """

    from backend.story_knowledge import sync_story_rule_documents

    store, notes, _rows, stale_by_kind = _rule_docs(tmp_path)
    stale = stale_by_kind["thread"]
    thread_id = str(stale["id"])
    edited = store.update_thread(thread_id, metadata={"作者的键": "作者的值"})
    assert edited["updated_at"] != stale["updated_at"], (
        "夹具：作者那一笔写没前进 `updated_at`，下面的守卫就成了空的"
    )

    real_list = StoryStateStore.list_threads
    listed = {"calls": 0}

    def stale_list(self, *args, **kwargs):
        listed["calls"] += 1
        rows = real_list(self, *args, **kwargs)
        return [dict(stale) if str(row.get("id")) == thread_id else row for row in rows]

    monkeypatch.setattr(StoryStateStore, "list_threads", stale_list)

    real_update = StoryStateStore.update_thread
    stamps: list[str | None] = []

    def watched_update(self, target_id, *args, expected_updated_at=None, **kwargs):
        stamps.append(expected_updated_at)
        return real_update(self, target_id, *args, expected_updated_at=expected_updated_at, **kwargs)

    monkeypatch.setattr(StoryStateStore, "update_thread", watched_update)

    real_get = StoryStateStore.get_thread
    fresh_reads = {"during_sync": 0}
    running = {"sync": False}

    def watched_get(self, target_id):
        if running["sync"]:
            fresh_reads["during_sync"] += 1
        return real_get(self, target_id)

    monkeypatch.setattr(StoryStateStore, "get_thread", watched_get)

    running["sync"] = True
    try:
        sync_story_rule_documents(notes, store)
    finally:
        running["sync"] = False

    metadata = (real_get(store, thread_id) or {}).get("metadata") or {}
    assert metadata.get("作者的键") == "作者的值", (
        f"过期快照把作者同时写的那一格抹掉了：{metadata}"
    )
    assert "story_rule_source" in metadata, (
        f"同步自己那一格没落地（挡覆盖不许写成干脆不写）：{metadata}"
    )
    assert listed["calls"] >= 2, (
        f"这一支本来就读两次现值，今天却只读到一次（calls={listed['calls']}）：注入点要重判"
    )
    assert stale["updated_at"] in stamps, (
        f"守卫没拿调用方读到的那枚令牌去写（stamps={stamps}）⇒ 这一支还是靠多读一次躲过覆盖"
    )
    assert edited["updated_at"] in stamps, (
        f"撞车之后没按新值重算再写一次（stamps={stamps}）：挡住覆盖就变成了干脆不写"
    )
    assert fresh_reads["during_sync"] >= 1, (
        f"重算那一步没去读现值（{fresh_reads['during_sync']} 次）：那第二次写的新令牌是哪来的？"
    )


_SEED_KINDS = ("fact", "relationship", "thread")


def _seed_for_delete_guard(store: StoryStateStore, kind: str) -> str:
    luna = store.create_entity(kind="character", name="Luna")["id"]
    mira = store.create_entity(kind="character", name="Mira")["id"]
    if kind == "fact":
        return store.create_fact(
            subject_entity_id=luna, predicate="distrusts", object_entity_id=mira
        )["id"]
    if kind == "relationship":
        return store.create_relationship(
            source_entity_id=luna, target_entity_id=mira, relation_type="rival"
        )["id"]
    return store.create_thread(title="伏笔：灯塔第二次熄灭", entity_ids=[luna])["id"]


def _read_back(store: StoryStateStore, kind: str, record_id: str) -> dict | None:
    getter = {"fact": store.get_fact, "relationship": store.get_relationship, "thread": store.get_thread}
    return getter[kind](record_id)


def _edit_in_place(store: StoryStateStore, kind: str, record_id: str) -> dict:
    if kind == "fact":
        return store.update_fact(record_id, notes="作者同时改的一格")
    if kind == "relationship":
        return store.update_relationship(record_id, notes="作者同时改的一格")
    return store.update_thread(record_id, summary="作者同时改的一格")


def _delete_with_token(store: StoryStateStore, kind: str, record_id: str, stamp: str) -> None:
    if kind == "fact":
        store.delete_fact(record_id, expected_updated_at=stamp)
    elif kind == "relationship":
        store.delete_relationship(record_id, expected_updated_at=stamp)
    else:
        store.delete_thread(record_id, expected_updated_at=stamp)


@pytest.mark.parametrize("kind", _SEED_KINDS)
def test_a_delete_with_a_stale_updated_at_expectation_is_blocked_in_sql(tmp_path, kind):
    """K02 删除侧（DEV-20260927-022 未做①②）：三张表的删除今天要换成**会前进**的那枚令牌。

    实测事实（DEV-20260927-020 / -021 量过并写进档案）：`facts` / `relationships` / `threads` 的
    `revision_id` 由调用方自填，服务端写一次不前进 ⇒ 那三处 `delete_*(expected_revision_id=...)`
    在并发下是**空守卫**：作者刚改过的那一行，版本戳与我手上那份旧快照仍然相等。
    同一族的 `delete_entity` 早就带 `expected_updated_at`（SQL 守卫 + 检查 `rowcount`），
    这一条不是类推来的要求，是把那一种形状补到剩下三张表上，并逐张量一遍。
    """

    store = StoryStateStore(tmp_path, project_id="alpha")
    record_id = _seed_for_delete_guard(store, kind)
    read = _read_back(store, kind, record_id)
    assert read is not None, record_id

    edited = _edit_in_place(store, kind, record_id)
    assert edited["updated_at"] != read["updated_at"], "夹具：并发那一笔没让 updated_at 前进"
    assert edited["revision_id"] == read["revision_id"], (
        "revision_id 已经变成服务端自增：§8 第 2 条要么已被裁定，要么这一列被顺手改了；"
        "那时本条与那三处守卫用哪个令牌都要重判（与本文件最后那条同一口径）"
    )

    with pytest.raises(StoryStateError, match="revision conflict"):
        _delete_with_token(store, kind, record_id, read["updated_at"])
    assert _read_back(store, kind, record_id) is not None, (
        f"{kind}：拿着过期令牌的删除还是把新行删掉了 ⇒ SQL 没带守卫，或守卫没命中时没查行数"
    )

    _delete_with_token(store, kind, record_id, edited["updated_at"])
    assert _read_back(store, kind, record_id) is None, f"{kind}：新令牌删不动，守卫写反了"


def test_the_reverse_sync_must_not_delete_a_row_another_writer_just_changed(tmp_path, monkeypatch):
    """后果那一半（DEV-20260927-022 未做①②）：同步读完候选之后、动手删之前有人改了那一行 ⇒ 不许删。

    窗口必须自己造。我第一版写的是"先改一笔、再跑同步"—— 那不是竞态：同步自己读到的就是新值，
    守卫按同一份读匹配上，把行删掉**正是设计行为**（作者把文档里那一块删了，记录就该跟着没）。
    那一版当场把这件事演给我看了：改完再同步，行没了、`status` 还是 `synced`、`errors` 空 ——
    测的是顺序剧本，不是并发。这一版把那笔写插在"同步读完候选之后"，才是要钉的那个形状。

    三条一起看才有意义：①那一行还在；②报告里说得出为什么没删（`skipped` 与 `errors` 都要有）；
    ③反向对照 —— 没有那笔并发写时同一份文档状态**确实删得掉**，否则这条判据只是在测"这一支不删了"。
    """

    from backend.story_knowledge import _remove_story_rule_block, sync_story_rule_documents

    store, notes, rows, _stale_by_kind = _rule_docs(tmp_path)
    relationship_id = str(rows["relationship"]["id"])
    _remove_story_rule_block(notes, "relationship", store.get_relationship(relationship_id), store)
    assert f"<!-- storyide:relationship:{relationship_id} -->" not in (
        (notes / "关系.md").read_text(encoding="utf-8")
    ), "块没删掉，后面『同步该删这条』就是空的"
    stamp_before = (store.get_relationship(relationship_id) or {})["updated_at"]

    real_list = StoryStateStore.list_relationships
    fired = {"done": False}

    def list_then_race(self, *args, **kwargs):
        out = real_list(self, *args, **kwargs)
        if not fired["done"]:
            # 读已经交出去了，这一笔才落地：同步手上那份行的 `updated_at` 从此过期
            fired["done"] = True
            store.update_relationship(relationship_id, notes="另一笔写改的一格")
        return out

    monkeypatch.setattr(StoryStateStore, "list_relationships", list_then_race)
    result = sync_story_rule_documents(notes, store)
    monkeypatch.undo()

    assert fired["done"], "同步压根没读这张表，注入点落在别处 ⇒ 这一条在空转"
    live = store.get_relationship(relationship_id)
    assert live is not None, f"带着过期令牌的删除还是把那一行删了：{result}"
    assert (live["metadata"] or {}) != {}, live
    assert result["skipped"].get("relationships"), f"没删成却没记 skipped：{result['skipped']}"
    assert any("delete relationship" in item for item in result["errors"]), (
        f"报告里读不出这一格为什么没删：{result['errors']}"
    )
    assert live["updated_at"] != stamp_before, "并发那一笔没前进 updated_at，注入等于没注入"

    after = sync_story_rule_documents(notes, store)
    assert store.get_relationship(relationship_id) is None, (
        f"反向对照丢了：没有并发写也删不掉 ⇒ 上面那条红只是『这一支不删了』：{after}"
    )


def test_the_reverse_sync_must_not_delete_an_entity_another_writer_just_changed(tmp_path, monkeypatch):
    """DEV-20260927-022 未做② 那一格：同一个 `remove_stale_record` 里，实体这一支**一枚令牌都没带**。

    读码先看形状（再实测）：子记录（关系、事实）的删除都带着两枚令牌，
    最后那句 `store.delete_entity(record["id"])` 却是裸的 —— 同步在"读完候选之后、动手删之前"
    这个窗口里被作者改过的那一行，照样删。
    窗口自己造（同上一条判据的教训：先改再同步测的是顺序剧本，不是并发），
    并且两头都钉：① 有并发写 ⇒ 那一行还在 + 报告说得出为什么没删；
    ② 反向对照 ⇒ 没有并发写时同一份文档状态**确实删得掉**。
    """

    from backend.story_knowledge import _remove_story_rule_block, sync_story_rule_documents

    store, notes, rows, _stale_by_kind = _rule_docs(tmp_path)
    entity_id = str(rows["entity"]["id"])
    _remove_story_rule_block(notes, "entity", store.get_entity(entity_id), store)
    assert f"<!-- storyide:entity:{entity_id} -->" not in (notes / "人物.md").read_text(encoding="utf-8"), (
        "块没删掉，后面『同步该删这个人物的行』就是空的"
    )
    stamp_before = (store.get_entity(entity_id) or {})["updated_at"]

    real_list_facts = StoryStateStore.list_facts
    fired = {"done": False}

    def list_then_race(self, *args, **kwargs):
        out = real_list_facts(self, *args, **kwargs)
        if not fired["done"] and str(kwargs.get("entity_id") or "") == entity_id:
            # 候选已经交出去了，这一笔才落地：同步手上那份实体的 `updated_at` 从此过期
            fired["done"] = True
            store.update_entity(entity_id, summary="作者同时改的一笔")
        return out

    monkeypatch.setattr(StoryStateStore, "list_facts", list_then_race)
    try:
        result = sync_story_rule_documents(notes, store)
    finally:
        monkeypatch.undo()

    assert fired["done"], "同步压根没按 entity_id 去数事实，注入点落在别处 ⇒ 这一条在空转"
    live = store.get_entity(entity_id)
    assert live is not None, f"带着过期令牌的实体删除还是把那一行删了：{result}"
    assert live["updated_at"] != stamp_before, "并发那一笔没让 updated_at 前进，注入等于没注入"
    assert live["summary"] == "作者同时改的一笔", f"作者那一笔被覆盖或改坏了：{live}"
    assert result["skipped"].get("entities"), f"没删成却没记 skipped：{result['skipped']}"
    assert any("delete Luna" in item for item in result["errors"]), (
        f"报告里读不出这一格为什么没删：{result['errors']}"
    )

    after = sync_story_rule_documents(notes, store)
    assert store.get_entity(entity_id) is None, (
        f"反向对照丢了：没有并发写也删不掉 ⇒ 上面那条红只是『这一支不删了』：{after}"
    )


def test_the_http_relationship_delete_still_accepts_a_token_that_never_advances(tmp_path, monkeypatch):
    """量 DEV-20260927-022 未做② 的另一半：HTTP 那条删除入口带的令牌**会不会前进**（现状钉）。

    形状先读码再量：`delete_story_relationship` 自己 `get_relationship` 读了现值，
    然后把**请求里**的 `expected_revision_id` 交给存储层。而 DEV-20260927-028 实测过
    服务端写不前进 `revision_id` —— 这一条量的是两件事合起来的后果：
    客户端拿着"我看过的那个 revision"来删，而那一行期间被服务端改过 ⇒ 守卫答"匹配"，
    作者刚写进去的那一格跟着行一起没了。

    **本条钉的是现状，不是裁定**：要改成"删除必须带会前进的令牌"，动的是对外契约
    （前端要开始送 `expected_updated_at`，删不掉时界面要能解释），已登记 OPEN-029 等作者点一句。
    存储层那一侧的对照另有判据（`test_a_delete_with_a_stale_updated_at_expectation_is_blocked_in_sql`），
    那一条已经证明**修得动**，只是不在这儿替作者定。
    """

    from fastapi.testclient import TestClient

    from backend import main

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path / "vault"))
    client = TestClient(main.app)

    luna = client.post("/api/story/entities", json={"kind": "character", "name": "Luna"})
    mira = client.post("/api/story/entities", json={"kind": "character", "name": "Mira"})
    assert luna.status_code == 200 and mira.status_code == 200, (luna.text[:200], mira.text[:200])
    created = client.post(
        "/api/story/relationships",
        json={
            "source_entity_id": luna.json()["id"],
            "target_entity_id": mira.json()["id"],
            "relation_type": "rival",
            "revision_id": "rev-1",
        },
    )
    assert created.status_code == 200, created.text[:200]
    relationship_id = created.json()["id"]

    # 服务端那一笔：作者从界面上改了一格备注（请求里没有 expected_revision_id）
    # 实测形状：`update_story_relationship` 只从正文里挑 `expected_revision_id`，其余键一律当字段
    # ⇒ 想改一格备注，正文里不能夹带别的键（这一格是顺手量到的对外契约形状）
    patched = client.patch(
        f"/api/story/relationships/{relationship_id}",
        json={"notes": "作者刚写进去的一格"},
    )
    assert patched.status_code == 200, patched.text[:200]
    after_write = patched.json()
    assert after_write["revision_id"] == "rev-1", (
        f"读数变了：服务端写现在开始推进 revision_id ⇒ 下面那句『守卫答匹配』已经不成立，"
        f"这条判据要反过来当防回归（revision_id={after_write['revision_id']}）"
    )
    assert after_write["notes"] == "作者刚写进去的一格"
    # 修法要用的那枚令牌在对外 DTO 里到底有没有？没有的话 OPEN-029 那句还包括"先把它端出去"
    assert "updated_at" in after_write, (
        "对外面根本读不到 updated_at ⇒ 客户端拿不到会前进的那枚令牌，OPEN-029 的修法还要多一步"
    )

    deleted = client.request(
        "DELETE",
        f"/api/story/relationships/{relationship_id}",
        json={"confirm": True, "expected_revision_id": "rev-1"},
    )
    assert deleted.status_code == 200, (
        f"现状读数变了（现在拒了？）：{deleted.status_code} {deleted.text[:200]} ⇒ "
        "那要么 OPEN-029 已经裁并实施，要么这一入口被改坏了；两种都要回来把这条判据改口"
    )
    assert client.get(f"/api/story/relationships/{relationship_id}").status_code == 404, (
        "带着过期 revision 的删除没把行删掉 —— 与本条要钉的现状相反，读数变了就回来改口"
    )

    # 同一条入口的另一半读数：**根本不送令牌**时连那枚不会前进的守卫都没有
    second = client.post(
        "/api/story/relationships",
        json={
            "source_entity_id": luna.json()["id"],
            "target_entity_id": mira.json()["id"],
            # 词表是注册过的（`hostile_to` 在案）：随手编一个关系词会被 400 挡掉，量不到要量的那一格
            "relation_type": "hostile_to",
            "revision_id": "rev-2",
        },
    )
    assert second.status_code == 200, second.text[:200]
    untouched = client.patch(
        f"/api/story/relationships/{second.json()['id']}",
        json={"notes": "另一格刚写的内容"},
    )
    assert untouched.status_code == 200, untouched.text[:200]
    blind = client.request(
        "DELETE",
        f"/api/story/relationships/{second.json()['id']}",
        json={"confirm": True},
    )
    assert blind.status_code == 200, (
        f"不送令牌竟然被拒了 ⇒ 契约已经改成\"必须有令牌\"，这条现状判据要跟着改口：{blind.text[:200]}"
    )
    assert client.get(f"/api/story/relationships/{second.json()['id']}").status_code == 404
