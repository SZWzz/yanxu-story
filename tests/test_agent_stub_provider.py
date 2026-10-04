"""T20 canary: the Agent's *production* model path against a local OpenAI-shaped endpoint.

Why this file exists: `backend/ai.resolve_agent_endpoint` refuses `fake`/`test` providers for
the Agent, so every end-to-end turn written before P06 went through an injected
`model_factory` and never touched the code that reads configured provider settings, opens the
socket, parses SSE and turns the answer into a staged artifact. That stretch of the pipeline
had no coverage at all until now. 0.6.0 P10 removed the old model loop, so what is under test
here is `agent_runtime/provider.OpenAICompatStreamFn` driven by
`agent_runtime/runner.CoreHarness` through `AgentService`.

What it proves: the request really is built from stored settings (including the resolved
credential), the streamed answer becomes the turn's `assistant_text` and a reviewable
artifact, and the provider failures that reach an author land as a **machine-readable code
plus one Chinese sentence** rather than as prose.
What it does **not** prove: anything about model quality. The reply is fixed text from
`tests/stub_openai_server.py`; a real provider run remains a separate, author-authorized
measurement.

Why two stubs here: the passing turns use `tests/stub_openai_server.py` (spec-shaped, whole
body in one `wfile.write`), the failing turns use P06's `wire_fixture`, which writes frame by
frame and can die mid-stream — the only way to reach the adapter's own terminal-frame guard.
Both are protocol stubs, not models.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import sys
from types import SimpleNamespace
from pathlib import Path
from urllib.request import Request, urlopen

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
# `wire_fixture` 是 tests/agent_runtime 的共享工装（逐帧 write+flush、可注入故障）。pytest 只把
# 测试文件自己所在的目录放进 sys.path，所以这里显式加上 —— 复制一份工装会产生
# 「两份差一点的相同工装」那个老问题。
sys.path.insert(0, str(ROOT / "tests" / "agent_runtime"))

from backend.agent_core.types import (
    AgentContext,
    Model,
    StopReason,
    TextContent,
    UserMessage,
)  # noqa: E402
from backend.agent_runtime.provider import (  # noqa: E402
    PROVIDER_FAILURE_CODES,
    OpenAICompatStreamFn,
    classify_http_failure,
)
from backend.agent_service import AgentService  # noqa: E402
from backend.ai import update_model_settings  # noqa: E402
from backend.document_service import DocumentService  # noqa: E402
from backend.story_state import StoryStateStore  # noqa: E402
from child_process import popen_python_child  # noqa: E402
import stub_openai_server as stub_server  # noqa: E402
from stub_openai_server import StubProvider, requests_seen  # noqa: E402
from wire_fixture import WireFixture, delta, requests_of, stream_plan  # noqa: E402

ANSWER_TEXT = "脚步声停在门口，她没有抬头。"
CHAPTER_TEXT = "# 第一章\n\n灯塔的光每六秒扫过一次。\n她数到第三下就听见了脚步声。\n"
PASSAGE = "她数到第三下就听见了脚步声。"
SENTINEL_KEY = "sk-LIVE-canary-never-echo-me"


def test_stub_exposes_request_bodies_for_local_browser_acceptance():
    import json

    payload = {"messages": [{"role": "user", "content": "选定的来源摘要"}], "stream": False}
    with StubProvider(text="已收到") as stub:
        request = Request(
            f"{stub.base_url}/chat/completions",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"content-type": "application/json"},
        )
        with urlopen(request, timeout=5) as response:
            assert response.status == 200
        with urlopen(f"{stub.base_url}/__test__/requests", timeout=5) as response:
            captured = json.load(response)

    assert captured == {"requests": [payload]}
# 一格机器可读代码的形状，与 `agent_runtime/runner._MACHINE_CODE` 同一把尺子：作者界面按这一格
# 决定给哪句话、哪颗按钮，所以「散文当代码」必须在这里就红。
MACHINE_CODE = re.compile(r"[a-z][a-z0-9_]{2,60}")
HAN = re.compile(r"[一-鿿]")


def test_stub_returns_json_chat_completion_for_non_streaming_clients():
    reply = '{"findings":[],"goal_results":[]}'
    with StubProvider(text=reply) as stub:
        request = Request(
            f"{stub.base_url}/chat/completions",
            data=json.dumps({"model": "stub-writer", "messages": [{"role": "user", "content": "review"}]}).encode("utf-8"),
            headers={"content-type": "application/json"},
            method="POST",
        )
        with urlopen(request, timeout=5) as response:
            content_type = response.headers.get_content_type()
            payload = json.loads(response.read().decode("utf-8"))

    assert content_type == "application/json"
    assert payload["choices"][0]["message"]["content"] == reply


def test_streaming_stub_sends_the_first_text_frame_before_serializing_the_tail(monkeypatch):
    """P06's first-token timing must not include prebuilding every long-answer SSE frame."""
    original_dumps = stub_server.json.dumps
    serialized = 0

    def counted_dumps(*args, **kwargs):
        nonlocal serialized
        serialized += 1
        return original_dumps(*args, **kwargs)

    monkeypatch.setattr(stub_server.json, "dumps", counted_dumps)

    class Sink:
        def __init__(self):
            self.writes: list[tuple[bytes, int]] = []

        def write(self, value):
            payload = bytes(value)
            self.writes.append((payload, serialized))
            return len(payload)

        def flush(self):
            return None

    handler = object.__new__(stub_server._Handler)
    handler.server = SimpleNamespace(
        model_id="stub-writer", chunk_size=24, abort_after_bytes=None, stream_frames=True,
    )
    handler.wfile = Sink()
    handler.send_response = lambda *_args, **_kwargs: None
    handler.send_header = lambda *_args, **_kwargs: None
    handler.end_headers = lambda *_args, **_kwargs: None
    handler.close_connection = False

    handler._complete(text="灯塔的光每六秒扫过一次。" * 20)

    first_text = next((row for row in handler.wfile.writes if "灯塔".encode("utf-8") in row[0]), None)
    assert first_text is not None
    assert first_text[1] == 2, "role + first text should be serialized before later frames"
    assert serialized > 10
    assert len(handler.wfile.writes) > 10


