#!/usr/bin/env python3
"""N09 isolated-vault load sample: 1,000 files, two projects, history/events, controls.

Writes only to a temporary vault and an explicit report path. It measures observed
conditions; it defines no new performance threshold.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

try:
    import resource
except ImportError:  # Windows has no stdlib resource module.
    resource = None  # type: ignore[assignment]

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from backend.agent_store import AgentStore  # noqa: E402
from backend.story_backup import create_story_backup, restore_story_backup  # noqa: E402
from backend.story_state import StoryStateStore  # noqa: E402


def _rss_bytes() -> int | None:
    if resource is None:
        return None
    peak = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    return peak if sys.platform == "darwin" else peak * 1024


def _db_bytes(database: Path) -> int:
    return sum(
        path.stat().st_size
        for path in (database, Path(f"{database}-wal"))
        if path.is_file()
    )


def _timed(callable_: Any) -> tuple[Any, float]:
    started = time.perf_counter()
    value = callable_()
    return value, round((time.perf_counter() - started) * 1000, 3)


def _make_files(vault: Path, project_id: str, count: int) -> int:
    notes = vault / ".storyide" / "projects" / project_id / "notes"
    notes.mkdir(parents=True)
    content = "# 合成负载\n\n夜航者在第六声钟响后推开了旧站的门。\n" * 8
    for index in range(count):
        (notes / f"章节-{index:04d}-雪.md").write_text(
            f"{content}\n记录 {project_id}-{index}\n", encoding="utf-8"
        )
    return len(list(notes.glob("*.md")))


def _create_task_batch(agent: AgentStore, project_id: str) -> tuple[str, str]:
    task, _created = agent.create_task(
        request_id=f"n09-load-task-{project_id}",
        title=f"{project_id} 三目标负载",
        items=[
            {
                "target_kind": "document",
                "target_id": f"{project_id}-document-{index}",
                "base_version": f"sha256:{index:064x}",
                "label": f"目标 {index + 1}",
            }
            for index in range(3)
        ],
    )
    batch, _created = agent.create_task_batch(
        task["task_id"],
        request_id=f"n09-load-batch-{project_id}",
        item_ids=[item["item_id"] for item in task["items"]],
    )
    return task["task_id"], batch["batch_id"]


def _pause_resume_competition(
    agents: dict[str, AgentStore],
    task_ids: dict[str, str],
    batch_ids: dict[str, str],
    cycles: int,
) -> dict[str, Any]:
    barrier = threading.Barrier(len(agents))
    errors: list[str] = []
    completed: dict[str, int] = {project_id: 0 for project_id in agents}

    def run_project(project_id: str) -> None:
        agent = agents[project_id]
        try:
            barrier.wait(timeout=10)
            for index in range(cycles):
                current = agent.get_task_batch(task_ids[project_id], batch_ids[project_id])
                paused, _ = agent.request_task_batch_pause(
                    task_ids[project_id],
                    batch_ids[project_id],
                    request_id=f"n09-load-pause-{project_id}-{index}",
                    expected_control_version=int(current["control_version"]),
                )
                if paused["status"] != "paused":
                    raise RuntimeError(f"{project_id} pause ended in {paused['status']}")
                resumed, _ = agent.request_task_batch_resume(
                    task_ids[project_id],
                    batch_ids[project_id],
                    request_id=f"n09-load-resume-{project_id}-{index}",
                    expected_control_version=int(paused["control_version"]),
                    authorization_modes={},
                )
                if resumed["status"] != "queued":
                    raise RuntimeError(f"{project_id} resume ended in {resumed['status']}")
                completed[project_id] += 1
        except Exception as exc:  # include a stable report instead of dropping the losing worker
            errors.append(f"{project_id}: {type(exc).__name__}: {exc}")

    threads = [threading.Thread(target=run_project, args=(project_id,)) for project_id in agents]
    started = time.perf_counter()
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return {
        "elapsed_ms": round((time.perf_counter() - started) * 1000, 3),
        "cycles_per_project": cycles,
        "completed_cycles": completed,
        "errors": errors,
    }


def run(file_count_per_project: int, event_count: int, pause_cycles: int) -> dict[str, Any]:
    started = time.perf_counter()
    peaks: dict[str, int] = {"process_start_bytes": _rss_bytes()}
    with tempfile.TemporaryDirectory(prefix="storyide-n09-load-") as temporary:
        temp = Path(temporary)
        vault = temp / "vault"
        file_counts: dict[str, int] = {}
        files_started = time.perf_counter()
        for project_id in ("alpha", "beta"):
            file_counts[project_id] = _make_files(vault, project_id, file_count_per_project)
        file_write_ms = round((time.perf_counter() - files_started) * 1000, 3)

        open_started = time.perf_counter()
        story_stores = {
            project_id: StoryStateStore(vault, project_id=project_id)
            for project_id in ("alpha", "beta")
        }
        agents = {project_id: AgentStore(store) for project_id, store in story_stores.items()}
        store_open_ms = round((time.perf_counter() - open_started) * 1000, 3)
        database = vault / ".storyide" / "story.sqlite3"
        peaks["after_store_open_bytes"] = _rss_bytes()
        database_after_open = _db_bytes(database)

        task_batches = {
            project_id: _create_task_batch(agent, project_id)
            for project_id, agent in agents.items()
        }
        task_ids = {key: value[0] for key, value in task_batches.items()}
        batch_ids = {key: value[1] for key, value in task_batches.items()}

        alpha_agent = agents["alpha"]
        session = alpha_agent.create_session(title="长历史与事件合成负载")
        history = [
            {"role": "user" if index % 2 == 0 else "assistant", "content": f"合成历史 {index}：" + "雪夜行舟。" * 100}
            for index in range(100)
        ]
        _, history_write_ms = _timed(
            lambda: alpha_agent.update_session_history(session["id"], history)
        )
        turn = alpha_agent.create_turn(
            session["id"], request_id="n09-load-long-history", prompt="继续这段隔离的合成故事"
        )
        attempt = alpha_agent.get_attempt(turn["current_attempt_id"])
        event_started = time.perf_counter()
        for index in range(event_count):
            alpha_agent.append_event(
                session["id"],
                turn_id=turn["id"],
                run_id=attempt["run_id"],
                attempt_id=attempt["id"],
                event_type="assistant_message_delta",
                status="running",
                payload={"text_delta": f"事件 {index}：灯塔向北转过一格。"},
            )
        event_write_ms = round((time.perf_counter() - event_started) * 1000, 3)
        recovery, recovery_ms = _timed(
            lambda: alpha_agent.get_event_recovery_snapshot(session["id"])
        )
        peaks["after_history_events_bytes"] = _rss_bytes()

        competition, competition_ms = _timed(
            lambda: _pause_resume_competition(agents, task_ids, batch_ids, pause_cycles)
        )
        competition["elapsed_ms_including_wrapper"] = competition_ms
        peaks["after_competition_bytes"] = _rss_bytes()
        database_before_backup = _db_bytes(database)

        backup_path = temp / "alpha-project.zip"
        alpha_notes = vault / ".storyide" / "projects" / "alpha" / "notes"
        _, backup_ms = _timed(lambda: create_story_backup(alpha_agent.story_store, alpha_notes, backup_path))
        restored = temp / "恢复后的项目"
        _, restore_ms = _timed(
            lambda: restore_story_backup(backup_path, restored, project_id="alpha")
        )
        restored_file_count = len(
            list(restored.glob("章节-*.md"))
        )
        restored_db = restored / ".storyide" / "story.sqlite3"
        peaks["after_backup_restore_bytes"] = _rss_bytes()
        return {
            "fixture": "n09-load-v1",
            "conditions": {
                "temporary_vault": True,
                "project_count": 2,
                "files_per_project": file_count_per_project,
                "total_markdown_files": sum(file_counts.values()),
                "file_encoding": "UTF-8; Unicode Chinese filenames",
                "agent_history_messages": len(history),
                "history_chars": sum(len(item["content"]) for item in history),
                "event_count": event_count,
                "pause_resume_cycles_per_project": pause_cycles,
                "concurrency": 2,
                "provider_calls": 0,
                "real_vault_access": False,
            },
            "environment": {
                "python": sys.version.split()[0],
                "sqlite": sqlite3.sqlite_version,
                "platform": platform.platform(),
                "processor_count": os.cpu_count(),
                "temp_filesystem_free_bytes_at_end": shutil.disk_usage(temp).free,
            },
            "timings_ms": {
                "total_without_report_write": round((time.perf_counter() - started) * 1000, 3),
                "write_1000_files": file_write_ms,
                "open_two_project_stores": store_open_ms,
                "write_long_history": history_write_ms,
                "append_events": event_write_ms,
                "recovery_snapshot": recovery_ms,
                "two_project_pause_resume_competition": competition["elapsed_ms"],
                "project_backup": backup_ms,
                "project_restore": restore_ms,
            },
            "storage_bytes": {
                "database_after_store_open_including_wal": database_after_open,
                "database_before_backup_including_wal": database_before_backup,
                "backup_zip": backup_path.stat().st_size,
                "restored_database_including_wal": _db_bytes(restored_db),
            },
            "memory_peak_rss_bytes": peaks,
            "results": {
                "files_written": file_counts,
                "restored_alpha_files": restored_file_count,
                "expected_alpha_files": file_count_per_project,
                "recovery_watermark": recovery["watermark"],
                "recovery_project_id": recovery["project_id"],
                "competition": competition,
            },
            "interpretation": "single sample; measured values only, no N09 performance threshold declared",
        }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--files-per-project", type=int, default=500)
    parser.add_argument("--events", type=int, default=1000)
    parser.add_argument("--pause-cycles", type=int, default=20)
    parser.add_argument(
        "--out",
        type=Path,
        default=REPO / "docs/implementation/fixtures/n09-load.json",
    )
    args = parser.parse_args()
    if min(args.files_per_project, args.events, args.pause_cycles) < 1:
        parser.error("all load dimensions must be positive")
    result = run(args.files_per_project, args.events, args.pause_cycles)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print(f"report: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
