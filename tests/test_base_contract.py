from pathlib import Path

import pytest
import sqlite3

from backend.project_context import ProjectContext, ProjectContextRegistry
from backend.story_state import StoryStateError, StoryStateStore


def test_project_context_is_the_current_backend_boundary(tmp_path):
    registry = ProjectContextRegistry(default_project_id="default")

    default = registry.get(tmp_path, "default")
    alpha = registry.get(tmp_path, "alpha")
    again = registry.get(tmp_path, "alpha")

    assert isinstance(default, ProjectContext)
    assert alpha is again
    assert default.vault_root == Path(tmp_path).resolve()
    assert default.notes_root == Path(tmp_path).resolve()
    assert alpha.notes_root == Path(tmp_path).resolve() / ".storyide" / "projects" / "alpha" / "notes"
    assert alpha.story_store is again.story_store
    assert alpha.story_store.project_id == "alpha"


def test_project_context_owns_the_three_database_paths(tmp_path):
    context = ProjectContext(tmp_path, "alpha")
    other_project = ProjectContext(tmp_path, "beta")
    state_dir = tmp_path.resolve() / ".storyide"

    assert context.story_db_path == state_dir / "story.sqlite3"
    assert context.agent_db_path == state_dir / "agent.sqlite3"
    assert context.knowledge_db_path == state_dir / "knowledge.sqlite3"
    assert len({context.story_db_path, context.agent_db_path, context.knowledge_db_path}) == 3
    assert (
        other_project.story_db_path,
        other_project.agent_db_path,
        other_project.knowledge_db_path,
    ) == (context.story_db_path, context.agent_db_path, context.knowledge_db_path)


def test_story_state_exposes_schema_migration_and_safe_backup(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.create_entity(kind="character", name="顾宁")

    info = store.schema_info()
    assert info["schema_name"] == "storyide-story-state"
    # 2026-11-25 快照更新：`STORY_SCHEMA_VERSION` 已到 11（新增了交付、字数目标等表）。
    # 2026-11-29：`chapter_revisions` 加 `content` 列，版本 11 → 12。
    # 2026-12-23：项目级通知收件箱（已读/移除状态），版本 12 → 13。
    # 2026-12-30：剧情编排稿、来源和确认状态，版本 13 → 14。
    # 15 增加按版本保存的剧情图审查任务。
    # 16 迁移已采用的角色声音卡，防止旧客户端继续写入全书蓝图。
    assert info["schema_version"] == 16
    assert info["project_id"] == "alpha"

    report = store.dry_run_migration()
    assert report["status"] == "up_to_date"
    assert report["current_version"] == report["target_version"] == 16
    assert report["project_id"] == "alpha"

    backup = store.backup_to(tmp_path / "backups" / "story.sqlite3")
    assert backup["schema_version"] == 16
    assert Path(backup["path"]).exists()
    assert Path(backup["path"]).read_bytes()


# --- K02 迁移代次：一座形状落后的库，现役码带不带得上来；预检面问得出问不出 ---

# K03 那批新表 + 两个更晚才加的列 + 一次性的 marker 行 = "这座库是旧码造的"的最小形状差。
GENERATION_TABLES = (
    "story_positions",
    "story_position_edges",
    "relationship_episodes",
    "story_events",
    "story_thread_nodes",
    "story_cognitions",
    "story_disclosures",
    # AM04 把 story schema 推到 v3：这三张作者偏好表也属于“旧库没有、现役码要补回来”的形状差。
    "story_material_preferences",
    "story_material_preference_order",
    "story_material_tags",
    # AM10 把 story schema 推到 v4：类型目录与绑定也是“旧库没有、现役码要补回来”的形状差。
    "story_material_types",
    "story_material_bindings",
    # AM11 把 story schema 推到 v5：扩展字段四表同样是“旧库没有、现役码要补回来”的形状差。
    "story_material_fields",
    "story_material_options",
    "story_material_field_bindings",
    "story_material_values",
    # AM18 把 story schema 推到 v6：模板表也是“旧库没有、现役码要补回来”的形状差。
    "story_material_templates",
    # AM20 把 story schema 推到 v7：操作回执表同样要能从旧库补回来。
    "story_material_operations",
)
GENERATION_COLUMNS = {"relationships": ("visibility", "direction")}
LEGACY_MARKER = "legacy_default_project_marked"


def _shape(store: StoryStateStore) -> dict:
    """整座库的形状：表→列、索引、每张表的行数、`schema_meta` 全部键。"""

    connection = sqlite3.connect(store.db_path)
    try:
        tables = {
            str(row[0]): sorted(str(column[1]) for column in connection.execute(
                f'PRAGMA table_info("{row[0]}")'
            ))
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
            )
        }
        indexes = sorted(
            str(row[0])
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index' AND name NOT LIKE 'sqlite_%'"
            )
        )
        counts = {
            name: int(connection.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0])
            for name in tables
            if name != "schema_meta"
        }
        meta = {str(row[0]): str(row[1]) for row in connection.execute("SELECT key, value FROM schema_meta")}
    finally:
        # sqlite3 的 `with` 只提交不关闭：这里必须显式关，否则 Windows 上这座临时库删不掉
        connection.close()
    return {"tables": tables, "indexes": indexes, "counts": counts, "meta": meta}


def _novel(store: StoryStateStore) -> dict:
    shen = store.create_entity(kind="character", name="示例人物")["id"]
    ahe = store.create_entity(kind="character", name="示例人物乙")["id"]
    store.create_fact(
        subject_entity_id=shen, predicate="holds", object_value="旧账本", status="active"
    )
    store.create_relationship(
        source_entity_id=shen, target_entity_id=ahe, relation_type="informant_of", status="active"
    )
    store.create_chapter(
        note_path="章节/0001.md", title="第1章 灯灭", status="drafting", pov_entity_id=shen
    )
    return {"shen": shen, "ahe": ahe}


