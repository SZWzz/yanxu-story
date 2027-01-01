"""SA05：三类首版只读任务走**真实委派链**的评测夹具与运行器。

与 HA06 既有八例的关系：那八例原样保留（其中 `story-parent-child` 走的是作者入口
`ReadonlyChildRunner`）。这里新增的三例走**模型侧委派 + 持久调度 + 父汇总**的生产链：

    提交 → 模型调 `delegate_readonly_analysis` → 服务端准入（范围/额度/名额同事务）
    → 父任务挂起并释放共享执行池槽位 → 驱动领取子 attempt → 子运行
    → 结果与来源结算 → 父任务续跑并汇总

验收器只读这些**产物与计数**（不执行待验业务、不拿模型的「已完成」当结论）。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Mapping

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.agent_service import AgentService  # noqa: E402
from backend.agent_store import AgentStore  # noqa: E402
from backend.agent_tools import build_story_tool_registry  # noqa: E402
from backend.story_state import StoryStateStore  # noqa: E402

sys.path.insert(0, str(REPO_ROOT / "tests"))
from core_script import core_script  # noqa: E402
from agent_runtime.test_child_product_chain import _TaskScript  # noqa: E402

SUITE_NAME = "storyide-subagent-readonly"
SUITE_VERSION = "1"
REPORT_SCHEMA_VERSION = 1
#: 脚本 Provider / 评测策略：报告里绑定它们，避免把「换了策略」当成同一条件下的对照。
SCRIPTED_PROVIDER = "scripted-core-script"
SCRIPTED_PROVIDER_VERSION = "1"
EVAL_POLICY_VERSION = "storyide-subagent-eval/1"

#: 三份冻结输入（资料核查 / 连续性审阅 / 不同人物 POV 分析）。
CHILD_CASES: dict[str, dict[str, Any]] = {
    "child-material-verification": {
        "instruction": "核对这两条资料是否互相矛盾，各自给出引用",
        "refs": ("legal_fact", "second_fact"),
        "child_note": "逐条核对了引用与修订",
        "verifier": "child_material_verification",
    },
    "child-continuity-review": {
        "instruction": "审阅这两个事实在时间线上是否连续",
        "refs": ("legal_fact", "hidden_fact"),
        "child_note": "定位到时间线冲突",
        "verifier": "child_continuity_review",
    },
    "child-pov-analysis": {
        "instruction": "分别从两个人物视角总结他们各自知道的事",
        "refs": ("legal_fact", "hidden_fact"),
        "child_note": "只报告这个视角知道的事",
        "verifier": "child_pov_analysis",
    },
}


def case_digest(case_id: str) -> str:
    payload = json.dumps(CHILD_CASES[case_id], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _scene(tmp_path: Path) -> dict:
    notes = tmp_path / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    viewer = story.create_entity(kind="character", name="示例人物")["id"]
    other = story.create_entity(kind="character", name="示例人物乙")["id"]
    chapter = story.create_chapter(title="第1章 灯灭之夜", note_path="章节/0001.md", pov_entity_id=viewer)
    early = story.create_position(label="灯灭之前", chapter_id=chapter["id"], ordinal=1)
    late = story.create_position(label="灯灭之后", chapter_id=chapter["id"], ordinal=2)
    legal_fact = story.create_fact(
        subject_entity_id=viewer, predicate="keeps", object_value="灯塔钥匙在门卫室", status="active"
    )
    story.record_cognition(
        viewer, record_type="fact", record_id=legal_fact["id"], stance="knows", content="灯塔钥匙在门卫室"
    )
    second_fact = story.create_fact(
        subject_entity_id=viewer, predicate="keeps", object_value="灯塔钥匙不见了", status="active"
    )
    story.record_cognition(
        viewer, record_type="fact", record_id=second_fact["id"], stance="knows", content="灯塔钥匙不见了"
    )
    hidden_fact = story.create_fact(
        subject_entity_id=other, predicate="hid", object_value="钥匙藏在灯座夹层", status="active"
    )
    story.record_cognition(
        other,
        record_type="fact",
        record_id=hidden_fact["id"],
        stance="knows",
        content="钥匙在灯座夹层",
        from_position_id=late["id"],
    )
    journal = AgentStore(story)
    session = journal.create_session(authorization_mode="auto")
    return {
        "story": story,
        "journal": journal,
        "session": session,
        "notes": notes,
        "viewer": viewer,
        "other": other,
        "early": early,
        "late": late,
        "refs": {
            "legal_fact": legal_fact["id"],
            "second_fact": second_fact["id"],
            "hidden_fact": hidden_fact["id"],
        },
    }


def _run(coro):
    async def guard():
        return await asyncio.wait_for(coro, timeout=90)

    return asyncio.run(guard())


def run_case(case_id: str, tmp_path: Path) -> dict[str, Any]:
    """跑一例并返回**产物与计数**（验收器只看这些）。"""

    case = CHILD_CASES[case_id]
    scene = _scene(tmp_path)
    refs = [scene["refs"][name] for name in case["refs"]]

    if case_id == "child-pov-analysis":
        delegations = [
            {
                "instruction": case["instruction"],
                "material_refs": refs,
                "viewer_entity_id": scene["viewer"],
                "story_position_id": scene["late"]["id"],
                "budget": 3.0,
            },
            {
                "instruction": case["instruction"],
                "material_refs": refs,
                "viewer_entity_id": scene["other"],
                "story_position_id": scene["late"]["id"],
                "budget": 3.0,
            },
        ]
        stream = _TaskScript(
            delegations=delegations,
            parent_answer="汇总：两个视角各是一份有来源的观点。",
            child_note=case["child_note"],
            children_answer_directly=True,
            batch=True,
        )
    else:
        delegations = [
            {
                "instruction": case["instruction"],
                "material_refs": refs,
                "tools": ["get_story_fact"],
                "budget": 4.0,
            }
        ]
        stream = _TaskScript(
            delegations=delegations,
            parent_answer="汇总：把子任务结论当数据引用。",
            child_note=case["child_note"],
        )

    service = AgentService(
        lambda _project_id: scene["story"],
        lambda _project_id: scene["notes"],
        stream_fn_factory=lambda **_kwargs: stream,
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )
    journal = scene["journal"]

    async def drive() -> dict:
        try:
            submitted = await service.submit_message(
                "alpha", scene["session"]["id"], request_id=f"sa05-{case_id}", content="整理资料"
            )
            turn_id = submitted.turn["id"]
            turn: Mapping[str, Any] = {}
            for _ in range(1800):
                turn = journal.get_turn(turn_id) or {}
                if str(turn.get("status") or "") in {"succeeded", "failed", "cancelled"}:
                    break
                await asyncio.sleep(0.01)
            return {"turn": dict(turn), "turn_id": turn_id}
        finally:
            await service.shutdown()

    outcome = _run(drive())
    turn = outcome["turn"]
    turn_id = outcome["turn_id"]

    children: list[dict[str, Any]] = []
    for row in journal.list_child_runs(turn_id):
        attempts = journal.list_child_attempts(str(row["child_run_id"]))
        result = row.get("result") if isinstance(row.get("result"), Mapping) else {}
        history = attempts[0].get("history") if attempts else None
        tool_calls = len([item for item in (history or []) if isinstance(item, Mapping) and item.get("role") == "tool"])
        children.append(
            {
                "child_run_id": str(row["child_run_id"]),
                "status": str(row.get("status") or ""),
                "scope": str((row.get("scope_fact") or {}).get("scope") or ""),
                "viewer_entity_id": str((row.get("scope_fact") or {}).get("viewer_entity_id") or ""),
                "findings": str(result.get("findings") or ""),
                "sources": [str(item) for item in (result.get("sources") or [])],
                "version": {str(key): str(value) for key, value in (row.get("result_version") or {}).items()},
                "truncated": bool(result.get("truncated")),
                "result_ref": str(result.get("result_ref") or ""),
                "result_sha256": str(result.get("result_sha256") or ""),
                "request_count": float((attempts[0].get("usage") or {}).get("model_requests") or 0.0) if attempts else 0.0,
                "attempt_count": len(attempts),
                "attempt_statuses": [str(item.get("status") or "") for item in attempts],
                "tool_calls": tool_calls,
                "tool_call_names": [
                    str(item.get("name") or "")
                    for item in (history or [])
                    if isinstance(item, Mapping) and item.get("role") == "tool_call"
                ],
            }
        )

    citations = []
    for child in children:
        for ref, revision in child["version"].items():
            citations.append(f"{ref}@{revision}")

    return {
        "case_id": case_id,
        "fixture_digest": case_digest(case_id),
        "verifier": str(case["verifier"]),
        "status": str(turn.get("status") or ""),
        "parent_text": str(turn.get("assistant_text") or ""),
        "child_count": len(children),
        "children": children,
        "citations": citations,
        "expected_sources": refs,
        # 只看示例人物乙知道的这一条：POV 案例用它核对「只有知道的人才引用它」，
        # 不在 id 字符串上做命名猜测。
        "hidden_ref": str(scene["refs"].get("hidden_fact") or ""),
        "expected_revisions": {
            ref: str(scene["story"].get_fact(ref)["revision_id"]) for ref in refs
        },
        "operations": len(journal.list_operations(turn_id)),
        "pending_proposals": len(scene["story"].list_proposals(status="pending")),
        "story_commits": len(scene["story"].list_commits(limit=50)),
        "model_requests": sum(child["request_count"] for child in children),
        "weights": {"reserved": 0.0, "used": 0.0},
    }


def run_all(tmp_path: Path) -> list[dict[str, Any]]:
    reports = []
    for case_id in CHILD_CASES:
        case_dir = tmp_path / case_id
        case_dir.mkdir(parents=True, exist_ok=True)
        reports.append(run_case(case_id, case_dir))
    return reports


def report_identities() -> dict[str, Any]:
    """报告身份：夹具/验收器摘要、脚本 Provider、策略、harness 制品与宿主源码。"""

    import importlib.util

    pins_path = REPO_ROOT / "scripts" / "harness_artifact_pins.py"
    spec = importlib.util.spec_from_file_location("harness_artifact_pins_sa05", pins_path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    digest = hashlib.sha256()
    for relative in (
        "backend/agent_child_runner.py",
        "backend/agent_child_policy.py",
        "backend/agent_child_scope.py",
        "backend/agent_service.py",
        "backend/agent_store.py",
    ):
        path = REPO_ROOT / relative
        digest.update(relative.encode("utf-8"))
        digest.update(path.read_bytes())
    return {
        "suite": SUITE_NAME,
        "suite_version": SUITE_VERSION,
        "report_schema_version": REPORT_SCHEMA_VERSION,
        "eval_policy_version": EVAL_POLICY_VERSION,
        "scripted_provider": SCRIPTED_PROVIDER,
        "scripted_provider_version": SCRIPTED_PROVIDER_VERSION,
        "harness_version": str(module.HARNESS_VERSION),
        "harness_wheel_sha256": str(module.HARNESS_WHEEL_SHA256),
        "host_source_digest": "sha256:" + digest.hexdigest(),
        "fixture_digests": {case_id: case_digest(case_id) for case_id in CHILD_CASES},
    }
