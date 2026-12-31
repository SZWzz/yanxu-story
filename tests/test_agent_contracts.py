"""Reviewed Agent v2 contracts captured before the remediation changes."""

from __future__ import annotations

import asyncio
import json
import re
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))

from conftest import submitted_turn, wait_for_submission, wait_for_submitted_turn
from backend import ai as ai_module
from backend import model_settings as model_settings_module  # patch the owner, not the facade
from backend import main  # noqa: E402
from backend.http.routers import agent as agent_routes  # noqa: E402
from backend.agent_harness import _public_value  # noqa: E402
from backend.agent_contracts import (  # noqa: E402
    AgentContextCompressionCancelRequest,
    AgentContextCompressionConfirmRequest,
    AgentContextCompressionCreateRequest,
    AgentMessageRequest,
    public_attempt,
)
from backend.agent_service import AgentService  # noqa: E402
from backend.agent_store import AgentConflict, AgentStore  # noqa: E402
from backend.agent_tools import ReadFileArgs, StageStoryChangeArgs, _bounded  # noqa: E402
from backend.ai import update_model_settings  # noqa: E402
from backend.story_state import StoryStateStore  # noqa: E402
from core_script import core_script  # noqa: E402


def _run(coro):
    return asyncio.run(coro)


def test_public_attempt_keeps_cache_read_tokens_for_the_composer_metrics():
    projected = public_attempt({
        "id": "attempt-1",
        "usage": {
            "requests": 1,
            "input_tokens": 1000,
            "cache_read_tokens": 960,
            "output_tokens": 20,
            "total_tokens": 1020,
            "duration_ms": 500,
        },
    })

    assert projected is not None
    assert projected["usage"]["cache_read_tokens"] == 960


def test_agent_http_rejects_provider_model_and_reasoning_authority_fields(monkeypatch, tmp_path):
    stores = {"alpha": StoryStateStore(tmp_path, project_id="alpha")}
    service = AgentService(
        lambda project_id: stores[project_id],
        lambda _project_id: tmp_path,
        stream_fn_factory=lambda **_kw: core_script(output_text="ok"),
    )
    monkeypatch.setattr(agent_routes, "get_story_agent_service", lambda: service)
    # `with TestClient(...)` runs the app lifespan, and the lifespan resolves the
    # vault from `main.config`. Without these two lines the real `data/` vault is
    # opened (and `ensure_directories` pointed at it) by an ordinary test run.
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    monkeypatch.setattr(main, "_project_contexts", {})

    with TestClient(main.app) as client:
        created = client.post(
            "/api/agent/sessions?project_id=alpha",
            json={"title": "测试"},
        )
        assert created.status_code == 200
        session_id = created.json()["id"]
        for field in ("provider", "model", "base_url"):
            response = client.post(
                f"/api/agent/sessions/{session_id}/messages?project_id=alpha",
                json={"request_id": field, "content": "你好", field: "fake"},
            )
            assert response.status_code == 400, (field, response.text)


def test_agent_message_contract_accepts_bounded_per_request_effort_and_skill_refs():
    request = AgentMessageRequest.model_validate({
        "request_id": "req-options",
        "content": "检查这段文字",
        "reasoning_effort": "high",
        "skills": [{"name": "story-review", "fingerprint": "a" * 64}],
    })

    assert request.reasoning_effort == "high"
    assert [(skill.name, skill.fingerprint) for skill in request.skills] == [
        ("story-review", "a" * 64),
    ]
    target_request = AgentMessageRequest.model_validate({
        "request_id": "req-target",
        "content": "继续写",
        "target_selection": {"kind": "chapter", "id": "ch_1"},
    })
    assert target_request.target_selection.model_dump() == {"kind": "chapter", "id": "ch_1"}
    with pytest.raises(ValidationError):
        AgentMessageRequest.model_validate({
            "request_id": "req-invalid-target",
            "content": "继续写",
            "target_selection": {"kind": "document", "id": "doc_1", "path": "../../outside.md"},
        })
    with pytest.raises(ValidationError):
        AgentMessageRequest.model_validate({
            "request_id": "req-path",
            "content": "检查",
            "skills": [{"name": "story-review", "fingerprint": "a" * 64, "path": "C:/secret/SKILL.md"}],
        })
    with pytest.raises(ValidationError):
        AgentMessageRequest.model_validate({
            "request_id": "req-too-many-skills",
            "content": "检查",
            "skills": [
                {"name": f"story-review-{index}", "fingerprint": "a" * 64}
                for index in range(9)
            ],
        })


