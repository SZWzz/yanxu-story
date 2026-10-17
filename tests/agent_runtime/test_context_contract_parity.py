"""HA03 C1/C2：宿主与包在「请求信封」和「工具批次边界」上的口径对照（只读）。

这两组判据是迁移的前置：**先把「两边算得一样」证出来，再切换运行时**（计划见
`docs/implementation/standalone-harness-context-migration-plan.md`）。它们不改运行时状态，
只把同一批输入喂给两侧并逐项比数：

* C1：宿主的 `context_budget_details`（能力上限、预留、安全余量）与包的
  `ContextWindow` + `RequestBudget.capacity_for` 必须给出**同样的容量与预留**；未知窗口两侧都必须保持未知
  （不许一边 unknown、一边判成「够用」）。
* C2：历史切分时两侧都**不许切断工具批次**，也不许把「未答复的调用」丢掉或挪走。
"""

from __future__ import annotations

import pytest

from backend.agent_harness import context_budget_details
from backend.agent_runtime.request_budget import inspect_request_budget
from backend.agent_context_compaction import IncompleteToolBatchError, split_history_for_projection
from yanxu_harness.context import (
    ContextWindow,
    HeuristicTokenEstimator,
    MeasurementInput,
    RequestBudget,
    message_fragments,
)

ENVELOPE_CASES = [
    (200_000, 8_192),
    (32_000, 4_096),
    (4_096, 512),
    (1_000_000, 32_000),
]


@pytest.mark.parametrize(("window", "output"), ENVELOPE_CASES)
def test_the_package_reproduces_the_hosts_request_envelope(window, output):
    """同一组 (窗口, 输出预留) 下：容量与预留两侧逐项相等。"""

    host = context_budget_details(window, max_output_tokens=output, provider="p", model="m")
    budget = RequestBudget(
        ContextWindow(
            limit_tokens=window,
            output_reserve=int(host["effective_reserve_tokens"] or 0),
            safety_margin=int(host["safety_margin_tokens"] or 0),
        )
    )
    capacity, reserve, _source = budget.capacity_for(int(host["effective_output_tokens"] or 0))

    assert capacity == host["effective_input_tokens"], (
        f"w={window} out={output}: 包算出 {capacity}，宿主算出 {host['effective_input_tokens']}"
    )
    assert reserve == host["effective_reserve_tokens"]
    # 两侧的恒等式也要成立：容量 = 窗口 - 预留 - 安全余量。
    assert capacity == window - reserve - int(host["safety_margin_tokens"] or 0)


def test_an_unknown_window_stays_unknown_on_the_package_side_and_the_hosts_fallback_is_pinned():
    """未知窗口：包保持「算不出」，宿主**仍然给一个兜底容量** —— 这是本轮量到的真实差异。

    现状（契约差异表 §21 C1-1）：`context_budget_details(None, …)` 返回 40_000 的
    `effective_input_tokens`（兜底值，不是从窗口算出来的），而 `RequestBudget(ContextWindow(None))`
    的 `fits` 是 `None`。迁移 C1 必须先决定「未知窗口按谁的口径」：要么把宿主的兜底也变成
    「未知」，要么把兜底值显式作为包的 `limit_tokens` 传进去。这条用例把现状钉住，免得它悄悄变。
    """

    host = context_budget_details(None, max_output_tokens=1_024, provider="p", model="m")
    assert host["effective_input_tokens"] == 40_000, (
        "宿主对未知窗口的兜底变了；先确认新口径，再改迁移计划 C1-1"
    )
    assert host["provider_context_window"] is None, "窗口本身仍然是未知（没有假装知道）"

    estimate = HeuristicTokenEstimator().measure(
        MeasurementInput(system="x" * 400, messages=[{"role": "user", "content": "y" * 400}], model="m")
    )
    assert estimate.tokens is not None
    for policy in ("proceed", "refuse"):
        report = RequestBudget(
            ContextWindow(limit_tokens=None),
            on_unknown=__import__("yanxu_harness.context", fromlist=["UnknownPolicy"]).UnknownPolicy(policy),
        ).assess(estimate)
        assert report.fits is None, f"on_unknown={policy} 时包把未知窗口判成了 {report.fits!r}"


def test_the_payload_byte_limit_is_the_same_number_on_both_sides():
    """字节上限：宿主报告的那个上限，包拿同一个数当 `max_payload_bytes` 时给出同样的判决。"""

    payload = {"model": "m", "max_tokens": 1_024, "messages": [{"role": "user", "content": "x" * 5_000}]}
    host = inspect_request_budget(payload, context_window=200_000)
    limit = host.get("payload_limit")
    if not isinstance(limit, int) or limit <= 0:
        # 宿主这一版没有字节上限（或不可知）：那就只能比 token 维度，不能假装比过字节维度。
        assert host["fit"] is True
        pytest.skip("宿主这份配置没有字节上限，字节维度无从对照")

    assert host["fit"] is True and limit > 0
    estimate = HeuristicTokenEstimator().measure(
        MeasurementInput(messages=[{"role": "user", "content": "x" * 5_000}], model="m")
    )
    budget = RequestBudget(ContextWindow(limit_tokens=200_000), max_payload_bytes=limit)
    assert budget.assess(estimate, payload_bytes=limit - 1).fits is True
    over = budget.assess(estimate, payload_bytes=limit + 1)
    assert over.fits is False and over.fits_payload is False


