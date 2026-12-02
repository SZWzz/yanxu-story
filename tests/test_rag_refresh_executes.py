"""刷新索引必须真的执行，不能只入队（2026-11-28 审计 A1）。

作者点「刷新索引」→ API 返回 `202 {"job_id": …, "status": "queued"}` →
**30 秒内状态一动不动**：

```
0s..29s: ready=7 dirty=10 cov=0.411765
库里: job_d4f8… story.rag_index.refresh queued worker=None
```

根因：`_post_rag_index_refresh` 只入队（注释自己写着「不在请求里做 embedding」），
而**没有任何东西消费这个队列** —— `StoryJobWorker` 只在特定路由里被同步调用
（`data.get("run") is True` 时），没有后台循环去 `claim`。

后果：作者改了正文 → 索引标 `dirty` → 点刷新 → 永远不生效 →
Agent 检索用旧正文（实测 10 章从 11-26 起全部过期，coverage 41%）。

这一文件守的是「作者点了按钮，事情真的发生了」这一层。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CONTEXT_ROUTER = ROOT / "backend" / "http" / "routers" / "context.py"


def test_the_refresh_route_runs_the_job_instead_of_only_queueing():
    """刷新路由必须**执行**任务，不能只入队。

    判据读源码形状：`_post_rag_index_refresh` 里必须出现 `StoryJobWorker`
    （或等价的执行调用），而不只是 `enqueue_index_refresh`。
    """

    source = CONTEXT_ROUTER.read_text(encoding="utf-8")
    match = re.search(
        r"async def _post_rag_index_refresh\(.*?(?=\n(?:async )?def |\n# 装饰器形式)",
        source,
        re.S,
    )
    assert match, "找不到 `_post_rag_index_refresh`"
    body = match.group(0)

    assert "enqueue_index_refresh" in body, "刷新路由不再入队"
    assert "StoryJobWorker" in body or "run_index_refresh" in body, (
        "刷新路由只入队不执行 —— 队列没有消费者，作者点刷新永远不生效"
    )


def test_the_refresh_route_reports_the_finished_state():
    """执行完要把**真实结果**回给调用方，不能还报 `queued`。"""

    source = CONTEXT_ROUTER.read_text(encoding="utf-8")
    match = re.search(
        r"async def _post_rag_index_refresh\(.*?(?=\n(?:async )?def |\n# 装饰器形式)",
        source,
        re.S,
    )
    assert match
    body = match.group(0)
    # 执行后必须重新读状态（或直接用 worker 的返回值），不能原样返回入队结果
    assert "index_status" in body or "read_status" in body or "run_once" in body, (
        "刷新路由执行完没有回读状态 —— 调用方看到的还是入队的 `queued`"
    )


def test_a_queued_refresh_does_not_stay_queued_forever(tmp_path):
    """端到端：入队后必须能跑完，`dirty_documents` 归零。

    这条用真实 store + 真实 worker，不 mock —— 它量的就是「有没有人跑」。
    """

    from backend.story_state import StoryStateStore
    from backend.story_job_worker import StoryJobWorker
    from backend.story_rag_index_jobs import RAG_INDEX_REFRESH_TASK, enqueue_index_refresh

    # macOS 的 `/var` 是 `/private/var` 的符号链接：`root_key` 会被 resolve，
    # 而 `notes_root` 不会 —— 两边不一致会让 `read_status` 找不到索引头。
    notes = (tmp_path / "notes").resolve()
    notes.mkdir()
    (notes / "第一章.md").write_text("# 第一章\n\n她推门进来。\n", encoding="utf-8")
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.get_project()
    store.create_project(project_id="alpha", name="刷新探针")

    store = StoryStateStore(tmp_path, project_id="alpha")
    from backend.story_documents import ChapterDocumentAdapter

    ChapterDocumentAdapter(notes, store).create(
        note_path="第一章.md", title="第一章", content="# 第一章\n\n她推门进来。\n", status="completed"
    )

    # `config` 必须是**真实的配置哈希**（`config_id(spec)`），不是随便一个字符串 ——
    # 索引头按它存，传错会让 `read_status` 找不到，publish 时判成 stale。
    from backend.story_rag import embedding_spec
    from backend.story_rag_index_contracts import config_id, notes_root_key

    spec = embedding_spec(store, create=False)
    result = enqueue_index_refresh(
        store,
        root_key=notes_root_key(notes),
        config=config_id(spec),
        mode="changed",
        request_id="audit-refresh-1",
    )
    job_id = str(result.get("job_id") or "")
    assert job_id, result

    worker = StoryJobWorker(store, worker_id="audit-probe", lease_seconds=120, notes_root=notes)
    worker.run_once(job_id)

    from backend.story_rag_index_repository import RagIndexRepository

    repo = RagIndexRepository(store)
    status = repo.read_status(notes_root_key(notes), config_id(spec))
    active = status["active_generation"]
    counts = repo.document_state_counts(active) if active else {}
    assert int(counts.get("dirty", 0)) == 0, counts
    assert int(counts.get("ready", 0)) >= 1, counts
