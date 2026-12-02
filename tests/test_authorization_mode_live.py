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
        Path(__file__).resolve().parents[1] / "backend" / "agent_service.py"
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


@pytest.mark.xfail(
    reason="卡挂着时改模式，批准后恢复会因「指令指纹已变化」失败。"
           "根因是 checkpoint 存的是**发给模型的那份** system message（13068 字符），"
           "而恢复时 `_instructions` 重新生成（11805 字符）—— 两边来源不同，"
           "不只是授权措辞的差异。修它要统一「指令指纹算哪一份」，属单独一轮。",
    strict=False,
)
def test_changing_the_mode_while_a_card_is_pending_still_resumes(tmp_path):
    """卡挂着时改模式，批准后必须能恢复 —— 而不是 `指令指纹已变化`。

    2026-11-28 实测：`ask` 会话提交 → 卡挂起 → 改成 `full` → 批准 →
    `AgentConflict: checkpoint 的指令指纹为空或已变化，不能按旧快照恢复`。

    这是**真缺陷**：作者在审批卡上停几分钟、期间改了模式，那一笔就废了。
    记在这里是为了让它可见，不是假装通过。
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
