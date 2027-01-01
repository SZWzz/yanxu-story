"""TDD tests for v2 agent settings, provider pool isolation, strict routing, SOUL.md, and verifiers."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.agent_environment import (
    DEFAULT_AGENT_ENV_ID,
    AgentEnvironment,
    build_agent_runtime_overlay,
    compose_soul_markdown,
    parse_soul_sections,
    resolve_endpoint_for_agent,
    run_agent_verifiers,
)
from backend.provider_contracts import ProviderUnavailable
from backend.provider_credentials import (
    get_provider_api_key,
    is_provider_disabled,
    set_provider_api_key,
    set_provider_disabled,
    set_provider_profile,
)


_BOUND_RUNTIME_TOKENS = []


@pytest.fixture(autouse=True)
def _reset_test_runtime_binding():
    yield
    from backend.bootstrap.runtime import reset_runtime
    while _BOUND_RUNTIME_TOKENS:
        reset_runtime(_BOUND_RUNTIME_TOKENS.pop())


def _bind_proj1_router(monkeypatch, tmp_path):
    """A router fixture must register its project instead of a SimpleNamespace."""
    from backend.bootstrap.config import ConfigSnapshot
    from backend.bootstrap.runtime import AppRuntime, bind_runtime
    from backend.story_state import StoryStateStore
    vault = tmp_path / "vault"
    story_store = StoryStateStore(vault, project_id="default")
    story_store.get_project()
    story_store.create_project(project_id="proj-1", name="Test project")
    snapshot = ConfigSnapshot(
        _values={"storage": {"notes_dir": str(vault), "plugins_dir": str(tmp_path / "plugins")}},
        config_path=tmp_path / "config.yaml", version_path=None,
        project_id="default", demo_mode=False, options={},
    )
    runtime = AppRuntime(snapshot)
    from backend.agent_simulations import SimulationStore
    from backend.http.routers import simulations as sim_router
    store = SimulationStore(vault / ".storyide" / "simulations.sqlite3")
    runtime.simulation_store = store
    monkeypatch.setattr(sim_router, "simulation_store_for_runtime", lambda runtime=None: store)
    monkeypatch.setattr(sim_router, "get_story_store", lambda _pid: story_store)
    monkeypatch.setattr(sim_router, "current_runtime", lambda: runtime)
    _BOUND_RUNTIME_TOKENS.append(bind_runtime(runtime))
    return story_store, store


def _configure_provider_store(monkeypatch, tmp_path: Path) -> Path:
    cred_file = tmp_path / "providers.json"
    monkeypatch.setenv("STORYIDE_PROVIDER_CONFIG_FILE", str(cred_file))
    monkeypatch.delenv("STORYIDE_PROVIDER_CONFIG_KEY", raising=False)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    return cred_file


def test_soul_form_markdown_roundtrip() -> None:
    sections = {
        "mission": "负责长篇网文正文执笔与场景推进。",
        "constraints": "不得私自改写已定正典设定。\n不得使用现代网络梗。",
        "tone": "冷峻克制，注重动作与感官细节。",
        "output_format": "直接输出正文或修改建议，不加多余客套。",
        "examples": "雪落在青石板上，他没有回头。",
    }
    md = compose_soul_markdown(sections)
    assert "## 职责目标" in md
    assert "## 硬性禁忌" in md
    assert "不得使用现代网络梗" in md

    parsed = parse_soul_sections(md)
    assert parsed["mission"] == sections["mission"]
    assert parsed["constraints"] == sections["constraints"]
    assert parsed["tone"] == sections["tone"]
    assert parsed["output_format"] == sections["output_format"]
    assert parsed["examples"] == sections["examples"]


def test_default_agent_profile_persists_per_project(tmp_path: Path) -> None:
    env_a = AgentEnvironment(tmp_path / "vault_a", DEFAULT_AGENT_ENV_ID)
    env_b = AgentEnvironment(tmp_path / "vault_b", DEFAULT_AGENT_ENV_ID)
    env_a.ensure_initialized()
    env_b.ensure_initialized()

    # Defaults before customization
    assert env_a.read_profile()["name"] == "主执笔"
    env_a.write_profile({
        "name": "陆执笔",
        "avatar_color": "orange",
        "response_style": "concise",
        "persona_prompt": "## 职责目标\n精写古风权谋。",
        "model_profile": {"temperature": 0.65, "timeout_seconds": 45},
    })
    assert env_a.read_profile()["name"] == "陆执笔"
    assert env_a.read_soul().startswith("## 职责目标")
    # Vault B stays completely isolated
    assert env_b.read_profile()["name"] == "主执笔"
    assert env_b.read_soul() == ""

    overlay = build_agent_runtime_overlay(env_a, agent_record=env_a.read_profile())
    assert "陆执笔" in overlay
    assert "精写古风权谋" in overlay
    assert "简洁直接" in overlay


def test_resolve_endpoint_strict_rejects_unconfigured_provider_without_silent_fallback(
    monkeypatch, tmp_path: Path
) -> None:
    _configure_provider_store(monkeypatch, tmp_path)
    # Only openai is configured; global default is openai.
    set_provider_api_key("openai", "sk-openai-test-key")
    set_provider_profile("openai", {"base_url": "https://api.openai.com/v1", "model": "gpt-5-mini", "context_window": 128000, "max_output_tokens": 16384})
    monkeypatch.setattr(
        "backend.agent_environment.resolve_agent_endpoint",
        lambda _store: {
            "provider": "openai",
            "model": "gpt-5-mini",
            "base_url": "https://api.openai.com/v1",
            "api_key": "sk-openai-test-key",
            "timeout_seconds": 30.0,
            "reasoning_effort": "none",
            "endpoint_kind": "openai-chat-completions",
            "context_window": 128000,
            "max_output_tokens": 16384,
        },
    )

    # Strict mode MUST fail loudly instead of silently sending deepseek model to openai.
    with pytest.raises(ProviderUnavailable) as exc_info:
        resolve_endpoint_for_agent(
            SimpleNamespace(),
            provider_route="deepseek",
            model="deepseek-v4-pro",
        )
    assert "deepseek" in str(exc_info.value).lower()

    # Disabled provider MUST also fail loudly.
    set_provider_api_key("deepseek", "sk-deepseek-test")
    set_provider_disabled("deepseek", True)
    assert is_provider_disabled("deepseek") is True
    with pytest.raises(ProviderUnavailable):
        resolve_endpoint_for_agent(
            SimpleNamespace(),
            provider_route="deepseek",
            model="deepseek-v4-pro",
        )

    # Explicit fallback chain succeeds ONLY when author explicitly configured it, and marks fallback_used.
    resolved = resolve_endpoint_for_agent(
        SimpleNamespace(),
        provider_route="deepseek",
        model="deepseek-v4-pro",
        model_profile={
            "fallback_policy": "chain",
            "fallback_models": [{"provider": "openai", "model": "gpt-5-mini"}],
            "temperature": 0.4,
            "timeout_seconds": 50,
        },
    )
    assert resolved["provider"] == "openai"
    assert resolved["model"] == "gpt-5-mini"
    assert resolved["fallback_used"] is True
    assert resolved["fallback_from"] == "deepseek/deepseek-v4-pro"
    assert resolved["context_window"] == 128000
    assert resolved["max_output_tokens"] == 16384
    assert resolved["temperature"] == 0.4
    assert resolved["timeout_seconds"] == 50.0


def test_resolve_endpoint_returns_override_metadata_for_configured_provider(
    monkeypatch, tmp_path: Path
) -> None:
    _configure_provider_store(monkeypatch, tmp_path)
    set_provider_api_key("deepseek", "sk-ds-123456")
    set_provider_profile(
        "deepseek",
        {
            "base_url": "https://api.deepseek.com",
            "model": "deepseek-v4-flash",
            "context_window": 64000,
            "max_output_tokens": 8192,
            "reasoning_effort": "low",
        },
    )
    resolved = resolve_endpoint_for_agent(
        SimpleNamespace(),
        provider_route="deepseek",
        model="deepseek-v4-pro",
        model_profile={
            "reasoning_effort": "high",
            "context_window_override": 32000,
            "max_output_tokens": 2048,
            "temperature": 0.7,
        },
    )
    assert resolved["provider"] == "deepseek"
    assert resolved["model"] == "deepseek-v4-pro"
    assert resolved["context_window"] == 32000
    assert resolved["context_window_source"] == "agent_override"
    assert resolved["max_output_tokens"] == 2048
    assert resolved["reasoning_effort"] == "high"
    assert resolved["resolution_source"] == "agent_override"
    assert resolved["fallback_used"] is False


def test_secondary_provider_context_window_round_trip_and_agent_use(monkeypatch, tmp_path: Path) -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from backend.http.routers import simulations as sim_router

    _configure_provider_store(monkeypatch, tmp_path)
    story_store, _ = _bind_proj1_router(monkeypatch, tmp_path)
    monkeypatch.setattr(
        "backend.agent_environment.get_model_settings",
        lambda _store: {"provider": "openai", "model": "gpt-5-mini"},
    )
    app = FastAPI()
    app.include_router(sim_router.simulations_api_router, prefix="/api")
    pool = "/api/projects/proj-1/simulations/providers"
    url = f"{pool}/deepseek"
    with TestClient(app) as client:
        def read_entry():
            response = client.get(pool)
            assert response.status_code == 200
            assert response.json()["default_provider"] == "openai"
            return next(p for p in response.json()["providers"] if p["id"] == "deepseek")

        saved = client.put(url, json={
            "api_key": "test-only-key", "default_model": "deepseek-chat", "context_window": 8192,
        })
        assert saved.status_code == 200
        assert "test-only-key" not in saved.text
        assert read_entry()["context_window"] == 8192
        assert read_entry()["context_window_source"] == "manual"
        assert client.put(url, json={"timeout_seconds": 60}).status_code == 200
        resolved = resolve_endpoint_for_agent(
            story_store, provider_route="deepseek", model="deepseek-chat", model_profile={},
        )
        assert resolved["context_window"] == 8192
        assert resolved["context_window_source"] == "manual"
        for invalid in (0, -1, 1023, 1024.5, True):
            rejected = client.put(url, json={"api_key": "must-not-replace", "context_window": invalid})
            assert rejected.status_code == 422
            assert get_provider_api_key("deepseek") == "test-only-key"
        assert read_entry()["context_window"] == 8192
        assert client.put(url, json={"context_window": None}).status_code == 200
        cleared = read_entry()
        assert cleared["context_window"] is None
        assert cleared["context_window_source"] != "manual"


def test_verifiers_run_deterministic_checks() -> None:
    bad_json = run_agent_verifiers("not json", ["json_valid"])
    assert bad_json[0]["passed"] is False

    good_json = run_agent_verifiers('{"ok": true}', ["json_valid", "non_empty"])
    assert all(item["passed"] for item in good_json)

    empty = run_agent_verifiers("   ", ["non_empty"])
    assert empty[0]["passed"] is False


def test_provider_pool_set_disabled_preserves_key(monkeypatch, tmp_path: Path) -> None:
    _configure_provider_store(monkeypatch, tmp_path)
    set_provider_api_key("deepseek", "sk-keep-me")
    set_provider_disabled("deepseek", True)
    assert is_provider_disabled("deepseek") is True
    assert get_provider_api_key("deepseek") == "sk-keep-me"
    set_provider_disabled("deepseek", False)
    assert is_provider_disabled("deepseek") is False
    assert get_provider_api_key("deepseek") == "sk-keep-me"


def test_simulations_api_v2_provider_pool_default_agent_and_export_import(
    monkeypatch, tmp_path: Path
) -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from backend.agent_simulations import SimulationStore
    from backend.http.routers import simulations as sim_router

    _configure_provider_store(monkeypatch, tmp_path)
    story_store, store = _bind_proj1_router(monkeypatch, tmp_path)
    monkeypatch.setattr(
        "backend.agent_environment.get_model_settings",
        lambda _store: {"provider": "openai", "model": "gpt-5-mini"},
    )
    monkeypatch.setattr(sim_router, "_list_catalog_skills_for_env", lambda _env: [])
    monkeypatch.setattr(sim_router, "_list_installed_plugins_safe", lambda: [])

    app = FastAPI()
    app.include_router(sim_router.simulations_api_router, prefix="/api")
    client = TestClient(app)

    # 1. Updating a secondary provider in the pool NEVER changes global default provider.
    pool_res = client.put(
        "/api/projects/proj-1/simulations/providers/deepseek",
        json={"api_key": "sk-ds-secondary", "base_url": "https://api.deepseek.com", "default_model": "deepseek-v4-pro"},
    )
    assert pool_res.status_code == 200, pool_res.text
    pool_body = pool_res.json()
    assert pool_body["default_provider"] == "openai"
    assert pool_body["default_model"] == "gpt-5-mini"
    ds_entry = next(p for p in pool_body["providers"] if p["id"] == "deepseek")
    assert ds_entry["has_api_key"] is True
    assert ds_entry["configured"] is True
    assert ds_entry["is_global_default"] is False
    assert "api_key" not in ds_entry

    # Disable and clear key keep default_provider intact
    dis_res = client.put("/api/projects/proj-1/simulations/providers/deepseek", json={"disabled": True})
    assert dis_res.status_code == 200
    assert next(p for p in dis_res.json()["providers"] if p["id"] == "deepseek")["disabled"] is True
    clr_res = client.delete("/api/projects/proj-1/simulations/providers/deepseek/key")
    assert clr_res.status_code == 200
    assert clr_res.json()["cleared"] is True
    assert clr_res.json()["default_provider"] == "openai"

    # 2. Capabilities expose real verifiers, SOUL templates, and agent templates.
    caps = client.get("/api/projects/proj-1/simulations/capabilities").json()
    assert any(v["id"] == "json_valid" for v in caps["verifiers"])
    assert any(t["id"] == "writer" for t in caps["soul_templates"])
    assert any(t["id"] == "continuity_auditor" for t in caps["agent_templates"])

    # 3. Default agent supports rename, color, style, SOUL sections, model_profile, context_policy, facts.
    patch_res = client.patch(
        "/api/projects/proj-1/simulations/agents/default",
        json={
            "name": "陆执笔",
            "avatar_color": "orange",
            "response_style": "concise",
            "soul_sections": {
                "mission": "精写权谋长篇",
                "constraints": "不违背正典",
                "tone": "冷峻",
                "output_format": "直出正文",
            },
            "model_profile": {"temperature": 0.5, "fallback_policy": "strict", "timeout_seconds": 45},
            "context_policy": {"history_window": 32, "inject_style_card": True},
        },
    )
    assert patch_res.status_code == 200, patch_res.text
    default_body = patch_res.json()
    assert default_body["name"] == "陆执笔"
    assert default_body["avatar_color"] == "orange"
    assert "## 职责目标" in default_body["soul_md"]
    assert default_body["soul_sections"]["mission"] == "精写权谋长篇"
    assert default_body["model_profile"]["temperature"] == 0.5
    assert default_body["context_policy"]["history_window"] == 32

    # Cannot delete default agent
    assert client.delete("/api/projects/proj-1/simulations/agents/default").status_code == 405

    # Default agent supports long-term facts + file preview (and rejects path traversal)
    fact_res = client.post("/api/projects/proj-1/simulations/agents/default/memory/facts", json={"text": "禁止OOC"})
    assert fact_res.status_code == 201
    prev_res = client.get("/api/projects/proj-1/simulations/agents/default/environment/files/SOUL.md")
    assert prev_res.status_code == 200
    assert "精写权谋长篇" in prev_res.json()["content"]
    assert client.get("/api/projects/proj-1/simulations/agents/default/environment/files/../secret").status_code in {404, 422}
    assert client.get("/api/projects/proj-1/simulations/agents/default/environment/files/%2e%2e%2fsecret").status_code == 422

    # 4. Export v2 + Import v2 round-trip preserves entity_id, extensions, model_profile, memory, private skills (no secrets).
    created = client.post(
        "/api/projects/proj-1/simulations/agents",
        json={
            "name": "审校甲",
            "role_kind": "analyst",
            "entity_id": "ent_shen",
            "soul_sections": {"mission": "检查时间线"},
            "model_profile": {"temperature": 0.2, "max_output_tokens": 1024},
            "verifier_id": "non_empty,continuity_refs",
        },
    )
    assert created.status_code == 201
    aid = created.json()["agent_id"]
    client.put(
        f"/api/projects/proj-1/simulations/agents/{aid}/extensions",
        json={"skills_mode": "selected", "enabled_skills": ["story-review"]},
    )
    client.put(
        f"/api/projects/proj-1/simulations/agents/{aid}/skills/my-audit",
        json={"content": "---\nname: my-audit\ndescription: 私有审校\n---\n核查"},
    )
    client.post(f"/api/projects/proj-1/simulations/agents/{aid}/memory/facts", json={"text": "注意时辰"})

    exported = client.get(f"/api/projects/proj-1/simulations/agents/{aid}/export?include_memory=true&include_skills=true").json()
    assert exported["schema_version"] == 2
    assert "api_key" not in exported
    assert exported["entity_id"] == "ent_shen"
    assert exported["extensions"]["skills_mode"] == "selected"
    assert exported["private_skills"][0]["name"] == "my-audit"
    assert exported["memory"]["facts"][0]["text"] == "注意时辰"

    imported = client.post("/api/projects/proj-1/simulations/agents/import", json={"payload": {**exported, "name": "审校甲导入"}})
    assert imported.status_code == 201, imported.text
    new_aid = imported.json()["agent_id"]
    assert imported.json()["entity_id"] == "ent_shen"
    assert imported.json()["model_profile"]["temperature"] == 0.2
    new_ext = client.get(f"/api/projects/proj-1/simulations/agents/{new_aid}/extensions").json()
    assert new_ext["skills_mode"] == "selected"
    assert new_ext["enabled_skills"] == ["story-review"]
    assert [s["name"] for s in new_ext["private_skills"]] == ["my-audit"]


def test_expert_skill_policy_handles_old_files_and_independent_agents(tmp_path: Path) -> None:
    env = AgentEnvironment(tmp_path, "assistant")
    env.ensure_initialized()
    env.extensions_path.write_text('{"skills_mode":"all","disabled_skills":["story-review"]}', encoding="utf-8")
    assert env.read_extensions()["expert_skills"] == []
    names = ["expert-character", "expert-reader"]
    policy = env.write_extensions(expert_skills=names)
    assert policy["expert_skills"] == names
    assert policy["disabled_skills"] == ["story-review"]
    assert AgentEnvironment(tmp_path, "assistant").read_extensions()["expert_skills"] == names
    assert AgentEnvironment(tmp_path, "other").read_extensions()["expert_skills"] == []
    assert AgentEnvironment(tmp_path / "another-book", "assistant").read_extensions()["expert_skills"] == []
    assert env.write_extensions(plugins_mode="selected")["expert_skills"] == names
    assert env.write_extensions(disabled_skills=["expert-reader"])["expert_skills"] == ["expert-character"]
    assert env.write_extensions(disabled_skills=[])["expert_skills"] == ["expert-character"]
    assert env.write_extensions(skills_mode="selected", enabled_skills=[])["expert_skills"] == []
    assert env.write_extensions(enabled_skills=names)["expert_skills"] == []
    assert env.write_extensions(expert_skills=names)["expert_skills"] == names
    assert env.write_extensions(expert_skills=[])["expert_skills"] == []


def test_expert_skill_policy_never_grants_from_malformed_or_default_files(tmp_path: Path, monkeypatch):
    import json

    def unexpected_catalog(*args):
        pytest.fail("Disabled or malformed bindings should not cause a catalog scan")

    monkeypatch.setattr(AgentEnvironment, "list_shared_skills", unexpected_catalog)
    default = AgentEnvironment(tmp_path, DEFAULT_AGENT_ENV_ID)
    default.ensure_initialized()
    default.extensions_path.write_text('{"expert_skills": ["expert-reader"]}', encoding="utf-8")
    assert default.read_extensions()["expert_skills"] == []
    env = AgentEnvironment(tmp_path, "assistant")
    env.ensure_initialized()
    for invalid in (None, "expert-plot", [{}], ["expert-reader"] * 2, ["story-review"], []):
        env.extensions_path.write_text(json.dumps({"expert_skills": invalid}), encoding="utf-8")
        assert env.read_extensions()["expert_skills"] == []


def test_expert_skill_policy_does_not_rescan_catalog_per_agent(monkeypatch, tmp_path):
    from backend.http.routers import simulations as sim_router

    _configure_provider_store(monkeypatch, tmp_path)
    _, store = _bind_proj1_router(monkeypatch, tmp_path)
    calls = []

    def shared(env):
        calls.append(env.vault_root)
        return [{"name": "expert-structure", "source": "builtin"}]

    monkeypatch.setattr(AgentEnvironment, "list_shared_skills", shared)
    monkeypatch.setattr(sim_router, "_list_installed_plugins_safe", lambda: [])
    for i in range(5):
        row = store.create_agent(project_id="proj-1", name=f"编辑 {i}")
        env = sim_router._agent_env(store, row["agent_id"], "proj-1")
        env.ensure_initialized(row)
        env.extensions_path.write_text('{"expert_skills": ["expert-structure"]}', encoding="utf-8")
    data = sim_router.list_agents("proj-1")
    assert len(data["agents"]) == 5
    assert all(row["extensions_summary"]["skills_enabled"] == 1 for row in data["agents"])
    assert len(calls) == 1


@pytest.mark.parametrize("origin", ["private", "project", "plugin", "invalid-project"])
def test_pinned_expert_skills_recheck_shadowing_at_read_and_write(tmp_path, monkeypatch, origin):
    env = AgentEnvironment(tmp_path, "assistant")
    env.ensure_initialized()
    names = ["expert-character", "expert-reader"]
    env.write_extensions(expert_skills=names)
    name = names[0]
    text = f"---\nname: {name}\ndescription: 私有重名\n---\n不能冒充内置技能"
    if origin == "private":
        env.write_private_skill(name, text)
    else:
        target = tmp_path / ("plugin" if origin == "plugin" else "skills") / name
        target.mkdir(parents=True)
        (target / "SKILL.md").write_text(text if origin != "invalid-project" else "无效", encoding="utf-8")
        if origin == "plugin":
            monkeypatch.setattr("backend.plugin_host.plugin_skill_mounts", lambda: [("custom", target)])
    assert env.read_extensions()["expert_skills"] == ["expert-reader"]
    with pytest.raises(ValueError):
        env.write_extensions(expert_skills=[name])
    assert env.read_extensions()["expert_skills"] == ["expert-reader"]


def test_agent_expert_skill_api_and_export_import(monkeypatch, tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from backend.http.routers import simulations as sim_router

    _configure_provider_store(monkeypatch, tmp_path)
    _, store = _bind_proj1_router(monkeypatch, tmp_path)
    monkeypatch.setattr(sim_router, "_list_installed_plugins_safe", lambda: [])
    app = FastAPI()
    app.include_router(sim_router.simulations_api_router, prefix="/api")
    client = TestClient(app)
    base = "/api/projects/proj-1/simulations/agents"
    agent = client.post(base, json={"name": "文风顾问"}).json()
    route = f"{base}/{agent['agent_id']}"
    methods = ["expert-style", "expert-reader"]
    update = {"expert_skills": methods, "skills_mode": "selected", "enabled_skills": methods}
    assert client.get(f"{base}/default/extensions").json()["expert_skills"] == []
    assert client.put(f"{base}/default/extensions", json=update).status_code == 422
    saved = client.put(f"{route}/extensions", json=update)
    assert saved.status_code == 200, saved.text
    assert saved.json()["expert_skills"] == methods
    assert {s["name"] for s in saved.json()["skills"] if s["enabled"] and s["source"] == "builtin"} == set(methods)
    for invalid in (["story-review"], ["unknown"], ["expert-world"], methods + ["expert-style"],
                    ["expert-style"] * 2, None, "expert-style", [1], [""], [" expert-style"]):
        rejected = client.put(f"{route}/extensions", json={"expert_skills": invalid})
        assert rejected.status_code == 422, rejected.text
    assert client.get(f"{route}/extensions").json()["expert_skills"] == methods
    exported = client.get(f"{route}/export").json()
    assert exported["extensions"]["expert_skills"] == methods
    restored = client.post(f"{base}/import", json={"payload": {**exported, "name": "新顾问"}})
    assert restored.status_code == 201, restored.text
    new_path = f"{base}/{restored.json()['agent_id']}/extensions"
    assert client.get(new_path).json()["expert_skills"] == methods
    assert client.put(new_path, json={"enabled_skills": ["expert-style"]}).json()["expert_skills"] == ["expert-style"]
    assert client.get(f"{route}/extensions").json()["expert_skills"] == methods
    agent_dirs = sim_router._agent_env(store, agent["agent_id"], "proj-1").root.parent
    previous = set(agent_dirs.iterdir())
    for conflict in (
        {"extensions": {"expert_skills": ["expert-style"], "disabled_skills": ["expert-style"]}},
        {"extensions": {"expert_skills": ["expert-reader"] * 2}},
        {"extensions": {"expert_skills": None}},
        {"extensions": {"expert_skills": methods + ["expert-structure"]}},
        {"private_skills": [{"name": "expert-reader", "content": "同名私有技能"}]},
    ):
        bad = client.post(f"{base}/import", json={"payload": {**exported, **conflict, "name": "配置损坏"}})
        assert bad.status_code == 422, bad.text
        assert len(store.list_agents("proj-1")) == 2
        assert set(agent_dirs.iterdir()) == previous


def test_export_import_of_private_expert_copy_retains_trusted_licenses(monkeypatch, tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from backend.http.routers import simulations as sim_router
    from backend.resource_paths import resource_root

    _configure_provider_store(monkeypatch, tmp_path)
    _, store = _bind_proj1_router(monkeypatch, tmp_path)
    monkeypatch.setattr(sim_router, "_list_installed_plugins_safe", lambda: [])
    app = FastAPI()
    app.include_router(sim_router.simulations_api_router, prefix="/api")
    client = TestClient(app)
    base = "/api/projects/proj-1/simulations/agents"
    agent_id = client.post(base, json={"name": "书评人"}).json()["agent_id"]
    private = sim_router._agent_env(store, agent_id, "proj-1").private_skills_dir
    expected = {}
    for name in ("expert-structure", "expert-character", "expert-world", "expert-style"):
        res = client.post(f"{base}/{agent_id}/skills/{name}/install-private")
        assert res.status_code == 201
        origin = resource_root() / "skills" / name
        expected[name] = {
            file.relative_to(origin).as_posix(): file.read_text(encoding="utf-8")
            for file in [origin / "LICENSE", origin / "references" / "provenance.md", origin / "NOTICE",
                         *origin.glob("references/*-LICENSE.txt")] if file.is_file()
        }
        assert "LICENSE" in expected[name] and "references/provenance.md" in expected[name]
        for rel, text in expected[name].items():
            assert (private / name / rel).read_text(encoding="utf-8") == text
    custom = "只看时间线变动。"
    assert client.put(f"{base}/{agent_id}/skills/expert-plot", json={"content": custom}).status_code == 200
    (private / "expert-world" / "NOTICE").write_text("不能随导出附带的私有文本", encoding="utf-8")
    assert "private_skills" not in client.get(f"{base}/{agent_id}/export").json()
    data = client.get(f"{base}/{agent_id}/export?include_skills=true").json()
    for item in data["private_skills"]:
        if item["name"] in expected:
            assert item["attribution"] == expected[item["name"]]
        else:
            assert item["name"] == "expert-plot" and "attribution" not in item
        item["attribution"] = {"LICENSE": "伪造许可", "../../../overwritten": "禁止写入"}
    restored = client.post(f"{base}/import", json={"payload": {**data, "name": "书评人副本"}})
    assert restored.status_code == 201, restored.text
    copied = sim_router._agent_env(store, restored.json()["agent_id"], "proj-1").private_skills_dir
    assert not (copied.parent.parent / "overwritten").exists()
    for name, files in expected.items():
        for rel, text in files.items():
            assert (copied / name / rel).read_text(encoding="utf-8") == text
    assert not (copied / "expert-plot" / "LICENSE").exists()
    assert (copied / "expert-plot" / "SKILL.md").read_text(encoding="utf-8").strip() == custom


def test_prompt_index_filters_agent_disabled_skills_and_orders_soul_after_core(
    tmp_path: Path,
) -> None:
    from backend.agent_harness import DEFAULT_INSTRUCTIONS, instructions_for
    from backend.agent_skills import SkillRuntime
    from backend.agent_tools import AgentToolContext

    skills_root = tmp_path / ".storyide" / "skills"
    for sname in ("keep-skill", "blocked-skill"):
        d = skills_root / sname
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text(
            f"---\nname: {sname}\ndescription: Desc for {sname}\n---\n# {sname}\n",
            encoding="utf-8",
        )

    runtime = SkillRuntime(tmp_path)
    idx_all = runtime.system_prompt_index(
        disabled_names=frozenset({"blocked-skill"}),
    )
    assert "keep-skill" in idx_all
    assert "blocked-skill" not in idx_all

    idx_selected = runtime.system_prompt_index(
        allowed_names=frozenset({"blocked-skill"}),
    )
    assert "blocked-skill" in idx_selected
    assert "keep-skill" not in idx_selected

    # Precedence: core protocol & authorization rules MUST appear before SOUL.md overlay.
    ctx = AgentToolContext(
        project_id="proj-1",
        session_id="s-1",
        turn_id="t-1",
        run_id="r-1",
        attempt_id="a-1",
        store=SimpleNamespace(),
        notes_root=tmp_path,
        workspace_root=tmp_path,
        authorization_mode="ask",
        context_snapshot={
            "scope": "author",
            "_agent_skills_mode": "all",
            "_agent_disabled_skills": ["blocked-skill"],
        },
    )
    prompt = instructions_for(ctx, agent_overlay="[专属指令 SOUL.md]\n语气冷峻克制。")
    assert DEFAULT_INSTRUCTIONS[:40] in prompt
    assert prompt.index("Instruction precedence:") < prompt.index("[专属指令 SOUL.md]")
    assert prompt.index("[专属指令 SOUL.md]") < prompt.index("Authorization mode:")
    assert "never override" in prompt.lower() or "does not override" in prompt.lower()
    assert "keep-skill" in prompt
    assert "blocked-skill" not in prompt


def test_prompt_preview_api_returns_sections_and_token_estimate(
    monkeypatch, tmp_path: Path
) -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from backend.agent_simulations import SimulationStore
    from backend.http.routers import simulations as sim_router

    _configure_provider_store(monkeypatch, tmp_path)
    story_store, store = _bind_proj1_router(monkeypatch, tmp_path)
    monkeypatch.setattr(sim_router, "_list_installed_plugins_safe", lambda: [])
    monkeypatch.setattr(sim_router, "_list_catalog_skills_for_env", lambda _env: [])

    app = FastAPI()
    app.include_router(sim_router.simulations_api_router, prefix="/api")
    client = TestClient(app)

    client.patch(
        "/api/projects/proj-1/simulations/agents/default",
        json={"name": "沈主笔", "soul_md": "## 职责目标\n写出冷峻克制的权谋场景。"},
    )
    res = client.get("/api/projects/proj-1/simulations/agents/default/prompt-preview")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["agent_id"] == "default"
    assert "沈主笔" in body["agent_overlay"]
    assert "写出冷峻克制的权谋场景" in body["agent_overlay"]
    assert body["full_prompt"].index("Instruction precedence:") < body["full_prompt"].index("写出冷峻克制的权谋场景")
    assert body["full_prompt"].index("写出冷峻克制的权谋场景") < body["full_prompt"].index("Authorization mode:")
    assert body["char_count"] == len(body["full_prompt"])
    assert body["estimated_tokens"] > 0
    assert isinstance(body["sections"], list) and len(body["sections"]) >= 2


def test_actor_invoker_uses_live_agent_name_after_rename(monkeypatch, tmp_path: Path) -> None:
    import asyncio
    from backend.agent_simulations import SimulationStore
    from backend.http.routers import simulations as sim_router
    from backend.story_simulation_rules import SimulationCastMember

    story_store, store = _bind_proj1_router(monkeypatch, tmp_path)
    created = store.create_agent(project_id="proj-1", name="旧名称", role_kind="analyst")
    store.update_agent("proj-1", created["agent_id"], name="新名称")
    monkeypatch.setattr(
        sim_router,
        "resolve_endpoint_for_agent",
        lambda *_a, **_kw: {
            "provider": "openai",
            "model": "gpt-5-mini",
            "base_url": "https://api.openai.com/v1",
            "api_key": "sk-test",
            "timeout_seconds": 30.0,
            "endpoint_kind": "openai-chat-completions",
            "context_window": 128000,
            "max_output_tokens": 1024,
            "reasoning_effort": "none",
            "temperature": None,
            "top_p": None,
            "fallback_used": False,
            "fallback_from": "",
        },
    )

    captured: dict[str, str] = {}

    class _FakeProvider:
        def __init__(self, **_kwargs) -> None:
            pass

        def generate(self, req):
            captured["prompt"] = req.prompt
            return SimpleNamespace(text="收到")

    monkeypatch.setattr(sim_router, "OpenAICompatibleProvider", _FakeProvider)

    stale_member = SimulationCastMember(
        actor_id=created["agent_id"],
        role_kind="analyst",
        name="旧名称",
    )
    invoker = sim_router._default_actor_invoker("proj-1", stale_member)
    asyncio.run(invoker(stale_member, [{"role": "user", "content": "测试"}], {"room_mode": "group_chat", "title": "讨论室"}))

    assert "成员「新名称」" in captured["prompt"]
    assert "当前智能体：新名称" in captured["prompt"]
    assert "旧名称" not in captured["prompt"]


def test_filter_visible_tools_for_agent_narrows_without_escalating() -> None:
    from backend.agent_environment import filter_visible_tools_for_agent

    visible = frozenset({
        "get_current_context",
        "read_chapter",
        "list_story_chapters",
        "list_story_entities",
        "get_story_entity",
        "read_blueprint",
        "stage_blueprint_proposal",
        "write_chapter",
        "write_file",
        "run_bash",
    })
    narrowed = filter_visible_tools_for_agent(
        visible,
        ["read_chapters", "run_bash", "stage_blueprint_proposal"],
        is_default=False,
    )
    assert "read_chapter" in narrowed
    assert "list_story_chapters" in narrowed
    assert "get_current_context" in narrowed
    assert "write_chapter" not in narrowed
    assert "write_file" not in narrowed
    assert "list_story_entities" not in narrowed
    # Never escalate beyond session's visible set
    session_without_bash = visible - {"run_bash"}
    no_escalation = filter_visible_tools_for_agent(
        session_without_bash,
        ["read_chapters", "run_bash"],
        is_default=False,
    )
    assert "run_bash" not in no_escalation
    # Default agent is not narrowed
    assert filter_visible_tools_for_agent(visible, ["read_chapters"], is_default=True) == visible


def test_apply_history_window_keeps_recent_messages_on_safe_boundary() -> None:
    from backend.agent_environment import apply_history_window

    history = [
        {"role": "user", "content": "msg-0"},
        {"role": "assistant", "content": "ans-0"},
        {"role": "user", "content": "msg-1"},
        {"role": "assistant", "content": "ans-1", "tool_calls": [{"id": "c1"}]},
        {"role": "tool", "tool_call_id": "c1", "content": "tool-1"},
        {"role": "assistant", "content": "ans-1-final"},
        {"role": "user", "content": "msg-2"},
        {"role": "assistant", "content": "ans-2"},
    ]
    trimmed = apply_history_window(history, 4)
    # Must never start with an orphaned tool result
    assert trimmed[0]["role"] != "tool"
    assert trimmed[-1]["content"] == "ans-2"
    assert len(trimmed) <= 4
    # Full window leaves history untouched
    assert len(apply_history_window(history, 24)) == len(history)


def test_capabilities_expose_specialist_templates_and_blind_reader_tool(
    monkeypatch, tmp_path: Path
) -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from backend.http.routers import simulations as sim_router

    _configure_provider_store(monkeypatch, tmp_path)
    _bind_proj1_router(monkeypatch, tmp_path)
    monkeypatch.setattr(
        "backend.agent_environment.get_model_settings",
        lambda _store: {"provider": "openai", "model": "gpt-5-mini"},
    )
    monkeypatch.setattr(sim_router, "_list_catalog_skills_for_env", lambda _env: [])
    monkeypatch.setattr(sim_router, "_list_installed_plugins_safe", lambda: [])

    app = FastAPI()
    app.include_router(sim_router.simulations_api_router, prefix="/api")
    client = TestClient(app)

    res = client.get("/api/projects/proj-1/simulations/capabilities")
    assert res.status_code == 200, res.text
    caps = res.json()

    soul_ids = {item["id"] for item in caps["soul_templates"]}
    for expected in ("chapter_planner", "branch_explorer", "blind_reader", "settlement_steward"):
        assert expected in soul_ids

    agent_templates = {item["id"]: item for item in caps["agent_templates"]}
    for expected_id, expected_soul in (
        ("chapter_planner", "chapter_planner"),
        ("branch_explorer", "branch_explorer"),
        ("blind_reader_reviewer", "blind_reader"),
        ("settlement_canon_steward", "settlement_steward"),
    ):
        assert expected_id in agent_templates
        assert agent_templates[expected_id]["soul_template_id"] == expected_soul
        assert agent_templates[expected_id]["soul_template_id"] in soul_ids

    for tpl in caps["agent_templates"]:
        assert tpl["soul_template_id"] in soul_ids

    tool_ids = {item["id"] for item in caps["tools"]}
    assert "blind_reader_review" in tool_ids
    assert "propose_story_changes" in tool_ids
    assert "propose_blueprint_changes" in tool_ids


def test_specialist_capability_bundles_isolate_blind_reader_and_extend_continuity() -> None:
    from backend.agent_environment import filter_visible_tools_for_agent

    visible = frozenset({
        "get_current_context",
        "read_chapter",
        "list_story_chapters",
        "run_blind_reader_review",
        "read_blueprint",
        "stage_blueprint_proposal",
        "list_story_entities",
        "get_story_entity",
        "get_story_graph",
        "search_story",
        "get_story_project",
        "get_story_rules",
        "get_material_schema",
        "get_material_detail",
        "list_story_facts",
        "list_story_threads",
        "read_chapter_settlement",
        "run_chapter_settlement",
        "run_chapter_seam_review",
        "write_chapter",
    })

    blind_tools = filter_visible_tools_for_agent(
        visible,
        ["read_chapters", "blind_reader_review"],
        is_default=False,
    )
    assert "run_blind_reader_review" in blind_tools
    assert "read_chapter" in blind_tools
    for forbidden in (
        "read_blueprint",
        "stage_blueprint_proposal",
        "list_story_entities",
        "get_story_entity",
        "get_story_graph",
        "search_story",
        "get_story_project",
        "get_story_rules",
        "get_material_schema",
        "get_material_detail",
        "list_story_facts",
        "list_story_threads",
        "read_chapter_settlement",
        "run_chapter_settlement",
        "write_chapter",
    ):
        assert forbidden not in blind_tools

    continuity_tools = filter_visible_tools_for_agent(
        visible,
        ["check_continuity"],
        is_default=False,
    )
    assert "read_chapter_settlement" in continuity_tools
    assert "run_chapter_settlement" in continuity_tools
    assert "run_chapter_seam_review" in continuity_tools
