"""0.6.0 P09 第 3 片（3a）+ P10：一次回合格到底交给哪个引擎。

这里只有**判据**，没有运行路径（写库由服务层做）。判据单独可测，是因为 §5.3 那五条要求
全都能翻成「给一个会话形状，要哪一个引擎 + 为什么」，而把它们散进服务层的 if 里，
下一条「不许失败后换引擎重跑」就会变成谁都能顺手改掉的一句话。

P10 之后本构建只有 Python core 一个模型循环，四条字面规则随之变成：

* 新会话走 Python core；带旧原文的会话先被要求**迁移**，迁成之后由 envelope 接手续跑。
* 迁不动的显式阻塞并给出原因：没有引擎可跑就不给引擎，把缺的审批当成没有是 §5.3 禁的那件事。
* 按会话绑定一个引擎：绑上之后判据不再改口，失败也不换 —— 换引擎重跑会把一次失败变成两次副作用。
  唯一的例外是「绑在已被移除的引擎上」：那不是一个可选的执行体，迁移成功后由 store 的审计门重绑。
* 读不动的 schema 版本是硬阻塞：保数据、显式阻塞，不做有损降级。
"""

from __future__ import annotations

import json

import pytest

from backend.agent_runtime.history import HISTORY_SCHEMA_VERSION, LEGACY_SOURCE_ENGINE, migrate_sessions
from backend.agent_runtime.selection import (
    SUPPORTED_HISTORY_SCHEMA_VERSIONS,
    decide_engine,
)
from backend.agent_store import AGENT_CORE_ENGINE, AgentConflict, AgentStore
from backend.story_state import StoryStateStore

LEGACY_HISTORY = [
    {
        "kind": "request",
        "instructions": "旧引擎系统提示",
        "parts": [{"part_kind": "user-prompt", "content": "写一句"}],
    },
    {
        "kind": "response",
        "parts": [{"part_kind": "text", "content": "写完"}],
        "usage": {"input_tokens": 3, "output_tokens": 1, "cost": None},
    },
]


def _journal(tmp_path, project_id="alpha") -> AgentStore:
    return AgentStore(StoryStateStore(tmp_path, project_id=project_id))


def _legacy_session(journal: AgentStore, *, history=LEGACY_HISTORY) -> str:
    """造一个「旧引擎跑过」的会话：engine 列留空，历史写进旧列。"""
    session = journal.create_session()
    turn = journal.create_turn(session["id"], request_id=f"legacy-{session['id'][:12]}", prompt="旧引擎的问题")
    journal.claim_attempt(turn["current_attempt_id"], worker_id="worker-legacy")
    with journal._connect() as connection:  # noqa: SLF001 - 直接写旧列，模拟旧库形状
        connection.execute(
            "UPDATE agent_v2_sessions SET message_history_json = ? WHERE id = ? AND project_id = ?",
            (json.dumps(history, ensure_ascii=False), session["id"], journal.project_id),
        )
    return str(session["id"])


def _envelope(journal: AgentStore, session_id: str, *, status: str, reason: str = "", schema_version: int | None = None):
    journal.save_history_envelope(
        session_id=session_id,
        schema_version=HISTORY_SCHEMA_VERSION if schema_version is None else schema_version,
        source_engine=LEGACY_SOURCE_ENGINE,
        engine_id=AGENT_CORE_ENGINE,
        status=status,
        reason=reason,
        payload={"messages": []},
    )


# --- 判据本身 ------------------------------------------------------------------


def test_a_brand_new_session_is_decided_to_the_python_core(tmp_path):
    journal = _journal(tmp_path)
    session = journal.create_session()

    decision = decide_engine(journal, str(session["id"]))

    assert decision.engine == AGENT_CORE_ENGINE
    assert decision.action == "run"
    assert decision.reason == "new_session"
    # 判据只说「该绑谁」，写库由调用方做：纯函数才能被反复问而不改变会话。
    assert decision.bind == AGENT_CORE_ENGINE
    assert journal.session_engine(str(session["id"])) == LEGACY_SOURCE_ENGINE, "decide 不许顺手改库"


def test_an_unmigrated_legacy_session_is_asked_to_migrate_before_any_engine_runs(tmp_path):
    """P10 起本构建只有一个模型循环：旧原文没迁之前，谁都不许跑。

    「先在旧引擎上跑着」这个选项随 PydanticAI 一起没了 —— 留着的只能是显式的「先迁移」，
    因为让判据回一个本构建不存在的引擎，等于把会话交给一个不存在的执行体。
    """
    journal = _journal(tmp_path)
    session_id = _legacy_session(journal)

    decision = decide_engine(journal, session_id)

    assert decision.action == "migrate"
    assert decision.engine is None, "迁移之前不给任何引擎：旧引擎已经不在这个构建里"
    assert decision.reason == "not_migrated"
    assert decision.bind is None, "迁移没成功之前不许绑定"
    assert decide_engine(journal, session_id).action == "migrate", "反复问不许改库"