def _run(coro):
    return asyncio.run(coro)


def _wired(tmp_path, base_url, *, api_key="sk-stub-test", timeout_seconds=5.0):
    store = StoryStateStore(tmp_path, project_id="alpha")
    root = tmp_path / "alpha"
    root.mkdir(parents=True, exist_ok=True)
    update_model_settings(
        store,
        provider="openai",
        base_url=base_url,
        model="stub-writer",
        api_key=api_key,
        timeout_seconds=timeout_seconds,
    )
    service = AgentService(lambda _pid: store, lambda _pid: root)
    documents = DocumentService(store=store, notes_root=root)
    return store, service, documents


def _one_failing_turn(service, *, request_id: str, content: str = "写一段"):
    """派一单、等同一个事件循环里的终态，连时间线一起交回。

    必须在同一个 loop 里提交并等完：`submit_message` 把 worker 挂在当前 loop 上，一次
    `asyncio.run` 结束就把它带走了，回合会永远停在 running。
    """

    async def exercise():
        session = service.create_session("alpha")
        await service.submit_message("alpha", session["id"], request_id=request_id, content=content)
        for _ in range(600):
            timeline = service.timeline("alpha", session["id"])
            turn = timeline["turns"][0]
            if turn["status"] in {"succeeded", "failed", "canceled", "outcome_unknown"}:
                return session["id"], turn, timeline
            await asyncio.sleep(0.01)
        raise AssertionError("回合没有在预期时间内进入终态")

    return _run(exercise())


def test_the_served_model_path_turns_a_streamed_answer_into_a_reviewable_artifact(tmp_path):
    with StubProvider(text=ANSWER_TEXT) as stub:
        store, service, documents = _wired(tmp_path, stub.base_url)
        written = documents.save_path(
            "第一章.md", CHAPTER_TEXT, expected_fingerprint=None, if_absent=True, operation_id="seed-canary"
        )
        start = CHAPTER_TEXT.index(PASSAGE)

        async def exercise():
            session = service.create_session("alpha")
            await service.submit_message(
                "alpha",
                session["id"],
                request_id="req-canary",
                content="把这一段改紧一点",
                context={
                    "selection": {
                        "document_id": written["document_id"],
                        "path": "第一章.md",
                        "fingerprint": written["content_fingerprint"],
                        "start": start,
                        "end": start + len(PASSAGE),
                        "text": PASSAGE,
                    }
                },
            )
            for _ in range(600):
                turn = service.timeline("alpha", session["id"])["turns"][0]
                if turn["status"] in {"succeeded", "failed", "canceled", "outcome_unknown"}:
                    return session["id"], turn
                await asyncio.sleep(0.01)
            raise AssertionError("回合没有在预期时间内进入终态")

        session_id, turn = _run(exercise())

    assert turn["status"] == "succeeded", turn
    assert turn["assistant_text"] == ANSWER_TEXT
    # The endpoint saw the author's own words: the request was built from this turn, not
    # replayed from a fixture.
    assert requests_seen(), "桩服务没有收到任何请求，说明回合根本没走生产模型路径"
    body = requests_seen()[0]["body"]
    assert "把这一段改紧一点" in str(body["messages"])
    assert body["model"] == "stub-writer"

    staged = service.list_artifacts("alpha", session_id)["artifacts"]
    assert [item["kind"] for item in staged] == ["assistant_answer"]
    artifact = staged[0]
    # The list is a summary by design (T15): the body only arrives with the detail read.
    assert "content" not in artifact
    assert artifact["content_ref"] == f"sha256:{artifact['content_sha256']}"
    assert artifact["applicable"] is True
    detail = service.get_artifact("alpha", session_id, artifact["artifact_id"])
    assert detail["content"] == ANSWER_TEXT

    applied = service.apply_artifact(
        "alpha",
        session_id,
        artifact["artifact_id"],
        artifact_version=artifact["artifact_version"],
        request_id="apply-canary",
    )
    assert applied["status"] == "applied", applied
    assert applied["placement"] == "splice", applied
    on_disk = (tmp_path / "alpha" / "第一章.md").read_text(encoding="utf-8")
    assert ANSWER_TEXT in on_disk
    assert PASSAGE not in on_disk


