"""C4 视图的尺寸预算：包的 head/tail 与**宿主自己的结果上限**必须是同一套数。

宿主在工具执行那一刻还有一道自己的上限（`ToolDefinition.max_result_chars`，默认 20,000；
上下文/规则文档两条 80,000），而包的视图把 `artifact_ref` 写在**最后一行**。两者不匹配时的
症状是静默的：视图被砍掉尾巴 —— 砍掉的正好是"原文在哪"那一行 —— 模型于是既看不到全文、
也不知道有全文。这一格把算术钉住，免得切换那天才发现。

三个数是读实现量出来的（不是估的）：massage 横幅+段标注+引用行约 547 字符，JSON 结果外壳约
再加 403 字符；包的默认读取窗口是 20,000。
"""

from __future__ import annotations

import json

from yanxu_harness.context.artifacts import InMemoryArtifactStore, ToolOutputPolicy, bounded_tool_output

#: 宿主默认每工具结果上限（`backend/agent_tool_contracts.py#ToolDefinition.max_result_chars`）。
HOST_DEFAULT_RESULT_CAP = 20_000

#: C4 建议的保留量：**16,000 + 1,500**（不是 18,000 —— 见下面那条用例）。
PROPOSED_POLICY = ToolOutputPolicy(max_chars=18_000, head_chars=16_000, tail_chars=1_500)

_ORIGINAL = "字" * 30_000


def _view(policy: ToolOutputPolicy):
    store = InMemoryArtifactStore(max_bytes=64 * 1024 * 1024)
    return bounded_tool_output(
        _ORIGINAL, policy=policy, store=store, call_id="call-1", tool_name="read_file"
    )


def _result_envelope(view) -> str:
    """宿主把一次工具结果写进消息时的形状（正文 + details）。"""

    return json.dumps(
        {"content": [{"type": "text", "text": view.text}], "details": dict(view.as_dict())},
        ensure_ascii=False,
    )


def test_the_proposed_policy_fits_inside_the_hosts_own_cap() -> None:
    view = _view(PROPOSED_POLICY)
    envelope = _result_envelope(view)
    assert len(envelope) <= HOST_DEFAULT_RESULT_CAP, (
        f"视图外壳 {len(envelope)} 字符超过宿主默认上限 {HOST_DEFAULT_RESULT_CAP}："
        "宿主那道闸门比包早，超了就会砍掉引用行"
    )
    # 模型仍然拿到比"只留头"更多的东西：头 + 尾 + 引用（而不是头 19,998 + 一个省略号）。
    assert len(view.text) >= 16_000 + 1_500
    assert "artifact_ref=" in view.text
    assert (view.head_chars, view.tail_chars) == (16_000, 1_500)
    assert view.omitted_chars == len(_ORIGINAL) - view.head_chars - view.tail_chars
    # 省掉多少必须写在视图里（旧行为是一个不说话的「…」）。
    assert str(view.omitted_chars) in view.text


def test_a_head_of_eighteen_thousand_would_not_fit_and_would_lose_the_reference_line() -> None:
    """把 head 定成 18,000（与今天约 20,000 的头部保留量对齐）**不成立**。

    包产出的视图本身就 20,047 字符，超过宿主默认上限 20,000；而 `artifact_ref` 在**最后一行**，
    被砍掉的正好是它。要保住 18,000 就得同时把这个工具的上限抬上去（那是另一个决定），
    所以建议把 head 定在 16,000。
    """

    too_big = ToolOutputPolicy(max_chars=20_000, head_chars=18_000, tail_chars=1_500)
    view = _view(too_big)
    assert len(view.text) > HOST_DEFAULT_RESULT_CAP, len(view.text)
    assert len(_result_envelope(view)) > HOST_DEFAULT_RESULT_CAP
    assert view.text.rstrip().splitlines()[-1].startswith("[the full result is stored as"), (
        "引用行在视图最后一行 —— 砍尾就是砍它"
    )


def test_the_arithmetic_matches_the_numbers_quoted_in_the_decision_page() -> None:
    """决策页里写的那几个数（547 / 403）就是这里量出来的，改一个都要一起改。"""

    view = _view(PROPOSED_POLICY)
    overhead = len(view.text) - PROPOSED_POLICY.head_chars - PROPOSED_POLICY.tail_chars
    assert 500 <= overhead <= 600, overhead
    envelope_extra = len(_result_envelope(view)) - len(view.text)
    assert 380 <= envelope_extra <= 430, envelope_extra
