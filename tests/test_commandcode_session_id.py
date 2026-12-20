"""Command Code Provider API requires one conversation-scoped session header.

The brand-specific header belongs on provider inference requests
(chat-completions / responses / messages).  It must not turn into a generic
cross-provider header, nor should a retry or a second planner round start a
new conversation.
"""

from __future__ import annotations

import json

from backend.ai import (
    ModelRequest,
    ModelResult,
    ProviderUnavailable,
    provider_for,
    update_model_settings,
)
from backend.context_builder import build_context
from backend.story_narrative import NarrativeStore
from backend.story_rag import retrieve_story_context, update_agentic_rag_settings
from backend.story_state import StoryStateStore


class _Response:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return json.dumps(self.payload).encode("utf-8")


def test_command_code_single_shot_generation_sends_its_header_on_all_three_protocols(tmp_path, monkeypatch):
    from backend.ai import OpenAICompatibleProvider, _command_code_headers
    from backend.provider_protocols import (
        ANTHROPIC_MESSAGES,
        OPENAI_CHAT_COMPLETIONS,
        OPENAI_RESPONSES,
    )

    store = StoryStateStore(tmp_path, project_id="alpha")
    sent = []

    def reply_for(request):
        if request.full_url.endswith("/responses"):
            return {"output_text": "完成", "usage": {"input_tokens": 2, "output_tokens": 1}}
        if request.full_url.endswith("/messages"):
            return {"content": [{"type": "text", "text": "完成"}]}
        return {"choices": [{"message": {"content": "完成"}}], "usage": {"total_tokens": 3}}

    from urllib import request as urllib_request

    def fake_urlopen(request, timeout=None):
        del timeout
        sent.append(request)
        return _Response(reply_for(request))

    monkeypatch.setattr(urllib_request, "urlopen", fake_urlopen)
    cases = (
        ("deepseek/deepseek-v4-flash", "cc-chat-conversation", OPENAI_CHAT_COMPLETIONS),
        ("openai/gpt-5.5", "cc-responses-conversation", OPENAI_RESPONSES),
        ("claude-sonnet-5", "cc-messages-conversation", ANTHROPIC_MESSAGES),
    )
    for model, session, protocol in cases:
        request = ModelRequest(
            task="direction",
            prompt="写一个开头",
            project_id="alpha",
            output_mode="text",
            metadata={"provider_session_id": session},
        )
        if protocol == OPENAI_CHAT_COMPLETIONS:
            update_model_settings(
                store, provider="command-code", model=model, api_key="command-code-secret"
            )
            # The app's configured provider path chooses chat for this model
            # without any cached catalog route, and carries the same builder.
            result = provider_for(store).generate(request)
        else:
            adapter = OpenAICompatibleProvider(
                base_url="https://api.commandcode.ai/provider/v1",
                model=model,
                api_key="command-code-secret",
                provider_name="command-code",
                endpoint_kind=protocol,
                header_builder=_command_code_headers,
            )
            result = adapter.generate(request)
        assert result.status == "succeeded", result

    assert [item.full_url.rsplit("/provider/v1/", 1)[-1] for item in sent] == [
        "chat/completions", "responses", "messages",
    ]
    for request, (_model, session, _protocol) in zip(sent, cases, strict=True):
        headers = {key.lower(): value for key, value in request.header_items()}
        assert headers["commandcode-session-id"] == session
        assert "x-opencode-session" not in headers