def test_an_incomplete_provider_configuration_is_refused_without_inventing_an_answer(tmp_path):
    with StubProvider(text=ANSWER_TEXT) as stub:
        _store, service, _documents = _wired(tmp_path, stub.base_url, api_key="")

        async def exercise():
            session = service.create_session("alpha")
            await service.submit_message("alpha", session["id"], request_id="req-nokey", content="写一段")
            for _ in range(300):
                turn = service.timeline("alpha", session["id"])["turns"][0]
                if turn["status"] in {"succeeded", "failed", "canceled", "outcome_unknown"}:
                    return turn
                await asyncio.sleep(0.01)
            raise AssertionError("回合没有在预期时间内进入终态")

        turn = _run(exercise())

    assert turn["status"] == "failed", turn
    assert turn["error_code"] == "provider_unavailable", turn
    assert not turn["assistant_text"], "配置不全却给出了正文，等于编造模型答复"
    assert requests_seen() == [], "配置不完整也先把请求发了出去：拒绝发生在网络之后"


def test_approving_a_card_after_a_configuration_change_never_dials_the_retired_one(tmp_path):
    """审批卡挂着的那段时间里作者换了配置，随后按下「批准」—— 这一跑不许用退休的那份发出去。

    为什么单独一条：§44 修的是「按下重试带哪份配置」，而 `approval_resume` 那一跑仍然带着
    卡住那一刻的快照（这是故意的：一个回合的半途不许偷偷换模型）。所以这里量的三件事都要
    落在明处：① 拒绝发生在网络之前（桩收到的请求数一根手指数得完）；② 状态是显式的
    `failed`，不是挂着不动；③ 作者点一次重试就能收回来，且**不再弹第二次卡、批准过的工具
    只执行一次** —— 后面这两条才是「作者审批 + 只落一次」在这一格不退化的内容。
    """
    plan = [[{"id": "call_cfg_mem", "function": {"name": "propose_agent_memory",
               "arguments": {"kind": "preference", "content": "作者喜欢短句"}}}]]
    with StubProvider(text="已经记下了。", tool_plan=plan) as stub:
        store, service, _documents = _wired(tmp_path, stub.base_url)

        async def exercise():
            session = service.create_session("alpha")
            await service.submit_message("alpha", session["id"], request_id="req-cfg-drift", content="记一下我的偏好")
            turn: dict = {}
            for _ in range(600):
                turn = service.timeline("alpha", session["id"])["turns"][0]
                if turn["status"] == "waiting_user":
                    break
                await asyncio.sleep(0.01)
            assert turn.get("status") == "waiting_user", f"没有弹出审批卡：{turn}"
            item = (turn["pending_interaction"]["items"] or [{}])[0]
            requests_with_card = len(requests_seen())

            # 卡挂着的这段时间里作者改了配置（URL 不动，只改超时 —— 漂移闸比的字段里有它）
            update_model_settings(store, timeout_seconds=42)
            await service.resolve_interaction(
                "alpha",
                session["id"],
                turn["id"],
                approved=True,
                interaction_id=item["interaction_id"],
                version=item["version"],
            )
            for _ in range(600):
                turn = service.timeline("alpha", session["id"])["turns"][0]
                if turn["status"] in {"failed", "succeeded", "canceled", "outcome_unknown", "waiting_user"}:
                    break
                await asyncio.sleep(0.01)
            refused_requests = len(requests_seen())

            await service.retry("alpha", session["id"], turn["id"])
            for _ in range(600):
                turn = service.timeline("alpha", session["id"])["turns"][0]
                if turn["status"] in {"failed", "succeeded", "canceled", "outcome_unknown"}:
                    break
                await asyncio.sleep(0.01)
            events = service.timeline("alpha", session["id"])["events"]
            return turn, requests_with_card, refused_requests, events

        turn, requests_with_card, refused_requests, events = _run(exercise())

    assert requests_with_card == 1, requests_with_card
    assert refused_requests == 1, "批准之后拿退休配置发了请求：拒绝没有发生在网络之前"
    assert turn["status"] == "succeeded", turn
    assert turn["assistant_text"] == "已经记下了。"
    kinds = [event["type"] for event in events]
    assert kinds.count("approval_required") == 1, "重试之后又要作者批一次：同一笔操作两张卡"
    assert kinds.count("tool_finished") == 1, "批准过的工具被执行了不止一次"


