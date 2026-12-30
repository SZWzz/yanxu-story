"""YMC01：项目级 MCP grant（`agent_v2_mcp_bindings`）。

项目 grant 回答的是「这个项目允许用这个外部服务的哪几个工具、效果是什么」，
它**不是** operation 账本，也不是服务配置。锁四件事：

* A/B 两个项目在同一个 vault/agent.sqlite3 里互不可见；
* 写入用 ``expected_revision`` CAS，旧 revision 的写被拒且不改行；
* 效果必须由宿主显式声明（远端 hints/描述不参与），未知效果直接拒绝；
* 服务被删除时 grant 被撤权（enabled=0 + revision 前进），历史行不删除。
"""

from __future__ import annotations

import sqlite3

import pytest

from backend import mcp_grants
from backend.story_state import StoryStateStore

BINDING = {
    "remote_name": "read_file",
    "effects": ["read"],
    "execution_mode": "parallel",
    "policy_revision": "1",
}


def _stores(tmp_path):
    alpha = StoryStateStore(tmp_path / "vault", project_id="alpha")
    alpha.get_project()
    beta = StoryStateStore(tmp_path / "vault", project_id="beta")
    beta.get_project()
    return alpha, beta


def test_grants_are_isolated_between_projects(tmp_path) -> None:
    alpha, beta = _stores(tmp_path)

    grant = mcp_grants.put_project_grant(
        alpha,
        "alpha",
        "files",
        expected_revision=0,
        enabled=True,
        bindings=[BINDING],
    )

    assert grant.revision == 1
    assert grant.enabled is True
    assert [item["remote_name"] for item in grant.bindings] == ["read_file"]
    assert mcp_grants.get_project_grant(alpha, "alpha", "files") is not None
    assert mcp_grants.get_project_grant(beta, "beta", "files") is None
    assert mcp_grants.list_project_grants(beta, "beta") == ()


def test_a_stale_grant_revision_is_refused_without_touching_the_row(tmp_path) -> None:
    alpha, _beta = _stores(tmp_path)
    mcp_grants.put_project_grant(
        alpha, "alpha", "files", expected_revision=0, enabled=True, bindings=[BINDING]
    )

    with pytest.raises(mcp_grants.McpGrantError):
        mcp_grants.put_project_grant(
            alpha, "alpha", "files", expected_revision=0, enabled=False, bindings=[]
        )

    current = mcp_grants.get_project_grant(alpha, "alpha", "files")
    assert current.revision == 1
    assert current.enabled is True
    assert [item["remote_name"] for item in current.bindings] == ["read_file"]


def test_a_valid_grant_update_advances_the_revision(tmp_path) -> None:
    alpha, _beta = _stores(tmp_path)
    mcp_grants.put_project_grant(
        alpha, "alpha", "files", expected_revision=0, enabled=True, bindings=[BINDING]
    )

    updated = mcp_grants.put_project_grant(
        alpha,
        "alpha",
        "files",
        expected_revision=1,
        enabled=True,
        bindings=[BINDING, {**BINDING, "remote_name": "write_note", "effects": ["write"], "execution_mode": "sequential"}],
    )

    assert updated.revision == 2
    assert {item["remote_name"] for item in updated.bindings} == {"read_file", "write_note"}


@pytest.mark.parametrize(
    "bindings",
    [
        [{"remote_name": "x"}],                       # 没有效果声明
        [{"remote_name": "x", "effects": []}],         # 空效果
        [{"remote_name": "", "effects": ["read"]}],    # 没有远端名
        [{"remote_name": "x", "effects": ["admin"]}],  # 未知效果
        [{"remote_name": "x", "effects": ["read"], "idempotency": "keyed"}],
        [{"remote_name": "x", "effects": ["read"], "execution_mode": "whenever"}],
        [{"remote_name": "x", "effects": ["read"], "hints": {"readOnlyHint": True}}],
    ],
)
def test_bindings_without_explicit_host_effects_are_refused(tmp_path, bindings) -> None:
    alpha, _beta = _stores(tmp_path)

    with pytest.raises(mcp_grants.McpGrantError):
        mcp_grants.put_project_grant(
            alpha, "alpha", "files", expected_revision=0, enabled=True, bindings=bindings
        )

    assert mcp_grants.get_project_grant(alpha, "alpha", "files") is None


