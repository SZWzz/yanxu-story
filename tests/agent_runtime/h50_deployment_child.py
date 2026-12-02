"""H50-05 的子进程一侧：在**另一个进程**里冻结同一份工具贡献，打印部署身份。

用法：`python h50_deployment_child.py <vault> <namespace> <authorization_scope> <config_revision>`
输出最后一行 JSON：`{"fingerprint": ..., "tools": [...], "state": ...}`。
子进程自己新建 session/turn（id 与父进程不同）—— 如果摘要仍然相同，就证明摘要不含
随进程变化的身份，只由贡献与范围决定。
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))


async def main(argv: list[str]) -> int:
    vault, namespace, authorization_scope, config_revision = argv
    from backend.agent_runtime.deployment import build_frozen_deployment
    from backend.agent_store import AgentStore
    from backend.agent_tools import AgentToolContext, build_story_tool_registry
    from backend.story_state import StoryStateStore

    story = StoryStateStore(Path(vault), project_id=namespace)
    journal = AgentStore(story)
    # 不建第二套 session/turn：冻结工具可见性只需要项目/授权/范围这几条事实，
    # 而 run/attempt 身份本来就不该进部署摘要（这一格正是要证它没进）。
    context = AgentToolContext(
        project_id=namespace,
        session_id="session-deployment-child",
        turn_id="turn-deployment-child",
        run_id="run-deployment-child",
        attempt_id="attempt-deployment-child",
        store=story,
        notes_root=Path(vault),
        workspace_root=Path(vault),
        context_snapshot={"scope": "author"},
        authorization_mode="ask",
        operation_journal=journal,
    )
    deployment = await build_frozen_deployment(
        build_story_tool_registry(),
        context,
        namespace=namespace,
        authorization_scope=authorization_scope,
        config_revision=config_revision,
    )
    record = deployment.to_record()
    await deployment.aclose()
    print(
        json.dumps(
            {
                "fingerprint": record["fingerprint"],
                "identity": deployment.identity,
                "tools": record["tools"],
                "state": deployment.state.value,
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