def test_the_core_engine_sends_the_resolved_credential(tmp_path):
    """凭据从不进 attempt config（故意的），所以引擎必须自己按 provider 解析再发出去。

    这条与上面那条是一对：一条钉「配置不全就不发请求」，一条钉「配置齐全时那把钥匙真的
    在头上」。只看「回合成功了」证明不了第二件事 —— 桩服务不校验 Authorization，
    把凭据丢掉照样 200，而真实 provider 会回 401。
    """
    with StubProvider(text=ANSWER_TEXT) as stub:
        _store, service, _documents = _wired(tmp_path, stub.base_url, api_key="sk-in-vault")

        async def exercise():
            session = service.create_session("alpha")
            await service.submit_message("alpha", session["id"], request_id="req-auth", content="写一段")
            for _ in range(300):
                turn = service.timeline("alpha", session["id"])["turns"][0]
                if turn["status"] in {"succeeded", "failed", "canceled", "outcome_unknown"}:
                    return turn
                await asyncio.sleep(0.01)
            raise AssertionError("回合没有在预期时间内进入终态")

        turn = _run(exercise())

    assert turn["status"] == "succeeded", turn
    seen = requests_seen()
    assert seen, "桩服务没收到请求"
    assert seen[0]["headers"].get("authorization") == "Bearer sk-in-vault", seen[0]["headers"]


@pytest.mark.parametrize("status", [500, 502, 503])
def test_an_http_provider_failure_reaches_the_author_as_a_code_and_a_chinese_sentence(
    tmp_path, status: int
):
    """上游回 5xx：作者读到的是一格代码 + 一句人话，不是一段散文。

    旧引擎那 70 行异常分类已经删了；P10 之后这一格代码由适配器给
    （`agent_runtime/provider.classify_http_failure` → `provider_failure` 那一格
    `代码: 人话（技术细节）`），宿主在 `runner._finish` 按第一个冒号取码。所以两半都要钉：

    * `error_code` 机器可读（界面据此给「稍后重试」那颗按钮）；
    * `error_message` 里有作者读得懂的那句中文，且带着**这一次**的状态码。

    断言全是子串而不是整句：整句钉死会把「改文案」变成「改契约」，那是没人愿意付的代价。
    """
    plan = {"kind": "status", "code": status, "body": {"error": {"message": "容量不足"}}}
    with WireFixture([plan]) as fixture:
        _store, service, _documents = _wired(tmp_path, fixture.base_url, api_key=SENTINEL_KEY)
        session_id, turn, timeline = _one_failing_turn(service, request_id=f"req-{status}")

        assert requests_of("chat/completions"), "端点没收到请求：这一跑根本没走到网络那一层"
        public = json.dumps([turn, timeline], ensure_ascii=False, default=str)

    assert turn["status"] == "failed", turn
    assert turn["error_code"] == "provider_failed", turn
    assert MACHINE_CODE.fullmatch(str(turn["error_code"])), (
        f"代码那一格必须机器可读，散文会让前端所有分支落到默认那一格：{turn['error_code']!r}"
    )
    message = str(turn["error_message"] or "")
    assert message and message != turn["error_code"], "只有代码没有正文：作者读不到可执行的解释"
    # 状态码必须出现在**作者读的那句中文**里，而不是只在技术细节尾巴里 —— 尾巴本来就带着
    # `provider returned HTTP 502`，整句去比会把「文案丢了状态码」读成通过。
    sentence = message.split("（provider", 1)[0]
    assert "模型服务返回错误" in sentence, sentence
    assert f"HTTP {status}" in sentence, f"作者看得见的那句话得带上真实状态码：{sentence}"
    # 回合行与终态事件说的是同一件事：两处各写一份代码，浏览器和时间线就会各讲一个故事。
    failed = [event for event in timeline["events"] if event["type"] == "run_failed"]
    assert failed and failed[-1]["payload"]["code"] == turn["error_code"], failed
    assert not turn["assistant_text"], "上游失败却留下正文，等于把没发生的回答记成答案"
    # 秘密哨兵：我们发出去的那把 Key 不许出现在作者可见的任何一格里。凭据只走请求头
    # （见上面那条凭据用例），失败尾巴回显的是 provider 的响应体，不含它。
    assert SENTINEL_KEY not in public, "错误信息会写进 timeline 给浏览器看"