def test_a_migrated_legacy_session_continues_on_the_python_core(tmp_path):
    """§5.3 的「旧库可安全续跑」：迁移成功之后，envelope 才是它接着跑要读的那份历史。"""
    journal = _journal(tmp_path)
    session_id = _legacy_session(journal)
    assert migrate_sessions(journal).migrated == 1

    decision = decide_engine(journal, session_id)

    assert decision.engine == AGENT_CORE_ENGINE
    assert decision.action == "run"
    assert decision.reason == "migrated"
    assert decision.bind == AGENT_CORE_ENGINE


def test_a_blocked_migration_blocks_the_session_instead_of_inventing_an_engine(tmp_path):
    """迁不动 = 显式阻塞，不是「找个引擎凑合」。

    0.6.0 P09 时这一格的答案是「留在旧通道里继续跑」；P10 把那个通道删了之后，唯一诚实的
    结果是停下来并说清楚原因。数据仍在库里可读（`timeline` 照旧），只是这一回合不跑 ——
    把缺的审批当成没有，正是 §5.3 禁的那种静默丢。
    """
    journal = _journal(tmp_path)
    session_id = _legacy_session(journal)
    _envelope(journal, session_id, status="blocked", reason="unknown_operation: call-1 处于 outcome_unknown")

    decision = decide_engine(journal, session_id)

    assert decision.action == "blocked"
    assert decision.engine is None, "没有引擎可跑就不给引擎"
    assert decision.reason == "migration_blocked"
    assert "outcome_unknown" in decision.detail, decision.detail
    assert decision.bind is None


# --- 引擎能力与绑定 ------------------------------------------------------------


def test_a_newer_schema_version_blocks_instead_of_reading_it_lossily(tmp_path):
    journal = _journal(tmp_path)
    session_id = _legacy_session(journal)
    newest = max(SUPPORTED_HISTORY_SCHEMA_VERSIONS) + 1
    _envelope(journal, session_id, status="migrated", schema_version=newest)

    decision = decide_engine(journal, session_id)

    assert decision.action == "blocked"
    assert decision.engine is None, "硬阻塞不给引擎：回退按能力校验，不做有损降级"
    assert decision.reason == "unsupported_schema_version"
    assert str(newest) in decision.detail


def test_a_bound_core_session_keeps_running_even_when_its_envelope_disagrees(tmp_path):
    """绑定优先于判据：一旦跑过就别再改口 —— 换引擎重跑是 §5.3 明令禁止的那件事。"""
    journal = _journal(tmp_path)
    session_id = _legacy_session(journal)
    journal.bind_session_engine(session_id, engine=AGENT_CORE_ENGINE)
    _envelope(journal, session_id, status="blocked", reason="unknown_operation: call-1 处于 outcome_unknown")

    decision = decide_engine(journal, session_id)

    assert decision.engine == AGENT_CORE_ENGINE
    assert decision.reason == "bound"
    assert decision.bind is None

    assert decide_engine(journal, session_id).engine == AGENT_CORE_ENGINE, "重复判定不许改口"


def test_a_session_bound_to_the_removed_engine_is_migrated_before_it_can_run(tmp_path):
    """0.6.0 期间绑在旧引擎上的会话：本构建没有那个引擎了，先迁再跑。

    绑定的意义是「失败别换引擎重跑」，不是「把会话锁死在一个已经不存在的执行体上」。
    迁移把历史变成 envelope 之后，重绑由 store 那扇审计过的门负责（见
    `test_rebinding_is_refused_until_the_migration_is_verified`），判据只负责说「先迁」。
    """
    journal = _journal(tmp_path)
    session_id = _legacy_session(journal)
    journal.bind_session_engine(session_id, engine=LEGACY_SOURCE_ENGINE)

    decision = decide_engine(journal, session_id)

    assert decision.action == "migrate"
    assert decision.engine is None
    assert decision.reason == "bound_to_removed_engine"
    assert LEGACY_SOURCE_ENGINE in decision.detail, decision.detail

    assert migrate_sessions(journal, only=session_id).migrated == 1
    after = decide_engine(journal, session_id)
    assert after.action == "migrate" and after.reason == "bound_to_removed_engine", "迁好了也要由重绑那一步说话"


