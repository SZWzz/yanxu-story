"""K02 第一片的真 CAS 判据（作者 2026-09-25 第 2 条处理意见里**已明确**的那部分）。

已明确的是两件事：

1. **条件更新要在 SQL 里带版本守卫**：读后预检挡不住"预检之后、写入之前"这一段窗口；
2. **守卫没命中要检查影响行数并报错**，不能当成写成功返回。

K02 已裁定并实施 server-managed opaque revisions：每笔更新都提交调用方读到的版本，
服务端原子比较并推进版本；来源信息独立保存在 `source_stamp`。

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


def _current_update(store: StoryStateStore, kind: str, record_id: str, **changes):
    get = {"entity": store.get_entity, "fact": store.get_fact,
           "relationship": store.get_relationship, "thread": store.get_thread}[kind]
    update = {"entity": store.update_entity, "fact": store.update_fact,
              "relationship": store.update_relationship, "thread": store.update_thread}[kind]
    current = get(record_id)
    return update(record_id, expected_revision_id=current["revision_id"], **changes)


def test_thread_write_with_a_stale_expectation_is_blocked_in_sql(tmp_path, monkeypatch):
    """带预期版本 + 预检读到旧快照：SQL 守卫必须拦住，且不把覆盖当成成功。"""
    store = StoryStateStore(tmp_path, project_id="alpha")
    thread_id = _seed_thread(store)

    original = store.get_thread(thread_id)
    advanced = store.update_thread(
        thread_id, summary="第一个提交", expected_revision_id=original["revision_id"]
    )
    first_writer_revision = advanced["revision_id"]

    stale = dict(store.get_thread(thread_id) or {})
    stale["revision_id"] = original["revision_id"]
    monkeypatch.setattr(store, "get_thread", lambda *_a, **_k: dict(stale))

    with pytest.raises(StoryStateError, match="revision conflict"):
        store.update_thread(
            thread_id,
            summary="第二个写者基于旧快照",
            expected_revision_id=original["revision_id"],
        )

    monkeypatch.undo()
    current = store.get_thread(thread_id)
    assert current["summary"] == "第一个提交", "旧快照的写盖掉了新值：条件更新没带版本守卫，或守卫没命中时没查行数"
    assert current["revision_id"] == first_writer_revision


def test_relationship_write_with_a_stale_expectation_is_blocked_in_sql(tmp_path, monkeypatch):
    store = StoryStateStore(tmp_path, project_id="alpha")
    relationship_id = _seed_relationship(store)

    original = store.get_relationship(relationship_id)
    store.update_relationship(
        relationship_id, notes="第一个提交", expected_revision_id=original["revision_id"]
    )

    stale = dict(store.get_relationship(relationship_id) or {})
    stale["revision_id"] = original["revision_id"]
    monkeypatch.setattr(store, "get_relationship", lambda *_a, **_k: dict(stale))

    with pytest.raises(StoryStateError, match="revision conflict"):
        store.update_relationship(
            relationship_id,
            notes="第二个写者基于旧快照",
            expected_revision_id=original["revision_id"],
        )

    monkeypatch.undo()
    assert store.get_relationship(relationship_id)["notes"] == "第一个提交"


def test_entity_write_with_a_stale_expectation_is_blocked_in_sql(tmp_path, monkeypatch):
    """实体更新按调用方读到的 opaque revision 做 SQL compare-and-swap。"""
    store = StoryStateStore(tmp_path, project_id="alpha")
    entity = store.create_entity(kind="character", name="Luna")

    advanced = store.update_entity(
        entity["id"], summary="第一个提交", expected_revision_id=entity["revision_id"]
    )

    stale = dict(store.get_entity(entity["id"]) or {})
    stale["revision_id"] = entity["revision_id"]
    monkeypatch.setattr(store, "get_entity", lambda *_a, **_k: dict(stale))

    with pytest.raises(StoryStateError, match="revision conflict"):
        store.update_entity(
            entity["id"],
            summary="第二个写者基于旧快照",
            expected_revision_id=entity["revision_id"],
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

    store.update_fact(fact["id"], notes="第一个提交", expected_revision_id=fact["revision_id"])

    stale = dict(store.get_fact(fact["id"]) or {})
    stale["revision_id"] = fact["revision_id"]
    monkeypatch.setattr(store, "get_fact", lambda *_a, **_k: dict(stale))

    with pytest.raises(StoryStateError, match="revision conflict"):
        store.update_fact(
            fact["id"],
            notes="第二个写者基于旧快照",
            expected_revision_id=fact["revision_id"],
        )


def test_entities_have_server_revision_and_separate_source_stamp(tmp_path):
    """实体版本由服务端签发，来源戳独立保留。"""
    store = StoryStateStore(tmp_path, project_id="alpha")
    entity = store.create_entity(kind="character", name="Luna", source_stamp="document:entity-1")
    assert entity["revision_id"] not in {"", "initial", "document:entity-1"}
    assert entity["source_stamp"] == "document:entity-1"
    updated = store.update_entity(
        entity["id"], expected_revision_id=entity["revision_id"], summary="守灯人"
    )
    assert updated["revision_id"] != entity["revision_id"]
    assert updated["source_stamp"] == entity["source_stamp"]


def test_an_entity_source_stamp_write_must_not_erase_a_concurrent_author_edit(tmp_path, monkeypatch):
    """设定文档同步往实体写"来源戳"，不许顺手抹掉作者同时改的其它 metadata。

    这一格落实 K01 盘点 §8 第 2 条"**其他更新入口要逐一核实，不能类推**"：
    旧实现曾把 `metadata` 当整列 JSON 覆写，读到旧快照就会抹掉别人的键；
    当前各类型统一走 `_sync_write`，本判据钉住冲突后保留作者字段并补回来源键。
    """

    from backend import story_knowledge as knowledge

    store = StoryStateStore(tmp_path, project_id="alpha")
    entity = store.create_entity(kind="character", name="Luna", summary="旧摘要")
    author_edit = store.update_entity(
        entity["id"], expected_revision_id=entity["revision_id"], metadata={"作者的键": "作者的值"}
    )

    # _get_story_record lives in the engine module after the 2026-10-02 split;
    # the facade re-exports the same object, but the engine reads its own module global.
    from backend import story_record_markdown as engine
    real_get = engine._get_story_record
    reads = {"n": 0}

    def patched(store_, kind, record_id):
        row = real_get(store_, kind, record_id)
        reads["n"] += 1
        return dict(entity) if reads["n"] == 1 else row

    monkeypatch.setattr(engine, "_get_story_record", patched)
    knowledge._persist_story_record_source(store, "entity", author_edit)

    after = store.get_entity(entity["id"])
    assert (after["metadata"] or {}).get("作者的键") == "作者的值", (
        f"作者同时写的那一格被过期快照覆写掉了：{after['metadata']}"
    )
    assert "story_rule_source" in (after["metadata"] or {}), after["metadata"]
    assert reads["n"] >= 1


def test_detaching_a_deleted_entity_from_a_thread_must_not_erase_a_concurrently_added_member(tmp_path, monkeypatch):
    """删实体时把它从故事线成员里摘掉：同一时刻作者加进来的成员不许跟着消失。

    这里回归同一个整列覆写风险：`_detach_entity_from_threads` 必须基于列表读取时的服务端版本写入，
    冲突后按新读到的成员清单重算。
    """

    from backend import story_knowledge as knowledge

    store = StoryStateStore(tmp_path, project_id="alpha")
    luna = store.create_entity(kind="character", name="Luna")
    mira = store.create_entity(kind="character", name="Mira")
    thread = store.create_thread(title="伏笔", entity_ids=[luna["id"]])
    # 并发作者：往同一条线里又加了一个成员
    thread = store.update_thread(
        thread["id"], expected_revision_id=thread["revision_id"],
        entity_ids=[luna["id"], mira["id"]],
    )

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
    knowledge._delete_story_record_impl(
        tmp_path, store, "entity", luna["id"],
        expected_revision_id=luna["revision_id"], remove_target_document=False,
    )

    after = store.get_thread(thread["id"])
    members = after["entity_ids"] or []
    assert luna["id"] not in members, f"被删的实体还挂在成员里：{members}"
    assert mira["id"] in members, (
        f"一次过期的整列写入把作者并发加进来的成员抹掉了：{members}"
    )


def test_thread_server_revision_advances_and_rejects_the_previous_token(tmp_path):
    """线程每次写入都推进版本，旧 token 在后续写入中被拒绝。"""

    store = StoryStateStore(tmp_path, project_id="alpha")
    thread_id = _seed_thread(store)
    before = store.get_thread(thread_id)

    after = store.update_thread(
        thread_id, summary="并发的另一笔写", expected_revision_id=before["revision_id"]
    )

    assert after["revision_id"] != before["revision_id"]
    with pytest.raises(StoryStateError, match="revision conflict"):
        store.update_thread(
            thread_id, summary="第三次", expected_revision_id=before["revision_id"]
        )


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

    正向生成的事实必须可直接反向同步，夹具不应替产品手工移动 Markdown 块。
    """

    from backend.story_knowledge import _persist_story_record_source, sync_story_record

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
            relation_type="rival", source_stamp="document:rel-1",
        ),
        "fact": store.create_fact(
            subject_entity_id=luna["id"], predicate="守护", object_value="灯塔",
            source_stamp="document:fact-1",
        ),
        "thread": store.create_thread(title="灯塔的秘密", entity_ids=[luna["id"]], source_stamp="document:thread-1"),
    }
    # 先建立稳定的 Markdown 来源身份，再取正向文档写入前的快照。
    # 版本令牌来自这一行的真实读数；不再依赖按标题找回记录。
    import copy

    for kind in ("entity", "mira", "relationship", "fact", "thread"):
        record_kind = "entity" if kind == "mira" else kind
        rows[kind].update(_persist_story_record_source(store, record_kind, rows[kind]))
    stale = {kind: copy.deepcopy(row) for kind, row in rows.items()}
    for kind in ("entity", "mira", "relationship", "fact", "thread"):
        sync_story_record(notes, store, "entity" if kind == "mira" else kind, rows[kind])

    path = notes / "关系.md"
    content = path.read_text(encoding="utf-8")
    marker = f"<!-- storyide:fact:{rows['fact']['id']} -->"
    assert content.index("## 事实") < content.index(marker)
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
    edited = getattr(store, update_name)(
        stale["id"], expected_revision_id=live_before["revision_id"],
        metadata={"作者的键": "作者的值"},
    )
    assert edited["updated_at"] != stale["updated_at"], (
        "夹具：作者那一笔写没前进 `updated_at`，那句守卫就成了空的"
    )
    assert edited["revision_id"] != stale["revision_id"]

    state = _stale_first_list(monkeypatch, list_name, stale["id"], stale)
    sync_story_rule_documents(notes, store)
    assert state["calls"] >= 1, "同步那一读没被演出来，这条判据在空转"
    if kind == "thread":
        # 清场也只能使用分配时的快照。冲突重试通过 get_thread 单独读取有冲突的行。
        assert state["calls"] == 1

    metadata = (getattr(store, get_name)(stale["id"]) or {}).get("metadata") or {}
    assert metadata.get("作者的键") == "作者的值", (
        f"{kind}：反向同步拿过期快照整列覆写，把作者同时写的那一格抹掉了 ⇒ {metadata}"
    )
    assert "story_rule_source" in metadata, (
        f"{kind}：同步自己那一格没落地 —— 挡覆盖不许写成「这一支干脆不写」，且这说明同步没走到 upsert。"
        f"当前 metadata={metadata}"
    )


