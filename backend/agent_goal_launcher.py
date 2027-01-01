"""Host round launcher: one harness goal round runs one normal Agent turn."""

from __future__ import annotations

import asyncio
import inspect
from typing import Any

from yanxu_harness.core.outcome import RunStatus
from yanxu_harness.goals import GoalRoundOutcome, GoalRecord

from .agent_store import TERMINAL_TURN_STATUSES

_TERMINAL = set(TERMINAL_TURN_STATUSES) | {"waiting_user"}
_STATUS_MAP = {
    "succeeded": RunStatus.COMPLETED,
    "failed": RunStatus.FAILED,
    "expired": RunStatus.FAILED,
    "outcome_unknown": RunStatus.FAILED,
    "canceled": RunStatus.CANCELLED,
    "cancelled": RunStatus.CANCELLED,
    "waiting_user": RunStatus.SUSPENDED,
}


def _is_cancelled(cancellation: Any) -> bool:
    return bool(
        cancellation is not None
        and (
            getattr(cancellation, "cancelled", False)
            or getattr(cancellation, "is_cancelled", False)
        )
    )


class AgentServiceRoundLauncher:
    """Run the bounded goal prompt through the app's existing submission pipeline."""

    def __init__(
        self,
        service: Any,
        project_id: str,
        session_id: str,
        *,
        poll_seconds: float = 0.25,
        timeout_seconds: float = 900.0,
    ) -> None:
        self._service = service
        self._project_id = project_id
        self._session_id = session_id
        self._poll_seconds = poll_seconds
        self._timeout_seconds = timeout_seconds
        self._outcomes: dict[str, GoalRoundOutcome] = {}

    async def _cancel_turn(self, turn_id: str) -> None:
        if not turn_id:
            return
        cancel_fn = getattr(self._service, "cancel", None)
        if cancel_fn is None:
            return
        try:
            result = cancel_fn(self._project_id, self._session_id, turn_id)
            if inspect.isawaitable(result):
                await result
        except Exception:  # noqa: BLE001 - 取消底层回合失败不阻塞返回 CANCELLED
            return

    def _outcome_from_turn(self, run_id: str, record: dict[str, Any]) -> GoalRoundOutcome | None:
        status = str((record or {}).get("status") or "")
        if status not in _TERMINAL:
            return None
        return GoalRoundOutcome(
            run_id=run_id,
            status=_STATUS_MAP.get(status, RunStatus.FAILED),
            stop_code=status,
            error_code=str((record or {}).get("error_code") or ""),
            detail=str((record or {}).get("error_message") or ""),
            turns_used=1,
        )

    async def launch(self, goal: GoalRecord, round: int, run_id: str, *, cancellation: Any) -> GoalRoundOutcome:
        from yanxu_harness.goals import DEFAULT_GOAL_PROMPT

        if _is_cancelled(cancellation):
            # A retried launch may already have a turn. Never submit a new one.
            store_for = getattr(self._service, "_store", None)
            if callable(store_for):
                record = store_for(self._project_id).find_turn_by_request(self._session_id, run_id)
                if record and record.get("status") not in TERMINAL_TURN_STATUSES:
                    await self._cancel_turn(str(record.get("id") or ""))
            outcome = GoalRoundOutcome(run_id=run_id, status=RunStatus.CANCELLED, stop_code="cancelled")
            self._outcomes[run_id] = outcome
            return outcome
        prompt = DEFAULT_GOAL_PROMPT.format(
            round=round,
            max_rounds=goal.max_rounds,
            objective=goal.objective,
            rounds_started=goal.rounds_started,
        )
        submission = await self._service.start_message_submission(
            self._project_id,
            self._session_id,
            request_id=run_id,
            content=prompt,
            context={"goal_id": goal.goal_id, "goal_round": round},
        )
        turn = (submission.turn or {}) if hasattr(submission, "turn") else {}
        turn_id = str(turn.get("id") or "")
        deadline = asyncio.get_running_loop().time() + self._timeout_seconds
        while not turn_id:
            if _is_cancelled(cancellation):
                record = self._service._store(self._project_id).find_turn_by_request(self._session_id, run_id)
                found_id = str((record or {}).get("id") or "")
                await self._cancel_turn(found_id)
                outcome = GoalRoundOutcome(run_id=run_id, status=RunStatus.CANCELLED, stop_code="cancelled")
                self._outcomes[run_id] = outcome
                return outcome
            record = self._service._store(self._project_id).find_turn_by_request(self._session_id, run_id)
            turn_id = str((record or {}).get("id") or "")
            if turn_id:
                break
            if asyncio.get_running_loop().time() >= deadline:
                outcome = GoalRoundOutcome(run_id=run_id, status=RunStatus.FAILED, error_code="turn_missing", detail="goal round turn was not created")
                self._outcomes[run_id] = outcome
                return outcome
            await asyncio.sleep(self._poll_seconds)
        while True:
            if _is_cancelled(cancellation):
                await self._cancel_turn(turn_id)
                outcome = GoalRoundOutcome(run_id=run_id, status=RunStatus.CANCELLED, stop_code="cancelled")
                self._outcomes[run_id] = outcome
                return outcome
            record = self._service._store(self._project_id).get_turn(turn_id)
            outcome = self._outcome_from_turn(run_id, record or {})
            if outcome is not None:
                self._outcomes[run_id] = outcome
                return outcome
            if asyncio.get_running_loop().time() >= deadline:
                outcome = GoalRoundOutcome(run_id=run_id, status=RunStatus.FAILED, error_code="turn_timeout", detail="goal round exceeded the host wait")
                self._outcomes[run_id] = outcome
                return outcome
            await asyncio.sleep(self._poll_seconds)

    async def read_outcome(self, run_id: str) -> GoalRoundOutcome | None:
        cached = self._outcomes.get(run_id)
        if cached is not None:
            return cached
        record = self._service._store(self._project_id).find_turn_by_request(self._session_id, run_id)
        if not record:
            return None
        outcome = self._outcome_from_turn(run_id, record)
        if outcome is not None:
            self._outcomes[run_id] = outcome
        return outcome
