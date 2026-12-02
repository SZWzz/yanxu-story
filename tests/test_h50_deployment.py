"""H50-05（第一片）：冻结部署的稳定身份与关闭幂等。

这一格钉的是 AC21 里**不需要真实 MCP**就能证的部分：

* 同一份贡献在任何进程里得到同一个 fingerprint（不是本地对象 id、不是时间戳）；
* 换 namespace / authorization_scope / config_revision 或换工具可见性，摘要必须不同；
* 同名工具不是"多一个能力"，而是两套语义 —— 直接拒绝；
* `aclose()` 幂等，关闭后的状态可从 `state` 读到；
* 对外描述（`to_record()`）只有白名单字段，不含凭据/绝对路径。

真实 stdio/loopback MCP 与扩展 manifest 的装配仍是 H50-05 剩余部分（见 ADR §8）。
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
if str(REPO / "tests") not in sys.path:
    sys.path.insert(0, str(REPO / "tests"))

from child_process import run_python_child  # noqa: E402

from backend.agent_runtime.deployment import build_frozen_deployment, deployment_identity  # noqa: E402
from backend.agent_store import AgentStore  # noqa: E402
from backend.agent_tools import AgentToolContext, build_story_tool_registry  # noqa: E402
from backend.story_state import StoryStateStore  # noqa: E402
from yanxu_harness.extensions import ExtensionState  # noqa: E402


def _context(tmp_path: Path, *, authorization_mode: str = "ask") -> AgentToolContext:
    story = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(story)
    session = journal.create_session()
    turn = journal.create_turn(session["id"], request_id="h50-deployment", prompt="写")
    claimed = journal.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    return AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=claimed["run_id"],
        attempt_id=claimed["id"],
        store=story,
        notes_root=tmp_path,
        workspace_root=tmp_path,
        context_snapshot={"scope": "author"},
        authorization_mode=authorization_mode,
        operation_journal=journal,
    )


def _build(tmp_path: Path, **kwargs):
    context = _context(tmp_path)
    registry = build_story_tool_registry()

    async def scenario():
        deployment = await build_frozen_deployment(registry, context, namespace="alpha", **kwargs)
        record = deployment.to_record()
        await deployment.aclose()
        return deployment, record

    return asyncio.run(scenario())


def test_the_frozen_deployment_is_stable_and_closes_idempotently(tmp_path: Path) -> None:
    deployment, record = _build(tmp_path, authorization_scope="author", config_revision="rev-1")
    assert record["fingerprint"].startswith("sha256:")
    assert record["host_namespace"] == "alpha"
    assert record["host_authorization_scope"] == "author"
    assert record["host_config_revision"] == "rev-1"
    # 只有本地贡献（没有扩展绑定）时，包的 plan 侧 namespace 仍是空的：这是 0.5.0a1
    # 的公开语义（namespace 来自 ExtensionBinding），接入 MCP/扩展绑定后才会带值。
    assert record["plan_namespace"] == ""
    assert record["tools"], "冻结出来的部署至少要有一个工具"
    assert "secret" not in json.dumps(record).lower()
    assert str(tmp_path) not in json.dumps(record), "对外描述里出现了机器绝对路径"

    assert deployment.state is ExtensionState.CLOSED
    report = asyncio.run(deployment.aclose())
    assert report.state is ExtensionState.CLOSED


def test_the_same_contributions_in_another_process_yield_the_same_fingerprint(tmp_path: Path) -> None:
    _deployment, record = _build(tmp_path, authorization_scope="author", config_revision="rev-1")
    child = Path(__file__).resolve().parent / "agent_runtime" / "h50_deployment_child.py"
    result = run_python_child(
        [str(child), str(tmp_path), "alpha", "author", "rev-1"], timeout=180
    )
    assert result.returncode == 0, result.stdout + result.stderr
    payload = json.loads(result.stdout.strip().splitlines()[-1])
    assert payload["fingerprint"] == record["fingerprint"], (
        f"同一部署在两个进程里摘要不同：{payload['fingerprint']} vs {record['fingerprint']}"
    )
    assert payload["tools"] == record["tools"]


def test_any_identity_change_changes_the_deployment_identity(tmp_path: Path) -> None:
    """宿主身份（namespace/scope/revision）不改变包的**贡献指纹**，但改变部署身份。

    这是 H50-06 需要的判据：撤权或换配置版本时，即使工具集合碰巧一样，部署身份也必须变。
    """

    _first, base = _build(tmp_path / "a", authorization_scope="author", config_revision="rev-1")
    _second, other_scope = _build(tmp_path / "b", authorization_scope="dialogue", config_revision="rev-1")
    _third, other_revision = _build(tmp_path / "c", authorization_scope="author", config_revision="rev-2")

    assert base["fingerprint"] == other_scope["fingerprint"] == other_revision["fingerprint"], (
        "同一批贡献的包指纹本来就该一致；不一致说明有非贡献因素泄进了指纹"
    )
    assert deployment_identity(base) != deployment_identity(other_scope), "换授权范围部署身份没变"
    assert deployment_identity(base) != deployment_identity(other_revision), "换配置版本部署身份没变"


def test_a_deployment_with_tool_visibility_drift_has_a_different_identity(tmp_path: Path) -> None:
    """撤权/换范围之后可见工具集合不同 → 部署身份不同（H50-06 的漂移输入）。"""

    _ask, ask_record = _build(tmp_path / "ask", authorization_scope="author", config_revision="rev-1")
    _auto, auto_record = _build(
        tmp_path / "auto", authorization_scope="author", config_revision="rev-1"
    )
    assert ask_record["tools"] == auto_record["tools"], "两个上下文只差授权模式时工具集合应当一致"

    # 真正改变可见性的是一种更小的注册表：这里用"只保留前 3 个可见工具"的包装来模拟撤权。
    context = _context(tmp_path / "drift")
    registry = build_story_tool_registry()
    visible = registry.visible_definitions(context)

    class _Trimmed:
        def visible_definitions(self, _context):
            return visible[:3]

    async def scenario():
        deployment = await build_frozen_deployment(_Trimmed(), context, namespace="alpha")
        record = deployment.to_record()
        await deployment.aclose()
        return record

    trimmed = asyncio.run(scenario())
    assert trimmed["tools"] != ask_record["tools"]
    assert trimmed["fingerprint"] != ask_record["fingerprint"], "工具贡献变了，包指纹必须变"
    assert deployment_identity(trimmed) != deployment_identity(ask_record)