def test_command_code_single_shot_session_is_stable_without_explicit_metadata(tmp_path, monkeypatch):
    store = StoryStateStore(tmp_path, project_id="alpha")
    update_model_settings(store, provider="command-code", api_key="command-code-secret")
    sent = []
    from urllib import request as urllib_request

    def fake_urlopen(request, timeout=None):
        del timeout
        sent.append(request)
        return _Response({"choices": [{"message": {"content": "好"}}]} )

    monkeypatch.setattr(urllib_request, "urlopen", fake_urlopen)
    for metadata in ({}, {"provider_session_id": "bad\nheader-value"}):
        provider_for(store).generate(
            ModelRequest(
                task="direction",
                prompt="写一句",
                project_id="alpha",
                output_mode="text",
                metadata=metadata,
            )
        )
        provider_for(store).generate(
            ModelRequest(
                task="direction",
                prompt="继续写",
                project_id="alpha",
                output_mode="text",
                metadata=metadata,
            )
        )
    headers = [
        {key.lower(): value for key, value in request.header_items()}
        for request in sent
    ]
    for first, second in zip(headers[0:4:2], headers[1:4:2], strict=True):
        session = first["commandcode-session-id"]
        assert 1 <= len(session) <= 256
        assert all(0x20 <= ord(char) <= 0x7E for char in session)
        assert second["commandcode-session-id"] == session
    provider_for(store).generate(
        ModelRequest(
            task="direction",
            prompt="另一个显式会话",
            project_id="alpha",
            output_mode="text",
            metadata={"provider_session_id": "cc-explicit-session-1"},
        )
    )
    explicit = {key.lower(): value for key, value in sent[-1].header_items()}
    assert explicit["commandcode-session-id"] == "cc-explicit-session-1"


def test_command_code_model_catalog_does_not_claim_a_conversation_session(tmp_path, monkeypatch):
    store = StoryStateStore(tmp_path, project_id="alpha")
    update_model_settings(store, provider="command-code", api_key="command-code-secret")
    sent = []
    from urllib import request as urllib_request

    def fake_urlopen(request, timeout=None):
        del timeout
        sent.append(request)
        return _Response({"data": [{"id": "deepseek/deepseek-v4-flash", "supported_endpoints": ["/provider/v1/chat/completions"]}]})

    monkeypatch.setattr(urllib_request, "urlopen", fake_urlopen)
    details = provider_for(store).list_model_details(project_id="alpha")
    assert details
    headers = {key.lower(): value for key, value in sent[0].header_items()}
    assert sent[0].get_method() == "GET"
    assert "commandcode-session-id" not in headers


def test_agentic_rag_reuses_one_command_code_session_for_every_planner_round(tmp_path, monkeypatch):
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "世界.md").write_text("灯塔规则：潮汐改变时必须熄灭灯火。", encoding="utf-8")
    (notes / "潮汐.md").write_text("潮汐规则：月圆时潮水倒流。", encoding="utf-8")
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    update_agentic_rag_settings(
        store,
        enabled=True,
        provider="commandcode",
        api_key="command-code-rag-secret",
    )
    calls = {}
    all_requests = []

    class StubProvider:
        name = "command-code"

        def __init__(self, **kwargs):
            calls["init"] = kwargs
            calls["requests"] = []

        def generate(self, request):
            calls["requests"].append(request)
            all_requests.append(request)
            queries = ["潮汐规则"] if len(all_requests) % 2 == 1 else []
            return ModelResult(
                status="succeeded",
                text=json.dumps({"queries": queries}, ensure_ascii=False),
                output={"queries": queries},
                provider="command-code",
                model=request.model or "deepseek/deepseek-v4-flash",
                project_id=request.project_id,
                input_fingerprint=request.input_fingerprint,
            )

    monkeypatch.setattr("backend.ai.OpenAICompatibleProvider", StubProvider)
    result = retrieve_story_context(notes, store, "灯塔", limit=20)
    trace = result["trace"]["agentic_rag"]
    assert trace["status"] == "succeeded", trace
    assert trace["rounds"] == 2
    assert trace["queries"] == ["潮汐规则"]
    requests = calls["requests"]
    assert len(requests) == 2
    builder = calls["init"]["header_builder"]
    headers = [builder(request) for request in requests]
    first_id = headers[0]["CommandCode-Session-Id"]
    assert first_id and headers[1]["CommandCode-Session-Id"] == first_id
    assert requests[0].metadata["provider_session_id"] == first_id
    assert requests[1].metadata["provider_session_id"] == first_id

    second = retrieve_story_context(notes, store, "灯塔", limit=20)
    assert second["trace"]["agentic_rag"]["rounds"] == 2
    later = all_requests[2:]
    assert len(later) == 2
    later_headers = [builder(request) for request in later]
    later_id = later_headers[0]["CommandCode-Session-Id"]
    assert later_id != first_id
    assert later_headers[1]["CommandCode-Session-Id"] == later_id