@pytest.mark.parametrize("section", ["事实", "关系事实", "Facts", ""])
def test_generated_fact_uses_existing_fact_section_or_creates_one(tmp_path, section):
    from backend.story_knowledge import sync_story_record, sync_story_rule_documents

    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    notes = tmp_path / "notes"
    notes.mkdir()
    path = notes / "关系.md"
    intro = "# 关系与事实\n\n## 关系\n\n作者的注释\n"
    path.write_text(intro + (f"\n## {section}\n" if section else ""), encoding="utf-8")
    person = store.create_entity(kind="character", name="甲")
    fact = store.create_fact(subject_entity_id=person["id"], predicate="守护", object_value="灯塔")
    sync_story_record(notes, store, "fact", fact)

    text = path.read_text(encoding="utf-8")
    assert text.startswith(intro)
    assert text.count("\n## ") == 2
    assert text.index(f"## {section or '事实'}") < text.index(f"<!-- storyide:fact:{fact['id']} -->")
    result = sync_story_rule_documents(notes, store)
    assert result["errors"] == result["needs_decision"] == []
    assert [item.record_id for item in result["applied_entries"]["facts"]] == [fact["id"]]
    assert result["applied_entries"]["relationships"] == []


@pytest.mark.parametrize("kind", ["relationship", "fact", "thread"])
def test_empty_cleanup_snapshot_must_not_remove_a_concurrent_insert(tmp_path, monkeypatch, kind):
    from backend.story_knowledge import sync_story_record, sync_story_rule_documents

    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "关系.md").write_text("# 关系与事实\n\n## 关系\n\n## 事实\n", encoding="utf-8")
    (notes / "故事线.md").write_text("# 故事线\n\n## 故事线\n", encoding="utf-8")
    first = store.create_entity(kind="character", name="甲")
    second = store.create_entity(kind="character", name="乙")
    _, list_name, get_name = _UPDATERS[kind]
    original = getattr(store, list_name)
    inserted = []

    def read_then_insert(*args, **kwargs):
        before = original(*args, **kwargs)
        if not inserted:
            assert before == []
            if kind == "relationship":
                row = store.create_relationship(
                    source_entity_id=first["id"], target_entity_id=second["id"], relation_type="rival",
                )
            elif kind == "fact":
                row = store.create_fact(subject_entity_id=first["id"], predicate="守护", object_value="灯塔")
            else:
                row = store.create_thread(title="灯塔的秘密")
            inserted.append(row["id"])
            sync_story_record(notes, store, kind, row)
        return before

    monkeypatch.setattr(store, list_name, read_then_insert)
    result = sync_story_rule_documents(notes, store)
    assert len(inserted) == 1
    assert getattr(store, get_name)(inserted[0]) is not None
    assert sum(result["tombstoned"].values()) == 0


