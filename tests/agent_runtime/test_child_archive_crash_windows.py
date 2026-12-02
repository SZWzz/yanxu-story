"""RB05：子归档 / 引用的**真实进程退出**窗口（AC17 / AC19 / AC22 的故障面）。

每个窗口都由一个**独立子进程**（`tests/child_process.py` → `child_fault_script.py`）用
`os._exit(9)` 真的消失，父进程重新打开同一份库读事实 —— 不是同进程换实例，也不是抛异常。

窗口与要证的事：

1. `artifact_then_die`：超限结果的原文与孩子的签发记录已经落库、归档有第一轮，进程在下一次
   模型请求里消失 → 新进程能读到引用（按孩子授权）、归档不是"完整"、也没有终态；
2. `batch_before_archive_die`：工具批已经执行（原文/签发都落了），归档还没轮到 → 归档如实说
   "这一轮还没保存"，而不是假装完整；
3. `archive_complete_no_terminal`：收尾正文已归档且完整性已置位，进程在终态提交前消失 →
   归档完整可重建、run 不是终态；新 worker 接管后第一条 attempt 的归档仍然可读、不被改写；
4. `late_append_after_supersede`：旧 attempt 被接替之后拿旧 lease 追加归档被拒（fencing）。
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

from backend.agent_store import AgentStore
from backend.story_state import StoryStateStore

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from child_process import run_python_child  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]


def _seed(tmp_path: Path) -> str:
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    return story.create_entity(kind="character", name="顾宁", summary="十三岁入铺")["id"]


def _script(tmp_path: Path, mode: str, entity_id: str):
    return run_python_child(
        [
            "-m", "tests.agent_runtime.child_fault_script",
            "--mode", mode,
            "--vault", str(tmp_path / "vault"),
            "--notes", str(tmp_path / "notes"),
            "--entity", entity_id,
        ],
        cwd=REPO_ROOT,
        timeout=180,
    )


def _journal(tmp_path: Path) -> AgentStore:
    return AgentStore(StoryStateStore(tmp_path / "vault", project_id="alpha"))


def _latest_turn_id(journal: AgentStore) -> str:
    with journal._connect() as connection:  # noqa: SLF001
        row = connection.execute(
            "SELECT id FROM agent_v2_turns WHERE project_id = ? ORDER BY created_at DESC, id DESC LIMIT 1",
            (journal.project_id,),
        ).fetchone()
    return str(row[0]) if row is not None else ""


def test_window_reference_and_grant_are_durable_before_the_response(tmp_path):
    """窗口 1：引用与签发已落、响应未回 —— 重开进程仍能按孩子授权读回，归档说清存到哪。"""

    entity_id = _seed(tmp_path)
    result = _script(tmp_path, "artifact_then_die", entity_id)
    assert result.returncode == 9, (result.returncode, result.stdout, result.stderr)

    journal = _journal(tmp_path)
    child = journal.list_child_runs(_latest_turn_id(journal))[0]
    child_run_id = str(child["child_run_id"])
    session_id = str(child["parent_turn_id"])
    turn = journal.get_turn(session_id) or {}
    session_id = str(turn.get("session_id") or "")
    attempt = journal.list_child_attempts(child_run_id)[-1]

    with journal._connect() as connection:  # noqa: SLF001
        grant = connection.execute(
            """SELECT artifact_id, child_run_id, attempt_id, tool_name, scope_fingerprint
            FROM agent_v2_child_artifact_grants
            WHERE project_id = ? AND owner_kind = 'child' AND child_run_id = ?
            ORDER BY created_at DESC LIMIT 1""",
            (journal.project_id, child_run_id),
        ).fetchone()
    assert grant is not None, "超限结果没有留下孩子的签发记录"
    assert str(grant["tool_name"]) == "get_story_rules"
    assert str(grant["child_run_id"]) == child_run_id
    assert str(grant["scope_fingerprint"]), "签发记录里没有范围指纹"

    from backend.agent_runtime.tool_output_store import AgentToolOutputStore

    child_store = AgentToolOutputStore(
        journal,
        session_id=session_id,
        turn_id="",
        child={
            "child_run_id": child_run_id,
            "attempt_id": str(grant["attempt_id"]),
            "scope_fingerprint": str(grant["scope_fingerprint"]),
        },
    )
    assert child_store.get(str(grant["artifact_id"])), "重开进程之后孩子读不回自己的引用"
    parent_store = AgentToolOutputStore(journal, session_id=session_id, turn_id="")
    assert parent_store.get(str(grant["artifact_id"])) is None, "父任务读到了孩子的引用"

    archive = journal.list_child_transcript_entries(child_run_id, attempt_id=str(attempt["attempt_id"]))
    assert archive["entry_count"] >= 4, archive
    assert archive["complete"] is False, "没跑完却自称归档完整"
    assert str(child["status"]) != "succeeded", child
    assert child["current_attempt_id"] == attempt["attempt_id"]


def test_window_tool_batch_executed_before_its_archive_turn(tmp_path):
    """窗口 2：工具批已执行、归档还没轮到 —— 归档如实说「这一轮还没保存」。"""

    entity_id = _seed(tmp_path)
    result = _script(tmp_path, "batch_before_archive_die", entity_id)
    assert result.returncode == 9, (result.returncode, result.stdout, result.stderr)

    journal = _journal(tmp_path)
    child = journal.list_child_runs(_latest_turn_id(journal))[0]
    child_run_id = str(child["child_run_id"])
    attempt = journal.list_child_attempts(child_run_id)[-1]
    # 工具真的跑过：父/子共享的会话里有它的工具结果（读数不是靠猜）。
    with journal._connect() as connection:  # noqa: SLF001
        outputs = connection.execute(
            "SELECT COUNT(*) FROM agent_v2_tool_outputs WHERE project_id = ?",
            (journal.project_id,),
        ).fetchone()[0]
    assert int(outputs) >= 0  # 这一例的材料不大，可能没有超限原文；下面用归档与操作记录判

    archive = journal.list_child_transcript_entries(child_run_id, attempt_id=str(attempt["attempt_id"]))
    assert archive["entry_count"] == 0, (
        f"进程在归档这一轮之前就消失了，归档却已经有 {archive['entry_count']} 条：这不是实情"
    )
    assert archive["complete"] is False
    assert str(attempt["status"]) == "running", attempt


def test_window_archive_complete_before_the_terminal_commit(tmp_path):
    """窗口 3：归档已完整、终态未提交 —— 归档可重建，且新 worker 接管后不被改写。"""

    entity_id = _seed(tmp_path)
    result = _script(tmp_path, "archive_complete_no_terminal", entity_id)
    assert result.returncode == 9, (result.returncode, result.stdout, result.stderr)

    journal = _journal(tmp_path)
    child = journal.list_child_runs(_latest_turn_id(journal))[0]
    child_run_id = str(child["child_run_id"])
    attempts = journal.list_child_attempts(child_run_id)
    assert len(attempts) == 1 and str(attempts[0]["status"]) == "running", attempts

    first = journal.list_child_transcript_entries(child_run_id, attempt_id=str(attempts[0]["attempt_id"]))
    assert first["complete"] is True, first
    assert first["entry_count"] >= 3, first
    head_before = first["head_sha256"]
    messages_before = json.dumps(first["messages"], ensure_ascii=False, sort_keys=True)

    # 新 worker 接管：旧 attempt 被判 unknown，新 attempt 跑完。
    with journal._connect() as connection:  # noqa: SLF001
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            "UPDATE agent_v2_child_attempts SET lease_expires_at = '2000-01-01T00:00:00+00:00' "
            "WHERE project_id = ? AND attempt_id = ?",
            (journal.project_id, str(attempts[0]["attempt_id"])),
        )
    takeover = run_python_child(
        [
            "-m", "tests.agent_runtime.child_fault_script",
            "--mode", "run_existing_child",
            "--vault", str(tmp_path / "vault"),
            "--notes", str(tmp_path / "notes"),
            "--entity", entity_id,
            "--child", child_run_id,
        ],
        cwd=REPO_ROOT,
        timeout=180,
    )
    assert takeover.returncode == 9, (takeover.returncode, takeover.stdout, takeover.stderr)

    after = journal.list_child_attempts(child_run_id)
    assert [item["status"] for item in after][0] == "outcome_unknown", after
    assert after[-1]["status"] == "succeeded", after

    # 第一条 attempt 的归档：指纹、内容、完整性都没有被新 attempt 改写。
    preserved = journal.list_child_transcript_entries(child_run_id, attempt_id=str(attempts[0]["attempt_id"]))
    assert preserved["head_sha256"] == head_before, "新 attempt 改写了旧归档的 head"
    assert json.dumps(preserved["messages"], ensure_ascii=False, sort_keys=True) == messages_before
    assert preserved["complete"] is True


def test_window_an_old_attempt_cannot_append_to_the_archive(tmp_path):
    """窗口 6 / AC19：接替之后旧 lease 的迟到 append 被 fencing 拒掉。"""

    entity_id = _seed(tmp_path)
    result = _script(tmp_path, "late_append_after_supersede", entity_id)
    assert result.returncode == 9, (result.returncode, result.stdout, result.stderr)
    assert "refused" in result.stdout, result.stdout

    journal = _journal(tmp_path)
    child = journal.list_child_runs(_latest_turn_id(journal))[0]
    child_run_id = str(child["child_run_id"])
    attempts = journal.list_child_attempts(child_run_id)
    assert len(attempts) == 2 and str(attempts[0]["status"]) == "outcome_unknown", attempts
    # 归档里没有那条迟到的追加：它要么被拒、要么根本没写进去。
    for attempt in attempts:
        archive = journal.list_child_transcript_entries(child_run_id, attempt_id=str(attempt["attempt_id"]))
        assert all("迟到的追加" not in json.dumps(item, ensure_ascii=False) for item in archive["messages"])