def _history_with_one_batch() -> list[dict]:
    return [
        {"role": "user", "content": "整理这两条资料"},
        {
            "role": "assistant",
            "content": [
                {"type": "toolCall", "id": "call-a", "name": "read", "arguments": {"path": "a.md"}},
                {"type": "toolCall", "id": "call-b", "name": "read", "arguments": {"path": "b.md"}},
            ],
        },
        {"role": "tool", "tool_call_id": "call-a", "tool_name": "read", "content": [{"type": "text", "text": "A"}]},
        {"role": "tool", "tool_call_id": "call-b", "tool_name": "read", "content": [{"type": "text", "text": "B"}]},
    ]


def test_neither_side_severs_an_indivisible_tool_batch():
    """批次大于「保留最近若干」的目标时，两侧都整批挪走，而不是从中间切开。"""

    history = _history_with_one_batch()
    # 目标为 0：按「尽量少保留」切，批次必须整体进入 compactable 一侧。
    compactable, recent = split_history_for_projection(history, keep_recent_tokens=0)
    assert recent == [], "目标为 0 时不该留下半批"
    assert [message["role"] for message in compactable] == ["user", "assistant", "tool", "tool"]

    fragments = message_fragments(_core_messages(history))
    assert [fragment.kind for fragment in fragments] == ["user-turn", "tool-roundtrip"]
    batch = fragments[-1]
    assert batch.declared_call_ids == ("call-a", "call-b")
    assert batch.answered_call_ids == ("call-a", "call-b")
    assert batch.positions == (1, 2, 3), "一次调用和它的两个结果必须在同一个片段里"


def test_neither_side_drops_an_unanswered_call():
    """未答复的调用：宿主拒绝对这段历史做切分，包把它**留在片段里**并标成未答复。"""

    history = _history_with_one_batch()[:-1]  # 去掉 call-b 的结果
    with pytest.raises(IncompleteToolBatchError):
        split_history_for_projection(history, keep_recent_tokens=0)

    fragments = message_fragments(_core_messages(history))
    batch = fragments[-1]
    assert batch.declared_call_ids == ("call-a", "call-b")
    assert batch.answered_call_ids == ("call-a",), "未答复的 call-b 不许被算成已答复"
    assert "call-b" in batch.declared_call_ids


def _core_messages(history: list[dict]):
    """把宿主的 wire 形状还原成 core 消息：两侧量的必须是同一份历史。"""

    from backend.agent_core.types import message_from_json

    # core 的角色名是 `toolResult`；宿主侧 wire 形状里写的是 `tool`。两侧量的必须是同一份历史，
    # 所以只在这里做一次角色名映射，别处都不许再改形状。
    return [
        message_from_json({**message, "role": "toolResult"} if message.get("role") == "tool" else message)
        for message in history
    ]


# --- C4：工具输出截断的两侧形状（只读；C4-1 是已记录的差异） ------------------


def test_the_host_truncates_head_only_while_the_package_keeps_head_and_tail():
    """C4 的前置对照：两侧都截，但**截的形状不同** —— 这是已记录的差异 C4-1。

    * 宿主 `bounded_value(text, 20000)`：保留**开头**到上限，末尾一个「…」，尾部整段丢掉；
    * 包 `bounded_tool_output(..., max_chars=20000, head_chars=1200, tail_chars=800)`：保留开头
      1200 + 结尾 800，并在结果里写明**丢了**多少字符、以及原文的工件引用。

    所以不能把包直接接上去：那会把模型看到的工具输出从 ~20,000 字符缩到 ~2,000 字符。C4 需要先定
    「保留多少」（把宿主的上限映射成包的 head/tail），再切换。
    """

    from backend.agent_limits import bounded_value
    from yanxu_harness.context import InMemoryArtifactStore, ToolOutputPolicy, bounded_tool_output

    text = "HEAD" + "A" * 14_996 + "B" * 14_996 + "TAIL"
    host = bounded_value(text, 20_000)
    package = bounded_tool_output(
        text,
        policy=ToolOutputPolicy(max_chars=20_000, head_chars=1_200, tail_chars=800),
        store=InMemoryArtifactStore(),
        call_id="call-1",
        tool_name="read_file",
    )

    # 两侧都不会把整份原文塞给模型。
    assert len(host) <= 20_000 < len(text)
    assert len(package.text) < len(text)

    # 宿主：只有开头，尾部丢掉，且不说丢了多少。
    assert host.startswith("HEAD")
    assert not host.endswith("TAIL")
    assert host.endswith("…")

    # 包：开头与结尾都在（前面带一条「截断说明」横幅），并且**如实说明**丢了多少、原文在哪。
    assert package.text.startswith("[tool result truncated:")
    assert "artifact_ref=" in package.text, "包必须告诉模型原文去哪儿读"
    assert "HEAD" in package.text and "TAIL" in package.text
    assert package.omitted_chars == len(text) - (1_200 + 800)
    assert package.original_chars == len(text)
    assert package.ref is not None and package.ref.artifact_id

    # 差异本身：包保留的字符数远小于宿主的窗口 —— 切换前必须先定「保留多少」。
    assert len(package.text) < len(host) / 5
