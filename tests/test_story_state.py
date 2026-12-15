import sqlite3

import pytest

from backend.story_state import StoryStateError, StoryStateStore


def test_story_state_is_scoped_to_project_and_persists(tmp_path):
    alpha = StoryStateStore(tmp_path, project_id="alpha")
    project = alpha.get_project()
    assert project["id"] == "alpha"

    hero = alpha.create_entity(
        kind="character",
        name="Luna",
        summary="A cartographer who distrusts inherited maps.",
        aliases=["Lu"],
    )
    rival = alpha.create_entity(kind="organization", name="The Archive")
    relationship = alpha.create_relationship(
        source_entity_id=hero["id"],
        target_entity_id=rival["id"],
        relation_type="rival",
        evidence=[{"source": "chapter-1.md", "quote": "She burned the map."}],
    )

    reopened = StoryStateStore(tmp_path, project_id="alpha")
    assert reopened.list_entities()[0]["name"] == "Luna"
    assert reopened.list_relationships()[0]["id"] == relationship["id"]

    beta = StoryStateStore(tmp_path, project_id="beta")
    assert beta.list_entities() == []
    assert beta.list_relationships() == []


def test_story_state_initialization_owns_all_extension_tables(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    with store._connect() as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }

    assert {
        "story_audits",
        "story_findings",
        "story_waivers",
        "story_proposal_meta",
        "story_review_idempotency",
        "story_jobs",
        "story_job_events",
        "story_job_idempotency",
        "card_sets",
        "story_cards",
        "narrative_runs",
        "draft_candidates",
        "delivery_artifacts",
        "setting_candidates",
    } <= tables


def test_service_construction_does_not_run_schema_ddl(tmp_path, monkeypatch):
    from backend.story_jobs import DurableJobService
    from backend.story_narrative import NarrativeStore
    from backend.story_review import ReviewService

    store = StoryStateStore(tmp_path, project_id="alpha")
    statements = []
    connect = store._connect

    def tracked_connect():
        connection = connect()
        connection.set_trace_callback(statements.append)
        return connection

    monkeypatch.setattr(store, "_connect", tracked_connect)
    NarrativeStore(store)
    ReviewService(store)
    DurableJobService(store)

    ddl = [
        statement
        for statement in statements
        if statement.lstrip().upper().startswith(("CREATE", "ALTER", "DROP"))
    ]
    assert ddl == []


def test_list_entities_offset_continues_where_limit_stopped(tmp_path):
    """`offset` 是给"先判范围再截断"那条链往下走的那一格：翻页不许重、不许漏。

    排序键是 `lower(name), id`（稳定），所以第 2 页接的就是第 1 页断掉的地方。
    只给 offset 不给 limit 那一支，工具面走不到（工具总带 limit），但它是公开签名的一部分，
    而 SQLite 在那里必须写 `LIMIT -1` 才接得住 OFFSET —— 不钉就是没人核过的分支。
    """
    store = StoryStateStore(tmp_path, project_id="alpha")
    for name in ("Aster", "Bram", "Cael", "Dune"):
        store.create_entity(kind="character", name=name)

    every = [entity["name"] for entity in store.list_entities()]
    assert every == ["Aster", "Bram", "Cael", "Dune"]
    assert [entity["name"] for entity in store.list_entities(limit=2, offset=0)] == every[:2]
    assert [entity["name"] for entity in store.list_entities(limit=2, offset=2)] == every[2:]
    assert [entity["name"] for entity in store.list_entities(offset=3)] == ["Dune"]
    assert store.list_entities(offset=len(every)) == []

    with pytest.raises(StoryStateError, match="offset"):
        store.list_entities(offset=-1)