def _narrative_env(tmp_path):
    from backend.story_documents import ChapterDocumentAdapter

    store = StoryStateStore(tmp_path, project_id="alpha")
    adapter = ChapterDocumentAdapter(tmp_path, store)
    chapter = adapter.create(
        note_path="第一章.md", title="第一章", content="雾从河面升起。", status="drafting"
    )
    context = build_context(
        tmp_path,
        store,
        scene="chapter_generation",
        chapter_id=chapter["id"],
        scope="author",
        max_chars=8_000,
    )
    return store, NarrativeStore(store, notes_root=tmp_path), chapter, context


def test_each_new_narrative_run_gets_a_new_session_id(tmp_path):
    store, narrative, chapter, context = _narrative_env(tmp_path)
    first = narrative.create_run(
        chapter_id=chapter["id"], kind="draft", context_manifest=context, idempotency_key="cc-run-1"
    )
    second = narrative.create_run(
        chapter_id=chapter["id"], kind="draft", context_manifest=context, idempotency_key="cc-run-2"
    )
    first_id = first["job"]["input"]["metadata"]["provider_session_id"]
    second_id = second["job"]["input"]["metadata"]["provider_session_id"]
    assert first_id and second_id
    assert first_id != second_id
    assert first_id == first["id"]
    assert second_id == second["id"]


def test_narrative_retry_keeps_the_original_command_code_session_on_the_wire(tmp_path, monkeypatch):
    from backend import story_job_worker
    from backend.story_job_worker import StoryJobWorker
    from backend.story_jobs import DurableJobService
    from stub_openai_server import StubProvider, requests_seen

    store, narrative, chapter, context = _narrative_env(tmp_path)
    jobs = DurableJobService(store)
    with StubProvider(text="雾散开，灯塔露出轮廓。", model_id="deepseek/deepseek-v4-flash") as stub:
        update_model_settings(
            store,
            provider="command-code",
            base_url=stub.base_url,
            model="deepseek/deepseek-v4-flash",
            api_key="command-code-narrative-secret",
        )
        # Capture the run's snapshot from this configured provider, not the
        # offline defaults that existed before the local fixture was wired.
        run = narrative.create_run(chapter_id=chapter["id"], kind="draft", context_manifest=context)
        real_provider_for = story_job_worker.provider_for
        state = {"fail_once": True}
        attempted = []

        class FlakyProvider:
            def __init__(self, inner):
                self.inner = inner

            def generate(self, request):
                attempted.append(request)
                if state["fail_once"]:
                    state["fail_once"] = False
                    raise ProviderUnavailable("simulated first-attempt disconnect")
                return self.inner.generate(request)

        monkeypatch.setattr(
            story_job_worker,
            "provider_for",
            lambda store_arg, **kwargs: FlakyProvider(real_provider_for(store_arg, **kwargs)),
        )
        worker = StoryJobWorker(store, worker_id="commandcode-worker", notes_root=tmp_path)
        failed = worker.run_once(run["job_id"])
        assert failed["status"] == "failed"
        original = jobs.get(run["job_id"])
        session_id = original["input"]["metadata"]["provider_session_id"]
        assert session_id == run["id"]

        retried_run = narrative.retry_run(run["id"], idempotency_key="commandcode-retry-1")
        retried_id = retried_run["job"]["id"]
        retried = jobs.get(retried_id)
        assert retried["input"]["metadata"]["provider_session_id"] == session_id
        succeeded = worker.run_once(retried_id)
        assert succeeded["status"] == "succeeded", succeeded
        seen = requests_seen()
        assert len(seen) == 1
        assert seen[0]["headers"]["commandcode-session-id"] == session_id
        assert "x-opencode-session" not in seen[0]["headers"]
    assert len(attempted) == 2
    assert all(request.metadata["provider_session_id"] == session_id for request in attempted)