def test_rebinding_is_refused_until_the_migration_is_verified(tmp_path):
    """写一次即锁的唯一例外：迁完并且 envelope 说了算，才允许把旧绑定换成 core。

    没有这道门，「重绑」就退化成随时换引擎 —— 而随时换引擎正是绑定要挡住的那件事。
    """
    journal = _journal(tmp_path)
    session_id = _legacy_session(journal)
    journal.bind_session_engine(session_id, engine=LEGACY_SOURCE_ENGINE)

    with pytest.raises(AgentConflict, match="没有已验证的迁移记录"):
        journal.rebind_session_engine_after_migration(
            session_id, from_engine=LEGACY_SOURCE_ENGINE, to_engine=AGENT_CORE_ENGINE
        )

    assert migrate_sessions(journal, only=session_id).migrated == 1
    journal.rebind_session_engine_after_migration(
        session_id, from_engine=LEGACY_SOURCE_ENGINE, to_engine=AGENT_CORE_ENGINE
    )

    assert journal.session_engine(session_id) == AGENT_CORE_ENGINE
    assert decide_engine(journal, session_id).engine == AGENT_CORE_ENGINE
    with pytest.raises(AgentConflict, match="已绑定"):
        journal.rebind_session_engine_after_migration(
            session_id, from_engine=LEGACY_SOURCE_ENGINE, to_engine=AGENT_CORE_ENGINE
        )


def test_rebinding_to_an_engine_this_build_cannot_run_is_refused_by_name(tmp_path):
    """`RUNNABLE_ENGINES` 那一格必须自己说话：拒绝的理由要指着目标引擎。

    迁完之后再绑回去（例如退回 `pydantic-ai`）在别的判据下也可能被拒，但那样作者看到的
    是「没有已验证的迁移记录」——一句与本意无关的话。这条用例钉的是「因为这个引擎在本构建
    里已经不存在而拒绝」，摘掉那一格就换成了别的理由。
    """
    journal = _journal(tmp_path)
    session_id = _legacy_session(journal)
    journal.bind_session_engine(session_id, engine=LEGACY_SOURCE_ENGINE)
    assert migrate_sessions(journal, only=session_id).migrated == 1
    journal.rebind_session_engine_after_migration(
        session_id, from_engine=LEGACY_SOURCE_ENGINE, to_engine=AGENT_CORE_ENGINE
    )

    with pytest.raises(AgentConflict, match="只能重绑到本构建能跑的引擎"):
        journal.rebind_session_engine_after_migration(
            session_id, from_engine=AGENT_CORE_ENGINE, to_engine=LEGACY_SOURCE_ENGINE
        )
    assert journal.session_engine(session_id) == AGENT_CORE_ENGINE, "被拒之后绑定不许已经改掉"


def test_a_newer_schema_blocks_a_bound_core_session_too(tmp_path):
    """绑定挡得住「换引擎」，挡不住「读不动」：这两件事必须分开。"""
    journal = _journal(tmp_path)
    session = journal.create_session()
    journal.bind_session_engine(str(session["id"]), engine=AGENT_CORE_ENGINE)
    _envelope(
        journal,
        str(session["id"]),
        status="migrated",
        schema_version=max(SUPPORTED_HISTORY_SCHEMA_VERSIONS) + 1,
    )

    decision = decide_engine(journal, str(session["id"]))

    assert decision.action == "blocked"
    assert decision.reason == "unsupported_schema_version"


# --- 边界：判据不给别的项目用 ---------------------------------------------------


def test_the_migrator_and_the_decider_use_one_ruler(tmp_path):
    """「有没有旧状态」只能有一把尺子：迁移器跳过它而判据当它是新会话，两边都自洽、合起来丢历史。"""
    journal = _journal(tmp_path)
    session_id = _legacy_session(journal, history=[])  # 旧历史是空的，但跑过一笔写
    turn_id = journal.migration_inputs(session_id)["turns"][0]["id"]
    attempt_id = journal.migration_inputs(session_id)["turns"][0]["current_attempt_id"]
    journal.create_operation(
        operation_id="op-legacy-write",
        turn_id=str(turn_id),
        attempt_id=str(attempt_id),
        tool_call_id="call-legacy",
        tool_name="write_file",
        args_hash="sha",
        status="applied",
    )

    assert migrate_sessions(journal).migrated == 1, "迁移器认它跑过旧引擎"
    decision = decide_engine(journal, session_id)
    assert decision.reason != "new_session", "判据不许把同一格当新会话"
    assert decision.reason == "migrated"


def test_deciding_writes_nothing(tmp_path):
    """判据是纯读：服务层会在每次派单前问它，问过一次就把会话绑走是它不该有的权力。"""
    journal = _journal(tmp_path)
    session_id = _legacy_session(journal)
    before = (journal.bound_engine(session_id), journal.load_history_envelope(session_id))

    for _ in range(3):
        decide_engine(journal, session_id)

    assert (journal.bound_engine(session_id), journal.load_history_envelope(session_id)) == before
    with journal._connect() as connection:  # noqa: SLF001
        rows = connection.execute("SELECT COUNT(*) FROM agent_v2_history_envelopes").fetchone()[0]
    assert rows == 0, "问过判据不该顺手留下一行迁移记录"


def test_another_projects_session_cannot_be_decided(tmp_path):
    journal = _journal(tmp_path, project_id="alpha")
    other = _journal(tmp_path, project_id="beta")
    foreign = other.create_session()

    with pytest.raises(KeyError, match="agent session not found"):
        decide_engine(journal, str(foreign["id"]))
