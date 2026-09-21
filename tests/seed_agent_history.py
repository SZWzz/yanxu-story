"""Seed a long Agent history into a throwaway vault, for the browser performance gate.

The plan fixes a 1,000-message history as a measurement dataset. The browser cannot
produce it through the product path without a model, and the product path is exactly
what is being measured (session load, timeline paint, journal replay), so this writes
history through the same store calls the service makes — claim, finalize — and leaves
every row in the shape a real run would leave it.

Not a test module: no ``test_`` prefix, so pytest will not collect it.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.agent_store import AgentStore  # noqa: E402
from backend.story_state import StoryStateStore  # noqa: E402

ANSWER = "第 {index} 条回答：夜色压下来，灯塔还在转，主角在原地停了三秒。"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vault", help="the throwaway vault root (NOTES_DIR of the test server)")
    parser.add_argument("project_id")
    parser.add_argument("--turns", type=int, default=1000)
    args = parser.parse_args()

    store = StoryStateStore(Path(args.vault), project_id=args.project_id)
    store.get_project()
    agent = AgentStore(store)
    session = agent.create_session(title="十万分之一千条")
    for index in range(args.turns):
        turn = agent.create_turn(
            session["id"],
            request_id=f"perf-turn-{index}",
            prompt=f"第 {index} 次提问：这一章的接续怎么写？",
        )
        # 一次真实回合的日志里不止一条事件：排队、开始、模型开始，然后才是回答与终态。
        # 只补一条 run_finished 会让"打开长会话"量到 1/5 的事件重放量，那是自欺。
        claimed = agent.claim_attempt(turn["current_attempt_id"], worker_id="perf-worker")
        if claimed is None:
            raise SystemExit(f"could not claim turn {index}")
        for event_type, status, payload in (
            ("run_queued", "queued", {"request_id": f"perf-turn-{index}"}),
            ("run_started", "running", {"attempt": 1}),
            ("model_started", "running", {"attempt": 1}),
        ):
            agent.append_event(
                session["id"],
                turn_id=turn["id"],
                run_id=str(claimed["run_id"]),
                attempt_id=claimed["id"],
                event_type=event_type,
                status=status,
                payload=payload,
            )
        agent.finalize_success(
            attempt_id=claimed["id"],
            assistant_text=ANSWER.format(index=index),
            result_history=[],
            worker_id="perf-worker",
            lease_token=claimed["lease_token"],
            run_id=str(claimed["run_id"]),
            # 真实链路里正文有两处：回合行的 assistant_text，和日志里的这条完成事件。
            # 少写事件那一处，长会话的时间线就只剩"没有正文的空行"，量的就不是产品了。
            assistant_event_payload={"text": ANSWER.format(index=index)},
            event_payload={"request_id": f"perf-turn-{index}", "has_answer": True},
        )
    print(session["id"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