def test_failed_relationship_delete_must_not_be_bypassed_by_entity_cascade(tmp_path, monkeypatch):
    from backend.story_knowledge import sync_story_record, sync_story_rule_documents

    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    notes = tmp_path / "notes"
    notes.mkdir()
    first = store.create_entity(kind="character", name="甲")
    second = store.create_entity(kind="character", name="乙")
    relation = store.create_relationship(
        source_entity_id=first["id"], target_entity_id=second["id"], relation_type="friend",
    )
    sync_story_record(notes, store, "entity", first)
    sync_story_record(notes, store, "relationship", relation)
    (notes / "人物.md").write_text("# 人物设定\n\n## 人物\n", encoding="utf-8")
    (notes / "关系.md").write_text("# 关系与事实\n\n## 关系\n", encoding="utf-8")
    stale = store.get_relationship(relation["id"])
    edit = _current_update(store, "relationship", relation["id"], notes="作者并发更新")
    _stale_first_list(monkeypatch, "list_relationships", relation["id"], stale)

    result = sync_story_rule_documents(notes, store)
    assert result["skipped"]["relationships"] == 1
    assert store.get_relationship(relation["id"]) == edit
    assert store.get_entity(first["id"]) is not None


def test_created_thread_receipt_identifies_the_insert_even_when_an_unlinked_title_matches(tmp_path):
    from backend.story_knowledge import sync_story_rule_documents

    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    original = store.create_thread(title="灯塔的秘密", summary="未绑定正文")
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "故事线.md").write_text(
        "# 故事线\n\n## 故事线\n\n### 灯塔的秘密\n- 状态：进行中\n", encoding="utf-8",
    )
    result = sync_story_rule_documents(notes, store)
    created, = (row for row in store.list_threads() if row["id"] != original["id"])
    receipt, = result["applied_entries"]["threads"]
    assert (receipt.action, receipt.record_id) == ("created", created["id"])
    assert store.get_thread(original["id"]) == original



