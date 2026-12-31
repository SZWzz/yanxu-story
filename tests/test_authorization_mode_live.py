"""会话里改的授权模式必须对**当前回合**立刻生效（2026-11-27）。

作者报告：「本项目授权模式在对话中更改不起作用」。

复现（真实 vault）：

```
attempt agent_attempt_25a09ca1cfef  status=succeeded  attempt_mode=ask   session_mode=full
```

会话已经改成 `full`，但那一回合的 attempt 里固化着提交时的 `ask`。
`agent_service.py` 里运行时这样取模式：

```python
authorization_mode=normalize_authorization_mode(
    (attempt.get("config") or {}).get("authorization_mode")   # ← 优先
    or session.get("authorization_mode")
)
```

`attempt.config.authorization_mode` 是**提交那一刻**的快照（打断点看
`provider_snapshot["authorization_mode"] = authorization_mode`）。于是：

1. 作者在对话中把模式从 `ask` 改成 `full`；
2. 界面显示 `full`（PATCH 返回 200，session 行确实变了）；
3. 但**正在跑的这个回合**仍按 `ask` 逐个弹审批。

这一文件守的是「一个设置改了，它就是改了」这一层。
授权模式不是历史事实（不像 `provider` / `model` 那样需要留痕），
它是**这一刻的许可**——每一次工具调用都该问最新的那个值。
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest

from backend.agent_store import AgentStore
from backend.story_state import StoryStateStore


def _store(tmp_path: Path) -> tuple[StoryStateStore, AgentStore]:
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.get_project()
    return store, AgentStore(store)


def test_the_submit_snapshot_does_not_freeze_the_authorization_mode():
    """提交时不许把 `authorization_mode` 写进 `provider_snapshot`。

    真实 vault 实测：`agent_attempt_25a09ca1cfef` 的 config 里躺着
    `authorization_mode: ask`，而它的 session 已经是 `full` —— 那一回合全程用旧模式。
    固化了就意味着「改了也不生效」，那正是作者报的缺陷。
    """

    import re

    source = (
        Path(__file__).resolve().parents[1] / "backend" / "agent_service.py"
    ).read_text(encoding="utf-8")
    assert 'provider_snapshot["authorization_mode"] = authorization_mode' not in source, (
        "提交时把 authorization_mode 固化进了 provider_snapshot —— 之后改 session 对当前回合不生效"
    )


def test_the_runtime_reads_the_session_mode_not_a_stale_attempt_copy(tmp_path):
    """运行时取模式的优先级：session 优先，attempt 快照只作兜底。

    判据直接读源码里的那一段 —— 这类「优先级反了」的缺陷，
    行为测试很难钉（要真跑一次模型），源码形状反而是最稳的证据。
    """

    import re

    source = (
        Path(__file__).resolve().parents[1] / "backend" / "agent_service_preparation.py"
    ).read_text(encoding="utf-8")
    match = re.search(
        r"authorization_mode=normalize_authorization_mode\((.*?)\n\s*\),\s*\n\s*is_cancelled",
        source,
        re.S,
    )
    assert match, "找不到运行时取 authorization_mode 的那一段"
    block = match.group(1)
    # session 必须先出现，attempt 快照只能是兜底
    assert "session.get(\"authorization_mode\")" in block
    session_at = block.index('session.get("authorization_mode")')
    attempt_at = block.find('(attempt.get("config") or {}).get("authorization_mode")')
    assert attempt_at == -1 or session_at < attempt_at, (
        "attempt 快照排在 session 前面 —— 改了会话模式对当前回合不生效"
    )


def test_changing_the_mode_changes_the_next_tool_decision(tmp_path):
    """改完模式后，同一个工具的授权判定必须跟着变。"""

    from backend.agent_authorization import decide_tool_authorization, normalize_authorization_mode

    class Tool:
        name = "write_file"
        access = "write"
        risk_level = "medium"
        category = "story.materials"
        side_effects = ("project_write",)
        requires_approval = True

    tool = Tool()
    asserting = decide_tool_authorization(tool, "ask")
    full = decide_tool_authorization(tool, "full")
    assert asserting.requires_user_approval is True
    assert full.requires_user_approval is False, "full 模式下写工具还要审批 = 模式没生效"
    assert normalize_authorization_mode("full") == "full"


def test_the_mode_is_re_read_for_each_tool_call_not_once_per_turn():
    """回合**中途**改模式也要生效 —— 不是只在回合开始时读一次。

    上一轮修的是「提交时固化」，但 `_prepare_claimed_run` 仍在回合开始时
    读一次 session 并把模式塞进 `AgentToolContext`。一个回合里可能有很多次
    工具调用（作者在审批卡上停几分钟，期间改了模式），那之后的调用仍按旧模式判定。

    判据：执行闸门（`agent_tools.py` 里 `decide_tool_authorization` 那一处）
    必须能拿到**当前**模式，而不是 context 里那份回合开始时的快照。
    """

    import re

    root = Path(__file__).resolve().parents[1]
    gate = (root / "backend" / "agent_tools.py").read_text(encoding="utf-8")
    match = re.search(
        r"authorization = decide_tool_authorization\((.*?)\n\s*\)",
        gate,
        re.S,
    )
    assert match, "找不到执行闸门里的授权判定"
    block = match.group(1)
    assert "authorization_mode" in block
    # 允许两种写法：直接读 context（回合快照），或调一个「现读」的 helper。
    # 后者才是修好的形状 —— 前者意味着中途改模式不生效。
    assert "current_authorization_mode" in block or "live_authorization_mode" in block, (
        "执行闸门用的是回合开始时的模式快照 —— 回合中途改模式不会生效"
    )


def test_changing_the_mode_while_a_card_is_pending_still_resumes(tmp_path):
    """卡挂着时改模式，批准后必须能恢复 —— 而不是 `指令指纹已变化`。

    2026-11-28 / 2026-12-26 实测：`ask`/`auto` 会话提交 → 卡挂起 → 改成 `full` → 批准/回答 →
    `AgentConflict: checkpoint 的指令指纹为空或已变化，不能按旧快照恢复`。
    """

    import asyncio

    from tests.test_agent_stub_provider import StubProvider, _wired

    plan = [[{"id": "c1", "function": {"name": "propose_agent_memory",
               "arguments": {"kind": "preference", "content": "作者喜欢短句"}}}]]
    with StubProvider(text="记下了。", tool_plan=plan) as stub:
        store, service, _documents = _wired(tmp_path, stub.base_url)

        async def exercise():
            session = service.create_session("alpha", authorization_mode="ask")
            await service.submit_message("alpha", session["id"], request_id="r1", content="记一下")
            turn: dict = {}
            for _ in range(600):
                turn = service.timeline("alpha", session["id"])["turns"][0]
                if turn["status"] == "waiting_user":
                    break
                await asyncio.sleep(0.01)
            assert turn["status"] == "waiting_user"

            service.update_authorization_mode("alpha", session["id"], "full")
            item = (turn["pending_interaction"]["items"] or [{}])[0]
            await service.resolve_interaction(
                "alpha", session["id"], turn["id"], approved=True,
                interaction_id=item["interaction_id"], version=item["version"],
            )
            for _ in range(600):
                turn = service.timeline("alpha", session["id"])["turns"][0]
                if turn["status"] in {"failed", "succeeded", "canceled", "outcome_unknown"}:
                    break
                await asyncio.sleep(0.01)
            return turn

        turn = asyncio.run(exercise())

    assert turn["status"] == "succeeded", turn


def test_instructions_fingerprint_strips_only_authorization_mode_clauses():
    """授权模式与派生指引（含 full 专属 workspace.command 目录行）不进指令指纹，但其它指令变化必须被检出。"""

    from backend.agent_harness import canonical_instructions_for_fingerprint

    ask_text = (
        "Core rule.\n"
        "Authorization mode: ask. The author must approve registered mutating tools.\n"
        "Authorization guidance derived from 110 deployed tool definitions and the server policy for mode 'ask':\n"
        "- Read-only tools (30) do not need a write approval.\n"
        "- This mode asks the author before ordinary registered mutations: write_file.\n"
        "Instruction precedence: active workflow contract.\n"
        "Deployable tool capabilities:\n"
        "- chapter.read [read, available] 读章节。\n"
    )
    full_text = (
        "Core rule.\n"
        "Authorization mode: full. The author has enabled full access.\n"
        "Authorization guidance derived from 110 deployed tool definitions and the server policy for mode 'full':\n"
        "- Read-only tools (30) do not need a write approval.\n"
        "- Full mode grants the registered tools allowed by policy (33 ordinary tools).\n"
        "Instruction precedence: active workflow contract.\n"
        "Deployable tool capabilities:\n"
        "- chapter.read [read, available] 读章节。\n"
        "- workspace.command [write, available] 运行本地命令。\n"
    )
    changed_rule = full_text.replace("Core rule.", "Different core rule.")

    assert canonical_instructions_for_fingerprint(ask_text) == canonical_instructions_for_fingerprint(full_text)
    assert canonical_instructions_for_fingerprint(changed_rule) != canonical_instructions_for_fingerprint(full_text)


@pytest.mark.parametrize(
    ("drift", "expected_error"),
    [
        ("none", ""),
        ("declaration", "declaration or execution contract changed"),
        ("contract", "declaration or execution contract changed"),
        ("binding", "工具集指纹与暂停时不一致"),
        ("missing_fingerprint", "工具集指纹为空"),
        ("missing_bash", "no longer visible"),
    ],
)
def test_switching_full_to_ask_while_non_bash_card_is_pending_resumes(tmp_path, monkeypatch, drift, expected_error):
    """full -> ask 让 run_bash 退出可见集合时：
    (a) 若待审批项本身为 run_bash，给出明确可操作冲突提示；
    (b) 若待审批项是其他可见工具，只有原工具集的声明、契约和绑定均未变时才能安全剔除 run_bash。
    """
    import asyncio
    from dataclasses import replace

    import pytest

    from backend.agent_core.messages import create_initial_system_message, get_current_tools
    from backend.agent_core.types import AssistantMessage, StopReason, ToolCall, UserMessage
    from backend.agent_harness import build_execution_plan, canonical_instructions_for_fingerprint
    from backend.agent_tool_provenance import policy_fingerprint as compute_policy_fingerprint, policy_for_context
    from backend.agent_runtime.checkpoint import as_record, checkpoint_from_pause, fingerprint_value
    from backend.agent_runtime.runner import CoreHarness
    from backend.agent_runtime.tool_exposure import build_tool_exposure_manifest
    from backend.agent_runtime.extensions import core_tools_for
    from backend.agent_runtime.tools import core_tools
    from backend.agent_store import AgentConflict, AgentStore
    from backend.agent_tool_outcomes import ToolRejected
    from backend.agent_tool_routing import route_agent_tools
    from backend.agent_tools import AgentToolContext, build_story_tool_registry
    from backend.story_state import StoryStateStore
    from tests.core_script import core_script

    def _run_case(pending_tool_name: str, pending_args: dict):
        story = StoryStateStore(tmp_path / f"case_{pending_tool_name}", project_id="alpha")
        astore = AgentStore(story)
        sess = astore.create_session(authorization_mode="full")
        tr = astore.create_turn(sess["id"], request_id=f"req-{pending_tool_name}", prompt="测试")
        cl = astore.claim_attempt(tr["current_attempt_id"], worker_id="w1")
        assert cl is not None
        reg = build_story_tool_registry()
        full_ctx = AgentToolContext(
            project_id="alpha",
            session_id=sess["id"],
            turn_id=tr["id"],
            run_id=cl["run_id"],
            attempt_id=cl["id"],
            store=story,
            notes_root=tmp_path / f"notes_{pending_tool_name}",
            workspace_root=tmp_path / f"ws_{pending_tool_name}",
            authorization_mode="full",
            operation_journal=astore,
        )
        full_ctx.notes_root.mkdir(parents=True, exist_ok=True)
        full_ctx.workspace_root.mkdir(parents=True, exist_ok=True)
        full_candidates = core_tools_for(reg, full_ctx)
        selected = sorted({
            name for name in ("propose_agent_memory", "run_bash")
            if name in {t.name for t in full_candidates}
        })
        assert "run_bash" in selected and "propose_agent_memory" in selected
        tools = core_tools(reg, full_ctx, definitions=selected)
        defs = [d for d in reg.visible_definitions(full_ctx) if d.name in set(selected)]
        decision = route_agent_tools(
            "测试",
            reg.visible_definitions(full_ctx),
            authorization_mode="full",
            mode="routed",
        )
        exposure = build_tool_exposure_manifest(
            decision=decision,
            definitions=defs,
            tool_specs=tools,
            routing_mode="routed",
            project_id="alpha",
            session_id=sess["id"],
            turn_id=tr["id"],
            run_id=cl["run_id"],
            selected_tool_names=selected,
        )
        stream = core_script(output_text="已继续。")
        runner = CoreHarness(
            registry=reg,
            stream_fn=stream,
            instructions_for=lambda _ctx, _plan: "Core rule.",
        )
        call = ToolCall(id="call-p1", name=pending_tool_name, arguments=pending_args)
        from backend.agent_authorization import authorization_mode_guidance

        full_defs = [d for d in reg.visible_definitions(full_ctx) if d.name in set(selected)]
        full_snap_ctx = replace(
            full_ctx,
            available_tool_names=frozenset(selected),
            deployable_tool_names=frozenset(t.name for t in full_candidates),
            context_snapshot={
                **dict(full_ctx.context_snapshot),
                "tool_exposure_manifest": exposure.to_record(),
                "_authorization_mode_guidance": authorization_mode_guidance(
                    [d for d in reg.visible_definitions(full_ctx) if d.name in {t.name for t in full_candidates}],
                    "full",
                ),
            },
        )
        exec_plan = build_execution_plan(None, full_snap_ctx.context_snapshot, max_mutations=None)
        full_snap_ctx = replace(
            full_snap_ctx,
            context_snapshot={
                **dict(full_snap_ctx.context_snapshot),
                "execution_mode": exec_plan.mode,
                "mutation_budget": exec_plan.max_mutations,
                "completed_mutations": 0,
            },
        )
        inst_fp = fingerprint_value(
            canonical_instructions_for_fingerprint(runner._instructions(full_snap_ctx, exec_plan))
        )
        pol_fp = compute_policy_fingerprint(policy_for_context(full_snap_ctx))
        cp = checkpoint_from_pause(
            run_id=cl["run_id"],
            tool_calls=[call],
            executed_tool_call_ids=[],
            pending_tool_call_ids=[call.id],
            transcript=[
                create_initial_system_message("Core rule.", tools),
                UserMessage(content="hi"),
                AssistantMessage(content=[call], stop_reason=StopReason.TOOL_USE),
            ],
            context=full_ctx,
            registry=reg,
            instructions_fingerprint=inst_fp,
            policy_fingerprint=pol_fp,
            exposure_manifest=exposure.to_record(),
        )
        if pending_tool_name != "run_bash":
            from backend.agent_tools import _tool_args_hash

            astore.persist_deferred_interaction(
                turn_id=tr["id"],
                attempt_id=cl["id"],
                pending={"items": [{
                    "interaction_id": "int-p1",
                    "tool_call_id": call.id,
                    "tool_name": pending_tool_name,
                    "kind": "approval",
                    "args": pending_args,
                    "args_hash": _tool_args_hash(pending_args),
                }]},
                result_history=[],
                worker_id="w1",
                lease_token=cl["lease_token"],
            )
            resolved = astore.resolve_interaction(
                turn_id=tr["id"],
                interaction_id="int-p1",
                version=1,
                decision={"approved": True},
            )
        if drift == "missing_fingerprint":
            cp = replace(cp, tools_fingerprint="")
        astore.save_checkpoint(
            as_record(cp),
            session_id=sess["id"],
            turn_id=tr["id"],
            attempt_id=cl["id"],
            run_id=cl["run_id"],
        )
        ask_ctx = replace(full_ctx, authorization_mode="ask")
        if pending_tool_name != "run_bash":
            resume_attempt = astore.claim_attempt(resolved["resume_attempt"]["id"], worker_id="w2")
            ask_ctx = replace(ask_ctx, run_id=resume_attempt["run_id"], attempt_id=resume_attempt["id"])
            original = reg.get(pending_tool_name)
            if drift == "declaration":
                reg._definitions[pending_tool_name] = replace(original, description="Changed during pause")
            elif drift == "contract":
                reg._definitions[pending_tool_name] = replace(original, sequential=not original.sequential)
            elif drift == "binding":
                reg._definitions[pending_tool_name] = replace(original, binding_metadata={"revision": "changed"})
            elif drift == "missing_bash":
                del reg._definitions["run_bash"]

        async def _noop_event(*_a, **_k):
            return None

        async def _try_resume():
            return await runner.resume(context=ask_ctx, on_event=_noop_event, turn_id=tr["id"])

        paused = asyncio.run(_try_resume())
        assert paused.status == "suspended"
        assert not stream.calls
        assert [item["tool_name"] for item in paused.pending["items"]] == ["propose_agent_memory"]
        assert paused.exposure_manifest is not None
        assert paused.exposure_manifest["run_id"] == ask_ctx.run_id
        assert paused.exposure_manifest["selected_tool_names"] == ["propose_agent_memory"]
        # No new model request was sent before the second pause. Its historical
        # system declaration must still describe what the first model saw.
        assert sorted(tool.name for tool in get_current_tools(paused.messages)) == selected
        next_cp = checkpoint_from_pause(
            run_id=ask_ctx.run_id,
            tool_calls=[call],
            executed_tool_call_ids=[],
            pending_tool_call_ids=[call.id],
            transcript=paused.messages,
            context=ask_ctx,
            registry=reg,
            instructions_fingerprint=inst_fp,
            policy_fingerprint=pol_fp,
            exposure_manifest=paused.exposure_manifest,
        )
        astore.save_checkpoint(
            as_record(next_cp), session_id=sess["id"], turn_id=tr["id"],
            attempt_id=ask_ctx.attempt_id, run_id=ask_ctx.run_id,
        )

        async def reject_stale_approval(*_args, **_kwargs):
            raise ToolRejected("approval_stale")

        monkeypatch.setattr("backend.agent_runtime.checkpoint.run_gateway_tool", reject_stale_approval)
        resumed = asyncio.run(_try_resume())
        assert resumed.status == "completed", resumed.detail
        assert len(stream.calls) == 1
        for transcript in (stream.calls[0].messages, resumed.messages):
            assert [tool.name for tool in get_current_tools(transcript)] == ["propose_agent_memory"]
        return resumed

    if expected_error:
        with pytest.raises(AgentConflict, match=expected_error):
            _run_case("propose_agent_memory", {"kind": "preference", "content": "留白"})
        return

    # (a) Pending run_bash must raise clear actionable conflict mentioning run_bash and full access
    with pytest.raises(AgentConflict) as exc_info:
        _run_case("run_bash", {"command": "echo hi"})
    msg = str(exc_info.value)
    assert "run_bash" in msg
    assert "完全访问" in msg or "full" in msg.lower()

    # (b) Pending propose_agent_memory must safely prune run_bash without crashing on visibility/fingerprint
    outcome = _run_case("propose_agent_memory", {"kind": "preference", "content": "留白"})
    assert outcome.exposure_manifest["selected_tool_names"] == ["propose_agent_memory"]


def test_custom_agent_approval_ceiling_never_escalates_and_enforces_ask_in_auto_session(tmp_path):
    """自定义智能体设为 ask 时，即便会话是 auto/full，live_authorization_mode 也必须收窄为 ask，写工具须审批。"""
    from dataclasses import replace

    from backend.agent_authorization import decide_tool_authorization, live_authorization_mode
    from backend.agent_tools import AgentToolContext

    story, astore = _store(tmp_path)
    auto_session = astore.create_session(authorization_mode="auto")
    full_session = astore.create_session(authorization_mode="full")

    class MutateTool:
        name = "create_entity"
        access = "mutate"
        risk_level = "low"
        category = "story.materials"
        side_effects = ("project_write",)
        requires_approval = True

    ctx_auto = AgentToolContext(
        project_id="alpha",
        session_id=auto_session["id"],
        turn_id="t1",
        run_id="r1",
        attempt_id="a1",
        store=story,
        notes_root=tmp_path,
        authorization_mode="auto",
        authorization_mode_ceiling="ask",
        agent_store=astore,
    )
    effective_auto = live_authorization_mode(ctx_auto)
    assert effective_auto == "ask"
    assert decide_tool_authorization(MutateTool(), effective_auto).requires_user_approval is True

    # 会话切到 full，ask 上限依然收窄为 ask
    ctx_full = replace(ctx_auto, session_id=full_session["id"], authorization_mode="full")
    assert live_authorization_mode(ctx_full) == "ask"

    # 上限为 auto 时：在 full 会话里收窄为 auto，在 ask 会话里保持 ask（绝不提权）
    ask_session = astore.create_session(authorization_mode="ask")
    ctx_auto_ceiling_in_full = replace(ctx_full, authorization_mode_ceiling="auto")
    assert live_authorization_mode(ctx_auto_ceiling_in_full) == "auto"
    ctx_auto_ceiling_in_ask = replace(ctx_auto, session_id=ask_session["id"], authorization_mode="ask", authorization_mode_ceiling="auto")
    assert live_authorization_mode(ctx_auto_ceiling_in_ask) == "ask"

    # 没有会话对象（夹具/离线路径）也必须应用 ceiling
    ctx_no_store = replace(ctx_auto, agent_store=None, authorization_mode="full", authorization_mode_ceiling="ask")
    assert live_authorization_mode(ctx_no_store) == "ask"
