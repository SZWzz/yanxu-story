"""Task-level orchestration over the existing project-scoped Agent store."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from .agent_store import AgentStore
from .story_state import StoryStateStore


StoryStoreProvider = Callable[[str], StoryStateStore]


class AgentTaskService:
    """Expose task use cases without owning another model loop or worker."""

    def __init__(self, store_provider: StoryStoreProvider) -> None:
        self.store_provider = store_provider

    def _store(self, project_id: str) -> AgentStore:
        return AgentStore(self.store_provider(str(project_id)))

    def create_task(
        self,
        project_id: str,
        *,
        request_id: str,
        title: str,
        items: Sequence[Mapping[str, Any]],
    ) -> tuple[dict[str, Any], bool]:
        return self._store(project_id).create_task(
            request_id=request_id,
            title=title,
            items=items,
        )

    def get_task(self, project_id: str, task_id: str) -> dict[str, Any] | None:
        return self._store(project_id).get_task(task_id)

    def get_task_item(
        self,
        project_id: str,
        task_id: str,
        item_id: str,
    ) -> dict[str, Any] | None:
        return self._store(project_id).get_task_item(task_id, item_id)

    def create_task_batch(
        self,
        project_id: str,
        task_id: str,
        *,
        request_id: str,
        item_ids: Sequence[str],
    ) -> tuple[dict[str, Any], bool]:
        return self._store(project_id).create_task_batch(
            task_id,
            request_id=request_id,
            item_ids=item_ids,
        )

    def get_task_batch(
        self, project_id: str, task_id: str, batch_id: str
    ) -> dict[str, Any] | None:
        return self._store(project_id).get_task_batch(task_id, batch_id)

    def list_task_batches(
        self, project_id: str, task_id: str, *, limit: int = 50
    ) -> list[dict[str, Any]]:
        return self._store(project_id).list_task_batches(task_id, limit=limit)

    def request_task_batch_pause(
        self,
        project_id: str,
        task_id: str,
        batch_id: str,
        *,
        request_id: str,
        expected_control_version: int,
    ) -> tuple[dict[str, Any], bool]:
        return self._store(project_id).request_task_batch_pause(
            task_id,
            batch_id,
            request_id=request_id,
            expected_control_version=expected_control_version,
        )

    def link_task_session(
        self,
        project_id: str,
        task_id: str,
        *,
        request_id: str,
        session_id: str,
        item_id: str | None = None,
        relation: str = "continuation",
    ) -> tuple[dict[str, Any], bool]:
        return self._store(project_id).link_task_session(
            task_id,
            request_id=request_id,
            session_id=session_id,
            item_id=item_id,
            relation=relation,
        )

    def list_task_summaries(
        self, project_id: str, task_id: str, *, limit: int = 50
    ) -> list[dict[str, Any]]:
        return self._store(project_id).list_task_summaries(task_id, limit=limit)

    def create_task_summary(
        self, project_id: str, task_id: str, **values: Any
    ) -> tuple[dict[str, Any], bool]:
        return self._store(project_id).create_task_summary(task_id, **values)

    def revise_task_summary(
        self, project_id: str, task_id: str, summary_id: str, **values: Any
    ) -> tuple[dict[str, Any], bool]:
        return self._store(project_id).revise_task_summary(task_id, summary_id, **values)

    def accept_task_summary(
        self, project_id: str, task_id: str, summary_id: str, **values: Any
    ) -> tuple[dict[str, Any], dict[str, Any], bool]:
        return self._store(project_id).accept_task_summary(task_id, summary_id, **values)

    def list_task_decisions(
        self, project_id: str, task_id: str, *, limit: int = 50
    ) -> list[dict[str, Any]]:
        return self._store(project_id).list_task_decisions(task_id, limit=limit)

    def revise_task_decision(
        self, project_id: str, task_id: str, decision_id: str, **values: Any
    ) -> tuple[dict[str, Any], bool]:
        return self._store(project_id).revise_task_decision(task_id, decision_id, **values)

    def accept_task_decision(
        self, project_id: str, task_id: str, decision_id: str, **values: Any
    ) -> tuple[dict[str, Any], bool]:
        return self._store(project_id).accept_task_decision(task_id, decision_id, **values)

    def list_tasks(self, project_id: str, *, limit: int = 50) -> list[dict[str, Any]]:
        return self._store(project_id).list_tasks(limit=limit)
