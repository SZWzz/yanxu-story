"""真 Provider Adapter ×「先调工具、再答正文」的回合 —— P10 差分量具查出来的那条接缝。

`scripts/p10_engine_contract_probe.py` 把 `fb2e21e` 与当前树对着同一个桩（sha256 钉死）各跑一遍，
量出：带 ≥1 次工具调用的回合在新引擎上一律 `run_failed(invalid_model_output)`，旧引擎能答出正文。
服务端的来源是 `agent_service.py` 那句 `raise ValueError("assistant output is empty")` ——
三个正文来源 `result.output / completion_payload["text"] / assistant_text` 同时为空。

这条用例故意**不**用脚本流：脚本流自己造 `text_delta` 那个键，正是 P10 §5.1 那次「两侧单测各自绿、
接缝上是坏的」的同一种瞎。这里走交付物真的会用的适配器（`OpenAICompatStreamFn`）+ `WireFixture`
发的真 wire 帧，所以它一红就说明产品坏了，而不是夹具没配合。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for extra in (ROOT, ROOT / "tests", ROOT / "tests/agent_core", ROOT / "tests/agent_runtime"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

from backend.agent_runtime.provider import OpenAICompatStreamFn  # noqa: E402
from wire_fixture import WireFixture, delta, done_frame, frame, requests_of, stream_plan  # noqa: E402

# 共享 test_core_service_flow 的服务夹具与等待助手：另写一份会产生「两份差一点相同的服务装配」。
from test_core_service_flow import _events, _service, _submit_and_wait  # noqa: E402

ANSWER = "读完那一页了：海边的信号塔还在转，所以这一回合该有正文留给作者。"


def _tool_round(call_id: str, path: str) -> dict:
    return stream_plan(
        frame(delta(tool_calls=[{"index": 0, "id": call_id, "type": "function",
                                "function": {"name": "read_file",
                                             "arguments": json.dumps({"path": path})}}])),
        frame(delta(finish_reason="tool_calls")),
        done_frame(),
    )


def _answer_round_server_layout(text: str) -> dict:
    """`OpenAICompatStreamFn` 服务端常见的分帧：先一帧空 `role/content`，再按片给正文。

    差分量具里失败的那一回合，最后一次响应就是这个形状；而 §5.1 那条接缝用例用的是单帧
    `delta(content=…)` —— 两种布局的差别正是这条用例要盖住的东西。
    """
    pieces = [text[i:i + 24] for i in range(0, len(text), 24)] or [text]
    frames = [frame(delta(content=""))]
    frames += [frame(delta(content=piece)) for piece in pieces]
    frames += [frame(delta(finish_reason="stop")), done_frame()]
    return stream_plan(*frames)


def test_a_tool_round_answered_by_the_real_adapter_reaches_the_author(tmp_path):
    (tmp_path / "a.md").write_text("海边的信号塔", encoding="utf-8")
    calls = {"core": 0}
    with WireFixture([_tool_round("call-read-1", "a.md"), _answer_round_server_layout(ANSWER)]) as fixture:
        stream = OpenAICompatStreamFn(
            base_url=fixture.base_url, api_key="sk-multiround", provider="openai",
            model_name="fixture-model", timeout_seconds=5.0,
        )
        service, _journal, _store = _service(tmp_path, stream=stream, calls=calls)
        session = service.create_session("alpha", authorization_mode="auto")
        turn = _submit_and_wait(service, session["id"], "multiround-1", "把那一页读一遍", {"succeeded", "failed"})
        requests = [req["body"]["messages"] for req in requests_of()]

    events = _events(service, session["id"])
    assert len(requests) == 2, f"工具结果没回到模型：只发了 {len(requests)} 次请求；{events}"
    assert [m["role"] for m in requests[-1]] == ["system", "user", "assistant", "tool"], requests[-1]
    assert turn["status"] == "succeeded", f"带工具的回合被记成 {turn['status']}/{turn.get('error_code')}：{events}"
    assert "assistant_message_completed" in events, f"作者看不到收尾正文：{events}"
    assert "run_failed" not in events, f"带工具的回合被折成失败：{events}"


def test_two_tool_rounds_then_an_answer_also_reaches_the_author(tmp_path):
    """差分量具里失败的就是这一格：两次 read_file 之后再答正文。"""
    (tmp_path / "a.md").write_text("海边的信号塔", encoding="utf-8")
    (tmp_path / "b.md").write_text("第二份笔记", encoding="utf-8")
    calls = {"core": 0}
    with WireFixture([
        _tool_round("call-read-1", "a.md"),
        _tool_round("call-read-2", "b.md"),
        _answer_round_server_layout(ANSWER),
    ]) as fixture:
        stream = OpenAICompatStreamFn(
            base_url=fixture.base_url, api_key="sk-multiround", provider="openai",
            model_name="fixture-model", timeout_seconds=5.0,
        )
        service, _journal, _store = _service(tmp_path, stream=stream, calls=calls)
        session = service.create_session("alpha", authorization_mode="auto")
        turn = _submit_and_wait(service, session["id"], "multiround-2", "两份笔记都读一遍", {"succeeded", "failed"})
        requests = [req["body"]["messages"] for req in requests_of()]

    events = _events(service, session["id"])
    assert len(requests) == 3, f"第三请求没发出去：{len(requests)} 次；{events}"
    assert turn["status"] == "succeeded", f"两个工具回合后答不出正文：{turn['status']}/{turn.get('error_code')} {events}"
    assert "assistant_message_completed" in events, f"作者看不到收尾正文：{events}"


def _tool_results(service, session_id: str) -> list[dict]:
    return [event.get("payload", {}).get("result") for event in
            service.timeline("alpha", session_id)["events"] if event.get("type") == "tool_finished"]


def test_a_tool_result_reaches_the_author_as_the_handler_dict_not_the_internals(tmp_path):
    """#28：`tool_finished.result` 的**值**形状不能变成 core 的 ToolReturn 外壳。

    差分量具比的是载荷键集，两棵树键集相同 —— 差异全在值上：旧树发 handler 的 dict，
    新树发 `{content:[TextContent(…)], details, usage, terminate}`。那既是公开 API 的形状
    变化，也把内部表示外发到浏览器（AGENTS.md「原始模型内容不进公开 DTO」同一条边界）。
    """
    (tmp_path / "a.md").write_text("海边的信号塔", encoding="utf-8")
    calls = {"core": 0}
    with WireFixture([_tool_round("call-read-1", "a.md"), _answer_round_server_layout(ANSWER)]) as fixture:
        stream = OpenAICompatStreamFn(
            base_url=fixture.base_url, api_key="sk-shape", provider="openai",
            model_name="fixture-model", timeout_seconds=5.0,
        )
        service, _journal, _store = _service(tmp_path, stream=stream, calls=calls)
        session = service.create_session("alpha", authorization_mode="auto")
        _submit_and_wait(service, session["id"], "shape-1", "读那一页", {"succeeded", "failed"})
        results = _tool_results(service, session["id"])

    assert results == [{"content": "海边的信号塔"}], f"外发的是内部表示：{results}"
