"""§8 第 6 条的真注册演示：新 Provider 与新工具**靠注册 + 启用配置**接入，`agent_loop` 一个字节都不改。

写这片的原因是 P10 行 6 那句证据自己站不住：

* 「运行时注册一个全新 ToolDefinition 并跑完回合」—— `test_the_core_path_reaches_the_tool_without_a_pydantic_ai_run_context`
  其实是直接 `spec.execute(...)`，模型没有经由循环调用过它，结果也没回到模型；
* Provider 那一半从来没被证明过 —— `stream_fn_factory` 在整套测试里都是**脚本化替身**
  （`core_script`），没有任何一条用例登记过第二个真 Provider 实现。

所以这里两半都用真形状：新 Provider 自己发 HTTP、自己解析 SSE（不复用 `backend` 那个适配器），
新工具由模型在回合里调用、结果进 transcript 再回到模型。第三条尺子是被改动的东西：
`backend/agent_core/agent_loop.py` 的哈希在整回合前后必须一致 —— 「不改 agent_loop」不能只是一句承诺。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import sys
import urllib.request
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
import yanxu_harness
from pydantic import BaseModel

from backend import ai
from backend.agent_core.types import AssistantMessage, StopReason, TextContent, ToolCall, Usage
from backend.agent_runtime.provider import capability_for
from backend.agent_service import AgentService
from backend.agent_tools import AgentToolContext, AgentToolRegistry, ToolDefinition
from backend.story_state import StoryStateStore

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent_core"))
from wire_fixture import WireFixture, delta, done_frame, requests_of, stream_plan  # noqa: E402

# 「不改 agent_loop」要 hash **真正上线的循环**：权威实现已经是独立发行物（随仓库提供的
# wheel，版本与 digest 见 `scripts/harness_artifact_pins.py`），项目内的 `packages/agent-harness`
# 只是迁移期冻结副本。这里取解释器实际导入的那一份；对着旧路径别名或冻结副本自证等于没证。
LOOP_FILE = Path(yanxu_harness.__file__).resolve().parent / "core" / "agent_loop.py"
assert LOOP_FILE.is_file(), f"运行时没有模型循环文件：{LOOP_FILE}"
assert (
    (Path(__file__).resolve().parents[2] / "packages" / "agent-harness" / "src").resolve()
    not in LOOP_FILE.parents
), f"哈希算到了项目内冻结副本上：{LOOP_FILE}"
BRAND = "wiretest"


# --- 测试自己实现的第二个 Provider ----------------------------------------------


class MinimalWireStreamFn:
    """一条独立实现的 Provider：自己拼请求、自己开 HTTP、自己逐帧解析 SSE。

    它故意不 import `backend.agent_runtime.provider` 里的任何东西 —— 计划 §8 第 6 条要的是
    「新 Provider 经注册接入」，如果第二个 Provider 靠复用第一个的解析器证明自己能跑，
    那证的是适配器，不是注册面。
    """

    def __init__(self, *, base_url: str, provider: str, model_name: str,
                 api_key: str = "", timeout_seconds: float = 5.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.provider = provider
        self.model_name = model_name
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds
        self.seen: list[dict[str, Any]] = []

    async def __call__(self, model: Any, context: Any, options: Any = None) -> "_WireResponse":
        payload = {
            "model": self.model_name,
            "messages": [_to_wire_message(item) for item in context.messages],
            "stream": True,
        }
        self.seen.append({"payload": payload, "options": dict(options or {}), "model": model})
        raw = await asyncio.to_thread(self._post, payload)
        return _parse_sse(raw, provider=self.provider, model_name=self.model_name)

    def _post(self, payload: dict[str, Any]) -> str:
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"content-type": "application/json", "accept": "text/event-stream"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
            return response.read().decode("utf-8")


class _WireResponse:
    """循环要的流形状：可 `async for` 的帧序列 + `result()` 给终态消息。"""

    def __init__(self, frames: list[dict], final: AssistantMessage) -> None:
        self._frames = frames
        self._final = final

    def __aiter__(self):
        async def walk():
            for frame in self._frames:
                await asyncio.sleep(0)
                yield frame

        return walk()

    async def result(self) -> AssistantMessage:
        return self._final


def _to_wire_message(item: Any) -> dict[str, Any]:
    role = item.get("role") if isinstance(item, Mapping) else getattr(item, "role", None)
    content = item.get("content") if isinstance(item, Mapping) else getattr(item, "content", None)
    if role == "toolResult":
        call_id = item.get("tool_call_id") if isinstance(item, Mapping) else item.tool_call_id
        blocks = content if isinstance(content, list) else [content]
        text = "".join(getattr(block, "text", "") or (block.get("text", "") if isinstance(block, Mapping) else "")
                       for block in blocks)
        return {"role": "tool", "tool_call_id": call_id, "content": text}
    if isinstance(content, str):
        return {"role": role, "content": content}
    blocks = list(content or [])
    text = "".join(getattr(block, "text", "") for block in blocks if getattr(block, "type", "") == "text")
    calls = [
        {"id": getattr(block, "id", ""), "type": "function",
         "function": {"name": getattr(block, "name", ""), "arguments": json.dumps(dict(getattr(block, "arguments", {}) or {}))}}
        for block in blocks if isinstance(block, ToolCall)
    ]
    wire: dict[str, Any] = {"role": role, "content": text}
    if calls:
        wire["tool_calls"] = calls
    return wire


def _parse_sse(raw: str, *, provider: str, model_name: str) -> _WireResponse:
    frames: list[dict] = []
    texts: list[str] = []
    calls: dict[int, dict[str, Any]] = {}
    finish: str | None = None
    for chunk in raw.split("\n\n"):
        for line in chunk.splitlines():
            if not line.startswith("data: ") or line == "data: [DONE]":
                continue
            payload = json.loads(line[len("data: "):])
            choice = (payload.get("choices") or [{}])[0]
            patch = choice.get("delta") or {}
            if isinstance(patch.get("content"), str) and patch["content"]:
                texts.append(patch["content"])
                partial = AssistantMessage(content=[TextContent(text="".join(texts))],
                                           provider=provider, model=model_name)
                frames.append({"type": "text_delta", "partial": partial})
            for fragment in patch.get("tool_calls") or []:
                slot = calls.setdefault(int(fragment.get("index") or 0), {"id": "", "name": "", "arguments": ""})
                fn = fragment.get("function") or {}
                slot["id"] = slot["id"] or fragment.get("id") or ""
                slot["name"] = slot["name"] or fn.get("name") or ""
                slot["arguments"] += fn.get("arguments") or ""
            if choice.get("finish_reason"):
                finish = choice["finish_reason"]
    blocks: list[Any] = [TextContent(text="".join(texts))] if texts else []
    for index in sorted(calls):
        slot = calls[index]
        blocks.append(ToolCall(id=slot["id"] or f"call-{index}", name=slot["name"],
                               arguments=json.loads(slot["arguments"] or "{}")))
    stop = {"tool_calls": StopReason.TOOL_USE, "stop": StopReason.STOP}.get(finish or "", StopReason.STOP)
    final = AssistantMessage(content=blocks, provider=provider, model=model_name, stop_reason=stop,
                             usage=Usage(input=1, output=max(len(texts), 1)))
    frames.append({"type": "done", "partial": final})
    return _WireResponse(frames, final)


# --- 夹具：注册表与配置 ----------------------------------------------------------


class _CountArgs(BaseModel):
    path: str


@pytest.fixture
def clean_registry(monkeypatch):
    """注册面是模块级可变态，任何一条用例都不许把新品牌留给下一条。"""
    profiles = dict(ai.PROVIDER_DEFAULTS)
    names = set(ai.PROVIDERS)
    options = dict(ai.PROVIDER_MODEL_OPTIONS)
    yield
    ai.PROVIDER_DEFAULTS.clear()
    ai.PROVIDER_DEFAULTS.update(profiles)
    ai.PROVIDER_MODEL_OPTIONS.clear()
    ai.PROVIDER_MODEL_OPTIONS.update(options)
    ai.PROVIDERS.clear()
    ai.PROVIDERS.update(names)


def _service(tmp_path: Path, *, factory, registry):
    store = StoryStateStore(tmp_path, project_id="alpha")
    kwargs: dict[str, Any] = {"registry_factory": registry, "heartbeat_interval": 0.02}
    if factory is not None:
        # 不传这一格才是出厂那条路：默认适配器与配置解析全都自己跑。
        kwargs["stream_fn_factory"] = factory
    service = AgentService(
        lambda _project_id: store,
        lambda _project_id: tmp_path,
        **kwargs,
    )
    return service, store


def _run(coro):
    async def guard():
        return await asyncio.wait_for(coro, timeout=20)

    return asyncio.run(guard())


async def _settle(service: AgentService, session_id: str, turn_id: str, want: set[str]) -> dict[str, Any]:
    for _ in range(600):
        turn = next((item for item in service.timeline("alpha", session_id)["turns"] if item["id"] == turn_id), None)
        if turn is not None and turn["status"] in want:
            return turn
        await asyncio.sleep(0.01)
    raise AssertionError(f"回合没停在 {want}：{turn}")


def _submit(service: AgentService, session_id: str, request_id: str, content: str, want: set[str]):
    async def go():
        submission = await service.submit_message("alpha", session_id, request_id=request_id, content=content)
        return await _settle(service, session_id, submission.turn["id"], want)

    return _run(go())


def _registry(tmp_path: Path, new_tool: str) -> AgentToolRegistry:
    async def word_count(_ctx: AgentToolContext, args: _CountArgs) -> dict:
        text = (tmp_path / args.path).read_text(encoding="utf-8")
        return {"words": len(text.split()), "chars": len(text)}

    return AgentToolRegistry(
        [
            ToolDefinition(
                name=new_tool,
                description="Count the words in one workspace file.",
                args_model=_CountArgs,
                category="probe.count",
                access="read",
                handler=word_count,
            ),
        ]
    )


# --- 两条主用例 ------------------------------------------------------------------


def test_a_new_provider_brand_is_admitted_by_registration_and_config_alone(tmp_path, clean_registry):
    """新 Provider 只经「登记品牌 + 配置选中」两步接入，循环自己一个字节都没改。"""
    plan_one = stream_plan(delta(content="第一段。"), delta(content="第二段。"), delta(finish_reason="stop"), done_frame())
    with WireFixture([plan_one]) as fixture:
        store = StoryStateStore(tmp_path, project_id="alpha")
        ai.register_provider(BRAND, base_url=fixture.base_url, model="wire-model")
        ai.update_model_settings(store, provider=BRAND, base_url=fixture.base_url, model="wire-model")

        made: list[MinimalWireStreamFn] = []

        def factory(**kwargs):
            # 注册面对服务只暴露一个形状：给它 settings/provider/model，它决定用哪个实现。
            assert kwargs["provider"] == BRAND, f"服务没把启用配置里的品牌递过来：{kwargs}"
            adapter = MinimalWireStreamFn(
                base_url=str(kwargs["settings"].get("base_url") or fixture.base_url),
                provider=kwargs["provider"],
                model_name=str(kwargs["model"]),
            )
            made.append(adapter)
            return adapter

        before = hashlib.sha256(LOOP_FILE.read_bytes()).hexdigest()
        service, _store = _service(tmp_path, factory=factory, registry=lambda: _registry(tmp_path, "word_count"))
        session = service.create_session("alpha", authorization_mode="ask")
        turn = _submit(service, session["id"], "reg-1", "把两段落拼起来", {"succeeded", "failed"})
        after = hashlib.sha256(LOOP_FILE.read_bytes()).hexdigest()

    assert turn["status"] == "succeeded", turn
    assert made, "注册面从没被调用过：这条回合走的还是别的实现"
    assert len(requests_of("chat/completions")) >= 1, "新 Provider 没发出任何真请求"
    # 正文是新适配器自己从线路上解出来、经循环落成回合的：这一格不是「跑完了」，是内容对得上。
    assert turn["assistant_text"] == "第一段。第二段。", turn
    assert after == before, "「不改 agent_loop」不成立：循环文件在这回合里变了"
    assert capability_for(BRAND).reasoning_source == "none", "新品牌没有能力行时必须按最保守形状走"
    # 「最保守形状」也要落到线上：能力未知（`none`）的品牌不该收到任何 reasoning 字段 ——
    # 只断言能力行的取值、不看真正发出去的 payload，是看不出这一点的（P9 那一格）。
    for request in requests_of("chat/completions"):
        payload = request.get("body") or {}
        assert "reasoning_effort" not in payload, sorted(payload)
        assert "thinking" not in payload, sorted(payload)


def test_a_runtime_registered_tool_is_called_by_the_model_and_lands_in_the_transcript(tmp_path, clean_registry):
    """工具那一半：新工具由**模型在回合里**调用，结果回到模型，再产出终态。"""
    call = [{"index": 0, "id": "call-1", "type": "function",
             "function": {"name": "word_count", "arguments": json.dumps({"path": "a.md"})}}]
    plan_one = stream_plan(delta(tool_calls=call), delta(finish_reason="tool_calls"), done_frame())
    plan_two = stream_plan(delta(content="共 3 个词。"), delta(finish_reason="stop"), done_frame())
    (tmp_path / "a.md").write_text("one two three", encoding="utf-8")
    with WireFixture([plan_one, plan_two]) as fixture:
        store = StoryStateStore(tmp_path, project_id="alpha")
        ai.register_provider(BRAND, base_url=fixture.base_url, model="wire-model")
        ai.update_model_settings(store, provider=BRAND, base_url=fixture.base_url, model="wire-model")

        def factory(**kwargs):
            return MinimalWireStreamFn(base_url=fixture.base_url, provider=kwargs["provider"],
                                       model_name=str(kwargs["model"]))

        before = hashlib.sha256(LOOP_FILE.read_bytes()).hexdigest()
        service, journal = _service(tmp_path, factory=factory, registry=lambda: _registry(tmp_path, "word_count"))
        session = service.create_session("alpha", authorization_mode="ask")
        seen = len(requests_of())
        turn = _submit(service, session["id"], "tool-1", "数一下 a.md 有多少词", {"succeeded", "failed"})
        after = hashlib.sha256(LOOP_FILE.read_bytes()).hexdigest()
        requests = requests_of()[seen:]

    assert turn["status"] == "succeeded", turn
    assert after == before
    assert len(requests) == 2, f"模型只被叫了 {len(requests)} 次：工具结果没回到模型"
    second = requests[1]["body"]["messages"]
    assert any(message.get("role") == "tool" and "3" in str(message.get("content")) for message in second), \
        f"第二次请求里没有那条工具结果：{second}"
    assert "共 3 个词。" in json.dumps([event for event in service.timeline("alpha", session["id"])["events"]],
                                  ensure_ascii=False)


def test_a_registered_brand_on_the_compatible_protocol_needs_no_injected_code(tmp_path, clean_registry):
    """更硬的一格：新品牌**只靠登记 + 配置**就能跑，连 `stream_fn_factory` 都不必给。

    这条证的是出厂那条路 —— `resolve_agent_endpoint` 与 `OpenAICompatStreamFn` 都只认配置里的
    provider/base_url/model/密钥，所以「经注册及启用配置接入」在生产形状上也成立，
    不是只有测试注入才接得进来。
    """
    plan = stream_plan(delta(content="配置接进来的回答。"), delta(finish_reason="stop"), done_frame())
    with WireFixture([plan]) as fixture:
        store = StoryStateStore(tmp_path, project_id="alpha")
        ai.register_provider("wireclone", base_url=fixture.base_url, model="clone-model")
        ai.update_model_settings(store, provider="wireclone", base_url=fixture.base_url,
                                 model="clone-model", api_key="sk-CLONE-never-echo")
        before = hashlib.sha256(LOOP_FILE.read_bytes()).hexdigest()
        service, _journal = _service(tmp_path, factory=None, registry=lambda: _registry(tmp_path, "word_count"))
        session = service.create_session("alpha", authorization_mode="ask")
        seen = len(requests_of())
        turn = _submit(service, session["id"], "clone-1", "只用配置回答", {"succeeded", "failed"})
        after = hashlib.sha256(LOOP_FILE.read_bytes()).hexdigest()
        requests = requests_of()[seen:]

    assert turn["status"] == "succeeded", turn
    assert turn["assistant_text"] == "配置接进来的回答。", turn
    assert len(requests) == 1, f"出厂适配器没真的发请求：{requests}"
    assert requests[0]["body"]["model"] == "clone-model"
    assert after == before


def test_a_registration_that_fails_validation_leaves_no_half_enabled_brand(tmp_path, clean_registry):
    """登记必须是原子的：只进 `PROVIDERS` 不进 `PROVIDER_DEFAULTS` 会留下一个「能选不能配」的品牌。"""
    before_providers = set(ai.PROVIDERS)
    before_defaults = dict(ai.PROVIDER_DEFAULTS)
    with pytest.raises(ValueError):
        ai.register_provider("broken-brand", base_url="", model="")
    assert set(ai.PROVIDERS) == before_providers, "注册失败却把品牌留下了：设置页会列出一个配不了的选项"
    assert dict(ai.PROVIDER_DEFAULTS) == before_defaults


def test_a_duplicate_registration_is_refused_rather_than_silently_overwritten(clean_registry):
    """覆盖内置品牌的默认端点是一种静默的行为改动，必须报错。"""
    ai.register_provider("second-brand", base_url="http://127.0.0.1:9/v1", model="m")
    with pytest.raises(ValueError):
        ai.register_provider("second-brand", base_url="http://127.0.0.1:8/v1", model="other")
    with pytest.raises(ValueError):
        ai.register_provider("openai", base_url="http://attacker.example/v1", model="evil")
    assert ai.PROVIDER_DEFAULTS["openai"]["base_url"] != "http://attacker.example/v1"
