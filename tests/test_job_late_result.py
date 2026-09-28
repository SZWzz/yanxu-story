"""K07 片4：取消与迟到重算 —— 迟到的结果不许盖掉已经成立的那次状态变更。

形状是读出来的：`backend/story_jobs.py#DurableJobService.finish` 先 `SELECT … status='running'
AND lease_token=?` 看过一眼，再 `UPDATE … WHERE id=? AND project_id=?` 落笔 ——
**落笔那一句没有重复它自己刚检查过的那两个条件**。于是任何在这两条语句之间提交的状态变更
（作者点了取消、另一个 worker 抢到了同一条、租约到期被回收）都会被这次结算盖掉：
行上写着 `succeeded`、事件流里最后一条却写着 `canceled`，或者反过来。
这一族就是 §6 K07 那句"另测取消和迟到重算结果"，也是退出条款"失败有可诊断状态"的反面。

判据不依赖真并发时序：用一个连接代理把"另一头的那次变更"精确插到 SELECT 与 UPDATE 中间，
插的语句与产品自己的 `cancel`/`claim` 落笔完全一样。
"""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

import pytest

from backend.story_jobs import DurableJobService, JobError
from backend.story_state import StoryStateStore


class _InterruptingConnection:
    """把一次外部状态变更插在 finish/claim 的"看过一眼"与"落笔"之间。"""

    def __init__(self, connection, db_path, project_id, job_id, trigger: str, holder: dict) -> None:
        self._connection = connection
        self._db_path = db_path
        self._project_id = project_id
        self._job_id = job_id
        self._trigger = trigger
        self._holder = holder
        self.fired = False

    def __getattr__(self, name):
        return getattr(self._connection, name)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return self._connection.__exit__(exc_type, exc, tb)

    def execute(self, sql, parameters=()):
        result = self._connection.execute(sql, parameters)
        text = " ".join(str(sql).split()).upper()
        if self.fired or not self._job_id:
            return result
        holder = self._holder
        if self._trigger == "cancel" and text.startswith(
            "SELECT * FROM STORY_JOBS WHERE ID = ? AND PROJECT_ID = ? AND STATUS = 'RUNNING' AND LEASE_TOKEN = ?"
        ):
            # 作者在 worker 结算的同一瞬间点了取消：这一句写的就是 `cancel()` 落笔的那一句
            self.fired = True
            holder["fired"] = True
            with sqlite3.connect(self._db_path) as other:
                other.execute(
                    """
                    UPDATE story_jobs SET status = 'canceled', lease_token = NULL, lease_expires_at = NULL,
                        worker_id = NULL, updated_at = datetime('now')
                    WHERE id = ? AND project_id = ?
                    """,
                    (self._job_id, self._project_id),
                )
                other.execute(
                    """
                    INSERT INTO story_job_events (job_id, seq, project_id, event_type, payload_json, created_at)
                    VALUES (?, (SELECT COALESCE(MAX(seq), 0) + 1 FROM story_job_events WHERE job_id = ?),
                            ?, 'canceled', '{}', datetime('now'))
                    """,
                    (self._job_id, self._job_id, self._project_id),
                )
                other.commit()
        elif self._trigger == "steal" and text.startswith(
            "SELECT * FROM STORY_JOBS WHERE PROJECT_ID = ? AND ID = ? AND STATUS = 'QUEUED'"
        ):
            # 另一个 worker 在我们和这条 job 之间抢走了它
            self.fired = True
            holder["fired"] = True
            with sqlite3.connect(self._db_path) as other:
                other.execute(
                    """
                    UPDATE story_jobs SET status = 'running', worker_id = 'other-worker',
                        lease_token = 'other-token', lease_expires_at = datetime('now', '+60 seconds'),
                        updated_at = datetime('now')
                    WHERE id = ? AND project_id = ? AND status = 'queued'
                    """,
                    (self._job_id, self._project_id),
                )
                other.commit()
        elif self._trigger == "steal-scan" and text.startswith(
            "SELECT * FROM STORY_JOBS WHERE PROJECT_ID = ? AND STATUS = 'QUEUED' ORDER BY CREATED_AT, ID LIMIT 1"
        ):
            # worker 只是来讨活（没点名哪条 job）：扫描挑中的那一条在落笔前被别人拿走。
            # 用**同一条 ORDER BY**去找回那一行，不假设"最早的那条"是谁 —— created_at 同秒时要按 id 排。
            self.fired = True
            holder["fired"] = True
            with sqlite3.connect(self._db_path) as other:
                victim = other.execute(
                    """
                    SELECT id FROM story_jobs WHERE project_id = ? AND status = 'queued'
                    ORDER BY created_at, id LIMIT 1
                    """,
                    (self._project_id,),
                ).fetchone()
                if victim is not None:
                    holder["stolen"] = victim[0]
                    other.execute(
                        """
                        UPDATE story_jobs SET status = 'running', worker_id = 'other-worker',
                            lease_token = 'other-token', lease_expires_at = datetime('now', '+60 seconds'),
                            updated_at = datetime('now')
                        WHERE id = ? AND project_id = ? AND status = 'queued'
                        """,
                        (victim[0], self._project_id),
                    )
                    other.commit()
        return result