def _demote_to_old_shape(store: StoryStateStore) -> None:
    """把一座现形状的库**削回旧形状**：这是形状等价，不是真旧码产物。

    真旧码造出的库由 `scripts/p10_legacy_vault_proof.py` 跨树量（要一份旧提交的工作树）。
    """

    connection = sqlite3.connect(store.db_path)
    try:
        with connection:
            for table in GENERATION_TABLES:
                connection.execute(f'DROP TABLE IF EXISTS "{table}"')
            for table, columns in GENERATION_COLUMNS.items():
                existing = {str(row[1]) for row in connection.execute(f'PRAGMA table_info("{table}")')}
                for column in columns:
                    if column in existing:
                        connection.execute(f'ALTER TABLE "{table}" DROP COLUMN "{column}"')
            connection.execute("DELETE FROM schema_meta WHERE key = ?", (LEGACY_MARKER,))
    finally:
        connection.close()


def test_an_old_shaped_vault_comes_forward_without_losing_a_row(tmp_path):
    """旧库能被发现并带到现形状，且原有的行一条都不许丢。

    这是 K02「旧库迁移证明」那句的正向读数：schema v1 的旧库由当前代码增量升级到 v2，
    前进兼容全靠每次开库跑一遍幂等加列/建表/marker —— 所以"能迁移"这件事只能问出来，
    不能从"版本号相等"推出来。
    """
    store = StoryStateStore(tmp_path, project_id="alpha")
    _novel(store)
    before = _shape(store)
    assert "story_cognitions" in before["tables"], "夹具：这座库本来就该有新表"

    _demote_to_old_shape(store)
    old = _shape(store)
    assert not set(GENERATION_TABLES) & set(old["tables"]), "削形状没削掉表，后面那句就只是在量现成的库"
    assert "visibility" not in old["tables"]["relationships"]

    reopened = StoryStateStore(tmp_path, project_id="alpha")
    after = _shape(reopened)

    assert set(GENERATION_TABLES) <= set(after["tables"]), "旧库开一次没被带到现形状"
    assert "visibility" in after["tables"]["relationships"], "后加的列没补回来"
    for table in ("projects", "entities", "facts", "relationships", "chapters"):
        assert after["counts"][table] == before["counts"][table], f"迁移把 {table} 的行弄丢了"
    assert after["counts"]["relationship_episodes"] == after["counts"]["relationships"], (
        "K03 §6 的无时点 episode 要么没补，要么补重了"
    )
    assert LEGACY_MARKER in after["meta"]


def test_opening_the_same_vault_again_changes_nothing(tmp_path):
    """迁移是每次开库都跑的，所以它必须**收敛**：第二次开一行都不该再改。"""

    store = StoryStateStore(tmp_path, project_id="alpha")
    _novel(store)
    _demote_to_old_shape(store)

    once = _shape(StoryStateStore(tmp_path, project_id="alpha"))
    twice = _shape(StoryStateStore(tmp_path, project_id="alpha"))

    assert once == twice, f"重复开库仍在改库：行数差 {sorted(k for k in once['counts'] if once['counts'][k] != twice['counts'][k])}"


def test_a_vault_newer_than_the_code_refuses_to_open(tmp_path):
    """库比代码新时要**拒开**，不许"看懂多少算多少"地半迁移。"""

    store = StoryStateStore(tmp_path, project_id="alpha")
    connection = sqlite3.connect(store.db_path)
    try:
        with connection:
            connection.execute("UPDATE schema_meta SET value = '99' WHERE key = 'schema_version'")
    finally:
        connection.close()

    with pytest.raises(StoryStateError, match="unsupported story state schema version"):
        StoryStateStore(tmp_path, project_id="alpha")


def test_the_schema_probe_reports_pending_work_without_touching_the_vault(tmp_path):
    """预检面必须能在**没开库**的时候问出"这一趟会改什么"。

    原来的 `dry_run_migration` 只能在构造函数之后问，而构造函数已经把迁移跑完了 ⇒ 它任何时刻
    都只能回 `up_to_date`；比的又是那个自 0.3.0 起没动过的整数 —— 这句"不用迁移"不是量出来的。
    副本法：拿真迁移在临时副本上跑一遍，再把形状差回来报，所以它不需要有人加一步迁移时记得改清单。
    """

    store = StoryStateStore(tmp_path, project_id="alpha")
    _novel(store)
    _demote_to_old_shape(store)
    untouched = _shape(store)

    report = StoryStateStore.probe_schema(tmp_path, project_id="alpha")

    assert report["status"] == "upgrade_required", f"落后于代码的库被报成不用迁移：{report}"
    assert "create_table:story_cognitions" in report["pending"]
    assert "create_table:relationship_episodes" in report["pending"]
    assert "add_column:relationships.visibility" in report["pending"]
    assert any(item.startswith("backfill_rows:relationship_episodes") for item in report["pending"]), (
        "K03 那条 episode 补写没被报出来：预检只报了表与列，读起来仍像'只缺几张空表'"
    )
    assert _shape(store) == untouched, "预检把用户的库改了 —— 它承诺的是只读"

    migrated = _shape(StoryStateStore(tmp_path, project_id="alpha"))
    settled = StoryStateStore.probe_schema(tmp_path, project_id="alpha")
    assert settled["status"] == "up_to_date" and settled["pending"] == []
    assert _shape(store) == migrated, "预检之后真开库，形状却又变了（预检与真迁移不是同一条路）"
