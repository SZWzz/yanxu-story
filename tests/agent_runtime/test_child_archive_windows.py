"""RB01：子归档的真实进程退出证据与旧数据迁移（AC17 / AC21）。

两条只在**独立进程**里成立的判据：

* 孩子跑到一半进程就消失（`os._exit`，不是抛异常）之后，新进程必须能从子归档看出「已保存到
  哪一步」——head 与实际条数一致、完整性状态是「还没定」，而不是一份自称完整的历史；
* 旧库里只有被 48K 裁过的 `history_json`、没有归档的 attempt，迁移后必须如实标成
  `legacy_incomplete`，且**不**补造、不重写预览、不被读成完整历史。

子进程一律经 `tests/child_process.py`（唯一允许用 `sys.executable` 的入口），文件 I/O 显式 UTF-8。
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

from backend.agent_store import AgentStore
from backend.agent_store_schema import initialize_agent_schema
from backend.story_state import StoryStateStore

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from child_process import run_python_child  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]


def _seed(tmp_path: Path) -> str:
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    return story.create_entity(kind="character", name="林默", summary="守塔人")["id"]


def _script(tmp_path: Path, mode: str, entity_id: str, *extra: str):
    return run_python_child(
        [
            "-m", "tests.agent_runtime.child_fault_script",
            "--mode", mode,
            "--vault", str(tmp_path / "vault"),
            "--notes", str(tmp_path / "notes"),
            "--entity", entity_id,
            *extra,
        ],
        cwd=REPO_ROOT,
        timeout=120,
    )


def test_an_os_exit_mid_run_leaves_an_honest_archive_head(tmp_path):
    """AC17：进程消失后，新进程从归档就能判断保存到哪一步。"""

    entity_id = _seed(tmp_path)
    result = _script(tmp_path, "archive_mid_run", entity_id)
    assert result.returncode == 9, (result.returncode, result.stdout, result.stderr)

    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    journal = AgentStore(story)
    runs = journal.list_child_runs(_latest_turn_id(journal))
    assert len(runs) == 1, runs
    child_run_id = str(runs[0]["child_run_id"])
    attempt = journal.list_child_attempts(child_run_id)[-1]

    # 第一轮（system + user + assistant(toolCall) + toolResult）已经落盘。
    archive = journal.list_child_transcript_entries(child_run_id, attempt_id=str(attempt["attempt_id"]))
    assert archive["entry_count"] >= 4, archive
    assert archive["head_sha256"], "head 指纹没落盘，新进程无法判断保存到哪一步"
    assert archive["committed_sequence"] == archive["entry_count"]
    roles = [str(item.get("role") or "") for item in archive["messages"]]
    assert roles[0] == "system" and "toolResult" in roles, roles
    # 没跑完就不许自称完整 —— 这正是「终态说完整」必须晚于消息落盘的那条纪律的可见部分。
    assert archive["complete"] is False, archive
    assert str(attempt.get("archive_head_sha256") or ""), attempt
    assert int(attempt.get("archive_entry_count") or 0) >= 4, attempt


def _latest_turn_id(journal: AgentStore) -> str:
    with journal._connect() as connection:  # noqa: SLF001 - 测试夹具与 store 共用连接
        row = connection.execute(
            "SELECT id FROM agent_v2_turns WHERE project_id = ? ORDER BY created_at DESC, id DESC LIMIT 1",
            (journal.project_id,),
        ).fetchone()
    return str(row[0]) if row is not None else ""


def test_a_legacy_truncated_attempt_is_marked_incomplete_not_rewritten(tmp_path):
    """AC21：旧 attempt 只有被裁过的 history_json 时，迁移标不完整且不改写它。"""

    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    journal = AgentStore(story)
    session = journal.create_session(authorization_mode="auto")
    turn = journal.create_turn(session["id"], request_id="legacy-archive", prompt="旧数据")
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert attempt is not None
    _row, _created = journal.register_child_run(
        child_run_id="child-legacy-1",
        parent_turn_id=turn["id"],
        parent_attempt_id=str(attempt["id"]),
        parent_run_id=str(attempt["run_id"]),
        parent_task_id=turn["id"],
        spawn_identity="spawn-legacy-1",
        call_id="call-legacy-1",
        instruction="旧历史",
        profile="readonly-analysis",
        tools=("get_story_fact",),
    )
    claimed = journal.claim_child_attempt("child-legacy-1", worker_id="worker-1", lease_seconds=60.0)
    assert claimed is not None
    attempt_id = str(claimed["attempt"]["attempt_id"])
    legacy_history = [
        {"role": "toolResult", "tool_name": "get_story_fact", "content": [{"type": "text", "text": "x" * 4000}]}
        for _ in range(30)
    ]
    journal.record_child_attempt_checkpoint(
        attempt_id,
        worker_id="worker-1",
        lease_token=str(claimed["attempt"]["lease_token"]),
        history=legacy_history,
    )
    journal.complete_child_attempt(
        attempt_id,
        worker_id="worker-1",
        lease_token=str(claimed["attempt"]["lease_token"]),
        status="failed",
        error_code="usage_limit_exceeded",
        result={"findings": "只有一部分", "sources": []},
    )
    # 造出「旧库」的形状：归档列存在但为空（第 32 版之前写的行），预览被裁过。
    with journal._connect() as connection:  # noqa: SLF001
        connection.execute(
            """UPDATE agent_v2_child_attempts SET archive_head_revision = 0,
               archive_committed_sequence = 0, archive_head_sha256 = '',
               archive_entry_count = 0, archive_complete = 1, archive_incomplete_reason = ''
               WHERE project_id = ? AND attempt_id = ?""",
            (journal.project_id, attempt_id),
        )
        connection.execute(
            "UPDATE agent_v2_schema_meta SET schema_version = 31 WHERE id = 1",
        )
        connection.commit()
    before_preview = _attempt_row(tmp_path, attempt_id)["history_json"]
    before_truncated = int(_attempt_row(tmp_path, attempt_id)["history_preview_truncated"] or 0)
    assert before_truncated == 1, "夹具本意是造一份被裁过的预览"

    # 走**真实**迁移入口（不是直接改表）。
    with sqlite3.connect(story.agent_db_path) as connection:
        connection.row_factory = sqlite3.Row
        initialize_agent_schema(connection, story.project_id)

    after = _attempt_row(tmp_path, attempt_id)
    assert int(after["archive_complete"] or 0) == 0, after
    assert str(after["archive_incomplete_reason"]) == "legacy_incomplete", after
    assert str(after["history_json"]) == str(before_preview), "迁移改写了旧预览"
    reopened = AgentStore(StoryStateStore(tmp_path / "vault", project_id="alpha"))
    archive = reopened.list_child_transcript_entries("child-legacy-1", attempt_id=attempt_id)
    assert archive["complete"] is False, archive
    assert archive["incomplete_reason"] == "legacy_incomplete", archive
    assert archive["messages"] == [], "旧预览不许被冒充成归档历史"


def _attempt_row(tmp_path: Path, attempt_id: str) -> dict:
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    with sqlite3.connect(story.agent_db_path) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute(
            "SELECT * FROM agent_v2_child_attempts WHERE attempt_id = ?", (attempt_id,)
        ).fetchone()
    return dict(row) if row is not None else {}


def test_the_committed_schema_shape_is_the_new_one(tmp_path):
    """schema 版本与形状同时到位 —— 迁移链的入口是版本号，形状是它的结果。"""

    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    journal = AgentStore(story)
    with journal._connect() as connection:  # noqa: SLF001
        version = connection.execute(
            "SELECT schema_version FROM agent_v2_schema_meta WHERE id = 1"
        ).fetchone()[0]
        tables = {
            str(row[0])
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
    from backend.schema_versions import AGENT_SCHEMA_VERSION

    assert int(version) == AGENT_SCHEMA_VERSION
    assert {"agent_v2_child_transcript_entries", "agent_v2_child_transcript_chunks"} <= tables
    json.dumps({"ok": True})  # 显式用到 json：本文件所有断言都是可序列化的事实


def test_a_corrupted_archive_fails_explicitly_instead_of_reading_as_complete(tmp_path):
    """AC18：缺块 / 坏 hash / head 被改过 —— 一律显式失败，不返回"看起来完整"的历史。"""

    from backend.story_state_base import StoryStateError

    import pytest

    entity_id = _seed(tmp_path)
    result = _script(tmp_path, "archive_mid_run", entity_id)
    assert result.returncode == 9, (result.returncode, result.stdout, result.stderr)
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    journal = AgentStore(story)
    child_run_id = str(journal.list_child_runs(_latest_turn_id(journal))[0]["child_run_id"])
    attempt_id = str(journal.list_child_attempts(child_run_id)[-1]["attempt_id"])

    # 1) head 指纹被改过：整段读回（after_sequence=0）必须抓住它。
    with journal._connect() as connection:  # noqa: SLF001
        connection.execute(
            """UPDATE agent_v2_child_attempts SET archive_head_sha256 = 'deadbeef'
            WHERE project_id = ? AND attempt_id = ?""",
            (journal.project_id, attempt_id),
        )
        connection.commit()
    with pytest.raises(StoryStateError) as head_error:
        journal.list_child_transcript_entries(child_run_id, attempt_id=attempt_id)
    assert "head mismatch" in str(head_error.value), head_error.value

    # 2) 改一条消息的字节：逐条 hash 校验必须抓住它（不返回"看起来完整"的历史）。
    with journal._connect() as connection:  # noqa: SLF001
        entry = connection.execute(
            """SELECT entry_id, payload_sha256 FROM agent_v2_child_transcript_entries
            WHERE project_id = ? AND child_run_id = ? ORDER BY sequence DESC LIMIT 1""",
            (journal.project_id, child_run_id),
        ).fetchone()
        connection.execute(
            """UPDATE agent_v2_child_transcript_entries SET payload_json = ?
            WHERE project_id = ? AND child_run_id = ? AND entry_id = ?""",
            ('{"role":"assistant","content":[{"type":"text","text":"被篡改"}]}',
             journal.project_id, child_run_id, str(entry["entry_id"])),
        )
        connection.commit()
    with pytest.raises(StoryStateError) as mismatch:
        journal.list_child_transcript_entries(child_run_id, attempt_id=attempt_id, after_sequence=1)
    assert "hash mismatch" in str(mismatch.value), mismatch.value