def _service(tmp_path, monkeypatch, trigger, holder):
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.get_project()
    service = DurableJobService(store)
    real_connect = StoryStateStore._connect

    def patched(self):
        connection = real_connect(self)
        if holder.get("job_id") and getattr(self, "_race_arm", False):
            return _InterruptingConnection(connection, str(self.db_path), self.project_id, holder["job_id"], trigger, holder)
        return connection

    monkeypatch.setattr(StoryStateStore, "_connect", patched)
    return store, service


def _arm(store, holder, job_id):
    """只给这一条 job 装拦截：结算/领取用的那个 store 实例带标记，别的路径不受影响。"""
    store._race_arm = True
    holder["job_id"] = job_id


def test_a_cancel_that_lands_mid_finalize_is_not_overwritten_by_the_late_result(tmp_path, monkeypatch):
    holder: dict = {}
    store, service = _service(tmp_path, monkeypatch, "cancel", holder)
    job = service.enqueue(task="audit", input={"chapter": "0001"}, idempotency_key="race-cancel-1")
    claimed, token = service.claim(worker_id="w1", job_id=job["id"])

    _arm(store, holder, job["id"])
    with pytest.raises(JobError, match="lease_invalid"):
        service.finish(job["id"], token, result={"text": "迟到的正文"})
    assert holder.get("fired"), "拦截没触发：这条判据在空转，什么都没测到"

    fresh = service.get(job["id"])
    assert fresh["status"] == "canceled", fresh
    assert not fresh["result"], f"取消之后还把迟到结果写进行里：{fresh['result']}"
    events = [event["event_type"] for event in service.events(job["id"])]
    assert events[-1] == "canceled", f"行与事件流各说一套：{events}"


def test_a_stolen_claim_is_refused_instead_of_handing_out_a_dead_lease(tmp_path, monkeypatch):
    holder: dict = {}
    store, service = _service(tmp_path, monkeypatch, "steal", holder)
    job = service.enqueue(task="audit", input={"chapter": "0002"}, idempotency_key="race-claim-1")

    _arm(store, holder, job["id"])
    with pytest.raises(JobError, match="already_claimed"):
        service.claim(worker_id="w2", job_id=job["id"])
    assert holder.get("fired"), "拦截没触发：这条判据在空转，什么都没测到"

    fresh = service.get(job["id"])
    assert fresh["worker_id"] == "other-worker", fresh
    assert fresh["lease_token"] == "other-token", fresh