def test_a_fact_write_with_a_stale_revision_is_blocked_in_sql(tmp_path):
    """事实更新的服务端版本 CAS 未命中必须报冲突。"""

    store = StoryStateStore(tmp_path, project_id="alpha")
    luna = store.create_entity(kind="character", name="Luna")
    mira = store.create_entity(kind="character", name="Mira")
    fact = store.create_fact(subject_entity_id=luna["id"], predicate="distrusts", object_entity_id=mira["id"])

    first = store.update_fact(
        fact["id"], notes="第一个提交", expected_revision_id=fact["revision_id"]
    )
    assert first["revision_id"] != fact["revision_id"]
    with pytest.raises(StoryStateError, match="revision conflict"):
        store.update_fact(
            fact["id"], notes="基于旧快照", expected_revision_id=fact["revision_id"]
        )
    assert store.get_fact(fact["id"])["notes"] == first["notes"], "守卫没命中却不查行数"


def test_a_relationship_write_with_a_stale_revision_is_blocked_in_sql(tmp_path):
    """关系更新的服务端版本 CAS 未命中必须报冲突。"""

    store = StoryStateStore(tmp_path, project_id="alpha")
    luna = store.create_entity(kind="character", name="Luna")
    mira = store.create_entity(kind="character", name="Mira")
    relationship = store.create_relationship(
        source_entity_id=luna["id"], target_entity_id=mira["id"], relation_type="rival"
    )

    first = store.update_relationship(
        relationship["id"], notes="第一个提交", expected_revision_id=relationship["revision_id"]
    )
    assert first["revision_id"] != relationship["revision_id"]
    with pytest.raises(StoryStateError, match="revision conflict"):
        store.update_relationship(
            relationship["id"], notes="基于旧快照", expected_revision_id=relationship["revision_id"]
        )
    assert store.get_relationship(relationship["id"])["notes"] == first["notes"], "守卫没命中却不查行数"