def test_a_stream_that_ends_without_a_terminal_frame_fails_as_provider_failed(tmp_path):
    """HTTP 200、说了半句就掐线：那一格必须是「没拿到终态帧」，不是「模型说完了」。

    真 provider 掐线时就是这样：帧还在、`data: [DONE]` 没来。适配器走 `provider.py:587-593`
    那条 EOF 分支，交回 `stopReason=ERROR` + `provider_failed:` 前缀。静默结束会被读成
    「说完了」，作者看见的就是一条内容被截断的**成功**回合。
    """
    plan = stream_plan(delta(content="灯塔的光扫过来"), delta(finish_reason="stop"), close_without_done=True)
    with WireFixture([plan]) as fixture:
        _store, service, _documents = _wired(tmp_path, fixture.base_url, api_key=SENTINEL_KEY)
        session_id, turn, timeline = _one_failing_turn(service, request_id="req-eof")

    assert requests_of("chat/completions"), "端点没收到请求：这条测的是 EOF 那一格，不是配置守卫"
    assert turn["status"] == "failed", turn
    assert turn["error_code"] == "provider_failed", turn
    message = str(turn["error_message"] or "")
    assert "模型服务没说完就收线了" in message, message
    assert "terminal frame" in message, f"技术细节尾巴要看得出没收到终态帧：{message}"
    assert not turn["assistant_text"], "半截流不许落成一条完成回合的正文"
    summaries = service.list_artifacts("alpha", session_id)["artifacts"]
    assert len(summaries) == 1, "已显示的半截正文应作为独立恢复候选保留"
    assert summaries[0]["incomplete"] is True
    assert summaries[0]["attempt_id"] == service._store("alpha").list_attempts(turn["id"])[0]["id"]
    candidate = service.get_artifact("alpha", session_id, summaries[0]["artifact_id"])
    assert candidate is not None
    assert candidate["content"] == "灯塔的光扫过来"
    assert candidate["content_sha256"] == hashlib.sha256("灯塔的光扫过来".encode("utf-8")).hexdigest()
    assert candidate["applicable"] is False
    assert candidate["source_manifest"]["recovery"]["failure_code"] == "provider_failed"
    # 半截流是独立的只读候选，不代表可直接继续；作者仍可重新发起原请求。
    failed = [event for event in timeline["events"] if event["type"] == "run_failed"]
    assert failed[-1]["payload"]["degraded"] is False, failed[-1]["payload"]
    assert failed[-1]["payload"]["retryable"] is True, failed[-1]["payload"]


def test_a_provider_timeout_after_visible_text_stages_the_partial_candidate(tmp_path):
    plan = stream_plan(
        delta(content="海风把窗帘吹起来，"),
        {"sleep_before": 1.4},
        delta(content="这帧来得太晚。"),
        close_without_done=True,
    )
    with WireFixture([plan]) as fixture:
        _store, service, _documents = _wired(
            tmp_path, fixture.base_url, api_key=SENTINEL_KEY, timeout_seconds=1.0
        )
        session_id, turn, _timeline = _one_failing_turn(service, request_id="req-timeout-partial")

    assert turn["status"] == "failed"
    assert turn["error_code"] == "provider_timeout", turn
    assert not turn["assistant_text"]
    summaries = service.list_artifacts("alpha", session_id)["artifacts"]
    assert len(summaries) == 1
    candidate = service.get_artifact("alpha", session_id, summaries[0]["artifact_id"])
    assert candidate["content"] == "海风把窗帘吹起来，"
    assert candidate["incomplete"] is True
    assert candidate["source_manifest"]["recovery"]["failure_code"] == "provider_timeout"


