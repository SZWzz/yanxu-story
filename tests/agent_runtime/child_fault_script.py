"""SA02 故障窗口的子进程夹具：在指定退出点**真实退出**，留下持久事实给新进程恢复。

用法（统一经 `tests/child_process.py`）：

    run_python_child(["-m", "tests.agent_runtime.child_fault_script", "--mode", MODE,
                      "--vault", VAULT, "--notes", NOTES, "--entity", ENTITY])

每个模式做**恰好**这一步然后 `os._exit(9)` —— 不是抛异常、也不是换一个服务实例，而是进程消失：

* `register_only`：登记孩子（关系 + 根额度划拨）之后、父 continuation 落库之前退出；
* `suspend_and_wait`：登记 + 父等待落库之后、孩子派发之前退出；
* `claim_and_die`：孩子 attempt 已领取（lease 还活着）、模型请求已开始时退出；
* `run_to_terminal`：孩子跑到终态（结果与划拨结算已提交），但父等待还没结算时退出；
* `batch_register_only`：**同一批次**登记两个孩子（一份 2-item 的 `child_wait`）后退出；
* `claim_and_die_silent`：领了孩子的 attempt、**没报用量**就断电（失联消耗不许当零成本）；
* `resume_claimed`：父续跑已领取（原调用结果已消费、孩子结果不会重跑）时退出；
* `cancel_then_result`：父取消之后，孩子 attempt 拿着旧 lease 写终态被 fencing 拒掉，然后退出。

脚本自己把仓库根放进 `sys.path`，不依赖继承的 `PYTHONPATH`。
"""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
# `tests/` 也要在路径上：子进程要 `import core_script`（脚本流解释器住在 tests/ 里）。不靠调用方
# 导出 PYTHONPATH —— 那会让「同一道门在有/没有环境变量时表现不同」，2026-10-19 的全量跑正是在
# 没有 PYTHONPATH 时把 17 条子进程用例报成了产品缺陷。
for _entry in (str(REPO_ROOT / "tests"), str(REPO_ROOT)):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

from backend.agent_child_runner import ReadonlyChildRunner  # noqa: E402
from backend.agent_store import AgentStore  # noqa: E402
from backend.agent_tools import AgentToolContext, AgentToolRegistry, build_story_tool_registry  # noqa: E402
from backend.story_state import StoryStateStore  # noqa: E402
from core_script import core_script  # noqa: E402

TURN_REQUEST_ID = "child-fault-turn"


def _parent_setup(vault: Path, notes: Path, entity_id: str, *, suspend: bool):
    story = StoryStateStore(vault, project_id="alpha")
    journal = AgentStore(story)
    session = journal.create_session(authorization_mode="auto")
    turn = journal.create_turn(session["id"], request_id=TURN_REQUEST_ID, prompt="整理资料冲突")
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="fault-parent")
    assert attempt is not None, "父 attempt 没能领取"
    if suspend:
        journal.persist_deferred_interaction(
            turn_id=turn["id"],
            attempt_id=str(attempt["id"]),
            pending={
                "kind": "child_wait",
                "items": [
                    {
                        "tool_call_id": "fault-call-1",
                        "tool_name": "delegate_readonly_analysis",
                        "args": {"instruction": "整理"},
                        "child_run_id": "",
                    }
                ],
                "batch_id": "fault-batch-1",
                "version": 1,
            },
            result_history=[],
            worker_id="fault-parent",
            lease_token=str(attempt["lease_token"]),
        )
    context = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=str(attempt["run_id"]),
        attempt_id=str(attempt["id"]),
        store=story,
        notes_root=notes,
        workspace_root=notes,
        operation_journal=journal,
        authorization_mode="auto",
        worker_id="fault-parent",
        lease_token=str(attempt["lease_token"]),
        context_snapshot={"scope": "author"},
    )
    return story, journal, session, turn, attempt, context


