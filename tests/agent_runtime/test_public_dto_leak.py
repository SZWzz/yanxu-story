"""计划 §8 第 3 条的后半句：「原始模型内容不泄漏到公开 DTO」——这条此前没有任何用例整体扫过。

已有的两块砖各自只盖住一角：`test_provider_frames_and_thinking_never_reach_the_public_projection`
在投影器层判「这类帧不外发」，`test_agent_stub_provider` 只在**失败路径**上扫过一次密钥哨兵。
这里跑一次真的成功回合（出厂适配器 + 真 HTTP 桩，不注入 `stream_fn_factory`），然后把**全部对外面**
—— timeline 的 turns/events/artifacts、台账里持久化的事件载荷 —— 拼成一份文本，要求：

* 桩里那条隐藏推理的**内容**、一个厂商私有字段的**键名**、密钥哨兵，三者都不得出现；
* 可见回答**必须**出现 —— 没有这条正对照，「什么都不外发」也能让上面三条通过（投影器那条用例
  正是因为前面先 `assert == []`，最后那句「内容不在载荷里」扫的是一个空列表）。

**这三条里哪些是被变异钉住的，写明白**：`MX20`（投影把 thinking/工具增量当文字外发）会把这条用例打红，
所以隐藏推理那格有牙。厂商私有键那一格目前**做不成变异**：把 `provider.py` 的 `self.raw_finish = finish`
改成塞整份厂商帧之后，回合照样成功、`timeline` 与台账事件里没有那个键，连服务端 sqlite 里都没有 ——
终态字段在 codec/持久化边界就被丢掉，是观测等价的改动（探测过改前/改后各一次成功回合）。
留着它当第二道静态检查，但它不算「被证明守住」。凭据那一格的变异证明在 `MX21`：
把 `api_key` 拼进终态失败消息，`tests/test_agent_stub_provider.py` 的三条参数化断言全红。
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from backend.agent_service import AgentService
from backend.agent_store import AgentStore
from backend.ai import update_model_settings
from backend.story_state import StoryStateStore

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wire_fixture import WireFixture, delta, done_frame, frame, stream_plan  # noqa: E402

ANSWER = "潮水退到第三道石阶就停了。"
REASON_MARKER = "内部推理-绝不出现在浏览器-9F31"
VENDOR_RAW_KEY = "xVendorPrivateFrameBlob"
SENTINEL_KEY = "sk-DTO-leak-canary-never-echo"


def _run(coro: Any) -> Any:
    return asyncio.run(asyncio.wait_for(coro, timeout=25))


async def _one_turn(service: AgentService, store: AgentStore) -> tuple[str, dict[str, Any], list[dict[str, Any]]]:
    """提交与等待必须在同一个事件循环里：`submit_message` 的 worker 挂在当前 loop 上。"""
    session = service.create_session("alpha")
    session_id = session["id"]
    await service.submit_message("alpha", session_id, request_id="dto-1", content="写一句话")
    for _ in range(600):
        timeline = service.timeline("alpha", session_id)
        if timeline["turns"][0]["status"] in {"succeeded", "failed", "canceled", "outcome_unknown"}:
            return session_id, timeline, store.list_events(session_id)
        await asyncio.sleep(0.01)
    raise AssertionError("回合没有进入终态")


def test_a_successful_turn_exposes_no_raw_provider_content(tmp_path):
    raw_frame = {
        "id": "chatcmpl-private",
        "object": "chat.completion.chunk",
        "created": 1,
        "model": "leak-model",
        "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
        VENDOR_RAW_KEY: {"blob": "厂商私有帧"},
    }
    plan = stream_plan(
        delta(reasoning=REASON_MARKER),
        delta(content=ANSWER[:8]),
        delta(content=ANSWER[8:]),
        frame(f"data: {json.dumps(raw_frame, ensure_ascii=False)}\n\n"),
        done_frame(),
    )
    with WireFixture([plan]) as fixture:
        store = StoryStateStore(tmp_path, project_id="alpha")
        update_model_settings(store, provider="openai", base_url=fixture.base_url,
                              model="leak-model", api_key=SENTINEL_KEY)
        service = AgentService(lambda _pid: store, lambda _pid: tmp_path)
        journal = AgentStore(store)
        session_id, timeline, events = _run(_one_turn(service, journal))

    turn = timeline["turns"][0]
    assert turn["status"] == "succeeded", turn
    blob = json.dumps({"timeline": timeline, "events": events}, ensure_ascii=False, default=str)

    # 正对照：这一回合确实往外发了东西，于是「什么都没泄漏」不是一句空话。
    assert ANSWER in blob, "对外载荷里连可见回答都没有 —— 这条扫描失去意义"
    assert turn.get("assistant_text") == ANSWER, turn
    for marker, why in (
        (REASON_MARKER, "隐藏推理内容进了对外载荷"),
        (VENDOR_RAW_KEY, "厂商私有帧的键名被顺带存了下来"),
        (SENTINEL_KEY, "凭据出现在给浏览器看的面上"),
        ("厂商私有帧", "厂商私有帧的值被顺带存了下来"),
    ):
        assert marker not in blob, f"{why}：{marker}"
