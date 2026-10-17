"""长任务业务映射（HA05 第 3 层）：story job 的进度与「哪一跑要求做的」。

job 自己就是业务游标（`attempt` + 状态 + 事件序列），这一层补的是它与 run 的对照：
出处记在 job 上、只写一次、缺失如实上报 —— 而不是再造一个重试计数。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.story_jobs import DurableJobService, JobError
from backend.story_state import StoryStateStore


def _service(tmp_path: Path) -> DurableJobService:
    store = StoryStateStore(tmp_path, project_id="alpha")
    return DurableJobService(store)


def _job(service: DurableJobService, *, key: str = "job-1"):
    return service.enqueue(
        task="story.narrative",
        input={"kind": "outline", "chapter_id": "chapter-1"},
        idempotency_key=key,
    )


def test_provenance_records_the_run_that_asked_for_the_job(tmp_path):
    service = _service(tmp_path)
    job = _job(service)
    attached = service.attach_agent_provenance(job["id"], turn_id="turn-a", attempt_id="attempt-a")
    assert attached["attached"] is True

    progress = service.progress(job["id"])
    assert progress["agent_turn_id"] == "turn-a"
    assert progress["agent_attempt_id"] == "attempt-a"
    assert progress["provenance_missing"] is False
    # 业务游标就是 job 自己的 attempt：这里没有第二个重试计数。
    assert progress["attempt"] == int(job["attempt"]) == 1
    assert progress["status"] == "queued"
    assert progress["last_event_seq"] >= 1, "入队事件应当已经在 job 的事件序列里"


def test_attaching_again_is_idempotent_but_a_different_run_is_refused(tmp_path):
    service = _service(tmp_path)
    job = _job(service)
    service.attach_agent_provenance(job["id"], turn_id="turn-a", attempt_id="attempt-a")
    same = service.attach_agent_provenance(job["id"], turn_id="turn-a", attempt_id="attempt-a")
    assert same["attached"] is False

    with pytest.raises(JobError, match="different agent provenance"):
        service.attach_agent_provenance(job["id"], turn_id="turn-b", attempt_id="attempt-b")
    # 拒绝之后出处仍然是第一次那一跑。
    assert service.progress(job["id"])["agent_turn_id"] == "turn-a"


def test_a_job_without_provenance_is_reported_not_guessed(tmp_path):
    """迁移前创建的 job 没有出处：`provenance_missing` 如实为真，不替它编一个 turn。"""

    service = _service(tmp_path)
    job = _job(service)
    progress = service.progress(job["id"])
    assert progress["provenance_missing"] is True
    assert progress["agent_turn_id"] == ""
    assert progress["attempt"] == 1


def test_one_job_stays_one_job_when_two_runs_ask_for_the_same_work(tmp_path):
    """两个回合请求同一件工作：还是同一个 job（幂等键管这件事），出处保留第一次。"""

    service = _service(tmp_path)
    first = _job(service, key="same-work")
    service.attach_agent_provenance(first["id"], turn_id="turn-a", attempt_id="attempt-a")
    second = _job(service, key="same-work")
    assert second["id"] == first["id"]
    assert service.progress(second["id"])["agent_turn_id"] == "turn-a"


def test_agent_turn_id_is_required(tmp_path):
    service = _service(tmp_path)
    job = _job(service)
    with pytest.raises(JobError, match="requires a turn id"):
        service.attach_agent_provenance(job["id"], turn_id="", attempt_id="attempt-a")


def test_the_agent_tool_records_provenance_and_never_fails_the_call_for_it(tmp_path):
    """工具侧：记上出处；记不上（job 不存在）也不让整次工具调用失败，只留一条告警。"""

    from dataclasses import replace

    from backend.agent_tool_contracts import AgentToolContext
    from backend.agent_tool_narrative_workflows import _attach_job_provenance

    store = StoryStateStore(tmp_path, project_id="alpha")
    service = DurableJobService(store)
    job = _job(service)
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-tool",
        run_id="run-1",
        attempt_id="attempt-tool",
        store=store,
        notes_root=tmp_path,
        workspace_root=tmp_path,
    )
    _attach_job_provenance(context, {"job_id": job["id"]})
    assert service.progress(job["id"])["agent_turn_id"] == "turn-tool"

    # job 不存在：不抛，出处仍然缺失（如实上报），工具调用本身不受影响。
    _attach_job_provenance(context, {"job_id": "job-that-does-not-exist"})
    _attach_job_provenance(context, {})
    assert service.progress(job["id"])["agent_attempt_id"] == "attempt-tool"


def test_an_author_triggered_job_has_no_agent_origin_by_design(tmp_path):
    """作者从控制台发起的索引刷新不是「缺出处」：它本来就不是某一跑要的。"""

    from backend.story_rag_index_jobs import RAG_INDEX_REFRESH_TASK

    service = _service(tmp_path)
    job = service.enqueue(
        task=RAG_INDEX_REFRESH_TASK,
        input={"kind": "refresh"},
        idempotency_key="rag-refresh-1",
    )
    # 那串字面量必须与模块里的真常量一致（这里不 import 它：`story_rag_index_jobs`
    # 反过来依赖 `story_jobs`，在测试里直接比常量最不容易漂）。
    from backend.story_jobs import NON_AGENT_JOB_TASKS

    assert RAG_INDEX_REFRESH_TASK in NON_AGENT_JOB_TASKS

    progress = service.progress(job["id"])
    assert progress["origin"] == "other"
    assert progress["provenance_missing"] is False, "设计如此的「没有 agent 出处」不算缺口"

    agentless = _job(service, key="narrative-without-provenance")
    agent_progress = service.progress(agentless["id"])
    assert agent_progress["origin"] == "unknown"
    assert agent_progress["provenance_missing"] is True, "本该有出处的 job 缺出处才是缺口"

    service.attach_agent_provenance(agentless["id"], turn_id="turn-a", attempt_id="attempt-a")
    assert service.progress(agentless["id"])["origin"] == "agent"