def _register(journal: AgentStore, story: StoryStateStore, notes: Path, context, entity_id: str):
    runner = ReadonlyChildRunner(
        registry=build_story_tool_registry(),
        journal=journal,
        story_store=story,
        notes_root=notes,
        # 故障窗口里那一格通常就是**收尾请求**（额度只剩一格）：答案指名它读到的资料，
        # 于是完成度是 complete 而不是 partial —— 这是 RB03 对“带来源结论”的结构要求。
        stream_fn=core_script(output_text=f"故障窗口里的只读结论：{entity_id} 已核。"),
        model=None,
        parent_context=context,
        scope_refs=(entity_id,),
        parent_remaining_budget=8.0,
        visible_tool_names=("get_material_detail", "write_chapter"),
        child_run_id_factory=lambda: "child-fault-1",
        material_reader=lambda ref: story.get_entity(str(ref)),
        call_id="fault-call-1",
        model_action_id="fault-action-1",
        root_task_id=str(context.turn_id),
    )
    return runner


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", required=True)
    parser.add_argument("--vault", required=True)
    parser.add_argument("--notes", required=True)
    parser.add_argument("--entity", required=True)
    parser.add_argument("--child", default="")
    # 额度反例用：孩子划拨多少、断电前**真的派发过**几次（逐次占用）。
    parser.add_argument("--child-budget", type=float, default=1.0)
    parser.add_argument("--charges", type=int, default=1)
    args = parser.parse_args()
    vault, notes = Path(args.vault), Path(args.notes)
    notes.mkdir(parents=True, exist_ok=True)
    mode = str(args.mode)

    if mode == "register_only":
        story, journal, session, turn, attempt, context = _parent_setup(vault, notes, args.entity, suspend=False)
        runner = _register(journal, story, notes, context, args.entity)
        started = asyncio.run(runner.start({"instruction": "整理", "material_refs": (args.entity,), "budget": 2.0}))
        assert started.get("status") == "waiting", started
        os._exit(9)

    if mode == "suspend_and_wait":
        story, journal, session, turn, attempt, context = _parent_setup(vault, notes, args.entity, suspend=False)
        runner = _register(journal, story, notes, context, args.entity)
        started = asyncio.run(runner.start({"instruction": "整理", "material_refs": (args.entity,), "budget": 2.0}))
        child_run_id = str(started["child_run_id"])
        # 父等待落库：孩子还在 `planned`，父任务释放执行槽。
        journal.persist_deferred_interaction(
            turn_id=turn["id"],
            attempt_id=str(attempt["id"]),
            pending={
                "kind": "child_wait",
                "items": [
                    {
                        "tool_call_id": "fault-call-1",
                        "tool_name": "delegate_readonly_analysis",
                        "args": {"instruction": "整理"},
                        "child_run_id": child_run_id,
                    }
                ],
                "batch_id": "fault-batch-1",
                "version": 1,
            },
            result_history=[],
            worker_id="fault-parent",
            lease_token=str(attempt["lease_token"]),
        )
        os._exit(9)

    if mode == "claim_and_die":
        story, journal, session, turn, attempt, context = _parent_setup(vault, notes, args.entity, suspend=False)
        runner = _register(journal, story, notes, context, args.entity)
        started = asyncio.run(runner.start({"instruction": "整理", "material_refs": (args.entity,), "budget": 2.0}))
        child_run_id = str(started["child_run_id"])
        claimed = journal.claim_child_attempt(child_run_id, worker_id="fault-child", lease_seconds=600.0)
        assert claimed is not None, "孩子 attempt 没能领取"
        # 模型请求已经开始了（记一笔用量），但还没写终态就断电。
        journal.record_child_attempt_checkpoint(
            str(claimed["attempt"]["attempt_id"]),
            worker_id="fault-child",
            lease_token=str(claimed["attempt"]["lease_token"]),
            usage={"model_requests": 1},
        )
        os._exit(9)

    if mode == "claim_and_die_silent":
        # 与 `claim_and_die` 的区别：**没有**报过用量就断电。失联 attempt 的消耗因此只能按
        # 「领过租约＝至少一次请求」计价（P1-b：不报用量不许当零成本，更不许免费重跑）。
        story, journal, session, turn, attempt, context = _parent_setup(vault, notes, args.entity, suspend=False)
        runner = _register(journal, story, notes, context, args.entity)
        # 额度正好一次：失联那一次已经把它花掉，重领必须判「额度用尽」而不是免费再送一次。
        started = asyncio.run(
            runner.start(
                {"instruction": "整理", "material_refs": (args.entity,), "budget": float(args.child_budget)}
            )
        )
        child_run_id = str(started["child_run_id"])
        # 租约取 1 ms：断电之后它就是「已过期」，新进程按 lease 证据重领（不靠时间戳猜）。
        claimed = journal.claim_child_attempt(child_run_id, worker_id="fault-child", lease_seconds=0.001)
        assert claimed is not None, "孩子 attempt 没能领取"
        # **派发前**逐次占用（真实发出请求的持久证据），然后断电：终态与 usage 都没提交。
        for _ in range(max(0, int(args.charges))):
            charged = journal.charge_child_request(
                child_run_id, attempt_id=str(claimed["attempt"]["attempt_id"])
            )
            assert charged["charged"] is True, charged
        os._exit(9)

    if mode == "run_to_terminal":
        story, journal, session, turn, attempt, context = _parent_setup(vault, notes, args.entity, suspend=False)
        runner = _register(journal, story, notes, context, args.entity)
        started = asyncio.run(runner.start({"instruction": "整理", "material_refs": (args.entity,), "budget": 2.0}))
        child_run_id = str(started["child_run_id"])
        journal.persist_deferred_interaction(
            turn_id=turn["id"],
            attempt_id=str(attempt["id"]),
            pending={
                "kind": "child_wait",
                "items": [
                    {
                        "tool_call_id": "fault-call-1",
                        "tool_name": "delegate_readonly_analysis",
                        "args": {"instruction": "整理"},
                        "child_run_id": child_run_id,
                    }
                ],
                "batch_id": "fault-batch-1",
                "version": 1,
            },
            result_history=[],
            worker_id="fault-parent",
            lease_token=str(attempt["lease_token"]),
        )
        payload = asyncio.run(runner.execute(child_run_id))
        assert payload.get("status") == "succeeded", payload
        # 孩子结果与划拨结算已提交，父等待还没结算 —— 正是「通知前」那一格。
        os._exit(9)

    if mode == "batch_register_only":
        story, journal, session, turn, attempt, context = _parent_setup(vault, notes, args.entity, suspend=False)
        runner = _register(journal, story, notes, context, args.entity)
        started = []
        for index in (1, 2):
            runner.child_run_id_factory = lambda index=index: f"child-batch-fault-{index}"
            started.append(
                asyncio.run(
                    runner.start(
                        {
                            "instruction": f"核对第 {index} 条",
                            "material_refs": (args.entity,),
                            "budget": 2.0,
                            "call_id": f"fault-batch-call-{index}",
                            "model_action_id": "fault-batch-action",
                        }
                    )
                )
            )
        assert all(item.get("status") == "waiting" for item in started), started
        # 一份交互承载同批的两个孩子（生产形状：`_pending_batch` 把同批挂起收成一个批次）。
        journal.persist_deferred_interaction(
            turn_id=turn["id"],
            attempt_id=str(attempt["id"]),
            pending={
                "kind": "child_wait",
                "items": [
                    {
                        "tool_call_id": f"fault-batch-call-{index}",
                        "tool_name": "delegate_readonly_analysis",
                        "args": {"instruction": f"核对第 {index} 条"},
                        "child_run_id": str(item["child_run_id"]),
                    }
                    for index, item in zip((1, 2), started)
                ],
                "batch_id": "fault-batch-batch-1",
                "version": 1,
            },
            result_history=[],
            worker_id="fault-parent",
            lease_token=str(attempt["lease_token"]),
        )
        os._exit(9)

    if mode == "resume_claimed":
        from backend.agent_service import AgentService
        from backend.agent_tools import build_story_tool_registry as _registry_factory

        story, journal, session, turn, attempt, context = _parent_setup(vault, notes, args.entity, suspend=False)
        runner = _register(journal, story, notes, context, args.entity)
        started = asyncio.run(runner.start({"instruction": "整理", "material_refs": (args.entity,), "budget": 2.0}))
        child_run_id = str(started["child_run_id"])
        journal.persist_deferred_interaction(
            turn_id=turn["id"],
            attempt_id=str(attempt["id"]),
            pending={
                "kind": "child_wait",
                "items": [
                    {
                        "tool_call_id": "fault-call-1",
                        "tool_name": "delegate_readonly_analysis",
                        "args": {"instruction": "整理"},
                        "child_run_id": child_run_id,
                    }
                ],
                "batch_id": "fault-batch-1",
                "version": 1,
            },
            result_history=[],
            worker_id="fault-parent",
            lease_token=str(attempt["lease_token"]),
        )
        payload = asyncio.run(runner.execute(child_run_id))
        assert payload.get("status") == "succeeded", payload

        service = AgentService(
            lambda _project_id: story,
            lambda _project_id: notes,
            stream_fn_factory=lambda **_kwargs: core_script(output_text="不该跑到这里"),
            registry_factory=_registry_factory,
        )

        async def _settle_and_claim():
            interaction = journal.find_child_wait_interaction(
                turn["id"], call_id="fault-call-1", child_run_id=child_run_id
            )
            await service._settle_child_wait(  # noqa: SLF001 - 故障窗口夹具直接驱动生产结算入口
                "alpha", journal, journal.get_child_run(child_run_id), payload
            )
            # 父续跑那一笔已经被排上：领取它，然后断电（结果已被消费，不允许重跑孩子）。
            for candidate in journal.list_attempts(turn["id"]):
                if str(candidate["status"]) == "queued":
                    claimed = journal.claim_attempt(str(candidate["id"]), worker_id="fault-resume")
                    assert claimed is not None, "父续跑 attempt 没能领取"
                    return
            raise AssertionError("没有排上父续跑 attempt")

        asyncio.run(_settle_and_claim())
        os._exit(9)

    if mode == "cancel_then_result":
        story, journal, session, turn, attempt, context = _parent_setup(vault, notes, args.entity, suspend=False)
        runner = _register(journal, story, notes, context, args.entity)
        started = asyncio.run(runner.start({"instruction": "整理", "material_refs": (args.entity,), "budget": 2.0}))
        child_run_id = str(started["child_run_id"])
        claimed = journal.claim_child_attempt(child_run_id, worker_id="fault-child", lease_seconds=600.0)
        assert claimed is not None, "孩子 attempt 没能领取"
        # 父取消：在册/在跑的孩子一并停住（取消版本推进）。
        cancelled = journal.cancel_child_runs(turn["id"])
        assert cancelled >= 1, "父取消没有传播到孩子"
        refused = False
        try:
            journal.complete_child_attempt(
                str(claimed["attempt"]["attempt_id"]),
                worker_id="fault-child",
                lease_token=str(claimed["attempt"]["lease_token"]),
                status="succeeded",
                usage={"model_requests": 1},
                result={"findings": "迟到的结论", "sources": []},
            )
        except Exception:  # noqa: BLE001 - 期望的 fencing 拒绝
            refused = True
        print("refused" if refused else "NOT-REFUSED", flush=True)
        os._exit(9)

    if mode == "archive_mid_run":
        # RB01：第一轮（工具批）已经结算并归档之后、第二次模型请求的响应之前断电。
        # 新进程必须能从**归档**看出"已保存到哪一步"，而不是去看 48K 预览。
        story, journal, session, turn, attempt, context = _parent_setup(vault, notes, args.entity, suspend=False)
        runner = _register(journal, story, notes, context, args.entity)

        from core_script import CoreScript

        class _DieOnSecondRequest(CoreScript):
            def __init__(self) -> None:
                super().__init__(
                    call_tools=["get_material_detail"],
                    args_for={"get_material_detail": {"entity_id": args.entity}},
                )
                self.requests = 0

            async def __call__(self, model, context, options=None):
                self.requests += 1
                if self.requests >= 2:
                    os._exit(9)
                return await super().__call__(model, context, options)

        runner.stream_fn = _DieOnSecondRequest()
        started = asyncio.run(
            runner.start({"instruction": "整理", "material_refs": (args.entity,), "budget": 3.0})
        )
        child_run_id = str(started["child_run_id"])
        asyncio.run(runner.execute(child_run_id))
        os._exit(8)  # 没在预期的地方断电

    if mode == "artifact_then_die":
        # RB05 窗口 1：超限工具结果已经落成 artifact + 孩子签发记录，进程在**下一次模型请求**里消失。
        # 新进程要能读到：引用读得回来（按孩子自己的授权），归档里有那一轮，且没有终态。
        from subagent_readback_fixtures import SIX_CHILD_BUSINESS_TOOLS, write_readback_rules

        write_readback_rules(notes)
        story, journal, session, turn, attempt, context = _parent_setup(vault, notes, args.entity, suspend=False)
        runner = _register(journal, story, notes, context, args.entity)
        runner.visible_tool_names = SIX_CHILD_BUSINESS_TOOLS

        from core_script import CoreScript

        class _DieAfterRules(CoreScript):
            def __init__(self) -> None:
                super().__init__(call_tools=["get_story_rules"])
                self.requests = 0

            async def __call__(self, model, context, options=None):
                self.requests += 1
                if self.requests >= 2:
                    os._exit(9)
                return await super().__call__(model, context, options)

        runner.stream_fn = _DieAfterRules()
        runner.material_reader = lambda _ref: None
        started = asyncio.run(
            runner.start(
                {
                    "instruction": "核对年龄口径，资料很大时按引用读回。",
                    "material_refs": (args.entity,),
                    "tools": SIX_CHILD_BUSINESS_TOOLS,
                    "budget": 3.0,
                }
            )
        )
        asyncio.run(runner.execute(str(started["child_run_id"])))
        os._exit(8)

    if mode == "batch_before_archive_die":
        # RB05 窗口 2：工具批已经执行（artifact + 签发都落了），但进程在**归档这一轮的**
        # turn hook 之前消失。归档因此没有这一轮的任何消息 —— 这正是要能看出来的那件事。
        story, journal, session, turn, attempt, context = _parent_setup(vault, notes, args.entity, suspend=False)
        runner = _register(journal, story, notes, context, args.entity)
        registry = build_story_tool_registry()
        definitions = []
        for definition in registry.definitions():
            if definition.name != "get_material_detail":
                definitions.append(definition)
                continue

            real_handler = definition.handler

            def handler(tool_context, arguments, _real=real_handler):
                result = _real(tool_context, arguments)
                os._exit(9)  # 工具已经跑完（结果/原文/签发都落了），归档还没轮到
                return result

            definitions.append(
                dataclasses.replace(definition, handler=handler)
            )
        runner.registry = AgentToolRegistry(definitions)
        # 这一跑必须真的调那个工具：否则包一层 handler 等于没测。
        runner.stream_fn = core_script(
            call_tools=["get_material_detail"],
            args_for={"get_material_detail": {"entity_id": args.entity}},
            output_text="不该跑到这里。",
        )
        started = asyncio.run(
            runner.start(
                {
                    "instruction": "整理",
                    "material_refs": (args.entity,),
                    "tools": ("get_material_detail",),
                    "budget": 2.0,
                }
            )
        )
        asyncio.run(runner.execute(str(started["child_run_id"])))
        os._exit(8)

    if mode == "archive_complete_no_terminal":
        # RB05 窗口 3：收尾正文已经写进归档（完整性也置位了），进程在**终态提交**之前消失。
        story, journal, session, turn, attempt, context = _parent_setup(vault, notes, args.entity, suspend=False)
        runner = _register(journal, story, notes, context, args.entity)
        real_complete = journal.complete_child_attempt

        def complete_then_die(*_args, **_kwargs):
            os._exit(9)

        journal.complete_child_attempt = complete_then_die  # type: ignore[method-assign]
        started = asyncio.run(
            runner.start({"instruction": "整理", "material_refs": (args.entity,), "budget": 2.0})
        )
        asyncio.run(runner.execute(str(started["child_run_id"])))
        journal.complete_child_attempt = real_complete  # type: ignore[method-assign]
        os._exit(8)

    if mode == "late_append_after_supersede":
        # RB05 窗口 6 / AC19：旧 attempt 被新 attempt 接替之后，拿着旧 lease 去 append 归档必须被拒。
        story, journal, session, turn, attempt, context = _parent_setup(vault, notes, args.entity, suspend=False)
        runner = _register(journal, story, notes, context, args.entity)
        started = asyncio.run(
            runner.start({"instruction": "整理", "material_refs": (args.entity,), "budget": 3.0})
        )
        child_run_id = str(started["child_run_id"])
        first = journal.claim_child_attempt(child_run_id, worker_id="old-worker", lease_seconds=0.001)
        assert first is not None
        later = journal.claim_child_attempt(child_run_id, worker_id="new-worker", lease_seconds=300.0)
        assert later is not None, "新 worker 没有接替旧 attempt"
        refused = False
        try:
            journal.append_child_transcript_entries(
                child_run_id,
                attempt_id=str(first["attempt"]["attempt_id"]),
                worker_id="old-worker",
                lease_token=str(first["attempt"]["lease_token"]),
                entries=[{"entry_id": "late-1", "message": {"role": "assistant", "content": "迟到的追加"}}],
            )
        except Exception as exc:  # noqa: BLE001 - 期望的 fencing 拒绝
            refused = type(exc).__name__
        print("refused" if refused else "ACCEPTED", flush=True)
        os._exit(9)

    if mode == "run_existing_child":
        # 接管一个**已经存在**的孩子（同一个父回合、同一条孩子行）：真实故障窗口里的「新 worker」。
        from backend.agent_core.types import Model

        child_run_id = str(args.child)
        assert child_run_id, "run_existing_child 需要 --child"
        story = StoryStateStore(vault, project_id="alpha")
        journal = AgentStore(story)
        child = journal.get_child_run(child_run_id)
        assert child is not None, "找不到那条孩子"
        turn = journal.get_turn(str(child["parent_turn_id"])) or {}
        parent_attempt = journal.get_attempt(str(turn.get("current_attempt_id") or "")) or {}
        context = AgentToolContext(
            project_id="alpha",
            session_id=str(turn.get("session_id") or ""),
            turn_id=str(child["parent_turn_id"]),
            run_id=str(parent_attempt.get("run_id") or child["parent_run_id"]),
            attempt_id=str(parent_attempt.get("id") or child["parent_attempt_id"]),
            store=story,
            notes_root=notes,
            workspace_root=notes,
            operation_journal=journal,
            authorization_mode="auto",
            worker_id="fault-parent",
            lease_token=str(parent_attempt.get("lease_token") or ""),
            context_snapshot={"scope": "author"},
        )
        # 父任务挂起：把执行槽放掉，孩子才领得到（生产里父任务此刻正是挂起状态）。
        journal.persist_deferred_interaction(
            turn_id=str(child["parent_turn_id"]),
            attempt_id=str(parent_attempt.get("id") or child["parent_attempt_id"]),
            pending={
                "kind": "child_wait",
                "items": [
                    {
                        "tool_call_id": str(child["call_id"]),
                        "tool_name": "delegate_readonly_analysis",
                        "args": {"instruction": str(child["instruction"])},
                        "child_run_id": child_run_id,
                    }
                ],
                "batch_id": "fault-batch-takeover",
                "version": 1,
            },
            result_history=[],
            worker_id="fault-parent",
            lease_token=str(parent_attempt.get("lease_token") or ""),
        )
        runner = _register(journal, story, notes, context, str(args.entity))
        runner.model = Model(id="scripted", provider="scripted")
        payload = asyncio.run(runner.execute(child_run_id, worker_id="takeover-worker"))
        print(f"takeover:{payload.get('status')}", flush=True)
        os._exit(9)

    if mode == "claim_once":
        # 两进程同抢一个 child：只该有一个拿到 attempt（跨进程单赢）。父任务此时已挂起/释放槽位。
        story = StoryStateStore(vault, project_id="alpha")
        journal = AgentStore(story)
        claimed = journal.claim_child_attempt(
            str(args.child), worker_id=f"claimer-{os.getpid()}", lease_seconds=300.0
        )
        print("granted" if claimed is not None else "denied", flush=True)
        os._exit(0)

    print(f"unknown mode: {mode}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