def test_a_dead_stream_still_keeps_the_text_that_already_arrived():
    """截断不等于抹掉：适配器交回的终态消息必须留着已经读到的那半句。

    `provider._fail` 的 docstring 写的就是这一格（「终态失败：保留已经到达的部分内容」）。
    上一条用例同时钉住了另一半：宿主把已显示正文放进只读恢复候选，同时保持 `assistant_text` 空，
    所以日志与作者都能数得出 provider 到底说到哪儿，而失败回合仍不是一条完成答复。两个事实放在一起
    才说得清现状：把 `provider.py:407-413` 的
    `snapshot(terminal=True)` 换成空消息会在这里红，而不是等到有人指望那份残稿时才发现
    它从来没有过。
    """
    plan = stream_plan(delta(content="灯塔的光扫过来"), delta(finish_reason="stop"), close_without_done=True)
    with WireFixture([plan]) as fixture:
        stream_fn = OpenAICompatStreamFn(
            base_url=fixture.base_url, api_key=SENTINEL_KEY, provider="openai",
            model_name="stub-writer", timeout_seconds=5.0,
        )

        async def consume():
            stream = await stream_fn(Model(id="stub-writer"), AgentContext(messages=[UserMessage(content="问")]), {})
            kinds = []
            async for event in stream:
                kinds.append(event.get("type"))
                if event.get("type") in ("done", "error"):
                    break
            return kinds, await stream.result()

        kinds, final = _run(asyncio.wait_for(consume(), timeout=30))

    assert kinds[-1] == "error" and final.stop_reason is StopReason.ERROR
    assert str(final.error_message or "").split(":", 1)[0].strip() == "provider_failed", final.error_message
    assert "".join(block.text for block in final.content if isinstance(block, TextContent)) == "灯塔的光扫过来"


# 状态码 → 代码这一格是 0.4.0 定下的公开面，换引擎时一个字都没改。第四列是「那句中文里
# 带不带状态码」：额度与限流那两格不带（作者要做的动作与状态码无关），其余都带。
_WIRE_FAILURES = [
    (429, {"error": {"message": "slow down"}}, "provider_rate_limited", False),
    (401, {"error": {"message": "bad key"}}, "provider_auth_failed", True),
    (403, {"error": {"message": "forbidden"}}, "provider_auth_failed", True),
    (404, {"error": {"message": "no such model"}}, "provider_model_or_endpoint_not_found", True),
    (400, {"error": {"message": "bad request"}}, "provider_bad_request", True),
    (402, {"error": {"message": "Insufficient balance"}}, "provider_credits_exhausted", False),
    # 很多 relay 用 429 报欠费：先看正文里的额度信号，再看状态码 —— 最后这一行的全部意义。
    (429, {"error": {"message": "CreditsError: too many requests"}}, "provider_credits_exhausted", False),
]
_WIRE_FAILURE_PARAMS = [
    pytest.param(status, body, code, carries_status, id=f"{status}-{code}")
    for status, body, code, carries_status in _WIRE_FAILURES
]


@pytest.mark.parametrize(("status", "body", "expected_code", "carries_status"), _WIRE_FAILURE_PARAMS)
def test_classify_http_failure_gives_each_wire_failure_its_own_published_code(
    status: int, body: dict, expected_code: str, carries_status: bool
) -> None:
    """五条线各自的代码 + 一句中文解释，且代码必须是**已登记**的那几格。

    界面按代码决定给哪句话、哪颗按钮（稍后重试 / 换 Key / 补额度）。全部落到
    `provider_failed` 等于把所有失败说成同一种，而这是**不会变红**的退化：端到端那条用例
    读的是 5xx 那一格，所以这里在分类器本身把其余几条钉住。
    """
    code, message = classify_http_failure(status, json.dumps(body, ensure_ascii=False))

    assert code == expected_code, (status, body, code)
    assert code in PROVIDER_FAILURE_CODES, f"未登记的代码不该出现在公开面上：{code}"
    assert MACHINE_CODE.fullmatch(code), code
    assert message and message == message.strip(), (code, message)
    assert HAN.search(message), f"作者读的那句必须是人话，不是又一个代码：{message}"
    assert code not in message, f"代码与文案混写，两处会各自漂移：{message}"
    if carries_status:
        assert f"HTTP {status}" in message, f"{code} 那句话没带上状态码，作者无从下手：{message}"