def test_served_agent_requests_reuse_the_conversation_session_header_end_to_end(tmp_path):
    import asyncio

    from backend.agent_service import AgentService
    from stub_openai_server import StubProvider, requests_seen

    store = StoryStateStore(tmp_path, project_id="alpha")
    root = tmp_path / "alpha"
    root.mkdir()
    with StubProvider(text="收到。", model_id="deepseek/deepseek-v4-flash") as stub:
        update_model_settings(
            store,
            provider="command-code",
            base_url=stub.base_url,
            model="deepseek/deepseek-v4-flash",
            api_key="command-code-agent-secret",
            timeout_seconds=5.0,
        )
        service = AgentService(lambda _project_id: store, lambda _project_id: root)

        async def exercise():
            first = service.create_session("alpha")
            second = service.create_session("alpha")
            for session_id, request_id in (
                (first["id"], "cc-agent-turn-1"),
                (first["id"], "cc-agent-turn-2"),
                (second["id"], "cc-agent-turn-3"),
            ):
                await service.submit_message(
                    "alpha", session_id, request_id=request_id, content=f"写一句：{request_id}"
                )
                for _ in range(600):
                    turns = service.timeline("alpha", session_id)["turns"]
                    if turns and all(
                        turn["status"] in {"succeeded", "failed", "canceled", "outcome_unknown"}
                        for turn in turns
                    ):
                        break
                    await asyncio.sleep(0.01)
                else:
                    raise AssertionError("Agent turn did not reach a terminal state")
            return first["id"], second["id"]

        first_id, second_id = asyncio.run(exercise())
        requests = requests_seen()
        assert len(requests) == 3, requests
        headers = [request["headers"] for request in requests]
        assert [row["commandcode-session-id"] for row in headers] == [
            first_id, first_id, second_id,
        ]
        assert all("x-opencode-session" not in row for row in headers)


def test_direct_command_code_adapters_cover_all_inference_routes_without_a_configured_builder(
    tmp_path, monkeypatch
):
    from urllib import request as urllib_request
    from backend.ai import OpenAICompatibleProvider

    sent = []

    def fake_urlopen(request, timeout=None):
        del timeout
        sent.append(request)
        if request.full_url.endswith("/responses"):
            return _Response({"output_text": "完成"})
        if request.full_url.endswith("/messages"):
            return _Response({"content": [{"type": "text", "text": "完成"}]})
        return _Response({"choices": [{"message": {"content": "完成"}}]})

    monkeypatch.setattr(urllib_request, "urlopen", fake_urlopen)
    adapter_common = dict(
        base_url="https://api.commandcode.ai/provider/v1",
        api_key="command-code-secret",
        provider_name="command-code",
    )
    chat = OpenAICompatibleProvider(model="deepseek/deepseek-v4-flash", **adapter_common)
    chat.generate(
        ModelRequest(
            task="direction", prompt="你好", project_id="alpha", output_mode="text",
            metadata={"session_id": "direct-chat-1"},
        )
    )
    chat.generate(
        ModelRequest(
            task="direction", prompt="继续", project_id="alpha", output_mode="text",
            metadata={"session_id": "direct-chat-1"},
        )
    )
    for protocol, model in (
        ("openai-responses", "openai/gpt-5.5"),
        ("anthropic-messages", "claude-sonnet-5"),
    ):
        adapter = OpenAICompatibleProvider(
            model=model, endpoint_kind=protocol, **adapter_common
        )
        adapter.generate(ModelRequest(task="direction", prompt="你好", project_id="alpha", output_mode="text"))
    assert [request.full_url.rsplit("/", 1)[-1] for request in sent] == [
        "completions", "completions", "responses", "messages",
    ]
    headers = [
        {key.lower(): value for key, value in request.header_items()} for request in sent
    ]
    assert [row["commandcode-session-id"] for row in headers[:2]] == ["direct-chat-1", "direct-chat-1"]
    for row in headers[2:]:
        session = row["commandcode-session-id"]
        assert 1 <= len(session) <= 256
        assert all(0x20 <= ord(character) <= 0x7E for character in session)
    assert all("x-opencode-session" not in row for row in headers)

    catalog = OpenAICompatibleProvider(model="deepseek/deepseek-v4-flash", **adapter_common)
    assert catalog.endpoint_kind == "openai-chat-completions"