def test_relationship_rules_reject_unregistered_types_and_reverse_time(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    source = store.create_entity(kind="character", name="Luna")
    target = store.create_entity(kind="character", name="Mira")

    try:
        store.create_relationship(
            source_entity_id=source["id"],
            target_entity_id=target["id"],
            relation_type="invented_relation",
        )
    except ValueError as error:
        assert "unregistered" in str(error)
    else:
        raise AssertionError("unregistered relation type was accepted")

    try:
        store.create_relationship(
            source_entity_id=source["id"],
            target_entity_id=target["id"],
            relation_type="rival",
            valid_from="2030-01-02",
            valid_to="2030-01-01",
        )
    except ValueError as error:
        assert "valid_from" in str(error)
    else:
        raise AssertionError("reverse relationship time was accepted")


def test_ai_outputs_are_staged_as_proposals(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")

    proposal = store.create_proposal(
        kind="relationship_candidate",
        payload={"source": "Luna", "target": "The Archive", "type": "opposes"},
        source_revision="chapter-1:3",
    )

    assert proposal["status"] == "pending"
    assert store.list_proposals()[0]["payload"] == {
        "source": "Luna",
        "target": "The Archive",
        "type": "opposes",
    }

    try:
        store.create_proposal(kind="relationship_candidate", payload={"type": "friend"})
    except ValueError as error:
        assert "source_revision" in str(error)
    else:
        raise AssertionError("proposal without an input revision was accepted")


def test_entity_query_contract_and_relation_endpoint_rules(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    luna = store.create_entity(
        kind="character",
        name="顾宁",
        aliases=["Luna"],
        summary="灯塔地图的保管人",
    )
    archive = store.create_entity(kind="organization", name="灯塔会")

    options = store.list_entity_options(query="luna")
    assert options == [
        {
            "id": luna["id"],
            "project_id": "alpha",
            "kind": "character",
            "label": "顾宁",
            "aliases": ["Luna"],
            "definition": "灯塔地图的保管人",
            "status": "active",
            "matched_by": "alias",
        }
    ]

    member = store.create_relationship(
        source_entity_id=luna["id"],
        target_entity_id=archive["id"],
        relation_type="member_of",
    )
    assert member["source_entity_id"] == luna["id"]

    try:
        store.create_relationship(
            source_entity_id=archive["id"],
            target_entity_id=luna["id"],
            relation_type="romantic",
        )
    except ValueError as error:
        assert "endpoint kinds" in str(error)
    else:
        raise AssertionError("incompatible relationship endpoints were accepted")


def test_deterministic_diagnostics_report_missing_evidence(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    source = store.create_entity(kind="character", name="Luna")
    target = store.create_entity(kind="character", name="Mira")
    store.create_relationship(
        source_entity_id=source["id"],
        target_entity_id=target["id"],
        relation_type="friend",
    )

    diagnostics = store.list_diagnostics()
    assert diagnostics[0]["code"] == "insufficient_evidence"
    assert diagnostics[0]["severity"] == "info"
    assert diagnostics[0]["relationship_id"]


def test_relationship_update_is_revision_bound(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    source = store.create_entity(kind="character", name="Luna")
    target = store.create_entity(kind="character", name="Mira")
    relationship = store.create_relationship(
        source_entity_id=source["id"],
        target_entity_id=target["id"],
        relation_type="friend",
        source_stamp="settings:1",
    )

    original_revision = relationship["revision_id"]
    updated = store.update_relationship(
        relationship["id"],
        expected_revision_id=original_revision,
        status="ended",
        valid_to="2030-01-01",
        evidence=[{"source": "chapter-3.md", "quote": "They parted."}],
        source_stamp="settings:2",
    )
    assert updated["id"] == relationship["id"]
    assert updated["status"] == "ended"
    assert updated["revision_id"] != original_revision
    assert updated["source_stamp"] == "settings:2"
    assert updated["evidence"][0]["source"] == "chapter-3.md"

    try:
        store.update_relationship(
            relationship["id"],
            expected_revision_id=original_revision,
            status="active",
        )
    except ValueError as error:
        assert "revision conflict" in str(error)
    else:
        raise AssertionError("stale relationship update was accepted")


def test_relationship_evidence_is_structured_and_requires_a_source(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    source = store.create_entity(kind="character", name="Luna")
    target = store.create_entity(kind="character", name="Mira")

    relationship = store.create_relationship(
        source_entity_id=source["id"],
        target_entity_id=target["id"],
        relation_type="friend",
        evidence=[
            {
                "source": " chapter-1.md ",
                "locator": " paragraph:3 ",
                "quote": " They shared the map. ",
                "revision_id": " notes:7 ",
            }
        ],
    )
    assert relationship["evidence"] == [
        {
            "source": "chapter-1.md",
            "locator": "paragraph:3",
            "quote": "They shared the map.",
            "revision_id": "notes:7",
        }
    ]

    try:
        store.update_relationship(
            relationship["id"],
            expected_revision_id=relationship["revision_id"],
            evidence=[{"quote": "A source is missing."}],
        )
    except ValueError as error:
        assert "evidence source" in str(error)
    else:
        raise AssertionError("evidence without a source was accepted")


def test_story_commit_restore_creates_a_new_history_node(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    hero = store.create_entity(kind="character", name="Luna", summary="Before")
    first = store.create_commit(message="Initial story state")

    store.update_entity(hero["id"], expected_revision_id=hero["revision_id"], summary="After")
    store.create_entity(kind="place", name="The Archive")
    second = store.create_commit(message="Add the archive")

    restored = store.restore_commit(first["id"])
    assert restored["commit"]["message"] == f"Restore {first['id']}"
    assert restored["commit"]["parent_id"]
    assert store.get_entity(hero["id"])["summary"] == "Before"
    assert [entity["name"] for entity in store.list_entities()] == ["Luna"]
    assert {commit["id"] for commit in store.list_commits()} >= {
        first["id"],
        second["id"],
        restored["checkpoint"]["id"],
        restored["commit"]["id"],
    }


@pytest.mark.parametrize("corrupt_snapshot", ["{broken", "[]"])
def test_corrupt_story_commit_snapshot_is_rejected_before_restore_mutates_state(
    tmp_path, corrupt_snapshot
):
    store = StoryStateStore(tmp_path, project_id="alpha")
    hero = store.create_entity(kind="character", name="Luna", summary="Current")
    checkpoint = store.create_commit(message="Saved state")
    with store._connect() as connection:
        connection.execute(
            "UPDATE story_commits SET snapshot_json = ? WHERE id = ? AND project_id = ?",
            (corrupt_snapshot, checkpoint["id"], "alpha"),
        )

    before_commits = {row["id"] for row in store.list_commits()}
    with pytest.raises(StoryStateError, match="commit snapshot is corrupt"):
        store.restore_commit(checkpoint["id"])

    assert store.get_entity(hero["id"])["summary"] == "Current"
    assert {row["id"] for row in store.list_commits()} == before_commits


def test_entity_update_is_revision_bound(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    entity = store.create_entity(kind="character", name="Luna", summary="Before")
    updated = store.update_entity(
        entity["id"],
        expected_revision_id=entity["revision_id"],
        expected_updated_at=entity["updated_at"],
        summary="After",
    )
    assert updated["summary"] == "After"

    try:
        store.update_entity(
            entity["id"],
            expected_revision_id=entity["revision_id"],
            expected_updated_at=entity["updated_at"],
            summary="Stale write",
        )
    except ValueError as error:
        assert "revision conflict" in str(error)
    else:
        raise AssertionError("stale entity update was accepted")


def test_project_catalog_can_create_and_open_isolated_projects(tmp_path):
    default = StoryStateStore(tmp_path, project_id="default")
    alpha = default.create_project(
        project_id="alpha",
        name="Alpha story",
        description="A separate manuscript.",
    )
    assert alpha["id"] == "alpha"
    assert {project["id"] for project in default.list_projects()} == {"default", "alpha"}

    opened = StoryStateStore(tmp_path, project_id="alpha")
    assert opened.get_project()["name"] == "Alpha story"
    opened.create_entity(kind="character", name="Luna")
    assert StoryStateStore(tmp_path, project_id="default").list_entities() == []

    try:
        default.create_project(project_id="alpha", name="Duplicate")
    except ValueError as error:
        assert "already exists" in str(error)
    else:
        raise AssertionError("duplicate project was accepted")


def test_project_catalog_can_delete_named_project_without_touching_default(tmp_path):
    catalog = StoryStateStore(tmp_path, project_id="default")
    catalog.get_project()
    catalog.create_project(project_id="alpha", name="Alpha story")
    alpha = StoryStateStore(tmp_path, project_id="alpha")
    alpha.create_entity(kind="character", name="Luna")
    alpha.create_thread(title="Open thread")

    deleted = catalog.delete_project("alpha")

    assert deleted["id"] == "alpha"
    assert {project["id"] for project in catalog.list_projects()} == {"default"}
    assert not alpha.project_has_story_data("alpha")
    assert StoryStateStore(tmp_path, project_id="default").get_project()["id"] == "default"

    try:
        catalog.delete_project("default")
    except ValueError as error:
        assert "default project" in str(error)
    else:
        raise AssertionError("the default project was deleted")


def test_legacy_marker_only_marks_the_configured_implicit_project(tmp_path):
    state_dir = tmp_path / ".storyide"
    state_dir.mkdir()
    db_path = state_dir / "story.sqlite3"
    with sqlite3.connect(db_path) as connection:
        connection.executescript(
            """
            CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE projects (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            INSERT INTO projects (id, name, description, created_at, updated_at)
            VALUES ('alpha', 'Untitled Story', '', '2026-01-01', '2026-01-01');
            """
        )

    store = StoryStateStore(tmp_path, project_id="alpha")
    assert store.get_project()["is_implicit"] == 0


def test_story_commit_diff_compares_a_checkpoint_with_current_state(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    luna = store.create_entity(kind="character", name="Luna", summary="Before")
    base = store.create_commit(message="Initial story state")

    store.update_entity(luna["id"], expected_revision_id=luna["revision_id"], summary="After")
    store.create_entity(kind="place", name="The Archive")
    diff = store.diff_commit(base["id"])

    assert diff["base_commit_id"] == base["id"]
    assert diff["target_commit_id"] is None
    assert diff["entities"]["added"][0]["name"] == "The Archive"
    assert diff["entities"]["changed"][0]["before"]["summary"] == "Before"
    assert diff["entities"]["changed"][0]["after"]["summary"] == "After"


def test_a_store_call_closes_its_connection_instead_of_leaving_it_for_the_collector(tmp_path):
    """用完就关，不能等垃圾回收 —— Windows 不许改名"里面还有打开文件"的目录（POSIX 许）。

    备份恢复的发布那一步正是这么被挡住的：暂存库里还挂着三条没人引用、
    但也没被关闭的连接，`replace()` 当场 WinError 5（DEV-20260926-016）。
    """

    store = StoryStateStore(tmp_path, project_id="alpha")
    connection = store._connect()
    with connection:
        connection.execute("SELECT 1").fetchone()
    with pytest.raises(sqlite3.ProgrammingError):
        connection.execute("SELECT 1")


def test_an_inner_connection_does_not_close_the_transaction_it_borrowed(tmp_path):
    """事务里再取连接拿到的是代理：内层 `with` 退出只提交，不许把外层那扇门关了。"""

    store = StoryStateStore(tmp_path, project_id="alpha")
    store.get_project()
    with store.transaction() as outer:
        with store._connect() as inner:
            inner.execute("SELECT 1").fetchone()
        row = outer.execute("SELECT count(*) FROM projects").fetchone()
    assert row[0] == 1
def test_search_story_offset_continues_where_limit_stopped(tmp_path):
    """检索列的 `offset`：命中列是确定顺序（四张表各按各的排序键拼），翻页不重不漏。"""
    store = StoryStateStore(tmp_path, project_id="alpha")
    hero = store.create_entity(kind="character", name="顾宁")["id"]
    for index in range(4):
        store.create_fact(
            subject_entity_id=hero,
            predicate="holds",
            object_value=f"灯座编号{index}",
            status="active",
        )

    every = [row["id"] for row in store.search_story("灯座", limit=200)]
    assert len(every) == 4, f"夹具：四条命中没都出来（{every}）"
    assert [row["id"] for row in store.search_story("灯座", limit=2, offset=0)] == every[:2]
    assert [row["id"] for row in store.search_story("灯座", limit=2, offset=2)] == every[2:]
    assert [row["id"] for row in store.search_story("灯座", limit=1, offset=1)] == every[1:2]
    assert store.search_story("灯座", limit=2, offset=len(every)) == []

    with pytest.raises(StoryStateError, match="offset"):
        store.search_story("灯座", offset=-1)


def test_relationship_validation_facade_delegates_to_domain_module(tmp_path, monkeypatch):
    from importlib import import_module, util

    spec = util.find_spec("backend.story_relationship_validation")
    assert spec is not None, "relationship invariants need a dedicated validation module"
    validator = import_module("backend.story_relationship_validation")
    assert callable(validator.validate_relationship_values)
    import backend.story_state as story_state

    store = StoryStateStore(tmp_path, project_id="alpha")
    expected = ("validated",)
    calls = []

    def validate(received_store, **values):
        calls.append((received_store, values))
        return expected

    monkeypatch.setattr(
        story_state.story_relationship_validation,
        "validate_relationship_values",
        validate,
    )
    values = {
        "source_entity_id": "source",
        "target_entity_id": "target",
        "relation_type": "friend",
        "direction": None,
        "evidence": None,
        "status": "active",
        "valid_from": None,
        "valid_to": None,
        "visibility": "public",
        "source": "author",
        "confidence": "confirmed",
        "revision_id": None,
        "notes": "",
        "source_stamp": None,
        "metadata": None,
        "allow_inactive_relation_type": False,
    }
    assert store._validate_relationship_values(**values) == expected
    assert calls == [(store, values)]


def test_diagnostics_report_a_marker_whose_record_was_deleted(tmp_path):
    """正文里指向已删除记录的标记，要在诊断里报出来。

    2026-12-08 在真实 vault 上实测：`data/关系.md` 有一处
    `<!-- storyide:fact:fact_3859… -->`，指向的 fact 已被删除，后面紧跟的
    「### 顾宁修为境界炼气三层」因此不再进模型上下文 —— 而作者看不到任何提示。

    读路径已经容忍（`filter_records_for_scope` 把悬空引用按判不动处理），
    但"容忍"不等于"没问题"：作者以为那段设定还在生效。这一条要求诊断把它报出来，
    让问题可见，而不是静默失效。
    """

    store = StoryStateStore(tmp_path, project_id="alpha")
    notes = tmp_path / "notes"
    (notes / "章节").mkdir(parents=True)
    wen = store.create_entity(kind="character", name="顾宁")["id"]
    fact = store.create_fact(subject_entity_id=wen, predicate="realm", object_value="炼气三层")
    chapter = store.create_chapter(note_path="章节/第1章.md", title="第1章", status="drafting")
    body = (
        "正文一段。\n"
        f"<!-- storyide:fact:{fact['id']} -->\n"
        "### 顾宁修为境界炼气三层\n"
        "- 主体：顾宁\n"
    )
    (notes / "章节" / "第1章.md").write_text(body, encoding="utf-8")
    store.update_chapter(
        chapter["id"],
        content_hash="sha256:deadbeef",
        content_length=len(body),
        content=body,
    )
    store.delete_fact(fact["id"], expected_revision_id=store.get_fact(fact["id"])["revision_id"])

    diagnostics = store.list_diagnostics(notes_root=notes)
    dangling = [item for item in diagnostics if item["code"] == "dangling_marker"]
    assert dangling, f"悬空标记没有被报出来；实际诊断：{[item['code'] for item in diagnostics]}"
    assert dangling[0]["severity"] == "warning"
    assert dangling[0]["record_type"] == "fact"
    assert dangling[0]["record_id"] == fact["id"]
    assert dangling[0]["path"] == "章节/第1章.md"