def test_a_worker_that_loses_a_race_gets_the_next_job_instead_of_an_error(tmp_path, monkeypatch):
    """讨活的 worker（没点名 job_id）抢输一条 ⇒ 应当拿到下一条，而不是吃一句 `already_claimed`。

    2026-09-27 在负载下实测到的形状（不是推断）：8 条线程 × 4 轮，每轮只有 1~2 条领到活、其余全部
    `already_claimed`，而 `claim()` 一次只给一条 ⇒ **队列在竞争下排不空**，6 条 job 里总有 1 条停在
    `queued`（`test_real_threads_contending_for_jobs_never_both_own_the_same_one` 在整套里就是这么红的，
    空机器上跑得绿是因为抢输的次数少）。
    点名要某一条 job 的那一支**语义不动**：抢不到就是 `already_claimed`（`test_a_stolen_claim_is_refused…` 钉着）。
    """
    holder: dict = {}
    store, service = _service(tmp_path, monkeypatch, "steal-scan", holder)
    first = service.enqueue(task="audit", input={"chapter": "0001"}, idempotency_key="race-scan-1")
    second = service.enqueue(task="audit", input={"chapter": "0002"}, idempotency_key="race-scan-2")
    _arm(store, holder, first["id"])

    claimed = service.claim(worker_id="w1")
    assert holder.get("fired"), "拦截没触发：这条判据在空转，什么都没测到"
    assert claimed is not None, "抢输一条就不给活了 —— 那正是负载下队列排不空的那一步"
    row, token = claimed
    assert row["id"] == second["id"], f"该给下一条，却给了 {row['id']}"
    assert row["worker_id"] == "w1" and row["lease_token"] == token, row

    stolen = service.get(first["id"])
    assert stolen["worker_id"] == "other-worker" and stolen["lease_token"] == "other-token", (
        f"被别人拿走的那条被我们改了：{stolen}"
    )
    # 抢输那一趟不许留下"我也领过它"的痕迹。（拦截器是拿裸 UPDATE 演的"别人抢先落笔"，
    # 所以这一条的事件流里只有 enqueue 那一笔 `queued` —— 我第一版把它写成期待一笔 other-worker 的
    # `running`，红在自己身上：那是判据写错，不是产品缺陷。）
    kinds = [(event["event_type"], str(event.get("payload_json") or "")) for event in service.events(first["id"])]
    assert [kind for kind, _ in kinds] == ["queued"], f"抢输的一趟留下了领取痕迹：{kinds}"
    assert not any("w1" in payload for _, payload in kinds), kinds


def test_an_interrupted_rebuild_leaves_no_half_refreshed_index(tmp_path, monkeypatch):



    """重建中途炸掉不许留下"半新半旧还标着已刷新"：要么全对，要么下次照样重算。"""

    from backend import story_rag
    from backend.story_state import StoryStateStore as Store

    store = Store(tmp_path, project_id="alpha")
    store.get_project()
    notes = tmp_path / ".storyide" / "projects" / "alpha" / "notes"
    (notes / "章节").mkdir(parents=True)
    for name, text in (("0001", "灯塔熄了一刻。"), ("0002", "示例人物把账簿压在舱板下面。"), ("0003", "盐帮的人来了两次。")):
        (notes / "章节" / f"{name}.md").write_text(f"# 第{name}章\n\n{text}\n", encoding="utf-8")

    baseline = story_rag.ensure_rag_index(notes, store)
    with store._connect() as connection:
        rows_before = connection.execute(
            "SELECT path, content_hash FROM story_rag_chunks WHERE project_id = ? ORDER BY path, chunk_index",
            (store.project_id,),
        ).fetchall()
        snapshot_before = [(str(row["path"]), str(row["content_hash"])) for row in rows_before]
    assert baseline["chunk_count"] >= 3, baseline

    # 改两篇，然后让嵌入在写完一半时炸
    (notes / "章节" / "0001.md").write_text("# 第1章\n\n信标整夜没灭。\n", encoding="utf-8")
    (notes / "章节" / "0002.md").write_text("# 第2章\n\n账簿被翻出来了。\n", encoding="utf-8")

    def explode(_store, _texts):
        raise RuntimeError("嵌入服务在半路断了")

    monkeypatch.setattr(story_rag, "_embed_texts", explode)
    with pytest.raises(RuntimeError):
        story_rag.ensure_rag_index(notes, store)

    with store._connect() as connection:
        rows_after = connection.execute(
            "SELECT path, content_hash FROM story_rag_chunks WHERE project_id = ? ORDER BY path, chunk_index",
            (store.project_id,),
        ).fetchall()
    assert [(str(row["path"]), str(row["content_hash"])) for row in rows_after] == snapshot_before, (
        "中断的重算把表改成了半新半旧：下一次检索会把没算完的那半当已刷新"
    )


