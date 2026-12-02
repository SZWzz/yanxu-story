"""Plan 控制变化必须唤醒 SSE，不能只写库（2026-11-26）。

`plan-stream-recovery.spec.ts` 一直失败：批准 API 返回 200、服务端事实是「已批准」，
但界面停在「待你确认」。根因是两层：

1. `AgentPlanService._notify` 只把 `plan_changed` 写进事件表，**不唤醒** SSE 连接。
2. `events_stream` 的 heartbeat 间隔是 15s —— 于是界面最长要等 15s 才重读，
   而那条 spec 正好等 15s，卡在边界上。

修法是 `_notify` 写库成功后调 `_wake_stream`（best-effort，拿不到 fanout 就退回 heartbeat）。

这一文件守的是「控制变化要能被看见」这一层。
"""

from __future__ import annotations

import re
from pathlib import Path



ROOT = Path(__file__).resolve().parents[1]
PLAN_SERVICE = ROOT / "backend" / "agent_plan_service.py"


def test_notify_wakes_the_stream_after_writing():
    """`_notify` 写库之后必须唤醒 SSE —— 只写库等于让界面等 heartbeat。"""

    source = PLAN_SERVICE.read_text(encoding="utf-8")
    match = re.search(r"def _notify\(.*?(?=\n    def |\n\nclass )", source, re.S)
    assert match, "找不到 `_notify`"
    body = match.group(0)

    assert "append_plan_control_event" in body, "`_notify` 不再写事件表"
    # 检查**调用**，不是方法存在 —— 方法留着但没人调，等于没修。
    assert re.search(r"self\._wake_stream\(", body), (
        "`_notify` 只写库不唤醒 SSE —— 界面最长要等 heartbeat（15s）才重读"
    )


def test_the_wake_is_best_effort():
    """唤醒失败不许回滚已提交的控制事实 —— 它只是通知。"""

    source = PLAN_SERVICE.read_text(encoding="utf-8")
    match = re.search(r"def _wake_stream\(.*?(?=\n    def |\n\nclass )", source, re.S)
    assert match, "找不到 `_wake_stream`"
    body = match.group(0)

    assert "except Exception" in body, "`_wake_stream` 没有兜底：唤醒失败会冒泡成 500"
    assert "return" in body


def test_the_wake_does_not_carry_a_private_payload():
    """唤醒帧只带 plan_id / control_version / event_type —— 前端收到后重读权威 DTO。"""

    source = PLAN_SERVICE.read_text(encoding="utf-8")
    match = re.search(r"def _wake_stream\(.*?(?=\n    def |\n\nclass )", source, re.S)
    assert match
    body = match.group(0)

    for field in ("plan_id", "control_version", "event_type"):
        assert field in body, f"唤醒帧缺 {field}"
    # 不许把计划正文塞进唤醒帧：那是重读 DTO 的事。
    for forbidden in ("definition", "steps", "acceptance"):
        assert f'"{forbidden}"' not in body, f"唤醒帧不该带 {forbidden}"


def test_the_wake_frame_carries_no_sequence():
    """唤醒帧**不是事件位置** —— 带 sequence 会撞号，把真事件丢掉。

    两次踩坑：
    * `sequence: 0` —— `PlanPanel` 的 effect 依赖 `lastSequence` 变化，0 不会让它变。
    * `sequence: head` —— 和刚写的 `plan_changed` 撞同一个 sequence，
      `applyEvent` 的「重复 sequence 丢弃」把**真事件**丢了。
    """

    source = PLAN_SERVICE.read_text(encoding="utf-8")
    match = re.search(r"def _wake_stream\(.*?(?=\n    def |\n\nclass )", source, re.S)
    assert match
    body = match.group(0)
    assert '"sequence": None' in body, "唤醒帧必须不带 sequence"


def test_the_sse_route_tolerates_a_sequence_less_frame():
    """SSE 端点不许对唤醒帧 `int(None)` —— 那会让整个流抛 TypeError 断掉。"""

    route = (ROOT / "backend" / "http" / "routers" / "agent.py").read_text(encoding="utf-8")
    assert 'sequence = event.get("sequence")' in route, (
        "SSE 端点直接 `int(event['sequence'])`，唤醒帧会让流断掉"
    )
    assert "if sequence is None:" in route


def test_control_requests_read_the_latest_version_first():
    """控制请求必须用**服务端最新** `control_version`，不是渲染时捕获的。

    批准/执行是异步的：批准后 800ms 才重读，作者可能立刻点暂停 ——
    闭包里的旧版本会 409 `version_conflict`，界面停在旧状态。
    """

    panel = (ROOT / "frontend" / "src" / "features" / "agent" / "plan" / "PlanPanel.tsx").read_text(
        encoding="utf-8"
    )
    for action in ("pause", "cancel", "resume"):
        pattern = rf"controlPlan\(projectId, await readPlan\(projectId, plan\.plan_id\), '{action}'"
        assert re.search(pattern, panel), f"`{action}` 用的是闭包里的旧 control_version"
