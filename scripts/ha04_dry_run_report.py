"""HA04 的 dry-run 报告：在合成旧库上跑一次真实迁移演练，把结果落成可核对的证据。

为什么要一个脚本而不是又一条用例：验收要的是**一份报告**（"迁移前生成可核对备份与 dry-run 报告"），
人是拿它来比对的。这份报告用生产代码产出（`AgentStore` + `preflight_upgrade`），不是用例里的替身，
并且自带"源库一个字节都没变"的摘要证据。

三件事都不做：不碰真实 vault（只用临时目录）、不写任何源库、不发网络请求。

用法：`.venv/bin/python scripts/ha04_dry_run_report.py [--out PATH] [--keep]`
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

# 输出含中文：Windows 中文语言区的 stdout 默认是 GBK，一个判据都没打印完就可能崩。
# 编码在入口写死（与 `scripts/ha01_harness_install_proof.py` 同一个理，门见
# `tests/test_release_paths.py`）。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

DEFAULT_OUT = REPO / "docs" / "implementation" / "evidence" / "ha04-dry-run-report.json"

#: 旧引擎落进 `agent_v2_sessions.message_history_json` 的形状（pydantic-ai 时代的 parts 列表）。
LEGACY_HISTORY_JSON = json.dumps(
    [
        {
            "kind": "request",
            "instructions": "StoryIDE assistant",
            "parts": [{"part_kind": "user-prompt", "content": "0.6.0 之前的一次提问"}],
        },
        {"kind": "response", "parts": [{"part_kind": "text", "content": "0.6.0 之前的一次回答"}]},
    ],
    ensure_ascii=False,
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_synthetic_old_library(root: Path):
    """合成一份"换版前"形状的库：旧会话历史未迁移 + 一个 outcome_unknown 回合 + 一张待审批卡。"""

    from backend.agent_store import AgentStore
    from backend.story_state import StoryStateStore

    story = StoryStateStore(root, project_id="alpha")
    journal = AgentStore(story)
    session = journal.create_session(authorization_mode="ask")

    legacy_session = journal.create_session(authorization_mode="ask")
    with sqlite3.connect(story.agent_db_path) as connection:
        connection.execute(
            "UPDATE agent_v2_sessions SET message_history_json = ?, transcript_legacy_migrated = 0 "
            "WHERE id = ? AND project_id = ?",
            (LEGACY_HISTORY_JSON, legacy_session["id"], "alpha"),
        )

    turn = journal.create_turn(session["id"], request_id="old-unknown", prompt="发布今天的更新")
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="old-worker")
    assert attempt is not None
    journal.create_operation(
        operation_id="op-old-unknown",
        turn_id=turn["id"],
        attempt_id=attempt["id"],
        tool_call_id="call-old",
        tool_name="write_chapter",
        args_hash="sha256:old-args",
        status="outcome_unknown",
        preview={"operation": "write_chapter", "operation_id": "op-old-unknown"},
    )
    journal.finalize_terminal(
        attempt_id=attempt["id"],
        status="outcome_unknown",
        error_code="provider_timeout",
        error_message="结果未知：模型在写入窗口内断开",
        worker_id="old-worker",
        lease_token=attempt["lease_token"],
    )
    return story


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="HA04 dry-run report over a synthetic old library")
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--keep", action="store_true", help="keep the temporary synthetic vault")
    args = parser.parse_args(argv)

    from backend.upgrade import AGENT_DATABASE_NAME, preflight_upgrade

    work = Path(tempfile.mkdtemp(prefix="ha04-dry-run-")).resolve()
    story = build_synthetic_old_library(work)
    agent_database = Path(story.agent_db_path)
    story_database = Path(work) / ".storyide" / "story.sqlite3"
    before = {
        "agent_sha256": _sha256(agent_database),
        "story_sha256": _sha256(story_database),
        "agent_name": AGENT_DATABASE_NAME,
    }

    report = preflight_upgrade(work, project_id="alpha")

    after = {"agent_sha256": _sha256(agent_database), "story_sha256": _sha256(story_database)}
    payload = {
        "generated_by": "scripts/ha04_dry_run_report.py",
        "library": "synthetic（合成旧库，临时目录；不含任何真实作者数据）",
        "synthetic_vault": str(work) if args.keep else "(removed)",
        "source_unchanged": before == {**after, "agent_name": before["agent_name"]},
        "source_sha256_before": before,
        "source_sha256_after": after,
        "preflight": report,
    }
    out = Path(args.out).expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1, sort_keys=False), encoding="utf-8")

    agent = report.get("agent") or {}
    print(f"[ha04-dry-run] story status={report.get('status')}")
    print(
        "[ha04-dry-run] agent: "
        f"present={agent.get('present')} status={agent.get('status')} "
        f"pending {agent.get('legacy_sessions_pending_before')}→{agent.get('legacy_sessions_pending_after')} "
        f"simulated={len(agent.get('simulated_migrations') or [])} "
        f"blocked={agent.get('blocked_reason') or '-'}"
    )
    print(f"[ha04-dry-run] source unchanged: {payload['source_unchanged']}")
    print(f"[ha04-dry-run] report: {out}")
    if not args.keep:
        import shutil

        shutil.rmtree(work, ignore_errors=True)
    if not payload["source_unchanged"]:
        print("[ha04-dry-run] 源库在演练期间被改写 —— 这不是一次干净的 dry-run", file=sys.stderr)
        return 1
    if agent.get("status") != "upgrade_required":
        print(
            f"[ha04-dry-run] 合成旧库上预期 upgrade_required，实得 {agent.get('status')!r}",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