def test_context_compression_contracts_bound_ids_versions_and_context():
    create = AgentContextCompressionCreateRequest.model_validate({
        "operation_id": "compress-1", "context": {"scope": "author"},
    })
    confirm = AgentContextCompressionConfirmRequest.model_validate({
        "expected_checkpoint_version": 2, "context": {"scope": "author"},
    })
    cancel = AgentContextCompressionCancelRequest.model_validate({})

    assert create.operation_id == "compress-1"
    assert confirm.expected_checkpoint_version == 2
    assert cancel is not None
    with pytest.raises(ValidationError):
        AgentContextCompressionCreateRequest.model_validate({
            "operation_id": "x" * 161,
        })
    with pytest.raises(ValidationError):
        AgentContextCompressionConfirmRequest.model_validate({
            "expected_checkpoint_version": -1,
        })
    with pytest.raises(ValidationError):
        AgentContextCompressionCancelRequest.model_validate({"context": {"provider": "openai"}})


def test_agent_submit_carries_one_shot_reasoning_to_provider_and_idempotency(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    update_model_settings(
        store,
        provider="openai",
        base_url="https://api.openai.com/v1",
        model="gpt-5-mini",
        api_key="contract-test-secret",
    )
    service = AgentService(lambda _project_id: store, lambda _project_id: tmp_path)
    service._schedule_turn = lambda *_args, **_kwargs: None
    session = service.create_session("alpha")

    submission = _run(service.submit_message(
        "alpha", session["id"], request_id="effort-high", content="检查文字",
        reasoning_effort="high",
    ))
    store_agent = service._store("alpha")
    turn = store_agent.get_turn(submission.turn["id"])
    attempt = store_agent.get_attempt(turn["current_attempt_id"])
    config = attempt["config"]
    assert config["requested_reasoning_effort"] == "high"
    assert config["reasoning_effort"] == "high"

    from backend.agent_core.messages import create_initial_system_message
    from backend.agent_core.types import Model, UserMessage

    stream_fn = service._core_stream_fn(
        store, config, provider="openai", model="gpt-5-mini"
    )
    payload = stream_fn.build_payload(
        Model(id="gpt-5-mini", provider="openai"),
        [create_initial_system_message("x", []), UserMessage(content="检查文字")],
        {"reasoning": attempt["config"]["reasoning_effort"]},
    )
    assert payload["reasoning_effort"] == "high"

    with pytest.raises(AgentConflict, match="different payload"):
        _run(service.submit_message(
            "alpha", session["id"], request_id="effort-high", content="检查文字",
            reasoning_effort="low",
        ))


def test_agent_http_forwards_one_shot_reasoning_effort(monkeypatch, tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    update_model_settings(
        store,
        provider="openai",
        base_url="https://api.openai.com/v1",
        model="gpt-5-mini",
        api_key="contract-test-secret",
    )
    # 2026-12-02：以前这里把 `_schedule_turn` 换成空函数，等于连回合都不建 ——
    # 异步准备之后 `turn` 永远是 null，测的就不再是"参数到了 attempt"。
    # 现在只打桩**模型流**：回合与 attempt 照常创建，`reasoning_effort` 才有地方落。
    service = AgentService(
        lambda _project_id: store,
        lambda _project_id: tmp_path,
        stream_fn_factory=lambda **_kw: core_script(output_text="检查完成"),
    )
    monkeypatch.setattr(agent_routes, "get_story_agent_service", lambda: service)
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    monkeypatch.setattr(main, "_project_contexts", {})

    with TestClient(main.app) as client:
        created = client.post("/api/agent/sessions?project_id=alpha", json={})
        assert created.status_code == 200, created.text
        response = client.post(
            f"/api/agent/sessions/{created.json()['id']}/messages?project_id=alpha",
            json={"request_id": "http-effort-high", "content": "检查", "reasoning_effort": "high"},
        )
        assert response.status_code == 202, response.text
        turn = wait_for_submitted_turn(
            client, created.json()["id"], "http-effort-high", project_id="alpha"
        )

    raw_turn = service._store("alpha").get_turn(turn["id"])
    assert raw_turn is not None
    attempt = service._store("alpha").get_attempt(raw_turn["current_attempt_id"])
    assert attempt["config"]["reasoning_effort"] == "high"


def test_agent_http_rejects_a_context_preview_after_a_fact_revision(monkeypatch, tmp_path):
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "scene.md").write_text("巡灯人关掉了灯。", encoding="utf-8")
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    person = store.create_entity(kind="character", name="巡灯人")
    chapter = store.create_chapter(
        note_path="scene.md", title="灯塔", status="drafting", pov_entity_id=person["id"]
    )
    fact = store.create_fact(
        subject_entity_id=person["id"], predicate="守则", object_value="灯不能熄灭", status="active"
    )
    store.record_cognition(person["id"], record_type="fact", record_id=fact["id"], stance="knows")
    service = AgentService(lambda _project_id: store, lambda _project_id: notes)
    monkeypatch.setattr(agent_routes, "get_story_agent_service", lambda: service)
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    monkeypatch.setattr(main, "_project_contexts", {})

    with TestClient(main.app) as client:
        created = client.post(
            "/api/agent/sessions?project_id=alpha",
            json={"title": "续写灯塔", "chapter_id": chapter["id"]},
        )
        assert created.status_code == 200, created.text
        session_id = created.json()["id"]
        context = {
            "scene": "chapter_generation",
            "query": "续写灯塔",
            "source_ids": [f"fact:{fact['id']}"],
            "excluded_source_ids": [],
            "story_position_id": None,
            "reader_position_id": None,
            "scope": "pov",
        }
        preview = client.post(
            f"/api/agent/sessions/{session_id}/context-preview?project_id=alpha",
            json={"context": context},
        )
        assert preview.status_code == 200, preview.text
        original = store.get_fact(fact["id"])
        store.update_fact(
            fact["id"], expected_revision_id=original["revision_id"], object_value="新的灯塔守则"
        )
        context.update(
            context_preparation_id=preview.json()["preparation_id"],
            context_fingerprint=preview.json()["fingerprint"],
        )
        sent = client.post(
            f"/api/agent/sessions/{session_id}/messages?project_id=alpha",
            json={"request_id": "req-context-stale", "content": "续写灯塔", "context": context},
        )
        # 2026-12-02：提交改成异步准备后，陈旧预览**仍在**被拒（零回合、零模型调用），
        # 但拒绝发生在准备阶段：202 的 `submission.status` 从 `preparing` 落到 `failed`，
        # `error_code` 是 `context_preview_stale`。以前这里断言同步 409，那是异步化之前的合同。
        assert sent.status_code == 202, sent.text
        submission = wait_for_submission(
            client, session_id, "req-context-stale", project_id="alpha"
        )
        assert submission["status"] == "failed", submission
        assert submission["error_code"] == "context_preview_stale", submission
        assert submission["turn"] is None, submission
        assert service.timeline("alpha", session_id)["turns"] == []


def _live_snapshot(store, **override):
    """一份「排队中的回合带着走」的快照：服务层就是照 live 配置抄的（`_provider_snapshot`）。

    手写一份配置当快照会让漂移守卫先叫起来 —— 那守卫本来就是防「快照与 live 不一致」的，
    所以用例必须先把配置落到 vault，再从同一份读出来。
    """
    live = ai_module.get_model_settings(store)
    snapshot = {key: live.get(key) for key in
                ("provider", "base_url", "model", "timeout_seconds", "context_window", "max_output_tokens")}
    snapshot["secret_source"] = str(live.get("secret_storage") or "none")
    epoch = ai_module.get_model_settings_epoch(store)
    snapshot["settings_updated_at"] = str(epoch.get("settings_updated_at") or "")
    snapshot["secret_version"] = int(epoch.get("secret_version") or 0)
    snapshot.update(override)
    return snapshot


def test_the_agent_endpoint_ruler_never_accepts_a_fake_provider(tmp_path):  # noqa: PT004
    """`fake`/`test` 只能由测试注入的模型面使用，走配置的那把尺子必须拒。

    旧引擎的模型工厂里那条判断，P10 之后落在 `ai.resolve_agent_endpoint`。这里两种入口都试：
    现读配置，以及一份当时合法、事后 provider 被改成 fake 的排队快照 —— 后者必须也拒，
    否则「关掉小说扩展只跑 scripted StreamFn」那条验收会顺带打开一条生产用假模型的路。
    """
    store = StoryStateStore(tmp_path, project_id="alpha")
    # `test` 与空串不是可保存的 provider（设置那一层就拒），所以能从 vault 读出来的两种走真实路径，
    # 其余两种由「配置来自别处」那条路试：模拟一份不是本构建写下的配置文件。
    for provider in ("fake", "offline"):
        update_model_settings(store, provider=provider)
        with pytest.raises(ai_module.ProviderUnavailable, match="测试模型|还没有可用的模型"):
            ai_module.resolve_agent_endpoint(store, None)
        with pytest.raises(ai_module.ProviderUnavailable, match="测试模型|还没有可用的模型"):
            ai_module.resolve_agent_endpoint(store, _live_snapshot(store))
    update_model_settings(store, provider="openai", base_url="https://api.openai.com/v1",
                          model="gpt-5-mini", api_key="secret")
    read_live = ai_module.get_model_settings
    for provider in ("test", "", "not-a-provider"):
        reader = pytest.MonkeyPatch()
        reader.setattr(model_settings_module, "get_model_settings", lambda _store, value=provider: {
            **read_live(store), "provider": value})
        try:
            with pytest.raises(ai_module.ProviderUnavailable, match="测试模型|还没有可用的模型|无效"):
                ai_module.resolve_agent_endpoint(store, None)
        finally:
            reader.undo()


def test_the_endpoint_model_and_secret_come_from_the_server_snapshot(tmp_path, monkeypatch):
    """一份 provider 配置只有一个地方说得清它是哪一格：别处带来的都不算。

    同时钉住三件事：模型/端点取自服务端快照；凭据**永远**从 vault 现取 —— 就算快照里混进了
    `api_key` 也不许用（那一格从来不该落进 attempt 快照）；没写端点的品牌落到自己的默认端点。
    """
    store = StoryStateStore(tmp_path, project_id="alpha")
    update_model_settings(
        store, provider="deepseek", base_url="https://api.deepseek.com", model="deepseek-v4-flash",
        api_key="vault-secret",
    )
    seen = {}

    def fake_key(_store, provider):
        seen["provider"] = provider
        return "secret-for-" + provider

    monkeypatch.setattr(model_settings_module, "resolve_provider_api_key", fake_key)
    endpoint = ai_module.resolve_agent_endpoint(
        store, _live_snapshot(store, api_key="from-a-client-request")
    )
    assert endpoint["provider"] == "deepseek"
    assert endpoint["model"] == "deepseek-v4-flash"
    assert endpoint["base_url"] == "https://api.deepseek.com"
    assert endpoint["api_key"] == "secret-for-deepseek", "凭据不许从快照里读"
    assert seen == {"provider": "deepseek"}

    # 没写 base_url 的品牌落到它自己的默认端点，而不是「凑一个发出去」
    update_model_settings(store, provider="grok", base_url="", model="", api_key="secret")
    defaulted = ai_module.resolve_agent_endpoint(store, None)
    assert defaulted["base_url"] == "https://api.x.ai/v1"
    assert defaulted["model"] == "grok-4.6"


def test_the_saved_settings_timeout_reaches_the_http_layer(tmp_path):
    """保存下来的超时必须真的进到发请求那一层。

    旧引擎把它交给 httpx client；core 这一侧是适配器自己的 `timeout_seconds`。夹断到
    1..120 由适配器负责，已有用例 `test_timeout_is_clamped_into_a_bounded_range` 钉着，
    这里不重复一遍，只验「配置那一格真的传到了适配器」。
    """
    store = StoryStateStore(tmp_path, project_id="alpha")
    update_model_settings(
        store, provider="openai", base_url="https://api.openai.com/v1", model="gpt-5-mini",
        api_key="secret", timeout_seconds=7.5,
    )
    service = AgentService(lambda _p: store, lambda _p: tmp_path)
    stream_fn = service._core_stream_fn(  # noqa: SLF001 - 这一格就是「配置怎么变成请求」
        store, _live_snapshot(store), provider="openai", model="gpt-5-mini"
    )
    assert stream_fn.timeout_seconds == 7.5
    assert stream_fn.model_name == "gpt-5-mini"
    assert stream_fn.base_url == "https://api.openai.com/v1"


def test_the_credential_file_is_the_only_source_of_the_api_key(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    update_model_settings(
        store,
        provider="openai",
        base_url="https://api.openai.com/v1",
        model="gpt-5-mini",
        api_key="provider-file-secret",
    )
    endpoint = ai_module.resolve_agent_endpoint(store, _live_snapshot(store))
    assert endpoint["api_key"] == "provider-file-secret"

    service = AgentService(lambda _p: store, lambda _p: tmp_path)
    stream_fn = service._core_stream_fn(  # noqa: SLF001
        store, _live_snapshot(store), provider="openai", model="gpt-5-mini"
    )
    headers = {key.lower(): value for key, value in stream_fn.build_headers(endpoint["api_key"]).items()}
    assert headers["authorization"] == "Bearer provider-file-secret"
    assert stream_fn.api_key == "provider-file-secret", "适配器拿到的是同一份凭据，不是二次解析"


def test_opencode_go_requests_carry_a_stable_session_header_and_client_identity(tmp_path):
    """opencode-go 靠 `x-opencode-session` 做会话亲和；换引擎不许把它弄丢。

    身份三件（Referer / X-Title / User-Agent）由适配器统一带，会话头由服务层按会话给。
    没有会话身份时退成项目派生的稳定值 —— 少发这一格不报错，只会让每帧都像新会话。
    """
    store = StoryStateStore(tmp_path, project_id="alpha")
    update_model_settings(
        store, provider="opencode-go", base_url="https://opencode.ai/zen/go/v1",
        model="deepseek-v4-flash", api_key="secret",
    )
    service = AgentService(lambda _p: store, lambda _p: tmp_path)
    snapshot = _live_snapshot(store)
    stream_fn = service._core_stream_fn(  # noqa: SLF001
        store, snapshot, provider="opencode-go", model="deepseek-v4-flash",
        session_id="agent-session-123", project_id="alpha",
    )
    assert stream_fn.header_builder({}) == {"x-opencode-session": "agent-session-123"}
    headers = {key.lower(): value for key, value in stream_fn.build_headers("secret").items()}
    assert headers["http-referer"] == "https://storyide.local"
    assert headers["x-title"] == "Yanxu Story"
    assert headers["user-agent"].startswith("Yanxu/")

    anonymous = service._core_stream_fn(  # noqa: SLF001
        store, snapshot, provider="opencode-go", model="deepseek-v4-flash", project_id="alpha"
    )
    derived = anonymous.header_builder({})["x-opencode-session"]
    assert derived.startswith("storyide-") and len(derived) > 16
    assert derived == anonymous.header_builder({})["x-opencode-session"], "亲和靠的就是这个值稳定"
    assert ai_module.agent_wire_headers("openai", "agent-session-123") == {}


def test_opencode_go_sends_the_saved_reasoning_effort(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    from backend.agent_core.messages import create_initial_system_message
    from backend.agent_core.types import UserMessage

    update_model_settings(
        store, provider="opencode-go", base_url="https://opencode.ai/zen/go/v1",
        model="deepseek-v4-flash", api_key="secret",
    )
    service = AgentService(lambda _p: store, lambda _p: tmp_path)
    stream_fn = service._core_stream_fn(  # noqa: SLF001
        store, _live_snapshot(store), provider="opencode-go", model="deepseek-v4-flash"
    )
    transcript = [create_initial_system_message("x", []), UserMessage(content="问")]
    payload = stream_fn.build_payload(object(), transcript, {"reasoning": "high"})
    assert payload["reasoning_effort"] == "high"
    assert "thinking" not in payload, "显式 effort 与 thinking.disabled 互斥"


def test_command_code_uses_its_own_endpoint_and_namespaced_model(tmp_path):
    """品牌自带的「模型名要带命名空间」那条约定，在 core 这条路上也得成立。"""
    store = StoryStateStore(tmp_path, project_id="alpha")
    update_model_settings(store, provider="command-code", api_key="command-code-secret")
    endpoint = ai_module.resolve_agent_endpoint(store, None)
    assert endpoint["model"] == "deepseek/deepseek-v4-flash"
    assert endpoint["base_url"] == "https://api.commandcode.ai/provider/v1"
    assert endpoint["api_key"] == "command-code-secret"

    service = AgentService(lambda _p: store, lambda _p: tmp_path)
    stream_fn = service._core_stream_fn(  # noqa: SLF001
        store, _live_snapshot(store), provider="command-code", model=endpoint["model"],
        session_id="agent-session-9",
    )
    assert stream_fn.header_builder({}) == {"CommandCode-Session-Id": "agent-session-9"}, (
        "Command Code 的每一条 Provider 推理请求都要求带会话头"
    )
    headers = {key.lower(): value for key, value in stream_fn.build_headers("command-code-secret").items()}
    assert headers["commandcode-session-id"] == "agent-session-9"
    assert "x-opencode-session" not in headers


def test_command_code_session_title_request_reuses_the_agent_conversation_identity(tmp_path, monkeypatch):
    """会话标题算同一段对话里的请求，不能另开一个会话身份。"""
    import backend.agent_service as agent_service_module

    store = StoryStateStore(tmp_path, project_id="alpha")
    update_model_settings(store, provider="command-code", api_key="secret")
    service = AgentService(
        lambda _project_id: store,
        lambda _project_id: tmp_path,
        stream_fn_factory=lambda **_kw: core_script(output_text="ok"),
    )
    captured = {}

    class TitleProvider:
        def generate(self, request):
            captured["request"] = request
            return ai_module.ModelResult(
                status="succeeded",
                text="一个短标题",
                output="一个短标题",
                provider="command-code",
                model=request.model or "deepseek/deepseek-v4-flash",
                project_id=request.project_id,
                input_fingerprint=request.input_fingerprint,
            )

    async def exercise():
        session = service.create_session("alpha")
        session_id = session["id"]
        await service.submit_message(
            "alpha", session_id, request_id="title-request-1", content="你好"
        )
        for _ in range(300):
            turn = service.timeline("alpha", session_id)["turns"][0]
            if turn["status"] in {"succeeded", "failed", "canceled", "outcome_unknown"}:
                break
            await asyncio.sleep(0.01)
        else:
            raise AssertionError("turn did not finish")
        original = agent_service_module.provider_for
        monkeypatch.setattr(agent_service_module, "provider_for", lambda *_a, **_kw: TitleProvider())
        try:
            await service.auto_title_session("alpha", session_id)
        finally:
            monkeypatch.setattr(agent_service_module, "provider_for", original)
        return session_id

    session_id = _run(exercise())
    request = captured["request"]
    assert request.task == "agent_session_title"
    assert request.metadata == {"provider_session_id": session_id}
    headers = {key.lower(): value for key, value in ai_module._command_code_headers(request).items()}
    assert headers["commandcode-session-id"] == session_id


def test_public_timeline_excludes_message_history_and_internal_protocol_fields(tmp_path):
    stores = {"alpha": StoryStateStore(tmp_path, project_id="alpha")}
    service = AgentService(
        lambda project_id: stores[project_id],
        lambda _project_id: tmp_path,
        # 新会话默认跑 core，所以这份「公开面」白名单现在是在新引擎的历史上被检查的。
        stream_fn_factory=lambda **_kw: core_script(output_text="公开回答"),
    )

    async def exercise():
        session = service.create_session("alpha")
        submission = await service.submit_message(
            "alpha", session["id"], request_id="public-1", content="你好"
        )
        for _ in range(100):
            timeline = service.timeline("alpha", session["id"])
            turn = next(item for item in timeline["turns"] if item["id"] == submission.turn["id"])
            if turn["status"] == "succeeded":
                return timeline
            await asyncio.sleep(0.01)
        raise AssertionError("turn did not finish")

    timeline = _run(exercise())
    turn = timeline["turns"][0]
    assert "message_history" not in turn
    assert "provider" not in turn
    assert "model" not in turn
    assert all("message_history" not in event for event in timeline["events"])


def test_tool_args_reject_unknown_fields():
    with pytest.raises(ValidationError):
        ReadFileArgs.model_validate({"path": "chapter.md", "unexpected": True})


def test_nested_tool_payload_has_depth_item_and_key_limits():
    with pytest.raises(ValidationError, match="depth"):
        value = {}
        cursor = value
        for _ in range(12):
            cursor["next"] = {}
            cursor = cursor["next"]
        StageStoryChangeArgs.model_validate({"kind": "draft", "payload": value})

    with pytest.raises(ValidationError, match="key"):
        StageStoryChangeArgs.model_validate({"kind": "draft", "payload": {"x" * 300: True}})


def test_tool_result_limit_applies_to_total_serialized_payload():
    bounded = _bounded(
        {"first": "x" * 500, "second": "y" * 500, "nested": ["z" * 500] * 10},
        180,
    )
    assert len(json.dumps(bounded, ensure_ascii=False, separators=(",", ":"))) <= 180


def test_public_value_limit_is_an_aggregate_budget():
    value = {f"key-{index}": "x" * 100 for index in range(500)}
    projected = _public_value(value, max_chars=240)
    assert len(json.dumps(projected, ensure_ascii=False, separators=(",", ":"))) <= 240


def test_timeline_is_paginated_and_does_not_replay_unbounded_events(tmp_path):
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    store = AgentStore(story_store)
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="many", prompt="many")
    for index in range(20):
        store.append_event(
            session["id"],
            turn_id=turn["id"],
            run_id=f"run-{index}",
            attempt_id=f"attempt-{index}",
            event_type="activity",
            status="running",
            payload={"index": index},
        )

    page = store.get_timeline(session["id"], after=0, limit=5)
    assert len(page["events"]) == 5
    assert page["has_more"] is True
    assert page["next_cursor"] == 5


def test_the_delta_payload_key_matches_what_the_browser_reads():
    """后端发出的 delta 载荷键，必须就是界面读的那个键 —— 跨栈契约不能只各自自测。

    这条是 2026-09-22 差分量具之后补的：后端一直发 `text_delta`（pre-P10 的 `agent_service`
    同一格），而 `frontend/src/domain/agentStream.ts` 读的是默认键 `text`，于是每一帧增量都
    被当成空串 —— SSE 帧数、durable 行都对，作者一个字的流式正文都看不见。两侧各自的测试
    都绿：界面那侧的夹具干脆照着这个错配喂 `text`。这里把两边钉在一起：后端**实际发出**的
    键（投影器算出来的，不是正则搜出来的）必须出现在界面那条分支里。
    """
    from backend.agent_core.events import MessageUpdate
    from backend.agent_core.types import AssistantMessage
    from backend.agent_runtime.event_projection import EventProjector

    projected = EventProjector().project(
        MessageUpdate(
            message=AssistantMessage(content=[]),
            assistant_message_event={"type": "text_delta", "text_delta": "夜色"},
        )
    )
    assert [event.type for event in projected] == ["assistant_message_delta"], projected
    emitted_keys = set(projected[0].payload)
    assert emitted_keys, "投影器没带任何载荷"

    ui = (Path(__file__).resolve().parents[1] / "frontend" / "src" / "domain" / "agentStream.ts").read_text(
        encoding="utf-8"
    )
    # 队列状态判断也会列出该事件。只检查处理增量的独立分支，止于同级右括号。
    branch = re.search(
        r"^(?P<indent>[ \t]*)if\s*\(event\.type\s*===\s*'assistant_message_delta'\)\s*\{"
        r"(?P<body>.*?)^(?P=indent)\}",
        ui,
        re.MULTILINE | re.DOTALL,
    )
    assert branch, "界面已经不处理 assistant_message_delta 了"
    body = branch["body"]
    # 只准看代码：注释里出现 `'<键名>'` 不算读过它。变异电池 E12 第一次跑就发现这条守卫被
    # 本文件自己那段解释性注释喂饱了 —— 后端把键改成 `text`，注释里的 `'text'` 让断言通过。
    code = "\n".join(line.split("//", 1)[0] for line in body.splitlines())
    for key in emitted_keys:
        assert re.search(rf"textOf\([^)]*'{re.escape(key)}'", code), (
            f"后端发 {key!r}，界面那条分支没有用 textOf(...) 读它：{code.strip()[:200]}"
        )
    # §15 那个缺陷的原形状就是「只给 payload，让 textOf 用默认的 'text'」—— 直接堵住。
    assert not re.search(r"textOf\(event\.payload\s*\)", code), (
        "界面又用单参数的 textOf(event.payload) 读增量了：默认键 'text' 会把每帧读成空串"
    )