@pytest.mark.parametrize("kind", ["relationship", "fact", "thread"])
def test_a_source_stamp_write_must_not_erase_a_concurrent_author_edit(tmp_path, monkeypatch, kind):
    """来源身份同步按服务端版本重试，并保留并发写入的作者 metadata。"""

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
    edited = write(
        made["id"], expected_revision_id=stale["revision_id"],
        metadata={"作者的键": "作者的值"},
    )
    assert edited["revision_id"] != stale["revision_id"]
    assert edited["updated_at"] != stale["updated_at"], "夹具：作者那一笔没前进 updated_at，守卫就成了空的"

    # _get_story_record lives in the engine module after the 2026-10-02 split;
    # the facade re-exports the same object, but the engine reads its own module global.
    from backend import story_record_markdown as engine
    real_get = engine._get_story_record
    reads = {"n": 0}

    def patched(store_, record_kind, record_id):
        row = real_get(store_, record_kind, record_id)
        reads["n"] += 1
        return dict(stale) if reads["n"] == 1 else row

    monkeypatch.setattr(engine, "_get_story_record", patched)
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
            current = self.get_thread(thread_id)
            real_update(
                self, thread_id, expected_revision_id=current["revision_id"],
                entity_ids=[luna["id"], mira["id"], ahe["id"]],
            )
        return real_update(self, thread_id, **changes)

    monkeypatch.setattr(StoryStateStore, "update_thread", patched)
    result = sync_story_rule_documents(notes, store)
    monkeypatch.undo()
    assert raced["n"] >= 1, "同步根本没走「改线程成员」那一步，这一格问不到这件事"

    members = (store.get_thread(thread["id"]) or {}).get("entity_ids") or []
    assert store.get_entity(luna["id"]) is None, (
        "夹具：同步没把这个实体（可恢复地）删掉，下面两句就是在空转 ⇒ "
        f"tombstoned={result['tombstoned']} skipped={result['skipped']} errors={result['errors']}"
    )
    assert luna["id"] not in members, f"被删的实体还挂在成员里：{members}"
    assert ahe["id"] in members, (
        f"同步按落笔之前的成员表整列写回，把并发加进来的那位抹掉了 ⇒ {members}"
    )


