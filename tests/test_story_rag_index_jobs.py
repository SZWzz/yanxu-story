"""显式索引刷新任务：预算、幂等、原子发布与竞态（SV06）。

任务层要证明的四件事：

* 任务输入只带身份与预算（项目/root/config/revision/mode），没有正文、路径、key；
* 同一 request_id 换输入是幂等冲突；同一项目同一时刻只有一个活动刷新，第二个请求拿到已有任务身份；
* staging 失败（provider 不可用 / 输出不可验证 / 结果未知）**不发布**，旧 active 指针与作者行不受污染，
  且 unknown 与 failed 分开、不自动重试；
* 发布与被调用方的事务同进退：finish 失败（租约失效）时指针切换一起回滚。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

import backend.story_rag as story_rag
from backend.story_jobs import DurableJobService, JobError
from backend.story_job_worker import StoryJobWorker
from backend.story_rag_index_contracts import config_id, notes_root_key
from backend.story_rag_index_jobs import (
    MAX_REFRESH_REQUEST_BYTES,
    RAG_INDEX_REFRESH_TASK,
    RagIndexOutcomeUnknown,
    active_refresh_job,
    enqueue_index_refresh,
    refresh_job_input,
)
from backend.story_rag_index_repository import RagIndexRepository
from backend.story_state import StoryStateStore


def _project(tmp_path, project_id="alpha"):
    store = StoryStateStore(tmp_path, project_id=project_id)
    store.get_project()
    notes = tmp_path / ".storyide" / "projects" / project_id / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    return store, notes


def _write(notes: Path, relative: str, content: str) -> None:
    target = notes / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")


def _identity(store, notes):
    from backend.story_rag import embedding_spec

    config = config_id(embedding_spec(store))
    root_key = notes_root_key(notes)
    revision = int(RagIndexRepository(store).read_status(root_key, config)["revision"])
    return root_key, config, revision


def _enqueue(store, notes, *, mode="changed", request_id="req-1"):
    root_key, config, _revision = _identity(store, notes)
    return enqueue_index_refresh(
        store, root_key=root_key, config=config, mode=mode, request_id=request_id
    )


def _worker(store, notes, *, lease_seconds=120):
    return StoryJobWorker(store, notes_root=notes, worker_id="test-worker", lease_seconds=lease_seconds)


def test_the_job_input_carries_only_identities_and_budgets():
    payload = refresh_job_input(
        project_id="alpha", root_key="root-key", config="config-id", mode="changed",
    )
    assert set(payload) == {"kind", "project_id", "root_key", "config_id", "mode", "build_job_id", "budget"}
    assert len(json.dumps(payload, ensure_ascii=False)) <= MAX_REFRESH_REQUEST_BYTES
    assert "灯塔" not in json.dumps(payload, ensure_ascii=False)


def test_an_unknown_mode_or_missing_request_id_is_refused(tmp_path):
    store, notes = _project(tmp_path)
    with pytest.raises(ValueError):
        _enqueue(store, notes, mode="everything")
    with pytest.raises(ValueError):
        _enqueue(store, notes, request_id="   ")


def test_a_refresh_stages_then_publishes_and_reports_bounded_counts(tmp_path):
    store, notes = _project(tmp_path)
    _write(notes, "a.md", "灯塔熄了一刻。")
    _write(notes, "b.md", "盐帮欠的是血债。")
    job = _enqueue(store, notes)
    settled = _worker(store, notes).run_once(job["job_id"])

    assert settled["status"] == "succeeded", settled
    assert settled["result"]["mode"] == "changed"
    assert settled["result"]["chunk_count"] == 2
    assert settled["result"]["updated_chunks"] == 2
    assert settled["result"]["passes"] >= 1
    status = RagIndexRepository(store).read_status(*_identity(store, notes)[:2])
    assert status["phase"] == "ready"
    text = json.dumps(settled, ensure_ascii=False)
    assert str(notes) not in text and "灯塔熄了一刻" not in text


def test_the_same_request_id_with_a_different_input_conflicts(tmp_path):
    store, notes = _project(tmp_path)
    _write(notes, "a.md", "灯塔。")
    first = _enqueue(store, notes, request_id="req-fixed")
    assert first["job_id"]
    with pytest.raises(JobError, match="idempotency_conflict"):
        _enqueue(store, notes, mode="full", request_id="req-fixed")


def test_a_second_request_while_a_refresh_is_active_reuses_the_job(tmp_path):
    store, notes = _project(tmp_path)
    _write(notes, "a.md", "灯塔。")
    first = _enqueue(store, notes, request_id="req-a")
    second = _enqueue(store, notes, request_id="req-b")
    assert second["job_id"] == first["job_id"] and second["reused"] is True
    assert active_refresh_job(store)["id"] == first["job_id"]


def test_a_replayed_request_id_after_completion_returns_the_same_job(tmp_path):
    store, notes = _project(tmp_path)
    _write(notes, "a.md", "灯塔。")
    first = _enqueue(store, notes, request_id="req-replay")
    _worker(store, notes).run_once(first["job_id"])
    replay = _enqueue(store, notes, request_id="req-replay")
    assert replay["job_id"] == first["job_id"] and replay["reused"] is True


def test_a_provider_failure_never_publishes_and_keeps_the_old_pointer(tmp_path, monkeypatch):
    store, notes = _project(tmp_path)
    _write(notes, "a.md", "灯塔。")
    ready = _worker(store, notes).run_once(_enqueue(store, notes, request_id="req-ok")["job_id"])
    active_before = ready["result"]["active_generation"]

    _write(notes, "a.md", "信标整夜没灭。")
    _write(notes, "b.md", "新材料。")
    job = _enqueue(store, notes, request_id="req-fail")

    def unavailable(store_arg, texts, idf=None):
        raise ValueError("embedding provider unavailable")

    monkeypatch.setattr(story_rag, "_embed_texts", unavailable)
    settled = _worker(store, notes).run_once(job["job_id"])

    assert settled["status"] == "failed", settled
    assert settled["error"]["code"] == "rag_index_provider_unavailable"
    assert settled["error"]["code"] != "outcome_unknown"
    repo = RagIndexRepository(store)
    status = repo.read_status(*_identity(store, notes)[:2])
    assert status["active_generation"] == active_before, "失败不许换掉已发布的那一代"
    assert status["revision"] == ready["result"]["revision"]
    # 改过的文档保持不可用：已发布的那一代里它还是旧哈希，不会冒充新稿就绪。
    old_hash = hashlib.sha256("灯塔。".encode("utf-8")).hexdigest()
    new_hash = hashlib.sha256("信标整夜没灭。".encode("utf-8")).hexdigest()
    stamp, _state = repo.document_stamps(active_before)["a.md"]
    assert stamp.content_hash == old_hash and stamp.content_hash != new_hash


def test_an_invalid_batch_is_reported_as_invalid_output(tmp_path, monkeypatch):
    store, notes = _project(tmp_path)
    _write(notes, "a.md", "灯塔。")
    job = _enqueue(store, notes, request_id="req-invalid")
    monkeypatch.setattr(story_rag, "_embed_texts", lambda s, texts, idf=None: ([[0.0, 0.0, 0.0]], "builtin-local"))
    settled = _worker(store, notes).run_once(job["job_id"])
    assert settled["status"] == "failed"
    assert settled["error"]["code"] == "rag_index_invalid_output", settled


def test_an_unknown_outcome_is_its_own_terminal_state_and_is_not_retried(tmp_path, monkeypatch):
    store, notes = _project(tmp_path)
    _write(notes, "a.md", "灯塔。")
    job = _enqueue(store, notes, request_id="req-unknown")

    def unknown(store_arg, texts, idf=None):
        raise RagIndexOutcomeUnknown("the embedding request was delivered but not confirmed")

    monkeypatch.setattr(story_rag, "_embed_texts", unknown)
    settled = _worker(store, notes).run_once(job["job_id"])

    assert settled["status"] == "outcome_unknown", settled
    assert settled["error"]["code"] == "rag_index_outcome_unknown"
    assert DurableJobService(store).get(job["job_id"])["status"] == "outcome_unknown"
    # 不自动重试：再跑一次不能把它变回 queued/running
    assert _worker(store, notes).run_once(job["job_id"]) is None


def test_a_lost_lease_rolls_back_the_publication(tmp_path, monkeypatch):
    store, notes = _project(tmp_path)
    _write(notes, "a.md", "灯塔。")
    published = _worker(store, notes).run_once(_enqueue(store, notes, request_id="req-first")["job_id"])
    active_before = published["result"]["active_generation"]
    revision_before = RagIndexRepository(store).read_status(*_identity(store, notes)[:2])["revision"]

    _write(notes, "b.md", "新材料。")
    # 换模型 ⇒ 新 generation ⇒ 这一次真的要走"发布"那一步，才量得到指针切换与 finish 同进退。
    import dataclasses

    original_spec = story_rag.embedding_spec
    monkeypatch.setattr(
        story_rag, "embedding_spec",
        lambda inner, **kwargs: dataclasses.replace(
            original_spec(inner, **kwargs), model="storyide-local-hash-384-v3"
        ),
    )
    job = _enqueue(store, notes, request_id="req-lease")
    original_finish = DurableJobService.finish

    def flaky(self, job_id, lease_token, *, result=None, error=None, status=None):
        if result is not None and error is None:
            raise JobError("lease_invalid")
        return original_finish(self, job_id, lease_token, result=result, error=error, status=status)

    monkeypatch.setattr(DurableJobService, "finish", flaky)
    settled = _worker(store, notes).run_once(job["job_id"])

    # 跨库不能共用 SQLite 事务；finish 失败时用 CAS 补偿恢复旧 generation。
    assert settled["status"] == "failed", settled
    status = RagIndexRepository(store).read_status(*_identity(store, notes)[:2])
    assert status["active_generation"] == active_before, "finish 失败必须把指针切换一起回滚"
    assert status["revision"] > revision_before, "补偿也必须推进修订，避免重用中间发布状态"


def test_the_failure_classifier_separates_the_states_that_matter():
    from backend.story_rag_index_jobs import classify_refresh_failure

    assert classify_refresh_failure(RagIndexOutcomeUnknown("x"))["code"] == "rag_index_outcome_unknown"
    assert classify_refresh_failure(TimeoutError("provider timed out"))["code"] == "rag_index_provider_unavailable"
    assert classify_refresh_failure(ValueError("embedding provider unavailable"))["code"] == "rag_index_provider_unavailable"
    assert classify_refresh_failure(ValueError("embedding provider returned an invalid vector batch"))["code"] == "rag_index_invalid_output"


def test_a_model_change_before_the_run_makes_the_job_stale(tmp_path, monkeypatch):
    """入队之后、执行之前换模型：任务的旧身份与当前头不一致，发布必须被拒。"""

    import dataclasses

    store, notes = _project(tmp_path)
    _write(notes, "a.md", "灯塔。")
    ready = _worker(store, notes).run_once(_enqueue(store, notes, request_id="req-ok")["job_id"])
    active_before = ready["result"]["active_generation"]
    root_key, config_before, _revision = _identity(store, notes)

    _write(notes, "b.md", "新材料。")
    job = _enqueue(store, notes, request_id="req-mid")  # 用旧身份入队
    original_spec = story_rag.embedding_spec
    monkeypatch.setattr(
        story_rag, "embedding_spec",
        lambda inner, **kwargs: dataclasses.replace(
            original_spec(inner, **kwargs), model="storyide-local-hash-384-v3"
        ),
    )

    settled = _worker(store, notes).run_once(job["job_id"])
    assert settled["status"] == "failed", settled
    assert settled["error"]["code"] == "rag_index_stale"
    status = RagIndexRepository(store).read_status(root_key, config_before)
    assert status["active_generation"] == active_before, "身份变了的那一代不许被发布"


def test_a_canceled_job_is_not_executed(tmp_path):
    store, notes = _project(tmp_path)
    _write(notes, "a.md", "灯塔。")
    job = _enqueue(store, notes, request_id="req-cancel")
    DurableJobService(store).cancel(job["job_id"])
    assert _worker(store, notes).run_once(job["job_id"]) is None
    assert DurableJobService(store).get(job["job_id"])["status"] == "canceled"


def test_a_deleted_project_cannot_be_revived_by_a_late_job(tmp_path):
    store, notes = _project(tmp_path)
    _write(notes, "a.md", "灯塔。")
    job = _enqueue(store, notes, request_id="req-deleted")

    with store.transaction(immediate=True) as connection:
        connection.execute("DELETE FROM projects WHERE id = ?", (store.project_id,))

    settled = _worker(store, notes).run_once(job["job_id"])
    assert settled["status"] == "failed", settled
    assert settled["error"]["code"] == "rag_index_stale"
    with store._connect() as connection:
        assert connection.execute(
            "SELECT count(*) FROM projects WHERE id = ?", (store.project_id,)
        ).fetchone()[0] == 0
    index_store = RagIndexRepository(store).store
    with index_store._connect() as connection:
        tables = {
            str(row[0])
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
    if "story_rag_index_heads" in tables:
        with index_store._connect() as connection:
            assert connection.execute(
                "SELECT count(*) FROM story_rag_index_heads WHERE project_id = ?", (store.project_id,)
            ).fetchone()[0] == 0, "迟到的任务不许重建索引头"