def test_each_published_provider_failure_code_has_its_own_chinese_sentence() -> None:
    """不同的失败不许共用同一句话：那等于把「换 Key」和「补额度」说成一件事。"""
    by_code: dict[str, set[str]] = {}
    for status, body, expected_code, _carries_status in _WIRE_FAILURES:
        code, message = classify_http_failure(status, json.dumps(body, ensure_ascii=False))
        assert code == expected_code, (status, code)
        by_code.setdefault(code, set()).add(message)

    assert len(by_code) == 5, sorted(by_code)
    codes = sorted(by_code)
    for index, left in enumerate(codes):
        for right in codes[index + 1:]:
            assert by_code[left].isdisjoint(by_code[right]), (left, right, by_code[left], by_code[right])


def test_the_generic_provider_failure_sentence_carries_the_real_status_code() -> None:
    """500/502/503 都落到 `provider_failed`，但那句话必须带上**这一次**的状态码。

    写死 `（HTTP 500）` 是一处没人会读的错误：作者按那句话去查 500，实际是 503。
    """
    sentences: dict[int, str] = {}
    for status in (500, 502, 503):
        code, message = classify_http_failure(status, "")
        assert code == "provider_failed", status
        assert code in PROVIDER_FAILURE_CODES
        assert "模型服务返回错误" in message, message
        assert f"HTTP {status}" in message, f"状态码没带出去：{message}"
        sentences[status] = message

    assert len(set(sentences.values())) == len(sentences), sentences


def test_the_classifier_only_ever_emits_registered_codes() -> None:
    """公开面闭合：分类器能吐出的代码必须是已登记的那几格。

    两侧不对齐时最坏的情况是安静的 —— 界面按代码分支，读到一个没登记的代码就落回默认文案。
    """
    emitted: set[str] = set()
    for status in range(400, 600):
        emitted.add(classify_http_failure(status, "")[0])
        emitted.add(classify_http_failure(status, '{"error": {"message": "insufficient credits"}}')[0])

    assert emitted <= set(PROVIDER_FAILURE_CODES), f"吐出了未登记的代码：{emitted - set(PROVIDER_FAILURE_CODES)}"
    # 额度那一格从来不是从状态码读出来的，只认正文里的信号，所以它得由 body 那一侧进来
    assert classify_http_failure(402, "insufficient credits")[0] == "provider_credits_exhausted"
    assert {"provider_timeout", "provider_unavailable"} <= set(PROVIDER_FAILURE_CODES), (
        "读流那两条（超时/连接断）与 HTTP 状态无关，但同样是作者界面认得的格子"
    )


