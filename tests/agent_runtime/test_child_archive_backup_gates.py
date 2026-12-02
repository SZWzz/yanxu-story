"""RB05 / RB-AC22：子归档、引用授权与结果元数据的**备份恢复与项目删除**。

新增的东西有三类，都不能只活在「当前这份库」里：

* `agent_v2_child_transcript_entries` / `_chunks`（RB01 的完整历史）；
* `agent_v2_child_artifact_grants`（RB02 的签发/授权）；
* 结果里的完成度/缺项/额度元数据（RB03）。

备份对账是**派生**的（`story_backup._snapshot_counts` 遍历 `sqlite_master` 里带 `project_id`
的 `agent_*` 表），所以这一组要证的正是「派生对账真的把这三样算进去了」：manifest 的计数里有
它们，恢复之后读得回来，项目删除之后不再存在。
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

from backend.agent_store import AgentStore
from backend.story_state import StoryStateStore

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from test_backup_restore_gates import (  # noqa: E402
    _manifest,
    _outside_vault_credentials,
    _project,
)
from test_project_deletion_gates import _create_project, client  # noqa: E402,F401

BACKUP_NEW_TABLES = (
    "agent_v2_child_transcript_entries",
    "agent_v2_child_transcript_chunks",
    "agent_v2_child_artifact_grants",
)


def _seed_child_archive(store: StoryStateStore) -> dict[str, str]:
    """搭一条「有归档、有签发、有结果元数据」的孩子记录。"""

    agent = AgentStore(store)
    session = agent.create_session(title="子归档备份")
    turn = agent.create_turn(session["id"], request_id="req-child-archive", prompt="核对年龄口径")
    attempt = agent.claim_attempt(turn["current_attempt_id"], worker_id="backup-test")
    assert attempt is not None
    child = agent.register_child_run(
        child_run_id="child-backup-1",
        parent_turn_id=turn["id"],
        parent_attempt_id=str(attempt["id"]),
        parent_run_id=str(attempt["run_id"]),
        parent_task_id=turn["id"],
        spawn_identity="spawn-backup-1",
        call_id="call-backup-1",
        instruction="核对年龄口径",
        profile="readonly-analysis",
        tools=("get_story_rules",),
        scope_fact={"scope": "author", "version": 1, "fingerprint": "fp-backup"},
    )
    claimed = agent.claim_child_attempt("child-backup-1", worker_id="child-worker", lease_seconds=120.0)
    assert claimed is not None
    attempt_id = str(claimed["attempt"]["attempt_id"])
    # 原文 + 孩子的签发记录（同一次事务里落）。
    stored = agent.put_tool_output(
        session_id=session["id"],
        content="超长原文".encode("utf-8") * 2000,
        source_call_id="call-read-1",
        source_tool_name="get_story_rules",
        child={
            "child_run_id": "child-backup-1",
            "attempt_id": attempt_id,
            "scope_fingerprint": "fp-backup",
        },
    )
    # 归档：一条 system + 一条 assistant（分块阈值之上，落进 chunks 表）。
    big = "结论" + "字" * 70_000
    agent.append_child_transcript_entries(
        "child-backup-1",
        attempt_id=attempt_id,
        worker_id="child-worker",
        lease_token=str(claimed["attempt"]["lease_token"]),
        entries=[
            {"entry_id": "child-e1", "message": {"role": "system", "content": "只读分析"}},
            {"entry_id": "child-e2", "message": {"role": "assistant", "content": big}},
        ],
    )
    agent.append_child_transcript_entries(
        "child-backup-1",
        attempt_id=attempt_id,
        worker_id="child-worker",
        lease_token=str(claimed["attempt"]["lease_token"]),
        entries=[],
        complete=True,
    )
    agent.complete_child_attempt(
        attempt_id,
        worker_id="child-worker",
        lease_token=str(claimed["attempt"]["lease_token"]),
        status="failed",
        error_code="usage_limit_exceeded",
        result={
            "findings": "部分结论：世界规则写「十七岁（入铺第五年）」",
            "sources": [],
            "completion": "partial",
            "stop_reason": "child_request_budget_exhausted",
            "unverified": ["资料读不到：ent-person"],
            "budget": {
                "unit": "model_requests",
                "requested": 3.0,
                "granted": 3.0,
                "charged": 3.0,
                "remaining": 0.0,
                "limited_by_cap": False,
                "finalization_used": True,
            },
        },
    )
    return {
        "session_id": session["id"],
        "child_run_id": "child-backup-1",
        "attempt_id": attempt_id,
        "artifact_id": str(stored["artifact_id"]),
        "turn_id": turn["id"],
    }


def test_the_child_archive_grant_and_result_survive_a_backup_and_restore(tmp_path, monkeypatch):
    _outside_vault_credentials(monkeypatch, tmp_path)
    store = _project(tmp_path, "child-archive-backup")
    seeded = _seed_child_archive(store)

    artifact = store.project_id  # 仅用于可读性：下面用真正的归档文件路径
    backup_path = tmp_path / "child-archive-backup.zip"
    from backend.story_backup import create_story_backup, restore_story_backup

    artifact_file = create_story_backup(store, tmp_path, backup_path)
    manifest = _manifest(artifact_file)
    # 1. 派生对账真的把三张新表算进去了（否则"恢复后少了两行"没人看得出来）。
    for table in BACKUP_NEW_TABLES:
        assert table in manifest["counted_tables"], table
        assert manifest["counts"][table] > 0, (table, manifest["counts"].get(table))

    restored_root = tmp_path / "child-archive-restored"
    restore_story_backup(artifact_file, restored_root, project_id="child-archive-backup")
    restored = StoryStateStore(restored_root, project_id="child-archive-backup")
    restored_agent = AgentStore(restored)

    archive = restored_agent.list_child_transcript_entries(
        seeded["child_run_id"], attempt_id=seeded["attempt_id"]
    )
    assert archive["complete"] is True, archive
    assert [item["role"] for item in archive["messages"]] == ["system", "assistant"]
    assert str(archive["messages"][1]["content"]).endswith("字" * 100), "恢复后分块正文的尾部丢了"
    assert archive["head_sha256"], archive

    scope = {
        "child_run_id": seeded["child_run_id"],
        "attempt_id": seeded["attempt_id"],
        "scope_fingerprint": "fp-backup",
    }
    from backend.agent_runtime.tool_output_store import AgentToolOutputStore

    restored_store = AgentToolOutputStore(
        restored_agent,
        session_id=seeded["session_id"],
        turn_id="",
        child=scope,
    )
    assert restored_store.get(seeded["artifact_id"]) is not None, "恢复后引用授权失效了"
    # 父任务的那一台 store 仍然读不到孩子的引用（授权没被恢复过程合并）。
    parent_store = AgentToolOutputStore(restored_agent, session_id=seeded["session_id"], turn_id="")
    assert parent_store.get(seeded["artifact_id"]) is None

    row = restored_agent.get_child_run(seeded["child_run_id"])
    assert row["result"]["completion"] == "partial"
    assert row["result"]["budget"]["granted"] == 3.0
    assert str(row["result"]["completion"]) not in {"complete", ""}


def test_deleting_the_project_removes_the_child_archive_and_grants(client):
    """AC22 的删除面：走**产品删除路径**（HTTP + 项目目录），三张新表一起清干净。

    为什么不能用 `store.delete_project()`：那是数据库层的第一步，只删故事库的行；Agent 库的行
    由 `agent_database.delete_agent_project_rows`（同样是**派生**枚举带 `project_id` 的表）在
    产品路径里删。直接掉用 store 那一层会留下 Agent 行 —— 这正是本用例第一版踩到的坑。
    """

    from backend import main

    project_id = "child-archive-delete"
    _create_project(client, project_id)
    vault_root = Path(main.config["storage"]["notes_dir"]).resolve()
    store = StoryStateStore(vault_root, project_id=project_id)
    seeded = _seed_child_archive(store)
    agent_path = Path(store.agent_db_path)
    assert agent_path.is_file()

    deleted = client.request(
        "DELETE", f"/api/story/projects/{project_id}", json={"confirm": True}
    )
    assert deleted.status_code == 200, deleted.text
    body = deleted.json()
    for table in BACKUP_NEW_TABLES:
        assert int((body.get("deleted_rows") or {}).get(table) or 0) > 0, (table, body.get("deleted_rows"))

    # 项目目录删掉之后，Agent 行不会以任何形式活下来（文件不在了就是最干净的证明）。
    if agent_path.exists():
        with sqlite3.connect(agent_path) as connection:
            for table in BACKUP_NEW_TABLES:
                rows = connection.execute(
                    "SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' AND name = ?",
                    (table,),
                ).fetchone()[0]
                if not rows:
                    continue
                count = connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
                assert int(count) == 0, f"项目删除之后 {table} 还留着 {count} 行"
    reopened = StoryStateStore(vault_root, project_id=project_id)
    assert AgentStore(reopened).get_child_run(seeded["child_run_id"]) is None