def test_deleting_a_server_revokes_the_grant_without_erasing_it(tmp_path) -> None:
    alpha, beta = _stores(tmp_path)
    mcp_grants.put_project_grant(
        alpha, "alpha", "files", expected_revision=0, enabled=True, bindings=[BINDING]
    )
    mcp_grants.put_project_grant(
        beta, "beta", "files", expected_revision=0, enabled=True, bindings=[BINDING]
    )

    revoked = mcp_grants.revoke_project_grants_for_server(alpha, "files")

    assert revoked == 1
    current = mcp_grants.get_project_grant(alpha, "alpha", "files")
    assert current.enabled is False
    assert current.revision == 2
    assert [item["remote_name"] for item in current.bindings] == ["read_file"], "历史绑定保留，只撤权"
    assert mcp_grants.get_project_grant(beta, "beta", "files").enabled is True


def test_the_new_table_is_additive_and_idempotent(tmp_path) -> None:
    """打开两次不得重建表/丢行；表名与列名是迁移合同的一部分。"""

    alpha, _beta = _stores(tmp_path)
    mcp_grants.put_project_grant(
        alpha, "alpha", "files", expected_revision=0, enabled=True, bindings=[BINDING]
    )

    reopened = StoryStateStore(tmp_path / "vault", project_id="alpha")
    current = mcp_grants.get_project_grant(reopened, "alpha", "files")
    assert current is not None and current.revision == 1

    connection = sqlite3.connect(reopened.agent_db_path)
    try:
        columns = {
            str(row[1])
            for row in connection.execute('PRAGMA table_info("agent_v2_mcp_bindings")')
        }
    finally:
        connection.close()
    assert {
        "project_id",
        "server_id",
        "enabled",
        "revision",
        "policy_revision",
        "bindings_json",
        "created_at",
        "updated_at",
    } <= columns


def test_an_existing_database_at_the_previous_version_is_upgraded_in_place(tmp_path) -> None:
    """把库退回 v32（删表+改版本）再打开：迁移必须把它补回来，且不丢别的数据。"""

    from backend.agent_store import AgentStore
    from backend.schema_versions import AGENT_MCP_BINDING_SCHEMA_VERSION
    from backend.schema_versions import AGENT_SCHEMA_VERSION

    assert AGENT_MCP_BINDING_SCHEMA_VERSION <= AGENT_SCHEMA_VERSION
    alpha, _beta = _stores(tmp_path)
    session = AgentStore(alpha).create_session()
    connection = sqlite3.connect(alpha.agent_db_path)
    try:
        connection.execute("DROP TABLE agent_v2_mcp_bindings")
        connection.execute(
            "UPDATE agent_v2_schema_meta SET schema_version = ? WHERE id = 1",
            (AGENT_MCP_BINDING_SCHEMA_VERSION - 1,),
        )
        connection.commit()
    finally:
        connection.close()

    migrated = StoryStateStore(tmp_path / "vault", project_id="alpha")
    # 迁移的真实入口是 AgentStore（`StoryStateStore._agent_connect` 就是经它打开）；
    # 只构造 StoryStateStore 不会跑 schema 版本链，那样测的是探针自己没开门。
    from backend.agent_store import AgentStore

    AgentStore(migrated)

    table = sqlite3.connect(migrated.agent_db_path)
    try:
        exists = table.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='agent_v2_mcp_bindings'"
        ).fetchone()
        version = table.execute(
            "SELECT schema_version FROM agent_v2_schema_meta WHERE id = 1"
        ).fetchone()
    finally:
        table.close()
    assert exists is not None
    assert int(version[0]) == AGENT_SCHEMA_VERSION
    assert AgentStore(migrated).get_session(session["id"])["id"] == session["id"], "迁移不得丢既有会话"