def test_the_stub_cli_can_be_told_to_answer_with_a_tool_call(tmp_path) -> None:
    """CLI 那一层也得能发工具调用，否则「屏幕上的审批卡」在浏览器门里根本没有可测的形状。

    `StubProvider`（in-process）一直有 `tool_plan` 这个旋钮，可 `main()` 把计划写死成空列表，
    而 `startStubProvider`（Playwright 侧）走的正是 CLI —— 所以审批那一面在浏览器里此前测不了。
    """
    import socket
    import time
    import urllib.request

    plan = [[{"id": "call_mem_1",
              "function": {"name": "propose_agent_memory",
                           "arguments": {"kind": "preference", "content": "作者喜欢短句"}}}]]
    plan_file = tmp_path / "plan.json"
    plan_file.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]

    proc = popen_python_child(
        [str(ROOT / "tests" / "stub_openai_server.py"),
         "--port", str(port), "--text", "好的，记下了。", "--tool-plan-file", str(plan_file)],
    )

    def ask() -> str:
        body = json.dumps({"model": "stub-writer",
                           "messages": [{"role": "user", "content": "记一条记忆"}],
                           "stream": True}).encode("utf-8")
        request = urllib.request.Request(f"http://127.0.0.1:{port}/v1/chat/completions", data=body,
                                        headers={"content-type": "application/json"})
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.read().decode("utf-8", "replace")

    try:
        started = False
        deadline = time.time() + 20
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/models", timeout=2) as ok:
                    started = ok.status == 200
                    break
            except Exception:
                if proc.poll() is not None:
                    break
                time.sleep(0.2)
        assert started, (
            "桩 CLI 不认 --tool-plan-file（或起不来），退出码 "
            f"{proc.returncode}：{(proc.stdout.read() if proc.stdout else '')[-400:]}"
        )
        first = ask()
        assert '"tool_calls"' in first, f"第一笔回答里没有工具调用帧：{first[:400]}"
        assert "call_mem_1" in first and "propose_agent_memory" in first, first[:400]
        # 计划按笔索引：用完之后必须回到正文，否则续跑那一轮会永远等在工具帧上。
        second = ask()
        assert "记下了" in second, f"计划用完之后该回正文，实际是：{second[:400]}"
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_a_pov_tool_result_reaches_the_provider_without_naming_withheld_records(tmp_path):
    """DEC-003 后半句端到端版：走完「网关 → 消息 → 历史 → 下一轮请求」，请求体里不许有被挡记录的身份。

    单元那条判据（`tests/test_agent_tool_scope.py#test_the_model_face_of_a_tool_result_does_not_name_withheld_records`）
    只到网关出口，而裁决写的是"**不能回流模型**" —— 那是这条链的性质，不是其中某一层自述的性质。
    桩服务把每一笔请求体原样留下（`tests/stub_openai_server.py#requests_seen`），所以这里读的是
    模型真正收到的那一串字节，而不是中间某一层的返回值。
    """

    plan = [[{"id": "call-search-1", "function": {"name": "search_story", "arguments": {"query": "钥匙"}}}]]
    with StubProvider(text="这一段先不写。", tool_plan=plan) as stub:
        store, service, documents = _wired(tmp_path, stub.base_url)
        shen = store.create_entity(kind="character", name="示例人物")["id"]
        ahe = store.create_entity(kind="character", name="示例人物乙")["id"]
        body = "# 第1章\n\n灯座夹层里那把钥匙，是示例人物乙藏进去的。\n"
        documents.save_path(
            "章节/0001.md", body, expected_fingerprint=None, if_absent=True, operation_id="seed-pov"
        )
        chapter = store.create_chapter(
            note_path="章节/0001.md", title="第1章 灯灭之夜", status="drafting", pov_entity_id=shen
        )
        secret = store.create_fact(
            subject_entity_id=ahe, predicate="hid", object_value="灯座夹层里那把钥匙", status="active"
        )
        store.record_cognition(ahe, record_type="fact", record_id=secret["id"], stance="knows", content="在夹层")

        async def exercise():
            session = service.create_session("alpha")
            await service.submit_message(
                "alpha",
                session["id"],
                request_id="req-pov-withheld",
                content="示例人物此刻知道什么？",
                context={"chapter_id": chapter["id"], "scope": "pov"},
            )
            for _ in range(900):
                turn = service.timeline("alpha", session["id"])["turns"][0]
                if turn["status"] in {"succeeded", "failed", "canceled", "outcome_unknown"}:
                    return turn
                await asyncio.sleep(0.01)
            raise AssertionError("回合没有在预期时间内进入终态")

        turn = _run(exercise())
        seen = requests_seen()

    assert turn["status"] == "succeeded", turn
    assert len(seen) >= 2, f"没有第二笔请求 ⇒ 工具结果根本没回到模型，这一条量了空：{len(seen)} 笔"
    tool_messages = [
        message
        for request in seen
        for message in request["body"]["messages"]
        if str(message.get("role")) == "tool"
    ]
    assert tool_messages, "请求里没有 tool 消息：这一跑没走到工具那一圈"
    # tool 消息的 content 自己就是一段 JSON 文本（模型读到的就是这一串字节），
    # 所以按整包字符串去比会连转义一起比进来 —— 先照模型那样把它解开再判。
    contents = [str(message.get("content") or "") for message in tool_messages]
    sent = json.dumps(contents, ensure_ascii=False)
    assert secret["id"] not in sent, f"被挡那条事实的 id 原样送进了模型：{sent[:600]}"
    assert "灯座夹层里那把钥匙" not in sent, f"正文跟着 id 一起回去了：{sent[:600]}"

    # 摘掉身份不等于把"被挡过"这件事一起摘掉：模型那一侧仍要读得到聚合（§4.3）。
    # 〔改判据的理由：DEV-20260927-046 / DEC-011〕原来这一格钉的是 `count == 1`，读的是**桩服务收到的真实请求体**；
    # DEC-004 澄清之后，"随隐藏材料增减的精确条数"不许留在模型面（原始计数只留作者审计），
    # 于是"有东西被挡"这句改由 `scope_limited` 承载 —— 这一格仍然量的是真实请求体，只是换了它该问的性质。
    aggregates = [
        row["withheld"]
        for row in (json.loads(text or "{}") for text in contents)
        if isinstance(row.get("withheld"), dict)
    ]
    assert aggregates, "请求体里一个 withheld 聚合都没有 ⇒ 空结果会被模型读成「书里没有这一条」"
    assert all(item.get("scope_limited") is True for item in aggregates), aggregates
    assert not any("count" in item or any("count" in kind for kind in item["kinds"]) for item in aggregates), (
        f"精确隐藏条数又回到模型面了：{aggregates}"
    )
    assert aggregates[0]["kinds"][0]["record_type"] == "fact", aggregates
    assert aggregates[0]["kinds"][0]["reason"], aggregates
