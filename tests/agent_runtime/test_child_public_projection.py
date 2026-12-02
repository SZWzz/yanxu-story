"""RB04：作者侧投影（DTO）的完成度/预算字段与**字段白名单**（AC13 / AC23 / AC24）。

这一组只碰投影函数本身，不起服务：`public_child_run` 是时间线、取消与读全文三个入口共用的
唯一一层作者侧投影，所以「哪些字段出去」在这里判一次就够。

三条判据：

* 完成度 / 停止原因 / 缺项 / 已读证据 / 额度四元组都要在（作者能看到"查到什么、哪些没查、
  为什么停、用了几次"）；
* 旧记录没有这些字段时给 `unknown`，**不**拿旧成功补一个 `complete`；
* 内部身份（spawn / run id / 模型动作）、原始消息帧、私有头与越界正文**一律不出** ——
  哨兵值出现在投影里就是失败。
"""

from __future__ import annotations

from backend.agent_contracts import public_child_run

#: 脱敏哨兵：这些串只允许存在于**内部**记录里，作者侧投影里出现任何一种都算泄漏。
SENTINELS = {
    "spawn_identity": "spawn-SENTINEL-1",
    "run_id": "childrun_SENTINEL_2",
    "parent_run_id": "agentrun_SENTINEL_3",
    "model_action_id": "action-SENTINEL-4",
    "provider_header": "authorization: Bearer sk-SENTINEL-5",
    "raw_frame": '{"role":"system","content":"系统原始帧 SENTINEL-6"}',
    "outside_material": "越界正文 SENTINEL-7（父任务读不到的段落）",
}


def _row(**overrides):
    row = {
        "child_run_id": "child-plain-1",
        "status": "failed",
        "profile": "readonly-analysis",
        "instruction": "核对顾宁的年龄口径",
        "tools": ["get_story_rules", "artifact.read"],
        "material_refs": ["ent-1"],
        "budget_unit": "model_requests",
        "budget_requested": 3.0,
        "budget_reserved": 0.0,  # 终态之后会被释放成 0
        "budget_used": 3.0,
        "error_code": "usage_limit_exceeded",
        "result": {
            "findings": "部分结论：世界规则写「十七岁（入铺第五年）」，「熬过五年」是另一种口径。",
            "sources": ["ent-1"],
            "truncated": False,
            "completion": "partial",
            "stop_reason": "child_request_budget_exhausted",
            "unverified": ["资料读不到：ent-1", "额度内最后一次请求已用于收尾；未覆盖的部分未核"],
            "checked": [
                {"kind": "tool_result", "tool": "get_story_rules", "call_id": "call-1"},
                {"kind": "material", "ref": "ent-1", "version": "rev-3"},
            ],
            "completion_downgrades": ["requested_material_unreadable"],
            "budget": {
                "unit": "model_requests",
                "requested": 3.0,
                "granted": 3.0,
                "charged": 3.0,
                "remaining": 0.0,
                "limited_by_cap": False,
                "finalization_used": True,
            },
        },
        "created_at": "2026-10-19T00:00:00+00:00",
        "updated_at": "2026-10-19T00:01:00+00:00",
    }
    row.update(overrides)
    # 内部字段：投影必须把它们挡住（即使调用方整行传进来）。
    row.update({key: value for key, value in SENTINELS.items() if key not in row})
    row["spawn_identity"] = SENTINELS["spawn_identity"]
    row["run_id"] = SENTINELS["run_id"]
    row["parent_run_id"] = SENTINELS["parent_run_id"]
    row["model_action_id"] = SENTINELS["model_action_id"]
    row["history"] = [{"role": "system", "content": SENTINELS["raw_frame"]}]
    row["checkpoint"] = {"headers": SENTINELS["provider_header"]}
    return row


def test_the_author_projection_carries_completion_gaps_and_the_budget_quadruple():
    projected = public_child_run(_row())

    assert projected["completion"] == "partial"
    assert projected["stop_reason"] == "child_request_budget_exhausted"
    assert projected["unverified"] == [
        "资料读不到：ent-1",
        "额度内最后一次请求已用于收尾；未覆盖的部分未核",
    ]
    assert [item.get("tool") for item in projected["checked"]] == ["get_story_rules", None]
    assert projected["completion_downgrades"] == ["requested_material_unreadable"]
    assert projected["budget"] == {
        "unit": "model_requests",
        "requested": 3.0,
        "granted": 3.0,
        "charged": 3.0,
        "remaining": 0.0,
        "limited_by_cap": False,
        "finalization_used": True,
    }


def test_the_budget_survives_the_release_of_the_reservation():
    """终态之后 `budget_reserved` 被释放成 0：获批值要从结果里持久下来的那一份读。"""

    projected = public_child_run(_row(budget_reserved=0.0, budget_requested=8.0, result={
        "findings": "结论",
        "sources": [],
        "completion": "complete",
        "budget": {
            "unit": "model_requests",
            "requested": 8.0,
            "granted": 4.0,
            "charged": 4.0,
            "remaining": 0.0,
            "limited_by_cap": True,
            "finalization_used": True,
        },
    }))
    assert projected["budget"]["requested"] == 8.0
    assert projected["budget"]["granted"] == 4.0
    assert projected["budget"]["limited_by_cap"] is True


def test_an_old_record_without_the_new_fields_reads_as_unknown_not_complete():
    projected = public_child_run(
        _row(status="succeeded", result={"findings": "旧记录的结论", "sources": ["ent-1"]})
    )
    assert projected["completion"] == "unknown"
    assert projected["unverified"] == []
    assert projected["checked"] == []
    # 额度按列回退（旧行没有结果里的那一份）：requested/granted/charged 三个数都还在。
    assert projected["budget"]["granted"] == 3.0
    assert projected["budget"]["charged"] == 3.0


def test_no_private_identity_or_raw_frame_reaches_the_author_projection():
    projected = public_child_run(_row())
    blob = repr(projected)
    for label, sentinel in SENTINELS.items():
        assert sentinel not in blob, f"{label} 出现在作者侧投影里：{sentinel}"
    for forbidden in ("spawn_identity", "parent_run_id", "model_action_id", "history", "checkpoint"):
        assert forbidden not in projected, f"投影里带着内部字段 {forbidden}"


def test_a_gap_list_is_bounded_and_does_not_copy_raw_text():
    row = _row(result={
        "findings": "结论",
        "sources": [],
        "completion": "partial",
        "unverified": [f"缺项 {index}：" + "字" * 5_000 for index in range(80)],
        "checked": [{"kind": "tool_result", "tool": "t", "original_chars": 89_198} for _ in range(80)],
    })
    projected = public_child_run(row)
    assert len(projected["unverified"]) == 32
    assert all(len(item) <= 400 for item in projected["unverified"])
    assert len(projected["checked"]) == 32
    # 已读证据里没有正文副本，只有身份与长度。
    assert set(projected["checked"][0]) <= {"kind", "tool", "original_chars"}