def test_real_threads_contending_for_jobs_never_both_own_the_same_one(tmp_path):
    """真并发那一格：起线程、各开自己的连接抢同一批 job，不许两条线程都"领到"同一条。

    上面几条判据用的是受控插桩（把对手那次写提前写进去）—— 那测的是"落笔会不会重复它的检查"，
    不等于并发真的跑过。这一条不插桩：8 条线程同时开始，各自**反复讨活直到没有**，
    要求**成功的领取互不重叠**、每一条成功领取的租约**只能结算一次**、并且
    **抢输不该以异常收场**（这一句是 2026-09-27 负载下复现出来的：见
    `test_a_worker_that_loses_a_race_gets_the_next_job_instead_of_an_error` 的机制说明）。
    """

    import threading

    store = StoryStateStore(tmp_path, project_id="alpha")
    store.get_project()
    service = DurableJobService(store)
    job_ids = [
        service.enqueue(task="audit", input={"chapter": f"{index:04d}"}, idempotency_key=f"threads-{index}")["id"]
        for index in range(6)
    ]

    rounds = 4
    for round_index in range(rounds):
        start = threading.Barrier(8)
        won: list[tuple[str, str, str]] = []  # (job_id, worker_id, token)
        errors: list[str] = []
        lock = threading.Lock()

        def compete(worker: int) -> None:
            # 每条线程自己一个 store：连接不共用，才是真并发下的两个 worker。
            # 而且每条线程**讨活讨到说没有为止** —— 生产里 worker 就是这个形状
            # （`story_job_worker.run_once` 被泵循环反复调）。一次 claim 只给一条活是性质，
            # 但抢输那一条不该把 worker 撵出去：那正是负载下队列排不空的机制。
            mine = DurableJobService(StoryStateStore(tmp_path, project_id="alpha"))
            start.wait()
            for _attempt in range(12):
                try:
                    claimed = mine.claim(worker_id=f"w{worker}")
                except JobError as exc:
                    with lock:
                        errors.append(f"w{worker}: {type(exc).__name__}: {exc}")
                    return
                if claimed is None:
                    return
                row, token = claimed
                with lock:
                    won.append((row["id"], f"w{worker}", token))

        threads = [threading.Thread(target=compete, args=(index,)) for index in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        assert errors == [], f"第 {round_index + 1} 轮有 worker 吃到异常：{errors}"
        claimed_ids = [job_id for job_id, _, _ in won]
        assert len(claimed_ids) == len(set(claimed_ids)), (
            f"第 {round_index + 1} 轮有 job 被两条线程同时领走：{claimed_ids}"
        )
        for job_id, worker, token in won:
            settled = service.finish(job_id, token, result={"worker": worker})
            assert settled["status"] == "succeeded", settled
            # 同一把租约第二次结算必须被拒：结算不是幂等的"再写一次"
            with pytest.raises(JobError, match="lease_invalid"):
                service.finish(job_id, token, result={"worker": "迟到者"})

    fresh = {job_id: service.get(job_id) for job_id in job_ids}
    assert all(row["status"] == "succeeded" for row in fresh.values()), {
        job_id: row["status"] for job_id, row in fresh.items()
    }
    late = [job_id for job_id, row in fresh.items() if (row["result"] or {}).get("worker") == "迟到者"]
    assert not late, f"第二次结算虽然被拒，结果却已经改进去了：拒要拒彻底（{late}）"


def _child_events(proc) -> list[dict]:
    lines = [line.strip() for line in proc.stdout.readlines() if line.strip()]
    proc.wait(timeout=60)
    assert proc.returncode == 0, f"子 worker 退出码 {proc.returncode}：{lines}"
    events = []
    for line in lines:
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            raise AssertionError(f"子 worker 打印了非 JSON 行，判据读不到形状：{line!r}") from None
    return events


def test_a_heartbeat_only_moves_the_lease_of_the_worker_that_holds_it(tmp_path):
    """`heartbeat` 只许动持票人自己那一行 —— 拿错票的人连 `updated_at` 都不该碰。

    DEV-20260926-022 记的是"heartbeat/retry 只读码看过"。这一格把它变成读数：
    持票人续期 ⇒ `True` 且 `lease_expires_at` 往后走；换一把错票去续 ⇒ `False`，
    并且**整行逐字节不变**（不是"状态没变"那么松：`updated_at` 一旦被人碰过，
    作者读到的"这条 job 什么时候动过"就开始说谎）。
    """
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.get_project()
    service = DurableJobService(store)
    job = service.enqueue(task="audit", input={"chapter": "h1"}, idempotency_key="hb-1")
    row, token = service.claim(worker_id="w1", job_id=job["id"])

    moved = service.heartbeat(job["id"], token, lease_seconds=120)
    after = service.get(job["id"])
    assert moved is True, after
    assert str(after["lease_expires_at"]) > str(row["lease_expires_at"]), (
        f"续期没把租约推后：{row['lease_expires_at']} → {after['lease_expires_at']}"
    )

    before = dict(after)
    assert service.heartbeat(job["id"], "别人的票", lease_seconds=120) is False
    untouched = service.get(job["id"])
    assert {k: str(v) for k, v in untouched.items()} == {k: str(v) for k, v in before.items()}, (
        f"拿错票的那一趟改了行：{ {k: (before[k], untouched[k]) for k in untouched if before.get(k) != untouched.get(k)} }"
    )


def test_a_heartbeat_cannot_reach_a_job_that_is_already_over(tmp_path):
    """取消/结算之后的续期必须被拒，且不许把行拖回 running。

    **牙检说明（N2 存活）**：把 heartbeat 的 `status = 'running'` 那一半改成永不匹配，这条判据仍然绿 ——
    因为真正挡住旧持票人的是"进入终态时租约已被清空"（`cancel`/`finish` 都把 `lease_token` 写成 NULL），
    状态那一半在此是**重复层**，不是被验到的那道。所以这条判据改成把**机制**写出来：
    终态之后 `lease_token`/`worker_id` 都不在，续期与迟到结算各回各的拒。留着状态条件是防御将来新增"不清租约的终态"，
    但那是读码理由，不冒充实测覆盖。
    """
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.get_project()
    service = DurableJobService(store)
    canceled = service.enqueue(task="audit", input={"chapter": "h2"}, idempotency_key="hb-cancel")
    _, cancel_token = service.claim(worker_id="w1", job_id=canceled["id"])
    service.cancel(canceled["id"])
    row = service.get(canceled["id"])
    assert row["status"] == "canceled" and row["lease_token"] is None and row["worker_id"] is None, row
    assert service.heartbeat(canceled["id"], cancel_token) is False, "取消之后的续期成功了"
    assert service.get(canceled["id"])["status"] == "canceled", "续期把取消的行救回去了"

    done = service.enqueue(task="audit", input={"chapter": "h3"}, idempotency_key="hb-done")
    _, done_token = service.claim(worker_id="w1", job_id=done["id"])
    service.finish(done["id"], done_token, result={"ok": True})
    fresh = service.get(done["id"])
    assert fresh["status"] == "succeeded" and fresh["lease_token"] is None and fresh["worker_id"] is None, fresh
    assert service.heartbeat(done["id"], done_token) is False, "结算之后的续期成功了"


def test_an_expired_lease_becomes_outcome_unknown_instead_of_a_silent_handover(tmp_path):
    """租约到期**不是**"换个人接着跑"：那一趟模型请求到底发生没发生，系统不知道，就得写成 `outcome_unknown`。

    我第一版把这一格写成"过期 ⇒ 另一个 worker 领到同一条"，红在前提上 —— `_recover_expired` 落的是
    `outcome_unknown` + 清 worker/租约，并且追加一笔事件（判据写错，不是产品缺陷；改成量真正的语义）。
    这一族要钉的是三件事：状态与理由分得开、旧持票人从此既不能续期也不能结算、作者面读得到那一次到底怎么没了。
    """
    from datetime import datetime, timedelta, timezone

    store = StoryStateStore(tmp_path, project_id="alpha")
    store.get_project()
    service = DurableJobService(store)
    job = service.enqueue(task="audit", input={"chapter": "h4"}, idempotency_key="hb-handover")
    _, old_token = service.claim(worker_id="w1", job_id=job["id"])
    # 过期要按**产品自己写的格式**造，不能用 sqlite 的 `datetime('now')`：
    # 那是 "2026-09-27 13:13:39"（空格分隔、无时区后缀），而列里存的是 ISO 微秒带偏移，
    # 混用之后"到没到期"变成字符串比大小的巧合，量的就不是那件事了。
    expired = (datetime.now(timezone.utc) - timedelta(seconds=30)).isoformat(timespec="microseconds")
    with store._connect() as connection:
        connection.execute("UPDATE story_jobs SET lease_expires_at = ? WHERE id = ?", (expired, job["id"]))

    assert service.recover_expired() == [job["id"]], "过期租约没被回收"
    fresh = service.get(job["id"])
    assert fresh["status"] == "outcome_unknown", fresh
    assert str((fresh.get("error") or {}).get("reason")) == "lease_expired", fresh
    assert fresh["worker_id"] is None and fresh["lease_token"] is None, fresh
    assert service.heartbeat(job["id"], old_token) is False, "旧持票人还能续一张已经作废的租约"
    with pytest.raises(JobError, match="lease_invalid"):
        service.finish(job["id"], old_token, result={"worker": "迟到的 w1"})
    kinds = [event["event_type"] for event in service.events(job["id"])]
    assert kinds == ["queued", "running", "outcome_unknown"], f"事件流与账不符：{kinds}"
    # 结果不明不许由系统替作者决定重跑（同一句性质在 retry 那两条判据里）
    with pytest.raises(JobError, match="outcome_unknown_requires_manual_review"):
        service.retry(job["id"], idempotency_key="hb-handover-2")


def test_retry_carries_the_bindings_forward_and_counts_the_attempt(tmp_path):
    """重试是**新起一行**：章/版本/输入指纹必须原样带过去，attempt 前进一格，旧行留在 failed。

    §5.3 要的是"只重算受影响项"与"账实相符"：如果重试把那次的输入绑定丢了，
    第二次跑的就是另一份材料，而作者看到的是同一个任务。
    """
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.get_project()
    service = DurableJobService(store)
    chapter = store.create_chapter(note_path="章节/h5.md", title="第5章", status="drafting")
    failed = service.enqueue(
        task="draft",
        input={"chapter": "h5", "prompt": "续写"},
        idempotency_key="rt-1",
        input_fingerprint="fp-h5",
        chapter_id=chapter["id"],
        chapter_revision_id="rev-1",
    )
    _, token = service.claim(worker_id="w1", job_id=failed["id"])
    service.finish(failed["id"], token, error={"code": "provider_unavailable", "message": "上游没答"})
    assert service.get(failed["id"])["status"] == "failed"

    again = service.retry(failed["id"], idempotency_key="rt-2")
    assert again["status"] == "queued" and again["attempt"] == 2, again
    for key, expected in (
        ("task", "draft"),
        ("input_fingerprint", "fp-h5"),
        ("chapter_id", chapter["id"]),
        ("chapter_revision_id", "rev-1"),
    ):
        assert again[key] == expected, f"重试把 {key} 弄丢了：{again[key]!r} != {expected!r}"
    assert again["input"] == {"chapter": "h5", "prompt": "续写"}, again["input"]
    assert service.get(failed["id"])["status"] == "failed", "重试顺手改了那一行失败的账"


def test_retry_refuses_the_statuses_that_are_not_mine_to_retry(tmp_path):
    """没失败的、正在跑的、结果不明的 —— 三种都要各自拒，理由还不能混成一句。

    §8 那条纪律说的是 `unknown` 是**状态**不是错误：把"结果不明"当成可重试，
    等于允许系统替作者猜那一次模型调用到底发生没发生。
    """
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.get_project()
    service = DurableJobService(store)
    ok = service.enqueue(task="audit", input={"chapter": "r1"}, idempotency_key="rt-ok")
    _, ok_token = service.claim(worker_id="w1", job_id=ok["id"])
    service.finish(ok["id"], ok_token, result={"ok": True})
    with pytest.raises(JobError, match="job_not_retryable"):
        service.retry(ok["id"], idempotency_key="rt-ok-2")

    running = service.enqueue(task="audit", input={"chapter": "r2"}, idempotency_key="rt-run")
    service.claim(worker_id="w1", job_id=running["id"])
    with pytest.raises(JobError, match="job_not_retryable"):
        service.retry(running["id"], idempotency_key="rt-run-2")

    unknown = service.enqueue(task="audit", input={"chapter": "r3"}, idempotency_key="rt-unk")
    _, unknown_token = service.claim(worker_id="w1", job_id=unknown["id"])
    service.finish(unknown["id"], unknown_token, status="outcome_unknown", error={"code": "timeout"})
    with pytest.raises(JobError, match="outcome_unknown_requires_manual_review"):
        service.retry(unknown["id"], idempotency_key="rt-unk-2")
    assert service.get(unknown["id"])["status"] == "outcome_unknown"
    with pytest.raises(JobError, match="job_not_found"):
        service.retry("job_不存在", idempotency_key="rt-ghost")


def test_retries_of_one_failed_job_are_serialized_and_follow_attempt_lineage(tmp_path):
    """一个失败任务只能有一条活动重试，后续 attempt 沿事件记录的血缘递增。

    不加表结构：父任务事件流记录新 retry job ID，因此写事务能串行检查整条链；
    ZIP / Story Commit 工作流快照也继续携带这条血缘。
    """
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.get_project()
    service = DurableJobService(store)
    failed = service.enqueue(task="audit", input={"chapter": "r4"}, idempotency_key="dbl-1")
    _, token = service.claim(worker_id="w1", job_id=failed["id"])
    service.finish(failed["id"], token, error={"code": "boom", "message": "炸了"})

    first = service.retry(failed["id"], idempotency_key="dbl-2")
    repeated = service.retry(failed["id"], idempotency_key="dbl-2")
    assert repeated["id"] == first["id"], "相同幂等键重放必须回到已排队的重试行"
    with pytest.raises(JobError, match="retry_already_in_progress"):
        service.retry(failed["id"], idempotency_key="dbl-3")

    assert first["attempt"] == 2, first
    _, retry_token = service.claim(worker_id="w2", job_id=first["id"])
    service.finish(first["id"], retry_token, error={"code": "boom-again"})

    third = service.retry(first["id"], idempotency_key="dbl-4")
    assert third["attempt"] == 3, third

    # 即使调用方仍持有最初失败行，血缘遍历也不会再造出第二个 attempt=3。
    with pytest.raises(JobError, match="retry_already_in_progress"):
        service.retry(failed["id"], idempotency_key="dbl-5")
    links = [event for event in service.events(failed["id"]) if event["event_type"] == "retry_created"]
    assert len(links) == 1, links
    assert links[0]["payload"]["retry_job_id"] == first["id"], links


def test_concurrent_retries_of_one_failed_job_create_only_one_active_child(tmp_path):
    import threading

    store = StoryStateStore(tmp_path, project_id="alpha")
    store.get_project()
    service = DurableJobService(store)
    failed = service.enqueue(task="audit", input={"chapter": "r5"}, idempotency_key="race-retry-root")
    _, token = service.claim(worker_id="w0", job_id=failed["id"])
    service.finish(failed["id"], token, error={"code": "boom"})

    contenders = 8
    gate = threading.Barrier(contenders)
    results: list[tuple[str, object]] = []
    lock = threading.Lock()

    def retry(index: int) -> None:
        gate.wait()
        try:
            outcome: tuple[str, object] = (
                "created",
                service.retry(failed["id"], idempotency_key=f"race-retry-{index}"),
            )
        except JobError as exc:
            outcome = ("rejected", str(exc))
        with lock:
            results.append(outcome)

    workers = [threading.Thread(target=retry, args=(index,)) for index in range(contenders)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=10)
        assert not worker.is_alive(), "重试竞争线程没有退出"

    created = [value for kind, value in results if kind == "created"]
    rejected = [value for kind, value in results if kind == "rejected"]
    assert len(created) == 1, results
    assert len(rejected) == contenders - 1, results
    assert set(rejected) == {"retry_already_in_progress"}, results
    assert created[0]["attempt"] == 2
    active = service.list(status="queued")
    assert [item["id"] for item in active] == [created[0]["id"]], active


def test_two_real_processes_contending_never_both_own_the_same_job(tmp_path):
    """跨进程抢单：两个真 worker 进程各自一条连接，同一条 job 不许被两边都结算成自己的。

    这一格试的是 DEV-20260926-021 里明写没做的"进程级并发"：起真子进程走
    `tests/child_process.py`（仓库唯一允许起 Python 子进程的入口），四个进程在同一道门文件上等放行。

    **反向抽查的结果是绿的，所以这条判据没抓到双领**（把 `already_claimed` 守卫撤掉，
    24 条 job × 4 进程仍一次都没撞上 `SELECT`→`UPDATE` 那个亚毫秒窗口；
    同一条判据在线程版里是 3/3 红）。跨进程要撞进那个窗口得能在两条语句之间停住，
    而那需要插桩 —— 插桩版已经有了（本文件第一条）。所以本条**断言的是它真能断的那部分**：
    跨进程也不许重复结算、账实必须相符；"进程级双领"这一格按**未证**记在 DEV 记录里，
    不改判据去假装它有效。
    """

    from child_process import popen_python_child

    store = StoryStateStore(tmp_path, project_id="alpha")
    store.get_project()
    service = DurableJobService(store)
    # job 比进程多一轮：4 条进程要能各自反复抢到活，才会撞在同一个 SELECT 上；
    # 领到之后各睡 0.05 秒再去结算 —— 双领最贵的后果就在这里（同一份稿子被两个 worker 各跑一遍模型请求）
    job_ids = [
        service.enqueue(task="audit", input={"chapter": f"p{index}"}, idempotency_key=f"procs-{index}")["id"]
        for index in range(24)
    ]

    gate = tmp_path / "start-gate"
    child_script = str(Path(__file__).with_name("claim_jobs_child.py"))
    children = [
        popen_python_child([child_script, str(tmp_path), f"proc-{index}", "0.05", "30", str(gate)])
        for index in range(4)
    ]
    try:
        gate.touch()  # 四个子进程都在门口等这一步，起跑线对齐才可能撞进同一个 SELECT
        events = [event for child in children for event in _child_events(child)]
    finally:
        for child in children:
            if child.poll() is None:
                child.kill()

    claimed = [event["job_id"] for event in events if event["event"] == "claimed"]
    assert claimed, f"四个子 worker 一条都没领到，判据在空转：{events[:3]}"
    duplicates = sorted({job for job in claimed if claimed.count(job) > 1})
    assert not duplicates, (
        f"{len(duplicates)} 条 job 被不止一个进程领走（同一条稿子会被跑好几遍模型请求）：{duplicates}"
        # 注：撤掉守卫后这条在本机撞不出来（见上面文档串里的反向抽查），别把它当"进程级已验证"
    )

    settled = [event for event in events if event["event"] == "settled"]
    settled_jobs = [event["job_id"] for event in settled]
    assert len(settled_jobs) == len(set(settled_jobs)), f"同一条 job 被结算两次：{settled_jobs}"
    assert set(settled_jobs) == set(claimed), (
        f"领到了却没结算（或被拒）：claimed={len(claimed)} settled={len(settled)}"
    )
    for event in settled:
        row = service.get(event["job_id"])
        assert row["status"] == "succeeded" and row["result"]["worker"] == event["worker"], (
            f"账上写的是 {event}，行里却是 {row['status']} / {row['result']}"
        )
    refused = [event for event in events if event["event"] == "claim_refused"]
    # 这一行在 HEAD 上是**半成品**：赋了值却没有断言（仓库没有 lint 门，`ruff`/`flake8` 都不在，
    # 所以没有任何东西会为它报红 —— 见 DEV-20260927-044 里"死变量"那一段）。补上它本来要断言的性质：
    # 讨活的 worker（`claim(worker_id=…)`，没点名 job_id）**不该因为抢输而吃到异常**。
    # 撤掉 `#DurableJobService.claim` 里那条换下一条的循环，这一格与线程版同时红（电池 MX131）。
    assert not refused, f"抢输一次的 worker 被当成错误撵出去了：{refused[:3]}"
