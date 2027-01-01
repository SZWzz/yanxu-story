"""AC23：runner 的**有界路由诊断**提取成 helper 之后，形状与去私密性都不许变。

`_routing_trace_record` 是 DTO/事件/暴露清单三者共用的那一份记录：它一旦开始信任语义层的
自由文本字段（作者原话、provider 私有帧、凭据形状），泄漏就会同时出现在浏览器时间线、
诊断报告和持久 manifest 里。这条用例直接给 helper 喂敌意输入，钉住三件事：

* 只保留白名单字段，未知 id / 未知域 / 非法 choice 全被丢掉（不是截断，是拒绝）；
* 记录里不出现作者原话与凭据形状的字面量；
* 顶层键集合稳定（提取改动一旦增删键，这条会红）。
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from backend.agent_runtime.runner import _routing_trace_record
from backend.agent_tool_routing import route_agent_tools
from backend.agent_tools import build_story_tool_registry

_SENTINEL = "作者原话-SENTINEL-绝不出现在诊断里"
_CREDENTIAL = "sk-diagnostic-canary-never-echo-9F31"

_TOP_LEVEL_KEYS = {
    "trace_version",
    "attempt_id",
    "routing_mode",
    "routing_strategy",
    "semantic_strategy",
    "router_backend",
    "policy_version",
    "catalog_version",
    "rule_coverage",
    "semantic_dispatch",
    "discovery",
    "authorization",
    "history_evidence",
    "rule_matches",
    "semantic_decision",
    "final",
    "duration_ms",
    "truncated",
    "omitted_count",
}


def _record(*, trace: dict, snapshot=None) -> dict:
    registry = build_story_tool_registry()
    definitions = registry.visible_definitions()
    decision = route_agent_tools("读一下第三章", definitions, mode="routed")
    return _routing_trace_record(
        context=SimpleNamespace(attempt_id="attempt-trace", authorization_mode="ask", context_snapshot=snapshot or {}),
        decision=decision,
        semantic_outcome=SimpleNamespace(trace=trace),
        semantic_called=True,
        router=SimpleNamespace(),
        routing_mode="routed",
        routing_strategy="hybrid",
        semantic_strategy="decision_first",
        history_evidence=["current_author", "not-a-real-evidence-kind"],
        duration_ms=3,
        catalog_version="capability-catalog-v3",
    )


def test_the_extracted_routing_trace_keeps_its_shape_and_version():
    record = _record(trace={})

    assert record["trace_version"] == 2
    assert set(record) == _TOP_LEVEL_KEYS, sorted(set(record) ^ _TOP_LEVEL_KEYS)
    assert json.loads(json.dumps(record, ensure_ascii=False)) == record
    # 未知的 history 证据种类被丢掉，只留白名单里的那一种。
    assert record["history_evidence"] == ["current_author"]


def test_the_extracted_routing_trace_drops_author_text_and_credentials():
    record = _record(
        trace={
            "status": "ready",
            "choice": _SENTINEL,
            "author_text": _SENTINEL,
            "password": _CREDENTIAL,
            "private_frame": {"raw": _SENTINEL},
            "note": _CREDENTIAL,
        }
    )
    text = json.dumps(record, ensure_ascii=False)

    assert _SENTINEL not in text
    assert _CREDENTIAL not in text
    # 非法 choice 直接归零，而不是原样带出。
    assert record["semantic_decision"]["choice"] == ""


def test_versioned_intent_trace_round_trip_limits_private_input_and_rejects_extra_fields():
    from backend.agent_runtime.tool_exposure import MAX_ROUTING_TRACE_BYTES, _normalize_routing_trace

    snapshot = {"_intent_policy_version": 1, "_intent_source": "author",
                "_creation_guidance": {"phase": "blueprint_review", "draft": _SENTINEL},
                "query": _CREDENTIAL}
    record = _record(trace={"intent": _SENTINEL}, snapshot=snapshot)
    assert record["trace_version"] == 3
    assert record["intent"] == {"version": 1, "source": "author", "phase": "blueprint_review", "constraints": []}
    record["rule_matches"] = [dict(record["rule_matches"][0], rule_id="r" * 150) for _ in range(128)]
    stored = _normalize_routing_trace(record, truncate=True)
    assert stored["truncated"] and stored["omitted_count"] == 128 - len(stored["rule_matches"])
    encoded = json.dumps(stored, ensure_ascii=False, separators=(",", ":"))
    assert len(encoded.encode()) <= MAX_ROUTING_TRACE_BYTES
    assert _SENTINEL not in encoded and _CREDENTIAL not in encoded
    assert _normalize_routing_trace(stored, truncate=False) == stored
    for field, value in (("source", _SENTINEL), ("phase", _SENTINEL), ("version", True),
                         ("constraints", [_CREDENTIAL]), ("answer", _SENTINEL)):
        with pytest.raises(ValueError, match="routing_trace.intent"):
            _normalize_routing_trace({**stored, "intent": {**stored["intent"], field: value}}, truncate=False)
    hostile = _record(trace={}, snapshot={**snapshot, "_intent_source": _CREDENTIAL,
                                          "_creation_guidance": {"phase": _SENTINEL}})
    assert hostile["intent"]["source"] == "unknown" and hostile["intent"]["phase"] == "unknown"


def test_the_extracted_routing_trace_refuses_ids_and_domains_it_did_not_catalog():
    record = _record(
        trace={
            "object_domains": ["story.chapter.canon", "author-private-domain"],
            "candidate_profile_ids": ["chapter_read", "not_a_real_profile"],
            "accepted_profile_ids": ["not_a_real_profile"],
            "probabilities": [["not_a_real_profile", 0.9], ["chapter_read", 0.95]],
            "confidence": 0.9,
            "confidence_threshold": 0.65,
            "margin_threshold": 0.15,
            "observed_margin": 0.5,
            "result_source": "model",
            "request_sent": True,
            "request_status": "sent",
            "candidate_count": 2,
        }
    )
    semantic = record["semantic_decision"]

    assert "not_a_real_profile" not in semantic["candidate_profile_ids"]
    assert "not_a_real_profile" not in semantic["accepted_profile_ids"]
    assert "author-private-domain" not in semantic["object_domains"]
    assert all(entry[0] != "not_a_real_profile" for entry in semantic["probabilities"])
    # 数值只在合法区间里留：超界的 null 化，不是原样带出。
    assert semantic["confidence"] == 0.9
    assert semantic["observed_margin"] == 0.5


def test_the_extracted_routing_trace_coerces_out_of_range_numbers_to_none():
    record = _record(
        trace={
            "confidence": 7.5,
            "observed_margin": -9,
            "candidate_count": -3,
            "request_bytes": "很大",
        }
    )
    semantic = record["semantic_decision"]

    assert semantic["confidence"] is None
    assert semantic["observed_margin"] is None
    assert semantic["candidate_budget"]["request_bytes"] is None