def test_the_thread_branch_is_guarded_even_when_every_list_read_is_stale(tmp_path, monkeypatch):
    """反向同步的 thread 写入必须用它读到的版本，并在冲突后按新值重算。

    来源 marker 是稳定身份；按身份命中后不再额外按标题找行。这里将每次列表读取都演成旧快照，
    只留 `_sync_write` 冲突后的一次 `store.get_thread` 读到现值 —— 于是"作者那一格还活着"
    只剩一个解释：版本守卫和冲突重算。

    三样分开钉：①结果对（不红就是真没丢）；②守卫确实试过（第一次写带的是那枚**过期**令牌）；
    ③救场的是守卫的重算而不是又一次读表（第二次写带的是新令牌，且 `get_thread` 被走过）。
    少了②③，一条只看结果的判据会把"碰巧读到新值"当成"守卫生效"——那正是这一片要替换掉的东西。
    """

    from backend.story_knowledge import sync_story_rule_documents

    store, notes, _rows, stale_by_kind = _rule_docs(tmp_path)
    stale = stale_by_kind["thread"]
    thread_id = str(stale["id"])
    edited = store.update_thread(
        thread_id, expected_revision_id=stale["revision_id"], metadata={"作者的键": "作者的值"}
    )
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
    revisions: list[str | None] = []

    def watched_update(self, target_id, *args, expected_revision_id=None, expected_updated_at=None, **kwargs):
        stamps.append(expected_updated_at)
        revisions.append(expected_revision_id)
        return real_update(
            self, target_id, *args, expected_revision_id=expected_revision_id,
            expected_updated_at=expected_updated_at, **kwargs
        )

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
    assert listed["calls"] >= 1, (
        f"同步没有通过故事线列表读取调用方版本（calls={listed['calls']}）：注入点要重判"
    )
    assert stale["updated_at"] in stamps and stale["revision_id"] in revisions, (
        f"守卫没拿调用方读到的行版本去写（stamps={stamps}, revisions={revisions}）"
    )
    assert edited["updated_at"] in stamps and edited["revision_id"] in revisions, (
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
    row = _read_back(store, kind, record_id)
    expected_revision_id = row["revision_id"]
    if kind == "fact":
        return store.update_fact(record_id, expected_revision_id=expected_revision_id, notes="作者同时改的一格")
    if kind == "relationship":
        return store.update_relationship(record_id, expected_revision_id=expected_revision_id, notes="作者同时改的一格")
    return store.update_thread(record_id, expected_revision_id=expected_revision_id, summary="作者同时改的一格")


def _delete_with_token(store: StoryStateStore, kind: str, record_id: str, revision_id: str) -> None:
    if kind == "fact":
        store.delete_fact(record_id, expected_revision_id=revision_id)
    elif kind == "relationship":
        store.delete_relationship(record_id, expected_revision_id=revision_id)
    else:
        store.delete_thread(record_id, expected_revision_id=revision_id)


@pytest.mark.parametrize("kind", _SEED_KINDS)
def test_a_delete_with_a_stale_revision_expectation_is_blocked_in_sql(tmp_path, kind):
    """每类知识记录的删除都要求当前版本，并拒绝作者编辑前读到的版本。"""

    store = StoryStateStore(tmp_path, project_id="alpha")
    record_id = _seed_for_delete_guard(store, kind)
    read = _read_back(store, kind, record_id)
    assert read is not None, record_id

    edited = _edit_in_place(store, kind, record_id)
    assert edited["revision_id"] != read["revision_id"]

    with pytest.raises(StoryStateError, match="revision conflict"):
        _delete_with_token(store, kind, record_id, read["revision_id"])
    assert _read_back(store, kind, record_id) is not None, (
        f"{kind}：拿着过期令牌的删除还是把新行删掉了 ⇒ SQL 没带守卫，或守卫没命中时没查行数"
    )

    _delete_with_token(store, kind, record_id, edited["revision_id"])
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
            _current_update(store, "relationship", relationship_id, notes="另一笔写改的一格")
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
    """回归 DEV-20260927-022：实体删除也必须带当前版本并在竞态时报告 skipped。

    旧实现没有令牌，作者在"读完候选之后、动手删之前"改过的实体仍会被删除；
    当前实现要求 `expected_revision_id`，并按下方窗口验证冲突会保留作者修改。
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

    # 窗口自己造：**候选快照读完那一刻**，另一笔作者写才落地 —— 同步手上那份实体的
    # `updated_at` 从此过期。注入点从旧的 `list_facts(entity_id=...)` 挪到 `list_entities`：
    # 可恢复删除（tombstone）那条路不再按 entity_id 去数事实，但它同样在读完快照之后才动手，
    # 所以这一幕没变，只是挂在了新的读上（`list_entities` 正是清场快照的读）。
    real_list_entities = StoryStateStore.list_entities
    fired = {"done": False}

    def list_then_race(self, *args, **kwargs):
        out = real_list_entities(self, *args, **kwargs)
        if not fired["done"] and any(str(row.get("id")) == entity_id for row in out):
            fired["done"] = True
            _current_update(store, "entity", entity_id, summary="作者同时改的一笔")
        return out

    monkeypatch.setattr(StoryStateStore, "list_entities", list_then_race)
    try:
        result = sync_story_rule_documents(notes, store)
    finally:
        monkeypatch.undo()

    assert fired["done"], "同步压根没读含这条实体的快照，注入点落在别处 ⇒ 这一条在空转"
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


def test_an_http_delete_requires_a_token_that_actually_moves(tmp_path, monkeypatch):
    """K02：两条 HTTP 删除入口**必须**带一枚服务端签发的 revision token。

    原来这一格钉的是现状（`test_the_http_relationship_delete_still_accepts_a_token_that_never_advances`）：
    带着永不前进的 `expected_revision_id` 来删 ⇒ 守卫答"匹配"，作者刚写进去的那格备注跟着行一起没了；
    干脆不送 ⇒ 也 200。裁之前之所以不敢动，是因为以为"必须带"会砸到前端；
    2026-09-27 量过代价才动手：`grep frontend/src` 里 `DELETE` 只有记忆那一族在用，
    **今天没有任何调用走这两条口** ⇒ 强制带令牌的对外契约变化代价为零（K08 做删除入口时按这一句送）。

    缺少 token 时返回 400，陈旧 token 返回 409 且行不变；当前 token 删除成功。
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
            "source_stamp": "doc:relationship-1",
        },
    )
    assert created.status_code == 200, created.text[:200]
    relationship_id = created.json()["id"]

    patched = client.patch(
        f"/api/story/relationships/{relationship_id}",
        json={
            "expected_revision_id": created.json()["revision_id"],
            "notes": "作者刚写进去的一格",
        },
    )
    assert patched.status_code == 200, patched.text[:200]
    after_write = patched.json()
    assert after_write["revision_id"] != created.json()["revision_id"]
    assert after_write["source_stamp"] == "doc:relationship-1"
    assert after_write["notes"] == "作者刚写进去的一格"
    token = after_write["revision_id"]

    def delete(body):
        return client.request("DELETE", f"/api/story/relationships/{relationship_id}", json=body)

    def relationship_from_list():
        response = client.get("/api/story/relationships", params={"entity_id": luna.json()["id"]})
        assert response.status_code == 200, response.text[:200]
        return next(
            (item for item in response.json()["relationships"] if item["id"] == relationship_id),
            None,
        )

    refused = delete({"confirm": True, "expected_revision_id": "rev-1"})
    assert refused.status_code == 409, f"陈旧 revision 竟然被接受：{refused.status_code} {refused.text[:200]}"
    assert refused.json()["detail"]["code"] == "revision_conflict"
    blind = delete({"confirm": True})
    assert blind.status_code == 400, f"不送令牌也照删（守卫等于不设防）：{blind.text[:200]}"
    stale = delete({"confirm": True, "expected_revision_id": created.json()["revision_id"]})
    assert stale.status_code == 409, f"过期 revision 没被拒：{stale.text[:200]}"
    still = relationship_from_list()
    assert still is not None and still["notes"] == "作者刚写进去的一格", (
        f"三次被拒的删除里那一行被动过了：{still}"
    )

    accepted = delete({"confirm": True, "expected_revision_id": token})
    assert accepted.status_code == 200, accepted.text[:200]
    assert relationship_from_list() is None

    entity_id = luna.json()["id"]
    entity_token = client.get(f"/api/story/entities/{entity_id}").json()["revision_id"]
    blind_entity = client.request(
        "DELETE", f"/api/story/entities/{entity_id}", json={"confirm": True}
    )
    assert blind_entity.status_code == 400, (
        f"实体那一支还允许不带令牌（与关系不同形）：{blind_entity.text[:200]}"
    )
    assert client.request(
        "DELETE",
        f"/api/story/entities/{entity_id}",
        json={"confirm": True, "expected_revision_id": entity_token},
    ).status_code == 200
    assert client.get(f"/api/story/entities/{entity_id}").status_code == 404
