from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock

import pytest

from backend.ai import (
    FakeProvider,
    InvalidModelOutput,
    ModelRequest,
    ModelResult,
    ProviderUnavailable,
    StoryTaskContract,
    assert_story_model_settings_snapshot_current,
    get_model_settings,
    get_model_settings_snapshot,
    update_model_settings,
    validate_story_output,
)
from backend.story_jobs import DurableJobService, JobError
from backend.story_job_worker import StoryJobWorker
from backend.context_builder import build_context
from backend.story_rag import (
    get_agentic_rag_settings,
    lexical_search,
    retrieve_story_context,
    update_agentic_rag_settings,
    update_rag_settings,
)
from backend.story_state import StoryStateStore


def test_provider_contract_validates_json_and_keeps_settings_redacted(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    public = update_model_settings(
        store,
        provider="fake",
        base_url="https://provider.example/v1",
        model="story-test",
        api_key="never-write-this-secret",
    )

    assert public["provider"] == "fake"
    assert public["has_api_key"] is True
    assert "never-write-this-secret" not in str(public)
    assert "never-write-this-secret" not in store.db_path.read_text(encoding="utf-8", errors="ignore")

    request = ModelRequest(
        task="direction",
        prompt="请给出一个方向。",
        output_mode="json",
        project_id="alpha",
        input_fingerprint="input-1",
    )
    result = FakeProvider('{"direction":"让灯塔成为冲突中心"}').generate(request)
    assert result.status == "succeeded"
    assert result.output["direction"] == "让灯塔成为冲突中心"
    assert get_model_settings(store)["model"] == "story-test"
    assert get_model_settings(StoryStateStore(tmp_path, project_id="beta"))["model"] == "story-test"

    with pytest.raises(InvalidModelOutput):
        FakeProvider("不是 JSON").generate(request)
    with pytest.raises(ProviderUnavailable):
        ModelRequest.offline(request).generate()


def test_story_output_contract_rejects_fields_outside_the_fixed_task_shape():
    contract = StoryTaskContract(
        task="direction",
        project_id="alpha",
        input_fingerprint="input-1",
        prompt="请给出一个方向。",
    )

    with pytest.raises(InvalidModelOutput, match="unsupported fields"):
        validate_story_output(
            contract,
            {"direction": "让灯塔成为冲突中心", "format_override": "freeform"},
        )


def test_story_output_contract_rejects_blank_required_text():
    contract = StoryTaskContract(
        task="direction",
        project_id="alpha",
        input_fingerprint="input-1",
        prompt="请给出一个方向。",
    )

    with pytest.raises(InvalidModelOutput, match="non-empty string"):
        validate_story_output(contract, {"direction": "  \n"})


def test_story_output_contract_rejects_non_object_setting_candidates():
    contract = StoryTaskContract(
        task="setting",
        project_id="alpha",
        input_fingerprint="input-1",
        prompt="提出设定候选。",
    )

    with pytest.raises(InvalidModelOutput, match="candidate.*object"):
        validate_story_output(contract, {"candidates": ["not an object"]})


def test_story_output_contract_rejects_unknown_fields_inside_setting_payloads():
    contract = StoryTaskContract(
        task="setting",
        project_id="alpha",
        input_fingerprint="input-1",
        prompt="提出设定候选。",
    )

    with pytest.raises(InvalidModelOutput, match="unsupported fields"):
        validate_story_output(
            contract,
            {
                "candidates": [
                    {
                        "kind": "entity",
                        "payload": {
                            "kind": "character",
                            "name": "顾宁",
                            "unrecognized_field": "must not be silently dropped",
                        },
                    }
                ]
            },
        )


def test_story_output_contract_rejects_malformed_review_findings():
    contract = StoryTaskContract(
        task="review",
        project_id="alpha",
        input_fingerprint="input-1",
        prompt="给出审稿发现。",
    )

    with pytest.raises(InvalidModelOutput, match="finding.*object"):
        validate_story_output(contract, {"findings": ["not an object"], "goal_results": []})


def test_review_output_protocol_requires_chapter_goal_results():
    from backend.ai import story_task_output_protocol

    contract = StoryTaskContract(
        task="review",
        project_id="alpha",
        input_fingerprint="input-1",
        prompt="审阅章节目标。",
    )
    protocol = story_task_output_protocol("review")

    assert protocol["version"] == 3
    assert protocol["required_fields"] == ["findings", "goal_results"]
    with pytest.raises(InvalidModelOutput, match="goal_results"):
        validate_story_output(contract, {"findings": []})


@pytest.mark.parametrize(
    ("result", "message"),
    [
        (
            {"goal_id": "g1", "status": "ready", "reason": "ready is not a report state", "evidence": []},
            "status is unsupported",
        ),
        (
            {"goal_id": "g1", "status": "unknown", "reason": "not enough evidence", "evidence": [], "extra": True},
            "unsupported fields",
        ),
        (
            {
                "goal_id": "g1",
                "status": "completed",
                "reason": "quoted",
                "evidence": [{"quote": "line", "start": 0, "end": 4}],
            },
            "revision_id",
        ),
    ],
)
def test_review_output_contract_rejects_malformed_goal_results(result, message):
    contract = StoryTaskContract(
        task="review",
        project_id="alpha",
        input_fingerprint="input-1",
        prompt="审阅章节目标。",
    )

    with pytest.raises(InvalidModelOutput, match=message):
        validate_story_output(contract, {"findings": [], "goal_results": [result]})


def test_model_catalog_metadata_refresh_does_not_advance_settings_epoch(tmp_path, monkeypatch):
    from backend import ai
    from backend import provider_credentials, provider_openai  # patch the owners, not the facade

    model = "story-catalog-metadata-test"
    store = StoryStateStore(tmp_path, project_id="alpha")
    monkeypatch.setattr(provider_credentials, "get_provider_profile", lambda _provider: {})
    monkeypatch.setattr(provider_credentials, "set_provider_profile", lambda *_args, **_kwargs: None)
    update_model_settings(
        store,
        provider="openai",
        base_url="https://api.openai.com/v1",
        model=model,
    )

    class CatalogProvider:
        def __init__(self, **_kwargs):
            pass

        def list_model_details(self, **_kwargs):
            return [
                {
                    "id": model,
                    "metadata": {"context_window": 32_000, "max_output_tokens": 4_000},
                }
            ]

    monkeypatch.setattr(provider_openai, "OpenAICompatibleProvider", CatalogProvider)
    before = ai.get_model_settings_epoch(store)

    result = ai.list_provider_models(store, project_id="alpha")
    after = ai.get_model_settings_epoch(store)

    assert result["status"] == "succeeded"
    assert after["settings_updated_at"] == before["settings_updated_at"]


def test_story_settings_snapshot_credential_epoch_survives_process_cache_reset(tmp_path, monkeypatch):
    from backend import ai
    from backend.provider_credentials import set_provider_api_key

    store = StoryStateStore(tmp_path, project_id="alpha")
    update_model_settings(
        store,
        provider="fake",
        model="story-credential-epoch-test",
        api_key="first-credential",
    )
    snapshot = get_model_settings_snapshot(store)
    assert snapshot["secret_version"] > 0

    # A server restart discards this volatile cache. The credential registry is
    # the durable version owner, so the queued snapshot must still match.
    monkeypatch.setattr(ai, "_SECRET_VERSIONS", {}, raising=False)
    assert_story_model_settings_snapshot_current(store, snapshot)

    # Direct credential rotation also advances the durable version even when
    # story_model_settings.updated_at remains unchanged.
    set_provider_api_key("fake", "rotated-credential")
    with pytest.raises(ProviderUnavailable, match="credentials changed"):
        assert_story_model_settings_snapshot_current(store, snapshot)


def test_story_snapshot_ignores_context_metadata_source_label_changes(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    update_model_settings(
        store,
        provider="fake",
        model="story-context-source-test",
        context_window_override=16_000,
    )
    snapshot = get_model_settings_snapshot(store)
    assert snapshot["context_limits_persisted"] is True

    with store._connect() as connection:
        connection.execute(
            "UPDATE story_model_settings SET context_window_source = ? WHERE project_id = ?",
            ("catalog-label-refresh", "__global__"),
        )

    assert_story_model_settings_snapshot_current(store, snapshot)


def test_story_snapshot_detects_environment_credential_rotation_without_storing_key(tmp_path, monkeypatch):
    store = StoryStateStore(tmp_path, project_id="alpha")
    monkeypatch.setenv("STORYIDE_FAKE_API_KEY", "first-environment-credential")
    update_model_settings(store, provider="fake", model="story-env-credential-test")
    snapshot = get_model_settings_snapshot(store)

    assert snapshot["secret_storage"] == "environment"
    assert snapshot["secret_fingerprint"]
    assert "first-environment-credential" not in str(snapshot)

    monkeypatch.setenv("STORYIDE_FAKE_API_KEY", "rotated-environment-credential")
    with pytest.raises(ProviderUnavailable, match="credentials changed"):
        assert_story_model_settings_snapshot_current(store, snapshot)


def test_story_snapshot_checks_only_limits_that_were_persisted(tmp_path, monkeypatch):
    from backend import ai
    from backend.provider_credentials import get_provider_profile, set_provider_profile

    store = StoryStateStore(tmp_path, project_id="alpha")
    update_model_settings(store, provider="fake", model="story-partial-context-limits")
    cache_key = (ai._settings_key(store), "fake", "story-partial-context-limits")
    monkeypatch.setitem(
        ai._MODEL_METADATA,
        cache_key,
        {
            "context_window": 16_000,
            "max_output_tokens": 2_000,
            "context_window_source": "models.dev",
            "metadata_source": "models.dev",
        },
    )
    profile = get_provider_profile("fake")
    profile.update({"context_window": None, "max_output_tokens": 777})
    set_provider_profile("fake", profile)

    snapshot = get_model_settings_snapshot(store)
    assert snapshot["context_window"] == 16_000
    assert snapshot["max_output_tokens"] == 2_000
    assert snapshot["durable_context_window"] is None
    assert snapshot["durable_max_output_tokens"] == 777

    monkeypatch.delitem(ai._MODEL_METADATA, cache_key)
    assert_story_model_settings_snapshot_current(store, snapshot)


def test_durable_jobs_are_idempotent_project_scoped_and_replayable(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    jobs = DurableJobService(store)
    first = jobs.enqueue(
        task="story.direction",
        input={"chapter_id": "chapter-1", "prompt": "方向"},
        idempotency_key="direction:chapter-1:1",
        input_fingerprint="fp-1",
    )
    same = jobs.enqueue(
        task="story.direction",
        input={"chapter_id": "chapter-1", "prompt": "方向"},
        idempotency_key="direction:chapter-1:1",
        input_fingerprint="fp-1",
    )
    assert same["id"] == first["id"]
    assert first["status"] == "queued"

    running, lease = jobs.claim(worker_id="worker-a")
    assert running["status"] == "running"
    assert jobs.heartbeat(running["id"], lease) is True
    completed = jobs.finish(
        running["id"],
        lease,
        result={"direction": "保留悬念"},
    )
    assert completed["status"] == "succeeded"
    assert [event["event_type"] for event in jobs.events(first["id"])] == [
        "queued",
        "running",
        "succeeded",
    ]

    failed = jobs.enqueue(
        task="story.review",
        input={"chapter_id": "chapter-1"},
        idempotency_key="review:chapter-1:1",
    )
    running_failed, failed_lease = jobs.claim(worker_id="worker-a")
    assert running_failed["id"] == failed["id"]
    jobs.finish(failed["id"], failed_lease, error={"code": "timeout"})
    retried = jobs.retry(failed["id"], idempotency_key="review:chapter-1:2")
    assert retried["status"] == "queued"
    assert retried["attempt"] == 2
    assert jobs.get(retried["id"])["attempt"] == 2

    unknown, unknown_lease = jobs.claim(worker_id="worker-a")
    assert unknown["id"] == retried["id"]
    jobs.recover_expired(now="9999-01-01T00:00:00+00:00")
    assert jobs.get(unknown["id"])["status"] == "outcome_unknown"
    with pytest.raises(JobError, match="outcome_unknown"):
        jobs.retry(unknown["id"], idempotency_key="review:chapter-1:3")

    beta = DurableJobService(StoryStateStore(tmp_path, project_id="beta"))
    assert beta.get(first["id"]) is None


def test_cjk_lexical_rag_is_available_without_a_provider(tmp_path):
    notes = tmp_path / "notes"
    (notes / "chapters").mkdir(parents=True)
    (notes / "chapters" / "opening.md").write_text(
        "顾宁在灯塔查看潮汐表。",
        encoding="utf-8",
    )
    (notes / "chapters" / "other.md").write_text("没有相关内容。", encoding="utf-8")
    store = StoryStateStore(tmp_path, project_id="alpha")
    update_rag_settings(store, retrieval_mode="lexical")

    results = lexical_search(notes, "潮汐表")
    assert results[0]["path"] == "chapters/opening.md"
    assert results[0]["score"] > 0

    context = retrieve_story_context(notes, store, "灯塔")
    assert context["provider_status"] == "offline"
    assert context["project_id"] == "alpha"
    assert context["results"][0]["path"] == "chapters/opening.md"


def test_lexical_evidence_keeps_neighboring_paragraphs_and_exact_source_offsets(tmp_path):
    notes = tmp_path / "notes"
    notes.mkdir()
    content = "\n\n".join(
        [
            "交接前，值守人一直把潮汐表锁在灯塔柜中。" * 3,
            "顾宁接过潮汐表，但她没有把它交给陆大有。" * 2,
            "交接之后，账房立即登记了封存时间。" * 3,
            "远处的海雾散去，码头恢复平静。" * 3,
        ]
    )
    (notes / "handoff.md").write_text(content, encoding="utf-8")

    result = lexical_search(notes, "顾宁")[0]

    assert "交接前，值守人一直把潮汐表锁在灯塔柜中。" in result["snippet"]
    assert "但她没有把它交给陆大有。" in result["snippet"]
    assert "交接之后，账房立即登记了封存时间。" in result["snippet"]
    assert "\n\n" in result["snippet"], "段落边界不能压成空格"
    start, end = result["snippet_start"], result["snippet_end"]
    assert content[start:end] == result["snippet"]
    assert "远处的海雾散去" not in result["snippet"], "检索窗口只需保留命中段及必要邻段"


def test_hybrid_rag_fuses_local_dense_graph_and_backlinks_with_local_reranking(tmp_path):
    notes = tmp_path / "notes"
    (notes / "chapters").mkdir(parents=True)
    (notes / "设定").mkdir(parents=True)
    (notes / "chapters" / "opening.md").write_text(
        "顾宁回到旧港。\n\n[[设定/灯塔.md]]",
        encoding="utf-8",
    )
    (notes / "设定" / "灯塔.md").write_text(
        "灯塔规则：潮汐改变时，灯火必须熄灭。",
        encoding="utf-8",
    )
    store = StoryStateStore(tmp_path, project_id="alpha")
    entity = store.create_entity(kind="character", name="顾宁", summary="守灯人")
    store.create_chapter(note_path="chapters/opening.md", title="开场", pov_entity_id=entity["id"])

    context = retrieve_story_context(notes, store, "灯塔")

    assert context["retrieval_mode"] == "hybrid"
    assert context["reranker"]["provider"] == "builtin-local"
    assert context["reranker"]["status"] == "succeeded"
    assert context["index"]["chunk_count"] >= 2
    assert any(item["path"] == "设定/灯塔.md" for item in context["results"])
    assert any(
        item["path"] == "chapters/opening.md" and "backlink" in item["channels"]
        for item in context["results"]
    )
    assert any(item["type"] == "entity" and item["label"] == "顾宁" for item in context["graph_results"])


def test_the_local_dense_arm_treats_zero_overlap_as_no_signal(tmp_path):
    """本地词袋那一臂不许给"一个字都不重合"的稿子发一张 0.5 的入场券（OPEN-017 的裁定 DEC-012）。

    分数原来是 `(余弦 + 1) / 2` ⇒ 零重叠的余弦是 0，底分就是 0.5，任何查询都能带出接近 `limit` 篇 ——
    2026-09-27 实测过：把一份笔记改成与"灯塔"一字不重合之后 `trace.dense.result_count` 仍是 2。
    后果不是分数难看，是**交给模型的参考资料可以毫不相关**，而那一句是 §5.2 的契约。
    远端语义向量这一臂**不在这里改**：字面不重合而语义相近是正当情形，要不要 `min_similarity` 得作者给数。
    """
    notes = tmp_path / "notes"
    (notes / "chapters").mkdir(parents=True)
    (notes / "chapters" / "relevant.md").write_text("灯塔规则：潮汐改变时，灯火必须熄灭。", encoding="utf-8")
    (notes / "chapters" / "unrelated.md").write_text("盐帮在栈桥边点了三次卯，没人提账。", encoding="utf-8")
    store = StoryStateStore(tmp_path, project_id="alpha")
    context = retrieve_story_context(notes, store, "灯塔规则")

    paths = {str(item.get("path") or "") for item in context["results"]}
    assert "chapters/relevant.md" in paths, f"该召回的那篇也没了：{sorted(paths)}"
    assert (context.get("trace") or {}).get("dense", {}).get("result_count") == 1, context.get("trace")
    # 反空读数：`trace.dense` 只有条数没有清单，所以"是哪一篇被挡在门外"要问结果项自己的通道。
    # （第一版我拿 `trace.dense.results` 去比，那一格压根不存在 ⇒ "不含"永远成立，等于什么都没断言。）
    unrelated = next(
        (item for item in context["results"] if str(item.get("path") or "") == "chapters/unrelated.md"), None
    )
    assert unrelated is None or "dense" not in (unrelated.get("channels") or []), (
        f"零重叠的那篇从 dense 那一臂被当成材料交了：{unrelated}"
    )


def test_hybrid_rag_can_use_cloud_reranker_contract_without_persisting_key(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    from backend.story_rag import get_reranker_settings, update_reranker_settings

    configured = update_reranker_settings(
        store,
        provider="openai-compatible",
        base_url="https://rerank.example/v1",
        model="rerank-v1",
        api_key="rerank-secret",
    )
    assert configured["provider"] == "openai-compatible"
    assert configured["runtime"] == "remote"
    assert configured["has_api_key"] is True
    assert "rerank-secret" not in str(configured)
    persisted = get_reranker_settings(store)
    assert persisted["base_url"] == "https://rerank.example/v1"
    assert persisted["model"] == "rerank-v1"
    assert persisted["has_api_key"] is True


def test_context_fingerprint_changes_when_a_selected_source_changes(tmp_path):
    notes = tmp_path / "notes"
    notes.mkdir()
    source = notes / "灯塔规则.md"
    source.write_text("灯塔规则：潮汐改变时必须熄灭灯火。", encoding="utf-8")
    store = StoryStateStore(tmp_path, project_id="alpha")

    before = build_context(
        notes,
        store,
        scene="outline_direction",
        query="灯塔规则",
        max_chars=12_000,
        scope="project",
    )
    source.write_text("灯塔规则：潮汐改变时必须点亮灯火。", encoding="utf-8")

    after = build_context(
        notes,
        store,
        scene="outline_direction",
        query="灯塔规则",
        max_chars=12_000,
        scope="project",
    )

    assert before["fingerprint"] != after["fingerprint"]
    assert before["manifest"][0]["content_fingerprint"] != after["manifest"][0]["content_fingerprint"]


def test_context_builder_honors_token_budget_in_addition_to_legacy_char_budget(tmp_path):
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "资料.md").write_text("灯塔 " + "潮汐规则与守灯人记录。" * 80, encoding="utf-8")
    store = StoryStateStore(tmp_path, project_id="alpha")

    result = build_context(
        notes,
        store,
        scene="outline_direction",
        query="灯塔",
        max_chars=12_000,
        max_tokens=256,
        scope="project",
    )

    assert result["budget"]["max_tokens"] == 256
    assert result["budget"]["used_tokens"] <= 256
    assert result["budget"]["used_chars"] <= 12_000


def test_agentic_rag_provider_settings_are_separate_from_main_agent(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    update_model_settings(
        store,
        provider="opencode-go",
        model="deepseek-v4-flash",
        api_key="main-agent-secret",
    )

    configured = update_agentic_rag_settings(
        store,
        provider="openai",
        base_url="https://rag.example/v1",
        model="gpt-5-mini",
        timeout_seconds=12,
        context_window_override=32768,
        api_key="rag-agent-secret",
    )

    assert configured["provider"] == "openai"
    assert configured["model"] == "gpt-5-mini"
    assert configured["context_window"] == 32768
    assert configured["context_window_source"] == "manual"
    assert configured["has_api_key"] is True
    assert configured["provider_credentials"]["openai"]["has_api_key"] is True
    assert configured["provider_credentials"]["opencode-go"]["has_api_key"] is True
    assert "rag-agent-secret" not in str(configured)
    assert get_agentic_rag_settings(store)["base_url"] == "https://rag.example/v1"
    assert get_model_settings(store)["provider"] == "opencode-go"

    assert "rag-agent-secret" not in store.db_path.read_text(encoding="utf-8", errors="ignore")


def test_agentic_rag_settings_add_reasoning_default_to_an_existing_table(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    with store._connect() as connection:
        connection.execute(
            """
            CREATE TABLE story_agentic_rag_settings (
                scope_id TEXT PRIMARY KEY,
                enabled INTEGER NOT NULL DEFAULT 0,
                provider TEXT NOT NULL DEFAULT 'offline',
                base_url TEXT NOT NULL DEFAULT '',
                model TEXT NOT NULL DEFAULT '',
                timeout_seconds REAL NOT NULL DEFAULT 15,
                context_window INTEGER,
                max_output_tokens INTEGER,
                context_window_source TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """INSERT INTO story_agentic_rag_settings
               (scope_id, enabled, provider, base_url, model, timeout_seconds, updated_at)
               VALUES ('__global__', 1, 'glm', 'https://open.bigmodel.cn/api/paas/v4',
                       'glm-4.7-flash', 15, 'before-migration')"""
        )

    configured = get_agentic_rag_settings(store)

    assert configured["enabled"] is True
    assert configured["model"] == "glm-4.7-flash"
    assert configured["reasoning_effort"] == "none"
    assert {option["value"] for option in configured["reasoning_effort_options"]} == {"none", "enabled"}


def test_agentic_rag_accepts_command_code_alias_and_uses_shared_provider_profile(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")

    configured = update_agentic_rag_settings(
        store,
        provider="commandcode",
        api_key="command-code-rag-secret",
    )

    assert configured["provider"] == "command-code"
    assert configured["base_url"] == "https://api.commandcode.ai/provider/v1"
    assert configured["model"] == "deepseek/deepseek-v4-flash"
    assert configured["has_api_key"] is True
    assert configured["provider_credentials"]["command-code"]["has_api_key"] is True
    assert "command-code-rag-secret" not in str(configured)


def test_enabled_agentic_rag_uses_command_code_model_endpoint_contract(tmp_path, monkeypatch):
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "世界.md").write_text("灯塔规则：潮汐改变时必须熄灭灯火。", encoding="utf-8")
    store = StoryStateStore(tmp_path, project_id="alpha")
    update_agentic_rag_settings(
        store,
        enabled=True,
        provider="commandcode",
        api_key="command-code-rag-secret",
    )

    calls = {}

    class StubProvider:
        name = "command-code"

        def __init__(self, **kwargs):
            calls["provider_init"] = kwargs

        def generate(self, request):
            calls["request"] = request
            return ModelResult(
                status="succeeded",
                text='{"queries":["灯塔规则"]}',
                output={"queries": ["灯塔规则"]},
                provider="command-code",
                model="deepseek/deepseek-v4-flash",
                project_id=request.project_id,
                input_fingerprint=request.input_fingerprint,
            )

    monkeypatch.setattr("backend.ai.OpenAICompatibleProvider", StubProvider)
    result = retrieve_story_context(notes, store, "顾宁", limit=20)

    trace = result["trace"]["agentic_rag"]
    assert trace["status"] == "succeeded"
    assert trace["queries"] == ["灯塔规则"]
    assert calls["provider_init"]["provider_name"] == "command-code"
    assert calls["provider_init"]["base_url"] == "https://api.commandcode.ai/provider/v1"
    assert calls["provider_init"]["model"] == "deepseek/deepseek-v4-flash"
    assert calls["provider_init"]["api_key"] == "command-code-rag-secret"
    builder = calls["provider_init"]["header_builder"]
    assert callable(builder)
    planned_headers = builder(calls["request"])
    assert planned_headers["CommandCode-Session-Id"]
    assert calls["request"].task == "story.agentic_rag.query_plan"


def test_enabled_agentic_rag_uses_its_role_provider_for_bounded_query_planning(tmp_path, monkeypatch):
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "人物.md").write_text("顾宁在旧港守夜。", encoding="utf-8")
    (notes / "世界.md").write_text("灯塔规则：潮汐改变时必须熄灭灯火。", encoding="utf-8")
    store = StoryStateStore(tmp_path, project_id="alpha")
    update_model_settings(
        store,
        provider="opencode-go",
        model="deepseek-v4-flash",
        api_key="main-agent-secret",
    )
    update_agentic_rag_settings(
        store,
        enabled=True,
        provider="openai",
        base_url="https://rag.example/v1",
        model="rag-cheap-model",
        context_window_override=8192,
        max_output_tokens=512,
        api_key="rag-agent-secret",
    )

    calls = {}

    class StubProvider:
        name = "openai"

        def __init__(self, **kwargs):
            calls["provider_init"] = kwargs

        def generate(self, request):
            calls["request"] = request
            return ModelResult(
                status="succeeded",
                text='{"queries":["灯塔规则"]}',
                output={"queries": ["灯塔规则"]},
                provider="openai",
                model="rag-cheap-model",
                project_id=request.project_id,
                input_fingerprint=request.input_fingerprint,
            )

    monkeypatch.setattr("backend.ai.OpenAICompatibleProvider", StubProvider)
    result = retrieve_story_context(notes, store, "顾宁", limit=20)

    trace = result["trace"]["agentic_rag"]
    assert trace["status"] == "succeeded"
    assert trace["queries"] == ["灯塔规则"]
    assert calls["provider_init"]["model"] == "rag-cheap-model"
    assert calls["provider_init"]["context_window"] == 8192
    assert calls["request"].task == "story.agentic_rag.query_plan"
    assert calls["request"].max_tokens == 512
    assert any(item["path"] == "世界.md" for item in result["results"])
    assert get_model_settings(store)["provider"] == "opencode-go"


def test_enabled_agentic_rag_sends_glm_binary_thinking_mode_from_its_own_settings(tmp_path, monkeypatch):
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "世界.md").write_text("潮汐改变时必须熄灭灯火。", encoding="utf-8")
    store = StoryStateStore(tmp_path, project_id="alpha")
    configured = update_agentic_rag_settings(
        store,
        enabled=True,
        provider="glm",
        base_url="https://open.bigmodel.cn/api/paas/v4",
        model="glm-4.7-flash",
        reasoning_effort="enabled",
        api_key="glm-agentic-secret",
    )
    assert configured["reasoning_effort"] == "enabled"

    calls = {}

    class StubProvider:
        name = "glm"

        def __init__(self, **kwargs):
            calls["provider_init"] = kwargs

        def generate(self, request):
            calls["request"] = request
            return ModelResult(
                status="succeeded",
                text='{"queries": []}',
                output={"queries": []},
                provider="glm",
                model="glm-4.7-flash",
                project_id=request.project_id,
                input_fingerprint=request.input_fingerprint,
            )

    monkeypatch.setattr("backend.ai.OpenAICompatibleProvider", StubProvider)
    result = retrieve_story_context(notes, store, "潮汐灯火", limit=20)

    assert result["trace"]["agentic_rag"]["status"] == "succeeded"
    assert calls["request"].metadata["reasoning_effort"] == "enabled"


def test_agentic_glm_47_flash_planner_serializes_concurrent_requests(tmp_path, monkeypatch):
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "世界.md").write_text("潮汐改变时必须熄灭灯火。", encoding="utf-8")
    store = StoryStateStore(tmp_path, project_id="alpha")
    update_agentic_rag_settings(
        store,
        enabled=True,
        provider="glm",
        base_url="https://open.bigmodel.cn/api/paas/v4",
        model="glm-4.7-flash",
        api_key="glm-agentic-secret",
    )

    first_entered = Event()
    second_started = Event()
    release_first = Event()
    active_lock = Lock()
    active_calls = 0
    max_active_calls = 0
    overlapping_call = Event()

    class StubProvider:
        name = "glm"

        def __init__(self, **kwargs):
            del kwargs

        def generate(self, request):
            nonlocal active_calls, max_active_calls
            with active_lock:
                active_calls += 1
                max_active_calls = max(max_active_calls, active_calls)
                if active_calls > 1:
                    overlapping_call.set()
                else:
                    first_entered.set()
            release_first.wait(timeout=2)
            with active_lock:
                active_calls -= 1
            return ModelResult(
                status="succeeded",
                text='{"queries": []}',
                output={"queries": []},
                provider="glm",
                model="glm-4.7-flash",
                project_id=request.project_id,
                input_fingerprint=request.input_fingerprint,
            )

    monkeypatch.setattr("backend.ai.OpenAICompatibleProvider", StubProvider)

    def retrieve(second: bool = False):
        if second:
            second_started.set()
        return retrieve_story_context(notes, store, "潮汐灯火", limit=20)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(retrieve)
        assert first_entered.wait(timeout=2)
        second = pool.submit(retrieve, True)
        try:
            assert second_started.wait(timeout=2)
            assert not overlapping_call.wait(timeout=0.1)
        finally:
            release_first.set()
        assert first.result(timeout=2)["trace"]["agentic_rag"]["status"] == "succeeded"
        assert second.result(timeout=2)["trace"]["agentic_rag"]["status"] == "succeeded"

    assert max_active_calls == 1


def test_agentic_rag_rejects_non_object_query_plans_and_keeps_deterministic_results(tmp_path, monkeypatch):
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "人物.md").write_text("顾宁在旧港守夜。", encoding="utf-8")
    store = StoryStateStore(tmp_path, project_id="alpha")
    update_agentic_rag_settings(
        store,
        enabled=True,
        provider="openai",
        base_url="https://rag.example/v1",
        model="rag-cheap-model",
        api_key="rag-agent-secret",
    )

    class StubProvider:
        name = "openai"

        def __init__(self, **kwargs):
            del kwargs

        def generate(self, request):
            return ModelResult(
                status="succeeded",
                text='["这不是合法的查询计划对象"]',
                output=["这不是合法的查询计划对象"],
                provider="openai",
                model="rag-cheap-model",
                project_id=request.project_id,
                input_fingerprint=request.input_fingerprint,
            )

    monkeypatch.setattr("backend.ai.OpenAICompatibleProvider", StubProvider)
    result = retrieve_story_context(notes, store, "顾宁", limit=20)

    trace = result["trace"]["agentic_rag"]
    assert trace["status"] == "invalid_output"
    assert trace["code"] == "invalid_query_plan"
    assert trace["fallback"] is True
    assert any(item["path"] == "人物.md" for item in result["results"])


def test_story_job_worker_records_provider_outcomes_without_mutating_story_state(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    entity = store.create_entity(kind="character", name="顾宁")
    chapter = store.create_chapter(note_path="第一章.md", title="第一章")
    jobs = DurableJobService(store)
    job = jobs.enqueue(
        task="story.direction",
        input={"prompt": "请给出方向", "output_mode": "json"},
        idempotency_key="worker-offline-1",
        chapter_id=chapter["id"],
        chapter_revision_id=chapter["current_revision_id"],
    )

    result = StoryJobWorker(store, worker_id="test-worker").run_once(job["id"])
    assert result["status"] == "failed"
    assert result["error"]["code"] == "provider_unavailable"
    assert store.get_entity(entity["id"])["name"] == "顾宁"
    assert store.list_facts() == []
